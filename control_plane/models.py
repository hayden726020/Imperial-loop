from sqlalchemy import (
    JSON,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String, default="", nullable=False)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class AgentIdentity(Base):
    __tablename__ = "agent_identities"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    actor_type: Mapped[str] = mapped_column(
        String, default="agent_service", nullable=False
    )
    token_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


ActorIdentity = AgentIdentity


class ProjectMembership(Base):
    __tablename__ = "project_memberships"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), primary_key=True)
    project_role: Mapped[str] = mapped_column(String, nullable=False)
    granted_by: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class Worker(Base):
    __tablename__ = "workers"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String, default="offline", nullable=False)
    capabilities: Mapped[list] = mapped_column("capabilities_json", JSON, default=list, nullable=False)
    resource_limits: Mapped[dict] = mapped_column(
        "resource_limits_json", JSON, default=dict, nullable=False
    )
    owner_actor_id: Mapped[str | None] = mapped_column(String, nullable=True)
    registered_at: Mapped[str] = mapped_column(String, nullable=False)
    last_seen_at: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class WorkerInstance(Base):
    __tablename__ = "worker_instances"

    instance_id: Mapped[str] = mapped_column(String, primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False)
    boot_id: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="starting", nullable=False)
    capabilities: Mapped[list] = mapped_column("capabilities_json", JSON, default=list, nullable=False)
    resource_limits: Mapped[dict] = mapped_column(
        "resource_limits_json", JSON, default=dict, nullable=False
    )
    last_metrics: Mapped[dict] = mapped_column("last_metrics_json", JSON, default=dict, nullable=False)
    started_at: Mapped[str] = mapped_column(String, nullable=False)
    last_heartbeat_at: Mapped[str | None] = mapped_column(String, nullable=True)
    stopped_at: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False)
    instance_id: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    metrics: Mapped[dict] = mapped_column("metrics_json", JSON, default=dict, nullable=False)
    beat_at: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    goal: Mapped[str] = mapped_column(String, nullable=False)
    priority: Mapped[str] = mapped_column(String, nullable=False)
    difficulty: Mapped[str] = mapped_column(String, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String, default="draft", nullable=False)
    execution_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    test_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    merge_status: Mapped[str] = mapped_column(String, default="not_applicable", nullable=False)
    build_status: Mapped[str] = mapped_column(String, default="not_applicable", nullable=False)
    release_status: Mapped[str] = mapped_column(String, default="not_applicable", nullable=False)
    acceptance_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    created_by: Mapped[str | None] = mapped_column(String, nullable=True)
    owner_actor_id: Mapped[str | None] = mapped_column(String, nullable=True)
    paused_from_status: Mapped[str | None] = mapped_column(String, nullable=True)
    pause_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    cancellation_state: Mapped[str] = mapped_column(
        String, default="none", nullable=False
    )
    cancel_requested_at: Mapped[str | None] = mapped_column(String, nullable=True)
    cancel_terminated_at: Mapped[str | None] = mapped_column(String, nullable=True)
    cancel_side_effects_json: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    priority_band: Mapped[str] = mapped_column(
        String, default="normal", nullable=False
    )
    target_merge_risk: Mapped[str] = mapped_column(
        String, default="M1", nullable=False
    )
    target_release_risk: Mapped[str] = mapped_column(
        String, default="R0", nullable=False
    )
    initiator_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    current_owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    origin_type: Mapped[str] = mapped_column(
        String, default="human", nullable=False
    )
    origin_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    owner_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    current_revision_id: Mapped[str | None] = mapped_column(String, nullable=True)
    current_revision_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class TaskRevision(Base):
    __tablename__ = "task_revisions"
    __table_args__ = (UniqueConstraint("task_id", "revision_no"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    goal: Mapped[str] = mapped_column(String, nullable=False)
    constraints: Mapped[list] = mapped_column("constraints_json", JSON, default=list, nullable=False)
    acceptance_criteria: Mapped[list] = mapped_column(
        "acceptance_json", JSON, default=list, nullable=False
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    content_hash: Mapped[str] = mapped_column(String, nullable=False)


class TaskEvent(Base):
    __tablename__ = "task_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    actor_id: Mapped[str] = mapped_column(String, nullable=False)
    payload: Mapped[dict] = mapped_column("payload_json", JSON, default=dict, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ExecutionAttempt(Base):
    __tablename__ = "execution_attempts"
    __table_args__ = (UniqueConstraint("task_id", "attempt_no"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    lease_id: Mapped[str | None] = mapped_column(String, nullable=True)
    worker_instance_id: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_epoch: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fencing_token: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[str | None] = mapped_column(String, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence: Mapped[dict] = mapped_column("evidence_json", JSON, default=dict, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ExecutionLease(Base):
    __tablename__ = "execution_leases"
    __table_args__ = (
        UniqueConstraint("attempt_id"),
        Index(
            "uq_active_lease_per_legacy_daemon",
            "worker_instance_id",
            unique=True,
            sqlite_where=text("status = 'active' AND agent_instance_id IS NULL"),
        ),
        Index(
            "uq_active_lease_per_agent_instance",
            "agent_instance_id",
            unique=True,
            sqlite_where=text("status = 'active' AND agent_instance_id IS NOT NULL"),
        ),
    )

    lease_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id"), nullable=False)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False)
    worker_instance_id: Mapped[str] = mapped_column(
        ForeignKey("worker_instances.instance_id"), nullable=False
    )
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True
    )
    mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=True
    )
    budget_reservation_id: Mapped[str | None] = mapped_column(
        ForeignKey("budget_reservations.id"), nullable=True
    )
    epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    fencing_token: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    acquired_at: Mapped[str] = mapped_column(String, nullable=False)
    renewed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    released_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class LeaseHandoff(Base):
    __tablename__ = "lease_handoffs"
    __table_args__ = (
        UniqueConstraint("task_id", "to_fencing_token"),
        UniqueConstraint("to_lease_id"),
        UniqueConstraint("to_attempt_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    from_lease_id: Mapped[str | None] = mapped_column(String, nullable=True)
    from_attempt_id: Mapped[str | None] = mapped_column(String, nullable=True)
    from_fencing_token: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_lease_id: Mapped[str] = mapped_column(String, nullable=False)
    to_attempt_id: Mapped[str] = mapped_column(String, nullable=False)
    to_fencing_token: Mapped[int] = mapped_column(Integer, nullable=False)
    handoff_reason: Mapped[str] = mapped_column(String, nullable=False)
    handoff_reason_detail: Mapped[str | None] = mapped_column(String, nullable=True)
    reclaimed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    handed_off_at: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(String, nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    audit_id: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    actor_type: Mapped[str] = mapped_column(String, nullable=False)
    actor_id: Mapped[str] = mapped_column(String, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    object_type: Mapped[str] = mapped_column(String, nullable=False)
    object_id: Mapped[str] = mapped_column(String, nullable=False)
    project_id: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict] = mapped_column("payload_json", JSON, default=dict, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    scope: Mapped[str] = mapped_column(String, primary_key=True)
    key: Mapped[str] = mapped_column(String, primary_key=True)
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class AcceptanceReview(Base):
    __tablename__ = "acceptance_reviews"
    __table_args__ = (
        UniqueConstraint("task_id", "revision_id", "attempt_id", "reviewer_actor_id"),
        UniqueConstraint("project_id", "reviewer_actor_id", "task_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id"), nullable=False)
    base_sha: Mapped[str] = mapped_column(String, nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    branch_name: Mapped[str] = mapped_column(String, nullable=False)
    reviewer_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    developer_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    commands: Mapped[list] = mapped_column("commands_json", JSON, default=list, nullable=False)
    failure_reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    rework_round: Mapped[int] = mapped_column(Integer, nullable=False)
    max_rework_rounds: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ExecutionChannel(Base):
    __tablename__ = "execution_channels"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    channel_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    channel_type: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    model_tier: Mapped[str] = mapped_column(String, nullable=False)
    license_mode: Mapped[str] = mapped_column(String, nullable=False)
    quota_status: Mapped[str] = mapped_column(String, nullable=False)
    remaining_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_approved: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    updated_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class AdmissionDecision(Base):
    __tablename__ = "admission_decisions"
    __table_args__ = (
        UniqueConstraint("project_id", "created_by", "task_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    task_difficulty: Mapped[str] = mapped_column(String, nullable=False)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    selected_channel_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_channels.channel_id"), nullable=True
    )
    candidate_channel_ids: Mapped[list] = mapped_column(
        "candidate_channel_ids_json", JSON, default=list, nullable=False
    )
    considered_channel_ids: Mapped[list] = mapped_column(
        "considered_channel_ids_json", JSON, default=list, nullable=False
    )
    reason_code: Mapped[str] = mapped_column(String, nullable=False)
    reason_codes: Mapped[list] = mapped_column(
        "reason_codes_json", JSON, default=list, nullable=False
    )
    selection_rule: Mapped[str] = mapped_column(String, nullable=False)
    decision_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class SubPrdAdmission(Base):
    __tablename__ = "sub_prd_admissions"
    __table_args__ = (
        UniqueConstraint("project_id", "created_by", "task_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    core_ids: Mapped[list] = mapped_column("core_ids_json", JSON, default=list, nullable=False)
    goal: Mapped[str] = mapped_column(String, nullable=False)
    non_goals: Mapped[list] = mapped_column("non_goals_json", JSON, default=list, nullable=False)
    inherited_constraints: Mapped[list] = mapped_column(
        "inherited_constraints_json", JSON, default=list, nullable=False
    )
    acceptance_criteria: Mapped[list] = mapped_column(
        "acceptance_criteria_json", JSON, default=list, nullable=False
    )
    doc_path: Mapped[str] = mapped_column(String, nullable=False)
    doc_sha256: Mapped[str] = mapped_column(String, nullable=False)
    admission_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class GitDelivery(Base):
    __tablename__ = "git_deliveries"
    __table_args__ = (
        UniqueConstraint("project_id", "submitted_by", "task_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id"), nullable=False)
    base_sha: Mapped[str] = mapped_column(String, nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    branch_name: Mapped[str] = mapped_column(String, nullable=False)
    worktree_ref: Mapped[str] = mapped_column(String, nullable=False)
    changed_files: Mapped[list] = mapped_column(
        "changed_files_json", JSON, default=list, nullable=False
    )
    diff_summary: Mapped[str] = mapped_column(String, nullable=False)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pr_url: Mapped[str | None] = mapped_column(String, nullable=True)
    submitted_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    delivery_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class MergeRecord(Base):
    __tablename__ = "merge_records"
    __table_args__ = (
        UniqueConstraint("task_id", "revision_id", "delivery_id"),
        UniqueConstraint("project_id", "merged_by", "task_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_id: Mapped[str] = mapped_column(ForeignKey("git_deliveries.id"), nullable=False)
    merge_level: Mapped[str] = mapped_column(String, nullable=False)
    target_branch: Mapped[str] = mapped_column(String, nullable=False)
    expected_base_sha: Mapped[str] = mapped_column(String, nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    merge_sha: Mapped[str] = mapped_column(String, nullable=False)
    xingbu_review_ref: Mapped[str] = mapped_column(String, nullable=False)
    xingbu_verdict: Mapped[str] = mapped_column(String, nullable=False)
    ci_check_summary: Mapped[str] = mapped_column(String, nullable=False)
    m3_approval_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    merged_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    merge_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class CabinetReport(Base):
    __tablename__ = "cabinet_reports"
    __table_args__ = (
        UniqueConstraint("project_id", "reported_by", "task_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    report_type: Mapped[str] = mapped_column(String, nullable=False)
    target_channel: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[str] = mapped_column(String, nullable=False)
    related_object_refs: Mapped[list] = mapped_column(
        "related_object_refs_json", JSON, default=list, nullable=False
    )
    reported_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    report_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class WorkerPoolQueue(Base):
    __tablename__ = "worker_pool_queue"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[str] = mapped_column(String, nullable=False)
    priority_band: Mapped[str] = mapped_column(
        String, default="normal", nullable=False
    )
    starvation_promoted: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    enqueued_at: Mapped[str] = mapped_column(String, nullable=False)
    claimed_lease_id: Mapped[str | None] = mapped_column(String, nullable=True)
    claimed_by_worker_id: Mapped[str | None] = mapped_column(String, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    requeue_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_requeue_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    last_requeue_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ProjectModuleRule(Base):
    __tablename__ = "project_module_rules"
    __table_args__ = (UniqueConstraint("project_id", "module_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    module_key: Mapped[str] = mapped_column(String, nullable=False)
    path_prefixes: Mapped[list] = mapped_column(
        "path_prefixes_json", JSON, default=list, nullable=False
    )
    required_ci_checks: Mapped[list] = mapped_column(
        "required_ci_checks_json", JSON, default=list, nullable=False
    )
    required_review_layers: Mapped[list] = mapped_column(
        "required_review_layers_json", JSON, default=list, nullable=False
    )
    min_merge_tier: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class DeliveryModuleSnapshot(Base):
    __tablename__ = "delivery_module_snapshots"
    __table_args__ = (UniqueConstraint("delivery_id"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    delivery_id: Mapped[str] = mapped_column(ForeignKey("git_deliveries.id"), nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    matched_modules: Mapped[list] = mapped_column(
        "matched_modules_json", JSON, default=list, nullable=False
    )
    required_ci_checks: Mapped[list] = mapped_column(
        "required_ci_checks_json", JSON, default=list, nullable=False
    )
    required_review_layers: Mapped[list] = mapped_column(
        "required_review_layers_json", JSON, default=list, nullable=False
    )
    min_merge_tier: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class CiCheckResult(Base):
    __tablename__ = "ci_check_results"
    __table_args__ = (UniqueConstraint("delivery_id", "check_name", "head_sha"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    delivery_id: Mapped[str] = mapped_column(ForeignKey("git_deliveries.id"), nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    check_name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    run_ref: Mapped[str] = mapped_column(String, nullable=False)
    recorded_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ReviewLayerResult(Base):
    __tablename__ = "review_layer_results"
    __table_args__ = (UniqueConstraint("review_id", "layer", "reviewer_actor_id"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    review_id: Mapped[str] = mapped_column(ForeignKey("acceptance_reviews.id"), nullable=False)
    layer: Mapped[str] = mapped_column(String, nullable=False)
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    reviewer_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    failure_reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class MergeApproval(Base):
    __tablename__ = "merge_approvals"
    __table_args__ = (
        UniqueConstraint("task_id", "delivery_id", "head_sha", "revision_no"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    delivery_id: Mapped[str] = mapped_column(ForeignKey("git_deliveries.id"), nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    approval_ref: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class BugCase(Base):
    __tablename__ = "bug_cases"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    fingerprint_sha256: Mapped[str] = mapped_column(String, nullable=False)
    module_key: Mapped[str] = mapped_column(String, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String, default="", nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="open", nullable=False)
    report_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    fix_round: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retest_fail_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_fix_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id"), nullable=True
    )
    reopened_from_case_id: Mapped[str | None] = mapped_column(
        ForeignKey("bug_cases.id"), nullable=True
    )
    closed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class BugReport(Base):
    __tablename__ = "bug_reports"
    __table_args__ = (
        UniqueConstraint("project_id", "reporter_actor_id", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    module_key: Mapped[str] = mapped_column(String, nullable=False)
    symptom: Mapped[str] = mapped_column(String, nullable=False)
    error_signature: Mapped[str] = mapped_column(String, default="", nullable=False)
    dedup_key: Mapped[str] = mapped_column(String, default="", nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    fingerprint_sha256: Mapped[str] = mapped_column(String, nullable=False)
    case_id: Mapped[str] = mapped_column(ForeignKey("bug_cases.id"), nullable=False)
    reporter_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class BugCaseFixTask(Base):
    __tablename__ = "bug_case_fix_tasks"
    __table_args__ = (
        UniqueConstraint("bug_case_id", "fix_round"),
        UniqueConstraint("fix_task_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    bug_case_id: Mapped[str] = mapped_column(ForeignKey("bug_cases.id"), nullable=False)
    fix_task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    fix_round: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class BugRetestRecord(Base):
    __tablename__ = "bug_retest_records"
    __table_args__ = (
        UniqueConstraint("project_id", "tester_actor_id", "bug_case_id", "idempotency_key"),
        UniqueConstraint("bug_case_id", "retest_round", "tester_actor_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    bug_case_id: Mapped[str] = mapped_column(ForeignKey("bug_cases.id"), nullable=False)
    fix_task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    retest_round: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_id: Mapped[str | None] = mapped_column(
        ForeignKey("git_deliveries.id"), nullable=True
    )
    verified_head_sha: Mapped[str] = mapped_column(String, nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    evidence_ref: Mapped[str] = mapped_column(String, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    tester_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    failure_reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ReleaseBuild(Base):
    __tablename__ = "release_builds"
    __table_args__ = (UniqueConstraint("project_id", "version_tag"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    version_tag: Mapped[str] = mapped_column(String, nullable=False)
    git_commit_sha: Mapped[str] = mapped_column(String, nullable=False)
    merge_record_id: Mapped[str | None] = mapped_column(
        ForeignKey("merge_records.id"), nullable=True
    )
    artifact_uri: Mapped[str] = mapped_column(String, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String, nullable=False)
    signature_ref: Mapped[str] = mapped_column(String, nullable=False)
    signature_status: Mapped[str] = mapped_column(String, nullable=False)
    platform_compat: Mapped[dict] = mapped_column(
        "platform_compat_json", JSON, default=dict, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="created", nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ReleaseBuildEvent(Base):
    __tablename__ = "release_build_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    build_id: Mapped[str] = mapped_column(ForeignKey("release_builds.id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    from_status: Mapped[str] = mapped_column(String, nullable=False)
    to_status: Mapped[str] = mapped_column(String, nullable=False)
    actor_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ReleaseApproval(Base):
    __tablename__ = "release_approvals"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "build_id", "artifact_sha256", "target_env", "release_level"
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    build_id: Mapped[str] = mapped_column(ForeignKey("release_builds.id"), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String, nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    release_level: Mapped[str] = mapped_column(String, nullable=False)
    approved_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    approval_ref: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ReleaseDeployment(Base):
    __tablename__ = "release_deployments"
    __table_args__ = (UniqueConstraint("project_id", "deployed_by", "idempotency_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    build_id: Mapped[str] = mapped_column(ForeignKey("release_builds.id"), nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    release_level: Mapped[str] = mapped_column(String, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String, nullable=False)
    previous_build_id: Mapped[str | None] = mapped_column(
        ForeignKey("release_builds.id"), nullable=True
    )
    deployed_by: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    deployment_ref: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    deployed_at: Mapped[str] = mapped_column(String, nullable=False)


class ReleaseRollback(Base):
    __tablename__ = "release_rollbacks"
    __table_args__ = (UniqueConstraint("project_id", "rolled_back_by", "idempotency_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    from_build_id: Mapped[str] = mapped_column(ForeignKey("release_builds.id"), nullable=False)
    target_build_id: Mapped[str] = mapped_column(ForeignKey("release_builds.id"), nullable=False)
    rollback_reason: Mapped[str] = mapped_column(String, nullable=False)
    rolled_back_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    rollback_ref: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class EnvironmentActiveRelease(Base):
    __tablename__ = "environment_active_releases"
    __table_args__ = (UniqueConstraint("project_id", "target_env"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    active_build_id: Mapped[str] = mapped_column(
        ForeignKey("release_builds.id"), nullable=False
    )
    active_deployment_id: Mapped[str] = mapped_column(
        ForeignKey("release_deployments.id"), nullable=False
    )
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class OrgDepartment(Base):
    __tablename__ = "org_departments"
    __table_args__ = (UniqueConstraint("project_id", "department_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    department_key: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    max_active_agents: Mapped[int] = mapped_column(Integer, nullable=False)
    allowed_tiers: Mapped[list] = mapped_column(
        "allowed_tiers_json", JSON, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class OrgAgentRoster(Base):
    __tablename__ = "org_agent_rosters"
    __table_args__ = (
        UniqueConstraint("project_id", "department_id", "agent_identity_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    department_id: Mapped[str] = mapped_column(
        ForeignKey("org_departments.id"), nullable=False
    )
    agent_identity_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    instance_id: Mapped[str | None] = mapped_column(String, nullable=True)
    position_key: Mapped[str] = mapped_column(String, nullable=False)
    capability_tier: Mapped[str] = mapped_column(String, default="T1", nullable=False)
    certification_status: Mapped[str] = mapped_column(
        String, default="pending", nullable=False
    )
    certified_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    certified_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class OrgCertificationEvent(Base):
    __tablename__ = "org_certification_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    roster_id: Mapped[str] = mapped_column(
        ForeignKey("org_agent_rosters.id"), nullable=False
    )
    department_id: Mapped[str] = mapped_column(
        ForeignKey("org_departments.id"), nullable=False
    )
    department_key: Mapped[str] = mapped_column(String, nullable=False)
    agent_identity_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    from_status: Mapped[str] = mapped_column(String, nullable=False)
    to_status: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class AccountPoolEntry(Base):
    __tablename__ = "account_pool_entries"
    __table_args__ = (UniqueConstraint("project_id", "account_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    account_key: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    billing_mode: Mapped[str] = mapped_column(String, nullable=False)
    credential_ref: Mapped[str] = mapped_column(String, nullable=False)
    allowed_tiers: Mapped[list] = mapped_column(
        "allowed_tiers_json", JSON, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    decided_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)
    decision_reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class QuotaPolicy(Base):
    __tablename__ = "quota_policies"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    department_key: Mapped[str | None] = mapped_column(String, nullable=True)
    daily_limit_units: Mapped[int] = mapped_column(Integer, nullable=False)
    monthly_limit_units: Mapped[int] = mapped_column(Integer, nullable=False)
    warn_ratio_pct: Mapped[int] = mapped_column(Integer, default=80, nullable=False)
    allowed_tiers: Mapped[list] = mapped_column(
        "allowed_tiers_json", JSON, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class QuotaUsageLedger(Base):
    __tablename__ = "quota_usage_ledger"
    __table_args__ = (
        UniqueConstraint("project_id", "recorded_by", "idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    department_key: Mapped[str | None] = mapped_column(String, nullable=True)
    policy_id: Mapped[str] = mapped_column(
        ForeignKey("quota_policies.id"), nullable=False
    )
    agent_roster_id: Mapped[str | None] = mapped_column(
        ForeignKey("org_agent_rosters.id"), nullable=True
    )
    account_entry_id: Mapped[str | None] = mapped_column(
        ForeignKey("account_pool_entries.id"), nullable=True
    )
    model_tier: Mapped[str] = mapped_column(String, nullable=False)
    units: Mapped[int] = mapped_column(Integer, nullable=False)
    usage_date: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    recorded_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"
    __table_args__ = (UniqueConstraint("project_id", "knowledge_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    knowledge_key: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[str] = mapped_column(String, nullable=False)
    body: Mapped[str] = mapped_column(String, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    visibility_scope: Mapped[str] = mapped_column(
        String, default="project", nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="draft", nullable=False)
    current_version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class KnowledgeEntryVersion(Base):
    __tablename__ = "knowledge_entry_versions"
    __table_args__ = (UniqueConstraint("entry_id", "version_no"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    entry_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_entries.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[str] = mapped_column(String, nullable=False)
    body: Mapped[str] = mapped_column(String, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String, nullable=False)
    change_reason: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("project_id", "skill_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    skill_key: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="draft", nullable=False)
    current_version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version_no"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    instruction: Mapped[str] = mapped_column(String, nullable=False)
    risk_level: Mapped[str] = mapped_column(String, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String, nullable=False)
    change_reason: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class SkillReviewEvent(Base):
    __tablename__ = "skill_review_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id"), nullable=False)
    skill_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    from_status: Mapped[str] = mapped_column(String, nullable=False)
    to_status: Mapped[str] = mapped_column(String, nullable=False)
    reviewer_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class KnowledgeSkillRef(Base):
    __tablename__ = "knowledge_skill_refs"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "source_type",
            "source_id",
            "source_version_no",
            "ref_type",
            "ref_id",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[str] = mapped_column(String, nullable=False)
    source_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    ref_type: Mapped[str] = mapped_column(String, nullable=False)
    ref_id: Mapped[str] = mapped_column(String, nullable=False)
    used_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class KnowledgeSkillEvent(Base):
    __tablename__ = "knowledge_skill_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    entity_type: Mapped[str] = mapped_column(String, nullable=False)
    entity_id: Mapped[str] = mapped_column(String, nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    from_status: Mapped[str] = mapped_column(String, nullable=False)
    to_status: Mapped[str] = mapped_column(String, nullable=False)
    actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String, default="", nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class AgentProfile(Base):
    __tablename__ = "agent_profiles"
    __table_args__ = (UniqueConstraint("project_id", "profile_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    profile_key: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    role_kind: Mapped[str] = mapped_column(String, nullable=False)
    agent_identity_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    roster_id: Mapped[str | None] = mapped_column(
        ForeignKey("org_agent_rosters.id"), nullable=True
    )
    allowed_actions: Mapped[list] = mapped_column(
        "allowed_actions_json", JSON, default=list, nullable=False
    )
    allowed_tools: Mapped[list] = mapped_column(
        "allowed_tools_json", JSON, default=list, nullable=False
    )
    allowed_executors: Mapped[list] = mapped_column(
        "allowed_executors_json", JSON, default=list, nullable=False
    )
    allowed_path_prefixes: Mapped[list] = mapped_column(
        "allowed_path_prefixes_json", JSON, default=list, nullable=False
    )
    max_concurrent_instances: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class TaskMandate(Base):
    __tablename__ = "task_mandates"
    __table_args__ = (
        Index(
            "uq_active_root_mandate_per_task_rev",
            "task_id",
            "revision_id",
            unique=True,
            sqlite_where=text("parent_mandate_id IS NULL AND status = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("task_revisions.id"), nullable=False
    )
    parent_mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=True
    )
    root_mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False
    )
    granted_by_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    human_grantor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    target_profile_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=True
    )
    allowed_actions: Mapped[list] = mapped_column(
        "allowed_actions_json", JSON, default=list, nullable=False
    )
    allowed_tools: Mapped[list] = mapped_column(
        "allowed_tools_json", JSON, default=list, nullable=False
    )
    allowed_executors: Mapped[list] = mapped_column(
        "allowed_executors_json", JSON, default=list, nullable=False
    )
    allowed_path_prefixes: Mapped[list] = mapped_column(
        "allowed_path_prefixes_json", JSON, default=list, nullable=False
    )
    max_merge_risk: Mapped[str] = mapped_column(String, default="M1", nullable=False)
    max_release_risk: Mapped[str] = mapped_column(String, default="R0", nullable=False)
    budget_envelope: Mapped[dict] = mapped_column(
        "budget_envelope_json", JSON, default=dict, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    mandate_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class MandateEvent(Base):
    __tablename__ = "mandate_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    mandate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    payload: Mapped[dict] = mapped_column(
        "payload_json", JSON, default=dict, nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class AgentInstance(Base):
    __tablename__ = "agent_instances"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False)
    daemon_instance_id: Mapped[str] = mapped_column(
        ForeignKey("worker_instances.instance_id"), nullable=False
    )
    parent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True
    )
    bound_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("tasks.id"), nullable=True
    )
    bound_mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=True
    )
    current_session_id: Mapped[str | None] = mapped_column(String, nullable=True)
    lifecycle_status: Mapped[str] = mapped_column(
        String, default="created", nullable=False
    )
    stop_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    started_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_active_at: Mapped[str | None] = mapped_column(String, nullable=True)
    ended_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class AgentSession(Base):
    __tablename__ = "agent_sessions"
    __table_args__ = (
        UniqueConstraint("agent_instance_id", "seq_no"),
        Index(
            "uq_active_session_per_agent_instance",
            "agent_instance_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    agent_instance_id: Mapped[str] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=False
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=False
    )
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=True
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True
    )
    executor_kind: Mapped[str] = mapped_column(String, nullable=False)
    external_thread_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    handoff_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence_summary: Mapped[dict] = mapped_column(
        "evidence_summary_json", JSON, default=dict, nullable=False
    )
    opened_at: Mapped[str] = mapped_column(String, nullable=False)
    closed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class BudgetPool(Base):
    __tablename__ = "budget_pools"
    __table_args__ = (UniqueConstraint("project_id", "pool_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    pool_key: Mapped[str] = mapped_column(String, nullable=False)
    account_entry_id: Mapped[str | None] = mapped_column(
        ForeignKey("account_pool_entries.id"), nullable=True
    )
    max_concurrent_slots: Mapped[int] = mapped_column(Integer, nullable=False)
    max_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_cost_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    enforce_token_cap: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    enforce_cost_cap: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_slots_held: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_held_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_held_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_held_cost_micros: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class TaskBudgetEnvelope(Base):
    __tablename__ = "task_budget_envelopes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    pool_id: Mapped[str] = mapped_column(ForeignKey("budget_pools.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False, unique=True)
    mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False
    )
    parent_envelope_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_budget_envelopes.id"), nullable=True
    )
    root_envelope_id: Mapped[str] = mapped_column(
        ForeignKey("task_budget_envelopes.id"), nullable=False
    )
    max_concurrent_slots: Mapped[int] = mapped_column(Integer, nullable=False)
    max_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_cost_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    active_slots_held: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_held_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_held_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    settled_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_held_cost_micros: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BudgetReservation(Base):
    __tablename__ = "budget_reservations"
    __table_args__ = (UniqueConstraint("project_id", "reserve_idempotency_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    pool_id: Mapped[str] = mapped_column(ForeignKey("budget_pools.id"), nullable=False)
    envelope_id: Mapped[str] = mapped_column(
        ForeignKey("task_budget_envelopes.id"), nullable=False
    )
    root_envelope_id: Mapped[str] = mapped_column(
        ForeignKey("task_budget_envelopes.id"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False
    )
    lease_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_leases.lease_id"), nullable=True
    )
    attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_attempts.id"), nullable=True
    )
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True
    )
    executor_kind: Mapped[str] = mapped_column(String, nullable=False)
    bound_enforcement_mode: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    dispatch_committed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_slot_held: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    usage_kind: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    overrun_recorded: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_slots: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actual_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actual_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    actual_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    held_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    held_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    held_cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserve_idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    settlement_idempotency_key: Mapped[str | None] = mapped_column(String, nullable=True)
    reconciliation_evidence_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    reconciliation_evidence_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    settled_at: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class BudgetLedgerEvent(Base):
    __tablename__ = "budget_ledger_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    reservation_id: Mapped[str | None] = mapped_column(
        ForeignKey("budget_reservations.id"), nullable=True
    )
    project_id: Mapped[str] = mapped_column(String, nullable=False)
    pool_id: Mapped[str | None] = mapped_column(String, nullable=True)
    envelope_id: Mapped[str | None] = mapped_column(String, nullable=True)
    event_kind: Mapped[str] = mapped_column(String, nullable=False)
    before_json: Mapped[str] = mapped_column(String, default="{}", nullable=False)
    after_json: Mapped[str] = mapped_column(String, default="{}", nullable=False)
    payload_json: Mapped[str] = mapped_column(String, default="{}", nullable=False)
    actor_type: Mapped[str] = mapped_column(String, nullable=False)
    actor_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class CapabilityEvidenceRecord(Base):
    __tablename__ = "capability_evidence_records"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=False
    )
    capability_key: Mapped[str] = mapped_column(String, nullable=False)
    executor_kind: Mapped[str] = mapped_column(String, nullable=False)
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    env_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    verified_tools_json: Mapped[list] = mapped_column(
        "verified_tools_json", JSON, default=list, nullable=False
    )
    safety_test_passed: Mapped[int] = mapped_column(Integer, nullable=False)
    certification_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("org_certification_events.id"), nullable=True
    )
    evidence_ref: Mapped[str] = mapped_column(String, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, default="verified", nullable=False
    )
    verified_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    verified_at: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class RuntimeCapabilityAdmission(Base):
    __tablename__ = "runtime_capability_admissions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("task_revisions.id"), nullable=False
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=False
    )
    agent_instance_id: Mapped[str] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=False
    )
    mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False
    )
    executor_kind: Mapped[str] = mapped_column(String, nullable=False)
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    env_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    required_capabilities_json: Mapped[list] = mapped_column(
        "required_capabilities_json", JSON, default=list, nullable=False
    )
    matched_evidence_ids_json: Mapped[list] = mapped_column(
        "matched_evidence_ids_json", JSON, default=list, nullable=False
    )
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    denial_code: Mapped[str | None] = mapped_column(String, nullable=True)
    decision_sha256: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class SchedulerFairnessState(Base):
    __tablename__ = "scheduler_fairness_states"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), primary_key=True
    )
    consecutive_non_background_dispatches: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    max_non_background_streak: Mapped[int] = mapped_column(
        Integer, default=4, nullable=False
    )
    background_max_wait_seconds: Mapped[int] = mapped_column(
        Integer, default=300, nullable=False
    )
    last_background_dispatched_at: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ProjectAutonomousPolicy(Base):
    __tablename__ = "project_autonomous_policies"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String, default="active", nullable=False
    )
    allowed_event_sources_json: Mapped[list] = mapped_column(
        "allowed_event_sources_json", JSON, default=list, nullable=False
    )
    allowed_actions_json: Mapped[list] = mapped_column(
        "allowed_actions_json",
        JSON,
        default=lambda: ["task.read", "revision.read", "ci.check.read"],
        nullable=False,
    )
    allowed_tools_json: Mapped[list] = mapped_column(
        "allowed_tools_json", JSON, default=lambda: ["read_file"], nullable=False
    )
    allowed_executors_json: Mapped[list] = mapped_column(
        "allowed_executors_json",
        JSON,
        default=lambda: ["local_deterministic"],
        nullable=False,
    )
    allowed_path_prefixes_json: Mapped[list] = mapped_column(
        "allowed_path_prefixes_json", JSON, default=list, nullable=False
    )
    max_difficulty: Mapped[str] = mapped_column(
        String, default="D2", nullable=False
    )
    max_merge_risk: Mapped[str] = mapped_column(
        String, default="M1", nullable=False
    )
    max_release_risk: Mapped[str] = mapped_column(
        String, default="R0", nullable=False
    )
    max_concurrent_slots: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    max_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_total_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    max_cost_micros: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    escalation_timeout_seconds: Mapped[int] = mapped_column(
        Integer, default=900, nullable=False
    )
    approved_by_human_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class UnownedClaimQueue(Base):
    __tablename__ = "unowned_claim_queue"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("task_revisions.id"), nullable=False
    )
    escalation_reason: Mapped[str] = mapped_column(String, nullable=False)
    cabinet_report_id: Mapped[str] = mapped_column(
        ForeignKey("cabinet_reports.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String, default="awaiting_claim", nullable=False
    )
    escalated_at: Mapped[str] = mapped_column(String, nullable=False)
    timeout_at: Mapped[str] = mapped_column(String, nullable=False)
    suspended_at: Mapped[str | None] = mapped_column(String, nullable=True)
    claimed_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True
    )
    claimed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    resource_settlement_json: Mapped[dict] = mapped_column(
        "resource_settlement_json", JSON, default=dict, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class RouterScopeSession(Base):
    __tablename__ = "router_scope_sessions"

    router_session_id: Mapped[str] = mapped_column(String, primary_key=True)
    scope_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class RouterInbox(Base):
    __tablename__ = "router_inbox"

    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    seq_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    sender_actor_id: Mapped[str] = mapped_column(ForeignKey("agent_identities.id"), nullable=False)
    permission_source: Mapped[str] = mapped_column(String, nullable=False)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    reference_refs: Mapped[list] = mapped_column("reference_refs_json", JSON, default=list, nullable=False)
    scope_key: Mapped[str] = mapped_column(String, nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    conversation_ref: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    payload_ref: Mapped[str] = mapped_column(String, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    claim_owner: Mapped[str | None] = mapped_column(String, nullable=True)
    claim_at: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    batch_id: Mapped[str | None] = mapped_column(String, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class EventThread(Base):
    __tablename__ = "event_threads"

    thread_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    thread_kind: Mapped[str] = mapped_column(String, nullable=False)
    thread_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class EventThreadEvent(Base):
    __tablename__ = "event_thread_events"

    event_id: Mapped[str] = mapped_column(
        ForeignKey("router_inbox.event_id"), primary_key=True)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("event_threads.thread_id"), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    linked_at: Mapped[str] = mapped_column(String, nullable=False)


class EventSubscription(Base):
    __tablename__ = "event_subscriptions"

    subscription_id: Mapped[str] = mapped_column(String, primary_key=True)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("event_threads.thread_id"), nullable=False)
    subscriber_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=True)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class EventDelivery(Base):
    __tablename__ = "event_deliveries"

    delivery_id: Mapped[str] = mapped_column(String, primary_key=True)
    event_id: Mapped[str] = mapped_column(
        ForeignKey("router_inbox.event_id"), nullable=False)
    subscription_id: Mapped[str] = mapped_column(
        ForeignKey("event_subscriptions.subscription_id"), nullable=False)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    claim_owner: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True)
    claim_at: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    next_retry_at: Mapped[str | None] = mapped_column(String, nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class EventReference(Base):
    __tablename__ = "event_references"

    ref_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    source_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("router_inbox.event_id"), nullable=True)
    source_object_type: Mapped[str] = mapped_column(String, nullable=False)
    source_object_id: Mapped[str] = mapped_column(String, nullable=False)
    target_object_type: Mapped[str] = mapped_column(String, nullable=False)
    target_object_id: Mapped[str] = mapped_column(String, nullable=False)
    relation: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class AsyncToolCall(Base):
    __tablename__ = "async_tool_calls"

    call_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    event_id: Mapped[str] = mapped_column(
        ForeignKey("router_inbox.event_id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True)
    tool_name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    request_ref: Mapped[str] = mapped_column(String, nullable=False)
    request_sha256: Mapped[str] = mapped_column(String, nullable=False)
    result_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    result_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    cancel_requested_at: Mapped[str | None] = mapped_column(String, nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class MemoryArtifact(Base):
    __tablename__ = "memory_artifacts"

    artifact_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True)
    event_id: Mapped[str | None] = mapped_column(
        ForeignKey("router_inbox.event_id"), nullable=True)
    artifact_kind: Mapped[str] = mapped_column(String, nullable=False)
    storage_mode: Mapped[str] = mapped_column(
        String, default="inline", nullable=False)
    storage_ref: Mapped[str] = mapped_column(String, nullable=False)
    storage_sha256: Mapped[str] = mapped_column(String, nullable=False)
    raw_preserved: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    token_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    measurement_kind: Mapped[str] = mapped_column(
        String, default="unknown", nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    retention_class: Mapped[str] = mapped_column(String, nullable=False)
    ttl_at: Mapped[str | None] = mapped_column(String, nullable=True)
    credential_scan: Mapped[str] = mapped_column(
        String, default="clean", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class MemoryReference(Base):
    __tablename__ = "memory_references"

    mem_ref_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    source_artifact_id: Mapped[str] = mapped_column(
        ForeignKey("memory_artifacts.artifact_id"), nullable=False)
    target_object_type: Mapped[str] = mapped_column(String, nullable=False)
    target_object_id: Mapped[str] = mapped_column(String, nullable=False)
    relation: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ContextAssessment(Base):
    __tablename__ = "context_assessments"

    assessment_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_revisions.id"), nullable=True)
    scope_score: Mapped[int] = mapped_column(Integer, nullable=False)
    dependency_score: Mapped[int] = mapped_column(Integer, nullable=False)
    clarity_score: Mapped[int] = mapped_column(Integer, nullable=False)
    verification_score: Mapped[int] = mapped_column(Integer, nullable=False)
    difficulty: Mapped[str] = mapped_column(String, nullable=False)
    evidence_complete: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_version: Mapped[str] = mapped_column(String, nullable=False)
    superseded_by: Mapped[str | None] = mapped_column(
        ForeignKey("context_assessments.assessment_id"), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SessionBudgetConfig(Base):
    __tablename__ = "session_budget_configs"

    config_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=False)
    difficulty: Mapped[str] = mapped_column(String, nullable=False)
    context_capacity_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_reserve_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    soft_compress_ratio: Mapped[int] = mapped_column(Integer, nullable=False)
    hard_rotate_ratio: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_version: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SessionCheckpoint(Base):
    __tablename__ = "session_checkpoints"

    checkpoint_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=False)
    artifact_id: Mapped[str] = mapped_column(
        ForeignKey("memory_artifacts.artifact_id"), nullable=False)
    checkpoint_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SessionContextState(Base):
    __tablename__ = "session_context_states"

    session_id: Mapped[str] = mapped_column(
        ForeignKey("agent_sessions.id"), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("agent_profiles.id"), nullable=False)
    difficulty: Mapped[str] = mapped_column(String, nullable=False)
    config_id: Mapped[str | None] = mapped_column(
        ForeignKey("session_budget_configs.config_id"), nullable=True)
    context_capacity_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_reserve_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    soft_compress_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    hard_rotate_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    used_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conservative_upper_bound_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    measurement_kind: Mapped[str] = mapped_column(
        String, default="unknown", nullable=False)
    state: Mapped[str] = mapped_column(String, default="normal", nullable=False)
    last_checkpoint_id: Mapped[str | None] = mapped_column(
        ForeignKey("session_checkpoints.checkpoint_id"), nullable=True)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SessionHandoffPacket(Base):
    __tablename__ = "session_handoff_packets"

    handoff_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    revision_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_revisions.id"), nullable=True)
    mandate_id: Mapped[str | None] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=True)
    previous_session_id: Mapped[str] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=False)
    new_session_id: Mapped[str] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=False)
    old_lease_end_proof: Mapped[str] = mapped_column(String, nullable=False)
    goal_acceptance_ref: Mapped[str] = mapped_column(String, nullable=False)
    git_sha: Mapped[str] = mapped_column(String, nullable=False)
    changed_refs_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    evidence_refs_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    unfinished_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    environment_json: Mapped[str] = mapped_column(
        String, default="{}", nullable=False)
    knowledge_refs_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    spill_refs_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    pending_external_side_effects_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    credential_scan: Mapped[str] = mapped_column(
        String, default="clean", nullable=False)
    recovery_status: Mapped[str] = mapped_column(
        String, default="pending", nullable=False)
    blocked_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class NodeLifecycleState(Base):
    __tablename__ = "node_lifecycle_states"

    node_id: Mapped[str] = mapped_column(
        ForeignKey("workers.id"), primary_key=True)
    lifecycle_state: Mapped[str] = mapped_column(
        String, default="online", nullable=False)
    share_paused: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    share_paused_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True)
    share_paused_at: Mapped[str | None] = mapped_column(String, nullable=True)
    share_pause_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    max_concurrent_slots_override: Mapped[int | None] = mapped_column(
        Integer, nullable=True)
    hard_slot_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_state_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class DelegationRecord(Base):
    __tablename__ = "delegation_records"

    delegation_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("task_revisions.id"), nullable=False)
    parent_instance_id: Mapped[str] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=False)
    child_instance_id: Mapped[str] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=False)
    parent_mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False)
    child_mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String, default="granted", nullable=False)
    decision_code: Mapped[str | None] = mapped_column(String, nullable=True)
    decision_sha256: Mapped[str] = mapped_column(String, nullable=False)
    requested_budget_json: Mapped[str] = mapped_column(
        String, default="{}", nullable=False)
    granted_budget_json: Mapped[str] = mapped_column(
        String, default="{}", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    closed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class WatchdogFinding(Base):
    __tablename__ = "watchdog_findings"

    finding_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id"), nullable=True)
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True)
    async_tool_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("async_tool_calls.call_id"), nullable=True)
    target_key: Mapped[str] = mapped_column(String, nullable=False)
    finding_kind: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="open", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    blocked_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    semantic_diagnosis_ref: Mapped[str | None] = mapped_column(
        String, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    detected_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class SideEffectCheck(Base):
    __tablename__ = "side_effect_checks"

    check_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    async_tool_call_id: Mapped[str | None] = mapped_column(
        ForeignKey("async_tool_calls.call_id"), nullable=True)
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True)
    check_kind: Mapped[str] = mapped_column(String, nullable=False)
    expected_state: Mapped[str] = mapped_column(String, nullable=False)
    observed_state: Mapped[str] = mapped_column(String, nullable=False)
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    evidence_ref: Mapped[str] = mapped_column(String, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    checked_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    checked_at: Mapped[str] = mapped_column(String, nullable=False)


class RemoteCiEvidence(Base):
    __tablename__ = "remote_ci_evidence"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    delivery_id: Mapped[str] = mapped_column(
        ForeignKey("git_deliveries.id"), nullable=False)
    head_sha: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    check_name: Mapped[str] = mapped_column(String, nullable=False)
    conclusion: Mapped[str] = mapped_column(String, nullable=False)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_url: Mapped[str] = mapped_column(String, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    recorded_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class BranchProtectionEvidence(Base):
    __tablename__ = "branch_protection_evidence"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    repo_ref: Mapped[str] = mapped_column(String, nullable=False)
    branch: Mapped[str] = mapped_column(String, nullable=False)
    protected: Mapped[int] = mapped_column(Integer, nullable=False)
    required_checks_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    ruleset_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    reason_code: Mapped[str] = mapped_column(
        String, default="", nullable=False)
    evidence_ref: Mapped[str] = mapped_column(String, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    recorded_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    verified_at: Mapped[str] = mapped_column(String, nullable=False)


class SkillSecurityReview(Base):
    __tablename__ = "skill_security_reviews"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id"), nullable=False)
    skill_version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    review_level: Mapped[str] = mapped_column(String, nullable=False)
    verdict: Mapped[str] = mapped_column(String, nullable=False)
    findings_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    evidence_ref: Mapped[str] = mapped_column(String, nullable=False)
    evidence_sha256: Mapped[str] = mapped_column(String, nullable=False)
    reviewer_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ToolRegistryEntry(Base):
    __tablename__ = "tool_registry_entries"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    tool_key: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    tool_kind: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    risk_level: Mapped[str] = mapped_column(String, nullable=False)
    credential_ref: Mapped[str] = mapped_column(String, nullable=False)
    scopes_json: Mapped[str] = mapped_column(
        String, default="[]", nullable=False)
    status: Mapped[str] = mapped_column(
        String, default="pending", nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ToolAuthorizationGrant(Base):
    __tablename__ = "tool_authorization_grants"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    tool_registry_id: Mapped[str] = mapped_column(
        ForeignKey("tool_registry_entries.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    mandate_id: Mapped[str] = mapped_column(
        ForeignKey("task_mandates.id"), nullable=False)
    agent_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_instances.id"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_sessions.id"), nullable=True)
    action: Mapped[str] = mapped_column(String, nullable=False)
    scope_json: Mapped[str] = mapped_column(
        String, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(
        String, default="active", nullable=False)
    granted_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    granted_at: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class BugTargetRelease(Base):
    __tablename__ = "bug_target_releases"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    bug_case_id: Mapped[str] = mapped_column(
        ForeignKey("bug_cases.id"), nullable=False)
    fix_task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    fix_round: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_id: Mapped[str] = mapped_column(
        ForeignKey("git_deliveries.id"), nullable=False)
    release_build_id: Mapped[str | None] = mapped_column(
        ForeignKey("release_builds.id"), nullable=True)
    version_tag: Mapped[str] = mapped_column(String, nullable=False)
    verified_head_sha: Mapped[str] = mapped_column(String, nullable=False)
    target_env: Mapped[str] = mapped_column(String, nullable=False)
    bound_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    bound_at: Mapped[str] = mapped_column(String, nullable=False)


class WorkbenchConversation(Base):
    __tablename__ = "workbench_conversations"

    conversation_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("event_threads.thread_id"), unique=True, nullable=False)
    owner_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    visibility_scope: Mapped[str] = mapped_column(String, nullable=False)
    pinned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archived: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_message_seq: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    last_message_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class TeamChannel(Base):
    __tablename__ = "team_channels"

    channel_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("event_threads.thread_id"), unique=True, nullable=False)
    channel_key: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    visibility_scope: Mapped[str] = mapped_column(
        String, default="channel_public", nullable=False)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __table_args__ = (
        UniqueConstraint("project_id", "channel_key"),
        UniqueConstraint("project_id", "channel_id"),
    )


class TeamNotification(Base):
    __tablename__ = "team_notifications"

    notification_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False)
    channel_id: Mapped[str] = mapped_column(String, nullable=False)
    recipient_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    event_id: Mapped[str] = mapped_column(
        ForeignKey("router_inbox.event_id"), nullable=False)
    notification_kind: Mapped[str] = mapped_column(String, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String, nullable=False)
    seq_id: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    delivered_at: Mapped[str | None] = mapped_column(String, nullable=True)
    read_at: Mapped[str | None] = mapped_column(String, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __table_args__ = (
        UniqueConstraint("project_id", "recipient_actor_id", "dedupe_key"),
        UniqueConstraint("project_id", "recipient_actor_id", "seq_id"),
        ForeignKeyConstraint(
            ["project_id", "channel_id"],
            ["team_channels.project_id", "team_channels.channel_id"],
        ),
    )


class NotificationReadCursor(Base):
    __tablename__ = "notification_read_cursors"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), primary_key=True)
    recipient_actor_id: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), primary_key=True)
    channel_id: Mapped[str] = mapped_column(String, primary_key=True)
    last_read_seq: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "channel_id"],
            ["team_channels.project_id", "team_channels.channel_id"],
        ),
    )


class TaskLink(Base):
    __tablename__ = "task_links"

    link_id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id"), nullable=False)
    parent_task_id: Mapped[str] = mapped_column(
        ForeignKey("tasks.id"), nullable=False)
    child_task_id: Mapped[str] = mapped_column(
        ForeignKey("tasks.id"), nullable=False)
    link_kind: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(
        ForeignKey("agent_identities.id"), nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        UniqueConstraint(
            "project_id", "parent_task_id", "child_task_id", "link_kind"),
    )
