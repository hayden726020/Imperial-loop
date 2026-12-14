from __future__ import annotations

import hashlib
import re

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from .db import Database
from .models import (
    AgentIdentity,
    AuditEvent,
    EventThread,
    EventThreadEvent,
    Project,
    ProjectMembership,
    RouterInbox,
    RouterScopeSession,
    Task,
    WorkbenchConversation,
)
from .service import (
    ACTION_ROLES,
    PROJECT_ROLE_CAP,
    SUPREME,
    TESTER,
    ActorContext,
    DomainError,
    new_id,
    now,
)

_SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_VISIBILITY = ("project_internal", "channel_public", "personal_private", "restricted_test")
_STATUSES = ("pending", "processing", "done", "failed", "dead_letter")
_TERMINAL = ("done", "failed", "dead_letter")
_KINDS = ("channel", "conversation", "workbench")
_CREATE_ACTION = "router.message.create"
_READ_ACTION = "router.inbox.read"


def _event(row: RouterInbox) -> dict:
    return {
        "event_id": row.event_id,
        "event_type": row.event_type,
        "seq_id": row.seq_id,
        "sender_actor_id": row.sender_actor_id,
        "permission_source": row.permission_source,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "reference_refs": row.reference_refs,
        "scope_key": row.scope_key,
        "visibility_scope": row.visibility_scope,
        "conversation_ref": row.conversation_ref,
        "status": row.status,
        "attempt_count": row.attempt_count,
        "fencing_token": row.fencing_token,
        "batch_id": row.batch_id,
        "last_error_code": row.last_error_code,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


class RouterRuntimeService:
    def __init__(self, database: Database):
        self.database = database

    @contextmanager
    def _write_session(self):
        """Yield a session in a single ``BEGIN IMMEDIATE`` write transaction.

        For file-backed SQLite this issues ``BEGIN IMMEDIATE`` so the write lock
        is acquired before any read, serialising enqueue/claim/reclaim across
        independent connections and processes sharing the same database file.
        """
        url = self.database.url
        if (
            not url.startswith("sqlite")
            or ":memory:" in url
            or url in ("sqlite:", "sqlite://")
        ):
            with self.database.session() as session:
                with session.begin():
                    yield session
            return
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _connect(dbapi_connection, _record):
            dbapi_connection.isolation_level = None
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()

        @event.listens_for(engine, "begin")
        def _begin(connection):
            connection.exec_driver_sql("BEGIN IMMEDIATE")

        factory = sessionmaker(bind=engine, expire_on_commit=False)
        session = factory()
        try:
            with session.begin():
                yield session
        finally:
            session.close()
            engine.dispose()

    def _require_member(self, session: Session, actor: ActorContext, project_id: str) -> None:
        if actor.actor_type == SUPREME:
            return
        row = session.get(ProjectMembership, (project_id, actor.actor_id))
        if row is None:
            raise DomainError("forbidden", "actor is not permitted for this operation", 403)

    def _membership_role(self, session: Session, actor: ActorContext,
                         project_id: str) -> str | None:
        if actor.actor_type == SUPREME:
            return SUPREME
        row = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        return row.project_role if row is not None else None

    def _restricted_tester(self, session: Session, actor: ActorContext,
                           project_id: str) -> bool:
        return (actor.actor_type == TESTER
                or self._membership_role(session, actor, project_id) == "tester")

    def _deny_restricted(self, actor: ActorContext, action: str) -> None:
        with self.database.session(allow_reentrant=True) as session, session.begin():
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="auth.forbidden",
                object_type="auth",
                object_id=actor.actor_id,
                project_id=None,
                payload={"attempted_action": action, "reason": "restricted tester scope"},
                created_at=now(),
            ))
        raise DomainError(
            "restricted_scope_forbidden",
            "restricted tester scope is isolated and not exposed",
            404,
        )

    def _router_entry_allowed(self, session: Session, actor: ActorContext, action: str,
                              project_id: str | None) -> tuple[bool, str]:
        allowed = ACTION_ROLES.get(action, set())
        if actor.actor_type not in allowed:
            return False, "role not allowed"
        if project_id is not None and actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                return False, "project membership required"
            project_cap = PROJECT_ROLE_CAP.get(membership.project_role, membership.project_role)
            if project_cap not in allowed:
                return False, "project role not allowed"
        return True, ""

    def _deny(self, actor: ActorContext, action: str, project_id: str | None,
              reason: str) -> None:
        with self.database.session(allow_reentrant=True) as session, session.begin():
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="auth.forbidden",
                object_type="auth",
                object_id=actor.actor_id,
                project_id=project_id,
                payload={"attempted_action": action, "reason": reason},
                created_at=now(),
            ))
        raise DomainError("forbidden", "actor is not permitted for this operation", 403)

    def _reject_thread_scope(self, actor: ActorContext, project_id: str,
                             thread_id: str, reason: str) -> None:
        with self.database.session(allow_reentrant=True) as session, session.begin():
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="event.rejected",
                object_type="thread",
                object_id=thread_id,
                project_id=project_id,
                payload={
                    "attempted_action": _CREATE_ACTION,
                    "reason": "thread_event_scope_violation",
                    "detail": reason,
                },
                created_at=now(),
            ))
        raise DomainError("thread_event_scope_violation", reason, 422)

    def _validate_scope(self, session: Session, project_id: str, conversation_ref: str,
                        visibility_scope: str) -> str:
        if not isinstance(project_id, str) or not _SCOPE_RE.match(project_id):
            raise DomainError("router_scope_invalid", "project_id is invalid", 422)
        if session.get(Project, project_id) is None:
            raise DomainError("router_scope_invalid", "project_id does not exist", 422)
        if visibility_scope not in _VISIBILITY:
            raise DomainError("router_scope_invalid", "visibility_scope is invalid", 422)
        if not isinstance(conversation_ref, str) or "/" in conversation_ref:
            raise DomainError("router_scope_invalid", "conversation_ref is invalid", 422)
        if conversation_ref.count(":") != 1:
            raise DomainError("router_scope_invalid",
                              "conversation_ref must contain exactly one colon", 422)
        kind, ref = conversation_ref.split(":", 1)
        if kind not in _KINDS or not _SCOPE_RE.match(ref):
            raise DomainError("router_scope_invalid",
                              "conversation_ref kind or id is invalid", 422)
        if kind == "workbench" and session.get(AgentIdentity, ref) is None:
            raise DomainError("router_scope_invalid", "workbench actor does not exist", 422)
        scope_key = f"rk1/{project_id}/{conversation_ref}/{visibility_scope}"
        if len(scope_key) > 512:
            raise DomainError("router_scope_invalid", "scope_key is too long", 422)
        return scope_key

    def _validate_task_scope(self, session: Session, project_id: str,
                             task_id: str | None) -> None:
        if task_id is None:
            return
        if not isinstance(task_id, str) or not task_id.strip():
            raise DomainError("router_scope_invalid", "task_id is invalid", 422)
        task = session.get(Task, task_id)
        if task is None or task.project_id != project_id:
            raise DomainError("router_scope_invalid",
                              "task_id does not belong to this project", 422)

    def _sender_authorized(self, session: Session, project_id: str, sender_actor_id: str,
                           permission_source: str | None) -> bool:
        identity = session.get(AgentIdentity, sender_actor_id)
        if identity is None or identity.status != "active":
            return False
        if permission_source and ":" in permission_source:
            source_type = permission_source.split(":", 1)[0]
        else:
            source_type = identity.actor_type
        if source_type != identity.actor_type:
            return False
        allowed = ACTION_ROLES.get(_CREATE_ACTION, set())
        if source_type not in allowed:
            return False
        if source_type == SUPREME:
            return True
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == sender_actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            return False
        project_cap = PROJECT_ROLE_CAP.get(membership.project_role, membership.project_role)
        return project_cap in allowed

    def _session_id(self, scope_key: str) -> str:
        return "RSESS-" + hashlib.sha256(("rk1|" + scope_key).encode()).hexdigest()[:32]

    def enqueue_router_event(self, actor: ActorContext, *, project_id: str,
                             conversation_ref: str, visibility_scope: str,
                             event_type: str, payload_ref: str, payload_sha256: str,
                             idempotency_key: str, task_id: str | None = None,
                             reference_refs: list | None = None,
                             thread_id: str | None = None,
                             sender_actor_id: str | None = None,
                             permission_source: str | None = None) -> dict:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
        kind, conv_id = (
            conversation_ref.split(":", 1)
            if isinstance(conversation_ref, str) and conversation_ref.count(":") == 1
            else (None, None)
        )
        restricted = False
        conv_exists = False
        allowed = True
        reason = ""
        if kind == "conversation" and actor.actor_type == TESTER:
            self._deny_restricted(actor, _CREATE_ACTION)
        with self.database.session() as session:
            scope_key = self._validate_scope(
                session, project_id, conversation_ref, visibility_scope
            )
            if (kind == "conversation"
                    and self._restricted_tester(session, actor, project_id)):
                restricted = True
            if not restricted:
                self._validate_task_scope(session, project_id, task_id)
                if kind == "conversation":
                    role = self._membership_role(session, actor, project_id)
                    conv_row = session.get(WorkbenchConversation, conv_id)
                    if (conv_row is not None and actor.actor_type != SUPREME
                            and role is None):
                        raise DomainError(
                            "conversation_not_found", "conversation not found", 404)
                    if conv_row is not None:
                        if conv_row.project_id != project_id:
                            raise DomainError(
                                "conversation_not_found", "conversation not found", 404)
                        if conv_row.visibility_scope != visibility_scope:
                            raise DomainError(
                                "router_scope_invalid",
                                "visibility_scope does not match conversation", 422)
                        if (actor.actor_type != SUPREME
                                and conv_row.owner_actor_id != actor.actor_id):
                            if conv_row.visibility_scope == "personal_private":
                                raise DomainError(
                                    "conversation_not_found",
                                    "conversation not found", 404)
                            raise DomainError(
                                "conversation_owner_required",
                                "only the owner may post to this conversation", 403)
                        if thread_id is not None and thread_id != conv_row.thread_id:
                            raise DomainError(
                                "router_scope_invalid",
                                "thread_id does not match conversation", 422)
                        if thread_id is None:
                            thread_id = conv_row.thread_id
                        conv_exists = True
                    elif conv_id is not None and conv_id.startswith("WBC-"):
                        raise DomainError(
                            "conversation_not_found", "conversation not found", 404)
                allowed, reason = self._router_entry_allowed(
                    session, actor, _CREATE_ACTION, project_id
                )
                if thread_id is not None:
                    link_allowed, link_reason = self._router_entry_allowed(
                        session, actor, "event.thread.link", project_id
                    )
                    if not link_allowed:
                        self._deny(actor, "event.thread.link", project_id,
                                   link_reason)
                    if allowed:
                        thread = session.get(EventThread, thread_id)
                        if thread is None:
                            raise DomainError("not_found", "thread not found", 404)
                        if thread.project_id != project_id:
                            can_visit = actor.actor_type == SUPREME
                            if not can_visit:
                                can_visit = session.execute(
                                    select(ProjectMembership).where(
                                        ProjectMembership.project_id == thread.project_id,
                                        ProjectMembership.actor_id == actor.actor_id,
                                    )
                                ).scalar_one_or_none() is not None
                            if not can_visit:
                                raise DomainError("not_found", "thread not found", 404)
                            self._reject_thread_scope(
                                actor, project_id, thread_id,
                                "event and thread cross project")
                        if thread.visibility_scope != visibility_scope:
                            self._reject_thread_scope(
                                actor, project_id, thread_id,
                                "event and thread visibility mismatch")
        if restricted:
            self._deny_restricted(actor, _CREATE_ACTION)
        if not allowed:
            self._deny(actor, _CREATE_ACTION, project_id, reason)
        if (sender_actor_id is not None and sender_actor_id != actor.actor_id
                and actor.actor_type != SUPREME):
            self._deny(actor, _CREATE_ACTION, project_id,
                       "sender impersonation is forbidden")
        if not isinstance(payload_ref, str) or not payload_ref.strip():
            raise DomainError("router_payload_ref_invalid", "payload_ref is required", 422)
        if not isinstance(payload_sha256, str) or not _SHA_RE.match(payload_sha256):
            raise DomainError("router_payload_ref_invalid", "payload_sha256 is invalid", 422)
        if not isinstance(event_type, str) or not event_type.strip():
            raise DomainError("validation_error", "event_type is required", 422)
        with self._write_session() as session:
            existing = session.execute(
                select(RouterInbox).where(
                    RouterInbox.scope_key == scope_key,
                    RouterInbox.idempotency_key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing is not None:
                if (existing.payload_ref != payload_ref
                        or existing.payload_sha256 != payload_sha256
                        or existing.event_type != event_type
                        or existing.task_id != task_id
                        or existing.reference_refs != (reference_refs or [])):
                    raise DomainError(
                        "idempotency_conflict",
                        "the same idempotency key was used with a different payload",
                        409,
                    )
                return {"event": _event(existing), "event_id": existing.event_id,
                        "scope_key": scope_key, "router_session_id": self._session_id(scope_key),
                        "seq_id": existing.seq_id, "deduped": True}
            session_id = self._session_id(scope_key)
            session_row = session.get(RouterScopeSession, session_id)
            if session_row is None:
                existing_scope = session.execute(
                    select(RouterScopeSession).where(
                        RouterScopeSession.scope_key == scope_key
                    )
                ).scalar_one_or_none()
                if existing_scope is not None:
                    raise DomainError("router_scope_session_conflict",
                                      "scope_key maps to a different router session", 409)
                session.add(RouterScopeSession(
                    router_session_id=session_id, scope_key=scope_key,
                    project_id=project_id, visibility_scope=visibility_scope,
                    created_at=now()))
            seq_id = (session.execute(
                select(sa.func.coalesce(sa.func.max(RouterInbox.seq_id), 0))).scalar() or 0) + 1
            row = RouterInbox(
                event_id="EVT-" + hashlib.sha256(
                    f"{scope_key}|{idempotency_key}".encode()).hexdigest()[:24],
                event_type=event_type, seq_id=seq_id,
                sender_actor_id=sender_actor_id or actor.actor_id,
                permission_source=permission_source or f"{actor.actor_type}:{actor.actor_id}",
                project_id=project_id, task_id=task_id,
                reference_refs=reference_refs or [],
                scope_key=scope_key, visibility_scope=visibility_scope,
                conversation_ref=conversation_ref, idempotency_key=idempotency_key,
                payload_ref=payload_ref, payload_sha256=payload_sha256,
                status="pending", created_at=now(), updated_at=now())
            session.add(row)
            session.flush()
            if conv_exists and conv_id is not None:
                conv = session.get(WorkbenchConversation, conv_id)
                if conv is not None:
                    conv.last_message_seq = max(conv.last_message_seq, seq_id)
                    conv.last_message_at = now()
                    conv.updated_at = now()
                    conv.version = conv.version + 1
                    session.flush()
            if thread_id is not None:
                thread = session.get(EventThread, thread_id)
                if thread is None:
                    raise DomainError("not_found", "thread not found", 404)
                if session.get(EventThreadEvent, (row.event_id, thread_id)) is None:
                    session.add(EventThreadEvent(
                        event_id=row.event_id, thread_id=thread_id,
                        project_id=project_id,
                        visibility_scope=visibility_scope, linked_at=now()))
                    session.flush()
            return {"event": _event(row), "event_id": row.event_id, "scope_key": scope_key,
                    "router_session_id": session_id, "seq_id": seq_id, "deduped": False}

    def claim_router_inbox(self, actor: ActorContext, *, scope_keys: list[str],
                           max_batch: int = 10, lease_seconds: int = 60) -> dict:
        if not isinstance(scope_keys, list) or not scope_keys:
            raise DomainError("router_scope_invalid", "scope_keys is required", 422)
        if len(scope_keys) != 1:
            raise DomainError("router_batch_scope_violation",
                              "cross-scope batching is forbidden", 422)
        if not isinstance(max_batch, int) or max_batch < 1:
            raise DomainError("validation_error", "max_batch must be positive", 422)
        scope_key = scope_keys[0]
        with self._write_session() as session:
            session_row = session.execute(
                select(RouterScopeSession).where(RouterScopeSession.scope_key == scope_key)
            ).scalar_one_or_none()
            if session_row is None:
                raise DomainError("router_scope_invalid", "scope_key does not exist", 422)
            self._require_member(session, actor, session_row.project_id)
            current = now()
            head = session.execute(
                select(RouterInbox).where(
                    RouterInbox.scope_key == scope_key,
                    RouterInbox.status.in_(["pending", "processing"]),
                ).order_by(RouterInbox.seq_id).limit(1)
            ).scalar_one_or_none()
            if head is None:
                return {"batch_id": None, "items": []}
            if head.status == "processing":
                lease = head.lease_expires_at
                if lease and lease > current:
                    raise DomainError("router_inbox_lease_conflict",
                                      "scope head is still in an unexpired lease", 409)
            batch_id = "BAT-" + hashlib.sha256(
                f"{scope_key}|{current}|{head.event_id}".encode()).hexdigest()[:24]
            expires_at = (datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)).isoformat()
            selected = [head]
            if max_batch > 1:
                followers = session.execute(
                    select(RouterInbox).where(
                        RouterInbox.scope_key == scope_key,
                        RouterInbox.seq_id > head.seq_id,
                    ).order_by(RouterInbox.seq_id)
                ).scalars().all()
                for row in followers:
                    if len(selected) >= max_batch:
                        break
                    if row.status != "pending":
                        break
                    selected.append(row)
            for row in selected:
                row.status = "processing"
                row.claim_owner = actor.actor_id
                row.claim_at = current
                row.lease_expires_at = expires_at
                row.fencing_token += 1
                row.batch_id = batch_id
                row.attempt_count += 1
                row.updated_at = current
            session.flush()
            return {"batch_id": batch_id, "items": [_event(row) for row in selected]}

    def authorize_router_batch(self, actor: ActorContext, *, batch_id: str) -> dict:
        if not isinstance(batch_id, str) or not batch_id.strip():
            raise DomainError("validation_error", "batch_id is required", 422)
        with self.database.session() as session:
            rows = session.execute(
                select(RouterInbox).where(RouterInbox.batch_id == batch_id).limit(1)
            ).scalars().all()
            if not rows:
                raise DomainError("router_event_not_found",
                                  f"router batch not found: {batch_id}", 404)
            project_id = rows[0].project_id
            allowed, reason = self._router_entry_allowed(
                session, actor, _READ_ACTION, project_id
            )
        if not allowed:
            self._deny(actor, _READ_ACTION, project_id, reason)
        with self._write_session() as session:
            rows = session.execute(
                select(RouterInbox).where(RouterInbox.batch_id == batch_id)
                .order_by(RouterInbox.seq_id)
            ).scalars().all()
            items = []
            for row in rows:
                authorized = self._sender_authorized(
                    session, row.project_id, row.sender_actor_id, row.permission_source
                )
                if not authorized and row.status != "failed":
                    source_type = (
                        row.permission_source.split(":", 1)[0]
                        if row.permission_source and ":" in row.permission_source
                        else "anonymous"
                    )
                    row.status = "failed"
                    row.last_error_code = "forbidden"
                    row.updated_at = now()
                    session.add(AuditEvent(
                        audit_id=new_id("AUD"),
                        actor_type=source_type,
                        actor_id=row.sender_actor_id,
                        action="auth.forbidden",
                        object_type="router_event",
                        object_id=row.event_id,
                        project_id=row.project_id,
                        payload={"batch_id": batch_id,
                                 "reason": "sender is not authorized for this message"},
                        created_at=now(),
                    ))
                items.append({
                    "event_id": row.event_id,
                    "sender_actor_id": row.sender_actor_id,
                    "authorized": authorized,
                    "status": row.status,
                    "error_code": row.last_error_code if not authorized else None,
                })
            session.flush()
            return {"batch_id": batch_id, "items": items}

    def complete_router_event(self, actor: ActorContext, *, event_id: str,
                              fencing_token: int, status: str,
                              error_code: str | None = None) -> dict:
        if status not in _TERMINAL:
            raise DomainError("validation_error",
                              "status must be one of done/failed/dead_letter", 422)
        if status == "dead_letter" and (
            not isinstance(error_code, str) or not error_code.strip()
        ):
            raise DomainError("validation_error",
                              "dead_letter requires a non-empty error_code", 422)
        with self._write_session() as session:
            row = session.get(RouterInbox, event_id)
            if row is None:
                raise DomainError("router_event_not_found",
                                  f"router event not found: {event_id}", 404)
            self._require_member(session, actor, row.project_id)
            if row.status == "pending" or row.fencing_token != fencing_token:
                raise DomainError("router_fencing_stale",
                                  "fencing token is stale or revoked", 409)
            if row.status in _TERMINAL:
                return {"event": _event(row)}
            row.status = status
            row.last_error_code = error_code
            row.lease_expires_at = None
            row.claim_owner = None
            row.claim_at = None
            row.updated_at = now()
            session.flush()
            return {"event": _event(row)}

    def get_router_inbox_event(self, actor: ActorContext, event_id: str,
                               *, project_id: str | None = None) -> dict:
        with self.database.session() as session:
            row = session.get(RouterInbox, event_id)
            if row is None:
                raise DomainError("router_event_not_found",
                                  f"router event not found: {event_id}", 404)
            if project_id is not None and row.project_id != project_id:
                raise DomainError("router_event_not_found",
                                  f"router event not found: {event_id}", 404)
            allowed, reason = self._router_entry_allowed(
                session, actor, _READ_ACTION, row.project_id
            )
            row_project_id = row.project_id
            result = {"event": _event(row)}
        if not allowed:
            self._deny(actor, _READ_ACTION, row_project_id, reason)
        return result
