"""Knowledge, Skill, reuse-reference, and event ledger for CORE-011."""

from __future__ import annotations

import hashlib

from sqlalchemy import or_, select, update

from .admission import SECRET_PATTERNS
from .models import (
    BugCase,
    KnowledgeEntry,
    KnowledgeEntryVersion,
    KnowledgeSkillEvent,
    KnowledgeSkillRef,
    Project,
    ProjectMembership,
    ReleaseBuild,
    Skill,
    SkillReviewEvent,
    SkillVersion,
    Task,
)
from .service import SUPREME, ActorContext, DomainError, new_id, now

KNOWLEDGE_CATEGORIES = (
    "project_knowledge",
    "engineering_standard",
    "lesson",
    "skill_note",
)
KNOWLEDGE_STATUSES = ("draft", "pending", "approved", "deprecated", "revoked")
SKILL_STATUSES = (
    "draft",
    "pending",
    "approved",
    "active",
    "rejected",
    "deprecated",
    "revoked",
)
SUBMIT_OUTCOMES = {"submit"}
KNOWLEDGE_REVIEW_OUTCOMES = {"approve", "deprecate", "revoke"}
SKILL_REVIEW_OUTCOMES = {"approve", "reject", "activate", "deprecate", "revoke"}
REF_TYPES = {"task", "bug_case", "release", "knowledge", "skill"}
EVENT_TYPES = {
    "submit": "submitted",
    "approve": "approved",
    "reject": "rejected",
    "activate": "activated",
    "deprecate": "deprecated",
    "revoke": "revoked",
}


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


def _content_hash(*parts: str) -> str:
    payload = "\n".join(part.strip() for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _clean_text(value: str, field: str, minimum: int, maximum: int) -> str:
    cleaned = value.strip()
    if not minimum <= len(cleaned) <= maximum:
        raise DomainError("validation_error", f"{field} is invalid", 422)
    return cleaned


def _clean_change_reason(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) < 8:
        raise DomainError(
            "validation_error", "change_reason must be at least 8 characters", 422
        )
    return cleaned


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
            action="knowledge.secret_rejected",
            object_type="knowledge_skill",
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


def _entry_view(row: KnowledgeEntry) -> dict:
    return {
        "entry_id": row.id,
        "project_id": row.project_id,
        "knowledge_key": row.knowledge_key,
        "title": row.title,
        "summary": row.summary,
        "body": row.body,
        "category": row.category,
        "visibility_scope": row.visibility_scope,
        "status": row.status,
        "current_version_no": row.current_version_no,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _entry_version_view(row: KnowledgeEntryVersion) -> dict:
    return {
        "version_id": row.id,
        "entry_id": row.entry_id,
        "version_no": row.version_no,
        "title": row.title,
        "summary": row.summary,
        "body": row.body,
        "content_sha256": row.content_sha256,
        "change_reason": row.change_reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _skill_view(row: Skill) -> dict:
    return {
        "skill_id": row.id,
        "project_id": row.project_id,
        "skill_key": row.skill_key,
        "name": row.name,
        "summary": row.summary,
        "status": row.status,
        "current_version_no": row.current_version_no,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _skill_version_view(row: SkillVersion) -> dict:
    return {
        "version_id": row.id,
        "skill_id": row.skill_id,
        "version_no": row.version_no,
        "instruction": row.instruction,
        "risk_level": row.risk_level,
        "content_sha256": row.content_sha256,
        "change_reason": row.change_reason,
        "created_by": row.created_by,
        "created_at": row.created_at,
    }


def _review_event_view(row: SkillReviewEvent) -> dict:
    return {
        "event_id": row.id,
        "skill_id": row.skill_id,
        "skill_version_no": row.skill_version_no,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "reviewer_id": row.reviewer_id,
        "reason": row.reason,
        "created_at": row.created_at,
    }


def _ref_view(row: KnowledgeSkillRef) -> dict:
    return {
        "reference_id": row.id,
        "project_id": row.project_id,
        "source_type": row.source_type,
        "source_id": row.source_id,
        "source_version_no": row.source_version_no,
        "ref_type": row.ref_type,
        "target_id": row.ref_id,
        "used_by": row.used_by,
        "reason": row.reason,
        "created_at": row.created_at,
    }


def _event_view(row: KnowledgeSkillEvent) -> dict:
    return {
        "event_id": row.id,
        "project_id": row.project_id,
        "entity_type": row.entity_type,
        "entity_id": row.entity_id,
        "event_type": row.event_type,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor_id": row.actor_id,
        "reason": row.reason,
        "created_at": row.created_at,
    }


def _require_entry(
    service, session, actor: ActorContext, project_id: str, entry_id: str
) -> KnowledgeEntry:
    row = session.get(KnowledgeEntry, entry_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "knowledge entry not found", 404)
    return row


def _require_skill(
    service, session, actor: ActorContext, project_id: str, skill_id: str
) -> Skill:
    row = session.get(Skill, skill_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "skill not found", 404)
    return row


def _write_event(
    session,
    actor: ActorContext,
    project_id: str,
    entity_type: str,
    entity_id: str,
    event_type: str,
    from_status: str,
    to_status: str,
    reason: str,
) -> None:
    session.add(
        KnowledgeSkillEvent(
            id=new_id("KSEVT"),
            project_id=project_id,
            entity_type=entity_type,
            entity_id=entity_id,
            event_type=event_type,
            from_status=from_status,
            to_status=to_status,
            actor_id=actor.actor_id,
            reason=reason,
            created_at=now(),
        )
    )


def _require_review_reason(outcome: str, reason: str) -> None:
    if outcome in ("reject", "revoke") and len(reason.strip()) < 8:
        raise DomainError(
            "validation_error",
            "reject/revoke reason must be at least 8 characters",
            422,
        )


def create_knowledge_entry(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "knowledge.entry.create", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            _reject_secret(
                service,
                actor,
                project_id,
                {
                    "title": payload["title"],
                    "summary": payload["summary"],
                    "body": payload["body"],
                },
            )
            knowledge_key = _clean_text(
                payload["knowledge_key"], "knowledge_key", 2, 64
            )
            title = _clean_text(payload["title"], "title", 1, 200)
            duplicate = session.execute(
                select(KnowledgeEntry.id).where(
                    KnowledgeEntry.project_id == project_id,
                    KnowledgeEntry.knowledge_key == knowledge_key,
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("knowledge_key_exists", "knowledge key already exists", 409)
            content_sha = _content_hash(
                title, payload["summary"], payload["body"]
            )
            entry = KnowledgeEntry(
                id=new_id("KN"),
                project_id=project_id,
                knowledge_key=knowledge_key,
                title=title,
                summary=payload["summary"].strip(),
                body=payload["body"].strip(),
                category=payload["category"],
                visibility_scope="project",
                status="draft",
                current_version_no=1,
                created_by=actor.actor_id,
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(entry)
            session.flush()
            version = KnowledgeEntryVersion(
                id=new_id("KNV"),
                project_id=project_id,
                entry_id=entry.id,
                version_no=1,
                title=entry.title,
                summary=entry.summary,
                body=entry.body,
                content_sha256=content_sha,
                change_reason="initial version",
                created_by=actor.actor_id,
                created_at=now(),
            )
            session.add(version)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="knowledge.entry.created",
                object_type="knowledge_entry",
                object_id=entry.id,
                project_id=project_id,
                payload={"knowledge_key": entry.knowledge_key, "category": entry.category},
            )
            return {
                "entry": _entry_view(entry),
                "version": _entry_version_view(version),
            }

        return service._idempotent(
            session,
            f"knowledge.entry.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_knowledge_entries(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    q: str | None,
    category: str | None,
    status: str | None,
    limit: int,
    offset: int,
    action: str = "knowledge.entry.read",
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, action, project_id)
        query = select(KnowledgeEntry).where(KnowledgeEntry.project_id == project_id)
        if q:
            pattern = f"%{q}%"
            query = query.where(
                or_(
                    KnowledgeEntry.title.ilike(pattern),
                    KnowledgeEntry.summary.ilike(pattern),
                    KnowledgeEntry.body.ilike(pattern),
                )
            )
        if category is not None:
            query = query.where(KnowledgeEntry.category == category)
        if status is None:
            query = query.where(KnowledgeEntry.status.in_(("approved", "deprecated")))
        else:
            query = query.where(KnowledgeEntry.status == status)
        rows = session.execute(
            query.order_by(KnowledgeEntry.created_at.asc(), KnowledgeEntry.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_entry_view(row) for row in rows]}


def get_knowledge_entry(
    service, actor: ActorContext, project_id: str, entry_id: str
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "knowledge.entry.read", project_id)
        entry = _require_entry(service, session, actor, project_id, entry_id)
        version = session.execute(
            select(KnowledgeEntryVersion)
            .where(
                KnowledgeEntryVersion.entry_id == entry.id,
                KnowledgeEntryVersion.version_no == entry.current_version_no,
            )
        ).scalar_one_or_none()
        return {
            "entry": _entry_view(entry),
            "current_version": _entry_version_view(version) if version else None,
        }


def add_knowledge_version(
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
        service._authorize(session, actor, "knowledge.entry.version.create", project_id)
        entry = _require_entry(service, session, actor, project_id, entry_id)
        request = {
            "project_id": project_id,
            "entry_id": entry_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            _reject_secret(
                service,
                actor,
                project_id,
                {
                    "title": payload["title"],
                    "summary": payload["summary"],
                    "body": payload["body"],
                    "change_reason": payload["change_reason"],
                },
            )
            previous = entry.status
            if previous == "revoked":
                raise DomainError("knowledge_entry_revoked", "entry is revoked", 409)
            if previous not in ("approved", "deprecated"):
                raise DomainError(
                    "knowledge_status_invalid",
                    "only approved or deprecated entries can add a version",
                    409,
                )
            expected = payload["expected_version"]
            title = _clean_text(payload["title"], "title", 1, 200)
            change_reason = _clean_change_reason(payload["change_reason"])
            new_no = entry.current_version_no + 1
            content_sha = _content_hash(
                title, payload["summary"], payload["body"]
            )
            version = KnowledgeEntryVersion(
                id=new_id("KNV"),
                project_id=project_id,
                entry_id=entry.id,
                version_no=new_no,
                title=title,
                summary=payload["summary"].strip(),
                body=payload["body"].strip(),
                content_sha256=content_sha,
                change_reason=change_reason,
                created_by=actor.actor_id,
                created_at=now(),
            )
            session.add(version)
            session.flush()
            result = session.execute(
                update(KnowledgeEntry)
                .where(
                    KnowledgeEntry.id == entry.id,
                    KnowledgeEntry.version == expected,
                )
                .values(
                    title=version.title,
                    summary=version.summary,
                    body=version.body,
                    current_version_no=new_no,
                    status="pending",
                    updated_at=now(),
                    version=KnowledgeEntry.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "entry changed before request", 409)
            session.refresh(entry)
            _write_event(
                session,
                actor,
                project_id,
                "knowledge",
                entry.id,
                "submitted",
                previous,
                "pending",
                payload["change_reason"].strip(),
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="knowledge.entry.version.added",
                object_type="knowledge_entry",
                object_id=entry.id,
                project_id=project_id,
                payload={"version_no": new_no, "content_sha256": content_sha},
            )
            return {
                "entry": _entry_view(entry),
                "version": _entry_version_view(version),
            }

        return service._idempotent(
            session,
            f"knowledge.entry.version:{entry_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def submit_knowledge_entry(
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
        service._authorize(session, actor, "knowledge.entry.submit", project_id)
        if payload.get("outcome") not in SUBMIT_OUTCOMES:
            raise DomainError("forbidden", "submit endpoint accepts only submit", 403)
        entry = _require_entry(service, session, actor, project_id, entry_id)
        request = {
            "project_id": project_id,
            "entry_id": entry_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            previous = entry.status
            if previous == "revoked":
                raise DomainError("knowledge_entry_revoked", "entry is revoked", 409)
            if previous != "draft":
                raise DomainError(
                    "knowledge_status_invalid",
                    "only draft entries can be submitted",
                    409,
                )
            result = session.execute(
                update(KnowledgeEntry)
                .where(
                    KnowledgeEntry.id == entry.id,
                    KnowledgeEntry.version == payload["expected_version"],
                )
                .values(status="pending", updated_at=now(), version=KnowledgeEntry.version + 1)
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "entry changed before request", 409)
            session.refresh(entry)
            _write_event(
                session, actor, project_id, "knowledge", entry.id,
                "submitted", previous, "pending", "",
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="knowledge.entry.transitioned",
                object_type="knowledge_entry",
                object_id=entry.id,
                project_id=project_id,
                payload={"from_status": previous, "to_status": "pending"},
            )
            return {"entry": _entry_view(entry)}

        return service._idempotent(
            session,
            f"knowledge.entry.submit:{entry_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def review_knowledge_entry(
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
        service._authorize(session, actor, "knowledge.entry.review", project_id)
        outcome = payload.get("outcome")
        if outcome not in KNOWLEDGE_REVIEW_OUTCOMES:
            raise DomainError("forbidden", "review endpoint rejects this outcome", 403)
        entry = _require_entry(service, session, actor, project_id, entry_id)
        request = {
            "project_id": project_id,
            "entry_id": entry_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            reason = payload.get("reason", "").strip()
            _reject_secret(service, actor, project_id, {"reason": reason})
            _require_review_reason(outcome, reason)
            previous = entry.status
            if previous == "revoked":
                raise DomainError("knowledge_entry_revoked", "entry is revoked", 409)
            if outcome == "approve":
                if previous != "pending":
                    raise DomainError(
                        "knowledge_status_invalid",
                        "only pending entries can be approved",
                        409,
                    )
                target = "approved"
            elif outcome == "deprecate":
                if previous != "approved":
                    raise DomainError(
                        "knowledge_status_invalid",
                        "only approved entries can be deprecated",
                        409,
                    )
                target = "deprecated"
            else:
                target = "revoked"
            result = session.execute(
                update(KnowledgeEntry)
                .where(
                    KnowledgeEntry.id == entry.id,
                    KnowledgeEntry.version == payload["expected_version"],
                )
                .values(status=target, updated_at=now(), version=KnowledgeEntry.version + 1)
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "entry changed before request", 409)
            session.refresh(entry)
            _write_event(
                session, actor, project_id, "knowledge", entry.id,
                EVENT_TYPES[outcome], previous, target, reason,
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="knowledge.entry.transitioned",
                object_type="knowledge_entry",
                object_id=entry.id,
                project_id=project_id,
                payload={"from_status": previous, "to_status": target},
            )
            return {"entry": _entry_view(entry)}

        return service._idempotent(
            session,
            f"knowledge.entry.review:{entry_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def search_knowledge(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    q: str | None,
    category: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> dict:
    return list_knowledge_entries(
        service,
        actor,
        project_id,
        q=q,
        category=category,
        status=status,
        limit=limit,
        offset=offset,
        action="knowledge.search",
    )


def _require_target(
    session, project_id: str, ref_type: str, ref_id: str
) -> None:
    model = {
        "task": Task,
        "bug_case": BugCase,
        "release": ReleaseBuild,
        "knowledge": KnowledgeEntry,
        "skill": Skill,
    }[ref_type]
    row = session.get(model, ref_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "reference target not found", 404)


def create_knowledge_ref(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "knowledge.ref.record", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            reason = payload.get("reason", "").strip()
            _reject_secret(service, actor, project_id, {"reason": reason})
            source_type = payload["source_type"]
            source_id = payload["source_id"]
            source_version_no = payload["source_version_no"]
            if source_type == "knowledge":
                source = _require_entry(service, session, actor, project_id, source_id)
                if source.status not in ("approved", "deprecated"):
                    raise DomainError(
                        "knowledge_not_approved", "knowledge source is not approved", 409
                    )
                version = session.execute(
                    select(KnowledgeEntryVersion).where(
                        KnowledgeEntryVersion.entry_id == source.id,
                        KnowledgeEntryVersion.version_no == source_version_no,
                    )
                ).scalar_one_or_none()
            else:
                source = _require_skill(service, session, actor, project_id, source_id)
                if source.status != "active":
                    raise DomainError("skill_not_active", "skill source is not active", 409)
                version = session.execute(
                    select(SkillVersion).where(
                        SkillVersion.skill_id == source.id,
                        SkillVersion.version_no == source_version_no,
                    )
                ).scalar_one_or_none()
            if version is None:
                raise DomainError("not_found", "source version not found", 404)
            if source_type == "skill":
                eligible = session.execute(
                    select(SkillReviewEvent.id)
                    .where(
                        SkillReviewEvent.project_id == project_id,
                        SkillReviewEvent.skill_id == source.id,
                        SkillReviewEvent.skill_version_no == source_version_no,
                        SkillReviewEvent.to_status.in_(("approved", "active")),
                    )
                    .limit(1)
                ).scalar_one_or_none()
                if eligible is None:
                    raise DomainError(
                        "skill_not_active",
                        "skill source version is not eligible",
                        409,
                    )
            _require_target(session, project_id, payload["ref_type"], payload["ref_id"])
            duplicate = session.execute(
                select(KnowledgeSkillRef.id).where(
                    KnowledgeSkillRef.project_id == project_id,
                    KnowledgeSkillRef.source_type == source_type,
                    KnowledgeSkillRef.source_id == source_id,
                    KnowledgeSkillRef.source_version_no == source_version_no,
                    KnowledgeSkillRef.ref_type == payload["ref_type"],
                    KnowledgeSkillRef.ref_id == payload["ref_id"],
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("reference_exists", "reference already exists", 409)
            row = KnowledgeSkillRef(
                id=new_id("KSREF"),
                project_id=project_id,
                source_type=source_type,
                source_id=source_id,
                source_version_no=source_version_no,
                ref_type=payload["ref_type"],
                ref_id=payload["ref_id"],
                used_by=actor.actor_id,
                reason=reason,
                created_at=now(),
            )
            session.add(row)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="knowledge.ref.recorded",
                object_type="knowledge_ref",
                object_id=row.id,
                project_id=project_id,
                payload={
                    "source_type": source_type,
                    "source_id": source_id,
                    "ref_type": payload["ref_type"],
                    "ref_id": payload["ref_id"],
                },
            )
            return {"reference": _ref_view(row)}

        return service._idempotent(
            session,
            f"knowledge.ref.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_knowledge_refs(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    source_type: str | None,
    source_id: str | None,
    ref_type: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "knowledge.ref.read", project_id)
        query = select(KnowledgeSkillRef).where(
            KnowledgeSkillRef.project_id == project_id
        )
        if source_type is not None:
            query = query.where(KnowledgeSkillRef.source_type == source_type)
        if source_id is not None:
            query = query.where(KnowledgeSkillRef.source_id == source_id)
        if ref_type is not None:
            query = query.where(KnowledgeSkillRef.ref_type == ref_type)
        rows = session.execute(
            query.order_by(
                KnowledgeSkillRef.created_at.asc(), KnowledgeSkillRef.id.asc()
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_ref_view(row) for row in rows]}


def list_knowledge_events(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    entity_type: str | None,
    entity_id: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "knowledge.events.read", project_id)
        query = select(KnowledgeSkillEvent).where(
            KnowledgeSkillEvent.project_id == project_id
        )
        if entity_type is not None:
            query = query.where(KnowledgeSkillEvent.entity_type == entity_type)
        if entity_id is not None:
            query = query.where(KnowledgeSkillEvent.entity_id == entity_id)
        rows = session.execute(
            query.order_by(
                KnowledgeSkillEvent.created_at.asc(), KnowledgeSkillEvent.id.asc()
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_event_view(row) for row in rows]}


def create_skill(
    service, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "skill.create", project_id)
        request = {"project_id": project_id, "actor_id": actor.actor_id, "payload": payload}

        def action():
            _reject_secret(
                service,
                actor,
                project_id,
                {
                    "name": payload["name"],
                    "summary": payload["summary"],
                    "instruction": payload["instruction"],
                },
            )
            skill_key = _clean_text(
                payload["skill_key"], "skill_key", 2, 64
            )
            name = _clean_text(payload["name"], "name", 1, 200)
            instruction = _clean_text(
                payload["instruction"], "instruction", 1, 20000
            )
            duplicate = session.execute(
                select(Skill.id).where(
                    Skill.project_id == project_id,
                    Skill.skill_key == skill_key,
                )
            ).scalars().first()
            if duplicate is not None:
                raise DomainError("skill_key_exists", "skill key already exists", 409)
            content_sha = _content_hash(instruction)
            skill = Skill(
                id=new_id("SK"),
                project_id=project_id,
                skill_key=skill_key,
                name=name,
                summary=payload["summary"].strip(),
                status="draft",
                current_version_no=1,
                created_by=actor.actor_id,
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(skill)
            session.flush()
            version = SkillVersion(
                id=new_id("SKV"),
                project_id=project_id,
                skill_id=skill.id,
                version_no=1,
                instruction=instruction,
                risk_level=payload["risk_level"],
                content_sha256=content_sha,
                change_reason="initial version",
                created_by=actor.actor_id,
                created_at=now(),
            )
            session.add(version)
            session.flush()
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="skill.created",
                object_type="skill",
                object_id=skill.id,
                project_id=project_id,
                payload={"skill_key": skill.skill_key, "risk_level": version.risk_level},
            )
            return {"skill": _skill_view(skill), "version": _skill_version_view(version)}

        return service._idempotent(
            session,
            f"skill.create:{project_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_skills(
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
        service._authorize(session, actor, "skill.read", project_id)
        query = select(Skill).where(Skill.project_id == project_id)
        if status is None:
            query = query.where(Skill.status.in_(("approved", "active", "deprecated")))
        else:
            query = query.where(Skill.status == status)
        rows = session.execute(
            query.order_by(Skill.created_at.asc(), Skill.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_skill_view(row) for row in rows]}


def get_skill(service, actor: ActorContext, project_id: str, skill_id: str) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "skill.read", project_id)
        skill = _require_skill(service, session, actor, project_id, skill_id)
        version = session.execute(
            select(SkillVersion).where(
                SkillVersion.skill_id == skill.id,
                SkillVersion.version_no == skill.current_version_no,
            )
        ).scalar_one_or_none()
        return {
            "skill": _skill_view(skill),
            "current_version": _skill_version_view(version) if version else None,
        }


def add_skill_version(
    service,
    actor: ActorContext,
    project_id: str,
    skill_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "skill.version.create", project_id)
        skill = _require_skill(service, session, actor, project_id, skill_id)
        request = {
            "project_id": project_id,
            "skill_id": skill_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            _reject_secret(
                service,
                actor,
                project_id,
                {
                    "instruction": payload["instruction"],
                    "change_reason": payload["change_reason"],
                },
            )
            previous = skill.status
            if previous == "revoked":
                raise DomainError("skill_revoked", "skill is revoked", 409)
            if previous not in ("approved", "active", "rejected"):
                raise DomainError(
                    "skill_status_invalid",
                    "only approved, active, or rejected skills can add a version",
                    409,
                )
            expected = payload["expected_version"]
            instruction = _clean_text(
                payload["instruction"], "instruction", 1, 20000
            )
            change_reason = _clean_change_reason(payload["change_reason"])
            new_no = skill.current_version_no + 1
            content_sha = _content_hash(instruction)
            version = SkillVersion(
                id=new_id("SKV"),
                project_id=project_id,
                skill_id=skill.id,
                version_no=new_no,
                instruction=instruction,
                risk_level=payload["risk_level"],
                content_sha256=content_sha,
                change_reason=change_reason,
                created_by=actor.actor_id,
                created_at=now(),
            )
            session.add(version)
            session.flush()
            result = session.execute(
                update(Skill)
                .where(Skill.id == skill.id, Skill.version == expected)
                .values(
                    current_version_no=new_no,
                    status="pending",
                    updated_at=now(),
                    version=Skill.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "skill changed before request", 409)
            session.refresh(skill)
            _write_event(
                session, actor, project_id, "skill", skill.id,
                "submitted", previous, "pending", payload["change_reason"].strip(),
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="skill.version.added",
                object_type="skill",
                object_id=skill.id,
                project_id=project_id,
                payload={"version_no": new_no, "content_sha256": content_sha},
            )
            return {"skill": _skill_view(skill), "version": _skill_version_view(version)}

        return service._idempotent(
            session,
            f"skill.version.create:{skill_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def submit_skill(
    service,
    actor: ActorContext,
    project_id: str,
    skill_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "skill.submit", project_id)
        if payload.get("outcome") not in SUBMIT_OUTCOMES:
            raise DomainError("forbidden", "submit endpoint accepts only submit", 403)
        skill = _require_skill(service, session, actor, project_id, skill_id)
        request = {
            "project_id": project_id,
            "skill_id": skill_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            previous = skill.status
            if previous == "revoked":
                raise DomainError("skill_revoked", "skill is revoked", 409)
            if previous not in ("draft", "rejected"):
                raise DomainError(
                    "skill_status_invalid",
                    "only draft or rejected skills can be submitted",
                    409,
                )
            result = session.execute(
                update(Skill)
                .where(Skill.id == skill.id, Skill.version == payload["expected_version"])
                .values(status="pending", updated_at=now(), version=Skill.version + 1)
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "skill changed before request", 409)
            session.refresh(skill)
            _write_event(
                session, actor, project_id, "skill", skill.id,
                "submitted", previous, "pending", "",
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="skill.transitioned",
                object_type="skill",
                object_id=skill.id,
                project_id=project_id,
                payload={"from_status": previous, "to_status": "pending"},
            )
            return {"skill": _skill_view(skill)}

        return service._idempotent(
            session,
            f"skill.submit:{skill_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def review_skill(
    service,
    actor: ActorContext,
    project_id: str,
    skill_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "skill.review", project_id)
        outcome = payload.get("outcome")
        if outcome not in SKILL_REVIEW_OUTCOMES:
            raise DomainError("forbidden", "review endpoint rejects this outcome", 403)
        skill = _require_skill(service, session, actor, project_id, skill_id)
        request = {
            "project_id": project_id,
            "skill_id": skill_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }

        def action():
            reason = payload.get("reason", "").strip()
            _reject_secret(service, actor, project_id, {"reason": reason})
            _require_review_reason(outcome, reason)
            previous = skill.status
            if previous == "revoked":
                raise DomainError("skill_revoked", "skill is revoked", 409)
            if outcome == "approve":
                if previous != "pending":
                    raise DomainError(
                        "skill_status_invalid", "only pending skills can be approved", 409
                    )
                target = "approved"
            elif outcome == "reject":
                if previous != "pending":
                    raise DomainError(
                        "skill_status_invalid", "only pending skills can be rejected", 409
                    )
                target = "rejected"
            elif outcome == "activate":
                if previous != "approved":
                    raise DomainError(
                        "skill_status_invalid", "only approved skills can be activated", 409
                    )
                target = "active"
            elif outcome == "deprecate":
                if previous not in ("approved", "active"):
                    raise DomainError(
                        "skill_status_invalid",
                        "only approved or active skills can be deprecated",
                        409,
                    )
                target = "deprecated"
            else:
                target = "revoked"
            result = session.execute(
                update(Skill)
                .where(Skill.id == skill.id, Skill.version == payload["expected_version"])
                .values(status=target, updated_at=now(), version=Skill.version + 1)
            )
            if result.rowcount != 1:
                raise DomainError("stale_version", "skill changed before request", 409)
            session.refresh(skill)
            session.add(
                SkillReviewEvent(
                    id=new_id("SKREV"),
                    project_id=project_id,
                    skill_id=skill.id,
                    skill_version_no=skill.current_version_no,
                    from_status=previous,
                    to_status=target,
                    reviewer_id=actor.actor_id,
                    reason=reason,
                    created_at=now(),
                )
            )
            _write_event(
                session, actor, project_id, "skill", skill.id,
                EVENT_TYPES[outcome], previous, target, reason,
            )
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="skill.transitioned",
                object_type="skill",
                object_id=skill.id,
                project_id=project_id,
                payload={"from_status": previous, "to_status": target},
            )
            return {"skill": _skill_view(skill)}

        return service._idempotent(
            session,
            f"skill.review:{skill_id}:{actor.actor_id}",
            idempotency_key,
            request,
            action,
        )


def list_skill_events(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    skill_id: str | None,
    limit: int,
    offset: int,
) -> dict:
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _member_or_404(service, session, actor, project_id)
        service._authorize(session, actor, "skill.events.read", project_id)
        query = select(SkillReviewEvent).where(
            SkillReviewEvent.project_id == project_id
        )
        if skill_id is not None:
            query = query.where(SkillReviewEvent.skill_id == skill_id)
        rows = session.execute(
            query.order_by(
                SkillReviewEvent.created_at.asc(), SkillReviewEvent.id.asc()
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_review_event_view(row) for row in rows]}