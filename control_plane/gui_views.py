"""P7-S2/S4 只读聚合投影（gui_views）。

- ``get_workbench_dashboard``：P7-S2 个人工作台聚合（冻结契约 §3.2.5）。
- ``get_task_board``：P7-S4 任务中台（§3.2.4），我的任务优先排序、六维独立状态、
  权威交付/验收角标、筛选与受限测试员收窄；只读、零审计、零写事务。

遵循 ADR-08 §5.2 内部核心模块约束（禁 Protocol/ABC）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from .models import (
    AcceptanceReview,
    AccountPoolEntry,
    AgentInstance,
    AgentProfile,
    AgentSession,
    AuditEvent,
    BranchProtectionEvidence,
    BudgetLedgerEvent,
    BudgetPool,
    BudgetReservation,
    BugCase,
    BugCaseFixTask,
    BugReport,
    BugRetestRecord,
    BugTargetRelease,
    CapabilityEvidenceRecord,
    CiCheckResult,
    DelegationRecord,
    DeliveryModuleSnapshot,
    EnvironmentActiveRelease,
    EventDelivery,
    EventReference,
    ExecutionAttempt,
    ExecutionLease,
    GitDelivery,
    KnowledgeEntry,
    KnowledgeEntryVersion,
    KnowledgeSkillEvent,
    KnowledgeSkillRef,
    LeaseHandoff,
    MemoryArtifact,
    MergeApproval,
    MergeRecord,
    NodeLifecycleState,
    OrgAgentRoster,
    OrgCertificationEvent,
    OrgDepartment,
    Project,
    ProjectAutonomousPolicy,
    ProjectMembership,
    ProjectModuleRule,
    QuotaPolicy,
    QuotaUsageLedger,
    ReleaseApproval,
    ReleaseBuild,
    ReleaseDeployment,
    ReleaseRollback,
    RemoteCiEvidence,
    ReviewLayerResult,
    RouterInbox,
    SessionContextState,
    SessionHandoffPacket,
    Skill,
    SkillReviewEvent,
    SkillSecurityReview,
    Task,
    TaskBudgetEnvelope,
    TaskEvent,
    TaskRevision,
    TeamChannel,
    ToolAuthorizationGrant,
    ToolRegistryEntry,
    UnownedClaimQueue,
    WatchdogFinding,
    Worker,
    WorkerInstance,
    WorkerPoolQueue,
    WorkbenchConversation,
)
from .diagnostics import redact_text, redacted_audit_row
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


# --------------------------------------------------------------------------- #
# P7-S6 成果 / 资源 / Agent Registry / 知识与 Skill 只读聚合
# §1.1 / §1.5 / §3.1–3.6 / §4.1–4.7 / §5.1–5.2；只读、零审计、零写事务。
# --------------------------------------------------------------------------- #
_OFFICIAL_SKILL_STATUSES = ("active",)
_DEPRECATED_STATUSES = ("deprecated", "archived", "retired", "invalid", "revoked")
_SKILL_LIFECYCLE_LABELS = {
    "draft": "草稿(未发布)",
    "pending": "待审核",
    "approved": "已批准(未发布)",
    "active": "正式发布",
    "rejected": "已驳回",
    "deprecated": "已退役",
    "revoked": "已吊销",
    "archived": "已归档",
}


def _p7s6_validate_pagination(limit, offset) -> tuple[int, int]:
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 200):
        raise DomainError("validation_error", "limit is invalid", 422)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    return limit, offset


def _p7s6_restricted(service, actor: ActorContext, project_id: str) -> bool:
    """项目存在性 + 成员校验（非成员/不存在统一 404），并返回是否受限测试员。"""
    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
    if project is None or not member_ok:
        raise DomainError("project_not_found", "project not found", 404)
    return _restricted_tester(actor, role)


def _p7s6_window(items: list, limit: int, offset: int):
    total = len(items)
    return items[offset:offset + limit], total


def _p7s6_member_ids(session, project_id: str) -> set[str]:
    return {
        actor_id
        for (actor_id,) in session.execute(
            select(ProjectMembership.actor_id).where(
                ProjectMembership.project_id == project_id)
        ).all()
    }


# --------------------------- 1. 交付中心 --------------------------- #
def _p7s6_branch_protection(session, project_id: str) -> dict:
    row = session.execute(
        select(BranchProtectionEvidence)
        .where(BranchProtectionEvidence.project_id == project_id)
        .order_by(BranchProtectionEvidence.verified_at.desc(),
                  BranchProtectionEvidence.id.desc())
    ).scalars().first()
    if row is None:
        return {
            "status": "missing",
            "tone": "danger",
            "plain_warning": "分支保护证据缺失，无法确认目标分支受保护",
        }
    if not row.protected or row.verdict != "protected" or row.http_status != 200:
        return {
            "status": "unverified",
            "tone": "warning",
            "plain_warning": "分支保护状态未核验（外部平台未返回可判定结论）",
        }
    return {
        "status": "warning",
        "tone": "warning",
        "plain_warning": "账本标记 protected，但未经真实平台核验，不得视为绿",
    }


def _p7s6_delivery_item(session, delivery: GitDelivery) -> dict:
    changed = list(delivery.changed_files or [])
    task = session.get(Task, delivery.task_id)
    ci_rows = session.execute(
        select(CiCheckResult).where(CiCheckResult.delivery_id == delivery.id)
        .order_by(CiCheckResult.id.asc())).scalars().all()
    remote_rows = session.execute(
        select(RemoteCiEvidence).where(RemoteCiEvidence.delivery_id == delivery.id)
        .order_by(RemoteCiEvidence.id.asc())).scalars().all()
    merge_rows = session.execute(
        select(MergeRecord).where(MergeRecord.delivery_id == delivery.id)
        .order_by(MergeRecord.id.asc())).scalars().all()
    acc_rows = session.execute(
        select(AcceptanceReview).where(AcceptanceReview.task_id == delivery.task_id)
        .order_by(AcceptanceReview.id.asc())).scalars().all()
    layer_rows = session.execute(
        select(ReviewLayerResult).where(ReviewLayerResult.task_id == delivery.task_id)
        .order_by(ReviewLayerResult.id.asc())).scalars().all()
    approval_rows = session.execute(
        select(MergeApproval).where(MergeApproval.delivery_id == delivery.id)
        .order_by(MergeApproval.id.asc())).scalars().all()

    builds = session.execute(
        select(ReleaseBuild).where(ReleaseBuild.project_id == delivery.project_id)
        .order_by(ReleaseBuild.created_at.desc(), ReleaseBuild.id.asc())
    ).scalars().all()
    approvals = session.execute(
        select(ReleaseApproval).where(ReleaseApproval.project_id == delivery.project_id)
        .order_by(ReleaseApproval.id.asc())).scalars().all()
    deployments = session.execute(
        select(ReleaseDeployment).where(ReleaseDeployment.project_id == delivery.project_id)
        .order_by(ReleaseDeployment.id.asc())).scalars().all()
    rollbacks = session.execute(
        select(ReleaseRollback).where(ReleaseRollback.project_id == delivery.project_id)
        .order_by(ReleaseRollback.id.asc())).scalars().all()
    active_releases = session.execute(
        select(EnvironmentActiveRelease).where(
            EnvironmentActiveRelease.project_id == delivery.project_id)
        .order_by(EnvironmentActiveRelease.id.asc())).scalars().all()
    module_rules = session.execute(
        select(ProjectModuleRule).where(ProjectModuleRule.project_id == delivery.project_id)
        .order_by(ProjectModuleRule.id.asc())).scalars().all()
    snapshots = session.execute(
        select(DeliveryModuleSnapshot).where(
            DeliveryModuleSnapshot.delivery_id == delivery.id)
        .order_by(DeliveryModuleSnapshot.id.asc())).scalars().all()
    handoffs = session.execute(
        select(LeaseHandoff).where(LeaseHandoff.task_id == delivery.task_id)
        .order_by(LeaseHandoff.id.asc())).scalars().all()
    packets = session.execute(
        select(SessionHandoffPacket).where(
            SessionHandoffPacket.task_id == delivery.task_id)
        .order_by(SessionHandoffPacket.handoff_id.asc())).scalars().all()

    evidence_refs = [{"kind": "delivery", "ref": delivery.pr_url or delivery.delivery_sha256}]
    for row in ci_rows:
        evidence_refs.append({"kind": "ci_check", "ref": row.run_ref or row.evidence_sha256})
    for row in remote_rows:
        evidence_refs.append({"kind": "remote_ci", "ref": row.evidence_url})
    for row in merge_rows:
        evidence_refs.append(
            {"kind": "merge_record", "ref": row.xingbu_review_ref or row.merge_sha256})
    for row in acc_rows:
        evidence_refs.append({"kind": "acceptance", "ref": row.evidence_sha256})

    passed_ci = sum(1 for row in ci_rows if row.status == "passed")
    total_ci = len(ci_rows)
    badge = (
        f"{len(changed)} 个文件变更 · 自动检查 {passed_ci}/{total_ci} 通过 · "
        f"合并门禁 {'已记录' if merge_rows else '待评估'}"
    )
    plain_summary = (
        f"{delivery.diff_summary}；变更 {len(changed)} 个文件；"
        f"证据 {len(evidence_refs)} 条"
    )
    build_ref = builds[0].id if builds else None

    return {
        "delivery_id": delivery.id,
        "project_id": delivery.project_id,
        "task_id": delivery.task_id,
        "artifact_ref": f"{delivery.branch_name}@{delivery.head_sha}",
        "build_ref": build_ref,
        "source_revision": {
            "base_sha": delivery.base_sha,
            "head_sha": delivery.head_sha,
            "revision_id": delivery.revision_id,
            "revision_no": delivery.revision_no,
        },
        "plain_summary": plain_summary,
        "try_entry": {"delivery_id": delivery.id, "head_sha": delivery.head_sha},
        "unavailable_reason": None,
        "risk_plain_warning": (
            f"目标发布风险 {task.target_release_risk}" if task is not None else ""),
        "evidence_refs": evidence_refs,
        "diff_stat": {"changed_files": len(changed), "file_list": changed},
        "machine_status_badge": badge,
        "delivery_detail": {
            "branch_name": delivery.branch_name,
            "worktree_ref": delivery.worktree_ref,
            "base_sha": delivery.base_sha,
            "head_sha": delivery.head_sha,
            "pr_number": delivery.pr_number,
            "pr_url": delivery.pr_url,
            "delivery_id": delivery.id,
        },
        "review": {
            "review_layer_results": [
                {"layer": row.layer, "verdict": row.verdict, "head_sha": row.head_sha}
                for row in layer_rows
            ],
            "acceptance_reviews": [
                {"verdict": row.verdict, "reviewer_actor_id": row.reviewer_actor_id}
                for row in acc_rows
            ],
        },
        "ci": {
            "checks": [
                {"check_name": row.check_name, "status": row.status,
                 "exit_code": row.exit_code}
                for row in ci_rows
            ],
            "remote": [
                {"provider": row.provider, "conclusion": row.conclusion,
                 "pr_number": row.pr_number}
                for row in remote_rows
            ],
        },
        "merge_gate": {
            "approvals": [
                {"approval_ref": row.approval_ref, "approved_by": row.approved_by}
                for row in approval_rows
            ],
            "records": [
                {"merge_level": row.merge_level, "target_branch": row.target_branch}
                for row in merge_rows
            ],
        },
        "release_history": {
            "builds": [
                {"build_id": row.id, "version_tag": row.version_tag,
                 "git_commit_sha": row.git_commit_sha, "status": row.status}
                for row in builds
            ],
            "approvals": [
                {"id": row.id, "release_level": row.release_level,
                 "target_env": row.target_env}
                for row in approvals
            ],
            "deployments": [
                {"id": row.id, "target_env": row.target_env,
                 "release_level": row.release_level}
                for row in deployments
            ],
            "rollbacks": [
                {"id": row.id, "rollback_reason": row.rollback_reason,
                 "target_env": row.target_env}
                for row in rollbacks
            ],
            "active_releases": [
                {"id": row.id, "target_env": row.target_env,
                 "active_build_id": row.active_build_id}
                for row in active_releases
            ],
        },
        "multimodule": {
            "module_rules": [
                {"module_key": row.module_key, "min_merge_tier": row.min_merge_tier}
                for row in module_rules
            ],
            "delivery_snapshots": [
                {"id": row.id, "matched_modules": list(row.matched_modules or []),
                 "min_merge_tier": row.min_merge_tier}
                for row in snapshots
            ],
        },
        "recovery_chain": {
            "lease_handoffs": [
                {"handoff_id": row.id, "handoff_reason": row.handoff_reason}
                for row in handoffs
            ],
            "session_handoff_packets": [
                {"handoff_id": row.handoff_id, "recovery_status": row.recovery_status}
                for row in packets
            ],
            "release_rollbacks": [
                {"id": row.id, "rollback_ref": row.rollback_ref}
                for row in rollbacks
            ],
        },
        "branch_protection": _p7s6_branch_protection(session, delivery.project_id),
    }


def get_delivery_center(service, actor: ActorContext, project_id: str, *,
                        limit: int = 50, offset: int = 0) -> dict:
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)
    if restricted:
        return {
            "project_id": project_id,
            "restricted_scope": True,
            "items": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
        }
    with service.database.session() as session:
        service._authorize(session, actor, "gui.delivery.read", project_id)
        rows = session.execute(
            select(GitDelivery).where(GitDelivery.project_id == project_id)
            .order_by(GitDelivery.created_at.desc(), GitDelivery.id.asc())
        ).scalars().all()
        items = [_p7s6_delivery_item(session, row) for row in rows]
    window, total = _p7s6_window(items, limit, offset)
    return {
        "project_id": project_id,
        "restricted_scope": False,
        "items": window,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# --------------------------- 2. 资源总览 --------------------------- #
def _p7s6_node_view(session, worker: Worker) -> dict:
    instances = session.execute(
        select(WorkerInstance).where(WorkerInstance.worker_id == worker.id)
        .order_by(WorkerInstance.instance_id.asc())).scalars().all()
    state = session.get(NodeLifecycleState, worker.id)
    online_instances = [inst for inst in instances if inst.status == "online"]
    daemon = online_instances[0] if online_instances else (
        instances[0] if instances else None)
    metrics = dict(daemon.last_metrics or {}) if daemon is not None else {}
    lifecycle_state = state.lifecycle_state if state is not None else worker.status
    return {
        "node_id": worker.id,
        "name": worker.name,
        "online": lifecycle_state == "online",
        "lifecycle_state": lifecycle_state,
        "share_paused": bool(state.share_paused) if state is not None else False,
        "metrics": {
            "cpu_percent": metrics.get("cpu_percent"),
            "memory_mb": metrics.get("memory_mb"),
            "disk_percent": metrics.get("disk_percent"),
        },
        "slots": {
            "max_concurrent_slots_override": (
                state.max_concurrent_slots_override if state is not None else None),
            "hard_limit": state.hard_slot_limit if state is not None else None,
        },
        "compat": {"capabilities": list(worker.capabilities or [])},
        "daemon": {"instance_id": daemon.instance_id if daemon is not None else None},
        "instances": [
            {"instance_id": inst.instance_id, "online": inst.status == "online"}
            for inst in instances
        ],
    }


def _p7s6_queue_view(session, row, online_node_ids: list[str]) -> dict:
    lease = session.execute(
        select(ExecutionLease).where(
            ExecutionLease.task_id == row.task_id,
            ExecutionLease.status == "active",
        ).order_by(ExecutionLease.lease_id.asc())
    ).scalars().first()
    handoffs = session.execute(
        select(LeaseHandoff).where(LeaseHandoff.task_id == row.task_id)
        .order_by(LeaseHandoff.id.asc())).scalars().all()
    return {
        "queue_id": row.id,
        "task_id": row.task_id,
        "status": row.status,
        "waiting_reason": row.last_requeue_reason,
        "candidates": list(online_node_ids),
        "current_lease": (
            {"lease_id": lease.lease_id, "status": lease.status}
            if lease is not None else None),
        "handoff_chain": [
            {"handoff_id": h.id, "handoff_reason": h.handoff_reason}
            for h in handoffs
        ],
    }


def _p7s6_account_view(session, account: AccountPoolEntry, policy) -> dict:
    usage_rows = session.execute(
        select(QuotaUsageLedger.units).where(
            QuotaUsageLedger.project_id == account.project_id,
            QuotaUsageLedger.account_entry_id == account.id,
        )).all()
    usage_units = sum(int(units or 0) for (units,) in usage_rows)
    return {
        "account_id": account.id,
        "account_key": account.account_key,
        "provider": account.provider,
        "billing_mode": account.billing_mode,
        "status": account.status,
        # 前端不作为凭据载体：账号池不回显 credential_ref，也不暗示可用凭据。
        "credential_present": False,
        "quota": {
            "daily_limit_units": policy.daily_limit_units if policy is not None else None,
            "monthly_limit_units": (
                policy.monthly_limit_units if policy is not None else None),
            "warn_ratio_pct": policy.warn_ratio_pct if policy is not None else None,
            "usage_units": usage_units,
        },
    }


def get_resources_overview(service, actor: ActorContext, project_id: str, *,
                           limit: int = 50, offset: int = 0) -> dict:
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)
    if restricted:
        return {
            "project_id": project_id,
            "restricted_scope": True,
            "nodes": [],
            "queue": [],
            "accounts": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
        }
    with service.database.session() as session:
        service._authorize(session, actor, "gui.resources.read", project_id)
        member_ids = _p7s6_member_ids(session, project_id)
        workers = session.execute(
            select(Worker).order_by(Worker.id.asc())).scalars().all()
        node_views = [
            _p7s6_node_view(session, worker)
            for worker in workers
            if worker.owner_actor_id in member_ids
        ]
        online_node_ids = [node["node_id"] for node in node_views if node["online"]]
        queue_rows = session.execute(
            select(WorkerPoolQueue).where(WorkerPoolQueue.project_id == project_id)
            .order_by(WorkerPoolQueue.id.asc())).scalars().all()
        queue_views = [
            _p7s6_queue_view(session, row, online_node_ids) for row in queue_rows]
        policies = session.execute(
            select(QuotaPolicy).where(QuotaPolicy.project_id == project_id)
            .order_by(QuotaPolicy.id.asc())).scalars().all()
        policy = policies[0] if policies else None
        accounts = session.execute(
            select(AccountPoolEntry)
            .where(AccountPoolEntry.project_id == project_id)
            .order_by(AccountPoolEntry.id.asc())).scalars().all()
        account_views = [
            _p7s6_account_view(session, account, policy) for account in accounts]
    node_window, _ = _p7s6_window(node_views, limit, offset)
    queue_window, _ = _p7s6_window(queue_views, limit, offset)
    account_window, _ = _p7s6_window(account_views, limit, offset)
    return {
        "project_id": project_id,
        "restricted_scope": False,
        "nodes": node_window,
        "queue": queue_window,
        "accounts": account_window,
        "total": len(node_views),
        "limit": limit,
        "offset": offset,
    }


# --------------------------- 3. Token 看板 --------------------------- #
def _p7s6_budget_entry(key_id: str, settled: int, held: int, reserved: int) -> dict:
    conservative_hold = held + reserved
    if settled > 0:
        return {"id": key_id, "source": "actual", "value": settled,
                "conservative_hold": conservative_hold}
    if held > 0 or reserved > 0:
        return {"id": key_id, "source": "unknown", "value": None,
                "conservative_hold": conservative_hold}
    return {"id": key_id, "source": "actual", "value": 0, "conservative_hold": 0}


def get_token_board(service, actor: ActorContext, project_id: str, *,
                    limit: int = 50, offset: int = 0) -> dict:
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)
    if restricted:
        return {
            "project_id": project_id,
            "restricted_scope": True,
            "session_budget": {"sessions": []},
            "task_budget": {"pools": [], "envelopes": [], "reservations": [],
                            "ledger_event_count": 0},
            "account_quota": {"accounts": []},
            "summary": {"unknown_count": 0},
            "total": 0,
            "limit": limit,
            "offset": offset,
        }
    with service.database.session() as session:
        service._authorize(session, actor, "gui.token_board.read", project_id)
        states = session.execute(
            select(SessionContextState)
            .where(SessionContextState.project_id == project_id)
            .order_by(SessionContextState.session_id.asc())).scalars().all()
        sessions = []
        for state in states:
            kind = state.measurement_kind
            if kind == "actual":
                source, value = "actual", int(state.used_tokens or 0)
            elif kind == "estimated":
                source, value = "estimated", None
            else:
                source, value = "unknown", None
            sessions.append({
                "session_id": state.session_id,
                "source": source,
                "value": value,
                "conservative_hold": state.conservative_upper_bound_tokens,
            })

        pools = session.execute(
            select(BudgetPool).where(BudgetPool.project_id == project_id)
            .order_by(BudgetPool.id.asc())).scalars().all()
        pool_views = [
            _p7s6_budget_entry(
                row.id, int(row.settled_tokens or 0),
                int(row.conservative_held_tokens or 0),
                int(row.reserved_tokens or 0))
            for row in pools
        ]
        envelopes = session.execute(
            select(TaskBudgetEnvelope)
            .where(TaskBudgetEnvelope.project_id == project_id)
            .order_by(TaskBudgetEnvelope.id.asc())).scalars().all()
        envelope_views = [
            _p7s6_budget_entry(
                row.id, int(row.settled_tokens or 0),
                int(row.conservative_held_tokens or 0),
                int(row.reserved_tokens or 0))
            for row in envelopes
        ]
        reservations = session.execute(
            select(BudgetReservation)
            .where(BudgetReservation.project_id == project_id)
            .order_by(BudgetReservation.id.asc())).scalars().all()
        reservation_views = []
        for row in reservations:
            actual = int(row.actual_tokens or 0)
            held = int(row.held_tokens or 0)
            reserved = int(row.reserved_tokens or 0)
            if row.usage_kind == "actual":
                source, value = "actual", actual
            elif row.usage_kind == "estimated":
                source, value = "estimated", None
            else:
                source, value = "unknown", None
            # reserved_tokens 是初始预留历史列（迁出 reserved 后不清零），
            # held_tokens 在 reconcile 核销后同样不清零；只有两个活跃状态
            # 才构成当前保守占用，其余终态一律归零，避免重复 / 虚报占用。
            if row.status == "reserved":
                conservative_hold = reserved
            elif row.status == "conservative_held":
                conservative_hold = held
            else:
                conservative_hold = 0
            reservation_views.append({
                "reservation_id": row.id,
                "source": source,
                "value": value,
                "conservative_hold": conservative_hold,
            })

        ledger_count = len(session.execute(
            select(BudgetLedgerEvent.id)
            .where(BudgetLedgerEvent.project_id == project_id)).all())

        policies = session.execute(
            select(QuotaPolicy).where(QuotaPolicy.project_id == project_id)
            .order_by(QuotaPolicy.id.asc())).scalars().all()
        policy = policies[0] if policies else None
        account_rows = session.execute(
            select(AccountPoolEntry)
            .where(AccountPoolEntry.project_id == project_id)
            .order_by(AccountPoolEntry.id.asc())).scalars().all()
        account_quota = []
        for account in account_rows:
            usage_rows = session.execute(
                select(QuotaUsageLedger.units).where(
                    QuotaUsageLedger.project_id == project_id,
                    QuotaUsageLedger.account_entry_id == account.id,
                )).all()
            usage_units = sum(int(units or 0) for (units,) in usage_rows)
            account_quota.append({
                "account_id": account.id,
                "account_key": account.account_key,
                "source": "actual",
                "value": usage_units,
                "daily_limit_units": (
                    policy.daily_limit_units if policy is not None else None),
                "monthly_limit_units": (
                    policy.monthly_limit_units if policy is not None else None),
            })

    unknown_count = (
        sum(1 for row in pool_views if row["source"] == "unknown")
        + sum(1 for row in envelope_views if row["source"] == "unknown")
        + sum(1 for row in reservation_views if row["source"] == "unknown")
    )
    session_window, _ = _p7s6_window(sessions, limit, offset)
    pool_window, _ = _p7s6_window(pool_views, limit, offset)
    envelope_window, _ = _p7s6_window(envelope_views, limit, offset)
    reservation_window, _ = _p7s6_window(reservation_views, limit, offset)
    account_window, _ = _p7s6_window(account_quota, limit, offset)
    return {
        "project_id": project_id,
        "restricted_scope": False,
        "session_budget": {"sessions": session_window},
        "task_budget": {
            "pools": pool_window,
            "envelopes": envelope_window,
            "reservations": reservation_window,
            "ledger_event_count": ledger_count,
        },
        "account_quota": {"accounts": account_window},
        "summary": {"unknown_count": unknown_count},
        "total": len(sessions),
        "limit": limit,
        "offset": offset,
    }


# --------------------------- 4. Agent Registry --------------------------- #
def _p7s6_knowledge_entry(session, entry: KnowledgeEntry) -> dict:
    versions = session.execute(
        select(KnowledgeEntryVersion)
        .where(KnowledgeEntryVersion.entry_id == entry.id)
        .order_by(KnowledgeEntryVersion.version_no.asc())).scalars().all()
    return {
        "entry_id": entry.id,
        "knowledge_key": entry.knowledge_key,
        "title": entry.title,
        "category": entry.category,
        "status": entry.status,
        "current_version_no": entry.current_version_no,
        "versions": [
            {"version_no": row.version_no, "title": row.title,
             "content_sha256": row.content_sha256}
            for row in versions
        ],
        "invalidated": entry.status in _DEPRECATED_STATUSES,
    }


def _p7s6_agent_sessions(session, instance: AgentInstance) -> list[dict]:
    rows = session.execute(
        select(AgentSession).where(AgentSession.agent_instance_id == instance.id)
        .order_by(AgentSession.seq_no.asc())).scalars().all()
    return [
        {"session_id": row.id, "seq_no": row.seq_no, "status": row.status,
         "previous_session_id": row.previous_session_id}
        for row in rows
    ]


def _p7s6_agent_node(session, instance: AgentInstance) -> dict:
    state = session.get(NodeLifecycleState, instance.node_id)
    return {
        "node_id": instance.node_id,
        "lifecycle_state": (
            state.lifecycle_state if state is not None else None),
        "daemon_instance_id": instance.daemon_instance_id,
    }


def _p7s6_profile_view(session, profile: AgentProfile, *, project_id: str,
                       rosters, dept_map, cert_events_by_roster) -> dict:
    instances = session.execute(
        select(AgentInstance).where(AgentInstance.profile_id == profile.id)
        .order_by(AgentInstance.id.asc())).scalars().all()
    instance_views = [
        {
            "instance_id": instance.id,
            "lifecycle_status": instance.lifecycle_status,
            "online": instance.lifecycle_status == "running",
            "sessions": _p7s6_agent_sessions(session, instance),
            "node": _p7s6_agent_node(session, instance),
        }
        for instance in instances
    ]

    roster = None
    if profile.roster_id:
        roster = next((row for row in rosters if row.id == profile.roster_id), None)
    certification = {
        "status": roster.certification_status if roster is not None else None,
        "department_key": (
            dept_map.get(roster.department_id) if roster is not None else None),
        "events": [],
    }
    if roster is not None:
        certification["events"] = [
            {"from_status": event.from_status, "to_status": event.to_status,
             "reason": event.reason}
            for event in cert_events_by_roster.get(roster.id, [])
        ]

    capabilities = session.execute(
        select(CapabilityEvidenceRecord)
        .where(CapabilityEvidenceRecord.profile_id == profile.id)
        .order_by(CapabilityEvidenceRecord.id.asc())).scalars().all()
    cap_views = [
        {"capability_key": row.capability_key, "status": row.status,
         "safety_test_passed": bool(row.safety_test_passed),
         "evidence_ref": row.evidence_ref}
        for row in capabilities
    ]

    tools = session.execute(
        select(ToolRegistryEntry)
        .where(ToolRegistryEntry.project_id == project_id)
        .order_by(ToolRegistryEntry.id.asc())).scalars().all()
    tool_views = []
    for tool in tools:
        grants = session.execute(
            select(ToolAuthorizationGrant)
            .where(ToolAuthorizationGrant.tool_registry_id == tool.id)
            .order_by(ToolAuthorizationGrant.id.asc())).scalars().all()
        tool_views.append({
            "tool_key": tool.tool_key,
            "display_name": tool.display_name,
            "status": tool.status,
            "grants": [
                {"action": grant.action, "status": grant.status}
                for grant in grants
            ],
        })

    task_ids = {instance.bound_task_id for instance in instances
                if instance.bound_task_id}
    if task_ids:
        task_rows = session.execute(
            select(Task.id).where(Task.id.in_(task_ids))).all()
        task_ids = {task_id for (task_id,) in task_rows}
        acc_rows = session.execute(
            select(AcceptanceReview.verdict)
            .where(AcceptanceReview.task_id.in_(task_ids))).all() if task_ids else []
        acceptance_passed = sum(1 for (v,) in acc_rows if v == "passed")
        failure_count = sum(1 for (v,) in acc_rows if v != "passed")
    else:
        acceptance_passed = 0
        failure_count = 0

    return {
        "profile_id": profile.id,
        "profile_key": profile.profile_key,
        "display_name": profile.display_name,
        "status": profile.status,
        "duty": {
            "role_kind": profile.role_kind,
            "allowed_actions": list(profile.allowed_actions or []),
            "allowed_tools": list(profile.allowed_tools or []),
            "allowed_executors": list(profile.allowed_executors or []),
        },
        "instances": instance_views,
        "certification": certification,
        "capabilities": cap_views,
        "tools": tool_views,
        "history": {
            "task_count": len(task_ids),
            "acceptance_passed": acceptance_passed,
            "failure_count": failure_count,
        },
    }


def get_agent_registry(service, actor: ActorContext, project_id: str, *,
                       limit: int = 50, offset: int = 0) -> dict:
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)
    if restricted:
        return {
            "project_id": project_id,
            "restricted_scope": True,
            "profiles": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
        }
    with service.database.session() as session:
        service._authorize(session, actor, "gui.registry.read", project_id)
        rosters = session.execute(
            select(OrgAgentRoster)
            .where(OrgAgentRoster.project_id == project_id)
            .order_by(OrgAgentRoster.id.asc())).scalars().all()
        departments = session.execute(
            select(OrgDepartment)
            .where(OrgDepartment.project_id == project_id)).scalars().all()
        dept_map = {row.id: row.department_key for row in departments}
        cert_events_by_roster: dict[str, list] = {}
        for row in session.execute(
            select(OrgCertificationEvent)
            .where(OrgCertificationEvent.project_id == project_id)
            .order_by(OrgCertificationEvent.created_at.asc(),
                      OrgCertificationEvent.id.asc())
        ).scalars().all():
            cert_events_by_roster.setdefault(row.roster_id, []).append(row)

        profiles = session.execute(
            select(AgentProfile)
            .where(AgentProfile.project_id == project_id)
            .order_by(AgentProfile.id.asc())).scalars().all()
        profile_views = [
            _p7s6_profile_view(
                session, profile, project_id=project_id, rosters=rosters,
                dept_map=dept_map, cert_events_by_roster=cert_events_by_roster)
            for profile in profiles
        ]

        entries = session.execute(
            select(KnowledgeEntry)
            .where(KnowledgeEntry.project_id == project_id)
            .order_by(KnowledgeEntry.id.asc())).scalars().all()
        knowledge_entries = [_p7s6_knowledge_entry(session, row) for row in entries]
        invalidated_count = sum(
            1 for row in knowledge_entries if row["invalidated"])

    profile_window, _ = _p7s6_window(profile_views, limit, offset)
    knowledge_window, _ = _p7s6_window(knowledge_entries, limit, offset)
    return {
        "project_id": project_id,
        "restricted_scope": False,
        "profiles": profile_window,
        "knowledge": {
            "entries": knowledge_window,
            "invalidated_count": invalidated_count,
        },
        "total": len(profile_views),
        "limit": limit,
        "offset": offset,
    }


# ------------------------- 5. 知识与 Skill 看板 ------------------------- #
def _p7s6_skill_view(session, skill: Skill) -> dict:
    reviews = session.execute(
        select(SkillReviewEvent).where(SkillReviewEvent.skill_id == skill.id)
        .order_by(SkillReviewEvent.created_at.asc(),
                  SkillReviewEvent.id.asc())).scalars().all()
    security = session.execute(
        select(SkillSecurityReview)
        .where(SkillSecurityReview.skill_id == skill.id)
        .order_by(SkillSecurityReview.review_level.asc(),
                  SkillSecurityReview.id.asc())).scalars().all()
    refs = session.execute(
        select(KnowledgeSkillRef).where(
            KnowledgeSkillRef.project_id == skill.project_id,
            KnowledgeSkillRef.source_type == "skill",
            KnowledgeSkillRef.source_id == skill.id,
        ).order_by(KnowledgeSkillRef.id.asc())).scalars().all()
    events = session.execute(
        select(KnowledgeSkillEvent).where(
            KnowledgeSkillEvent.project_id == skill.project_id,
            KnowledgeSkillEvent.entity_type == "skill",
            KnowledgeSkillEvent.entity_id == skill.id,
        ).order_by(KnowledgeSkillEvent.created_at.asc(),
                  KnowledgeSkillEvent.id.asc())).scalars().all()

    is_official = skill.status in _OFFICIAL_SKILL_STATUSES
    retired_reason = None
    if skill.status == "revoked":
        reason = events[-1].reason if events else ""
        retired_reason = f"已吊销：{reason}" if reason else "已吊销"
    elif skill.status in _DEPRECATED_STATUSES:
        reason = events[-1].reason if events else ""
        retired_reason = f"已退役：{reason}" if reason else "已退役"

    return {
        "skill_id": skill.id,
        "skill_key": skill.skill_key,
        "name": skill.name,
        "status": skill.status,
        "current_version_no": skill.current_version_no,
        "is_official": is_official,
        "lifecycle_label": _SKILL_LIFECYCLE_LABELS.get(skill.status, skill.status),
        "s1_s3": sorted({row.review_level for row in security}),
        "security_reviews": [
            {"review_level": row.review_level, "verdict": row.verdict,
             "skill_version_no": row.skill_version_no}
            for row in security
        ],
        "reviews": [
            {"from_status": row.from_status, "to_status": row.to_status,
             "reason": row.reason}
            for row in reviews
        ],
        "source_refs": [
            {"ref_type": row.ref_type, "ref_id": row.ref_id,
             "source_version_no": row.source_version_no}
            for row in refs
        ],
        "inputs": "not_recorded",
        "outputs": "not_recorded",
        "dependent_tools": [],
        "authorization_scope": list(skill.__dict__.get("allowed_actions", []) or []),
        "validation_status": "official" if is_official else "pending",
        "feedback": None,
        "retired_reason": retired_reason,
    }


def get_knowledge_skill_board(service, actor: ActorContext, project_id: str, *,
                              limit: int = 50, offset: int = 0) -> dict:
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)
    if restricted:
        return {
            "project_id": project_id,
            "restricted_scope": True,
            "skills": [],
            "knowledge": [],
            "official_count": 0,
            "non_official_count": 0,
            "knowledge_invalidated_count": 0,
            "total": 0,
            "limit": limit,
            "offset": offset,
        }
    with service.database.session() as session:
        service._authorize(session, actor, "gui.knowledge_skill.read", project_id)
        skills = session.execute(
            select(Skill).where(Skill.project_id == project_id)
            .order_by(Skill.id.asc())).scalars().all()
        skill_views = [_p7s6_skill_view(session, row) for row in skills]
        official_count = sum(1 for row in skill_views if row["is_official"])
        non_official_count = len(skill_views) - official_count

        entries = session.execute(
            select(KnowledgeEntry)
            .where(KnowledgeEntry.project_id == project_id)
            .order_by(KnowledgeEntry.id.asc())).scalars().all()
        knowledge = []
        for entry in entries:
            versions = session.execute(
                select(KnowledgeEntryVersion)
                .where(KnowledgeEntryVersion.entry_id == entry.id)
                .order_by(KnowledgeEntryVersion.version_no.asc())).scalars().all()
            knowledge.append({
                "entry_id": entry.id,
                "knowledge_key": entry.knowledge_key,
                "status": entry.status,
                "current_version_no": entry.current_version_no,
                "versions": [
                    {"version_no": v.version_no, "title": v.title}
                    for v in versions
                ],
                "invalidated": entry.status in _DEPRECATED_STATUSES,
                "deprecated": entry.status == "deprecated",
            })
        knowledge_invalidated_count = sum(
            1 for row in knowledge if row["invalidated"])

    skill_window, _ = _p7s6_window(skill_views, limit, offset)
    knowledge_window, _ = _p7s6_window(knowledge, limit, offset)
    return {
        "project_id": project_id,
        "restricted_scope": False,
        "skills": skill_window,
        "knowledge": knowledge_window,
        "official_count": official_count,
        "non_official_count": non_official_count,
        "knowledge_invalidated_count": knowledge_invalidated_count,
        "total": len(skill_views),
        "limit": limit,
        "offset": offset,
    }


# --------------------------------------------------------------------------- #
# P7-S7 治理：待办中心（GUI-018）
# --------------------------------------------------------------------------- #
_TODO_TERMINAL_LIFECYCLES = ("accepted", "cancelled")
_TODO_KIND_ORDER = (
    "acceptance", "merge_approval", "release_approval", "bug_retest", "anomaly",
)
_TODO_STATUS_WAITING = "waiting"
# 人工审批待办超时仅用于提示，绝不触发批准；escalation_timeout_seconds 只管辖
# 无主任务升级认领（ADR-08），故审批提示采用独立窗口。
_TODO_APPROVAL_TIMEOUT_SECONDS = 900


def _todo_deadline(updated_at, timeout_seconds) -> tuple[str | None, bool]:
    base = _normalize_dt(updated_at)
    if base is None:
        return None, False
    try:
        seconds = int(timeout_seconds)
    except (TypeError, ValueError):
        seconds = 900
    deadline = base + timedelta(seconds=max(0, seconds))
    return deadline.isoformat(), datetime.now(timezone.utc) > deadline


def _todo_item(kind: str, object_id: str, title, *, task_id=None, case_id=None,
               overdue: bool = False, deadline=None, version_tag=None,
               target_env=None) -> dict:
    """待办统一项：任何人工决策恒为等待态，超时绝不等于批准。"""
    return {
        "todo_id": f"TODO-{kind}-{object_id}",
        "kind": kind,
        "object_id": object_id,
        "task_id": task_id,
        "case_id": case_id,
        "title": redact_text(title or ""),
        "status": _TODO_STATUS_WAITING,
        "timeout_auto_approve": False,
        "is_overdue": bool(overdue),
        "deadline": deadline,
        "version_tag": version_tag,
        "target_env": target_env,
    }


def _r3_release_approved_via_gate(session, task) -> bool:
    """P1-1：按既有发布门禁链路逐任务判定 R3 是否已批准。

    与 ``LedgerService.get_task_delivery_summary`` 保持同一口径：
    任务当前修订的最新交付 → 匹配 ``head_sha`` 的最新构建 → 该构建的最新
    部署 → ``(build, artifact_sha256, target_env, R3)`` 完全匹配的批准。
    任何一环缺失或指向无关对象都视为未批准。
    """
    if not task.current_revision_id:
        return False
    delivery = session.execute(
        select(GitDelivery)
        .where(
            GitDelivery.task_id == task.id,
            GitDelivery.revision_id == task.current_revision_id,
        )
        .order_by(GitDelivery.created_at.desc(), GitDelivery.id.desc())
    ).scalars().first()
    if delivery is None:
        return False
    build = session.execute(
        select(ReleaseBuild)
        .where(
            ReleaseBuild.project_id == task.project_id,
            ReleaseBuild.git_commit_sha == delivery.head_sha,
        )
        .order_by(ReleaseBuild.created_at.desc(), ReleaseBuild.id.desc())
    ).scalars().first()
    if build is None:
        return False
    deployment = session.execute(
        select(ReleaseDeployment)
        .where(
            ReleaseDeployment.project_id == task.project_id,
            ReleaseDeployment.build_id == build.id,
        )
        .order_by(
            ReleaseDeployment.deployed_at.desc(),
            ReleaseDeployment.id.desc(),
        )
    ).scalars().first()
    if deployment is None:
        return False
    approval = session.execute(
        select(ReleaseApproval)
        .where(
            ReleaseApproval.project_id == task.project_id,
            ReleaseApproval.build_id == build.id,
            ReleaseApproval.artifact_sha256 == build.artifact_sha256,
            ReleaseApproval.target_env == deployment.target_env,
            ReleaseApproval.release_level == "R3",
        )
        .order_by(ReleaseApproval.created_at.desc(), ReleaseApproval.id.desc())
    ).scalars().first()
    return approval is not None


def _bug_retest_item(session, case: BugCase) -> dict:
    release = session.execute(
        select(BugTargetRelease)
        .where(BugTargetRelease.bug_case_id == case.id)
        .order_by(BugTargetRelease.bound_at.desc(), BugTargetRelease.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return _todo_item(
        "bug_retest", case.id, case.title, case_id=case.id,
        task_id=case.current_fix_task_id,
        version_tag=release.version_tag if release is not None else None,
        target_env=release.target_env if release is not None else None,
    )


def get_todo_center(service, actor: ActorContext, project_id: str, *,
                    limit: int = 50, offset: int = 0) -> dict:
    """聚合真实账本待办；只读零审计零写事务；受限测试员仅授权复测项。"""
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)

    if restricted:
        with service.database.session() as session:
            service._authorize(session, actor, "gui.todo.read", project_id)
            authorized = _bug_authorized_case_ids(session, actor, project_id)
            cases = session.execute(
                select(BugCase)
                .where(
                    BugCase.project_id == project_id,
                    BugCase.status.in_(("fixing", "retesting")),
                )
                .order_by(BugCase.id.asc())
            ).scalars().all()
            items = [
                _bug_retest_item(session, case)
                for case in cases if case.id in authorized
            ]
        window, total = _p7s6_window(items, limit, offset)
        return {
            "project_id": project_id,
            "restricted_scope": True,
            "items": window,
            "counts": {"bug_retest": total},
            "total": total,
            "limit": limit,
            "offset": offset,
            "timeout_auto_approve": False,
        }

    with service.database.session() as session:
        service._authorize(session, actor, "gui.todo.read", project_id)
        timeout_seconds = _TODO_APPROVAL_TIMEOUT_SECONDS
        tasks = session.execute(
            select(Task).where(Task.project_id == project_id)
            .order_by(Task.id.asc())
        ).scalars().all()
        reviews = session.execute(
            select(AcceptanceReview).where(AcceptanceReview.project_id == project_id)
            .order_by(AcceptanceReview.created_at.asc(), AcceptanceReview.id.asc())
        ).scalars().all()
        bug_cases = session.execute(
            select(BugCase)
            .where(
                BugCase.project_id == project_id,
                BugCase.status.in_(("fixing", "retesting")),
            )
            .order_by(BugCase.id.asc())
        ).scalars().all()
        findings = session.execute(
            select(WatchdogFinding)
            .where(
                WatchdogFinding.project_id == project_id,
                WatchdogFinding.status.in_(("open", "recovering", "blocked")),
            )
            .order_by(WatchdogFinding.finding_id.asc())
        ).scalars().all()
        claims = session.execute(
            select(UnownedClaimQueue)
            .where(
                UnownedClaimQueue.project_id == project_id,
                UnownedClaimQueue.status.in_(("awaiting_claim", "suspended")),
            )
            .order_by(UnownedClaimQueue.id.asc())
        ).scalars().all()

        acceptance_tasks: dict = {}
        tasks_by_id = {task.id: task for task in tasks}
        latest_reviews: dict = {}
        for review in reviews:
            # 同一任务同一时间戳下 id 较大者为最新（与查询顺序一致）
            latest_reviews[review.task_id] = review
        for task_id, review in latest_reviews.items():
            if review.verdict == "passed":
                continue
            task = tasks_by_id.get(task_id)
            if task is None or task.lifecycle_status in _TODO_TERMINAL_LIFECYCLES:
                continue
            acceptance_tasks.setdefault(task.id, task)

        approved_merges = {
            (task_id, revision_no)
            for task_id, revision_no in session.execute(
                select(MergeApproval.task_id, MergeApproval.revision_no)
                .where(MergeApproval.project_id == project_id)
            ).all()
        }
        release_approved = {
            task.id: _r3_release_approved_via_gate(session, task)
            for task in tasks
            if task.target_release_risk == "R3"
        }

        items: list[dict] = []
        for task_id, task in acceptance_tasks.items():
            items.append(_todo_item(
                "acceptance", task_id, task.title, task_id=task_id))
        for task in tasks:
            if (task.target_merge_risk != "M3"
                    or task.merge_status in ("merged", "not_applicable")
                    or task.lifecycle_status in _TODO_TERMINAL_LIFECYCLES):
                continue
            approved = (task.id, task.current_revision_no) in approved_merges
            if approved:
                continue
            deadline, overdue = _todo_deadline(task.updated_at, timeout_seconds)
            items.append(_todo_item(
                "merge_approval", task.id, task.title, task_id=task.id,
                overdue=overdue, deadline=deadline))
        for task in tasks:
            if (task.target_release_risk != "R3"
                    or task.release_status in ("released", "not_applicable")
                    or task.lifecycle_status in _TODO_TERMINAL_LIFECYCLES):
                continue
            if release_approved.get(task.id, False):
                continue
            deadline, overdue = _todo_deadline(task.updated_at, timeout_seconds)
            items.append(_todo_item(
                "release_approval", task.id, task.title, task_id=task.id,
                overdue=overdue, deadline=deadline))
        for case in bug_cases:
            items.append(_bug_retest_item(session, case))
        for finding in findings:
            items.append(_todo_item(
                "anomaly", finding.finding_id,
                f"watchdog:{finding.finding_kind}", task_id=finding.task_id))
        for claim in claims:
            items.append(_todo_item(
                "anomaly", claim.id, f"unowned:{claim.escalation_reason}",
                task_id=claim.task_id))

    order = {kind: index for index, kind in enumerate(_TODO_KIND_ORDER)}
    items.sort(key=lambda item: (order.get(item["kind"], len(order)),
                                 item["object_id"]))
    counts = {
        "acceptance": len(acceptance_tasks),
        "merge_approval": sum(1 for i in items if i["kind"] == "merge_approval"),
        "release_approval": sum(1 for i in items if i["kind"] == "release_approval"),
        "bug_retest": len(bug_cases),
        "anomaly": len(findings) + len(claims),
    }
    window, total = _p7s6_window(items, limit, offset)
    return {
        "project_id": project_id,
        "restricted_scope": False,
        "items": window,
        "counts": counts,
        "total": total,
        "limit": limit,
        "offset": offset,
        "timeout_auto_approve": False,
    }


# --------------------------------------------------------------------------- #
# P7-S7 治理：健康面板（GUI-018）
# --------------------------------------------------------------------------- #
def _status_summary(rows, attr: str = "status") -> dict:
    by_status: dict = {}
    for row in rows:
        value = getattr(row, attr, None) or "unknown"
        by_status[value] = by_status.get(value, 0) + 1
    return {"total": len(rows), "by_status": by_status}


def _watchdog_view(row: WatchdogFinding) -> dict:
    return {
        "finding_id": row.finding_id,
        "task_id": row.task_id,
        "finding_kind": row.finding_kind,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "last_error_code": row.last_error_code,
        "blocked_reason": redact_text(row.blocked_reason or ""),
        "evidence_ref": redact_text(row.evidence_ref or ""),
        "detected_at": row.detected_at,
        "updated_at": row.updated_at,
    }


def get_governance_health(service, actor: ActorContext, project_id: str, *,
                          limit: int = 50, offset: int = 0) -> dict:
    """GUI-018 治理与健康投影；备份如实留标，受限测试员收窄视图。"""
    limit, offset = _p7s6_validate_pagination(limit, offset)
    restricted = _p7s6_restricted(service, actor, project_id)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        if restricted:
            current_actor = {
                "actor_id": actor.actor_id,
                "actor_type": actor.actor_type,
                "project_role": role,
            }
            return {
                "project_id": project_id,
                "restricted_scope": True,
                "authority": {
                    "supreme_only": True,
                    "regent_mode_supported": False,
                    "current_actor": current_actor,
                },
                "risk_banners": [],
            }

        service._authorize(session, actor, "gui.health.read", project_id)
        member_ids = _p7s6_member_ids(session, project_id)
        policy = session.execute(
            select(ProjectAutonomousPolicy)
            .where(ProjectAutonomousPolicy.project_id == project_id)
        ).scalars().first()
        queue_rows = session.execute(
            select(WorkerPoolQueue).where(WorkerPoolQueue.project_id == project_id)
        ).scalars().all()
        claim_rows = session.execute(
            select(UnownedClaimQueue).where(
                UnownedClaimQueue.project_id == project_id)
        ).scalars().all()
        delivery_rows = session.execute(
            select(EventDelivery).where(EventDelivery.project_id == project_id)
        ).scalars().all()
        workers = [
            worker for worker in session.execute(
                select(Worker).order_by(Worker.id.asc())).scalars().all()
            if worker.owner_actor_id in member_ids
        ]
        online_node_ids = [worker.id for worker in workers]
        node_states = []
        if online_node_ids:
            node_states = session.execute(
                select(NodeLifecycleState)
                .where(NodeLifecycleState.node_id.in_(online_node_ids))
                .order_by(NodeLifecycleState.node_id.asc())
            ).scalars().all()
        findings = session.execute(
            select(WatchdogFinding).where(WatchdogFinding.project_id == project_id)
            .order_by(WatchdogFinding.detected_at.desc(),
                      WatchdogFinding.finding_id.asc())
        ).scalars().all()
        blocks = session.execute(
            select(AuditEvent).where(
                AuditEvent.project_id == project_id,
                AuditEvent.action.in_(("auth.forbidden", "auth.denied")),
            ).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        ).scalars().all()
        audit_rows = session.execute(
            select(AuditEvent).where(AuditEvent.project_id == project_id)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        ).scalars().all()
        tasks = session.execute(
            select(Task).where(Task.project_id == project_id)
            .order_by(Task.id.asc())
        ).scalars().all()
        # 与 get_todo_center 同口径：已审批的 M3/R3 不应继续计入待批横幅。
        approved_merges = {
            (task_id, revision_no)
            for task_id, revision_no in session.execute(
                select(MergeApproval.task_id, MergeApproval.revision_no)
                .where(MergeApproval.project_id == project_id)
            ).all()
        }
        release_approved = {
            task.id: _r3_release_approved_via_gate(session, task)
            for task in tasks
            if task.target_release_risk == "R3"
        }
        branch = _p7s6_branch_protection(session, project_id)

    service_health = _health_snapshot(service)
    state_counts = _status_summary(node_states, "lifecycle_state")
    node_health = {
        "workers": _status_summary(workers, "status"),
        "node_lifecycle_states": state_counts,
        "online": state_counts["by_status"].get("online", 0)
        + state_counts["by_status"].get("active", 0),
        "draining": state_counts["by_status"].get("draining", 0)
        + state_counts["by_status"].get("drained", 0),
        "offline": state_counts["by_status"].get("offline", 0),
        "abnormal": state_counts["by_status"].get("failed", 0)
        + state_counts["by_status"].get("error", 0)
        + state_counts["by_status"].get("unhealthy", 0),
    }
    open_findings = [
        finding for finding in findings
        if finding.status in ("open", "recovering", "blocked")
    ]
    watchdog = {
        "total": len(findings),
        "open_count": len(open_findings),
        "by_status": _status_summary(findings)["by_status"],
        "findings": [_watchdog_view(row) for row in findings[:limit]],
    }
    authorization_blocks = {
        "count": len(blocks),
        "by_action": _status_summary(blocks, "action")["by_status"],
        "items": [redacted_audit_row(row) for row in blocks[:limit]],
    }
    recent_audit, audit_total = _p7s6_window(audit_rows, limit, offset)

    pending_merge = [
        task for task in tasks
        if task.target_merge_risk == "M3"
        and task.merge_status not in ("merged", "not_applicable")
        and task.lifecycle_status not in _TODO_TERMINAL_LIFECYCLES
        and (task.id, task.current_revision_no) not in approved_merges
    ]
    pending_release = [
        task for task in tasks
        if task.target_release_risk == "R3"
        and task.release_status not in ("released", "not_applicable")
        and task.lifecycle_status not in _TODO_TERMINAL_LIFECYCLES
        and not release_approved.get(task.id, False)
    ]
    risk_banners = []
    risk_banners.append({
        "code": "branch_protection_unverified",
        "tone": branch.get("tone", "warning"),
        "plain_warning": branch.get(
            "plain_warning", "分支保护证据缺失或未核验，不得视为已保护"),
    })
    if pending_merge:
        risk_banners.append({
            "code": "pending_merge_approval",
            "tone": "warning",
            "plain_warning": "存在待批 M3 合并审批，超时不自动通过",
        })
    if pending_release:
        risk_banners.append({
            "code": "pending_release_approval",
            "tone": "warning",
            "plain_warning": "存在待批 R3 发布审批，超时不自动通过",
        })
    if open_findings:
        risk_banners.append({
            "code": "watchdog_open",
            "tone": "danger",
            "plain_warning": "存在未关闭的 Watchdog 异常，恢复尚未确认",
        })
    if blocks:
        risk_banners.append({
            "code": "authorization_blocked",
            "tone": "warning",
            "plain_warning": "近期存在越权阻断记录，请核对授权申请",
        })
    risk_banners.append({
        "code": "backup_unverified",
        "tone": "warning",
        "plain_warning": "无备份元数据表，备份状态未验证",
    })

    return {
        "project_id": project_id,
        "restricted_scope": False,
        "authority": {
            "supreme_only": True,
            "regent_mode_supported": False,
            "current_actor": {
                "actor_id": actor.actor_id,
                "actor_type": actor.actor_type,
                "project_role": role,
            },
        },
        "service_health": service_health,
        "policy": {
            "configured": policy is not None,
            "version": policy.version if policy is not None else None,
            "status": policy.status if policy is not None else None,
            "max_merge_risk": policy.max_merge_risk if policy is not None else None,
            "max_release_risk": (policy.max_release_risk
                                 if policy is not None else None),
            "escalation_timeout_seconds": (
                policy.escalation_timeout_seconds if policy is not None else None),
            "updated_at": policy.updated_at if policy is not None else None,
        },
        "queue_health": {
            "worker_pool_queue": _status_summary(queue_rows),
            "unowned_claim_queue": _status_summary(claim_rows),
            "event_deliveries": _status_summary(delivery_rows),
        },
        "node_health": node_health,
        "backup_status": {
            "status": "unverified",
            "evidence_tag": "[待验证]",
            "plain_warning": "无备份元数据表，备份状态未验证",
        },
        "watchdog": watchdog,
        "authorization_blocks": authorization_blocks,
        "recent_audit": [redacted_audit_row(row) for row in recent_audit],
        "recent_audit_total": audit_total,
        "risk_banners": risk_banners,
        "limit": limit,
        "offset": offset,
    }


def _health_snapshot(service) -> dict:
    raw = service.health()
    return {
        "status": raw.get("status"),
        "database": raw.get("database"),
        "service": raw.get("service"),
        "schema_version": raw.get("schema_version"),
        "migrations": raw.get("migrations"),
    }
