from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    description: str = ""


class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    kind: str = Field(pattern="^(human|agent|system)$")
    role: str = Field(min_length=1)


class WorkerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    capabilities: list[str] = Field(default_factory=list)
    resource_limits: dict = Field(default_factory=dict)


class HeartbeatCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(min_length=1)
    metrics: dict = Field(default_factory=dict)


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    priority: str = Field(default="P2")
    difficulty: str = Field(default="D2")
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    created_by: str = Field(min_length=1)


class RevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    created_by: str = Field(min_length=1)


class TransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transition: str = Field(min_length=1)
    expected_lifecycle_status: str = Field(min_length=1)
    expected_version: int = Field(ge=1)
    payload: dict = Field(default_factory=dict)
    actor_id: str | None = None


class AttemptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(min_length=1)
    worker_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    lease_id: str | None = None


class AttemptTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_status: str = Field(min_length=1)
    status: str = Field(min_length=1)
    evidence: dict = Field(default_factory=dict)
    actor_id: str | None = None