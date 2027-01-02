"""Standalone OpsPulse background worker process entrypoint.

Runs:
1. Event-processing worker (durable PostgreSQL SKIP LOCKED queue)
2. Notification outbox delivery worker
3. Periodic device inactivity monitor

Usage:
    python -m app.workers.runner
"""

from __future__ import annotations

import asyncio
import signal
import sys

from app.core.config import get_settings
from app.core.database import dispose_engine
from app.core.logging import configure_logging, get_logger
from app.workers.eval_workspace_worker import run_eval_workspace_worker_loop
from app.workers.event_worker import run_event_worker_loop
from app.workers.inactivity_worker import run_inactivity_worker_loop
from app.workers.notification_worker import run_notification_worker_loop

logger = get_logger(__name__)


async def main() -> None:
    settings = get_settings()
    configure_logging(service_name="opspulse-worker", level=settings.log_level)
    stop_event = asyncio.Event()

    def _signal_handler(*_args) -> None:
        logger.info("Shutdown signal received; draining workers...")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _signal_handler)
        except NotImplementedError:
            # Windows fallback
            signal.signal(sig, lambda _s, _f: stop_event.set())

    logger.info(
        "Starting OpsPulse worker suite",
        extra={"extra_fields": {"worker_id": settings.worker_id, "concurrency": settings.worker_concurrency}},
    )
    tasks = [
        asyncio.create_task(run_event_worker_loop(stop_event, settings.worker_id), name="event-worker"),
        asyncio.create_task(
            run_notification_worker_loop(stop_event, settings.worker_id), name="notification-worker"
        ),
        asyncio.create_task(
            run_inactivity_worker_loop(stop_event, settings.worker_id), name="inactivity-worker"
        ),
        asyncio.create_task(
            run_eval_workspace_worker_loop(stop_event, settings.worker_id), name="eval-sim-worker"
        ),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        await dispose_engine()
        logger.info("OpsPulse worker suite stopped cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
