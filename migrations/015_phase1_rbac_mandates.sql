-- Phase 1 Slice 2: RBAC & Task Mandate contracts.
-- Append-only mandate_events audit ledger + change guards.
-- task_mandates table and uq_active_root_mandate_per_task_rev already exist from 014
-- (schema verified identical to phase1-core-d3d4-contracts.md §2.1.2); no ALTER required.

CREATE TABLE mandate_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    event_type TEXT NOT NULL,
    mandate_version INTEGER NOT NULL,
    actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    CHECK (event_type IN ('issued', 'derived', 'revoked', 'superseded', 'expired', 'auth_denied'))
);
CREATE INDEX idx_mandate_events_mandate ON mandate_events(mandate_id, mandate_version);
CREATE INDEX idx_mandate_events_task ON mandate_events(task_id);

CREATE TRIGGER trg_mandate_events_no_update
BEFORE UPDATE ON mandate_events
BEGIN
    SELECT RAISE(ABORT, 'mandate_events is append-only');
END;

CREATE TRIGGER trg_mandate_events_no_delete
BEFORE DELETE ON mandate_events
BEGIN
    SELECT RAISE(ABORT, 'mandate_events is append-only');
END;