"""Bug lifecycle ledger kernel for CORE-009 (ST5-S1)."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from .models import (
    BugCase,
    BugCaseFixTask,
    BugReport,
    BugRetestRecord,
    BugTargetRelease,
    ExecutionAttempt,
    ExecutionLease,
    GitDelivery,
    IdempotencyKey,
    MergeRecord,
    Project,
    ProjectMembership,
    ReleaseBuild,
    Task,
    TaskRevision,
    Worker,
)
from .service import (
    ACTION_ROLES,
    PROJECT_ROLE_CAP,
    SUPREME,
    TESTER,
    ActorContext,
    DomainError,
    _task,
    content_hash,
    new_id,
    now,
    payload_hash,
)

_WS = re.compile(r"\s+")
_TRIM = " \t\r\n.,;:!?\"'()[]{}<>"
IDEMPOTENCY_UNIQUE = (
    "UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key"
)


class BugSelfViolation(Exception):
    def __init__(self, matched_field: str):
        super().__init__(matched_field)
        self.matched_field = matched_field


def _view_sha40(value: str, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise DomainError("validation_error", f"{field} must be 40 lowercase hex", 422)
    return value


def _view_sha256(value: str, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise DomainError(
            "validation_error", f"{field} must be 64 lowercase hex", 422
        )
    return value


_TARGET_RELEASE_FIELDS = frozenset(
    {
        "expected_version",
        "fix_task_id",
        "delivery_id",
        "version_tag",
        "release_build_id",
        "verified_head_sha",
        "target_env",
    }
)


def _normalize_target_release_payload(payload) -> dict:
    """服务端规范化并校验绑定目标版本的请求载荷（在 ``_idempotent`` 之前）。

    - 必须为 ``dict``，仅允许固定字段集合；客户端一旦传入服务端推导的
      ``fix_round`` 或任何未知键，一律 ``validation_error``(422)；
    - 逐字段做形式校验，避免脏值落入 SQLite CHECK 触发 500；
    - 返回剔除未知键后的规范化副本，供幂等 ``request_payload`` 使用。
    """
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    unknown = set(payload) - _TARGET_RELEASE_FIELDS
    if unknown:
        raise DomainError(
            "validation_error",
            f"unsupported payload field(s): {sorted(unknown)}",
            422,
        )
    expected_version = payload.get("expected_version")
    if (
        isinstance(expected_version, bool)
        or not isinstance(expected_version, int)
        or expected_version < 1
    ):
        raise DomainError("validation_error", "expected_version is invalid", 422)
    fix_task_id = payload.get("fix_task_id")
    if not isinstance(fix_task_id, str) or not fix_task_id.strip():
        raise DomainError("validation_error", "fix_task_id is invalid", 422)
    delivery_id = payload.get("delivery_id")
    if not isinstance(delivery_id, str) or not delivery_id.strip():
        raise DomainError("validation_error", "delivery_id is invalid", 422)
    version_tag = payload.get("version_tag")
    if not isinstance(version_tag, str) or not 1 <= len(version_tag.strip()) <= 200:
        raise DomainError("validation_error", "version_tag is invalid", 422)
    target_env = payload.get("target_env")
    if not isinstance(target_env, str) or not 1 <= len(target_env.strip()) <= 200:
        raise DomainError("validation_error", "target_env is invalid", 422)
    release_build_id = payload.get("release_build_id")
    if release_build_id is not None and (
        not isinstance(release_build_id, str) or not release_build_id.strip()
    ):
        raise DomainError("validation_error", "release_build_id is invalid", 422)
    verified_head_sha = payload.get("verified_head_sha")
    if not isinstance(verified_head_sha, str) or not re.fullmatch(
        r"[0-9a-f]{40}", verified_head_sha
    ):
        raise DomainError(
            "validation_error", "verified_head_sha must be 40 lowercase hex", 422
        )
    normalized = {
        "expected_version": expected_version,
        "fix_task_id": fix_task_id,
        "delivery_id": delivery_id,
        "version_tag": version_tag,
        "target_env": target_env,
        "verified_head_sha": verified_head_sha,
    }
    if release_build_id is not None:
        normalized["release_build_id"] = release_build_id
    return normalized


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "").strip().lower()
    return _WS.sub(" ", text).strip(_TRIM)


def fingerprint(
    project_id: str, module_key: str, symptom: str, error_signature: str, dedup_key: str
) -> str:
    material = "\n".join(
        (
            project_id,
            module_key,
            _normalize(symptom),
            _normalize(error_signature),
            dedup_key,
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _report_view(row: BugReport) -> dict:
    return {
        "report_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "module_key": row.module_key,
        "symptom": row.symptom,
        "error_signature": row.error_signature,
        "dedup_key": row.dedup_key,
        "target_env": row.target_env,
        "fingerprint_sha256": row.fingerprint_sha256,
        "case_id": row.case_id,
        "reporter_actor_id": row.reporter_actor_id,
        "created_at": row.created_at,
    }


def _case_view(row: BugCase) -> dict:
    return {
        "case_id": row.id,
        "project_id": row.project_id,
        "fingerprint_sha256": row.fingerprint_sha256,
        "module_key": row.module_key,
        "dedup_key": row.dedup_key,
        "title": row.title,
        "status": row.status,
        "report_count": row.report_count,
        "fix_round": row.fix_round,
        "retest_fail_count": row.retest_fail_count,
        "current_fix_task_id": row.current_fix_task_id,
        "reopened_from_case_id": row.reopened_from_case_id,
        "closed_at": row.closed_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _link_view(row: BugCaseFixTask) -> dict:
    return {
        "link_id": row.id,
        "project_id": row.project_id,
        "bug_case_id": row.bug_case_id,
        "fix_task_id": row.fix_task_id,
        "fix_round": row.fix_round,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _retest_view(row: BugRetestRecord) -> dict:
    return {
        "retest_id": row.id,
        "project_id": row.project_id,
        "bug_case_id": row.bug_case_id,
        "fix_task_id": row.fix_task_id,
        "retest_round": row.retest_round,
        "delivery_id": row.delivery_id,
        "verified_head_sha": row.verified_head_sha,
        "target_env": row.target_env,
        "verdict": row.verdict,
        "evidence_ref": row.evidence_ref,
        "evidence_sha256": row.evidence_sha256,
        "tester_actor_id": row.tester_actor_id,
        "failure_reason": row.failure_reason,
        "created_at": row.created_at,
    }


def _target_release_view(row: BugTargetRelease) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "bug_case_id": row.bug_case_id,
        "fix_task_id": row.fix_task_id,
        "fix_round": row.fix_round,
        "delivery_id": row.delivery_id,
        "release_build_id": row.release_build_id,
        "version_tag": row.version_tag,
        "verified_head_sha": row.verified_head_sha,
        "target_env": row.target_env,
        "bound_by": row.bound_by,
        "bound_at": row.bound_at,
    }


def _target_release_for_case_in_tx(
    session, case: BugCase, *, target_env: str | None = None
) -> BugTargetRelease | None:
    query = select(BugTargetRelease).where(
        BugTargetRelease.bug_case_id == case.id,
        BugTargetRelease.fix_round == case.fix_round,
    )
    if target_env is not None:
        query = query.where(BugTargetRelease.target_env == target_env)
    return session.execute(
        query.order_by(
            BugTargetRelease.bound_at.asc(), BugTargetRelease.id.asc()
        ).limit(1)
    ).scalar_one_or_none()


def _recover_idempotency(
    service,
    actor: ActorContext,
    project_id: str,
    action: str,
    scope: str,
    key: str,
    request_payload: dict,
    exc: IntegrityError,
) -> dict:
    if (
        not isinstance(exc.orig, sqlite3.IntegrityError)
        or str(exc.orig) != IDEMPOTENCY_UNIQUE
    ):
        raise exc
    with service.database.session() as session, session.begin():
        _authorize_readonly(service, session, actor, action, project_id)
        row = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if row is None:
            raise exc
        if row.request_hash != payload_hash(request_payload):
            raise DomainError(
                "idempotency_conflict", "same key with a different payload", 409
            )
        return json.loads(row.response_json)


def _member_or_404(service, session, actor: ActorContext, project_id: str) -> None:
    if actor.actor_type == SUPREME:
        return
    membership = session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise DomainError("not_found", "object not found", 404)


def _is_project_member(session, actor: ActorContext, project_id: str) -> bool:
    """只读判断 actor 是否为项目成员（SUPREME 视作成员），不抛异常。

    R5 防探测：缺失对象与非成员一律归入 ``missing`` 分支，与“存在但未授权”
    共用同一 404 错误码与文案，避免通过错误差异探测对象存在性。
    """
    if actor.actor_type == SUPREME:
        return True
    membership = session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()
    return membership is not None


def _authorize_readonly(
    service, session, actor: ActorContext, action: str, project_id: str | None
) -> None:
    """只读权限检查：绝不写 ``audit_events``，权限不足直接 403。

    与 ``service._authorize`` 不同，本函数不调用 ``service._deny``（其会开启
    第二连接写审计并可能撞 SQLite 写锁），用于只读查询以及写事务外的预检。
    """
    allowed = ACTION_ROLES.get(action)
    if allowed is None or actor.actor_type not in allowed:
        raise DomainError(
            "forbidden", "actor is not permitted for this operation", 403
        )
    if project_id is not None and actor.actor_type != SUPREME:
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError("not_found", "object not found", 404)
        project_cap = PROJECT_ROLE_CAP.get(
            membership.project_role, membership.project_role
        )
        if project_cap not in allowed:
            raise DomainError(
                "forbidden", "actor is not permitted for this operation", 403
            )


def _first_report(session, case_id: str) -> BugReport | None:
    return session.execute(
        select(BugReport)
        .where(BugReport.case_id == case_id)
        .order_by(BugReport.created_at.asc(), BugReport.id.asc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_attempt(session, task_id: str) -> ExecutionAttempt | None:
    return session.execute(
        select(ExecutionAttempt)
        .where(ExecutionAttempt.task_id == task_id)
        .order_by(ExecutionAttempt.attempt_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_delivery(session, task_id: str) -> GitDelivery | None:
    return session.execute(
        select(GitDelivery)
        .where(GitDelivery.task_id == task_id)
        .order_by(GitDelivery.created_at.desc(), GitDelivery.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _merge_record(session, task: Task) -> MergeRecord | None:
    if not task.current_revision_id:
        return None
    return session.execute(
        select(MergeRecord)
        .where(
            MergeRecord.task_id == task.id,
            MergeRecord.revision_id == task.current_revision_id,
        )
        .order_by(MergeRecord.created_at.desc(), MergeRecord.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _identity_candidates(session, task: Task) -> list[tuple[str, str | None]]:
    attempt = _latest_attempt(session, task.id)
    lease = None
    if attempt is not None and attempt.lease_id:
        lease = session.get(ExecutionLease, attempt.lease_id)
    worker = session.get(Worker, attempt.worker_id) if attempt is not None else None
    delivery = _latest_delivery(session, task.id)
    merge = _merge_record(session, task)
    return [
        ("fix_task.created_by", task.created_by),
        ("fix_task.owner_actor_id", task.owner_actor_id),
        (
            "revision.created_by",
            _revision_creator(session, task),
        ),
        ("attempt.agent_id", attempt.agent_id if attempt is not None else None),
        ("lease.created_by", lease.created_by if lease is not None else None),
        ("worker.owner_actor_id", worker.owner_actor_id if worker is not None else None),
        (
            "delivery.submitted_by",
            delivery.submitted_by if delivery is not None else None,
        ),
        ("merge.merged_by", merge.merged_by if merge is not None else None),
    ]


def _revision_creator(session, task: Task) -> str | None:
    if not task.current_revision_id:
        return None
    revision = session.get(TaskRevision, task.current_revision_id)
    return revision.created_by if revision is not None else None


def _assert_retest_independent(service, session, actor: ActorContext, task: Task) -> None:
    for field, value in _identity_candidates(session, task):
        if value and value == actor.actor_id:
            raise BugSelfViolation(field)


def create_report(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        service._authorize(session, actor, "bug.report.create", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            module_key = payload["module_key"].strip()
            symptom = payload["symptom"].strip()
            signature = payload.get("error_signature", "").strip()
            dedup_key = payload.get("dedup_key", "").strip()
            target_env = payload["target_env"].strip()
            task_id = payload.get("task_id")
            if task_id is not None:
                task = session.get(Task, task_id)
                if task is None or task.project_id != project_id:
                    raise DomainError("not_found", "task not found", 404)
            digest = fingerprint(project_id, module_key, symptom, signature, dedup_key)
            active = session.execute(
                select(BugCase)
                .where(
                    BugCase.project_id == project_id,
                    BugCase.fingerprint_sha256 == digest,
                    BugCase.status != "closed",
                )
                .order_by(BugCase.created_at.asc(), BugCase.id.asc())
                .limit(1)
            ).scalar_one_or_none()
            if active is not None:
                case = active
                for _ in range(2):
                    result = session.execute(
                        update(BugCase)
                        .where(
                            BugCase.id == case.id,
                            BugCase.version == case.version,
                        )
                        .values(
                            report_count=BugCase.report_count + 1,
                            updated_at=now(),
                            version=BugCase.version + 1,
                        )
                    )
                    if result.rowcount == 1:
                        break
                    session.refresh(case)
                else:
                    raise DomainError(
                        "stale_version", "bug case changed before this request", 409
                    )
                session.refresh(case)
                event = "bug.case.report_merged"
            else:
                prior = session.execute(
                    select(BugCase)
                    .where(
                        BugCase.project_id == project_id,
                        BugCase.fingerprint_sha256 == digest,
                        BugCase.status == "closed",
                    )
                    .order_by(BugCase.created_at.desc(), BugCase.id.desc())
                    .limit(1)
                ).scalar_one_or_none()
                case = BugCase(
                    id=new_id("BUGCASE"),
                    project_id=project_id,
                    fingerprint_sha256=digest,
                    module_key=module_key,
                    dedup_key=dedup_key,
                    title=symptom[:200],
                    status="open",
                    report_count=1,
                    fix_round=0,
                    retest_fail_count=0,
                    current_fix_task_id=None,
                    reopened_from_case_id=prior.id if prior is not None else None,
                    closed_at=None,
                    created_at=now(),
                    updated_at=now(),
                    version=1,
                )
                session.add(case)
                session.flush()
                event = "bug.case.opened"
            report = BugReport(
                id=new_id("BUGREP"),
                project_id=project_id,
                task_id=task_id,
                module_key=module_key,
                symptom=symptom,
                error_signature=signature,
                dedup_key=dedup_key,
                target_env=target_env,
                fingerprint_sha256=digest,
                case_id=case.id,
                reporter_actor_id=actor.actor_id,
                idempotency_key=idempotency_key or "",
                created_at=now(),
            )
            session.add(report)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="bug.report.created",
                object_type="bug_report",
                object_id=report.id,
                project_id=project_id,
                payload={"case_id": case.id, "fingerprint_sha256": digest},
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action=event,
                object_type="bug_case",
                object_id=case.id,
                project_id=project_id,
                payload={
                    "fingerprint_sha256": digest,
                    "report_count": case.report_count,
                },
            )
            return {"report": _report_view(report), "case": _case_view(case)}

        return service._idempotent(
            session,
            f"bug.report.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_reports(
    service, actor: ActorContext, project_id: str, *, limit: int, offset: int
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        service._authorize(session, actor, "bug.report.read", project_id)
        from . import gui_views

        query = select(BugReport).where(BugReport.project_id == project_id)
        if gui_views._is_restricted_tester(session, actor, project_id):
            authorized = gui_views._bug_authorized_case_ids(session, actor, project_id)
            if not authorized:
                return {"items": [], "limit": limit, "offset": offset}
            query = query.where(BugReport.case_id.in_(authorized))
        rows = session.execute(
            query.order_by(BugReport.created_at.asc(), BugReport.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_report_view(row) for row in rows], "limit": limit, "offset": offset}


def get_report(service, actor: ActorContext, report_id: str) -> dict:
    missing = False
    denied = False
    payload = None
    with service.database.session() as session:
        report = session.get(BugReport, report_id)
        if report is None or not _is_project_member(session, actor, report.project_id):
            missing = True
        else:
            from . import gui_views

            if gui_views._is_restricted_tester(session, actor, report.project_id):
                if report.case_id not in gui_views._bug_authorized_case_ids(
                        session, actor, report.project_id):
                    denied = True
            if not denied:
                service._authorize(session, actor, "bug.report.read", report.project_id)
                payload = {"report": _report_view(report)}
    if missing:
        raise DomainError("not_found", "bug report not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "bug.report.read")
        raise DomainError("not_found", "bug report not found", 404)
    return payload


def list_cases(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    status: str | None,
    module_key: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        service._authorize(session, actor, "bug.report.read", project_id)
        from . import gui_views

        query = select(BugCase).where(BugCase.project_id == project_id)
        if gui_views._is_restricted_tester(session, actor, project_id):
            authorized = gui_views._bug_authorized_case_ids(session, actor, project_id)
            if not authorized:
                return {"items": [], "limit": limit, "offset": offset}
            query = query.where(BugCase.id.in_(authorized))
        if status is not None:
            query = query.where(BugCase.status == status)
        if module_key is not None:
            query = query.where(BugCase.module_key == module_key)
        rows = session.execute(
            query.order_by(BugCase.created_at.asc(), BugCase.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_case_view(row) for row in rows], "limit": limit, "offset": offset}


def _require_case(service, session, actor: ActorContext, case_id: str) -> BugCase:
    # P1-1：非成员即便拥有全局角色，缺失与「存在但非成员」一律统一
    # ``not_found / bug case not found``，不再返回可区分的 ``object not found``，
    # 避免非受限调用者借错误文案差异探测 case 存在性。
    case = session.get(BugCase, case_id)
    if case is None or not _is_project_member(session, actor, case.project_id):
        raise DomainError("not_found", "bug case not found", 404)
    return case


def _precheck_restricted_case_write(
    service, actor: ActorContext, case_id: str, action: str
) -> None:
    """写入口防探测前置校验（只读会话内判定，退出后再抛 404 / 落锁外审计）。

    受限测试员调用写入口时：缺失 / 非成员 / 存在但不在 ``_bug_authorized_case_ids``
    一律统一 ``DomainError("not_found", "bug case not found", 404)``，响应不含 case_id
    或标题，杜绝通过状态码/错误码/文案差异探测已结案/未授权 case 的存在性；仅
    「对象存在、是项目成员且不在授权集合」时锁外落一条 ``auth.forbidden`` 审计
    （``project_id=None``、``object_id=actor.actor_id``、``attempted_action=action``）。
    非受限 actor 不受影响：缺失交由后续写事务 ``_require_case`` 处理，保持既有语义。
    """
    from . import gui_views

    missing = False
    denied = False
    with service.database.session() as session:
        case = session.get(BugCase, case_id)
        if case is None:
            # 全局受限测试员（actor_type==TESTER）对缺失 id 也须与未授权统一 404，
            # 不得落入写事务从而返回可区分的错误；其余角色交由写事务处理。
            if actor.actor_type == TESTER:
                missing = True
        elif gui_views._is_restricted_tester(session, actor, case.project_id):
            if not _is_project_member(session, actor, case.project_id):
                missing = True
            elif case.id not in gui_views._bug_authorized_case_ids(
                    session, actor, case.project_id):
                denied = True
    if missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        gui_views.audit_restricted_forbidden(service, actor, action)
        raise DomainError("not_found", "bug case not found", 404)


def get_case(service, actor: ActorContext, case_id: str) -> dict:
    missing = False
    denied = False
    payload = None
    with service.database.session() as session:
        case = session.get(BugCase, case_id)
        if case is None or not _is_project_member(session, actor, case.project_id):
            missing = True
        else:
            from . import gui_views

            if gui_views._is_restricted_tester(session, actor, case.project_id):
                if case.id not in gui_views._bug_authorized_case_ids(
                        session, actor, case.project_id):
                    denied = True
            if not denied:
                service._authorize(session, actor, "bug.report.read", case.project_id)
                reports = session.execute(
                    select(BugReport)
                    .where(BugReport.case_id == case.id)
                    .order_by(BugReport.created_at.asc(), BugReport.id.asc())
                ).scalars().all()
                links = session.execute(
                    select(BugCaseFixTask)
                    .where(BugCaseFixTask.bug_case_id == case.id)
                    .order_by(BugCaseFixTask.fix_round.asc())
                ).scalars().all()
                retests = session.execute(
                    select(BugRetestRecord)
                    .where(BugRetestRecord.bug_case_id == case.id)
                    .order_by(BugRetestRecord.retest_round.asc(), BugRetestRecord.created_at.asc())
                ).scalars().all()
                payload = {
                    "case": _case_view(case),
                    "reports": [_report_view(row) for row in reports],
                    "fix_tasks": [_link_view(row) for row in links],
                    "retests": [_retest_view(row) for row in retests],
                }
    if missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "bug.report.read")
        raise DomainError("not_found", "bug case not found", 404)
    return payload


def _target_env_of_case(session, case_id: str) -> str:
    first = _first_report(session, case_id)
    if first is None:
        raise DomainError("bug_case_not_active", "bug case has no report", 409)
    return first.target_env


def _create_fix_task_locked(
    service,
    session,
    actor: ActorContext,
    case: BugCase,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> tuple[Task, TaskRevision]:
    target_env = _target_env_of_case(session, case.id)
    requested_env = payload.get("target_env")
    if requested_env is not None and requested_env.strip() != target_env:
        raise DomainError(
            "target_env_mismatch", "target_env does not match first report", 409
        )
    priority = payload.get("priority") or "P2"
    difficulty = payload.get("difficulty") or "D2"
    acceptance = payload.get("acceptance_criteria") or [
        f"target_env={target_env}",
        "bug retest passed on merged commit",
        "failed retest returns to reopened with a new fix round",
    ]
    constraints = payload.get("constraints") or [f"bug_case={case.id}"]
    title = f"Fix: {case.title}"
    goal = (
        f"Fix bug case {case.id} fingerprint {case.fingerprint_sha256} "
        f"for target environment {target_env}"
    )
    task = Task(
        id=new_id("TASK"),
        project_id=case.project_id,
        title=title[:200],
        goal=goal,
        priority=priority,
        difficulty=difficulty,
        lifecycle_status="draft",
        execution_status="pending",
        test_status="pending",
        merge_status="not_applicable",
        build_status="not_applicable",
        release_status="not_applicable",
        acceptance_status="pending",
        created_by=actor.actor_id,
        owner_actor_id=actor.actor_id,
        current_revision_id=None,
        current_revision_no=0,
        version=1,
        created_at=now(),
        updated_at=now(),
    )
    session.add(task)
    session.flush()
    revision = TaskRevision(
        id=new_id("REV"),
        task_id=task.id,
        revision_no=1,
        title=task.title,
        goal=goal,
        constraints=constraints,
        acceptance_criteria=acceptance,
        created_by=actor.actor_id,
        created_at=now(),
        content_hash=content_hash(
            {
                "title": task.title,
                "goal": goal,
                "constraints": constraints,
                "acceptance_criteria": acceptance,
                "priority": priority,
                "difficulty": difficulty,
            }
        ),
    )
    session.add(revision)
    session.flush()
    task.current_revision_id = revision.id
    task.current_revision_no = 1
    service._task_event(
        session,
        task_id=task.id,
        event_type="task.created",
        actor_id=actor.actor_id,
        payload={"revision_id": revision.id, "revision_no": 1, "bug_case_id": case.id},
        idempotency_key=idempotency_key,
    )
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action="task.created",
        object_type="task",
        object_id=task.id,
        project_id=case.project_id,
        payload={"revision_id": revision.id, "bug_case_id": case.id},
    )
    return task, revision


def dispatch_fix_task(
    service, actor: ActorContext, case_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    # 任何 DB / case 读取前先做全局角色预检：TESTER 等无权角色对缺失与存在 case
    # 均直接 403（锁外 auth.forbidden），杜绝通过 404/403 差异探测存在性。
    service._precheck_actor_type(actor, "bug.fix.dispatch")
    # 进写事务前走只读受限范围预检，覆盖 actor_type==AGENT 且 project_role=="tester"
    # 的项目级受限测试员，避免其在 CASE-NOPE 404 vs CASE-OTHER 403 间探测。
    _precheck_restricted_case_write(service, actor, case_id, "bug.fix.dispatch")
    with service.database.session() as session, session.begin():
        case = _require_case(service, session, actor, case_id)
        service._authorize(session, actor, "bug.fix.dispatch", case.project_id)
        request = {"case_id": case_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            if payload.get("expected_version") != case.version:
                raise DomainError(
                    "stale_version", "bug case changed before this request", 409
                )
            if case.status in ("fixing", "retesting") and case.current_fix_task_id:
                raise DomainError(
                    "duplicate_fix_task", "active fix task already exists", 409
                )
            if case.status not in ("open", "reopened"):
                raise DomainError(
                    "bug_case_not_active", "bug case is not open for dispatch", 409
                )
            task, _revision_row = _create_fix_task_locked(
                service,
                session,
                actor,
                case,
                payload=payload,
                idempotency_key=idempotency_key,
            )
            link = BugCaseFixTask(
                id=new_id("BUGLINK"),
                project_id=case.project_id,
                bug_case_id=case.id,
                fix_task_id=task.id,
                fix_round=case.fix_round + 1,
                created_by=actor.actor_id,
                created_at=now(),
            )
            session.add(link)
            session.flush()
            result = session.execute(
                update(BugCase)
                .where(BugCase.id == case.id, BugCase.version == case.version)
                .values(
                    status="fixing",
                    current_fix_task_id=task.id,
                    fix_round=case.fix_round + 1,
                    updated_at=now(),
                    version=BugCase.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "bug case changed before this request", 409
                )
            session.refresh(case)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="bug.fix_task.dispatched",
                object_type="bug_case",
                object_id=case.id,
                project_id=case.project_id,
                payload={
                    "fix_task_id": task.id,
                    "fix_round": link.fix_round,
                },
            )
            return {
                "case": _case_view(case),
                "fix_task": _task(task),
                "link": _link_view(link),
            }

        return service._idempotent(
            session,
            f"bug.fix.dispatch:{case_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_fix_tasks(service, actor: ActorContext, case_id: str) -> dict:
    missing = False
    denied = False
    payload = None
    with service.database.session() as session:
        case = session.get(BugCase, case_id)
        if case is None or not _is_project_member(session, actor, case.project_id):
            missing = True
        else:
            from . import gui_views

            if gui_views._is_restricted_tester(session, actor, case.project_id):
                if case.id not in gui_views._bug_authorized_case_ids(
                        session, actor, case.project_id):
                    denied = True
            if not denied:
                service._authorize(session, actor, "bug.report.read", case.project_id)
                rows = session.execute(
                    select(BugCaseFixTask)
                    .where(BugCaseFixTask.bug_case_id == case.id)
                    .order_by(BugCaseFixTask.fix_round.asc())
                ).scalars().all()
                payload = {"items": [_link_view(row) for row in rows]}
    if missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "bug.report.read")
        raise DomainError("not_found", "bug case not found", 404)
    return payload


def bind_bug_target_release(
    service, actor: ActorContext, case_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    service._precheck_actor_type(actor, "bug.target.bind")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
    payload = _normalize_target_release_payload(payload)
    verified_input = payload["verified_head_sha"]
    project_id = None
    missing = False
    denied = False
    with service.database.session() as session:
        from . import gui_views

        case = session.get(BugCase, case_id)
        if case is None:
            if actor.actor_type == TESTER:
                missing = True
        elif gui_views._is_restricted_tester(session, actor, case.project_id):
            if not _is_project_member(session, actor, case.project_id):
                missing = True
            elif case.id not in gui_views._bug_authorized_case_ids(
                    session, actor, case.project_id):
                denied = True
        if case is not None and not missing and not denied:
            project_id = case.project_id
            _authorize_readonly(service, session, actor, "bug.target.bind", project_id)
    if missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "bug.target.bind")
        raise DomainError("not_found", "bug case not found", 404)
    request_payload = {
        "case_id": case_id,
        "actor_id": actor.actor_id,
        "payload": payload,
    }
    try:
        with service.database.session() as session, session.begin():
            case = _require_case(service, session, actor, case_id)
            scope = f"bug.target.bind:{case.project_id}:{actor.actor_id}:{case_id}"

            def action():
                if case.status not in ("fixing", "retesting"):
                    raise DomainError(
                        "bug_case_not_active",
                        "bug case is not active for target release binding",
                        409,
                    )
                if payload.get("expected_version") != case.version:
                    raise DomainError(
                        "stale_version", "bug case changed before this request", 409
                    )
                fix_task_id = payload.get("fix_task_id")
                if fix_task_id != case.current_fix_task_id:
                    raise DomainError(
                        "target_release_mismatch",
                        "fix_task_id is not the current fix task",
                        409,
                    )
                fix_round = case.fix_round
                if fix_round < 1:
                    raise DomainError(
                        "bug_case_not_active", "bug case has no active fix round", 409
                    )
                task = session.get(Task, fix_task_id)
                if task is None or task.project_id != case.project_id:
                    raise DomainError("not_found", "fix task not found", 404)
                if task.lifecycle_status != "merged":
                    raise DomainError(
                        "fix_task_not_merged", "fix task is not merged", 409
                    )
                delivery_id = payload.get("delivery_id")
                delivery = session.get(GitDelivery, delivery_id) if delivery_id else None
                if (
                    delivery is None
                    or delivery.project_id != case.project_id
                    or delivery.task_id != fix_task_id
                ):
                    raise DomainError(
                        "target_release_mismatch",
                        "delivery does not belong to this fix task",
                        409,
                    )
                if delivery.head_sha != verified_input:
                    raise DomainError(
                        "head_sha_mismatch",
                        "delivery head does not match verified_head_sha",
                        409,
                    )
                version_tag = payload["version_tag"].strip()
                target_env = payload["target_env"].strip()
                release_build_id = payload.get("release_build_id")
                if release_build_id is not None:
                    build = session.get(ReleaseBuild, release_build_id)
                    if build is None or build.project_id != case.project_id:
                        raise DomainError("not_found", "release build not found", 404)
                    if (
                        build.git_commit_sha != verified_input
                        or build.version_tag != version_tag
                    ):
                        raise DomainError(
                            "target_release_mismatch",
                            "release build does not match version_tag/verified_head_sha",
                            409,
                        )
                existing = session.execute(
                    select(BugTargetRelease.id).where(
                        BugTargetRelease.project_id == case.project_id,
                        BugTargetRelease.bug_case_id == case.id,
                        BugTargetRelease.fix_round == fix_round,
                        BugTargetRelease.target_env == target_env,
                    )
                ).scalars().first()
                if existing is not None:
                    raise DomainError(
                        "target_release_conflict",
                        "target release already bound for this round/env",
                        409,
                    )
                row = BugTargetRelease(
                    id=new_id("BUGTR"),
                    project_id=case.project_id,
                    bug_case_id=case.id,
                    fix_task_id=fix_task_id,
                    fix_round=fix_round,
                    delivery_id=delivery_id,
                    release_build_id=release_build_id,
                    version_tag=version_tag,
                    verified_head_sha=verified_input,
                    target_env=target_env,
                    bound_by=actor.actor_id,
                    bound_at=now(),
                )
                session.add(row)
                try:
                    session.flush()
                except IntegrityError as exc:
                    if (
                        isinstance(exc.orig, sqlite3.IntegrityError)
                        and "bug_target_releases" in str(exc.orig)
                    ):
                        raise DomainError(
                            "target_release_conflict",
                            "target release already bound for this round/env",
                            409,
                        ) from exc
                    raise
                result = session.execute(
                    update(BugCase)
                    .where(BugCase.id == case.id, BugCase.version == case.version)
                    .values(version=BugCase.version + 1, updated_at=now())
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "stale_version", "bug case changed before this request", 409
                    )
                session.refresh(case)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="bug.case.target_release_bound",
                    object_type="bug_case",
                    object_id=case.id,
                    project_id=case.project_id,
                    payload={
                        "fix_task_id": fix_task_id,
                        "fix_round": fix_round,
                        "delivery_id": delivery_id,
                        "version_tag": version_tag,
                        "target_env": target_env,
                        "verified_head_sha": verified_input,
                    },
                )
                return {
                    "target_release": _target_release_view(row),
                    "case": _case_view(case),
                }

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except IntegrityError as exc:
        resolved = project_id or "unknown"
        return _recover_idempotency(
            service,
            actor,
            resolved,
            "bug.target.bind",
            f"bug.target.bind:{resolved}:{actor.actor_id}:{case_id}",
            idempotency_key or "",
            request_payload,
            exc,
        )


def list_bug_target_releases(
    service, actor: ActorContext, case_id: str, *, limit: int = 100, offset: int = 0
) -> dict:
    service._precheck_actor_type(actor, "bug.target.read")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise DomainError("validation_error", "limit is invalid", 422)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    missing = False
    denied = False
    payload = None
    with service.database.session() as session:
        case = session.get(BugCase, case_id)
        if case is None or not _is_project_member(session, actor, case.project_id):
            missing = True
        else:
            from . import gui_views

            if gui_views._is_restricted_tester(session, actor, case.project_id):
                if case.id not in gui_views._bug_authorized_case_ids(
                        session, actor, case.project_id):
                    denied = True
            if not denied:
                _authorize_readonly(
                    service, session, actor, "bug.target.read", case.project_id
                )
                rows = session.execute(
                    select(BugTargetRelease)
                    .where(BugTargetRelease.bug_case_id == case.id)
                    .order_by(
                        BugTargetRelease.fix_round.asc(),
                        BugTargetRelease.bound_at.asc(),
                        BugTargetRelease.id.asc(),
                    )
                    .offset(offset)
                    .limit(limit)
                ).scalars().all()
                payload = {
                    "items": [_target_release_view(row) for row in rows],
                    "limit": limit,
                    "offset": offset,
                }
    if missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "bug.target.read")
        raise DomainError("not_found", "bug case not found", 404)
    return payload


def submit_retest(
    service, actor: ActorContext, case_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    # P1-1：非受限调用者写入口防探测——任何 DB/case 读取前先做全局角色预检，
    # 无权角色（DEVELOPER/AGENT/WORKER 等）对缺失与存在 case 一律直接 403，
    # 杜绝以 404/403 差异探测存在性。
    service._precheck_actor_type(actor, "bug.retest.create")
    _precheck_restricted_case_write(service, actor, case_id, "bug.retest.create")
    project_id = ""
    try:
        with service.database.session() as session, session.begin():
            case = _require_case(service, session, actor, case_id)
            project_id = case.project_id
            service._authorize(session, actor, "bug.retest.create", case.project_id)
            request = {
                "case_id": case_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }

            def action():
                if case.status not in ("fixing", "retesting"):
                    raise DomainError(
                        "bug_case_not_active", "bug case is not awaiting retest", 409
                    )
                fix_task_id = payload["fix_task_id"]
                if fix_task_id != case.current_fix_task_id:
                    raise DomainError(
                        "bug_case_not_active", "fix task is not the current one", 409
                    )
                task = session.get(Task, fix_task_id)
                if task is None:
                    raise DomainError("not_found", "fix task not found", 404)
                if task.lifecycle_status != "merged":
                    raise DomainError(
                        "fix_task_not_merged", "fix task is not merged", 409
                    )
                merge = _merge_record(session, task)
                if merge is None:
                    raise DomainError(
                        "fix_task_not_merged", "merge record is missing", 409
                    )
                verified = _view_sha40(payload["verified_head_sha"], "verified_head_sha")
                if verified != merge.merge_sha:
                    raise DomainError(
                        "head_sha_mismatch", "verified head does not match merge", 409
                    )
                delivery_id = payload.get("delivery_id")
                if delivery_id is not None:
                    delivery = session.get(GitDelivery, delivery_id)
                    if (
                        delivery is None
                        or delivery.task_id != task.id
                        or merge.delivery_id != delivery.id
                    ):
                        raise DomainError(
                            "delivery_mismatch",
                            "delivery does not belong to this fix task merge",
                            409,
                        )
                target_env = payload["target_env"].strip()
                if target_env != _target_env_of_case(session, case.id):
                    raise DomainError(
                        "target_env_mismatch",
                        "target_env does not match first report",
                        409,
                    )
                binding_any = _target_release_for_case_in_tx(session, case)
                if binding_any is not None or delivery_id is not None:
                    if delivery_id is None:
                        raise DomainError(
                            "retest_delivery_required",
                            "bound target release requires delivery_id",
                            422,
                        )
                    bound_delivery = session.get(GitDelivery, delivery_id)
                    if (
                        bound_delivery is None
                        or bound_delivery.head_sha != verified
                    ):
                        raise DomainError(
                            "head_sha_mismatch",
                            "delivery head does not match verified_head_sha",
                            409,
                        )
                    if binding_any is not None:
                        binding = _target_release_for_case_in_tx(
                            session, case, target_env=target_env
                        )
                        if binding is None:
                            raise DomainError(
                                "target_env_mismatch",
                                "target_env does not match bound target release",
                                409,
                            )
                        if bound_delivery.id != binding.delivery_id:
                            raise DomainError(
                                "target_release_mismatch",
                                "delivery does not match bound target release",
                                409,
                            )
                        if target_env != binding.target_env:
                            raise DomainError(
                                "target_env_mismatch",
                                "target_env does not match bound target release",
                                409,
                            )
                        if binding.verified_head_sha != verified:
                            raise DomainError(
                                "head_sha_mismatch",
                                "verified head does not match bound target release",
                                409,
                            )
                verdict = payload["verdict"]
                failure = payload.get("failure_reason", "")
                evidence = _view_sha256(payload["evidence_sha256"], "evidence_sha256")
                if verdict == "passed" and failure:
                    raise DomainError(
                        "validation_error", "passed requires empty failure_reason", 422
                    )
                if verdict == "failed" and not failure.strip():
                    raise DomainError(
                        "validation_error", "failed requires failure_reason", 422
                    )
                _assert_retest_independent(service, session, actor, task)
                retest = BugRetestRecord(
                    id=new_id("BUGRETEST"),
                    project_id=case.project_id,
                    bug_case_id=case.id,
                    fix_task_id=task.id,
                    retest_round=case.fix_round,
                    delivery_id=delivery_id,
                    verified_head_sha=verified,
                    target_env=target_env,
                    verdict=verdict,
                    evidence_ref=payload["evidence_ref"],
                    evidence_sha256=evidence,
                    tester_actor_id=actor.actor_id,
                    failure_reason=failure,
                    idempotency_key=idempotency_key or "",
                    created_at=now(),
                )
                session.add(retest)
                session.flush()
                values = {
                    "status": "retesting" if verdict == "passed" else "reopened",
                    "updated_at": now(),
                    "version": BugCase.version + 1,
                }
                if verdict == "failed":
                    values["retest_fail_count"] = BugCase.retest_fail_count + 1
                result = session.execute(
                    update(BugCase)
                    .where(BugCase.id == case.id, BugCase.version == case.version)
                    .values(**values)
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "stale_version", "bug case changed before this request", 409
                    )
                session.refresh(case)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="bug.retest.recorded",
                    object_type="bug_retest_record",
                    object_id=retest.id,
                    project_id=case.project_id,
                    payload={
                        "case_id": case.id,
                        "fix_task_id": task.id,
                        "retest_round": retest.retest_round,
                        "verdict": verdict,
                    },
                )
                return {"retest": _retest_view(retest), "case": _case_view(case)}

            return service._idempotent(
                session,
                f"bug.retest.create:{case_id}:{actor.actor_id}",
                idempotency_key,
                request,
                action,
            )
    except BugSelfViolation as exc:
        with service.database.session() as session, session.begin():
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="bug.self_retest_rejected",
                object_type="bug_case",
                object_id=case_id,
                project_id=project_id or None,
                payload={"matched_field": exc.matched_field},
            )
        raise DomainError(
            "self_retest_forbidden", "retester must be independent", 403
        ) from exc


def list_retests(
    service, actor: ActorContext, case_id: str, *, retest_round: int | None
) -> dict:
    missing = False
    denied = False
    payload = None
    with service.database.session() as session:
        case = session.get(BugCase, case_id)
        if case is None or not _is_project_member(session, actor, case.project_id):
            missing = True
        else:
            from . import gui_views

            if gui_views._is_restricted_tester(session, actor, case.project_id):
                if case.id not in gui_views._bug_authorized_case_ids(
                        session, actor, case.project_id):
                    denied = True
            if not denied:
                service._authorize(session, actor, "bug.report.read", case.project_id)
                query = select(BugRetestRecord).where(BugRetestRecord.bug_case_id == case.id)
                if retest_round is not None:
                    query = query.where(BugRetestRecord.retest_round == retest_round)
                rows = session.execute(
                    query.order_by(
                        BugRetestRecord.retest_round.asc(), BugRetestRecord.created_at.asc()
                    )
                ).scalars().all()
                payload = {"items": [_retest_view(row) for row in rows]}
    if missing:
        raise DomainError("not_found", "bug case not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "bug.report.read")
        raise DomainError("not_found", "bug case not found", 404)
    return payload


def _require_merged_fix_task(service, session, case: BugCase, fix_task_id: str):
    if fix_task_id != case.current_fix_task_id:
        raise DomainError(
            "fix_task_not_merged", "fix task is not the current one", 409
        )
    task = session.get(Task, fix_task_id)
    if task is None:
        raise DomainError("not_found", "fix task not found", 404)
    if task.lifecycle_status != "merged":
        raise DomainError("fix_task_not_merged", "fix task is not merged", 409)
    merge = _merge_record(session, task)
    if merge is None:
        raise DomainError("fix_task_not_merged", "merge record is missing", 409)
    return task, merge


def close_case(
    service, actor: ActorContext, case_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    # P1-1：非受限调用者写入口防探测——任何 DB/case 读取前先做全局角色预检，
    # 无权角色对缺失与存在 case 一律直接 403，杜绝以 404/403 差异探测存在性。
    service._precheck_actor_type(actor, "bug.close")
    _precheck_restricted_case_write(service, actor, case_id, "bug.close")
    project_id = ""
    try:
        with service.database.session() as session, session.begin():
            case = _require_case(service, session, actor, case_id)
            project_id = case.project_id
            service._authorize(session, actor, "bug.close", case.project_id)
            request = {"case_id": case_id, "actor_id": actor.actor_id, "payload": payload}

            def action():
                if payload.get("expected_version") != case.version:
                    raise DomainError(
                        "stale_version", "bug case changed before this request", 409
                    )
                if case.status != "retesting":
                    raise DomainError(
                        "bug_case_not_active", "bug case is not awaiting close", 409
                    )
                task, merge = _require_merged_fix_task(
                    service, session, case, payload["fix_task_id"]
                )
                retest = session.get(BugRetestRecord, payload["retest_id"])
                if (
                    retest is None
                    or retest.bug_case_id != case.id
                    or retest.fix_task_id != task.id
                ):
                    raise DomainError("retest_required", "retest record not found", 409)
                if retest.verdict != "passed":
                    raise DomainError("retest_required", "retest is not passed", 409)
                if retest.verified_head_sha != merge.merge_sha:
                    raise DomainError(
                        "head_sha_mismatch", "retest head is stale", 409
                    )
                if retest.retest_round != case.fix_round:
                    raise DomainError(
                        "retest_required", "retest round is not current", 409
                    )
                if payload["target_env"].strip() != retest.target_env:
                    raise DomainError(
                        "target_env_mismatch", "target_env is inconsistent", 409
                    )
                failed = session.execute(
                    select(func.count())
                    .select_from(BugRetestRecord)
                    .where(
                        BugRetestRecord.bug_case_id == case.id,
                        BugRetestRecord.retest_round == case.fix_round,
                        BugRetestRecord.verdict == "failed",
                    )
                ).scalar_one()
                if failed:
                    raise DomainError(
                        "retest_failed_unresolved",
                        "failed retest in the current round is unresolved",
                        409,
                    )
                binding_any = _target_release_for_case_in_tx(session, case)
                if binding_any is not None:
                    binding = _target_release_for_case_in_tx(
                        session, case, target_env=retest.target_env
                    )
                    if binding is None:
                        raise DomainError(
                            "target_env_mismatch",
                            "target_env does not match any bound target release",
                            409,
                        )
                    if (
                        retest.delivery_id is None
                        or retest.delivery_id != binding.delivery_id
                    ):
                        raise DomainError(
                            "target_release_mismatch",
                            "retest delivery does not match bound target release",
                            409,
                        )
                    if retest.verified_head_sha != binding.verified_head_sha:
                        raise DomainError(
                            "head_sha_mismatch",
                            "retest head does not match bound target release",
                            409,
                        )
                _assert_retest_independent(service, session, actor, task)
                result = session.execute(
                    update(BugCase)
                    .where(BugCase.id == case.id, BugCase.version == case.version)
                    .values(
                        status="closed",
                        closed_at=now(),
                        updated_at=now(),
                        version=BugCase.version + 1,
                    )
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "stale_version", "bug case changed before this request", 409
                    )
                session.refresh(case)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="bug.case.closed",
                    object_type="bug_case",
                    object_id=case.id,
                    project_id=case.project_id,
                    payload={
                        "fix_task_id": task.id,
                        "retest_id": retest.id,
                        "merge_sha": merge.merge_sha,
                        "target_env": retest.target_env,
                    },
                )
                return {"case": _case_view(case)}

            return service._idempotent(
                session,
                f"bug.close:{case_id}:{actor.actor_id}",
                idempotency_key,
                request,
                action,
            )
    except BugSelfViolation as exc:
        with service.database.session() as session, session.begin():
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="bug.self_close_rejected",
                object_type="bug_case",
                object_id=case_id,
                project_id=project_id or None,
                payload={"matched_field": exc.matched_field},
            )
        raise DomainError(
            "self_close_forbidden", "closer must be independent", 403
        ) from exc


def reopen_case(
    service, actor: ActorContext, case_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    # P1-1：非受限调用者写入口防探测——任何 DB/case 读取前先做全局角色预检，
    # 无权角色对缺失与存在 case 一律直接 403，杜绝以 404/403 差异探测存在性。
    service._precheck_actor_type(actor, "bug.reopen")
    # P0-1：受限测试员重开前先在只读会话内校验存在性/成员/授权集合；缺失、非成员、
    # 存在但未授权统一 404（不含 case_id/标题），仅未授权侧锁外落 auth.forbidden。
    _precheck_restricted_case_write(service, actor, case_id, "bug.reopen")
    with service.database.session() as session, session.begin():
        case = _require_case(service, session, actor, case_id)
        service._authorize(session, actor, "bug.reopen", case.project_id)
        request = {"case_id": case_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            if payload.get("expected_version") != case.version:
                raise DomainError(
                    "stale_version", "bug case changed before this request", 409
                )
            if case.status != "closed":
                raise DomainError(
                    "reopen_not_applicable", "only closed bug cases can be reopened", 409
                )
            active = session.execute(
                select(BugCase.id)
                .where(
                    BugCase.project_id == case.project_id,
                    BugCase.fingerprint_sha256 == case.fingerprint_sha256,
                    BugCase.status != "closed",
                    BugCase.id != case.id,
                )
                .limit(1)
            ).scalars().first()
            if active is not None:
                raise DomainError(
                    "active_fingerprint_exists",
                    "another active case has the same fingerprint",
                    409,
                )
            result = session.execute(
                update(BugCase)
                .where(BugCase.id == case.id, BugCase.version == case.version)
                .values(
                    status="reopened",
                    closed_at=None,
                    updated_at=now(),
                    version=BugCase.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "bug case changed before this request", 409
                )
            session.refresh(case)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="bug.case.reopened",
                object_type="bug_case",
                object_id=case.id,
                project_id=case.project_id,
                payload={"reason": payload["reason"], "fix_round": case.fix_round},
            )
            return {"case": _case_view(case)}

        return service._idempotent(
            session,
            f"bug.reopen:{case_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )
