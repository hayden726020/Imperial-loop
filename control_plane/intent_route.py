"""P3-S2 Trigger fast/slow orchestration and anti-misdispatch (§2).

The deterministic fast path reuses :func:`control_plane.intent.classify_intent`
with zero model/network calls. A slow path is only consulted when the fast path
returns ``clarification`` and an explicit policy allows it; it may only return
a candidate ``(kind, params, confidence, reason_code)``. Any usable candidate is
fed back through :func:`control_plane.intent.submit_decision`, the exact same
authorization / idempotency / anti-misdispatch gate the fast path uses, so a
slow path can never grant permission or write state directly. Failure, timeout,
absence or low confidence falls back to ``clarification_required`` with an
audit trail instead of guessing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .intent import (
    IntentDecision,
    _audit_intent,
    _authorize_project,
    classify_intent,
    normalize_intent_text,
    submit_decision,
)
from .service import ActorContext, LedgerService

SLOW_PATH_KINDS: tuple[str, ...] = ("command", "query", "discussion")
_QUERY_SCOPES = (None, "none", "list", "empty", "detail")
_COMMAND_PARAMS = frozenset({"title", "goal", "acceptance", "constraints"})
_QUERY_PARAMS = frozenset({"query_scope", "object_ids"})


@dataclass(frozen=True)
class SlowPathCandidate:
    kind: str
    params: dict = field(default_factory=dict)
    confidence: float = 0.0
    reason_code: str = "slow_path"

    def __post_init__(self) -> None:
        if not isinstance(self.params, dict):
            raise TypeError("params must be a dict")


class SlowPathTimeout(RuntimeError):
    """A slow path exceeded its bounded budget."""


class SlowPathUnavailable(RuntimeError):
    """No slow path provider is usable."""


@dataclass(frozen=True)
class IntentRoutePolicy:
    allow_slow_path: bool = False
    min_confidence: float = 0.6


@dataclass(frozen=True)
class IntentRouteResult:
    route: str
    decision: IntentDecision
    used_slow_path: bool = False
    reason_code: str | None = None
    candidate: SlowPathCandidate | None = None


def _candidate_decision(candidate: SlowPathCandidate) -> IntentDecision:
    """Turn a candidate into an :class:`IntentDecision` under a strict
    whitelist; unknown params (e.g. a forged ``actor_type``) are rejected so a
    slow path cannot smuggle privilege or bypass the anti-misdispatch gate."""
    if candidate.kind == "command":
        params = candidate.params
        if set(params) - _COMMAND_PARAMS:
            raise ValueError("unexpected command params")
        title = params.get("title")
        goal = params.get("goal")
        acceptance = params.get("acceptance")
        constraints = params.get("constraints", [])
        if not isinstance(title, str) or not title.strip():
            raise ValueError("title is required")
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("goal is required")
        if (not isinstance(acceptance, (list, tuple)) or not acceptance
                or any(not isinstance(item, str) or not item.strip()
                       for item in acceptance)):
            raise ValueError("acceptance is required")
        if (not isinstance(constraints, (list, tuple))
                or any(not isinstance(item, str) or not item.strip()
                       for item in constraints)):
            raise ValueError("constraints is invalid")
        return IntentDecision(
            "command", candidate.reason_code or "slow_path_command",
            title=title, goal=goal, acceptance=tuple(acceptance),
            constraints=tuple(constraints))
    if candidate.kind == "query":
        params = candidate.params
        if set(params) - _QUERY_PARAMS:
            raise ValueError("unexpected query params")
        scope = params.get("query_scope")
        object_ids = params.get("object_ids", ())
        if scope not in _QUERY_SCOPES:
            raise ValueError("query_scope is invalid")
        if (not isinstance(object_ids, (list, tuple))
                or any(not isinstance(item, str) or not item.strip()
                       for item in object_ids)):
            raise ValueError("object_ids is invalid")
        if len(object_ids) > 1:
            raise ValueError("multiple object_ids")
        return IntentDecision(
            "query", candidate.reason_code or "slow_path_query",
            object_ids=tuple(object_ids), query_scope=scope)
    if candidate.kind == "discussion":
        if candidate.params:
            raise ValueError("discussion takes no params")
        return IntentDecision(
            "discussion", candidate.reason_code or "slow_path_discussion")
    raise ValueError("kind is not a slow-path candidate")


def orchestrate_intent(text: str, *, slow_path: Any = None,
                       policy: IntentRoutePolicy | None = None) -> IntentRouteResult:
    """Decide whether the fast path settles the intent or a slow path may be
    consulted. This function performs no dispatch and writes nothing."""
    decision = classify_intent(text)
    if decision.kind != "clarification":
        return IntentRouteResult("fast", decision, False, decision.reason_code)
    policy = policy or IntentRoutePolicy()
    if not policy.allow_slow_path:
        return IntentRouteResult("fast", decision, False, decision.reason_code)
    if slow_path is None:
        return IntentRouteResult(
            "clarification_required", decision, False, "slow_path_unavailable")
    if not callable(getattr(slow_path, "propose", None)):
        return IntentRouteResult(
            "clarification_required", decision, False, "slow_path_invalid")
    try:
        candidate = slow_path.propose(text)
    except SlowPathTimeout:
        return IntentRouteResult(
            "clarification_required", decision, True, "slow_path_timeout")
    except Exception:  # noqa: BLE001 - slow path must never break routing
        return IntentRouteResult(
            "clarification_required", decision, True, "slow_path_unavailable")
    if candidate is None:
        return IntentRouteResult(
            "clarification_required", decision, True, "slow_path_unavailable")
    if not isinstance(candidate, SlowPathCandidate):
        return IntentRouteResult(
            "clarification_required", decision, True, "slow_path_invalid")
    confidence = candidate.confidence
    if (not isinstance(confidence, (int, float))
            or confidence < policy.min_confidence):
        return IntentRouteResult(
            "clarification_required", decision, True, "slow_path_low_confidence")
    try:
        resolved = _candidate_decision(candidate)
    except (TypeError, ValueError):
        return IntentRouteResult(
            "clarification_required", decision, True, "slow_path_invalid")
    return IntentRouteResult(
        "slow_candidate", resolved, True,
        candidate.reason_code or resolved.reason_code, candidate)


class IntentRoutingService:
    """Static, injectable orchestration entry over ``LedgerService``."""

    def __init__(self, ledger: LedgerService, *,
                 slow_path: Any = None,
                 policy: IntentRoutePolicy | None = None) -> None:
        self.ledger = ledger
        self.slow_path = slow_path
        self.policy = policy or IntentRoutePolicy()

    def submit(self, actor: ActorContext, project_id: str, intent_text: str,
               idempotency_key: str | None) -> tuple[int, dict]:
        normalized = normalize_intent_text(intent_text)
        decision = classify_intent(intent_text)
        if decision.kind != "clarification" or not self.policy.allow_slow_path:
            return submit_decision(
                self.ledger, actor, project_id, decision,
                idempotency_key, normalized)
        denied = _authorize_project(self.ledger, actor, project_id)
        if denied is not None:
            return denied
        result = orchestrate_intent(
            intent_text, slow_path=self.slow_path, policy=self.policy)
        if result.route == "slow_candidate":
            outcome = submit_decision(
                self.ledger, actor, project_id, result.decision,
                idempotency_key, normalized)
            if outcome[0] < 400:
                self._audit_slow(
                    actor, project_id, result, normalized, accepted=True)
            return outcome
        if result.route == "fast":
            return submit_decision(
                self.ledger, actor, project_id, result.decision,
                idempotency_key, normalized)
        self._audit_slow(actor, project_id, result, normalized, accepted=False)
        return 200, {
            "classification": "ambiguity",
            "status": "clarification_required",
            "task": None, "revision": None, "dispatch": False,
            "read_objects": [], "items": [],
            "reason_code": result.reason_code,
            "code": "clarification_required",
        }

    def _audit_slow(self, actor: ActorContext, project_id: str,
                    result: IntentRouteResult, normalized: str, *,
                    accepted: bool) -> None:
        extra = {
            "slow_path_used": result.used_slow_path,
            "slow_path_reason": result.reason_code,
        }
        if result.candidate is not None:
            extra["slow_path_confidence"] = result.candidate.confidence
            extra["slow_path_candidate_kind"] = result.candidate.kind
        _audit_intent(
            self.ledger, actor, project_id, result.decision,
            "slow_path_candidate" if accepted else "clarification_required",
            normalized,
            action=("intent.slow_path.accepted" if accepted
                    else "intent.slow_path.fallback"),
            extra_payload=extra,
        )
