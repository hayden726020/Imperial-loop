CREATE TABLE acceptance_reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    attempt_id TEXT NOT NULL REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    base_sha TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    reviewer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    developer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    verdict TEXT NOT NULL,
    commands_json TEXT NOT NULL,
    failure_reason TEXT NOT NULL DEFAULT '',
    rework_round INTEGER NOT NULL,
    max_rework_rounds INTEGER NOT NULL DEFAULT 3,
    evidence_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (verdict IN ('passed', 'failed')),
    CHECK (length(base_sha) = 40),
    CHECK (base_sha = lower(base_sha)),
    CHECK (length(head_sha) = 40),
    CHECK (head_sha = lower(head_sha)),
    CHECK (length(evidence_sha256) = 64),
    CHECK (rework_round >= 0),
    CHECK (max_rework_rounds BETWEEN 1 AND 5),
    CHECK (rework_round <= max_rework_rounds),
    CHECK (
        (verdict = 'passed' AND failure_reason = '')
        OR (verdict = 'failed' AND length(trim(failure_reason)) > 0)
    ),
    UNIQUE (task_id, revision_id, attempt_id, reviewer_actor_id),
    UNIQUE (project_id, reviewer_actor_id, task_id, idempotency_key)
);

CREATE INDEX idx_acceptance_reviews_task
    ON acceptance_reviews(task_id, created_at);
CREATE INDEX idx_acceptance_reviews_revision
    ON acceptance_reviews(task_id, revision_id, created_at);
CREATE INDEX idx_acceptance_reviews_project
    ON acceptance_reviews(project_id, created_at);

CREATE TRIGGER trg_acceptance_reviews_no_update
BEFORE UPDATE ON acceptance_reviews
BEGIN
    SELECT RAISE(ABORT, 'acceptance_reviews is append-only');
END;

CREATE TRIGGER trg_acceptance_reviews_no_delete
BEFORE DELETE ON acceptance_reviews
BEGIN
    SELECT RAISE(ABORT, 'acceptance_reviews is append-only');
END;