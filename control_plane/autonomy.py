"""Phase 5 P5-S2：动态扩缩、受控递归委派与节点共享/排空。

承载契约 §2 / §5.1–§5.2 / §6 的 9 个服务入口。所有组合写事务均复用
``service.py`` 中接受外部 ``session`` 且内部不 ``begin()`` 的事务内 helper，
严禁在已开启写事务中调用自带事务的外层公开入口。标准 Python 模块，
不新增 ``Protocol`` / ``ABC``。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from .events import EventRuntimeService, _AsyncReject
from .models import (
    AgentInstance,
    AgentProfile,
    AgentSession,
    AsyncToolCall,
    BudgetPool,
    DelegationRecord,
    EventSubscription,
    EventThreadEvent,
    ExecutionLease,
    IdempotencyKey,
    MemoryArtifact,
    NodeLifecycleState,
    Project,
    ProjectAutonomousPolicy,
    ProjectMembership,
    RouterInbox,
    SessionHandoffPacket,
    Task,
    TaskBudgetEnvelope,
    TaskMandate,
    TaskRevision,
    UnownedClaimQueue,
    Worker,
    WorkerInstance,
)
from .service import (
    ACTION_ROLES,
    AGENT,
    SUPREME,
    WORKER,
    DomainError,
    _agent_instance,
    _mandate,
    _revision,
    _task,
    mandate_is_expired,
    new_id,
    now,
    payload_hash,
    verify_mandate_chain,
)

_BUDGET_KEYS = (
    "max_concurrent_slots",
    "max_calls",
    "max_total_tokens",
    "max_cost_micros",
)
_RISK_ORDER = {
    "merge": {"M0": 0, "M1": 1, "M2": 2, "M3": 3},
    "release": {"R0": 1, "R1": 2, "R2": 3},
}
_AGENT_SLOT_STATUSES = frozenset(
    {"created", "starting", "running", "idle", "paused"}
)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_expired(row: TaskMandate) -> bool:
    expires = _parse_time(row.expires_at)
    return expires is not None and expires <= datetime.now(timezone.utc)


def _require_key(idempotency_key: str | None) -> str:
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    return idempotency_key.strip()


def _require_reason(reason: str) -> str:
    if not isinstance(reason, str) or not reason.strip():
        raise DomainError("validation_error", "reason is required", 422)
    if len(reason.strip()) > 500:
        raise DomainError(
            "validation_error", "reason must be at most 500 characters", 422
        )
    return reason.strip()


def _validate_budget(raw: dict | None) -> dict:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise DomainError(
            "validation_error", "requested_budget must be a JSON object", 422
        )
    unknown = sorted(set(raw) - set(_BUDGET_KEYS))
    if unknown:
        raise DomainError(
            "validation_error",
            "requested_budget has unsupported keys: " + ", ".join(unknown),
            422,
        )
    normalized: dict = {}
    for key in _BUDGET_KEYS:
        value = raw.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise DomainError(
                "validation_error",
                f"requested_budget.{key} must be a non-negative integer",
                422,
            )
        normalized[key] = value
    return normalized


def _validate_max_depth(value: int | None) -> int:
    if value is None:
        return 3
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 8:
        raise DomainError(
            "validation_error", "max_depth must be an integer in 1..8", 422
        )
    return value


def _validate_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise DomainError(
            "validation_error", "limit must be an integer in 1..200", 422
        )
    return limit


def _str_list(values, field: str) -> list[str]:
    if not isinstance(values, list) or any(
        not isinstance(item, str) or not item.strip() for item in values
    ):
        raise DomainError(
            "validation_error", f"{field} must be a list of strings", 422
        )
    return [item.strip() for item in values]


def _risk_allowed(value: str, family: str) -> str:
    if value not in _RISK_ORDER[family]:
        raise DomainError(
            "validation_error", f"{family} risk value is invalid", 422
        )
    return value


def _delegation_view(row: DelegationRecord) -> dict:
    return {
        "delegation_id": row.delegation_id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "parent_instance_id": row.parent_instance_id,
        "child_instance_id": row.child_instance_id,
        "parent_mandate_id": row.parent_mandate_id,
        "child_mandate_id": row.child_mandate_id,
        "depth": row.depth,
        "status": row.status,
        "decision_code": row.decision_code,
        "decision_sha256": row.decision_sha256,
        "requested_budget": json.loads(row.requested_budget_json or "{}"),
        "granted_budget": json.loads(row.granted_budget_json or "{}"),
        "created_by": row.created_by,
        "created_at": row.created_at,
        "closed_at": row.closed_at,
        "version": row.version,
    }


def _node_view(row: NodeLifecycleState | None, node_id: str) -> dict:
    if row is None:
        return {
            "node_id": node_id,
            "lifecycle_state": "online",
            "share_paused": False,
            "share_paused_by": None,
            "share_paused_at": None,
            "share_pause_reason": None,
            "max_concurrent_slots_override": None,
            "hard_slot_limit": None,
            "last_state_reason": None,
            "updated_at": None,
            "version": 0,
        }
    return {
        "node_id": row.node_id,
        "lifecycle_state": row.lifecycle_state,
        "share_paused": bool(row.share_paused),
        "share_paused_by": row.share_paused_by,
        "share_paused_at": row.share_paused_at,
        "share_pause_reason": row.share_pause_reason,
        "max_concurrent_slots_override": row.max_concurrent_slots_override,
        "hard_slot_limit": row.hard_slot_limit,
        "last_state_reason": row.last_state_reason,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _restricted_task(session, task_id: str) -> bool:
    row = session.execute(
        select(MemoryArtifact.artifact_id)
        .where(
            MemoryArtifact.task_id == task_id,
            MemoryArtifact.visibility_scope == "restricted_test",
        )
        .limit(1)
    ).first()
    if row is not None:
        return True
    instance_ids = set(
        session.execute(
            select(DelegationRecord.parent_instance_id).where(
                DelegationRecord.task_id == task_id)
        ).scalars().all()
    )
    instance_ids.update(
        session.execute(
            select(DelegationRecord.child_instance_id).where(
                DelegationRecord.task_id == task_id)
        ).scalars().all()
    )
    if not instance_ids:
        return False
    session_ids = set(
        session.execute(
            select(AgentSession.id).where(
                AgentSession.agent_instance_id.in_(instance_ids))
        ).scalars().all()
    )
    session_ids.update(
        session.execute(
            select(AgentInstance.current_session_id).where(
                AgentInstance.id.in_(instance_ids),
                AgentInstance.current_session_id.isnot(None),
            )
        ).scalars().all()
    )
    if not session_ids:
        return False
    row = session.execute(
        select(MemoryArtifact.artifact_id)
        .where(
            MemoryArtifact.session_id.in_(session_ids),
            MemoryArtifact.visibility_scope == "restricted_test",
        )
        .limit(1)
    ).first()
    if row is not None:
        return True
    from .memory import _handoff_restricted_for_worker

    packets = session.execute(
        select(SessionHandoffPacket).where(
            SessionHandoffPacket.previous_session_id.in_(session_ids)
            | SessionHandoffPacket.new_session_id.in_(session_ids)
        )
    ).scalars().all()
    return any(_handoff_restricted_for_worker(session, packet) for packet in packets)


def _idempotent_lookup(session, scope: str, key: str, payload: dict) -> dict | None:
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
    data = json.loads(existing.response_json)
    data["deduped"] = True
    return data


def _idempotent_store(session, scope: str, key: str, payload: dict, result: dict) -> None:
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


def _node_state(
    session, node_id: str, *, create: bool = False
) -> NodeLifecycleState | None:
    row = session.get(NodeLifecycleState, node_id)
    if row is None and create:
        row = NodeLifecycleState(
            node_id=node_id,
            lifecycle_state="online",
            share_paused=0,
            updated_at=now(),
            version=1,
        )
        session.add(row)
        session.flush()
    return row


def _owner_guard(service, session, actor, worker: Worker) -> None:
    if actor.actor_type == SUPREME:
        return
    if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
        return
    try:
        service._check_worker_owner(session, actor, worker)
    except DomainError as exc:
        if exc.code != "forbidden":
            raise
    raise DomainError(
        "node_owner_mismatch",
        "node ownership is required for share management",
        403,
    )


def _subset(child, parent, field: str) -> list[str]:
    parent_values = set(parent or [])
    for item in child:
        if item not in parent_values:
            raise DomainError(
                "delegation_scope_exceeded",
                f"{field} exceeds the parent mandate",
                403,
            )
    return list(child)


def _budget_subset(child: dict, parent: dict) -> None:
    parent_budget = dict(parent or {})
    for key in _BUDGET_KEYS:
        parent_value = int(parent_budget.get(key, 0) or 0)
        if int(child.get(key, 0)) > parent_value:
            raise DomainError(
                "delegation_scope_exceeded",
                "requested_budget exceeds the parent mandate",
                403,
            )


def _parent_depth(session, parent_instance_id: str) -> int:
    row = session.execute(
        select(DelegationRecord.depth).where(
            DelegationRecord.child_instance_id == parent_instance_id
        )
    ).scalar_one_or_none()
    return int(row or 0)


def _mandate_chain(session, mandate: TaskMandate) -> None:
    cursor = mandate
    seen: set[str] = set()
    while cursor is not None:
        if cursor.id in seen:
            raise DomainError("mandate_revoked", "mandate chain is cyclic", 403)
        seen.add(cursor.id)
        if cursor.status != "active" or _is_expired(cursor):
            raise DomainError(
                "mandate_revoked",
                "the mandate chain contains a revoked or expired link",
                403,
            )
        if cursor.parent_mandate_id is None:
            if cursor.id != mandate.root_mandate_id:
                raise DomainError(
                    "mandate_revoked", "mandate root chain is inconsistent", 403
                )
            break
        cursor = session.get(TaskMandate, cursor.parent_mandate_id)
    if cursor is None:
        raise DomainError("mandate_revoked", "mandate chain is broken", 403)


def _delegate_spawn_locked(
    service,
    session,
    actor,
    *,
    parent: AgentInstance,
    project_id: str,
    profile: AgentProfile,
    worker: Worker,
    daemon: WorkerInstance,
    task: Task,
    revision: TaskRevision,
    requested_actions: list[str],
    requested_tools: list[str],
    requested_executors: list[str],
    requested_path_prefixes: list[str],
    requested_budget: dict,
    max_merge_risk: str,
    max_release_risk: str,
    required_capabilities: list[str],
    executor_kind: str,
    model_id: str,
    env_fingerprint: str,
    max_depth: int,
    idempotency_key: str,
) -> dict:
    # §2.2-1 父实例有效
    if parent.lifecycle_status not in ("running", "idle"):
        raise DomainError(
            "delegation_parent_inactive",
            "parent instance is not running or idle",
            409,
        )
    if not parent.current_session_id:
        raise DomainError(
            "delegation_parent_inactive", "parent has no active session", 409
        )
    parent_session = session.get(AgentSession, parent.current_session_id)
    if (
        parent_session is None
        or parent_session.status != "active"
        or parent_session.agent_instance_id != parent.id
    ):
        raise DomainError(
            "delegation_parent_inactive",
            "parent session is not active",
            409,
        )

    # §2.2-2 父 Mandate 有效
    parent_mandate = (
        session.get(TaskMandate, parent.bound_mandate_id)
        if parent.bound_mandate_id is not None
        else None
    )
    if parent_mandate is None:
        raise DomainError("mandate_invalid", "parent mandate is missing", 403)
    if (
        parent_mandate.task_id != parent.bound_task_id
        and parent.bound_task_id is not None
    ):
        raise DomainError("mandate_invalid", "parent mandate task mismatch", 403)
    if parent_mandate.status != "active" or _is_expired(parent_mandate):
        raise DomainError("mandate_invalid", "parent mandate is not active", 403)

    # §2.2-3 撤销链逐级复核
    _mandate_chain(session, parent_mandate)

    # §2.2-4 子 Mandate 不扩大
    allowed_actions = _subset(requested_actions, parent_mandate.allowed_actions,
                              "allowed_actions")
    allowed_tools = _subset(requested_tools, parent_mandate.allowed_tools,
                            "allowed_tools")
    allowed_executors = _subset(
        requested_executors, parent_mandate.allowed_executors,
        "allowed_executors")
    allowed_paths = _subset(
        requested_path_prefixes, parent_mandate.allowed_path_prefixes,
        "allowed_path_prefixes")
    if _RISK_ORDER["merge"][max_merge_risk] > _RISK_ORDER["merge"].get(
            parent_mandate.max_merge_risk, 0):
        raise DomainError(
            "delegation_scope_exceeded", "max_merge_risk exceeds parent", 403)
    if _RISK_ORDER["release"][max_release_risk] > _RISK_ORDER["release"].get(
            parent_mandate.max_release_risk, 0):
        raise DomainError(
            "delegation_scope_exceeded", "max_release_risk exceeds parent", 403)
    _budget_subset(requested_budget, parent_mandate.budget_envelope)

    # §2.2-5 任务/修订一致（同项目跨任务须共享同一 root mandate 且子任务 active）
    cross_task = (
        parent.bound_task_id is not None and parent.bound_task_id != task.id
    )
    if cross_task:
        candidates = session.execute(
            select(TaskMandate)
            .where(
                TaskMandate.task_id == task.id,
                TaskMandate.root_mandate_id == parent_mandate.root_mandate_id,
                TaskMandate.revision_id == task.current_revision_id,
                TaskMandate.status == "active",
            )
            .order_by(TaskMandate.id)
        ).scalars().all()
        if not candidates:
            raise DomainError(
                "delegation_scope_exceeded",
                "cross-task delegation requires a shared root mandate",
                403,
            )
        last_error: DomainError | None = None
        for candidate in candidates:
            try:
                _mandate_chain(session, candidate)
                break
            except DomainError as exc:
                last_error = exc
        else:
            if last_error is not None:
                raise last_error
            raise DomainError(
                "delegation_scope_exceeded",
                "cross-task delegation requires a valid shared root mandate",
                403,
            )
    elif (
        parent_mandate.task_id != task.id
        or parent_mandate.revision_id != revision.id
    ):
        raise DomainError(
            "delegation_scope_exceeded",
            "parent mandate does not match the delegated task revision",
            403,
        )
    if task.current_revision_id != revision.id:
        raise DomainError(
            "delegation_scope_exceeded",
            "revision is not the current task revision",
            403,
        )

    # §2.2-6 递归深度硬限
    depth = _parent_depth(session, parent.id) + 1
    if depth > max_depth or depth > 8:
        raise DomainError(
            "delegation_depth_exceeded",
            "delegation depth exceeds the configured maximum",
            422,
        )

    # §2.2-7 任务/项目/节点三层槽位
    task_children = session.execute(
        select(func.count())
        .select_from(AgentInstance)
        .where(
            AgentInstance.bound_task_id == task.id,
            AgentInstance.parent_instance_id.isnot(None),
            AgentInstance.lifecycle_status.notin_(
                ("stopped", "failed", "recycled")),
        )
    ).scalar_one()
    parent_profile = session.get(AgentProfile, parent.profile_id)
    task_limit = (
        parent_profile.max_concurrent_instances if parent_profile else 1
    )
    if int(task_children) + 1 > int(task_limit):
        raise DomainError(
            "delegation_concurrency_exceeded",
            "task concurrency slot limit reached",
            409,
            details={"layer": "task", "current": int(task_children),
                     "limit": int(task_limit)},
        )
    envelope = session.execute(
        select(TaskBudgetEnvelope).where(TaskBudgetEnvelope.task_id == task.id)
    ).scalar_one_or_none()
    if envelope is None:
        raise DomainError(
            "delegation_scope_exceeded",
            "task budget envelope is missing",
            403,
        )
    pool = session.get(BudgetPool, envelope.pool_id)
    if pool is None or pool.status != "active":
        raise DomainError(
            "delegation_concurrency_exceeded",
            "project budget pool is unavailable",
            409,
            details={"layer": "project", "current": None, "limit": None},
        )
    project_active = session.execute(
        select(func.count())
        .select_from(AgentInstance)
        .where(
            AgentInstance.project_id == project_id,
            AgentInstance.lifecycle_status.notin_(
                ("stopped", "failed", "recycled")),
        )
    ).scalar_one()
    project_limit = int(pool.max_concurrent_slots)
    if task.current_owner_id is None:
        policy = session.execute(
            select(ProjectAutonomousPolicy).where(
                ProjectAutonomousPolicy.project_id == project_id,
                ProjectAutonomousPolicy.status == "active",
            )
        ).scalar_one_or_none()
        if policy is not None:
            project_limit = min(project_limit, int(policy.max_concurrent_slots))
    if int(project_active) + 1 > project_limit:
        raise DomainError(
            "delegation_concurrency_exceeded",
            "project concurrency slot limit reached",
            409,
            details={"layer": "project", "current": int(project_active),
                     "limit": project_limit},
        )
    node_state = _node_state(session, worker.id, create=True)
    limits = service._effective_limits(
        worker.resource_limits, daemon.resource_limits
    )
    node_cap = int(limits["slots"])
    if node_state.hard_slot_limit is not None:
        node_cap = min(node_cap, int(node_state.hard_slot_limit))
    if node_state.max_concurrent_slots_override is not None:
        node_cap = min(node_cap, int(node_state.max_concurrent_slots_override))
    occupied = service._occupied_node_slots(session, worker.id)
    if occupied + 1 > node_cap:
        raise DomainError(
            "delegation_concurrency_exceeded",
            "node concurrency slot limit reached",
            409,
            details={"layer": "node", "current": occupied, "limit": node_cap},
        )

    # §2.2-8 节点共享状态
    if node_state.lifecycle_state == "offline":
        raise DomainError("node_offline", "node is offline", 409)
    if node_state.lifecycle_state == "draining":
        raise DomainError("node_draining", "node is draining", 409)
    if int(node_state.share_paused) == 1:
        raise DomainError(
            "node_share_paused", "node share is paused", 409)

    # 服务端签发子 Mandate（严格 ⊆ 父）
    ts = now()
    child_mandate = TaskMandate(
        id=new_id("TM"),
        project_id=project_id,
        task_id=task.id,
        revision_id=revision.id,
        parent_mandate_id=parent_mandate.id,
        root_mandate_id=parent_mandate.root_mandate_id,
        granted_by_actor_id=actor.actor_id,
        human_grantor_id=parent_mandate.human_grantor_id,
        target_profile_id=profile.id,
        allowed_actions=allowed_actions,
        allowed_tools=allowed_tools,
        allowed_executors=allowed_executors,
        allowed_path_prefixes=allowed_paths,
        max_merge_risk=max_merge_risk,
        max_release_risk=max_release_risk,
        budget_envelope=dict(requested_budget),
        status="active",
        mandate_version=1,
        created_at=ts,
        updated_at=ts,
    )
    session.add(child_mandate)
    session.flush()

    child = service._spawn_agent_instance_in_tx(
        session,
        actor,
        project_id,
        profile_id=profile.id,
        node_id=worker.id,
        daemon_instance_id=daemon.instance_id,
        parent_instance_id=parent.id,
        bound_task_id=task.id,
        bound_mandate_id=child_mandate.id,
    )

    # §2.2-9 能力证据准入（同事务；denied 整笔回滚）
    decision = service._evaluate_capability_admission_in_tx(
        session,
        actor,
        task=task,
        revision_id=revision.id,
        profile_id=profile.id,
        mandate_id=child_mandate.id,
        node_id=worker.id,
        daemon_instance_id=daemon.instance_id,
        executor_kind=executor_kind,
        model_id=model_id,
        model_capabilities=list(required_capabilities),
        available_tools=list(requested_tools),
        env_fingerprint=env_fingerprint,
        required_capabilities=list(required_capabilities),
        required_tools=list(requested_tools),
        agent_instance_id=child.id,
    )
    if decision["verdict"] != "admitted":
        raise DomainError(
            decision["code"] or "capability_admission_denied",
            "capability admission denied",
            403,
        )

    decision_payload = {
        "parent_instance_id": parent.id,
        "child_instance_id": child.id,
        "parent_mandate_id": parent_mandate.id,
        "child_mandate_id": child_mandate.id,
        "depth": depth,
        "allowed_actions": allowed_actions,
        "allowed_tools": allowed_tools,
        "allowed_executors": allowed_executors,
        "allowed_path_prefixes": allowed_paths,
        "max_merge_risk": max_merge_risk,
        "max_release_risk": max_release_risk,
        "requested_budget": requested_budget,
        "capability_decision": decision,
    }
    decision_sha = hashlib.sha256(
        json.dumps(
            decision_payload, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    record = DelegationRecord(
        delegation_id=new_id("DLG"),
        project_id=project_id,
        task_id=task.id,
        revision_id=revision.id,
        parent_instance_id=parent.id,
        child_instance_id=child.id,
        parent_mandate_id=parent_mandate.id,
        child_mandate_id=child_mandate.id,
        depth=depth,
        status="granted",
        decision_code=None,
        decision_sha256=decision_sha,
        requested_budget_json=json.dumps(requested_budget, sort_keys=True),
        granted_budget_json=json.dumps(requested_budget, sort_keys=True),
        idempotency_key=idempotency_key,
        created_by=actor.actor_id,
        created_at=ts,
        closed_at=None,
        version=1,
    )
    session.add(record)
    session.flush()
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action="autonomy.delegation.granted",
        object_type="delegation",
        object_id=record.delegation_id,
        project_id=project_id,
        payload={
            "parent_instance_id": parent.id,
            "child_instance_id": child.id,
            "depth": depth,
        },
    )
    return {
        "delegation": _delegation_view(record),
        "child_instance": _agent_instance(child),
        "child_mandate": _mandate(child_mandate),
    }


def delegate_spawn(
    service,
    actor,
    parent_instance_id: str,
    *,
    profile_id: str,
    node_id: str,
    daemon_instance_id: str,
    task_id: str,
    revision_id: str,
    requested_actions: list[str],
    requested_tools: list[str],
    requested_executors: list[str],
    requested_path_prefixes: list[str],
    requested_budget: dict | None,
    max_merge_risk: str,
    max_release_risk: str,
    required_capabilities: list[str],
    executor_kind: str,
    model_id: str,
    env_fingerprint: str,
    max_depth: int | None = None,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.delegation.write")
    if not isinstance(parent_instance_id, str) or not parent_instance_id.strip():
        raise DomainError(
            "validation_error", "parent_instance_id is required", 422)
    for name, value in (
        ("profile_id", profile_id),
        ("node_id", node_id),
        ("daemon_instance_id", daemon_instance_id),
        ("task_id", task_id),
        ("revision_id", revision_id),
        ("executor_kind", executor_kind),
        ("model_id", model_id),
        ("env_fingerprint", env_fingerprint),
    ):
        if not isinstance(value, str) or not value.strip():
            raise DomainError("validation_error", f"{name} is required", 422)
    key = _require_key(idempotency_key)
    actions = _str_list(requested_actions, "requested_actions")
    tools = _str_list(requested_tools, "requested_tools")
    executors = _str_list(requested_executors, "requested_executors")
    paths = _str_list(requested_path_prefixes, "requested_path_prefixes")
    capabilities = _str_list(required_capabilities, "required_capabilities")
    budget = _validate_budget(requested_budget)
    merge_risk = _risk_allowed(max_merge_risk, "merge")
    release_risk = _risk_allowed(max_release_risk, "release")
    depth_limit = _validate_max_depth(max_depth)
    payload = {
        "parent_instance_id": parent_instance_id,
        "profile_id": profile_id,
        "node_id": node_id,
        "daemon_instance_id": daemon_instance_id,
        "task_id": task_id,
        "revision_id": revision_id,
        "requested_actions": actions,
        "requested_tools": tools,
        "requested_executors": executors,
        "requested_path_prefixes": paths,
        "requested_budget": budget,
        "max_merge_risk": merge_risk,
        "max_release_risk": release_risk,
        "required_capabilities": capabilities,
        "executor_kind": executor_kind,
        "model_id": model_id,
        "env_fingerprint": env_fingerprint,
        "max_depth": depth_limit,
        "actor_id": actor.actor_id,
    }
    project_id_for_audit: str | None = None
    try:
        with service.database.session() as session, session.begin():
            parent = session.get(AgentInstance, parent_instance_id)
            if parent is None:
                raise DomainError(
                    "not_found",
                    f"agent instance not found: {parent_instance_id}",
                    404,
                )
            project_id = parent.project_id
            project_id_for_audit = project_id
            service._require(session, Project, project_id, "project")
            profile = session.get(AgentProfile, profile_id)
            if profile is None or profile.project_id != project_id:
                raise DomainError(
                    "not_found", f"agent profile not found: {profile_id}", 404)
            worker = session.get(Worker, node_id)
            if worker is None:
                raise DomainError("not_found", f"worker not found: {node_id}", 404)
            daemon = session.get(WorkerInstance, daemon_instance_id)
            if daemon is None or daemon.worker_id != worker.id:
                raise DomainError(
                    "not_found",
                    f"worker instance not found: {daemon_instance_id}",
                    404,
                )
            task = session.get(Task, task_id)
            if task is None or task.project_id != project_id:
                raise DomainError("not_found", f"task not found: {task_id}", 404)
            revision = session.get(TaskRevision, revision_id)
            if revision is None or revision.task_id != task.id:
                raise DomainError(
                    "not_found", f"task revision not found: {revision_id}", 404)
            service._authorize(
                session, actor, "autonomy.delegation.write", project_id)
            replay = _idempotent_lookup(
                session, f"autonomy.delegation.write:{project_id}", key, payload)
            if replay is not None:
                return replay
            result = _delegate_spawn_locked(
                service,
                session,
                actor,
                parent=parent,
                project_id=project_id,
                profile=profile,
                worker=worker,
                daemon=daemon,
                task=task,
                revision=revision,
                requested_actions=actions,
                requested_tools=tools,
                requested_executors=executors,
                requested_path_prefixes=paths,
                requested_budget=budget,
                max_merge_risk=merge_risk,
                max_release_risk=release_risk,
                required_capabilities=capabilities,
                executor_kind=executor_kind,
                model_id=model_id,
                env_fingerprint=env_fingerprint,
                max_depth=depth_limit,
                idempotency_key=key,
            )
            result["deduped"] = False
            _idempotent_store(
                session,
                f"autonomy.delegation.write:{project_id}",
                key,
                payload,
                result,
            )
            return result
    except DomainError as exc:
        service._record_rejection(
            actor,
            "autonomy.delegation.write",
            "agent_instance",
            parent_instance_id,
            exc.code,
            project_id=project_id_for_audit,
        )
        raise


def list_delegations(
    service,
    actor,
    project_id: str,
    *,
    parent_instance_id: str | None = None,
    task_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> dict:
    service._precheck_actor_type(actor, "autonomy.delegation.read")
    limit = _validate_limit(limit)
    if status is not None and status not in ("granted", "closed"):
        raise DomainError("validation_error", "status is invalid", 422)
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        service._authorize(session, actor, "autonomy.delegation.read", project_id)
        query = select(DelegationRecord).where(
            DelegationRecord.project_id == project_id)
        if parent_instance_id is not None:
            query = query.where(
                DelegationRecord.parent_instance_id == parent_instance_id)
        if task_id is not None:
            query = query.where(DelegationRecord.task_id == task_id)
        if status is not None:
            query = query.where(DelegationRecord.status == status)
        rows = session.execute(
            query.order_by(
                DelegationRecord.created_at.desc(),
                DelegationRecord.delegation_id.desc(),
            )
        ).scalars().all()
        if actor.actor_type == WORKER:
            rows = [row for row in rows if not _restricted_task(session, row.task_id)]
        rows = rows[:limit]
        return {
            "items": [_delegation_view(row) for row in rows],
            "count": len(rows),
        }


def get_delegation(service, actor, delegation_id: str) -> dict:
    service._precheck_actor_type(actor, "autonomy.delegation.read")
    with service.database.session() as session:
        row = session.get(DelegationRecord, delegation_id)
        if row is None:
            raise DomainError(
                "delegation_not_found", "delegation not found", 404)
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == row.project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError(
                    "delegation_not_found", "delegation not found", 404)
        service._authorize(session, actor, "autonomy.delegation.read",
                           row.project_id)
        if actor.actor_type == WORKER and _restricted_task(session, row.task_id):
            raise DomainError(
                "delegation_not_found", "delegation not found", 404)
        return _delegation_view(row)


def pause_node_share(service, actor, node_id: str, *, reason: str,
                     idempotency_key: str | None) -> dict:
    service._precheck_actor_type(actor, "autonomy.node.manage")
    reason = _require_reason(reason)
    key = _require_key(idempotency_key)
    payload = {"node_id": node_id, "reason": reason,
               "actor_id": actor.actor_id}
    try:
        with service.database.session() as session, session.begin():
            worker = session.get(Worker, node_id)
            if worker is None:
                raise DomainError("node_not_found", "node not found", 404)
            _owner_guard(service, session, actor, worker)
            replay = _idempotent_lookup(
                session, f"autonomy.node.share.pause:{node_id}", key, payload)
            if replay is not None:
                return replay
            state = _node_state(session, node_id, create=True)
            ts = now()
            state.share_paused = 1
            state.share_paused_by = actor.actor_id
            state.share_paused_at = ts
            state.share_pause_reason = reason
            state.updated_at = ts
            state.version += 1
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="autonomy.node.share_paused",
                object_type="node",
                object_id=node_id,
                payload={"reason": reason},
            )
            result = {"node": _node_view(state, node_id),
                      "share_paused": True, "deduped": False}
            _idempotent_store(
                session, f"autonomy.node.share.pause:{node_id}", key,
                payload, result)
            return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.node.share.pause", "node", node_id, exc.code)
        raise


def resume_node_share(service, actor, node_id: str, *, reason: str,
                      idempotency_key: str | None) -> dict:
    service._precheck_actor_type(actor, "autonomy.node.manage")
    reason = _require_reason(reason)
    key = _require_key(idempotency_key)
    payload = {"node_id": node_id, "reason": reason,
               "actor_id": actor.actor_id}
    try:
        with service.database.session() as session, session.begin():
            worker = session.get(Worker, node_id)
            if worker is None:
                raise DomainError("node_not_found", "node not found", 404)
            _owner_guard(service, session, actor, worker)
            replay = _idempotent_lookup(
                session, f"autonomy.node.share.resume:{node_id}", key, payload)
            if replay is not None:
                return replay
            state = _node_state(session, node_id, create=True)
            ts = now()
            state.share_paused = 0
            state.share_paused_by = None
            state.share_paused_at = None
            state.share_pause_reason = None
            state.updated_at = ts
            state.version += 1
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="autonomy.node.share_resumed",
                object_type="node",
                object_id=node_id,
                payload={"reason": reason},
            )
            result = {"node": _node_view(state, node_id),
                      "share_paused": False, "deduped": False}
            _idempotent_store(
                session, f"autonomy.node.share.resume:{node_id}", key,
                payload, result)
            return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.node.share.resume", "node", node_id, exc.code)
        raise


def drain_node(service, actor, node_id: str, *, reason: str,
               drain_timeout_seconds: int, idempotency_key: str | None) -> dict:
    service._precheck_actor_type(actor, "autonomy.node.manage")
    reason = _require_reason(reason)
    key = _require_key(idempotency_key)
    if (
        isinstance(drain_timeout_seconds, bool)
        or not isinstance(drain_timeout_seconds, int)
        or not 1 <= drain_timeout_seconds <= 86400
    ):
        raise DomainError(
            "validation_error",
            "drain_timeout_seconds must be an integer in 1..86400",
            422,
        )
    payload = {"node_id": node_id, "reason": reason,
               "drain_timeout_seconds": drain_timeout_seconds,
               "actor_id": actor.actor_id}
    try:
        with service.database.session() as session, session.begin():
            worker = session.get(Worker, node_id)
            if worker is None:
                raise DomainError("node_not_found", "node not found", 404)
            _owner_guard(service, session, actor, worker)
            replay = _idempotent_lookup(
                session, f"autonomy.node.drain:{node_id}", key, payload)
            if replay is not None:
                return replay
            state = _node_state(session, node_id, create=True)
            if state.lifecycle_state == "offline":
                raise DomainError("node_offline", "node is offline", 409)
            ts = now()
            state.lifecycle_state = "draining"
            state.last_state_reason = reason
            state.updated_at = ts
            state.version += 1
            drain_deadline_at = (
                _parse_time(ts) + timedelta(seconds=drain_timeout_seconds)
            ).isoformat()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="autonomy.node.drained",
                object_type="node",
                object_id=node_id,
                payload={
                    "reason": reason,
                    "drain_timeout_seconds": drain_timeout_seconds,
                    "drain_deadline_at": drain_deadline_at,
                },
            )
            result = {"node": _node_view(state, node_id),
                      "lifecycle_state": "draining", "deduped": False}
            _idempotent_store(
                session, f"autonomy.node.drain:{node_id}", key, payload, result)
            return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.node.drain", "node", node_id, exc.code)
        raise


def resume_node(service, actor, node_id: str, *, reason: str,
                idempotency_key: str | None) -> dict:
    service._precheck_actor_type(actor, "autonomy.node.manage")
    reason = _require_reason(reason)
    key = _require_key(idempotency_key)
    payload = {"node_id": node_id, "reason": reason,
               "actor_id": actor.actor_id}
    try:
        with service.database.session() as session, session.begin():
            worker = session.get(Worker, node_id)
            if worker is None:
                raise DomainError("node_not_found", "node not found", 404)
            _owner_guard(service, session, actor, worker)
            replay = _idempotent_lookup(
                session, f"autonomy.node.resume:{node_id}", key, payload)
            if replay is not None:
                return replay
            state = _node_state(session, node_id, create=True)
            if state.lifecycle_state != "draining":
                raise DomainError(
                    "validation_error",
                    "resume is only allowed from draining to online",
                    422,
                )
            draining_instances = session.execute(
                select(func.count())
                .select_from(AgentInstance)
                .where(
                    AgentInstance.node_id == node_id,
                    AgentInstance.lifecycle_status.in_(
                        ("created", "starting", "running", "idle", "paused",
                         "resuming")),
                )
            ).scalar_one()
            if int(draining_instances) > 0:
                raise DomainError(
                    "validation_error",
                    "node still has draining instances",
                    422,
                )
            ts = now()
            state.lifecycle_state = "online"
            state.last_state_reason = reason
            state.updated_at = ts
            state.version += 1
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="autonomy.node.resumed",
                object_type="node",
                object_id=node_id,
                payload={"reason": reason},
            )
            result = {"node": _node_view(state, node_id),
                      "lifecycle_state": "online", "deduped": False}
            _idempotent_store(
                session, f"autonomy.node.resume:{node_id}", key, payload, result)
            return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.node.resume", "node", node_id, exc.code)
        raise


def get_node_lifecycle(service, actor, node_id: str) -> dict:
    service._precheck_actor_type(actor, "autonomy.node.read")
    with service.database.session() as session:
        worker = session.get(Worker, node_id)
        if worker is None:
            raise DomainError("node_not_found", "node not found", 404)
        state = session.get(NodeLifecycleState, node_id)
        return _node_view(state, node_id)


def drain_agent_instance(service, actor, instance_id: str, *, reason: str,
                         idempotency_key: str | None) -> dict:
    service._precheck_actor_type(actor, "autonomy.delegation.write")
    reason = _require_reason(reason)
    key = _require_key(idempotency_key)
    payload = {"instance_id": instance_id, "reason": reason,
               "actor_id": actor.actor_id}
    project_id_for_audit: str | None = None
    try:
        with service.database.session() as session, session.begin():
            inst = session.get(AgentInstance, instance_id)
            if inst is None:
                raise DomainError(
                    "not_found",
                    f"agent instance not found: {instance_id}",
                    404,
                )
            project_id_for_audit = inst.project_id
            service._authorize(
                session, actor, "autonomy.delegation.write", inst.project_id)
            replay = _idempotent_lookup(
                session, f"autonomy.instance.drain:{instance_id}", key, payload)
            if replay is not None:
                return replay
            if inst.lifecycle_status in ("stopped", "failed", "recycled", "paused"):
                raise DomainError(
                    "agent_instance_stale",
                    "agent instance is already terminal or drained",
                    409,
                )
            if actor.actor_type == AGENT:
                parent = (
                    session.get(AgentInstance, inst.parent_instance_id)
                    if inst.parent_instance_id
                    else None
                )
                allowed_ids = {inst.created_by}
                if parent is not None:
                    allowed_ids.add(parent.created_by)
                if actor.actor_id not in allowed_ids:
                    raise DomainError(
                        "forbidden",
                        "agent may only drain instances it created",
                        403,
                    )
            ts = now()
            inst.lifecycle_status = "paused"
            inst.stop_reason = reason
            inst.updated_at = ts
            inst.version += 1
            cancelled_async_call_ids: list[str] = []
            async_calls = session.execute(
                select(AsyncToolCall)
                .where(
                    AsyncToolCall.agent_instance_id == inst.id,
                    AsyncToolCall.status.in_(("pending", "running")),
                )
                .order_by(AsyncToolCall.call_id)
            ).scalars().all()
            runtime = EventRuntimeService(service.database)
            for call in async_calls:
                try:
                    runtime._cancel_async_row(
                        session,
                        actor,
                        call,
                        f"instance_drained:{reason}",
                        call.version,
                        f"{key}:async:{call.call_id}",
                    )
                except _AsyncReject as exc:
                    raise DomainError(
                        exc.code, exc.message, exc.status_code, exc.details
                    ) from exc
                cancelled_async_call_ids.append(call.call_id)
            leases = session.execute(
                select(ExecutionLease).where(
                    ExecutionLease.agent_instance_id == inst.id,
                    ExecutionLease.status == "active",
                )
            ).scalars().all()
            for lease in leases:
                service._revoke_lease_in_tx(
                    session, lease, reason="worker_paused", actor=actor)
            revoked_lease_ids = [lease.lease_id for lease in leases]
            resource_settlement = service._settle_reservations_in_tx(
                session,
                instance_id=inst.id,
                revoked_lease_ids=revoked_lease_ids,
                actor=actor,
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="autonomy.instance.drained",
                object_type="agent_instance",
                object_id=inst.id,
                project_id=inst.project_id,
                payload={
                    "reason": reason,
                    "revoked_leases": revoked_lease_ids,
                    "cancelled_async_call_ids": cancelled_async_call_ids,
                    "resource_settlement": resource_settlement,
                },
            )
            result = {
                "agent_instance": _agent_instance(inst),
                "cancelled_async_call_ids": cancelled_async_call_ids,
                "resource_settlement": resource_settlement,
                "deduped": False,
            }
            _idempotent_store(
                session, f"autonomy.instance.drain:{instance_id}", key,
                payload, result)
            return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.instance.drain", "agent_instance", instance_id,
            exc.code, project_id=project_id_for_audit)
        raise


def _event_source_authorized(
    session,
    *,
    event_id: str,
    project_id: str,
    event_type: str,
    policy: ProjectAutonomousPolicy,
) -> bool:
    if event_type in list(policy.allowed_event_sources_json):
        return True
    thread_ids = select(EventThreadEvent.thread_id).where(
        EventThreadEvent.event_id == event_id)
    subscriptions = session.execute(
        select(EventSubscription).where(
            EventSubscription.thread_id.in_(thread_ids),
            EventSubscription.project_id == project_id,
            EventSubscription.status == "active",
        )
    ).scalars().all()
    for subscription in subscriptions:
        if subscription.mandate_id:
            mandate = session.get(TaskMandate, subscription.mandate_id)
            if (
                mandate is None
                or mandate.status != "active"
                or mandate_is_expired(mandate)
            ):
                continue
            try:
                verify_mandate_chain(session, mandate)
            except DomainError:
                continue
            return True
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == subscription.subscriber_actor_id,
            )
        ).scalar_one_or_none()
        if (
            membership is not None
            and membership.project_role
            in ACTION_ROLES["autonomy.event.write"]
        ):
            return True
    return False


def _event_task_result(
    session, service, task: Task, event_id: str, *, deduped: bool
) -> dict:
    revision = session.get(TaskRevision, task.current_revision_id)
    mandate = session.execute(
        select(TaskMandate).where(
            TaskMandate.task_id == task.id,
            TaskMandate.parent_mandate_id.is_(None),
        )
    ).scalars().first()
    envelope = session.execute(
        select(TaskBudgetEnvelope).where(TaskBudgetEnvelope.task_id == task.id)
    ).scalars().first()
    return {
        "task": _task(task),
        "revision": _revision(revision) if revision is not None else None,
        "mandate": _mandate(mandate) if mandate is not None else None,
        "envelope": (
            service._budget_envelope_view(envelope)
            if envelope is not None else None
        ),
        "event_id": event_id,
        "deduped": deduped,
    }


def _normalize_sweep_now(value) -> str:
    if value is None:
        return now()
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise DomainError(
                "validation_error", "now must be an ISO timestamp", 422
            ) from exc
    else:
        raise DomainError(
            "validation_error", "now must be an ISO timestamp", 422)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def create_autonomous_task_from_event(
    service,
    actor,
    event_id: str,
    *,
    title: str,
    goal: str,
    priority_band: str,
    difficulty: str,
    target_profile_id: str,
    requested_actions: list[str],
    requested_tools: list[str],
    requested_executors: list[str],
    requested_path_prefixes: list[str],
    requested_budget: dict,
    acceptance_criteria: list[str],
    constraints: list[str],
    initiator_id: str | None = None,
    requested_merge_risk: str | None = None,
    requested_release_risk: str | None = None,
    pool_id: str | None = None,
    idempotency_key: str | None,
) -> dict:
    """基于已落盘事件与有效订阅/策略白名单创建无主自治任务（§3.1）。"""
    service._precheck_actor_type(actor, "autonomy.event.write")
    if not isinstance(event_id, str) or not event_id.strip():
        raise DomainError("validation_error", "event_id is required", 422)
    if not isinstance(title, str) or not title.strip():
        raise DomainError("validation_error", "title is required", 422)
    if not isinstance(goal, str) or not goal.strip():
        raise DomainError("validation_error", "goal is required", 422)
    if priority_band not in ("urgent", "normal", "background"):
        raise DomainError("validation_error", "priority_band is invalid", 422)
    if difficulty not in ("D1", "D2", "D3", "D4"):
        raise DomainError("validation_error", "difficulty is invalid", 422)
    if (
        requested_merge_risk is not None
        and requested_merge_risk not in _RISK_ORDER["merge"]
    ):
        raise DomainError(
            "validation_error", "requested_merge_risk is invalid", 422)
    if (
        requested_release_risk is not None
        and requested_release_risk not in _RISK_ORDER["release"]
    ):
        raise DomainError(
            "validation_error", "requested_release_risk is invalid", 422)
    if not isinstance(target_profile_id, str) or not target_profile_id.strip():
        raise DomainError(
            "validation_error", "target_profile_id is required", 422)
    if pool_id is not None and (
        not isinstance(pool_id, str) or not pool_id.strip()
    ):
        raise DomainError("validation_error", "pool_id is invalid", 422)
    actions = _str_list(requested_actions, "requested_actions")
    tools = _str_list(requested_tools, "requested_tools")
    executors = _str_list(requested_executors, "requested_executors")
    prefixes = _str_list(requested_path_prefixes, "requested_path_prefixes")
    acceptance = _str_list(acceptance_criteria, "acceptance_criteria")
    constraints_list = _str_list(constraints, "constraints")
    budget = service._validate_budget_envelope(requested_budget)
    key = _require_key(idempotency_key)
    normalized_event_id = event_id.strip()
    project_id_for_audit: str | None = None
    try:
        with service.database.session() as session:
            event = session.get(RouterInbox, normalized_event_id)
            if event is None:
                raise DomainError("not_found", "event not found", 404)
            project = session.get(Project, event.project_id)
            if project is None:
                raise DomainError("not_found", "project not found", 404)
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == event.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    raise DomainError("not_found", "event not found", 404)
            service._authorize(
                session, actor, "autonomy.event.write", event.project_id)
            project_id_for_audit = event.project_id
            project_id = event.project_id
            event_type = event.event_type
        payload = {
            "event_id": normalized_event_id,
            "project_id": project_id,
            "title": title.strip(),
            "goal": goal.strip(),
            "priority_band": priority_band,
            "difficulty": difficulty,
            "target_profile_id": target_profile_id.strip(),
            "requested_actions": actions,
            "requested_tools": tools,
            "requested_executors": executors,
            "requested_path_prefixes": prefixes,
            "requested_budget": budget,
            "acceptance_criteria": acceptance,
            "constraints": constraints_list,
            "initiator_id": initiator_id,
            "requested_merge_risk": requested_merge_risk,
            "requested_release_risk": requested_release_risk,
            "pool_id": pool_id,
            "actor_id": actor.actor_id,
        }
        scope = f"autonomous.event:{project_id}"
        with service.database.session() as session, session.begin():
            replay = _idempotent_lookup(session, scope, key, payload)
            if replay is not None:
                return replay
            if initiator_id is not None and str(initiator_id).strip():
                raise DomainError(
                    "autonomous_origin_forbidden",
                    "agent_event task must not carry a human initiator",
                    403,
                )
            existing_task = session.execute(
                select(Task)
                .where(
                    Task.project_id == project_id,
                    Task.origin_type == "agent_event",
                    Task.origin_ref == normalized_event_id,
                )
                .order_by(Task.created_at)
            ).scalars().first()
            if existing_task is not None:
                result = _event_task_result(
                    session, service, existing_task, normalized_event_id,
                    deduped=True)
                _idempotent_store(session, scope, key, payload, result)
                return result
            policy = session.execute(
                select(ProjectAutonomousPolicy).where(
                    ProjectAutonomousPolicy.project_id == project_id)
            ).scalar_one_or_none()
            if policy is None or policy.status != "active":
                raise DomainError(
                    "autonomous_policy_missing_or_disabled",
                    "project autonomous policy is missing or disabled",
                    403,
                )
            if not _event_source_authorized(
                session,
                event_id=normalized_event_id,
                project_id=project_id,
                event_type=event_type,
                policy=policy,
            ):
                raise DomainError(
                    "unauthorized_autonomous_event_source",
                    "event source is not authorized by subscription or policy",
                    403,
                )
            result = service._create_autonomous_task_in_tx(
                session,
                actor,
                project_id=project_id,
                event_source=event_type,
                origin_ref=normalized_event_id,
                title=title.strip(),
                goal=goal.strip(),
                priority_band=priority_band,
                difficulty=difficulty,
                target_profile_id=target_profile_id.strip(),
                requested_actions=actions,
                requested_tools=tools,
                requested_executors=executors,
                requested_path_prefixes=prefixes,
                requested_budget=budget,
                acceptance_criteria=acceptance,
                constraints=constraints_list,
                initiator_id=None,
                requested_merge_risk=requested_merge_risk,
                requested_release_risk=requested_release_risk,
                pool_id=pool_id.strip() if pool_id else None,
                enforce_source_whitelist=False,
            )
            result = dict(result)
            result["event_id"] = normalized_event_id
            result["deduped"] = False
            _idempotent_store(session, scope, key, payload, result)
            return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.event.create", "router_inbox",
            normalized_event_id, exc.code, project_id=project_id_for_audit)
        raise


def sweep_unowned_escalations(
    service,
    actor,
    project_id: str,
    *,
    now=None,
    limit: int = 50,
    idempotency_key: str | None,
) -> dict:
    """确定性无主超时扫描：只读取候选后逐条独立事务调用既有挂起入口。"""
    service._precheck_actor_type(actor, "autonomy.escalation.sweep")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise DomainError(
            "validation_error", "limit must be an integer in 1..200", 422)
    if not isinstance(project_id, str) or not project_id.strip():
        raise DomainError("validation_error", "project_id is required", 422)
    key = _require_key(idempotency_key)
    now_iso = _normalize_sweep_now(now)
    payload = {
        "project_id": project_id,
        "now": None if now is None else now_iso,
        "limit": limit,
        "actor_id": actor.actor_id,
    }
    try:
        with service.database.session() as session:
            project = session.get(Project, project_id)
            if project is None:
                raise DomainError("not_found", "project not found", 404)
            service._authorize(
                session, actor, "autonomy.escalation.sweep", project_id)
            replay = _idempotent_lookup(
                session, f"unowned.sweep:{project_id}", key, payload)
            if replay is not None:
                return replay
            candidate_rows = session.execute(
                select(UnownedClaimQueue.id, UnownedClaimQueue.task_id)
                .join(Task, Task.id == UnownedClaimQueue.task_id)
                .where(
                    UnownedClaimQueue.project_id == project_id,
                    UnownedClaimQueue.status == "awaiting_claim",
                    UnownedClaimQueue.timeout_at <= now_iso,
                    Task.current_owner_id.is_(None),
                )
                .order_by(
                    UnownedClaimQueue.timeout_at, UnownedClaimQueue.id)
                .limit(limit)
            ).all()
            candidates = [(row[0], row[1]) for row in candidate_rows]
        suspended: list[dict] = []
        failed: list[dict] = []
        for claim_id, _claim_task_id in candidates:
            try:
                outcome = service.suspend_timed_out_unowned_task(
                    actor,
                    claim_id,
                    process_terminated_verified=False,
                    verify_per_reservation=True,
                    now_override=now_iso,
                    idempotency_key=f"{key}:{claim_id}",
                )
                suspended.append({
                    "claim_entry_id": claim_id,
                    "status": outcome["claim_entry"]["status"],
                    "resource_settlement": (
                        outcome["claim_entry"]["resource_settlement"]),
                })
            except DomainError as exc:
                failed.append({"claim_entry_id": claim_id, "code": exc.code})
        result = {
            "project_id": project_id,
            "now": now_iso,
            "scanned": len(candidates),
            "suspended": suspended,
            "failed": failed,
            "deduped": False,
        }
        with service.database.session() as session, session.begin():
            _idempotent_store(
                session, f"unowned.sweep:{project_id}", key, payload, result)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="unowned.sweep",
                object_type="project",
                object_id=project_id,
                project_id=project_id,
                payload={
                    "scanned": len(candidates),
                    "suspended": [
                        item["claim_entry_id"] for item in suspended
                    ],
                    "failed": failed,
                },
            )
        return result
    except DomainError as exc:
        service._record_rejection(
            actor, "autonomy.sweep", "project", project_id, exc.code,
            project_id=project_id)
        raise
