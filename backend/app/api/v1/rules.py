"""Dynamic rules engine API: CRUD, toggle, dry-run sandbox, and evaluation trace history."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_operator, require_write_role
from app.core.database import get_db
from app.models.entities import Operator, Rule, RuleEvaluation, utcnow
from app.rules.evaluator import RuleSpec, evaluate_event_rule, evaluate_inactivity_rule
from app.schemas.domain import (
    RuleCreate,
    RuleDryRunRequest,
    RuleDryRunResult,
    RuleOut,
    RuleUpdate,
)
from app.schemas.event import RuleEvaluationOut
from app.services.audit_service import record_activity

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("", response_model=list[RuleOut])
async def list_rules(
    category: str | None = Query(default=None),
    is_enabled: bool | None = Query(default=None),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[RuleOut]:
    filters = [Rule.workspace_id == operator.workspace_id]
    if category:
        filters.append(Rule.category == category)
    if is_enabled is not None:
        filters.append(Rule.is_enabled == is_enabled)
    rows = (
        await db.execute(select(Rule).where(*filters).order_by(desc(Rule.updated_at)))
    ).scalars().all()
    return [RuleOut.model_validate(r) for r in rows]


@router.post("", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: RuleCreate,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> RuleOut:
    ws = operator.workspace_id
    if operator.role == "admin_demo":
        from sqlalchemy import func

        from app.core.config import get_settings

        cnt = (
            await db.execute(select(func.count(Rule.id)).where(Rule.workspace_id == ws))
        ).scalar_one()
        if cnt >= get_settings().admin_demo_max_rules_per_workspace:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Evaluation workspace rule limit reached. Reset workspace to clear old rules.",
            )
    existing = (
        await db.execute(select(Rule).where(Rule.workspace_id == ws, Rule.name == payload.name))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Rule named '{payload.name}' already exists.",
        )
    now = utcnow()
    rule = Rule(
        id=uuid.uuid4(),
        workspace_id=ws,
        name=payload.name,
        description=payload.description,
        category=payload.category,
        version=1,
        event_type=payload.event_type,
        field_path=payload.field_path,
        operator=payload.operator,
        threshold_value=payload.threshold_value,
        inactivity_seconds=payload.inactivity_seconds,
        severity=payload.severity,
        device_scope=payload.device_scope or None,
        location_scope=payload.location_scope or None,
        is_enabled=payload.is_enabled,
        notify_on_trigger=payload.notify_on_trigger,
        notify_operator_ids=payload.notify_operator_ids,
        created_at=now,
        updated_at=now,
    )
    db.add(rule)
    await db.flush()
    await record_activity(
        db,
        workspace_id=ws,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="rule.created",
        resource_type="rule",
        resource_id=str(rule.id),
        details={"name": rule.name, "category": rule.category, "severity": rule.severity},
    )
    await db.commit()
    return RuleOut.model_validate(rule)


@router.patch("/{rule_id}", response_model=RuleOut)
async def update_rule(
    rule_id: uuid.UUID,
    payload: RuleUpdate,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> RuleOut:
    rule = (
        await db.execute(
            select(Rule).where(Rule.id == rule_id, Rule.workspace_id == operator.workspace_id)
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")

    changes = payload.model_dump(exclude_unset=True)
    for field, val in changes.items():
        if field in ("device_scope", "location_scope") and val == "":
            val = None
        setattr(rule, field, val)
    rule.version = rule.version + 1
    rule.updated_at = utcnow()
    await record_activity(
        db,
        workspace_id=operator.workspace_id,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="rule.updated",
        resource_type="rule",
        resource_id=str(rule.id),
        details={"version": rule.version, "changes": list(changes.keys())},
    )
    await db.commit()
    return RuleOut.model_validate(rule)


@router.post("/{rule_id}/toggle", response_model=RuleOut)
async def toggle_rule(
    rule_id: uuid.UUID,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> RuleOut:
    rule = (
        await db.execute(
            select(Rule).where(Rule.id == rule_id, Rule.workspace_id == operator.workspace_id)
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    rule.is_enabled = not rule.is_enabled
    rule.updated_at = utcnow()
    await record_activity(
        db,
        workspace_id=operator.workspace_id,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="rule.toggled",
        resource_type="rule",
        resource_id=str(rule.id),
        details={"is_enabled": rule.is_enabled},
    )
    await db.commit()
    return RuleOut.model_validate(rule)


@router.post("/dry-run", response_model=RuleDryRunResult)
async def dry_run_rule(
    payload: RuleDryRunRequest,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> RuleDryRunResult:
    """Safely evaluate a sample event against a saved or draft rule with zero side effects."""
    spec: RuleSpec
    if payload.rule_id is not None:
        rule = (
            await db.execute(
                select(Rule).where(Rule.id == payload.rule_id, Rule.workspace_id == operator.workspace_id)
            )
        ).scalar_one_or_none()
        if rule is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
        spec = RuleSpec(
            category=rule.category,
            event_type=rule.event_type,
            field_path=rule.field_path,
            operator=rule.operator,
            threshold_value=rule.threshold_value,
            inactivity_seconds=rule.inactivity_seconds,
            severity=rule.severity,
            device_scope=rule.device_scope,
            location_scope=rule.location_scope,
            is_enabled=rule.is_enabled,
            version=rule.version,
            name=rule.name,
        )
    elif payload.rule is not None:
        r = payload.rule
        spec = RuleSpec(
            category=r.category,
            event_type=r.event_type,
            field_path=r.field_path,
            operator=r.operator,
            threshold_value=r.threshold_value,
            inactivity_seconds=r.inactivity_seconds,
            severity=r.severity,
            device_scope=r.device_scope or None,
            location_scope=r.location_scope or None,
            is_enabled=r.is_enabled,
            version=1,
            name=r.name,
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either 'rule_id' or inline 'rule' definition.",
        )

    if spec.category == "inactivity":
        dec = evaluate_inactivity_rule(
            spec,
            device_id=payload.device_id,
            location=payload.location,
            seconds_since_last_contact=payload.seconds_since_last_contact,
            has_ever_connected=payload.seconds_since_last_contact is not None,
        )
    else:
        dec = evaluate_event_rule(
            spec,
            device_id=payload.device_id,
            location=payload.location,
            event_type=payload.event_type,
            payload=payload.payload,
            is_delayed=payload.is_delayed,
        )

    if not dec.matched:
        action = "no_action"
    elif dec.is_historical:
        action = "record_historical_incident (does not trigger active alert)"
    else:
        action = f"create_or_correlate_{spec.severity}_incident"

    return RuleDryRunResult(
        matched=dec.matched,
        in_scope=dec.in_scope,
        field_name=dec.field_name,
        actual_value=dec.actual_value,
        expected_condition=dec.expected_condition,
        reason=dec.reason,
        expected_action=action,
        severity=spec.severity,
        is_historical=dec.is_historical,
    )


@router.get("/{rule_id}/evaluations", response_model=list[RuleEvaluationOut])
async def get_rule_evaluations(
    rule_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[RuleEvaluationOut]:
    rows = (
        await db.execute(
            select(RuleEvaluation, Rule.name)
            .outerjoin(Rule, RuleEvaluation.rule_id == Rule.id)
            .where(
                RuleEvaluation.workspace_id == operator.workspace_id,
                RuleEvaluation.rule_id == rule_id,
            )
            .order_by(desc(RuleEvaluation.evaluated_at))
            .limit(limit)
        )
    ).all()
    outs: list[RuleEvaluationOut] = []
    for ev_row, r_name in rows:
        out = RuleEvaluationOut.model_validate(ev_row)
        out.rule_name = r_name
        outs.append(out)
    return outs
