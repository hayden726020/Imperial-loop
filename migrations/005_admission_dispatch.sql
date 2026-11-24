CREATE TABLE execution_channels (
    channel_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    channel_type TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_tier TEXT NOT NULL,
    license_mode TEXT NOT NULL,
    quota_status TEXT NOT NULL,
    remaining_units INTEGER,
    owner_approved INTEGER NOT NULL,
    status TEXT NOT NULL,
    updated_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (channel_type IN ('cli', 'api')),
    CHECK (model_tier IN ('D1', 'D2', 'D3', 'D4')),
    CHECK (license_mode IN ('free_local', 'owner_subscription', 'api_metered', 'unknown')),
    CHECK (quota_status IN ('available', 'low', 'exhausted', 'unknown')),
    CHECK (owner_approved IN (0, 1)),
    CHECK (status IN ('active', 'disabled')),
    CHECK (version >= 1),
    CHECK (
        (quota_status = 'unknown' AND remaining_units IS NULL)
        OR (quota_status IN ('available', 'low') AND remaining_units IS NOT NULL AND remaining_units > 0)
        OR (quota_status = 'exhausted' AND remaining_units IS NOT NULL AND remaining_units = 0)
    ),
    UNIQUE (project_id, name)
);

CREATE INDEX idx_execution_channels_project
    ON execution_channels(project_id, status, quota_status);
CREATE INDEX idx_execution_channels_tier
    ON execution_channels(project_id, model_tier, status);

CREATE TABLE admission_decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    task_difficulty TEXT NOT NULL,
    decision TEXT NOT NULL,
    selected_channel_id TEXT REFERENCES execution_channels(channel_id) ON DELETE RESTRICT,
    candidate_channel_ids_json TEXT NOT NULL,
    considered_channel_ids_json TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    reason_codes_json TEXT NOT NULL,
    selection_rule TEXT NOT NULL,
    decision_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (task_difficulty IN ('D1', 'D2', 'D3', 'D4')),
    CHECK (decision IN ('admitted', 'waiting_quota')),
    CHECK (
        (decision = 'admitted' AND selected_channel_id IS NOT NULL AND reason_code = 'admitted')
        OR (decision = 'waiting_quota' AND selected_channel_id IS NULL AND reason_code != 'admitted')
    ),
    CHECK (length(decision_sha256) = 64 AND decision_sha256 = lower(decision_sha256)),
    UNIQUE (project_id, created_by, task_id, idempotency_key)
);

CREATE INDEX idx_admission_decisions_task
    ON admission_decisions(task_id, revision_id, created_at);
CREATE INDEX idx_admission_decisions_project
    ON admission_decisions(project_id, created_at);

CREATE TABLE sub_prd_admissions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    core_ids_json TEXT NOT NULL,
    goal TEXT NOT NULL,
    non_goals_json TEXT NOT NULL,
    inherited_constraints_json TEXT NOT NULL,
    acceptance_criteria_json TEXT NOT NULL,
    doc_path TEXT NOT NULL,
    doc_sha256 TEXT NOT NULL,
    admission_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (length(doc_sha256) = 64 AND doc_sha256 = lower(doc_sha256)),
    CHECK (length(admission_sha256) = 64 AND admission_sha256 = lower(admission_sha256)),
    UNIQUE (project_id, created_by, task_id, idempotency_key)
);

CREATE INDEX idx_sub_prd_admissions_task
    ON sub_prd_admissions(task_id, revision_id, created_at);
CREATE INDEX idx_sub_prd_admissions_project
    ON sub_prd_admissions(project_id, created_at);

CREATE TRIGGER trg_admission_decisions_no_update
BEFORE UPDATE ON admission_decisions
BEGIN SELECT RAISE(ABORT, 'admission_decisions is append-only'); END;

CREATE TRIGGER trg_admission_decisions_no_delete
BEFORE DELETE ON admission_decisions
BEGIN SELECT RAISE(ABORT, 'admission_decisions is append-only'); END;

CREATE TRIGGER trg_sub_prd_admissions_no_update
BEFORE UPDATE ON sub_prd_admissions
BEGIN SELECT RAISE(ABORT, 'sub_prd_admissions is append-only'); END;

CREATE TRIGGER trg_sub_prd_admissions_no_delete
BEFORE DELETE ON sub_prd_admissions
BEGIN SELECT RAISE(ABORT, 'sub_prd_admissions is append-only'); END;