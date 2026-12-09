-- 020_phase4_memory_context.sql
-- Phase 4 P4-S1 单份纯追加迁移（CORE-011 / CORE-018）。
-- 仅新增 7 张旁表、8 个具名唯一索引、5 个查询索引与不可变/单向/
-- append-only 触发器；零 ALTER/DROP 既有对象，001-019 原字节不变。

CREATE TABLE memory_artifacts (
    artifact_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    event_id TEXT REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    artifact_kind TEXT NOT NULL CHECK (
        artifact_kind IN ('raw', 'spill', 'checkpoint', 'handoff',
                          'recall_view', 'knowledge_candidate')),
    storage_mode TEXT NOT NULL DEFAULT 'inline' CHECK (
        storage_mode IN ('inline', 'spill')),
    storage_ref TEXT NOT NULL,
    storage_sha256 TEXT NOT NULL CHECK (
        length(storage_sha256) = 64
        AND storage_sha256 NOT GLOB '*[^0-9a-f]*'),
    raw_preserved INTEGER NOT NULL DEFAULT 1 CHECK (raw_preserved = 1),
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    token_estimate INTEGER CHECK (
        token_estimate IS NULL OR token_estimate >= 0),
    measurement_kind TEXT NOT NULL DEFAULT 'unknown' CHECK (
        measurement_kind IN ('actual', 'estimated', 'unknown')),
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'channel_public',
                             'personal_private', 'restricted_test')),
    retention_class TEXT NOT NULL CHECK (
        retention_class IN ('ephemeral', 'session', 'task', 'project',
                            'permanent')),
    ttl_at TEXT,
    credential_scan TEXT NOT NULL DEFAULT 'clean' CHECK (
        credential_scan = 'clean'),
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE UNIQUE INDEX uq_memory_artifacts_project_idem
    ON memory_artifacts(project_id, idempotency_key);
CREATE INDEX idx_memory_artifacts_scope
    ON memory_artifacts(project_id, visibility_scope, artifact_kind, created_at);
CREATE INDEX idx_memory_artifacts_task ON memory_artifacts(task_id);
CREATE INDEX idx_memory_artifacts_session ON memory_artifacts(session_id);

CREATE TABLE memory_references (
    mem_ref_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_artifact_id TEXT NOT NULL
        REFERENCES memory_artifacts(artifact_id) ON DELETE RESTRICT,
    target_object_type TEXT NOT NULL CHECK (
        target_object_type IN ('memory_artifact', 'event', 'thread', 'task',
                               'revision', 'agent_instance', 'agent_session',
                               'async_tool', 'delivery', 'evidence', 'audit',
                               'git_delivery', 'knowledge_entry', 'skill')),
    target_object_id TEXT NOT NULL,
    relation TEXT NOT NULL CHECK (
        relation IN ('derived_from', 'spill_of', 'recall', 'checkpoint',
                     'handoff', 'knowledge_candidate', 'correlation')),
    created_at TEXT NOT NULL,
    CHECK (NOT (target_object_type = 'memory_artifact'
                AND target_object_id = source_artifact_id))
);
CREATE UNIQUE INDEX uq_memory_references_edge
    ON memory_references(project_id, source_artifact_id, target_object_type,
                         target_object_id, relation);
CREATE INDEX idx_memory_references_source
    ON memory_references(source_artifact_id, created_at);
CREATE INDEX idx_memory_references_target
    ON memory_references(target_object_type, target_object_id, created_at);

CREATE TABLE context_assessments (
    assessment_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT REFERENCES task_revisions(id) ON DELETE RESTRICT,
    scope_score INTEGER NOT NULL CHECK (scope_score BETWEEN 0 AND 3),
    dependency_score INTEGER NOT NULL CHECK (dependency_score BETWEEN 0 AND 3),
    clarity_score INTEGER NOT NULL CHECK (clarity_score BETWEEN 0 AND 3),
    verification_score INTEGER NOT NULL CHECK (
        verification_score BETWEEN 0 AND 3),
    difficulty TEXT NOT NULL CHECK (difficulty IN ('D1', 'D2', 'D3', 'D4')),
    evidence_complete INTEGER NOT NULL CHECK (evidence_complete IN (0, 1)),
    policy_version TEXT NOT NULL,
    superseded_by TEXT REFERENCES context_assessments(assessment_id)
        ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE UNIQUE INDEX uq_context_assessments_project_idem
    ON context_assessments(project_id, idempotency_key);
CREATE UNIQUE INDEX uq_active_assessment_per_task_rev
    ON context_assessments(task_id, IFNULL(revision_id, ''))
    WHERE superseded_by IS NULL;

CREATE TABLE session_budget_configs (
    config_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    difficulty TEXT NOT NULL CHECK (difficulty IN ('D1', 'D2', 'D3', 'D4')),
    context_capacity_tokens INTEGER NOT NULL CHECK (
        context_capacity_tokens BETWEEN 1024 AND 2097152),
    output_reserve_tokens INTEGER NOT NULL CHECK (
        output_reserve_tokens >= 0),
    soft_compress_ratio INTEGER NOT NULL CHECK (
        soft_compress_ratio BETWEEN 1 AND 99),
    hard_rotate_ratio INTEGER NOT NULL CHECK (
        hard_rotate_ratio BETWEEN 1 AND 100),
    policy_version TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (soft_compress_ratio < hard_rotate_ratio),
    CHECK (output_reserve_tokens < context_capacity_tokens),
    CHECK ((context_capacity_tokens * hard_rotate_ratio) / 100
           <= context_capacity_tokens - output_reserve_tokens)
);
CREATE UNIQUE INDEX uq_session_budget_configs_profile_difficulty_policy
    ON session_budget_configs(project_id, profile_id, difficulty,
                              policy_version);

CREATE TABLE session_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    session_id TEXT NOT NULL REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    artifact_id TEXT NOT NULL REFERENCES memory_artifacts(artifact_id)
        ON DELETE RESTRICT,
    checkpoint_seq INTEGER NOT NULL CHECK (checkpoint_seq >= 1),
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);
CREATE UNIQUE INDEX uq_session_checkpoints_session_seq
    ON session_checkpoints(session_id, checkpoint_seq);
CREATE UNIQUE INDEX uq_session_checkpoints_project_idem
    ON session_checkpoints(project_id, idempotency_key);

CREATE TABLE session_context_states (
    session_id TEXT PRIMARY KEY
        REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    profile_id TEXT NOT NULL REFERENCES agent_profiles(id) ON DELETE RESTRICT,
    difficulty TEXT NOT NULL CHECK (difficulty IN ('D1', 'D2', 'D3', 'D4')),
    config_id TEXT REFERENCES session_budget_configs(config_id)
        ON DELETE RESTRICT,
    context_capacity_tokens INTEGER NOT NULL CHECK (
        context_capacity_tokens >= 1024),
    output_reserve_tokens INTEGER NOT NULL CHECK (
        output_reserve_tokens >= 0),
    soft_compress_tokens INTEGER NOT NULL CHECK (
        soft_compress_tokens >= 0),
    hard_rotate_tokens INTEGER NOT NULL CHECK (hard_rotate_tokens >= 1),
    used_tokens INTEGER NOT NULL DEFAULT 0 CHECK (used_tokens >= 0),
    conservative_upper_bound_tokens INTEGER CHECK (
        conservative_upper_bound_tokens IS NULL
        OR conservative_upper_bound_tokens >= used_tokens),
    measurement_kind TEXT NOT NULL DEFAULT 'unknown' CHECK (
        measurement_kind IN ('actual', 'estimated', 'unknown')),
    state TEXT NOT NULL DEFAULT 'normal' CHECK (
        state IN ('normal', 'compress_pending', 'rotation_required',
                  'rotated', 'blocked')),
    last_checkpoint_id TEXT REFERENCES session_checkpoints(checkpoint_id)
        ON DELETE RESTRICT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (soft_compress_tokens < hard_rotate_tokens),
    CHECK (hard_rotate_tokens <= context_capacity_tokens
           - output_reserve_tokens),
    CHECK (used_tokens <= context_capacity_tokens)
);

CREATE TABLE session_handoff_packets (
    handoff_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT REFERENCES task_revisions(id) ON DELETE RESTRICT,
    mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT,
    previous_session_id TEXT NOT NULL
        REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    new_session_id TEXT NOT NULL
        REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    old_lease_end_proof TEXT NOT NULL,
    goal_acceptance_ref TEXT NOT NULL,
    git_sha TEXT NOT NULL,
    changed_refs_json TEXT NOT NULL DEFAULT '[]',
    evidence_refs_json TEXT NOT NULL DEFAULT '[]',
    unfinished_json TEXT NOT NULL DEFAULT '[]',
    environment_json TEXT NOT NULL DEFAULT '{}',
    knowledge_refs_json TEXT NOT NULL DEFAULT '[]',
    spill_refs_json TEXT NOT NULL DEFAULT '[]',
    pending_external_side_effects_json TEXT NOT NULL DEFAULT '[]',
    credential_scan TEXT NOT NULL DEFAULT 'clean' CHECK (
        credential_scan = 'clean'),
    recovery_status TEXT NOT NULL DEFAULT 'pending' CHECK (
        recovery_status IN ('pending', 'recovered', 'blocked')),
    blocked_reason TEXT,
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (recovery_status != 'blocked' OR blocked_reason IS NOT NULL)
);
CREATE UNIQUE INDEX uq_session_handoff_packets_project_idem
    ON session_handoff_packets(project_id, idempotency_key);

CREATE TRIGGER trg_memory_artifacts_immutable
BEFORE UPDATE ON memory_artifacts
FOR EACH ROW
WHEN NEW.artifact_id IS NOT OLD.artifact_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.artifact_kind IS NOT OLD.artifact_kind
  OR NEW.storage_sha256 IS NOT OLD.storage_sha256
  OR NEW.raw_preserved IS NOT OLD.raw_preserved
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.storage_mode IS NOT OLD.storage_mode
      AND NOT (OLD.storage_mode = 'inline' AND NEW.storage_mode = 'spill'))
BEGIN
    SELECT RAISE(ABORT, 'memory_artifacts identity columns are immutable');
END;

CREATE TRIGGER trg_memory_artifacts_delete_guard
BEFORE DELETE ON memory_artifacts
FOR EACH ROW
WHEN NOT (OLD.artifact_kind = 'recall_view'
          AND OLD.retention_class = 'ephemeral')
BEGIN
    SELECT RAISE(ABORT, 'memory_artifacts original content cannot be deleted');
END;

CREATE TRIGGER trg_memory_references_immutable
BEFORE UPDATE ON memory_references
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'memory_references are append-only');
END;

CREATE TRIGGER trg_memory_references_no_delete
BEFORE DELETE ON memory_references
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'memory_references are append-only');
END;

CREATE TRIGGER trg_context_assessments_immutable
BEFORE UPDATE ON context_assessments
FOR EACH ROW
WHEN NEW.assessment_id IS NOT OLD.assessment_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.task_id IS NOT OLD.task_id
  OR NEW.revision_id IS NOT OLD.revision_id
  OR NEW.scope_score IS NOT OLD.scope_score
  OR NEW.dependency_score IS NOT OLD.dependency_score
  OR NEW.clarity_score IS NOT OLD.clarity_score
  OR NEW.verification_score IS NOT OLD.verification_score
  OR NEW.difficulty IS NOT OLD.difficulty
  OR NEW.evidence_complete IS NOT OLD.evidence_complete
  OR NEW.policy_version IS NOT OLD.policy_version
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.superseded_by IS NOT OLD.superseded_by
      AND NOT (OLD.superseded_by IS NULL AND NEW.superseded_by IS NOT NULL))
BEGIN
    SELECT RAISE(ABORT, 'context_assessments identity columns are immutable');
END;

CREATE TRIGGER trg_session_budget_configs_immutable
BEFORE UPDATE ON session_budget_configs
FOR EACH ROW
WHEN NEW.config_id IS NOT OLD.config_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.profile_id IS NOT OLD.profile_id
  OR NEW.difficulty IS NOT OLD.difficulty
  OR NEW.policy_version IS NOT OLD.policy_version
  OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'session_budget_configs identity columns are immutable');
END;

CREATE TRIGGER trg_session_context_states_immutable
BEFORE UPDATE ON session_context_states
FOR EACH ROW
WHEN NEW.session_id IS NOT OLD.session_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.profile_id IS NOT OLD.profile_id
  OR NEW.difficulty IS NOT OLD.difficulty
  OR NEW.config_id IS NOT OLD.config_id
  OR NEW.context_capacity_tokens IS NOT OLD.context_capacity_tokens
  OR NEW.output_reserve_tokens IS NOT OLD.output_reserve_tokens
  OR NEW.soft_compress_tokens IS NOT OLD.soft_compress_tokens
  OR NEW.hard_rotate_tokens IS NOT OLD.hard_rotate_tokens
BEGIN
    SELECT RAISE(ABORT, 'session_context_states budget columns are immutable');
END;

CREATE TRIGGER trg_session_checkpoints_immutable
BEFORE UPDATE ON session_checkpoints
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'session_checkpoints are immutable');
END;

CREATE TRIGGER trg_session_checkpoints_no_delete
BEFORE DELETE ON session_checkpoints
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'session_checkpoints cannot be deleted');
END;

CREATE TRIGGER trg_session_handoff_packets_immutable
BEFORE UPDATE ON session_handoff_packets
FOR EACH ROW
WHEN NEW.handoff_id IS NOT OLD.handoff_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.task_id IS NOT OLD.task_id
  OR NEW.revision_id IS NOT OLD.revision_id
  OR NEW.mandate_id IS NOT OLD.mandate_id
  OR NEW.previous_session_id IS NOT OLD.previous_session_id
  OR NEW.new_session_id IS NOT OLD.new_session_id
  OR NEW.old_lease_end_proof IS NOT OLD.old_lease_end_proof
  OR NEW.goal_acceptance_ref IS NOT OLD.goal_acceptance_ref
  OR NEW.git_sha IS NOT OLD.git_sha
  OR NEW.changed_refs_json IS NOT OLD.changed_refs_json
  OR NEW.evidence_refs_json IS NOT OLD.evidence_refs_json
  OR NEW.unfinished_json IS NOT OLD.unfinished_json
  OR NEW.environment_json IS NOT OLD.environment_json
  OR NEW.knowledge_refs_json IS NOT OLD.knowledge_refs_json
  OR NEW.spill_refs_json IS NOT OLD.spill_refs_json
  OR NEW.pending_external_side_effects_json
     IS NOT OLD.pending_external_side_effects_json
  OR NEW.credential_scan IS NOT OLD.credential_scan
  OR NEW.idempotency_key IS NOT OLD.idempotency_key
  OR NEW.created_by IS NOT OLD.created_by
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.recovery_status IS NOT OLD.recovery_status
      AND NOT (OLD.recovery_status = 'pending'
               AND NEW.recovery_status IN ('recovered', 'blocked')))
BEGIN
    SELECT RAISE(ABORT, 'session_handoff_packets identity columns are immutable');
END;

CREATE TRIGGER trg_session_handoff_packets_no_delete
BEFORE DELETE ON session_handoff_packets
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'session_handoff_packets cannot be deleted');
END;
