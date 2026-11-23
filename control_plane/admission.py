from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import (
    AdmissionDecision,
    ExecutionChannel,
    ExecutionLease,
    IdempotencyKey,
    Project,
    ProjectMembership,
    SubPrdAdmission,
    Task,
    TaskRevision,
    Worker,
    WorkerInstance,
)
from .service import (
    ACTION_ROLES,
    ActorContext,
    DomainError,
    PROJECT_ROLE_CAP,
    SUPREME,
    _task,
    new_id,
    now,
    payload_hash,
)

TIER_RANK = {"D1": 1, "D2": 2, "D3": 3, "D4": 4}
SELECTION_RULE = (
    "tier_rank:asc,quota_status:available_before_low,"
    "remaining_units:desc,updated_at:asc,channel_id:asc"
)
REASON_ORDER = [
    "no_active_channel",
    "tier_mismatch",
    "channel_unapproved",
    "license_unknown",
    "quota_unknown",
    "quota_exhausted",
]
CORE_RE = re.compile(r"^CORE-(00[1-9]|01[0-5])$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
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
CHANNEL_NAME_UNIQUE = (
    "UNIQUE constraint failed: execution_channels.project_id, execution_channels.name"
)
REASON_MESSAGES = {
    "stale_revision": "expected revision is not the current revision",
    "task_blocked_or_terminal": "task is not in ready state",
    "missing_admission": "current revision has no admission decision",
    "admission_not_admitted": "latest admission decision is not admitted",
    "admitted_channel_unavailable": "admitted channel is no longer available",
    "missing_sub_prd": "current revision has no sub-PRD admission",
    "worker_unavailable": "no visible fresh online worker instance",
    "worker_paused": "all visible worker instances are paused",
    "worker_resource_limit_exceeded": "worker limits or slots do not allow execution",
    "active_lease_conflict": "task already has an active lease",
}


class _SecretDetected(Exception):
    def __init__(self, field: str, pattern: str, count: int):
        super().__init__(field)
        self.field = field
        self.pattern = pattern
        self.count = count


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _require_goal(value: str) -> str:
    if not isinstance(value, str):
        raise DomainError("evidence_insufficient", "goal is required", 422)
    normalized = _normalize(value)
    if len(normalized) < 8 or normalized.lower() in FILLER_WORDS:
        raise DomainError("evidence_insufficient", "goal is too vague", 422)
    return normalized


def _require_string_list(value, field: str, limit: int = 50) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= limit:
        raise DomainError("evidence_insufficient", f"{field} must be non-empty", 422)
    result = []
    for item in value:
        if not isinstance(item, str):
            raise DomainError("evidence_insufficient", f"{field} entries must be strings", 422)
        normalized = _normalize(item)
        if not 1 <= len(normalized) <= 500:
            raise DomainError("evidence_insufficient", f"{field} entry length is invalid", 422)
        result.append(normalized)
    return result


def _validate_core_ids(value) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= 15:
        raise DomainError("invalid_core_id", "core_ids must contain 1-15 entries", 422)
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, str) or not CORE_RE.match(item):
            raise DomainError("invalid_core_id", "CORE id is invalid", 422)
        if item in seen:
            raise DomainError("duplicate_core_id", "CORE id is duplicated", 422)
        seen.add(item)
        result.append(item)
    return result


def _validate_doc_path(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 500:
        raise DomainError("invalid_doc_path", "doc_path is required", 422)
    normalized = value.strip()
    if (
        normalized.startswith(("/", "\\"))
        or normalized.endswith(("/", "\\"))
        or "\\" in normalized
        or re.match(r"^[A-Za-z]:", normalized)
        or ".." in normalized.split("/")
        or any(part in {"", "."} for part in normalized.split("/"))
    ):
        raise DomainError("invalid_doc_path", "doc_path must be a safe relative path", 422)
    return normalized


def _validate_sha256(value: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.match(value):
        raise DomainError("invalid_doc_sha256", "doc_sha256 must be 64 lowercase hex", 422)
    return value


def _scan_text(field: str, value: str) -> None:
    if not isinstance(value, str):
        return
    for name, pattern in SECRET_PATTERNS:
        count = len(pattern.findall(value))
        if count:
            raise _SecretDetected(field, name, count)


def _scan_sub_prd(payload: dict) -> None:
    _scan_text("goal", payload.get("goal", ""))
    _scan_text("doc_path", payload.get("doc_path", ""))
    for field in ("core_ids", "non_goals", "inherited_constraints", "acceptance_criteria"):
        for index, item in enumerate(payload.get(field) or []):
            _scan_text(f"{field}[{index}]", item)


def _audit_secret_rejection(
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
            action="admission.secret_rejected",
            object_type=object_type,
            object_id=object_id,
            project_id=project_id,
            payload={"field": field, "pattern": pattern, "count": count},
        )


def _channel(row: ExecutionChannel) -> dict:
    return {
        "channel_id": row.channel_id,
        "project_id": row.project_id,
        "name": row.name,
        "channel_type": row.channel_type,
        "provider": row.provider,
        "model_tier": row.model_tier,
        "license_mode": row.license_mode,
        "quota_status": row.quota_status,
        "remaining_units": row.remaining_units,
        "owner_approved": bool(row.owner_approved),
        "status": row.status,
        "updated_by": row.updated_by,
        "version": row.version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _decision(row: AdmissionDecision) -> dict:
    return {
        "decision_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "task_difficulty": row.task_difficulty,
        "decision": row.decision,
        "selected_channel_id": row.selected_channel_id,
        "candidate_channel_ids": row.candidate_channel_ids,
        "considered_channel_ids": row.considered_channel_ids,
        "reason_code": row.reason_code,
        "reason_codes": row.reason_codes,
        "selection_rule": row.selection_rule,
        "decision_sha256": row.decision_sha256,
        "idempotency_key": row.idempotency_key,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _sub_prd(row: SubPrdAdmission) -> dict:
    return {
        "admission_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "core_ids": row.core_ids,
        "goal": row.goal,
        "non_goals": row.non_goals,
        "inherited_constraints": row.inherited_constraints,
        "acceptance_criteria": row.acceptance_criteria,
        "doc_path": row.doc_path,
        "doc_sha256": row.doc_sha256,
        "admission_sha256": row.admission_sha256,
        "idempotency_key": row.idempotency_key,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _sha256(payload: dict) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_quota(quota_status: str, remaining_units: int | None) -> int | None:
    if quota_status == "unknown":
        if remaining_units is not None:
            raise DomainError("validation_error", "unknown quota requires null units", 422)
        return None
    if quota_status in {"available", "low"}:
        if not isinstance(remaining_units, int) or isinstance(remaining_units, bool) or remaining_units <= 0:
            raise DomainError("validation_error", "quota requires positive remaining_units", 422)
        return remaining_units
    if quota_status == "exhausted":
        if remaining_units is None or remaining_units != 0:
            raise DomainError("validation_error", "exhausted quota requires explicit zero units", 422)
        return 0
    raise DomainError("validation_error", "quota_status is invalid", 422)


def _validate_channel_fields(payload: dict, *, create: bool) -> dict:
    allowed = {"name", "license_mode", "quota_status", "remaining_units", "owner_approved", "status"}
    if create:
        allowed |= {"channel_type", "provider", "model_tier"}
    if create:
        if not {"name", "channel_type", "provider", "model_tier", "license_mode", "quota_status"} <= set(payload):
            raise DomainError("validation_error", "channel fields are incomplete", 422)
    unknown = set(payload) - allowed - {"expected_version"}
    if unknown:
        raise DomainError("validation_error", "channel field is not mutable", 422)
    name = payload.get("name")
    provider = payload.get("provider")
    if name is not None:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise DomainError("validation_error", "name is invalid", 422)
        payload["name"] = name.strip()
        _scan_text("name", payload["name"])
    if provider is not None:
        if not isinstance(provider, str) or not 1 <= len(provider.strip()) <= 100:
            raise DomainError("validation_error", "provider is invalid", 422)
        payload["provider"] = provider.strip()
        _scan_text("provider", payload["provider"])
    if "channel_type" in payload and payload["channel_type"] not in {"cli", "api"}:
        raise DomainError("validation_error", "channel_type is invalid", 422)
    if "model_tier" in payload and payload["model_tier"] not in TIER_RANK:
        raise DomainError("validation_error", "model_tier is invalid", 422)
    if "license_mode" in payload and payload["license_mode"] not in {
        "free_local",
        "owner_subscription",
        "api_metered",
        "unknown",
    }:
        raise DomainError("validation_error", "license_mode is invalid", 422)
    if "status" in payload and payload["status"] not in {"active", "disabled"}:
        raise DomainError("validation_error", "status is invalid", 422)
    if "owner_approved" in payload and not isinstance(payload["owner_approved"], bool):
        raise DomainError("validation_error", "owner_approved must be boolean", 422)
    if "quota_status" in payload:
        payload["remaining_units"] = _validate_quota(
            payload["quota_status"], payload.get("remaining_units")
        )
    return payload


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


def _channel_candidates(task: Task, channels: list[ExecutionChannel]) -> tuple[list[ExecutionChannel], list[str]]:
    task_rank = TIER_RANK.get(task.difficulty, 0)
    active = [channel for channel in channels if channel.status == "active"]
    tier = [channel for channel in active if TIER_RANK[channel.model_tier] <= task_rank]
    approved = [channel for channel in tier if channel.owner_approved == 1]
    known = [channel for channel in approved if channel.license_mode != "unknown"]
    candidates = [
        channel
        for channel in known
        if channel.quota_status in {"available", "low"} and (channel.remaining_units or 0) > 0
    ]
    candidates.sort(
        key=lambda channel: (
            TIER_RANK[channel.model_tier],
            0 if channel.quota_status == "available" else 1,
            -(channel.remaining_units or 0),
            channel.updated_at,
            channel.channel_id,
        )
    )
    reasons = []
    if not active:
        reasons.append("no_active_channel")
    if active and not tier:
        reasons.append("tier_mismatch")
    if any(channel.owner_approved == 0 for channel in tier):
        reasons.append("channel_unapproved")
    if any(channel.license_mode == "unknown" for channel in approved):
        reasons.append("license_unknown")
    if any(channel.quota_status == "unknown" for channel in known):
        reasons.append("quota_unknown")
    if any(channel.quota_status == "exhausted" for channel in known):
        reasons.append("quota_exhausted")
    ordered = [code for code in REASON_ORDER if code in reasons]
    return candidates, ordered


def create_channel(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    payload = dict(payload)
    try:
        with service.database.session() as session, session.begin():
            service._require(session, Project, project_id, "project")
            service._authorize(session, actor, "channel.create", project_id)
            payload = _validate_channel_fields(payload, create=True)
            scope = f"channel.create:{project_id}:{actor.actor_id}"
            request_payload = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

            def action():
                row = ExecutionChannel(
                    channel_id=new_id("CHN"),
                    project_id=project_id,
                    name=payload["name"],
                    channel_type=payload["channel_type"],
                    provider=payload["provider"],
                    model_tier=payload["model_tier"],
                    license_mode=payload["license_mode"],
                    quota_status=payload["quota_status"],
                    remaining_units=payload.get("remaining_units"),
                    owner_approved=1 if payload.get("owner_approved") else 0,
                    status=payload.get("status", "active"),
                    updated_by=actor.actor_id,
                    version=1,
                    created_at=now(),
                    updated_at=now(),
                )
                session.add(row)
                session.flush()
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="channel.created",
                    object_type="channel",
                    object_id=row.channel_id,
                    project_id=project_id,
                    payload={"name": row.name, "model_tier": row.model_tier},
                )
                return {"channel": _channel(row)}

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _SecretDetected as exc:
        _audit_secret_rejection(
            service, actor, project_id, "channel", "pending", exc.field, exc.pattern, exc.count
        )
        raise DomainError("secret_detected", "channel text contains a secret", 422)
    except IntegrityError as exc:
        if isinstance(exc.orig, sqlite3.IntegrityError) and str(exc.orig) == CHANNEL_NAME_UNIQUE:
            raise DomainError("duplicate_channel_name", "channel name already exists", 409)
        return _recover_idempotency(
            service,
            actor,
            project_id,
            "channel.create",
            f"channel.create:{project_id}:{actor.actor_id}",
            idempotency_key or "",
            {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload},
            exc,
        )


def update_channel(
    service, actor: ActorContext, channel_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    payload = dict(payload)
    expected_version = payload.pop("expected_version", None)
    if not isinstance(expected_version, int) or expected_version < 1:
        raise DomainError("validation_error", "expected_version is required", 422)
    channel = None
    try:
        with service.database.session() as session, session.begin():
            channel = session.get(ExecutionChannel, channel_id)
            if channel is None:
                raise DomainError("not_found", "channel not found", 404)
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == channel.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    raise DomainError("not_found", "channel not found", 404)
            service._authorize(session, actor, "channel.update", channel.project_id)
            payload = _validate_channel_fields(payload, create=False)
            if not payload:
                raise DomainError("validation_error", "no mutable field was provided", 422)
            merged = {
                "quota_status": payload.get("quota_status", channel.quota_status),
                "remaining_units": payload.get("remaining_units", channel.remaining_units),
            }
            payload["remaining_units"] = _validate_quota(
                merged["quota_status"], merged["remaining_units"]
            )
            scope = f"channel.update:{channel.project_id}:{channel_id}:{actor.actor_id}"
            request_payload = {
                "channel_id": channel_id,
                "actor_id": actor.actor_id,
                "expected_version": expected_version,
                "payload": payload,
            }

            def action():
                if channel.version != expected_version:
                    raise DomainError("version_conflict", "channel version changed", 409)
                values = dict(payload)
                values["updated_by"] = actor.actor_id
                values["updated_at"] = now()
                result = session.execute(
                    update(ExecutionChannel)
                    .where(
                        ExecutionChannel.channel_id == channel_id,
                        ExecutionChannel.version == expected_version,
                    )
                    .values(**values, version=ExecutionChannel.version + 1)
                )
                if result.rowcount != 1:
                    raise DomainError("version_conflict", "channel version changed", 409)
                session.flush()
                session.refresh(channel)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="channel.updated",
                    object_type="channel",
                    object_id=channel_id,
                    project_id=channel.project_id,
                    payload={"fields": sorted(payload)},
                )
                return {"channel": _channel(channel)}

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _SecretDetected as exc:
        _audit_secret_rejection(
            service, actor, channel.project_id if channel else "unknown", "channel", channel_id,
            exc.field, exc.pattern, exc.count,
        )
        raise DomainError("secret_detected", "channel text contains a secret", 422)
    except IntegrityError as exc:
        if isinstance(exc.orig, sqlite3.IntegrityError) and str(exc.orig) == CHANNEL_NAME_UNIQUE:
            raise DomainError("duplicate_channel_name", "channel name already exists", 409)
        return _recover_idempotency(
            service,
            actor,
            channel.project_id if channel else "unknown",
            "channel.update",
            f"channel.update:{channel.project_id if channel else 'unknown'}:{channel_id}:{actor.actor_id}",
            idempotency_key or "",
            {"channel_id": channel_id, "actor_id": actor.actor_id, "expected_version": expected_version, "payload": payload},
            exc,
        )


def list_channels(service, actor: ActorContext, project_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        project = session.get(Project, project_id)
        if project is None:
            raise DomainError("not_found", "project not found", 404)
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None or PROJECT_ROLE_CAP.get(membership.project_role) not in ACTION_ROLES["channel.read"]:
                raise DomainError("not_found", "project not found", 404)
        service._authorize(session, actor, "channel.read", project_id)
        rows = session.execute(
            select(ExecutionChannel)
            .where(ExecutionChannel.project_id == project_id)
            .order_by(ExecutionChannel.created_at.asc(), ExecutionChannel.channel_id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_channel(row) for row in rows], "limit": limit, "offset": offset}


def get_channel(service, actor: ActorContext, channel_id: str) -> dict:
    with service.database.session() as session:
        channel = session.get(ExecutionChannel, channel_id)
        if channel is None:
            raise DomainError("not_found", "channel not found", 404)
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == channel.project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError("not_found", "channel not found", 404)
        service._authorize(session, actor, "channel.read", channel.project_id)
        return {"channel": _channel(channel)}


def create_admission(
    service, actor: ActorContext, task_id: str, *, expected_revision_no: int, idempotency_key: str | None
) -> dict:
    project_id = None
    try:
        with service.database.session() as session, session.begin():
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
            service._authorize(session, actor, "admission.decide", project_id)
            if expected_revision_no != task.current_revision_no or not task.current_revision_id:
                raise DomainError("stale_revision", "revision is not current", 409)
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                raise DomainError("stale_revision", "revision is not current", 409)
            if task.difficulty not in TIER_RANK:
                raise DomainError("task_difficulty_invalid", "task difficulty is invalid", 409)
            channels = session.execute(
                select(ExecutionChannel)
                .where(ExecutionChannel.project_id == project_id)
                .order_by(ExecutionChannel.channel_id.asc())
            ).scalars().all()
            candidates, reasons = _channel_candidates(task, list(channels))
            if candidates:
                decision = "admitted"
                selected = candidates[0]
                reason_code = "admitted"
                reason_codes = []
                candidate_ids = [channel.channel_id for channel in candidates]
            else:
                decision = "waiting_quota"
                selected = None
                reason_codes = reasons
                reason_code = reasons[0] if reasons else "no_active_channel"
                candidate_ids = []
            considered = [channel.channel_id for channel in channels]
            decision_payload = {
                "project_id": project_id,
                "task_id": task_id,
                "revision_id": revision.id,
                "revision_no": revision.revision_no,
                "task_difficulty": task.difficulty,
                "decision": decision,
                "selected_channel_id": selected.channel_id if selected else None,
                "candidate_channel_ids": candidate_ids,
                "considered_channel_ids": considered,
                "reason_code": reason_code,
                "reason_codes": reason_codes,
                "selection_rule": SELECTION_RULE,
            }
            scope = f"admission.decide:{project_id}:{actor.actor_id}:{task_id}"
            request_payload = {
                "task_id": task_id,
                "actor_id": actor.actor_id,
                "expected_revision_no": expected_revision_no,
            }

            def action():
                row = AdmissionDecision(
                    id=new_id("ADM"),
                    project_id=project_id,
                    task_id=task_id,
                    revision_id=revision.id,
                    revision_no=revision.revision_no,
                    task_difficulty=task.difficulty,
                    decision=decision,
                    selected_channel_id=selected.channel_id if selected else None,
                    candidate_channel_ids=candidate_ids,
                    considered_channel_ids=considered,
                    reason_code=reason_code,
                    reason_codes=reason_codes,
                    selection_rule=SELECTION_RULE,
                    decision_sha256=_sha256(decision_payload),
                    idempotency_key=idempotency_key or "",
                    created_by=actor.actor_id,
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                service._task_event(
                    session,
                    task_id=task_id,
                    event_type="admission.decided",
                    actor_id=actor.actor_id,
                    payload={"decision_id": row.id, "decision": row.decision, "reason_code": row.reason_code},
                    idempotency_key=idempotency_key,
                )
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="admission.decided",
                    object_type="admission_decision",
                    object_id=row.id,
                    project_id=project_id,
                    payload={"decision": row.decision, "reason_code": row.reason_code},
                )
                return {"decision": _decision(row), "dispatch": False, "task": _task(task)}

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except IntegrityError as exc:
        return _recover_idempotency(
            service,
            actor,
            project_id or "unknown",
            "admission.decide",
            f"admission.decide:{project_id or 'unknown'}:{actor.actor_id}:{task_id}",
            idempotency_key or "",
            {"task_id": task_id, "actor_id": actor.actor_id, "expected_revision_no": expected_revision_no},
            exc,
        )


def list_admissions(service, actor: ActorContext, task_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "admission.read", task.project_id)
        rows = session.execute(
            select(AdmissionDecision)
            .where(AdmissionDecision.task_id == task_id)
            .order_by(AdmissionDecision.created_at.desc(), AdmissionDecision.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_decision(row) for row in rows], "limit": limit, "offset": offset}


def get_admission(service, actor: ActorContext, decision_id: str) -> dict:
    with service.database.session() as session:
        row = session.get(AdmissionDecision, decision_id)
        if row is None:
            raise DomainError("not_found", "admission decision not found", 404)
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
                raise DomainError("not_found", "admission decision not found", 404)
        service._authorize(session, actor, "admission.read", task.project_id)
        return {"decision": _decision(row)}


def register_sub_prd(
    service, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    project_id = None
    try:
        with service.database.session() as session, session.begin():
            task = service._require(session, Task, task_id, "task")
            project_id = task.project_id
            service._authorize(session, actor, "subprd.register", project_id)
            if payload.get("expected_revision_no") != task.current_revision_no or not task.current_revision_id:
                raise DomainError("stale_revision", "revision is not current", 409)
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                raise DomainError("stale_revision", "revision is not current", 409)
            core_ids = _validate_core_ids(payload.get("core_ids"))
            goal = _require_goal(payload.get("goal"))
            non_goals = _require_string_list(payload.get("non_goals"), "non_goals")
            inherited = _require_string_list(payload.get("inherited_constraints"), "inherited_constraints")
            acceptance = _require_string_list(payload.get("acceptance_criteria"), "acceptance_criteria")
            doc_path = _validate_doc_path(payload.get("doc_path"))
            doc_sha256 = _validate_sha256(payload.get("doc_sha256"))
            _scan_sub_prd(
                {
                    "goal": goal,
                    "doc_path": doc_path,
                    "core_ids": core_ids,
                    "non_goals": non_goals,
                    "inherited_constraints": inherited,
                    "acceptance_criteria": acceptance,
                }
            )
            business = {
                "project_id": project_id,
                "task_id": task_id,
                "revision_id": revision.id,
                "revision_no": revision.revision_no,
                "core_ids": core_ids,
                "goal": goal,
                "non_goals": non_goals,
                "inherited_constraints": inherited,
                "acceptance_criteria": acceptance,
                "doc_path": doc_path,
                "doc_sha256": doc_sha256,
            }
            scope = f"subprd.register:{project_id}:{actor.actor_id}:{task_id}"
            request_payload = {
                "task_id": task_id,
                "actor_id": actor.actor_id,
                "expected_revision_no": payload.get("expected_revision_no"),
                "payload": {
                    key: value
                    for key, value in payload.items()
                    if key != "expected_revision_no"
                },
            }

            def action():
                row = SubPrdAdmission(
                    id=new_id("SPA"),
                    project_id=project_id,
                    task_id=task_id,
                    revision_id=revision.id,
                    revision_no=revision.revision_no,
                    core_ids=core_ids,
                    goal=goal,
                    non_goals=non_goals,
                    inherited_constraints=inherited,
                    acceptance_criteria=acceptance,
                    doc_path=doc_path,
                    doc_sha256=doc_sha256,
                    admission_sha256=_sha256(business),
                    idempotency_key=idempotency_key or "",
                    created_by=actor.actor_id,
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                service._task_event(
                    session,
                    task_id=task_id,
                    event_type="sub_prd.registered",
                    actor_id=actor.actor_id,
                    payload={"admission_id": row.id, "doc_sha256": row.doc_sha256},
                    idempotency_key=idempotency_key,
                )
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="sub_prd.registered",
                    object_type="sub_prd_admission",
                    object_id=row.id,
                    project_id=project_id,
                    payload={"core_ids": row.core_ids, "doc_path": row.doc_path},
                )
                return {"admission": _sub_prd(row), "dispatch": False}

            return service._idempotent(
                session, scope, idempotency_key, request_payload, action
            )
    except _SecretDetected as exc:
        _audit_secret_rejection(
            service, actor, project_id or "unknown", "sub_prd_admission", task_id,
            exc.field, exc.pattern, exc.count,
        )
        raise DomainError("secret_detected", "sub-PRD contains a secret", 422)
    except IntegrityError as exc:
        return _recover_idempotency(
            service,
            actor,
            project_id or "unknown",
            "subprd.register",
            f"subprd.register:{project_id or 'unknown'}:{actor.actor_id}:{task_id}",
            idempotency_key or "",
            {
                "task_id": task_id,
                "actor_id": actor.actor_id,
                "expected_revision_no": payload.get("expected_revision_no"),
                "payload": {key: value for key, value in payload.items() if key != "expected_revision_no"},
            },
            exc,
        )


def list_sub_prds(service, actor: ActorContext, task_id: str, *, limit: int, offset: int) -> dict:
    with service.database.session() as session:
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "subprd.read", task.project_id)
        rows = session.execute(
            select(SubPrdAdmission)
            .where(SubPrdAdmission.task_id == task_id)
            .order_by(SubPrdAdmission.created_at.desc(), SubPrdAdmission.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_sub_prd(row) for row in rows], "limit": limit, "offset": offset}


def get_sub_prd(service, actor: ActorContext, admission_id: str) -> dict:
    with service.database.session() as session:
        row = session.get(SubPrdAdmission, admission_id)
        if row is None:
            raise DomainError("not_found", "sub-PRD admission not found", 404)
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
                raise DomainError("not_found", "sub-PRD admission not found", 404)
        service._authorize(session, actor, "subprd.read", task.project_id)
        return {"admission": _sub_prd(row)}


def _latest_admission(session: Session, task_id: str, revision_id: str) -> AdmissionDecision | None:
    return session.execute(
        select(AdmissionDecision)
        .where(
            AdmissionDecision.task_id == task_id,
            AdmissionDecision.revision_id == revision_id,
        )
        .order_by(AdmissionDecision.created_at.desc(), AdmissionDecision.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _latest_sub_prd(session: Session, task_id: str, revision_id: str) -> SubPrdAdmission | None:
    return session.execute(
        select(SubPrdAdmission)
        .where(
            SubPrdAdmission.task_id == task_id,
            SubPrdAdmission.revision_id == revision_id,
        )
        .order_by(SubPrdAdmission.created_at.desc(), SubPrdAdmission.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _channel_available(channel: ExecutionChannel, task: Task) -> bool:
    return (
        channel.project_id == task.project_id
        and channel.status == "active"
        and channel.owner_approved == 1
        and channel.license_mode != "unknown"
        and channel.quota_status in {"available", "low"}
        and (channel.remaining_units or 0) > 0
        and TIER_RANK[channel.model_tier] <= TIER_RANK.get(task.difficulty, 0)
    )


def _fresh(service, instance: WorkerInstance) -> bool:
    raw = instance.last_heartbeat_at or instance.started_at
    try:
        last = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last).total_seconds() <= service.offline_seconds


def _inactive_instance(instance: WorkerInstance) -> bool:
    return instance.status in {"offline", "revoked"} or instance.stopped_at is not None


def _instance_candidates(service, session: Session, worker: Worker) -> list[WorkerInstance]:
    instances = session.execute(
        select(WorkerInstance).where(WorkerInstance.worker_id == worker.id)
    ).scalars().all()
    result = []
    active_leases = session.execute(
        select(func.count())
        .select_from(ExecutionLease)
        .where(ExecutionLease.worker_id == worker.id, ExecutionLease.status == "active")
    ).scalar_one()
    for instance in instances:
        if instance.status != "online" or not _fresh(service, instance):
            continue
        try:
            limits = service._effective_limits(worker.resource_limits, instance.resource_limits)
        except DomainError:
            continue
        if not {"cpu_percent", "memory_mb", "disk_mb", "slots"} <= set(limits) or limits["slots"] <= 0:
            continue
        if service._limit_violations(instance.last_metrics, limits):
            continue
        if active_leases >= limits["slots"]:
            continue
        result.append(instance)
    return result


def check_dispatch_gate(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    expected_revision_no: int,
    worker_id: str | None,
) -> dict:
    if not isinstance(expected_revision_no, int) or expected_revision_no < 1:
        raise DomainError("validation_error", "expected_revision_no is invalid", 422)
    service._sweep_committed()
    with service.database.session() as session, session.begin():
        task = service._require(session, Task, task_id, "task")
        service._authorize(session, actor, "dispatch.gate.check", task.project_id)
        reasons: list[str] = []
        revision = None
        if not task.current_revision_id:
            reasons.append("stale_revision")
        else:
            revision = session.get(TaskRevision, task.current_revision_id)
            if revision is None:
                reasons.append("stale_revision")
        if expected_revision_no != task.current_revision_no and "stale_revision" not in reasons:
            reasons.append("stale_revision")
        if task.lifecycle_status != "ready":
            reasons.append("task_blocked_or_terminal")

        admission = None
        selected_channel = None
        if revision is not None:
            admission = _latest_admission(session, task_id, revision.id)
        if admission is None:
            reasons.append("missing_admission")
        elif admission.decision != "admitted":
            reasons.append("admission_not_admitted")
        else:
            selected_channel = session.get(ExecutionChannel, admission.selected_channel_id)
            if selected_channel is None or not _channel_available(selected_channel, task):
                reasons.append("admitted_channel_unavailable")

        if revision is not None and _latest_sub_prd(session, task_id, revision.id) is None:
            reasons.append("missing_sub_prd")

        visible_workers = []
        if worker_id:
            worker = session.get(Worker, worker_id)
            if worker is not None and task.project_id in service._worker_project_ids(session, worker.id):
                visible_workers = [worker]
        else:
            all_workers = session.execute(select(Worker).order_by(Worker.id)).scalars().all()
            visible_workers = [
                worker
                for worker in all_workers
                if task.project_id in service._worker_project_ids(session, worker.id)
            ]
        chosen_worker = worker_id if worker_id else None
        candidate_workers = []
        for worker in visible_workers:
            candidates = _instance_candidates(service, session, worker)
            if candidates:
                candidate_workers.append(worker)
        if candidate_workers:
            if not chosen_worker:
                chosen_worker = sorted(worker.id for worker in candidate_workers)[0]
        else:
            instances = []
            for worker in visible_workers:
                instances.extend(
                    session.execute(
                        select(WorkerInstance).where(WorkerInstance.worker_id == worker.id)
                    ).scalars().all()
                )
            if not visible_workers or not any(
                not _inactive_instance(instance) for instance in instances
            ):
                reasons.append("worker_unavailable")
            elif any(instance.status == "paused" for instance in instances):
                reasons.append("worker_paused")
            else:
                reasons.append("worker_resource_limit_exceeded")

        active_lease = session.execute(
            select(ExecutionLease).where(
                ExecutionLease.task_id == task_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()
        if active_lease is not None:
            reasons.append("active_lease_conflict")

        allowed = not reasons
        checked_at = now()
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="dispatch.gate.checked",
            object_type="task",
            object_id=task_id,
            project_id=task.project_id,
            payload={
                "allowed": allowed,
                "reason_codes": reasons,
                "worker_id": chosen_worker,
                "selected_channel_id": selected_channel.channel_id if selected_channel else None,
            },
        )
        return {
            "allowed": allowed,
            "decision": "allowed" if allowed else "denied",
            "code": "dispatch_gate_allowed" if allowed else "dispatch_gate_denied",
            "task_id": task_id,
            "revision_no": expected_revision_no,
            "selected_channel_id": selected_channel.channel_id if selected_channel else None,
            "worker_id": chosen_worker,
            "reasons": [
                {"code": code, "message": REASON_MESSAGES[code]} for code in reasons
            ],
            "checked_at": checked_at,
        }