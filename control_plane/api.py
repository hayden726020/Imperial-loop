from __future__ import annotations

import hashlib
import io
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.datastructures import State

from .db import Database, MigrationFailureError
from . import diagnostics, gui_views, task_graph, team_chat
from .router_runtime import RouterRuntimeService
from .schemas import (
    AcceptanceReviewCreate,
    ActorCreate,
    AgentCreate,
    AttemptCreate,
    AttemptTransition,
    BootstrapRequest,
    BugCenterQuery,
    BugCloseCreate,
    BugFixTaskCreate,
    BugReopenCreate,
    BugReportCreate,
    BugRetestCreate,
    BugTargetReleaseCreate,
    BuildRevokeCreate,
    BuildVerifyCreate,
    HeartbeatCreate,
    InstanceHeartbeatCreate,
    IntentRequest,
    LeaseCreate,
    LeaseRelease,
    LeaseRenew,
    LeaseRevoke,
    MergeGateRequest,
    ProjectCreate,
    ProjectMemberCreate,
    ReleaseApprovalCreate,
    ReleaseBuildCreate,
    ReleaseDeployCreate,
    ReleaseRollbackCreate,
    RevisionCreate,
    TaskCancelRequest,
    TaskCancelTerminatedRequest,
    TaskBoardQuery,
    TaskCreate,
    TaskGraphQuery,
    TaskLinkCreate,
    TaskOwnershipRequest,
    TaskPatch,
    TaskPauseRequest,
    TaskResumeRequest,
    TransitionRequest,
    WorkerCreate,
    WorkerInstanceCreate,
    WorkerQueueClaim,
    WorkerQueueEnqueue,
)
from .schemas import (
    AdmissionCreate,
    ChannelCreate,
    ChannelUpdate,
    ContextAssessmentCreate,
    DispatchGateRequest,
    EventDeliveryAck,
    EventDeliveryClaim,
    EventDeliveryDecline,
    EventDeliveryFail,
    EventLinkCreate,
    AsyncToolCancel,
    AsyncToolComplete,
    AsyncToolStart,
    EventReferenceCreate,
    EventSubscriptionCreate,
    EventThreadCreate,
    RouterMessageCreate,
    MemoryArtifactCreate,
    MemoryArtifactSpill,
    MemoryRecallQuery,
    MemoryReferenceCreate,
    ContextUsageRecord,
    SessionBudgetConfigUpsert,
    SessionCheckpointCreate,
    SessionHandoffRecover,
    SessionRotate,
    SubPrdCreate,
    WorkbenchConversationCreate,
    WorkbenchConversationUpdate,
)
from .schemas import (
    AccountPoolCreate,
    AccountPoolDecide,
    BranchProtectionEvidenceCreate,
    CabinetReportCreate,
    CiCheckRecord,
    GitDeliveryCreate,
    GovernanceEvaluateRequest,
    KnowledgeEntryCreate,
    KnowledgeEntryVersionCreate,
    KnowledgeRefCreate,
    KnowledgeReview,
    KnowledgeSubmit,
    LayerReviewCreate,
    M3ApprovalCreate,
    MergeRecordCreate,
    ModuleRuleCreate,
    ModuleRuleUpdate,
    OrgCertifyRequest,
    OrgDepartmentCreate,
    OrgDepartmentUpdate,
    OrgRosterCreate,
    QuotaPolicyCreate,
    QuotaPolicyUpdate,
    QuotaUsageCreate,
    RemoteCiEvidenceCreate,
    SkillCreate,
    SkillReview,
    SkillSecurityReviewCreate,
    SkillSubmit,
    SkillVersionCreate,
    DelegationSpawnRequest,
    TrustedMergeGateRequest,
    NodeSharePauseRequest,
    NodeShareResumeRequest,
    NodeDrainRequest,
    NodeResumeRequest,
    InstanceDrainRequest,
    AutonomousTaskFromEventCreate,
    UnownedSweepRequest,
    WatchdogCycleRequest,
    SideEffectVerifyRequest,
    WatchdogRecoverRequest,
    InstanceRelayRequest,
    ToolApproveRequest,
    ToolAuthorizationCreate,
    ToolAuthorizationRevoke,
    ToolInvokeRequest,
    ToolRegistryCreate,
    ToolStatusUpdate,
)
from .schemas import (
    CabinetMessageCreate,
    ChannelMessageCreate,
    NotificationActionRequest,
    ReadCursorAdvanceRequest,
    TeamChannelCreate,
    TeamChannelUpdate,
)
from . import autonomy
from . import watchdog
from .events import EventRuntimeService
from .service import ActorContext, DomainError, LedgerService
from .adapters.boundaries import (
    AdapterRegistry,
    build_default_adapter_registry,
    validate_adapter_registry,
)
from .kernel_guard import (
    KernelUnavailableError,
    MandatoryKernelGuard,
    build_default_kernel_components,
)
from .intent import submit_intent as submit_intent_service

router = APIRouter(prefix="/api/v1")
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


def get_service(request: Request) -> LedgerService:
    return request.app.state.service


def _extract_token(authorization: str | None, x_actor_token: str | None) -> str | None:
    if authorization:
        value = authorization.strip()
        if value.lower().startswith("bearer "):
            return value[7:].strip()
        return value
    return x_actor_token


def get_actor(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_actor_token: str | None = Header(default=None, alias="X-Actor-Token"),
) -> ActorContext:
    return request.app.state.service.authenticate(_extract_token(authorization, x_actor_token))


@router.post("/auth/bootstrap")
def bootstrap(
    body: BootstrapRequest,
    service: LedgerService = Depends(get_service),
):
    actor, token = service.bootstrap_actor(body.name)
    return {"actor": actor, "token": token}


@router.get("/auth/me")
def me(actor: ActorContext = Depends(get_actor), service: LedgerService = Depends(get_service)):
    return service.me(actor)


@router.post("/actors")
def create_actor(
    body: ActorCreate,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_actor(actor, name=body.name, actor_type=body.actor_type)


@router.get("/actors")
def list_actors(
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_actors(actor)


@router.get("/actors/{actor_id}")
def get_actor_by_id(
    actor_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_actor(actor, actor_id)


@router.post("/agents")
def create_agent_legacy(
    body: AgentCreate,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_actor(actor, name=body.name, actor_type="agent_service")


@router.get("/agents")
def list_agents_legacy(
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_actors(actor)


@router.get("/agents/{agent_id}")
def get_agent_legacy(
    agent_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_actor(actor, agent_id)


@router.post("/projects")
def create_project(
    body: ProjectCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_project(
        actor,
        name=body.name,
        description=body.description,
        idempotency_key=idempotency_key,
    )["project"]


@router.get("/projects")
def list_projects(
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_projects(actor)


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_project(actor, project_id)


@router.post("/projects/{project_id}/members")
def add_member(
    project_id: str,
    body: ProjectMemberCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.add_member(
        actor,
        project_id,
        actor_id=body.actor_id,
        project_role=body.project_role,
        idempotency_key=idempotency_key,
    )["membership"]


@router.get("/projects/{project_id}/members")
def list_members(
    project_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_members(actor, project_id)


@router.post("/workers")
def create_worker(
    body: WorkerCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_worker(
        actor,
        name=body.name,
        capabilities=body.capabilities,
        resource_limits=body.resource_limits,
        owner_actor_id=body.owner_actor_id,
        idempotency_key=idempotency_key,
    )["worker"]


@router.get("/workers")
def list_workers(
    project_id: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_workers(actor, project_id)


@router.get("/workers/{worker_id}")
def get_worker(
    worker_id: str,
    project_id: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_worker(actor, worker_id, project_id)


@router.post("/workers/{worker_id}/heartbeats")
def heartbeat(
    worker_id: str,
    body: HeartbeatCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.heartbeat(
        actor,
        worker_id,
        status=body.status,
        metrics=body.metrics,
        idempotency_key=idempotency_key,
    )


@router.get("/workers/{worker_id}/heartbeats")
def list_heartbeats(
    worker_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_heartbeats(actor, worker_id)


@router.post("/workers/{worker_id}/instances")
def register_worker_instance(
    worker_id: str,
    body: WorkerInstanceCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.register_worker_instance(
        actor,
        worker_id,
        boot_id=body.boot_id,
        capabilities=body.capabilities,
        resource_limits=body.resource_limits,
        idempotency_key=idempotency_key,
    )["instance"]


@router.get("/workers/{worker_id}/instances")
def list_worker_instances(
    worker_id: str,
    project_id: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_worker_instances(actor, worker_id, project_id)


@router.get("/worker-instances/{instance_id}")
def get_worker_instance(
    instance_id: str,
    project_id: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_worker_instance(actor, instance_id, project_id)


@router.post("/worker-instances/{instance_id}/heartbeats")
def heartbeat_instance(
    instance_id: str,
    body: InstanceHeartbeatCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.heartbeat_instance(
        actor,
        instance_id,
        status=body.status,
        metrics=body.metrics,
        idempotency_key=idempotency_key,
    )


def _instance_action(
    service: LedgerService, actor: ActorContext, instance_id: str, action: str, key: str | None
):
    handler = getattr(service, action)
    return handler(actor, instance_id, idempotency_key=key)


@router.post("/worker-instances/{instance_id}/pause")
def pause_worker_instance(
    instance_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return _instance_action(service, actor, instance_id, "pause_worker_instance", idempotency_key)


@router.post("/worker-instances/{instance_id}/resume")
def resume_worker_instance(
    instance_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return _instance_action(service, actor, instance_id, "resume_worker_instance", idempotency_key)


@router.post("/worker-instances/{instance_id}/offline")
def offline_worker_instance(
    instance_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return _instance_action(service, actor, instance_id, "offline_worker_instance", idempotency_key)


@router.post("/tasks")
def create_task(
    body: TaskCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_task(
        actor,
        project_id=body.project_id,
        title=body.title,
        goal=body.goal,
        priority=body.priority,
        difficulty=body.difficulty,
        acceptance_criteria=body.acceptance_criteria,
        constraints=body.constraints,
        idempotency_key=idempotency_key,
    )


@router.post("/intents")
def submit_intent(
    body: IntentRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    status_code, payload = submit_intent_service(
        service, actor, body.project_id, body.intent_text, idempotency_key
    )
    return JSONResponse(status_code=status_code, content=payload)


@router.get("/tasks")
def list_tasks(
    project_id: str | None = None,
    lifecycle_status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_tasks(
        actor,
        project_id=project_id,
        lifecycle_status=lifecycle_status,
        limit=limit,
        offset=offset,
    )


@router.get("/tasks/{task_id}")
def get_task(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_task(actor, task_id)


@router.get("/tasks/{task_id}/delivery-summary")
def get_task_delivery_summary(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_task_delivery_summary(actor, task_id)


@router.get("/projects/{project_id}/agent-activity")
def list_project_agent_activity(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_project_agent_activity(actor, project_id, limit=limit)


@router.post("/tasks/{task_id}/pause")
def pause_task(
    task_id: str,
    body: TaskPauseRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.pause_task(
        actor,
        task_id,
        expected_version=body.expected_version,
        reason=body.reason,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/resume")
def resume_task(
    task_id: str,
    body: TaskResumeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.resume_task(
        actor,
        task_id,
        expected_version=body.expected_version,
        mandate_id=body.mandate_id,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/cancel")
def request_task_cancel(
    task_id: str,
    body: TaskCancelRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.request_task_cancel(
        actor,
        task_id,
        expected_version=body.expected_version,
        reason=body.reason,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/cancel/terminated")
def confirm_task_cancel_terminated(
    task_id: str,
    body: TaskCancelTerminatedRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.confirm_task_cancel_terminated(
        actor,
        task_id,
        expected_version=body.expected_version,
        terminated_pids=body.terminated_pids,
        residual_pids=body.residual_pids,
        irreversible_side_effects=body.irreversible_side_effects,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/ownership")
def change_task_ownership(
    task_id: str,
    body: TaskOwnershipRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.change_task_ownership(
        actor,
        task_id,
        mode=body.mode,
        expected_owner_version=body.expected_owner_version,
        target_owner_id=body.target_owner_id,
        reason=body.reason,
        idempotency_key=idempotency_key,
    )


@router.patch("/tasks/{task_id}")
def patch_task(
    task_id: str,
    body: TaskPatch,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.patch_task(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        title=body.title,
        goal=body.goal,
        priority=body.priority,
        difficulty=body.difficulty,
        acceptance_criteria=body.acceptance_criteria,
        constraints=body.constraints,
        claim_ownership=body.claim_ownership,
        expected_owner_version=body.expected_owner_version,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/revisions")
def create_revision(
    task_id: str,
    body: RevisionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_revision(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        title=body.title,
        goal=body.goal,
        acceptance_criteria=body.acceptance_criteria,
        constraints=body.constraints,
        claim_ownership=body.claim_ownership,
        expected_owner_version=body.expected_owner_version,
        idempotency_key=idempotency_key,
    )


@router.get("/tasks/{task_id}/revisions")
def list_revisions(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_revisions(actor, task_id)


@router.get("/tasks/{task_id}/revisions/{revision_no}")
def get_revision(
    task_id: str,
    revision_no: int,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_revision(actor, task_id, revision_no)


@router.post("/tasks/{task_id}/transitions")
def transition_task(
    task_id: str,
    body: TransitionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.transition_task(
        actor,
        task_id,
        transition=body.transition,
        expected_lifecycle_status=body.expected_lifecycle_status,
        expected_version=body.expected_version,
        payload=body.payload,
        idempotency_key=idempotency_key,
    )


@router.get("/tasks/{task_id}/events")
def task_events(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_task_events(actor, task_id)


@router.post("/tasks/{task_id}/attempts")
def create_attempt(
    task_id: str,
    body: AttemptCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_attempt(
        actor,
        task_id,
        revision_id=body.revision_id,
        worker_id=body.worker_id,
        lease_id=body.lease_id,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/leases")
def acquire_lease(
    task_id: str,
    body: LeaseCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.acquire_lease(
        actor,
        task_id,
        worker_id=body.worker_id,
        worker_instance_id=body.worker_instance_id,
        revision_id=body.revision_id,
        ttl_seconds=body.ttl_seconds,
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/worker-queue")
def enqueue_task_worker_queue(
    task_id: str,
    body: WorkerQueueEnqueue,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.enqueue_task(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        priority=body.priority,
        idempotency_key=idempotency_key,
    )


@router.post("/task-worker-queue/{entry_id}/cancel")
def cancel_task_worker_queue(
    entry_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.cancel_queue_entry(actor, entry_id, idempotency_key=idempotency_key)


@router.get("/projects/{project_id}/worker-pool")
def worker_pool_view(
    project_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.worker_pool_view(actor, project_id)


@router.get("/projects/{project_id}/worker-queue")
def worker_queue_view(
    project_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.worker_queue_view(actor, project_id)


@router.post("/worker-instances/{instance_id}/claim-next")
def claim_next_queued_task(
    instance_id: str,
    body: WorkerQueueClaim,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.claim_next(
        actor,
        instance_id,
        project_id=body.project_id,
        ttl_seconds=body.ttl_seconds,
        max_candidates=body.max_candidates,
        idempotency_key=idempotency_key,
    )


@router.get("/leases/{lease_id}")
def get_lease(
    lease_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_lease(actor, lease_id)


@router.get("/tasks/{task_id}/lease-handoffs")
def list_lease_handoffs(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_lease_handoffs(actor, task_id)


@router.get("/lease-handoffs/{handoff_id}")
def get_lease_handoff(
    handoff_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_lease_handoff(actor, handoff_id)


@router.get("/tasks/{task_id}/execution-handoff-state")
def execution_handoff_state(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.execution_handoff_state(actor, task_id)


@router.post("/leases/{lease_id}/renew")
def renew_lease(
    lease_id: str,
    body: LeaseRenew,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.renew_lease(
        actor,
        lease_id,
        epoch=body.epoch,
        fencing_token=body.fencing_token,
        ttl_seconds=body.ttl_seconds,
        idempotency_key=idempotency_key,
    )["lease"]


@router.post("/leases/{lease_id}/release")
def release_lease(
    lease_id: str,
    body: LeaseRelease,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.release_lease(
        actor, lease_id, epoch=body.epoch,
        fencing_token=body.fencing_token, idempotency_key=idempotency_key
    )["lease"]


@router.post("/leases/{lease_id}/revoke")
def revoke_lease(
    lease_id: str,
    body: LeaseRevoke,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.revoke_lease(
        actor, lease_id, reason=body.reason, idempotency_key=idempotency_key
    )["lease"]


@router.get("/attempts/{attempt_id}")
def get_attempt(
    attempt_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_attempt(actor, attempt_id)


@router.post("/attempts/{attempt_id}/transitions")
def transition_attempt(
    attempt_id: str,
    body: AttemptTransition,
    x_lease_id: str | None = Header(default=None, alias="X-Lease-Id"),
    x_lease_epoch: str | None = Header(default=None, alias="X-Lease-Epoch"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    lease_epoch = None
    if x_lease_epoch is not None:
        try:
            lease_epoch = int(x_lease_epoch)
        except ValueError:
            raise DomainError("invalid_lease", "X-Lease-Epoch must be an integer")
    return service.transition_attempt(
        actor,
        attempt_id,
        expected_status=body.expected_status,
        status=body.status,
        evidence=body.evidence,
        lease_id=x_lease_id,
        lease_epoch=lease_epoch,
        idempotency_key=idempotency_key,
    )


@router.get("/audit")
def list_audit(
    project_id: str | None = None,
    object_type: str | None = None,
    object_id: str | None = None,
    actor_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_audit(
        actor,
        project_id=project_id,
        object_type=object_type,
        object_id=object_id,
        actor_id=actor_id,
        limit=limit,
    )


@router.post("/tasks/{task_id}/acceptance-reviews")
def submit_acceptance_review(
    task_id: str,
    body: AcceptanceReviewCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.submit_acceptance_review(
        actor,
        task_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.get("/tasks/{task_id}/acceptance-reviews")
def list_acceptance_reviews(
    task_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_acceptance_reviews(actor, task_id, limit=limit, offset=offset)


@router.get("/acceptance-reviews/{review_id}")
def get_acceptance_review(
    review_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_acceptance_review(actor, review_id)


@router.post("/tasks/{task_id}/merge-gate-check")
def merge_gate_check(
    task_id: str,
    body: MergeGateRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.check_merge_gate(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        base_sha=body.base_sha,
        head_sha=body.head_sha,
    )


@router.post("/tasks/{task_id}/trusted-merge-gate-check")
def trusted_merge_gate_check(
    task_id: str,
    body: TrustedMergeGateRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.check_trusted_merge_gate(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        base_sha=body.base_sha,
        head_sha=body.head_sha,
        require_remote_ci=body.require_remote_ci,
        require_branch_protection=body.require_branch_protection,
    )


@router.post("/git-deliveries/{delivery_id}/remote-ci-evidence")
def record_remote_ci_evidence(
    delivery_id: str,
    body: RemoteCiEvidenceCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.record_remote_ci_evidence(
        actor, delivery_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/git-deliveries/{delivery_id}/remote-ci-evidence")
def list_remote_ci_evidence(
    delivery_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_remote_ci_evidence(
        actor, delivery_id, limit=limit, offset=offset
    )


@router.post("/projects/{project_id}/branch-protection-evidence")
def record_branch_protection_evidence(
    project_id: str,
    body: BranchProtectionEvidenceCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.record_branch_protection_evidence(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/branch-protection-evidence")
def list_branch_protection_evidence(
    project_id: str,
    branch: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_branch_protection_evidence(
        actor, project_id, branch=branch, limit=limit, offset=offset
    )


@router.post("/projects/{project_id}/channels")
def create_channel(
    project_id: str,
    body: ChannelCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_channel(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/channels")
def list_channels(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_channels(actor, project_id, limit=limit, offset=offset)


@router.get("/channels/{channel_id}")
def get_channel(
    channel_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_channel(actor, channel_id)


@router.patch("/channels/{channel_id}")
def update_channel(
    channel_id: str,
    body: ChannelUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.update_channel(
        actor,
        channel_id,
        payload=body.model_dump(exclude_unset=True),
        idempotency_key=idempotency_key,
    )


@router.post("/tasks/{task_id}/admission-decisions")
def create_admission(
    task_id: str,
    body: AdmissionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_admission(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        idempotency_key=idempotency_key,
    )


@router.get("/tasks/{task_id}/admission-decisions")
def list_admissions(
    task_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_admissions(actor, task_id, limit=limit, offset=offset)


@router.get("/admission-decisions/{decision_id}")
def get_admission(
    decision_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_admission(actor, decision_id)


@router.post("/tasks/{task_id}/sub-prd-admissions")
def register_sub_prd(
    task_id: str,
    body: SubPrdCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.register_sub_prd(
        actor, task_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/tasks/{task_id}/sub-prd-admissions")
def list_sub_prds(
    task_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_sub_prds(actor, task_id, limit=limit, offset=offset)


@router.get("/sub-prd-admissions/{admission_id}")
def get_sub_prd(
    admission_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_sub_prd(actor, admission_id)


@router.post("/tasks/{task_id}/dispatch-gate-check")
def dispatch_gate_check(
    task_id: str,
    body: DispatchGateRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.check_dispatch_gate(
        actor,
        task_id,
        expected_revision_no=body.expected_revision_no,
        worker_id=body.worker_id,
    )


@router.post("/tasks/{task_id}/git-deliveries")
def create_git_delivery(
    task_id: str,
    body: GitDeliveryCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_delivery(
        actor, task_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/tasks/{task_id}/git-deliveries")
def list_git_deliveries(
    task_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_deliveries(actor, task_id, limit=limit, offset=offset)


@router.get("/git-deliveries/{delivery_id}")
def get_git_delivery(
    delivery_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_delivery(actor, delivery_id)


@router.post("/tasks/{task_id}/merge-records")
def create_merge_record(
    task_id: str,
    body: MergeRecordCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_merge(
        actor,
        task_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
        require_remote_evidence=body.require_remote_evidence,
    )


@router.get("/tasks/{task_id}/merge-records")
def list_merge_records(
    task_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_merges(actor, task_id, limit=limit, offset=offset)


@router.get("/merge-records/{merge_id}")
def get_merge_record(
    merge_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_merge(actor, merge_id)


@router.post("/tasks/{task_id}/cabinet-reports")
def create_cabinet_report(
    task_id: str,
    body: CabinetReportCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_report(
        actor, task_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/tasks/{task_id}/cabinet-reports")
def list_cabinet_reports(
    task_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_reports(actor, task_id, limit=limit, offset=offset)


@router.get("/cabinet-reports/{report_id}")
def get_cabinet_report(
    report_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_report(actor, report_id)


@router.post("/projects/{project_id}/module-rules")
def create_module_rule(
    project_id: str,
    body: ModuleRuleCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_module_rule(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/module-rules")
def list_module_rules(
    project_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_module_rules(actor, project_id)


@router.patch("/module-rules/{rule_id}")
def update_module_rule(
    rule_id: str,
    body: ModuleRuleUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.update_module_rule(
        actor,
        rule_id,
        payload=body.model_dump(exclude_unset=True),
        idempotency_key=idempotency_key,
    )


@router.delete("/module-rules/{rule_id}")
def delete_module_rule(
    rule_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.delete_module_rule(
        actor, rule_id, idempotency_key=idempotency_key
    )


@router.post("/git-deliveries/{delivery_id}/ci-checks")
def record_ci_check(
    delivery_id: str,
    body: CiCheckRecord,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.record_ci_check(
        actor, delivery_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/git-deliveries/{delivery_id}/ci-checks")
def list_ci_checks(
    delivery_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_ci_checks(actor, delivery_id)


@router.post("/acceptance-reviews/{review_id}/layers")
def submit_layer_review(
    review_id: str,
    body: LayerReviewCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.submit_layer_review(
        actor, review_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/acceptance-reviews/{review_id}/layers")
def list_layer_reviews(
    review_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_layer_reviews(actor, review_id)


@router.post("/tasks/{task_id}/m3-approvals")
def create_m3_approval(
    task_id: str,
    body: M3ApprovalCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_m3_approval(
        actor, task_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/tasks/{task_id}/m3-approvals")
def list_m3_approvals(
    task_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_m3_approvals(actor, task_id)


@router.post("/projects/{project_id}/bug-reports")
def create_bug_report(
    project_id: str,
    body: BugReportCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_bug_report(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/bug-reports")
def list_bug_reports(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_bug_reports(actor, project_id, limit=limit, offset=offset)


@router.get("/bug-reports/{report_id}")
def get_bug_report(
    report_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_bug_report(actor, report_id)


@router.get("/projects/{project_id}/bug-cases")
def list_bug_cases(
    project_id: str,
    status: str | None = Query(default=None),
    module_key: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_bug_cases(
        actor,
        project_id,
        status=status,
        module_key=module_key,
        limit=limit,
        offset=offset,
    )


@router.get("/bug-cases/{case_id}")
def get_bug_case(
    case_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_bug_case(actor, case_id)


@router.post("/bug-cases/{case_id}/fix-tasks")
def dispatch_bug_fix_task(
    case_id: str,
    body: BugFixTaskCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.dispatch_fix_task(
        actor, case_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/bug-cases/{case_id}/fix-tasks")
def list_bug_fix_tasks(
    case_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_fix_tasks(actor, case_id)


@router.post("/bug-cases/{case_id}/retests")
def submit_bug_retest(
    case_id: str,
    body: BugRetestCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.submit_bug_retest(
        actor, case_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/bug-cases/{case_id}/retests")
def list_bug_retests(
    case_id: str,
    retest_round: int | None = Query(default=None, ge=1),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_bug_retests(actor, case_id, retest_round=retest_round)


@router.post("/bug-cases/{case_id}/close")
def close_bug_case(
    case_id: str,
    body: BugCloseCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.close_bug_case(
        actor, case_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.post("/bug-cases/{case_id}/reopen")
def reopen_bug_case(
    case_id: str,
    body: BugReopenCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.reopen_bug_case(
        actor, case_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.post("/bug-cases/{case_id}/target-release")
def bind_bug_target_release(
    case_id: str,
    body: BugTargetReleaseCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.bind_bug_target_release(
        actor, case_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/bug-cases/{case_id}/target-releases")
def list_bug_target_releases(
    case_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_bug_target_releases(actor, case_id, limit=limit, offset=offset)


@router.post("/projects/{project_id}/release-builds")
def create_release_build(
    project_id: str,
    body: ReleaseBuildCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_release_build(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/release-builds")
def list_release_builds(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_release_builds(
        actor, project_id, status=status, limit=limit, offset=offset
    )


@router.get("/release-builds/{build_id}")
def get_release_build(
    build_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_release_build(actor, build_id)


@router.post("/release-builds/{build_id}/verify")
def verify_release_build(
    build_id: str,
    body: BuildVerifyCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.verify_release_build(
        actor, build_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.post("/release-builds/{build_id}/revoke")
def revoke_release_build(
    build_id: str,
    body: BuildRevokeCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.revoke_release_build(
        actor, build_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.post("/projects/{project_id}/release-approvals")
def create_release_approval(
    project_id: str,
    body: ReleaseApprovalCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_release_approval(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/release-builds/{build_id}/release-approvals")
def list_release_approvals(
    build_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_release_approvals(actor, build_id)


@router.post("/projects/{project_id}/release-deployments")
def deploy_release(
    project_id: str,
    body: ReleaseDeployCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.deploy_release(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/release-deployments")
def list_release_deployments(
    project_id: str,
    target_env: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_release_deployments(
        actor, project_id, target_env=target_env, limit=limit, offset=offset
    )


@router.get("/projects/{project_id}/environment-active-release")
def get_active_release(
    project_id: str,
    target_env: str = Query(min_length=1),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_active_release(actor, project_id, target_env=target_env)


@router.post("/projects/{project_id}/release-rollbacks")
def rollback_release(
    project_id: str,
    body: ReleaseRollbackCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.rollback_release(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/release-rollbacks")
def list_release_rollbacks(
    project_id: str,
    target_env: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_release_rollbacks(
        actor, project_id, target_env=target_env, limit=limit, offset=offset
    )


@router.post("/projects/{project_id}/org/departments")
def create_org_department(
    project_id: str,
    body: OrgDepartmentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_org_department(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/org/departments")
def list_org_departments(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_org_departments(
        actor, project_id, status=status, limit=limit, offset=offset
    )


@router.patch("/projects/{project_id}/org/departments/{department_id}")
def update_org_department(
    project_id: str,
    department_id: str,
    body: OrgDepartmentUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.update_org_department(
        actor,
        project_id,
        department_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/org/rosters")
def register_org_roster(
    project_id: str,
    body: OrgRosterCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.register_org_roster(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/org/rosters")
def list_org_rosters(
    project_id: str,
    department_key: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_org_rosters(
        actor,
        project_id,
        department_key=department_key,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post("/projects/{project_id}/org/rosters/{roster_id}/certify")
def certify_org_roster(
    project_id: str,
    roster_id: str,
    body: OrgCertifyRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.certify_org_roster(
        actor,
        project_id,
        roster_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.get("/projects/{project_id}/org/rosters/{roster_id}/certification-events")
def list_org_certification_events(
    project_id: str,
    roster_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_org_certification_events(actor, project_id, roster_id)


@router.post("/projects/{project_id}/accounts")
def create_account_pool_entry(
    project_id: str,
    body: AccountPoolCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_account_pool_entry(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/accounts")
def list_account_pool_entries(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_account_pool_entries(
        actor, project_id, status=status, limit=limit, offset=offset
    )


@router.post("/projects/{project_id}/accounts/{entry_id}/decide")
def decide_account_pool_entry(
    project_id: str,
    entry_id: str,
    body: AccountPoolDecide,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.decide_account_pool_entry(
        actor,
        project_id,
        entry_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/quotas")
def create_quota_policy(
    project_id: str,
    body: QuotaPolicyCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_quota_policy(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/quotas")
def list_quota_policies(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_quota_policies(
        actor, project_id, limit=limit, offset=offset
    )


@router.patch("/projects/{project_id}/quotas/{policy_id}")
def update_quota_policy(
    project_id: str,
    policy_id: str,
    body: QuotaPolicyUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.update_quota_policy(
        actor,
        project_id,
        policy_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/governance/evaluate-dispatch")
def evaluate_governance_dispatch(
    project_id: str,
    body: GovernanceEvaluateRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.evaluate_governance_dispatch(
        actor, project_id, payload=body.model_dump()
    )


@router.post("/projects/{project_id}/governance/quota-usage")
def record_quota_usage(
    project_id: str,
    body: QuotaUsageCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.record_quota_usage(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/governance/quota-usage")
def list_quota_usage(
    project_id: str,
    department_key: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_quota_usage(
        actor, project_id, department_key=department_key, limit=limit, offset=offset
    )


@router.get("/projects/{project_id}/governance/quota-report")
def get_governance_quota_report(
    project_id: str,
    period: str = Query(...),
    department_key: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_quota_usage_report(
        actor, project_id, period=period, department_key=department_key
    )


@router.get("/projects/{project_id}/governance/accounts")
def list_governance_accounts(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_account_governance(
        actor, project_id, status=status, limit=limit, offset=offset
    )


@router.post("/projects/{project_id}/knowledge/entries")
def create_knowledge_entry(
    project_id: str,
    body: KnowledgeEntryCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_knowledge_entry(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/knowledge/entries")
def list_knowledge_entries(
    project_id: str,
    q: str | None = Query(default=None, max_length=200),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_knowledge_entries(
        actor,
        project_id,
        q=q,
        category=category,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.get("/projects/{project_id}/knowledge/entries/{entry_id}")
def get_knowledge_entry(
    project_id: str,
    entry_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_knowledge_entry(actor, project_id, entry_id)


@router.post("/projects/{project_id}/knowledge/entries/{entry_id}/versions")
def add_knowledge_version(
    project_id: str,
    entry_id: str,
    body: KnowledgeEntryVersionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.add_knowledge_version(
        actor,
        project_id,
        entry_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/knowledge/entries/{entry_id}/submit")
def submit_knowledge_entry(
    project_id: str,
    entry_id: str,
    body: KnowledgeSubmit,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.submit_knowledge_entry(
        actor,
        project_id,
        entry_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/knowledge/entries/{entry_id}/review")
def review_knowledge_entry(
    project_id: str,
    entry_id: str,
    body: KnowledgeReview,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.review_knowledge_entry(
        actor,
        project_id,
        entry_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.get("/projects/{project_id}/knowledge/search")
def search_knowledge(
    project_id: str,
    q: str | None = Query(default=None, max_length=200),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.search_knowledge(
        actor,
        project_id,
        q=q,
        category=category,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post("/projects/{project_id}/knowledge/references")
def create_knowledge_ref(
    project_id: str,
    body: KnowledgeRefCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_knowledge_ref(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/knowledge/references")
def list_knowledge_refs(
    project_id: str,
    source_type: str | None = Query(default=None),
    source_id: str | None = Query(default=None),
    ref_type: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_knowledge_refs(
        actor,
        project_id,
        source_type=source_type,
        source_id=source_id,
        ref_type=ref_type,
        limit=limit,
        offset=offset,
    )


@router.get("/projects/{project_id}/knowledge/events")
def list_knowledge_events(
    project_id: str,
    entity_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_knowledge_events(
        actor,
        project_id,
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
        offset=offset,
    )


@router.post("/projects/{project_id}/skills")
def create_skill(
    project_id: str,
    body: SkillCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_skill(
        actor, project_id, payload=body.model_dump(), idempotency_key=idempotency_key
    )


@router.get("/projects/{project_id}/skills")
def list_skills(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_skills(
        actor, project_id, status=status, limit=limit, offset=offset
    )


@router.get("/projects/{project_id}/skills/events")
def list_skill_events(
    project_id: str,
    skill_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_skill_events(
        actor, project_id, skill_id=skill_id, limit=limit, offset=offset
    )


@router.get("/projects/{project_id}/skills/{skill_id}")
def get_skill(
    project_id: str,
    skill_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_skill(actor, project_id, skill_id)


@router.post("/projects/{project_id}/skills/{skill_id}/versions")
def add_skill_version(
    project_id: str,
    skill_id: str,
    body: SkillVersionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.add_skill_version(
        actor,
        project_id,
        skill_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/skills/{skill_id}/submit")
def submit_skill(
    project_id: str,
    skill_id: str,
    body: SkillSubmit,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.submit_skill(
        actor,
        project_id,
        skill_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


@router.post("/projects/{project_id}/skills/{skill_id}/review")
def review_skill(
    project_id: str,
    skill_id: str,
    body: SkillReview,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.review_skill(
        actor,
        project_id,
        skill_id,
        payload=body.model_dump(),
        idempotency_key=idempotency_key,
    )


def _coalesce_idempotency_key(
    header_key: str | None, body_key: str | None
) -> str | None:
    header_value = header_key.strip() if isinstance(header_key, str) else ""
    body_value = body_key.strip() if isinstance(body_key, str) else ""
    if header_value and body_value and header_value != body_value:
        raise DomainError(
            "validation_error",
            "Idempotency-Key header and body must match when both are provided",
            422,
        )
    return header_value or body_value or None


@router.post("/projects/{project_id}/skills/{skill_id}/security-reviews")
def submit_skill_security_review(
    project_id: str,
    skill_id: str,
    body: SkillSecurityReviewCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.submit_skill_security_review(
        actor,
        project_id,
        skill_id,
        payload=body.model_dump(),
        idempotency_key=key,
    )


@router.get("/projects/{project_id}/skills/{skill_id}/security-reviews")
def list_skill_security_reviews(
    project_id: str,
    skill_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_skill_security_reviews(
        actor, project_id, skill_id, limit=limit, offset=offset
    )


@router.post("/projects/{project_id}/tools")
def register_tool(
    project_id: str,
    body: ToolRegistryCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.register_tool(
        actor, project_id, payload=body.model_dump(), idempotency_key=key
    )


@router.get("/projects/{project_id}/tools")
def list_tools(
    project_id: str,
    tool_kind: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_tools(
        actor,
        project_id,
        tool_kind=tool_kind,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post("/projects/{project_id}/tools/{tool_id}/approve")
def approve_tool(
    project_id: str,
    tool_id: str,
    body: ToolApproveRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.approve_tool(
        actor,
        project_id,
        tool_id,
        payload=body.model_dump(),
        idempotency_key=key,
    )


@router.patch("/projects/{project_id}/tools/{tool_id}/status")
def update_tool_status(
    project_id: str,
    tool_id: str,
    body: ToolStatusUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.update_tool_status(
        actor,
        project_id,
        tool_id,
        payload=body.model_dump(),
        idempotency_key=key,
    )


@router.post("/tasks/{task_id}/tool-authorizations")
def grant_tool_authorization(
    task_id: str,
    body: ToolAuthorizationCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.grant_tool_authorization(
        actor, task_id, payload=body.model_dump(), idempotency_key=key
    )


@router.get("/tasks/{task_id}/tool-authorizations")
def list_tool_authorizations(
    task_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_tool_authorizations(
        actor, task_id, status=status, limit=limit, offset=offset
    )


@router.post("/tool-authorizations/{grant_id}/revoke")
def revoke_tool_authorization(
    grant_id: str,
    body: ToolAuthorizationRevoke,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.revoke_tool_authorization(
        actor, grant_id, payload=body.model_dump(), idempotency_key=key
    )


@router.post("/tasks/{task_id}/tool-invocations")
def invoke_registered_tool(
    task_id: str,
    body: ToolInvokeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return service.invoke_registered_tool(
        actor,
        task_id,
        tool_key=body.tool_key,
        action=body.action,
        arguments=body.arguments,
        idempotency_key=key,
    )


def get_router_runtime(request: Request):
    return request.app.state.router_runtime


@router.post("/projects/{project_id}/router/messages")
def router_message_create(
    project_id: str,
    body: RouterMessageCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    runtime=Depends(get_router_runtime),
):
    key = idempotency_key or body.idempotency_key
    return runtime.enqueue_router_event(
        actor,
        project_id=project_id,
        conversation_ref=body.conversation_ref,
        visibility_scope=body.visibility_scope,
        event_type=body.event_type,
        payload_ref=body.payload_ref,
        payload_sha256=body.payload_sha256,
        idempotency_key=key,
        task_id=body.task_id,
        reference_refs=body.references,
        thread_id=body.thread_id,
    )


@router.post("/projects/{project_id}/workbench/conversations")
def create_workbench_conversation_route(
    project_id: str,
    body: WorkbenchConversationCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.create_workbench_conversation(
        service, actor, project_id,
        payload=body.model_dump(), idempotency_key=key)


@router.get("/projects/{project_id}/workbench/conversations")
def list_workbench_conversations_route(
    project_id: str,
    archived: bool | None = Query(default=None),
    pinned: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.list_workbench_conversations(
        service, actor, project_id,
        archived=archived, pinned=pinned, limit=limit, offset=offset)


@router.patch("/workbench/conversations/{conversation_id}")
def update_workbench_conversation_route(
    conversation_id: str,
    body: WorkbenchConversationUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.update_workbench_conversation(
        service, actor, conversation_id,
        payload=body.model_dump(), idempotency_key=key)


@router.get("/workbench/conversations/{conversation_id}/messages")
def list_conversation_messages_route(
    conversation_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.list_conversation_messages(
        service, actor, conversation_id, after_seq=after_seq, limit=limit)


@router.get("/projects/{project_id}/workbench-dashboard")
def workbench_dashboard_route(
    project_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_workbench_dashboard(service, actor, project_id)


@router.get("/projects/{project_id}/task-board")
def task_board_route(
    project_id: str,
    member_id: str | None = Query(default=None),
    profile_id: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    status: str | None = Query(default=None),
    time_from: str | None = Query(default=None),
    time_to: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    query = TaskBoardQuery(
        member_id=member_id, profile_id=profile_id, priority=priority,
        status=status, time_from=time_from, time_to=time_to,
        limit=limit, offset=offset)
    return gui_views.get_task_board(
        service, actor, project_id,
        member_id=query.member_id, profile_id=query.profile_id,
        priority=query.priority, status=query.status,
        time_from=query.time_from, time_to=query.time_to,
        limit=query.limit, offset=query.offset)


@router.get("/projects/{project_id}/bug-center")
def bug_center_route(
    project_id: str,
    status: str | None = Query(default=None),
    module_key: str | None = Query(default=None),
    target_env: str | None = Query(default=None),
    reporter_actor_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    query = BugCenterQuery(
        status=status, module_key=module_key, target_env=target_env,
        reporter_actor_id=reporter_actor_id, limit=limit, offset=offset)
    return gui_views.get_bug_center(
        service, actor, project_id,
        status=query.status, module_key=query.module_key,
        target_env=query.target_env, reporter_actor_id=query.reporter_actor_id,
        limit=query.limit, offset=query.offset)


@router.get("/bug-cases/{case_id}/detail")
def bug_case_detail_route(
    case_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_bug_case_detail(service, actor, case_id)


@router.get("/projects/{project_id}/delivery-center")
def delivery_center_route(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_delivery_center(
        service, actor, project_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/resources/overview")
def resources_overview_route(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_resources_overview(
        service, actor, project_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/token-board")
def token_board_route(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_token_board(
        service, actor, project_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/agent-registry")
def agent_registry_route(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_agent_registry(
        service, actor, project_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/knowledge-skill-board")
def knowledge_skill_board_route(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_knowledge_skill_board(
        service, actor, project_id, limit=limit, offset=offset)


def _merge_multi_values(values: list[str] | None) -> list[str] | None:
    """重复查询参数与逗号分隔写法合并为保序去重列表（§3.4）。"""
    if values is None:
        return None
    merged: list[str] = []
    for value in values:
        for item in str(value).split(","):
            item = item.strip()
            if item and item not in merged:
                merged.append(item)
    return merged


@router.get("/projects/{project_id}/todo-center")
def todo_center_route(
    project_id: str,
    limit: int = Query(default=50),
    offset: int = Query(default=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_todo_center(
        service, actor, project_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/governance/health")
def governance_health_route(
    project_id: str,
    limit: int = Query(default=50),
    offset: int = Query(default=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return gui_views.get_governance_health(
        service, actor, project_id, limit=limit, offset=offset)


@router.get("/projects/{project_id}/search")
def global_search_route(
    project_id: str,
    q: str | None = Query(default=None),
    kinds: list[str] | None = Query(default=None),
    limit: int = Query(default=20),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return diagnostics.global_search(
        service, actor, project_id, q=q,
        kinds=_merge_multi_values(kinds), limit=limit)


@router.get("/projects/{project_id}/diagnostics/export")
def diagnostics_export_route(
    project_id: str,
    sections: list[str] | None = Query(default=None),
    time_from: str | None = Query(default=None, alias="from"),
    time_to: str | None = Query(default=None, alias="to"),
    limit: int = Query(default=500),
    export_format: str = Query(default="json", alias="format"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    package = diagnostics.export_redacted_diagnostics(
        service, actor, project_id,
        sections=_merge_multi_values(sections),
        time_from=time_from, time_to=time_to, limit=limit,
        export_format=export_format)
    archive = package.pop("_archive_bytes", None)
    if export_format == "zip":
        if archive is None:  # pragma: no cover - 防御：构建阶段已保证完整
            raise DomainError(
                "internal_error", "diagnostics archive unavailable", 500)
        return StreamingResponse(
            io.BytesIO(archive),
            media_type="application/zip",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{package["export_id"]}.zip"'),
            },
        )
    return package


@router.get("/tasks/{task_id}/graph")
def task_graph_route(
    task_id: str,
    max_depth: int = Query(default=4, ge=1, le=8),
    include_references: bool = Query(default=True),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    query = TaskGraphQuery(max_depth=max_depth, include_references=include_references)
    return task_graph.get_task_graph(
        service, actor, task_id,
        max_depth=query.max_depth, include_references=query.include_references)


@router.post("/tasks/{task_id}/links")
def create_task_link_route(
    task_id: str,
    body: TaskLinkCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = _coalesce_idempotency_key(idempotency_key, body.idempotency_key)
    return task_graph.create_task_link(
        service, actor, task_id, payload=body.model_dump(), idempotency_key=key)


@router.post("/projects/{project_id}/team-channels")
def create_team_channel_route(
    project_id: str,
    body: TeamChannelCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.create_team_channel(
        service, actor, project_id, payload=body.model_dump(), idempotency_key=key)


@router.get("/projects/{project_id}/team-channels")
def list_team_channels_route(
    project_id: str,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.list_team_channels(
        service, actor, project_id, status=status, limit=limit, offset=offset)


@router.get("/team-channels/{channel_id}")
def get_team_channel_route(
    channel_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.get_team_channel(service, actor, channel_id)


@router.patch("/team-channels/{channel_id}")
def update_team_channel_route(
    channel_id: str,
    body: TeamChannelUpdate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.update_team_channel(
        service, actor, channel_id, payload=body.model_dump(), idempotency_key=key)


@router.post("/team-channels/{channel_id}/messages")
def post_channel_message_route(
    channel_id: str,
    body: ChannelMessageCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.post_channel_message_human(
        service, actor, channel_id, payload=body.model_dump(), idempotency_key=key)


@router.post("/team-channels/{channel_id}/cabinet-messages")
def post_cabinet_message_route(
    channel_id: str,
    body: CabinetMessageCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.post_cabinet_message(
        service, actor, channel_id, payload=body.model_dump(), idempotency_key=key)


@router.get("/team-channels/{channel_id}/messages")
def list_channel_messages_route(
    channel_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=500),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.list_channel_messages(
        service, actor, channel_id, after_seq=after_seq, limit=limit)


@router.get("/projects/{project_id}/notifications")
def list_notifications_route(
    project_id: str,
    status: str | None = Query(default=None),
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.list_notifications(
        service, actor, project_id, status=status, after_seq=after_seq,
        limit=limit, offset=offset)


@router.post("/notifications/{notification_id}/read")
def mark_notification_read_route(
    notification_id: str,
    body: NotificationActionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.mark_notification_read(
        service, actor, notification_id, payload=body.model_dump(), idempotency_key=key)


@router.post("/notifications/{notification_id}/dismiss")
def dismiss_notification_route(
    notification_id: str,
    body: NotificationActionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    key = idempotency_key or body.idempotency_key
    return team_chat.dismiss_notification(
        service, actor, notification_id, payload=body.model_dump(), idempotency_key=key)


@router.post("/projects/{project_id}/team-channels/{channel_id}/read-cursor")
def advance_read_cursor_route(
    project_id: str,
    channel_id: str,
    body: ReadCursorAdvanceRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return team_chat.advance_read_cursor(
        service, actor, project_id, channel_id,
        payload=body.model_dump(), idempotency_key=idempotency_key)


@router.get("/router/inbox/{event_id}")
def router_inbox_get(
    event_id: str,
    project_id: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    runtime=Depends(get_router_runtime),
):
    return runtime.get_router_inbox_event(actor, event_id, project_id=project_id)


def get_event_runtime(request: Request):
    return request.app.state.events


@router.post("/projects/{project_id}/threads")
def create_event_thread(
    project_id: str,
    body: EventThreadCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.create_event_thread(
        actor, project_id, thread_key=body.thread_key,
        thread_kind=body.thread_kind, visibility_scope=body.visibility_scope,
        idempotency_key=idempotency_key or "")


@router.get("/threads/{thread_id}")
def get_event_thread(
    thread_id: str,
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.get_event_thread(actor, thread_id)


@router.post("/threads/{thread_id}/events")
def link_event_thread(
    thread_id: str,
    body: EventLinkCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.link_event_thread(
        actor, body.event_id, thread_id,
        idempotency_key=idempotency_key or "")


@router.post("/threads/{thread_id}/subscriptions")
def subscribe_thread(
    thread_id: str,
    body: EventSubscriptionCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.subscribe_thread(
        actor, thread_id, subscriber_actor_id=body.subscriber_actor_id,
        mandate_id=body.mandate_id,
        idempotency_key=idempotency_key or body.idempotency_key or "")


@router.delete("/threads/{thread_id}/subscriptions/{subscription_id}")
def unsubscribe_thread(
    thread_id: str,
    subscription_id: str,
    reason: str | None = Query(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.unsubscribe_thread(
        actor, subscription_id, thread_id=thread_id, reason=reason,
        idempotency_key=idempotency_key or "")


@router.post("/projects/{project_id}/references")
def create_event_reference(
    project_id: str,
    body: EventReferenceCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.create_event_reference(
        actor, project_id,
        source_object_type=body.source_object_type,
        source_object_id=body.source_object_id,
        target_object_type=body.target_object_type,
        target_object_id=body.target_object_id,
        relation=body.relation,
        idempotency_key=idempotency_key or body.idempotency_key or "")


@router.get("/projects/{project_id}/references")
def list_event_references(
    project_id: str,
    object_type: str | None = Query(default=None),
    object_id: str | None = Query(default=None),
    relation: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.list_event_references(
        actor, project_id, object_type=object_type,
        object_id=object_id, relation=relation)


@router.post("/events/{event_id}/route")
def route_event(
    event_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.route_event(
        actor, event_id, idempotency_key=idempotency_key or "")


@router.post("/subscriptions/{subscription_id}/deliveries/claim")
def claim_event_deliveries(
    subscription_id: str,
    body: EventDeliveryClaim,
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.claim_event_deliveries(
        actor, subscription_id=subscription_id,
        max_batch=body.max_batch, lease_seconds=body.lease_seconds)


@router.post("/deliveries/{delivery_id}/ack")
def ack_event_delivery(
    delivery_id: str,
    body: EventDeliveryAck,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.ack_event_delivery(
        actor, delivery_id, fencing_token=body.fencing_token,
        idempotency_key=idempotency_key or "",
        expected_version=body.expected_version)


@router.post("/deliveries/{delivery_id}/fail")
def fail_event_delivery(
    delivery_id: str,
    body: EventDeliveryFail,
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.fail_event_delivery(
        actor, delivery_id, fencing_token=body.fencing_token,
        error_code=body.error_code, retryable=body.retryable,
        expected_version=body.expected_version, blocked=body.blocked)


@router.post("/deliveries/{delivery_id}/decline")
def decline_event_delivery(
    delivery_id: str,
    body: EventDeliveryDecline,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.decline_event_delivery(
        actor, delivery_id, fencing_token=body.fencing_token,
        reason=body.reason, idempotency_key=idempotency_key or "",
        expected_version=body.expected_version)


@router.post("/events/{event_id}/async-tools")
def start_async_tool_call(
    event_id: str,
    body: AsyncToolStart,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.start_async_tool_call(
        actor, event_id, tool_name=body.tool_name,
        request_ref=body.request_ref, request_sha256=body.request_sha256,
        task_id=body.task_id, agent_instance_id=body.agent_instance_id,
        session_id=body.session_id, idempotency_key=idempotency_key or "")


@router.post("/async-tools/{call_id}/complete")
def complete_async_tool_call(
    call_id: str,
    body: AsyncToolComplete,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.complete_async_tool_call(
        actor, call_id, fencing_token=body.fencing_token,
        result_ref=body.result_ref, result_sha256=body.result_sha256,
        expected_version=body.expected_version,
        idempotency_key=idempotency_key or "")


@router.post("/async-tools/{call_id}/cancel")
def cancel_async_tool_call(
    call_id: str,
    body: AsyncToolCancel,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.cancel_async_tool_call(
        actor, call_id, reason=body.reason,
        expected_version=body.expected_version,
        idempotency_key=idempotency_key or "")


@router.get("/async-tools/{call_id}")
def get_async_tool_call(
    call_id: str,
    actor: ActorContext = Depends(get_actor),
    events=Depends(get_event_runtime),
):
    return events.get_async_tool_call(actor, call_id)


@router.post("/tasks/{task_id}/context-assessment")
def assess_task_context_endpoint(
    task_id: str,
    body: ContextAssessmentCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.assess_task_context(
        actor, task_id,
        revision_id=body.revision_id,
        features={
            "scope": body.scope,
            "dependency": body.dependency,
            "clarity": body.clarity,
            "verification": body.verification,
        },
        policy_version=body.policy_version,
        idempotency_key=idempotency_key or "",
        evidence_complete=body.evidence_complete,
    )


@router.get("/profiles/{profile_id}/context-budget")
def resolve_context_budget_endpoint(
    profile_id: str,
    difficulty: str = Query(...),
    policy_version: str | None = Query(default=None),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.resolve_context_budget(
        actor, profile_id, difficulty=difficulty,
        policy_version=policy_version)


@router.post("/profiles/{profile_id}/context-budget")
def upsert_session_budget_config_endpoint(
    profile_id: str,
    body: SessionBudgetConfigUpsert,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.upsert_session_budget_config(
        actor, profile_id,
        difficulty=body.difficulty,
        context_capacity_tokens=body.context_capacity_tokens,
        output_reserve_tokens=body.output_reserve_tokens,
        soft_compress_ratio=body.soft_compress_ratio,
        hard_rotate_ratio=body.hard_rotate_ratio,
        policy_version=body.policy_version,
        idempotency_key=idempotency_key or "",
    )


@router.post("/projects/{project_id}/memory/artifacts")
def persist_memory_artifact_endpoint(
    project_id: str,
    body: MemoryArtifactCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.persist_memory_artifact(
        actor, project_id,
        task_id=body.task_id,
        session_id=body.session_id,
        event_id=body.event_id,
        artifact_kind=body.artifact_kind,
        storage_ref=body.storage_ref,
        storage_sha256=body.storage_sha256,
        byte_size=body.byte_size,
        token_estimate=body.token_estimate,
        measurement_kind=body.measurement_kind,
        visibility_scope=body.visibility_scope,
        retention_class=body.retention_class,
        ttl_at=body.ttl_at,
        inline_budget_bytes=body.inline_budget_bytes,
        idempotency_key=idempotency_key or "",
    )


@router.post("/memory/artifacts/{artifact_id}/spill")
def spill_memory_artifact_endpoint(
    artifact_id: str,
    body: MemoryArtifactSpill,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.spill_memory_artifact(
        actor, artifact_id,
        storage_ref=body.storage_ref,
        storage_sha256=body.storage_sha256,
        idempotency_key=idempotency_key or "",
    )


@router.get("/memory/artifacts/{artifact_id}")
def get_memory_artifact_endpoint(
    artifact_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_memory_artifact(actor, artifact_id)


@router.post("/memory/artifacts/{artifact_id}/references")
def create_memory_reference_endpoint(
    artifact_id: str,
    body: MemoryReferenceCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.create_memory_reference(
        actor, artifact_id,
        target_object_type=body.target_object_type,
        target_object_id=body.target_object_id,
        relation=body.relation,
        idempotency_key=idempotency_key or "",
    )


@router.post("/projects/{project_id}/memory/recall")
def recall_memory_endpoint(
    project_id: str,
    body: MemoryRecallQuery,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.recall_memory(
        actor, project_id,
        anchor_object_type=body.anchor_object_type,
        anchor_object_id=body.anchor_object_id,
        task_id=body.task_id,
        session_id=body.session_id,
        max_hops=body.max_hops,
        max_artifacts=body.max_artifacts,
        max_bytes=body.max_bytes,
    )


@router.get("/sessions/{session_id}/context-state")
def get_session_context_state_endpoint(
    session_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_session_context_state(actor, session_id)


@router.post("/sessions/{session_id}/context-usage")
def record_context_usage_endpoint(
    session_id: str,
    body: ContextUsageRecord,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.record_context_usage(
        actor, session_id,
        used_tokens=body.used_tokens,
        measurement_kind=body.measurement_kind,
        conservative_upper_bound_tokens=body.conservative_upper_bound_tokens,
        expected_version=body.expected_version,
        idempotency_key=idempotency_key or "",
    )


@router.post("/sessions/{session_id}/checkpoints")
def create_session_checkpoint_endpoint(
    session_id: str,
    body: SessionCheckpointCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.checkpoint_session(
        actor, session_id,
        checkpoint_ref=body.checkpoint_ref,
        checkpoint_sha256=body.checkpoint_sha256,
        idempotency_key=idempotency_key or "",
    )


@router.get("/sessions/{session_id}/checkpoints")
def list_session_checkpoints_endpoint(
    session_id: str,
    limit: int = 50,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.list_session_checkpoints(actor, session_id, limit=limit)


@router.post("/sessions/{session_id}/rotate")
def rotate_session_endpoint(
    session_id: str,
    body: SessionRotate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.rotate_session(
        actor, session_id,
        reason=body.reason,
        handoff_packet=body.handoff_packet,
        idempotency_key=idempotency_key or "",
    )


@router.get("/session-handoffs/{handoff_id}")
def get_session_handoff_endpoint(
    handoff_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.get_session_handoff(actor, handoff_id)


@router.post("/session-handoffs/{handoff_id}/recover")
def recover_session_endpoint(
    handoff_id: str,
    body: SessionHandoffRecover,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return service.recover_session(
        actor, handoff_id,
        new_session_id=body.new_session_id,
        idempotency_key=idempotency_key or "",
    )


class _AdapterGuardedState(State):
    """启动后禁止重绑/删除 ``adapters`` 的应用状态容器（§6.2 409）。"""

    def __setattr__(self, key, value):
        if key == "adapters" and "adapters" in self._state:
            raise DomainError(
                "runtime_mutation_forbidden",
                "adapters binding is immutable after startup",
                409,
            )
        super().__setattr__(key, value)

    def __delattr__(self, key):
        if key == "adapters":
            raise DomainError(
                "runtime_mutation_forbidden",
                "adapters binding is immutable after startup",
                409,
            )
        super().__delattr__(key)


def _resolve_migration_backup_dir(
    database: Database, explicit: Path | str | None
) -> Path:
    """契约 §5.2：文件型 SQLite 启动备份目录解析——显式参数 >
    环境变量 IMPERIAL_MIGRATION_BACKUP_DIR > 仓库外安全默认目录。"""
    if explicit is not None:
        return Path(explicit)
    env_dir = os.environ.get("IMPERIAL_MIGRATION_BACKUP_DIR")
    if env_dir:
        return Path(env_dir)
    source = database._sqlite_file_path()
    digest = hashlib.sha256(str(source.resolve()).encode("utf-8")).hexdigest()[:16]
    return (
        Path(tempfile.gettempdir()) / "imperial-control-plane-backups" / digest
    )


@router.post("/instances/{instance_id}/delegations")
def delegate_spawn(
    instance_id: str,
    body: DelegationSpawnRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.delegate_spawn(
        service, actor, instance_id, **body.model_dump())


@router.get("/projects/{project_id}/delegations")
def list_delegations(
    project_id: str,
    parent_instance_id: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.list_delegations(
        service,
        actor,
        project_id,
        parent_instance_id=parent_instance_id,
        task_id=task_id,
        status=status,
        limit=limit,
    )


@router.get("/delegations/{delegation_id}")
def get_delegation(
    delegation_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.get_delegation(service, actor, delegation_id)


@router.post("/nodes/{node_id}/share/pause")
def pause_node_share(
    node_id: str,
    body: NodeSharePauseRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.pause_node_share(
        service, actor, node_id, reason=body.reason,
        idempotency_key=body.idempotency_key)


@router.post("/nodes/{node_id}/share/resume")
def resume_node_share(
    node_id: str,
    body: NodeShareResumeRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.resume_node_share(
        service, actor, node_id, reason=body.reason,
        idempotency_key=body.idempotency_key)


@router.post("/nodes/{node_id}/drain")
def drain_node(
    node_id: str,
    body: NodeDrainRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.drain_node(
        service, actor, node_id, reason=body.reason,
        drain_timeout_seconds=body.drain_timeout_seconds,
        idempotency_key=body.idempotency_key)


@router.post("/nodes/{node_id}/resume")
def resume_node(
    node_id: str,
    body: NodeResumeRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.resume_node(
        service, actor, node_id, reason=body.reason,
        idempotency_key=body.idempotency_key)


@router.get("/nodes/{node_id}/lifecycle")
def get_node_lifecycle(
    node_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.get_node_lifecycle(service, actor, node_id)


@router.post("/instances/{instance_id}/drain")
def drain_agent_instance(
    instance_id: str,
    body: InstanceDrainRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.drain_agent_instance(
        service, actor, instance_id, reason=body.reason,
        idempotency_key=body.idempotency_key)


@router.post("/events/{event_id}/autonomous-tasks")
def create_autonomous_task_from_event(
    event_id: str,
    body: AutonomousTaskFromEventCreate,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.create_autonomous_task_from_event(
        service, actor, event_id, **body.model_dump())


@router.post("/projects/{project_id}/unowned/sweep")
def sweep_unowned_escalations(
    project_id: str,
    body: UnownedSweepRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return autonomy.sweep_unowned_escalations(
        service, actor, project_id, now=body.now, limit=body.limit,
        idempotency_key=body.idempotency_key)


@router.post("/projects/{project_id}/watchdog/cycles")
def run_watchdog_cycle(
    project_id: str,
    body: WatchdogCycleRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return watchdog.run_watchdog_cycle(
        service, actor, project_id, now=body.now,
        max_findings=body.max_findings, dry_run=body.dry_run,
        idempotency_key=body.idempotency_key)


@router.get("/projects/{project_id}/watchdog/findings")
def list_watchdog_findings(
    project_id: str,
    status: str | None = None,
    finding_kind: str | None = None,
    limit: int = 50,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return watchdog.list_watchdog_findings(
        service, actor, project_id, status=status,
        finding_kind=finding_kind, limit=limit)


@router.get("/watchdog/findings/{finding_id}")
def get_watchdog_finding(
    finding_id: str,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return watchdog.get_watchdog_finding(service, actor, finding_id)


@router.post("/watchdog/findings/{finding_id}/recover")
def recover_watchdog_finding(
    finding_id: str,
    body: WatchdogRecoverRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return watchdog.recover_watchdog_finding(
        service, actor, finding_id, action=body.action,
        evidence_ref=body.evidence_ref,
        evidence_sha256=body.evidence_sha256,
        idempotency_key=body.idempotency_key)


@router.post("/side-effects/verify")
def verify_side_effect_state(
    body: SideEffectVerifyRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return watchdog.verify_side_effect_state(
        service, actor, task_id=body.task_id,
        check_kind=body.check_kind, expected_state=body.expected_state,
        observed_state=body.observed_state, verdict=body.verdict,
        evidence_ref=body.evidence_ref,
        evidence_sha256=body.evidence_sha256,
        async_tool_call_id=body.async_tool_call_id,
        agent_instance_id=body.agent_instance_id,
        idempotency_key=body.idempotency_key)


@router.post("/instances/{instance_id}/relay")
def relay_instance(
    instance_id: str,
    body: InstanceRelayRequest,
    actor: ActorContext = Depends(get_actor),
    service: LedgerService = Depends(get_service),
):
    return watchdog.relay_instance(
        service, actor, instance_id,
        target_node_id=body.target_node_id,
        target_daemon_instance_id=body.target_daemon_instance_id,
        handoff_packet=body.handoff_packet,
        idempotency_key=body.idempotency_key)


def create_app(
    db_url: str | None = None,
    *,
    migration_backup_dir: Path | str | None = None,
    migrations_dir: Path | str | None = None,
    adapters: AdapterRegistry | None = None,
    kernel_components: dict | None = None,
    security_flags: dict | None = None,
) -> FastAPI:
    database = Database(
        db_url or os.environ.get("IMPERIAL_DB_URL", "sqlite:///data/control-plane.db")
    )
    migrations = Path(migrations_dir) if migrations_dir is not None else None
    try:
        if database._sqlite_file_path() is not None:
            # 契约 §5.2 第 757 行：持久化文件型 SQLite 必须先经
            # migrate_with_backup 落一致性备份再升级。
            backup_root = _resolve_migration_backup_dir(database, migration_backup_dir)
            migration_report = database.migrate_with_backup(
                backup_dir=backup_root, migrations_dir=migrations
            )
        else:
            migration_report = None
            database.migrate(migrations_dir=migrations)
        if adapters is not None:
            validate_adapter_registry(adapters)
    except (MigrationFailureError, RuntimeError):
        # 启动阻断铁律：迁移失败先释放句柄再原样重抛，
        # 严禁继续创建 FastAPI 服务，严禁改写校验和 RuntimeError。
        database.dispose()
        raise
    service = LedgerService(
        database,
        offline_seconds=float(os.environ.get("IMPERIAL_WORKER_OFFLINE_SECONDS", "15")),
        lease_ttl_seconds=int(os.environ.get("IMPERIAL_LEASE_TTL_SECONDS", "60")),
    )
    bootstrap_token = os.environ.get("IMPERIAL_BOOTSTRAP_TOKEN")
    if bootstrap_token:
        service.ensure_env_bootstrap(bootstrap_token)
    service.sweep_state()
    registry = (
        adapters if adapters is not None else build_default_adapter_registry(service)
    )
    components = (
        kernel_components
        if kernel_components is not None
        else build_default_kernel_components(database)
    )
    kernel_guard = MandatoryKernelGuard(
        database,
        components=components,
        adapters=registry,
        security_flags=security_flags,
    )
    try:
        kernel_guard.verify_ready()
    except KernelUnavailableError:
        database.dispose()
        raise
    service.bind_runtime(adapters=registry, kernel_guard=kernel_guard)
    app = FastAPI(title="Imperial Control Plane", version="0.2.0")
    app.state = _AdapterGuardedState()
    app.state.database = database
    app.state.service = service
    app.state.router_runtime = RouterRuntimeService(database)
    app.state.events = EventRuntimeService(database)
    app.state.migration_report = migration_report
    app.state.adapters = registry
    app.state.kernel_guard = kernel_guard
    app.include_router(router)

    @app.get("/health")
    def health():
        result = service.health()
        result["bootstrapped"] = service.has_governor()
        return result

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(os.path.join(WEB_DIR, "index.html"))

    app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

    @app.exception_handler(DomainError)
    async def domain_error(_request: Request, exc: DomainError):
        payload = {"code": exc.code, "message": exc.message}
        if getattr(exc, "details", None):
            payload["details"] = exc.details
        return JSONResponse(status_code=exc.status_code, content={"error": payload})

    @app.exception_handler(KernelUnavailableError)
    async def kernel_unavailable(_request: Request, exc: KernelUnavailableError):
        status_code = (
            403
            if exc.code == "security_invariant_bypass_forbidden"
            else 503
        )
        return JSONResponse(
            status_code=status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "component": exc.component,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_error", "message": "invalid request payload"}},
        )

    @app.exception_handler(IntegrityError)
    async def integrity_error(_request: Request, _exc: IntegrityError):
        return JSONResponse(
            status_code=409,
            content={"error": {"code": "conflict", "message": "database constraint conflict"}},
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_request: Request, _exc: SQLAlchemyError):
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "internal database error"}},
        )

    return app
