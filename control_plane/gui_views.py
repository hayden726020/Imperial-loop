"""P7-S2/S4 只读聚合投影（gui_views）。

- ``get_workbench_dashboard``：P7-S2 个人工作台聚合（冻结契约 §3.2.5）。
- ``get_task_board``：P7-S4 任务中台（§3.2.4），我的任务优先排序、六维独立状态、
  权威交付/验收角标、筛选与受限测试员收窄；只读、零审计、零写事务。

遵循 ADR-08 §5.2 内部核心模块约束（禁 Protocol/ABC）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from .models import (
    AcceptanceReview,
    AgentInstance,
    AgentProfile,
    DelegationRecord,
    ExecutionAttempt,
    GitDelivery,
    MergeRecord,
    Project,
    Task,
    TaskEvent,
    TaskRevision,
    WorkbenchConversation,
)
from .service import SUPREME, ActorContext, DomainError
from .team_chat import _conv, _membership_role, _restricted_tester

_SIX_DIM_FIELDS = (
    "lifecycle_status", "execution_status", "test_status", "merge_status",
    "build_status", "release_status", "acceptance_status",
)


def get_workbench_dashboard(service, actor: ActorContext, project_id: str) -> dict:
    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)
    if restricted:
        return {
            "project_id": project_id,
            "conversations": [],
            "summary": {"restricted_scope": True, "conversation_count": 0},
        }

    with service.database.session() as session:
        service._authorize(session, actor, "gui.workbench.read", project_id)
        stmt = select(WorkbenchConversation).where(
            WorkbenchConversation.project_id == project_id)
        if actor.actor_type != SUPREME:
            stmt = stmt.where(WorkbenchConversation.owner_actor_id == actor.actor_id)
        conv_rows = session.execute(
            stmt.order_by(WorkbenchConversation.updated_at.desc()).limit(20)
        ).scalars().all()
        task_rows = session.execute(
            select(Task).where(Task.project_id == project_id).limit(200)
        ).scalars().all()

    conversations = [_conv(row) for row in conv_rows]
    open_tasks = sum(
        1 for task in task_rows
        if getattr(task, "lifecycle_status", None) not in ("accepted", "cancelled")
    )
    return {
        "project_id": project_id,
        "conversations": conversations,
        "summary": {
            "conversation_count": len(conversations),
            "total_task_count": len(task_rows),
            "open_task_count": open_tasks,
        },
    }


# --------------------------------------------------------------------------- #
# P7-S4 任务中台
# --------------------------------------------------------------------------- #
def _normalize_dt(value) -> datetime | None:
    """把 ISO-8601 字符串归一化为 UTC aware datetime；支持 Z 后缀与 naive 输入。"""
    if value is None or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_time(value, *, name: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DomainError("validation_error", f"{name} is invalid", 422)
    parsed = _normalize_dt(value)
    if parsed is None:
        raise DomainError("validation_error", f"{name} is not ISO-8601", 422)
    return parsed


def _time_in_range(task: Task, start: datetime | None, end: datetime | None) -> bool:
    for raw in (task.created_at, task.updated_at):
        moment = _normalize_dt(raw)
        if moment is None:
            continue
        if start is not None and moment < start:
            continue
        if end is not None and moment > end:
            continue
        return True
    return False


def _participant_actor_ids(session, task: Task) -> set[str]:
    ids: set[str] = set()
    for value in (task.initiator_id, task.created_by,
                  task.current_owner_id, task.owner_actor_id):
        if value:
            ids.add(value)
    for attempt in session.execute(
        select(ExecutionAttempt).where(ExecutionAttempt.task_id == task.id)
    ).scalars().all():
        if attempt.agent_id:
            ids.add(attempt.agent_id)
        if attempt.agent_instance_id:
            instance = session.get(AgentInstance, attempt.agent_instance_id)
            if instance is not None and instance.created_by:
                ids.add(instance.created_by)
    for dlg in session.execute(
        select(DelegationRecord).where(DelegationRecord.task_id == task.id)
    ).scalars().all():
        for instance_id in (dlg.parent_instance_id, dlg.child_instance_id):
            instance = session.get(AgentInstance, instance_id)
            if instance is not None and instance.created_by:
                ids.add(instance.created_by)
    for event in session.execute(
        select(TaskEvent).where(TaskEvent.task_id == task.id)
    ).scalars().all():
        if event.actor_id:
            ids.add(event.actor_id)
    return ids


def _task_profile_ids(session, task: Task, participant_actor_ids: set[str]) -> set[str]:
    profile_ids: set[str] = set()
    for attempt in session.execute(
        select(ExecutionAttempt).where(ExecutionAttempt.task_id == task.id)
    ).scalars().all():
        if attempt.agent_instance_id:
            instance = session.get(AgentInstance, attempt.agent_instance_id)
            if instance is not None:
                profile_ids.add(instance.profile_id)
    for dlg in session.execute(
        select(DelegationRecord).where(DelegationRecord.task_id == task.id)
    ).scalars().all():
        for instance_id in (dlg.parent_instance_id, dlg.child_instance_id):
            instance = session.get(AgentInstance, instance_id)
            if instance is not None:
                profile_ids.add(instance.profile_id)
    if participant_actor_ids:
        for profile in session.execute(
            select(AgentProfile).where(
                AgentProfile.agent_identity_id.in_(participant_actor_ids))
        ).scalars().all():
            profile_ids.add(profile.id)
    return profile_ids


def _task_item(session, task: Task, is_mine: bool) -> dict:
    # 权威验收：必须绑定“当前版本”的通过记录，且 acceptance_status == passed
    passed_review = session.execute(
        select(AcceptanceReview).where(
            AcceptanceReview.task_id == task.id,
            AcceptanceReview.revision_id == task.current_revision_id,
            AcceptanceReview.verdict == "passed",
        )
    ).scalars().first()
    acceptance_passed = (
        task.acceptance_status == "passed"
        and task.current_revision_id is not None
        and passed_review is not None
    )
    # 权威交付：仅认已合并记录，且绑定当前版本或任务 merge_status == merged
    merge_record = session.execute(
        select(MergeRecord).where(MergeRecord.task_id == task.id)
    ).scalars().first()
    merge_is_current = merge_record is not None and (
        merge_record.revision_id == task.current_revision_id
        or task.merge_status == "merged")
    is_delivered = acceptance_passed and merge_is_current
    delivery = session.execute(
        select(GitDelivery).where(GitDelivery.task_id == task.id)
    ).scalars().first()
    has_unaccepted_delivery = delivery is not None and not acceptance_passed
    revisions = session.execute(
        select(TaskRevision).where(TaskRevision.task_id == task.id)
        .order_by(TaskRevision.revision_no.desc())
    ).scalars().all()

    item = {
        "task_id": task.id,
        "project_id": task.project_id,
        "title": task.title,
        "priority": task.priority,
        "priority_band": task.priority_band,
        "difficulty": task.difficulty,
        "current_revision_no": task.current_revision_no,
        "current_revision_id": task.current_revision_id,
        "version": task.version,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "is_mine": is_mine,
        "cancellation_state": task.cancellation_state,
        "acceptance_passed": acceptance_passed,
        "is_delivered": is_delivered,
        "has_unaccepted_delivery": has_unaccepted_delivery,
        "revisions": [
            {
                "revision_no": rev.revision_no,
                "revision_id": rev.id,
                "title": rev.title,
                "created_at": rev.created_at,
                "content_hash": rev.content_hash,
            }
            for rev in revisions
        ],
    }
    for field in _SIX_DIM_FIELDS:
        item[field] = getattr(task, field)
    return item


def _require_optional_str(value, *, name: str, max_length: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > max_length:
        raise DomainError("validation_error", f"{name} is invalid", 422)
    return value


def get_task_board(service, actor: ActorContext, project_id: str, *,
                   member_id: str | None = None, profile_id: str | None = None,
                   priority: str | None = None, status: str | None = None,
                   time_from: str | None = None, time_to: str | None = None,
                   limit: int = 50, offset: int = 0) -> dict:
    # 服务层双重校验查询参数
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 200):
        raise DomainError("validation_error", "limit is invalid", 422)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    member_id = _require_optional_str(member_id, name="member_id", max_length=128)
    profile_id = _require_optional_str(profile_id, name="profile_id", max_length=128)
    priority = _require_optional_str(priority, name="priority", max_length=32)
    status = _require_optional_str(status, name="status", max_length=64)
    start = _parse_time(time_from, name="time_from")
    end = _parse_time(time_to, name="time_to")
    if start is not None and end is not None and start > end:
        raise DomainError("validation_error", "time_from must be <= time_to", 422)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)
    if restricted:
        return {
            "project_id": project_id,
            "tasks": [],
            "total": 0,
            "my_task_count": 0,
            "limit": limit,
            "offset": offset,
            "restricted_scope": True,
        }

    with service.database.session() as session:
        service._authorize(session, actor, "gui.task_board.read", project_id)
        tasks = session.execute(
            select(Task).where(Task.project_id == project_id)
        ).scalars().all()

        items = []
        for task in tasks:
            actors = _participant_actor_ids(session, task)
            is_mine = actor.actor_id in actors
            if member_id is not None and member_id not in actors:
                continue
            if profile_id is not None:
                profiles = _task_profile_ids(session, task, actors)
                if profile_id not in profiles:
                    continue
            if priority is not None and priority not in (task.priority, task.priority_band):
                continue
            if status is not None and task.lifecycle_status != status:
                continue
            if (start is not None or end is not None) and not _time_in_range(task, start, end):
                continue
            items.append(_task_item(session, task, is_mine))

    total = len(items)
    my_task_count = sum(1 for item in items if item["is_mine"])
    # 我的任务优先；组内 updated_at DESC，id ASC（稳定）
    items.sort(key=lambda item: item["task_id"])
    items.sort(key=lambda item: item["updated_at"], reverse=True)
    items.sort(key=lambda item: 0 if item["is_mine"] else 1)
    window = items[offset:offset + limit]

    return {
        "project_id": project_id,
        "tasks": window,
        "total": total,
        "my_task_count": my_task_count,
        "limit": limit,
        "offset": offset,
        "restricted_scope": False,
    }
