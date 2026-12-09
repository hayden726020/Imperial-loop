"""Phase 3 P3-S1 event/thread/subscription/reference service (CORE-017).

Implements the P3-S1 (§5.5) thread/subscription/reference primitives and the
P3-S2 (§3.3/§3.4) deterministic pass-through / fallback route. Delivery and
async-tool wake-up belong to P3-S3/P3-S4 and are not implemented here.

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
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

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
)

VISIBILITY_SCOPES = (
    "project_internal", "channel_public", "personal_private", "restricted_test",
)
THREAD_KINDS = ("environment", "channel", "conversation")
SUBSCRIPTION_STATUSES = ("active", "paused", "revoked")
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


class EventRuntimeService:
    def __init__(self, database: Database):
        self.database = database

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

    def _materialize_delivery(self, session: Session, event: RouterInbox,
                              subscription: EventSubscription,
                              idempotency_key: str) -> EventDelivery:
        existing = session.execute(
            select(EventDelivery).where(
                EventDelivery.subscription_id == subscription.subscription_id,
                EventDelivery.event_id == event.event_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing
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
        for subscription in eligible:
            delivery = self._materialize_delivery(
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
