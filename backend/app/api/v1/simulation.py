"""Controlled simulation & Chaos Engineering Lab API endpoints (DEMO_MODE + RBAC gated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import check_admin_demo_chaos_limit, require_demo_mode, require_safe_chaos_access
from app.models.entities import Operator
from app.schemas.domain import ChaosScenarioInfo, ChaosScenarioResult
from app.services.chaos_service import list_scenarios, run_chaos_scenario

router = APIRouter(prefix="/simulation", tags=["simulation"])

# Viewer demo accounts may run strictly non-destructive read/idempotency scenarios.
DEMO_ALLOWED_SCENARIOS = {
    "duplicate_delivery",
    "conflicting_event_id",
    "out_of_order_delivery",
    "malformed_payload",
    "offline_replay",
    "stream_reconnect_sync",
    "correlated_gateway_failure",
    "false_correlation_prevention",
    "anomaly_detection_check",
    "historical_replay_isolation",
}

# Admin Demo may additionally run workspace-scoped ingestion/alerting/inactivity scenarios
# (excludes global delivery-mode mutation & shared worker lease disruption).
ADMIN_DEMO_ALLOWED_SCENARIOS = DEMO_ALLOWED_SCENARIOS | {
    "concurrent_duplicate",
    "device_disconnection",
    "event_burst",
    "incident_correlation",
}


@router.get("/scenarios", response_model=list[ChaosScenarioInfo])
async def get_scenarios(
    _demo: None = Depends(require_demo_mode),
    operator: Operator = Depends(require_safe_chaos_access),
) -> list[ChaosScenarioInfo]:
    items = list_scenarios()
    if operator.role == "demo":
        return [s for s in items if s.id in DEMO_ALLOWED_SCENARIOS]
    if operator.role == "admin_demo":
        return [s for s in items if s.id in ADMIN_DEMO_ALLOWED_SCENARIOS]
    return items


@router.post("/run/{scenario_id}", response_model=ChaosScenarioResult)
async def execute_scenario(
    scenario_id: str,
    _demo: None = Depends(require_demo_mode),
    operator: Operator = Depends(require_safe_chaos_access),
) -> ChaosScenarioResult:
    if operator.role == "demo" and scenario_id not in DEMO_ALLOWED_SCENARIOS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This failure-injection scenario requires 'operator' or 'admin' role.",
        )
    if operator.role == "admin_demo":
        if scenario_id not in ADMIN_DEMO_ALLOWED_SCENARIOS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Global infrastructure scenarios require full Administrator role.",
            )
        check_admin_demo_chaos_limit(operator.workspace_id)
        # Ensure Chaos Lab scenarios have reserved headroom by pruning oldest processed synthetic events
        from app.core.config import get_settings
        from app.core.database import get_session_factory
        from app.services.workspace_service import prune_workspace_events

        target = max(100, get_settings().admin_demo_max_events_per_workspace - 80)
        async with get_session_factory()() as db:
            await prune_workspace_events(db, operator.workspace_id, target)
            await db.commit()
    try:
        return await run_chaos_scenario(scenario_id, workspace_id=operator.workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
