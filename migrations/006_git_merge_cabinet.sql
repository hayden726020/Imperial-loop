CREATE TABLE git_deliveries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    attempt_id TEXT NOT NULL REFERENCES execution_attempts(id) ON DELETE RESTRICT,
    base_sha TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    worktree_ref TEXT NOT NULL,
    changed_files_json TEXT NOT NULL,
    diff_summary TEXT NOT NULL,
    pr_number INTEGER,
    pr_url TEXT,
    submitted_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    delivery_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (length(base_sha) = 40 AND base_sha = lower(base_sha)),
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (head_sha != base_sha),
    CHECK (lower(branch_name) NOT IN ('main', 'master')),
    CHECK (pr_number IS NULL OR pr_number > 0),
    CHECK (length(delivery_sha256) = 64 AND delivery_sha256 = lower(delivery_sha256)),
    UNIQUE (project_id, submitted_by, task_id, idempotency_key)
);
CREATE INDEX idx_git_deliveries_task ON git_deliveries(task_id, revision_id, created_at);
CREATE INDEX idx_git_deliveries_project ON git_deliveries(project_id, created_at);

CREATE TABLE merge_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    merge_level TEXT NOT NULL,
    target_branch TEXT NOT NULL,
    expected_base_sha TEXT NOT NULL,
    head_sha TEXT NOT NULL,
    merge_sha TEXT NOT NULL,
    xingbu_review_ref TEXT NOT NULL,
    xingbu_verdict TEXT NOT NULL,
    ci_check_summary TEXT NOT NULL,
    m3_approval_ref TEXT,
    merged_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    merge_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (merge_level IN ('M1', 'M2', 'M3')),
    CHECK (length(expected_base_sha) = 40 AND expected_base_sha = lower(expected_base_sha)),
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)),
    CHECK (length(merge_sha) = 40 AND merge_sha = lower(merge_sha)),
    CHECK (merge_sha != expected_base_sha),
    CHECK (xingbu_verdict = 'passed'),
    CHECK (
        (merge_level = 'M3' AND m3_approval_ref IS NOT NULL AND length(trim(m3_approval_ref)) > 0)
        OR (merge_level != 'M3' AND m3_approval_ref IS NULL)
    ),
    CHECK (length(merge_sha256) = 64 AND merge_sha256 = lower(merge_sha256)),
    UNIQUE (task_id, revision_id, delivery_id),
    UNIQUE (project_id, merged_by, task_id, idempotency_key)
);
CREATE INDEX idx_merge_records_task ON merge_records(task_id, revision_id, created_at);
CREATE INDEX idx_merge_records_project ON merge_records(project_id, created_at);

CREATE TABLE cabinet_reports (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    revision_id TEXT NOT NULL REFERENCES task_revisions(id) ON DELETE RESTRICT,
    revision_no INTEGER NOT NULL,
    report_type TEXT NOT NULL,
    target_channel TEXT NOT NULL,
    summary TEXT NOT NULL,
    related_object_refs_json TEXT NOT NULL,
    reported_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    report_sha256 TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (report_type IN ('progress', 'blocked', 'merged', 'delivered')),
    CHECK (target_channel IN ('group_chat', 'direct_user')),
    CHECK (length(report_sha256) = 64 AND report_sha256 = lower(report_sha256)),
    UNIQUE (project_id, reported_by, task_id, idempotency_key)
);
CREATE INDEX idx_cabinet_reports_task ON cabinet_reports(task_id, revision_id, created_at);
CREATE INDEX idx_cabinet_reports_project ON cabinet_reports(project_id, created_at);

CREATE TRIGGER trg_git_deliveries_no_update
BEFORE UPDATE ON git_deliveries
BEGIN SELECT RAISE(ABORT, 'git_deliveries is append-only'); END;
CREATE TRIGGER trg_git_deliveries_no_delete
BEFORE DELETE ON git_deliveries
BEGIN SELECT RAISE(ABORT, 'git_deliveries is append-only'); END;
CREATE TRIGGER trg_merge_records_no_update
BEFORE UPDATE ON merge_records
BEGIN SELECT RAISE(ABORT, 'merge_records is append-only'); END;
CREATE TRIGGER trg_merge_records_no_delete
BEFORE DELETE ON merge_records
BEGIN SELECT RAISE(ABORT, 'merge_records is append-only'); END;
CREATE TRIGGER trg_cabinet_reports_no_update
BEFORE UPDATE ON cabinet_reports
BEGIN SELECT RAISE(ABORT, 'cabinet_reports is append-only'); END;
CREATE TRIGGER trg_cabinet_reports_no_delete
BEFORE DELETE ON cabinet_reports
BEGIN SELECT RAISE(ABORT, 'cabinet_reports is append-only'); END;