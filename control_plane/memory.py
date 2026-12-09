"""Phase 4 Memory Engine 核心（P4-S1）。

承载 CORE-011 / CORE-018 的确定性 D1–D4 评估与 Profile×D 上下文预算
解析/配置写入。遵循 ADR-08 §5.2：本内部核心模块不新增 ``Protocol`` /
``ABC``；共享既有中央 SQLite 事务与 ``service.py`` 权限/幂等/审计骨架。
"""

from __future__ import annotations

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from .models import (
    AgentProfile,
    ContextAssessment,
    IdempotencyKey,
    ProjectMembership,
    SessionBudgetConfig,
    Task,
    TaskRevision,
)
from .service import (
    PROJECT_ROLE_CAP,
    SUPREME,
    ACTION_ROLES,
    ActorContext,
    DomainError,
    new_id,
    now,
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
