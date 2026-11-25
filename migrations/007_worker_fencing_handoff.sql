-- Stage 3 S1: worker fencing token, handoff ledger and immutable reclaim audit.

ALTER TABLE execution_leases ADD COLUMN fencing_token INTEGER;
ALTER TABLE execution_attempts ADD COLUMN fencing_token INTEGER;

UPDATE execution_leases SET fencing_token = epoch WHERE fencing_token IS NULL;
UPDATE execution_attempts SET fencing_token = lease_epoch WHERE fencing_token IS NULL;

CREATE UNIQUE INDEX uq_lease_fencing_token ON execution_leases(task_id, fencing_token);
CREATE UNIQUE INDEX uq_attempt_fencing_token ON execution_attempts(task_id, fencing_token);

CREATE TRIGGER trg_lease_fencing_token_increase
BEFORE UPDATE OF fencing_token ON execution_leases
WHEN NEW.fencing_token IS NOT NULL
     AND OLD.fencing_token IS NOT NULL
     AND NEW.fencing_token <= OLD.fencing_token
BEGIN SELECT RAISE(ABORT, 'fencing_token must increase'); END;

CREATE TRIGGER trg_attempt_fencing_token_increase
BEFORE UPDATE OF fencing_token ON execution_attempts
WHEN NEW.fencing_token IS NOT NULL
     AND OLD.fencing_token IS NOT NULL
     AND NEW.fencing_token <= OLD.fencing_token
BEGIN SELECT RAISE(ABORT, 'fencing_token must increase'); END;

CREATE TABLE lease_handoffs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    from_lease_id TEXT REFERENCES execution_leases(lease_id) ON DELETE RESTRICT,
    from_attempt_id TEXT REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    from_fencing_token INTEGER,
    to_lease_id TEXT NOT NULL UNIQUE REFERENCES execution_leases(lease_id) ON DELETE RESTRICT,
    to_attempt_id TEXT NOT NULL UNIQUE REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    to_fencing_token INTEGER NOT NULL,
    handoff_reason TEXT NOT NULL,
    handoff_reason_detail TEXT,
    reclaimed_at TEXT,
    handed_off_at TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    CHECK (from_fencing_token IS NULL OR from_fencing_token < to_fencing_token),
    CHECK (handoff_reason IN (
        'worker_offline',
        'worker_paused',
        'resource_exceeded',
        'lease_expired',
        'new_boot',
        'task_transition',
        'revision_superseded',
        'manual_revoke'
    )),
    CHECK (handoff_reason_detail IS NULL OR length(handoff_reason_detail) <= 200),
    UNIQUE (task_id, to_fencing_token)
);
CREATE INDEX idx_lease_handoffs_task ON lease_handoffs(task_id, handed_off_at);
CREATE INDEX idx_lease_handoffs_project ON lease_handoffs(project_id, handed_off_at);

CREATE TRIGGER trg_lease_handoffs_no_update
BEFORE UPDATE ON lease_handoffs
BEGIN SELECT RAISE(ABORT, 'lease_handoffs is append-only'); END;
CREATE TRIGGER trg_lease_handoffs_no_delete
BEFORE DELETE ON lease_handoffs
BEGIN SELECT RAISE(ABORT, 'lease_handoffs is append-only'); END;