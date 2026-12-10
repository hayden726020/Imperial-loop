-- 021_phase5_autonomy_selfhealing.sql
-- Phase 5 P5-S1 单份纯追加迁移（CORE-014 / CORE-015 / CORE-016 / CORE-019）。
-- 仅新增 4 张旁表、16 个具名唯一/部分唯一/查询索引与不可变/单向/
-- append-only 触发器；零 ALTER / DROP 既有对象，001-020 原字节不变。

CREATE TABLE node_lifecycle_states (
    node_id TEXT PRIMARY KEY REFERENCES workers(id) ON DELETE RESTRICT,
    lifecycle_state TEXT NOT NULL DEFAULT 'online' CHECK (
        lifecycle_state IN ('online', 'draining', 'offline')),
    share_paused INTEGER NOT NULL DEFAULT 0 CHECK (share_paused IN (0, 1)),
    share_paused_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    share_paused_at TEXT,
    share_pause_reason TEXT,
    max_concurrent_slots_override INTEGER CHECK (
        max_concurrent_slots_override IS NULL
        OR max_concurrent_slots_override >= 1),
    hard_slot_limit INTEGER CHECK (
        hard_slot_limit IS NULL OR hard_slot_limit >= 1),
    last_state_reason TEXT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (max_concurrent_slots_override IS NULL
           OR hard_slot_limit IS NULL
           OR max_concurrent_slots_override <= hard_slot_limit),
    CHECK (share_paused = 0
           OR (share_paused_by IS NOT NULL AND share_paused_at IS NOT NULL))
);
CREATE INDEX idx_node_lifecycle_state
    ON node_lifecycle_states(lifecycle_state, share_paused);

CREATE TABLE delegation_records (
    delegation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    parent_instance_id TEXT NOT NULL
        REFERENCES agent_instances(id) ON DELETE RESTRICT,
    child_instance_id TEXT NOT NULL
        REFERENCES agent_instances(id) ON DELETE RESTRICT,
    parent_mandate_id TEXT NOT NULL
        REFERENCES task_mandates(id) ON DELETE RESTRICT,
    child_mandate_id TEXT NOT NULL
        REFERENCES task_mandates(id) ON DELETE RESTRICT,
    depth INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 8),
    status TEXT NOT NULL DEFAULT 'granted' CHECK (
        status IN ('granted', 'closed')),
    decision_code TEXT,
    decision_sha256 TEXT NOT NULL CHECK (
        length(decision_sha256) = 64
        AND decision_sha256 NOT GLOB '*[^0-9a-f]*'),
    requested_budget_json TEXT NOT NULL DEFAULT '{}',
    granted_budget_json TEXT NOT NULL DEFAULT '{}',
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    closed_at TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (status = 'granted'
           OR (decision_code IS NOT NULL AND closed_at IS NOT NULL))
);
CREATE UNIQUE INDEX uq_delegation_project_idem
    ON delegation_records(project_id, idempotency_key);
CREATE UNIQUE INDEX uq_delegation_child_instance
    ON delegation_records(child_instance_id);
CREATE UNIQUE INDEX uq_delegation_child_mandate
    ON delegation_records(child_mandate_id);
CREATE INDEX idx_delegation_parent
    ON delegation_records(parent_instance_id, created_at);
CREATE INDEX idx_delegation_task
    ON delegation_records(task_id, depth);
CREATE INDEX idx_delegation_status
    ON delegation_records(status, created_at);

CREATE TABLE watchdog_findings (
    finding_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    async_tool_call_id TEXT
        REFERENCES async_tool_calls(call_id) ON DELETE RESTRICT,
    target_key TEXT NOT NULL CHECK (length(trim(target_key)) >= 1),
    finding_kind TEXT NOT NULL CHECK (
        finding_kind IN ('heartbeat_lost', 'resource_exceeded', 'lease_timeout',
                         'repeated_call', 'no_progress',
                         'external_side_effect_unknown', 'mandate_invalid')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (
        status IN ('open', 'recovering', 'recovered', 'blocked')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_retries INTEGER NOT NULL DEFAULT 3 CHECK (
        max_retries BETWEEN 1 AND 10),
    last_error_code TEXT,
    blocked_reason TEXT,
    evidence_ref TEXT,
    evidence_sha256 TEXT CHECK (
        evidence_sha256 IS NULL
        OR (length(evidence_sha256) = 64
            AND evidence_sha256 NOT GLOB '*[^0-9a-f]*')),
    semantic_diagnosis_ref TEXT,
    idempotency_key TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (task_id IS NOT NULL
           OR agent_instance_id IS NOT NULL
           OR session_id IS NOT NULL
           OR async_tool_call_id IS NOT NULL)
);
CREATE UNIQUE INDEX uq_watchdog_project_idem
    ON watchdog_findings(project_id, idempotency_key);
CREATE UNIQUE INDEX uq_active_watchdog_finding
    ON watchdog_findings(project_id, target_key, finding_kind)
    WHERE status IN ('open', 'recovering');
CREATE INDEX idx_watchdog_findings_status
    ON watchdog_findings(project_id, status, detected_at);
CREATE INDEX idx_watchdog_findings_task
    ON watchdog_findings(task_id, detected_at);
CREATE INDEX idx_watchdog_findings_async
    ON watchdog_findings(async_tool_call_id);

CREATE TABLE side_effect_checks (
    check_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    async_tool_call_id TEXT
        REFERENCES async_tool_calls(call_id) ON DELETE RESTRICT,
    agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    check_kind TEXT NOT NULL CHECK (
        check_kind IN ('process_terminated', 'remote_state',
                       'ledger_consistency')),
    expected_state TEXT NOT NULL,
    observed_state TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (
        verdict IN ('safe_to_retry', 'already_applied', 'unsafe', 'unknown')),
    evidence_ref TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL CHECK (
        length(evidence_sha256) = 64
        AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    idempotency_key TEXT NOT NULL,
    checked_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    checked_at TEXT NOT NULL
);
CREATE UNIQUE INDEX uq_side_effect_project_idem
    ON side_effect_checks(project_id, idempotency_key);
CREATE INDEX idx_side_effect_call
    ON side_effect_checks(async_tool_call_id, checked_at);
CREATE INDEX idx_side_effect_task
    ON side_effect_checks(task_id, checked_at);
CREATE INDEX idx_side_effect_verdict
    ON side_effect_checks(verdict, checked_at);

CREATE TRIGGER trg_node_lifecycle_states_immutable
BEFORE UPDATE ON node_lifecycle_states
FOR EACH ROW
WHEN NEW.node_id IS NOT OLD.node_id
  OR (NEW.lifecycle_state IS NOT OLD.lifecycle_state
      AND NOT (
          (OLD.lifecycle_state = 'online'
           AND NEW.lifecycle_state IN ('draining', 'offline'))
          OR (OLD.lifecycle_state = 'draining'
              AND NEW.lifecycle_state IN ('online', 'offline'))
          OR (OLD.lifecycle_state = 'offline'
              AND NEW.lifecycle_state = 'online'
              AND NEW.last_state_reason = 'new_boot')
      ))
  OR (NEW.share_paused = 1
      AND (NEW.share_paused_by IS NULL OR NEW.share_paused_at IS NULL))
BEGIN
    SELECT RAISE(ABORT, 'node_lifecycle_states lifecycle transition is invalid');
END;

CREATE TRIGGER trg_delegation_records_immutable
BEFORE UPDATE ON delegation_records
FOR EACH ROW
WHEN NEW.delegation_id IS NOT OLD.delegation_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.task_id IS NOT OLD.task_id
  OR NEW.revision_id IS NOT OLD.revision_id
  OR NEW.parent_instance_id IS NOT OLD.parent_instance_id
  OR NEW.child_instance_id IS NOT OLD.child_instance_id
  OR NEW.parent_mandate_id IS NOT OLD.parent_mandate_id
  OR NEW.child_mandate_id IS NOT OLD.child_mandate_id
  OR NEW.depth IS NOT OLD.depth
  OR NEW.decision_sha256 IS NOT OLD.decision_sha256
  OR NEW.requested_budget_json IS NOT OLD.requested_budget_json
  OR NEW.granted_budget_json IS NOT OLD.granted_budget_json
  OR NEW.idempotency_key IS NOT OLD.idempotency_key
  OR NEW.created_by IS NOT OLD.created_by
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.status IS NOT OLD.status
      AND NOT (OLD.status = 'granted' AND NEW.status = 'closed'))
  OR (NEW.status = 'closed'
      AND (NEW.decision_code IS NULL OR NEW.closed_at IS NULL))
BEGIN
    SELECT RAISE(ABORT, 'delegation_records identity columns are immutable');
END;
CREATE TRIGGER trg_delegation_records_no_delete
BEFORE DELETE ON delegation_records
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'delegation_records cannot be deleted');
END;

CREATE TRIGGER trg_watchdog_findings_immutable
BEFORE UPDATE ON watchdog_findings
FOR EACH ROW
WHEN NEW.finding_id IS NOT OLD.finding_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.task_id IS NOT OLD.task_id
  OR NEW.agent_instance_id IS NOT OLD.agent_instance_id
  OR NEW.session_id IS NOT OLD.session_id
  OR NEW.async_tool_call_id IS NOT OLD.async_tool_call_id
  OR NEW.target_key IS NOT OLD.target_key
  OR NEW.finding_kind IS NOT OLD.finding_kind
  OR NEW.max_retries IS NOT OLD.max_retries
  OR NEW.idempotency_key IS NOT OLD.idempotency_key
  OR NEW.detected_at IS NOT OLD.detected_at
  OR (NEW.status IS NOT OLD.status
      AND NOT (
          (OLD.status = 'open'
           AND NEW.status IN ('recovering', 'blocked'))
          OR (OLD.status = 'recovering'
              AND NEW.status IN ('recovered', 'blocked'))
      ))
BEGIN
    SELECT RAISE(ABORT, 'watchdog_findings identity columns are immutable');
END;
CREATE TRIGGER trg_watchdog_findings_no_delete
BEFORE DELETE ON watchdog_findings
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'watchdog_findings cannot be deleted');
END;

CREATE TRIGGER trg_side_effect_checks_no_update
BEFORE UPDATE ON side_effect_checks
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'side_effect_checks are append-only');
END;
CREATE TRIGGER trg_side_effect_checks_no_delete
BEFORE DELETE ON side_effect_checks
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'side_effect_checks are append-only');
END;
