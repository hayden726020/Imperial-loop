CREATE TABLE org_departments (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    department_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    max_active_agents INTEGER NOT NULL,
    allowed_tiers_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (department_key IN (
        'cabinet', 'grand_council', 'personnel', 'revenue', 'war',
        'works', 'justice', 'foreign', 'rites'
    )),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    CHECK (max_active_agents >= 0),
    CHECK (length(allowed_tiers_json) > 0),
    CHECK (status IN ('active', 'disabled')),
    CHECK (version >= 1),
    UNIQUE (project_id, department_key)
);
CREATE INDEX idx_org_departments_project
    ON org_departments(project_id, status);

CREATE TABLE org_agent_rosters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    department_id TEXT NOT NULL REFERENCES org_departments(id) ON DELETE RESTRICT,
    agent_identity_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    instance_id TEXT,
    position_key TEXT NOT NULL,
    capability_tier TEXT NOT NULL DEFAULT 'T1',
    certification_status TEXT NOT NULL DEFAULT 'pending',
    certified_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    certified_at TEXT,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(position_key)) BETWEEN 2 AND 64),
    CHECK (capability_tier IN ('T1', 'T2', 'T3', 'T4')),
    CHECK (certification_status IN ('pending', 'certified', 'suspended', 'revoked')),
    CHECK ((certified_by IS NULL) = (certified_at IS NULL)),
    CHECK (version >= 1),
    UNIQUE (project_id, department_id, agent_identity_id)
);
CREATE INDEX idx_org_agent_rosters_dept
    ON org_agent_rosters(project_id, department_id, certification_status);

CREATE TABLE org_certification_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    roster_id TEXT NOT NULL REFERENCES org_agent_rosters(id) ON DELETE RESTRICT,
    department_id TEXT NOT NULL REFERENCES org_departments(id) ON DELETE RESTRICT,
    department_key TEXT NOT NULL,
    agent_identity_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (from_status IN ('pending', 'certified', 'suspended', 'revoked')),
    CHECK (to_status IN ('pending', 'certified', 'suspended', 'revoked')),
    CHECK (from_status != to_status)
);
CREATE INDEX idx_org_certification_events_roster
    ON org_certification_events(roster_id, created_at);

CREATE TABLE account_pool_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    account_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    billing_mode TEXT NOT NULL,
    credential_ref TEXT NOT NULL,
    allowed_tiers_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    decided_at TEXT,
    decision_reason TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(account_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(provider)) BETWEEN 1 AND 100),
    CHECK (billing_mode IN ('subscription', 'api')),
    CHECK (length(trim(credential_ref)) BETWEEN 1 AND 200),
    CHECK (length(allowed_tiers_json) > 0),
    CHECK (length(decision_reason) <= 2000),
    CHECK (status IN ('pending', 'approved', 'rejected', 'revoked')),
    CHECK (
        (status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
        OR (status = 'approved' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)
        OR (status IN ('rejected', 'revoked')
            AND decided_by IS NOT NULL AND decided_at IS NOT NULL
            AND length(trim(decision_reason)) >= 8)
    ),
    CHECK (version >= 1),
    UNIQUE (project_id, account_key)
);
CREATE INDEX idx_account_pool_entries_project
    ON account_pool_entries(project_id, status);

CREATE TABLE quota_policies (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    department_key TEXT,
    daily_limit_units INTEGER NOT NULL,
    monthly_limit_units INTEGER NOT NULL,
    warn_ratio_pct INTEGER NOT NULL DEFAULT 80,
    allowed_tiers_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (department_key IS NULL OR department_key IN (
        'cabinet', 'grand_council', 'personnel', 'revenue', 'war',
        'works', 'justice', 'foreign', 'rites'
    )),
    CHECK (daily_limit_units >= 0),
    CHECK (monthly_limit_units >= 0),
    CHECK (warn_ratio_pct BETWEEN 1 AND 100),
    CHECK (length(allowed_tiers_json) > 0),
    CHECK (status IN ('active', 'disabled')),
    CHECK (version >= 1)
);
CREATE UNIQUE INDEX uq_quota_policies_dept
    ON quota_policies(project_id, department_key) WHERE department_key IS NOT NULL;
CREATE UNIQUE INDEX uq_quota_policies_default
    ON quota_policies(project_id) WHERE department_key IS NULL;

CREATE TABLE quota_usage_ledger (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    department_key TEXT,
    policy_id TEXT NOT NULL REFERENCES quota_policies(id) ON DELETE RESTRICT,
    agent_roster_id TEXT REFERENCES org_agent_rosters(id) ON DELETE RESTRICT,
    account_entry_id TEXT REFERENCES account_pool_entries(id) ON DELETE RESTRICT,
    model_tier TEXT NOT NULL,
    units INTEGER NOT NULL,
    usage_date TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (department_key IS NULL OR department_key IN (
        'cabinet', 'grand_council', 'personnel', 'revenue', 'war',
        'works', 'justice', 'foreign', 'rites'
    )),
    CHECK (model_tier IN ('D1', 'D2', 'D3', 'D4')),
    CHECK (units > 0),
    CHECK (length(usage_date) = 10),
    UNIQUE (project_id, recorded_by, idempotency_key)
);
CREATE INDEX idx_quota_usage_ledger_period
    ON quota_usage_ledger(project_id, department_key, usage_date);

CREATE TRIGGER trg_org_certification_events_no_update
BEFORE UPDATE ON org_certification_events
BEGIN SELECT RAISE(ABORT, 'org_certification_events is append-only'); END;
CREATE TRIGGER trg_org_certification_events_no_delete
BEFORE DELETE ON org_certification_events
BEGIN SELECT RAISE(ABORT, 'org_certification_events is append-only'); END;
CREATE TRIGGER trg_quota_usage_ledger_no_update
BEFORE UPDATE ON quota_usage_ledger
BEGIN SELECT RAISE(ABORT, 'quota_usage_ledger is append-only'); END;
CREATE TRIGGER trg_quota_usage_ledger_no_delete
BEFORE DELETE ON quota_usage_ledger
BEGIN SELECT RAISE(ABORT, 'quota_usage_ledger is append-only'); END;