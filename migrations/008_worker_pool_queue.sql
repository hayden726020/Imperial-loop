-- Stage 3 S3: persistent worker pool queue for offline safe waiting and resume.

CREATE TABLE worker_pool_queue (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    enqueued_at TEXT NOT NULL,
    claimed_lease_id TEXT,
    claimed_by_worker_id TEXT,
    cancel_reason TEXT,
    requeue_count INTEGER NOT NULL DEFAULT 0,
    last_requeue_reason TEXT,
    last_requeue_at TEXT,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (status IN ('queued', 'claimed', 'cancelled')),
    CHECK (priority IN ('P0', 'P1', 'P2', 'P3')),
    CHECK (requeue_count >= 0)
);

CREATE UNIQUE INDEX uq_pool_queue_queued_task
    ON worker_pool_queue(task_id)
    WHERE status = 'queued';

CREATE INDEX idx_pool_queue_order
    ON worker_pool_queue(status, priority, enqueued_at, id);

CREATE INDEX idx_pool_queue_project
    ON worker_pool_queue(project_id, status, priority, enqueued_at);