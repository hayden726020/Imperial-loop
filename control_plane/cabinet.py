from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import (
    AcceptanceReview,
    CabinetReport,
    ExecutionAttempt,
    GitDelivery,
    IdempotencyKey,
    LeaseHandoff,
    MergeApproval,
    MergeRecord,
    ProjectMembership,
    ProjectModuleRule,
    Task,
    TaskRevision,
)
from .service import (
    AGENT,
    ActorContext,
    DomainError,
    SUPREME,
    _tier_max,
    evaluate_multimodule_requirements,
    freeze_delivery_snapshot,
    m3_approval_reasons,
    module_gate_reasons,
    new_id,
    now,
    payload_hash,
)
from .xingbu import REASON_MESSAGES, evaluate_merge_gate

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ACR_RE = re.compile(
    r"^ACR-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
BRANCH_RE = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$")
FILLER_WORDS = {
    "ok",
    "pass",
    "passed",
    "done",
    "fixed",
    "lgtm",
    "success",
    "通过",
    "已通过",
    "已测试",
    "已修复",
    "没问题",
    "应该通过",
    "看起来正确",
}
SECRET_PATTERNS = [
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("github_token", re.compile(r"\bgh[opsur]_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    (
        "private_key",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE (?:KEY|KEY BLOCK)-----", re.IGNORECASE),
    ),
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")),
]
IDEMPOTENCY_UNIQUE = "UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key"
MERGE_UNIQUE = (
    "UNIQUE constraint failed: merge_records.task_id, "
    "merge_records.revision_id, merge_records.delivery_id"
)


class _SecretDetected(Exception):
    def __init__(self, field: str, pattern: str, count: int):
        super().__init__(field)
        self.field = field
        self.pattern = pattern
        self.count = count


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _summary(value, field: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise DomainError("evidence_insufficient", f"{field} is required", 422)
    normalized = _normalize(value)
    if len(normalized) < 8 or len(normalized) > max_length:
        raise DomainError("evidence_insufficient", f"{field} length is invalid", 422)
    if normalized.lower() in FILLER_WORDS:
        raise DomainError("evidence_insufficient", f"{field} is too vague", 422)
    return normalized


def _scan_text(field: str, value: str) -> None:
    if not isinstance(value, str):
        return
    for name, pattern in SECRET_PATTERNS:
        count = len(pattern.findall(value))
        if count:
            raise _SecretDetected(field, name, count)


def _scan_values(values: list[tuple[str, str]]) -> None:
    for field, value in values:
        _scan_text(field, value)


def _audit_secret(
    service,
    actor: ActorContext,
    project_id: str,
    object_type: str,
    object_id: str,
    field: str,
    pattern: str,
    count: int,
) -> None:
    with service.database.session() as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="cabinet.secret_rejected",
            object_type=object_type,
            object_id=object_id,
            project_id=project_id,
            payload={"field": field, "pattern": pattern, "count": count},
        )


def _audit_and_raise(
    service,
    actor: ActorContext,
    project_id: str,
    object_type: str,
    object_id: str,
    action: str,
    code: str,
    message: str,
    status: int,
    payload: dict,
) -> None:
    with service.database.session() as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=action,
            object_type=object_type,
            object_id=object_id,
            project_id=project_id,
            payload=payload,
        )
    raise DomainError(code, message, status)


def _gate_rejected(
    service,
    actor: ActorContext,
    project_id: str,
    task_id: str,
    delivery_id: str,
    review_ref: str,
    reasons: list[str],
) -> None:
    with service.database.session() as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="merge.gate_rejected",
            object_type="task",
            object_id=task_id,
            project_id=project_id,
            payload={
                "task_id": task_id,
                "delivery_id": delivery_id,
                "xingbu_review_ref": review_ref,
                "reason_codes": reasons,
            },
        )
    raise DomainError(
        "merge_gate_denied",
        "merge gate denied",
        409,
        {"reasons": [{"code": code, "message": REASON_MESSAGES[code]} for code in reasons]},
    )


def _sha(value, field: str) -> str:
    if not isinstance(value, str) or not SHA40_RE.match(value):
        raise DomainError("validation_error", f"{field} must be 40 lowercase hex", 422)
    return value


def _sha256(value, field: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.match(value):
        raise DomainError("validation_error", f"{field} must be 64 lowercase hex", 422)
    return value


def _branch(value, *, protected: bool) -> str:
    if not isinstance(value, str):
        raise DomainError("validation_error", "branch_name is required", 422)
    normalized = value.strip()
    if (
        not BRANCH_RE.match(normalized)
        or normalized.startswith("/")
        or normalized.endswith("/")
        or any(char.isspace() or ord(char) < 32 for char in normalized)
    ):
        raise DomainError("validation_error", "branch_name is invalid", 422)
    if protected and normalized.lower() in {"main", "master"}:
        raise DomainError(
            "protected_branch_forbidden",
            "delivery branch must not be main or master",
            422,
        )
    return normalized


def _safe_relative(value, field: str, *, allow_plan: bool = False) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
        raise DomainError(f"invalid_{field}", f"{field} is invalid", 422)
    normalized = value.strip()
    if (
        normalized.startswith(("/", "\\"))
        or "\\" in normalized
        or re.match(r"^[A-Za-z]:", normalized)
        or ".." in normalized.split("/")
        or any(part in {"", "."} for part in normalized.split("/"))
    ):
        raise DomainError(f"invalid_{field}", f"{field} is invalid", 422)
    if not allow_plan and any(part.lower() == "plan" for part in normalized.split("/")):
        raise DomainError(f"invalid_{field}", f"{field} must not reference Plan/", 422)
    lowered = normalized.lower()
    if any(
        marker in lowered
        for marker in ("users/", "home/", ".ssh", ".aws", "appdata", "~")
    ):
        raise DomainError(f"invalid_{field}", f"{field} exposes local paths", 422)
    return normalized


def _pr_url(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 500:
        raise DomainError("invalid_pr_url", "pr_url is invalid", 422)
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise DomainError("invalid_pr_url", "pr_url must be https without credentials", 422)
    return value


def _delivery_view(row: GitDelivery) -> dict:
    return {
        "delivery_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "attempt_id": row.attempt_id,
        "base_sha": row.base_sha,
        "head_sha": row.head_sha,
        "branch_name": row.branch_name,
        "worktree_ref": row.worktree_ref,
        "changed_files": row.changed_files,
        "diff_summary": row.diff_summary,
        "pr_number": row.pr_number,
        "pr_url": row.pr_url,
        "submitted_by": row.submitted_by,
        "delivery_sha256": row.delivery_sha256,
        "idempotency_key": row.idempotency_key,
        "created_at": row.created_at,
    }


def _merge_view(row: MergeRecord) -> dict:
    return {
        "merge_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "delivery_id": row.delivery_id,
        "merge_level": row.merge_level,
        "target_branch": row.target_branch,
        "expected_base_sha": row.expected_base_sha,
        "head_sha": row.head_sha,
        "merge_sha": row.merge_sha,
        "xingbu_review_ref": row.xingbu_review_ref,
        "xingbu_verdict": row.xingbu_verdict,
        "ci_check_summary": row.ci_check_summary,
        "m3_approval_ref": row.m3_approval_ref,
        "merged_by": row.merged_by,
        "merge_sha256": row.merge_sha256,
        "idempotency_key": row.idempotency_key,
        "created_at": row.created_at,
    }


def _report_view(row: CabinetReport) -> dict:
    return {
        "report_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "report_type": row.report_type,
        "target_channel": row.target_channel,
        "summary": row.summary,
        "related_object_refs": row.related_object_refs,
        "reported_by": row.reported_by,
        "report_sha256": row.report_sha256,
        "idempotency_key": row.idempotency_key,
        "created_at": row.created_at,
    }


def _sha256_json(payload: dict) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _merge_business(
    *,
    project_id: str,
    task_id: str,
    revision_id: str,
    revision_no: int,
    delivery_id: str,
    merge_level: str,
    target_branch: str,
    expected_base_sha: str,
    head_sha: str,
    merge_sha: str,
    xingbu_review_ref: str,
    xingbu_verdict: str | None,
    ci_check_summary: str,
    m3_approval_ref: str | None,
    merged_by: str,
) -> dict:
    return {
        "project_id": project_id,
        "task_id": task_id,
        "revision_id": revision_id,
        "revision_no": revision_no,
        "delivery_id": delivery_id,
        "merge_level": merge_level,
        "target_branch": target_branch,
        "expected_base_sha": expected_base_sha,
        "head_sha": head_sha,
        "merge_sha": merge_sha,
        "xingbu_review_ref": xingbu_review_ref,
        "xingbu_verdict": xingbu_verdict,
        "ci_check_summary": ci_check_summary,
        "m3_approval_ref": m3_approval_ref,
        "merged_by": merged_by,
    }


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
    if not isinstance(exc.orig, sqlite3.IntegrityError) or str(exc.orig) != IDEMPOTENCY_UNIQUE:
        raise exc
    with service.database.session() as session, session.begin():
        service._authorize(session, actor, action, project_id)
        row = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if row is None:
            raise exc
        if row.request_hash != payload_hash(request_payload):
            raise DomainError("idempotency_conflict", "same key with a different payload", 409)
        return json.loads(row.response_json)


def create_delivery(
    service, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    project_id = None
    try:
        with service.database.session() as session, session.begin():
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
            service._authorize(session, actor, "git.delivery.create", project_id)
            if payload.get("revision_id") != task.current_revision_id or payload.get("revision_no") != task.current_revision_no:
                raise DomainError("stale_revision", "revision is not current", 409)
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                raise DomainError("stale_revision", "revision is not current", 409)
            attempt = session.get(ExecutionAttempt, payload.get("attempt_id"))
            if attempt is None or attempt.task_id != task_id:
                raise DomainError("not_found", "attempt not found", 404)
            if attempt.revision_id != revision.id:
                raise DomainError("attempt_mismatch", "attempt revision is not current", 409)
            if attempt.status != "succeeded":
                raise DomainError("attempt_not_ready", "attempt has not succeeded", 409)
            handed_off = session.execute(
                select(LeaseHandoff.id).where(LeaseHandoff.from_attempt_id == attempt.id)
            ).scalars().first()
            if handed_off is not None:
                raise DomainError(
                    "attempt_superseded", "attempt was superseded by a handoff", 409
                )
            requested_token = payload.get("fencing_token")
            if requested_token is not None and requested_token != attempt.fencing_token:
                raise DomainError("stale_fencing_token", "fencing token is stale", 409)
            base_sha = _sha(payload.get("base_sha"), "base_sha")
            head_sha = _sha(payload.get("head_sha"), "head_sha")
            if head_sha == base_sha:
                raise DomainError("validation_error", "head_sha must differ from base_sha", 422)
            branch_name = _branch(payload.get("branch_name"), protected=True)
            worktree_ref = _safe_relative(payload.get("worktree_ref"), "worktree_ref")
            changed_files = payload.get("changed_files")
            if not isinstance(changed_files, list) or not 1 <= len(changed_files) <= 200:
                raise DomainError("invalid_changed_file", "changed_files is invalid", 422)
            changed_files = [
                _safe_relative(item, "changed_file", allow_plan=False)
                for item in changed_files
            ]
            diff_summary = _summary(payload.get("diff_summary"), "diff_summary", 2000)
            pr_number = payload.get("pr_number")
            if pr_number is not None and (
                isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number < 1
            ):
                raise DomainError("validation_error", "pr_number must be positive", 422)
            pr_url = _pr_url(payload.get("pr_url"))
            _scan_values(
                [
                    ("worktree_ref", worktree_ref),
                    ("diff_summary", diff_summary),
                    ("branch_name", branch_name),
                    *[(f"changed_files[{i}]", item) for i, item in enumerate(changed_files)],
                    *([("pr_url", pr_url)] if pr_url else []),
                ]
            )
            business = {
                "project_id": project_id,
                "task_id": task_id,
                "revision_id": revision.id,
                "revision_no": revision.revision_no,
                "attempt_id": attempt.id,
                "base_sha": base_sha,
                "head_sha": head_sha,
                "branch_name": branch_name,
                "worktree_ref": worktree_ref,
                "changed_files": changed_files,
                "diff_summary": diff_summary,
                "pr_number": pr_number,
                "pr_url": pr_url,
                "submitted_by": actor.actor_id,
            }
            scope = f"git.delivery:{project_id}:{actor.actor_id}:{task_id}"
            request_payload = {"task_id": task_id, "actor_id": actor.actor_id, "payload": payload}

            def action():
                row = GitDelivery(
                    id=new_id("DLV"),
                    project_id=project_id,
                    task_id=task_id,
                    revision_id=revision.id,
                    revision_no=revision.revision_no,
                    attempt_id=attempt.id,
                    base_sha=base_sha,
                    head_sha=head_sha,
                    branch_name=branch_name,
                    worktree_ref=worktree_ref,
                    changed_files=changed_files,
                    diff_summary=diff_summary,
                    pr_number=pr_number,
                    pr_url=pr_url,
                    submitted_by=actor.actor_id,
                    delivery_sha256=_sha256_json(business),
                    idempotency_key=idempotency_key or "",
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                rules = session.execute(
                    select(ProjectModuleRule).where(
                        ProjectModuleRule.project_id == project_id
                    )
                ).scalars().all()
                freeze_delivery_snapshot(session, row, rules)
                service._task_event(
                    session,
                    task_id=task_id,
                    event_type="git.delivery.recorded",
                    actor_id=actor.actor_id,
                    payload={"delivery_id": row.id, "head_sha": row.head_sha, "branch_name": row.branch_name},
                    idempotency_key=idempotency_key,
                )
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="git.delivery.recorded",
                    object_type="git_delivery",
                    object_id=row.id,
                    project_id=project_id,
                    payload={"head_sha": row.head_sha, "branch_name": row.branch_name},
                )
                return {"delivery": _delivery_view(row), "dispatch": False}

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _SecretDetected as exc:
        _audit_secret(
            service,
            actor,
            project_id or "unknown",
            "git_delivery",
            payload.get("attempt_id", "pending"),
            exc.field,
            exc.pattern,
            exc.count,
        )
        raise DomainError("secret_detected", "delivery contains a secret", 422)
    except IntegrityError as exc:
        return _recover_idempotency(
            service,
            actor,
            project_id or "unknown",
            "git.delivery.create",
            f"git.delivery:{project_id or 'unknown'}:{actor.actor_id}:{task_id}",
            idempotency_key or "",
            {"task_id": task_id, "actor_id": actor.actor_id, "payload": payload},
            exc,
        )


def list_deliveries(service, actor: ActorContext, task_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "git.delivery.read", task.project_id)
        rows = session.execute(
            select(GitDelivery)
            .where(GitDelivery.task_id == task_id)
            .order_by(GitDelivery.created_at.desc(), GitDelivery.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_delivery_view(row) for row in rows], "limit": limit, "offset": offset}


def get_delivery(service, actor: ActorContext, delivery_id: str) -> dict:
    with service.database.session() as session:
        row = session.get(GitDelivery, delivery_id)
        if row is None:
            raise DomainError("not_found", "delivery not found", 404)
        task = session.get(Task, row.task_id)
        if task is None:
            raise DomainError("not_found", "task not found", 404)
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == task.project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError("not_found", "delivery not found", 404)
        service._authorize(session, actor, "git.delivery.read", task.project_id)
        return {"delivery": _delivery_view(row)}


def create_merge(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
    require_remote_evidence: bool = False,
) -> dict:
    project_id = None
    request_payload = {
        "task_id": task_id,
        "actor_id": actor.actor_id,
        "payload": payload,
    }
    if require_remote_evidence:
        request_payload["require_remote_evidence"] = True
    try:
        with service.database.session() as session, session.begin():
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
            level = payload.get("merge_level")
            if level not in {"M1", "M2", "M3"}:
                raise DomainError("validation_error", "merge_level is invalid", 422)
            if level == "M3" and actor.actor_type != SUPREME:
                _audit_and_raise(
                    service,
                    actor,
                    project_id,
                    "task",
                    task_id,
                    "merge.m3_rejected",
                    "m3_requires_governor",
                    "M3 merge requires supreme governor",
                    403,
                    {"merge_level": "M3"},
                )
            service._authorize(session, actor, "merge.record.create", project_id)
            if payload.get("expected_revision_no") != task.current_revision_no or not task.current_revision_id:
                raise DomainError("stale_revision", "revision is not current", 409)
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                raise DomainError("stale_revision", "revision is not current", 409)
            delivery = session.get(GitDelivery, payload.get("delivery_id"))
            if delivery is None or delivery.task_id != task_id:
                raise DomainError("not_found", "delivery not found", 404)
            if delivery.revision_id != revision.id:
                raise DomainError("delivery_mismatch", "delivery revision is not current", 409)
            expected_base = _sha(payload.get("expected_base_sha"), "expected_base_sha")
            head_sha = _sha(payload.get("head_sha"), "head_sha")
            merge_sha = _sha(payload.get("merge_sha"), "merge_sha")
            if expected_base != delivery.base_sha:
                raise DomainError("base_sha_mismatch", "base_sha does not match delivery", 409)
            if head_sha != delivery.head_sha:
                raise DomainError("head_sha_mismatch", "head_sha does not match delivery", 409)
            if merge_sha == expected_base:
                raise DomainError("validation_error", "merge_sha must differ from base_sha", 422)
            target_branch = _branch(payload.get("target_branch"), protected=False)
            review_ref = payload.get("xingbu_review_ref")
            if not isinstance(review_ref, str) or not ACR_RE.match(review_ref):
                raise DomainError("validation_error", "xingbu_review_ref is invalid", 422)
            ci_summary = _summary(payload.get("ci_check_summary"), "ci_check_summary", 2000)
            approval_ref = payload.get("m3_approval_ref")
            if level == "M3":
                if not isinstance(approval_ref, str) or not approval_ref.strip():
                    raise DomainError("validation_error", "M3 approval_ref is required", 422)
                approval_ref = approval_ref.strip()
            elif approval_ref not in (None, ""):
                raise DomainError("validation_error", "M1/M2 must not carry m3_approval_ref", 422)
            else:
                approval_ref = None
            if actor.actor_id == delivery.submitted_by:
                _audit_and_raise(
                    service,
                    actor,
                    project_id,
                    "task",
                    task_id,
                    "merge.self_merge_rejected",
                    "self_merge_forbidden",
                    "merged_by must differ from delivery submitter",
                    403,
                    {"delivery_id": delivery.id},
                )
            _scan_values(
                [
                    ("target_branch", target_branch),
                    ("ci_check_summary", ci_summary),
                    *([("m3_approval_ref", approval_ref)] if approval_ref else []),
                    ("xingbu_review_ref", review_ref),
                ]
            )
            review = session.get(AcceptanceReview, review_ref)
            if review is None or review.task_id != task_id:
                raise DomainError("not_found", "acceptance review not found", 404)
            if review.revision_id != revision.id:
                raise DomainError(
                    "stale_acceptance_revision",
                    "acceptance review revision is not current",
                    409,
                )
            if review.verdict != "passed":
                raise DomainError(
                    "xingbu_not_passed", "xingbu acceptance review is not passed", 409
                )
            if payload.get("xingbu_verdict") != "passed":
                raise DomainError("xingbu_not_passed", "xingbu verdict is not passed", 409)
            if (
                review.base_sha != delivery.base_sha
                or review.head_sha != delivery.head_sha
            ):
                raise DomainError(
                    "acceptance_sha_mismatch",
                    "acceptance review sha does not match delivery",
                    409,
                )
            reasons, _latest_review = evaluate_merge_gate(
                service,
                session,
                task,
                expected_revision_no=revision.revision_no,
                base_sha=expected_base,
                head_sha=head_sha,
            )
            if reasons:
                _gate_rejected(
                    service,
                    actor,
                    project_id,
                    task_id,
                    delivery.id,
                    review_ref,
                    reasons,
                )
            requirements = evaluate_multimodule_requirements(session, delivery)
            effective_level = _tier_max([level, requirements["min_merge_tier"]])
            module_reasons = module_gate_reasons(
                session,
                delivery,
                _latest_review.id if _latest_review is not None else review_ref,
            )
            if module_reasons:
                raise DomainError(
                    module_reasons[0],
                    REASON_MESSAGES[module_reasons[0]],
                    409,
                    {
                        "reasons": [
                            {"code": code, "message": REASON_MESSAGES[code]}
                            for code in module_reasons
                        ]
                    },
                )
            snapshot_non_empty = bool(
                requirements["matched_modules"]
                or requirements["required_ci_checks"]
                or requirements["min_merge_tier"] != "M1"
            )
            if effective_level == "M3" and snapshot_non_empty:
                if actor.actor_type != SUPREME:
                    _audit_and_raise(
                        service,
                        actor,
                        project_id,
                        "task",
                        task_id,
                        "merge.m3_rejected",
                        "m3_requires_governor",
                        "M3 merge requires supreme governor",
                        403,
                        {
                            "requested_merge_level": level,
                            "effective_merge_level": effective_level,
                        },
                    )
                approval = session.execute(
                    select(MergeApproval)
                    .where(
                        MergeApproval.task_id == task_id,
                        MergeApproval.delivery_id == delivery.id,
                        MergeApproval.head_sha == head_sha,
                        MergeApproval.revision_no == revision.revision_no,
                    )
                    .order_by(
                        MergeApproval.created_at.desc(),
                        MergeApproval.id.desc(),
                    )
                    .limit(1)
                ).scalar_one_or_none()
                if approval is None:
                    stale = session.execute(
                        select(MergeApproval.id)
                        .where(
                            MergeApproval.task_id == task_id,
                            MergeApproval.revision_no == revision.revision_no,
                        )
                        .limit(1)
                    ).scalars().first()
                    code = (
                        "m3_approval_stale" if stale else "m3_approval_missing"
                    )
                    raise DomainError(code, REASON_MESSAGES[code], 409)
                approval_ref = approval.approval_ref
            if require_remote_evidence:
                from . import git_trust

                git_trust.enforce_merge_evidence_in_tx(
                    session, delivery, branch=target_branch
                )
            business = _merge_business(
                project_id=project_id,
                task_id=task_id,
                revision_id=revision.id,
                revision_no=revision.revision_no,
                delivery_id=delivery.id,
                merge_level=effective_level,
                target_branch=target_branch,
                expected_base_sha=expected_base,
                head_sha=head_sha,
                merge_sha=merge_sha,
                xingbu_review_ref=review_ref,
                xingbu_verdict=payload.get("xingbu_verdict"),
                ci_check_summary=ci_summary,
                m3_approval_ref=approval_ref,
                merged_by=actor.actor_id,
            )
            scope = f"merge.record:{project_id}:{actor.actor_id}:{task_id}"

            def action():
                row = MergeRecord(
                    id=new_id("MRG"),
                    project_id=project_id,
                    task_id=task_id,
                    revision_id=revision.id,
                    revision_no=revision.revision_no,
                    delivery_id=delivery.id,
                    merge_level=effective_level,
                    target_branch=target_branch,
                    expected_base_sha=expected_base,
                    head_sha=head_sha,
                    merge_sha=merge_sha,
                    xingbu_review_ref=review_ref,
                    xingbu_verdict=payload.get("xingbu_verdict"),
                    ci_check_summary=ci_summary,
                    m3_approval_ref=approval_ref,
                    merged_by=actor.actor_id,
                    merge_sha256=_sha256_json(business),
                    idempotency_key=idempotency_key or "",
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                service._task_event(
                    session,
                    task_id=task_id,
                    event_type="merge.recorded",
                    actor_id=actor.actor_id,
                    payload={
                        "merge_id": row.id,
                        "merge_level": row.merge_level,
                        "merge_sha": row.merge_sha,
                        "requested_merge_level": level,
                        "effective_merge_level": effective_level,
                    },
                    idempotency_key=idempotency_key,
                )
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="merge.recorded",
                    object_type="merge_record",
                    object_id=row.id,
                    project_id=project_id,
                    payload={
                        "merge_level": row.merge_level,
                        "merge_sha": row.merge_sha,
                        "requested_merge_level": level,
                        "effective_merge_level": effective_level,
                    },
                )
                return {
                    "merge": _merge_view(row),
                    "requested_merge_level": level,
                    "effective_merge_level": effective_level,
                    "dispatch": False,
                }

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _SecretDetected as exc:
        _audit_secret(
            service,
            actor,
            project_id or "unknown",
            "merge_record",
            payload.get("delivery_id", "pending"),
            exc.field,
            exc.pattern,
            exc.count,
        )
        raise DomainError("secret_detected", "merge contains a secret", 422)
    except IntegrityError as exc:
        if isinstance(exc.orig, sqlite3.IntegrityError) and str(exc.orig) == MERGE_UNIQUE:
            raise DomainError("duplicate_merge_record", "merge record already exists", 409)
        return _recover_idempotency(
            service,
            actor,
            project_id or "unknown",
            "merge.record.create",
            f"merge.record:{project_id or 'unknown'}:{actor.actor_id}:{task_id}",
            idempotency_key or "",
            request_payload,
            exc,
        )


def require_current_merge_record(
    service, session: Session, task: Task
) -> MergeRecord:
    """Return the current-revision merge record only if it is still a valid merge basis."""
    if not task.current_revision_id:
        raise DomainError(
            "merge_record_required", "current revision has no formal merge record", 409
        )
    record = session.execute(
        select(MergeRecord)
        .where(
            MergeRecord.task_id == task.id,
            MergeRecord.revision_id == task.current_revision_id,
            MergeRecord.revision_no == task.current_revision_no,
        )
        .order_by(MergeRecord.created_at.desc(), MergeRecord.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if record is None:
        raise DomainError(
            "merge_record_required", "current revision has no formal merge record", 409
        )
    expected_hash = _sha256_json(
        _merge_business(
            project_id=record.project_id,
            task_id=record.task_id,
            revision_id=record.revision_id,
            revision_no=record.revision_no,
            delivery_id=record.delivery_id,
            merge_level=record.merge_level,
            target_branch=record.target_branch,
            expected_base_sha=record.expected_base_sha,
            head_sha=record.head_sha,
            merge_sha=record.merge_sha,
            xingbu_review_ref=record.xingbu_review_ref,
            xingbu_verdict=record.xingbu_verdict,
            ci_check_summary=record.ci_check_summary,
            m3_approval_ref=record.m3_approval_ref,
            merged_by=record.merged_by,
        )
    )
    if expected_hash != record.merge_sha256:
        raise DomainError(
            "merge_evidence_tampered", "merge record integrity check failed", 409
        )
    delivery = session.get(GitDelivery, record.delivery_id)
    if (
        delivery is None
        or delivery.task_id != task.id
        or delivery.revision_id != record.revision_id
        or delivery.base_sha != record.expected_base_sha
        or delivery.head_sha != record.head_sha
    ):
        raise DomainError(
            "merge_evidence_invalid", "merge record delivery evidence is invalid", 409
        )
    review = session.get(AcceptanceReview, record.xingbu_review_ref)
    if (
        review is None
        or review.task_id != task.id
        or review.revision_id != record.revision_id
        or review.verdict != "passed"
        or record.xingbu_verdict != "passed"
        or review.base_sha != record.expected_base_sha
        or review.head_sha != record.head_sha
    ):
        raise DomainError(
            "merge_evidence_invalid",
            "merge record acceptance evidence is invalid",
            409,
        )
    reasons, latest = evaluate_merge_gate(
        service,
        session,
        task,
        expected_revision_no=task.current_revision_no,
        base_sha=record.expected_base_sha,
        head_sha=record.head_sha,
        require_test_passed=False,
    )
    reasons.extend(
        module_gate_reasons(session, delivery, latest.id if latest is not None else review.id)
    )
    requirements = evaluate_multimodule_requirements(session, delivery)
    snapshot_non_empty = bool(
        requirements["matched_modules"]
        or requirements["required_ci_checks"]
        or requirements["min_merge_tier"] != "M1"
    )
    if record.merge_level == "M3" and snapshot_non_empty:
        reasons.extend(m3_approval_reasons(session, delivery, record.revision_no))
        approval = session.execute(
            select(MergeApproval).where(
                MergeApproval.task_id == task.id,
                MergeApproval.delivery_id == delivery.id,
                MergeApproval.head_sha == record.head_sha,
                MergeApproval.revision_no == record.revision_no,
            )
        ).scalar_one_or_none()
        if approval is not None and approval.approval_ref != record.m3_approval_ref:
            reasons.append("m3_approval_stale")
    reasons = list(dict.fromkeys(reasons))
    if reasons:
        raise DomainError(
            "merge_evidence_invalid",
            "merge record is no longer a valid merge basis",
            409,
            {
                "reasons": [
                    {
                        "code": code,
                        "message": REASON_MESSAGES.get(code, "merge evidence invalid"),
                    }
                    for code in reasons
                ]
            },
        )
    return record


def list_merges(service, actor: ActorContext, task_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "merge.record.read", task.project_id)
        rows = session.execute(
            select(MergeRecord)
            .where(MergeRecord.task_id == task_id)
            .order_by(MergeRecord.created_at.desc(), MergeRecord.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_merge_view(row) for row in rows], "limit": limit, "offset": offset}


def get_merge(service, actor: ActorContext, merge_id: str) -> dict:
    with service.database.session() as session:
        row = session.get(MergeRecord, merge_id)
        if row is None:
            raise DomainError("not_found", "merge record not found", 404)
        task = session.get(Task, row.task_id)
        if task is None:
            raise DomainError("not_found", "task not found", 404)
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == task.project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError("not_found", "merge record not found", 404)
        service._authorize(session, actor, "merge.record.read", task.project_id)
        return {"merge": _merge_view(row)}


def _validate_refs(session: Session, task: Task, revision: TaskRevision, refs) -> list[dict]:
    if not isinstance(refs, list) or not refs:
        raise DomainError("invalid_related_ref", "related_object_refs is required", 422)
    result = []
    has_task = False
    has_revision = False
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {"object_type", "object_id"}:
            raise DomainError("invalid_related_ref", "related ref shape is invalid", 422)
        object_type = ref.get("object_type")
        object_id = ref.get("object_id")
        if object_type not in {"task", "revision", "delivery", "merge"} or not isinstance(object_id, str):
            raise DomainError("invalid_related_ref", "related ref type is invalid", 422)
        if object_type == "task":
            if object_id != task.id:
                raise DomainError("invalid_related_ref", "task ref does not match", 422)
            has_task = True
        elif object_type == "revision":
            if object_id != revision.id:
                raise DomainError("invalid_related_ref", "revision ref does not match", 422)
            has_revision = True
        elif object_type == "delivery":
            delivery = session.get(GitDelivery, object_id)
            if delivery is None or delivery.task_id != task.id or delivery.revision_id != revision.id:
                raise DomainError("invalid_related_ref", "delivery ref does not match", 422)
        else:
            merge = session.get(MergeRecord, object_id)
            if merge is None or merge.task_id != task.id or merge.revision_id != revision.id:
                raise DomainError("invalid_related_ref", "merge ref does not match", 422)
        _scan_text(f"related_object_refs.{object_type}", object_id)
        result.append({"object_type": object_type, "object_id": object_id})
    if not has_task or not has_revision:
        raise DomainError("invalid_related_ref", "task and revision refs are required", 422)
    return result


def create_report(
    service, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    project_id = None
    try:
        with service.database.session() as session, session.begin():
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
            if actor.actor_type not in {SUPREME, AGENT}:
                _audit_and_raise(
                    service,
                    actor,
                    project_id,
                    "task",
                    task_id,
                    "cabinet.report_rejected",
                    "cabinet_only_reporting",
                    "only cabinet may send formal reports",
                    403,
                    {"actor_type": actor.actor_type},
                )
            service._authorize(session, actor, "cabinet.report.create", project_id)
            if payload.get("expected_revision_no") != task.current_revision_no or not task.current_revision_id:
                raise DomainError("stale_revision", "revision is not current", 409)
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                raise DomainError("stale_revision", "revision is not current", 409)
            report_type = payload.get("report_type")
            if report_type not in {"progress", "blocked", "merged", "delivered"}:
                raise DomainError("validation_error", "report_type is invalid", 422)
            target_channel = payload.get("target_channel")
            if target_channel not in {"group_chat", "direct_user"}:
                raise DomainError("validation_error", "target_channel is invalid", 422)
            summary = _summary(payload.get("summary"), "summary", 4000)
            refs = _validate_refs(session, task, revision, payload.get("related_object_refs"))
            if report_type == "blocked" and task.lifecycle_status != "blocked":
                raise DomainError("status_mismatch", "task is not blocked", 409)
            merge = session.execute(
                select(MergeRecord)
                .where(
                    MergeRecord.task_id == task_id,
                    MergeRecord.revision_id == revision.id,
                )
                .order_by(MergeRecord.created_at.desc(), MergeRecord.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if report_type == "merged" and merge is None:
                raise DomainError("status_mismatch", "current revision has no merge record", 409)
            if report_type == "delivered":
                if merge is None or task.acceptance_status != "accepted":
                    raise DomainError("status_mismatch", "current revision is not delivered", 409)
            _scan_values(
                [
                    ("summary", summary),
                    *[(f"related_object_refs.{item['object_type']}", item["object_id"]) for item in refs],
                ]
            )
            business = {
                "project_id": project_id,
                "task_id": task_id,
                "revision_id": revision.id,
                "revision_no": revision.revision_no,
                "report_type": report_type,
                "target_channel": target_channel,
                "summary": summary,
                "related_object_refs": refs,
                "reported_by": actor.actor_id,
            }
            scope = f"cabinet.report:{project_id}:{actor.actor_id}:{task_id}"
            request_payload = {"task_id": task_id, "actor_id": actor.actor_id, "payload": payload}

            def action():
                row = CabinetReport(
                    id=new_id("CBR"),
                    project_id=project_id,
                    task_id=task_id,
                    revision_id=revision.id,
                    revision_no=revision.revision_no,
                    report_type=report_type,
                    target_channel=target_channel,
                    summary=summary,
                    related_object_refs=refs,
                    reported_by=actor.actor_id,
                    report_sha256=_sha256_json(business),
                    idempotency_key=idempotency_key or "",
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                service._task_event(
                    session,
                    task_id=task_id,
                    event_type="cabinet.report.recorded",
                    actor_id=actor.actor_id,
                    payload={"report_id": row.id, "report_type": row.report_type},
                    idempotency_key=idempotency_key,
                )
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="cabinet.report.recorded",
                    object_type="cabinet_report",
                    object_id=row.id,
                    project_id=project_id,
                    payload={"report_type": row.report_type, "target_channel": row.target_channel},
                )
                return {"report": _report_view(row), "dispatch": False}

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _SecretDetected as exc:
        _audit_secret(
            service,
            actor,
            project_id or "unknown",
            "cabinet_report",
            task_id,
            exc.field,
            exc.pattern,
            exc.count,
        )
        raise DomainError("secret_detected", "report contains a secret", 422)
    except IntegrityError as exc:
        return _recover_idempotency(
            service,
            actor,
            project_id or "unknown",
            "cabinet.report.create",
            f"cabinet.report:{project_id or 'unknown'}:{actor.actor_id}:{task_id}",
            idempotency_key or "",
            {"task_id": task_id, "actor_id": actor.actor_id, "payload": payload},
            exc,
        )


def list_reports(service, actor: ActorContext, task_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "cabinet.report.read", task.project_id)
        rows = session.execute(
            select(CabinetReport)
            .where(CabinetReport.task_id == task_id)
            .order_by(CabinetReport.created_at.desc(), CabinetReport.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_report_view(row) for row in rows], "limit": limit, "offset": offset}


def get_report(service, actor: ActorContext, report_id: str) -> dict:
    with service.database.session() as session:
        row = session.get(CabinetReport, report_id)
        if row is None:
            raise DomainError("not_found", "cabinet report not found", 404)
        task = session.get(Task, row.task_id)
        if task is None:
            raise DomainError("not_found", "task not found", 404)
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == task.project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError("not_found", "cabinet report not found", 404)
        service._authorize(session, actor, "cabinet.report.read", task.project_id)
        return {"report": _report_view(row)}