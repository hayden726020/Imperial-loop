CREATE TABLE project_module_rules (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    module_key TEXT NOT NULL,
    path_prefixes_json TEXT NOT NULL,
    required_ci_checks_json TEXT NOT NULL,
    required_review_layers_json TEXT NOT NULL,
    min_merge_tier TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(module_key) BETWEEN 2 AND 64),
    CHECK (min_merge_tier IN ('M1', 'M2', 'M3')),
    UNIQUE (project_id, module_key)
);
CREATE INDEX idx_project_module_rules_project
    ON project_module_rules(project_id, module_key);

CREATE TABLE delivery_module_snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    head_sha TEXT NOT NULL,
    matched_modules_json TEXT NOT NULL,
    required_ci_checks_json TEXT NOT NULL,
    required_review_layers_json TEXT NOT NULL,
    min_merge_tier TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (min_merge_tier IN ('M1', 'M2', 'M3')),
    UNIQUE (delivery_id)
);
CREATE INDEX idx_delivery_module_snapshots_task
    ON delivery_module_snapshots(task_id, head_sha);

CREATE TABLE ci_check_results (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    head_sha TEXT NOT NULL,
    check_name TEXT NOT NULL,
    status TEXT NOT NULL,
    exit_code INTEGER,
    evidence_sha256 TEXT NOT NULL,
    run_ref TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    CHECK (status IN ('pending', 'passed', 'failed')),
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)),
    CHECK (status != 'passed' OR exit_code = 0),
    CHECK (status != 'failed' OR (exit_code IS NOT NULL AND exit_code != 0)),
    UNIQUE (delivery_id, check_name, head_sha)
);
CREATE INDEX idx_ci_check_results_delivery
    ON ci_check_results(delivery_id, check_name);

CREATE TABLE review_layer_results (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    review_id TEXT NOT NULL REFERENCES acceptance_reviews(id) ON DELETE RESTRICT,
    layer TEXT NOT NULL,
    verdict TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    reviewer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    evidence_sha256 TEXT NOT NULL,
    failure_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK (layer IN ('functional', 'security', 'architecture', 'regression')),
    CHECK (verdict IN ('passed', 'failed')),
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)),
    CHECK (
        (verdict = 'passed' AND failure_reason = '')
        OR (verdict = 'failed' AND length(trim(failure_reason)) > 0)
    ),
    UNIQUE (review_id, layer, reviewer_actor_id)
);
CREATE INDEX idx_review_layer_results_review
    ON review_layer_results(review_id, layer);

CREATE TABLE merge_approvals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    head_sha TEXT NOT NULL,
    revision_no INTEGER NOT NULL,
    approved_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    approval_ref TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (length(trim(approval_ref)) > 0),
    UNIQUE (task_id, delivery_id, head_sha, revision_no)
);
CREATE INDEX idx_merge_approvals_task
    ON merge_approvals(task_id, head_sha);

CREATE TRIGGER trg_delivery_module_snapshots_no_update
BEFORE UPDATE ON delivery_module_snapshots
BEGIN SELECT RAISE(ABORT, 'delivery_module_snapshots is append-only'); END;
CREATE TRIGGER trg_delivery_module_snapshots_no_delete
BEFORE DELETE ON delivery_module_snapshots
BEGIN SELECT RAISE(ABORT, 'delivery_module_snapshots is append-only'); END;
CREATE TRIGGER trg_review_layer_results_no_update
BEFORE UPDATE ON review_layer_results
BEGIN SELECT RAISE(ABORT, 'review_layer_results is append-only'); END;
CREATE TRIGGER trg_review_layer_results_no_delete
BEFORE DELETE ON review_layer_results
BEGIN SELECT RAISE(ABORT, 'review_layer_results is append-only'); END;
CREATE TRIGGER trg_merge_approvals_no_update
BEFORE UPDATE ON merge_approvals
BEGIN SELECT RAISE(ABORT, 'merge_approvals is append-only'); END;
CREATE TRIGGER trg_merge_approvals_no_delete
BEFORE DELETE ON merge_approvals
BEGIN SELECT RAISE(ABORT, 'merge_approvals is append-only'); END;