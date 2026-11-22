ALTER TABLE workers ADD COLUMN owner_actor_id TEXT REFERENCES agent_identities(id);
CREATE INDEX idx_workers_owner_actor ON workers(owner_actor_id);

CREATE TABLE worker_instances (
    instance_id TEXT PRIMARY KEY,
    worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE,
    boot_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'starting',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    resource_limits_json TEXT NOT NULL DEFAULT '{}',
    last_metrics_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    last_heartbeat_at TEXT,
    stopped_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(worker_id, boot_id)
);
CREATE INDEX idx_worker_instances_worker ON worker_instances(worker_id, started_at);

ALTER TABLE worker_heartbeats ADD COLUMN instance_id TEXT;
CREATE INDEX idx_worker_heartbeats_instance ON worker_heartbeats(instance_id, beat_at);

ALTER TABLE execution_attempts ADD COLUMN worker_instance_id TEXT;
ALTER TABLE execution_attempts ADD COLUMN lease_epoch INTEGER;
CREATE INDEX idx_execution_attempts_instance ON execution_attempts(worker_instance_id);

CREATE TABLE execution_leases (
    lease_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    attempt_id TEXT NOT NULL REFERENCES execution_attempts(id) ON DELETE CASCADE,
    worker_id TEXT NOT NULL REFERENCES workers(id) ON DELETE RESTRICT,
    worker_instance_id TEXT NOT NULL REFERENCES worker_instances(instance_id) ON DELETE RESTRICT,
    epoch INTEGER NOT NULL,
    status TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    renewed_at TEXT,
    expires_at TEXT NOT NULL,
    released_at TEXT,
    revoked_at TEXT,
    revoked_reason TEXT,
    created_by TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(attempt_id)
);
CREATE UNIQUE INDEX uq_active_lease_per_task
    ON execution_leases(task_id) WHERE status = 'active';
CREATE UNIQUE INDEX uq_active_lease_per_instance
    ON execution_leases(worker_instance_id) WHERE status = 'active';
CREATE INDEX idx_execution_leases_task ON execution_leases(task_id, epoch);
CREATE INDEX idx_execution_leases_instance ON execution_leases(worker_instance_id, status);