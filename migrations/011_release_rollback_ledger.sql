CREATE TABLE release_builds (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    version_tag TEXT NOT NULL,
    git_commit_sha TEXT NOT NULL,
    merge_record_id TEXT REFERENCES merge_records(id) ON DELETE RESTRICT,
    artifact_uri TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    signature_ref TEXT NOT NULL,
    signature_status TEXT NOT NULL,
    platform_compat_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(version_tag)) BETWEEN 1 AND 200),
    CHECK (length(git_commit_sha) = 40 AND git_commit_sha = lower(git_commit_sha)),
    CHECK (length(artifact_sha256) = 64 AND artifact_sha256 = lower(artifact_sha256)),
    CHECK (length(trim(artifact_uri)) > 0),
    CHECK (length(trim(signature_ref)) > 0),
    CHECK (signature_status IN ('unverified', 'verified', 'revoked')),
    CHECK (status IN ('created', 'verified', 'failed', 'revoked')),
    CHECK (length(platform_compat_json) > 0),
    UNIQUE (project_id, version_tag)
);
CREATE INDEX idx_release_builds_project
    ON release_builds(project_id, created_at);

CREATE TABLE release_build_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    build_id TEXT NOT NULL REFERENCES release_builds(id) ON DELETE RESTRICT,
    event_type TEXT NOT NULL,
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (event_type IN ('created', 'verified', 'failed', 'revoked')),
    CHECK (from_status IN ('none', 'created', 'verified', 'failed', 'revoked')),
    CHECK (to_status IN ('created', 'verified', 'failed', 'revoked'))
);
CREATE INDEX idx_release_build_events_build
    ON release_build_events(build_id, created_at);

CREATE TABLE release_approvals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    build_id TEXT NOT NULL REFERENCES release_builds(id) ON DELETE RESTRICT,
    artifact_sha256 TEXT NOT NULL,
    target_env TEXT NOT NULL,
    release_level TEXT NOT NULL,
    approved_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    approval_ref TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (release_level = 'R3'),
    CHECK (target_env = 'production'),
    CHECK (length(artifact_sha256) = 64 AND artifact_sha256 = lower(artifact_sha256)),
    CHECK (length(trim(approval_ref)) > 0),
    UNIQUE (project_id, build_id, artifact_sha256, target_env, release_level)
);
CREATE INDEX idx_release_approvals_build
    ON release_approvals(build_id, created_at);

CREATE TABLE release_deployments (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    build_id TEXT NOT NULL REFERENCES release_builds(id) ON DELETE RESTRICT,
    target_env TEXT NOT NULL,
    release_level TEXT NOT NULL,
    artifact_sha256 TEXT NOT NULL,
    previous_build_id TEXT REFERENCES release_builds(id) ON DELETE RESTRICT,
    deployed_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    deployment_ref TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    deployed_at TEXT NOT NULL,
    CHECK (release_level IN ('R0', 'R1', 'R2', 'R3')),
    CHECK (length(artifact_sha256) = 64 AND artifact_sha256 = lower(artifact_sha256)),
    CHECK (length(trim(target_env)) > 0),
    CHECK (length(trim(deployment_ref)) > 0),
    UNIQUE (project_id, deployed_by, idempotency_key)
);
CREATE INDEX idx_release_deployments_env
    ON release_deployments(project_id, target_env, deployed_at);

CREATE TABLE release_rollbacks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    target_env TEXT NOT NULL,
    from_build_id TEXT NOT NULL REFERENCES release_builds(id) ON DELETE RESTRICT,
    target_build_id TEXT NOT NULL REFERENCES release_builds(id) ON DELETE RESTRICT,
    rollback_reason TEXT NOT NULL,
    rolled_back_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    rollback_ref TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (from_build_id != target_build_id),
    CHECK (length(trim(target_env)) > 0),
    CHECK (length(trim(rollback_reason)) > 0),
    CHECK (length(trim(rollback_ref)) > 0),
    UNIQUE (project_id, rolled_back_by, idempotency_key)
);
CREATE INDEX idx_release_rollbacks_env
    ON release_rollbacks(project_id, target_env, created_at);

CREATE TABLE environment_active_releases (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    target_env TEXT NOT NULL,
    active_build_id TEXT NOT NULL REFERENCES release_builds(id) ON DELETE RESTRICT,
    active_deployment_id TEXT NOT NULL REFERENCES release_deployments(id) ON DELETE RESTRICT,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(target_env)) > 0),
    UNIQUE (project_id, target_env)
);

CREATE TRIGGER trg_release_build_events_no_update
BEFORE UPDATE ON release_build_events
BEGIN SELECT RAISE(ABORT, 'release_build_events is append-only'); END;
CREATE TRIGGER trg_release_build_events_no_delete
BEFORE DELETE ON release_build_events
BEGIN SELECT RAISE(ABORT, 'release_build_events is append-only'); END;
CREATE TRIGGER trg_release_approvals_no_update
BEFORE UPDATE ON release_approvals
BEGIN SELECT RAISE(ABORT, 'release_approvals is append-only'); END;
CREATE TRIGGER trg_release_approvals_no_delete
BEFORE DELETE ON release_approvals
BEGIN SELECT RAISE(ABORT, 'release_approvals is append-only'); END;
CREATE TRIGGER trg_release_deployments_no_update
BEFORE UPDATE ON release_deployments
BEGIN SELECT RAISE(ABORT, 'release_deployments is append-only'); END;
CREATE TRIGGER trg_release_deployments_no_delete
BEFORE DELETE ON release_deployments
BEGIN SELECT RAISE(ABORT, 'release_deployments is append-only'); END;
CREATE TRIGGER trg_release_rollbacks_no_update
BEFORE UPDATE ON release_rollbacks
BEGIN SELECT RAISE(ABORT, 'release_rollbacks is append-only'); END;
CREATE TRIGGER trg_release_rollbacks_no_delete
BEFORE DELETE ON release_rollbacks
BEGIN SELECT RAISE(ABORT, 'release_rollbacks is append-only'); END;