from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from .db import Database
from .models import (
    AcceptanceReview,
    AdmissionDecision,
    AgentIdentity,
    AuditEvent,
    CiCheckResult,
    DeliveryModuleSnapshot,
    ExecutionAttempt,
    ExecutionLease,
    GitDelivery,
    IdempotencyKey,
    LeaseHandoff,
    MergeApproval,
    Project,
    ProjectMembership,
    ProjectModuleRule,
    ReviewLayerResult,
    SubPrdAdmission,
    Task,
    TaskEvent,
    TaskRevision,
    Worker,
    WorkerHeartbeat,
    WorkerInstance,
    WorkerPoolQueue,
)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


@dataclass(frozen=True)
class ActorContext:
    actor_id: str
    actor_type: str
    name: str


SUPREME = "supreme_governor"
DEVELOPER = "developer"
TESTER = "tester"
AGENT = "agent_service"
WORKER = "worker_service"
ACTOR_TYPES = {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}

ACTION_ROLES = {
    "project.create": {SUPREME},
    "project.list": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "project.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "actor.create": {SUPREME},
    "actor.list": {SUPREME},
    "actor.read": {SUPREME},
    "member.add": {SUPREME},
    "member.list": {SUPREME},
    "worker.create": {SUPREME, WORKER},
    "worker.list": {SUPREME, WORKER},
    "worker.read": {SUPREME, WORKER},
    "worker.discover": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "worker.queue.manage": {SUPREME, DEVELOPER, AGENT},
    "worker.pool.claim": {SUPREME, WORKER},
    "worker.heartbeat": {SUPREME, WORKER},
    "worker.instance.create": {SUPREME, WORKER},
    "worker.instance.read": {SUPREME, WORKER},
    "worker.instance.discover": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "worker.instance.heartbeat": {SUPREME, WORKER},
    "worker.instance.pause": {SUPREME, WORKER},
    "worker.instance.resume": {SUPREME, WORKER},
    "worker.instance.offline": {SUPREME, WORKER},
    "lease.acquire": {SUPREME, WORKER},
    "lease.renew": {SUPREME, WORKER},
    "lease.release": {SUPREME, WORKER},
    "lease.revoke": {SUPREME, DEVELOPER},
    "lease.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "lease.handoff.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.create": {SUPREME, DEVELOPER},
    "task.list": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.update": {SUPREME, DEVELOPER},
    "revision.create": {SUPREME, DEVELOPER},
    "revision.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "attempt.create": {SUPREME, AGENT, WORKER},
    "attempt.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "attempt.transition": {SUPREME, AGENT, WORKER},
    "acceptance.create": {SUPREME, TESTER},
    "acceptance.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "merge.gate.check": {SUPREME, DEVELOPER, TESTER},
    "bug.report.create": {SUPREME, DEVELOPER, TESTER, AGENT},
    "bug.report.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "bug.fix.dispatch": {SUPREME, AGENT},
    "bug.retest.create": {SUPREME, TESTER},
    "bug.close": {SUPREME, TESTER},
    "bug.reopen": {SUPREME, TESTER},
    "acceptance.layer.review": {SUPREME, TESTER},
    "merge.approval.m3": {SUPREME},
    "module.rule.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "module.rule.manage": {SUPREME, DEVELOPER},
    "ci.check.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "ci.check.record": {SUPREME, DEVELOPER, AGENT},
    "release.build.create": {SUPREME, AGENT},
    "release.build.verify": {SUPREME, AGENT},
    "release.build.revoke": {SUPREME},
    "release.approval.create": {SUPREME},
    "release.deploy": {SUPREME, AGENT},
    "release.rollback": {SUPREME, AGENT},
    "release.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "channel.create": {SUPREME, DEVELOPER},
    "channel.update": {SUPREME, DEVELOPER},
    "channel.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "admission.decide": {SUPREME, DEVELOPER},
    "admission.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "subprd.register": {SUPREME, DEVELOPER},
    "subprd.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "dispatch.gate.check": {SUPREME, DEVELOPER, TESTER},
    "git.delivery.create": {SUPREME, DEVELOPER, AGENT},
    "git.delivery.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "merge.record.create": {SUPREME, AGENT},
    "merge.record.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "cabinet.report.create": {SUPREME, AGENT},
    "cabinet.report.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "org.department.manage": {SUPREME},
    "org.department.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "org.roster.register": {SUPREME, AGENT},
    "org.roster.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "org.certification.manage": {SUPREME},
    "account.pool.create": {SUPREME, AGENT},
    "account.pool.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "account.pool.approve": {SUPREME},
    "quota.policy.manage": {SUPREME},
    "quota.policy.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "governance.evaluate": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "governance.usage.record": {SUPREME, AGENT},
    "governance.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.entry.create": {SUPREME, AGENT},
    "knowledge.entry.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.entry.version.create": {SUPREME, AGENT},
    "knowledge.entry.submit": {SUPREME, AGENT},
    "knowledge.entry.review": {SUPREME},
    "knowledge.search": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.ref.record": {SUPREME, DEVELOPER, TESTER, AGENT},
    "knowledge.ref.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.events.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "skill.create": {SUPREME, AGENT},
    "skill.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "skill.version.create": {SUPREME, AGENT},
    "skill.submit": {SUPREME, AGENT},
    "skill.review": {SUPREME},
    "skill.events.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "audit.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
}

PROJECT_ROLE_CAP = {
    "project_lead": DEVELOPER,
    "developer": DEVELOPER,
    "tester": TESTER,
    "agent_service": AGENT,
    "worker_service": WORKER,
}
PROJECT_ROLE_VALUES = set(PROJECT_ROLE_CAP)

RESOURCE_LIMIT_UNITS = {
    "cpu_percent": (0.0, 100.0),
    "memory_mb": (0.0, None),
    "disk_mb": (0.0, None),
    "slots": (0.0, None),
}
EXECUTION_TRANSITIONS = {
    "start_execution": ("pending", "running"),
    "execution_succeeded": ("running", "succeeded"),
    "execution_failed": ("running", "failed"),
}
LIMIT_METRIC_ALIASES = {
    "cpu_percent": ("host_cpu_percent", "cpu_percent"),
    "memory_mb": ("host_memory_used_mb", "memory_mb"),
    "disk_mb": ("disk_used_mb", "disk_mb"),
}

TRANSITION_ROLES = {
    "ready": {SUPREME, DEVELOPER},
    "start_execution": {SUPREME, DEVELOPER, AGENT, WORKER},
    "execution_succeeded": {SUPREME, DEVELOPER, AGENT, WORKER},
    "execution_failed": {SUPREME, DEVELOPER, AGENT, WORKER},
    "start_test": {SUPREME, DEVELOPER, TESTER, AGENT},
    "test_passed": {SUPREME, DEVELOPER, TESTER, AGENT},
    "test_failed": {SUPREME, DEVELOPER, TESTER, AGENT},
    "begin_merge": {SUPREME, DEVELOPER},
    "merge": {SUPREME, DEVELOPER},
    "begin_build": {SUPREME, DEVELOPER},
    "build_succeeded": {SUPREME, DEVELOPER},
    "build_failed": {SUPREME, DEVELOPER},
    "begin_release": {SUPREME, DEVELOPER},
    "release": {SUPREME, DEVELOPER},
    "begin_acceptance": {SUPREME, DEVELOPER, TESTER},
    "user_accepted": {SUPREME, DEVELOPER, TESTER},
    "user_rejected": {SUPREME, DEVELOPER, TESTER},
    "reopen": {SUPREME, DEVELOPER},
    "block": {SUPREME, DEVELOPER, AGENT},
    "cancel": {SUPREME, DEVELOPER},
}

TASK_TRANSITIONS = {
    "ready": ({"draft"}, {"lifecycle_status": "ready"}),
    "start_execution": (
        {"ready"},
        {"lifecycle_status": "running", "execution_status": "running"},
    ),
    "execution_succeeded": (
        {"running"},
        {"lifecycle_status": "awaiting_test", "execution_status": "succeeded"},
    ),
    "execution_failed": (
        {"running"},
        {"lifecycle_status": "failed", "execution_status": "failed"},
    ),
    "start_test": (
        {"awaiting_test"},
        {"lifecycle_status": "testing", "test_status": "running"},
    ),
    "test_passed": (
        {"testing"},
        {"lifecycle_status": "test_passed", "test_status": "passed"},
    ),
    "test_failed": (
        {"testing"},
        {"lifecycle_status": "test_failed", "test_status": "failed"},
    ),
    "begin_merge": (
        {"test_passed"},
        {"lifecycle_status": "merge_pending", "merge_status": "pending"},
    ),
    "merge": (
        {"merge_pending"},
        {"lifecycle_status": "merged", "merge_status": "merged"},
    ),
    "begin_build": (
        {"merged"},
        {"lifecycle_status": "build_pending", "build_status": "pending"},
    ),
    "build_succeeded": (
        {"build_pending"},
        {"lifecycle_status": "built", "build_status": "succeeded"},
    ),
    "build_failed": (
        {"build_pending"},
        {"lifecycle_status": "build_failed", "build_status": "failed"},
    ),
    "begin_release": (
        {"built"},
        {"lifecycle_status": "release_pending", "release_status": "pending"},
    ),
    "release": (
        {"release_pending"},
        {"lifecycle_status": "released", "release_status": "released"},
    ),
    "begin_acceptance": (
        {"released"},
        {"lifecycle_status": "awaiting_acceptance", "acceptance_status": "in_review"},
    ),
    "user_accepted": (
        {"awaiting_acceptance"},
        {"lifecycle_status": "accepted", "acceptance_status": "accepted"},
    ),
    "user_rejected": (
        {"awaiting_acceptance"},
        {"lifecycle_status": "acceptance_rejected", "acceptance_status": "rejected"},
    ),
    "reopen": (
        {"failed", "test_failed", "build_failed", "acceptance_rejected", "blocked"},
        {
            "lifecycle_status": "ready",
            "execution_status": "pending",
            "test_status": "pending",
            "merge_status": "not_applicable",
            "build_status": "not_applicable",
            "release_status": "not_applicable",
            "acceptance_status": "pending",
        },
    ),
    "block": (
        {
            "draft",
            "ready",
            "running",
            "awaiting_test",
            "testing",
            "test_passed",
            "merge_pending",
            "merged",
            "build_pending",
            "built",
            "release_pending",
            "released",
            "awaiting_acceptance",
        },
        {"lifecycle_status": "blocked"},
    ),
    "cancel": (
        {
            "draft",
            "ready",
            "running",
            "awaiting_test",
            "testing",
            "test_passed",
            "merge_pending",
            "merged",
            "build_pending",
            "built",
            "release_pending",
            "released",
            "awaiting_acceptance",
            "blocked",
        },
        {"lifecycle_status": "cancelled"},
    ),
}

ATTEMPT_TRANSITIONS = {
    "running": ({"pending"}, "running"),
    "succeeded": ({"running"}, "succeeded"),
    "failed": ({"running"}, "failed"),
    "cancelled": ({"pending", "running"}, "cancelled"),
}

RECLAIM_TASK_RESET_REASONS = frozenset(
    {
        "worker_offline",
        "worker_paused",
        "resource_exceeded",
        "lease_expired",
        "new_boot",
        "manual_revoke",
        "voluntary_release",
    }
)

HANDOFF_REASONS = frozenset(
    {
        "worker_offline",
        "worker_paused",
        "resource_exceeded",
        "lease_expired",
        "new_boot",
        "task_transition",
        "revision_superseded",
        "manual_revoke",
    }
)

QUEUE_PRIORITIES = frozenset({"P0", "P1", "P2", "P3"})

QUEUE_SKIP_CODES = frozenset(
    {
        "lease_conflict",
        "invalid_lease",
        "stale_epoch",
        "stale_fencing_token",
        "task_not_queueable",
        "not_found",
        "revision_mismatch",
        "worker_offline",
    }
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    value = uuid.uuid7() if hasattr(uuid, "uuid7") else uuid.uuid4()
    return f"{prefix}-{value}"


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def payload_hash(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def content_hash(values: dict) -> str:
    encoded = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _project(row: Project) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _actor(row: AgentIdentity) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "role": row.role,
        "actor_type": row.actor_type,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _worker(row: Worker) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "status": row.status,
        "capabilities": row.capabilities,
        "resource_limits": row.resource_limits,
        "owner_actor_id": row.owner_actor_id,
        "registered_at": row.registered_at,
        "last_seen_at": row.last_seen_at,
        "version": row.version,
    }


def _instance(row: WorkerInstance) -> dict:
    return {
        "instance_id": row.instance_id,
        "worker_id": row.worker_id,
        "boot_id": row.boot_id,
        "status": row.status,
        "capabilities": row.capabilities,
        "resource_limits": row.resource_limits,
        "last_metrics": row.last_metrics,
        "started_at": row.started_at,
        "last_heartbeat_at": row.last_heartbeat_at,
        "stopped_at": row.stopped_at,
        "version": row.version,
    }


def _heartbeat(row: WorkerHeartbeat) -> dict:
    return {
        "id": row.id,
        "worker_id": row.worker_id,
        "instance_id": row.instance_id,
        "status": row.status,
        "metrics": row.metrics,
        "beat_at": row.beat_at,
        "created_at": row.created_at,
    }


def _lease(row: ExecutionLease) -> dict:
    return {
        "lease_id": row.lease_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "attempt_id": row.attempt_id,
        "worker_id": row.worker_id,
        "worker_instance_id": row.worker_instance_id,
        "epoch": row.epoch,
        "fencing_token": row.fencing_token,
        "status": row.status,
        "acquired_at": row.acquired_at,
        "renewed_at": row.renewed_at,
        "expires_at": row.expires_at,
        "released_at": row.released_at,
        "revoked_at": row.revoked_at,
        "revoked_reason": row.revoked_reason,
        "version": row.version,
    }


def _task(row: Task) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "title": row.title,
        "goal": row.goal,
        "priority": row.priority,
        "difficulty": row.difficulty,
        "lifecycle_status": row.lifecycle_status,
        "execution_status": row.execution_status,
        "test_status": row.test_status,
        "merge_status": row.merge_status,
        "build_status": row.build_status,
        "release_status": row.release_status,
        "acceptance_status": row.acceptance_status,
        "created_by": row.created_by,
        "owner_actor_id": row.owner_actor_id,
        "current_revision_id": row.current_revision_id,
        "current_revision_no": row.current_revision_no,
        "version": row.version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _revision(row: TaskRevision) -> dict:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "revision_no": row.revision_no,
        "title": row.title,
        "goal": row.goal,
        "constraints": row.constraints,
        "acceptance_criteria": row.acceptance_criteria,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "content_hash": row.content_hash,
    }


def _event(row: TaskEvent) -> dict:
    return {
        "id": row.id,
        "event_id": row.event_id,
        "task_id": row.task_id,
        "event_type": row.event_type,
        "actor_id": row.actor_id,
        "payload": row.payload,
        "created_at": row.created_at,
    }


def _attempt(row: ExecutionAttempt) -> dict:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "worker_id": row.worker_id,
        "agent_id": row.agent_id,
        "lease_id": row.lease_id,
        "lease_epoch": row.lease_epoch,
        "fencing_token": row.fencing_token,
        "status": row.status,
        "attempt_no": row.attempt_no,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "evidence": row.evidence,
        "created_at": row.created_at,
    }


def _handoff(row: LeaseHandoff) -> dict:
    return {
        "handoff_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "from_lease_id": row.from_lease_id,
        "from_attempt_id": row.from_attempt_id,
        "from_fencing_token": row.from_fencing_token,
        "to_lease_id": row.to_lease_id,
        "to_attempt_id": row.to_attempt_id,
        "to_fencing_token": row.to_fencing_token,
        "handoff_reason": row.handoff_reason,
        "handoff_reason_detail": row.handoff_reason_detail,
        "reclaimed_at": row.reclaimed_at,
        "handed_off_at": row.handed_off_at,
        "created_by": row.created_by,
    }


def _audit(row: AuditEvent) -> dict:
    return {
        "id": row.id,
        "audit_id": row.audit_id,
        "actor_type": row.actor_type,
        "actor_id": row.actor_id,
        "action": row.action,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "project_id": row.project_id,
        "payload": row.payload,
        "created_at": row.created_at,
    }


MODULE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
CHECK_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RUN_REF_RE = re.compile(r"^[A-Za-z0-9._:/#-]{1,200}$")
REVIEW_LAYERS = ("security", "architecture", "regression")
ALL_REVIEW_LAYERS = ("functional",) + REVIEW_LAYERS
TIER_ORDER = {"M1": 1, "M2": 2, "M3": 3}


def _tier_max(values) -> str:
    highest = "M1"
    for value in values:
        if TIER_ORDER[value] > TIER_ORDER[highest]:
            highest = value
    return highest


def _validate_module_path(value) -> str:
    if not isinstance(value, str):
        raise DomainError("validation_error", "path_prefix is invalid", 422)
    normalized = value.strip()
    parts = normalized.rstrip("/").split("/")
    if (
        not 1 <= len(normalized) <= 200
        or normalized.startswith(("/", "\\"))
        or "\\" in normalized
        or re.match(r"^[A-Za-z]:", normalized)
        or ".." in parts
        or any(part in {"", "."} for part in parts)
    ):
        raise DomainError("validation_error", "path_prefix is invalid", 422)
    return normalized


def _validate_check_name(value) -> str:
    if not isinstance(value, str) or not CHECK_NAME_RE.match(value):
        raise DomainError("validation_error", "check_name is invalid", 422)
    return value


def _validate_run_ref(value) -> str:
    if not isinstance(value, str) or not RUN_REF_RE.match(value):
        raise DomainError("validation_error", "run_ref is invalid", 422)
    return value


def _sha40(value, field: str) -> str:
    if not isinstance(value, str) or not re.match(r"^[0-9a-f]{40}$", value):
        raise DomainError("validation_error", f"{field} must be 40 lowercase hex", 422)
    return value


def _sha256_value(value, field: str) -> str:
    if not isinstance(value, str) or not re.match(r"^[0-9a-f]{64}$", value):
        raise DomainError("validation_error", f"{field} must be 64 lowercase hex", 422)
    return value


def _path_matches(prefix: str, path: str) -> bool:
    if prefix.endswith("/"):
        return path.startswith(prefix)
    return path == prefix


def _delivery_snapshot(session: Session, delivery: GitDelivery | None):
    if delivery is None:
        return None
    return session.execute(
        select(DeliveryModuleSnapshot).where(
            DeliveryModuleSnapshot.delivery_id == delivery.id
        )
    ).scalar_one_or_none()


def evaluate_multimodule_requirements(session: Session, delivery: GitDelivery | None) -> dict:
    snapshot = _delivery_snapshot(session, delivery)
    if snapshot is None:
        return {
            "matched_modules": [],
            "required_ci_checks": [],
            "required_review_layers": ["functional"],
            "min_merge_tier": "M1",
            "frozen": False,
        }
    layers = [
        layer
        for layer in ALL_REVIEW_LAYERS
        if layer in set(snapshot.required_review_layers)
    ]
    return {
        "matched_modules": list(snapshot.matched_modules),
        "required_ci_checks": list(snapshot.required_ci_checks),
        "required_review_layers": layers,
        "min_merge_tier": snapshot.min_merge_tier,
        "frozen": True,
    }


def freeze_delivery_snapshot(
    session: Session, delivery: GitDelivery, rules: list[ProjectModuleRule]
) -> DeliveryModuleSnapshot:
    matched: list[str] = []
    checks: list[str] = []
    layers: list[str] = []
    tiers: list[str] = []
    for rule in rules:
        hit = any(
            _path_matches(prefix, path)
            for prefix in rule.path_prefixes
            for path in delivery.changed_files
        )
        if not hit:
            continue
        matched.append(rule.module_key)
        checks.extend(rule.required_ci_checks)
        layers.extend(rule.required_review_layers)
        tiers.append(rule.min_merge_tier)
    row = DeliveryModuleSnapshot(
        id=new_id("DMS"),
        project_id=delivery.project_id,
        task_id=delivery.task_id,
        delivery_id=delivery.id,
        head_sha=delivery.head_sha,
        matched_modules=sorted(set(matched)),
        required_ci_checks=sorted(set(checks)),
        required_review_layers=[
            layer for layer in REVIEW_LAYERS if layer in set(layers)
        ],
        min_merge_tier=_tier_max(tiers),
        created_at=now(),
    )
    session.add(row)
    session.flush()
    return row


def module_gate_reasons(
    session: Session, delivery: GitDelivery | None, review_id: str | None
) -> list[str]:
    requirements = evaluate_multimodule_requirements(session, delivery)
    if (
        not requirements["matched_modules"]
        and not requirements["required_ci_checks"]
        and requirements["min_merge_tier"] == "M1"
    ):
        return []
    reasons: list[str] = []
    checks = {
        row.check_name: row
        for row in session.execute(
            select(CiCheckResult).where(CiCheckResult.delivery_id == delivery.id)
        ).scalars().all()
    }
    for name in requirements["required_ci_checks"]:
        row = checks.get(name)
        if row is not None and row.status == "failed":
            reasons.append("module_ci_failed")
        elif row is None or row.status != "passed":
            reasons.append("module_ci_missing")
    layer_rows = []
    if review_id:
        layer_rows = session.execute(
            select(ReviewLayerResult).where(ReviewLayerResult.review_id == review_id)
        ).scalars().all()
    for layer in requirements["required_review_layers"]:
        rows = [row for row in layer_rows if row.layer == layer]
        if any(row.verdict == "failed" for row in rows):
            reasons.append("review_layer_failed")
        elif not any(row.verdict == "passed" for row in rows):
            reasons.append("review_layer_missing")
    return list(dict.fromkeys(reasons))


def m3_approval_reasons(
    session: Session, delivery: GitDelivery, revision_no: int
) -> list[str]:
    approval = session.execute(
        select(MergeApproval).where(
            MergeApproval.task_id == delivery.task_id,
            MergeApproval.delivery_id == delivery.id,
            MergeApproval.head_sha == delivery.head_sha,
            MergeApproval.revision_no == revision_no,
        )
    ).scalar_one_or_none()
    if approval is not None:
        return []
    stale = session.execute(
        select(MergeApproval.id)
        .where(
            MergeApproval.task_id == delivery.task_id,
            MergeApproval.revision_no == revision_no,
        )
        .limit(1)
    ).scalars().first()
    return ["m3_approval_stale" if stale else "m3_approval_missing"]


def delivery_submitter_for_review(
    session: Session, task_id: str, revision_id: str, head_sha
) -> str | None:
    if not isinstance(head_sha, str) or not head_sha:
        return None
    delivery = latest_delivery_for_revision(session, task_id, revision_id, head_sha=head_sha)
    if delivery is None:
        return None
    snapshot = _delivery_snapshot(session, delivery)
    if snapshot is None:
        return None
    non_empty = bool(
        snapshot.matched_modules
        or snapshot.required_ci_checks
        or snapshot.required_review_layers
        or snapshot.min_merge_tier != "M1"
    )
    return delivery.submitted_by if non_empty else None


def latest_delivery_for_revision(
    session: Session, task_id: str, revision_id: str, *, head_sha: str | None = None
) -> GitDelivery | None:
    statement = select(GitDelivery).where(
        GitDelivery.task_id == task_id,
        GitDelivery.revision_id == revision_id,
    )
    if head_sha is not None:
        statement = statement.where(GitDelivery.head_sha == head_sha)
    return session.execute(
        statement.order_by(
            GitDelivery.created_at.desc(), GitDelivery.id.desc()
        ).limit(1)
    ).scalar_one_or_none()


def record_functional_layer(
    session: Session, review, *, reviewer_actor_id: str | None = None
) -> ReviewLayerResult:
    row = ReviewLayerResult(
        id=new_id("LYR"),
        project_id=review.project_id,
        task_id=review.task_id,
        revision_id=review.revision_id,
        revision_no=review.revision_no,
        review_id=review.id,
        layer="functional",
        verdict=review.verdict,
        head_sha=review.head_sha,
        reviewer_actor_id=reviewer_actor_id or review.reviewer_actor_id,
        evidence_sha256=review.evidence_sha256,
        failure_reason=review.failure_reason,
        created_at=now(),
    )
    session.add(row)
    session.flush()
    return row


def _module_rule_view(row: ProjectModuleRule) -> dict:
    return {
        "rule_id": row.id,
        "project_id": row.project_id,
        "module_key": row.module_key,
        "path_prefixes": row.path_prefixes,
        "required_ci_checks": row.required_ci_checks,
        "required_review_layers": row.required_review_layers,
        "min_merge_tier": row.min_merge_tier,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _validate_rule_fields(payload: dict, *, creating: bool) -> dict:
    fields: dict = {}
    if creating or "module_key" in payload:
        module_key = payload.get("module_key")
        if not isinstance(module_key, str) or not MODULE_KEY_RE.match(module_key):
            raise DomainError("validation_error", "module_key is invalid", 422)
        fields["module_key"] = module_key
    if creating or "path_prefixes" in payload:
        prefixes = payload.get("path_prefixes")
        if not isinstance(prefixes, list) or not 1 <= len(prefixes) <= 64:
            raise DomainError("validation_error", "path_prefixes is invalid", 422)
        fields["path_prefixes"] = [_validate_module_path(item) for item in prefixes]
    if creating or "required_ci_checks" in payload:
        checks = payload.get("required_ci_checks")
        if not isinstance(checks, list) or not 1 <= len(checks) <= 64:
            raise DomainError(
                "validation_error", "required_ci_checks is invalid", 422
            )
        normalized = [_validate_check_name(item) for item in checks]
        if len(set(normalized)) != len(normalized):
            raise DomainError(
                "validation_error", "required_ci_checks must be unique", 422
            )
        fields["required_ci_checks"] = sorted(normalized)
    if creating or "required_review_layers" in payload:
        layers = payload.get("required_review_layers", [])
        if (
            not isinstance(layers, list)
            or len(layers) > len(REVIEW_LAYERS)
            or any(layer not in REVIEW_LAYERS for layer in layers)
        ):
            raise DomainError(
                "validation_error", "required_review_layers is invalid", 422
            )
        if len(set(layers)) != len(layers):
            raise DomainError(
                "validation_error", "required_review_layers must be unique", 422
            )
        fields["required_review_layers"] = [
            layer for layer in REVIEW_LAYERS if layer in set(layers)
        ]
    if creating or "min_merge_tier" in payload:
        tier = payload.get("min_merge_tier", "M1")
        if tier not in TIER_ORDER:
            raise DomainError("validation_error", "min_merge_tier is invalid", 422)
        fields["min_merge_tier"] = tier
    return fields


class _LayerSelfAcceptance(Exception):
    pass


def _ci_check_view(row: CiCheckResult) -> dict:
    return {
        "ci_check_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "delivery_id": row.delivery_id,
        "head_sha": row.head_sha,
        "check_name": row.check_name,
        "status": row.status,
        "exit_code": row.exit_code,
        "evidence_sha256": row.evidence_sha256,
        "run_ref": row.run_ref,
        "recorded_by": row.recorded_by,
        "version": row.version,
        "created_at": row.created_at,
    }


def _layer_view(row: ReviewLayerResult) -> dict:
    return {
        "layer_result_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "review_id": row.review_id,
        "layer": row.layer,
        "verdict": row.verdict,
        "head_sha": row.head_sha,
        "reviewer_actor_id": row.reviewer_actor_id,
        "evidence_sha256": row.evidence_sha256,
        "failure_reason": row.failure_reason,
        "created_at": row.created_at,
    }


def _m3_view(row: MergeApproval) -> dict:
    return {
        "approval_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "delivery_id": row.delivery_id,
        "head_sha": row.head_sha,
        "revision_no": row.revision_no,
        "approved_by": row.approved_by,
        "approval_ref": row.approval_ref,
        "created_at": row.created_at,
    }


class LedgerService:
    def __init__(
        self,
        database: Database,
        *,
        offline_seconds: float = 15.0,
        lease_ttl_seconds: int = 60,
    ):
        self.database = database
        self.offline_seconds = float(offline_seconds)
        self.lease_ttl_seconds = int(lease_ttl_seconds)

    def _idempotent(self, session: Session, scope: str, key: str | None, payload: dict, action):
        if not key or not key.strip():
            raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
        digest = payload_hash(payload)
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.request_hash != digest:
                raise DomainError(
                    "idempotency_conflict",
                    "the same idempotency key was used with a different payload",
                )
            return json.loads(existing.response_json)
        result = action()
        session.add(
            IdempotencyKey(
                scope=scope,
                key=key,
                request_hash=digest,
                response_status=200,
                response_json=json.dumps(result, ensure_ascii=False),
                created_at=now(),
            )
        )
        return result

    def _require(self, session: Session, model, object_id: str, label: str):
        row = session.get(model, object_id)
        if row is None:
            raise DomainError("not_found", f"{label} not found: {object_id}", 404)
        return row

    def _audit(
        self,
        session: Session,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        object_type: str,
        object_id: str,
        payload: dict,
        project_id: str | None = None,
    ) -> None:
        session.add(
            AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor_type,
                actor_id=actor_id,
                action=action,
                object_type=object_type,
                object_id=object_id,
                project_id=project_id,
                payload=payload,
                created_at=now(),
            )
        )

    def _deny(self, actor: ActorContext | None, action: str, project_id: str | None, reason: str):
        with self.database.session() as session, session.begin():
            self._audit(
                session,
                actor_type=actor.actor_type if actor else "anonymous",
                actor_id=actor.actor_id if actor else "anonymous",
                action="auth.forbidden",
                object_type="auth",
                object_id=actor.actor_id if actor else "anonymous",
                project_id=project_id,
                payload={"attempted_action": action, "reason": reason},
            )
        raise DomainError("forbidden", "actor is not permitted for this operation", 403)

    def _deny_auth(self, reason: str):
        with self.database.session() as session, session.begin():
            self._audit(
                session,
                actor_type="anonymous",
                actor_id="anonymous",
                action="auth.denied",
                object_type="auth",
                object_id="anonymous",
                payload={"reason": reason},
            )
        raise DomainError("unauthorized", "valid actor token is required", 401)

    def _authorize(
        self,
        session: Session,
        actor: ActorContext,
        action: str,
        project_id: str | None = None,
    ) -> None:
        allowed = ACTION_ROLES.get(action)
        if allowed is None:
            self._deny(actor, action, project_id, "action is not registered")
        if actor.actor_type not in allowed:
            self._deny(actor, action, project_id, "role not allowed")
        if project_id is not None and actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                self._deny(actor, action, project_id, "project membership required")
            project_cap = PROJECT_ROLE_CAP.get(
                membership.project_role, membership.project_role
            )
            if allowed is not None and project_cap not in allowed:
                self._deny(actor, action, project_id, "project role not allowed")

    def _authorize_transition(
        self, session: Session, actor: ActorContext, project_id: str, transition: str
    ) -> None:
        allowed = TRANSITION_ROLES.get(transition, set())
        if actor.actor_type not in allowed:
            self._deny(actor, f"transition:{transition}", project_id, "role not allowed")
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                self._deny(
                    actor, f"transition:{transition}", project_id, "project membership required"
                )
            project_cap = PROJECT_ROLE_CAP.get(
                membership.project_role, membership.project_role
            )
            if project_cap not in allowed:
                self._deny(
                    actor, f"transition:{transition}", project_id, "project role not allowed"
                )

    def _task_event(
        self,
        session: Session,
        *,
        task_id: str,
        event_type: str,
        actor_id: str,
        payload: dict,
        idempotency_key: str | None = None,
    ) -> TaskEvent:
        event = TaskEvent(
            event_id=new_id("EVT"),
            task_id=task_id,
            event_type=event_type,
            actor_id=actor_id,
            payload=payload,
            idempotency_key=idempotency_key,
            created_at=now(),
        )
        session.add(event)
        return event

    def has_governor(self) -> bool:
        with self.database.session() as session:
            row = session.execute(
                select(AgentIdentity).where(AgentIdentity.actor_type == SUPREME).limit(1)
            ).scalar_one_or_none()
            return row is not None

    def bootstrap_actor(self, name: str = "supreme-governor") -> tuple[dict, str]:
        with self.database.session() as session, session.begin():
            existing = session.execute(
                select(AgentIdentity).where(AgentIdentity.actor_type == SUPREME).limit(1)
            ).scalar_one_or_none()
            if existing is not None:
                raise DomainError("already_bootstrapped", "a supreme governor already exists")
            token = secrets.token_urlsafe(32)
            actor = AgentIdentity(
                id=new_id("AG"),
                name=name,
                kind="human",
                role=SUPREME,
                status="active",
                actor_type=SUPREME,
                token_hash=token_digest(token),
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(actor)
            session.flush()
            self._audit(
                session,
                actor_type=SUPREME,
                actor_id=actor.id,
                action="auth.bootstrap",
                object_type="actor",
                object_id=actor.id,
                payload={"name": name},
            )
            return _actor(actor), token

    def ensure_env_bootstrap(self, token: str) -> bool:
        if not token or self.has_governor():
            return False
        with self.database.session() as session, session.begin():
            actor = AgentIdentity(
                id=new_id("AG"),
                name="bootstrap-governor",
                kind="human",
                role=SUPREME,
                status="active",
                actor_type=SUPREME,
                token_hash=token_digest(token),
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(actor)
            self._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="auth.bootstrap-env",
                object_type="actor",
                object_id=actor.id,
                payload={"name": "bootstrap-governor"},
            )
        return True

    def authenticate(self, token: str | None) -> ActorContext:
        if not token:
            self._deny_auth("missing token")
        row = None
        with self.database.session() as session:
            row = session.execute(
                select(AgentIdentity).where(
                    AgentIdentity.token_hash == token_digest(token),
                    AgentIdentity.status == "active",
                )
            ).scalar_one_or_none()
        if row is None:
            self._deny_auth("invalid or disabled token")
        return ActorContext(actor_id=row.id, actor_type=row.actor_type, name=row.name)

    def me(self, actor: ActorContext) -> dict:
        with self.database.session() as session:
            result = _actor(self._require(session, AgentIdentity, actor.actor_id, "actor"))
            memberships = session.execute(
                select(ProjectMembership)
                .where(ProjectMembership.actor_id == actor.actor_id)
                .order_by(ProjectMembership.created_at)
            ).scalars().all()
            result["memberships"] = [
                {
                    "project_id": item.project_id,
                    "project_role": item.project_role,
                }
                for item in memberships
            ]
            return result

    def create_actor(self, actor: ActorContext, *, name: str, actor_type: str) -> dict:
        if actor_type not in ACTOR_TYPES:
            raise DomainError("invalid_actor_type", "invalid actor_type", 422)
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "actor.create")
            token = secrets.token_urlsafe(32)
            kind = "human" if actor_type in {SUPREME, DEVELOPER, TESTER} else "agent"
            row = AgentIdentity(
                id=new_id("AG"),
                name=name,
                kind=kind,
                role=actor_type,
                status="active",
                actor_type=actor_type,
                token_hash=token_digest(token),
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="actor.created",
                object_type="actor",
                object_id=row.id,
                payload={"name": name, "actor_type": actor_type},
            )
            return {"actor": _actor(row), "token": token}

    def list_actors(self, actor: ActorContext) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "actor.list")
            rows = session.execute(select(AgentIdentity).order_by(AgentIdentity.created_at)).scalars().all()
            return [_actor(row) for row in rows]

    def get_actor(self, actor: ActorContext, actor_id: str) -> dict:
        with self.database.session() as session:
            self._authorize(session, actor, "actor.read")
            return _actor(self._require(session, AgentIdentity, actor_id, "actor"))

    def create_project(
        self, actor: ActorContext, *, name: str, description: str, idempotency_key: str | None
    ) -> dict:
        payload = {"name": name, "description": description, "actor_id": actor.actor_id}
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "project.create")

            def action():
                project = Project(
                    id=new_id("PRJ"),
                    name=name,
                    description=description,
                    status="active",
                    created_at=now(),
                    updated_at=now(),
                    version=1,
                )
                session.add(project)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="project.created",
                    object_type="project",
                    object_id=project.id,
                    project_id=project.id,
                    payload={"name": name},
                )
                return {"project": _project(project)}
            return self._idempotent(session, "project.create", idempotency_key, payload, action)

    def list_projects(self, actor: ActorContext) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "project.list")
            if actor.actor_type == SUPREME:
                rows = session.execute(select(Project).order_by(Project.created_at)).scalars().all()
            else:
                rows = session.execute(
                    select(Project)
                    .join(
                        ProjectMembership,
                        ProjectMembership.project_id == Project.id,
                    )
                    .where(ProjectMembership.actor_id == actor.actor_id)
                    .order_by(Project.created_at)
                ).scalars().all()
            return [_project(row) for row in rows]

    def get_project(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            project = self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "project.read", project_id)
            return _project(project)

    def add_member(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        actor_id: str,
        project_role: str,
        idempotency_key: str | None,
    ) -> dict:
        if project_role not in PROJECT_ROLE_VALUES:
            raise DomainError("invalid_project_role", "invalid project_role", 422)
        payload = {
            "project_id": project_id,
            "actor_id": actor_id,
            "project_role": project_role,
            "granted_by": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "member.add", project_id)

            def action():
                self._require(session, Project, project_id, "project")
                member = self._require(session, AgentIdentity, actor_id, "actor")
                existing = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == project_id,
                        ProjectMembership.actor_id == actor_id,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise DomainError("conflict", "actor is already a project member")
                membership = ProjectMembership(
                    project_id=project_id,
                    actor_id=actor_id,
                    project_role=project_role,
                    granted_by=actor.actor_id,
                    created_at=now(),
                )
                session.add(membership)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="member.granted",
                    object_type="actor",
                    object_id=member.id,
                    project_id=project_id,
                    payload={"project_role": project_role},
                )
                session.flush()
                return {"membership": {
                    "project_id": project_id,
                    "actor_id": actor_id,
                    "project_role": project_role,
                    "granted_by": actor.actor_id,
                    "created_at": membership.created_at,
                }}
            return self._idempotent(
                session, f"member.add:{project_id}", idempotency_key, payload, action
            )

    def list_members(self, actor: ActorContext, project_id: str) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "member.list", project_id)
            rows = session.execute(
                select(ProjectMembership)
                .where(ProjectMembership.project_id == project_id)
                .order_by(ProjectMembership.created_at)
            ).scalars().all()
            return [
                {
                    "project_id": row.project_id,
                    "actor_id": row.actor_id,
                    "project_role": row.project_role,
                    "granted_by": row.granted_by,
                    "created_at": row.created_at,
                }
                for row in rows
            ]

    def _parse_time(self, value: str | None) -> datetime | None:
        if not value:
            return None
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _check_worker_owner(self, session: Session, actor: ActorContext, worker: Worker) -> None:
        if actor.actor_type == SUPREME:
            return
        if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
            return
        self._deny(actor, "worker.owner", None, "worker ownership required")

    @classmethod
    def _validate_limits(
        cls, raw: dict | None, *, field: str = "resource_limits", require_complete: bool = False
    ) -> dict:
        if raw is None:
            if require_complete:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field} is required and must declare cpu_percent and memory_mb",
                    422,
                )
            return {}
        if not isinstance(raw, dict):
            raise DomainError(
                "invalid_resource_limit", f"{field} must be a JSON object", 422
            )
        unknown = sorted(set(raw) - set(RESOURCE_LIMIT_UNITS))
        if unknown:
            raise DomainError(
                "invalid_resource_limit",
                f"{field} has unsupported keys: {', '.join(unknown)}",
                422,
            )
        normalized: dict = {}
        for key, (low, high) in RESOURCE_LIMIT_UNITS.items():
            if key not in raw:
                continue
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise DomainError(
                    "invalid_resource_limit", f"{field}.{key} must be numeric", 422
                )
            number = float(value)
            if not math.isfinite(number) or number < low:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field}.{key} must be finite and >= {low}",
                    422,
                )
            if high is not None and number > high:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field}.{key} must be <= {high}",
                    422,
                )
            if key == "slots" and not number.is_integer():
                raise DomainError("invalid_resource_limit", "slots must be an integer", 422)
            normalized[key] = number if key == "cpu_percent" else int(number)
        if require_complete:
            missing = {"cpu_percent", "memory_mb"} - set(normalized)
            if missing:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field} must declare {', '.join(sorted(missing))}",
                    422,
                )
        return normalized

    @classmethod
    def _normalize_limits(cls, raw: dict | None) -> dict:
        return cls._validate_limits(raw)

    @classmethod
    def _effective_limits(cls, worker_limits: dict | None, instance_limits: dict | None) -> dict:
        worker_norm = cls._validate_limits(worker_limits, require_complete=True)
        instance_norm = cls._validate_limits(instance_limits)
        effective = dict(worker_norm)
        for key, value in instance_norm.items():
            if key in effective:
                effective[key] = min(effective[key], value)
            else:
                raise DomainError("invalid_resource_limit", f"worker has not authorized {key}", 422)
        return effective

    @classmethod
    def _limit_violations(cls, metrics: dict | None, limits: dict | None) -> list[str]:
        normalized_limits = cls._normalize_limits(limits)
        if not isinstance(metrics, dict):
            return ["metrics:missing"]
        violations: list[str] = []
        for key, (low, high) in RESOURCE_LIMIT_UNITS.items():
            if key not in normalized_limits:
                continue
            # Slot ownership is counted from active leases, never trusted from
            # telemetry. If a daemon advertises slots, it must still respect the cap.
            if key == "slots" and key not in metrics:
                continue
            candidates = LIMIT_METRIC_ALIASES.get(key, (key,))
            metric_key = next((name for name in candidates if name in metrics), None)
            if metric_key is None:
                violations.append(f"{key}:missing")
                continue
            value = metrics[metric_key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                violations.append(f"{key}:invalid")
                continue
            number = float(value)
            if not math.isfinite(number) or number < low:
                violations.append(f"{key}:invalid")
                continue
            if high is not None and number > high:
                violations.append(f"{key}:invalid")
                continue
            if number > normalized_limits[key]:
                violations.append(f"{key}:exceeded")
        return violations

    def _worker_project_ids(self, session: Session, worker_id: str) -> set[str]:
        rows = session.execute(
            select(Task.project_id)
            .join(ExecutionLease, ExecutionLease.task_id == Task.id)
            .where(ExecutionLease.worker_id == worker_id)
            .distinct()
        ).scalars().all()
        return set(rows)

    def _check_worker_visible(
        self,
        session: Session,
        actor: ActorContext,
        worker: Worker,
        project_id: str | None = None,
    ) -> None:
        if actor.actor_type == SUPREME:
            return
        if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
            return
        if project_id is not None:
            self._authorize(session, actor, "worker.discover", project_id)
            if project_id in self._worker_project_ids(session, worker.id):
                return
            self._deny(actor, "worker.discover", project_id, "worker not visible in project")
        memberships = set(
            session.execute(
                select(ProjectMembership.project_id).where(
                    ProjectMembership.actor_id == actor.actor_id
                )
            ).scalars().all()
        )
        if memberships & self._worker_project_ids(session, worker.id):
            return
        self._deny(actor, "worker.discover", None, "worker not visible to actor")

    def _record_handoff(
        self, session: Session, task: Task, actor: ActorContext, lease: ExecutionLease
    ) -> None:
        covered = select(LeaseHandoff.from_lease_id).where(
            LeaseHandoff.from_lease_id.isnot(None)
        )
        prior = session.execute(
            select(ExecutionLease)
            .where(
                ExecutionLease.task_id == task.id,
                ExecutionLease.status.in_(["revoked", "expired"]),
                ExecutionLease.lease_id.notin_(covered),
            )
            .order_by(ExecutionLease.epoch.desc())
        ).scalars().first()
        if prior is None:
            return
        raw = prior.revoked_reason or ""
        if raw and raw != "manual_revoke" and raw in HANDOFF_REASONS:
            handoff_reason, detail = raw, None
        else:
            handoff_reason, detail = "manual_revoke", (raw or None)
        row = LeaseHandoff(
            id=new_id("HOF"),
            project_id=task.project_id,
            task_id=task.id,
            revision_id=lease.revision_id,
            from_lease_id=prior.lease_id,
            from_attempt_id=prior.attempt_id,
            from_fencing_token=prior.fencing_token,
            to_lease_id=lease.lease_id,
            to_attempt_id=lease.attempt_id,
            to_fencing_token=lease.fencing_token,
            handoff_reason=handoff_reason,
            handoff_reason_detail=detail,
            reclaimed_at=prior.revoked_at,
            handed_off_at=now(),
            created_by=actor.actor_id,
        )
        session.add(row)
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="lease.handoff",
            object_type="lease_handoff",
            object_id=row.id,
            project_id=task.project_id,
            payload={
                "task_id": task.id,
                "from_lease_id": prior.lease_id,
                "from_fencing_token": prior.fencing_token,
                "to_lease_id": lease.lease_id,
                "to_fencing_token": lease.fencing_token,
                "handoff_reason": handoff_reason,
            },
        )
        self._task_event(
            session,
            task_id=task.id,
            event_type="lease.handoff.recorded",
            actor_id=actor.actor_id,
            payload={
                "handoff_id": row.id,
                "from_lease_id": prior.lease_id,
                "to_lease_id": lease.lease_id,
                "to_fencing_token": lease.fencing_token,
            },
        )

    def _reclaim_lease(
        self,
        session: Session,
        lease: ExecutionLease,
        *,
        status: str = "revoked",
        reason: str,
        reset_reason: str | None = None,
        audit_actor_type: str = "system",
        audit_actor_id: str = "system",
    ) -> None:
        task = session.get(Task, lease.task_id)
        attempt = session.get(ExecutionAttempt, lease.attempt_id)
        timestamp = now()
        reset_key = reason if reset_reason is None else reset_reason
        reset_task = (
            task is not None
            and reset_key in RECLAIM_TASK_RESET_REASONS
            and task.lifecycle_status == "running"
        )
        lease.status = status
        if status == "released":
            lease.released_at = timestamp
        else:
            lease.revoked_at = timestamp
            lease.revoked_reason = reason
        lease.version += 1
        if attempt is not None and attempt.status in {"pending", "running"}:
            evidence = dict(attempt.evidence or {})
            evidence.update(
                {
                    "interrupted": True,
                    "reclaim_reason": reason,
                    "reclaimed_at": timestamp,
                    "fencing_token": lease.fencing_token,
                }
            )
            attempt.status = "failed"
            attempt.finished_at = timestamp
            attempt.evidence = evidence
        if reset_task:
            task.lifecycle_status = "ready"
            task.execution_status = "pending"
            task.updated_at = timestamp
            task.version += 1
            self._task_event(
                session,
                task_id=task.id,
                event_type="lease.handoff_reclaimed",
                actor_id="system",
                payload={
                    "lease_id": lease.lease_id,
                    "attempt_id": lease.attempt_id,
                    "fencing_token": lease.fencing_token,
                    "reason": reason,
                },
            )
        if (
            task is not None
            and task.lifecycle_status == "ready"
            and reset_key in RECLAIM_TASK_RESET_REASONS
        ):
            self._requeue_after_reclaim(session, task, lease, reason)
        if status == "expired":
            self._audit(
                session,
                actor_type=audit_actor_type,
                actor_id=audit_actor_id,
                action="lease.expired",
                object_type="lease",
                object_id=lease.lease_id,
                project_id=task.project_id if task is not None else None,
                payload={"reason": "ttl"},
            )
        elif status == "released":
            self._audit(
                session,
                actor_type=audit_actor_type,
                actor_id=audit_actor_id,
                action="lease.released",
                object_type="lease",
                object_id=lease.lease_id,
                project_id=task.project_id if task is not None else None,
                payload={
                    "reason": reason,
                    "epoch": lease.epoch,
                    "fencing_token": lease.fencing_token,
                },
            )
        else:
            self._audit(
                session,
                actor_type=audit_actor_type,
                actor_id=audit_actor_id,
                action="lease.revoked",
                object_type="lease",
                object_id=lease.lease_id,
                project_id=task.project_id if task is not None else None,
                payload={"reason": reason},
            )
        self._audit(
            session,
            actor_type="system",
            actor_id="system",
            action="lease.handoff_reclaimed",
            object_type="lease",
            object_id=lease.lease_id,
            project_id=task.project_id if task is not None else None,
            payload={
                "task_id": lease.task_id,
                "attempt_id": lease.attempt_id,
                "fencing_token": lease.fencing_token,
                "reason": reason,
                "task_reset": reset_task,
            },
        )

    def _revoke_active_leases(
        self, session: Session, *, task_id: str | None = None,
        instance_id: str | None = None, reason: str,
    ) -> None:
        query = select(ExecutionLease).where(ExecutionLease.status == "active")
        if task_id is not None:
            query = query.where(ExecutionLease.task_id == task_id)
        if instance_id is not None:
            query = query.where(ExecutionLease.worker_instance_id == instance_id)
        leases = session.execute(query).scalars().all()
        for lease in leases:
            self._reclaim_lease(session, lease, reason=reason)

    def sweep_state(self) -> None:
        with self.database.session() as session, session.begin():
            self._sweep(session)

    def _sweep(self, session: Session) -> None:
        current = datetime.now(timezone.utc)
        instances = session.execute(
            select(WorkerInstance).where(
                WorkerInstance.status.in_(["starting", "online", "paused", "resource_exceeded"])
            )
        ).scalars().all()
        for instance in instances:
            last = self._parse_time(instance.last_heartbeat_at or instance.started_at)
            if last is not None and (current - last).total_seconds() > self.offline_seconds:
                instance.status = "offline"
                instance.stopped_at = now()
                instance.version += 1
                worker = session.get(Worker, instance.worker_id)
                if worker is not None:
                    remaining = session.execute(
                        select(WorkerInstance.instance_id).where(
                            WorkerInstance.worker_id == instance.worker_id,
                            WorkerInstance.instance_id != instance.instance_id,
                            WorkerInstance.status.in_(
                                ["starting", "online", "paused", "resource_exceeded"]
                            ),
                        )
                    ).first()
                    if remaining is None:
                        worker.status = "offline"
                        worker.version += 1
                self._audit(
                    session,
                    actor_type="system",
                    actor_id="system",
                    action="worker.instance.offline",
                    object_type="worker_instance",
                    object_id=instance.instance_id,
                    payload={
                        "reason": "heartbeat_timeout",
                        "last_heartbeat_at": instance.last_heartbeat_at,
                    },
                )
                self._revoke_active_leases(
                    session, instance_id=instance.instance_id, reason="worker_offline"
                )
        leases = session.execute(
            select(ExecutionLease).where(ExecutionLease.status == "active")
        ).scalars().all()
        for lease in leases:
            expires = self._parse_time(lease.expires_at)
            if expires is not None and expires <= current:
                self._reclaim_lease(session, lease, status="expired", reason="lease_expired")

    def _sweep_committed(self) -> None:
        with self.database.session() as session, session.begin():
            self._sweep(session)

    def _record_rejection(
        self,
        actor: ActorContext,
        action: str,
        object_type: str,
        object_id: str,
        code: str,
        project_id: str | None = None,
    ) -> None:
        with self.database.session() as session, session.begin():
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action=f"{action}.rejected",
                object_type=object_type,
                object_id=object_id,
                project_id=project_id,
                payload={"code": code},
            )

    def _current_instance_id(self, session: Session, worker_id: str) -> str | None:
        rows = session.execute(
            select(WorkerInstance).where(WorkerInstance.worker_id == worker_id)
        ).scalars().all()
        if not rows:
            return None
        current = max(rows, key=lambda item: (item.started_at or "", item.instance_id))
        return current.instance_id

    def _assert_not_superseded(self, session: Session, instance: WorkerInstance) -> None:
        current_id = self._current_instance_id(session, instance.worker_id)
        if current_id is not None and current_id != instance.instance_id:
            raise DomainError(
                "instance_superseded",
                "worker instance was replaced by a newer boot",
                409,
            )

    def _check_execution_owner(
        self, session: Session, actor: ActorContext, worker: Worker, project_id: str | None
    ) -> None:
        if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
            if actor.actor_type == WORKER:
                return
        self._deny(
            actor, "execution.owner", project_id, "execution facts require lease-owning worker"
        )

    def create_worker(
        self,
        actor: ActorContext,
        *,
        name: str,
        capabilities: list[str],
        resource_limits: dict,
        owner_actor_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        owner = owner_actor_id
        if actor.actor_type == WORKER and owner is None:
            owner = actor.actor_id
        if isinstance(resource_limits, dict) and "memory_mb" in resource_limits:
            resource_limits = dict(resource_limits)
            resource_limits.setdefault("cpu_percent", 100)
        try:
            normalized_limits = self._validate_limits(
                resource_limits, require_complete=True
            )
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.resource_limit", "worker", "pending", exc.code
            )
            raise
        payload = {
            "name": name,
            "capabilities": capabilities,
            "resource_limits": normalized_limits,
            "owner_actor_id": owner,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "worker.create")
            if owner is not None:
                owner_row = self._require(session, AgentIdentity, owner, "owner actor")
                if owner_row.actor_type != WORKER:
                    raise DomainError("invalid_worker_owner", "owner must be worker_service", 422)

            def action():
                worker = Worker(
                    id=new_id("WRK"),
                    name=name,
                    status="offline",
                    capabilities=capabilities,
                    resource_limits=normalized_limits,
                    owner_actor_id=owner,
                    registered_at=now(),
                    last_seen_at=None,
                    version=1,
                )
                session.add(worker)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="worker.registered",
                    object_type="worker",
                    object_id=worker.id,
                    payload={"name": name},
                )
                return {"worker": _worker(worker)}
            return self._idempotent(session, "worker.create", idempotency_key, payload, action)

    def list_workers(self, actor: ActorContext, project_id: str | None = None) -> list[dict]:
        with self.database.session() as session:
            if actor.actor_type == SUPREME:
                rows = session.execute(
                    select(Worker).order_by(Worker.registered_at)
                ).scalars().all()
            elif project_id is not None:
                self._authorize(session, actor, "worker.discover", project_id)
                worker_ids = session.execute(
                    select(ExecutionLease.worker_id)
                    .join(Task, Task.id == ExecutionLease.task_id)
                    .where(Task.project_id == project_id)
                    .distinct()
                ).scalars().all()
                rows = session.execute(
                    select(Worker)
                    .where(Worker.id.in_(worker_ids))
                    .order_by(Worker.registered_at)
                ).scalars().all()
            else:
                self._authorize(session, actor, "worker.list")
                if actor.actor_type == WORKER:
                    rows = session.execute(
                        select(Worker)
                        .where(Worker.owner_actor_id == actor.actor_id)
                        .order_by(Worker.registered_at)
                    ).scalars().all()
                else:
                    rows = session.execute(
                        select(Worker).order_by(Worker.registered_at)
                    ).scalars().all()
            return [_worker(row) for row in rows]

    def get_worker(
        self, actor: ActorContext, worker_id: str, project_id: str | None = None
    ) -> dict:
        with self.database.session() as session:
            worker = self._require(session, Worker, worker_id, "worker")
            self._check_worker_visible(session, actor, worker, project_id)
            return _worker(worker)

    def heartbeat(
        self,
        actor: ActorContext,
        worker_id: str,
        *,
        status: str,
        metrics: dict,
        idempotency_key: str | None,
    ) -> dict:
        raise DomainError(
            "worker_heartbeat_deprecated",
            "worker-level heartbeats are closed; use /worker-instances/{id}/heartbeats",
            409,
        )

    def list_heartbeats(self, actor: ActorContext, worker_id: str) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "worker.read")
            self._require(session, Worker, worker_id, "worker")
            rows = session.execute(
                select(WorkerHeartbeat)
                .where(WorkerHeartbeat.worker_id == worker_id)
                .order_by(WorkerHeartbeat.beat_at, WorkerHeartbeat.id)
            ).scalars().all()
            return [_heartbeat(row) for row in rows]

    def register_worker_instance(
        self,
        actor: ActorContext,
        worker_id: str,
        *,
        boot_id: str,
        capabilities: list[str],
        resource_limits: dict,
        idempotency_key: str | None,
    ) -> dict:
        try:
            normalized_limits = self._validate_limits(resource_limits)
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.instance.resource_limit", "worker", worker_id, exc.code
            )
            raise
        payload = {
            "worker_id": worker_id,
            "boot_id": boot_id,
            "capabilities": capabilities,
            "resource_limits": normalized_limits,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            worker = self._require(session, Worker, worker_id, "worker")
            self._authorize(session, actor, "worker.instance.create")
            self._check_worker_owner(session, actor, worker)

            def action():
                existing = session.execute(
                    select(WorkerInstance).where(
                        WorkerInstance.worker_id == worker_id,
                        WorkerInstance.boot_id == boot_id,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return {"instance": _instance(existing)}

                session.execute(
                    update(Worker)
                    .where(Worker.id == worker_id)
                    .values(version=Worker.version)
                )
                active_instances = session.execute(
                    select(WorkerInstance)
                    .where(
                        WorkerInstance.worker_id == worker_id,
                        WorkerInstance.status.in_(
                            ["starting", "online", "paused", "resource_exceeded"]
                        ),
                    )
                    .order_by(WorkerInstance.started_at)
                ).scalars().all()
                effective = self._effective_limits(worker.resource_limits, normalized_limits)
                worker_slots = self._normalize_limits(worker.resource_limits).get("slots")
                new_slots = int(effective.get("slots", 1))
                if worker_slots is not None and new_slots > worker_slots:
                    raise DomainError(
                        "resource_slot_exceeded",
                        "instance slots exceed the worker hard limit",
                        409,
                    )
                for old in active_instances:
                    old.status = "offline"
                    old.stopped_at = now()
                    old.version += 1
                    self._revoke_active_leases(
                        session, instance_id=old.instance_id, reason="new_boot"
                    )
                    self._audit(
                        session,
                        actor_type="system",
                        actor_id="system",
                        action="worker.instance.offline",
                        object_type="worker_instance",
                        object_id=old.instance_id,
                        payload={"reason": "new_boot", "boot_id": boot_id},
                    )
                instance = WorkerInstance(
                    instance_id=new_id("INS"),
                    worker_id=worker_id,
                    boot_id=boot_id,
                    status="online",
                    capabilities=capabilities,
                    resource_limits=effective,
                    last_metrics={},
                    started_at=now(),
                    last_heartbeat_at=now(),
                    stopped_at=None,
                    version=1,
                )
                session.add(instance)
                worker.status = "online"
                worker.last_seen_at = now()
                worker.version += 1
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="worker.instance.registered",
                    object_type="worker_instance",
                    object_id=instance.instance_id,
                    payload={
                        "worker_id": worker_id,
                        "boot_id": boot_id,
                        "effective_limits": effective,
                    },
                )
                session.flush()
                return {"instance": _instance(instance)}
            return self._idempotent(
                session, f"worker.instance:{worker_id}", idempotency_key, payload, action
            )

    def list_worker_instances(
        self, actor: ActorContext, worker_id: str, project_id: str | None = None
    ) -> list[dict]:
        with self.database.session() as session, session.begin():
            worker = self._require(session, Worker, worker_id, "worker")
            if actor.actor_type == SUPREME or actor.actor_type == WORKER:
                self._authorize(session, actor, "worker.instance.read")
                self._check_worker_owner(session, actor, worker)
            else:
                self._check_worker_visible(session, actor, worker, project_id)
            self._sweep(session)
            rows = session.execute(
                select(WorkerInstance)
                .where(WorkerInstance.worker_id == worker_id)
                .order_by(WorkerInstance.started_at)
            ).scalars().all()
            return [_instance(row) for row in rows]

    def get_worker_instance(
        self, actor: ActorContext, instance_id: str, project_id: str | None = None
    ) -> dict:
        with self.database.session() as session, session.begin():
            instance = self._require(session, WorkerInstance, instance_id, "worker instance")
            worker = self._require(session, Worker, instance.worker_id, "worker")
            if actor.actor_type == SUPREME or actor.actor_type == WORKER:
                self._authorize(session, actor, "worker.instance.read")
                self._check_worker_owner(session, actor, worker)
            else:
                self._check_worker_visible(session, actor, worker, project_id)
            self._sweep(session)
            return _instance(instance)

    def heartbeat_instance(
        self,
        actor: ActorContext,
        instance_id: str,
        *,
        status: str,
        metrics: dict,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "instance_id": instance_id,
            "status": status,
            "metrics": metrics,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                instance = self._require(session, WorkerInstance, instance_id, "worker instance")
                worker = self._require(session, Worker, instance.worker_id, "worker")
                self._authorize(session, actor, "worker.instance.heartbeat")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if instance.status in {"revoked", "offline"}:
                        raise DomainError("worker_offline", "worker instance is offline or revoked")
                    if instance.status == "paused":
                        raise DomainError("worker_paused", "worker instance is paused")
                    if instance.status == "resource_exceeded":
                        raise DomainError(
                            "resource_exceeded", "worker instance exceeded hard limits; resume required"
                        )
                    self._assert_not_superseded(session, instance)
                    limits = self._effective_limits(worker.resource_limits, instance.resource_limits)
                    violations = self._limit_violations(metrics, limits)
                    target = "resource_exceeded" if violations else status
                    expected_version = instance.version
                    expected_status = instance.status
                    beat = WorkerHeartbeat(
                        id=new_id("HBT"),
                        worker_id=worker.id,
                        instance_id=instance_id,
                        status=target,
                        metrics=metrics,
                        beat_at=now(),
                        idempotency_key=idempotency_key or "",
                        created_at=now(),
                    )
                    session.add(beat)
                    result = session.execute(
                        update(WorkerInstance)
                        .where(
                            WorkerInstance.instance_id == instance_id,
                            WorkerInstance.version == expected_version,
                            WorkerInstance.status == expected_status,
                        )
                        .values(
                            status=target,
                            last_metrics=metrics,
                            last_heartbeat_at=beat.beat_at,
                            version=expected_version + 1,
                        )
                    )
                    if result.rowcount != 1:
                        raise DomainError(
                            "instance_state_conflict",
                            "instance state changed before heartbeat write",
                            409,
                        )
                    session.refresh(instance)
                    worker.status = "paused" if violations else "online"
                    worker.last_seen_at = beat.beat_at
                    worker.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="worker.instance.heartbeat",
                        object_type="worker_instance",
                        object_id=instance_id,
                        payload={"status": target, "violations": violations},
                    )
                    if violations:
                        self._revoke_active_leases(
                            session, instance_id=instance_id, reason="resource_exceeded"
                        )
                    session.flush()
                    return {
                        "worker": _worker(worker),
                        "instance": _instance(instance),
                        "heartbeat": _heartbeat(beat),
                    }
                return self._idempotent(
                    session, f"worker.instance.heartbeat:{instance_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.instance.heartbeat", "worker_instance", instance_id, exc.code
            )
            raise

    def _set_instance_status(
        self,
        actor: ActorContext,
        instance_id: str,
        target: str,
        *,
        idempotency_key: str | None,
    ) -> dict:
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                instance = self._require(session, WorkerInstance, instance_id, "worker instance")
                worker = self._require(session, Worker, instance.worker_id, "worker")
                self._authorize(session, actor, "worker.instance.pause")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if target == "online" and instance.status not in {
                        "paused", "resource_exceeded", "offline"
                    }:
                        raise DomainError("invalid_instance_transition", "cannot resume this instance")
                    if target == "online":
                        self._assert_not_superseded(session, instance)
                    expected_version = instance.version
                    expected_status = instance.status
                    timestamp = now()
                    result = session.execute(
                        update(WorkerInstance)
                        .where(
                            WorkerInstance.instance_id == instance_id,
                            WorkerInstance.version == expected_version,
                            WorkerInstance.status == expected_status,
                        )
                        .values(
                            status=target,
                            stopped_at=(
                                timestamp
                                if target == "offline"
                                else None if target == "online" else instance.stopped_at
                            ),
                            last_heartbeat_at=(
                                timestamp if target == "online" else instance.last_heartbeat_at
                            ),
                            version=expected_version + 1,
                        )
                    )
                    if result.rowcount != 1:
                        raise DomainError(
                            "instance_state_conflict",
                            "instance state changed before status write",
                            409,
                        )
                    session.refresh(instance)
                    worker.status = target
                    worker.version += 1
                    if target in {"paused", "offline"}:
                        self._revoke_active_leases(
                            session, instance_id=instance_id, reason=f"worker_{target}"
                        )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action=f"worker.instance.{target}",
                        object_type="worker_instance",
                        object_id=instance_id,
                        payload={"status": target},
                    )
                    session.flush()
                    return {"worker": _worker(worker), "instance": _instance(instance)}

                return self._idempotent(
                    session,
                    f"worker.instance.status:{instance_id}",
                    idempotency_key,
                    {"target": target},
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.instance.status", "worker_instance", instance_id, exc.code
            )
            raise

    def pause_worker_instance(self, actor: ActorContext, instance_id: str, *, idempotency_key: str | None):
        return self._set_instance_status(actor, instance_id, "paused", idempotency_key=idempotency_key)

    def resume_worker_instance(self, actor: ActorContext, instance_id: str, *, idempotency_key: str | None):
        return self._set_instance_status(actor, instance_id, "online", idempotency_key=idempotency_key)

    def offline_worker_instance(self, actor: ActorContext, instance_id: str, *, idempotency_key: str | None):
        return self._set_instance_status(actor, instance_id, "offline", idempotency_key=idempotency_key)

    def _active_lease(
        self, session: Session, lease_id: str, epoch: int
    ) -> ExecutionLease:
        lease = self._require(session, ExecutionLease, lease_id, "lease")
        if lease.epoch != epoch:
            raise DomainError("stale_epoch", "lease epoch is stale")
        if lease.status == "revoked":
            raise DomainError("lease_revoked", "lease has been revoked")
        if lease.status != "active":
            raise DomainError("lease_expired", "lease is not active")
        expires = self._parse_time(lease.expires_at)
        if expires is not None and expires <= datetime.now(timezone.utc):
            raise DomainError("lease_expired", "lease has expired")
        return lease

    def acquire_lease(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        worker_id: str,
        worker_instance_id: str,
        revision_id: str,
        ttl_seconds: int | None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "worker_id": worker_id,
            "worker_instance_id": worker_instance_id,
            "revision_id": revision_id,
            "ttl_seconds": ttl_seconds,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "lease.acquire", task_probe.project_id)
                session.execute(
                    update(Task)
                    .where(Task.id == task_id)
                    .values(updated_at=Task.updated_at)
                )

                def action():
                    return self._acquire_lease_locked(
                        session,
                        actor,
                        task_id,
                        worker_id=worker_id,
                        worker_instance_id=worker_instance_id,
                        revision_id=revision_id,
                        ttl_seconds=ttl_seconds,
                        idempotency_key=idempotency_key,
                    )
                return self._idempotent(
                    session, f"lease.acquire:{task_id}", idempotency_key, payload, action
                )
        except IntegrityError as exc:
            raise DomainError("lease_conflict", "concurrent lease acquisition") from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError("lease_conflict", "concurrent lease acquisition") from exc
            raise
        except DomainError as exc:
            self._record_rejection(actor, "lease.acquire", "task", task_id, exc.code)
            raise

    def _acquire_lease_locked(
        self,
        session: Session,
        actor: ActorContext,
        task_id: str,
        *,
        worker_id: str,
        worker_instance_id: str,
        revision_id: str,
        ttl_seconds: int | None,
        idempotency_key: str | None,
    ) -> dict:
        task = self._require(session, Task, task_id, "task")
        revision = self._require(session, TaskRevision, revision_id, "revision")
        worker = self._require(session, Worker, worker_id, "worker")
        instance = self._require(session, WorkerInstance, worker_instance_id, "worker instance")
        self._check_worker_owner(session, actor, worker)
        if instance.worker_id != worker.id or instance.status != "online":
            raise DomainError("worker_offline", "worker instance is not online")
        self._assert_not_superseded(session, instance)
        if revision.task_id != task_id or revision_id != task.current_revision_id:
            raise DomainError("revision_mismatch", "lease must target current revision")
        if task.lifecycle_status not in {"ready", "running"}:
            raise DomainError("invalid_lease", "task is not ready for a lease")
        active = session.execute(
            select(ExecutionLease).where(
                ExecutionLease.task_id == task_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()
        if active is not None:
            raise DomainError("lease_conflict", "task already has an active lease")
        active_instance = session.execute(
            select(ExecutionLease).where(
                ExecutionLease.worker_instance_id == worker_instance_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()
        if active_instance is not None:
            raise DomainError("lease_conflict", "instance already has an active lease")
        limits = self._effective_limits(worker.resource_limits, instance.resource_limits)
        if set(RESOURCE_LIMIT_UNITS) - set(limits):
            raise DomainError("resource_exceeded", "worker resource configuration is incomplete")
        occupied = session.execute(
            select(func.count()).select_from(ExecutionLease).where(
                ExecutionLease.worker_id == worker_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one()
        if limits["slots"] < 1 or occupied >= worker.resource_limits["slots"]:
            raise DomainError("resource_slot_exceeded", "no authorized execution slot available")
        if self._limit_violations(instance.last_metrics, limits):
            raise DomainError("resource_exceeded", "latest host metrics do not permit admission")
        epoch = session.execute(
            select(func.max(ExecutionLease.epoch)).where(
                ExecutionLease.task_id == task_id
            )
        ).scalar() or 0
        epoch += 1
        attempt_no = session.execute(
            select(func.max(ExecutionAttempt.attempt_no)).where(
                ExecutionAttempt.task_id == task_id
            )
        ).scalar() or 0
        attempt_id = new_id("ATT")
        lease_id = new_id("LSE")
        attempt = ExecutionAttempt(
            id=attempt_id,
            task_id=task_id,
            revision_id=revision_id,
            worker_id=worker_id,
            agent_id=actor.actor_id,
            lease_id=lease_id,
            worker_instance_id=worker_instance_id,
            lease_epoch=epoch,
            fencing_token=epoch,
            status="pending",
            attempt_no=attempt_no + 1,
            started_at=None,
            finished_at=None,
            evidence={},
            idempotency_key=idempotency_key or "",
            created_at=now(),
        )
        session.add(attempt)
        session.flush()
        ttl = int(ttl_seconds or self.lease_ttl_seconds)
        expires = datetime.now(timezone.utc) + timedelta(seconds=ttl)
        lease = ExecutionLease(
            lease_id=lease_id,
            task_id=task_id,
            revision_id=revision_id,
            attempt_id=attempt_id,
            worker_id=worker_id,
            worker_instance_id=worker_instance_id,
            epoch=epoch,
            fencing_token=epoch,
            status="active",
            acquired_at=now(),
            renewed_at=None,
            expires_at=expires.isoformat(),
            released_at=None,
            revoked_at=None,
            revoked_reason=None,
            created_by=actor.actor_id,
            version=1,
        )
        session.add(lease)
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="lease.acquired",
            object_type="lease",
            object_id=lease_id,
            project_id=task.project_id,
            payload={"task_id": task_id, "epoch": epoch, "fencing_token": epoch, "instance_id": worker_instance_id},
        )
        session.flush()
        self._record_handoff(session, task, actor, lease)
        return {"attempt": _attempt(attempt), "lease": _lease(lease)}

    def renew_lease(
        self,
        actor: ActorContext,
        lease_id: str,
        *,
        epoch: int,
        ttl_seconds: int | None,
        idempotency_key: str | None,
        fencing_token: int | None = None,
    ) -> dict:
        payload = {"lease_id": lease_id, "epoch": epoch, "fencing_token": fencing_token, "ttl_seconds": ttl_seconds, "actor_id": actor.actor_id}
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                lease = self._require(session, ExecutionLease, lease_id, "lease")
                worker = self._require(session, Worker, lease.worker_id, "worker")
                self._authorize(session, actor, "lease.renew")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if fencing_token is not None and fencing_token != epoch:
                        raise DomainError("validation_error", "fencing_token must equal epoch", 422)
                    current = self._active_lease(session, lease_id, epoch)
                    instance = self._require(
                        session, WorkerInstance, current.worker_instance_id, "worker instance"
                    )
                    if instance.status != "online":
                        raise DomainError("worker_offline", "lease instance is not online")
                    self._assert_not_superseded(session, instance)
                    ttl = int(ttl_seconds or self.lease_ttl_seconds)
                    current.expires_at = (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()
                    current.renewed_at = now()
                    current.version += 1
                    self._audit(
                        session, actor_type=actor.actor_type, actor_id=actor.actor_id,
                        action="lease.renewed", object_type="lease", object_id=lease_id,
                        payload={"epoch": epoch, "expires_at": current.expires_at},
                    )
                    session.flush()
                    return {"lease": _lease(current)}
                return self._idempotent(session, f"lease.renew:{lease_id}", idempotency_key, payload, action)
        except DomainError as exc:
            self._record_rejection(actor, "lease.renew", "lease", lease_id, exc.code)
            raise

    def release_lease(
        self, actor: ActorContext, lease_id: str, *, epoch: int, idempotency_key: str | None,
        fencing_token: int | None = None,
    ) -> dict:
        payload = {"lease_id": lease_id, "epoch": epoch, "fencing_token": fencing_token, "actor_id": actor.actor_id}
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                lease = self._require(session, ExecutionLease, lease_id, "lease")
                worker = self._require(session, Worker, lease.worker_id, "worker")
                self._authorize(session, actor, "lease.release")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if fencing_token is not None and fencing_token != epoch:
                        raise DomainError("validation_error", "fencing_token must equal epoch", 422)
                    current = self._active_lease(session, lease_id, epoch)
                    instance = self._require(
                        session, WorkerInstance, current.worker_instance_id, "worker instance"
                    )
                    if instance.status != "online":
                        raise DomainError("worker_offline", "lease instance is not online")
                    self._assert_not_superseded(session, instance)
                    self._reclaim_lease(
                        session,
                        current,
                        status="released",
                        reason="voluntary_release",
                        audit_actor_type=actor.actor_type,
                        audit_actor_id=actor.actor_id,
                    )
                    session.flush()
                    return {"lease": _lease(current)}
                return self._idempotent(session, f"lease.release:{lease_id}", idempotency_key, payload, action)
        except DomainError as exc:
            self._record_rejection(actor, "lease.release", "lease", lease_id, exc.code)
            raise

    def revoke_lease(
        self, actor: ActorContext, lease_id: str, *, reason: str, idempotency_key: str | None
    ) -> dict:
        payload = {"lease_id": lease_id, "reason": reason, "actor_id": actor.actor_id}
        with self.database.session() as session, session.begin():
            lease = self._require(session, ExecutionLease, lease_id, "lease")
            task = self._require(session, Task, lease.task_id, "task")
            self._authorize(session, actor, "lease.revoke", task.project_id)
            def action():
                if lease.status == "active":
                    self._reclaim_lease(
                        session,
                        lease,
                        reason=reason,
                        reset_reason="manual_revoke",
                        audit_actor_type=actor.actor_type,
                        audit_actor_id=actor.actor_id,
                    )
                else:
                    lease.status = "revoked"
                    lease.revoked_at = now()
                    lease.revoked_reason = reason
                    lease.version += 1
                    self._audit(
                        session, actor_type=actor.actor_type, actor_id=actor.actor_id,
                        action="lease.revoked", object_type="lease", object_id=lease_id,
                        project_id=task.project_id, payload={"reason": reason},
                    )
                session.flush()
                return {"lease": _lease(lease)}
            return self._idempotent(session, f"lease.revoke:{lease_id}", idempotency_key, payload, action)

    def get_lease(self, actor: ActorContext, lease_id: str) -> dict:
        with self.database.session() as session:
            lease = self._require(session, ExecutionLease, lease_id, "lease")
            task = self._require(session, Task, lease.task_id, "task")
            self._authorize(session, actor, "lease.read", task.project_id)
            return _lease(lease)

    def list_lease_handoffs(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "lease.handoff.read", task.project_id)
            rows = session.execute(
                select(LeaseHandoff)
                .where(LeaseHandoff.task_id == task_id)
                .order_by(LeaseHandoff.handed_off_at, LeaseHandoff.id)
            ).scalars().all()
            return {"items": [_handoff(row) for row in rows]}

    def get_lease_handoff(self, actor: ActorContext, handoff_id: str) -> dict:
        with self.database.session() as session:
            row = session.get(LeaseHandoff, handoff_id)
            if row is None:
                raise DomainError("not_found", "lease handoff not found", 404)
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == row.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    raise DomainError("not_found", "lease handoff not found", 404)
            return _handoff(row)

    def execution_handoff_state(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "lease.handoff.read", task.project_id)
            active = session.execute(
                select(ExecutionLease).where(
                    ExecutionLease.task_id == task_id,
                    ExecutionLease.status == "active",
                )
            ).scalar_one_or_none()
            latest = session.execute(
                select(ExecutionLease)
                .where(ExecutionLease.task_id == task_id)
                .order_by(ExecutionLease.epoch.desc())
            ).scalars().first()
            last_reclaimed = session.execute(
                select(ExecutionLease)
                .where(
                    ExecutionLease.task_id == task_id,
                    ExecutionLease.status.in_(["revoked", "expired"]),
                )
                .order_by(ExecutionLease.revoked_at.desc(), ExecutionLease.epoch.desc())
            ).scalars().first()
            last_handoff = session.execute(
                select(LeaseHandoff)
                .where(LeaseHandoff.task_id == task_id)
                .order_by(LeaseHandoff.handed_off_at.desc(), LeaseHandoff.id.desc())
            ).scalars().first()
            admission = session.execute(
                select(AdmissionDecision)
                .where(
                    AdmissionDecision.task_id == task_id,
                    AdmissionDecision.revision_id == task.current_revision_id,
                    AdmissionDecision.decision == "admitted",
                )
                .order_by(AdmissionDecision.created_at.desc())
            ).scalars().first()
            subprd = session.execute(
                select(SubPrdAdmission).where(
                    SubPrdAdmission.task_id == task_id,
                    SubPrdAdmission.revision_id == task.current_revision_id,
                )
            ).scalars().first()
            relay_ready = (
                active is None
                and task.lifecycle_status in {"ready", "running"}
                and admission is not None
                and subprd is not None
            )
            if active is not None:
                waiting_reason = "active_lease"
            elif task.lifecycle_status == "blocked":
                waiting_reason = "blocked"
            elif task.lifecycle_status not in {"ready", "running"}:
                waiting_reason = "lifecycle_not_ready"
            elif not relay_ready:
                waiting_reason = "admission_missing"
            else:
                waiting_reason = None
            return {
                "task_id": task.id,
                "project_id": task.project_id,
                "revision_id": task.current_revision_id,
                "revision_no": task.current_revision_no,
                "lifecycle_status": task.lifecycle_status,
                "execution_status": task.execution_status,
                "waiting_reason": waiting_reason,
                "relay_ready": relay_ready,
                "active_lease_id": active.lease_id if active is not None else None,
                "latest_fencing_token": latest.fencing_token if latest is not None else None,
                "last_recovered_lease_id": (
                    last_reclaimed.lease_id if last_reclaimed is not None else None
                ),
                "last_handoff_id": last_handoff.id if last_handoff is not None else None,
            }

    @staticmethod
    def _queue_entry(row: WorkerPoolQueue) -> dict:
        return {
            "entry_id": row.id,
            "project_id": row.project_id,
            "task_id": row.task_id,
            "revision_id": row.revision_id,
            "revision_no": row.revision_no,
            "priority": row.priority,
            "status": row.status,
            "enqueued_at": row.enqueued_at,
            "claimed_lease_id": row.claimed_lease_id,
            "claimed_by_worker_id": row.claimed_by_worker_id,
            "cancel_reason": row.cancel_reason,
            "requeue_count": row.requeue_count,
            "last_requeue_reason": row.last_requeue_reason,
            "last_requeue_at": row.last_requeue_at,
            "created_by": row.created_by,
        }

    def _instance_fresh(self, instance: WorkerInstance) -> bool:
        parsed = self._parse_time(instance.last_heartbeat_at)
        if parsed is None:
            return False
        elapsed = (datetime.now(timezone.utc) - parsed).total_seconds()
        return elapsed <= getattr(self, "offline_seconds", 15.0)

    def enqueue_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        priority: str | None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "priority": priority,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "worker.queue.manage", task.project_id)

                def action():
                    refreshed = self._require(session, Task, task_id, "task")
                    if expected_revision_no != refreshed.current_revision_no:
                        raise DomainError("stale_revision", "expected revision is stale")
                    if (
                        refreshed.lifecycle_status != "ready"
                        or refreshed.execution_status != "pending"
                    ):
                        raise DomainError("task_not_queueable", "task is not queueable")
                    active = session.execute(
                        select(ExecutionLease).where(
                            ExecutionLease.task_id == task_id,
                            ExecutionLease.status == "active",
                        )
                    ).scalar_one_or_none()
                    if active is not None:
                        raise DomainError("active_lease_exists", "task already has an active lease")
                    admission = session.execute(
                        select(AdmissionDecision).where(
                            AdmissionDecision.task_id == task_id,
                            AdmissionDecision.revision_id == refreshed.current_revision_id,
                            AdmissionDecision.decision == "admitted",
                        )
                    ).scalars().first()
                    subprd = session.execute(
                        select(SubPrdAdmission).where(
                            SubPrdAdmission.task_id == task_id,
                            SubPrdAdmission.revision_id == refreshed.current_revision_id,
                        )
                    ).scalars().first()
                    if admission is None or subprd is None:
                        raise DomainError("dispatch_not_ready", "admission or sub-PRD is not ready")
                    chosen = priority or refreshed.priority
                    if chosen not in QUEUE_PRIORITIES:
                        raise DomainError("invalid_queue_priority", "priority must be P0-P3", 422)
                    duplicate = session.execute(
                        select(WorkerPoolQueue).where(
                            WorkerPoolQueue.task_id == task_id,
                            WorkerPoolQueue.status == "queued",
                        )
                    ).scalar_one_or_none()
                    if duplicate is not None:
                        raise DomainError("duplicate_queue_entry", "task already has a queued entry")
                    row = WorkerPoolQueue(
                        id=new_id("WPQ"),
                        project_id=refreshed.project_id,
                        task_id=task_id,
                        revision_id=refreshed.current_revision_id,
                        revision_no=refreshed.current_revision_no,
                        priority=chosen,
                        status="queued",
                        enqueued_at=now(),
                        claimed_lease_id=None,
                        claimed_by_worker_id=None,
                        cancel_reason=None,
                        requeue_count=0,
                        last_requeue_reason=None,
                        last_requeue_at=None,
                        created_by=actor.actor_id,
                        version=1,
                    )
                    session.add(row)
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="worker.pool.enqueued",
                        object_type="worker_pool_queue",
                        object_id=row.id,
                        project_id=refreshed.project_id,
                        payload={"task_id": task_id, "priority": chosen},
                    )
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="worker.pool.enqueued",
                        actor_id=actor.actor_id,
                        payload={"entry_id": row.id, "priority": chosen},
                    )
                    session.flush()
                    return {"entry": self._queue_entry(row)}

                return self._idempotent(
                    session,
                    f"worker.pool.enqueue:{task.project_id}:{actor.actor_id}:{task_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(actor, "worker.queue.manage", "task", task_id, exc.code)
            raise

    def cancel_queue_entry(
        self, actor: ActorContext, entry_id: str, *, idempotency_key: str | None = None
    ) -> dict:
        with self.database.session() as session, session.begin():
            row = session.get(WorkerPoolQueue, entry_id)
            if row is None:
                raise DomainError("not_found", "queue entry not found", 404)
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == row.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    raise DomainError("not_found", "queue entry not found", 404)
            self._authorize(session, actor, "worker.queue.manage", row.project_id)
            if row.status != "queued":
                raise DomainError("entry_not_cancellable", "queue entry is not queued")
            row.status = "cancelled"
            row.cancel_reason = "manual_cancel"
            row.version += 1
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="worker.pool.cancelled",
                object_type="worker_pool_queue",
                object_id=row.id,
                project_id=row.project_id,
                payload={"task_id": row.task_id, "reason": "manual_cancel"},
            )
            self._task_event(
                session,
                task_id=row.task_id,
                event_type="worker.pool.cancelled",
                actor_id=actor.actor_id,
                payload={"entry_id": row.id, "reason": "manual_cancel"},
            )
            session.flush()
            return {"entry": self._queue_entry(row)}

    def worker_pool_view(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "worker.discover", project_id)
            worker_ids = session.execute(
                select(ExecutionLease.worker_id)
                .join(Task, Task.id == ExecutionLease.task_id)
                .where(Task.project_id == project_id)
                .distinct()
            ).scalars().all()
            items = []
            for worker_id in worker_ids:
                worker = session.get(Worker, worker_id)
                if worker is None:
                    continue
                occupied = session.execute(
                    select(func.count()).select_from(ExecutionLease).where(
                        ExecutionLease.worker_id == worker_id,
                        ExecutionLease.status == "active",
                    )
                ).scalar_one()
                instances = session.execute(
                    select(WorkerInstance).where(WorkerInstance.worker_id == worker_id)
                ).scalars().all()
                payload_instances = []
                online_slots = []
                saw_paused = False
                saw_exceeded = False
                for instance in instances:
                    fresh = self._instance_fresh(instance)
                    if instance.status == "paused":
                        saw_paused = True
                    if instance.status == "resource_exceeded":
                        saw_exceeded = True
                    effective = None
                    try:
                        effective = self._effective_limits(
                            worker.resource_limits, instance.resource_limits
                        )
                    except DomainError:
                        effective = None
                    payload_instances.append(
                        {
                            "instance_id": instance.instance_id,
                            "status": instance.status,
                            "online": instance.status == "online" and fresh,
                            "paused": instance.status == "paused",
                            "resource_exceeded": instance.status == "resource_exceeded",
                            "last_heartbeat_at": instance.last_heartbeat_at,
                            "effective_limits": effective,
                        }
                    )
                    if (
                        instance.status == "online"
                        and fresh
                        and effective is not None
                        and set(RESOURCE_LIMIT_UNITS) <= set(effective)
                        and not self._limit_violations(instance.last_metrics, effective)
                    ):
                        online_slots.append(effective)
                slots_total = worker.resource_limits.get("slots", 0)
                slots_remaining = max(0, slots_total - occupied)
                eligible = False
                unavailable_reason = None
                if not online_slots:
                    if saw_paused:
                        unavailable_reason = "worker_paused"
                    elif saw_exceeded:
                        unavailable_reason = "worker_resource_limit_exceeded"
                    else:
                        unavailable_reason = "worker_offline"
                elif slots_remaining <= 0:
                    unavailable_reason = "slot_exhausted"
                else:
                    eligible = True
                items.append(
                    {
                        "worker_id": worker.id,
                        "name": worker.name,
                        "status": worker.status,
                        "owner_actor_id": worker.owner_actor_id,
                        "capabilities": worker.capabilities,
                        "resource_limits": worker.resource_limits,
                        "active_leases": occupied,
                        "slots_total": slots_total,
                        "slots_remaining": slots_remaining,
                        "instances": payload_instances,
                        "eligible": eligible,
                        "unavailable_reason": unavailable_reason,
                    }
                )
            return {"items": items}

    def worker_queue_view(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "worker.discover", project_id)
            rows = session.execute(
                select(WorkerPoolQueue)
                .where(
                    WorkerPoolQueue.project_id == project_id,
                    WorkerPoolQueue.status == "queued",
                )
                .order_by(
                    WorkerPoolQueue.priority,
                    WorkerPoolQueue.enqueued_at,
                    WorkerPoolQueue.id,
                )
            ).scalars().all()
            return {"items": [self._queue_entry(row) for row in rows]}

    def _require_project_worker(self, session: Session, actor: ActorContext, project_id: str) -> None:
        if actor.actor_type == SUPREME:
            return
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None or membership.project_role != "worker_service":
            self._deny(
                actor, "worker.pool.claim", project_id, "worker must be a project worker member"
            )

    def claim_next(
        self,
        actor: ActorContext,
        instance_id: str,
        *,
        project_id: str,
        ttl_seconds: int | None,
        max_candidates: int | None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "instance_id": instance_id,
            "project_id": project_id,
            "ttl_seconds": ttl_seconds,
            "max_candidates": max_candidates,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                instance = self._require(session, WorkerInstance, instance_id, "worker instance")
                self._require(session, Project, project_id, "project")
                self._authorize(session, actor, "worker.pool.claim", project_id)
                worker = self._require(session, Worker, instance.worker_id, "worker")
                self._check_worker_owner(session, actor, worker)
                self._require_project_worker(session, actor, project_id)
                session.execute(
                    update(Worker)
                    .where(Worker.id == worker.id)
                    .values(version=Worker.version)
                )

                def action():
                    self._assert_not_superseded(session, instance)
                    if instance.status == "paused":
                        raise DomainError("worker_paused", "worker instance is paused")
                    if instance.status == "resource_exceeded":
                        raise DomainError(
                            "worker_resource_limit_exceeded", "worker instance is over limits"
                        )
                    if instance.status != "online" or not self._instance_fresh(instance):
                        raise DomainError("worker_unavailable", "worker instance is unavailable")
                    limits = self._effective_limits(
                        worker.resource_limits, instance.resource_limits
                    )
                    if not set(RESOURCE_LIMIT_UNITS) <= set(limits):
                        raise DomainError(
                            "worker_resource_limit_exceeded",
                            "worker resource configuration is incomplete",
                        )
                    if self._limit_violations(instance.last_metrics, limits):
                        raise DomainError(
                            "worker_resource_limit_exceeded",
                            "latest host metrics do not permit admission",
                        )
                    occupied = session.execute(
                        select(func.count()).select_from(ExecutionLease).where(
                            ExecutionLease.worker_id == worker.id,
                            ExecutionLease.status == "active",
                        )
                    ).scalar_one()
                    if limits["slots"] < 1 or occupied >= worker.resource_limits["slots"]:
                        raise DomainError("resource_slot_exceeded", "no execution slot available")
                    rows = session.execute(
                        select(WorkerPoolQueue)
                        .where(
                            WorkerPoolQueue.project_id == project_id,
                            WorkerPoolQueue.status == "queued",
                        )
                        .order_by(
                            WorkerPoolQueue.priority,
                            WorkerPoolQueue.enqueued_at,
                            WorkerPoolQueue.id,
                        )
                        .limit(max_candidates or 5)
                    ).scalars().all()
                    for row in rows:
                        task = session.get(Task, row.task_id)
                        if task is None or task.lifecycle_status != "ready":
                            continue
                        if task.current_revision_id != row.revision_id:
                            continue
                        try:
                            bundle = self._acquire_lease_locked(
                                session,
                                actor,
                                row.task_id,
                                worker_id=worker.id,
                                worker_instance_id=instance_id,
                                revision_id=row.revision_id,
                                ttl_seconds=ttl_seconds,
                                idempotency_key=f"{idempotency_key or 'queue'}:{row.id}",
                            )
                        except DomainError as exc:
                            if exc.code in QUEUE_SKIP_CODES:
                                continue
                            raise
                        row.status = "claimed"
                        row.claimed_lease_id = bundle["lease"]["lease_id"]
                        row.claimed_by_worker_id = worker.id
                        row.version += 1
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="worker.pool.claimed",
                            object_type="worker_pool_queue",
                            object_id=row.id,
                            project_id=project_id,
                            payload={
                                "task_id": row.task_id,
                                "lease_id": row.claimed_lease_id,
                                "fencing_token": bundle["lease"]["fencing_token"],
                            },
                        )
                        self._task_event(
                            session,
                            task_id=row.task_id,
                            event_type="worker.pool.claimed",
                            actor_id=actor.actor_id,
                            payload={
                                "entry_id": row.id,
                                "lease_id": row.claimed_lease_id,
                            },
                        )
                        session.flush()
                        return {
                            "claimed": {
                                "lease": bundle["lease"],
                                "attempt": bundle["attempt"],
                                "entry": self._queue_entry(row),
                            },
                            "reason": None,
                        }
                    return {"claimed": None, "reason": "empty"}

                return self._idempotent(
                    session,
                    f"worker.pool.claim:{project_id}:{worker.id}:{instance_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except IntegrityError as exc:
            raise DomainError("lease_conflict", "concurrent queue claim") from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError("lease_conflict", "concurrent queue claim") from exc
            raise
        except DomainError as exc:
            self._record_rejection(actor, "worker.pool.claim", "worker_instance", instance_id, exc.code)
            raise

    def _cancel_queued_for_task(
        self, session: Session, task: Task, *, reason: str, actor_id: str
    ) -> None:
        rows = session.execute(
            select(WorkerPoolQueue).where(
                WorkerPoolQueue.task_id == task.id,
                WorkerPoolQueue.status == "queued",
            )
        ).scalars().all()
        for row in rows:
            row.status = "cancelled"
            row.cancel_reason = reason
            row.version += 1
            self._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="worker.pool.cancelled",
                object_type="worker_pool_queue",
                object_id=row.id,
                project_id=task.project_id,
                payload={"task_id": task.id, "reason": reason},
            )
            self._task_event(
                session,
                task_id=task.id,
                event_type="worker.pool.cancelled",
                actor_id=actor_id,
                payload={"entry_id": row.id, "reason": reason},
            )

    def _requeue_after_reclaim(
        self, session: Session, task: Task, lease: ExecutionLease, reason: str
    ) -> None:
        prior = session.execute(
            select(WorkerPoolQueue)
            .where(
                WorkerPoolQueue.task_id == task.id,
                WorkerPoolQueue.status == "claimed",
                WorkerPoolQueue.claimed_lease_id == lease.lease_id,
            )
            .order_by(WorkerPoolQueue.version.desc())
        ).scalars().first()
        if prior is None:
            return
        existing = session.execute(
            select(WorkerPoolQueue.id).where(
                WorkerPoolQueue.task_id == task.id,
                WorkerPoolQueue.status == "queued",
            )
        ).first()
        if existing is not None:
            return
        row = WorkerPoolQueue(
            id=new_id("WPQ"),
            project_id=task.project_id,
            task_id=task.id,
            revision_id=task.current_revision_id,
            revision_no=task.current_revision_no,
            priority=prior.priority,
            status="queued",
            enqueued_at=prior.enqueued_at,
            claimed_lease_id=None,
            claimed_by_worker_id=None,
            cancel_reason=None,
            requeue_count=prior.requeue_count + 1,
            last_requeue_reason=reason,
            last_requeue_at=now(),
            created_by=lease.created_by,
            version=1,
        )
        session.add(row)
        self._audit(
            session,
            actor_type="system",
            actor_id="system",
            action="worker.pool.requeued",
            object_type="worker_pool_queue",
            object_id=row.id,
            project_id=task.project_id,
            payload={
                "task_id": task.id,
                "reason": reason,
                "requeue_count": row.requeue_count,
            },
        )
        self._task_event(
            session,
            task_id=task.id,
            event_type="worker.pool.requeued",
            actor_id="system",
            payload={"entry_id": row.id, "reason": reason},
        )

    def _new_revision(
        self,
        session: Session,
        actor: ActorContext,
        task: Task,
        *,
        expected_revision_no: int,
        title: str,
        goal: str,
        priority: str,
        difficulty: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        idempotency_key: str | None,
    ) -> dict:
        if task.current_revision_no != expected_revision_no:
            raise DomainError("revision_conflict", "current revision changed before this request")
        self._revoke_active_leases(
            session, task_id=task.id, reason="revision_superseded"
        )
        new_no = expected_revision_no + 1
        revision = TaskRevision(
            id=new_id("REV"),
            task_id=task.id,
            revision_no=new_no,
            title=title,
            goal=goal,
            constraints=constraints,
            acceptance_criteria=acceptance_criteria,
            created_by=actor.actor_id,
            created_at=now(),
            content_hash=content_hash(
                {
                    "title": title,
                    "goal": goal,
                    "constraints": constraints,
                    "acceptance_criteria": acceptance_criteria,
                    "priority": priority,
                    "difficulty": difficulty,
                }
            ),
        )
        session.add(revision)
        session.flush()
        result = session.execute(
            update(Task)
            .where(
                Task.id == task.id,
                Task.current_revision_no == expected_revision_no,
                Task.version == task.version,
            )
            .values(
                title=title,
                goal=goal,
                priority=priority,
                difficulty=difficulty,
                current_revision_id=revision.id,
                current_revision_no=new_no,
                version=Task.version + 1,
                updated_at=now(),
            )
        )
        if result.rowcount != 1:
            raise DomainError("revision_conflict", "current revision changed before this request")
        session.refresh(task)
        self._task_event(
            session,
            task_id=task.id,
            event_type="revision.created",
            actor_id=actor.actor_id,
            payload={"revision_id": revision.id, "revision_no": new_no},
            idempotency_key=idempotency_key,
        )
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="revision.created",
            object_type="task",
            object_id=task.id,
            project_id=task.project_id,
            payload={"revision_no": new_no},
        )
        session.flush()
        return {"revision": _revision(revision), "task": _task(task)}

    def create_task(
        self,
        actor: ActorContext,
        *,
        project_id: str,
        title: str,
        goal: str,
        priority: str,
        difficulty: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "project_id": project_id,
            "title": title,
            "goal": goal,
            "priority": priority,
            "difficulty": difficulty,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "created_by": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "task.create", project_id)

            def action():
                self._require(session, Project, project_id, "project")
                task = Task(
                    id=new_id("TASK"),
                    project_id=project_id,
                    title=title,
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
                    title=title,
                    goal=goal,
                    constraints=constraints,
                    acceptance_criteria=acceptance_criteria,
                    created_by=actor.actor_id,
                    created_at=now(),
                    content_hash=content_hash(
                        {
                            "title": title,
                            "goal": goal,
                            "constraints": constraints,
                            "acceptance_criteria": acceptance_criteria,
                            "priority": priority,
                            "difficulty": difficulty,
                        }
                    ),
                )
                session.add(revision)
                session.flush()
                task.current_revision_id = revision.id
                task.current_revision_no = 1
                self._task_event(
                    session,
                    task_id=task.id,
                    event_type="task.created",
                    actor_id=actor.actor_id,
                    payload={"revision_id": revision.id, "revision_no": 1},
                    idempotency_key=idempotency_key,
                )
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="task.created",
                    object_type="task",
                    object_id=task.id,
                    project_id=project_id,
                    payload={"revision_id": revision.id},
                )
                session.flush()
                return {"task": _task(task), "revision": _revision(revision)}
            return self._idempotent(session, "task.create", idempotency_key, payload, action)

    def list_tasks(
        self,
        actor: ActorContext,
        *,
        project_id: str | None,
        lifecycle_status: str | None,
        limit: int,
        offset: int,
    ) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "task.list", project_id)
            query = select(Task)
            if project_id is not None:
                query = query.where(Task.project_id == project_id)
            elif actor.actor_type != SUPREME:
                memberships = session.execute(
                    select(ProjectMembership.project_id).where(
                        ProjectMembership.actor_id == actor.actor_id
                    )
                ).scalars().all()
                if not memberships:
                    return []
                query = query.where(Task.project_id.in_(memberships))
            if lifecycle_status is not None:
                query = query.where(Task.lifecycle_status == lifecycle_status)
            rows = session.execute(
                query.order_by(Task.created_at).offset(offset).limit(limit)
            ).scalars().all()
            return [_task(row) for row in rows]

    def get_task(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task.project_id)
            result = _task(task)
            if task.current_revision_id:
                revision = session.get(TaskRevision, task.current_revision_id)
                result["revision"] = _revision(revision) if revision else None
            else:
                result["revision"] = None
            return result

    def list_revisions(self, actor: ActorContext, task_id: str) -> list[dict]:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "revision.read", task.project_id)
            rows = session.execute(
                select(TaskRevision)
                .where(TaskRevision.task_id == task_id)
                .order_by(TaskRevision.revision_no)
            ).scalars().all()
            return [_revision(row) for row in rows]

    def get_revision(self, actor: ActorContext, task_id: str, revision_no: int) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "revision.read", task.project_id)
            row = session.execute(
                select(TaskRevision).where(
                    TaskRevision.task_id == task_id,
                    TaskRevision.revision_no == revision_no,
                )
            ).scalar_one_or_none()
            if row is None:
                raise DomainError("not_found", f"revision not found: {revision_no}", 404)
            return _revision(row)

    def create_revision(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        title: str,
        goal: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "title": title,
            "goal": goal,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "revision.create", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    return self._new_revision(
                        session,
                        actor,
                        task,
                        expected_revision_no=expected_revision_no,
                        title=title,
                        goal=goal,
                        priority=task.priority,
                        difficulty=task.difficulty,
                        acceptance_criteria=acceptance_criteria,
                        constraints=constraints,
                        idempotency_key=idempotency_key,
                    )
                return self._idempotent(
                    session, f"task.revision:{task_id}", idempotency_key, payload, action
                )
        except IntegrityError as exc:
            raise DomainError("revision_conflict", "concurrent revision conflict") from exc

    def patch_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        title: str | None,
        goal: str | None,
        priority: str | None,
        difficulty: str | None,
        acceptance_criteria: list[str] | None,
        constraints: list[str] | None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "title": title,
            "goal": goal,
            "priority": priority,
            "difficulty": difficulty,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.update", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    current = session.get(TaskRevision, task.current_revision_id)
                    if current is None or current.revision_no != expected_revision_no:
                        raise DomainError(
                            "revision_conflict", "current revision changed before this request"
                        )
                    return self._new_revision(
                        session,
                        actor,
                        task,
                        expected_revision_no=expected_revision_no,
                        title=title or current.title,
                        goal=goal or current.goal,
                        priority=priority or task.priority,
                        difficulty=difficulty or task.difficulty,
                        acceptance_criteria=(
                            acceptance_criteria
                            if acceptance_criteria is not None
                            else current.acceptance_criteria
                        ),
                        constraints=constraints if constraints is not None else current.constraints,
                        idempotency_key=idempotency_key,
                    )
                return self._idempotent(
                    session, f"task.patch:{task_id}", idempotency_key, payload, action
                )
        except IntegrityError as exc:
            raise DomainError("revision_conflict", "concurrent revision conflict") from exc

    def list_task_events(self, actor: ActorContext, task_id: str) -> list[dict]:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task.project_id)
            rows = session.execute(
                select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id)
            ).scalars().all()
            return [_event(row) for row in rows]

    def transition_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        transition: str,
        expected_lifecycle_status: str,
        expected_version: int,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        self._sweep_committed()
        try:
            return self._transition_task_core(
                actor,
                task_id,
                transition=transition,
                expected_lifecycle_status=expected_lifecycle_status,
                expected_version=expected_version,
                payload=payload,
                idempotency_key=idempotency_key,
            )
        except DomainError as exc:
            self._record_rejection(actor, "task.transition", "task", task_id, exc.code)
            raise

    def _transition_task_core(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        transition: str,
        expected_lifecycle_status: str,
        expected_version: int,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        rule = TASK_TRANSITIONS.get(transition)
        if rule is None:
            raise DomainError("invalid_transition", f"unknown transition: {transition}")
        allowed_from, values = rule
        request_payload = {
            "task_id": task_id,
            "transition": transition,
            "expected_lifecycle_status": expected_lifecycle_status,
            "expected_version": expected_version,
            "payload": payload,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            task_probe = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task_probe.project_id)
            self._authorize_transition(session, actor, task_probe.project_id, transition)

            def action():
                task = self._require(session, Task, task_id, "task")
                if task.version != expected_version:
                    raise DomainError("version_conflict", "task version changed before this request")
                if task.lifecycle_status not in allowed_from:
                    raise DomainError(
                        "invalid_transition",
                        f"transition {transition} not allowed from {task.lifecycle_status}",
                    )
                merge_record = None
                if transition in {"begin_merge", "merge"}:
                    from . import cabinet

                    merge_record = cabinet.require_current_merge_record(
                        self, session, task
                    )
                execution_rule = EXECUTION_TRANSITIONS.get(transition)
                execution_lease = None
                if execution_rule is not None:
                    execution_lease = session.execute(
                        select(ExecutionLease).where(
                            ExecutionLease.task_id == task_id,
                            ExecutionLease.status == "active",
                        )
                    ).scalar_one_or_none()
                    if execution_lease is None:
                        raise DomainError(
                            "lease_required",
                            "execution transitions require an active lease",
                        )
                    self._active_lease(
                        session, execution_lease.lease_id, execution_lease.epoch
                    )
                    if execution_lease.revision_id != task.current_revision_id:
                        raise DomainError(
                            "revision_mismatch", "lease does not target the current revision"
                        )
                    execution_worker = self._require(
                        session, Worker, execution_lease.worker_id, "worker"
                    )
                    self._check_execution_owner(
                        session, actor, execution_worker, task.project_id
                    )
                    execution_instance = self._require(
                        session,
                        WorkerInstance,
                        execution_lease.worker_instance_id,
                        "worker instance",
                    )
                    if execution_instance.status != "online":
                        raise DomainError("worker_offline", "lease instance is not online")
                    self._assert_not_superseded(session, execution_instance)
                    expected_attempt, target_attempt = execution_rule
                    if execution_lease.attempt_id is None:
                        raise DomainError("invalid_lease", "lease has no attempt")
                    attempt = session.get(ExecutionAttempt, execution_lease.attempt_id)
                    if attempt is None or attempt.status != expected_attempt:
                        raise DomainError(
                            "invalid_attempt_transition",
                            f"attempt is not {expected_attempt} for {transition}",
                        )
                    attempt_result = session.execute(
                        update(ExecutionAttempt)
                        .where(
                            ExecutionAttempt.id == attempt.id,
                            ExecutionAttempt.status == expected_attempt,
                        )
                        .values(
                            status=target_attempt,
                            started_at=attempt.started_at or (now() if target_attempt == "running" else None),
                            finished_at=(
                                now()
                                if target_attempt in {"succeeded", "failed", "cancelled"}
                                else None
                            ),
                        )
                    )
                    if attempt_result.rowcount != 1:
                        raise DomainError(
                            "invalid_attempt_transition",
                            "attempt state changed before this request",
                        )
                    session.refresh(attempt)
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="attempt.transition",
                        object_type="attempt",
                        object_id=attempt.id,
                        project_id=task.project_id,
                        payload={
                            "from": expected_attempt,
                            "to": target_attempt,
                            "via": "task_transition",
                            "lease_id": execution_lease.lease_id,
                            "lease_epoch": execution_lease.epoch,
                        },
                    )
                    if target_attempt in {"succeeded", "failed"}:
                        execution_lease.status = "released"
                        execution_lease.released_at = now()
                        execution_lease.version += 1
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="lease.released",
                            object_type="lease",
                            object_id=execution_lease.lease_id,
                            project_id=task.project_id,
                            payload={"reason": "attempt_finished"},
                        )
                elif transition in {"block", "cancel"}:
                    self._revoke_active_leases(
                        session, task_id=task_id, reason="task_transition"
                    )
                previous = task.lifecycle_status
                result = session.execute(
                    update(Task)
                    .where(
                        Task.id == task_id,
                        Task.version == expected_version,
                        Task.lifecycle_status == expected_lifecycle_status,
                    )
                    .values(**values, version=Task.version + 1, updated_at=now())
                )
                if result.rowcount != 1:
                    raise DomainError("version_conflict", "task state changed before this request")
                session.refresh(task)
                if task.lifecycle_status != "ready":
                    self._cancel_queued_for_task(
                        session,
                        task,
                        reason=f"task_transition:{transition}",
                        actor_id=actor.actor_id,
                    )
                event = self._task_event(
                    session,
                    task_id=task_id,
                    event_type="task.transition",
                    actor_id=actor.actor_id,
                    payload={
                        "transition": transition,
                        "from": previous,
                        "to": task.lifecycle_status,
                        "details": payload,
                        **(
                            {"merge_record_id": merge_record.id}
                            if merge_record is not None
                            else {}
                        ),
                    },
                    idempotency_key=idempotency_key,
                )
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="task.transition",
                    object_type="task",
                    object_id=task_id,
                    project_id=task.project_id,
                    payload={
                        "transition": transition,
                        "from": previous,
                        "to": task.lifecycle_status,
                        **(
                            {"merge_record_id": merge_record.id}
                            if merge_record is not None
                            else {}
                        ),
                    },
                )
                session.flush()
                return {"task": _task(task), "event": _event(event)}
            return self._idempotent(
                session, f"task.transition:{task_id}", idempotency_key, request_payload, action
            )

    def create_attempt(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        revision_id: str,
        worker_id: str,
        lease_id: str | None,
        idempotency_key: str | None,
    ) -> dict:
        raise DomainError(
            "lease_required",
            "create attempts through POST /tasks/{task_id}/leases",
            409,
        )

    def get_attempt(self, actor: ActorContext, attempt_id: str) -> dict:
        with self.database.session() as session:
            attempt = self._require(session, ExecutionAttempt, attempt_id, "attempt")
            task = self._require(session, Task, attempt.task_id, "task")
            self._authorize(session, actor, "attempt.read", task.project_id)
            return _attempt(attempt)

    def transition_attempt(
        self,
        actor: ActorContext,
        attempt_id: str,
        *,
        expected_status: str,
        status: str,
        evidence: dict,
        lease_id: str | None,
        lease_epoch: int | None,
        idempotency_key: str | None,
    ) -> dict:
        self._sweep_committed()
        try:
            return self._transition_attempt_core(
                actor,
                attempt_id,
                expected_status=expected_status,
                status=status,
                evidence=evidence,
                lease_id=lease_id,
                lease_epoch=lease_epoch,
                idempotency_key=idempotency_key,
            )
        except DomainError as exc:
            self._record_rejection(actor, "attempt.transition", "attempt", attempt_id, exc.code)
            raise

    def _transition_attempt_core(
        self,
        actor: ActorContext,
        attempt_id: str,
        *,
        expected_status: str,
        status: str,
        evidence: dict,
        lease_id: str | None,
        lease_epoch: int | None,
        idempotency_key: str | None,
    ) -> dict:
        rule = ATTEMPT_TRANSITIONS.get(status)
        if rule is None or expected_status not in rule[0]:
            raise DomainError(
                "invalid_attempt_transition",
                f"attempt transition {expected_status} -> {status} is not allowed",
            )
        payload = {
            "attempt_id": attempt_id,
            "expected_status": expected_status,
            "status": status,
            "evidence": evidence,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            attempt_probe = self._require(session, ExecutionAttempt, attempt_id, "attempt")
            task_probe = self._require(session, Task, attempt_probe.task_id, "task")
            self._authorize(session, actor, "attempt.transition", task_probe.project_id)
            if not lease_id or lease_epoch is None:
                raise DomainError("lease_required", "lease id and epoch are required")
            self._active_lease(session, lease_id, lease_epoch)
            lease_probe = self._require(session, ExecutionLease, lease_id, "lease")
            worker_probe = self._require(session, Worker, lease_probe.worker_id, "worker")
            self._check_execution_owner(session, actor, worker_probe, task_probe.project_id)
            instance_probe = self._require(
                session, WorkerInstance, lease_probe.worker_instance_id, "worker instance"
            )
            if instance_probe.status != "online":
                raise DomainError("worker_offline", "lease instance is not online")
            self._assert_not_superseded(session, instance_probe)
            if lease_probe.attempt_id != attempt_id:
                raise DomainError("invalid_lease", "lease does not belong to this attempt")
            if lease_probe.revision_id != attempt_probe.revision_id:
                raise DomainError("revision_mismatch", "lease revision mismatch")
            if lease_probe.worker_instance_id != attempt_probe.worker_instance_id:
                raise DomainError("stale_epoch", "lease instance mismatch")

            def action():
                attempt = self._require(session, ExecutionAttempt, attempt_id, "attempt")
                task = self._require(session, Task, attempt.task_id, "task")
                lease = self._require(session, ExecutionLease, lease_id, "lease")
                if attempt.status != expected_status:
                    raise DomainError(
                        "invalid_attempt_transition",
                        f"attempt status is {attempt.status}, expected {expected_status}",
                    )
                started_at = attempt.started_at
                if status == "running" and started_at is None:
                    started_at = now()
                finished_at = now() if status in {"succeeded", "failed", "cancelled"} else None
                result = session.execute(
                    update(ExecutionAttempt)
                    .where(
                        ExecutionAttempt.id == attempt_id,
                        ExecutionAttempt.status == expected_status,
                    )
                    .values(
                        status=status,
                        started_at=started_at,
                        finished_at=finished_at,
                        evidence=evidence,
                    )
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "invalid_attempt_transition", "attempt state changed before this request"
                    )
                session.refresh(attempt)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="attempt.transition",
                    object_type="attempt",
                    object_id=attempt_id,
                    project_id=task.project_id,
                    payload={
                        "from": expected_status,
                        "to": status,
                        "lease_id": lease_id,
                        "lease_epoch": lease_epoch,
                        "worker_id": lease_probe.worker_id,
                    },
                )
                if status in {"succeeded", "failed", "cancelled"}:
                    lease.status = "released"
                    lease.released_at = now()
                    lease.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="lease.released",
                        object_type="lease",
                        object_id=lease.lease_id,
                        project_id=task.project_id,
                        payload={"reason": "attempt_finished"},
                    )
                session.flush()
                return {"attempt": _attempt(attempt)}
            return self._idempotent(
                session, f"attempt.transition:{attempt_id}", idempotency_key, payload, action
            )

    def list_audit(
        self,
        actor: ActorContext,
        *,
        project_id: str | None,
        object_type: str | None,
        object_id: str | None,
        actor_id: str | None,
        limit: int,
    ) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "audit.read")
            if actor.actor_type != SUPREME:
                if project_id is not None:
                    self._authorize(session, actor, "audit.read", project_id)
                else:
                    project_ids = session.execute(
                        select(ProjectMembership.project_id).where(
                            ProjectMembership.actor_id == actor.actor_id
                        )
                    ).scalars().all()
                    if not project_ids:
                        return []
                    project_id = None
            query = select(AuditEvent)
            if project_id is not None:
                query = query.where(AuditEvent.project_id == project_id)
            elif actor.actor_type != SUPREME:
                query = query.where(AuditEvent.project_id.in_(project_ids))
            if object_type is not None:
                query = query.where(AuditEvent.object_type == object_type)
            if object_id is not None:
                query = query.where(AuditEvent.object_id == object_id)
            if actor_id is not None:
                query = query.where(AuditEvent.actor_id == actor_id)
            rows = session.execute(query.order_by(AuditEvent.id).limit(limit)).scalars().all()
            return [_audit(row) for row in rows]

    def submit_acceptance_review(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import xingbu

        return xingbu.submit_acceptance(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_acceptance_reviews(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import xingbu

        return xingbu.list_reviews(self, actor, task_id, limit=limit, offset=offset)

    def get_acceptance_review(self, actor: ActorContext, review_id: str) -> dict:
        from . import xingbu

        return xingbu.get_review(self, actor, review_id)

    def check_merge_gate(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        base_sha: str,
        head_sha: str,
    ) -> dict:
        from . import xingbu

        return xingbu.check_merge_gate(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            base_sha=base_sha,
            head_sha=head_sha,
        )

    def create_channel(
        self, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import admission

        return admission.create_channel(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def update_channel(
        self, actor: ActorContext, channel_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import admission

        return admission.update_channel(
            self, actor, channel_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_channels(
        self, actor: ActorContext, project_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import admission

        return admission.list_channels(self, actor, project_id, limit=limit, offset=offset)

    def get_channel(self, actor: ActorContext, channel_id: str) -> dict:
        from . import admission

        return admission.get_channel(self, actor, channel_id)

    def create_admission(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        idempotency_key: str | None,
    ) -> dict:
        from . import admission

        return admission.create_admission(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            idempotency_key=idempotency_key,
        )

    def list_admissions(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import admission

        return admission.list_admissions(self, actor, task_id, limit=limit, offset=offset)

    def get_admission(self, actor: ActorContext, decision_id: str) -> dict:
        from . import admission

        return admission.get_admission(self, actor, decision_id)

    def register_sub_prd(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import admission

        return admission.register_sub_prd(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_sub_prds(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import admission

        return admission.list_sub_prds(self, actor, task_id, limit=limit, offset=offset)

    def get_sub_prd(self, actor: ActorContext, admission_id: str) -> dict:
        from . import admission

        return admission.get_sub_prd(self, actor, admission_id)

    def check_dispatch_gate(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        worker_id: str | None,
    ) -> dict:
        from . import admission

        return admission.check_dispatch_gate(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            worker_id=worker_id,
        )

    def create_delivery(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import cabinet

        return cabinet.create_delivery(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_deliveries(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import cabinet

        return cabinet.list_deliveries(self, actor, task_id, limit=limit, offset=offset)

    def get_delivery(self, actor: ActorContext, delivery_id: str) -> dict:
        from . import cabinet

        return cabinet.get_delivery(self, actor, delivery_id)

    def create_merge(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import cabinet

        return cabinet.create_merge(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_merges(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import cabinet

        return cabinet.list_merges(self, actor, task_id, limit=limit, offset=offset)

    def get_merge(self, actor: ActorContext, merge_id: str) -> dict:
        from . import cabinet

        return cabinet.get_merge(self, actor, merge_id)

    def create_report(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import cabinet

        return cabinet.create_report(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_reports(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import cabinet

        return cabinet.list_reports(self, actor, task_id, limit=limit, offset=offset)

    def get_report(self, actor: ActorContext, report_id: str) -> dict:
        from . import cabinet

        return cabinet.get_report(self, actor, report_id)

    def list_module_rules(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "module.rule.read", project_id)
            rows = session.execute(
                select(ProjectModuleRule)
                .where(ProjectModuleRule.project_id == project_id)
                .order_by(ProjectModuleRule.module_key)
            ).scalars().all()
            return {"items": [_module_rule_view(row) for row in rows]}

    def create_module_rule(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        with self.database.session() as session, session.begin():
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "module.rule.manage", project_id)
            request_payload = {
                "project_id": project_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }

            def action():
                fields = _validate_rule_fields(payload, creating=True)
                existing = session.execute(
                    select(ProjectModuleRule).where(
                        ProjectModuleRule.project_id == project_id,
                        ProjectModuleRule.module_key == fields["module_key"],
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise DomainError(
                        "module_rule_exists", "module rule already exists", 409
                    )
                row = ProjectModuleRule(
                    id=new_id("MOD"),
                    project_id=project_id,
                    module_key=fields["module_key"],
                    path_prefixes=fields["path_prefixes"],
                    required_ci_checks=fields["required_ci_checks"],
                    required_review_layers=fields["required_review_layers"],
                    min_merge_tier=fields["min_merge_tier"],
                    created_by=actor.actor_id,
                    created_at=now(),
                    updated_at=now(),
                    version=1,
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="module.rule.created",
                    object_type="module_rule",
                    object_id=row.id,
                    project_id=project_id,
                    payload={
                        "module_key": row.module_key,
                        "min_merge_tier": row.min_merge_tier,
                    },
                )
                return {"rule": _module_rule_view(row)}

            return self._idempotent(
                session,
                f"module.rule.create:{project_id}:{actor.actor_id}",
                idempotency_key,
                request_payload,
                action,
            )

    def update_module_rule(
        self, actor: ActorContext, rule_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        with self.database.session() as session, session.begin():
            row = session.get(ProjectModuleRule, rule_id)
            if row is None:
                raise DomainError("not_found", "module rule not found", 404)
            self._authorize(session, actor, "module.rule.manage", row.project_id)
            request_payload = {
                "rule_id": rule_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }

            def action():
                expected = payload.get("expected_version")
                if (
                    isinstance(expected, bool)
                    or not isinstance(expected, int)
                    or expected < 1
                ):
                    raise DomainError(
                        "validation_error", "expected_version is invalid", 422
                    )
                fields = _validate_rule_fields(payload, creating=False)
                if not fields:
                    raise DomainError(
                        "validation_error", "no updatable fields", 422
                    )
                values = dict(fields)
                values["updated_at"] = now()
                values["version"] = ProjectModuleRule.version + 1
                result = session.execute(
                    update(ProjectModuleRule)
                    .where(
                        ProjectModuleRule.id == rule_id,
                        ProjectModuleRule.version == expected,
                    )
                    .values(**values)
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "version_conflict", "module rule changed before this request", 409
                    )
                session.refresh(row)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="module.rule.updated",
                    object_type="module_rule",
                    object_id=row.id,
                    project_id=row.project_id,
                    payload={
                        "module_key": row.module_key,
                        "min_merge_tier": row.min_merge_tier,
                        "version": row.version,
                    },
                )
                return {"rule": _module_rule_view(row)}

            try:
                return self._idempotent(
                    session,
                    f"module.rule.update:{rule_id}:{actor.actor_id}",
                    idempotency_key,
                    request_payload,
                    action,
                )
            except IntegrityError as exc:
                raise DomainError(
                    "module_rule_exists", "module rule already exists", 409
                ) from exc

    def delete_module_rule(
        self, actor: ActorContext, rule_id: str, *, idempotency_key: str | None
    ) -> dict:
        with self.database.session() as session, session.begin():
            row = session.get(ProjectModuleRule, rule_id)
            if row is None:
                raise DomainError("not_found", "module rule not found", 404)
            self._authorize(session, actor, "module.rule.manage", row.project_id)
            project_id = row.project_id
            module_key = row.module_key
            request_payload = {"rule_id": rule_id, "actor_id": actor.actor_id}

            def action():
                session.delete(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="module.rule.deleted",
                    object_type="module_rule",
                    object_id=rule_id,
                    project_id=project_id,
                    payload={"module_key": module_key},
                )
                return {"deleted": True, "rule_id": rule_id}

            return self._idempotent(
                session,
                f"module.rule.delete:{rule_id}:{actor.actor_id}",
                idempotency_key,
                request_payload,
                action,
            )

    def record_ci_check(
        self,
        actor: ActorContext,
        delivery_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        with self.database.session() as session, session.begin():
            delivery = session.get(GitDelivery, delivery_id)
            if delivery is None:
                raise DomainError("not_found", "delivery not found", 404)
            task = session.get(Task, delivery.task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            self._authorize(session, actor, "ci.check.record", delivery.project_id)
            request_payload = {
                "delivery_id": delivery_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }
            scope = f"ci.check:{delivery.project_id}:{actor.actor_id}:{delivery_id}"

            def action():
                head_sha = _sha40(payload.get("head_sha"), "head_sha")
                if head_sha != delivery.head_sha:
                    raise DomainError(
                        "head_sha_mismatch", "head_sha does not match delivery", 409
                    )
                check_name = _validate_check_name(payload.get("check_name"))
                status = payload.get("status")
                if status not in {"pending", "passed", "failed"}:
                    raise DomainError("validation_error", "status is invalid", 422)
                exit_code = payload.get("exit_code")
                if exit_code is not None and (
                    isinstance(exit_code, bool)
                    or not isinstance(exit_code, int)
                    or not 0 <= exit_code <= 255
                ):
                    raise DomainError("validation_error", "exit_code is invalid", 422)
                if status == "passed" and exit_code != 0:
                    raise DomainError(
                        "validation_error", "passed requires exit_code 0", 422
                    )
                if status == "failed" and (exit_code is None or exit_code == 0):
                    raise DomainError(
                        "validation_error", "failed requires a non-zero exit_code", 422
                    )
                evidence = _sha256_value(
                    payload.get("evidence_sha256"), "evidence_sha256"
                )
                run_ref = _validate_run_ref(payload.get("run_ref"))
                existing = session.execute(
                    select(CiCheckResult).where(
                        CiCheckResult.delivery_id == delivery.id,
                        CiCheckResult.check_name == check_name,
                        CiCheckResult.head_sha == head_sha,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    if (
                        existing.status == status
                        and existing.exit_code == exit_code
                    ):
                        return {"ci_check": _ci_check_view(existing)}
                    if existing.status != "pending":
                        raise DomainError(
                            "ci_check_final",
                            "terminal CI check cannot be changed",
                            409,
                        )
                    result = session.execute(
                        update(CiCheckResult)
                        .where(
                            CiCheckResult.id == existing.id,
                            CiCheckResult.version == existing.version,
                            CiCheckResult.status == "pending",
                        )
                        .values(
                            status=status,
                            exit_code=exit_code,
                            evidence_sha256=evidence,
                            run_ref=run_ref,
                            recorded_by=actor.actor_id,
                            version=CiCheckResult.version + 1,
                        )
                    )
                    if result.rowcount != 1:
                        raise DomainError(
                            "ci_check_conflict",
                            "CI check changed before this request",
                            409,
                        )
                    session.refresh(existing)
                    row = existing
                else:
                    row = CiCheckResult(
                        id=new_id("CIC"),
                        project_id=delivery.project_id,
                        task_id=delivery.task_id,
                        delivery_id=delivery.id,
                        head_sha=head_sha,
                        check_name=check_name,
                        status=status,
                        exit_code=exit_code,
                        evidence_sha256=evidence,
                        run_ref=run_ref,
                        recorded_by=actor.actor_id,
                        version=1,
                        created_at=now(),
                    )
                    session.add(row)
                    session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="ci.check.recorded",
                    object_type="ci_check",
                    object_id=row.id,
                    project_id=delivery.project_id,
                    payload={
                        "delivery_id": delivery.id,
                        "check_name": row.check_name,
                        "status": row.status,
                        "head_sha": row.head_sha,
                    },
                )
                return {"ci_check": _ci_check_view(row)}

            return self._idempotent(
                session, scope, idempotency_key, request_payload, action
            )

    def list_ci_checks(self, actor: ActorContext, delivery_id: str) -> dict:
        with self.database.session() as session:
            delivery = session.get(GitDelivery, delivery_id)
            if delivery is None:
                raise DomainError("not_found", "delivery not found", 404)
            task = session.get(Task, delivery.task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            self._authorize(session, actor, "ci.check.read", delivery.project_id)
            rows = session.execute(
                select(CiCheckResult)
                .where(CiCheckResult.delivery_id == delivery.id)
                .order_by(CiCheckResult.check_name, CiCheckResult.created_at)
            ).scalars().all()
            return {
                "delivery_id": delivery.id,
                "items": [_ci_check_view(row) for row in rows],
            }

    def submit_layer_review(
        self,
        actor: ActorContext,
        review_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        project_id = ""
        task_id = ""
        attempt_id = ""
        try:
            with self.database.session() as session, session.begin():
                review = session.get(AcceptanceReview, review_id)
                if review is None:
                    raise DomainError(
                        "not_found", "acceptance review not found", 404
                    )
                task = session.get(Task, review.task_id)
                if task is None:
                    raise DomainError("not_found", "task not found", 404)
                project_id = task.project_id
                task_id = task.id
                attempt_id = review.attempt_id
                self._authorize(session, actor, "acceptance.layer.review", project_id)
                request_payload = {
                    "review_id": review_id,
                    "actor_id": actor.actor_id,
                    "payload": payload,
                }
                scope = f"acceptance.layer:{project_id}:{actor.actor_id}:{review_id}"

                def action():
                    layer = payload.get("layer")
                    if layer == "functional":
                        raise DomainError(
                            "layer_reserved",
                            "functional layer is derived from acceptance reviews",
                            409,
                        )
                    if layer not in REVIEW_LAYERS:
                        raise DomainError("validation_error", "layer is invalid", 422)
                    if review.verdict != "passed":
                        raise DomainError(
                            "functional_not_passed",
                            "functional review is not passed",
                            409,
                        )
                    revision = session.get(TaskRevision, review.revision_id)
                    if (
                        revision is None
                        or review.revision_no != task.current_revision_no
                        or revision.id != task.current_revision_id
                    ):
                        raise DomainError(
                            "stale_layer_review",
                            "review revision is not current",
                            409,
                        )
                    delivery = latest_delivery_for_revision(
                        session, task.id, revision.id
                    )
                    if delivery is None or delivery.head_sha != review.head_sha:
                        raise DomainError(
                            "stale_layer_review",
                            "review head is not the latest delivery",
                            409,
                        )
                    head_sha = _sha40(payload.get("head_sha"), "head_sha")
                    if head_sha != review.head_sha:
                        raise DomainError(
                            "head_sha_mismatch",
                            "head_sha does not match the current delivery",
                            409,
                        )
                    evidence = _sha256_value(
                        payload.get("evidence_sha256"), "evidence_sha256"
                    )
                    verdict = payload.get("verdict")
                    if verdict not in {"passed", "failed"}:
                        raise DomainError(
                            "validation_error", "verdict is invalid", 422
                        )
                    failure_reason = payload.get("failure_reason", "")
                    if verdict == "passed" and failure_reason:
                        raise DomainError(
                            "validation_error",
                            "passed requires an empty failure_reason",
                            422,
                        )
                    if verdict == "failed" and (
                        not isinstance(failure_reason, str)
                        or not failure_reason.strip()
                    ):
                        raise DomainError(
                            "validation_error",
                            "failed requires failure_reason",
                            422,
                        )
                    attempt = session.get(ExecutionAttempt, review.attempt_id)
                    if attempt is None:
                        raise DomainError(
                            "invalid_state", "review attempt is missing", 409
                        )
                    submitted_by = delivery_submitter_for_review(
                        session, task.id, revision.id, review.head_sha
                    )
                    from . import xingbu

                    try:
                        xingbu._assert_isolation(
                            self,
                            session,
                            actor,
                            task,
                            revision,
                            attempt,
                            delivery_submitter=submitted_by,
                        )
                    except xingbu._SelfAcceptance as exc:
                        raise _LayerSelfAcceptance(exc.matched_field) from exc
                    existing_rows = session.execute(
                        select(ReviewLayerResult).where(
                            ReviewLayerResult.review_id == review.id
                        )
                    ).scalars().all()
                    if any(
                        row.reviewer_actor_id == actor.actor_id
                        and row.layer != layer
                        for row in existing_rows
                    ):
                        raise DomainError(
                            "layer_reviewer_conflict",
                            "different layers require different reviewers",
                            403,
                        )
                    current = next(
                        (
                            row
                            for row in existing_rows
                            if row.layer == layer
                            and row.reviewer_actor_id == actor.actor_id
                        ),
                        None,
                    )
                    if current is not None:
                        if current.verdict == verdict and current.head_sha == head_sha:
                            return {"layer_result": _layer_view(current)}
                        raise DomainError(
                            "duplicate_layer_review",
                            "layer review already exists",
                            409,
                        )
                    row = ReviewLayerResult(
                        id=new_id("LYR"),
                        project_id=project_id,
                        task_id=task_id,
                        revision_id=review.revision_id,
                        revision_no=review.revision_no,
                        review_id=review.id,
                        layer=layer,
                        verdict=verdict,
                        head_sha=head_sha,
                        reviewer_actor_id=actor.actor_id,
                        evidence_sha256=evidence,
                        failure_reason=failure_reason,
                        created_at=now(),
                    )
                    session.add(row)
                    session.flush()
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="acceptance.layer.reviewed",
                        object_type="review_layer_result",
                        object_id=row.id,
                        project_id=project_id,
                        payload={
                            "review_id": review.id,
                            "layer": row.layer,
                            "verdict": row.verdict,
                            "head_sha": row.head_sha,
                        },
                    )
                    return {"layer_result": _layer_view(row)}

                return self._idempotent(
                    session, scope, idempotency_key, request_payload, action
                )
        except _LayerSelfAcceptance as exc:
            with self.database.session() as session, session.begin():
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="acceptance.self_review_rejected",
                    object_type="acceptance_review",
                    object_id=review_id,
                    project_id=project_id or None,
                    payload={
                        "review_id": review_id,
                        "attempt_id": attempt_id,
                        "matched_field": exc.args[0] if exc.args else "",
                    },
                )
            raise DomainError(
                "self_acceptance_forbidden", "reviewer must be independent", 403
            )

    def list_layer_reviews(self, actor: ActorContext, review_id: str) -> dict:
        with self.database.session() as session:
            review = session.get(AcceptanceReview, review_id)
            if review is None:
                raise DomainError("not_found", "acceptance review not found", 404)
            task = session.get(Task, review.task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            self._authorize(session, actor, "acceptance.read", task.project_id)
            rows = session.execute(
                select(ReviewLayerResult)
                .where(ReviewLayerResult.review_id == review.id)
                .order_by(ReviewLayerResult.created_at)
            ).scalars().all()
            return {
                "review_id": review.id,
                "items": [_layer_view(row) for row in rows],
            }

    def create_m3_approval(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        with self.database.session() as session, session.begin():
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "merge.approval.m3", task.project_id)
            project_id = task.project_id
            request_payload = {
                "task_id": task_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }
            scope = f"merge.approval:{project_id}:{actor.actor_id}:{task_id}"

            def action():
                expected = payload.get("expected_revision_no")
                if (
                    expected != task.current_revision_no
                    or not task.current_revision_id
                ):
                    raise DomainError(
                        "stale_m3_approval", "revision is not current", 409
                    )
                delivery = session.get(GitDelivery, payload.get("delivery_id"))
                if delivery is None or delivery.task_id != task_id:
                    raise DomainError("not_found", "delivery not found", 404)
                if delivery.revision_id != task.current_revision_id:
                    raise DomainError(
                        "stale_m3_approval",
                        "delivery revision is not current",
                        409,
                    )
                head_sha = _sha40(payload.get("head_sha"), "head_sha")
                if head_sha != delivery.head_sha:
                    raise DomainError(
                        "stale_m3_approval",
                        "head_sha does not match the delivery",
                        409,
                    )
                approval_ref = payload.get("approval_ref")
                if not isinstance(approval_ref, str) or not approval_ref.strip():
                    raise DomainError(
                        "validation_error", "approval_ref is required", 422
                    )
                approval_ref = approval_ref.strip()
                if len(approval_ref) > 500:
                    raise DomainError(
                        "validation_error", "approval_ref is too long", 422
                    )
                existing = session.execute(
                    select(MergeApproval).where(
                        MergeApproval.task_id == task_id,
                        MergeApproval.delivery_id == delivery.id,
                        MergeApproval.head_sha == head_sha,
                        MergeApproval.revision_no == task.current_revision_no,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise DomainError(
                        "duplicate_m3_approval",
                        "M3 approval already exists",
                        409,
                    )
                row = MergeApproval(
                    id=new_id("M3A"),
                    project_id=project_id,
                    task_id=task_id,
                    delivery_id=delivery.id,
                    head_sha=head_sha,
                    revision_no=task.current_revision_no,
                    approved_by=actor.actor_id,
                    approval_ref=approval_ref,
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="merge.approval.recorded",
                    object_type="merge_approval",
                    object_id=row.id,
                    project_id=project_id,
                    payload={
                        "delivery_id": row.delivery_id,
                        "head_sha": row.head_sha,
                        "revision_no": row.revision_no,
                    },
                )
                return {"approval": _m3_view(row)}

            return self._idempotent(
                session, scope, idempotency_key, request_payload, action
            )

    def list_m3_approvals(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "merge.gate.check", task.project_id)
            rows = session.execute(
                select(MergeApproval)
                .where(MergeApproval.task_id == task_id)
                .order_by(MergeApproval.created_at)
            ).scalars().all()
            return {"items": [_m3_view(row) for row in rows]}

    def create_bug_report(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.create_report(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_bug_reports(
        self, actor: ActorContext, project_id: str, *, limit: int = 20, offset: int = 0
    ) -> dict:
        from . import bugs

        return bugs.list_reports(
            self, actor, project_id, limit=limit, offset=offset
        )

    def get_bug_report(self, actor: ActorContext, report_id: str) -> dict:
        from . import bugs

        return bugs.get_report(self, actor, report_id)

    def list_bug_cases(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        module_key: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import bugs

        return bugs.list_cases(
            self,
            actor,
            project_id,
            status=status,
            module_key=module_key,
            limit=limit,
            offset=offset,
        )

    def get_bug_case(self, actor: ActorContext, case_id: str) -> dict:
        from . import bugs

        return bugs.get_case(self, actor, case_id)

    def dispatch_fix_task(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.dispatch_fix_task(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_fix_tasks(self, actor: ActorContext, case_id: str) -> dict:
        from . import bugs

        return bugs.list_fix_tasks(self, actor, case_id)

    def submit_bug_retest(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.submit_retest(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_bug_retests(
        self, actor: ActorContext, case_id: str, *, retest_round: int | None = None
    ) -> dict:
        from . import bugs

        return bugs.list_retests(
            self, actor, case_id, retest_round=retest_round
        )

    def close_bug_case(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.close_case(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def reopen_bug_case(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.reopen_case(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def create_release_build(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.create_build(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_builds(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import release

        return release.list_builds(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def get_release_build(self, actor: ActorContext, build_id: str) -> dict:
        from . import release

        return release.get_build(self, actor, build_id)

    def verify_release_build(
        self,
        actor: ActorContext,
        build_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.verify_build(
            self, actor, build_id, payload=payload, idempotency_key=idempotency_key
        )

    def revoke_release_build(
        self,
        actor: ActorContext,
        build_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.revoke_build(
            self, actor, build_id, payload=payload, idempotency_key=idempotency_key
        )

    def create_release_approval(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.create_approval(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_approvals(self, actor: ActorContext, build_id: str) -> dict:
        from . import release

        return release.list_approvals(self, actor, build_id)

    def deploy_release(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.deploy(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_deployments(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        target_env: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import release

        return release.list_deployments(
            self,
            actor,
            project_id,
            target_env=target_env,
            limit=limit,
            offset=offset,
        )

    def get_active_release(
        self, actor: ActorContext, project_id: str, *, target_env: str
    ) -> dict:
        from . import release

        return release.get_active_release(
            self, actor, project_id, target_env=target_env
        )

    def rollback_release(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.rollback(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_rollbacks(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        target_env: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import release

        return release.list_rollbacks(
            self,
            actor,
            project_id,
            target_env=target_env,
            limit=limit,
            offset=offset,
        )

    def create_org_department(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.create_department(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_org_departments(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_departments(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def update_org_department(
        self,
        actor: ActorContext,
        project_id: str,
        department_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.update_department(
            self,
            actor,
            project_id,
            department_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def register_org_roster(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.register_roster(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_org_rosters(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        department_key: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_rosters(
            self,
            actor,
            project_id,
            department_key=department_key,
            status=status,
            limit=limit,
            offset=offset,
        )

    def certify_org_roster(
        self,
        actor: ActorContext,
        project_id: str,
        roster_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.certify_roster(
            self,
            actor,
            project_id,
            roster_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def list_org_certification_events(
        self, actor: ActorContext, project_id: str, roster_id: str
    ) -> dict:
        from . import org_governance

        return org_governance.list_certification_events(
            self, actor, project_id, roster_id
        )

    def create_account_pool_entry(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.create_account_entry(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_account_pool_entries(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_account_entries(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def decide_account_pool_entry(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.decide_account_entry(
            self,
            actor,
            project_id,
            entry_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def create_quota_policy(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.create_quota_policy(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_quota_policies(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_quota_policies(
            self, actor, project_id, limit=limit, offset=offset
        )

    def update_quota_policy(
        self,
        actor: ActorContext,
        project_id: str,
        policy_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.update_quota_policy(
            self,
            actor,
            project_id,
            policy_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def evaluate_governance_dispatch(
        self, actor: ActorContext, project_id: str, *, payload: dict
    ) -> dict:
        from . import org_governance

        return org_governance.evaluate_dispatch(
            self, actor, project_id, payload=payload
        )

    def record_quota_usage(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.record_quota_usage(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_quota_usage(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        department_key: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_quota_usage(
            self,
            actor,
            project_id,
            department_key=department_key,
            limit=limit,
            offset=offset,
        )

    def create_knowledge_entry(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.create_knowledge_entry(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_knowledge_entries(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        q: str | None = None,
        category: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_knowledge_entries(
            self,
            actor,
            project_id,
            q=q,
            category=category,
            status=status,
            limit=limit,
            offset=offset,
        )

    def get_knowledge_entry(
        self, actor: ActorContext, project_id: str, entry_id: str
    ) -> dict:
        from . import knowledge

        return knowledge.get_knowledge_entry(self, actor, project_id, entry_id)

    def add_knowledge_version(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.add_knowledge_version(
            self, actor, project_id, entry_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def submit_knowledge_entry(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.submit_knowledge_entry(
            self, actor, project_id, entry_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def review_knowledge_entry(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.review_knowledge_entry(
            self, actor, project_id, entry_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def search_knowledge(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        q: str | None = None,
        category: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.search_knowledge(
            self,
            actor,
            project_id,
            q=q,
            category=category,
            status=status,
            limit=limit,
            offset=offset,
        )

    def create_knowledge_ref(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.create_knowledge_ref(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_knowledge_refs(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        source_type: str | None = None,
        source_id: str | None = None,
        ref_type: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_knowledge_refs(
            self,
            actor,
            project_id,
            source_type=source_type,
            source_id=source_id,
            ref_type=ref_type,
            limit=limit,
            offset=offset,
        )

    def list_knowledge_events(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_knowledge_events(
            self,
            actor,
            project_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit,
            offset=offset,
        )

    def create_skill(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.create_skill(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_skills(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_skills(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def get_skill(self, actor: ActorContext, project_id: str, skill_id: str) -> dict:
        from . import knowledge

        return knowledge.get_skill(self, actor, project_id, skill_id)

    def add_skill_version(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.add_skill_version(
            self, actor, project_id, skill_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def submit_skill(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.submit_skill(
            self, actor, project_id, skill_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def review_skill(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.review_skill(
            self, actor, project_id, skill_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def list_skill_events(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        skill_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_skill_events(
            self,
            actor,
            project_id,
            skill_id=skill_id,
            limit=limit,
            offset=offset,
        )

    def health(self) -> dict:
        state = self.database.schema_state()
        return {
            "status": "ok",
            "database": "ok",
            "service": "control-plane",
            **state,
        }
