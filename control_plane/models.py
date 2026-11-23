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
    status: Mapped[str] = mapped_column(String, nullable=False)
    acquired_at: Mapped[str] = mapped_column(String, nullable=False)
    renewed_at: Mapped[str | None] = mapped_column(String, nullable=True)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    released_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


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