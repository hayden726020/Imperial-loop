from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint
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
    status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[str | None] = mapped_column(String, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence: Mapped[dict] = mapped_column("evidence_json", JSON, default=dict, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ExecutionLease(Base):
    __tablename__ = "execution_leases"
    __table_args__ = (UniqueConstraint("attempt_id"),)

    lease_id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), nullable=False)
    revision_id: Mapped[str] = mapped_column(ForeignKey("task_revisions.id"), nullable=False)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id"), nullable=False)
    worker_id: Mapped[str] = mapped_column(ForeignKey("workers.id"), nullable=False)
    worker_instance_id: Mapped[str] = mapped_column(
        ForeignKey("worker_instances.instance_id"), nullable=False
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