"""Phase 3 event/thread/subscription/reference service (CORE-017).

P3-S1 (§5.5) implements the thread/subscription/reference primitives, P3-S2
(§3.3/§3.4) the deterministic pass-through / fallback route, and P3-S3
(§1.2.4/§4.1-§4.5) persistent delivery, idempotent consumption, retry /
dead-letter, decline / blocked, bounded backpressure and wake-up recovery.
P3-S4 (§4.4-§4.5) async tool calls (``async_tool_calls`` / ``event.async.*``)
implement start/complete/cancel/read with cancel-priority, stale fencing and
restart recovery; result and cancellation each emit a NEW ``router_inbox`` row
linked to ``call_id`` through ``event_references``.

Authorization follows the frozen §5.3 rule: role precheck first (403 with
zero reads), then single-object resolution; a missing object or a project the
caller may not access is a uniform 404 (no existence leak). When both ends are
authorized but the scope differs the result is 422. All rejections are audited
through an independent re-entrant session (not rolled back with the business
transaction) and never write business rows.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, create_engine, event, func, or_, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from .db import Database
from .models import (
    AgentIdentity,
    AgentInstance,
    AgentSession,
    AsyncToolCall,
    AuditEvent,
    EventDelivery,
    EventReference,
    EventSubscription,
    EventThread,
    EventThreadEvent,
    GitDelivery,
    IdempotencyKey,
    Project,
    ProjectMembership,
    RouterInbox,
    Task,
    TaskMandate,
    TaskRevision,
)
from .service import (
    ACTION_ROLES,
    PROJECT_ROLE_CAP,
    SUPREME,
    WORKER,
    ActorContext,
    DomainError,
    new_id,
    now,
    payload_hash,
    recheck_bound_mandates,
)

VISIBILITY_SCOPES = (
    "project_internal", "channel_public", "personal_private", "restricted_test",
)
THREAD_KINDS = ("environment", "channel", "conversation")
SUBSCRIPTION_STATUSES = ("active", "paused", "revoked")
ACTIVE_DELIVERY_STATUSES = ("pending", "waiting", "delivered", "failed", "blocked")
TERMINAL_DELIVERY_STATUSES = ("acked", "declined", "dead_letter")
OBJECT_TYPES = (
    "event", "thread", "task", "revision", "agent_instance", "agent_session",
    "async_tool", "delivery", "evidence", "audit", "git_delivery",
)
RELATIONS = (
    "causal", "reply", "evidence", "thread", "task", "async_tool", "correlation",
)
_EVIDENCE_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_OBJECT_MODELS = {
    "event": RouterInbox,
    "thread": EventThread,
    "task": Task,
    "revision": TaskRevision,
    "agent_instance": AgentInstance,
    "agent_session": AgentSession,
    "async_tool": AsyncToolCall,
    "delivery": EventDelivery,
    "audit": AuditEvent,
    "git_delivery": GitDelivery,
}


def _thread(row: EventThread) -> dict:
    return {
        "thread_id": row.thread_id,
        "project_id": row.project_id,
        "visibility_scope": row.visibility_scope,
        "thread_kind": row.thread_kind,
        "thread_key": row.thread_key,
        "created_at": row.created_at,
        "version": row.version,
    }


def _subscription(row: EventSubscription) -> dict:
    return {
        "subscription_id": row.subscription_id,
        "thread_id": row.thread_id,
        "subscriber_actor_id": row.subscriber_actor_id,
        "project_id": row.project_id,
        "visibility_scope": row.visibility_scope,
        "mandate_id": row.mandate_id,
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _reference(row: EventReference) -> dict:
    return {
        "ref_id": row.ref_id,
        "project_id": row.project_id,
        "source_event_id": row.source_event_id,
        "source_object_type": row.source_object_type,
        "source_object_id": row.source_object_id,
        "target_object_type": row.target_object_type,
        "target_object_id": row.target_object_id,
        "relation": row.relation,
        "created_at": row.created_at,
    }


def _async_tool(row: AsyncToolCall) -> dict:
    return {
        "call_id": row.call_id,
        "project_id": row.project_id,
        "event_id": row.event_id,
        "task_id": row.task_id,
        "agent_instance_id": row.agent_instance_id,
        "session_id": row.session_id,
        "tool_name": row.tool_name,
        "status": row.status,
        "request_ref": row.request_ref,
        "request_sha256": row.request_sha256,
        "result_ref": row.result_ref,
        "result_sha256": row.result_sha256,
        "cancel_requested_at": row.cancel_requested_at,
        "fencing_token": row.fencing_token,
        "idempotency_key": row.idempotency_key,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _mandate_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return False
    try:
        parsed = datetime.fromisoformat(expires_at)
    except ValueError:
        return True
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed <= datetime.now(timezone.utc)


class _LeaseConflict(Exception):
    """Internal signal: a row-level optimistic CAS lost the claim race."""

    def __init__(self, delivery_id: str) -> None:
        super().__init__(delivery_id)
        self.delivery_id = delivery_id


class _RouteBackpressure(Exception):
    """Internal signal: a batch of new deliveries would exceed a queue
    watermark. Raised before any business write so ``route_event`` can leave
    the transaction (releasing the SQLite write lock) and audit the rejection
    through an independent session without deadlocking a file database."""

    def __init__(self, project_id: str, event_id: str, message: str) -> None:
        super().__init__(message)
        self.project_id = project_id
        self.event_id = event_id
        self.message = message


class _AsyncReject(Exception):
    """Internal signal: an async-tool transition is rejected for policy (409).

    Raised inside the write transaction so the caller can leave it (rolling
    back and releasing the SQLite write lock) before auditing the rejection
    through an independent session, avoiding a file-database lock deadlock.
    """

    def __init__(self, project_id: str, call_id: str, code: str,
                 message: str, status_code: int,
                 details: dict | None = None) -> None:
        super().__init__(message)
        self.project_id = project_id
        self.call_id = call_id
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class EventRuntimeService:
    def __init__(self, database: Database, *,
                 subscription_queue_limit: int = 100,
                 scope_queue_limit: int = 500,
                 max_delivery_attempts: int = 3,
                 retry_base_seconds: int = 5,
                 retry_max_seconds: int = 300):
        self.database = database
        self.subscription_queue_limit = subscription_queue_limit
        self.scope_queue_limit = scope_queue_limit
        self.max_delivery_attempts = max_delivery_attempts
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds

    @contextmanager
    def _immediate_write_session(self):
        """Yield a session in a single ``BEGIN IMMEDIATE`` write transaction.

        File-backed SQLite acquires the write lock before any read so
        concurrent claims serialise across connections/processes. In-memory
        databases fall back to the normal session. All ``_deny``/``_reject``
        calls MUST happen after leaving this context: auditing through a
        second session while holding the SQLite write lock would deadlock.
        """
        url = self.database.url
        if (not url.startswith("sqlite")
                or ":memory:" in url
                or url in ("sqlite:", "sqlite://")):
            with self.database.session() as session, session.begin():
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

    def _cas_update_delivery(self, session: Session, delivery_id: str,
                             expected_version: int, values: dict) -> int:
        """Row-level optimistic CAS: returns the number of rows updated."""
        result = session.execute(
            update(EventDelivery).where(
                EventDelivery.delivery_id == delivery_id,
                EventDelivery.version == expected_version,
            ).values(**values)
        )
        return result.rowcount

    # ------------------------------------------------------------------
    # authorization primitives (§5.3)
    # ------------------------------------------------------------------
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

    def _reject(self, actor: ActorContext, action: str, project_id: str | None,
                object_type: str, object_id: str, code: str, message: str,
                status_code: int, details: dict | None = None) -> None:
        """Audit a policy rejection through a session independent of the
        business transaction so it survives the rollback (§5.3 :427)."""
        with self.database.session(allow_reentrant=True) as session, session.begin():
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="event.rejected",
                object_type=object_type,
                object_id=object_id,
                project_id=project_id,
                payload={
                    "attempted_action": action,
                    "reason": code,
                    **(details or {}),
                },
                created_at=now(),
            ))
        raise DomainError(code, message, status_code)

    def _reject_async_mandate(self, actor: ActorContext,
                              exc: _AsyncReject) -> None:
        """锁外写 ``async.mandate.rejected`` 后返 403，不写 ``event.rejected``。"""
        with self.database.session(allow_reentrant=True) as session, session.begin():
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="async.mandate.rejected",
                object_type="async_tool",
                object_id=exc.call_id,
                project_id=exc.project_id,
                payload={
                    "code": exc.code,
                    "reason": exc.message,
                    **(exc.details or {}),
                },
                created_at=now(),
            ))
        raise DomainError(
            exc.code, exc.message, exc.status_code, details=exc.details)

    def _precheck(self, actor: ActorContext, action: str) -> None:
        allowed = ACTION_ROLES.get(action)
        if allowed is None or actor.actor_type not in allowed:
            self._deny(actor, action, None, "role not allowed")

    def _can_visit(self, session: Session, actor: ActorContext,
                   project_id: str | None) -> bool:
        if actor.actor_type == SUPREME:
            return True
        if project_id is None:
            return False
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        return membership is not None

    def _require_project(self, session: Session, actor: ActorContext,
                         project_id: str) -> None:
        if session.get(Project, project_id) is None:
            raise DomainError("not_found", "project not found", 404)
        if not self._can_visit(session, actor, project_id):
            raise DomainError("not_found", "project not found", 404)

    def _authorize_write(self, session: Session, actor: ActorContext,
                         action: str, project_id: str) -> None:
        """In-project write cap check: non-member → 404; member whose
        ``PROJECT_ROLE_CAP`` is outside ``ACTION_ROLES[action]`` → 403."""
        if actor.actor_type == SUPREME:
            return
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError("not_found", "project not found", 404)
        project_cap = PROJECT_ROLE_CAP.get(
            membership.project_role, membership.project_role)
        allowed = ACTION_ROLES.get(action, set())
        if project_cap not in allowed:
            self._deny(actor, action, project_id, "project role not allowed")

    def _object_project(self, session: Session, object_type: str,
                        object_id: str) -> tuple[bool, str | None]:
        if object_type == "evidence":
            if _EVIDENCE_RE.match(object_id):
                return True, None
            raise DomainError(
                "validation_error",
                "evidence object_id must match sha256:<64 lowercase hex>", 422)
        if object_type == "audit":
            row = session.execute(
                select(AuditEvent).where(AuditEvent.audit_id == object_id)
            ).scalar_one_or_none()
            if row is None:
                return False, None
            return True, row.project_id
        if object_type == "revision":
            row = session.get(TaskRevision, object_id)
            if row is None:
                return False, None
            task = session.get(Task, row.task_id)
            if task is None:
                return False, None
            return True, task.project_id
        model = _OBJECT_MODELS.get(object_type)
        if model is None:
            return False, None
        row = session.get(model, object_id)
        if row is None:
            return False, None
        return True, getattr(row, "project_id", None)

    def _object_visibility(self, session: Session, object_type: str,
                           object_id: str) -> str | None:
        """Visibility of a Reference-Graph endpoint, or ``None`` when it has
        no visibility dimension. ``event`` is the sole message identity; an
        async-tool call or delivery inherits its event's visibility."""
        if object_type == "thread":
            row = session.get(EventThread, object_id)
            return row.visibility_scope if row is not None else None
        if object_type == "event":
            row = session.get(RouterInbox, object_id)
            return row.visibility_scope if row is not None else None
        if object_type == "subscription":
            row = session.get(EventSubscription, object_id)
            return row.visibility_scope if row is not None else None
        if object_type == "async_tool":
            row = session.get(AsyncToolCall, object_id)
            if row is None:
                return None
            event = session.get(RouterInbox, row.event_id)
            return event.visibility_scope if event is not None else None
        if object_type == "delivery":
            row = session.get(EventDelivery, object_id)
            if row is None:
                return None
            event = session.get(RouterInbox, row.event_id)
            return event.visibility_scope if event is not None else None
        return None

    def _hidden_for_worker(self, session: Session, actor: ActorContext,
                           object_type: str, object_id: str) -> bool:
        """``restricted_test`` endpoints are invisible to WORKER (§5.3)."""
        if actor.actor_type != WORKER:
            return False
        return self._object_visibility(
            session, object_type, object_id) == "restricted_test"

    @staticmethod
    def _require_idempotency(idempotency_key: str | None) -> str:
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise DomainError("idempotency_key_required",
                              "Idempotency-Key is required", 422)
        return idempotency_key

    def _idempotent(self, session: Session, scope: str, key: str,
                    payload: dict, action):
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
                    409,
                )
            result = json.loads(existing.response_json)
            result["deduped"] = True
            return result
        result = action()
        session.add(IdempotencyKey(
            scope=scope, key=key, request_hash=digest, response_status=200,
            response_json=json.dumps(result, ensure_ascii=False), created_at=now(),
        ))
        return result

    # ------------------------------------------------------------------
    # P3-S1 service entry points (§5.1)
    # ------------------------------------------------------------------
    def create_event_thread(self, actor: ActorContext, project_id: str, *,
                            thread_key: str, thread_kind: str,
                            visibility_scope: str,
                            idempotency_key: str) -> dict:
        self._precheck(actor, "event.thread.create")
        self._require_idempotency(idempotency_key)
        if not isinstance(thread_key, str) or not thread_key.strip():
            raise DomainError("thread_scope_invalid", "thread_key is invalid", 422)
        if thread_kind not in THREAD_KINDS:
            raise DomainError("thread_scope_invalid", "thread_kind is invalid", 422)
        if visibility_scope not in VISIBILITY_SCOPES:
            raise DomainError("thread_scope_invalid", "visibility_scope is invalid", 422)
        with self.database.session() as session, session.begin():
            self._require_project(session, actor, project_id)
            self._authorize_write(session, actor, "event.thread.create", project_id)
            scope = f"event.thread.create:{project_id}"
            payload = {
                "thread_key": thread_key,
                "thread_kind": thread_kind,
                "visibility_scope": visibility_scope,
            }
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._create_thread_row(
                    session, project_id, thread_key, thread_kind, visibility_scope),
            )

    def _create_thread_row(self, session: Session, project_id: str,
                           thread_key: str, thread_kind: str,
                           visibility_scope: str) -> dict:
        existing = session.execute(
            select(EventThread).where(
                EventThread.project_id == project_id,
                EventThread.thread_key == thread_key,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise DomainError(
                "thread_key_conflict",
                "thread_key already exists in this project", 409)
        row = EventThread(
            thread_id="THR-" + hashlib.sha256(
                f"{project_id}|{thread_key}".encode()).hexdigest()[:24],
            project_id=project_id, visibility_scope=visibility_scope,
            thread_kind=thread_kind, thread_key=thread_key,
            created_at=now(), version=1)
        session.add(row)
        session.flush()
        return {"thread": _thread(row), "thread_id": row.thread_id,
                "deduped": False}

    def get_event_thread(self, actor: ActorContext, thread_id: str) -> dict:
        self._precheck(actor, "event.thread.read")
        with self.database.session() as session:
            row = session.get(EventThread, thread_id)
            if row is None:
                raise DomainError("not_found", "thread not found", 404)
            if not self._can_visit(session, actor, row.project_id):
                raise DomainError("not_found", "thread not found", 404)
            if (row.visibility_scope == "restricted_test"
                    and actor.actor_type == WORKER):
                raise DomainError("not_found", "thread not found", 404)
            return {"thread": _thread(row)}

    def link_event_thread(self, actor: ActorContext, event_id: str,
                          thread_id: str, *, idempotency_key: str) -> dict:
        self._precheck(actor, "event.thread.link")
        self._require_idempotency(idempotency_key)
        with self.database.session() as session, session.begin():
            event = session.get(RouterInbox, event_id)
            if event is None:
                raise DomainError("not_found", "event not found", 404)
            thread = session.get(EventThread, thread_id)
            if thread is None:
                raise DomainError("not_found", "thread not found", 404)
            if not self._can_visit(session, actor, event.project_id):
                raise DomainError("not_found", "event not found", 404)
            if not self._can_visit(session, actor, thread.project_id):
                raise DomainError("not_found", "thread not found", 404)
            self._authorize_write(session, actor, "event.thread.link",
                                  event.project_id)
            scope = f"event.thread.link:{event.project_id}"
            payload = {"event_id": event_id, "thread_id": thread_id}
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._link_thread_row(
                    session, actor, event, thread),
            )

    def _link_thread_row(self, session: Session, actor: ActorContext,
                         event: RouterInbox, thread: EventThread) -> dict:
        if thread.project_id != event.project_id:
            self._reject(
                actor, "event.thread.link", event.project_id, "thread",
                thread.thread_id, "thread_event_scope_violation",
                "event and thread cross project", 422)
        if thread.visibility_scope != event.visibility_scope:
            self._reject(
                actor, "event.thread.link", event.project_id, "thread",
                thread.thread_id, "thread_event_scope_violation",
                "event and thread visibility mismatch", 422)
        existing = session.get(EventThreadEvent,
                               (event.event_id, thread.thread_id))
        if existing is not None:
            return {"event_id": event.event_id, "thread_id": thread.thread_id,
                    "linked": False, "deduped": False}
        session.add(EventThreadEvent(
            event_id=event.event_id, thread_id=thread.thread_id,
            project_id=event.project_id,
            visibility_scope=event.visibility_scope, linked_at=now()))
        session.flush()
        return {"event_id": event.event_id, "thread_id": thread.thread_id,
                "linked": True, "deduped": False}

    def subscribe_thread(self, actor: ActorContext, thread_id: str, *,
                         subscriber_actor_id: str, mandate_id: str | None = None,
                         idempotency_key: str) -> dict:
        self._precheck(actor, "event.subscription.create")
        self._require_idempotency(idempotency_key)
        if actor.actor_type == WORKER and subscriber_actor_id != actor.actor_id:
            self._deny(actor, "event.subscription.create", None,
                       "worker may only subscribe self")
        with self.database.session() as session, session.begin():
            thread = session.get(EventThread, thread_id)
            if thread is None:
                raise DomainError("not_found", "thread not found", 404)
            if not self._can_visit(session, actor, thread.project_id):
                raise DomainError("not_found", "thread not found", 404)
            if (thread.visibility_scope == "restricted_test"
                    and actor.actor_type == WORKER):
                raise DomainError("not_found", "thread not found", 404)
            self._authorize_write(session, actor, "event.subscription.create",
                                  thread.project_id)
            subscriber = session.get(AgentIdentity, subscriber_actor_id)
            if subscriber is None or not self._can_visit(
                    session, ActorContext(
                        actor_id=subscriber_actor_id,
                        actor_type=subscriber.actor_type,
                        name=subscriber.name), thread.project_id):
                self._reject(
                    actor, "event.subscription.create", thread.project_id,
                    "agent_identity", subscriber_actor_id,
                    "event_subscription_forbidden",
                    "subscriber is not permitted for this project", 403)
            if mandate_id is not None:
                mandate = session.get(TaskMandate, mandate_id)
                if (mandate is None
                        or mandate.project_id != thread.project_id
                        or mandate.status != "active"
                        or _mandate_expired(mandate.expires_at)):
                    self._reject(
                        actor, "event.subscription.create", thread.project_id,
                        "task_mandate", mandate_id,
                        "event_subscription_forbidden",
                        "mandate is not valid for this thread", 403)
            scope = f"event.subscription.create:{thread.project_id}"
            payload = {
                "thread_id": thread_id,
                "subscriber_actor_id": subscriber_actor_id,
                "mandate_id": mandate_id,
            }
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._subscribe_row(
                    session, thread, actor, subscriber_actor_id, mandate_id),
            )

    def _subscribe_row(self, session: Session, thread: EventThread,
                       actor: ActorContext, subscriber_actor_id: str,
                       mandate_id: str | None) -> dict:
        existing = session.execute(
            select(EventSubscription).where(
                EventSubscription.thread_id == thread.thread_id,
                EventSubscription.subscriber_actor_id == subscriber_actor_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return {"subscription": _subscription(existing),
                    "subscription_id": existing.subscription_id,
                    "deduped": True}
        row = EventSubscription(
            subscription_id="SUB-" + hashlib.sha256(
                f"{thread.thread_id}|{subscriber_actor_id}".encode()).hexdigest()[:24],
            thread_id=thread.thread_id, subscriber_actor_id=subscriber_actor_id,
            project_id=thread.project_id,
            visibility_scope=thread.visibility_scope, mandate_id=mandate_id,
            status="active", created_by=actor.actor_id,
            created_at=now(), updated_at=now(), version=1)
        session.add(row)
        session.flush()
        return {"subscription": _subscription(row),
                "subscription_id": row.subscription_id, "deduped": False}

    def unsubscribe_thread(self, actor: ActorContext, subscription_id: str, *,
                           thread_id: str | None = None,
                           reason: str | None = None,
                           idempotency_key: str) -> dict:
        self._precheck(actor, "event.subscription.manage")
        self._require_idempotency(idempotency_key)
        with self.database.session() as session, session.begin():
            row = session.get(EventSubscription, subscription_id)
            if row is None:
                raise DomainError("event_subscription_not_found",
                                  "subscription not found", 404)
            if not self._can_visit(session, actor, row.project_id):
                raise DomainError("event_subscription_not_found",
                                  "subscription not found", 404)
            if thread_id is not None and row.thread_id != thread_id:
                raise DomainError("event_subscription_not_found",
                                  "subscription not found", 404)
            self._authorize_write(session, actor, "event.subscription.manage",
                                  row.project_id)
            if actor.actor_type == WORKER and row.subscriber_actor_id != actor.actor_id:
                self._deny(actor, "event.subscription.manage", row.project_id,
                           "worker may only manage own subscription")
            scope = f"event.subscription.manage:{row.project_id}"
            payload = {"subscription_id": subscription_id,
                       "thread_id": thread_id, "reason": reason}
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._revoke_subscription_row(
                    session, row, actor, reason),
            )

    def _revoke_subscription_row(self, session: Session,
                                 row: EventSubscription, actor: ActorContext,
                                 reason: str | None) -> dict:
        if row.status != "revoked":
            row.status = "revoked"
            row.updated_at = now()
            row.version += 1
            session.flush()
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="event.subscription.revoked",
                object_type="event_subscription",
                object_id=row.subscription_id,
                project_id=row.project_id,
                payload={
                    "subscription_id": row.subscription_id,
                    "thread_id": row.thread_id,
                    "subscriber_actor_id": row.subscriber_actor_id,
                    "reason": reason,
                    "status": "revoked",
                },
                created_at=now(),
            ))
            session.flush()
        return {"subscription": _subscription(row), "deduped": False}

    # ------------------------------------------------------------------
    # P3-S2 deterministic pass-through / fallback routing (§3.3, §3.4)
    # ------------------------------------------------------------------
    def route_event(self, actor: ActorContext, event_id: str, *,
                    idempotency_key: str) -> dict:
        self._precheck(actor, "event.route")
        self._require_idempotency(idempotency_key)
        try:
            with self.database.session() as session, session.begin():
                event = session.get(RouterInbox, event_id)
                if event is None or not self._can_visit(
                        session, actor, event.project_id):
                    raise DomainError("not_found", "event not found", 404)
                self._authorize_write(session, actor, "event.route",
                                      event.project_id)
                scope = f"event.route:{event.project_id}"
                payload = {"event_id": event_id}
                return self._idempotent(
                    session, scope, idempotency_key, payload,
                    lambda: self._route_event_row(
                        session, actor, event, idempotency_key),
                )
        except _RouteBackpressure as exc:
            # The transaction has already rolled back and released the write
            # lock; auditing here opens a fresh connection safely (§5.3).
            self._reject(
                actor, "event.route", exc.project_id, "event", exc.event_id,
                "event_backpressure_exceeded", exc.message, 429)

    def _subscription_deliverable(self, session: Session, actor: ActorContext,
                                  event: RouterInbox,
                                  subscription: EventSubscription) -> bool:
        if subscription.project_id != event.project_id:
            if not self._can_visit(session, actor, subscription.project_id):
                raise DomainError("not_found", "event not found", 404)
            self._reject(
                actor, "event.route", event.project_id, "event_subscription",
                subscription.subscription_id, "event_pass_through_scope_violation",
                "subscription project does not match event", 422)
        if subscription.visibility_scope != event.visibility_scope:
            self._reject(
                actor, "event.route", event.project_id, "event_subscription",
                subscription.subscription_id, "event_pass_through_scope_violation",
                "subscription scope does not match event", 422)
        existing = session.execute(
            select(EventDelivery).where(
                EventDelivery.subscription_id == subscription.subscription_id,
                EventDelivery.event_id == event.event_id,
            )
        ).scalar_one_or_none()
        if existing is not None and existing.status in (
                "acked", "declined", "dead_letter"):
            return False
        subscriber = session.get(AgentIdentity, subscription.subscriber_actor_id)
        if subscriber is None or subscriber.status != "active":
            return False
        if (event.visibility_scope == "restricted_test"
                and subscriber.actor_type == WORKER):
            return False
        if not self._can_visit(
                session,
                ActorContext(actor_id=subscription.subscriber_actor_id,
                             actor_type=subscriber.actor_type,
                             name=subscriber.name),
                event.project_id):
            return False
        if subscription.mandate_id is not None:
            mandate = session.get(TaskMandate, subscription.mandate_id)
            if (mandate is None
                    or mandate.project_id != event.project_id
                    or mandate.status != "active"
                    or _mandate_expired(mandate.expires_at)):
                return False
        return True

    def _precheck_route_backpressure(self, session: Session,
                                     event: RouterInbox,
                                     to_create: list[EventSubscription]) -> None:
        """Read-only batch watermark precheck run before ANY ``add``/``flush``.

        All deliveries this route would create share the event's scope_key, so
        the scope-level check counts the whole batch. If any watermark is
        exceeded it raises ``_RouteBackpressure``; the caller leaves the
        transaction (zero writes, zero held lock) before auditing the 429."""
        if not to_create:
            return
        scope_active = session.execute(
            select(func.count()).select_from(EventDelivery).join(
                RouterInbox, RouterInbox.event_id == EventDelivery.event_id
            ).where(
                EventDelivery.project_id == event.project_id,
                RouterInbox.scope_key == event.scope_key,
                EventDelivery.status.in_(ACTIVE_DELIVERY_STATUSES),
            )
        ).scalar_one()
        if scope_active + len(to_create) > self.scope_queue_limit:
            raise _RouteBackpressure(
                event.project_id, event.event_id,
                "scope delivery queue is full")
        for subscription in to_create:
            subscription_active = session.execute(
                select(func.count()).select_from(EventDelivery).where(
                    EventDelivery.subscription_id == subscription.subscription_id,
                    EventDelivery.status.in_(ACTIVE_DELIVERY_STATUSES),
                )
            ).scalar_one()
            if subscription_active + 1 > self.subscription_queue_limit:
                raise _RouteBackpressure(
                    event.project_id, event.event_id,
                    "subscription delivery queue is full")

    def _create_delivery(self, session: Session, event: RouterInbox,
                         subscription: EventSubscription,
                         idempotency_key: str) -> EventDelivery:
        row = EventDelivery(
            delivery_id="DLV-" + hashlib.sha256(
                f"{event.event_id}|{subscription.subscription_id}".encode()
            ).hexdigest()[:24],
            event_id=event.event_id,
            subscription_id=subscription.subscription_id,
            project_id=event.project_id,
            status="pending", attempt_count=0,
            idempotency_key=f"{idempotency_key}:{subscription.subscription_id}",
            fencing_token=0, created_at=now(), updated_at=now(), version=1)
        session.add(row)
        session.flush()
        return row

    def _audit_route(self, session: Session, actor: ActorContext,
                     event: RouterInbox, outcome: str, deliveries: list,
                     subscription_ids: list[str]) -> None:
        session.add(AuditEvent(
            audit_id=new_id("AUD"),
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=("event.route.pass_through" if outcome == "pass_through"
                    else "event.route.fallback"),
            object_type="event",
            object_id=event.event_id,
            project_id=event.project_id,
            payload={
                "event_id": event.event_id,
                "scope_key": event.scope_key,
                "seq_id": event.seq_id,
                "route_outcome": outcome,
                "delivery_ids": [item["delivery_id"] for item in deliveries],
                "subscription_ids": subscription_ids,
            },
            created_at=now(),
        ))
        session.flush()

    def _route_event_row(self, session: Session, actor: ActorContext,
                         event: RouterInbox, idempotency_key: str) -> dict:
        linked = session.execute(
            select(EventThreadEvent).where(
                EventThreadEvent.event_id == event.event_id,
                EventThreadEvent.project_id == event.project_id,
            )
        ).scalars().all()
        eligible: list[EventSubscription] = []
        seen: set[str] = set()
        for row in linked:
            subscriptions = session.execute(
                select(EventSubscription).where(
                    EventSubscription.thread_id == row.thread_id,
                    EventSubscription.status == "active",
                )
            ).scalars().all()
            for subscription in subscriptions:
                if subscription.subscription_id in seen:
                    continue
                if self._subscription_deliverable(
                        session, actor, event, subscription):
                    seen.add(subscription.subscription_id)
                    eligible.append(subscription)
        if not eligible:
            self._audit_route(
                session, actor, event, "fallback_to_router", [], [])
            return {"event_id": event.event_id,
                    "route_outcome": "fallback_to_router",
                    "deliveries": [], "deduped": False}
        deliveries: list[dict] = []
        # Resolve existing deliveries and the set that still needs a new row
        # BEFORE writing anything, so the batch watermark precheck can abort
        # with zero writes and zero held SQLite write lock.
        existing: dict[str, EventDelivery] = {}
        to_create: list[EventSubscription] = []
        for subscription in eligible:
            found = session.execute(
                select(EventDelivery).where(
                    EventDelivery.subscription_id == subscription.subscription_id,
                    EventDelivery.event_id == event.event_id,
                )
            ).scalar_one_or_none()
            if found is not None:
                existing[subscription.subscription_id] = found
            else:
                to_create.append(subscription)
        self._precheck_route_backpressure(session, event, to_create)
        for subscription in eligible:
            delivery = existing.get(subscription.subscription_id)
            if delivery is None:
                delivery = self._create_delivery(
                    session, event, subscription, idempotency_key)
            deliveries.append({
                "delivery_id": delivery.delivery_id,
                "subscription_id": delivery.subscription_id,
                "subscriber_actor_id": subscription.subscriber_actor_id,
                "status": delivery.status,
            })
        self._audit_route(
            session, actor, event, "pass_through", deliveries,
            [subscription.subscription_id for subscription in eligible])
        return {"event_id": event.event_id,
                "route_outcome": "pass_through",
                "deliveries": deliveries, "deduped": False}

    # ------------------------------------------------------------------
    # P3-S3 persistent delivery / idempotent consumption / retry / wake-up
    # ------------------------------------------------------------------
    @staticmethod
    def _delivery_view(row: EventDelivery) -> dict:
        return {
            "delivery_id": row.delivery_id,
            "event_id": row.event_id,
            "subscription_id": row.subscription_id,
            "project_id": row.project_id,
            "status": row.status,
            "attempt_count": row.attempt_count,
            "fencing_token": row.fencing_token,
            "version": row.version,
            "claim_owner": row.claim_owner,
            "last_error_code": row.last_error_code,
            "next_retry_at": row.next_retry_at,
            "lease_expires_at": row.lease_expires_at,
        }

    def _audit_delivery(self, session: Session, actor: ActorContext,
                        action: str, row: EventDelivery,
                        event: RouterInbox | None,
                        extra: dict | None = None) -> None:
        session.add(AuditEvent(
            audit_id=new_id("AUD"),
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=action,
            object_type="event_delivery",
            object_id=row.delivery_id,
            project_id=row.project_id,
            payload={
                "delivery_id": row.delivery_id,
                "event_id": row.event_id,
                "subscription_id": row.subscription_id,
                "scope_key": event.scope_key if event is not None else None,
                "seq_id": event.seq_id if event is not None else None,
                "fencing_token": row.fencing_token,
                "attempt_count": row.attempt_count,
                "status": row.status,
                **(extra or {}),
            },
            created_at=now(),
        ))

    def _resolve_delivery(self, session: Session, actor: ActorContext,
                          delivery_id: str) -> EventDelivery:
        row = session.get(EventDelivery, delivery_id)
        if row is None:
            raise DomainError("not_found", "delivery not found", 404)
        if not self._can_visit(session, actor, row.project_id):
            raise DomainError("not_found", "delivery not found", 404)
        event = session.get(RouterInbox, row.event_id)
        if (event is not None and event.visibility_scope == "restricted_test"
                and actor.actor_type == WORKER):
            raise DomainError("not_found", "delivery not found", 404)
        return row

    def _subscriber_eligible(self, session: Session,
                             subscription: EventSubscription) -> bool:
        subscriber = session.get(AgentIdentity, subscription.subscriber_actor_id)
        if subscriber is None or subscriber.status != "active":
            return False
        if (subscription.visibility_scope == "restricted_test"
                and subscriber.actor_type == WORKER):
            return False
        if not self._can_visit(
                session,
                ActorContext(actor_id=subscription.subscriber_actor_id,
                             actor_type=subscriber.actor_type,
                             name=subscriber.name),
                subscription.project_id):
            return False
        if subscription.mandate_id is not None:
            mandate = session.get(TaskMandate, subscription.mandate_id)
            if (mandate is None
                    or mandate.project_id != subscription.project_id
                    or mandate.status != "active"
                    or _mandate_expired(mandate.expires_at)):
                return False
        return True

    @staticmethod
    def _claimable(row: EventDelivery, now_ts: str) -> bool:
        if row.status == "pending":
            return row.next_retry_at is None or row.next_retry_at <= now_ts
        if row.status == "delivered":
            return (row.lease_expires_at is not None
                    and row.lease_expires_at <= now_ts)
        if row.status == "failed":
            return (row.next_retry_at is not None
                    and row.next_retry_at <= now_ts)
        return False

    def _blocked_row(self, session: Session, actor: ActorContext,
                     row: EventDelivery, code: str) -> None:
        event = session.get(RouterInbox, row.event_id)
        row.status = "blocked"
        row.last_error_code = code
        row.next_retry_at = None
        row.lease_expires_at = None
        row.updated_at = now()
        row.version += 1
        session.flush()
        self._audit_delivery(
            session, actor, "event.delivery.blocked", row, event,
            {"reason": code, "route_outcome": "fallback_to_router"})

    def claim_event_deliveries(self, actor: ActorContext, *,
                               subscription_id: str, max_batch: int = 10,
                               lease_seconds: int = 60) -> dict:
        self._precheck(actor, "event.delivery.claim")
        if (not isinstance(max_batch, int) or isinstance(max_batch, bool)
                or max_batch < 1 or max_batch > 100):
            raise DomainError("validation_error", "max_batch is invalid", 422)
        if (not isinstance(lease_seconds, int) or isinstance(lease_seconds, bool)
                or lease_seconds < 1):
            raise DomainError("validation_error", "lease_seconds is invalid", 422)
        # Resolve and authorize in a plain read session so every 403/404 leaves
        # before the BEGIN IMMEDIATE write lock is taken (§5.3 order).
        with self.database.session() as session:
            subscription = session.get(EventSubscription, subscription_id)
            if subscription is None:
                raise DomainError("event_subscription_not_found",
                                  "subscription not found", 404)
            project_id = subscription.project_id
            if not self._can_visit(session, actor, project_id):
                raise DomainError("event_subscription_not_found",
                                  "subscription not found", 404)
            if (subscription.visibility_scope == "restricted_test"
                    and actor.actor_type == WORKER):
                raise DomainError("event_subscription_not_found",
                                  "subscription not found", 404)
            self._authorize_write(session, actor, "event.delivery.claim",
                                  project_id)
            if (actor.actor_type == WORKER
                    and subscription.subscriber_actor_id != actor.actor_id):
                self._deny(actor, "event.delivery.claim", project_id,
                           "worker may only claim own subscription")
            if subscription.status in ("revoked", "paused"):
                return {"subscription_id": subscription_id,
                        "deliveries": [], "deduped": False}
        try:
            with self._immediate_write_session() as session:
                subscription = session.get(EventSubscription, subscription_id)
                if subscription is None:
                    raise DomainError("event_subscription_not_found",
                                      "subscription not found", 404)
                if subscription.status in ("revoked", "paused"):
                    return {"subscription_id": subscription_id,
                            "deliveries": [], "deduped": False}
                now_ts = now()
                rows = session.execute(
                    select(EventDelivery, RouterInbox.scope_key,
                           RouterInbox.seq_id).join(
                        RouterInbox, RouterInbox.event_id == EventDelivery.event_id
                    ).where(
                        EventDelivery.subscription_id == subscription_id,
                    ).order_by(
                        RouterInbox.scope_key.asc(), RouterInbox.seq_id.asc(),
                        EventDelivery.created_at.asc())
                ).all()
                claimable: list[tuple[EventDelivery, str, int]] = []
                blocked_scopes: set[str] = set()
                for row, scope_key, seq_id in rows:
                    if scope_key in blocked_scopes:
                        continue
                    # A terminal delivery never blocks later seqs in the scope.
                    if row.status in TERMINAL_DELIVERY_STATUSES:
                        continue
                    # Any other non-terminal row that is not yet claimable
                    # (unexpired delivered lease, future retry ``failed``,
                    # ``waiting``/``blocked``) occupies the head-of-line and
                    # blocks every later seq in this scope_key (§5.3), so an
                    # in-flight earlier seq stays ackable and is never
                    # stranded behind a claimed-then-acked newer seq.
                    if not self._claimable(row, now_ts):
                        blocked_scopes.add(scope_key)
                        continue
                    claimable.append((row, scope_key, seq_id))
                    if len(claimable) >= max_batch:
                        break
                if claimable and not self._subscriber_eligible(
                        session, subscription):
                    for row, _scope_key, _seq_id in claimable:
                        self._blocked_row(session, actor, row,
                                          "event_subscription_forbidden")
                    return {"subscription_id": subscription_id,
                            "deliveries": [], "deduped": False}
                deliveries: list[dict] = []
                lease = (datetime.now(timezone.utc)
                         + timedelta(seconds=lease_seconds)).isoformat()
                for row, scope_key, seq_id in claimable:
                    values = {
                        "status": "delivered",
                        "claim_owner": actor.actor_id,
                        "claim_at": now_ts,
                        "lease_expires_at": lease,
                        "attempt_count": row.attempt_count + 1,
                        "fencing_token": row.fencing_token + 1,
                        "next_retry_at": None,
                        "updated_at": now_ts,
                        "version": row.version + 1,
                    }
                    if self._cas_update_delivery(
                            session, row.delivery_id, row.version,
                            values) != 1:
                        raise _LeaseConflict(row.delivery_id)
                    session.expire(row)
                    event = session.get(RouterInbox, row.event_id)
                    self._audit_delivery(
                        session, actor, "event.delivery.claimed", row, event)
                    view = self._delivery_view(row)
                    view["scope_key"] = scope_key
                    view["seq_id"] = seq_id
                    deliveries.append(view)
                return {"subscription_id": subscription_id,
                        "deliveries": deliveries, "deduped": False}
        except _LeaseConflict as exc:
            self._reject(
                actor, "event.delivery.claim", project_id, "delivery",
                exc.delivery_id, "event_delivery_lease_conflict",
                "the delivery lease was taken by a concurrent claim", 409,
                {"delivery_id": exc.delivery_id})
        except OperationalError as exc:
            message = str(exc).lower()
            if "locked" not in message and "busy" not in message:
                raise
            self._reject(
                actor, "event.delivery.claim", project_id, "delivery",
                subscription_id, "event_delivery_lease_conflict",
                "the delivery lease was taken by a concurrent claim", 409,
                {"subscription_id": subscription_id})

    def ack_event_delivery(self, actor: ActorContext, delivery_id: str, *,
                           fencing_token: int, idempotency_key: str,
                           expected_version: int | None = None) -> dict:
        self._precheck(actor, "event.delivery.ack")
        self._require_idempotency(idempotency_key)
        if (not isinstance(fencing_token, int)
                or isinstance(fencing_token, bool) or fencing_token < 1):
            raise DomainError("validation_error", "fencing_token is invalid", 422)
        with self.database.session() as session, session.begin():
            row = self._resolve_delivery(session, actor, delivery_id)
            self._authorize_write(session, actor, "event.delivery.ack",
                                  row.project_id)
            if (actor.actor_type == WORKER
                    and row.claim_owner != actor.actor_id):
                self._deny(actor, "event.delivery.ack", row.project_id,
                           "worker must own the delivery claim")
            scope = f"event.delivery.ack:{row.project_id}"
            payload = {"delivery_id": delivery_id,
                       "fencing_token": fencing_token,
                       "expected_version": expected_version}
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._ack_row(session, actor, row, fencing_token,
                                      expected_version))

    def _ack_row(self, session: Session, actor: ActorContext,
                 row: EventDelivery, fencing_token: int,
                 expected_version: int | None) -> dict:
        if fencing_token != row.fencing_token:
            self._reject(
                actor, "event.delivery.ack", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_fencing",
                "fencing token is stale", 409,
                {"provided_fencing_token": fencing_token,
                 "current_fencing_token": row.fencing_token})
        if row.status == "acked" and row.fencing_token == fencing_token:
            return {**self._delivery_view(row), "deduped": True}
        if expected_version is not None and expected_version != row.version:
            self._reject(
                actor, "event.delivery.ack", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery version is stale", 409,
                {"expected_version": expected_version,
                 "current_version": row.version})
        if row.status != "delivered":
            self._reject(
                actor, "event.delivery.ack", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery is not in a claimable terminal state", 409,
                {"status": row.status})
        event = session.get(RouterInbox, row.event_id)
        if event is not None:
            newer = session.execute(
                select(EventDelivery.delivery_id).join(
                    RouterInbox, RouterInbox.event_id == EventDelivery.event_id
                ).where(
                    EventDelivery.subscription_id == row.subscription_id,
                    RouterInbox.scope_key == event.scope_key,
                    RouterInbox.seq_id > event.seq_id,
                    EventDelivery.status == "acked",
                )
            ).first()
            if newer is not None:
                self._reject(
                    actor, "event.delivery.ack", row.project_id, "delivery",
                    row.delivery_id, "event_delivery_stale_version",
                    "a newer event was already acknowledged", 409,
                    {"scope_key": event.scope_key,
                     "seq_id": event.seq_id})
        row.status = "acked"
        row.lease_expires_at = None
        row.updated_at = now()
        row.version += 1
        session.flush()
        self._audit_delivery(
            session, actor, "event.delivery.acked", row, event)
        return {**self._delivery_view(row), "deduped": False}

    def fail_event_delivery(self, actor: ActorContext, delivery_id: str, *,
                            fencing_token: int, error_code: str,
                            retryable: bool, expected_version: int | None = None,
                            blocked: bool = False) -> dict:
        self._precheck(actor, "event.delivery.fail")
        if (not isinstance(fencing_token, int)
                or isinstance(fencing_token, bool) or fencing_token < 1):
            raise DomainError("validation_error", "fencing_token is invalid", 422)
        if not isinstance(error_code, str) or not error_code.strip():
            raise DomainError("validation_error", "error_code is required", 422)
        if not isinstance(retryable, bool):
            raise DomainError("validation_error", "retryable must be a bool", 422)
        if not isinstance(blocked, bool):
            raise DomainError("validation_error", "blocked must be a bool", 422)
        with self.database.session() as session, session.begin():
            row = self._resolve_delivery(session, actor, delivery_id)
            self._authorize_write(session, actor, "event.delivery.fail",
                                  row.project_id)
            if (actor.actor_type == WORKER
                    and row.claim_owner != actor.actor_id):
                self._deny(actor, "event.delivery.fail", row.project_id,
                           "worker must own the delivery claim")
            return self._fail_row(session, actor, row, fencing_token,
                                  error_code, retryable, expected_version,
                                  blocked)

    def _fail_row(self, session: Session, actor: ActorContext,
                  row: EventDelivery, fencing_token: int, error_code: str,
                  retryable: bool, expected_version: int | None,
                  blocked: bool) -> dict:
        if fencing_token != row.fencing_token:
            self._reject(
                actor, "event.delivery.fail", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_fencing",
                "fencing token is stale", 409,
                {"provided_fencing_token": fencing_token,
                 "current_fencing_token": row.fencing_token})
        if expected_version is not None and expected_version != row.version:
            self._reject(
                actor, "event.delivery.fail", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery version is stale", 409,
                {"expected_version": expected_version,
                 "current_version": row.version})
        if row.status != "delivered":
            self._reject(
                actor, "event.delivery.fail", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery is not in a claimable state", 409,
                {"status": row.status})
        event = session.get(RouterInbox, row.event_id)
        now_ts = now()
        if blocked:
            row.status = "blocked"
            row.last_error_code = error_code
            row.next_retry_at = None
            row.lease_expires_at = None
            row.updated_at = now_ts
            row.version += 1
            session.flush()
            self._audit_delivery(
                session, actor, "event.delivery.blocked", row, event,
                {"reason": error_code,
                 "route_outcome": "fallback_to_router"})
            return {**self._delivery_view(row), "deduped": False}
        if retryable and row.attempt_count < self.max_delivery_attempts:
            delay = min(
                self.retry_base_seconds
                * (2 ** max(row.attempt_count - 1, 0)),
                self.retry_max_seconds)
            row.status = "failed"
            row.last_error_code = error_code
            row.next_retry_at = (
                datetime.now(timezone.utc)
                + timedelta(seconds=delay)).isoformat()
            row.lease_expires_at = None
            row.updated_at = now_ts
            row.version += 1
            session.flush()
            self._audit_delivery(
                session, actor, "event.delivery.failed", row, event,
                {"reason": error_code, "retryable": True})
            return {**self._delivery_view(row), "deduped": False}
        row.status = "dead_letter"
        row.last_error_code = error_code
        row.next_retry_at = None
        row.lease_expires_at = None
        row.updated_at = now_ts
        row.version += 1
        session.flush()
        self._audit_delivery(
            session, actor, "event.delivery.dead_letter", row, event,
            {"reason": error_code, "retryable": retryable})
        return {**self._delivery_view(row), "deduped": False}

    def dead_letter_blocked_delivery(self, actor: ActorContext,
                                     delivery_id: str, *, error_code: str,
                                     expected_version: int | None = None) -> dict:
        """Explicitly promote a ``blocked`` delivery to terminal
        ``dead_letter`` (frozen §1.2.4 blocked -> dead_letter transition)."""
        self._precheck(actor, "event.delivery.fail")
        if not isinstance(error_code, str) or not error_code.strip():
            raise DomainError("validation_error", "error_code is required", 422)
        with self.database.session() as session, session.begin():
            row = self._resolve_delivery(session, actor, delivery_id)
            self._authorize_write(session, actor, "event.delivery.fail",
                                  row.project_id)
            if (actor.actor_type == WORKER
                    and row.claim_owner != actor.actor_id):
                self._deny(actor, "event.delivery.fail", row.project_id,
                           "worker must own the delivery claim")
            return self._dead_letter_blocked_row(
                session, actor, row, error_code, expected_version)

    def _dead_letter_blocked_row(self, session: Session, actor: ActorContext,
                                 row: EventDelivery, error_code: str,
                                 expected_version: int | None) -> dict:
        if expected_version is not None and expected_version != row.version:
            self._reject(
                actor, "event.delivery.fail", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery version is stale", 409,
                {"expected_version": expected_version,
                 "current_version": row.version})
        if row.status != "blocked":
            self._reject(
                actor, "event.delivery.fail", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery is not blocked", 409,
                {"status": row.status})
        event = session.get(RouterInbox, row.event_id)
        now_ts = now()
        row.status = "dead_letter"
        row.last_error_code = error_code
        row.next_retry_at = None
        row.lease_expires_at = None
        row.updated_at = now_ts
        row.version += 1
        session.flush()
        self._audit_delivery(
            session, actor, "event.delivery.dead_letter", row, event,
            {"reason": error_code, "from": "blocked"})
        return {**self._delivery_view(row), "deduped": False}

    def decline_event_delivery(self, actor: ActorContext, delivery_id: str, *,
                               fencing_token: int, reason: str,
                               idempotency_key: str,
                               expected_version: int | None = None) -> dict:
        self._precheck(actor, "event.delivery.decline")
        self._require_idempotency(idempotency_key)
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("validation_error", "reason is required", 422)
        if (not isinstance(fencing_token, int)
                or isinstance(fencing_token, bool) or fencing_token < 1):
            raise DomainError("validation_error", "fencing_token is invalid", 422)
        with self.database.session() as session, session.begin():
            row = self._resolve_delivery(session, actor, delivery_id)
            self._authorize_write(session, actor, "event.delivery.decline",
                                  row.project_id)
            if row.claim_owner != actor.actor_id:
                self._deny(actor, "event.delivery.decline", row.project_id,
                           "caller must be the current claim owner")
            scope = f"event.delivery.decline:{row.project_id}"
            payload = {"delivery_id": delivery_id,
                       "fencing_token": fencing_token,
                       "reason": reason,
                       "expected_version": expected_version}
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._decline_row(session, actor, row, fencing_token,
                                          reason, expected_version))

    def _decline_row(self, session: Session, actor: ActorContext,
                     row: EventDelivery, fencing_token: int, reason: str,
                     expected_version: int | None) -> dict:
        if fencing_token != row.fencing_token:
            self._reject(
                actor, "event.delivery.decline", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_fencing",
                "fencing token is stale", 409,
                {"provided_fencing_token": fencing_token,
                 "current_fencing_token": row.fencing_token})
        if expected_version is not None and expected_version != row.version:
            self._reject(
                actor, "event.delivery.decline", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery version is stale", 409,
                {"expected_version": expected_version,
                 "current_version": row.version})
        if row.status != "delivered":
            self._reject(
                actor, "event.delivery.decline", row.project_id, "delivery",
                row.delivery_id, "event_delivery_stale_version",
                "delivery is not in a claimable state", 409,
                {"status": row.status})
        event = session.get(RouterInbox, row.event_id)
        row.status = "declined"
        row.last_error_code = "declined"
        row.lease_expires_at = None
        row.next_retry_at = None
        row.updated_at = now()
        row.version += 1
        session.flush()
        self._audit_delivery(
            session, actor, "event.delivery.declined", row, event,
            {"reason": reason, "route_outcome": "fallback_to_router"})
        if event is not None:
            session.add(AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="event.route.fallback",
                object_type="event",
                object_id=event.event_id,
                project_id=event.project_id,
                payload={
                    "event_id": event.event_id,
                    "scope_key": event.scope_key,
                    "seq_id": event.seq_id,
                    "route_outcome": "fallback_to_router",
                    "delivery_id": row.delivery_id,
                    "subscription_id": row.subscription_id,
                    "reason": reason,
                },
                created_at=now(),
            ))
            session.flush()
        return {**self._delivery_view(row),
                "route_outcome": "fallback_to_router", "deduped": False}

    def suspend_event_deliveries(self, actor: ActorContext, *,
                                 subscription_id: str,
                                 reason: str | None = None) -> dict:
        self._precheck(actor, "event.delivery.claim")
        with self.database.session() as session, session.begin():
            subscription = self._claimable_subscription(
                session, actor, subscription_id)
            if subscription is None:
                return {"subscription_id": subscription_id,
                        "suspended": False, "count": 0, "deduped": False}
            rows = session.execute(
                select(EventDelivery).where(
                    EventDelivery.subscription_id == subscription_id,
                    EventDelivery.status == "pending",
                )
            ).scalars().all()
            for row in rows:
                event = session.get(RouterInbox, row.event_id)
                row.status = "waiting"
                row.updated_at = now()
                row.version += 1
                session.flush()
                self._audit_delivery(
                    session, actor, "event.delivery.suspended", row, event,
                    {"reason": reason})
            return {"subscription_id": subscription_id,
                    "suspended": bool(rows), "count": len(rows),
                    "deduped": False}

    def resume_event_deliveries(self, actor: ActorContext, *,
                                subscription_id: str) -> dict:
        self._precheck(actor, "event.delivery.claim")
        with self.database.session() as session, session.begin():
            subscription = self._claimable_subscription(
                session, actor, subscription_id)
            if subscription is None:
                return {"subscription_id": subscription_id,
                        "resumed": False, "count": 0, "deduped": False}
            rows = session.execute(
                select(EventDelivery).where(
                    EventDelivery.subscription_id == subscription_id,
                    EventDelivery.status.in_(("waiting", "blocked")),
                )
            ).scalars().all()
            for row in rows:
                event = session.get(RouterInbox, row.event_id)
                row.status = "pending"
                row.last_error_code = None
                row.next_retry_at = None
                row.lease_expires_at = None
                row.updated_at = now()
                row.version += 1
                session.flush()
                self._audit_delivery(
                    session, actor, "event.delivery.resumed", row, event)
            return {"subscription_id": subscription_id,
                    "resumed": bool(rows), "count": len(rows),
                    "deduped": False}

    def _claimable_subscription(self, session: Session, actor: ActorContext,
                                subscription_id: str) -> EventSubscription | None:
        subscription = session.get(EventSubscription, subscription_id)
        if subscription is None:
            raise DomainError("event_subscription_not_found",
                              "subscription not found", 404)
        if not self._can_visit(session, actor, subscription.project_id):
            raise DomainError("event_subscription_not_found",
                              "subscription not found", 404)
        if (subscription.visibility_scope == "restricted_test"
                and actor.actor_type == WORKER):
            raise DomainError("event_subscription_not_found",
                              "subscription not found", 404)
        self._authorize_write(session, actor, "event.delivery.claim",
                              subscription.project_id)
        if (actor.actor_type == WORKER
                and subscription.subscriber_actor_id != actor.actor_id):
            self._deny(actor, "event.delivery.claim",
                       subscription.project_id,
                       "worker may only manage own subscription")
        if subscription.status in ("revoked", "paused"):
            return None
        return subscription

    def _causal_path(self, session: Session, project_id: str,
                     start: tuple[str, str], target: tuple[str, str]) -> bool:
        rows = session.execute(
            select(EventReference).where(
                EventReference.project_id == project_id,
                EventReference.relation == "causal",
            )
        ).scalars().all()
        adjacency: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for row in rows:
            adjacency.setdefault(
                (row.source_object_type, row.source_object_id), []
            ).append((row.target_object_type, row.target_object_id))
        seen: set[tuple[str, str]] = set()
        queue: deque[tuple[str, str]] = deque([start])
        while queue:
            node = queue.popleft()
            if node == target:
                return True
            if node in seen:
                continue
            seen.add(node)
            queue.extend(adjacency.get(node, []))
        return False

    def create_event_reference(self, actor: ActorContext, project_id: str, *,
                               source_object_type: str, source_object_id: str,
                               target_object_type: str, target_object_id: str,
                               relation: str, idempotency_key: str) -> dict:
        self._precheck(actor, "event.reference.create")
        self._require_idempotency(idempotency_key)
        if relation not in RELATIONS:
            raise DomainError("validation_error", "relation is invalid", 422)
        if source_object_type not in OBJECT_TYPES:
            raise DomainError("validation_error", "source_object_type is invalid", 422)
        if target_object_type not in OBJECT_TYPES:
            raise DomainError("validation_error", "target_object_type is invalid", 422)
        with self.database.session() as session, session.begin():
            self._require_project(session, actor, project_id)
            self._authorize_write(session, actor, "event.reference.create",
                                  project_id)
            found_s, source_project = self._object_project(
                session, source_object_type, source_object_id)
            if not found_s or self._hidden_for_worker(
                    session, actor, source_object_type, source_object_id):
                raise DomainError("not_found", "object not found", 404)
            found_t, target_project = self._object_project(
                session, target_object_type, target_object_id)
            if not found_t or self._hidden_for_worker(
                    session, actor, target_object_type, target_object_id):
                raise DomainError("not_found", "object not found", 404)
            for other_project in (source_project, target_project):
                if other_project is not None and other_project != project_id:
                    if not self._can_visit(session, actor, other_project):
                        raise DomainError("not_found", "object not found", 404)
            scope = f"event.reference.create:{project_id}"
            payload = {
                "source_object_type": source_object_type,
                "source_object_id": source_object_id,
                "target_object_type": target_object_type,
                "target_object_id": target_object_id,
                "relation": relation,
            }
            return self._idempotent(
                session, scope, idempotency_key, payload,
                lambda: self._create_reference_row(
                    session, actor, project_id, source_object_type,
                    source_object_id, target_object_type, target_object_id,
                    relation, source_project, target_project),
            )

    def _create_reference_row(self, session: Session, actor: ActorContext,
                              project_id: str, source_object_type: str,
                              source_object_id: str, target_object_type: str,
                              target_object_id: str, relation: str,
                              source_project: str | None,
                              target_project: str | None) -> dict:
        for other_project in (source_project, target_project):
            if other_project is not None and other_project != project_id:
                self._reject(
                    actor, "event.reference.create", project_id, "reference",
                    target_object_id, "event_reference_scope_violation",
                    "reference edge crosses project", 422)
        source_node = (source_object_type, source_object_id)
        target_node = (target_object_type, target_object_id)
        if relation == "causal" and (
            source_node == target_node
            or self._causal_path(session, project_id, target_node, source_node)
        ):
            self._reject(
                actor, "event.reference.create", project_id, "reference",
                target_object_id, "event_reference_cycle",
                "causal reference cycle is forbidden", 422)
        existing = session.execute(
            select(EventReference).where(
                EventReference.project_id == project_id,
                EventReference.source_object_type == source_object_type,
                EventReference.source_object_id == source_object_id,
                EventReference.target_object_type == target_object_type,
                EventReference.target_object_id == target_object_id,
                EventReference.relation == relation,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return {"reference": _reference(existing),
                    "ref_id": existing.ref_id, "deduped": True}
        row = EventReference(
            ref_id="REF-" + hashlib.sha256(
                (f"{project_id}|{source_object_type}|{source_object_id}|"
                 f"{target_object_type}|{target_object_id}|{relation}").encode()
            ).hexdigest()[:24],
            project_id=project_id,
            source_event_id=(
                source_object_id if source_object_type == "event" else None),
            source_object_type=source_object_type,
            source_object_id=source_object_id,
            target_object_type=target_object_type,
            target_object_id=target_object_id,
            relation=relation, created_at=now())
        session.add(row)
        session.flush()
        return {"reference": _reference(row), "ref_id": row.ref_id,
                "deduped": False}

    def list_event_references(self, actor: ActorContext, project_id: str, *,
                              object_type: str | None = None,
                              object_id: str | None = None,
                              relation: str | None = None) -> dict:
        self._precheck(actor, "event.reference.read")
        if relation is not None and relation not in RELATIONS:
            raise DomainError("validation_error", "relation is invalid", 422)
        if object_type is not None and object_type not in OBJECT_TYPES:
            raise DomainError("validation_error", "object_type is invalid", 422)
        with self.database.session() as session:
            self._require_project(session, actor, project_id)
            if object_id is not None:
                if object_type not in OBJECT_TYPES:
                    raise DomainError("validation_error",
                                      "object_type is invalid", 422)
                found, other_project = self._object_project(
                    session, object_type, object_id)
                if not found:
                    raise DomainError("not_found", "object not found", 404)
                if self._hidden_for_worker(
                        session, actor, object_type, object_id):
                    raise DomainError("not_found", "object not found", 404)
                if other_project is not None and other_project != project_id:
                    raise DomainError("not_found", "object not found", 404)
            statement = select(EventReference).where(
                EventReference.project_id == project_id)
            if object_type is not None and object_id is not None:
                statement = statement.where(or_(
                    and_(
                        EventReference.source_object_type == object_type,
                        EventReference.source_object_id == object_id,
                    ),
                    and_(
                        EventReference.target_object_type == object_type,
                        EventReference.target_object_id == object_id,
                    ),
                ))
            elif object_type is not None:
                statement = statement.where(or_(
                    EventReference.source_object_type == object_type,
                    EventReference.target_object_type == object_type,
                ))
            if relation is not None:
                statement = statement.where(EventReference.relation == relation)
            rows = session.execute(statement.order_by(EventReference.created_at)
                                   ).scalars().all()
            if actor.actor_type == WORKER:
                rows = [
                    row for row in rows
                    if self._object_visibility(
                        session, row.source_object_type,
                        row.source_object_id) != "restricted_test"
                    and self._object_visibility(
                        session, row.target_object_type,
                        row.target_object_id) != "restricted_test"
                ]
            return {"references": [_reference(row) for row in rows],
                    "count": len(rows)}

    # ------------------------------------------------------------------
    # P3-S4 async tool calls (§4.4-§4.5)
    # ------------------------------------------------------------------
    @staticmethod
    def _valid_sha256(value: str | None) -> bool:
        return (isinstance(value, str) and len(value) == 64
                and all(char in "0123456789abcdef" for char in value))

    def start_async_tool_call(self, actor: ActorContext, event_id: str, *,
                              tool_name: str, request_ref: str,
                              request_sha256: str, task_id: str | None = None,
                              agent_instance_id: str | None = None,
                              session_id: str | None = None,
                              idempotency_key: str) -> dict:
        self._precheck(actor, "event.async.start")
        self._require_idempotency(idempotency_key)
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise DomainError("validation_error", "tool_name is required", 422)
        if not isinstance(request_ref, str) or not request_ref.strip():
            raise DomainError("validation_error", "request_ref is required", 422)
        if not self._valid_sha256(request_sha256):
            raise DomainError(
                "validation_error",
                "request_sha256 must be 64 lowercase hex", 422)
        try:
            with self.database.session() as session, session.begin():
                event = session.get(RouterInbox, event_id)
                if event is None or not self._can_visit(
                        session, actor, event.project_id):
                    raise DomainError("not_found", "event not found", 404)
                self._authorize_write(
                    session, actor, "event.async.start", event.project_id)
                scope = f"event.async.start:{event.project_id}"
                payload = {
                    "event_id": event_id,
                    "tool_name": tool_name,
                    "request_ref": request_ref,
                    "request_sha256": request_sha256,
                    "task_id": task_id,
                    "agent_instance_id": agent_instance_id,
                    "session_id": session_id,
                }
                return self._idempotent(
                    session, scope, idempotency_key, payload,
                    lambda: self._start_async_row(
                        session, actor, event, tool_name, request_ref,
                        request_sha256, task_id, agent_instance_id,
                        session_id, idempotency_key),
                )
        except _AsyncReject as exc:
            self._reject(
                actor, "event.async.start", exc.project_id, "async_tool",
                exc.call_id, exc.code, exc.message, exc.status_code,
                exc.details)

    def _start_async_row(self, session: Session, actor: ActorContext,
                         event: RouterInbox, tool_name: str, request_ref: str,
                         request_sha256: str, task_id: str | None,
                         agent_instance_id: str | None,
                         session_id: str | None,
                         idempotency_key: str) -> dict:
        linked_objects = (
            ("task", task_id),
            ("agent_instance", agent_instance_id),
            ("agent_session", session_id),
        )
        for object_type, object_id in linked_objects:
            if object_id is None:
                continue
            found, other_project = self._object_project(
                session, object_type, object_id)
            if not found or self._hidden_for_worker(
                    session, actor, object_type, object_id):
                raise DomainError("not_found", "object not found", 404)
            if other_project is not None and other_project != event.project_id:
                if not self._can_visit(session, actor, other_project):
                    raise DomainError("not_found", "object not found", 404)
                raise _AsyncReject(
                    event.project_id, object_id, "validation_error",
                    f"{object_type} crosses project", 422,
                    {"object_type": object_type, "object_id": object_id})
        call_id = "CALL-" + hashlib.sha256(
            f"{event.event_id}|{idempotency_key}".encode()).hexdigest()[:24]
        row = AsyncToolCall(
            call_id=call_id, project_id=event.project_id,
            event_id=event.event_id, task_id=task_id,
            agent_instance_id=agent_instance_id, session_id=session_id,
            tool_name=tool_name, status="running", request_ref=request_ref,
            request_sha256=request_sha256, result_ref=None,
            result_sha256=None, cancel_requested_at=None, fencing_token=1,
            idempotency_key=idempotency_key,
            created_at=now(), updated_at=now(), version=1)
        session.add(row)
        session.flush()
        self._link_async_reference(
            session, row.project_id, row.event_id, row.event_id, call_id)
        session.add(AuditEvent(
            audit_id=new_id("AUD"), actor_type=actor.actor_type,
            actor_id=actor.actor_id, action="event.async.started",
            object_type="async_tool", object_id=call_id,
            project_id=row.project_id,
            payload={
                "call_id": call_id, "event_id": row.event_id,
                "tool_name": tool_name, "request_sha256": request_sha256,
            },
            created_at=now()))
        session.flush()
        return {**_async_tool(row), "deduped": False}

    def complete_async_tool_call(self, actor: ActorContext, call_id: str, *,
                                 fencing_token: int, result_ref: str,
                                 result_sha256: str,
                                 expected_version: int | None = None,
                                 idempotency_key: str) -> dict:
        self._precheck(actor, "event.async.complete")
        self._require_idempotency(idempotency_key)
        if (not isinstance(fencing_token, int)
                or isinstance(fencing_token, bool) or fencing_token < 1):
            raise DomainError("validation_error", "fencing_token is invalid", 422)
        if not isinstance(result_ref, str) or not result_ref.strip():
            raise DomainError("validation_error", "result_ref is required", 422)
        if not self._valid_sha256(result_sha256):
            raise DomainError(
                "validation_error",
                "result_sha256 must be 64 lowercase hex", 422)
        with self.database.session() as session:
            call = session.get(AsyncToolCall, call_id)
            if call is None or not self._can_visit(
                    session, actor, call.project_id):
                raise DomainError(
                    "async_tool_not_found", "async tool call not found", 404)
            self._authorize_write(
                session, actor, "event.async.complete", call.project_id)
        try:
            with self._immediate_write_session() as session:
                call = session.get(AsyncToolCall, call_id)
                if call is None:
                    raise DomainError(
                        "async_tool_not_found", "async tool call not found", 404)
                scope = f"event.async.complete:{call_id}"
                payload = {
                    "call_id": call_id,
                    "fencing_token": fencing_token,
                    "result_ref": result_ref,
                    "result_sha256": result_sha256,
                    "expected_version": expected_version,
                }
                return self._idempotent(
                    session, scope, idempotency_key, payload,
                    lambda: self._complete_async_row(
                        session, actor, call, fencing_token, result_ref,
                        result_sha256, expected_version, idempotency_key),
                )
        except _AsyncReject as exc:
            if exc.code == "async_mandate_invalid":
                self._reject_async_mandate(actor, exc)
            self._reject(
                actor, "event.async.complete", exc.project_id, "async_tool",
                exc.call_id, exc.code, exc.message, exc.status_code,
                exc.details)

    def _complete_async_row(self, session: Session, actor: ActorContext,
                            call: AsyncToolCall, fencing_token: int,
                            result_ref: str, result_sha256: str,
                            expected_version: int | None,
                            idempotency_key: str) -> dict:
        if call.status == "cancelled":
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_cancelled",
                "async tool call is cancelled", 409)
        if call.status in ("completed", "failed"):
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "async tool call is already terminal", 409,
                {"status": call.status})
        try:
            mandate_recheck = recheck_bound_mandates(
                session,
                task_id=call.task_id,
                session_id=call.session_id,
                agent_instance_id=call.agent_instance_id,
            )
        except DomainError as exc:
            if exc.code == "async_mandate_invalid":
                raise _AsyncReject(
                    call.project_id, call.call_id, "async_mandate_invalid",
                    exc.message, 403, exc.details) from exc
            raise
        if mandate_recheck["sources"]:
            session.add(AuditEvent(
                audit_id=new_id("AUD"), actor_type=actor.actor_type,
                actor_id=actor.actor_id, action="async.mandate.recheck",
                object_type="async_tool", object_id=call.call_id,
                project_id=call.project_id,
                payload=mandate_recheck, created_at=now()))
        if fencing_token != call.fencing_token:
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "fencing token is stale", 409,
                {"provided_fencing_token": fencing_token,
                 "current_fencing_token": call.fencing_token})
        if expected_version is not None and expected_version != call.version:
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "async tool call version is stale", 409,
                {"expected_version": expected_version,
                 "current_version": call.version})
        event = session.get(RouterInbox, call.event_id)
        updated = session.execute(
            update(AsyncToolCall).where(
                AsyncToolCall.call_id == call.call_id,
                AsyncToolCall.version == call.version,
                ~AsyncToolCall.status.in_(
                    ("cancelled", "completed", "failed")),
            ).values(
                status="completed", result_ref=result_ref,
                result_sha256=result_sha256, updated_at=now(),
                version=call.version + 1,
            ))
        if updated.rowcount != 1:
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "async tool call version is stale", 409)
        session.expire(call)
        row = session.get(AsyncToolCall, call.call_id)
        emitted = self._emit_async_event(
            session, actor, row, event, "tool.result",
            result_ref, result_sha256, idempotency_key)
        self._link_async_reference(
            session, row.project_id, emitted.event_id, emitted.event_id,
            row.call_id)
        session.add(AuditEvent(
            audit_id=new_id("AUD"), actor_type=actor.actor_type,
            actor_id=actor.actor_id, action="event.async.completed",
            object_type="async_tool", object_id=row.call_id,
            project_id=row.project_id,
            payload={
                "call_id": row.call_id, "event_id": row.event_id,
                "result_event_id": emitted.event_id,
                "result_sha256": result_sha256,
                "fencing_token": row.fencing_token, "version": row.version,
            },
            created_at=now()))
        session.flush()
        return {**_async_tool(row), "result_event_id": emitted.event_id,
                "deduped": False}

    def cancel_async_tool_call(self, actor: ActorContext, call_id: str, *,
                               reason: str,
                               expected_version: int | None = None,
                               idempotency_key: str) -> dict:
        self._precheck(actor, "event.async.cancel")
        self._require_idempotency(idempotency_key)
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("validation_error", "reason is required", 422)
        with self.database.session() as session:
            call = session.get(AsyncToolCall, call_id)
            if call is None or not self._can_visit(
                    session, actor, call.project_id):
                raise DomainError(
                    "async_tool_not_found", "async tool call not found", 404)
            self._authorize_write(
                session, actor, "event.async.cancel", call.project_id)
        try:
            with self._immediate_write_session() as session:
                call = session.get(AsyncToolCall, call_id)
                if call is None:
                    raise DomainError(
                        "async_tool_not_found", "async tool call not found", 404)
                scope = f"event.async.cancel:{call_id}"
                payload = {
                    "call_id": call_id,
                    "reason": reason,
                    "expected_version": expected_version,
                }
                return self._idempotent(
                    session, scope, idempotency_key, payload,
                    lambda: self._cancel_async_row(
                        session, actor, call, reason, expected_version,
                        idempotency_key),
                )
        except _AsyncReject as exc:
            self._reject(
                actor, "event.async.cancel", exc.project_id, "async_tool",
                exc.call_id, exc.code, exc.message, exc.status_code,
                exc.details)

    def _cancel_async_row(self, session: Session, actor: ActorContext,
                          call: AsyncToolCall, reason: str,
                          expected_version: int | None,
                          idempotency_key: str) -> dict:
        if call.status in ("completed", "failed"):
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "async tool call is already terminal", 409,
                {"status": call.status})
        if call.status == "cancelled":
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_cancelled",
                "async tool call is already cancelled", 409)
        if expected_version is not None and expected_version != call.version:
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "async tool call version is stale", 409,
                {"expected_version": expected_version,
                 "current_version": call.version})
        event = session.get(RouterInbox, call.event_id)
        updated = session.execute(
            update(AsyncToolCall).where(
                AsyncToolCall.call_id == call.call_id,
                AsyncToolCall.version == call.version,
                AsyncToolCall.status.in_(("pending", "running")),
            ).values(
                status="cancelled", cancel_requested_at=now(),
                fencing_token=call.fencing_token + 1, updated_at=now(),
                version=call.version + 1,
            ))
        if updated.rowcount != 1:
            raise _AsyncReject(
                call.project_id, call.call_id, "async_tool_result_stale",
                "async tool call version is stale", 409)
        session.expire(call)
        row = session.get(AsyncToolCall, call.call_id)
        reason_sha256 = hashlib.sha256(reason.encode()).hexdigest()
        emitted = self._emit_async_event(
            session, actor, row, event, "tool.cancelled",
            f"async-cancel:{row.call_id}", reason_sha256, idempotency_key)
        self._link_async_reference(
            session, row.project_id, emitted.event_id, emitted.event_id,
            row.call_id)
        session.add(AuditEvent(
            audit_id=new_id("AUD"), actor_type=actor.actor_type,
            actor_id=actor.actor_id, action="event.async.cancelled",
            object_type="async_tool", object_id=row.call_id,
            project_id=row.project_id,
            payload={
                "call_id": row.call_id, "event_id": row.event_id,
                "cancel_event_id": emitted.event_id, "reason": reason,
                "fencing_token": row.fencing_token, "version": row.version,
            },
            created_at=now()))
        session.flush()
        return {**_async_tool(row), "cancel_event_id": emitted.event_id,
                "deduped": False}

    def get_async_tool_call(self, actor: ActorContext, call_id: str) -> dict:
        self._precheck(actor, "event.async.read")
        with self.database.session() as session:
            call = session.get(AsyncToolCall, call_id)
            if call is None or not self._can_visit(
                    session, actor, call.project_id):
                raise DomainError(
                    "async_tool_not_found", "async tool call not found", 404)
            if self._hidden_for_worker(session, actor, "async_tool", call_id):
                raise DomainError(
                    "async_tool_not_found", "async tool call not found", 404)
            return _async_tool(call)

    def _emit_async_event(self, session: Session, actor: ActorContext,
                          call: AsyncToolCall, event: RouterInbox | None,
                          event_type: str, payload_ref: str,
                          payload_sha256: str,
                          idempotency_key: str) -> RouterInbox:
        seq_id = (session.execute(
            select(func.coalesce(func.max(RouterInbox.seq_id), 0))).scalar()
            or 0) + 1
        event_id = "EVT-" + hashlib.sha256(
            f"{call.call_id}|{event_type}|{idempotency_key}".encode()
        ).hexdigest()[:24]
        row = RouterInbox(
            event_id=event_id, event_type=event_type, seq_id=seq_id,
            sender_actor_id=actor.actor_id,
            permission_source=f"{actor.actor_type}:{actor.actor_id}",
            project_id=call.project_id,
            task_id=event.task_id if event is not None else call.task_id,
            reference_refs=[],
            scope_key=(event.scope_key if event is not None
                       else f"async:{call.project_id}"),
            visibility_scope=(event.visibility_scope if event is not None
                              else "project_internal"),
            conversation_ref=(event.conversation_ref if event is not None
                              else f"async:{call.call_id}"),
            idempotency_key=f"{call.call_id}:{event_type}:{idempotency_key}",
            payload_ref=payload_ref, payload_sha256=payload_sha256,
            status="pending", created_at=now(), updated_at=now())
        session.add(row)
        session.flush()
        return row

    def _link_async_reference(self, session: Session, project_id: str,
                              source_event_id: str, source_object_id: str,
                              call_id: str) -> EventReference:
        existing = session.execute(
            select(EventReference).where(
                EventReference.project_id == project_id,
                EventReference.source_object_type == "event",
                EventReference.source_object_id == source_object_id,
                EventReference.target_object_type == "async_tool",
                EventReference.target_object_id == call_id,
                EventReference.relation == "async_tool",
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        row = EventReference(
            ref_id="REF-" + hashlib.sha256(
                (f"{project_id}|event|{source_object_id}|async_tool|"
                 f"{call_id}|async_tool").encode()).hexdigest()[:24],
            project_id=project_id, source_event_id=source_event_id,
            source_object_type="event", source_object_id=source_object_id,
            target_object_type="async_tool", target_object_id=call_id,
            relation="async_tool", created_at=now())
        session.add(row)
        session.flush()
        return row
