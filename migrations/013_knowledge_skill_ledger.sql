CREATE TABLE knowledge_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    knowledge_key TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    body TEXT NOT NULL,
    category TEXT NOT NULL,
    visibility_scope TEXT NOT NULL DEFAULT 'project',
    status TEXT NOT NULL DEFAULT 'draft',
    current_version_no INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(knowledge_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(title)) BETWEEN 1 AND 200),
    CHECK (length(summary) <= 2000),
    CHECK (length(body) <= 20000),
    CHECK (category IN ('project_knowledge', 'engineering_standard', 'lesson', 'skill_note')),
    CHECK (visibility_scope = 'project'),
    CHECK (status IN ('draft', 'pending', 'approved', 'deprecated', 'revoked')),
    CHECK (current_version_no >= 1),
    CHECK (version >= 1),
    UNIQUE (project_id, knowledge_key)
);
CREATE INDEX idx_knowledge_entries_project
    ON knowledge_entries(project_id, status, category);

CREATE TABLE knowledge_entry_versions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    entry_id TEXT NOT NULL REFERENCES knowledge_entries(id) ON DELETE RESTRICT,
    version_no INTEGER NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    body TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    change_reason TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (version_no >= 1),
    CHECK (length(trim(title)) BETWEEN 1 AND 200),
    CHECK (length(summary) <= 2000),
    CHECK (length(body) <= 20000),
    CHECK (length(content_sha256) = 64 AND content_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(change_reason)) >= 8),
    UNIQUE (entry_id, version_no)
);
CREATE INDEX idx_knowledge_entry_versions_entry
    ON knowledge_entry_versions(entry_id, version_no);

CREATE TABLE skills (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    skill_key TEXT NOT NULL,
    name TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    current_version_no INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (length(trim(skill_key)) BETWEEN 2 AND 64),
    CHECK (length(trim(name)) BETWEEN 1 AND 200),
    CHECK (length(summary) <= 2000),
    CHECK (status IN ('draft', 'pending', 'approved', 'active', 'rejected', 'deprecated', 'revoked')),
    CHECK (current_version_no >= 1),
    CHECK (version >= 1),
    UNIQUE (project_id, skill_key)
);
CREATE INDEX idx_skills_project
    ON skills(project_id, status);

CREATE TABLE skill_versions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE RESTRICT,
    version_no INTEGER NOT NULL,
    instruction TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    change_reason TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (version_no >= 1),
    CHECK (length(instruction) BETWEEN 1 AND 20000),
    CHECK (risk_level IN ('low', 'medium', 'high')),
    CHECK (length(content_sha256) = 64 AND content_sha256 NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(change_reason)) >= 8),
    UNIQUE (skill_id, version_no)
);
CREATE INDEX idx_skill_versions_skill
    ON skill_versions(skill_id, version_no);

CREATE TABLE skill_review_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    skill_id TEXT NOT NULL REFERENCES skills(id) ON DELETE RESTRICT,
    skill_version_no INTEGER NOT NULL,
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    reviewer_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK (skill_version_no >= 1),
    CHECK (from_status IN ('draft', 'pending', 'approved', 'active', 'rejected', 'deprecated', 'revoked')),
    CHECK (to_status IN ('draft', 'pending', 'approved', 'active', 'rejected', 'deprecated', 'revoked')),
    CHECK (from_status != to_status),
    CHECK (length(reason) <= 2000)
);
CREATE INDEX idx_skill_review_events_skill
    ON skill_review_events(skill_id, created_at);

CREATE TABLE knowledge_skill_refs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_version_no INTEGER NOT NULL,
    ref_type TEXT NOT NULL,
    ref_id TEXT NOT NULL,
    used_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK (source_type IN ('knowledge', 'skill')),
    CHECK (source_version_no >= 1),
    CHECK (ref_type IN ('task', 'bug_case', 'release', 'knowledge', 'skill')),
    CHECK (length(reason) <= 2000),
    UNIQUE (project_id, source_type, source_id, source_version_no, ref_type, ref_id)
);
CREATE INDEX idx_knowledge_skill_refs_source
    ON knowledge_skill_refs(project_id, source_type, source_id);
CREATE INDEX idx_knowledge_skill_refs_target
    ON knowledge_skill_refs(project_id, ref_type, ref_id);

CREATE TABLE knowledge_skill_events (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK (entity_type IN ('knowledge', 'skill')),
    CHECK (event_type IN ('submitted', 'approved', 'rejected', 'activated', 'deprecated', 'revoked')),
    CHECK (from_status IN ('draft', 'pending', 'approved', 'active', 'rejected', 'deprecated', 'revoked')),
    CHECK (to_status IN ('draft', 'pending', 'approved', 'active', 'rejected', 'deprecated', 'revoked')),
    CHECK (from_status != to_status),
    CHECK (length(reason) <= 2000)
);
CREATE INDEX idx_knowledge_skill_events_entity
    ON knowledge_skill_events(project_id, entity_type, entity_id, created_at);

CREATE TRIGGER trg_knowledge_entry_versions_no_update
BEFORE UPDATE ON knowledge_entry_versions
BEGIN SELECT RAISE(ABORT, 'knowledge_entry_versions is append-only'); END;
CREATE TRIGGER trg_knowledge_entry_versions_no_delete
BEFORE DELETE ON knowledge_entry_versions
BEGIN SELECT RAISE(ABORT, 'knowledge_entry_versions is append-only'); END;
CREATE TRIGGER trg_skill_versions_no_update
BEFORE UPDATE ON skill_versions
BEGIN SELECT RAISE(ABORT, 'skill_versions is append-only'); END;
CREATE TRIGGER trg_skill_versions_no_delete
BEFORE DELETE ON skill_versions
BEGIN SELECT RAISE(ABORT, 'skill_versions is append-only'); END;
CREATE TRIGGER trg_skill_review_events_no_update
BEFORE UPDATE ON skill_review_events
BEGIN SELECT RAISE(ABORT, 'skill_review_events is append-only'); END;
CREATE TRIGGER trg_skill_review_events_no_delete
BEFORE DELETE ON skill_review_events
BEGIN SELECT RAISE(ABORT, 'skill_review_events is append-only'); END;
CREATE TRIGGER trg_knowledge_skill_refs_no_update
BEFORE UPDATE ON knowledge_skill_refs
BEGIN SELECT RAISE(ABORT, 'knowledge_skill_refs is append-only'); END;
CREATE TRIGGER trg_knowledge_skill_refs_no_delete
BEFORE DELETE ON knowledge_skill_refs
BEGIN SELECT RAISE(ABORT, 'knowledge_skill_refs is append-only'); END;
CREATE TRIGGER trg_knowledge_skill_events_no_update
BEFORE UPDATE ON knowledge_skill_events
BEGIN SELECT RAISE(ABORT, 'knowledge_skill_events is append-only'); END;
CREATE TRIGGER trg_knowledge_skill_events_no_delete
BEFORE DELETE ON knowledge_skill_events
BEGIN SELECT RAISE(ABORT, 'knowledge_skill_events is append-only'); END;