from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import (
    AcceptanceReview,
    ExecutionAttempt,
    ExecutionLease,
    IdempotencyKey,
    Task,
    TaskRevision,
    Worker,
)
from .service import (
    ActorContext,
    DomainError,
    SUPREME,
    _task,
    delivery_submitter_for_review,
    evaluate_multimodule_requirements,
    latest_delivery_for_revision,
    m3_approval_reasons,
    module_gate_reasons,
    new_id,
    now,
    payload_hash,
    record_functional_layer,
)

MAX_REWORK_ROUNDS = 3
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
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
ACCEPTANCE_UNIQUE = (
    "UNIQUE constraint failed: acceptance_reviews.task_id, "
    "acceptance_reviews.revision_id, acceptance_reviews.attempt_id, "
    "acceptance_reviews.reviewer_actor_id"
)
REASON_MESSAGES = {
    "stale_revision": "expected revision is not the current revision",
    "task_blocked": "task is not in a mergeable lifecycle state",
    "missing_xingbu_acceptance": "current revision has no xingbu acceptance review",
    "latest_review_not_passed": "latest xingbu acceptance review is not passed",
    "sha_mismatch": "base_sha or head_sha does not match latest passed review",
    "self_acceptance_violation": "reviewer identity conflicts with developer-side identity",
    "module_ci_missing": "required module CI check has no passing record for this delivery",
    "module_ci_failed": "required module CI check failed for this delivery",
    "review_layer_missing": "required review layer has not passed for the current review",
    "review_layer_failed": "required review layer failed for the current review",
    "m3_approval_missing": "effective M3 merge requires a supreme governor approval",
    "m3_approval_stale": "M3 approval is bound to a stale delivery or head",
}


class _SelfAcceptance(Exception):
    def __init__(self, matched_field: str):
        super().__init__(matched_field)
        self.matched_field = matched_field


class _SecretDetected(Exception):
    def __init__(self, field: str, pattern: str, count: int):
        super().__init__(field)
        self.field = field
        self.pattern = pattern
        self.count = count


class _BudgetExhausted(Exception):
    pass


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _require_phrase(field: str, value: str) -> None:
    normalized = _normalize(value)
    if len(normalized) < 8 or normalized.lower() in FILLER_WORDS:
        raise DomainError("evidence_insufficient", f"{field} is too vague", 422)


def _validate_working_dir(value: str) -> None:
    if (
        not value
        or value.startswith(("/", "\\"))
        or re.match(r"^[A-Za-z]:", value)
        or "\\" in value
        or ".." in value.split("/")
    ):
        raise DomainError("invalid_working_dir", "working_dir must stay inside the workspace", 422)


def _parse_time(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DomainError("invalid_time_range", f"{field} is not an ISO 8601 time", 422) from exc
    if parsed.tzinfo is None:
        raise DomainError("invalid_time_range", f"{field} must include a timezone", 422)
    return parsed


def _validate_commands(payload: dict) -> list[dict]:
    commands = payload.get("commands")
    if not isinstance(commands, list) or not 1 <= len(commands) <= 50:
        raise DomainError("evidence_insufficient", "commands must contain 1-50 entries", 422)
    normalized_commands = []
    for index, item in enumerate(commands):
        if not isinstance(item, dict):
            raise DomainError("evidence_insufficient", "command entry must be an object", 422)
        command = item.get("command")
        working_dir = item.get("working_dir")
        exit_code = item.get("exit_code")
        output_summary = item.get("output_summary")
        env_summary = item.get("env_summary")
        started_at = item.get("started_at")
        finished_at = item.get("finished_at")
        if not all(
            isinstance(value, str)
            for value in (command, working_dir, output_summary, env_summary, started_at, finished_at)
        ):
            raise DomainError("evidence_insufficient", "command fields are required", 422)
        if isinstance(exit_code, bool) or not isinstance(exit_code, int) or not 0 <= exit_code <= 255:
            raise DomainError("evidence_insufficient", "exit_code must be 0-255", 422)
        if not 1 <= len(command) <= 2000:
            raise DomainError("evidence_insufficient", "command length is invalid", 422)
        if not 1 <= len(output_summary) <= 4000:
            raise DomainError("evidence_insufficient", "output_summary length is invalid", 422)
        if not 1 <= len(env_summary) <= 1000:
            raise DomainError("evidence_insufficient", "env_summary length is invalid", 422)
        _require_phrase(f"commands[{index}].command", command)
        _require_phrase(f"commands[{index}].output_summary", output_summary)
        _validate_working_dir(working_dir)
        started = _parse_time(started_at, f"commands[{index}].started_at")
        finished = _parse_time(finished_at, f"commands[{index}].finished_at")
        if finished < started:
            raise DomainError("invalid_time_range", "finished_at is earlier than started_at", 422)
        normalized_commands.append(
            {
                "command": command,
                "working_dir": working_dir,
                "exit_code": exit_code,
                "output_summary": output_summary,
                "env_summary": env_summary,
                "started_at": started_at,
                "finished_at": finished_at,
            }
        )

    verdict = payload.get("verdict")
    failure_reason = payload.get("failure_reason", "")
    if verdict == "passed":
        if any(item["exit_code"] != 0 for item in normalized_commands) or failure_reason != "":
            raise DomainError("evidence_insufficient", "passed requires all exit_code=0", 422)
    elif verdict == "failed":
        if all(item["exit_code"] == 0 for item in normalized_commands):
            raise DomainError("evidence_insufficient", "failed requires a non-zero exit_code", 422)
        if not isinstance(failure_reason, str) or not 1 <= len(failure_reason) <= 4000:
            raise DomainError("evidence_insufficient", "failed requires failure_reason", 422)
    else:
        raise DomainError("evidence_insufficient", "verdict must be passed or failed", 422)
    return normalized_commands


def _scan_secrets(commands: list[dict], failure_reason: str) -> None:
    values = []
    for index, item in enumerate(commands):
        values.extend(
            [
                (f"commands[{index}].command", item["command"]),
                (f"commands[{index}].output_summary", item["output_summary"]),
                (f"commands[{index}].env_summary", item["env_summary"]),
            ]
        )
    values.append(("failure_reason", failure_reason))
    for field, text in values:
        if not isinstance(text, str):
            continue
        for name, pattern in SECRET_PATTERNS:
            count = len(pattern.findall(text))
            if count:
                raise _SecretDetected(field, name, count)


def _evidence_hash(
    *,
    project_id: str,
    task_id: str,
    revision_id: str,
    attempt_id: str,
    base_sha: str,
    head_sha: str,
    branch_name: str,
    reviewer_actor_id: str,
    verdict: str,
    commands: list[dict],
    failure_reason: str,
) -> str:
    payload = {
        "project_id": project_id,
        "task_id": task_id,
        "revision_id": revision_id,
        "attempt_id": attempt_id,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "branch_name": branch_name,
        "reviewer_actor_id": reviewer_actor_id,
        "verdict": verdict,
        "commands": commands,
        "failure_reason": failure_reason,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _review(row: AcceptanceReview) -> dict:
    return {
        "review_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "attempt_id": row.attempt_id,
        "base_sha": row.base_sha,
        "head_sha": row.head_sha,
        "branch_name": row.branch_name,
        "reviewer_actor_id": row.reviewer_actor_id,
        "developer_actor_id": row.developer_actor_id,
        "verdict": row.verdict,
        "commands": row.commands,
        "failure_reason": row.failure_reason,
        "rework_round": row.rework_round,
        "max_rework_rounds": row.max_rework_rounds,
        "evidence_sha256": row.evidence_sha256,
        "idempotency_key": row.idempotency_key,
        "created_at": row.created_at,
    }


def _count_failures(session: Session, task_id: str) -> int:
    return session.execute(
        select(func.count())
        .select_from(AcceptanceReview)
        .where(AcceptanceReview.task_id == task_id, AcceptanceReview.verdict == "failed")
    ).scalar_one()


def _latest_review(session: Session, task_id: str, revision_id: str) -> AcceptanceReview | None:
    return session.execute(
        select(AcceptanceReview)
        .where(
            AcceptanceReview.task_id == task_id,
            AcceptanceReview.revision_id == revision_id,
        )
        .order_by(AcceptanceReview.created_at.desc(), AcceptanceReview.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_failed(session: Session, task_id: str, revision_id: str) -> AcceptanceReview | None:
    return session.execute(
        select(AcceptanceReview)
        .where(
            AcceptanceReview.task_id == task_id,
            AcceptanceReview.revision_id == revision_id,
            AcceptanceReview.verdict == "failed",
        )
        .order_by(AcceptanceReview.created_at.desc(), AcceptanceReview.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _assert_isolation(
    service,
    session: Session,
    actor: ActorContext,
    task: Task,
    revision: TaskRevision,
    attempt: ExecutionAttempt,
    *,
    delivery_submitter: str | None = None,
) -> None:
    if not attempt.agent_id or not revision.created_by:
        raise DomainError("invalid_state", "attempt or revision has no developer identity", 409)
    lease = None
    if attempt.lease_id:
        lease = session.get(ExecutionLease, attempt.lease_id)
        if lease is None:
            raise DomainError("invalid_state", "attempt lease is missing", 409)
    worker = session.get(Worker, attempt.worker_id)
    if worker is None:
        raise DomainError("invalid_state", "attempt worker is missing", 409)
    candidates = [
        ("attempt.agent_id", attempt.agent_id),
        ("revision.created_by", revision.created_by),
        ("lease.created_by", lease.created_by if lease is not None else None),
        ("task.owner_actor_id", task.owner_actor_id),
        ("task.created_by", task.created_by),
        ("worker.owner_actor_id", worker.owner_actor_id),
        ("delivery.submitted_by", delivery_submitter),
    ]
    for field, value in candidates:
        if value and value == actor.actor_id:
            raise _SelfAcceptance(field)


def _audit_self_rejection(
    service, actor: ActorContext, task_id: str, project_id: str, attempt_id: str, field: str
) -> None:
    with service.database.session() as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="acceptance.self_review_rejected",
            object_type="task",
            object_id=task_id,
            project_id=project_id,
            payload={"task_id": task_id, "attempt_id": attempt_id, "matched_field": field},
        )


def _audit_secret_rejection(
    service,
    actor: ActorContext,
    task_id: str,
    project_id: str,
    field: str,
    pattern: str,
    count: int,
) -> None:
    with service.database.session() as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="acceptance.secret_rejected",
            object_type="task",
            object_id=task_id,
            project_id=project_id,
            payload={"field": field, "pattern": pattern, "count": count},
        )


def _validate_sha(value: str, field: str) -> str:
    if not isinstance(value, str) or not SHA_RE.match(value):
        raise DomainError("invalid_sha", f"{field} must be 40 lowercase hex characters", 422)
    return value


def _validate_branch(value: str) -> str:
    if not isinstance(value, str) or not BRANCH_RE.match(value) or value.startswith("/") or value.endswith("/"):
        raise DomainError("validation_error", "branch_name is invalid", 422)
    return value


def _check_fake_reverification(
    session: Session,
    task_id: str,
    revision_id: str,
    verdict: str,
    attempt: ExecutionAttempt,
    head_sha: str,
) -> None:
    if verdict != "passed":
        return
    failed = _latest_failed(session, task_id, revision_id)
    if failed is None:
        return
    failed_attempt_ids = session.execute(
        select(AcceptanceReview.attempt_id).where(
            AcceptanceReview.task_id == task_id,
            AcceptanceReview.revision_id == revision_id,
            AcceptanceReview.verdict == "failed",
        )
    ).scalars().all()
    if attempt.id in failed_attempt_ids:
        raise DomainError("stale_evidence", "passed requires a new attempt_id", 409)
    if attempt.created_at <= failed.created_at:
        raise DomainError("stale_evidence", "passed must use an attempt created after the failure", 409)
    if head_sha == failed.head_sha:
        raise DomainError("stale_evidence", "passed requires a different head_sha", 409)


def _check_idempotency(
    service, session: Session, scope: str, key: str | None, request_payload: dict
) -> dict | None:
    if not key or not key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
    row = session.execute(
        select(IdempotencyKey).where(IdempotencyKey.scope == scope, IdempotencyKey.key == key)
    ).scalar_one_or_none()
    if row is None:
        return None
    if row.request_hash != payload_hash(request_payload):
        raise DomainError("idempotency_conflict", "same key with a different payload", 409)
    return json.loads(row.response_json)


def _block_for_budget(service, actor: ActorContext, task_id: str) -> None:
    with service.database.session() as session, session.begin():
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "acceptance.create", task.project_id)
        if task.lifecycle_status != "testing":
            raise DomainError("invalid_state", "task is not testing", 409)
        result = session.execute(
            update(Task)
            .where(
                Task.id == task_id,
                Task.version == task.version,
                Task.lifecycle_status == "testing",
            )
            .values(lifecycle_status="blocked", updated_at=now(), version=Task.version + 1)
        )
        if result.rowcount != 1:
            raise DomainError("version_conflict", "task state changed before this request", 409)
        session.refresh(task)
        service._task_event(
            session,
            task_id=task_id,
            event_type="rework.budget_exhausted",
            actor_id=actor.actor_id,
            payload={"from": "testing", "to": "blocked", "reason": "prior_failures>=max"},
        )
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="rework.budget_exhausted",
            object_type="task",
            object_id=task_id,
            project_id=task.project_id,
            payload={"from": "testing", "to": "blocked", "reason": "prior_failures>=max"},
        )


def _recover_integrity(
    service,
    actor: ActorContext,
    task_id: str,
    scope: str,
    key: str,
    request_payload: dict,
    exc: IntegrityError,
) -> dict:
    if not isinstance(exc.orig, sqlite3.IntegrityError):
        raise exc
    message = str(exc.orig)
    if message not in {IDEMPOTENCY_UNIQUE, ACCEPTANCE_UNIQUE}:
        raise exc
    with service.database.session() as session, session.begin():
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "acceptance.create", task.project_id)
        row = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if message == IDEMPOTENCY_UNIQUE and row is None:
            raise exc
        if message == ACCEPTANCE_UNIQUE and row is None:
            raise DomainError(
                "duplicate_acceptance_review",
                "this acceptance attempt already has a review",
                409,
            )
        if row is None:
            raise exc
        if row.request_hash != payload_hash(request_payload):
            raise DomainError("idempotency_conflict", "same key with a different payload", 409)
        return json.loads(row.response_json)


def submit_acceptance(
    service, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    request_payload = {"task_id": task_id, "actor_id": actor.actor_id, "payload": payload}
    project_id = ""
    scope = ""
    try:
        with service.database.session() as session, session.begin():
            task = service._require(session, Task, task_id, "task")
            service._authorize(session, actor, "acceptance.create", task.project_id)
            project_id = task.project_id
            scope = f"acceptance.review:{project_id}:{actor.actor_id}:{task_id}"
            existing = _check_idempotency(service, session, scope, idempotency_key, request_payload)
            if existing is not None:
                return existing

            def action():
                return _write_review_in_session(service, session, actor, task_id, payload, idempotency_key)

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _BudgetExhausted:
        _block_for_budget(service, actor, task_id)
        raise DomainError(
            "rework_budget_exhausted",
            "rework budget is exhausted",
            409,
        )
    except _SelfAcceptance as exc:
        with service.database.session() as session:
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
        _audit_self_rejection(
            service, actor, task_id, project_id, payload.get("attempt_id", ""), exc.matched_field
        )
        raise DomainError("self_acceptance_forbidden", "reviewer must be independent", 403)
    except _SecretDetected as exc:
        with service.database.session() as session:
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
        _audit_secret_rejection(
            service, actor, task_id, project_id, exc.field, exc.pattern, exc.count
        )
        raise DomainError("secret_detected", "evidence contains a secret", 422)
    except IntegrityError as exc:
        if not idempotency_key:
            raise
        return _recover_integrity(
            service, actor, task_id, scope, idempotency_key, request_payload, exc
        )


def _write_review_in_session(
    service,
    session: Session,
    actor: ActorContext,
    task_id: str,
    payload: dict,
    idempotency_key: str,
) -> dict:
    task = service._require(session, Task, task_id, "task")
    revision_id = payload.get("revision_id")
    revision = service._require(session, TaskRevision, revision_id, "revision")
    requested_revision_no = payload.get("revision_no")
    if (
        revision.task_id != task_id
        or revision.id != task.current_revision_id
        or revision.revision_no != task.current_revision_no
        or requested_revision_no != revision.revision_no
    ):
        raise DomainError("stale_revision", "revision is not current", 409)
    attempt = service._require(session, ExecutionAttempt, payload.get("attempt_id"), "attempt")
    if attempt.task_id != task_id or attempt.revision_id != revision.id:
        raise DomainError("attempt_mismatch", "attempt does not belong to revision", 409)
    if attempt.status != "succeeded":
        raise DomainError("attempt_not_ready", "attempt has not succeeded", 409)
    if task.lifecycle_status != "testing":
        raise DomainError("invalid_state", "task is not testing", 409)
    if task.execution_status != "succeeded" or task.test_status != "running":
        raise DomainError("invalid_state", "task is not ready for acceptance", 409)
    if task.merge_status == "merged":
        raise DomainError("already_merged", "task is already merged", 409)

    prior_failures = _count_failures(session, task_id)

    submitted_by = delivery_submitter_for_review(
        session, task_id, revision.id, payload.get("head_sha")
    )
    _assert_isolation(
        service,
        session,
        actor,
        task,
        revision,
        attempt,
        delivery_submitter=submitted_by,
    )

    if prior_failures >= MAX_REWORK_ROUNDS:
        raise _BudgetExhausted()

    commands = _validate_commands(payload)
    failure_reason = payload.get("failure_reason", "")
    _scan_secrets(commands, failure_reason)
    base_sha = _validate_sha(payload.get("base_sha"), "base_sha")
    head_sha = _validate_sha(payload.get("head_sha"), "head_sha")
    branch_name = _validate_branch(payload.get("branch_name"))
    verdict = payload.get("verdict")
    _check_fake_reverification(session, task_id, revision.id, verdict, attempt, head_sha)

    rework_round = prior_failures if verdict == "passed" else prior_failures + 1
    exhausted = verdict == "failed" and rework_round >= MAX_REWORK_ROUNDS
    final_lifecycle = (
        "test_passed" if verdict == "passed" else ("blocked" if exhausted else "test_failed")
    )
    final_test = "passed" if verdict == "passed" else "failed"
    review = AcceptanceReview(
        id=new_id("ACR"),
        project_id=task.project_id,
        task_id=task_id,
        revision_id=revision.id,
        revision_no=revision.revision_no,
        attempt_id=attempt.id,
        base_sha=base_sha,
        head_sha=head_sha,
        branch_name=branch_name,
        reviewer_actor_id=actor.actor_id,
        developer_actor_id=revision.created_by,
        verdict=verdict,
        commands=commands,
        failure_reason=failure_reason,
        rework_round=rework_round,
        max_rework_rounds=MAX_REWORK_ROUNDS,
        evidence_sha256=_evidence_hash(
            project_id=task.project_id,
            task_id=task_id,
            revision_id=revision.id,
            attempt_id=attempt.id,
            base_sha=base_sha,
            head_sha=head_sha,
            branch_name=branch_name,
            reviewer_actor_id=actor.actor_id,
            verdict=verdict,
            commands=commands,
            failure_reason=failure_reason,
        ),
        idempotency_key=idempotency_key,
        created_at=now(),
    )
    session.add(review)
    session.flush()
    record_functional_layer(session, review)

    result = session.execute(
        update(Task)
        .where(
            Task.id == task_id,
            Task.version == task.version,
            Task.lifecycle_status == "testing",
        )
        .values(
            lifecycle_status=final_lifecycle,
            test_status=final_test,
            version=Task.version + 1,
            updated_at=now(),
        )
    )
    if result.rowcount != 1:
        raise DomainError("version_conflict", "task state changed before this request", 409)
    session.refresh(task)

    summary = {
        "review_id": review.id,
        "verdict": verdict,
        "attempt_id": attempt.id,
        "head_sha": head_sha,
        "rework_round": rework_round,
        "exhausted": exhausted,
    }
    service._task_event(
        session,
        task_id=task_id,
        event_type="acceptance.reviewed",
        actor_id=actor.actor_id,
        payload=summary,
        idempotency_key=idempotency_key,
    )
    service._task_event(
        session,
        task_id=task_id,
        event_type="task.transition",
        actor_id=actor.actor_id,
        payload={
            "transition": "test_passed" if verdict == "passed" else "test_failed",
            "from": "testing",
            "to": final_lifecycle,
            "via": "acceptance_review",
        },
        idempotency_key=idempotency_key,
    )
    if exhausted:
        service._task_event(
            session,
            task_id=task_id,
            event_type="rework.budget_exhausted",
            actor_id=actor.actor_id,
            payload={"rework_round": rework_round, "max": MAX_REWORK_ROUNDS},
            idempotency_key=idempotency_key,
        )
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action="acceptance.reviewed",
        object_type="acceptance_review",
        object_id=review.id,
        project_id=task.project_id,
        payload=summary,
    )
    service._audit(
        session,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        action="task.transition",
        object_type="task",
        object_id=task_id,
        project_id=task.project_id,
        payload={
            "transition": "test_passed" if verdict == "passed" else "test_failed",
            "from": "testing",
            "to": final_lifecycle,
            "via": "acceptance_review",
        },
    )
    if exhausted:
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="rework.budget_exhausted",
            object_type="task",
            object_id=task_id,
            project_id=task.project_id,
            payload={"rework_round": rework_round, "max": MAX_REWORK_ROUNDS},
        )
    session.flush()
    return {
        "review": _review(review),
        "task": _task(task),
        "rework": {
            "round": rework_round,
            "max": MAX_REWORK_ROUNDS,
            "remaining": max(0, MAX_REWORK_ROUNDS - rework_round),
            "exhausted": exhausted,
        },
        "dispatch": False,
    }


def list_reviews(service, actor: ActorContext, task_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "acceptance.read", task.project_id)
        rows = session.execute(
            select(AcceptanceReview)
            .where(AcceptanceReview.task_id == task_id)
            .order_by(AcceptanceReview.created_at.desc(), AcceptanceReview.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_review(row) for row in rows], "limit": limit, "offset": offset}


def get_review(service, actor: ActorContext, review_id: str) -> dict:
    with service.database.session() as session:
        review = session.get(AcceptanceReview, review_id)
        if review is None:
            raise DomainError("not_found", "acceptance review not found", 404)
        task = session.get(Task, review.task_id)
        if task is None:
            raise DomainError("not_found", "task not found", 404)
        if actor.actor_type != SUPREME:
            from .models import ProjectMembership

            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == task.project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError("not_found", "acceptance review not found", 404)
        service._authorize(session, actor, "acceptance.read", task.project_id)
        return {"review": _review(review)}


def _gate_self_violation(
    service, session: Session, task: Task, review: AcceptanceReview
) -> bool:
    attempt = session.get(ExecutionAttempt, review.attempt_id)
    if attempt is None:
        return True
    revision = session.get(TaskRevision, review.revision_id)
    if revision is None or not revision.created_by or not attempt.agent_id:
        return True
    lease = None
    if attempt.lease_id:
        lease = session.get(ExecutionLease, attempt.lease_id)
        if lease is None:
            return True
    worker = session.get(Worker, attempt.worker_id)
    if worker is None:
        return True
    candidates = [
        attempt.agent_id,
        revision.created_by,
        lease.created_by if lease is not None else None,
        task.owner_actor_id,
        task.created_by,
        worker.owner_actor_id,
    ]
    return any(value and value == review.reviewer_actor_id for value in candidates)


def evaluate_merge_gate(
    service,
    session: Session,
    task: Task,
    *,
    expected_revision_no: int,
    base_sha: str,
    head_sha: str,
    require_test_passed: bool = True,
) -> tuple[list[str], AcceptanceReview | None]:
    reasons: list[str] = []
    revision = None
    if not task.current_revision_id:
        reasons.append("stale_revision")
    else:
        revision = session.get(TaskRevision, task.current_revision_id)
        if revision is None:
            reasons.append("stale_revision")
    if expected_revision_no != task.current_revision_no:
        if "stale_revision" not in reasons:
            reasons.append("stale_revision")
    if require_test_passed and task.lifecycle_status != "test_passed":
        reasons.append("task_blocked")
    latest = None
    if revision is not None:
        latest = _latest_review(session, task.id, revision.id)
    if latest is None:
        reasons.append("missing_xingbu_acceptance")
    else:
        if latest.verdict != "passed":
            reasons.append("latest_review_not_passed")
        else:
            if latest.base_sha != base_sha or latest.head_sha != head_sha:
                reasons.append("sha_mismatch")
            if _gate_self_violation(service, session, task, latest):
                reasons.append("self_acceptance_violation")
    return reasons, latest


def check_merge_gate(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    expected_revision_no: int,
    base_sha: str,
    head_sha: str,
) -> dict:
    if not isinstance(expected_revision_no, int) or expected_revision_no < 1:
        raise DomainError("validation_error", "expected_revision_no is invalid", 422)
    _validate_sha(base_sha, "base_sha")
    _validate_sha(head_sha, "head_sha")
    with service.database.session() as session, session.begin():
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "merge.gate.check", task.project_id)
        reasons, latest = evaluate_merge_gate(
            service,
            session,
            task,
            expected_revision_no=expected_revision_no,
            base_sha=base_sha,
            head_sha=head_sha,
        )
        if task.current_revision_id:
            delivery = latest_delivery_for_revision(
                session, task.id, task.current_revision_id, head_sha=head_sha
            )
            if delivery is not None and latest is not None:
                requirements = evaluate_multimodule_requirements(session, delivery)
                reasons.extend(module_gate_reasons(session, delivery, latest.id))
                if (
                    requirements["min_merge_tier"] == "M3"
                    and requirements["matched_modules"]
                ):
                    reasons.extend(
                        m3_approval_reasons(
                            session, delivery, task.current_revision_no
                        )
                    )
        reasons = list(dict.fromkeys(reasons))
        allowed = not reasons
        checked_at = now()
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="merge_gate.checked",
            object_type="task",
            object_id=task_id,
            project_id=task.project_id,
            payload={
                "allowed": allowed,
                "reason_codes": reasons,
                "task_id": task_id,
                "revision_no": expected_revision_no,
                "review_id": latest.id if latest is not None else None,
            },
        )
        return {
            "allowed": allowed,
            "decision": "allowed" if allowed else "denied",
            "code": "merge_gate_allowed" if allowed else "merge_gate_denied",
            "task_id": task_id,
            "revision_no": expected_revision_no,
            "review_id": latest.id if latest is not None else None,
            "reasons": [
                {"code": code, "message": REASON_MESSAGES[code]} for code in reasons
            ],
            "checked_at": checked_at,
        }