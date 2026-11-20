from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .db import Database
from .models import (
    AgentIdentity,
    AuditEvent,
    ExecutionAttempt,
    IdempotencyKey,
    Project,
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
    "begin_release": (
        {"merged"},
        {"lifecycle_status": "release_pending", "release_status": "pending"},
    ),
    "release": (
        {"release_pending"},
        {"lifecycle_status": "released", "release_status": "released"},
    ),
    "block": (
        {"draft", "ready", "running", "awaiting_test", "testing", "test_passed", "merge_pending", "merged"},
        {"lifecycle_status": "blocked"},
    ),
    "cancel": (
        {"draft", "ready", "running", "awaiting_test", "testing", "test_passed", "merge_pending", "blocked"},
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


def _agent(row: AgentIdentity) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "role": row.role,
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
        "release_status": row.release_status,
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
    ) -> None:
        session.add(
            AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor_type,
                actor_id=actor_id,
                action=action,
                object_type=object_type,
                object_id=object_id,
                payload=payload,
                created_at=now(),
            )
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

    def create_project(self, *, name: str, description: str, idempotency_key: str | None) -> dict:
        payload = {"name": name, "description": description}
        with self.database.session() as session, session.begin():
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
                    actor_type="system",
                    actor_id="system",
                    action="project.created",
                    object_type="project",
                    object_id=project.id,
                    payload={"name": name},
                )
                return {"project": _project(project)}
            return self._idempotent(session, "project.create", idempotency_key, payload, action)

    def get_project(self, project_id: str) -> dict:
        with self.database.session() as session:
            return {"project": _project(self._require(session, Project, project_id, "project"))}

    def create_agent(self, *, name: str, kind: str, role: str, idempotency_key: str | None) -> dict:
        payload = {"name": name, "kind": kind, "role": role}
        with self.database.session() as session, session.begin():
            def action():
                agent = AgentIdentity(
                    id=new_id("AG"),
                    name=name,
                    kind=kind,
                    role=role,
                    status="active",
                    created_at=now(),
                    updated_at=now(),
                    version=1,
                )
                session.add(agent)
                session.flush()
                self._audit(
                    session,
                    actor_type="system",
                    actor_id="system",
                    action="agent.created",
                    object_type="agent",
                    object_id=agent.id,
                    payload={"name": name, "kind": kind, "role": role},
                )
                return {"agent": _agent(agent)}
            return self._idempotent(session, "agent.create", idempotency_key, payload, action)

    def get_agent(self, agent_id: str) -> dict:
        with self.database.session() as session:
            return {"agent": _agent(self._require(session, AgentIdentity, agent_id, "agent"))}

    def create_worker(
        self,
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
        }
        with self.database.session() as session, session.begin():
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
                    actor_type="system",
                    actor_id="system",
                    action="worker.registered",
                    object_type="worker",
                    object_id=worker.id,
                    payload={"name": name},
                )
                return {"worker": _worker(worker)}
            return self._idempotent(session, "worker.create", idempotency_key, payload, action)

    def get_worker(self, worker_id: str) -> dict:
        with self.database.session() as session:
            return {"worker": _worker(self._require(session, Worker, worker_id, "worker"))}

    def heartbeat(
        self, worker_id: str, *, status: str, metrics: dict, idempotency_key: str | None
    ) -> dict:
        payload = {"worker_id": worker_id, "status": status, "metrics": metrics}
        with self.database.session() as session, session.begin():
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
                    actor_type="worker",
                    actor_id=worker_id,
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

    def list_heartbeats(self, worker_id: str) -> list[dict]:
        with self.database.session() as session:
            self._require(session, Worker, worker_id, "worker")
            rows = session.execute(
                select(WorkerHeartbeat)
                .where(WorkerHeartbeat.worker_id == worker_id)
                .order_by(WorkerHeartbeat.beat_at, WorkerHeartbeat.id)
            ).scalars().all()
            return [_heartbeat(row) for row in rows]

    def create_task(
        self,
        *,
        project_id: str,
        title: str,
        goal: str,
        priority: str,
        difficulty: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        created_by: str,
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
            "created_by": created_by,
        }
        with self.database.session() as session, session.begin():
            def action():
                self._require(session, Project, project_id, "project")
                self._require(session, AgentIdentity, created_by, "agent")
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
                    release_status="not_applicable",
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
                    created_by=created_by,
                    created_at=now(),
                    content_hash=content_hash(
                        {
                            "title": title,
                            "goal": goal,
                            "constraints": constraints,
                            "acceptance_criteria": acceptance_criteria,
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
                    actor_id=created_by,
                    payload={"revision_id": revision.id, "revision_no": 1},
                    idempotency_key=idempotency_key,
                )
                self._audit(
                    session,
                    actor_type="agent",
                    actor_id=created_by,
                    action="task.created",
                    object_type="task",
                    object_id=task.id,
                    payload={"revision_id": revision.id},
                )
                session.flush()
                return {"task": _task(task), "revision": _revision(revision)}
            return self._idempotent(session, "task.create", idempotency_key, payload, action)

    def get_task(self, task_id: str) -> dict:
        with self.database.session() as session:
            return {"task": _task(self._require(session, Task, task_id, "task"))}

    def list_task_events(self, task_id: str) -> list[dict]:
        with self.database.session() as session:
            self._require(session, Task, task_id, "task")
            rows = session.execute(
                select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id)
            ).scalars().all()
            return [_event(row) for row in rows]

    def create_revision(
        self,
        task_id: str,
        *,
        expected_revision_no: int,
        title: str,
        goal: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        created_by: str,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "title": title,
            "goal": goal,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "created_by": created_by,
        }
        with self.database.session() as session, session.begin():
            def action():
                task = self._require(session, Task, task_id, "task")
                self._require(session, AgentIdentity, created_by, "agent")
                if task.current_revision_no != expected_revision_no:
                    raise DomainError(
                        "revision_conflict",
                        "current revision changed before this request",
                    )
                new_no = expected_revision_no + 1
                revision = TaskRevision(
                    id=new_id("REV"),
                    task_id=task_id,
                    revision_no=new_no,
                    title=title,
                    goal=goal,
                    constraints=constraints,
                    acceptance_criteria=acceptance_criteria,
                    created_by=created_by,
                    created_at=now(),
                    content_hash=content_hash(
                        {
                            "title": title,
                            "goal": goal,
                            "constraints": constraints,
                            "acceptance_criteria": acceptance_criteria,
                        }
                    ),
                )
                session.add(revision)
                session.flush()
                session.execute(
                    update(Task)
                    .where(
                        Task.id == task_id,
                        Task.current_revision_no == expected_revision_no,
                        Task.version == task.version,
                    )
                    .values(
                        current_revision_id=revision.id,
                        current_revision_no=new_no,
                        version=Task.version + 1,
                        updated_at=now(),
                    )
                )
                session.refresh(task)
                self._task_event(
                    session,
                    task_id=task_id,
                    event_type="revision.created",
                    actor_id=created_by,
                    payload={"revision_id": revision.id, "revision_no": new_no},
                    idempotency_key=idempotency_key,
                )
                self._audit(
                    session,
                    actor_type="agent",
                    actor_id=created_by,
                    action="revision.created",
                    object_type="task",
                    object_id=task_id,
                    payload={"revision_no": new_no},
                )
                session.flush()
                return {"revision": _revision(revision), "task": _task(task)}
            return self._idempotent(
                session, f"task.revision:{task_id}", idempotency_key, payload, action
            )

    def transition_task(
        self,
        task_id: str,
        *,
        transition: str,
        expected_lifecycle_status: str,
        expected_version: int,
        payload: dict,
        actor_id: str | None,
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
            "actor_id": actor_id,
        }
        with self.database.session() as session, session.begin():
            def action():
                task = self._require(session, Task, task_id, "task")
                actor = actor_id or "system"
                if actor != "system":
                    self._require(session, AgentIdentity, actor, "agent")
                if task.version != expected_version:
                    raise DomainError(
                        "version_conflict", "task version changed before this request"
                    )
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
                    raise DomainError(
                        "version_conflict", "task state changed before this request"
                    )
                session.refresh(task)
                self._task_event(
                    session,
                    task_id=task_id,
                    event_type="task.transition",
                    actor_id=actor,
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
                    actor_type="agent" if actor != "system" else "system",
                    actor_id=actor,
                    action="task.transition",
                    object_type="task",
                    object_id=task_id,
                    payload={"transition": transition, "from": previous, "to": task.lifecycle_status},
                )
                session.flush()
                return {"task": _task(task), "event": None}
            result = self._idempotent(
                session, f"task.transition:{task_id}", idempotency_key, request_payload, action
            )
            events = session.execute(
                select(TaskEvent)
                .where(TaskEvent.task_id == task_id)
                .order_by(TaskEvent.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if events is not None:
                result["event"] = _event(events)
            return result

    def create_attempt(
        self,
        task_id: str,
        *,
        revision_id: str,
        worker_id: str,
        agent_id: str,
        lease_id: str | None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "revision_id": revision_id,
            "worker_id": worker_id,
            "agent_id": agent_id,
            "lease_id": lease_id,
        }
        with self.database.session() as session, session.begin():
            def action():
                task = self._require(session, Task, task_id, "task")
                revision = self._require(session, TaskRevision, revision_id, "revision")
                self._require(session, Worker, worker_id, "worker")
                self._require(session, AgentIdentity, agent_id, "agent")
                if revision.task_id != task_id or revision_id != task.current_revision_id:
                    raise DomainError(
                        "invalid_attempt", "attempt must target the current task revision"
                    )
                if task.lifecycle_status not in {"ready", "running"}:
                    raise DomainError(
                        "invalid_attempt", "task is not ready for an execution attempt"
                    )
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
                    agent_id=agent_id,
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
                    actor_type="agent",
                    actor_id=agent_id,
                    action="attempt.created",
                    object_type="attempt",
                    object_id=attempt.id,
                    payload={"task_id": task_id, "worker_id": worker_id},
                )
                session.flush()
                return {"attempt": _attempt(attempt)}
            return self._idempotent(
                session, f"attempt.create:{task_id}", idempotency_key, payload, action
            )

    def get_attempt(self, attempt_id: str) -> dict:
        with self.database.session() as session:
            return {"attempt": _attempt(self._require(session, ExecutionAttempt, attempt_id, "attempt"))}

    def transition_attempt(
        self,
        attempt_id: str,
        *,
        expected_status: str,
        status: str,
        evidence: dict,
        actor_id: str | None,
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
            "actor_id": actor_id,
        }
        with self.database.session() as session, session.begin():
            def action():
                attempt = self._require(session, ExecutionAttempt, attempt_id, "attempt")
                actor = actor_id or "system"
                if attempt.status != expected_status:
                    raise DomainError(
                        "invalid_attempt_transition",
                        f"attempt status is {attempt.status}, expected {expected_status}",
                    )
                attempt.status = status
                if status == "running" and attempt.started_at is None:
                    attempt.started_at = now()
                if status in {"succeeded", "failed", "cancelled"}:
                    attempt.finished_at = now()
                attempt.evidence = evidence
                self._audit(
                    session,
                    actor_type="agent" if actor != "system" else "system",
                    actor_id=actor,
                    action="attempt.transition",
                    object_type="attempt",
                    object_id=attempt_id,
                    payload={"from": expected_status, "to": status},
                )
                session.flush()
                return {"attempt": _attempt(attempt)}
            return self._idempotent(
                session, f"attempt.transition:{attempt_id}", idempotency_key, payload, action
            )

    def list_audit(self, *, object_type: str | None, object_id: str | None, limit: int) -> list[dict]:
        with self.database.session() as session:
            query = select(AuditEvent)
            if object_type is not None:
                query = query.where(AuditEvent.object_type == object_type)
            if object_id is not None:
                query = query.where(AuditEvent.object_id == object_id)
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