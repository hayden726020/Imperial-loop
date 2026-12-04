-- Phase 1 Slice 1: Object identity contracts (agent_profiles, task_mandates, agent_instances, agent_sessions)
-- and multi-instance execution_leases / execution_attempts evolution.

CREATE TABLE agent_profiles (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    profile_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role_kind TEXT NOT NULL,
    agent_identity_id TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    roster_id TEXT REFERENCES org_agent_rosters(id) ON DELETE RESTRICT,
    allowed_actions_json TEXT NOT NULL DEFAULT '[]',
    allowed_tools_json TEXT NOT NULL DEFAULT '[]',
    allowed_executors_json TEXT NOT NULL DEFAULT '[]',
    allowed_path_prefixes_json TEXT NOT NULL DEFAULT '[]',
    max_concurrent_instances INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active',
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(profile_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    CHECK (role_kind IN ('planner', 'coder', 'reviewer', 'tester', 'patrol', 'router', 'custom')),
    CHECK (max_concurrent_instances >= 1),
    CHECK (status IN ('active', 'disabled', 'archived')),
    CHECK (version >= 1),
    UNIQUE (project_id, profile_key)
);
CREATE INDEX idx_agent_profiles_project ON agent_profiles(project_id, status);

CREATE TABLE task_mandates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    parent_mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT,
    root_mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    granted_by_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    human_grantor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    target_profile_id TEXT REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    allowed_actions_json TEXT NOT NULL,
    allowed_tools_json TEXT NOT NULL DEFAULT '[]',
    allowed_executors_json TEXT NOT NULL DEFAULT '[]',
    allowed_path_prefixes_json TEXT NOT NULL DEFAULT '[]',
    max_merge_risk TEXT NOT NULL DEFAULT 'M1',
    max_release_risk TEXT NOT NULL DEFAULT 'R0',
    budget_envelope_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    mandate_version INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT,
    revoked_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    revoked_at TEXT,
    revoke_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (parent_mandate_id IS NULL OR parent_mandate_id != id),
    CHECK (max_merge_risk IN ('M0', 'M1', 'M2', 'M3')),
    CHECK (max_release_risk IN ('R0', 'R1', 'R2', 'R3')),
    CHECK (status IN ('active', 'expired', 'superseded', 'revoked')),
    CHECK (mandate_version >= 1)
);
CREATE UNIQUE INDEX uq_active_root_mandate_per_task_rev
    ON task_mandates(task_id, revision_id)
    WHERE parent_mandate_id IS NULL AND status = 'active';
CREATE INDEX idx_task_mandates_task ON task_mandates(task_id, status);
CREATE INDEX idx_task_mandates_root ON task_mandates(root_mandate_id, status);

CREATE TABLE agent_instances (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    node_id TEXT NOT NULL REFERENCES workers(id) ON DELETE RESTRICT,
    daemon_instance_id TEXT NOT NULL REFERENCES worker_instances(instance_id) ON DELETE RESTRICT,
    parent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    bound_task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    bound_mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT,
    current_session_id TEXT,
    lifecycle_status TEXT NOT NULL DEFAULT 'created',
    stop_reason TEXT,
    started_at TEXT,
    last_active_at TEXT,
    ended_at TEXT,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (parent_instance_id IS NULL OR parent_instance_id != id),
    CHECK (lifecycle_status IN (
        'created', 'starting', 'running', 'idle', 'paused',
        'resuming', 'stopped', 'failed', 'recycled'
    )),
    CHECK (version >= 1)
);
CREATE INDEX idx_agent_instances_daemon
    ON agent_instances(daemon_instance_id, lifecycle_status);
CREATE INDEX idx_agent_instances_profile
    ON agent_instances(profile_id, lifecycle_status);
CREATE INDEX idx_agent_instances_task
    ON agent_instances(bound_task_id, lifecycle_status);

CREATE TABLE agent_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    agent_instance_id TEXT NOT NULL REFERENCES agent_instances(id) ON DELETE RESTRICT,
    profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT,
    seq_no INTEGER NOT NULL,
    previous_session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    executor_kind TEXT NOT NULL,
    external_thread_ref TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    handoff_ref TEXT,
    evidence_summary_json TEXT NOT NULL DEFAULT '{}',
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    close_reason TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (seq_no >= 1),
    CHECK (previous_session_id IS NULL OR previous_session_id != id),
    CHECK (length(trim(executor_kind)) >= 1),
    CHECK (status IN ('active', 'rotated', 'closed', 'failed', 'aborted')),
    CHECK (version >= 1),
    UNIQUE (agent_instance_id, seq_no)
);
CREATE UNIQUE INDEX uq_active_session_per_agent_instance
    ON agent_sessions(agent_instance_id) WHERE status = 'active';
CREATE INDEX idx_agent_sessions_instance
    ON agent_sessions(agent_instance_id, seq_no);

ALTER TABLE execution_attempts
    ADD COLUMN agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT;
ALTER TABLE execution_attempts
    ADD COLUMN session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT;
CREATE INDEX idx_execution_attempts_agent_instance
    ON execution_attempts(agent_instance_id);

ALTER TABLE execution_leases
    ADD COLUMN agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT;
ALTER TABLE execution_leases
    ADD COLUMN session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT;

DROP INDEX IF EXISTS uq_active_lease_per_instance;

CREATE UNIQUE INDEX uq_active_lease_per_legacy_daemon
    ON execution_leases(worker_instance_id)
    WHERE status = 'active' AND agent_instance_id IS NULL;

CREATE UNIQUE INDEX uq_active_lease_per_agent_instance
    ON execution_leases(agent_instance_id)
    WHERE status = 'active' AND agent_instance_id IS NOT NULL;
