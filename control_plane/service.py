from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import Database
from .models import (
    AgentIdentity,
    AuditEvent,
    ExecutionAttempt,
    IdempotencyKey,
    Project,
    ProjectMembership,
    Task,
    TaskEvent,
    TaskRevision,
    Worker,
    WorkerHeartbeat,
)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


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
    "worker.heartbeat": {SUPREME, WORKER},
    "task.create": {SUPREME, DEVELOPER},
    "task.list": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.update": {SUPREME, DEVELOPER},
    "revision.create": {SUPREME, DEVELOPER},
    "revision.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "attempt.create": {SUPREME, AGENT, WORKER},
    "attempt.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "attempt.transition": {SUPREME, AGENT, WORKER},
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

TRANSITION_ROLES = {
    "ready": {SUPREME, DEVELOPER},
    "start_execution": {SUPREME, DEVELOPER, AGENT},
    "execution_succeeded": {SUPREME, DEVELOPER, AGENT},
    "execution_failed": {SUPREME, DEVELOPER, AGENT},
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
        "registered_at": row.registered_at,
        "last_seen_at": row.last_seen_at,
        "version": row.version,
    }


def _heartbeat(row: WorkerHeartbeat) -> dict:
    return {
        "id": row.id,
        "worker_id": row.worker_id,
        "status": row.status,
        "metrics": row.metrics,
        "beat_at": row.beat_at,
        "created_at": row.created_at,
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
        "status": row.status,
        "attempt_no": row.attempt_no,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "evidence": row.evidence,
        "created_at": row.created_at,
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


class LedgerService:
    def __init__(self, database: Database):
        self.database = database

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
        if allowed is not None and actor.actor_type not in allowed:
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

    def create_worker(
        self,
        actor: ActorContext,
        *,
        name: str,
        capabilities: list[str],
        resource_limits: dict,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "name": name,
            "capabilities": capabilities,
            "resource_limits": resource_limits,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "worker.create")

            def action():
                worker = Worker(
                    id=new_id("WRK"),
                    name=name,
                    status="offline",
                    capabilities=capabilities,
                    resource_limits=resource_limits,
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

    def list_workers(self, actor: ActorContext) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "worker.list")
            rows = session.execute(select(Worker).order_by(Worker.registered_at)).scalars().all()
            return [_worker(row) for row in rows]

    def get_worker(self, actor: ActorContext, worker_id: str) -> dict:
        with self.database.session() as session:
            self._authorize(session, actor, "worker.read")
            return _worker(self._require(session, Worker, worker_id, "worker"))

    def heartbeat(
        self,
        actor: ActorContext,
        worker_id: str,
        *,
        status: str,
        metrics: dict,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "worker_id": worker_id,
            "status": status,
            "metrics": metrics,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "worker.heartbeat")

            def action():
                worker = self._require(session, Worker, worker_id, "worker")
                beat = WorkerHeartbeat(
                    id=new_id("HBT"),
                    worker_id=worker_id,
                    status=status,
                    metrics=metrics,
                    beat_at=now(),
                    idempotency_key=idempotency_key or "",
                    created_at=now(),
                )
                session.add(beat)
                worker.status = status
                worker.last_seen_at = beat.beat_at
                worker.version += 1
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="worker.heartbeat",
                    object_type="worker",
                    object_id=worker_id,
                    payload={"status": status},
                )
                session.flush()
                return {"worker": _worker(worker), "heartbeat": _heartbeat(beat)}
            return self._idempotent(
                session, f"worker.heartbeat:{worker_id}", idempotency_key, payload, action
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
                    payload={"transition": transition, "from": previous, "to": task.lifecycle_status},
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
        payload = {
            "task_id": task_id,
            "revision_id": revision_id,
            "worker_id": worker_id,
            "agent_id": actor.actor_id,
            "lease_id": lease_id,
        }
        with self.database.session() as session, session.begin():
            task_probe = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "attempt.create", task_probe.project_id)

            def action():
                task = self._require(session, Task, task_id, "task")
                revision = self._require(session, TaskRevision, revision_id, "revision")
                self._require(session, Worker, worker_id, "worker")
                if revision.task_id != task_id or revision_id != task.current_revision_id:
                    raise DomainError("invalid_attempt", "attempt must target the current task revision")
                if task.lifecycle_status not in {"ready", "running"}:
                    raise DomainError("invalid_attempt", "task is not ready for an execution attempt")
                current = session.execute(
                    select(func.max(ExecutionAttempt.attempt_no)).where(
                        ExecutionAttempt.task_id == task_id
                    )
                ).scalar()
                attempt = ExecutionAttempt(
                    id=new_id("ATT"),
                    task_id=task_id,
                    revision_id=revision_id,
                    worker_id=worker_id,
                    agent_id=actor.actor_id,
                    lease_id=lease_id,
                    status="pending",
                    attempt_no=(current or 0) + 1,
                    started_at=None,
                    finished_at=None,
                    evidence={},
                    idempotency_key=idempotency_key or "",
                    created_at=now(),
                )
                session.add(attempt)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="attempt.created",
                    object_type="attempt",
                    object_id=attempt.id,
                    project_id=task.project_id,
                    payload={"task_id": task_id, "worker_id": worker_id},
                )
                session.flush()
                return {"attempt": _attempt(attempt)}
            return self._idempotent(
                session, f"attempt.create:{task_id}", idempotency_key, payload, action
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

            def action():
                attempt = self._require(session, ExecutionAttempt, attempt_id, "attempt")
                task = self._require(session, Task, attempt.task_id, "task")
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
                    payload={"from": expected_status, "to": status},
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

    def health(self) -> dict:
        state = self.database.schema_state()
        return {
            "status": "ok",
            "database": "ok",
            "service": "control-plane",
            **state,
        }