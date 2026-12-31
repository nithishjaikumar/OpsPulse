"""Pure, deterministic, explainable rules engine.

Shared identically by both the background event worker and the dry-run rule sandbox.
Never executes arbitrary user-provided code or expressions.
"""

from __future__ import annotations

import operator as op
from dataclasses import dataclass
from typing import Any

OPERATOR_FUNCS = {
    "gt": (op.gt, ">"),
    "gte": (op.ge, ">="),
    "lt": (op.lt, "<"),
    "lte": (op.le, "<="),
    "eq": (op.eq, "=="),
    "ne": (op.ne, "!="),
}


@dataclass(frozen=True)
class RuleSpec:
    category: str
    event_type: str | None
    field_path: str | None
    operator: str | None
    threshold_value: float | None
    inactivity_seconds: int | None
    severity: str
    device_scope: str | None
    location_scope: str | None
    is_enabled: bool = True
    version: int = 1
    name: str = ""


@dataclass(frozen=True)
class EvaluationDecision:
    in_scope: bool
    matched: bool
    field_name: str | None
    actual_value: Any
    expected_condition: str
    reason: str
    is_historical: bool = False


def extract_field(payload: dict[str, Any], field_path: str) -> tuple[bool, Any]:
    """Safely extract a dotted field path from a JSON payload dict."""
    current: Any = payload
    for segment in field_path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return False, None
        current = current[segment]
    return True, current


def _check_scope(rule: RuleSpec, device_id: str, location: str | None) -> tuple[bool, str | None]:
    if rule.device_scope and rule.device_scope != device_id:
        return False, f"Device '{device_id}' does not match rule device_scope '{rule.device_scope}'."
    if rule.location_scope and (location or "") != rule.location_scope:
        return False, f"Location '{location}' does not match rule location_scope '{rule.location_scope}'."
    return True, None


def format_condition(rule: RuleSpec) -> str:
    if rule.category == "threshold":
        sym = OPERATOR_FUNCS.get(rule.operator or "", (None, rule.operator or "?"))[1]
        return f"{rule.event_type}.{rule.field_path} {sym} {rule.threshold_value}"
    if rule.category == "event_type":
        return f"event_type == '{rule.event_type}'"
    if rule.category == "inactivity":
        return f"seconds_since_last_contact >= {rule.inactivity_seconds}s"
    return f"unknown category '{rule.category}'"


def evaluate_event_rule(
    rule: RuleSpec,
    *,
    device_id: str,
    location: str | None,
    event_type: str,
    payload: dict[str, Any],
    is_delayed: bool = False,
) -> EvaluationDecision:
    """Evaluate a threshold or event_type rule against an incoming or historical event."""
    expected = format_condition(rule)
    in_scope, scope_reason = _check_scope(rule, device_id, location)
    if not in_scope:
        return EvaluationDecision(
            in_scope=False,
            matched=False,
            field_name=rule.field_path,
            actual_value=None,
            expected_condition=expected,
            reason=scope_reason or "Out of scope.",
            is_historical=is_delayed,
        )

    if rule.category == "inactivity":
        return EvaluationDecision(
            in_scope=False,
            matched=False,
            field_name="seconds_since_last_contact",
            actual_value=None,
            expected_condition=expected,
            reason="Inactivity rules are evaluated by the periodic inactivity monitor, not by incoming events.",
            is_historical=is_delayed,
        )

    if rule.event_type and rule.event_type != event_type:
        return EvaluationDecision(
            in_scope=False,
            matched=False,
            field_name="event_type",
            actual_value=event_type,
            expected_condition=expected,
            reason=f"Event type '{event_type}' does not match rule target '{rule.event_type}'.",
            is_historical=is_delayed,
        )

    if rule.category == "event_type":
        suffix = " (historical delayed event — audit policy applies)" if is_delayed else ""
        return EvaluationDecision(
            in_scope=True,
            matched=True,
            field_name="event_type",
            actual_value=event_type,
            expected_condition=expected,
            reason=f"Event type '{event_type}' matched rule condition{suffix}.",
            is_historical=is_delayed,
        )

    if rule.category == "threshold":
        assert rule.field_path is not None
        assert rule.operator is not None
        assert rule.threshold_value is not None

        found, raw_value = extract_field(payload, rule.field_path)
        if not found:
            return EvaluationDecision(
                in_scope=True,
                matched=False,
                field_name=rule.field_path,
                actual_value=None,
                expected_condition=expected,
                reason=f"Field '{rule.field_path}' is missing from event payload.",
                is_historical=is_delayed,
            )

        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            return EvaluationDecision(
                in_scope=True,
                matched=False,
                field_name=rule.field_path,
                actual_value=raw_value,
                expected_condition=expected,
                reason=f"Field '{rule.field_path}' value '{raw_value}' is not numeric.",
                is_historical=is_delayed,
            )

        fn, sym = OPERATOR_FUNCS[rule.operator]
        num_val = float(raw_value)
        matched = bool(fn(num_val, float(rule.threshold_value)))
        hist_note = " (delayed historical reading)" if is_delayed else ""
        if matched:
            reason = f"{rule.field_path} value {num_val} {sym} {rule.threshold_value} matched{hist_note}."
        else:
            reason = f"{rule.field_path} value {num_val} did not satisfy {sym} {rule.threshold_value}{hist_note}."
        return EvaluationDecision(
            in_scope=True,
            matched=matched,
            field_name=rule.field_path,
            actual_value=num_val,
            expected_condition=expected,
            reason=reason,
            is_historical=is_delayed,
        )

    return EvaluationDecision(
        in_scope=False,
        matched=False,
        field_name=None,
        actual_value=None,
        expected_condition=expected,
        reason=f"Unsupported rule category '{rule.category}'.",
        is_historical=is_delayed,
    )


def evaluate_inactivity_rule(
    rule: RuleSpec,
    *,
    device_id: str,
    location: str | None,
    seconds_since_last_contact: float | None,
    has_ever_connected: bool = True,
) -> EvaluationDecision:
    expected = format_condition(rule)
    in_scope, scope_reason = _check_scope(rule, device_id, location)
    if not in_scope:
        return EvaluationDecision(
            in_scope=False,
            matched=False,
            field_name="seconds_since_last_contact",
            actual_value=seconds_since_last_contact,
            expected_condition=expected,
            reason=scope_reason or "Out of scope.",
        )

    if not has_ever_connected or seconds_since_last_contact is None:
        return EvaluationDecision(
            in_scope=True,
            matched=False,
            field_name="seconds_since_last_contact",
            actual_value=None,
            expected_condition=expected,
            reason="Device has never connected; inactivity rule waits for initial contact (documented policy).",
        )

    threshold = float(rule.inactivity_seconds or 60)
    elapsed = round(float(seconds_since_last_contact), 2)
    matched = elapsed >= threshold
    reason = (
        f"No contact for {elapsed}s (>= {threshold}s threshold)."
        if matched
        else f"Last contact {elapsed}s ago (< {threshold}s threshold)."
    )
    return EvaluationDecision(
        in_scope=True,
        matched=matched,
        field_name="seconds_since_last_contact",
        actual_value=elapsed,
        expected_condition=expected,
        reason=reason,
    )
