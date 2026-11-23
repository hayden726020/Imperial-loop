from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class BootstrapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="supreme-governor", min_length=1)


class ActorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    actor_type: str = Field(min_length=1)


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    description: str = ""


class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    kind: str = Field(pattern="^(human|agent|system)$")
    role: str = Field(min_length=1)


class ProjectMemberCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor_id: str = Field(min_length=1)
    project_role: str = Field(min_length=1)


class WorkerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    resource_limits: dict = Field(default_factory=dict)
    owner_actor_id: str | None = None


class WorkerInstanceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: str = Field(min_length=1)
    boot_id: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    resource_limits: dict = Field(default_factory=dict)


class InstanceHeartbeatCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = "online"
    metrics: dict = Field(default_factory=dict)


class LeaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: str = Field(min_length=1)
    worker_instance_id: str = Field(min_length=1)
    revision_id: str = Field(min_length=1)
    ttl_seconds: int | None = Field(default=None, ge=2, le=3600)


class LeaseRenew(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epoch: int = Field(ge=1)
    ttl_seconds: int | None = Field(default=None, ge=2, le=3600)


class LeaseRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epoch: int = Field(ge=1)


class LeaseRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=2)


class HeartbeatCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(min_length=1)
    metrics: dict = Field(default_factory=dict)


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    priority: str = "P2"
    difficulty: str = "D2"
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    created_by: str | None = None


class TaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1)
    goal: str | None = Field(default=None, min_length=1)
    priority: str | None = None
    difficulty: str | None = None
    acceptance_criteria: list[str] | None = None
    constraints: list[str] | None = None


class RevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    created_by: str | None = None


class TransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transition: str = Field(min_length=1)
    expected_lifecycle_status: str = Field(min_length=1)
    expected_version: int = Field(ge=1)
    payload: dict = Field(default_factory=dict)


class AttemptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(min_length=1)
    worker_id: str = Field(min_length=1)
    lease_id: str | None = None


class AttemptTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_status: str = Field(min_length=1)
    status: str = Field(min_length=1)
    evidence: dict = Field(default_factory=dict)


class GitDeliveryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(min_length=1)
    revision_no: int = Field(ge=1)
    attempt_id: str = Field(min_length=1)
    base_sha: str = Field(min_length=1)
    head_sha: str = Field(min_length=1)
    branch_name: str = Field(min_length=1, max_length=200)
    worktree_ref: str = Field(min_length=1, max_length=500)
    changed_files: list[str] = Field(min_length=1, max_length=200)
    diff_summary: str = Field(min_length=1)
    pr_number: int | None = Field(default=None, ge=1)
    pr_url: str | None = Field(default=None, max_length=500)


class MergeRecordCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    delivery_id: str = Field(min_length=1)
    merge_level: Literal["M1", "M2", "M3"]
    target_branch: str = Field(min_length=1, max_length=200)
    expected_base_sha: str = Field(min_length=1)
    head_sha: str = Field(min_length=1)
    merge_sha: str = Field(min_length=1)
    xingbu_review_ref: str = Field(min_length=1)
    xingbu_verdict: str = Field(min_length=1)
    ci_check_summary: str = Field(min_length=1)
    m3_approval_ref: str | None = None


class CabinetReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    report_type: Literal["progress", "blocked", "merged", "delivered"]
    target_channel: Literal["group_chat", "direct_user"]
    summary: str = Field(min_length=1)
    related_object_refs: list[dict] = Field(min_length=1)