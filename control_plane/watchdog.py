"""Phase 5 P5-S4：独立 Watchdog、确定性恢复、副作用核验与跨节点接力。

承载契约 §2.4 / §4 / §5.3 / §6 的 6 个服务入口。所有组合写事务均复用
``service.py`` / ``memory.py`` 中接受外部 ``session`` 且内部不 ``begin()`` 的
事务内 helper，严禁在已开启写事务中调用自带事务的外层公开入口。标准 Python
模块，不新增 ``Protocol`` / ``ABC``；不持有执行权限，检测只读事实源。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import func, select, text, update

from .events import EventRuntimeService, _AsyncReject
from .models import (
    AgentInstance,
    AgentProfile,
    AgentSession,
    AsyncToolCall,
    AuditEvent,
    BudgetPool,
    BudgetReservation,
    ExecutionLease,
    IdempotencyKey,
    MemoryArtifact,
    NodeLifecycleState,
    Project,
    ProjectMembership,
    SessionCheckpoint,
    SessionContextState,
    SessionHandoffPacket,
    SideEffectCheck,
    Task,
    TaskBudgetEnvelope,
    TaskMandate,
    UnownedClaimQueue,
    WatchdogFinding,
    Worker,
    WorkerInstance,
)
from .service import (
    AGENT_INSTANCE_TERMINAL_STATUSES,
    SUPREME,
    WORKER,
    DomainError,
    new_id,
    now,
    payload_hash,
    recheck_bound_mandates,
    verify_mandate_chain,
)
from .autonomy import _normalize_sweep_now, _require_key, _restricted_task
from .memory import (
    _AsyncMandateRejected,
    _ensure_context_state,
    _handoff_view,
    _looks_secret,
    _validate_handoff_packet,
    _audit_handoff_secret_rejected,
)

HEARTBEAT_TIMEOUT_SECONDS = 15
NO_PROGRESS_TIMEOUT_SECONDS = 300
DEFAULT_MAX_RETRIES = 3
FINDING_KINDS = (
    "heartbeat_lost",
    "resource_exceeded",
    "lease_timeout",
    "repeated_call",
    "no_progress",
    "external_side_effect_unknown",
    "mandate_invalid",
)
RECOVER_ACTIONS = frozenset({"retry", "stop", "relay", "block"})
_ACTIVE_INSTANCE_STATUSES = frozenset(
    {"created", "starting", "running", "idle", "paused"}
)
_TERMINAL_CALL_STATUSES = ("completed", "failed", "cancelled")


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _finding_view(row: WatchdogFinding) -> dict:
    return {
        "finding_id": row.finding_id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "agent_instance_id": row.agent_instance_id,
        "session_id": row.session_id,
        "async_tool_call_id": row.async_tool_call_id,
        "target_key": row.target_key,
        "finding_kind": row.finding_kind,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "max_retries": row.max_retries,
        "last_error_code": row.last_error_code,
        "blocked_reason": row.blocked_reason,
        "evidence_ref": row.evidence_ref,
        "evidence_sha256": row.evidence_sha256,
        "semantic_diagnosis_ref": row.semantic_diagnosis_ref,
        "detected_at": row.detected_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _side_effect_view(row: SideEffectCheck) -> dict:
    return {
        "check_id": row.check_id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "async_tool_call_id": row.async_tool_call_id,
        "agent_instance_id": row.agent_instance_id,
        "check_kind": row.check_kind,
        "expected_state": row.expected_state,
        "observed_state": row.observed_state,
        "verdict": row.verdict,
        "evidence_ref": row.evidence_ref,
        "evidence_sha256": row.evidence_sha256,
        "checked_by": row.checked_by,
        "checked_at": row.checked_at,
    }


def _require_sha(value: str, field: str = "evidence_sha256") -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(ch not in "0123456789abcdef" for ch in value)
    ):
        raise DomainError(
            "validation_error", f"{field} must be 64 lowercase hex", 422)
    return value


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DomainError("validation_error", f"{field} is required", 422)
    return value.strip()


def _json_list(value) -> list:
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _idempotent_lookup(session, scope: str, key: str, payload: dict):
    existing = session.execute(
        select(IdempotencyKey).where(
            IdempotencyKey.scope == scope, IdempotencyKey.key == key
        )
    ).scalar_one_or_none()
    if existing is None:
        return None
    if existing.request_hash != payload_hash(payload):
        raise DomainError(
            "idempotency_conflict",
            "the same idempotency key was used with a different payload",
            409,
        )
    result = json.loads(existing.response_json)
    result["deduped"] = True
    return result


def _idempotent_store(session, scope, key, payload, result) -> None:
    session.add(
        IdempotencyKey(
            scope=scope,
            key=key,
            request_hash=payload_hash(payload),
            response_status=200,
            response_json=json.dumps(result, ensure_ascii=False),
            created_at=now(),
        )
    )


def _idempotent(session, scope, key, payload, action):
    existing = session.execute(
        select(IdempotencyKey).where(
            IdempotencyKey.scope == scope, IdempotencyKey.key == key
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_hash != payload_hash(payload):
            raise DomainError(
                "idempotency_conflict",
                "the same idempotency key was used with a different payload",
                409,
            )
        result = json.loads(existing.response_json)
        result["deduped"] = True
        return result
    result = action()
    _idempotent_store(session, scope, key, payload, result)
    return result


def _audit(service, session, actor, action, finding, payload=None):
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action=action,
        object_type="watchdog_finding",
        object_id=finding.finding_id,
        project_id=finding.project_id,
        payload=payload or {},
    )


def _membership(session, actor, project_id: str):
    if actor.actor_type == SUPREME:
        return None
    return session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()


def _finding_restricted(session, row: WatchdogFinding) -> bool:
    if row.task_id and _restricted_task(session, row.task_id):
        return True
    session_ids: set[str] = set()
    call = (
        session.get(AsyncToolCall, row.async_tool_call_id)
        if row.async_tool_call_id else None)
    if call is not None:
        if call.task_id and _restricted_task(session, call.task_id):
            return True
        if call.session_id:
            session_ids.add(call.session_id)
    if row.session_id:
        session_ids.add(row.session_id)
    if row.agent_instance_id:
        instance = session.get(AgentInstance, row.agent_instance_id)
        if instance is not None and instance.current_session_id:
            session_ids.add(instance.current_session_id)
        for session_id in session.execute(
            select(AgentSession.id).where(
                AgentSession.agent_instance_id == row.agent_instance_id)
        ).scalars().all():
            session_ids.add(session_id)
    if session_ids:
        hit = session.execute(
            select(MemoryArtifact.artifact_id)
            .where(
                MemoryArtifact.session_id.in_(session_ids),
                MemoryArtifact.visibility_scope == "restricted_test",
            )
            .limit(1)
        ).first()
        if hit is not None:
            return True
    return False


def _load_finding(service, session, actor, finding_id: str) -> WatchdogFinding:
    row = session.get(WatchdogFinding, finding_id)
    if row is None:
        raise DomainError(
            "watchdog_finding_not_found", "watchdog finding not found", 404)
    if _membership(session, actor, row.project_id) is None and (
            actor.actor_type != SUPREME):
        raise DomainError(
            "watchdog_finding_not_found", "watchdog finding not found", 404)
    if actor.actor_type == WORKER and _finding_restricted(session, row):
        raise DomainError(
            "watchdog_finding_not_found", "watchdog finding not found", 404)
    return row


def _mandate_chain_valid(session, mandate: TaskMandate,
                         now_iso: str) -> bool:
    cursor: TaskMandate | None = mandate
    seen: set[str] = set()
    while cursor is not None:
        if cursor.id in seen:
            return False
        seen.add(cursor.id)
        if cursor.status != "active" or _is_expired(cursor, now_iso):
            return False
        if cursor.parent_mandate_id is None:
            return cursor.id == mandate.root_mandate_id
        cursor = session.get(TaskMandate, cursor.parent_mandate_id)
    return False


def _mandate_status(session, mandate_id: str | None, now_iso: str) -> str | None:
    if not mandate_id:
        return None
    mandate = session.get(TaskMandate, mandate_id)
    if mandate is None:
        return "missing"
    if mandate.status != "active" or _is_expired(mandate, now_iso):
        return "invalid"
    if not _mandate_chain_valid(session, mandate, now_iso):
        return "invalid"
    return "valid"


def _is_expired(mandate: TaskMandate, now_iso: str) -> bool:
    expires = _parse_time(mandate.expires_at)
    ts = _parse_time(now_iso)
    return expires is not None and ts is not None and expires <= ts


def _candidate(
    kind: str,
    target_key: str,
    *,
    task_id: str | None = None,
    agent_instance_id: str | None = None,
    session_id: str | None = None,
    async_tool_call_id: str | None = None,
    evidence_ref: str | None = None,
) -> dict:
    return {
        "finding_kind": kind,
        "target_key": target_key,
        "task_id": task_id,
        "agent_instance_id": agent_instance_id,
        "session_id": session_id,
        "async_tool_call_id": async_tool_call_id,
        "evidence_ref": evidence_ref or f"watchdog://{kind}/{target_key}",
    }


def _detect(session, service, project_id: str, now_iso: str, limit: int) -> list[dict]:
    ts = _parse_time(now_iso)
    candidates: list[dict] = []
    instances = session.execute(
        select(AgentInstance).where(
            AgentInstance.project_id == project_id,
            AgentInstance.lifecycle_status.in_(_ACTIVE_INSTANCE_STATUSES),
        )
    ).scalars().all()
    for instance in instances:
        worker = session.get(Worker, instance.node_id)
        daemon = session.get(WorkerInstance, instance.daemon_instance_id)
        mandate_state = _mandate_status(
            session, instance.bound_mandate_id, now_iso)
        if mandate_state in ("invalid", "missing"):
            candidates.append(_candidate(
                "mandate_invalid", f"instance:{instance.id}",
                task_id=instance.bound_task_id,
                agent_instance_id=instance.id,
                session_id=instance.current_session_id,
                evidence_ref=f"mandate://{instance.bound_mandate_id}",
            ))
        heartbeat = _parse_time(
            daemon.last_heartbeat_at if daemon is not None else None)
        if instance.lifecycle_status == "running" and (
            (worker is not None and worker.status == "offline")
            or heartbeat is None
            or (ts - heartbeat).total_seconds() > HEARTBEAT_TIMEOUT_SECONDS
        ):
            candidates.append(_candidate(
                "heartbeat_lost", f"instance:{instance.id}",
                task_id=instance.bound_task_id,
                agent_instance_id=instance.id,
                session_id=instance.current_session_id,
                evidence_ref=f"heartbeat://{instance.daemon_instance_id}",
            ))
        if worker is not None and daemon is not None:
            limits = service._effective_limits(
                worker.resource_limits, daemon.resource_limits)
            if service._limit_violations(daemon.last_metrics, limits):
                candidates.append(_candidate(
                    "resource_exceeded", f"instance:{instance.id}",
                    task_id=instance.bound_task_id,
                    agent_instance_id=instance.id,
                    session_id=instance.current_session_id,
                    evidence_ref=f"metrics://{daemon.instance_id}",
                ))
        if been := session.execute(
            select(ExecutionLease).where(
                ExecutionLease.agent_instance_id == instance.id,
                ExecutionLease.status == "active",
            )
        ).scalars().all():
            for lease in been:
                expires = _parse_time(lease.expires_at)
                if expires is not None and expires <= ts:
                    candidates.append(_candidate(
                        "lease_timeout", f"instance:{instance.id}",
                        task_id=lease.task_id,
                        agent_instance_id=instance.id,
                        session_id=lease.session_id,
                        evidence_ref=f"lease://{lease.lease_id}",
                    ))
    node_ids = {instance.node_id for instance in instances}
    for node_id in sorted(node_ids):
        state = session.get(NodeLifecycleState, node_id)
        if state is None or state.hard_slot_limit is None:
            continue
        occupied = service._occupied_node_slots(session, node_id)
        if occupied > int(state.hard_slot_limit):
            representative = next(
                instance for instance in instances
                if instance.node_id == node_id)
            candidates.append(_candidate(
                "resource_exceeded", f"node:{node_id}",
                task_id=representative.bound_task_id,
                agent_instance_id=representative.id,
                session_id=representative.current_session_id,
                evidence_ref=f"node-slots://{node_id}",
            ))
    tasks = session.execute(
        select(Task).where(
            Task.project_id == project_id,
            Task.lifecycle_status == "running",
        )
    ).scalars().all()
    for task in tasks:
        updated = _parse_time(task.updated_at)
        if updated is not None and (ts - updated).total_seconds() > (
                NO_PROGRESS_TIMEOUT_SECONDS):
            candidates.append(_candidate(
                "no_progress", f"task:{task.id}", task_id=task.id,
                evidence_ref=f"task://{task.id}/updated_at",
            ))
    repeated = session.execute(
        select(
            AsyncToolCall.idempotency_key,
            func.min(AsyncToolCall.call_id),
            func.count(),
        )
        .where(
            AsyncToolCall.project_id == project_id,
            AsyncToolCall.status.in_(_TERMINAL_CALL_STATUSES),
            AsyncToolCall.idempotency_key.isnot(None),
            AsyncToolCall.idempotency_key != "",
        )
        .group_by(AsyncToolCall.idempotency_key)
        .having(func.count() >= 2)
    ).all()
    for _key, call_id, _count in repeated:
        call = session.get(AsyncToolCall, call_id)
        candidates.append(_candidate(
            "repeated_call", f"call:{call_id}",
            task_id=call.task_id if call is not None else None,
            async_tool_call_id=call_id,
            evidence_ref=f"repeat://{call_id}",
        ))
    terminal_rejections = session.execute(
        select(AuditEvent.object_id, AuditEvent.payload)
        .where(
            AuditEvent.project_id == project_id,
            AuditEvent.action == "event.rejected",
            AuditEvent.object_type == "async_tool",
        )
    ).all()
    seen_rejections: set[str] = set()
    for call_id, payload in terminal_rejections:
        if call_id in seen_rejections:
            continue
        reason = (payload or {}).get("reason")
        if reason not in (
                "async_tool_result_stale", "async_tool_cancelled"):
            continue
        call = session.get(AsyncToolCall, call_id)
        if call is not None and call.status not in _TERMINAL_CALL_STATUSES:
            continue
        seen_rejections.add(call_id)
        candidates.append(_candidate(
            "repeated_call", f"call:{call_id}",
            task_id=call.task_id if call is not None else None,
            async_tool_call_id=call_id,
            evidence_ref=f"repeat://{call_id}",
        ))
    pending = session.execute(
        select(AsyncToolCall).where(
            AsyncToolCall.project_id == project_id,
            AsyncToolCall.status.in_(("pending", "running")),
            AsyncToolCall.result_ref.is_(None),
        )
    ).scalars().all()
    for call in pending:
        candidates.append(_candidate(
            "external_side_effect_unknown", f"call:{call.call_id}",
            task_id=call.task_id,
            agent_instance_id=call.agent_instance_id,
            session_id=call.session_id,
            async_tool_call_id=call.call_id,
            evidence_ref=f"side-effect://{call.call_id}",
        ))
    unknown_holds = session.execute(
        select(BudgetReservation).where(
            BudgetReservation.project_id == project_id,
            BudgetReservation.usage_kind == "unknown",
            BudgetReservation.status.in_(("reserved", "conservative_held")),
        )
    ).scalars().all()
    for res in unknown_holds:
        if res.task_id is None:
            continue
        candidates.append(_candidate(
            "external_side_effect_unknown", f"task:{res.task_id}",
            task_id=res.task_id,
            agent_instance_id=res.agent_instance_id,
            session_id=res.session_id,
            evidence_ref=f"budget://{res.id}",
        ))
    unique: dict[tuple[str, str], dict] = {}
    for item in sorted(
            candidates, key=lambda row: (row["target_key"], row["finding_kind"])):
        unique.setdefault((item["target_key"], item["finding_kind"]), item)
    return list(unique.values())[:limit]


def _ensure_finding(session, project_id, candidate, cycle_key) -> WatchdogFinding:
    existing = session.execute(
        select(WatchdogFinding).where(
            WatchdogFinding.project_id == project_id,
            WatchdogFinding.target_key == candidate["target_key"],
            WatchdogFinding.finding_kind == candidate["finding_kind"],
            WatchdogFinding.status.in_(("open", "recovering")),
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    if candidate["finding_kind"] == "external_side_effect_unknown":
        latest = session.execute(
            select(WatchdogFinding).where(
                WatchdogFinding.project_id == project_id,
                WatchdogFinding.target_key == candidate["target_key"],
                WatchdogFinding.finding_kind == candidate["finding_kind"],
                WatchdogFinding.status.in_(("blocked", "recovered")),
            ).order_by(
                WatchdogFinding.updated_at.desc(),
                WatchdogFinding.detected_at.desc(),
                text("rowid DESC"),
            )
        ).scalars().first()
        if latest is not None:
            stored = _stored_snapshot(session, latest.finding_id)
            current = _snapshot_for_parts(
                session,
                project_id,
                candidate["task_id"],
                candidate["async_tool_call_id"],
                candidate["agent_instance_id"],
            )
            if stored is not None and stored == current:
                return latest
    ts = now()
    row = WatchdogFinding(
        finding_id=new_id("WDF"),
        project_id=project_id,
        task_id=candidate["task_id"],
        agent_instance_id=candidate["agent_instance_id"],
        session_id=candidate["session_id"],
        async_tool_call_id=candidate["async_tool_call_id"],
        target_key=candidate["target_key"],
        finding_kind=candidate["finding_kind"],
        status="open",
        attempt_count=0,
        max_retries=DEFAULT_MAX_RETRIES,
        last_error_code=None,
        blocked_reason=None,
        evidence_ref=candidate["evidence_ref"],
        evidence_sha256=None,
        semantic_diagnosis_ref=None,
        idempotency_key=f"{cycle_key}:{candidate['finding_kind']}:{candidate['target_key']}",
        detected_at=ts,
        updated_at=ts,
        version=1,
    )
    session.add(row)
    session.flush()
    return row


def _revoke_leases(session, service, actor, *, instance_id=None, node_id=None, reason):
    scope = [ExecutionLease.status == "active"]
    if instance_id is not None:
        scope.append(ExecutionLease.agent_instance_id == instance_id)
    if node_id is not None:
        scope.append(ExecutionLease.worker_id == node_id)
    leases = session.execute(select(ExecutionLease).where(*scope)).scalars().all()
    for lease in leases:
        service._revoke_lease_in_tx(session, lease, reason=reason, actor=actor)
    return leases


def _set_node_state(session, service, actor, node_id, state, reason):
    current = session.get(NodeLifecycleState, node_id)
    ts = now()
    if current is None:
        current = NodeLifecycleState(
            node_id=node_id, lifecycle_state=state, share_paused=0,
            last_state_reason=reason, updated_at=ts, version=1)
        session.add(current)
    else:
        current.lifecycle_state = state
        current.last_state_reason = reason
        current.updated_at = ts
        current.version += 1
    session.flush()
    return current


def _apply_recovery(session, service, actor, finding) -> tuple[bool, str | None]:
    if finding.finding_kind in ("heartbeat_lost", "lease_timeout"):
        instance = session.get(AgentInstance, finding.agent_instance_id)
        if instance is None:
            return True, None
        if finding.finding_kind == "heartbeat_lost":
            revoked = _revoke_leases(
                session, service, actor, node_id=instance.node_id,
                reason="worker_offline")
            _set_node_state(
                session, service, actor, instance.node_id, "offline",
                "heartbeat_timeout")
            worker = session.get(Worker, instance.node_id)
            if worker is not None and worker.status != "offline":
                worker.status = "offline"
                worker.version += 1
        else:
            revoked = _revoke_leases(
                session, service, actor, instance_id=instance.id,
                reason="lease_expired")
        ts = now()
        old_lease_end_proof = _relay_proof(
            revoked[0] if revoked else None, ts)
        if instance.lifecycle_status not in AGENT_INSTANCE_TERMINAL_STATUSES:
            instance.lifecycle_status = "failed"
            instance.stop_reason = (
                "heartbeat_timeout" if finding.finding_kind == "heartbeat_lost"
                else "lease_timeout")
            instance.updated_at = ts
            instance.version += 1
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="watchdog.deterministic.recovered",
            object_type="agent_instance",
            object_id=instance.id,
            project_id=instance.project_id,
            payload={"kind": finding.finding_kind,
                     "old_lease_end_proof": old_lease_end_proof,
                     "old_lease_end_proofs": [
                         _relay_proof(lease, ts) for lease in revoked]},
        )
        return True, None
    if finding.finding_kind == "resource_exceeded":
        instance = session.get(AgentInstance, finding.agent_instance_id)
        if instance is not None:
            _set_node_state(
                session, service, actor, instance.node_id, "draining",
                "resource_exceeded")
        return True, None
    if finding.finding_kind == "repeated_call":
        return True, None
    if finding.finding_kind == "no_progress":
        task = session.get(Task, finding.task_id)
        if task is not None:
            task.lifecycle_status = "paused"
            task.pause_reason = "watchdog_no_progress"
            task.updated_at = now()
            task.version += 1
        return False, "no_progress_requires_stop"
    if finding.finding_kind == "external_side_effect_unknown":
        return False, "external_side_effect_unknown"
    if finding.finding_kind == "mandate_invalid":
        return False, "mandate_invalid"
    return False, "unsupported_finding_kind"


def _escalate_blocked_task(session, service, actor, finding) -> None:
    if not finding.task_id:
        return
    task = session.get(Task, finding.task_id)
    if (
        task is None
        or task.current_owner_id is not None
        or not task.current_revision_id
    ):
        return
    active = session.execute(
        select(UnownedClaimQueue.id).where(
            UnownedClaimQueue.task_id == task.id,
            UnownedClaimQueue.status.in_(
                ("awaiting_claim", "timed_out_suspended")),
        ).limit(1)
    ).first()
    if active is not None:
        return
    service._escalate_unowned_task_in_tx(
        session,
        actor,
        task.id,
        escalation_reason="task_blocked",
        summary=(
            f"watchdog {finding.finding_kind} blocked unowned task {task.id}"),
        idempotency_key=f"watchdog:{finding.finding_id}",
    )


def _block_finding(session, service, actor, finding, reason, *,
                   code="watchdog_blocked", action="watchdog.finding.blocked",
                   payload=None):
    finding.status = "blocked"
    finding.blocked_reason = reason
    finding.last_error_code = code
    finding.updated_at = now()
    finding.version += 1
    body = {"attempt_count": finding.attempt_count, "reason": reason}
    body.update(payload or {})
    _audit(service, session, actor, action, finding, body)


def _create_no_progress_checkpoint_in_tx(
    session, service, actor, finding
) -> str | None:
    task = session.get(Task, finding.task_id) if finding.task_id else None
    if task is None:
        return None
    sess = (
        session.get(AgentSession, finding.session_id)
        if finding.session_id else None)
    if sess is None:
        sess = session.execute(
            select(AgentSession).where(
                AgentSession.task_id == task.id,
                AgentSession.status == "active",
            ).order_by(
                AgentSession.opened_at.desc(), AgentSession.id.desc()
            )
        ).scalars().first()
    if (
        sess is None
        or sess.project_id != finding.project_id
        or sess.status != "active"
    ):
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="watchdog.no_progress.checkpoint_skipped",
            object_type="watchdog_finding",
            object_id=finding.finding_id,
            project_id=finding.project_id,
            payload={"task_id": task.id, "reason": "no_active_session"},
        )
        return None
    state = _ensure_context_state(session, sess)
    if state.state in ("rotated", "blocked"):
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="watchdog.no_progress.checkpoint_skipped",
            object_type="watchdog_finding",
            object_id=finding.finding_id,
            project_id=finding.project_id,
            payload={"task_id": task.id,
                     "reason": f"context_state_{state.state}"},
        )
        return None
    ts = now()
    checkpoint_ref = f"watchdog-checkpoint://{finding.finding_id}"
    storage_sha = payload_hash({
        "finding_id": finding.finding_id,
        "task_id": task.id,
        "session_id": sess.id,
        "checkpoint_ref": checkpoint_ref,
        "created_at": ts,
    })
    artifact = MemoryArtifact(
        artifact_id=new_id("ART"),
        project_id=sess.project_id,
        task_id=sess.task_id,
        session_id=sess.id,
        event_id=None,
        artifact_kind="checkpoint",
        storage_mode="inline",
        storage_ref=checkpoint_ref,
        storage_sha256=storage_sha,
        raw_preserved=1,
        byte_size=len(checkpoint_ref.encode("utf-8")),
        token_estimate=None,
        measurement_kind="unknown",
        visibility_scope="project_internal",
        retention_class="session",
        ttl_at=None,
        credential_scan="clean",
        idempotency_key=f"watchdog-checkpoint:{finding.finding_id}",
        created_by=actor.actor_id,
        created_at=ts,
        version=1,
    )
    session.add(artifact)
    session.flush()
    last_seq = session.execute(
        select(SessionCheckpoint.checkpoint_seq).where(
            SessionCheckpoint.session_id == sess.id,
        ).order_by(
            SessionCheckpoint.checkpoint_seq.desc()
        ).limit(1)
    ).scalar_one_or_none()
    checkpoint = SessionCheckpoint(
        checkpoint_id=new_id("CP"),
        project_id=sess.project_id,
        session_id=sess.id,
        artifact_id=artifact.artifact_id,
        checkpoint_seq=(last_seq or 0) + 1,
        idempotency_key=f"watchdog-no-progress:{finding.finding_id}",
        created_by=actor.actor_id,
        created_at=ts,
        version=1,
    )
    session.add(checkpoint)
    session.flush()
    refreshed = session.execute(
        update(SessionContextState)
        .where(
            SessionContextState.session_id == sess.id,
            SessionContextState.version == state.version,
        )
        .values(
            last_checkpoint_id=checkpoint.checkpoint_id,
            updated_at=ts,
            version=state.version + 1,
        )
    )
    if refreshed.rowcount != 1:
        raise DomainError(
            "session_context_stale",
            "session context state was updated concurrently", 409)
    session.expire(state)
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action="session.checkpoint.created",
        object_type="session_checkpoint",
        object_id=checkpoint.checkpoint_id,
        project_id=sess.project_id,
        payload={
            "session_id": sess.id,
            "checkpoint_seq": checkpoint.checkpoint_seq,
            "source": "watchdog_no_progress",
        },
    )
    return checkpoint.checkpoint_id


def _apply_verified_side_effect(session, service, actor, finding, check):
    ts = now()
    released, freed = _release_held_slots(
        session, service, task_id=finding.task_id,
        agent_instance_id=finding.agent_instance_id,
        async_tool_call_id=finding.async_tool_call_id)
    settled: dict = {}
    if finding.agent_instance_id:
        settled = service._settle_reservations_in_tx(
            session,
            instance_id=finding.agent_instance_id,
            revoked_lease_ids=[],
            actor=actor,
        )
    converged = None
    if check.verdict == "safe_to_retry":
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="watchdog.retry_executed",
            object_type="watchdog_finding",
            object_id=finding.finding_id,
            project_id=finding.project_id,
            payload={
                "attempt_count": finding.attempt_count + 1,
                "check_id": check.check_id,
                "released_reservation_ids": released,
                "settled": settled,
            },
        )
    else:
        call = (
            session.get(AsyncToolCall, finding.async_tool_call_id)
            if finding.async_tool_call_id else None)
        if call is not None and call.status in ("pending", "running"):
            call.status = "completed"
            call.result_ref = check.evidence_ref
            call.result_sha256 = check.evidence_sha256
            call.updated_at = ts
            call.version += 1
            converged = call.call_id
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="watchdog.side_effect.converged",
                object_type="async_tool_call",
                object_id=call.call_id,
                project_id=finding.project_id,
                payload={
                    "call_id": call.call_id,
                    "result_ref": call.result_ref,
                    "result_sha256": call.result_sha256,
                    "completed_at": ts,
                },
            )
    return {"released": released, "freed": freed, "settled": settled,
            "converged": converged}


def _drive_recovery(session, service, actor, finding) -> None:
    if finding.status in ("recovered", "blocked"):
        return
    if finding.finding_kind == "mandate_invalid":
        _block_finding(session, service, actor, finding, "mandate_invalid")
        _escalate_blocked_task(session, service, actor, finding)
        session.flush()
        return
    if finding.finding_kind == "external_side_effect_unknown":
        check = _latest_check(session, finding)
        snapshot = _side_effect_snapshot(session, finding)
        if check is None:
            session.flush()
            return
        if check.verdict in ("unknown", "unsafe"):
            _block_finding(
                session, service, actor, finding, check.verdict,
                payload={"verdict": check.verdict,
                         "check_id": check.check_id, **snapshot})
            _escalate_blocked_task(session, service, actor, finding)
            session.flush()
            return
        task = (
            session.get(Task, finding.task_id)
            if finding.task_id else None)
        if task is not None and (
            task.cancellation_state in (
                "cancel_requested", "stopping", "terminated")
            or task.lifecycle_status == "cancelled"
        ):
            _block_finding(
                session, service, actor, finding, "task_cancelled",
                payload={
                    "cancellation_state": task.cancellation_state,
                    "lifecycle_status": task.lifecycle_status,
                    **snapshot,
                })
            _escalate_blocked_task(session, service, actor, finding)
            session.flush()
            return
        try:
            recheck_bound_mandates(
                session,
                task_id=finding.task_id,
                session_id=finding.session_id,
                agent_instance_id=finding.agent_instance_id,
            )
        except DomainError as exc:
            if exc.code != "async_mandate_invalid":
                raise
            _block_finding(
                session, service, actor, finding, exc.code,
                payload={"reason": exc.code, **snapshot})
            _escalate_blocked_task(session, service, actor, finding)
            session.flush()
            return
        if finding.attempt_count >= finding.max_retries:
            _block_finding(
                session, service, actor, finding, "retry_limit_reached",
                code="watchdog_retry_exhausted",
                action="watchdog.retry_exhausted",
                payload={"max_retries": finding.max_retries, **snapshot})
            _escalate_blocked_task(session, service, actor, finding)
            session.flush()
            return
        if check.verdict == "safe_to_retry":
            if _retry_authorized(session, finding.finding_id):
                if finding.status == "open":
                    finding.status = "recovering"
                    finding.updated_at = now()
                    finding.version += 1
                session.flush()
                return
            if finding.status == "open":
                finding.status = "recovering"
                finding.updated_at = now()
                finding.version += 1
                session.flush()
            _apply_verified_side_effect(session, service, actor, finding, check)
            finding.attempt_count += 1
            finding.updated_at = now()
            finding.version += 1
            _audit(service, session, actor, "watchdog.finding.recovering",
                   finding,
                   {"attempt_count": finding.attempt_count,
                    "verdict": check.verdict,
                    "check_id": check.check_id, **snapshot})
            session.flush()
            return
        if finding.status == "open":
            finding.status = "recovering"
            finding.updated_at = now()
            finding.version += 1
            session.flush()
        _apply_verified_side_effect(session, service, actor, finding, check)
        finding.status = "recovered"
        finding.blocked_reason = None
        finding.last_error_code = None
        finding.attempt_count += 1
        finding.updated_at = now()
        finding.version += 1
        _audit(service, session, actor, "watchdog.finding.recovered", finding,
               {"attempt_count": finding.attempt_count,
                "verdict": check.verdict,
                "check_id": check.check_id, **snapshot})
        session.flush()
        return
    if finding.finding_kind == "no_progress" and finding.status == "open":
        checkpoint_id = _create_no_progress_checkpoint_in_tx(
            session, service, actor, finding)
        finding.status = "recovering"
        finding.attempt_count += 1
        finding.updated_at = now()
        finding.version += 1
        _audit(service, session, actor, "watchdog.finding.recovering", finding,
               {"attempt_count": finding.attempt_count,
                "checkpoint_id": checkpoint_id})
        session.flush()
        return
    if finding.attempt_count >= finding.max_retries:
        _block_finding(
            session, service, actor, finding, "retry_limit_reached",
            code="watchdog_retry_exhausted",
            action="watchdog.retry_exhausted",
            payload={"max_retries": finding.max_retries})
        _escalate_blocked_task(session, service, actor, finding)
        session.flush()
        return
    if finding.status == "open":
        finding.status = "recovering"
        finding.updated_at = now()
        finding.version += 1
        session.flush()
    ok, reason = _apply_recovery(session, service, actor, finding)
    finding.attempt_count += 1
    finding.updated_at = now()
    finding.version += 1
    if ok:
        finding.status = "recovered"
        finding.blocked_reason = None
        finding.last_error_code = None
        _audit(service, session, actor, "watchdog.finding.recovered", finding,
               {"attempt_count": finding.attempt_count})
    else:
        finding.status = "blocked"
        finding.blocked_reason = reason or "unrecoverable"
        finding.last_error_code = "watchdog_blocked"
        _audit(service, session, actor, "watchdog.finding.blocked", finding,
               {"attempt_count": finding.attempt_count, "reason": reason})
        _escalate_blocked_task(session, service, actor, finding)
    session.flush()


def _due_nodes(session, project_id: str, now_iso: str) -> list[str]:
    ts = _parse_time(now_iso)
    nodes = session.execute(
        select(NodeLifecycleState).where(
            NodeLifecycleState.lifecycle_state == "draining")
    ).scalars().all()
    due: list[str] = []
    for node in nodes:
        instances = session.execute(
            select(AgentInstance.id).where(
                AgentInstance.node_id == node.node_id,
                AgentInstance.project_id == project_id,
                AgentInstance.lifecycle_status.notin_(
                    AGENT_INSTANCE_TERMINAL_STATUSES),
            )
        ).scalars().all()
        if not instances:
            continue
        audits = session.execute(
            select(AuditEvent)
            .where(
                AuditEvent.action == "autonomy.node.drained",
                AuditEvent.object_type == "node",
                AuditEvent.object_id == node.node_id,
            )
            .order_by(AuditEvent.created_at.desc())
        ).scalars().all()
        deadline = None
        for row in audits:
            payload = row.payload or {}
            if payload.get("drain_deadline_at"):
                deadline = _parse_time(payload.get("drain_deadline_at"))
                break
        if deadline is not None and deadline <= ts:
            due.append(node.node_id)
    return sorted(due)


def _latest_process_receipt(session, project_id, task_id, instance_id):
    if instance_id is None:
        scope = SideEffectCheck.agent_instance_id.is_(None)
    else:
        scope = SideEffectCheck.agent_instance_id == instance_id
    return session.execute(
        select(SideEffectCheck)
        .where(
            SideEffectCheck.project_id == project_id,
            SideEffectCheck.task_id == task_id,
            SideEffectCheck.check_kind == "process_terminated",
            scope,
        )
        .order_by(
            SideEffectCheck.checked_at.desc(),
            SideEffectCheck.check_id.desc(),
        )
        .limit(1)
    ).scalars().first()


def _revoke_instance_leases(session, service, actor, instance_id, reason):
    leases = session.execute(
        select(ExecutionLease).where(
            ExecutionLease.agent_instance_id == instance_id,
            ExecutionLease.status == "active",
        )
    ).scalars().all()
    for lease in leases:
        service._revoke_lease_in_tx(session, lease, reason=reason, actor=actor)
    return [lease.lease_id for lease in leases]


def _cancel_instance_calls(session, service, actor, instance, reason) -> None:
    calls = session.execute(
        select(AsyncToolCall).where(
            AsyncToolCall.agent_instance_id == instance.id,
            AsyncToolCall.status.in_(("pending", "running")),
        )
    ).scalars().all()
    runtime = EventRuntimeService(service.database)
    for call in calls:
        try:
            runtime._cancel_async_row(
                session, actor, call, reason, None,
                f"watchdog-drain:{call.call_id}")
        except _AsyncReject:
            continue


def _advance_drains(service, actor, project_id: str, now_iso: str) -> list[str]:
    advanced: list[str] = []
    with service.database.session() as session:
        due = _due_nodes(session, project_id, now_iso)
    for node_id in due:
        with service._immediate_write_session() as session:
            state = session.get(NodeLifecycleState, node_id)
            if state is None or state.lifecycle_state != "draining":
                continue
            instances = session.execute(
                select(AgentInstance).where(
                    AgentInstance.node_id == node_id,
                    AgentInstance.project_id == project_id,
                    AgentInstance.lifecycle_status.notin_(
                        AGENT_INSTANCE_TERMINAL_STATUSES),
                )
            ).scalars().all()
            if not instances:
                continue
            ts = now()
            touched_task_ids: list[str] = []
            advanced_states: set[str] = set()
            task_states: dict[str, str] = {}
            newly_stopping_tasks: set[str] = set()
            instances_by_task: dict[str, list] = {}
            for instance in instances:
                if instance.bound_task_id:
                    instances_by_task.setdefault(
                        instance.bound_task_id, []).append(instance)
            receipt_ok: dict[str, bool] = {}
            for task_id, task_instances in instances_by_task.items():
                task = session.get(Task, task_id)
                if task is None or task.cancellation_state != "stopping":
                    continue
                receipt_ok[task_id] = all(
                    (receipt := _latest_process_receipt(
                        session, project_id, task_id, item.id)) is not None
                    and receipt.verdict in (
                        "safe_to_retry", "already_applied")
                    for item in task_instances
                )
            for instance in instances:
                task = (
                    session.get(Task, instance.bound_task_id)
                    if instance.bound_task_id is not None else None)
                if task is not None:
                    if task.id not in touched_task_ids:
                        touched_task_ids.append(task.id)
                    current = task_states.get(task.id)
                    if current is None:
                        if task.cancellation_state == "terminated":
                            current = "terminated"
                        elif task.cancellation_state == "stopping":
                            if receipt_ok.get(task.id):
                                task.cancellation_state = "terminated"
                                task.cancel_terminated_at = ts
                                task.lifecycle_status = "paused"
                                task.pause_reason = "drain_timeout"
                                task.updated_at = ts
                                task.version += 1
                                current = "terminated"
                                advanced_states.add("terminated")
                            else:
                                current = "stopping"
                        elif task.cancellation_state == "cancel_requested":
                            task.cancellation_state = "stopping"
                            task.updated_at = ts
                            task.version += 1
                            current = "stopping"
                            advanced_states.add("stopping")
                            newly_stopping_tasks.add(task.id)
                        else:
                            if not task.cancel_requested_at:
                                task.cancel_requested_at = ts
                            task.cancellation_state = "cancel_requested"
                            task.updated_at = ts
                            task.version += 1
                            current = "cancel_requested"
                            advanced_states.add("cancel_requested")
                        task_states[task.id] = current
                else:
                    current = "stopping"
                if current == "cancel_requested":
                    continue
                if (
                    current == "stopping"
                    and task is not None
                    and task.id not in newly_stopping_tasks
                ):
                    continue
                if (
                    current == "stopping"
                    and task is None
                    and instance.lifecycle_status == "paused"
                ):
                    continue
                revoked_ids = _revoke_instance_leases(
                    session, service, actor, instance.id, "task_transition")
                if current == "terminated":
                    service._settle_reservations_in_tx(
                        session,
                        instance_id=instance.id,
                        revoked_lease_ids=revoked_ids,
                        actor=actor,
                    )
                    if instance.lifecycle_status not in (
                            AGENT_INSTANCE_TERMINAL_STATUSES):
                        instance.lifecycle_status = "stopped"
                        instance.stop_reason = "drain_timeout"
                        instance.updated_at = ts
                        instance.version += 1
                else:
                    _cancel_instance_calls(
                        session, service, actor, instance, "drain_timeout")
                    if instance.lifecycle_status not in (
                            AGENT_INSTANCE_TERMINAL_STATUSES):
                        instance.lifecycle_status = "paused"
                        instance.stop_reason = "drain_timeout"
                        instance.updated_at = ts
                        instance.version += 1
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="autonomy.node.drain_expired",
                object_type="node",
                object_id=node_id,
                project_id=project_id,
                payload={
                    "cancellation_states": sorted(advanced_states),
                    "task_ids": touched_task_ids,
                    "instance_count": len(instances),
                },
            )
            session.flush()
        advanced.append(node_id)
    return advanced


def _reconcile_recovering_no_progress(
    session, service, actor, project_id, now_iso
) -> list[dict]:
    ts = _parse_time(now_iso)
    rows = session.execute(
        select(WatchdogFinding).where(
            WatchdogFinding.project_id == project_id,
            WatchdogFinding.finding_kind == "no_progress",
            WatchdogFinding.status == "recovering",
        )
    ).scalars().all()
    recovered: list[dict] = []
    for row in rows:
        task = session.get(Task, row.task_id) if row.task_id else None
        progressed = task is None
        if task is not None:
            updated = _parse_time(task.updated_at)
            if task.lifecycle_status != "running":
                progressed = True
            elif (
                ts is not None
                and updated is not None
                and (ts - updated).total_seconds()
                <= NO_PROGRESS_TIMEOUT_SECONDS
            ):
                progressed = True
            else:
                check_ts = _parse_time(row.updated_at)
                if (
                    updated is not None
                    and check_ts is not None
                    and updated > check_ts
                ):
                    progressed = True
        if not progressed:
            continue
        changed = session.execute(
            update(WatchdogFinding)
            .where(
                WatchdogFinding.finding_id == row.finding_id,
                WatchdogFinding.version == row.version,
            )
            .values(
                status="recovered",
                blocked_reason=None,
                last_error_code=None,
                updated_at=now(),
                version=row.version + 1,
            )
        )
        if changed.rowcount != 1:
            continue
        session.expire(row)
        row = session.get(WatchdogFinding, row.finding_id)
        _audit(service, session, actor, "watchdog.finding.recovered", row,
               {"reason": "progress_detected"})
        recovered.append(_finding_view(row))
    session.flush()
    return recovered


def _reconcile_recovering_side_effects(
    session, service, actor, project_id
) -> list[dict]:
    rows = session.execute(
        select(WatchdogFinding).where(
            WatchdogFinding.project_id == project_id,
            WatchdogFinding.finding_kind == "external_side_effect_unknown",
            WatchdogFinding.status == "recovering",
        )
    ).scalars().all()
    results: list[dict] = []
    for row in rows:
        if row.async_tool_call_id:
            call = session.get(AsyncToolCall, row.async_tool_call_id)
            predicate_true = (
                call is not None
                and call.status in ("pending", "running")
                and call.result_ref is None
            )
        else:
            predicate_true = False
            if row.task_id:
                predicate_true = session.execute(
                    select(BudgetReservation.id).where(
                        BudgetReservation.task_id == row.task_id,
                        BudgetReservation.usage_kind == "unknown",
                        BudgetReservation.status.in_(
                            ("reserved", "conservative_held")),
                    ).limit(1)
                ).first() is not None
        snapshot = _side_effect_snapshot(session, row)
        authorized_check_id = _authorized_retry_check_id(
            session, row.finding_id)
        if authorized_check_id is not None:
            snapshot = {
                **snapshot,
                "snapshot_check_id": authorized_check_id,
            }
        if predicate_true:
            _block_finding(
                session, service, actor, row, "retry_limit_reached",
                code="watchdog_retry_exhausted",
                action="watchdog.retry_exhausted",
                payload={
                    "check_id": snapshot.get("snapshot_check_id"),
                    **snapshot,
                })
            _escalate_blocked_task(session, service, actor, row)
            session.flush()
            results.append(_finding_view(row))
            continue
        changed = session.execute(
            update(WatchdogFinding)
            .where(
                WatchdogFinding.finding_id == row.finding_id,
                WatchdogFinding.version == row.version,
            )
            .values(
                status="recovered",
                blocked_reason=None,
                last_error_code=None,
                updated_at=now(),
                version=row.version + 1,
            )
        )
        if changed.rowcount != 1:
            continue
        session.expire(row)
        row = session.get(WatchdogFinding, row.finding_id)
        _audit(service, session, actor, "watchdog.finding.recovered", row,
               {"reason": "side_effect_predicate_cleared", **snapshot})
        results.append(_finding_view(row))
    session.flush()
    return results


def run_watchdog_cycle(
    service,
    actor,
    project_id: str,
    *,
    now=None,
    max_findings: int = 50,
    dry_run: bool = False,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.watchdog.run")
    if not isinstance(project_id, str) or not project_id.strip():
        raise DomainError("validation_error", "project_id is required", 422)
    if (
        isinstance(max_findings, bool)
        or not isinstance(max_findings, int)
        or not 1 <= max_findings <= 200
    ):
        raise DomainError(
            "validation_error", "max_findings must be an integer in 1..200", 422)
    if not isinstance(dry_run, bool):
        raise DomainError("validation_error", "dry_run must be a boolean", 422)
    key = _require_key(idempotency_key)
    now_iso = _normalize_sweep_now(now)
    payload = {
        "project_id": project_id,
        "now": None if now is None else now_iso,
        "max_findings": max_findings,
        "dry_run": dry_run,
        "actor_id": actor.actor_id,
    }
    scope = f"watchdog.cycle:{project_id}"
    project_for_audit: str | None = None
    try:
        with service.database.session() as session:
            project = session.get(Project, project_id)
            if project is None:
                raise DomainError("not_found", "project not found", 404)
            if actor.actor_type != SUPREME and _membership(
                    session, actor, project_id) is None:
                raise DomainError("not_found", "project not found", 404)
            service._authorize(
                session, actor, "autonomy.watchdog.run", project_id)
            project_for_audit = project_id
            replay = _idempotent_lookup(session, scope, key, payload)
            if replay is not None and not dry_run:
                return replay
            if dry_run:
                candidates = _detect(
                    session, service, project_id, now_iso, max_findings)
                return {
                    "project_id": project_id,
                    "now": now_iso,
                    "dry_run": True,
                    "detected": len(candidates),
                    "findings": [
                        {
                            "target_key": item["target_key"],
                            "finding_kind": item["finding_kind"],
                            "status": "open",
                            "attempt_count": 0,
                            "max_retries": DEFAULT_MAX_RETRIES,
                        }
                        for item in candidates
                    ],
                    "drain_advanced": [],
                    "deduped": False,
                }
        drain_advanced = _advance_drains(
            service, actor, project_id, now_iso)
        with service._immediate_write_session() as session:
            views = _reconcile_recovering_no_progress(
                session, service, actor, project_id, now_iso)
        with service._immediate_write_session() as session:
            views.extend(_reconcile_recovering_side_effects(
                session, service, actor, project_id))
        with service.database.session() as session:
            candidates = _detect(
                session, service, project_id, now_iso, max_findings)
        for candidate in candidates:
            with service._immediate_write_session() as session:
                finding = _ensure_finding(
                    session, project_id, candidate, key)
                _drive_recovery(session, service, actor, finding)
                session.flush()
                views.append(_finding_view(finding))
        deduped_views: dict[str, dict] = {}
        for item in views:
            deduped_views[item["finding_id"]] = item
        views = list(deduped_views.values())
        result = {
            "project_id": project_id,
            "now": now_iso,
            "dry_run": False,
            "detected": len(candidates),
            "findings": views,
            "drain_advanced": drain_advanced,
            "deduped": False,
        }
        with service.database.session() as session, session.begin():
            _idempotent_store(session, scope, key, payload, result)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="watchdog.cycle",
                object_type="project",
                object_id=project_id,
                project_id=project_id,
                payload={
                    "detected": len(candidates),
                    "drain_advanced": drain_advanced,
                    "findings": [
                        {"finding_id": item["finding_id"],
                         "target_key": item["target_key"],
                         "finding_kind": item["finding_kind"],
                         "status": item["status"]}
                        for item in views
                    ],
                },
            )
        return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.watchdog.cycle", "project", project_id,
            exc.code, project_id=project_for_audit)
        raise


def list_watchdog_findings(
    service,
    actor,
    project_id: str,
    *,
    status: str | None = None,
    finding_kind: str | None = None,
    limit: int = 50,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.watchdog.read")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= 200
    ):
        raise DomainError(
            "validation_error", "limit must be an integer in 1..200", 422)
    if status is not None and status not in (
            "open", "recovering", "recovered", "blocked"):
        raise DomainError("validation_error", "status is invalid", 422)
    if finding_kind is not None and finding_kind not in FINDING_KINDS:
        raise DomainError("validation_error", "finding_kind is invalid", 422)
    try:
        with service.database.session() as session:
            project = session.get(Project, project_id)
            if project is None:
                raise DomainError("not_found", "project not found", 404)
            if actor.actor_type != SUPREME and _membership(
                    session, actor, project_id) is None:
                raise DomainError("not_found", "project not found", 404)
            service._authorize(
                session, actor, "autonomy.watchdog.read", project_id)
            stmt = select(WatchdogFinding).where(
                WatchdogFinding.project_id == project_id)
            if status is not None:
                stmt = stmt.where(WatchdogFinding.status == status)
            if finding_kind is not None:
                stmt = stmt.where(
                    WatchdogFinding.finding_kind == finding_kind)
            stmt = stmt.order_by(
                WatchdogFinding.detected_at.desc(),
                WatchdogFinding.finding_id.desc(),
            )
            if actor.actor_type == WORKER:
                visible: list[WatchdogFinding] = []
                for row in session.execute(stmt).scalars().all():
                    if _finding_restricted(session, row):
                        continue
                    visible.append(row)
                    if len(visible) >= limit:
                        break
                rows = visible
            else:
                rows = session.execute(stmt.limit(limit)).scalars().all()
            return {
                "project_id": project_id,
                "findings": [_finding_view(row) for row in rows],
                "count": len(rows),
            }
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.watchdog.list", "project", project_id, exc.code)
        raise


def get_watchdog_finding(service, actor, finding_id: str) -> dict:
    service._precheck_actor_type(actor, "autonomy.watchdog.read")
    try:
        with service.database.session() as session:
            row = _load_finding(service, session, actor, finding_id)
            service._authorize(
                session, actor, "autonomy.watchdog.read", row.project_id)
            return _finding_view(row)
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.watchdog.get", "watchdog_finding", finding_id,
            exc.code)
        raise


def _latest_check_parts(
    session, project_id, task_id, async_tool_call_id, agent_instance_id
) -> SideEffectCheck | None:
    stmt = select(SideEffectCheck).where(
        SideEffectCheck.project_id == project_id,
        SideEffectCheck.task_id == task_id,
        SideEffectCheck.check_kind.in_(
            ("process_terminated", "remote_state", "ledger_consistency")),
    )
    if async_tool_call_id:
        stmt = stmt.where(
            SideEffectCheck.async_tool_call_id == async_tool_call_id)
    elif agent_instance_id:
        stmt = stmt.where(
            SideEffectCheck.agent_instance_id == agent_instance_id)
    return session.execute(
        stmt.order_by(
            SideEffectCheck.checked_at.desc(),
            SideEffectCheck.check_id.desc(),
        ).limit(1)
    ).scalars().first()


def _latest_check(session, finding) -> SideEffectCheck | None:
    return _latest_check_parts(
        session,
        finding.project_id,
        finding.task_id,
        finding.async_tool_call_id,
        finding.agent_instance_id,
    )


def _snapshot_for_parts(
    session, project_id, task_id, async_tool_call_id, agent_instance_id
) -> dict:
    check = _latest_check_parts(
        session, project_id, task_id,
        async_tool_call_id, agent_instance_id)
    call = (
        session.get(AsyncToolCall, async_tool_call_id)
        if async_tool_call_id else None)
    return {
        "snapshot_check_id": check.check_id if check is not None else None,
        "snapshot_call_status": call.status if call is not None else None,
        "snapshot_result_ref_present": (
            call is not None and call.result_ref is not None),
    }


def _side_effect_snapshot(session, finding) -> dict:
    return _snapshot_for_parts(
        session,
        finding.project_id,
        finding.task_id,
        finding.async_tool_call_id,
        finding.agent_instance_id,
    )


def _stored_snapshot(session, finding_id: str) -> dict | None:
    rows = session.execute(
        select(AuditEvent).where(
            AuditEvent.object_type == "watchdog_finding",
            AuditEvent.object_id == finding_id,
        ).order_by(
            AuditEvent.created_at.desc(),
            text("rowid DESC"),
        )
    ).scalars().all()
    for row in rows:
        payload = row.payload or {}
        if "snapshot_check_id" in payload:
            return {
                "snapshot_check_id": payload.get("snapshot_check_id"),
                "snapshot_call_status": payload.get("snapshot_call_status"),
                "snapshot_result_ref_present": payload.get(
                    "snapshot_result_ref_present"),
            }
    return None


def _authorized_retry_check_id(session, finding_id: str) -> str | None:
    payload = session.execute(
        select(AuditEvent.payload).where(
            AuditEvent.action == "watchdog.retry_executed",
            AuditEvent.object_type == "watchdog_finding",
            AuditEvent.object_id == finding_id,
        ).order_by(
            AuditEvent.created_at.desc(),
            text("rowid DESC"),
        )
    ).scalars().first()
    if not payload:
        return None
    return payload.get("check_id")


def _retry_authorized(session, finding_id: str) -> bool:
    row = session.execute(
        select(AuditEvent.audit_id).where(
            AuditEvent.action == "watchdog.retry_executed",
            AuditEvent.object_type == "watchdog_finding",
            AuditEvent.object_id == finding_id,
        ).limit(1)
    ).first()
    return row is not None


def _block_exhausted(service, actor, finding_id: str) -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        row = session.get(WatchdogFinding, finding_id)
        if row is None:
            return
        if row.status not in ("recovered", "blocked"):
            row.status = "blocked"
            row.blocked_reason = "retry_limit_reached"
            row.last_error_code = "watchdog_retry_exhausted"
            row.updated_at = now()
            row.version += 1
        snapshot = _side_effect_snapshot(session, row)
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="watchdog.retry_exhausted",
            object_type="watchdog_finding",
            object_id=row.finding_id,
            project_id=row.project_id,
            payload={"attempt_count": row.attempt_count,
                     "max_retries": row.max_retries, **snapshot},
        )
        session.flush()


def _persist_watchdog_mandate_rejected(service, actor, project_id, finding_id,
                                       exc: _AsyncMandateRejected) -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="async.mandate.rejected",
            object_type="watchdog_finding",
            object_id=finding_id,
            project_id=project_id,
            payload={
                "code": "async_mandate_invalid",
                "reason": exc.message,
                **(exc.details or {}),
            },
        )


def recover_watchdog_finding(
    service,
    actor,
    finding_id: str,
    *,
    action: str,
    evidence_ref: str,
    evidence_sha256: str,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.watchdog.run")
    if action not in RECOVER_ACTIONS:
        raise DomainError(
            "validation_error",
            "action must be one of retry|stop|relay|block", 422)
    evidence_ref = _require_text(evidence_ref, "evidence_ref")
    _require_sha(evidence_sha256)
    key = _require_key(idempotency_key)
    payload = {
        "finding_id": finding_id,
        "action": action,
        "evidence_ref": evidence_ref,
        "evidence_sha256": evidence_sha256,
        "actor_id": actor.actor_id,
    }
    scope = f"watchdog.recover:{finding_id}"
    project_for_audit: str | None = None
    try:
        with service.database.session() as session:
            row = _load_finding(service, session, actor, finding_id)
            project_for_audit = row.project_id
            service._authorize(
                session, actor, "autonomy.watchdog.run", row.project_id)
            replay = _idempotent_lookup(session, scope, key, payload)
            if replay is not None:
                return replay
            if row.status in ("recovered", "blocked"):
                raise DomainError(
                    "watchdog_finding_stale",
                    "watchdog finding is already terminal", 409)
            if (
                action in ("retry", "relay")
                and row.finding_kind == "mandate_invalid"
            ):
                raise _AsyncMandateRejected(
                    "watchdog finding mandate is invalid",
                    {"finding_kind": row.finding_kind},
                )
            if action in ("retry", "relay") and row.task_id:
                task = session.get(Task, row.task_id)
                if task is not None and (
                    task.cancellation_state in (
                        "cancel_requested", "stopping", "terminated")
                    or task.lifecycle_status == "cancelled"
                ):
                    raise DomainError(
                        "watchdog_recovery_forbidden",
                        "task is cancelled or stopping", 409)
            exhausted = (
                action in ("retry", "relay")
                and row.attempt_count >= row.max_retries
            )
            retry_authorized = (
                action in ("retry", "relay")
                and _retry_authorized(session, finding_id)
            )
        if exhausted:
            _block_exhausted(service, actor, finding_id)
            raise DomainError(
                "watchdog_retry_exhausted",
                "watchdog retry limit has been reached", 409)
        if retry_authorized:
            raise DomainError(
                "watchdog_retry_exhausted",
                "watchdog retry has already been authorized", 409)
        with service._immediate_write_session() as session:
            row = session.get(WatchdogFinding, finding_id)
            if row is None:
                raise DomainError(
                    "watchdog_finding_not_found",
                    "watchdog finding not found", 404)

            def act() -> dict:
                row = session.get(WatchdogFinding, finding_id)
                if row is None:
                    raise DomainError(
                        "watchdog_finding_not_found",
                        "watchdog finding not found", 404)
                if row.status in ("recovered", "blocked"):
                    raise DomainError(
                        "watchdog_finding_stale",
                        "watchdog finding is already terminal", 409)
                if action in ("stop", "block"):
                    updated = session.execute(
                        update(WatchdogFinding)
                        .where(
                            WatchdogFinding.finding_id == row.finding_id,
                            WatchdogFinding.version == row.version,
                        )
                        .values(
                            status="blocked",
                            blocked_reason=evidence_ref,
                            last_error_code="manual_stop",
                            updated_at=now(),
                            version=row.version + 1,
                        )
                    )
                    if updated.rowcount != 1:
                        raise DomainError(
                            "watchdog_finding_stale",
                            "watchdog finding version is stale", 409)
                    session.expire(row)
                    row = session.get(WatchdogFinding, finding_id)
                    snapshot = _side_effect_snapshot(session, row)
                    _audit(service, session, actor, "watchdog.finding.blocked",
                           row, {"action": action, **snapshot})
                    return {"finding": _finding_view(row), "action": action,
                            "side_effect_verdict": None, "deduped": False}
                try:
                    recheck_bound_mandates(
                        session,
                        task_id=row.task_id,
                        session_id=row.session_id,
                        agent_instance_id=row.agent_instance_id,
                    )
                except DomainError as exc:
                    if exc.code == "async_mandate_invalid":
                        raise _AsyncMandateRejected(
                            exc.message, exc.details) from exc
                    raise
                check = _latest_check(session, row)
                verdict = check.verdict if check is not None else None
                if verdict is None:
                    raise DomainError(
                        "side_effect_verification_required",
                        "side effect verification is required before retry", 409)
                if verdict == "unknown":
                    raise DomainError(
                        "side_effect_verification_unknown",
                        "side effect state is unknown", 409)
                if verdict == "unsafe":
                    raise DomainError(
                        "side_effect_unsafe", "side effect state is unsafe", 409)
                if row.attempt_count >= row.max_retries:
                    raise DomainError(
                        "watchdog_retry_exhausted",
                        "watchdog retry limit has been reached", 409)
                if row.status == "open":
                    recovering = session.execute(
                        update(WatchdogFinding)
                        .where(
                            WatchdogFinding.finding_id == row.finding_id,
                            WatchdogFinding.version == row.version,
                        )
                        .values(
                            status="recovering",
                            updated_at=now(),
                            version=row.version + 1,
                        )
                    )
                    if recovering.rowcount != 1:
                        raise DomainError(
                            "watchdog_finding_stale",
                            "watchdog finding version is stale", 409)
                    session.expire(row)
                    row = session.get(WatchdogFinding, finding_id)
                snapshot = _side_effect_snapshot(session, row)
                if verdict == "safe_to_retry":
                    if _retry_authorized(session, row.finding_id):
                        raise DomainError(
                            "watchdog_retry_exhausted",
                            "watchdog retry has already been authorized", 409)
                    _apply_verified_side_effect(
                        session, service, actor, row, check)
                    updated = session.execute(
                        update(WatchdogFinding)
                        .where(
                            WatchdogFinding.finding_id == row.finding_id,
                            WatchdogFinding.version == row.version,
                        )
                        .values(
                            status="recovering",
                            blocked_reason=None,
                            last_error_code=None,
                            attempt_count=row.attempt_count + 1,
                            updated_at=now(),
                            version=row.version + 1,
                        )
                    )
                    if updated.rowcount != 1:
                        raise DomainError(
                            "watchdog_finding_stale",
                            "watchdog finding version is stale", 409)
                    session.expire(row)
                    row = session.get(WatchdogFinding, finding_id)
                    _audit(service, session, actor,
                           "watchdog.finding.recovering", row,
                           {"action": action, "verdict": verdict,
                            "check_id": check.check_id, **snapshot})
                    service._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="watchdog.retry_allowed",
                        object_type="watchdog_finding",
                        object_id=row.finding_id,
                        project_id=row.project_id,
                        payload={"verdict": verdict, "action": action,
                                 "check_id": check.check_id, **snapshot},
                    )
                    return {"finding": _finding_view(row), "action": action,
                            "side_effect_verdict": verdict, "deduped": False}
                _apply_verified_side_effect(
                    session, service, actor, row, check)
                updated = session.execute(
                    update(WatchdogFinding)
                    .where(
                        WatchdogFinding.finding_id == row.finding_id,
                        WatchdogFinding.version == row.version,
                    )
                    .values(
                        status="recovered",
                        blocked_reason=None,
                        last_error_code=None,
                        attempt_count=row.attempt_count + 1,
                        updated_at=now(),
                        version=row.version + 1,
                    )
                )
                if updated.rowcount != 1:
                    raise DomainError(
                        "watchdog_finding_stale",
                        "watchdog finding version is stale", 409)
                session.expire(row)
                row = session.get(WatchdogFinding, finding_id)
                _audit(service, session, actor, "watchdog.finding.recovered",
                       row, {"action": action, "verdict": verdict,
                             **snapshot})
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="watchdog.retry_allowed",
                    object_type="watchdog_finding",
                    object_id=row.finding_id,
                    project_id=row.project_id,
                    payload={"verdict": verdict, "action": action,
                             "check_id": check.check_id, **snapshot},
                )
                return {"finding": _finding_view(row), "action": action,
                        "side_effect_verdict": verdict, "deduped": False}

            return _idempotent(session, scope, key, payload, act)
    except _AsyncMandateRejected as exc:
        _persist_watchdog_mandate_rejected(
            service, actor, project_for_audit or "-", finding_id, exc)
        raise DomainError(
            "async_mandate_invalid", exc.message, 403, details=exc.details)
    except DomainError as exc:
        if project_for_audit is not None and exc.code not in (
                "watchdog_retry_exhausted",):
            service._record_rejection(
                actor, "autonomy.watchdog.recover", "watchdog_finding",
                finding_id, exc.code, project_id=project_for_audit)
        raise


def _release_held_slots(session, service, *, task_id, agent_instance_id,
                        async_tool_call_id=None):
    stmt = select(BudgetReservation).where(
        BudgetReservation.task_id == task_id,
        BudgetReservation.status == "conservative_held",
        BudgetReservation.active_slot_held == 1,
    )
    if agent_instance_id:
        stmt = stmt.where(
            BudgetReservation.agent_instance_id == agent_instance_id)
    else:
        stmt = stmt.where(BudgetReservation.agent_instance_id.is_(None))
    reservations = session.execute(stmt).scalars().all()
    released: list[str] = []
    freed = 0
    ts = now()
    for res in reservations:
        pool = session.get(BudgetPool, res.pool_id)
        envelope = session.get(TaskBudgetEnvelope, res.envelope_id)
        if pool is None or envelope is None:
            continue
        chain = service._lock_budget_chain(session, pool, envelope)
        pool.active_slots_held = max(
            0, pool.active_slots_held - res.reserved_slots)
        pool.version += 1
        pool.updated_at = ts
        for env_row in chain:
            env_row.active_slots_held = max(
                0, env_row.active_slots_held - res.reserved_slots)
            env_row.version += 1
            env_row.updated_at = ts
        res.active_slot_held = 0
        res.version += 1
        res.updated_at = ts
        released.append(res.id)
        freed += res.reserved_slots
    return released, freed


def verify_side_effect_state(
    service,
    actor,
    *,
    task_id: str,
    check_kind: str,
    expected_state: str,
    observed_state: str,
    verdict: str,
    evidence_ref: str,
    evidence_sha256: str,
    async_tool_call_id: str | None = None,
    agent_instance_id: str | None = None,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.side_effect.verify")
    task_id = _require_text(task_id, "task_id")
    if check_kind not in ("process_terminated", "remote_state",
                          "ledger_consistency"):
        raise DomainError("validation_error", "check_kind is invalid", 422)
    expected_state = _require_text(expected_state, "expected_state")
    observed_state = _require_text(observed_state, "observed_state")
    if verdict not in ("safe_to_retry", "already_applied", "unknown", "unsafe"):
        raise DomainError("validation_error", "verdict is invalid", 422)
    evidence_ref = _require_text(evidence_ref, "evidence_ref")
    _require_sha(evidence_sha256)
    key = _require_key(idempotency_key)
    payload = {
        "task_id": task_id,
        "check_kind": check_kind,
        "expected_state": expected_state,
        "observed_state": observed_state,
        "verdict": verdict,
        "evidence_ref": evidence_ref,
        "evidence_sha256": evidence_sha256,
        "async_tool_call_id": async_tool_call_id,
        "agent_instance_id": agent_instance_id,
        "actor_id": actor.actor_id,
    }
    project_for_audit: str | None = None
    try:
        with service.database.session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            if actor.actor_type != SUPREME and _membership(
                    session, actor, task.project_id) is None:
                raise DomainError("not_found", "task not found", 404)
            service._authorize(
                session, actor, "autonomy.side_effect.verify",
                task.project_id)
            project_for_audit = task.project_id
            if agent_instance_id is not None:
                instance = session.get(AgentInstance, agent_instance_id)
                if instance is None or instance.project_id != task.project_id:
                    raise DomainError(
                        "agent_instance_not_found",
                        "agent instance not found", 404)
                if (
                    instance.bound_task_id is not None
                    and instance.bound_task_id != task_id
                ):
                    raise DomainError(
                        "validation_error",
                        "agent_instance_id does not belong to the task", 422)
            if async_tool_call_id is not None:
                call = session.get(AsyncToolCall, async_tool_call_id)
                if call is None or call.project_id != task.project_id:
                    raise DomainError(
                        "validation_error",
                        "async_tool_call_id is invalid", 422)
                if call.task_id is not None and call.task_id != task_id:
                    raise DomainError(
                        "validation_error",
                        "async_tool_call_id does not belong to the task", 422)
            replay = _idempotent_lookup(
                session, f"side_effect.verify:{task.project_id}", key, payload)
            if replay is not None:
                return replay
        with service._immediate_write_session() as session:
            ts = now()

            def act() -> dict:
                check = SideEffectCheck(
                    check_id=new_id("SEC"),
                    project_id=project_for_audit or "-",
                    task_id=task_id,
                    async_tool_call_id=async_tool_call_id,
                    agent_instance_id=agent_instance_id,
                    check_kind=check_kind,
                    expected_state=expected_state,
                    observed_state=observed_state,
                    verdict=verdict,
                    evidence_ref=evidence_ref,
                    evidence_sha256=evidence_sha256,
                    idempotency_key=key,
                    checked_by=actor.actor_id,
                    checked_at=ts,
                )
                session.add(check)
                session.flush()
                released: list[str] = []
                freed = 0
                if check_kind == "process_terminated" and verdict in (
                        "safe_to_retry", "already_applied"):
                    released, freed = _release_held_slots(
                        session, service, task_id=task_id,
                        agent_instance_id=agent_instance_id,
                        async_tool_call_id=async_tool_call_id)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="watchdog.side_effect.verified",
                    object_type="side_effect_check",
                    object_id=check.check_id,
                    project_id=check.project_id,
                    payload={"task_id": task_id,
                             "check_kind": check_kind,
                             "verdict": verdict,
                             "released_reservation_ids": released},
                )
                return {
                    "check": _side_effect_view(check),
                    "released_reservation_ids": released,
                    "freed_slots": freed,
                    "deduped": False,
                }

            return _idempotent(
                session, f"side_effect.verify:{project_for_audit}", key,
                payload, act)
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.side_effect.verify", "task", task_id, exc.code,
            project_id=project_for_audit)
        raise


def _relay_proof(lease: ExecutionLease | None, ts: str) -> dict:
    if lease is None:
        return {"lease_id": None, "status": "absent", "version": None,
                "ended_at": None, "verified_at": ts}
    return {
        "lease_id": lease.lease_id,
        "status": lease.status,
        "version": lease.version,
        "ended_at": (
            lease.released_at or lease.revoked_at or lease.expires_at),
        "verified_at": ts,
    }


class _RelaySecretRejected(Exception):
    """内部信号：交接包命中凭据，退出写锁后独立审计并返 422。"""


def relay_instance(
    service,
    actor,
    instance_id: str,
    *,
    target_node_id: str,
    target_daemon_instance_id: str,
    handoff_packet: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.relay.write")
    target_node_id = _require_text(target_node_id, "target_node_id")
    target_daemon_instance_id = _require_text(
        target_daemon_instance_id, "target_daemon_instance_id")
    _validate_handoff_packet(handoff_packet)
    if "old_lease_end_proof" in handoff_packet:
        raise DomainError(
            "validation_error",
            "handoff_packet.old_lease_end_proof is server-issued", 422)
    key = _require_key(idempotency_key)
    packet_text = json.dumps(
        handoff_packet, ensure_ascii=False, sort_keys=True)
    payload = {
        "instance_id": instance_id,
        "target_node_id": target_node_id,
        "target_daemon_instance_id": target_daemon_instance_id,
        "handoff_packet": handoff_packet,
        "actor_id": actor.actor_id,
    }
    scope = f"autonomy.relay:{instance_id}"
    project_for_audit: str | None = None
    try:
        with service.database.session() as session:
            source = session.get(AgentInstance, instance_id)
            if source is None:
                raise DomainError(
                    "agent_instance_not_found", "agent instance not found", 404)
            if actor.actor_type != SUPREME and _membership(
                    session, actor, source.project_id) is None:
                raise DomainError(
                    "agent_instance_not_found", "agent instance not found", 404)
            service._authorize(
                session, actor, "autonomy.relay.write", source.project_id)
            project_for_audit = source.project_id
            scope = f"autonomy.relay:{source.project_id}"
            replay = _idempotent_lookup(session, scope, key, payload)
            if replay is not None:
                return replay
        with service._immediate_write_session() as session:

            def act() -> dict:
                nonlocal project_for_audit
                source = session.get(AgentInstance, instance_id)
                if source is None:
                    raise DomainError(
                        "agent_instance_not_found",
                        "agent instance not found", 404)
                if actor.actor_type != SUPREME and _membership(
                        session, actor, source.project_id) is None:
                    raise DomainError(
                        "agent_instance_not_found",
                        "agent instance not found", 404)
                service._authorize(
                    session, actor, "autonomy.relay.write", source.project_id)
                project_for_audit = source.project_id
                conflict = session.execute(
                    select(SessionHandoffPacket.handoff_id).where(
                        SessionHandoffPacket.project_id == source.project_id,
                        SessionHandoffPacket.idempotency_key == key,
                    ).limit(1)
                ).first()
                if conflict is not None:
                    raise DomainError(
                        "idempotency_conflict",
                        "the same idempotency key was used for this project",
                        409)
                if _looks_secret(packet_text):
                    raise _RelaySecretRejected()
                target_worker = session.get(Worker, target_node_id)
                if target_worker is None:
                    raise DomainError("node_not_found", "node not found", 404)
                target_daemon = session.get(
                    WorkerInstance, target_daemon_instance_id)
                if (
                    target_daemon is None
                    or target_daemon.worker_id != target_worker.id
                ):
                    raise DomainError(
                        "node_not_found", "target daemon not found", 404)
                if (
                    target_worker.status != "online"
                    or target_daemon.status != "online"
                ):
                    raise DomainError(
                        "node_offline",
                        "target node or daemon is offline", 409)
                state = session.get(NodeLifecycleState, target_worker.id)
                if state is not None:
                    if state.lifecycle_state == "offline":
                        raise DomainError(
                            "node_offline", "target node is offline", 409)
                    if state.lifecycle_state == "draining":
                        raise DomainError(
                            "node_draining", "target node is draining", 409)
                    if int(state.share_paused) == 1:
                        raise DomainError(
                            "node_share_paused", "target node share is paused",
                            409)
                limits = service._effective_limits(
                    target_worker.resource_limits, target_daemon.resource_limits)
                slot_cap = int(limits.get("slots", 0) or 0)
                if state is not None:
                    if state.hard_slot_limit is not None:
                        slot_cap = min(slot_cap, int(state.hard_slot_limit))
                    if state.max_concurrent_slots_override is not None:
                        slot_cap = min(
                            slot_cap,
                            int(state.max_concurrent_slots_override))
                occupied = service._occupied_node_slots(
                    session, target_worker.id)
                if slot_cap < 1 or occupied >= slot_cap:
                    raise DomainError(
                        "resource_slot_exceeded",
                        "target node physical execution slots exhausted", 409)
                profile = session.get(AgentProfile, source.profile_id)
                required_caps = set()
                if profile is not None:
                    required_caps = set(profile.allowed_tools or []) | set(
                        profile.allowed_executors or [])
                worker_caps = set(_json_list(target_worker.capabilities))
                daemon_caps = set(_json_list(target_daemon.capabilities))
                if worker_caps and daemon_caps:
                    available_caps: set[str] | None = worker_caps & daemon_caps
                elif worker_caps or daemon_caps:
                    available_caps = worker_caps | daemon_caps
                else:
                    available_caps = None
                if (
                    available_caps is not None
                    and required_caps - available_caps
                ):
                    raise DomainError(
                        "capability_admission_denied",
                        "target node capability evidence does not cover the "
                        "profile", 403)
                if source.lifecycle_status not in ("running", "idle"):
                    raise DomainError(
                        "agent_instance_not_active",
                        "source agent instance is not running/idle", 409)
                old_sess = session.get(AgentSession, source.current_session_id)
                if (
                    old_sess is None
                    or old_sess.agent_instance_id != source.id
                    or old_sess.status != "active"
                ):
                    raise DomainError(
                        "session_rotation_conflict",
                        "source session is not active", 409)
                task = (
                    session.get(Task, source.bound_task_id)
                    if source.bound_task_id is not None else None)
                verified = service._verify_active_mandate(
                    session, source.bound_mandate_id,
                    project_id=source.project_id,
                    task=task,
                    profile_id=source.profile_id,
                    executor_kind=old_sess.executor_kind,
                )
                verify_mandate_chain(session, verified)
                active_lease = session.execute(
                    select(ExecutionLease).where(
                        ExecutionLease.agent_instance_id == source.id,
                        ExecutionLease.status == "active",
                    )
                ).scalars().first()
                ts = now()
                if active_lease is not None:
                    service._revoke_lease_in_tx(
                        session, active_lease, reason="manual_revoke",
                        actor=actor)
                    old_sess_ref = active_lease
                else:
                    old_sess_ref = None
                proof = _relay_proof(old_sess_ref, ts)
                old_sess.status = "rotated"
                old_sess.closed_at = ts
                old_sess.close_reason = "relayed"
                old_sess.version += 1
                source.lifecycle_status = "stopped"
                source.stop_reason = "relayed"
                source.current_session_id = None
                source.updated_at = ts
                source.version += 1
                old_state = _ensure_context_state(session, old_sess)
                old_state.state = "rotated"
                old_state.updated_at = ts
                old_state.version += 1
                handoff_id = new_id("HND")
                old_sess.handoff_ref = handoff_id
                new_instance = service._spawn_agent_instance_in_tx(
                    session,
                    actor,
                    source.project_id,
                    profile_id=source.profile_id,
                    node_id=target_worker.id,
                    daemon_instance_id=target_daemon.instance_id,
                    parent_instance_id=source.parent_instance_id,
                    bound_task_id=source.bound_task_id,
                    bound_mandate_id=source.bound_mandate_id,
                )
                new_instance.lifecycle_status = "running"
                new_instance.started_at = ts
                new_instance.updated_at = ts
                new_instance.version += 1
                new_session = AgentSession(
                    id=new_id("SES"),
                    project_id=source.project_id,
                    agent_instance_id=new_instance.id,
                    profile_id=source.profile_id,
                    task_id=source.bound_task_id,
                    mandate_id=source.bound_mandate_id,
                    seq_no=1,
                    previous_session_id=old_sess.id,
                    executor_kind=old_sess.executor_kind,
                    status="active",
                    handoff_ref=handoff_id,
                    evidence_summary={},
                    opened_at=ts,
                    version=1,
                )
                session.add(new_session)
                session.flush()
                new_instance.current_session_id = new_session.id
                new_instance.version += 1
                new_instance.updated_at = ts
                _ensure_context_state(session, new_session)
                packet = SessionHandoffPacket(
                    handoff_id=handoff_id,
                    project_id=source.project_id,
                    task_id=source.bound_task_id,
                    revision_id=(
                        task.current_revision_id if task is not None else None),
                    mandate_id=source.bound_mandate_id,
                    previous_session_id=old_sess.id,
                    new_session_id=new_session.id,
                    old_lease_end_proof=json.dumps(proof, sort_keys=True),
                    goal_acceptance_ref=handoff_packet["goal_acceptance_ref"],
                    git_sha=handoff_packet["git_sha"],
                    changed_refs_json=json.dumps(
                        handoff_packet.get("changed_refs", []),
                        ensure_ascii=False),
                    evidence_refs_json=json.dumps(
                        handoff_packet.get("evidence_refs", []),
                        ensure_ascii=False),
                    unfinished_json=json.dumps(
                        handoff_packet.get("unfinished", []),
                        ensure_ascii=False),
                    environment_json=json.dumps(
                        handoff_packet.get("environment", {}),
                        ensure_ascii=False, sort_keys=True),
                    knowledge_refs_json=json.dumps(
                        handoff_packet.get("knowledge_refs", []),
                        ensure_ascii=False),
                    spill_refs_json=json.dumps(
                        handoff_packet.get("spill_refs", []),
                        ensure_ascii=False),
                    pending_external_side_effects_json=json.dumps(
                        handoff_packet.get(
                            "pending_external_side_effects", []),
                        ensure_ascii=False),
                    credential_scan="clean",
                    recovery_status="pending",
                    blocked_reason=None,
                    idempotency_key=key,
                    created_by=actor.actor_id,
                    created_at=ts,
                    updated_at=ts,
                    version=1,
                )
                session.add(packet)
                session.flush()
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="autonomy.relay.completed",
                    object_type="agent_instance",
                    object_id=new_instance.id,
                    project_id=source.project_id,
                    payload={
                        "source_instance_id": source.id,
                        "target_node_id": target_worker.id,
                        "new_session_id": new_session.id,
                        "handoff_id": handoff_id,
                        "old_lease_end_proof": proof,
                    },
                )
                return {
                    "source_instance_id": source.id,
                    "new_instance_id": new_instance.id,
                    "new_session_id": new_session.id,
                    "handoff_id": handoff_id,
                    "old_lease_end_proof": json.dumps(proof, sort_keys=True),
                    "handoff": _handoff_view(packet),
                    "deduped": False,
                }

            return _idempotent(session, scope, key, payload, act)
    except _RelaySecretRejected:
        _audit_handoff_secret_rejected(
            service, actor, project_for_audit or "-", object_id=instance_id)
        raise DomainError(
            "session_handoff_credential_forbidden",
            "handoff packet must not contain long-lived credentials", 422)
    except _AsyncMandateRejected as exc:
        raise DomainError(
            "async_mandate_invalid", exc.message, 403, details=exc.details)
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.relay", "agent_instance", instance_id, exc.code,
            project_id=project_for_audit)
        raise


__all__ = [
    "DEFAULT_MAX_RETRIES",
    "FINDING_KINDS",
    "get_watchdog_finding",
    "list_watchdog_findings",
    "recover_watchdog_finding",
    "relay_instance",
    "run_watchdog_cycle",
    "verify_side_effect_state",
]
