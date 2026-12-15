"""Phase 4 Memory Engine 核心（P4-S1）。

承载 CORE-011 / CORE-018 的确定性 D1–D4 评估与 Profile×D 上下文预算
解析/配置写入。遵循 ADR-08 §5.2：本内部核心模块不新增 ``Protocol`` /
``ABC``；共享既有中央 SQLite 事务与 ``service.py`` 权限/幂等/审计骨架。
"""

from __future__ import annotations

import json
import re

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from .models import (
    AgentInstance,
    AgentProfile,
    AgentSession,
    AsyncToolCall,
    AuditEvent,
    CapabilityEvidenceRecord,
    ContextAssessment,
    EventDelivery,
    EventReference,
    EventSubscription,
    EventThread,
    ExecutionLease,
    GitDelivery,
    IdempotencyKey,
    KnowledgeEntry,
    MemoryArtifact,
    MemoryReference,
    Project,
    ProjectMembership,
    RouterInbox,
    SessionBudgetConfig,
    SessionCheckpoint,
    SessionContextState,
    SessionHandoffPacket,
    Skill,
    Task,
    TaskMandate,
    TaskRevision,
)
from .service import (
    PROJECT_ROLE_CAP,
    SUPREME,
    TESTER,
    WORKER,
    ACTION_ROLES,
    ActorContext,
    DomainError,
    new_id,
    now,
    recheck_bound_mandates,
)

DIFFICULTIES = ("D1", "D2", "D3", "D4")
FEATURE_NAMES = ("scope", "dependency", "clarity", "verification")

PROFILE_TIER_BY_ROLE = {
    "router": "economy",
    "patrol": "economy",
    "tester": "standard",
    "coder": "standard",
    "reviewer": "high",
    "planner": "frontier",
    "custom": "economy",
}

DEFAULT_CAPACITY_TOKENS = {
    "economy": {"D1": 32768, "D2": 49152, "D3": 65536, "D4": 98304},
    "standard": {"D1": 49152, "D2": 65536, "D3": 98304, "D4": 131072},
    "high": {"D1": 65536, "D2": 98304, "D3": 131072, "D4": 163840},
    "frontier": {"D1": 98304, "D2": 131072, "D3": 163840, "D4": 196608},
}
DEFAULT_OUTPUT_RESERVE_TOKENS = {
    "economy": {"D1": 4096, "D2": 6144, "D3": 8192, "D4": 12288},
    "standard": {"D1": 6144, "D2": 8192, "D3": 12288, "D4": 16384},
    "high": {"D1": 8192, "D2": 12288, "D3": 16384, "D4": 20480},
    "frontier": {"D1": 12288, "D2": 16384, "D3": 20480, "D4": 24576},
}
DEFAULT_SOFT_COMPRESS_RATIO = 60
DEFAULT_HARD_ROTATE_RATIO = 85
DEFAULT_POLICY_VERSION = "local-default-v1"

MEMORY_ARTIFACT_KINDS = (
    "raw", "spill", "checkpoint", "handoff", "recall_view", "knowledge_candidate")
STORAGE_MODES = ("inline", "spill")
MEASUREMENT_KINDS = ("actual", "estimated", "unknown")
VISIBILITY_SCOPES = (
    "project_internal", "channel_public", "personal_private", "restricted_test")
RETENTION_CLASSES = ("ephemeral", "session", "task", "project", "permanent")
MEMORY_TARGET_TYPES = (
    "memory_artifact", "event", "thread", "task", "revision", "agent_instance",
    "agent_session", "async_tool", "delivery", "evidence", "audit",
    "git_delivery", "knowledge_entry", "skill")
MEMORY_RELATIONS_EXCLUDING_SPILL = (
    "derived_from", "recall", "checkpoint", "handoff", "knowledge_candidate",
    "correlation")
DEFAULT_INLINE_BUDGET_BYTES = 65536
MAX_INLINE_BUDGET_BYTES = 2097152
RECALL_HARD_LIMITS = {"max_hops": 4, "max_artifacts": 64, "max_bytes": 262144}

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_WIN_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
_EVIDENCE_REF_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SECRET_PATTERNS = (
    re.compile(
        r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key|"
        r"cookie|authorization|bearer)\s*[:=]\s*\S+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_\-]{20,}|AKIA[0-9A-Z]{16})"),
    re.compile(r"(~/|\.ssh/|\.aws/credentials|\.codex/auth)"),
)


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


def _authorize_write(
    service, session, actor: ActorContext, action: str, project_id: str
) -> None:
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
    project_cap = PROJECT_ROLE_CAP.get(
        membership.project_role, membership.project_role)
    if project_cap not in ACTION_ROLES.get(action, set()):
        service._deny(actor, action, project_id, "project role not allowed")


def _require_non_empty(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DomainError("validation_error", f"{field} is required", 422)
    return value


def _validate_features(features) -> None:
    if not isinstance(features, dict):
        raise DomainError("validation_error", "features must be an object", 422)
    for name in features:
        if name not in FEATURE_NAMES:
            raise DomainError(
                "validation_error", f"features.{name} is not supported", 422)
    for name in FEATURE_NAMES:
        value = features.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise DomainError(
                "validation_error", f"features.{name} must be an integer", 422)
        if not 0 <= value <= 3:
            raise DomainError(
                "validation_error", f"features.{name} must be 0..3", 422)


def _difficulty_for_score(score: int) -> str:
    if score <= 2:
        return "D1"
    if score <= 5:
        return "D2"
    if score <= 8:
        return "D3"
    return "D4"


def _assessment_view(row: ContextAssessment) -> dict:
    return {
        "assessment_id": row.assessment_id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "scope_score": row.scope_score,
        "dependency_score": row.dependency_score,
        "clarity_score": row.clarity_score,
        "verification_score": row.verification_score,
        "difficulty": row.difficulty,
        "evidence_complete": row.evidence_complete,
        "policy_version": row.policy_version,
        "superseded_by": row.superseded_by,
        "created_at": row.created_at,
        "version": row.version,
    }


def _budget_config_view(row: SessionBudgetConfig) -> dict:
    return {
        "config_id": row.config_id,
        "project_id": row.project_id,
        "profile_id": row.profile_id,
        "difficulty": row.difficulty,
        "context_capacity_tokens": row.context_capacity_tokens,
        "output_reserve_tokens": row.output_reserve_tokens,
        "soft_compress_ratio": row.soft_compress_ratio,
        "hard_rotate_ratio": row.hard_rotate_ratio,
        "policy_version": row.policy_version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _profile_tier(profile: AgentProfile) -> str:
    return PROFILE_TIER_BY_ROLE.get(profile.role_kind, "economy")


def _supersede_active_assessment(
    session,
    active_row: ContextAssessment,
    new_assessment_id: str,
    *,
    expected_version: int | None = None,
) -> None:
    version = active_row.version if expected_version is None else expected_version
    result = session.execute(
        update(ContextAssessment)
        .where(
            ContextAssessment.assessment_id == active_row.assessment_id,
            ContextAssessment.superseded_by.is_(None),
            ContextAssessment.version == version,
        )
        .values(
            superseded_by=new_assessment_id,
            version=ContextAssessment.version + 1,
        )
    )
    if result.rowcount != 1:
        raise DomainError(
            "context_assessment_stale",
            "context assessment was replaced or is stale",
            409,
        )


def assess_task_context(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    revision_id: str | None = None,
    features,
    policy_version: str,
    idempotency_key: str | None,
    evidence_complete: bool | None = None,
    expected_version: int | None = None,
) -> dict:
    service._precheck_actor_type(actor, "memory.context.assess")
    _validate_features(features)
    _require_non_empty(policy_version, "policy_version")
    if revision_id is not None:
        _require_non_empty(revision_id, "revision_id")
    if evidence_complete is not None and not isinstance(evidence_complete, bool):
        raise DomainError(
            "validation_error", "evidence_complete must be a boolean", 422)
    if expected_version is not None:
        if (
            isinstance(expected_version, bool)
            or not isinstance(expected_version, int)
            or expected_version < 1
        ):
            raise DomainError(
                "validation_error",
                "expected_version must be a positive integer",
                422,
            )
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session, session.begin():
        task = session.get(Task, task_id)
        if task is None:
            raise DomainError("not_found", "task not found", 404)
        _member_or_404(service, session, actor, task.project_id)
        if revision_id is not None:
            revision = session.get(TaskRevision, revision_id)
            if revision is None or revision.task_id != task.id:
                raise DomainError("not_found", "task revision not found", 404)
        _authorize_write(
            service, session, actor, "memory.context.assess", task.project_id)

        request = {
            "project_id": task.project_id,
            "task_id": task.id,
            "revision_id": revision_id,
            "features": {name: features.get(name) for name in FEATURE_NAMES},
            "policy_version": policy_version,
            "evidence_complete": evidence_complete,
            "actor_id": actor.actor_id,
        }
        scope = f"memory.context.assessment:{task.project_id}"
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action() -> dict:
            scores = {}
            complete = True
            for name in FEATURE_NAMES:
                value = features.get(name)
                if value is None:
                    scores[name] = 3
                    complete = False
                else:
                    scores[name] = int(value)
            if evidence_complete is False:
                complete = False
            score = sum(scores.values())
            difficulty = _difficulty_for_score(score)
            if not complete and difficulty in ("D1", "D2"):
                difficulty = "D3"
            assessment_id = new_id("ASM")
            active = session.execute(
                select(ContextAssessment).where(
                    ContextAssessment.task_id == task.id,
                    ContextAssessment.revision_id == revision_id
                    if revision_id is not None
                    else ContextAssessment.revision_id.is_(None),
                    ContextAssessment.superseded_by.is_(None),
                )
            ).scalar_one_or_none()
            if expected_version is not None and (
                active is None or active.version != expected_version
            ):
                raise DomainError(
                    "context_assessment_stale",
                    "context assessment was replaced or is stale",
                    409,
                )
            if active is not None:
                session.execute(text("PRAGMA defer_foreign_keys=ON"))
                _supersede_active_assessment(
                    session, active, assessment_id,
                    expected_version=active.version)
            session.add(
                ContextAssessment(
                    assessment_id=assessment_id,
                    project_id=task.project_id,
                    task_id=task.id,
                    revision_id=revision_id,
                    scope_score=scores["scope"],
                    dependency_score=scores["dependency"],
                    clarity_score=scores["clarity"],
                    verification_score=scores["verification"],
                    difficulty=difficulty,
                    evidence_complete=1 if complete else 0,
                    policy_version=policy_version,
                    superseded_by=None,
                    idempotency_key=idempotency_key,
                    created_by=actor.actor_id,
                    created_at=now(),
                    version=1,
                )
            )
            try:
                session.flush()
            except IntegrityError as exc:
                raise DomainError(
                    "context_assessment_stale",
                    "concurrent context assessment replacement detected",
                    409,
                ) from exc
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="memory.context.assessed",
                object_type="context_assessment",
                object_id=assessment_id,
                project_id=task.project_id,
                payload={
                    "difficulty": difficulty,
                    "score": score,
                    "evidence_complete": 1 if complete else 0,
                    "policy_version": policy_version,
                },
            )
            row = session.get(ContextAssessment, assessment_id)
            return {"assessment": _assessment_view(row)}

        result = service._idempotent(
            session, scope, idempotency_key, request, action)
        result["deduped"] = existing is not None
        return result


def resolve_context_budget(
    service,
    actor: ActorContext,
    profile_id: str,
    *,
    difficulty: str,
    policy_version: str | None = None,
) -> dict:
    service._precheck_actor_type(actor, "memory.context.read")
    if difficulty not in DIFFICULTIES:
        raise DomainError(
            "validation_error", "difficulty must be D1..D4", 422)
    if policy_version is not None:
        _require_non_empty(policy_version, "policy_version")

    with service.database.session() as session, session.begin():
        profile = session.get(AgentProfile, profile_id)
        if profile is None:
            raise DomainError("not_found", "profile not found", 404)
        _member_or_404(service, session, actor, profile.project_id)
        service._authorize(
            session, actor, "memory.context.read", profile.project_id)
        row = None
        if policy_version is not None:
            row = session.execute(
                select(SessionBudgetConfig).where(
                    SessionBudgetConfig.project_id == profile.project_id,
                    SessionBudgetConfig.profile_id == profile.id,
                    SessionBudgetConfig.difficulty == difficulty,
                    SessionBudgetConfig.policy_version == policy_version,
                )
            ).scalar_one_or_none()
            if row is None:
                raise DomainError(
                    "context_budget_not_configured",
                    "no budget configuration for the requested policy_version",
                    422,
                )
        else:
            row = session.execute(
                select(SessionBudgetConfig)
                .where(
                    SessionBudgetConfig.project_id == profile.project_id,
                    SessionBudgetConfig.profile_id == profile.id,
                    SessionBudgetConfig.difficulty == difficulty,
                )
                .order_by(
                    SessionBudgetConfig.created_at.desc(),
                    SessionBudgetConfig.config_id.desc(),
                )
                .limit(1)
            ).scalar_one_or_none()
        tier = _profile_tier(profile)
        if row is not None:
            capacity = row.context_capacity_tokens
            output_reserve = row.output_reserve_tokens
            soft_ratio = row.soft_compress_ratio
            hard_ratio = row.hard_rotate_ratio
            source = "configured"
            config_id = row.config_id
            resolved_policy = row.policy_version
        else:
            capacity = DEFAULT_CAPACITY_TOKENS[tier][difficulty]
            output_reserve = DEFAULT_OUTPUT_RESERVE_TOKENS[tier][difficulty]
            soft_ratio = DEFAULT_SOFT_COMPRESS_RATIO
            hard_ratio = DEFAULT_HARD_ROTATE_RATIO
            source = "default_matrix"
            config_id = None
            resolved_policy = DEFAULT_POLICY_VERSION
        return {
            "project_id": profile.project_id,
            "profile_id": profile.id,
            "profile_tier": tier,
            "difficulty": difficulty,
            "source": source,
            "config_id": config_id,
            "context_capacity_tokens": capacity,
            "output_reserve_tokens": output_reserve,
            "soft_compress_ratio": soft_ratio,
            "hard_rotate_ratio": hard_ratio,
            "soft_compress_tokens": capacity * soft_ratio // 100,
            "hard_rotate_tokens": capacity * hard_ratio // 100,
            "policy_version": resolved_policy,
        }


def _validate_budget_bounds(
    context_capacity_tokens: int,
    output_reserve_tokens: int,
    soft_compress_ratio: int,
    hard_rotate_ratio: int,
) -> None:
    def reject(message: str) -> None:
        raise DomainError("validation_error", message, 422)

    if not 1024 <= context_capacity_tokens <= 2097152:
        reject("context_capacity_tokens out of bounds")
    if output_reserve_tokens < 0 or output_reserve_tokens >= context_capacity_tokens:
        reject("output_reserve_tokens out of bounds")
    if not 1 <= soft_compress_ratio < hard_rotate_ratio <= 100:
        reject("soft/hard compression ratios out of bounds")
    if (
        context_capacity_tokens * hard_rotate_ratio // 100
        > context_capacity_tokens - output_reserve_tokens
    ):
        reject("hard rotate threshold exceeds physical capacity")


def upsert_session_budget_config(
    service,
    actor: ActorContext,
    profile_id: str,
    *,
    difficulty: str,
    context_capacity_tokens: int,
    output_reserve_tokens: int,
    soft_compress_ratio: int,
    hard_rotate_ratio: int,
    policy_version: str,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "memory.budget.configure")
    if difficulty not in DIFFICULTIES:
        raise DomainError("validation_error", "difficulty must be D1..D4", 422)
    for field, value in (
        ("context_capacity_tokens", context_capacity_tokens),
        ("output_reserve_tokens", output_reserve_tokens),
        ("soft_compress_ratio", soft_compress_ratio),
        ("hard_rotate_ratio", hard_rotate_ratio),
    ):
        if isinstance(value, bool) or not isinstance(value, int):
            raise DomainError("validation_error", f"{field} must be an integer", 422)
    _validate_budget_bounds(
        context_capacity_tokens, output_reserve_tokens,
        soft_compress_ratio, hard_rotate_ratio)
    _require_non_empty(policy_version, "policy_version")
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session, session.begin():
        profile = session.get(AgentProfile, profile_id)
        if profile is None:
            raise DomainError("not_found", "profile not found", 404)
        _member_or_404(service, session, actor, profile.project_id)
        _authorize_write(
            service, session, actor, "memory.budget.configure",
            profile.project_id)

        request = {
            "project_id": profile.project_id,
            "profile_id": profile.id,
            "difficulty": difficulty,
            "context_capacity_tokens": context_capacity_tokens,
            "output_reserve_tokens": output_reserve_tokens,
            "soft_compress_ratio": soft_compress_ratio,
            "hard_rotate_ratio": hard_rotate_ratio,
            "policy_version": policy_version,
            "actor_id": actor.actor_id,
        }
        scope = (
            f"memory.budget.configure:{profile.project_id}:"
            f"{profile.id}:{difficulty}"
        )
        existing_idem = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action() -> dict:
            existing = session.execute(
                select(SessionBudgetConfig).where(
                    SessionBudgetConfig.project_id == profile.project_id,
                    SessionBudgetConfig.profile_id == profile.id,
                    SessionBudgetConfig.difficulty == difficulty,
                    SessionBudgetConfig.policy_version == policy_version,
                )
            ).scalar_one_or_none()
            if existing is not None:
                if (
                    existing.context_capacity_tokens != context_capacity_tokens
                    or existing.output_reserve_tokens != output_reserve_tokens
                    or existing.soft_compress_ratio != soft_compress_ratio
                    or existing.hard_rotate_ratio != hard_rotate_ratio
                ):
                    raise DomainError(
                        "validation_error",
                        "policy_version budgets are immutable; raise a new policy_version",
                        422,
                    )
                return {"config": _budget_config_view(existing)}
            row = SessionBudgetConfig(
                config_id=new_id("SBC"),
                project_id=profile.project_id,
                profile_id=profile.id,
                difficulty=difficulty,
                context_capacity_tokens=context_capacity_tokens,
                output_reserve_tokens=output_reserve_tokens,
                soft_compress_ratio=soft_compress_ratio,
                hard_rotate_ratio=hard_rotate_ratio,
                policy_version=policy_version,
                created_by=actor.actor_id,
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="memory.budget.configured",
                object_type="session_budget_config",
                object_id=row.config_id,
                project_id=profile.project_id,
                payload={
                    "profile_id": profile.id,
                    "difficulty": difficulty,
                    "policy_version": policy_version,
                },
            )
            return {"config": _budget_config_view(row)}

        result = service._idempotent(
            session, scope, idempotency_key, request, action)
        result["deduped"] = existing_idem is not None
        return result


# ---------------------------------------------------------------------------
# P4-S2 Memory Engine：Inline & Spill、Chain of Recall、记忆引用与授权隔离
# ---------------------------------------------------------------------------


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_storage_ref(value) -> str:
    if not isinstance(value, str) or not (1 <= len(value) <= 500):
        raise DomainError(
            "validation_error", "storage_ref must be 1..500 characters", 422)
    if any(ord(ch) < 32 for ch in value):
        raise DomainError(
            "validation_error", "storage_ref must not contain control characters", 422)
    if _WIN_ABS_RE.match(value) or value.startswith("\\\\") or value.startswith("/"):
        raise DomainError(
            "validation_error", "storage_ref must not be an absolute path", 422)
    return value


def _validate_sha256(value, field: str = "storage_sha256") -> str:
    if not isinstance(value, str) or _HEX64_RE.match(value) is None:
        raise DomainError(
            "validation_error", f"{field} must be 64 lowercase hex characters", 422)
    return value


def _looks_secret(*texts) -> bool:
    for text_value in texts:
        if not isinstance(text_value, str):
            continue
        for pattern in _SECRET_PATTERNS:
            if pattern.search(text_value):
                return True
    return False


def _artifact_view(row: MemoryArtifact) -> dict:
    return {
        "artifact_id": row.artifact_id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "session_id": row.session_id,
        "event_id": row.event_id,
        "artifact_kind": row.artifact_kind,
        "storage_mode": row.storage_mode,
        "storage_ref": row.storage_ref,
        "storage_sha256": row.storage_sha256,
        "raw_preserved": row.raw_preserved,
        "byte_size": row.byte_size,
        "token_estimate": row.token_estimate,
        "measurement_kind": row.measurement_kind,
        "visibility_scope": row.visibility_scope,
        "retention_class": row.retention_class,
        "ttl_at": row.ttl_at,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "version": row.version,
    }


def _reference_view(row: MemoryReference) -> dict:
    return {
        "mem_ref_id": row.mem_ref_id,
        "project_id": row.project_id,
        "source_artifact_id": row.source_artifact_id,
        "target_object_type": row.target_object_type,
        "target_object_id": row.target_object_id,
        "relation": row.relation,
        "created_at": row.created_at,
    }


def _audit_secret_rejected(service, actor: ActorContext, project_id: str,
                           object_id: str = "-") -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="memory.secret.rejected",
            object_type="memory_artifact",
            object_id=object_id,
            project_id=project_id,
            payload={"reason": "credential pattern detected"},
        )


def _load_artifact_for_actor(service, session, actor: ActorContext,
                             artifact_id: str) -> MemoryArtifact:
    row = session.get(MemoryArtifact, artifact_id)
    if row is None:
        raise DomainError("memory_artifact_not_found", "memory artifact not found", 404)
    if actor.actor_type != SUPREME:
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == row.project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError(
                "memory_artifact_not_found", "memory artifact not found", 404)
    if actor.actor_type == WORKER and row.visibility_scope == "restricted_test":
        raise DomainError("memory_artifact_not_found", "memory artifact not found", 404)
    return row


def _create_spill_rows(service, session, actor: ActorContext, source: MemoryArtifact,
                       storage_ref: str, storage_sha256: str,
                       byte_size: int, token_estimate) -> MemoryArtifact:
    spill = MemoryArtifact(
        artifact_id=new_id("ART"),
        project_id=source.project_id,
        task_id=source.task_id,
        session_id=source.session_id,
        event_id=source.event_id,
        artifact_kind="spill",
        storage_mode="spill",
        storage_ref=storage_ref,
        storage_sha256=storage_sha256,
        raw_preserved=1,
        byte_size=byte_size,
        token_estimate=token_estimate,
        measurement_kind=source.measurement_kind,
        visibility_scope=source.visibility_scope,
        retention_class=source.retention_class,
        ttl_at=source.ttl_at,
        credential_scan="clean",
        idempotency_key=f"{source.artifact_id}#spill#{new_id('SPL')}",
        created_by=actor.actor_id,
        created_at=now(),
        version=1,
    )
    session.add(spill)
    session.flush()
    session.add(
        MemoryReference(
            mem_ref_id=new_id("MREF"),
            project_id=source.project_id,
            source_artifact_id=spill.artifact_id,
            target_object_type="memory_artifact",
            target_object_id=source.artifact_id,
            relation="spill_of",
            created_at=now(),
        )
    )
    session.flush()
    return spill


def _mark_source_spilled(session, source: MemoryArtifact) -> None:
    if source.storage_mode == "spill":
        return
    session.execute(
        update(MemoryArtifact)
        .where(
            MemoryArtifact.artifact_id == source.artifact_id,
            MemoryArtifact.storage_mode == "inline",
        )
        .values(storage_mode="spill")
    )
    session.flush()
    session.refresh(source)


def _resolve_target(session, target_object_type: str, target_object_id: str,
                    default_project_id: str) -> dict | None:
    if target_object_type == "memory_artifact":
        row = session.get(MemoryArtifact, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id,
                "visibility_scope": row.visibility_scope}
    if target_object_type == "task":
        row = session.get(Task, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "revision":
        row = session.get(TaskRevision, target_object_id)
        if row is None:
            return None
        task = session.get(Task, row.task_id)
        if task is None:
            return None
        return {"project_id": task.project_id, "visibility_scope": None}
    if target_object_type == "event":
        row = session.get(RouterInbox, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id,
                "visibility_scope": row.visibility_scope}
    if target_object_type == "thread":
        row = session.get(EventThread, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id,
                "visibility_scope": row.visibility_scope}
    if target_object_type == "agent_instance":
        row = session.get(AgentInstance, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "agent_session":
        row = session.get(AgentSession, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "async_tool":
        row = session.get(AsyncToolCall, target_object_id)
        if row is None:
            return None
        event = session.get(RouterInbox, row.event_id)
        return {"project_id": row.project_id,
                "visibility_scope": event.visibility_scope if event else None}
    if target_object_type == "delivery":
        row = session.get(EventDelivery, target_object_id)
        if row is None:
            return None
        event = session.get(RouterInbox, row.event_id)
        return {"project_id": row.project_id,
                "visibility_scope": event.visibility_scope if event else None}
    if target_object_type == "evidence":
        if _EVIDENCE_REF_RE.match(target_object_id):
            return {"project_id": None, "visibility_scope": None}
        row = session.get(CapabilityEvidenceRecord, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "audit":
        row = session.execute(
            select(AuditEvent).where(AuditEvent.audit_id == target_object_id)
        ).scalar_one_or_none()
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "git_delivery":
        row = session.get(GitDelivery, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "knowledge_entry":
        row = session.get(KnowledgeEntry, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    if target_object_type == "skill":
        row = session.get(Skill, target_object_id)
        if row is None:
            return None
        return {"project_id": row.project_id, "visibility_scope": None}
    return None


def _validate_foreign_binding(service, session, actor: ActorContext,
                              project_id: str, *, task_id=None,
                              session_id=None, event_id=None) -> None:
    for model, object_id, label in (
        (Task, task_id, "task"),
        (AgentSession, session_id, "agent session"),
        (RouterInbox, event_id, "event"),
    ):
        if object_id is None:
            continue
        row = session.get(model, object_id)
        if row is None:
            raise DomainError("not_found", f"{label} not found", 404)
        if (actor.actor_type == WORKER
                and getattr(row, "visibility_scope", None) == "restricted_test"):
            raise DomainError("not_found", f"{label} not found", 404)
        row_project = getattr(row, "project_id", None)
        if row_project is None or row_project == project_id:
            continue
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == row_project,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                raise DomainError("not_found", f"{label} not found", 404)
        raise DomainError(
            "memory_artifact_scope_violation",
            "memory artifact foreign key must belong to the same project", 422)


def persist_memory_artifact(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    task_id: str | None = None,
    session_id: str | None = None,
    event_id: str | None = None,
    artifact_kind: str,
    storage_ref: str,
    storage_sha256: str,
    byte_size: int,
    token_estimate: int | None = None,
    measurement_kind: str,
    visibility_scope: str,
    retention_class: str,
    ttl_at: str | None = None,
    inline_budget_bytes: int | None = None,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "memory.artifact.write")
    if artifact_kind not in MEMORY_ARTIFACT_KINDS:
        raise DomainError("validation_error", "artifact_kind is invalid", 422)
    _validate_storage_ref(storage_ref)
    _validate_sha256(storage_sha256)
    if not _is_int(byte_size) or byte_size < 0:
        raise DomainError("validation_error", "byte_size must be >= 0", 422)
    if measurement_kind not in MEASUREMENT_KINDS:
        raise DomainError("validation_error", "measurement_kind is invalid", 422)
    if measurement_kind in ("actual", "estimated"):
        if not _is_int(token_estimate) or token_estimate < 0:
            raise DomainError(
                "validation_error",
                "token_estimate is required for actual/estimated measurement", 422)
    elif token_estimate is not None and (
        not _is_int(token_estimate) or token_estimate < 0
    ):
        raise DomainError(
            "validation_error", "token_estimate must be >= 0", 422)
    if visibility_scope not in VISIBILITY_SCOPES:
        raise DomainError("validation_error", "visibility_scope is invalid", 422)
    if retention_class not in RETENTION_CLASSES:
        raise DomainError("validation_error", "retention_class is invalid", 422)
    if retention_class == "ephemeral" and (
        not isinstance(ttl_at, str) or not ttl_at.strip()
    ):
        raise DomainError(
            "validation_error", "ttl_at is required for ephemeral retention", 422)
    if ttl_at is not None and not isinstance(ttl_at, str):
        raise DomainError("validation_error", "ttl_at must be a string", 422)
    budget = DEFAULT_INLINE_BUDGET_BYTES if inline_budget_bytes is None \
        else inline_budget_bytes
    if not _is_int(budget) or not (1 <= budget <= MAX_INLINE_BUDGET_BYTES):
        raise DomainError(
            "validation_error", "inline_budget_bytes out of bounds", 422)
    for name, value in (
        ("task_id", task_id), ("session_id", session_id), ("event_id", event_id),
    ):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise DomainError(
                "validation_error", f"{name} must be a non-empty string", 422)
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    try:
        with service.database.session() as session, session.begin():
            if session.get(Project, project_id) is None:
                raise DomainError("not_found", "project not found", 404)
            _member_or_404(service, session, actor, project_id)
            _authorize_write(
                service, session, actor, "memory.artifact.write", project_id)
            request = {
                "project_id": project_id,
                "task_id": task_id,
                "session_id": session_id,
                "event_id": event_id,
                "artifact_kind": artifact_kind,
                "storage_ref": storage_ref,
                "storage_sha256": storage_sha256,
                "byte_size": byte_size,
                "token_estimate": token_estimate,
                "measurement_kind": measurement_kind,
                "visibility_scope": visibility_scope,
                "retention_class": retention_class,
                "ttl_at": ttl_at,
                "inline_budget_bytes": budget,
                "actor_id": actor.actor_id,
            }
            scope = f"memory.artifact.write:{project_id}"
            existing_idem = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()

            def action() -> dict:
                if _looks_secret(storage_ref):
                    raise DomainError(
                        "memory_secret_forbidden",
                        "credential content must not be persisted", 422)
                _validate_foreign_binding(
                    service, session, actor, project_id,
                    task_id=task_id, session_id=session_id, event_id=event_id)
                artifact_id = new_id("ART")
                initial_mode = "spill" if artifact_kind == "spill" else "inline"
                row = MemoryArtifact(
                    artifact_id=artifact_id,
                    project_id=project_id,
                    task_id=task_id,
                    session_id=session_id,
                    event_id=event_id,
                    artifact_kind=artifact_kind,
                    storage_mode=initial_mode,
                    storage_ref=storage_ref,
                    storage_sha256=storage_sha256,
                    raw_preserved=1,
                    byte_size=byte_size,
                    token_estimate=token_estimate,
                    measurement_kind=measurement_kind,
                    visibility_scope=visibility_scope,
                    retention_class=retention_class,
                    ttl_at=ttl_at,
                    credential_scan="clean",
                    idempotency_key=idempotency_key,
                    created_by=actor.actor_id,
                    created_at=now(),
                    version=1,
                )
                session.add(row)
                session.flush()
                spill = None
                if artifact_kind != "spill" and byte_size > budget:
                    spill = _create_spill_rows(
                        service, session, actor, row, storage_ref,
                        storage_sha256, byte_size, token_estimate)
                    _mark_source_spilled(session, row)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="memory.artifact.persisted",
                    object_type="memory_artifact",
                    object_id=artifact_id,
                    project_id=project_id,
                    payload={
                        "artifact_kind": artifact_kind,
                        "visibility_scope": visibility_scope,
                        "byte_size": byte_size,
                        "auto_spill": spill is not None,
                    },
                )
                session.flush()
                return {
                    "artifact": _artifact_view(row),
                    "spill_artifact_id": spill.artifact_id if spill else None,
                    "spill": _artifact_view(spill) if spill else None,
                }

            result = service._idempotent(
                session, scope, idempotency_key, request, action)
            result["deduped"] = existing_idem is not None
            return result
    except DomainError as exc:
        if exc.code == "memory_secret_forbidden":
            _audit_secret_rejected(service, actor, project_id)
        raise


def spill_memory_artifact(
    service,
    actor: ActorContext,
    artifact_id: str,
    *,
    storage_ref: str,
    storage_sha256: str,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "memory.artifact.spill")
    _validate_storage_ref(storage_ref)
    _validate_sha256(storage_sha256)
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    source_project_id = None
    try:
        with service.database.session() as session, session.begin():
            source = _load_artifact_for_actor(service, session, actor, artifact_id)
            source_project_id = source.project_id
            _authorize_write(
                service, session, actor, "memory.artifact.spill",
                source.project_id)
            request = {
                "artifact_id": source.artifact_id,
                "storage_ref": storage_ref,
                "storage_sha256": storage_sha256,
                "actor_id": actor.actor_id,
            }
            scope = f"memory.artifact.spill:{source.project_id}"
            existing_idem = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()

            def action() -> dict:
                if _looks_secret(storage_ref):
                    raise DomainError(
                        "memory_secret_forbidden",
                        "credential content must not be persisted", 422)
                if storage_sha256 != source.storage_sha256:
                    raise DomainError(
                        "validation_error",
                        "storage_sha256 does not match the source artifact", 422)
                spill = _create_spill_rows(
                    service, session, actor, source, storage_ref,
                    storage_sha256, source.byte_size, source.token_estimate)
                _mark_source_spilled(session, source)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="memory.artifact.spilled",
                    object_type="memory_artifact",
                    object_id=spill.artifact_id,
                    project_id=source.project_id,
                    payload={"source_artifact_id": source.artifact_id},
                )
                session.flush()
                return {
                    "artifact": _artifact_view(spill),
                    "source_artifact_id": source.artifact_id,
                }

            result = service._idempotent(
                session, scope, idempotency_key, request, action)
            result["deduped"] = existing_idem is not None
            return result
    except DomainError as exc:
        if exc.code == "memory_secret_forbidden":
            _audit_secret_rejected(
                service, actor, source_project_id or "-", object_id=artifact_id)
        raise


def get_memory_artifact(service, actor: ActorContext, artifact_id: str) -> dict:
    service._precheck_actor_type(actor, "memory.artifact.read")
    missing = False
    denied = False
    view = None
    with service.database.session() as session:
        try:
            row = _load_artifact_for_actor(service, session, actor, artifact_id)
        except DomainError as exc:
            if exc.code == "memory_artifact_not_found":
                missing = True
                row = None
            else:
                raise
        if not missing:
            role = None
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == row.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                role = membership.project_role if membership is not None else None
            restricted = actor.actor_type == TESTER or role == "tester"
            if restricted:
                from . import gui_views

                if not gui_views.bug_artifact_authorized(session, actor, row):
                    denied = True
                else:
                    service._authorize(
                        session, actor, "memory.artifact.read", row.project_id)
                    view = _artifact_view(row)
            else:
                service._authorize(session, actor, "memory.artifact.read", row.project_id)
                view = _artifact_view(row)
    if missing:
        raise DomainError(
            "memory_artifact_not_found", "memory artifact not found", 404)
    if denied:
        from . import gui_views

        gui_views.audit_restricted_forbidden(service, actor, "memory.artifact.read")
        raise DomainError(
            "memory_artifact_not_found", "memory artifact not found", 404)
    return view


def create_memory_reference(
    service,
    actor: ActorContext,
    artifact_id: str,
    *,
    target_object_type: str,
    target_object_id: str,
    relation: str,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "memory.reference.write")
    if relation not in MEMORY_RELATIONS_EXCLUDING_SPILL:
        raise DomainError(
            "validation_error", "relation is invalid for explicit references", 422)
    if target_object_type not in MEMORY_TARGET_TYPES:
        raise DomainError("validation_error", "target_object_type is invalid", 422)
    _require_non_empty(target_object_id, "target_object_id")
    if (target_object_type == "memory_artifact"
            and target_object_id == artifact_id):
        raise DomainError(
            "validation_error", "self reference is not allowed", 422)
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session, session.begin():
        source = _load_artifact_for_actor(service, session, actor, artifact_id)
        _authorize_write(
            service, session, actor, "memory.reference.write", source.project_id)
        request = {
            "artifact_id": source.artifact_id,
            "target_object_type": target_object_type,
            "target_object_id": target_object_id,
            "relation": relation,
            "actor_id": actor.actor_id,
        }
        scope = f"memory.reference.write:{source.project_id}"
        existing_idem = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action() -> dict:
            target = _resolve_target(
                session, target_object_type, target_object_id, source.project_id)
            if target is None:
                raise DomainError(
                    "memory_artifact_not_found", "target object not found", 404)
            if (actor.actor_type == WORKER
                    and target["visibility_scope"] == "restricted_test"):
                raise DomainError(
                    "memory_artifact_not_found", "target object not found", 404)
            if actor.actor_type != SUPREME and target["project_id"] is not None:
                target_membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == target["project_id"],
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if target_membership is None:
                    raise DomainError(
                        "memory_artifact_not_found", "target object not found", 404)
            if (target["project_id"] is not None
                    and target["project_id"] != source.project_id):
                raise DomainError(
                    "memory_artifact_scope_violation",
                    "memory reference must not cross projects", 422)
            if (target["visibility_scope"] is not None
                    and target["visibility_scope"] != source.visibility_scope):
                raise DomainError(
                    "memory_artifact_scope_violation",
                    "memory reference must not cross visibility scopes", 422)
            existing_edge = session.execute(
                select(MemoryReference).where(
                    MemoryReference.project_id == source.project_id,
                    MemoryReference.source_artifact_id == source.artifact_id,
                    MemoryReference.target_object_type == target_object_type,
                    MemoryReference.target_object_id == target_object_id,
                    MemoryReference.relation == relation,
                )
            ).scalar_one_or_none()
            if existing_edge is not None:
                return {"reference": _reference_view(existing_edge),
                        "reused": True}
            row = MemoryReference(
                mem_ref_id=new_id("MREF"),
                project_id=source.project_id,
                source_artifact_id=source.artifact_id,
                target_object_type=target_object_type,
                target_object_id=target_object_id,
                relation=relation,
                created_at=now(),
            )
            session.add(row)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="memory.reference.created",
                object_type="memory_reference",
                object_id=row.mem_ref_id,
                project_id=source.project_id,
                payload={
                    "source_artifact_id": source.artifact_id,
                    "target_object_type": target_object_type,
                    "target_object_id": target_object_id,
                    "relation": relation,
                },
            )
            return {"reference": _reference_view(row), "reused": False}

        result = service._idempotent(
            session, scope, idempotency_key, request, action)
        result["deduped"] = existing_idem is not None
        return result


def recall_memory(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    anchor_object_type: str,
    anchor_object_id: str,
    task_id: str | None = None,
    session_id: str | None = None,
    max_hops: int = 2,
    max_artifacts: int = 16,
    max_bytes: int = 65536,
) -> dict:
    service._precheck_actor_type(actor, "memory.recall")
    if anchor_object_type not in MEMORY_TARGET_TYPES:
        raise DomainError("validation_error", "anchor_object_type is invalid", 422)
    _require_non_empty(anchor_object_id, "anchor_object_id")
    for name, value in (("task_id", task_id), ("session_id", session_id)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise DomainError(
                "validation_error", f"{name} must be a non-empty string", 422)
    for name, value in (
        ("max_hops", max_hops),
        ("max_artifacts", max_artifacts),
        ("max_bytes", max_bytes),
    ):
        if not _is_int(value):
            raise DomainError(
                "validation_error", f"{name} must be an integer", 422)
        if value <= 0:
            raise DomainError(
                "validation_error", f"{name} must be positive", 422)
        if value > RECALL_HARD_LIMITS[name]:
            raise DomainError(
                "memory_recall_limit_exceeded",
                f"{name} exceeds the hard limit {RECALL_HARD_LIMITS[name]}",
                422,
            )

    with service.database.session() as session, session.begin():
        if session.get(Project, project_id) is None:
            raise DomainError("not_found", "project not found", 404)
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "memory.recall", project_id)

        collected: list[MemoryArtifact] = []
        seen: set[str] = set()
        object_seen: set[tuple[str, str]] = set()
        state = {"budget": max_bytes, "truncated": False}

        def _visible(row: MemoryArtifact) -> bool:
            if row.project_id != project_id:
                return False
            if actor.actor_type == WORKER and row.visibility_scope == "restricted_test":
                return False
            if task_id is not None and row.task_id != task_id:
                return False
            if session_id is not None and row.session_id != session_id:
                return False
            return True

        def _consider(row: MemoryArtifact) -> bool:
            if row.artifact_id in seen or not _visible(row):
                return False
            if len(collected) >= max_artifacts:
                state["truncated"] = True
                return False
            if row.byte_size > state["budget"]:
                state["truncated"] = True
                return False
            seen.add(row.artifact_id)
            state["budget"] -= row.byte_size
            collected.append(row)
            return True

        def _object_neighbors(object_type: str, object_id: str) -> list[tuple[str, str]]:
            if object_type not in (
                    "event", "thread", "task", "revision", "agent_instance",
                    "agent_session", "async_tool", "delivery", "evidence",
                    "audit", "git_delivery"):
                return []
            rows = session.execute(
                select(EventReference).where(
                    EventReference.project_id == project_id,
                    or_(
                        and_(
                            EventReference.source_object_type == object_type,
                            EventReference.source_object_id == object_id,
                        ),
                        and_(
                            EventReference.target_object_type == object_type,
                            EventReference.target_object_id == object_id,
                        ),
                    ),
                )
            ).scalars().all()
            neighbors: set[tuple[str, str]] = set()
            for ref in rows:
                if (ref.source_object_type == object_type
                        and ref.source_object_id == object_id):
                    neighbors.add((ref.target_object_type, ref.target_object_id))
                else:
                    neighbors.add((ref.source_object_type, ref.source_object_id))
            return sorted(neighbors)

        def _event_visible(event_id: str) -> bool:
            row = session.get(RouterInbox, event_id)
            if row is None or row.project_id != project_id:
                return False
            if actor.actor_type == WORKER and row.visibility_scope == "restricted_test":
                return False
            return True

        def _collect_event_artifacts(event_id: str) -> list[str]:
            if not _event_visible(event_id):
                return []
            rows = session.execute(
                select(MemoryArtifact).where(
                    MemoryArtifact.project_id == project_id,
                    MemoryArtifact.event_id == event_id,
                ).order_by(MemoryArtifact.artifact_id)
            ).scalars().all()
            added: list[str] = []
            for row in rows:
                if row.artifact_id not in seen and _consider(row):
                    added.append(row.artifact_id)
            return added

        def _artifact_unseen_visible(row) -> bool:
            return (row is not None and row.artifact_id not in seen
                    and _visible(row))

        def _event_reaches_unseen_artifact(event_id: str,
                                           visited: set[str]) -> bool:
            if event_id in visited or not _event_visible(event_id):
                return False
            visited.add(event_id)
            rows = session.execute(
                select(MemoryArtifact).where(
                    MemoryArtifact.project_id == project_id,
                    MemoryArtifact.event_id == event_id,
                )
            ).scalars().all()
            if any(_artifact_unseen_visible(row) for row in rows):
                return True
            for neighbor_type, neighbor_id in _object_neighbors(
                    "event", event_id):
                if neighbor_type == "event":
                    if _event_reaches_unseen_artifact(neighbor_id, visited):
                        return True
                elif neighbor_type == "memory_artifact":
                    row = session.get(MemoryArtifact, neighbor_id)
                    if _artifact_unseen_visible(row):
                        return True
            return False

        artifact_frontier: list[str] = []
        event_frontier: list[str] = []

        def _push_next_event(event_id: str, bucket: list[str]) -> None:
            if not _event_visible(event_id):
                return
            key = ("event", event_id)
            if key in object_seen:
                return
            object_seen.add(key)
            bucket.append(event_id)

        def _enqueue_event(event_id: str) -> None:
            _push_next_event(event_id, event_frontier)

        def _artifact_has_pending(artifact_id: str) -> bool:
            out_edges = session.execute(
                select(MemoryReference).where(
                    MemoryReference.project_id == project_id,
                    MemoryReference.source_artifact_id == artifact_id,
                    MemoryReference.target_object_type == "memory_artifact",
                )
            ).scalars().all()
            for ref in out_edges:
                nrow = session.get(MemoryArtifact, ref.target_object_id)
                if (nrow is not None and nrow.artifact_id not in seen
                        and _visible(nrow)):
                    return True
            in_edges = session.execute(
                select(MemoryReference).where(
                    MemoryReference.project_id == project_id,
                    MemoryReference.target_object_type == "memory_artifact",
                    MemoryReference.target_object_id == artifact_id,
                )
            ).scalars().all()
            for ref in in_edges:
                nrow = session.get(MemoryArtifact, ref.source_artifact_id)
                if (nrow is not None and nrow.artifact_id not in seen
                        and _visible(nrow)):
                    return True
            row = session.get(MemoryArtifact, artifact_id)
            if row is not None and row.event_id is not None:
                if ("event", row.event_id) not in object_seen:
                    if _event_reaches_unseen_artifact(row.event_id, set()):
                        return True
            return False

        def _event_has_pending(event_id: str) -> bool:
            for neighbor_type, neighbor_id in _object_neighbors(
                    "event", event_id):
                if neighbor_type == "event":
                    if (("event", neighbor_id) not in object_seen
                            and _event_reaches_unseen_artifact(
                                neighbor_id, set())):
                        return True
                elif neighbor_type == "memory_artifact":
                    row = session.get(MemoryArtifact, neighbor_id)
                    if _artifact_unseen_visible(row):
                        return True
            rows = session.execute(
                select(MemoryArtifact).where(
                    MemoryArtifact.project_id == project_id,
                    MemoryArtifact.event_id == event_id,
                )
            ).scalars().all()
            for row in rows:
                if _artifact_unseen_visible(row):
                    return True
            return False

        if anchor_object_type == "memory_artifact":
            anchor_row = session.get(MemoryArtifact, anchor_object_id)
            if anchor_row is None:
                raise DomainError(
                    "memory_artifact_not_found", "memory artifact not found", 404)
            if anchor_row.project_id != project_id:
                raise DomainError(
                    "memory_artifact_not_found", "memory artifact not found", 404)
            if (actor.actor_type == WORKER
                    and anchor_row.visibility_scope == "restricted_test"):
                raise DomainError(
                    "memory_artifact_not_found", "memory artifact not found", 404)
            if anchor_row.artifact_id not in seen:
                artifact_frontier.append(anchor_row.artifact_id)
            _consider(anchor_row)
            if anchor_row.event_id is not None:
                _enqueue_event(anchor_row.event_id)
        elif anchor_object_type == "event":
            anchor = _resolve_target(
                session, "event", anchor_object_id, project_id)
            if anchor is None or anchor["project_id"] != project_id:
                raise DomainError("not_found", "anchor object not found", 404)
            if (actor.actor_type == WORKER
                    and anchor["visibility_scope"] == "restricted_test"):
                raise DomainError("not_found", "anchor object not found", 404)
            anchor_refs = session.execute(
                select(MemoryReference).where(
                    MemoryReference.project_id == project_id,
                    MemoryReference.target_object_type == "event",
                    MemoryReference.target_object_id == anchor_object_id,
                ).order_by(MemoryReference.source_artifact_id)
            ).scalars().all()
            for ref in anchor_refs:
                row = session.get(MemoryArtifact, ref.source_artifact_id)
                if (row is not None and row.artifact_id not in seen
                        and _consider(row)):
                    artifact_frontier.append(row.artifact_id)
            artifact_frontier.extend(
                _collect_event_artifacts(anchor_object_id))
            _enqueue_event(anchor_object_id)
        else:
            anchor = _resolve_target(
                session, anchor_object_type, anchor_object_id, project_id)
            if anchor is None:
                raise DomainError("not_found", "anchor object not found", 404)
            if (anchor["project_id"] is not None
                    and anchor["project_id"] != project_id):
                raise DomainError("not_found", "anchor object not found", 404)
            if (actor.actor_type == WORKER
                    and anchor["visibility_scope"] == "restricted_test"):
                raise DomainError("not_found", "anchor object not found", 404)
            anchor_refs = session.execute(
                select(MemoryReference).where(
                    MemoryReference.project_id == project_id,
                    MemoryReference.target_object_type == anchor_object_type,
                    MemoryReference.target_object_id == anchor_object_id,
                ).order_by(MemoryReference.source_artifact_id)
            ).scalars().all()
            for ref in anchor_refs:
                row = session.get(MemoryArtifact, ref.source_artifact_id)
                if row is not None and row.artifact_id not in seen and _consider(row):
                    artifact_frontier.append(row.artifact_id)
            for neighbor_type, neighbor_id in _object_neighbors(
                    anchor_object_type, anchor_object_id):
                if neighbor_type == "event":
                    _enqueue_event(neighbor_id)
                elif neighbor_type == "memory_artifact":
                    row = session.get(MemoryArtifact, neighbor_id)
                    if (row is not None and row.artifact_id not in seen
                            and _consider(row)):
                        artifact_frontier.append(row.artifact_id)

        hops = 0
        while hops < max_hops and (artifact_frontier or event_frontier):
            hops += 1
            next_artifacts: list[str] = []
            next_events: list[str] = []

            for artifact_id in sorted(artifact_frontier):
                neighbor_ids: set[str] = set()
                out_edges = session.execute(
                    select(MemoryReference).where(
                        MemoryReference.project_id == project_id,
                        MemoryReference.source_artifact_id == artifact_id,
                        MemoryReference.target_object_type == "memory_artifact",
                    )
                ).scalars().all()
                for ref in out_edges:
                    neighbor_ids.add(ref.target_object_id)
                in_edges = session.execute(
                    select(MemoryReference).where(
                        MemoryReference.project_id == project_id,
                        MemoryReference.target_object_type == "memory_artifact",
                        MemoryReference.target_object_id == artifact_id,
                    )
                ).scalars().all()
                for ref in in_edges:
                    neighbor_ids.add(ref.source_artifact_id)
                for neighbor_id in sorted(neighbor_ids):
                    row = session.get(MemoryArtifact, neighbor_id)
                    if (row is not None and row.artifact_id not in seen
                            and _consider(row)):
                        next_artifacts.append(row.artifact_id)
                        if row.event_id is not None:
                            _push_next_event(row.event_id, next_events)
                source_row = session.get(MemoryArtifact, artifact_id)
                if source_row is not None and source_row.event_id is not None:
                    _push_next_event(source_row.event_id, next_events)

            for event_id in sorted(event_frontier):
                for neighbor_type, neighbor_id in _object_neighbors(
                        "event", event_id):
                    if neighbor_type == "event":
                        _push_next_event(neighbor_id, next_events)
                        next_artifacts.extend(
                            _collect_event_artifacts(neighbor_id))
                    elif neighbor_type == "memory_artifact":
                        row = session.get(MemoryArtifact, neighbor_id)
                        if (row is not None and row.artifact_id not in seen
                                and _consider(row)):
                            next_artifacts.append(row.artifact_id)
                next_artifacts.extend(_collect_event_artifacts(event_id))

            artifact_frontier = next_artifacts
            event_frontier = next_events

        if hops >= max_hops:
            if any(_artifact_has_pending(aid) for aid in artifact_frontier):
                state["truncated"] = True
            elif any(_event_has_pending(eid) for eid in event_frontier):
                state["truncated"] = True

        return {
            "project_id": project_id,
            "anchor_object_type": anchor_object_type,
            "anchor_object_id": anchor_object_id,
            "artifacts": [_artifact_view(row) for row in collected],
            "count": len(collected),
            "truncated": state["truncated"],
            "hops": hops,
        }


# ---------------------------------------------------------------------------
# P4-S3 Session 上下文状态与计量：按需初始化、软/硬阈值状态机与 016 协同
# ---------------------------------------------------------------------------

CONTEXT_BLOCKED_STATES = ("rotation_required", "rotated", "blocked")


def _context_state_view(row: SessionContextState) -> dict:
    return {
        "session_id": row.session_id,
        "project_id": row.project_id,
        "profile_id": row.profile_id,
        "difficulty": row.difficulty,
        "config_id": row.config_id,
        "context_capacity_tokens": row.context_capacity_tokens,
        "output_reserve_tokens": row.output_reserve_tokens,
        "soft_compress_tokens": row.soft_compress_tokens,
        "hard_rotate_tokens": row.hard_rotate_tokens,
        "used_tokens": row.used_tokens,
        "conservative_upper_bound_tokens": row.conservative_upper_bound_tokens,
        "measurement_kind": row.measurement_kind,
        "state": row.state,
        "last_checkpoint_id": row.last_checkpoint_id,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _load_session_for_actor(
    service, session, actor: ActorContext, session_id: str
) -> AgentSession:
    """Session 存在性与项目成员统一按 ``session_not_found``(404) 隐藏。

    契约 §5.6：身份预检（403）→ 形式校验（422）→ 项目/对象存在性与归属
    （404，跨项目同 404）→ 授权（403）。这里把“不存在”与“非项目成员”收敛
    为同一 404，避免以状态差异探测跨项目 Session。
    """
    sess = session.get(AgentSession, session_id)
    if sess is None:
        raise DomainError("session_not_found", "session not found", 404)
    if actor.actor_type != SUPREME:
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == sess.project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError("session_not_found", "session not found", 404)
    return sess


def _resolve_difficulty_for_session(session, sess: AgentSession) -> str:
    """按 §1.2.5 确定性选难度；任何证据缺失一律保守 D3。

    只认 ``tasks.current_revision_id`` 指向的修订上 ``superseded_by IS NULL``
    的唯一 active 评估；绝不在多修订行中任取。
    """
    if sess.task_id is None:
        return "D3"
    task = session.get(Task, sess.task_id)
    if task is None or task.current_revision_id is None:
        return "D3"
    assessment = session.execute(
        select(ContextAssessment).where(
            ContextAssessment.task_id == sess.task_id,
            ContextAssessment.revision_id == task.current_revision_id,
            ContextAssessment.superseded_by.is_(None),
        )
    ).scalar_one_or_none()
    if assessment is None:
        return "D3"
    return assessment.difficulty


def _resolve_initial_budget(session, profile: AgentProfile, difficulty: str) -> dict:
    """初始化取最新配置或冻结默认矩阵（不依赖调用方显式 policy_version）。"""
    row = session.execute(
        select(SessionBudgetConfig)
        .where(
            SessionBudgetConfig.project_id == profile.project_id,
            SessionBudgetConfig.profile_id == profile.id,
            SessionBudgetConfig.difficulty == difficulty,
        )
        .order_by(
            SessionBudgetConfig.created_at.desc(),
            SessionBudgetConfig.config_id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()
    if row is not None:
        return {
            "config_id": row.config_id,
            "context_capacity_tokens": row.context_capacity_tokens,
            "output_reserve_tokens": row.output_reserve_tokens,
            "soft_compress_tokens": (
                row.context_capacity_tokens * row.soft_compress_ratio // 100),
            "hard_rotate_tokens": (
                row.context_capacity_tokens * row.hard_rotate_ratio // 100),
        }
    tier = _profile_tier(profile)
    capacity = DEFAULT_CAPACITY_TOKENS[tier][difficulty]
    output_reserve = DEFAULT_OUTPUT_RESERVE_TOKENS[tier][difficulty]
    return {
        "config_id": None,
        "context_capacity_tokens": capacity,
        "output_reserve_tokens": output_reserve,
        "soft_compress_tokens": capacity * DEFAULT_SOFT_COMPRESS_RATIO // 100,
        "hard_rotate_tokens": capacity * DEFAULT_HARD_ROTATE_RATIO // 100,
    }


def _ensure_context_state(session, sess: AgentSession) -> SessionContextState:
    """按需原子初始化 ``session_context_states``。

    并发首次初始化以 ``session_id`` 主键唯一约束收敛；败者在 savepoint
    回滚后按已存在行重读，不产生第二行或半笔状态。
    """
    existing = session.get(SessionContextState, sess.id)
    if existing is not None:
        return existing
    profile = session.get(AgentProfile, sess.profile_id)
    if profile is None:
        raise DomainError("session_not_found", "session not found", 404)
    difficulty = _resolve_difficulty_for_session(session, sess)
    budget = _resolve_initial_budget(session, profile, difficulty)
    row = SessionContextState(
        session_id=sess.id,
        project_id=sess.project_id,
        profile_id=sess.profile_id,
        difficulty=difficulty,
        config_id=budget["config_id"],
        context_capacity_tokens=budget["context_capacity_tokens"],
        output_reserve_tokens=budget["output_reserve_tokens"],
        soft_compress_tokens=budget["soft_compress_tokens"],
        hard_rotate_tokens=budget["hard_rotate_tokens"],
        used_tokens=0,
        conservative_upper_bound_tokens=None,
        measurement_kind="unknown",
        state="normal",
        last_checkpoint_id=None,
        updated_at=now(),
        version=1,
    )
    # ``database.py`` 的 ``_CoreGuardSession`` 只允许一次显式 ``begin()``，
    # 其覆盖签名不接受 ``nested``；SAVEPOINT 不是 split write transaction，
    # 这里直接走 SQLAlchemy 父类的 ``Session.begin(nested=True)``。
    nested = OrmSession.begin(session, nested=True)
    try:
        session.add(row)
        session.flush()
    except IntegrityError:
        nested.rollback()
        if row in session:
            session.expunge(row)
        existing = session.get(SessionContextState, sess.id)
        if existing is None:
            raise
        return existing
    else:
        nested.commit()
    return row


def get_session_context_state(
    service, actor: ActorContext, session_id: str
) -> dict:
    service._precheck_actor_type(actor, "memory.context.read")
    with service.database.session() as session, session.begin():
        sess = _load_session_for_actor(service, session, actor, session_id)
        service._authorize(
            session, actor, "memory.context.read", sess.project_id)
        row = _ensure_context_state(session, sess)
        return _context_state_view(row)


def _validate_context_usage_form(
    measurement_kind,
    used_tokens,
    conservative_upper_bound_tokens,
    expected_version,
) -> None:
    def reject(message: str) -> None:
        raise DomainError("validation_error", message, 422)

    if measurement_kind not in MEASUREMENT_KINDS:
        reject("measurement_kind is invalid")
    if used_tokens is not None and (
        isinstance(used_tokens, bool)
        or not isinstance(used_tokens, int)
        or used_tokens < 0
    ):
        reject("used_tokens must be a non-negative integer")
    if conservative_upper_bound_tokens is not None and (
        isinstance(conservative_upper_bound_tokens, bool)
        or not isinstance(conservative_upper_bound_tokens, int)
        or conservative_upper_bound_tokens < 0
    ):
        reject("conservative_upper_bound_tokens must be a non-negative integer")
    if expected_version is not None and (
        isinstance(expected_version, bool)
        or not isinstance(expected_version, int)
        or expected_version < 1
    ):
        reject("expected_version must be an integer >= 1")
    if measurement_kind in ("actual", "estimated") and used_tokens is None:
        reject("used_tokens is required for actual/estimated measurement")
    if measurement_kind == "unknown":
        if conservative_upper_bound_tokens is None:
            raise DomainError(
                "context_budget_unknown",
                "conservative_upper_bound_tokens is required for unknown measurement",
                422,
            )
        if (used_tokens is not None
                and used_tokens > conservative_upper_bound_tokens):
            reject("used_tokens must not exceed the conservative upper bound")


def record_context_usage(
    service,
    actor: ActorContext,
    session_id: str,
    *,
    used_tokens: int | None = None,
    measurement_kind: str,
    conservative_upper_bound_tokens: int | None = None,
    expected_version: int | None = None,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "memory.context.record")
    _validate_context_usage_form(
        measurement_kind, used_tokens,
        conservative_upper_bound_tokens, expected_version)
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session, session.begin():
        sess = _load_session_for_actor(service, session, actor, session_id)
        _authorize_write(
            service, session, actor, "memory.context.record", sess.project_id)
        scope = f"memory.context.record:{sess.project_id}:{session_id}"
        request = {
            "session_id": session_id,
            "used_tokens": used_tokens,
            "measurement_kind": measurement_kind,
            "conservative_upper_bound_tokens": conservative_upper_bound_tokens,
            "expected_version": expected_version,
            "actor_id": actor.actor_id,
        }
        existing_idem = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action() -> dict:
            if sess.status != "active":
                raise DomainError(
                    "context_budget_exceeded",
                    "inactive session no longer accepts context usage",
                    409,
                )
            row = _ensure_context_state(session, sess)
            if row.state in CONTEXT_BLOCKED_STATES:
                raise DomainError(
                    "context_budget_exceeded",
                    "session context budget no longer accepts usage",
                    409,
                )
            if expected_version is not None and expected_version != row.version:
                raise DomainError(
                    "session_context_stale",
                    "session context state version is stale",
                    409,
                )
            current_kind = row.measurement_kind
            if current_kind == "actual" and measurement_kind in (
                    "estimated", "unknown"):
                raise DomainError(
                    "validation_error",
                    "measurement_kind cannot be downgraded from actual", 422)
            if current_kind == "estimated" and measurement_kind == "unknown":
                raise DomainError(
                    "validation_error",
                    "measurement_kind cannot be downgraded from estimated", 422)

            if measurement_kind == "actual":
                if used_tokens < row.used_tokens:
                    raise DomainError(
                        "validation_error",
                        "used_tokens must not decrease within a session", 422)
                next_used = used_tokens
                next_upper = None
            elif measurement_kind == "estimated":
                ceiled = (used_tokens * 110 + 99) // 100
                next_used = max(row.used_tokens, ceiled)
                next_upper = None
            else:
                current_upper = row.conservative_upper_bound_tokens
                if (current_upper is not None
                        and conservative_upper_bound_tokens < current_upper):
                    raise DomainError(
                        "validation_error",
                        "conservative upper bound must not decrease", 422)
                next_upper = conservative_upper_bound_tokens
                next_used = max(row.used_tokens, next_upper)

            if next_used > row.context_capacity_tokens:
                raise DomainError(
                    "context_usage_overrun",
                    "used_tokens exceeds the session capacity",
                    409,
                )
            if next_used >= row.hard_rotate_tokens:
                next_state = "rotation_required"
            elif next_used >= row.soft_compress_tokens:
                next_state = "compress_pending"
            else:
                next_state = row.state

            result = session.execute(
                update(SessionContextState)
                .where(
                    SessionContextState.session_id == row.session_id,
                    SessionContextState.version == row.version,
                )
                .values(
                    used_tokens=next_used,
                    conservative_upper_bound_tokens=next_upper,
                    measurement_kind=measurement_kind,
                    state=next_state,
                    updated_at=now(),
                    version=SessionContextState.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "session_context_stale",
                    "session context state was updated concurrently",
                    409,
                )
            session.refresh(row)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="memory.context.usage_recorded",
                object_type="session_context_state",
                object_id=row.session_id,
                project_id=sess.project_id,
                payload={
                    "used_tokens": row.used_tokens,
                    "measurement_kind": row.measurement_kind,
                    "state": row.state,
                    "version": row.version,
                },
            )
            return _context_state_view(row)

        result = service._idempotent(
            session, scope, idempotency_key, request, action)
        result["deduped"] = existing_idem is not None
        return result


# ---------------------------------------------------------------------------
# P4-S4 Session 检查点、强制轮转、标准交接包与恢复
# ---------------------------------------------------------------------------

HANDOFF_STRING_FIELDS = ("goal_acceptance_ref", "git_sha")
HANDOFF_LIST_FIELDS = (
    "changed_refs", "evidence_refs", "unfinished", "knowledge_refs",
    "spill_refs", "pending_external_side_effects")
HANDOFF_REQUIRED_FIELDS = (
    HANDOFF_STRING_FIELDS + HANDOFF_LIST_FIELDS + ("environment",))
HANDOFF_TERMINAL_TASK_STATES = (
    "completed", "cancelled", "archived", "failed")


class _RecoveryBlocked(Exception):
    """内部信号：恢复校验失败，需在独立事务落 ``blocked`` 后再返 409。"""

    def __init__(self, reason: str, *, already: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.already = already


class _AsyncMandateRejected(Exception):
    """内部信号：绑定 Mandate 失效，退出写锁后独立审计并返 403。"""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details


def _persist_async_mandate_rejected(service, actor: ActorContext,
                                    project_id: str, handoff_id: str,
                                    exc: _AsyncMandateRejected) -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="async.mandate.rejected",
            object_type="session_handoff_packet",
            object_id=handoff_id,
            project_id=project_id,
            payload={
                "code": "async_mandate_invalid",
                "reason": exc.message,
                **(exc.details or {}),
            },
        )


def _checkpoint_view(row: SessionCheckpoint) -> dict:
    return {
        "checkpoint_id": row.checkpoint_id,
        "project_id": row.project_id,
        "session_id": row.session_id,
        "artifact_id": row.artifact_id,
        "checkpoint_seq": row.checkpoint_seq,
        "idempotency_key": row.idempotency_key,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "version": row.version,
    }


def _handoff_view(row: SessionHandoffPacket) -> dict:
    return {
        "handoff_id": row.handoff_id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "mandate_id": row.mandate_id,
        "previous_session_id": row.previous_session_id,
        "new_session_id": row.new_session_id,
        "old_lease_end_proof": row.old_lease_end_proof,
        "goal_acceptance_ref": row.goal_acceptance_ref,
        "git_sha": row.git_sha,
        "changed_refs_json": row.changed_refs_json,
        "evidence_refs_json": row.evidence_refs_json,
        "unfinished_json": row.unfinished_json,
        "environment_json": row.environment_json,
        "knowledge_refs_json": row.knowledge_refs_json,
        "spill_refs_json": row.spill_refs_json,
        "pending_external_side_effects_json": (
            row.pending_external_side_effects_json),
        "credential_scan": row.credential_scan,
        "recovery_status": row.recovery_status,
        "blocked_reason": row.blocked_reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _validate_handoff_packet(packet) -> dict:
    if not isinstance(packet, dict):
        raise DomainError(
            "validation_error", "handoff_packet must be an object", 422)
    if "new_session_id" in packet:
        raise DomainError(
            "validation_error",
            "new_session_id is issued by the server and must not be supplied",
            422)
    for name in HANDOFF_REQUIRED_FIELDS:
        if name not in packet or packet[name] is None:
            raise DomainError(
                "session_handoff_incomplete",
                f"handoff_packet.{name} is required", 422)
    for name in HANDOFF_STRING_FIELDS:
        value = packet[name]
        if not isinstance(value, str) or not value.strip():
            raise DomainError(
                "session_handoff_incomplete",
                f"handoff_packet.{name} is required", 422)
    for name in HANDOFF_LIST_FIELDS:
        value = packet[name]
        if not isinstance(value, list) or any(
            not isinstance(item, str) or not item.strip() for item in value
        ):
            raise DomainError(
                "validation_error",
                f"handoff_packet.{name} must be a list of strings", 422)
    environment = packet["environment"]
    if not isinstance(environment, dict):
        raise DomainError(
            "validation_error",
            "handoff_packet.environment must be an object", 422)
    return packet


def _spill_ref_ids(raw) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    ids = []
    for item in parsed:
        if isinstance(item, str) and item:
            ids.append(item)
        elif isinstance(item, dict) and isinstance(
                item.get("artifact_id"), str):
            ids.append(item["artifact_id"])
    return ids


def _session_has_restricted_artifact(session, session_id: str) -> bool:
    return session.execute(
        select(MemoryArtifact.artifact_id).where(
            MemoryArtifact.session_id == session_id,
            MemoryArtifact.visibility_scope == "restricted_test",
        ).limit(1)
    ).first() is not None


def _handoff_restricted_for_worker(session, packet: SessionHandoffPacket) -> bool:
    for session_id in (packet.previous_session_id, packet.new_session_id):
        if _session_has_restricted_artifact(session, session_id):
            return True
    refs: list[str] = []
    for raw in (
        packet.spill_refs_json,
        packet.evidence_refs_json,
        packet.changed_refs_json,
        packet.knowledge_refs_json,
    ):
        refs.extend(_spill_ref_ids(raw))
    for ref in refs:
        artifact = session.get(MemoryArtifact, ref)
        if (artifact is not None
                and artifact.visibility_scope == "restricted_test"):
            return True
    return False


def _load_handoff_for_actor(
    service, session, actor: ActorContext, handoff_id: str
) -> SessionHandoffPacket:
    row = session.get(SessionHandoffPacket, handoff_id)
    if row is None:
        raise DomainError(
            "session_handoff_not_found", "session handoff not found", 404)
    if actor.actor_type != SUPREME:
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == row.project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError(
                "session_handoff_not_found", "session handoff not found", 404)
    return row


def _audit_handoff_secret_rejected(service, actor: ActorContext,
                                   project_id: str, object_id: str = "-") -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="memory.handoff.secret_rejected",
            object_type="session_handoff_packet",
            object_id=object_id,
            project_id=project_id,
            payload={"reason": "credential pattern detected"},
        )


def _audit_checkpoint_secret_rejected(
    service, actor: ActorContext, project_id: str, object_id: str = "-"
) -> None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="memory.artifact.secret_rejected",
            object_type="session_checkpoint",
            object_id=object_id,
            project_id=project_id,
            payload={"reason": "credential pattern detected"},
        )


def _persist_handoff_blocked(
    service, handoff_id: str, reason: str
) -> dict | None:
    with service.database.session(allow_reentrant=True) as session, session.begin():
        row = session.get(SessionHandoffPacket, handoff_id)
        if row is None:
            return None
        if row.recovery_status != "pending":
            return _handoff_view(row)
        row.recovery_status = "blocked"
        row.blocked_reason = reason[:2000]
        row.updated_at = now()
        row.version += 1
        service._audit(
            session,
            actor_type="system",
            actor_id="system",
            action="session.handoff.blocked",
            object_type="session_handoff_packet",
            object_id=handoff_id,
            project_id=row.project_id,
            payload={"reason": row.blocked_reason},
        )
        session.flush()
        return _handoff_view(row)


def checkpoint_session(
    service,
    actor: ActorContext,
    session_id: str,
    *,
    checkpoint_ref: str,
    checkpoint_sha256: str,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "session.checkpoint.write")
    _validate_storage_ref(checkpoint_ref)
    _validate_sha256(checkpoint_sha256, "checkpoint_sha256")
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    project_id_for_audit: str | None = None
    try:
        with service.database.session() as session, session.begin():
            sess = _load_session_for_actor(service, session, actor, session_id)
            project_id_for_audit = sess.project_id
            _authorize_write(
                service, session, actor, "session.checkpoint.write",
                sess.project_id)
            request = {
                "session_id": sess.id,
                "checkpoint_ref": checkpoint_ref,
                "checkpoint_sha256": checkpoint_sha256,
                "actor_id": actor.actor_id,
            }
            scope = f"session.checkpoint.write:{sess.project_id}:{sess.id}"
            existing_idem = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()

            def action() -> dict:
                if sess.status != "active":
                    raise DomainError(
                        "context_budget_exceeded",
                        "inactive session no longer accepts context usage",
                        409)
                if _looks_secret(checkpoint_ref):
                    raise DomainError(
                        "memory_secret_forbidden",
                        "credential content must not be persisted", 422)
                state = _ensure_context_state(session, sess)
                if state.state in ("rotated", "blocked"):
                    raise DomainError(
                        "context_budget_exceeded",
                        "session context no longer accepts checkpoints", 409)
                duplicate = session.execute(
                    select(SessionCheckpoint).where(
                        SessionCheckpoint.project_id == sess.project_id,
                        SessionCheckpoint.idempotency_key == idempotency_key,
                    )
                ).scalar_one_or_none()
                if duplicate is not None:
                    raise DomainError(
                        "idempotency_conflict",
                        "the same idempotency key was used with a different payload",
                        409)
                ts = now()
                artifact = MemoryArtifact(
                    artifact_id=new_id("ART"),
                    project_id=sess.project_id,
                    task_id=sess.task_id,
                    session_id=sess.id,
                    event_id=None,
                    artifact_kind="checkpoint",
                    storage_mode="inline",
                    storage_ref=checkpoint_ref,
                    storage_sha256=checkpoint_sha256,
                    raw_preserved=1,
                    byte_size=len(checkpoint_ref.encode("utf-8")),
                    token_estimate=None,
                    measurement_kind="unknown",
                    visibility_scope="project_internal",
                    retention_class="session",
                    ttl_at=None,
                    credential_scan="clean",
                    idempotency_key=f"checkpoint:{new_id('CPART')}",
                    created_by=actor.actor_id,
                    created_at=ts,
                    version=1,
                )
                session.add(artifact)
                session.flush()
                last_seq = session.execute(
                    select(SessionCheckpoint.checkpoint_seq).where(
                        SessionCheckpoint.session_id == sess.id,
                    ).order_by(
                        SessionCheckpoint.checkpoint_seq.desc()
                    ).limit(1)
                ).scalar_one_or_none()
                checkpoint = SessionCheckpoint(
                    checkpoint_id=new_id("CP"),
                    project_id=sess.project_id,
                    session_id=sess.id,
                    artifact_id=artifact.artifact_id,
                    checkpoint_seq=(last_seq or 0) + 1,
                    idempotency_key=idempotency_key,
                    created_by=actor.actor_id,
                    created_at=ts,
                    version=1,
                )
                session.add(checkpoint)
                session.flush()
                refreshed = session.execute(
                    update(SessionContextState)
                    .where(
                        SessionContextState.session_id == sess.id,
                        SessionContextState.version == state.version,
                    )
                    .values(
                        last_checkpoint_id=checkpoint.checkpoint_id,
                        updated_at=ts,
                        version=state.version + 1,
                    )
                )
                if refreshed.rowcount != 1:
                    raise DomainError(
                        "session_context_stale",
                        "session context state was updated concurrently", 409)
                session.refresh(state)

                spills = []
                sources = session.execute(
                    select(MemoryArtifact).where(
                        MemoryArtifact.session_id == sess.id,
                        MemoryArtifact.artifact_kind == "raw",
                        MemoryArtifact.storage_mode == "inline",
                        MemoryArtifact.byte_size > DEFAULT_INLINE_BUDGET_BYTES,
                    )
                ).scalars().all()
                for source in sources:
                    _create_spill_rows(
                        service, session, actor, source,
                        source.storage_ref, source.storage_sha256,
                        source.byte_size, source.token_estimate)
                    _mark_source_spilled(session, source)
                    spills.append(source.artifact_id)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="session.checkpoint.created",
                    object_type="session_checkpoint",
                    object_id=checkpoint.checkpoint_id,
                    project_id=sess.project_id,
                    payload={
                        "session_id": sess.id,
                        "checkpoint_seq": checkpoint.checkpoint_seq,
                        "spills": spills,
                    },
                )
                session.flush()
                return {
                    "checkpoint": _checkpoint_view(checkpoint),
                    "artifact": _artifact_view(artifact),
                    "spills": spills,
                    "deduped": False,
                }

            result = service._idempotent(
                session, scope, idempotency_key, request, action)
            result["deduped"] = existing_idem is not None
            return result
    except DomainError as exc:
        if exc.code == "memory_secret_forbidden":
            _audit_checkpoint_secret_rejected(
                service, actor, project_id_for_audit or "-", session_id)
        raise
    except IntegrityError:
        raise DomainError(
            "idempotency_conflict",
            "the same idempotency key was used with a different payload",
            409)


def list_session_checkpoints(
    service,
    actor: ActorContext,
    session_id: str,
    *,
    limit: int = 50,
) -> dict:
    service._precheck_actor_type(actor, "session.checkpoint.read")
    if not _is_int(limit) or not (1 <= limit <= 200):
        raise DomainError("validation_error", "limit must be 1..200", 422)
    with service.database.session() as session, session.begin():
        sess = _load_session_for_actor(service, session, actor, session_id)
        service._authorize(
            session, actor, "session.checkpoint.read", sess.project_id)
        if (actor.actor_type == WORKER
                and _session_has_restricted_artifact(session, sess.id)):
            raise DomainError("session_not_found", "session not found", 404)
        rows = session.execute(
            select(SessionCheckpoint).where(
                SessionCheckpoint.session_id == sess.id,
            ).order_by(
                SessionCheckpoint.checkpoint_seq.asc()
            ).limit(limit)
        ).scalars().all()
        return {
            "checkpoints": [_checkpoint_view(row) for row in rows],
            "count": len(rows),
        }


def get_session_handoff(
    service, actor: ActorContext, handoff_id: str
) -> dict:
    service._precheck_actor_type(actor, "session.handoff.read")
    with service.database.session() as session, session.begin():
        packet = _load_handoff_for_actor(service, session, actor, handoff_id)
        service._authorize(
            session, actor, "session.handoff.read", packet.project_id)
        if (actor.actor_type == WORKER
                and _handoff_restricted_for_worker(session, packet)):
            raise DomainError(
                "session_handoff_not_found", "session handoff not found", 404)
        return _handoff_view(packet)


def rotate_session(
    service,
    actor: ActorContext,
    session_id: str,
    *,
    reason: str,
    handoff_packet: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "session.rotate")
    if not isinstance(reason, str) or not reason.strip():
        raise DomainError("validation_error", "reason is required", 422)
    if len(reason.strip()) > 500:
        raise DomainError(
            "validation_error", "reason must be at most 500 characters", 422)
    _validate_handoff_packet(handoff_packet)
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    project_id_for_audit: str | None = None
    try:
        with service.database.session() as session, session.begin():
            sess = _load_session_for_actor(service, session, actor, session_id)
            project_id_for_audit = sess.project_id
            _authorize_write(
                service, session, actor, "session.rotate", sess.project_id)
            request = {
                "session_id": sess.id,
                "reason": reason.strip(),
                "handoff_packet": handoff_packet,
                "actor_id": actor.actor_id,
            }
            scope = f"session.rotate:{sess.project_id}:{sess.id}"
            existing_idem = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()

            def action() -> dict:
                packet_text = json.dumps(
                    handoff_packet, ensure_ascii=False, sort_keys=True)
                if _looks_secret(packet_text):
                    raise DomainError(
                        "session_handoff_credential_forbidden",
                        "handoff packet must not contain long-lived credentials",
                        422)
                duplicate = session.execute(
                    select(SessionHandoffPacket).where(
                        SessionHandoffPacket.project_id == sess.project_id,
                        SessionHandoffPacket.idempotency_key == idempotency_key,
                    )
                ).scalar_one_or_none()
                if duplicate is not None:
                    raise DomainError(
                        "idempotency_conflict",
                        "the same idempotency key was used with a different payload",
                        409)
                if sess.status != "active":
                    raise DomainError(
                        "session_rotation_conflict",
                        "session is no longer active", 409)
                inst = session.get(AgentInstance, sess.agent_instance_id)
                if inst is None or inst.current_session_id != sess.id:
                    raise DomainError(
                        "session_rotation_conflict",
                        "agent instance no longer points at the active session",
                        409)
                state = _ensure_context_state(session, sess)
                active_lease = session.execute(
                    select(ExecutionLease.lease_id).where(
                        ExecutionLease.agent_instance_id == inst.id,
                        ExecutionLease.status == "active",
                    ).limit(1)
                ).first()
                if active_lease is not None:
                    raise DomainError(
                        "session_rotation_conflict",
                        "agent instance still holds an active execution lease",
                        409)
                ts = now()
                handoff_id = new_id("HND")
                rows = service._rotate_session_in_tx(
                    session, actor, inst,
                    expected_session_id=sess.id,
                    close_reason=reason.strip(),
                    handoff_ref=handoff_id,
                    conflict_code="session_rotation_conflict",
                    active_lease_policy="conflict",
                    version_conflict_code="session_rotation_conflict",
                )
                old_sess = rows["old_sess"]
                new_sess = rows["new_sess"]
                rotated = session.execute(
                    update(SessionContextState)
                    .where(
                        SessionContextState.session_id == old_sess.id,
                        SessionContextState.version == state.version,
                    )
                    .values(
                        state="rotated",
                        updated_at=ts,
                        version=state.version + 1,
                    )
                )
                if rotated.rowcount != 1:
                    raise DomainError(
                        "session_context_stale",
                        "session context state was updated concurrently", 409)

                latest_lease = session.execute(
                    select(ExecutionLease).where(
                        ExecutionLease.agent_instance_id == inst.id,
                    ).order_by(
                        ExecutionLease.acquired_at.desc(),
                        ExecutionLease.lease_id.desc(),
                    ).limit(1)
                ).scalar_one_or_none()
                proof = {
                    "lease_id": latest_lease.lease_id if latest_lease else None,
                    "status": latest_lease.status if latest_lease else "absent",
                    "version": latest_lease.version if latest_lease else None,
                    "ended_at": (
                        (latest_lease.released_at or latest_lease.revoked_at
                         or latest_lease.expires_at)
                        if latest_lease else None),
                    "verified_at": ts,
                }
                task = (
                    session.get(Task, new_sess.task_id)
                    if new_sess.task_id is not None else None)
                packet = SessionHandoffPacket(
                    handoff_id=handoff_id,
                    project_id=sess.project_id,
                    task_id=new_sess.task_id,
                    revision_id=(
                        task.current_revision_id if task is not None else None),
                    mandate_id=new_sess.mandate_id,
                    previous_session_id=old_sess.id,
                    new_session_id=new_sess.id,
                    old_lease_end_proof=json.dumps(proof, sort_keys=True),
                    goal_acceptance_ref=handoff_packet["goal_acceptance_ref"],
                    git_sha=handoff_packet["git_sha"],
                    changed_refs_json=json.dumps(
                        handoff_packet.get("changed_refs", []),
                        ensure_ascii=False),
                    evidence_refs_json=json.dumps(
                        handoff_packet.get("evidence_refs", []),
                        ensure_ascii=False),
                    unfinished_json=json.dumps(
                        handoff_packet.get("unfinished", []),
                        ensure_ascii=False),
                    environment_json=json.dumps(
                        handoff_packet.get("environment", {}),
                        ensure_ascii=False, sort_keys=True),
                    knowledge_refs_json=json.dumps(
                        handoff_packet.get("knowledge_refs", []),
                        ensure_ascii=False),
                    spill_refs_json=json.dumps(
                        handoff_packet.get("spill_refs", []),
                        ensure_ascii=False),
                    pending_external_side_effects_json=json.dumps(
                        handoff_packet.get(
                            "pending_external_side_effects", []),
                        ensure_ascii=False),
                    credential_scan="clean",
                    recovery_status="pending",
                    blocked_reason=None,
                    idempotency_key=idempotency_key,
                    created_by=actor.actor_id,
                    created_at=ts,
                    updated_at=ts,
                    version=1,
                )
                session.add(packet)
                session.flush()
                old_sess.handoff_ref = handoff_id
                session.flush()
                new_state = _ensure_context_state(session, new_sess)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="session.rotated",
                    object_type="agent_session",
                    object_id=new_sess.id,
                    project_id=sess.project_id,
                    payload={
                        "previous_session_id": old_sess.id,
                        "new_session_id": new_sess.id,
                        "handoff_id": handoff_id,
                    },
                )
                session.flush()
                return {
                    "previous_session_id": old_sess.id,
                    "new_session_id": new_sess.id,
                    "handoff_id": handoff_id,
                    "handoff": _handoff_view(packet),
                    "context_state": _context_state_view(new_state),
                    "deduped": False,
                }

            result = service._idempotent(
                session, scope, idempotency_key, request, action)
            result["deduped"] = existing_idem is not None
            return result
    except DomainError as exc:
        if exc.code == "session_handoff_credential_forbidden":
            _audit_handoff_secret_rejected(
                service, actor, project_id_for_audit or "-",
                object_id=session_id)
        raise
    except IntegrityError:
        raise DomainError(
            "idempotency_conflict",
            "the same idempotency key was used with a different payload",
            409)


def recover_session(
    service,
    actor: ActorContext,
    handoff_id: str,
    *,
    new_session_id: str | None = None,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "session.recover")
    if new_session_id is not None and (
        not isinstance(new_session_id, str) or not new_session_id.strip()
    ):
        raise DomainError(
            "validation_error", "new_session_id is invalid", 422)
    if not idempotency_key or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422)

    project_id_for_audit: str | None = None
    try:
        with service.database.session() as session, session.begin():
            packet = _load_handoff_for_actor(
                service, session, actor, handoff_id)
            _authorize_write(
                service, session, actor, "session.recover", packet.project_id)
            project_id_for_audit = packet.project_id
            request = {
                "handoff_id": handoff_id,
                "new_session_id": new_session_id,
                "actor_id": actor.actor_id,
            }
            scope = f"session.recover:{packet.project_id}:{handoff_id}"
            existing_idem = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()

            def action() -> dict:
                if packet.recovery_status == "recovered":
                    if (new_session_id is not None
                            and new_session_id != packet.new_session_id):
                        raise _RecoveryBlocked(
                            "target session does not match the handoff packet")
                    return _handoff_view(packet)
                target = session.get(AgentSession, packet.new_session_id)
                inst = (
                    session.get(AgentInstance, target.agent_instance_id)
                    if target is not None else None)
                try:
                    mandate_recheck = recheck_bound_mandates(
                        session,
                        task_id=packet.task_id,
                        session_id=packet.new_session_id,
                        agent_instance_id=(
                            inst.id if inst is not None
                            and inst.bound_mandate_id is not None else None),
                        mandate_id=packet.mandate_id,
                    )
                except DomainError as exc:
                    if exc.code == "async_mandate_invalid":
                        raise _AsyncMandateRejected(
                            exc.message, exc.details) from exc
                    raise
                if packet.recovery_status == "blocked":
                    raise _RecoveryBlocked(
                        packet.blocked_reason or "handoff recovery was blocked",
                        already=True)
                if (new_session_id is not None
                        and new_session_id != packet.new_session_id):
                    raise _RecoveryBlocked(
                        "target session does not match the handoff packet")
                if target is None or target.status != "active":
                    raise _RecoveryBlocked(
                        "target session is not active")
                if inst is None or inst.current_session_id != target.id:
                    raise _RecoveryBlocked(
                        "phase 3 subscription continuity is not preserved")
                if mandate_recheck["sources"]:
                    service._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="async.mandate.recheck",
                        object_type="session_handoff_packet",
                        object_id=handoff_id,
                        project_id=packet.project_id,
                        payload=mandate_recheck,
                    )
                if packet.task_id is not None:
                    task = session.get(Task, packet.task_id)
                    if task is None:
                        raise _RecoveryBlocked(
                            "task not found for handoff")
                    if task.lifecycle_status in HANDOFF_TERMINAL_TASK_STATES:
                        raise _RecoveryBlocked(
                            "task is not in a recoverable state")
                if packet.mandate_id is not None:
                    mandate = session.get(TaskMandate, packet.mandate_id)
                    if mandate is None or mandate.status != "active":
                        raise _RecoveryBlocked(
                            "mandate is not active")
                    subscriptions = session.execute(
                        select(EventSubscription).where(
                            EventSubscription.mandate_id == packet.mandate_id,
                        )
                    ).scalars().all()
                    if subscriptions and not any(
                            row.status == "active" for row in subscriptions):
                        raise _RecoveryBlocked(
                            "phase 3 subscription continuity is not preserved")
                for artifact_id in _spill_ref_ids(packet.spill_refs_json):
                    artifact = session.get(MemoryArtifact, artifact_id)
                    if artifact is None:
                        raise _RecoveryBlocked(
                            "spill reference is missing")
                    if artifact.project_id != packet.project_id:
                        raise _RecoveryBlocked(
                            "spill reference is cross project")
                result = session.execute(
                    update(SessionHandoffPacket)
                    .where(
                        SessionHandoffPacket.handoff_id == packet.handoff_id,
                        SessionHandoffPacket.version == packet.version,
                        SessionHandoffPacket.recovery_status == "pending",
                    )
                    .values(
                        recovery_status="recovered",
                        updated_at=now(),
                        version=packet.version + 1,
                    )
                )
                if result.rowcount != 1:
                    raise _RecoveryBlocked(
                        "handoff packet was updated concurrently")
                session.refresh(packet)
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="session.handoff.recovered",
                    object_type="session_handoff_packet",
                    object_id=handoff_id,
                    project_id=packet.project_id,
                    payload={
                        "new_session_id": packet.new_session_id,
                        "version": packet.version,
                    },
                )
                return _handoff_view(packet)

            result = service._idempotent(
                session, scope, idempotency_key, request, action)
            result["deduped"] = existing_idem is not None
            return result
    except _AsyncMandateRejected as exc:
        _persist_async_mandate_rejected(
            service, actor, project_id_for_audit or "-", handoff_id, exc)
        raise DomainError(
            "async_mandate_invalid", exc.message, 403, details=exc.details)
    except _RecoveryBlocked as exc:
        snapshot = _persist_handoff_blocked(
            service, handoff_id, exc.reason)
        raise DomainError(
            "session_recovery_blocked", exc.reason, 409, details=snapshot)
