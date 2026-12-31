"""Controlled simulation & Chaos Engineering Lab API endpoints (DEMO_MODE gated)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import require_demo_mode, require_write_role
from app.models.entities import Operator
from app.schemas.domain import ChaosScenarioInfo, ChaosScenarioResult
from app.services.chaos_service import list_scenarios, run_chaos_scenario

router = APIRouter(prefix="/simulation", tags=["simulation"])


@router.get("/scenarios", response_model=list[ChaosScenarioInfo])
async def get_scenarios(
    _demo: None = Depends(require_demo_mode),
    _op: Operator = Depends(require_write_role),
) -> list[ChaosScenarioInfo]:
    return list_scenarios()


@router.post("/run/{scenario_id}", response_model=ChaosScenarioResult)
async def execute_scenario(
    scenario_id: str,
    _demo: None = Depends(require_demo_mode),
    _op: Operator = Depends(require_write_role),
) -> ChaosScenarioResult:
    try:
        return await run_chaos_scenario(scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
