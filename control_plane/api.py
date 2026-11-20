from __future__ import annotations

import os

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from .db import Database
from .schemas import (
    AgentCreate,
    AttemptCreate,
    AttemptTransition,
    HeartbeatCreate,
    ProjectCreate,
    RevisionCreate,
    TaskCreate,
    TransitionRequest,
    WorkerCreate,
)
from .service import DomainError, LedgerService

router = APIRouter(prefix="/api/v1")


def get_service(request: Request) -> LedgerService:
    return request.app.state.service


@router.post("/projects")
def create_project(
    body: ProjectCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.create_project(
        name=body.name,
        description=body.description,
        idempotency_key=idempotency_key,
    )["project"]


@router.get("/projects/{project_id}")
def get_project(project_id: str, service: LedgerService = Depends(get_service)):
    return service.get_project(project_id)["project"]


@router.post("/agents")
def create_agent(
    body: AgentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.create_agent(
        name=body.name,
        kind=body.kind,
        role=body.role,
        idempotency_key=idempotency_key,
    )["agent"]


@router.get("/agents/{agent_id}")
def get_agent(agent_id: str, service: LedgerService = Depends(get_service)):
    return service.get_agent(agent_id)["agent"]


@router.post("/workers")
def create_worker(
    body: WorkerCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.create_worker(
        name=body.name,
        capabilities=body.capabilities,
        resource_limits=body.resource_limits,
        idempotency_key=idempotency_key,
    )["worker"]


@router.get("/workers/{worker_id}")
def get_worker(worker_id: str, service: LedgerService = Depends(get_service)):
    return service.get_worker(worker_id)["worker"]


@router.post("/workers/{worker_id}/heartbeats")
def heartbeat(
    worker_id: str,
    body: HeartbeatCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.heartbeat(
        worker_id,
        status=body.status,
        metrics=body.metrics,
        idempotency_key=idempotency_key,
    )


@router.get("/workers/{worker_id}/heartbeats")
def list_heartbeats(worker_id: str, service: LedgerService = Depends(get_service)):
    return service.list_heartbeats(worker_id)


@router.post("/tasks")
def create_task(
    body: TaskCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.create_task(
        project_id=body.project_id,
        title=body.title,
        goal=body.goal,
        priority=body.priority,
        difficulty=body.difficulty,
        acceptance_criteria=body.acceptance_criteria,
        constraints=body.constraints,
        created_by=body.created_by,
        idempotency_key=idempotency_key,
    )


@router.get("/tasks/{task_id}")
def get_task(task_id: str, service: LedgerService = Depends(get_service)):
    return service.get_task(task_id)["task"]


@router.get("/tasks/{task_id}/events")
def task_events(task_id: str, service: LedgerService = Depends(get_service)):
    return service.list_task_events(task_id)


@router.post("/tasks/{task_id}/revisions")
def create_revision(
    task_id: str,
    body: RevisionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.create_revision(
        task_id,
        expected_revision_no=body.expected_revision_no,
        title=body.title,
        goal=body.goal,
        acceptance_criteria=body.acceptance_criteria,
        constraints=body.constraints,
        created_by=body.created_by,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/transitions")
def transition_task(
    task_id: str,
    body: TransitionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.transition_task(
        task_id,
        transition=body.transition,
        expected_lifecycle_status=body.expected_lifecycle_status,
        expected_version=body.expected_version,
        payload=body.payload,
        actor_id=body.actor_id,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/attempts")
def create_attempt(
    task_id: str,
    body: AttemptCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.create_attempt(
        task_id,
        revision_id=body.revision_id,
        worker_id=body.worker_id,
        agent_id=body.agent_id,
        lease_id=body.lease_id,
        idempotency_key=idempotency_key,
    )


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: str, service: LedgerService = Depends(get_service)):
    return service.get_attempt(attempt_id)["attempt"]


@router.post("/attempts/{attempt_id}/transitions")
def transition_attempt(
    attempt_id: str,
    body: AttemptTransition,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: LedgerService = Depends(get_service),
):
    return service.transition_attempt(
        attempt_id,
        expected_status=body.expected_status,
        status=body.status,
        evidence=body.evidence,
        actor_id=body.actor_id,
        idempotency_key=idempotency_key,
    )


@router.get("/audit")
def list_audit(
    object_type: str | None = None,
    object_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    service: LedgerService = Depends(get_service),
):
    return service.list_audit(object_type=object_type, object_id=object_id, limit=limit)


def create_app(db_url: str | None = None) -> FastAPI:
    database = Database(
        db_url or os.environ.get("IMPERIAL_DB_URL", "sqlite:///data/control-plane.db")
    )
    database.migrate()
    app = FastAPI(title="Imperial Control Plane", version="0.1.0")
    app.state.database = database
    app.state.service = LedgerService(database)
    app.include_router(router)

    @app.get("/health")
    def health():
        return app.state.service.health()

    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, exc: DomainError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error(_request: Request, exc: IntegrityError):
        return JSONResponse(
            status_code=409,
            content={"error": {"code": "conflict", "message": "database constraint conflict"}},
        )

    return app