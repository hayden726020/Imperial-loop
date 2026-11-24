CREATE TABLE bug_cases (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    fingerprint_sha256 TEXT NOT NULL,
    module_key TEXT NOT NULL,
    dedup_key TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    report_count INTEGER NOT NULL DEFAULT 1,
    fix_round INTEGER NOT NULL DEFAULT 0,
    retest_fail_count INTEGER NOT NULL DEFAULT 0,
    current_fix_task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    reopened_from_case_id TEXT REFERENCES bug_cases(id) ON DELETE RESTRICT,
    closed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (status IN ('open', 'fixing', 'retesting', 'reopened', 'closed')),
    CHECK (length(fingerprint_sha256) = 64 AND fingerprint_sha256 = lower(fingerprint_sha256)),
    CHECK (length(trim(module_key)) BETWEEN 2 AND 64),
    CHECK (report_count >= 1 AND fix_round >= 0 AND retest_fail_count >= 0),
    CHECK (
        (status = 'closed' AND closed_at IS NOT NULL)
        OR (status != 'closed' AND closed_at IS NULL)
    )
);
CREATE UNIQUE INDEX uq_bug_cases_active_fingerprint
    ON bug_cases(project_id, fingerprint_sha256) WHERE status != 'closed';
CREATE INDEX idx_bug_cases_project_status ON bug_cases(project_id, status);
CREATE INDEX idx_bug_cases_fingerprint ON bug_cases(project_id, fingerprint_sha256);

CREATE TABLE bug_reports (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    module_key TEXT NOT NULL,
    symptom TEXT NOT NULL,
    error_signature TEXT NOT NULL,
    dedup_key TEXT NOT NULL DEFAULT '',
    target_env TEXT NOT NULL,
    fingerprint_sha256 TEXT NOT NULL,
    case_id TEXT NOT NULL REFERENCES bug_cases(id) ON DELETE RESTRICT,
    reporter_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (length(fingerprint_sha256) = 64 AND fingerprint_sha256 = lower(fingerprint_sha256)),
    CHECK (length(trim(module_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(target_env)) > 0),
    UNIQUE (project_id, reporter_actor_id, idempotency_key)
);
CREATE INDEX idx_bug_reports_case ON bug_reports(case_id, created_at);
CREATE INDEX idx_bug_reports_project ON bug_reports(project_id, created_at);

CREATE TABLE bug_case_fix_tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    bug_case_id TEXT NOT NULL REFERENCES bug_cases(id) ON DELETE RESTRICT,
    fix_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    fix_round INTEGER NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (fix_round >= 1),
    UNIQUE (bug_case_id, fix_round),
    UNIQUE (fix_task_id)
);
CREATE INDEX idx_bug_case_fix_tasks_case ON bug_case_fix_tasks(bug_case_id, fix_round);

CREATE TABLE bug_retest_records (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    bug_case_id TEXT NOT NULL REFERENCES bug_cases(id) ON DELETE RESTRICT,
    fix_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    retest_round INTEGER NOT NULL,
    delivery_id TEXT REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    verified_head_sha TEXT NOT NULL,
    target_env TEXT NOT NULL,
    verdict TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    tester_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    failure_reason TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (retest_round >= 1),
    CHECK (verdict IN ('passed', 'failed')),
    CHECK (length(verified_head_sha) = 40 AND verified_head_sha = lower(verified_head_sha)),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)),
    CHECK (length(trim(target_env)) > 0 AND length(trim(evidence_ref)) > 0),
    CHECK (
        (verdict = 'passed' AND failure_reason = '')
        OR (verdict = 'failed' AND length(trim(failure_reason)) > 0)
    ),
    UNIQUE (project_id, tester_actor_id, bug_case_id, idempotency_key),
    UNIQUE (bug_case_id, retest_round, tester_actor_id)
);
CREATE INDEX idx_bug_retest_records_case
    ON bug_retest_records(bug_case_id, retest_round);

CREATE TRIGGER trg_bug_reports_no_update
BEFORE UPDATE ON bug_reports
BEGIN SELECT RAISE(ABORT, 'bug_reports is append-only'); END;
CREATE TRIGGER trg_bug_reports_no_delete
BEFORE DELETE ON bug_reports
BEGIN SELECT RAISE(ABORT, 'bug_reports is append-only'); END;
CREATE TRIGGER trg_bug_case_fix_tasks_no_update
BEFORE UPDATE ON bug_case_fix_tasks
BEGIN SELECT RAISE(ABORT, 'bug_case_fix_tasks is append-only'); END;
CREATE TRIGGER trg_bug_case_fix_tasks_no_delete
BEFORE DELETE ON bug_case_fix_tasks
BEGIN SELECT RAISE(ABORT, 'bug_case_fix_tasks is append-only'); END;
CREATE TRIGGER trg_bug_retest_records_no_update
BEFORE UPDATE ON bug_retest_records
BEGIN SELECT RAISE(ABORT, 'bug_retest_records is append-only'); END;
CREATE TRIGGER trg_bug_retest_records_no_delete
BEFORE DELETE ON bug_retest_records
BEGIN SELECT RAISE(ABORT, 'bug_retest_records is append-only'); END;