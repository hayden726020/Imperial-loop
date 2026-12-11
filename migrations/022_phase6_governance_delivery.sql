-- 022_phase6_governance_delivery.sql
-- Phase 6 P6-S1 单份纯追加迁移（CORE-007 / CORE-008 / CORE-009 / CORE-010
-- / CORE-011 / CORE-014 / CORE-015 / CORE-020）。
-- 仅新增 6 张旁表、10 个具名唯一/部分唯一/查询索引与
-- 不可变/单向/append-only 触发器；零 ALTER / DROP 既有对象，
-- 001-021 原字节不变。

CREATE TABLE remote_ci_evidence (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    head_sha TEXT NOT NULL,
    provider TEXT NOT NULL,
    run_id TEXT NOT NULL,
    check_name TEXT NOT NULL,
    conclusion TEXT NOT NULL,
    exit_code INTEGER,
    pr_number INTEGER,
    evidence_url TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (length(head_sha) = 40 AND head_sha = lower(head_sha)
           AND head_sha NOT GLOB '*[^0-9a-f]*'),
    CHECK (provider IN ('github_actions', 'gitea_actions', 'gitlab_ci', 'local_deterministic')),
    CHECK (conclusion IN ('success', 'failure', 'neutral', 'cancelled', 'skipped')),
    CHECK (length(trim(run_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(check_name)) BETWEEN 1 AND 200),
    CHECK (pr_number IS NULL OR pr_number > 0),
    CHECK (length(trim(evidence_url)) BETWEEN 1 AND 1000),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
           AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (conclusion != 'success' OR (exit_code IS NOT NULL AND exit_code = 0)),
    CHECK (conclusion NOT IN ('failure', 'cancelled')
           OR (exit_code IS NOT NULL AND exit_code != 0)),
    UNIQUE (project_id, delivery_id, check_name, head_sha, run_id)
);
CREATE INDEX idx_remote_ci_evidence_delivery
    ON remote_ci_evidence(delivery_id, head_sha, check_name);
CREATE INDEX idx_remote_ci_evidence_task
    ON remote_ci_evidence(task_id, created_at);
CREATE TRIGGER trg_remote_ci_evidence_no_update
BEFORE UPDATE ON remote_ci_evidence
BEGIN SELECT RAISE(ABORT, 'remote_ci_evidence is append-only'); END;
CREATE TRIGGER trg_remote_ci_evidence_no_delete
BEFORE DELETE ON remote_ci_evidence
BEGIN SELECT RAISE(ABORT, 'remote_ci_evidence is append-only'); END;

CREATE TABLE branch_protection_evidence (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    provider TEXT NOT NULL,
    repo_ref TEXT NOT NULL,
    branch TEXT NOT NULL,
    protected INTEGER NOT NULL,
    required_checks_json TEXT NOT NULL DEFAULT '[]',
    ruleset_ref TEXT,
    http_status INTEGER,
    verdict TEXT NOT NULL,
    reason_code TEXT NOT NULL DEFAULT '',
    evidence_ref TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    recorded_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    verified_at TEXT NOT NULL,
    CHECK (provider IN ('github', 'gitea', 'gitlab')),
    CHECK (length(trim(repo_ref)) BETWEEN 1 AND 200),
    CHECK (length(trim(branch)) BETWEEN 1 AND 200),
    CHECK (protected IN (0, 1)),
    CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
    CHECK (verdict IN ('protected', 'unprotected', 'unverifiable', 'blocked')),
    CHECK (verdict != 'protected' OR (protected = 1 AND http_status IS NOT NULL AND http_status = 200)),
    CHECK (verdict != 'unprotected' OR (protected = 0 AND http_status IS NOT NULL AND http_status = 200)),
    CHECK (verdict != 'unverifiable' OR (protected = 0 AND http_status IS NOT NULL AND http_status IN (401, 403, 404))),
    CHECK (verdict != 'blocked' OR (protected = 0 AND (http_status IS NULL
           OR http_status = 429 OR http_status BETWEEN 500 AND 599))),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
           AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(evidence_ref)) BETWEEN 1 AND 1000)
);
CREATE INDEX idx_branch_protection_evidence_project
    ON branch_protection_evidence(project_id, provider, branch, verified_at);
CREATE TRIGGER trg_branch_protection_evidence_no_update
BEFORE UPDATE ON branch_protection_evidence
BEGIN SELECT RAISE(ABORT, 'branch_protection_evidence is append-only'); END;
CREATE TRIGGER trg_branch_protection_evidence_no_delete
BEFORE DELETE ON branch_protection_evidence
BEGIN SELECT RAISE(ABORT, 'branch_protection_evidence is append-only'); END;

CREATE TABLE skill_security_reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE RESTRICT,
    skill_version_no INTEGER NOT NULL,
    review_level TEXT NOT NULL,
    verdict TEXT NOT NULL,
    findings_json TEXT NOT NULL DEFAULT '[]',
    evidence_ref TEXT NOT NULL,
    evidence_sha256 TEXT NOT NULL,
    reviewer_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (skill_version_no >= 1),
    CHECK (review_level IN ('S1', 'S2', 'S3')),
    CHECK (verdict IN ('passed', 'failed')),
    CHECK (length(evidence_sha256) = 64 AND evidence_sha256 = lower(evidence_sha256)
           AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(evidence_ref)) BETWEEN 1 AND 1000),
    CHECK (verdict != 'failed' OR length(trim(findings_json)) > 2),
    FOREIGN KEY (skill_id, skill_version_no)
        REFERENCES skill_versions(skill_id, version_no) ON DELETE RESTRICT,
    UNIQUE (project_id, skill_id, skill_version_no, review_level)
);
CREATE INDEX idx_skill_security_reviews_skill
    ON skill_security_reviews(skill_id, skill_version_no, review_level);
CREATE TRIGGER trg_skill_security_reviews_no_update
BEFORE UPDATE ON skill_security_reviews
BEGIN SELECT RAISE(ABORT, 'skill_security_reviews is append-only'); END;
CREATE TRIGGER trg_skill_security_reviews_no_delete
BEFORE DELETE ON skill_security_reviews
BEGIN SELECT RAISE(ABORT, 'skill_security_reviews is append-only'); END;

CREATE TABLE tool_registry_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    tool_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    tool_kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    credential_ref TEXT NOT NULL,
    scopes_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    status_reason TEXT,
    decided_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    decided_at TEXT,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(tool_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 200),
    CHECK (tool_kind IN ('tool', 'mcp')),
    CHECK (length(trim(provider)) BETWEEN 1 AND 100),
    CHECK (risk_level IN ('low', 'medium', 'high')),
    CHECK (length(trim(credential_ref)) BETWEEN 1 AND 200),
    CHECK (status IN ('pending', 'approved', 'disabled', 'revoked')),
    CHECK (status != 'revoked' OR (status_reason IS NOT NULL
           AND length(trim(status_reason)) >= 8)),
    CHECK (version >= 1),
    CHECK (
        (status = 'pending' AND decided_by IS NULL AND decided_at IS NULL)
        OR (status = 'approved' AND decided_by IS NOT NULL AND decided_at IS NOT NULL)
        OR (status IN ('disabled', 'revoked'))
    ),
    UNIQUE (project_id, tool_key)
);
CREATE INDEX idx_tool_registry_entries_project
    ON tool_registry_entries(project_id, tool_kind, status);
CREATE TRIGGER trg_tool_registry_entries_immutable
BEFORE UPDATE ON tool_registry_entries
FOR EACH ROW
WHEN NEW.id IS NOT OLD.id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.tool_key IS NOT OLD.tool_key
  OR NEW.tool_kind IS NOT OLD.tool_kind
  OR NEW.provider IS NOT OLD.provider
  OR NEW.risk_level IS NOT OLD.risk_level
  OR NEW.credential_ref IS NOT OLD.credential_ref
  OR NEW.scopes_json IS NOT OLD.scopes_json
  OR NEW.created_by IS NOT OLD.created_by
  OR NEW.created_at IS NOT OLD.created_at
  OR (NEW.status IS NOT OLD.status AND NOT (
      (OLD.status = 'pending' AND NEW.status IN ('approved', 'disabled', 'revoked'))
      OR (OLD.status = 'approved' AND NEW.status IN ('disabled', 'revoked'))
      OR (OLD.status = 'disabled' AND NEW.status IN ('approved', 'revoked'))
  ))
  OR (OLD.decided_by IS NOT NULL AND (NEW.decided_by IS NULL OR NEW.decided_at IS NULL))
BEGIN SELECT RAISE(ABORT, 'tool_registry_entries transition is invalid'); END;
CREATE TRIGGER trg_tool_registry_entries_no_delete
BEFORE DELETE ON tool_registry_entries
BEGIN SELECT RAISE(ABORT, 'tool_registry_entries cannot be deleted'); END;

CREATE TABLE tool_authorization_grants (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    tool_registry_id TEXT NOT NULL REFERENCES tool_registry_entries(id) ON DELETE RESTRICT,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    mandate_id TEXT NOT NULL REFERENCES task_mandates(id) ON DELETE RESTRICT,
    agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    action TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',
    granted_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    granted_at TEXT NOT NULL,
    expires_at TEXT,
    revoked_by TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    revoked_at TEXT,
    revoke_reason TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(action)) BETWEEN 2 AND 64),
    CHECK (status IN ('active', 'revoked', 'expired')),
    CHECK (version >= 1),
    CHECK (
        (status = 'revoked'
         AND revoked_by IS NOT NULL AND revoked_at IS NOT NULL
         AND length(trim(revoke_reason)) >= 8)
        OR (status != 'revoked'
            AND revoked_by IS NULL AND revoked_at IS NULL
            AND revoke_reason IS NULL)
    )
);
CREATE UNIQUE INDEX uq_active_tool_grant
    ON tool_authorization_grants(
        project_id, tool_registry_id, task_id, action,
        IFNULL(agent_instance_id, ''), IFNULL(session_id, ''))
    WHERE status = 'active';
CREATE INDEX idx_tool_authorization_grants_task
    ON tool_authorization_grants(task_id, status);
CREATE INDEX idx_tool_authorization_grants_mandate
    ON tool_authorization_grants(mandate_id, status);
CREATE TRIGGER trg_tool_authorization_grants_immutable
BEFORE UPDATE ON tool_authorization_grants
FOR EACH ROW
WHEN NEW.id IS NOT OLD.id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.tool_registry_id IS NOT OLD.tool_registry_id
  OR NEW.task_id IS NOT OLD.task_id
  OR NEW.mandate_id IS NOT OLD.mandate_id
  OR NEW.agent_instance_id IS NOT OLD.agent_instance_id
  OR NEW.session_id IS NOT OLD.session_id
  OR NEW.action IS NOT OLD.action
  OR NEW.scope_json IS NOT OLD.scope_json
  OR NEW.granted_by IS NOT OLD.granted_by
  OR NEW.granted_at IS NOT OLD.granted_at
  OR (NEW.status IS NOT OLD.status AND NOT (
      OLD.status = 'active' AND NEW.status IN ('revoked', 'expired')
  ))
BEGIN SELECT RAISE(ABORT, 'tool_authorization_grants transition is invalid'); END;
CREATE TRIGGER trg_tool_authorization_grants_no_delete
BEFORE DELETE ON tool_authorization_grants
BEGIN SELECT RAISE(ABORT, 'tool_authorization_grants cannot be deleted'); END;

CREATE TABLE bug_target_releases (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    bug_case_id TEXT NOT NULL REFERENCES bug_cases(id) ON DELETE RESTRICT,
    fix_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    fix_round INTEGER NOT NULL,
    delivery_id TEXT NOT NULL REFERENCES git_deliveries(id) ON DELETE RESTRICT,
    release_build_id TEXT REFERENCES release_builds(id) ON DELETE RESTRICT,
    version_tag TEXT NOT NULL,
    verified_head_sha TEXT NOT NULL,
    target_env TEXT NOT NULL,
    bound_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    bound_at TEXT NOT NULL,
    CHECK (fix_round >= 1),
    CHECK (length(trim(version_tag)) BETWEEN 1 AND 200),
    CHECK (length(trim(target_env)) BETWEEN 1 AND 200),
    CHECK (length(verified_head_sha) = 40 AND verified_head_sha = lower(verified_head_sha)
           AND verified_head_sha NOT GLOB '*[^0-9a-f]*'),
    UNIQUE (project_id, bug_case_id, fix_round, target_env)
);
CREATE INDEX idx_bug_target_releases_case
    ON bug_target_releases(bug_case_id, fix_round);
CREATE INDEX idx_bug_target_releases_delivery
    ON bug_target_releases(delivery_id, verified_head_sha);
CREATE TRIGGER trg_bug_target_releases_no_update
BEFORE UPDATE ON bug_target_releases
BEGIN SELECT RAISE(ABORT, 'bug_target_releases is append-only'); END;
CREATE TRIGGER trg_bug_target_releases_no_delete
BEFORE DELETE ON bug_target_releases
BEGIN SELECT RAISE(ABORT, 'bug_target_releases is append-only'); END;
