from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

EventIdRef = Annotated[str, Field(min_length=5, max_length=200, pattern=r"^EVT-")]
ActorIdRef = Annotated[str, Field(min_length=1, max_length=200)]
ArtifactIdRef = Annotated[str, Field(min_length=1, max_length=200)]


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
    fencing_token: int | None = Field(default=None, ge=1)
    ttl_seconds: int | None = Field(default=None, ge=2, le=3600)


class LeaseRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epoch: int = Field(ge=1)
    fencing_token: int | None = Field(default=None, ge=1)


class LeaseRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=2)


class WorkerQueueEnqueue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    priority: str | None = None


class WorkerQueueClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1)
    ttl_seconds: int | None = Field(default=None, ge=2, le=3600)
    max_candidates: int | None = Field(default=None, ge=1, le=10)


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


class IntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1)
    intent_text: str = ""


class TaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1)
    goal: str | None = Field(default=None, min_length=1)
    priority: str | None = None
    difficulty: str | None = None
    acceptance_criteria: list[str] | None = None
    constraints: list[str] | None = None
    claim_ownership: bool = False
    expected_owner_version: int | None = None


class RevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    title: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    created_by: str | None = None
    claim_ownership: bool = False
    expected_owner_version: int | None = None


class TaskPauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1)


class TaskResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    mandate_id: str = Field(min_length=1)


class TaskCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1)


class TaskCancelTerminatedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    terminated_pids: list[int] = Field(default_factory=list)
    residual_pids: list[int] = Field(default_factory=list)
    irreversible_side_effects: list[dict | str] | None = None


class TaskOwnershipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str = Field(min_length=1)
    expected_owner_version: int = Field(ge=1)
    target_owner_id: str | None = None
    reason: str = ""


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


class CommandEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=2000)
    working_dir: str = Field(min_length=1, max_length=500)
    exit_code: int = Field(ge=0, le=255)
    output_summary: str = Field(min_length=1, max_length=4000)
    env_summary: str = Field(min_length=1, max_length=1000)
    started_at: str = Field(min_length=1)
    finished_at: str = Field(min_length=1)


class AcceptanceReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str = Field(min_length=1)
    revision_no: int = Field(ge=1)
    attempt_id: str = Field(min_length=1)
    base_sha: str = Field(min_length=1)
    head_sha: str = Field(min_length=1)
    branch_name: str = Field(min_length=1, max_length=200)
    verdict: Literal["passed", "failed"]
    commands: list[CommandEvidence] = Field(min_length=1, max_length=50)
    failure_reason: str = Field(default="", max_length=4000)


class MergeGateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    base_sha: str = Field(min_length=1)
    head_sha: str = Field(min_length=1)


class TrustedMergeGateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    base_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    head_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    require_remote_ci: bool = True
    require_branch_protection: bool = True


class RemoteCiEvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    head_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    provider: Literal[
        "github_actions", "gitea_actions", "gitlab_ci", "local_deterministic"
    ]
    run_id: str = Field(min_length=1, max_length=200)
    check_name: str = Field(min_length=1, max_length=200)
    conclusion: Literal["success", "failure", "neutral", "cancelled", "skipped"]
    exit_code: int | None = Field(default=None, ge=0, le=255)
    pr_number: int | None = Field(default=None, ge=1)
    evidence_url: str = Field(min_length=1, max_length=1000)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class BranchProtectionEvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["github", "gitea", "gitlab"]
    repo_ref: str = Field(min_length=1, max_length=200)
    branch: str = Field(min_length=1, max_length=200)
    protected: bool
    required_checks: list[str] = Field(default_factory=list, max_length=64)
    ruleset_ref: str | None = Field(default=None, max_length=500)
    http_status: int | None = Field(default=None, ge=100, le=599)
    verdict: Literal["protected", "unprotected", "unverifiable", "blocked"]
    evidence_ref: str = Field(min_length=1, max_length=1000)
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ChannelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    channel_type: Literal["cli", "api"]
    provider: str = Field(min_length=1, max_length=100)
    model_tier: Literal["D1", "D2", "D3", "D4"]
    license_mode: Literal["free_local", "owner_subscription", "api_metered", "unknown"]
    quota_status: Literal["available", "low", "exhausted", "unknown"]
    remaining_units: int | None = Field(default=None, ge=0)
    owner_approved: bool = False
    status: Literal["active", "disabled"] = "active"


class ChannelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=100)
    license_mode: Literal[
        "free_local", "owner_subscription", "api_metered", "unknown"
    ] | None = None
    quota_status: Literal["available", "low", "exhausted", "unknown"] | None = None
    remaining_units: int | None = Field(default=None, ge=0)
    owner_approved: bool | None = None
    status: Literal["active", "disabled"] | None = None


class AdmissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)


class SubPrdCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    core_ids: list[str] = Field(min_length=1, max_length=15)
    goal: str = Field(min_length=1)
    non_goals: list[str] = Field(min_length=1, max_length=50)
    inherited_constraints: list[str] = Field(min_length=1, max_length=50)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=50)
    doc_path: str = Field(min_length=1, max_length=500)
    doc_sha256: str = Field(min_length=1, max_length=64)


class DispatchGateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    worker_id: str | None = None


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
    fencing_token: int | None = Field(default=None, ge=1)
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
    require_remote_evidence: bool = False


class CabinetReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    report_type: Literal["progress", "blocked", "merged", "delivered"]
    target_channel: Literal["group_chat", "direct_user"]
    summary: str = Field(min_length=1)
    related_object_refs: list[dict] = Field(min_length=1)


class ModuleRuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    module_key: str = Field(min_length=2, max_length=64)
    path_prefixes: list[str] = Field(min_length=1, max_length=64)
    required_ci_checks: list[str] = Field(min_length=1, max_length=64)
    required_review_layers: list[
        Literal["security", "architecture", "regression"]
    ] = Field(default_factory=list)
    min_merge_tier: Literal["M1", "M2", "M3"] = "M1"


class ModuleRuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    module_key: str | None = Field(default=None, min_length=2, max_length=64)
    path_prefixes: list[str] | None = Field(
        default=None, min_length=1, max_length=64
    )
    required_ci_checks: list[str] | None = Field(
        default=None, min_length=1, max_length=64
    )
    required_review_layers: list[
        Literal["security", "architecture", "regression"]
    ] | None = None
    min_merge_tier: Literal["M1", "M2", "M3"] | None = None


class CiCheckRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    head_sha: str = Field(min_length=40, max_length=40)
    check_name: str = Field(min_length=1, max_length=64)
    status: Literal["pending", "passed", "failed"]
    exit_code: int | None = Field(default=None, ge=0, le=255)
    evidence_sha256: str = Field(min_length=64, max_length=64)
    run_ref: str = Field(min_length=1, max_length=200)


class LayerReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layer: Literal["functional", "security", "architecture", "regression"]
    verdict: Literal["passed", "failed"]
    head_sha: str = Field(min_length=40, max_length=40)
    evidence_sha256: str = Field(min_length=64, max_length=64)
    failure_reason: str = Field(default="", max_length=4000)


class M3ApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision_no: int = Field(ge=1)
    delivery_id: str = Field(min_length=1)
    head_sha: str = Field(min_length=40, max_length=40)
    approval_ref: str = Field(min_length=1, max_length=500)


class BugReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    module_key: str = Field(min_length=2, max_length=64)
    symptom: str = Field(min_length=8, max_length=4000)
    error_signature: str = Field(default="", max_length=4000)
    target_env: str = Field(min_length=1, max_length=200)
    task_id: str | None = None
    dedup_key: str = Field(default="", max_length=200)


class BugFixTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    priority: str | None = None
    difficulty: str | None = None
    target_env: str | None = Field(default=None, min_length=1, max_length=200)
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class BugRetestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fix_task_id: str = Field(min_length=1)
    delivery_id: str | None = None
    verified_head_sha: str = Field(min_length=40, max_length=40)
    target_env: str = Field(min_length=1, max_length=200)
    verdict: Literal["passed", "failed"]
    evidence_ref: str = Field(min_length=1, max_length=500)
    evidence_sha256: str = Field(min_length=64, max_length=64)
    failure_reason: str = Field(default="", max_length=4000)


class BugTargetReleaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    fix_task_id: str = Field(min_length=1)
    delivery_id: str = Field(min_length=1)
    version_tag: str = Field(min_length=1, max_length=200)
    release_build_id: str | None = None
    verified_head_sha: str = Field(
        min_length=40, max_length=40, pattern=r"^[0-9a-f]{40}$"
    )
    target_env: str = Field(min_length=1, max_length=200)


class SkillSecurityReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_level: Literal["S1", "S2", "S3"]
    verdict: Literal["passed", "failed"]
    skill_version_no: int = Field(ge=1)
    findings: list = Field(default_factory=list, max_length=100)
    evidence_ref: str = Field(min_length=1, max_length=1000)
    evidence_sha256: str = Field(
        min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"
    )
    idempotency_key: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _failed_requires_findings(self):
        if self.verdict == "failed" and not self.findings:
            raise ValueError("failed review requires findings")
        return self


class ToolRegistryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_key: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=1, max_length=200)
    tool_kind: Literal["tool", "mcp"]
    provider: str = Field(min_length=1, max_length=100)
    risk_level: Literal["low", "medium", "high"]
    credential_ref: str = Field(min_length=1, max_length=200)
    scopes: list[str] = Field(default_factory=list, max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=200)


class ToolApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=200)


class ToolStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["disabled", "revoked"]
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _validate_reason(self):
        reason = (self.reason or "").strip()
        if reason and not 8 <= len(reason) <= 2000:
            raise ValueError("reason must be 8-2000 characters")
        if self.status == "revoked" and not 8 <= len(reason) <= 2000:
            raise ValueError("revoked status requires an 8-2000 character reason")
        return self


class ToolAuthorizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_id: str = Field(min_length=1)
    mandate_id: str = Field(min_length=1)
    agent_instance_id: str | None = Field(default=None, min_length=1)
    session_id: str | None = Field(default=None, min_length=1)
    action: str = Field(min_length=2, max_length=64)
    scope: dict = Field(default_factory=dict)
    expires_at: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=200)


class ToolAuthorizationRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=8, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _validate_reason(self):
        if not self.reason.strip():
            raise ValueError("reason must not be blank")
        return self


class ToolInvokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_key: str = Field(min_length=2, max_length=64)
    action: str = Field(min_length=2, max_length=64)
    arguments: dict = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=200)


class BugCloseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    fix_task_id: str = Field(min_length=1)
    retest_id: str = Field(min_length=1)
    target_env: str = Field(min_length=1, max_length=200)


class BugReopenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=8, max_length=2000)


class ReleaseBuildCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_tag: str = Field(min_length=1, max_length=200)
    git_commit_sha: str = Field(min_length=40, max_length=40)
    merge_record_id: str | None = None
    artifact_uri: str = Field(min_length=1, max_length=500)
    artifact_sha256: str = Field(min_length=64, max_length=64)
    signature_ref: str = Field(min_length=1, max_length=500)
    signature_status: Literal["unverified", "verified", "revoked"]
    platform_compat: dict


class BuildVerifyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["verified", "failed"]
    signature_ref: str | None = Field(default=None, max_length=500)


class BuildRevokeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=8, max_length=2000)


class ReleaseApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    build_id: str = Field(min_length=1)
    artifact_sha256: str = Field(min_length=64, max_length=64)
    target_env: Literal["production"] = "production"
    approval_ref: str = Field(min_length=1, max_length=500)


class ReleaseDeployCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    build_id: str = Field(min_length=1)
    target_env: Literal["dev", "staging", "preprod", "production"]
    release_level: Literal["R0", "R1", "R2", "R3"]
    deployment_ref: str = Field(min_length=1, max_length=500)


class ReleaseRollbackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_build_id: str = Field(min_length=1)
    target_env: Literal["dev", "staging", "preprod", "production"]
    rollback_reason: str = Field(min_length=8, max_length=2000)
    rollback_ref: str = Field(min_length=1, max_length=500)


DepartmentKey = Literal[
    "cabinet",
    "grand_council",
    "personnel",
    "revenue",
    "war",
    "works",
    "justice",
    "foreign",
    "rites",
]
ModelTier = Literal["D1", "D2", "D3", "D4"]


class OrgDepartmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_key: DepartmentKey
    display_name: str = Field(min_length=1, max_length=100)
    max_active_agents: int = Field(ge=0)
    allowed_tiers: list[ModelTier] = Field(min_length=1)


class OrgDepartmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    max_active_agents: int | None = Field(default=None, ge=0)
    allowed_tiers: list[ModelTier] | None = Field(default=None, min_length=1)
    status: Literal["active", "disabled"] | None = None
    expected_version: int = Field(ge=1)


class OrgRosterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_id: str = Field(min_length=1)
    agent_identity_id: str = Field(min_length=1)
    position_key: str = Field(min_length=2, max_length=64)
    capability_tier: Literal["T1", "T2", "T3", "T4"] = "T1"
    instance_id: str | None = Field(default=None, max_length=200)


class OrgCertifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["certify", "suspend", "revoke"]
    reason: str = Field(default="", max_length=2000)


class AccountPoolCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_key: str = Field(min_length=2, max_length=64)
    provider: str = Field(min_length=1, max_length=100)
    billing_mode: Literal["subscription", "api"]
    credential_ref: str = Field(min_length=1, max_length=200)
    allowed_tiers: list[ModelTier] = Field(min_length=1)


class AccountPoolDecide(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["approve", "reject", "revoke"]
    reason: str = Field(default="", max_length=2000)


class QuotaPolicyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_key: DepartmentKey | None = None
    daily_limit_units: int = Field(ge=0)
    monthly_limit_units: int = Field(ge=0)
    warn_ratio_pct: int = Field(default=80, ge=1, le=100)
    allowed_tiers: list[ModelTier] = Field(min_length=1)


class QuotaPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_limit_units: int | None = Field(default=None, ge=0)
    monthly_limit_units: int | None = Field(default=None, ge=0)
    warn_ratio_pct: int | None = Field(default=None, ge=1, le=100)
    allowed_tiers: list[ModelTier] | None = Field(default=None, min_length=1)
    status: Literal["active", "disabled"] | None = None
    expected_version: int = Field(ge=1)


class GovernanceEvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_key: DepartmentKey | None = None
    agent_roster_id: str | None = Field(default=None, max_length=200)
    account_entry_id: str | None = Field(default=None, max_length=200)
    model_tier: ModelTier
    estimated_units: int = Field(ge=1)


class QuotaUsageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    department_key: DepartmentKey | None = None
    policy_id: str = Field(min_length=1)
    agent_roster_id: str | None = Field(default=None, max_length=200)
    account_entry_id: str | None = Field(default=None, max_length=200)
    model_tier: ModelTier
    units: int = Field(ge=1)
    usage_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class QuotaReportQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: Literal["daily", "monthly"]
    department_key: DepartmentKey | None = None


KnowledgeCategory = Literal[
    "project_knowledge",
    "engineering_standard",
    "lesson",
    "skill_note",
]
KnowledgeStatus = Literal["draft", "pending", "approved", "deprecated", "revoked"]
SkillStatus = Literal[
    "draft", "pending", "approved", "active", "rejected", "deprecated", "revoked"
]


class KnowledgeEntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    knowledge_key: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    body: str = Field(default="", max_length=20000)
    category: KnowledgeCategory


class KnowledgeEntryVersionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    body: str = Field(default="", max_length=20000)
    change_reason: str = Field(min_length=8, max_length=2000)
    expected_version: int = Field(ge=1)


class KnowledgeSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(min_length=1, max_length=32)
    expected_version: int = Field(ge=1)


class KnowledgeReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(min_length=1, max_length=32)
    reason: str = Field(default="", max_length=2000)
    expected_version: int = Field(ge=1)


class KnowledgeSearchQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str | None = Field(default=None, max_length=200)
    category: KnowledgeCategory | None = None
    status: KnowledgeStatus | None = None
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class KnowledgeRefCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_type: Literal["knowledge", "skill"]
    source_id: str = Field(min_length=1)
    source_version_no: int = Field(ge=1)
    ref_type: Literal["task", "bug_case", "release", "knowledge", "skill"]
    ref_id: str = Field(min_length=1)
    reason: str = Field(default="", max_length=2000)


class SkillCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill_key: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    instruction: str = Field(min_length=1, max_length=20000)
    risk_level: Literal["low", "medium", "high"]


class SkillVersionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instruction: str = Field(min_length=1, max_length=20000)
    risk_level: Literal["low", "medium", "high"]
    change_reason: str = Field(min_length=8, max_length=2000)
    expected_version: int = Field(ge=1)


class SkillSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(min_length=1, max_length=32)
    expected_version: int = Field(ge=1)


class SkillReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(min_length=1, max_length=32)
    reason: str = Field(default="", max_length=2000)
    expected_version: int = Field(ge=1)


class WorkbenchConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    visibility_scope: str = Field(pattern="^(project_internal|personal_private)$")
    idempotency_key: str | None = Field(default=None, max_length=200)


class WorkbenchConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=200)
    pinned: bool | None = Field(default=None, strict=True)
    archived: bool | None = Field(default=None, strict=True)
    expected_version: int = Field(ge=1, strict=True)
    idempotency_key: str | None = Field(default=None, max_length=200)


class TeamChannelCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel_key: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$")
    display_name: str = Field(min_length=1, max_length=100)
    idempotency_key: str | None = Field(default=None, max_length=200)


class TeamChannelUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    status: str | None = Field(default=None, pattern="^(active|archived)$")
    expected_version: int = Field(ge=1, strict=True)
    idempotency_key: str | None = Field(default=None, max_length=200)


class ChannelMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=20000)
    reference_event_ids: list[EventIdRef] = Field(default_factory=list, max_length=20)
    mention_actor_ids: list[ActorIdRef] = Field(default_factory=list, max_length=20)
    attachment_artifact_ids: list[ArtifactIdRef] = Field(
        default_factory=list, max_length=10)
    task_id: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=200)


class CabinetMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=20000)
    reference_event_ids: list[EventIdRef] = Field(default_factory=list, max_length=20)
    mention_actor_ids: list[ActorIdRef] = Field(default_factory=list, max_length=20)
    attachment_artifact_ids: list[ArtifactIdRef] = Field(
        default_factory=list, max_length=10)
    task_id: str | None = Field(default=None, max_length=200)
    cabinet_report_ref: str | None = Field(default=None, min_length=1, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=200)


class NotificationActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, strict=True)
    idempotency_key: str | None = Field(default=None, max_length=200)


class ReadCursorAdvanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    last_read_seq: int = Field(ge=0, strict=True)
    expected_version: int | None = Field(default=None, ge=1, strict=True)


class RouterMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_ref: str = Field()
    visibility_scope: str = Field()
    event_type: str = Field()
    payload_ref: str = Field()
    payload_sha256: str = Field()
    idempotency_key: str | None = Field(default=None, max_length=200)
    task_id: str | None = Field(default=None, max_length=200)
    references: list = Field(default_factory=list)
    thread_id: str | None = Field(default=None, max_length=200)


class EventThreadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_key: str = Field(min_length=1, max_length=200)
    thread_kind: str = Field(min_length=1, max_length=32)
    visibility_scope: str = Field(min_length=1, max_length=64)


class EventLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=200)


class EventSubscriptionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subscriber_actor_id: str = Field(min_length=1, max_length=200)
    mandate_id: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=200)


class EventReferenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_object_type: str = Field(min_length=1, max_length=32)
    source_object_id: str = Field(min_length=1, max_length=200)
    target_object_type: str = Field(min_length=1, max_length=32)
    target_object_id: str = Field(min_length=1, max_length=200)
    relation: str = Field(min_length=1, max_length=32)
    idempotency_key: str | None = Field(default=None, max_length=200)


class EventDeliveryClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_batch: int = Field(default=10, ge=1, le=100)
    lease_seconds: int = Field(default=60, ge=1)


class EventDeliveryAck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fencing_token: int = Field(ge=1)
    expected_version: int | None = None


class EventDeliveryFail(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fencing_token: int = Field(ge=1)
    error_code: str = Field(min_length=1, max_length=200)
    retryable: bool = True
    expected_version: int | None = None
    blocked: bool = False


class EventDeliveryDecline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fencing_token: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int | None = None


class AsyncToolStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=200)
    request_ref: str = Field(min_length=1, max_length=500)
    request_sha256: str = Field(min_length=64, max_length=64)
    task_id: str | None = Field(default=None, max_length=200)
    agent_instance_id: str | None = Field(default=None, max_length=200)
    session_id: str | None = Field(default=None, max_length=200)


class AsyncToolComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fencing_token: int = Field(ge=1)
    result_ref: str = Field(min_length=1, max_length=500)
    result_sha256: str = Field(min_length=64, max_length=64)
    expected_version: int | None = Field(default=None, ge=1)


class AsyncToolCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)


class ContextAssessmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision_id: str | None = Field(default=None, min_length=1, max_length=200)
    scope: int | None = Field(default=None, ge=0, le=3)
    dependency: int | None = Field(default=None, ge=0, le=3)
    clarity: int | None = Field(default=None, ge=0, le=3)
    verification: int | None = Field(default=None, ge=0, le=3)
    evidence_complete: bool = True
    policy_version: str = Field(min_length=1, max_length=200)


class SessionBudgetConfigUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    difficulty: Literal["D1", "D2", "D3", "D4"]
    context_capacity_tokens: int = Field(ge=1024, le=2097152)
    output_reserve_tokens: int = Field(ge=0)
    soft_compress_ratio: int = Field(ge=1, le=99)
    hard_rotate_ratio: int = Field(ge=1, le=100)
    policy_version: str = Field(min_length=1, max_length=200)


class MemoryArtifactCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str | None = Field(default=None, min_length=1, max_length=200)
    session_id: str | None = Field(default=None, min_length=1, max_length=200)
    event_id: str | None = Field(default=None, min_length=1, max_length=200)
    artifact_kind: Literal[
        "raw", "spill", "checkpoint", "handoff", "recall_view",
        "knowledge_candidate",
    ]
    storage_ref: str = Field(min_length=1, max_length=500)
    storage_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_size: int = Field(ge=0)
    token_estimate: int | None = Field(default=None, ge=0)
    measurement_kind: Literal["actual", "estimated", "unknown"]
    visibility_scope: Literal[
        "project_internal", "channel_public", "personal_private",
        "restricted_test",
    ]
    retention_class: Literal[
        "ephemeral", "session", "task", "project", "permanent",
    ]
    ttl_at: str | None = Field(default=None, min_length=1, max_length=200)
    inline_budget_bytes: int | None = Field(default=None, ge=1, le=2097152)


class MemoryArtifactSpill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    storage_ref: str = Field(min_length=1, max_length=500)
    storage_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class MemoryReferenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_object_type: Literal[
        "memory_artifact", "event", "thread", "task", "revision",
        "agent_instance", "agent_session", "async_tool", "delivery", "evidence",
        "audit", "git_delivery", "knowledge_entry", "skill",
    ]
    target_object_id: str = Field(min_length=1, max_length=200)
    relation: Literal[
        "derived_from", "recall", "checkpoint", "handoff",
        "knowledge_candidate", "correlation",
    ]


class MemoryRecallQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor_object_type: Literal[
        "memory_artifact", "event", "thread", "task", "revision",
        "agent_instance", "agent_session", "async_tool", "delivery", "evidence",
        "audit", "git_delivery", "knowledge_entry", "skill",
    ]
    anchor_object_id: str = Field(min_length=1, max_length=200)
    task_id: str | None = Field(default=None, min_length=1, max_length=200)
    session_id: str | None = Field(default=None, min_length=1, max_length=200)
    max_hops: int = 2
    max_artifacts: int = 16
    max_bytes: int = 65536


class ContextUsageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    used_tokens: int | None = Field(default=None, ge=0)
    measurement_kind: Literal["actual", "estimated", "unknown"]
    conservative_upper_bound_tokens: int | None = Field(default=None, ge=0)
    expected_version: int | None = Field(default=None, ge=1)


class SessionCheckpointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checkpoint_ref: str = Field(min_length=1, max_length=500)
    checkpoint_sha256: str = Field(pattern="^[0-9a-f]{64}$")


class SessionRotate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    handoff_packet: dict


class SessionHandoffRecover(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_session_id: str | None = Field(
        default=None, min_length=1, max_length=200)


class DelegationSpawnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str = Field(min_length=1, max_length=200)
    node_id: str = Field(min_length=1, max_length=200)
    daemon_instance_id: str = Field(min_length=1, max_length=200)
    task_id: str = Field(min_length=1, max_length=200)
    revision_id: str = Field(min_length=1, max_length=200)
    requested_actions: list[str] = Field(default_factory=list)
    requested_tools: list[str] = Field(default_factory=list)
    requested_executors: list[str] = Field(default_factory=list)
    requested_path_prefixes: list[str] = Field(default_factory=list)
    requested_budget: dict[str, int] = Field(default_factory=dict)
    max_merge_risk: Literal["M0", "M1", "M2", "M3"]
    max_release_risk: Literal["R0", "R1", "R2"]
    required_capabilities: list[str] = Field(default_factory=list)
    executor_kind: str = Field(min_length=1, max_length=100)
    model_id: str = Field(min_length=1, max_length=200)
    env_fingerprint: str = Field(min_length=1, max_length=500)
    max_depth: int | None = Field(default=None, ge=1, le=8)
    idempotency_key: str = Field(min_length=1, max_length=200)


class NodeSharePauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=1, max_length=200)


class NodeShareResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=1, max_length=200)


class NodeDrainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    drain_timeout_seconds: int = Field(ge=1, le=86400)
    idempotency_key: str = Field(min_length=1, max_length=200)


class NodeResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=1, max_length=200)


class InstanceDrainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
    idempotency_key: str = Field(min_length=1, max_length=200)


class AutonomousTaskFromEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=500)
    goal: str = Field(min_length=1, max_length=2000)
    priority_band: Literal["urgent", "normal", "background"]
    difficulty: Literal["D1", "D2", "D3", "D4"]
    target_profile_id: str = Field(min_length=1, max_length=200)
    requested_actions: list[str] = Field(default_factory=list)
    requested_tools: list[str] = Field(default_factory=list)
    requested_executors: list[str] = Field(default_factory=list)
    requested_path_prefixes: list[str] = Field(default_factory=list)
    requested_budget: dict[str, int] = Field(default_factory=dict)
    acceptance_criteria: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    initiator_id: str | None = None
    requested_merge_risk: Literal["M0", "M1", "M2", "M3"] | None = None
    requested_release_risk: Literal["R0", "R1", "R2"] | None = None
    pool_id: str | None = None
    idempotency_key: str = Field(min_length=1, max_length=200)


class UnownedSweepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    now: str | None = None
    limit: int = Field(default=50, ge=1, le=200)
    idempotency_key: str = Field(min_length=1, max_length=200)


class WatchdogCycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    now: str | None = None
    max_findings: int = Field(default=50, ge=1, le=200)
    dry_run: bool = False
    idempotency_key: str = Field(min_length=1, max_length=200)


class SideEffectVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1, max_length=200)
    check_kind: Literal["process_terminated", "remote_state", "ledger_consistency"]
    expected_state: str = Field(min_length=1, max_length=2000)
    observed_state: str = Field(min_length=1, max_length=2000)
    verdict: Literal["safe_to_retry", "already_applied", "unsafe", "unknown"]
    evidence_ref: str = Field(min_length=1, max_length=500)
    evidence_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    async_tool_call_id: str | None = None
    agent_instance_id: str | None = None
    idempotency_key: str = Field(min_length=1, max_length=200)


class WatchdogRecoverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["retry", "stop", "relay", "block"]
    evidence_ref: str = Field(min_length=1, max_length=500)
    evidence_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=1, max_length=200)


class InstanceRelayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_node_id: str = Field(min_length=1, max_length=200)
    target_daemon_instance_id: str = Field(min_length=1, max_length=200)
    handoff_packet: dict
    idempotency_key: str = Field(min_length=1, max_length=200)


class TaskLinkCreate(BaseModel):
    """P7-S4 任务边创建（冻结契约 §3.4）。"""

    model_config = ConfigDict(extra="forbid")
    child_task_id: str = Field(min_length=1, max_length=128)
    link_kind: Literal["subtask", "dependency", "follow_up", "rework"]
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("child_task_id")
    @classmethod
    def _child_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("idempotency_key")
    @classmethod
    def _idempotency_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class TaskGraphQuery(BaseModel):
    """P7-S4 任务图查询参数（冻结契约 §3.4）。"""

    model_config = ConfigDict(extra="forbid")
    max_depth: StrictInt = Field(default=4, ge=1, le=8)
    include_references: StrictBool = True


class TaskBoardQuery(BaseModel):
    """P7-S4 任务中台查询参数（冻结契约 §3.4）。"""

    model_config = ConfigDict(extra="forbid")
    member_id: str | None = Field(default=None, max_length=128)
    profile_id: str | None = Field(default=None, max_length=128)
    priority: str | None = Field(default=None, max_length=32)
    status: str | None = Field(default=None, max_length=64)
    time_from: str | None = None
    time_to: str | None = None
    limit: StrictInt = Field(default=50, ge=1, le=200)
    offset: StrictInt = Field(default=0, ge=0)


class BugCenterQuery(BaseModel):
    """P7-S5 Bug 中心查询参数（冻结契约 §3.4，extra=forbid）。"""

    model_config = ConfigDict(extra="forbid")
    status: str | None = Field(default=None, max_length=64)
    module_key: str | None = Field(default=None, max_length=64)
    target_env: str | None = Field(default=None, max_length=200)
    reporter_actor_id: str | None = Field(default=None, max_length=128)
    limit: StrictInt = Field(default=50, ge=1, le=200)
    offset: StrictInt = Field(default=0, ge=0)


class GlobalSearchQuery(BaseModel):
    """P7-S7 全局搜索查询参数（冻结契约 §3.4，extra=forbid）。"""

    model_config = ConfigDict(extra="forbid")
    q: str = Field(min_length=1, max_length=200)
    kinds: list[str] | None = None
    limit: StrictInt = Field(default=20, ge=1, le=100)


class DiagnosticsExportQuery(BaseModel):
    """P7-S7 脱敏诊断导出查询参数（冻结契约 §3.4，extra=forbid）。

    ``from`` / ``to`` 为 Python 保留字，故字段名用 ``time_from`` / ``time_to``
    并以 alias 绑定；服务层再做一次枚举、时间窗方向与 limit 校验。
    """

    model_config = ConfigDict(extra="forbid")
    sections: list[str] | None = None
    time_from: str | None = Field(default=None, alias="from")
    time_to: str | None = Field(default=None, alias="to")
    limit: StrictInt = Field(default=500, ge=1, le=5000)
    export_format: Literal["json", "zip"] = "json"
