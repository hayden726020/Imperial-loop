-- Phase 1 single append-only migration: lifecycle columns, ADR-08 increments
-- and schema support for P1-MIG-NEG-03 legacy lease gating.
-- Frozen contracts: phase1-core-d3d4-contracts.md §4.1.1 / §5.1-5.2 and
-- phase1-adr08-increments-contracts.md §1-§5.
-- No existing table, column, index, trigger or migration is rewritten.

-- 1. Core contract §5.1 / §5.2: dual-track legacy lease gating columns.
ALTER TABLE execution_leases
    ADD COLUMN mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT;
ALTER TABLE execution_leases
    ADD COLUMN budget_reservation_id TEXT REFERENCES budget_reservations(id) ON DELETE RESTRICT;
CREATE INDEX idx_execution_leases_mandate
    ON execution_leases(mandate_id);
CREATE INDEX idx_execution_leases_budget_reservation
    ON execution_leases(budget_reservation_id);

-- 2. Core contract §4.1.1: Task lifecycle columns.
ALTER TABLE tasks ADD COLUMN paused_from_status TEXT;
ALTER TABLE tasks ADD COLUMN pause_reason TEXT;
ALTER TABLE tasks ADD COLUMN cancellation_state TEXT NOT NULL DEFAULT 'none'
    CHECK (cancellation_state IN ('none', 'cancel_requested', 'stopping', 'terminated'));
ALTER TABLE tasks ADD COLUMN cancel_requested_at TEXT;
ALTER TABLE tasks ADD COLUMN cancel_terminated_at TEXT;
ALTER TABLE tasks ADD COLUMN cancel_side_effects_json TEXT;

-- 3. ADR-08 §1: capability evidence and append-only runtime admissions.
CREATE TABLE capability_evidence_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    capability_key TEXT NOT NULL CHECK (length(trim(capability_key)) BETWEEN 2 AND 64),
    executor_kind TEXT NOT NULL,
    model_id TEXT NOT NULL CHECK (length(trim(model_id)) BETWEEN 1 AND 128),
    env_fingerprint TEXT NOT NULL CHECK (length(trim(env_fingerprint)) BETWEEN 2 AND 128),
    verified_tools_json TEXT NOT NULL DEFAULT '[]',
    safety_test_passed INTEGER NOT NULL CHECK (safety_test_passed IN (0, 1)),
    certification_event_id TEXT REFERENCES org_certification_events(id) ON DELETE RESTRICT,
    evidence_ref TEXT NOT NULL CHECK (length(trim(evidence_ref)) > 0),
    evidence_sha256 TEXT NOT NULL CHECK (
        length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
    ),
    status TEXT NOT NULL DEFAULT 'verified'
        CHECK (status IN ('verified', 'expired', 'revoked')),
    verified_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    verified_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT,
    revoke_reason TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE INDEX idx_cap_evidence_match
    ON capability_evidence_records(project_id, profile_id, capability_key,
        executor_kind, model_id, env_fingerprint, status);

CREATE TABLE runtime_capability_admissions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    agent_instance_id TEXT NOT NULL REFERENCES agent_instances(id) ON DELETE RESTRICT,
    mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    executor_kind TEXT NOT NULL,
    model_id TEXT NOT NULL,
    env_fingerprint TEXT NOT NULL,
    required_capabilities_json TEXT NOT NULL DEFAULT '[]',
    matched_evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    verdict TEXT NOT NULL CHECK (verdict IN ('admitted', 'denied')),
    denial_code TEXT,
    decision_sha256 TEXT NOT NULL CHECK (
        length(decision_sha256) = 64 AND decision_sha256 = lower(decision_sha256)
    ),
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL
);
CREATE TRIGGER trg_runtime_capability_admissions_no_update
BEFORE UPDATE ON runtime_capability_admissions
BEGIN SELECT RAISE(ABORT, 'runtime_capability_admissions is append-only'); END;
CREATE TRIGGER trg_runtime_capability_admissions_no_delete
BEFORE DELETE ON runtime_capability_admissions
BEGIN SELECT RAISE(ABORT, 'runtime_capability_admissions is append-only'); END;

-- 4. ADR-08 §2: three-band priority, starvation guard and fairness state.
ALTER TABLE tasks ADD COLUMN priority_band TEXT NOT NULL DEFAULT 'normal'
    CHECK (priority_band IN ('urgent', 'normal', 'background'));
UPDATE tasks SET priority_band = CASE priority
    WHEN 'P0' THEN 'urgent'
    WHEN 'P1' THEN 'normal'
    WHEN 'P2' THEN 'normal'
    WHEN 'P3' THEN 'background'
    ELSE 'normal'
END;

ALTER TABLE worker_pool_queue ADD COLUMN priority_band TEXT NOT NULL DEFAULT 'normal'
    CHECK (priority_band IN ('urgent', 'normal', 'background'));
ALTER TABLE worker_pool_queue ADD COLUMN starvation_promoted INTEGER NOT NULL DEFAULT 0
    CHECK (starvation_promoted IN (0, 1));
UPDATE worker_pool_queue SET priority_band = CASE priority
    WHEN 'P0' THEN 'urgent'
    WHEN 'P1' THEN 'normal'
    WHEN 'P2' THEN 'normal'
    WHEN 'P3' THEN 'background'
    ELSE 'normal'
END;
CREATE INDEX idx_pool_queue_v2_band
    ON worker_pool_queue(project_id, status, priority_band, enqueued_at, id);

CREATE TABLE scheduler_fairness_states (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE RESTRICT,
    consecutive_non_background_dispatches INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_non_background_dispatches >= 0),
    max_non_background_streak INTEGER NOT NULL DEFAULT 4
        CHECK (max_non_background_streak >= 1),
    background_max_wait_seconds INTEGER NOT NULL DEFAULT 300
        CHECK (background_max_wait_seconds >= 1),
    last_background_dispatched_at TEXT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

-- 5. ADR-08 §3: orthogonal D/M/R targets on tasks.
ALTER TABLE tasks ADD COLUMN target_merge_risk TEXT NOT NULL DEFAULT 'M1'
    CHECK (target_merge_risk IN ('M1', 'M2', 'M3'));
ALTER TABLE tasks ADD COLUMN target_release_risk TEXT NOT NULL DEFAULT 'R0'
    CHECK (target_release_risk IN ('R0', 'R1', 'R2', 'R3'));

-- 6. ADR-08 §4: human ownership fields; backfill before immutable trigger.
ALTER TABLE tasks ADD COLUMN initiator_id TEXT
    REFERENCES agent_identities(id) ON DELETE RESTRICT;
ALTER TABLE tasks ADD COLUMN current_owner_id TEXT
    REFERENCES agent_identities(id) ON DELETE RESTRICT;
ALTER TABLE tasks ADD COLUMN origin_type TEXT NOT NULL DEFAULT 'human'
    CHECK (origin_type IN ('human', 'agent_event', 'subtask', 'bug_case'));
ALTER TABLE tasks ADD COLUMN origin_ref TEXT;
ALTER TABLE tasks ADD COLUMN owner_version INTEGER NOT NULL DEFAULT 1
    CHECK (owner_version >= 1);

UPDATE tasks SET initiator_id = created_by
    WHERE created_by IN (SELECT id FROM agent_identities WHERE kind = 'human');
UPDATE tasks SET current_owner_id = owner_actor_id
    WHERE owner_actor_id IN (SELECT id FROM agent_identities WHERE kind = 'human');
UPDATE tasks SET current_owner_id = initiator_id
    WHERE current_owner_id IS NULL AND initiator_id IS NOT NULL;

CREATE TRIGGER trg_tasks_initiator_immutable
BEFORE UPDATE ON tasks
WHEN OLD.initiator_id IS NOT NEW.initiator_id
BEGIN SELECT RAISE(ABORT, 'initiator_id is immutable'); END;

-- 7. ADR-08 §5: autonomous policy hard ceilings and unowned claim queue.
CREATE TABLE project_autonomous_policies (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disabled')),
    allowed_event_sources_json TEXT NOT NULL DEFAULT '[]',
    allowed_actions_json TEXT NOT NULL
        DEFAULT '["task.read", "revision.read", "ci.check.read"]',
    allowed_tools_json TEXT NOT NULL DEFAULT '["read_file"]',
    allowed_executors_json TEXT NOT NULL DEFAULT '["local_deterministic"]',
    allowed_path_prefixes_json TEXT NOT NULL DEFAULT '[]',
    max_difficulty TEXT NOT NULL DEFAULT 'D2'
        CHECK (max_difficulty IN ('D1', 'D2')),
    max_merge_risk TEXT NOT NULL DEFAULT 'M1'
        CHECK (max_merge_risk IN ('M0', 'M1')),
    max_release_risk TEXT NOT NULL DEFAULT 'R0'
        CHECK (max_release_risk IN ('R0', 'R1')),
    max_concurrent_slots INTEGER NOT NULL DEFAULT 1
        CHECK (max_concurrent_slots >= 1),
    max_calls INTEGER NOT NULL CHECK (max_calls >= 0),
    max_total_tokens INTEGER NOT NULL CHECK (max_total_tokens >= 0),
    max_cost_micros INTEGER NOT NULL DEFAULT 0 CHECK (max_cost_micros >= 0),
    escalation_timeout_seconds INTEGER NOT NULL DEFAULT 900
        CHECK (escalation_timeout_seconds >= 1),
    approved_by_human_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE unowned_claim_queue (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    escalation_reason TEXT NOT NULL CHECK (
        escalation_reason IN ('task_blocked', 'budget_warning',
            'human_decision_required', 'policy_ceiling_hit')
    ),
    cabinet_report_id TEXT NOT NULL REFERENCES cabinet_reports(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'awaiting_claim' CHECK (
        status IN ('awaiting_claim', 'timed_out_suspended', 'claimed', 'cancelled')
    ),
    escalated_at TEXT NOT NULL,
    timeout_at TEXT NOT NULL,
    suspended_at TEXT,
    claimed_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    claimed_at TEXT,
    resource_settlement_json TEXT NOT NULL DEFAULT '{}',
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE UNIQUE INDEX uq_active_unowned_claim_per_task
    ON unowned_claim_queue(task_id)
    WHERE status IN ('awaiting_claim', 'timed_out_suspended');