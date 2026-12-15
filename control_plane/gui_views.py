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
    BugCase,
    BugCaseFixTask,
    BugReport,
    BugRetestRecord,
    BugTargetRelease,
    DelegationRecord,
    EventReference,
    ExecutionAttempt,
    GitDelivery,
    MemoryArtifact,
    MergeRecord,
    Project,
    ProjectMembership,
    RouterInbox,
    Task,
    TaskEvent,
    TaskRevision,
    WorkbenchConversation,
)
from .service import SUPREME, WORKER, ActorContext, DomainError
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


# --------------------------------------------------------------------------- #
# P7-S5 问题反馈域（Bug 中心 / 详情）与受限测试员范围隔离辅助
# --------------------------------------------------------------------------- #
def _role_in_project(session, actor: ActorContext, project_id: str) -> str | None:
    if actor.actor_type == SUPREME:
        return SUPREME
    membership = session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()
    return membership.project_role if membership is not None else None


def _is_restricted_tester(session, actor: ActorContext, project_id: str) -> bool:
    return _restricted_tester(actor, _role_in_project(session, actor, project_id))


def _bug_authorized_case_ids(session, actor: ActorContext, project_id: str) -> set[str]:
    """受限测试员在指定项目内可见的 bug_case 集合（报告人 / 复测人 / 已绑定目标版本）。

    三条查询均显式限定 ``project_id``，杜绝跨项目 ``BugTargetRelease`` 污染授权集合。
    """
    ids: set[str] = set()
    for (cid,) in session.execute(
        select(BugReport.case_id).where(
            BugReport.reporter_actor_id == actor.actor_id,
            BugReport.project_id == project_id,
        )
    ).all():
        ids.add(cid)
    for (cid,) in session.execute(
        select(BugRetestRecord.bug_case_id).where(
            BugRetestRecord.tester_actor_id == actor.actor_id,
            BugRetestRecord.project_id == project_id,
        )
    ).all():
        ids.add(cid)
    for (cid,) in session.execute(
        select(BugTargetRelease.bug_case_id).where(
            BugTargetRelease.project_id == project_id)
    ).all():
        ids.add(cid)
    return ids


def _bug_authorized_fix_task_ids(session, actor: ActorContext, project_id: str) -> set[str]:
    authed = _bug_authorized_case_ids(session, actor, project_id)
    if not authed:
        return set()
    rows = session.execute(
        select(BugCaseFixTask.fix_task_id).where(
            BugCaseFixTask.bug_case_id.in_(authed))
    ).all()
    return {row[0] for row in rows}


def bug_artifact_authorized(session, actor: ActorContext, artifact) -> bool:
    """受限测试员是否有权读取某附件（须为 restricted_test 且关联其授权 case 的 fix task）。"""
    if artifact is None or artifact.task_id is None:
        return False
    if artifact.visibility_scope != "restricted_test":
        return False
    return artifact.task_id in _bug_authorized_fix_task_ids(
        session, actor, artifact.project_id)


def bug_delivery_authorized(session, actor: ActorContext, delivery) -> bool:
    """受限测试员是否有权读取某交付（须为授权 case 的目标版本/复测交付）。"""
    if delivery is None:
        return False
    authed = _bug_authorized_case_ids(session, actor, delivery.project_id)
    if not authed:
        return False
    linked = session.execute(
        select(BugTargetRelease.id).where(
            BugTargetRelease.delivery_id == delivery.id,
            BugTargetRelease.bug_case_id.in_(authed),
        )
    ).first()
    if linked is not None:
        return True
    linked = session.execute(
        select(BugRetestRecord.id).where(
            BugRetestRecord.delivery_id == delivery.id,
            BugRetestRecord.bug_case_id.in_(authed),
        )
    ).first()
    return linked is not None


def audit_restricted_forbidden(service, actor: ActorContext, action: str) -> None:
    """锁外落 ``auth.forbidden`` 拒绝审计（``project_id`` 恒为 NULL，§3.6）。"""
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="auth.forbidden",
            object_type="auth",
            object_id=actor.actor_id,
            project_id=None,
            payload={"attempted_action": action, "reason": "restricted tester scope"},
        )


def _first_report_target_env(session, case_id: str) -> str | None:
    report = session.execute(
        select(BugReport)
        .where(BugReport.case_id == case_id)
        .order_by(BugReport.created_at.asc(), BugReport.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    return report.target_env if report is not None else None


def _bug_case_target_envs(session, case_id: str) -> set[str]:
    """case 关联的全部 target_env（报告 + 目标版本），与中心展示/筛选口径一致。"""
    envs: set[str] = set()
    for (env,) in session.execute(
        select(BugReport.target_env).where(BugReport.case_id == case_id)
    ).all():
        if env:
            envs.add(env)
    for (env,) in session.execute(
        select(BugTargetRelease.target_env).where(
            BugTargetRelease.bug_case_id == case_id)
    ).all():
        if env:
            envs.add(env)
    return envs


def _bug_reports(session, case_id: str):
    return session.execute(
        select(BugReport)
        .where(BugReport.case_id == case_id)
        .order_by(BugReport.created_at.asc(), BugReport.id.asc())
    ).scalars().all()


def _distinct_reporters(reports) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for report in reports:
        if report.reporter_actor_id not in seen:
            seen.add(report.reporter_actor_id)
            ordered.append(report.reporter_actor_id)
    return sorted(ordered)


def _bug_center_item(session, case) -> dict:
    from . import bugs

    reports = _bug_reports(session, case.id)
    fix_status = None
    if case.current_fix_task_id:
        task = session.get(Task, case.current_fix_task_id)
        fix_status = task.lifecycle_status if task is not None else None
    releases = session.execute(
        select(BugTargetRelease)
        .where(BugTargetRelease.bug_case_id == case.id)
        .order_by(BugTargetRelease.bound_at.desc(), BugTargetRelease.id.desc())
    ).scalars().all()
    latest_release = releases[0] if releases else None
    retests = session.execute(
        select(BugRetestRecord)
        .where(BugRetestRecord.bug_case_id == case.id)
        .order_by(BugRetestRecord.created_at.desc(), BugRetestRecord.id.desc())
    ).scalars().all()
    latest_retest = retests[0] if retests else None
    return {
        "case_id": case.id,
        "project_id": case.project_id,
        "title": case.title,
        "status": case.status,
        "module_key": case.module_key,
        "fingerprint_sha256": case.fingerprint_sha256,
        "dedup_key": case.dedup_key,
        "report_count": case.report_count,
        "fix_round": case.fix_round,
        "retest_fail_count": case.retest_fail_count,
        "current_fix_task_id": case.current_fix_task_id,
        "current_fix_task_status": fix_status,
        "closed_at": case.closed_at,
        "created_at": case.created_at,
        "updated_at": case.updated_at,
        "version": case.version,
        "reporters": _distinct_reporters(reports),
        "target_releases": [bugs._target_release_view(row) for row in releases],
        "version_tag": latest_release.version_tag if latest_release else None,
        "target_env": (latest_release.target_env if latest_release
                       else _first_report_target_env(session, case.id)),
        "latest_retest": bugs._retest_view(latest_retest) if latest_retest else None,
        "verdict": latest_retest.verdict if latest_retest else None,
    }


def get_bug_center(service, actor: ActorContext, project_id: str, *,
                   status: str | None = None, module_key: str | None = None,
                   target_env: str | None = None, reporter_actor_id: str | None = None,
                   limit: int = 50, offset: int = 0) -> dict:
    from . import bugs

    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 200):
        raise DomainError("validation_error", "limit is invalid", 422)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    status = _require_optional_str(status, name="status", max_length=64)
    module_key = _require_optional_str(module_key, name="module_key", max_length=64)
    target_env = _require_optional_str(target_env, name="target_env", max_length=200)
    reporter_actor_id = _require_optional_str(
        reporter_actor_id, name="reporter_actor_id", max_length=128)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        if project is None or not member_ok:
            raise DomainError("project_not_found", "project not found", 404)
        bugs._authorize_readonly(
            service, session, actor, "gui.bug_center.read", project_id)
        authed = (_bug_authorized_case_ids(session, actor, project_id)
                  if restricted else None)
        rows = session.execute(
            select(BugCase).where(BugCase.project_id == project_id)
        ).scalars().all()
        items = []
        for case in rows:
            if restricted and case.id not in authed:
                continue
            if status is not None and case.status != status:
                continue
            if module_key is not None and case.module_key != module_key:
                continue
            if target_env is not None and target_env not in _bug_case_target_envs(
                    session, case.id):
                continue
            if reporter_actor_id is not None:
                has = session.execute(
                    select(BugReport.id).where(
                        BugReport.case_id == case.id,
                        BugReport.reporter_actor_id == reporter_actor_id,
                    )
                ).first()
                if has is None:
                    continue
            items.append(_bug_center_item(session, case))

    total = len(items)
    items.sort(key=lambda item: item["case_id"])
    items.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    window = items[offset:offset + limit]
    return {
        "project_id": project_id,
        "items": window,
        "total": total,
        "limit": limit,
        "offset": offset,
        "restricted_scope": bool(restricted),
    }


def _build_fix_task_items(session, links) -> list[dict]:
    from . import bugs

    result = []
    for link in links:
        task = session.get(Task, link.fix_task_id)
        delivery = session.execute(
            select(GitDelivery)
            .where(GitDelivery.task_id == link.fix_task_id)
            .order_by(GitDelivery.created_at.desc(), GitDelivery.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        item = dict(bugs._link_view(link))
        item["task_status"] = task.lifecycle_status if task is not None else None
        item["acceptance_status"] = task.acceptance_status if task is not None else None
        item["delivery"] = None
        if delivery is not None:
            item["delivery"] = {
                "delivery_id": delivery.id,
                "head_sha": delivery.head_sha,
                "pr_number": delivery.pr_number,
                "pr_url": delivery.pr_url,
                "summary": delivery.diff_summary,
            }
        result.append(item)
    return result


def _build_origin_messages(session, case, fix_task_ids) -> list[dict]:
    object_ids = {case.id} | set(fix_task_ids)
    allowed_types = ("bug_case", "task")
    refs = session.execute(
        select(EventReference).where(
            (EventReference.source_object_type.in_(allowed_types)
             & EventReference.source_object_id.in_(object_ids))
            | (EventReference.target_object_type.in_(allowed_types)
               & EventReference.target_object_id.in_(object_ids))
        )
    ).scalars().all()
    event_ids = [ref.source_event_id for ref in refs if ref.source_event_id]
    messages = []
    seen: set[str] = set()
    for event_id in event_ids:
        if event_id in seen:
            continue
        seen.add(event_id)
        event = session.get(RouterInbox, event_id)
        if event is None:
            continue
        messages.append({
            "event_id": event.event_id,
            "event_type": event.event_type,
            "sender_actor_id": event.sender_actor_id,
            "created_at": event.created_at,
            "redacted": True,
        })
    return messages


def _build_attachments(session, links, actor: ActorContext,
                       *, restricted: bool = False) -> list[dict]:
    fix_task_ids = {link.fix_task_id for link in links}
    if not fix_task_ids:
        return []
    rows = session.execute(
        select(MemoryArtifact).where(MemoryArtifact.task_id.in_(fix_task_ids))
    ).scalars().all()
    projection = []
    for artifact in rows:
        if actor.actor_type == WORKER and artifact.visibility_scope == "restricted_test":
            continue
        # 受限测试员仅返回复测必需附件（restricted_test），其余范围一律不投影
        if restricted and artifact.visibility_scope != "restricted_test":
            continue
        # 个人私有附件仅本人可见（SUPREME 除外）
        if (artifact.visibility_scope == "personal_private"
                and actor.actor_type != SUPREME
                and artifact.created_by != actor.actor_id):
            continue
        projection.append({
            "artifact_id": artifact.artifact_id,
            "artifact_kind": artifact.artifact_kind,
            "storage_mode": artifact.storage_mode,
            "storage_sha256": artifact.storage_sha256,
            "byte_size": artifact.byte_size,
            "visibility_scope": artifact.visibility_scope,
            "created_at": artifact.created_at,
        })
    return projection


def get_bug_case_detail(service, actor: ActorContext, case_id: str) -> dict:
    from . import bugs

    project_missing = False
    denied = False
    payload = None
    with service.database.session() as session:
        case = session.get(BugCase, case_id)
        if case is None:
            project_missing = True
        else:
            role = _membership_role(session, actor, case.project_id)
            member_ok = actor.actor_type == SUPREME or role is not None
            if not member_ok:
                project_missing = True
            else:
                restricted = _restricted_tester(actor, role)
                if restricted and case.id not in _bug_authorized_case_ids(
                        session, actor, case.project_id):
                    denied = True
                else:
                    bugs._authorize_readonly(
                        service, session, actor, "gui.bug_detail.read", case.project_id)
                    payload = _assemble_bug_detail(
                        session, case, actor, restricted=restricted)

    if project_missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        audit_restricted_forbidden(service, actor, "gui.bug_detail.read")
        raise DomainError("not_found", "bug case not found", 404)
    return payload


def _assemble_bug_detail(session, case, actor: ActorContext,
                         *, restricted: bool = False) -> dict:
    from . import bugs

    reports = _bug_reports(session, case.id)
    links = session.execute(
        select(BugCaseFixTask)
        .where(BugCaseFixTask.bug_case_id == case.id)
        .order_by(BugCaseFixTask.fix_round.asc())
    ).scalars().all()
    releases = session.execute(
        select(BugTargetRelease)
        .where(BugTargetRelease.bug_case_id == case.id)
        .order_by(BugTargetRelease.bound_at.asc(), BugTargetRelease.id.asc())
    ).scalars().all()
    retests = session.execute(
        select(BugRetestRecord)
        .where(BugRetestRecord.bug_case_id == case.id)
        .order_by(BugRetestRecord.retest_round.asc(), BugRetestRecord.created_at.asc())
    ).scalars().all()
    fix_task_ids = {link.fix_task_id for link in links}
    return {
        "case": bugs._case_view(case),
        "reports": [bugs._report_view(row) for row in reports],
        "reporters": _distinct_reporters(reports),
        "fix_tasks": _build_fix_task_items(session, links),
        "target_releases": [bugs._target_release_view(row) for row in releases],
        "retests": [bugs._retest_view(row) for row in retests],
        "closure": {"status": case.status, "closed_at": case.closed_at},
        "origin_messages": _build_origin_messages(session, case, fix_task_ids),
        "attachments": _build_attachments(session, links, actor, restricted=restricted),
    }
