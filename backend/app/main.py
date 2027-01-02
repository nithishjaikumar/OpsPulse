"""OpsPulse FastAPI application entrypoint."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1 import (
    auth,
    devices,
    events,
    incidents,
    intelligence,
    notifications,
    rules,
    simulation,
    stream,
    system,
)
from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory
from app.core.logging import configure_logging, get_logger, request_id_var
from app.core.metrics import metrics
from app.realtime.broker import broker

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    import asyncio

    settings = get_settings()
    configure_logging(service_name="opspulse-api", level=settings.log_level)
    logger.info("Starting OpsPulse API", extra={"extra_fields": {"environment": settings.environment}})
    await broker.start()

    # Optional single-service deployment profile (e.g. Render free web service)
    embedded_stop = asyncio.Event()
    embedded_tasks = []
    if settings.run_embedded_worker:
        from app.workers.eval_workspace_worker import run_eval_workspace_worker_loop
        from app.workers.event_worker import run_event_worker_loop
        from app.workers.inactivity_worker import run_inactivity_worker_loop
        from app.workers.notification_worker import run_notification_worker_loop

        logger.info("Starting embedded worker loops (RUN_EMBEDDED_WORKER=true)")
        embedded_tasks.extend(
            [
                asyncio.create_task(run_event_worker_loop(embedded_stop, f"{settings.worker_id}-emb")),
                asyncio.create_task(run_notification_worker_loop(embedded_stop, f"{settings.worker_id}-emb")),
                asyncio.create_task(run_inactivity_worker_loop(embedded_stop, f"{settings.worker_id}-emb")),
                asyncio.create_task(
                    run_eval_workspace_worker_loop(embedded_stop, f"{settings.worker_id}-emb"),
                    name="eval-sim-worker",
                ),
            ]
        )
    if settings.run_embedded_simulator:
        from app.workers.embedded_simulator import run_embedded_simulator_loop

        logger.info("Starting bounded embedded simulator (RUN_EMBEDDED_SIMULATOR=true)")
        embedded_tasks.append(
            asyncio.create_task(run_embedded_simulator_loop(embedded_stop), name="embedded-simulator")
        )

    yield
    if embedded_tasks:
        embedded_stop.set()
        await asyncio.gather(*embedded_tasks, return_exceptions=True)
    await broker.stop()
    await dispose_engine()
    logger.info("OpsPulse API stopped cleanly")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="OpsPulse API",
        description="Real-time operations & incident management platform. Reliable by design.",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Device-Key", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context_and_limits(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_var.set(req_id)
        t0 = time.perf_counter()
        try:
            # Guard request body size limit before parsing
            cl = request.headers.get("content-length")
            if cl and cl.isdigit() and int(cl) > settings.max_request_body_bytes:
                return JSONResponse(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    content={
                        "error": "PAYLOAD_TOO_LARGE",
                        "message": f"Request body exceeds {settings.max_request_body_bytes} bytes.",
                        "request_id": req_id,
                    },
                )
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            return response
        finally:
            if not request.url.path.endswith("/stream"):
                metrics.record_api_latency((time.perf_counter() - t0) * 1000.0)
            request_id_var.reset(token)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError):
        metrics.record_rejected()
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": "VALIDATION_ERROR",
                "message": "Request validation failed.",
                "details": [
                    {"loc": list(e.get("loc", [])), "msg": e.get("msg", "")}
                    for e in exc.errors()[:10]
                ],
                "request_id": request_id_var.get(),
            },
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            content = {**detail, "request_id": request_id_var.get()}
        else:
            content = {"error": "HTTP_ERROR", "message": str(detail), "request_id": request_id_var.get()}
        return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled server exception", extra={"extra_fields": {"error": str(exc)}})
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "INTERNAL_ERROR",
                "message": "An unexpected internal error occurred.",
                "request_id": request_id_var.get(),
            },
        )

    # Health endpoints (public for orchestrators/probes)
    @app.get("/health/live", tags=["health"])
    async def health_live() -> dict:
        return {"status": "alive", "service": "opspulse-api"}

    @app.get("/health/ready", tags=["health"])
    async def health_ready() -> JSONResponse:
        try:
            async with get_session_factory()() as s:
                await s.execute(text("SELECT 1"))
            return JSONResponse(status_code=200, content={"status": "ready", "database": "ok"})
        except Exception:
            return JSONResponse(
                status_code=503, content={"status": "not_ready", "database": "unreachable"}
            )

    @app.get("/metrics", tags=["health"])
    async def prometheus_metrics():
        """Lightweight Prometheus-compatible metrics endpoint (no external agent needed)."""
        from fastapi.responses import PlainTextResponse

        snap = metrics.snapshot()
        lines = [
            "# HELP opspulse_events_accepted_total Accepted unique events in current process.",
            "# TYPE opspulse_events_accepted_total counter",
            f"opspulse_events_accepted_total {snap['process_accepted_events']}",
            "# HELP opspulse_events_duplicate_total Duplicate events deduplicated in current process.",
            "# TYPE opspulse_events_duplicate_total counter",
            f"opspulse_events_duplicate_total {snap['process_duplicate_events']}",
            "# HELP opspulse_events_conflict_total Event ID payload conflicts detected.",
            "# TYPE opspulse_events_conflict_total counter",
            f"opspulse_events_conflict_total {snap['process_conflict_events']}",
            "# HELP opspulse_events_rejected_total Invalid/rejected events in current process.",
            "# TYPE opspulse_events_rejected_total counter",
            f"opspulse_events_rejected_total {snap['process_rejected_events']}",
            "# HELP opspulse_ingest_latency_p95_ms Single/batch ingestion p95 latency in ms.",
            "# TYPE opspulse_ingest_latency_p95_ms gauge",
            f"opspulse_ingest_latency_p95_ms {snap['ingest_latency_p95_ms']}",
            "# HELP opspulse_sse_clients Active SSE dashboard client connections.",
            "# TYPE opspulse_sse_clients gauge",
            f"opspulse_sse_clients {snap['connected_sse_clients']}",
        ]
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    # API v1 routers
    prefix = "/api/v1"
    app.include_router(auth.router, prefix=prefix)
    app.include_router(devices.router, prefix=prefix)
    app.include_router(events.router, prefix=prefix)
    app.include_router(rules.router, prefix=prefix)
    app.include_router(incidents.router, prefix=prefix)
    app.include_router(intelligence.router, prefix=prefix)
    app.include_router(notifications.router, prefix=prefix)
    app.include_router(system.router, prefix=prefix)
    app.include_router(simulation.router, prefix=prefix)
    app.include_router(stream.router, prefix=prefix)

    return app


app = create_app()
