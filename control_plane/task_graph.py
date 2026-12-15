"""P7-S4 任务图投影与任务边写入（``task_graph``）。

实现冻结契约 §3.2.4 / §3.9 / §3.10 的只读任务图投影 ``get_task_graph`` 与任务边写入
``create_task_link``：

- 只读投影零审计、零写事务；防探测统一 404（任务缺失 / 非成员 / 受限测试员文案严格一致）。
- 写入严格遵循 §3.1 固定校验顺序：身份预检 403 → 形式参数/空幂等键 422 → 存在性/同项目/受限
  测试员 404 → 写授权 403 + Agent Mandate 覆盖 → 幂等回放 → 重复边 409 → 防环/深度 422 → 写事务。
- 拒绝审计一律在退出写锁后独立落账，禁止持写锁开第二连接写审计。

遵循 ADR-08：本模块为内部核心模块，禁 ``Protocol`` / ``ABC`` / ``ABCMeta``。
"""
from __future__ import annotations

import uuid

from sqlalchemy import or_, select

from .models import (
    AcceptanceReview,
    AgentIdentity,
    AgentInstance,
    AgentProfile,
    DelegationRecord,
    EventReference,
    ExecutionAttempt,
    GitDelivery,
    LeaseHandoff,
    MemoryArtifact,
    MemoryReference,
    MergeRecord,
    IdempotencyKey,
    ProjectMembership,
    Task,
    TaskLink,
    TaskMandate,
    TaskRevision,
)
from .service import (
    AGENT,
    ACTION_ROLES,
    DEVELOPER,
    PROJECT_ROLE_CAP,
    SUPREME,
    ActorContext,
    DomainError,
    mandate_is_expired,
    now,
    verify_mandate_chain,
)
from .team_chat import _membership_role, _restricted_tester

_LINK_KINDS = ("subtask", "dependency", "follow_up", "rework")
_WRITE_ACTOR_TYPES = (SUPREME, DEVELOPER, AGENT)
_HIDDEN_FOR_WORKER = ("personal_private", "restricted_test")
_DEPTH_LIMIT = 8


# --------------------------------------------------------------------------- #
# 参数校验
# --------------------------------------------------------------------------- #
def _require_depth(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 8):
        raise DomainError("validation_error", "max_depth is invalid", 422)
    return value


def _require_bool(value) -> bool:
    if not isinstance(value, bool):
        raise DomainError("validation_error", "include_references must be a boolean", 422)
    return value


# --------------------------------------------------------------------------- #
# 只读任务图投影
# --------------------------------------------------------------------------- #
def get_task_graph(service, actor: ActorContext, task_id: str, *,
                   max_depth: int = 4, include_references: bool = True) -> dict:
    max_depth = _require_depth(max_depth)
    include_references = _require_bool(include_references)

    # 防探测：任务缺失 / 非成员 / 全局或项目角色 tester 统一同一 404，零审计零写事务。
    with service.database.session() as session:
        task = session.get(Task, task_id)
        project_id = task.project_id if task is not None else None
        role = _membership_role(session, actor, project_id) if project_id else None
        restricted = _restricted_tester(actor, role) if project_id else (actor.actor_type == "tester")
        member_ok = project_id is not None and (
            actor.actor_type == SUPREME or role is not None)
        probe_miss = task is None or restricted or not member_ok
    if probe_miss:
        raise DomainError("task_link_task_not_found", "task not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "task.graph.read", project_id)

        links = session.execute(
            select(TaskLink).where(TaskLink.project_id == project_id)
        ).scalars().all()
        visited, truncated = _expand(links, task_id, max_depth)
        task_rows = {
            row.id: row for row in session.execute(
                select(Task).where(Task.id.in_(visited))
            ).scalars().all()
        }
        revisions = session.execute(
            select(TaskRevision).where(TaskRevision.task_id == task_id)
            .order_by(TaskRevision.revision_no.desc())
        ).scalars().all()
        revision_no_by_id = {
            row.id: row.revision_no for row in session.execute(
                select(TaskRevision).where(TaskRevision.task_id.in_(visited))
            ).scalars().all()
        }
        attempts = session.execute(
            select(ExecutionAttempt).where(ExecutionAttempt.task_id.in_(visited))
        ).scalars().all()
        delegations = session.execute(
            select(DelegationRecord).where(DelegationRecord.task_id.in_(visited))
        ).scalars().all()
        handoffs = session.execute(
            select(LeaseHandoff).where(LeaseHandoff.task_id.in_(visited))
        ).scalars().all()

        # 关联真实 AgentInstance（delegation 双端 / attempt 实例 / 绑定到子图任务）
        instance_ids: set[str] = set()
        for dlg in delegations:
            instance_ids.add(dlg.parent_instance_id)
            instance_ids.add(dlg.child_instance_id)
        for attempt in attempts:
            if attempt.agent_instance_id:
                instance_ids.add(attempt.agent_instance_id)
        agent_instances = session.execute(
            select(AgentInstance).where(
                or_(AgentInstance.id.in_(instance_ids),
                    AgentInstance.bound_task_id.in_(visited))
            )
        ).scalars().all()
        # 子图内真实门禁事件（验收 / 合并）
        acceptance_reviews = session.execute(
            select(AcceptanceReview).where(AcceptanceReview.task_id.in_(visited))
        ).scalars().all()
        merge_records = session.execute(
            select(MergeRecord).where(MergeRecord.task_id.in_(visited))
        ).scalars().all()

        nodes = _build_nodes(task_rows, visited, attempts, revision_no_by_id,
                             agent_instances, acceptance_reviews, merge_records)
        edges = _build_edges(links, visited, delegations, handoffs,
                             acceptance_reviews, merge_records)
        refs = (_build_references(session, project_id, actor, visited)
                if include_references else [])

        root = task_rows.get(task_id)
        consistency = {
            "task_id": task_id,
            "current_revision_no": root.current_revision_no if root else None,
            "lifecycle_status": root.lifecycle_status if root else None,
        }
        revision_summaries = [
            {
                "revision_no": r.revision_no,
                "revision_id": r.id,
                "title": r.title,
                "created_at": r.created_at,
                "content_hash": r.content_hash,
            }
            for r in revisions
        ]

    return {
        "root_task_id": task_id,
        "project_id": project_id,
        "max_depth": max_depth,
        "root_consistency_key": consistency,
        "nodes": nodes,
        "edges": edges,
        "references": refs,
        "revisions": revision_summaries,
        "truncated": truncated,
    }


def _expand(links, root_id: str, max_depth: int):
    """沿 task_links 双向 BFS 至 max_depth 层，返回 (visited 有序列表, truncated)。"""
    adjacency: dict[str, list[str]] = {}
    for link in links:
        adjacency.setdefault(link.parent_task_id, []).append(link.child_task_id)
        adjacency.setdefault(link.child_task_id, []).append(link.parent_task_id)
    visited = {root_id: 0}
    frontier = [root_id]
    truncated = False
    while frontier:
        nxt: list[str] = []
        for cur in frontier:
            depth = visited[cur]
            for other in adjacency.get(cur, []):
                if other in visited:
                    continue
                if depth + 1 > max_depth:
                    truncated = True
                    continue
                visited[other] = depth + 1
                nxt.append(other)
        frontier = nxt
    ordered = sorted(visited.keys(), key=lambda tid: (visited[tid], tid))
    return ordered, truncated


def _build_nodes(task_rows, visited, attempts, revision_no_by_id,
                 agent_instances, acceptance_reviews, merge_records):
    nodes = []
    for tid in visited:
        row = task_rows.get(tid)
        if row is None:
            continue
        nodes.append({
            "node_id": f"task:{tid}",
            "node_type": "task",
            "task_id": tid,
            "label": row.title,
            "lifecycle_status": row.lifecycle_status,
            "execution_status": row.execution_status,
            "test_status": row.test_status,
            "merge_status": row.merge_status,
            "build_status": row.build_status,
            "release_status": row.release_status,
            "acceptance_status": row.acceptance_status,
            "cancellation_state": row.cancellation_state,
            "current_revision_no": row.current_revision_no,
        })
    for attempt in attempts:
        nodes.append({
            "node_id": f"attempt:{attempt.id}",
            "node_type": "attempt",
            "task_id": attempt.task_id,
            "attempt_id": attempt.id,
            "revision_no": revision_no_by_id.get(attempt.revision_id),
            "fencing_token": attempt.fencing_token,
            "status": attempt.status,
        })
    for inst in agent_instances:
        nodes.append({
            "node_id": f"instance:{inst.id}",
            "node_type": "agent_instance",
            "instance_id": inst.id,
            "task_id": inst.bound_task_id,
            "profile_id": inst.profile_id,
            "lifecycle_status": inst.lifecycle_status,
        })
    for review in acceptance_reviews:
        nodes.append({
            "node_id": f"gate:review:{review.id}",
            "node_type": "gate",
            "gate_kind": "acceptance_review",
            "gate_id": review.id,
            "task_id": review.task_id,
            "verdict": review.verdict,
        })
    for merge in merge_records:
        nodes.append({
            "node_id": f"gate:merge:{merge.id}",
            "node_type": "gate",
            "gate_kind": "merge_record",
            "gate_id": merge.id,
            "task_id": merge.task_id,
        })
    nodes.sort(key=lambda item: item["node_id"])
    return nodes


def _build_edges(links, visited, delegations, handoffs,
                 acceptance_reviews, merge_records):
    visited_set = set(visited)
    edges = []
    for link in links:
        if link.parent_task_id in visited_set and link.child_task_id in visited_set:
            edges.append({
                "edge_id": link.link_id,
                "source": f"task:{link.parent_task_id}",
                "target": f"task:{link.child_task_id}",
                "edge_kind": link.link_kind,
                "link_kind": link.link_kind,
            })
    for dlg in delegations:
        edges.append({
            "edge_id": f"delegation:{dlg.delegation_id}",
            "source": f"instance:{dlg.parent_instance_id}",
            "target": f"instance:{dlg.child_instance_id}",
            "edge_kind": "delegation",
        })
    for hop in handoffs:
        if not hop.from_attempt_id:
            continue
        edges.append({
            "edge_id": f"handoff:{hop.id}",
            "source": f"attempt:{hop.from_attempt_id}",
            "target": f"attempt:{hop.to_attempt_id}",
            "edge_kind": "handoff",
        })
    for review in acceptance_reviews:
        edges.append({
            "edge_id": f"gate:review:{review.id}",
            "source": f"gate:review:{review.id}",
            "target": f"task:{review.task_id}",
            "edge_kind": "gate",
        })
    for merge in merge_records:
        edges.append({
            "edge_id": f"gate:merge:{merge.id}",
            "source": f"gate:merge:{merge.id}",
            "target": f"task:{merge.task_id}",
            "edge_kind": "gate",
        })
    edges.sort(key=lambda item: item["edge_id"])
    return edges


def _memory_visible(actor: ActorContext, artifact) -> bool:
    if artifact is None:
        return True
    scope = artifact.visibility_scope
    if actor.actor_type == "worker_service":
        return scope not in _HIDDEN_FOR_WORKER
    if scope == "personal_private":
        # 仅 owner 本人或 SUPREME 可见 personal_private
        if actor.actor_type == SUPREME:
            return True
        return artifact.created_by == actor.actor_id
    return True


def _build_references(session, project_id: str, actor: ActorContext, visited):
    visited_set = set(visited)
    references = []
    event_refs = session.execute(
        select(EventReference).where(EventReference.project_id == project_id)
    ).scalars().all()
    for ref in event_refs:
        # 仅保留与当前子图相关的引用（source/target 属于 visited）
        if (ref.source_object_id not in visited_set
                and ref.target_object_id not in visited_set):
            continue
        references.append({
            "ref_id": ref.ref_id,
            "ref_type": "event",
            "target_object_type": ref.target_object_type,
            "target_object_id": ref.target_object_id,
            "relation": ref.relation,
        })
    mem_refs = session.execute(
        select(MemoryReference).where(MemoryReference.project_id == project_id)
    ).scalars().all()
    for ref in mem_refs:
        # 仅保留指向当前子图任务的引用
        if ref.target_object_id not in visited_set:
            continue
        artifact = session.get(MemoryArtifact, ref.source_artifact_id)
        if not _memory_visible(actor, artifact):
            continue
        references.append({
            "ref_id": ref.mem_ref_id,
            "ref_type": "memory",
            "target_object_type": ref.target_object_type,
            "target_object_id": ref.target_object_id,
            "relation": ref.relation,
        })
    references.sort(key=lambda item: item["ref_id"])
    return references


# --------------------------------------------------------------------------- #
# 任务边写入
# --------------------------------------------------------------------------- #
def _audit_forbidden(service, actor: ActorContext, action: str, reason: str,
                     project_id: str | None = None) -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="auth.forbidden",
            object_type="auth",
            object_id=actor.actor_id,
            project_id=project_id,
            payload={"attempted_action": action, "reason": reason},
        )


def _agent_mandate_denial(service, actor: ActorContext, parent_task: Task) -> str | None:
    with service.database.session() as session:
        mandates = session.execute(
            select(TaskMandate).where(
                TaskMandate.project_id == parent_task.project_id,
                TaskMandate.task_id == parent_task.id,
                TaskMandate.revision_id == parent_task.current_revision_id,
                TaskMandate.status == "active",
            )
        ).scalars().all()
        if not mandates:
            return "mandate_required"
        profiles = session.execute(
            select(AgentProfile).where(
                AgentProfile.project_id == parent_task.project_id,
                AgentProfile.agent_identity_id == actor.actor_id,
                AgentProfile.status == "active",
            )
        ).scalars().all()
        active_profile_ids = {profile.id for profile in profiles}
        scoped = []
        for mandate in mandates:
            if "task.link.write" not in (mandate.allowed_actions or []):
                continue
            # 同 actor 可能拥有多个 active Profile，逐一匹配 target_profile_id
            if mandate.target_profile_id and mandate.target_profile_id not in active_profile_ids:
                continue
            scoped.append(mandate)
        if not scoped:
            return "mandate_scope_exceeded"
        allowed_roles = ACTION_ROLES["task.link.write"]
        for mandate in scoped:
            grantor = session.get(AgentIdentity, mandate.human_grantor_id)
            if grantor is None or grantor.status != "active" or grantor.kind != "human":
                continue
            # SUPREME 签发人免除 ProjectMembership 校验；其余需活跃成员且角色可达 task.link.write
            if grantor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == parent_task.project_id,
                        ProjectMembership.actor_id == mandate.human_grantor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    continue
                if PROJECT_ROLE_CAP.get(membership.project_role) not in allowed_roles:
                    continue
            if mandate_is_expired(mandate):
                continue
            try:
                verify_mandate_chain(session, mandate)
            except DomainError:
                continue
            return None
        for mandate in scoped:
            if mandate_is_expired(mandate):
                return "mandate_expired"
        return "mandate_revoked"


def _directed_edges(links):
    return [(link.parent_task_id, link.child_task_id) for link in links]


def _reaches(links, start: str, target: str) -> bool:
    adjacency: dict[str, list[str]] = {}
    for parent, child in _directed_edges(links):
        adjacency.setdefault(parent, []).append(child)
    stack = [start]
    seen: set[str] = set()
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(adjacency.get(node, []))
    return False


def _max_ancestor_depth(links, node: str) -> int:
    reverse: dict[str, list[str]] = {}
    for parent, child in _directed_edges(links):
        reverse.setdefault(child, []).append(parent)
    best = 0

    def walk(cur: str, depth: int, seen: set[str]) -> None:
        nonlocal best
        if depth > best:
            best = depth
        for parent in reverse.get(cur, []):
            if parent in seen:
                continue
            walk(parent, depth + 1, seen | {parent})

    walk(node, 0, {node})
    return best


def _max_descendant_depth(links, node: str) -> int:
    forward: dict[str, list[str]] = {}
    for parent, child in _directed_edges(links):
        forward.setdefault(parent, []).append(child)
    best = 0

    def walk(cur: str, depth: int, seen: set[str]) -> None:
        nonlocal best
        if depth > best:
            best = depth
        for child in forward.get(cur, []):
            if child in seen:
                continue
            walk(child, depth + 1, seen | {child})

    walk(node, 0, {node})
    return best


def _link_dict(link: TaskLink) -> dict:
    return {
        "link_id": link.link_id,
        "project_id": link.project_id,
        "parent_task_id": link.parent_task_id,
        "child_task_id": link.child_task_id,
        "link_kind": link.link_kind,
        "created_by": link.created_by,
        "created_at": link.created_at,
    }


def create_task_link(service, actor: ActorContext, task_id: str, *,
                     payload: dict, idempotency_key: str | None) -> dict:
    # 1) 身份预检 403（WORKER / 全局 TESTER），对存在与缺失任务完全一致，零探测差异。
    if actor.actor_type not in _WRITE_ACTOR_TYPES:
        service._deny(actor, "task.link.write", None, "role not allowed")

    # 2) 形式参数 / 空幂等键 422
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload is invalid", 422)
    if set(payload.keys()) - {"child_task_id", "link_kind", "idempotency_key"}:
        raise DomainError("validation_error", "payload contains unknown fields", 422)
    if (not isinstance(idempotency_key, str) or not idempotency_key.strip()
            or len(idempotency_key.strip()) > 128):
        raise DomainError("validation_error", "idempotency_key is required", 422)
    key = idempotency_key.strip()
    child_task_id = payload.get("child_task_id")
    if (not isinstance(child_task_id, str) or not child_task_id.strip()
            or len(child_task_id.strip()) > 128):
        raise DomainError("validation_error", "child_task_id is invalid", 422)
    child_task_id = child_task_id.strip()
    link_kind = payload.get("link_kind")
    if link_kind not in _LINK_KINDS:
        raise DomainError("validation_error", "link_kind is invalid", 422)

    # 3) 对象存在性、同项目归属与项目角色 tester 防探测 404
    with service.database.session() as session:
        parent_task = session.get(Task, task_id)
        parent_role = _membership_role(session, actor, parent_task.project_id) \
            if parent_task is not None else None
        child_task = session.get(Task, child_task_id)
        restricted = _restricted_tester(actor, parent_role) if parent_task is not None else False
        parent_missing = parent_task is None or (
            actor.actor_type != SUPREME and parent_role is None)
    if parent_missing:
        raise DomainError("task_link_task_not_found", "task not found", 404)
    if restricted:
        # 锁外落拒绝审计；project_id NULL、载荷仅动作与原因，不含任务 ID。
        _audit_forbidden(service, actor, "task.link.write", "restricted tester scope")
        raise DomainError("task_link_task_not_found", "task not found", 404)
    if child_task is None or child_task.project_id != parent_task.project_id:
        raise DomainError("task_link_task_not_found", "task not found", 404)
    project_id = parent_task.project_id

    # 4) 写授权 403 + Agent Mandate 覆盖校验
    with service.database.session() as session:
        service._authorize(session, actor, "task.link.write", project_id)
    if actor.actor_type == AGENT:
        denial = _agent_mandate_denial(service, actor, parent_task)
        if denial is not None:
            _audit_forbidden(service, actor, "task.link.write", denial, project_id)
            raise DomainError(denial, f"agent mandate check failed: {denial}", 403)

    # 5) 写事务内幂等回放（先于 task_link_exists 409）与业务约束
    idem_scope = f"task_link:{project_id}:{task_id}"
    hash_payload = {
        "project_id": project_id,
        "parent_task_id": task_id,
        "child_task_id": child_task_id,
        "link_kind": link_kind,
        "created_by": actor.actor_id,
    }
    with service._immediate_write_session() as session:
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == key,
            )
        ).scalar_one_or_none()

        def action():
            links = session.execute(
                select(TaskLink).where(TaskLink.project_id == project_id)
            ).scalars().all()
            duplicate = next(
                (lnk for lnk in links
                 if lnk.parent_task_id == task_id
                 and lnk.child_task_id == child_task_id
                 and lnk.link_kind == link_kind),
                None,
            )
            if duplicate is not None:
                raise DomainError("task_link_exists", "task link already exists", 409)
            if task_id == child_task_id or _reaches(links, child_task_id, task_id):
                raise DomainError("task_link_cycle", "task link would create a cycle", 422)
            depth = (_max_ancestor_depth(links, task_id) + 1
                     + _max_descendant_depth(links, child_task_id))
            if depth > _DEPTH_LIMIT:
                raise DomainError(
                    "task_link_depth_exceeded", "task link depth exceeds 8", 422)
            link = TaskLink(
                link_id=f"TLNK-{uuid.uuid4().hex[:16]}",
                project_id=project_id,
                parent_task_id=task_id,
                child_task_id=child_task_id,
                link_kind=link_kind,
                created_by=actor.actor_id,
                created_at=now(),
            )
            session.add(link)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="task.link.created",
                object_type="task_link",
                object_id=link.link_id,
                project_id=project_id,
                payload={
                    "parent_task_id": task_id,
                    "child_task_id": child_task_id,
                    "link_kind": link_kind,
                },
            )
            return {"link": _link_dict(link)}

        result = service._idempotent(session, idem_scope, key, hash_payload, action)

    result = dict(result)
    result["deduped"] = existing is not None
    return result
