"""Organization, certification, account-pool, and quota governance kernel for CORE-004/006/014."""

from __future__ import annotations

import re
from datetime import date

from pydantic import ValidationError
from sqlalchemy import func, select, update

from .admission import SECRET_PATTERNS
from .models import (
    AccountPoolEntry,
    AgentIdentity,
    BudgetReservation,
    MemoryArtifact,
    OrgAgentRoster,
    OrgCertificationEvent,
    OrgDepartment,
    Project,
    ProjectMembership,
    QuotaPolicy,
    QuotaUsageLedger,
    Task,
    TaskBudgetEnvelope,
)
from .schemas import QuotaReportQuery
from .service import (
    ACTION_ROLES,
    PROJECT_ROLE_CAP,
    SUPREME,
    WORKER,
    ActorContext,
    DomainError,
    new_id,
    now,
)

DEPARTMENT_KEYS = (
    "cabinet",
    "grand_council",
    "personnel",
    "revenue",
    "war",
    "works",
    "justice",
    "foreign",
    "rites",
)
MODEL_TIERS = ("D1", "D2", "D3", "D4")
CAPABILITY_TIERS = ("T1", "T2", "T3", "T4")
CREDENTIAL_REF_RE = re.compile(r"^vault://[A-Za-z0-9._/-]{1,200}$")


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


def _assert_budget_reserve_authorized(
    session, actor: ActorContext, project_id: str
) -> None:
    """与 ``service._authorize`` 等价的纯只读授权校验。

    拒绝时直接抛 403 域错误，绝不调用 ``service._deny``：后者另开连接写
    ``auth.forbidden`` 审计，在 ``BEGIN IMMEDIATE`` 写锁内会自死锁。拒绝
    审计由调用方退出写锁后经 ``service._record_rejection`` 落账。
    """
    allowed = ACTION_ROLES.get("budget.reserve")
    if allowed is None or actor.actor_type not in allowed:
        raise DomainError("forbidden", "actor is not permitted for this operation", 403)
    if project_id is not None and actor.actor_type != SUPREME:
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError(
                "forbidden", "actor is not permitted for this operation", 403
            )
        project_cap = PROJECT_ROLE_CAP.get(
            membership.project_role, membership.project_role
        )
        if project_cap not in allowed:
            raise DomainError(
                "forbidden", "actor is not permitted for this operation", 403
            )


def _normalize_tiers(value, field: str = "allowed_tiers") -> list[str]:
    if not isinstance(value, (list, tuple)) or not value:
        raise DomainError(
            "invalid_allowed_tiers", f"{field} must be a non-empty array", 422
        )
    tiers: list[str] = []
    for item in value:
        if item not in MODEL_TIERS:
            raise DomainError(
                "invalid_allowed_tiers", f"{field} must contain only D1-D4", 422
            )
        if item not in tiers:
            tiers.append(item)
    return tiers


def _contains_secret(value: str) -> bool:
    if not isinstance(value, str):
        return False
    return any(pattern.search(value) for _, pattern in SECRET_PATTERNS)


def _audit_secret_rejection(service, actor: ActorContext, project_id: str, field: str):
    with service.database.session() as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="account.pool.secret_rejected",
            object_type="account_pool",
            object_id="pending",
            project_id=project_id,
            payload={"field": field},
        )


def _reject_secret(service, actor: ActorContext, project_id: str, fields: dict) -> None:
    for field, value in fields.items():
        if _contains_secret(value):
            _audit_secret_rejection(service, actor, project_id, field)
            raise DomainError(
                "credential_material_detected",
                "credential material must not be stored",
                422,
            )


def _department_view(row: OrgDepartment) -> dict:
    return {
        "department_id": row.id,
        "project_id": row.project_id,
        "department_key": row.department_key,
        "display_name": row.display_name,
        "max_active_agents": row.max_active_agents,
        "allowed_tiers": list(row.allowed_tiers or []),
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _roster_view(row: OrgAgentRoster, department_key: str | None = None) -> dict:
    return {
        "roster_id": row.id,
        "project_id": row.project_id,
        "department_id": row.department_id,
        "department_key": department_key,
        "agent_identity_id": row.agent_identity_id,
        "instance_id": row.instance_id,
        "position_key": row.position_key,
        "capability_tier": row.capability_tier,
        "certification_status": row.certification_status,
        "certified_by": row.certified_by,
        "certified_at": row.certified_at,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _event_view(row: OrgCertificationEvent) -> dict:
    return {
        "event_id": row.id,
        "roster_id": row.roster_id,
        "department_key": row.department_key,
        "agent_identity_id": row.agent_identity_id,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "reason": row.reason,
        "actor_id": row.actor_id,
        "created_at": row.created_at,
    }


def _account_view(row: AccountPoolEntry) -> dict:
    return {
        "entry_id": row.id,
        "project_id": row.project_id,
        "account_key": row.account_key,
        "provider": row.provider,
        "billing_mode": row.billing_mode,
        "credential_ref": row.credential_ref,
        "allowed_tiers": list(row.allowed_tiers or []),
        "status": row.status,
        "decided_by": row.decided_by,
        "decided_at": row.decided_at,
        "decision_reason": row.decision_reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _policy_view(row: QuotaPolicy) -> dict:
    return {
        "policy_id": row.id,
        "project_id": row.project_id,
        "department_key": row.department_key,
        "daily_limit_units": row.daily_limit_units,
        "monthly_limit_units": row.monthly_limit_units,
        "warn_ratio_pct": row.warn_ratio_pct,
        "allowed_tiers": list(row.allowed_tiers or []),
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_by": row.updated_by,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _usage_view(row: QuotaUsageLedger) -> dict:
    return {
        "usage_id": row.id,
        "project_id": row.project_id,
        "department_key": row.department_key,
        "policy_id": row.policy_id,
        "agent_roster_id": row.agent_roster_id,
        "account_entry_id": row.account_entry_id,
        "model_tier": row.model_tier,
        "units": row.units,
        "usage_date": row.usage_date,
        "recorded_by": row.recorded_by,
        "created_at": row.created_at,
    }


def _require_department(
    service, session, actor: ActorContext, project_id: str, department_id: str
) -> OrgDepartment:
    row = session.get(OrgDepartment, department_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "department not found", 404)
    return row


def _require_roster(
    service, session, actor: ActorContext, project_id: str, roster_id: str
) -> OrgAgentRoster:
    row = session.get(OrgAgentRoster, roster_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "roster not found", 404)
    return row


def _require_account(
    service, session, actor: ActorContext, project_id: str, entry_id: str
) -> AccountPoolEntry:
    row = session.get(AccountPoolEntry, entry_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "account entry not found", 404)
    return row


def _require_policy(
    service, session, actor: ActorContext, project_id: str, policy_id: str
) -> QuotaPolicy:
    row = session.get(QuotaPolicy, policy_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "quota policy not found", 404)
    return row


def _department_key_for(session, department_id: str) -> str:
    department = session.get(OrgDepartment, department_id)
    return department.department_key if department is not None else ""


def create_department(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.department.manage", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            department_key = payload["department_key"]
            if department_key not in DEPARTMENT_KEYS:
                raise DomainError(
                    "department_key_invalid", "department key is invalid", 422
                )
            tiers = _normalize_tiers(payload["allowed_tiers"])
            duplicate = session.execute(
                select(OrgDepartment.id).where(
                    OrgDepartment.project_id == project_id,
                    OrgDepartment.department_key == department_key,
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("department_exists", "department already exists", 409)
            row = OrgDepartment(
                id=new_id("ORGDEPT"),
                project_id=project_id,
                department_key=department_key,
                display_name=payload["display_name"].strip(),
                max_active_agents=payload["max_active_agents"],
                allowed_tiers=tiers,
                status="active",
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
                action="org.department.created",
                object_type="org_department",
                object_id=row.id,
                project_id=project_id,
                payload={
                    "department_key": department_key,
                    "max_active_agents": row.max_active_agents,
                },
            )
            return {"department": _department_view(row)}

        return service._idempotent(
            session,
            f"org.department.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_departments(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    status: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.department.read", project_id)
        query = select(OrgDepartment).where(OrgDepartment.project_id == project_id)
        if status is not None:
            query = query.where(OrgDepartment.status == status)
        rows = session.execute(
            query.order_by(OrgDepartment.created_at.asc(), OrgDepartment.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_department_view(row) for row in rows]}


def update_department(
    service,
    actor: ActorContext,
    project_id: str,
    department_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.department.manage", project_id)
        department = _require_department(service, session, actor, project_id, department_id)
        request = {
            "project_id": project_id,
            "department_id": department_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            expected = payload["expected_version"]
            changes: dict = {"updated_at": now(), "version": OrgDepartment.version + 1}
            if payload.get("display_name") is not None:
                changes["display_name"] = payload["display_name"].strip()
            if payload.get("max_active_agents") is not None:
                if payload["max_active_agents"] < 0:
                    raise DomainError(
                        "validation_error", "max_active_agents must be >= 0", 422
                    )
                changes["max_active_agents"] = payload["max_active_agents"]
            if payload.get("allowed_tiers") is not None:
                changes["allowed_tiers"] = _normalize_tiers(payload["allowed_tiers"])
            if payload.get("status") is not None:
                changes["status"] = payload["status"]
            result = session.execute(
                update(OrgDepartment)
                .where(
                    OrgDepartment.id == department.id,
                    OrgDepartment.version == expected,
                )
                .values(**changes)
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "department changed before request", 409
                )
            session.refresh(department)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="org.department.updated",
                object_type="org_department",
                object_id=department.id,
                project_id=project_id,
                payload={"version": department.version},
            )
            return {"department": _department_view(department)}

        return service._idempotent(
            session,
            f"org.department.update:{department_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def register_roster(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.roster.register", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            department = _require_department(
                service, session, actor, project_id, payload["department_id"]
            )
            agent = session.get(AgentIdentity, payload["agent_identity_id"])
            if agent is None:
                raise DomainError("not_found", "agent identity not found", 404)
            duplicate = session.execute(
                select(OrgAgentRoster.id).where(
                    OrgAgentRoster.project_id == project_id,
                    OrgAgentRoster.department_id == department.id,
                    OrgAgentRoster.agent_identity_id == agent.id,
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("roster_exists", "roster already exists", 409)
            row = OrgAgentRoster(
                id=new_id("ORGROS"),
                project_id=project_id,
                department_id=department.id,
                agent_identity_id=agent.id,
                instance_id=payload.get("instance_id"),
                position_key=payload["position_key"].strip(),
                capability_tier=payload["capability_tier"],
                certification_status="pending",
                certified_by=None,
                certified_at=None,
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
                action="org.roster.registered",
                object_type="org_agent_roster",
                object_id=row.id,
                project_id=project_id,
                payload={
                    "department_key": department.department_key,
                    "agent_identity_id": agent.id,
                },
            )
            return {"roster": _roster_view(row, department.department_key)}

        return service._idempotent(
            session,
            f"org.roster.register:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_rosters(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    department_key: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.roster.read", project_id)
        departments = {
            row.id: row.department_key
            for row in session.execute(
                select(OrgDepartment).where(OrgDepartment.project_id == project_id)
            ).scalars().all()
        }
        query = select(OrgAgentRoster).where(OrgAgentRoster.project_id == project_id)
        if department_key is not None:
            department_ids = [
                dept_id
                for dept_id, key in departments.items()
                if key == department_key
            ]
            query = query.where(OrgAgentRoster.department_id.in_(department_ids))
        if status is not None:
            query = query.where(OrgAgentRoster.certification_status == status)
        rows = session.execute(
            query.order_by(OrgAgentRoster.created_at.asc(), OrgAgentRoster.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {
            "items": [
                _roster_view(row, departments.get(row.department_id)) for row in rows
            ]
        }


def _certified_count(session, project_id: str, department_id: str, exclude_id: str) -> int:
    return session.execute(
        select(func.count())
        .select_from(OrgAgentRoster)
        .where(
            OrgAgentRoster.project_id == project_id,
            OrgAgentRoster.department_id == department_id,
            OrgAgentRoster.certification_status == "certified",
            OrgAgentRoster.id != exclude_id,
        )
    ).scalar_one()


def certify_roster(
    service,
    actor: ActorContext,
    project_id: str,
    roster_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.certification.manage", project_id)
        roster = _require_roster(service, session, actor, project_id, roster_id)
        request = {
            "project_id": project_id,
            "roster_id": roster_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            outcome = payload["outcome"]
            previous = roster.certification_status
            if previous == "revoked":
                raise DomainError("roster_revoked", "roster is revoked", 409)
            if outcome == "certify":
                if previous not in ("pending", "suspended"):
                    raise DomainError(
                        "certification_transition_invalid",
                        "roster cannot be certified from its current status",
                        409,
                    )
                department = session.get(OrgDepartment, roster.department_id)
                if department is None or department.project_id != project_id:
                    raise DomainError("not_found", "department not found", 404)
                if _certified_count(
                    session, project_id, department.id, roster.id
                ) >= department.max_active_agents:
                    raise DomainError(
                        "department_cap_exceeded",
                        "department active agent cap exceeded",
                        409,
                    )
                department_result = session.execute(
                    update(OrgDepartment)
                    .where(
                        OrgDepartment.id == department.id,
                        OrgDepartment.version == department.version,
                    )
                    .values(
                        version=OrgDepartment.version + 1,
                        updated_at=now(),
                    )
                )
                if department_result.rowcount != 1:
                    raise DomainError(
                        "stale_version", "department changed before request", 409
                    )
                target = "certified"
                changes = {
                    "certification_status": target,
                    "certified_by": actor.actor_id,
                    "certified_at": now(),
                    "updated_at": now(),
                }
            elif outcome == "suspend":
                if previous != "certified":
                    raise DomainError(
                        "certification_transition_invalid",
                        "only certified rosters can be suspended",
                        409,
                    )
                target = "suspended"
                changes = {
                    "certification_status": target,
                    "updated_at": now(),
                }
            else:
                if previous not in ("pending", "certified", "suspended"):
                    raise DomainError(
                        "certification_transition_invalid",
                        "roster cannot be revoked from its current status",
                        409,
                    )
                reason = (payload.get("reason") or "").strip()
                if len(reason) < 8:
                    raise DomainError(
                        "validation_error",
                        "revoke reason must be at least 8 characters",
                        422,
                    )
                target = "revoked"
                changes = {
                    "certification_status": target,
                    "updated_at": now(),
                }
            result = session.execute(
                update(OrgAgentRoster)
                .where(
                    OrgAgentRoster.id == roster.id,
                    OrgAgentRoster.version == roster.version,
                )
                .values(**changes, version=OrgAgentRoster.version + 1)
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "roster changed before request", 409)
            session.refresh(roster)
            department_key = _department_key_for(session, roster.department_id)
            event = OrgCertificationEvent(
                id=new_id("ORGCERT"),
                project_id=project_id,
                roster_id=roster.id,
                department_id=roster.department_id,
                department_key=department_key,
                agent_identity_id=roster.agent_identity_id,
                from_status=previous,
                to_status=target,
                reason=payload.get("reason", "").strip(),
                actor_id=actor.actor_id,
                created_at=now(),
            )
            session.add(event)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="org.certification.changed",
                object_type="org_agent_roster",
                object_id=roster.id,
                project_id=project_id,
                payload={
                    "from_status": previous,
                    "to_status": target,
                    "department_key": department_key,
                },
            )
            return {"roster": _roster_view(roster, department_key)}

        return service._idempotent(
            session,
            f"org.roster.certify:{roster_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_certification_events(
    service, actor: ActorContext, project_id: str, roster_id: str
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "org.roster.read", project_id)
        _require_roster(service, session, actor, project_id, roster_id)
        rows = session.execute(
            select(OrgCertificationEvent)
            .where(OrgCertificationEvent.roster_id == roster_id)
            .order_by(OrgCertificationEvent.created_at.asc(), OrgCertificationEvent.id.asc())
        ).scalars().all()
        return {"items": [_event_view(row) for row in rows]}


def create_account_entry(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "account.pool.create", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            _reject_secret(
                service,
                actor,
                project_id,
                {
                    "account_key": payload["account_key"],
                    "provider": payload["provider"],
                    "credential_ref": payload["credential_ref"],
                },
            )
            credential_ref = payload["credential_ref"].strip()
            if not CREDENTIAL_REF_RE.fullmatch(credential_ref):
                raise DomainError(
                    "credential_ref_invalid",
                    "credential_ref must be a vault:// handle",
                    422,
                )
            tiers = _normalize_tiers(payload["allowed_tiers"])
            duplicate = session.execute(
                select(AccountPoolEntry.id).where(
                    AccountPoolEntry.project_id == project_id,
                    AccountPoolEntry.account_key == payload["account_key"].strip(),
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("account_exists", "account key already exists", 409)
            row = AccountPoolEntry(
                id=new_id("ORGACC"),
                project_id=project_id,
                account_key=payload["account_key"].strip(),
                provider=payload["provider"].strip(),
                billing_mode=payload["billing_mode"],
                credential_ref=credential_ref,
                allowed_tiers=tiers,
                status="pending",
                decided_by=None,
                decided_at=None,
                decision_reason="",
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
                action="account.pool.created",
                object_type="account_pool_entry",
                object_id=row.id,
                project_id=project_id,
                payload={"account_key": row.account_key, "billing_mode": row.billing_mode},
            )
            return {"account": _account_view(row)}

        return service._idempotent(
            session,
            f"account.pool.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_account_entries(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    status: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "account.pool.read", project_id)
        query = select(AccountPoolEntry).where(
            AccountPoolEntry.project_id == project_id
        )
        if status is not None:
            query = query.where(AccountPoolEntry.status == status)
        rows = session.execute(
            query.order_by(AccountPoolEntry.created_at.asc(), AccountPoolEntry.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_account_view(row) for row in rows]}


def decide_account_entry(
    service,
    actor: ActorContext,
    project_id: str,
    entry_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "account.pool.approve", project_id)
        entry = _require_account(service, session, actor, project_id, entry_id)
        request = {
            "project_id": project_id,
            "entry_id": entry_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            outcome = payload["outcome"]
            reason = payload.get("reason", "").strip()
            _reject_secret(
                service,
                actor,
                project_id,
                {"decision_reason": reason},
            )
            previous = entry.status
            if outcome == "approve":
                if previous != "pending":
                    raise DomainError(
                        "account_not_pending", "only pending accounts can be approved", 409
                    )
                target = "approved"
            elif outcome == "reject":
                if previous != "pending":
                    raise DomainError(
                        "account_not_pending", "only pending accounts can be rejected", 409
                    )
                target = "rejected"
            else:
                if previous not in ("pending", "approved"):
                    raise DomainError(
                        "account_not_pending",
                        "only pending or approved accounts can be revoked",
                        409,
                    )
                target = "revoked"
            if target in ("rejected", "revoked") and len(reason) < 8:
                raise DomainError(
                    "validation_error",
                    "decision reason must be at least 8 characters",
                    422,
                )
            result = session.execute(
                update(AccountPoolEntry)
                .where(
                    AccountPoolEntry.id == entry.id,
                    AccountPoolEntry.version == entry.version,
                )
                .values(
                    status=target,
                    decided_by=actor.actor_id,
                    decided_at=now(),
                    decision_reason=reason,
                    updated_at=now(),
                    version=AccountPoolEntry.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "account changed before request", 409)
            session.refresh(entry)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="account.pool.decided",
                object_type="account_pool_entry",
                object_id=entry.id,
                project_id=project_id,
                payload={"from_status": previous, "to_status": target},
            )
            return {"account": _account_view(entry)}

        return service._idempotent(
            session,
            f"account.pool.decide:{entry_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def create_quota_policy(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "quota.policy.manage", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            department_key = payload.get("department_key")
            if department_key is not None and department_key not in DEPARTMENT_KEYS:
                raise DomainError(
                    "department_key_invalid", "department key is invalid", 422
                )
            tiers = _normalize_tiers(payload["allowed_tiers"])
            query = select(QuotaPolicy.id).where(QuotaPolicy.project_id == project_id)
            if department_key is None:
                query = query.where(QuotaPolicy.department_key.is_(None))
            else:
                query = query.where(QuotaPolicy.department_key == department_key)
            if session.execute(query).scalars().first() is not None:
                raise DomainError("quota_policy_exists", "quota policy already exists", 409)
            row = QuotaPolicy(
                id=new_id("ORGQUOTA"),
                project_id=project_id,
                department_key=department_key,
                daily_limit_units=payload["daily_limit_units"],
                monthly_limit_units=payload["monthly_limit_units"],
                warn_ratio_pct=payload["warn_ratio_pct"],
                allowed_tiers=tiers,
                status="active",
                created_by=actor.actor_id,
                created_at=now(),
                updated_by=actor.actor_id,
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="quota.policy.created",
                object_type="quota_policy",
                object_id=row.id,
                project_id=project_id,
                payload={"department_key": department_key},
            )
            return {"policy": _policy_view(row)}

        return service._idempotent(
            session,
            f"quota.policy.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_quota_policies(
    service, actor: ActorContext, project_id: str, *, limit: int, offset: int
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "quota.policy.read", project_id)
        rows = session.execute(
            select(QuotaPolicy)
            .where(QuotaPolicy.project_id == project_id)
            .order_by(QuotaPolicy.created_at.asc(), QuotaPolicy.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_policy_view(row) for row in rows]}


def update_quota_policy(
    service,
    actor: ActorContext,
    project_id: str,
    policy_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "quota.policy.manage", project_id)
        policy = _require_policy(service, session, actor, project_id, policy_id)
        request = {
            "project_id": project_id,
            "policy_id": policy_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            expected = payload["expected_version"]
            changes: dict = {
                "updated_by": actor.actor_id,
                "updated_at": now(),
                "version": QuotaPolicy.version + 1,
            }
            for name in ("daily_limit_units", "monthly_limit_units"):
                if payload.get(name) is not None:
                    if payload[name] < 0:
                        raise DomainError(
                            "quota_units_invalid", f"{name} must be >= 0", 422
                        )
                    changes[name] = payload[name]
            if payload.get("warn_ratio_pct") is not None:
                changes["warn_ratio_pct"] = payload["warn_ratio_pct"]
            if payload.get("allowed_tiers") is not None:
                changes["allowed_tiers"] = _normalize_tiers(payload["allowed_tiers"])
            if payload.get("status") is not None:
                changes["status"] = payload["status"]
            result = session.execute(
                update(QuotaPolicy)
                .where(
                    QuotaPolicy.id == policy.id,
                    QuotaPolicy.version == expected,
                )
                .values(**changes)
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "quota policy changed before request", 409
                )
            session.refresh(policy)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="quota.policy.updated",
                object_type="quota_policy",
                object_id=policy.id,
                project_id=project_id,
                payload={"department_key": policy.department_key},
            )
            return {"policy": _policy_view(policy)}

        return service._idempotent(
            session,
            f"quota.policy.update:{policy_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def _resolve_policy(
    session, project_id: str, department_key: str | None
) -> QuotaPolicy | None:
    if department_key is not None:
        policy = session.execute(
            select(QuotaPolicy).where(
                QuotaPolicy.project_id == project_id,
                QuotaPolicy.department_key == department_key,
                QuotaPolicy.status == "active",
            )
        ).scalar_one_or_none()
        if policy is not None:
            return policy
    return session.execute(
        select(QuotaPolicy).where(
            QuotaPolicy.project_id == project_id,
            QuotaPolicy.department_key.is_(None),
            QuotaPolicy.status == "active",
        )
    ).scalar_one_or_none()


def _usage_totals(session, policy_id: str, today: str) -> tuple[int, int]:
    daily = session.execute(
        select(func.coalesce(func.sum(QuotaUsageLedger.units), 0)).where(
            QuotaUsageLedger.policy_id == policy_id,
            QuotaUsageLedger.usage_date == today,
        )
    ).scalar_one()
    monthly = session.execute(
        select(func.coalesce(func.sum(QuotaUsageLedger.units), 0)).where(
            QuotaUsageLedger.policy_id == policy_id,
            func.substr(QuotaUsageLedger.usage_date, 1, 7) == today[:7],
        )
    ).scalar_one()
    return int(daily), int(monthly)


def evaluate_dispatch(
    service, actor: ActorContext, project_id: str, *, payload: dict
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "governance.evaluate", project_id)
        department_key = payload.get("department_key")
        model_tier = payload["model_tier"]
        estimated_units = payload["estimated_units"]
        today = now()[:10]
        reasons: list[dict] = []
        warnings: list[dict] = []

        def reason(code: str, message: str) -> None:
            if all(item["code"] != code for item in reasons):
                reasons.append({"code": code, "message": message})

        def warning(code: str, message: str) -> None:
            if all(item["code"] != code for item in warnings):
                warnings.append({"code": code, "message": message})

        department_count = session.execute(
            select(func.count())
            .select_from(OrgDepartment)
            .where(OrgDepartment.project_id == project_id)
        ).scalar_one()
        department = None
        if department_key is not None and department_count == 0:
            reason(
                "department_not_configured",
                "department is not configured",
            )
        elif department_count == 0:
            warning("department_governance_missing", "project has no department setup")
        elif department_key is None:
            department = None
        else:
            department = session.execute(
                select(OrgDepartment).where(
                    OrgDepartment.project_id == project_id,
                    OrgDepartment.department_key == department_key,
                )
            ).scalar_one_or_none()
            if department is None:
                reason("department_not_configured", "department is not configured")
            elif department.status != "active":
                reason("department_disabled", "department is disabled")

        roster = None
        roster_id = payload.get("agent_roster_id")
        if roster_id:
            roster = session.get(OrgAgentRoster, roster_id)
            if roster is None or roster.project_id != project_id:
                reason("agent_roster_missing", "agent roster is not in this project")
                roster = None
            elif department is not None and roster.department_id != department.id:
                reason("agent_roster_missing", "agent roster is not in this department")
                roster = None
            elif roster.certification_status != "certified":
                reason("agent_not_certified", "agent roster is not certified")

        if department is not None and department.status == "active":
            certified = _certified_count(session, project_id, department.id, "")
            if certified > department.max_active_agents:
                warning(
                    "department_cap_exceeded",
                    "certified agents exceed the current department cap",
                )
            if model_tier not in (department.allowed_tiers or []):
                reason("tier_not_allowed", "model tier is not allowed by the department")

        account_count = session.execute(
            select(func.count())
            .select_from(AccountPoolEntry)
            .where(AccountPoolEntry.project_id == project_id)
        ).scalar_one()
        account = None
        account_id = payload.get("account_entry_id")
        if account_id:
            account = session.get(AccountPoolEntry, account_id)
            if account is None or account.project_id != project_id:
                reason("account_entry_missing", "account entry is not in this project")
                account = None
            elif account.status != "approved":
                reason("account_not_approved", "account entry is not approved")
            elif model_tier not in (account.allowed_tiers or []):
                reason("tier_not_allowed", "model tier is not allowed by the account")
        if account_count == 0:
            warning("account_governance_missing", "project has no account pool setup")

        policy = _resolve_policy(session, project_id, department_key)
        daily_used = 0
        monthly_used = 0
        daily_remaining = None
        monthly_remaining = None
        if policy is None:
            warning("quota_policy_missing", "project has no active quota policy")
        else:
            daily_used, monthly_used = _usage_totals(session, policy.id, today)
            daily_remaining = max(0, policy.daily_limit_units - daily_used)
            monthly_remaining = max(0, policy.monthly_limit_units - monthly_used)
            hard = (
                daily_used + estimated_units > policy.daily_limit_units
                or monthly_used + estimated_units > policy.monthly_limit_units
            )
            if hard:
                reason(
                    "quota_hard_limit_exceeded",
                    "estimated usage exceeds the hard quota limit",
                )
            else:
                ratio = policy.warn_ratio_pct / 100
                soft = (
                    daily_used + estimated_units
                    >= policy.daily_limit_units * ratio
                    or monthly_used + estimated_units
                    >= policy.monthly_limit_units * ratio
                )
                if soft:
                    warning(
                        "quota_soft_limit_exceeded",
                        "estimated usage reaches the warning threshold",
                    )

        allowed = not reasons
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="governance.evaluated",
            object_type="governance",
            object_id=project_id,
            project_id=project_id,
            payload={
                "allowed": allowed,
                "department_key": department_key,
                "model_tier": model_tier,
                "estimated_units": estimated_units,
                "reason_codes": [item["code"] for item in reasons],
                "warning_codes": [item["code"] for item in warnings],
            },
        )
        return {
            "allowed": allowed,
            "warnings": warnings,
            "reasons": reasons,
            "department_key": department_key,
            "model_tier": model_tier,
            "estimated_units": estimated_units,
            "daily_used_units": daily_used,
            "daily_remaining_units": daily_remaining,
            "monthly_used_units": monthly_used,
            "monthly_remaining_units": monthly_remaining,
            "evaluated_at": now(),
        }


def record_quota_usage(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "governance.usage.record", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            try:
                usage_date = date.fromisoformat(payload["usage_date"])
            except ValueError as exc:
                raise DomainError(
                    "validation_error",
                    "usage_date must be a valid calendar date",
                    422,
                ) from exc
            if usage_date > date.fromisoformat(now()[:10]):
                raise DomainError(
                    "validation_error",
                    "usage_date cannot be in the future",
                    422,
                )
            policy = session.get(QuotaPolicy, payload["policy_id"])
            if policy is None or policy.project_id != project_id:
                raise DomainError("not_found", "quota policy not found", 404)
            if payload.get("department_key") != policy.department_key:
                raise DomainError("not_found", "quota policy not found", 404)
            roster_id = payload.get("agent_roster_id")
            if roster_id is not None:
                roster = session.get(OrgAgentRoster, roster_id)
                if roster is None or roster.project_id != project_id:
                    raise DomainError("not_found", "agent roster not found", 404)
            account_id = payload.get("account_entry_id")
            if account_id is not None:
                account = session.get(AccountPoolEntry, account_id)
                if account is None or account.project_id != project_id:
                    raise DomainError("not_found", "account entry not found", 404)
            row = QuotaUsageLedger(
                id=new_id("ORGUSE"),
                project_id=project_id,
                department_key=policy.department_key,
                policy_id=policy.id,
                agent_roster_id=roster_id,
                account_entry_id=account_id,
                model_tier=payload["model_tier"],
                units=payload["units"],
                usage_date=usage_date.isoformat(),
                idempotency_key=idempotency_key or "",
                recorded_by=actor.actor_id,
                created_at=now(),
            )
            session.add(row)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="governance.usage.recorded",
                object_type="quota_usage",
                object_id=row.id,
                project_id=project_id,
                payload={
                    "policy_id": policy.id,
                    "model_tier": row.model_tier,
                    "units": row.units,
                },
            )
            return {"usage": _usage_view(row)}

        return service._idempotent(
            session,
            f"governance.usage.record:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_quota_usage(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    department_key: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "governance.read", project_id)
        query = select(QuotaUsageLedger).where(
            QuotaUsageLedger.project_id == project_id
        )
        if department_key is not None:
            query = query.where(QuotaUsageLedger.department_key == department_key)
        rows = session.execute(
            query.order_by(
                QuotaUsageLedger.created_at.asc(), QuotaUsageLedger.id.asc()
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_usage_view(row) for row in rows]}


def _worker_restricted_in_tx(session, actor: ActorContext, project_id: str) -> bool:
    """WORKER 命中项目内 ``restricted_test`` 资源时整体 404 隐藏。"""
    if actor.actor_type != WORKER:
        return False
    found = session.execute(
        select(MemoryArtifact.artifact_id)
        .where(
            MemoryArtifact.project_id == project_id,
            MemoryArtifact.visibility_scope == "restricted_test",
        )
        .limit(1)
    ).first()
    return found is not None


def _governance_guard_in_tx(
    session, project_id: str, *, policy_context: dict
) -> dict:
    """在同一事务内执行部门/认证/账号/层级/硬额度/策略/未对账 hold 校验。"""
    department_key = policy_context.get("department_key")
    model_tier = policy_context.get("model_tier")
    estimated_units = policy_context.get("estimated_units")
    if model_tier not in MODEL_TIERS:
        raise DomainError(
            "validation_error", "model_tier must be one of D1-D4", 422
        )
    if (
        not isinstance(estimated_units, int)
        or isinstance(estimated_units, bool)
        or estimated_units < 1
    ):
        raise DomainError(
            "validation_error", "estimated_units must be a positive integer", 422
        )
    if department_key is not None and department_key not in DEPARTMENT_KEYS:
        raise DomainError("validation_error", "department_key is invalid", 422)

    department = None
    if department_key is not None:
        department = session.execute(
            select(OrgDepartment).where(
                OrgDepartment.project_id == project_id,
                OrgDepartment.department_key == department_key,
            )
        ).scalar_one_or_none()
        if department is None:
            raise DomainError(
                "department_not_configured", "department is not configured", 409
            )
        if department.status != "active":
            raise DomainError("department_disabled", "department is disabled", 409)
        if model_tier not in (department.allowed_tiers or []):
            raise DomainError(
                "tier_not_allowed",
                "model tier is not allowed by the department",
                403,
            )

    roster_id = policy_context.get("agent_roster_id")
    if roster_id is not None:
        roster = session.get(OrgAgentRoster, roster_id)
        if roster is None or roster.project_id != project_id:
            raise DomainError("not_found", "agent roster not found", 404)
        if department is not None and roster.department_id != department.id:
            raise DomainError("not_found", "agent roster not found", 404)
        if roster.certification_status != "certified":
            raise DomainError(
                "agent_not_certified", "agent roster is not certified", 403
            )

    account_id = policy_context.get("account_entry_id")
    if account_id is not None:
        account = session.get(AccountPoolEntry, account_id)
        if account is None or account.project_id != project_id:
            raise DomainError(
                "account_entry_missing",
                "account entry is not in this project",
                404,
            )
        if account.status != "approved":
            raise DomainError(
                "account_not_approved", "account entry is not approved", 409
            )
        if model_tier not in (account.allowed_tiers or []):
            raise DomainError(
                "tier_not_allowed",
                "model tier is not allowed by the account",
                403,
            )

    policy = _resolve_policy(session, project_id, department_key)
    if policy is None:
        raise DomainError(
            "quota_policy_missing", "project has no active quota policy", 409
        )
    if policy.allowed_tiers and model_tier not in policy.allowed_tiers:
        raise DomainError(
            "tier_not_allowed",
            "model tier is not allowed by the quota policy",
            403,
        )
    today = now()[:10]
    daily_used, monthly_used = _usage_totals(session, policy.id, today)
    if (
        daily_used + estimated_units > policy.daily_limit_units
        or monthly_used + estimated_units > policy.monthly_limit_units
    ):
        raise DomainError(
            "quota_hard_limit_exceeded",
            "estimated usage exceeds the hard quota limit",
            409,
        )
    unreconciled = session.execute(
        select(BudgetReservation.id)
        .where(
            BudgetReservation.project_id == project_id,
            BudgetReservation.status == "conservative_held",
        )
        .limit(1)
    ).first()
    if unreconciled is not None:
        raise DomainError(
            "conservative_hold_unreconciled",
            "unreconciled conservative hold blocks new reservations",
            409,
        )
    return {
        "policy_id": policy.id,
        "daily_used_units": daily_used,
        "monthly_used_units": monthly_used,
        "model_tier": model_tier,
        "estimated_units": estimated_units,
    }


def _reserve_budget_with_governance_in_tx(
    session,
    service,
    actor: ActorContext,
    task: Task,
    *,
    request: dict,
    policy_context: dict,
) -> dict:
    """同一事务先治理校验、再调用既有 ``_reserve_budget_locked``（无嵌套 begin）。"""
    envelope = session.get(TaskBudgetEnvelope, request["envelope_id"])
    if (
        envelope is None
        or envelope.project_id != task.project_id
        or envelope.task_id != task.id
    ):
        raise DomainError("not_found", "budget envelope not found", 404)
    guard = _governance_guard_in_tx(
        session, task.project_id, policy_context=policy_context
    )
    result = service._reserve_budget_locked(session, actor, **request)
    result["governance"] = guard
    return result


def reserve_task_budget_with_governance(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    """治理校验 + 原子预留单事务入口（供外部/测试调用，不新增 HTTP 写路由）。"""
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    policy_context = {
        "department_key": payload.get("department_key"),
        "agent_roster_id": payload.get("agent_roster_id"),
        "account_entry_id": payload.get("account_entry_id"),
        "model_tier": payload.get("model_tier"),
        "estimated_units": payload.get("estimated_units"),
    }
    known = (
        "envelope_id",
        "mandate_id",
        "expected_mandate_version",
        "agent_instance_id",
        "session_id",
        "executor_kind",
        "bound_enforcement_mode",
        "bound_tokens",
    )
    missing = [field for field in known if payload.get(field) in (None, "")]
    if missing:
        raise DomainError(
            "validation_error",
            f"missing required fields: {', '.join(missing)}",
            422,
        )
    request = {
        "envelope_id": payload["envelope_id"],
        "mandate_id": payload["mandate_id"],
        "expected_mandate_version": payload["expected_mandate_version"],
        "agent_instance_id": payload["agent_instance_id"],
        "session_id": payload["session_id"],
        "executor_kind": payload["executor_kind"],
        "bound_enforcement_mode": payload["bound_enforcement_mode"],
        "bound_tokens": payload["bound_tokens"],
        "slots": payload.get("slots", 1),
        "calls": payload.get("calls", 1),
        "bound_cost_micros": payload.get("bound_cost_micros", 0),
        "lease_id": payload.get("lease_id"),
        "attempt_id": payload.get("attempt_id"),
        "idempotency_key": idempotency_key,
    }
    normalized_payload = {
        key: value for key, value in payload.items() if key != "idempotency_key"
    }
    confirmed_project_id: str | None = None
    try:
        with service.database.session() as read_session:
            task = read_session.get(Task, task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            _member_or_404(service, read_session, actor, task.project_id)
            confirmed_project_id = task.project_id
            _assert_budget_reserve_authorized(read_session, actor, task.project_id)
        with service._immediate_write_session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            _assert_budget_reserve_authorized(session, actor, task.project_id)
            request_payload = {
                "project_id": task.project_id,
                "task_id": task_id,
                "actor_id": actor.actor_id,
                "payload": normalized_payload,
            }

            def action():
                current = session.get(Task, task_id)
                if current is None:
                    raise DomainError("not_found", "task not found", 404)
                return _reserve_budget_with_governance_in_tx(
                    session,
                    service,
                    actor,
                    current,
                    request=request,
                    policy_context=policy_context,
                )

            return service._idempotent(
                session,
                f"governance.budget.reserve:{task_id}:{actor.actor_id}",
                idempotency_key,
                request_payload,
                action,
            )
    except DomainError as exc:
        service._record_rejection(
            actor,
            "governance.budget.reserve",
            "task",
            task_id,
            exc.code,
            project_id=confirmed_project_id,
        )
        raise


def _quota_usage_report_in_tx(
    session, project_id: str, period: str, department_key: str | None = None
) -> dict:
    """聚合 ``quota_usage_ledger`` 与 ``budget_reservations``，未知量单独列账。"""
    today = now()[:10]
    if period == "daily":
        period_key = today
        ledger_period = QuotaUsageLedger.usage_date == period_key
        reservation_period = (
            func.substr(BudgetReservation.created_at, 1, 10) == period_key
        )
    else:
        period_key = today[:7]
        ledger_period = (
            func.substr(QuotaUsageLedger.usage_date, 1, 7) == period_key
        )
        reservation_period = (
            func.substr(BudgetReservation.created_at, 1, 7) == period_key
        )
    ledger_query = select(QuotaUsageLedger).where(
        QuotaUsageLedger.project_id == project_id, ledger_period
    )
    if department_key is not None:
        ledger_query = ledger_query.where(
            QuotaUsageLedger.department_key == department_key
        )
    ledger_rows = session.execute(ledger_query).scalars().all()
    reservations = session.execute(
        select(BudgetReservation).where(
            BudgetReservation.project_id == project_id, reservation_period
        )
    ).scalars().all()
    totals = {
        "reserved_calls": 0,
        "reserved_tokens": 0,
        "reserved_cost_micros": 0,
        "actual_calls": 0,
        "actual_tokens": 0,
        "actual_cost_micros": 0,
        "estimated_calls": 0,
        "estimated_tokens": 0,
        "estimated_cost_micros": 0,
        "unknown_calls": 0,
        "unknown_tokens": 0,
        "unknown_cost_micros": 0,
        "conservative_held_calls": 0,
        "conservative_held_tokens": 0,
        "conservative_held_cost_micros": 0,
    }
    unknown_reservation_count = 0
    reconciled_released_count = 0
    for row in reservations:
        if row.status == "reserved":
            totals["reserved_calls"] += row.reserved_calls
            totals["reserved_tokens"] += row.reserved_tokens
            totals["reserved_cost_micros"] += row.reserved_cost_micros
        if row.status == "conservative_held":
            if row.usage_kind == "estimated":
                totals["estimated_calls"] += row.held_calls
                totals["estimated_tokens"] += row.held_tokens
                totals["estimated_cost_micros"] += row.held_cost_micros
            elif row.usage_kind == "unknown":
                unknown_reservation_count += 1
                totals["unknown_calls"] += row.held_calls
                totals["unknown_tokens"] += row.held_tokens
                totals["unknown_cost_micros"] += row.held_cost_micros
            totals["conservative_held_calls"] += row.held_calls
            totals["conservative_held_tokens"] += row.held_tokens
            totals["conservative_held_cost_micros"] += row.held_cost_micros
        elif row.status in ("settled", "reconciled_settled") and row.usage_kind == "actual":
            totals["actual_calls"] += row.actual_calls
            totals["actual_tokens"] += row.actual_tokens
            totals["actual_cost_micros"] += row.actual_cost_micros
        elif row.status == "reconciled_released":
            reconciled_released_count += 1
    return {
        "project_id": project_id,
        "period": period,
        "period_key": period_key,
        "department_key": department_key,
        "ledger": {
            "units": sum(row.units for row in ledger_rows),
            "entry_count": len(ledger_rows),
        },
        "reservations": {
            **totals,
            "reservation_count": len(reservations),
            "unknown_reservation_count": unknown_reservation_count,
            "reconciled_released_count": reconciled_released_count,
        },
        "generated_at": now(),
    }


def get_quota_usage_report(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    period: str,
    department_key: str | None = None,
) -> dict:
    """只读额度报告：零审计、跨项目 404、WORKER ``restricted_test`` 404。"""
    if period not in ("daily", "monthly"):
        raise DomainError(
            "quota_report_period_invalid",
            "period must be daily or monthly",
            422,
        )
    try:
        QuotaReportQuery(period=period, department_key=department_key)
    except ValidationError as exc:
        raise DomainError(
            "validation_error", "invalid quota report query", 422
        ) from exc
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        if _worker_restricted_in_tx(session, actor, project_id):
            raise DomainError("not_found", "object not found", 404)
        service._authorize(session, actor, "governance.quota.report", project_id)
        return _quota_usage_report_in_tx(
            session, project_id, period, department_key=department_key
        )


def list_account_governance(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """只读账号治理视图：零审计、跨项目 404、WORKER ``restricted_test`` 404。"""
    if status is not None and status not in (
        "pending",
        "approved",
        "rejected",
        "revoked",
    ):
        raise DomainError(
            "validation_error",
            "status must be one of pending/approved/rejected/revoked",
            422,
        )
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise DomainError(
            "validation_error", "limit must be an integer between 1 and 100", 422
        )
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise DomainError(
            "validation_error", "offset must be a non-negative integer", 422
        )
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        if _worker_restricted_in_tx(session, actor, project_id):
            raise DomainError("not_found", "object not found", 404)
        service._authorize(
            session, actor, "account.pool.governance.read", project_id
        )
        query = select(AccountPoolEntry).where(
            AccountPoolEntry.project_id == project_id
        )
        if status is not None:
            query = query.where(AccountPoolEntry.status == status)
        rows = session.execute(
            query.order_by(
                AccountPoolEntry.created_at.asc(), AccountPoolEntry.id.asc()
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {
            "items": [_account_view(row) for row in rows],
            "limit": limit,
            "offset": offset,
        }