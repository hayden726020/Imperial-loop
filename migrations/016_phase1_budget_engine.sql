-- Phase 1 Slice 3: Multi-dimensional atomic Budget Engine (contracts §3).
-- Four tables per phase1-core-d3d4-contracts.md §3.1.2 plus an append-only
-- ledger protected by BEFORE UPDATE / BEFORE DELETE triggers.
-- Pure append-only migration: no existing table, index or migration is altered.

CREATE TABLE budget_pools (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    pool_key TEXT NOT NULL,
    account_entry_id TEXT REFERENCES account_pool_entries(id) ON DELETE RESTRICT,
    max_concurrent_slots INTEGER NOT NULL CHECK (max_concurrent_slots >= 1),
    max_calls INTEGER NOT NULL CHECK (max_calls >= 0),
    max_total_tokens INTEGER NOT NULL CHECK (max_total_tokens >= 0),
    max_cost_micros INTEGER NOT NULL CHECK (max_cost_micros >= 0),
    enforce_token_cap INTEGER NOT NULL DEFAULT 1 CHECK (enforce_token_cap IN (0, 1)),
    enforce_cost_cap INTEGER NOT NULL DEFAULT 0 CHECK (enforce_cost_cap IN (0, 1)),
    active_slots_held INTEGER NOT NULL DEFAULT 0 CHECK (active_slots_held >= 0),
    reserved_calls INTEGER NOT NULL DEFAULT 0 CHECK (reserved_calls >= 0),
    settled_calls INTEGER NOT NULL DEFAULT 0 CHECK (settled_calls >= 0),
    conservative_held_calls INTEGER NOT NULL DEFAULT 0 CHECK (conservative_held_calls >= 0),
    reserved_tokens INTEGER NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0),
    settled_tokens INTEGER NOT NULL DEFAULT 0 CHECK (settled_tokens >= 0),
    conservative_held_tokens INTEGER NOT NULL DEFAULT 0 CHECK (conservative_held_tokens >= 0),
    reserved_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (reserved_cost_micros >= 0),
    settled_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (settled_cost_micros >= 0),
    conservative_held_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (conservative_held_cost_micros >= 0),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'frozen', 'disabled')),
    version INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (project_id, pool_key)
);
CREATE INDEX idx_budget_pools_project ON budget_pools(project_id, status);

CREATE TABLE task_budget_envelopes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    pool_id TEXT NOT NULL REFERENCES budget_pools(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE RESTRICT,
    mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    parent_envelope_id TEXT REFERENCES task_budget_envelopes(id) ON DELETE RESTRICT,
    root_envelope_id TEXT NOT NULL REFERENCES task_budget_envelopes(id) ON DELETE RESTRICT,
    max_concurrent_slots INTEGER NOT NULL CHECK (max_concurrent_slots >= 1),
    max_calls INTEGER NOT NULL CHECK (max_calls >= 0),
    max_total_tokens INTEGER NOT NULL CHECK (max_total_tokens >= 0),
    max_cost_micros INTEGER NOT NULL CHECK (max_cost_micros >= 0),
    active_slots_held INTEGER NOT NULL DEFAULT 0 CHECK (active_slots_held >= 0),
    reserved_calls INTEGER NOT NULL DEFAULT 0 CHECK (reserved_calls >= 0),
    settled_calls INTEGER NOT NULL DEFAULT 0 CHECK (settled_calls >= 0),
    conservative_held_calls INTEGER NOT NULL DEFAULT 0 CHECK (conservative_held_calls >= 0),
    reserved_tokens INTEGER NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0),
    settled_tokens INTEGER NOT NULL DEFAULT 0 CHECK (settled_tokens >= 0),
    conservative_held_tokens INTEGER NOT NULL DEFAULT 0 CHECK (conservative_held_tokens >= 0),
    reserved_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (reserved_cost_micros >= 0),
    settled_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (settled_cost_micros >= 0),
    conservative_held_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (conservative_held_cost_micros >= 0),
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (
        (parent_envelope_id IS NULL AND root_envelope_id = id)
        OR (
            parent_envelope_id IS NOT NULL
            AND parent_envelope_id != id
            AND root_envelope_id != id
        )
    )
);
CREATE INDEX idx_task_budget_envelopes_pool ON task_budget_envelopes(pool_id);
CREATE INDEX idx_task_budget_envelopes_task ON task_budget_envelopes(task_id);

CREATE TABLE budget_reservations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    pool_id TEXT NOT NULL REFERENCES budget_pools(id) ON DELETE RESTRICT,
    envelope_id TEXT NOT NULL REFERENCES task_budget_envelopes(id) ON DELETE RESTRICT,
    root_envelope_id TEXT NOT NULL REFERENCES task_budget_envelopes(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    lease_id TEXT REFERENCES execution_leases(lease_id) ON DELETE RESTRICT,
    attempt_id TEXT REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    executor_kind TEXT NOT NULL,
    bound_enforcement_mode TEXT NOT NULL CHECK (
        bound_enforcement_mode IN (
            'native_hard_cap', 'gateway_hard_cap', 'deterministic_local', 'unenforceable'
        )
    ),
    status TEXT NOT NULL CHECK (
        status IN (
            'reserved', 'settled', 'released',
            'conservative_held', 'reconciled_settled', 'reconciled_released'
        )
    ),
    dispatch_committed INTEGER NOT NULL DEFAULT 0 CHECK (dispatch_committed IN (0, 1)),
    active_slot_held INTEGER NOT NULL DEFAULT 1 CHECK (active_slot_held IN (0, 1)),
    usage_kind TEXT NOT NULL DEFAULT 'pending' CHECK (
        usage_kind IN ('pending', 'actual', 'estimated', 'unknown')
    ),
    overrun_recorded INTEGER NOT NULL DEFAULT 0 CHECK (overrun_recorded IN (0, 1)),
    reserved_slots INTEGER NOT NULL DEFAULT 0 CHECK (reserved_slots >= 0),
    reserved_calls INTEGER NOT NULL DEFAULT 0 CHECK (reserved_calls >= 0),
    reserved_tokens INTEGER NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0),
    reserved_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (reserved_cost_micros >= 0),
    actual_calls INTEGER NOT NULL DEFAULT 0 CHECK (actual_calls >= 0),
    actual_tokens INTEGER NOT NULL DEFAULT 0 CHECK (actual_tokens >= 0),
    actual_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (actual_cost_micros >= 0),
    held_calls INTEGER NOT NULL DEFAULT 0 CHECK (held_calls >= 0),
    held_tokens INTEGER NOT NULL DEFAULT 0 CHECK (held_tokens >= 0),
    held_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (held_cost_micros >= 0),
    reserve_idempotency_key TEXT NOT NULL,
    settlement_idempotency_key TEXT,
    reconciliation_evidence_ref TEXT,
    reconciliation_evidence_sha256 TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    settled_at TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE (project_id, reserve_idempotency_key)
);
CREATE INDEX idx_budget_reservations_pool ON budget_reservations(pool_id, status);
CREATE INDEX idx_budget_reservations_envelope ON budget_reservations(envelope_id, status);
CREATE INDEX idx_budget_reservations_lease ON budget_reservations(lease_id);

CREATE TABLE budget_ledger_events (
    id TEXT PRIMARY KEY,
    reservation_id TEXT REFERENCES budget_reservations(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL,
    pool_id TEXT,
    envelope_id TEXT,
    event_kind TEXT NOT NULL,
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    payload_json TEXT NOT NULL DEFAULT '{}',
    actor_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_budget_ledger_events_reservation
    ON budget_ledger_events(reservation_id, created_at);

CREATE TRIGGER trg_budget_ledger_events_no_update
BEFORE UPDATE ON budget_ledger_events
BEGIN
    SELECT RAISE(ABORT, 'budget_ledger_events is append-only');
END;

CREATE TRIGGER trg_budget_ledger_events_no_delete
BEFORE DELETE ON budget_ledger_events
BEGIN
    SELECT RAISE(ABORT, 'budget_ledger_events is append-only');
END;
