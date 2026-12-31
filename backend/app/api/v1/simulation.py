"""Controlled simulation & Chaos Engineering Lab API endpoints (DEMO_MODE + RBAC gated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import require_demo_mode, require_safe_chaos_access
from app.models.entities import Operator
from app.schemas.domain import ChaosScenarioInfo, ChaosScenarioResult
from app.services.chaos_service import list_scenarios, run_chaos_scenario

router = APIRouter(prefix="/simulation", tags=["simulation"])

# Demo accounts may run only safe, bounded, non-destructive verification scenarios.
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


@router.get("/scenarios", response_model=list[ChaosScenarioInfo])
async def get_scenarios(
    _demo: None = Depends(require_demo_mode),
    operator: Operator = Depends(require_safe_chaos_access),
) -> list[ChaosScenarioInfo]:
    items = list_scenarios()
    if operator.role == "demo":
        return [s for s in items if s.id in DEMO_ALLOWED_SCENARIOS]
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
    try:
        return await run_chaos_scenario(scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
