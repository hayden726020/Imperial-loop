ALTER TABLE agent_identities ADD COLUMN actor_type TEXT NOT NULL DEFAULT 'agent_service';
UPDATE agent_identities SET actor_type = role WHERE role IN ('supreme_governor', 'developer', 'tester', 'agent_service', 'worker_service');
ALTER TABLE agent_identities ADD COLUMN token_hash TEXT;
CREATE UNIQUE INDEX idx_agent_identities_token_hash ON agent_identities(token_hash) WHERE token_hash IS NOT NULL;

CREATE TABLE project_memberships (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE CASCADE,
    project_role TEXT NOT NULL,
    granted_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(project_id, actor_id)
);
CREATE INDEX idx_project_memberships_actor ON project_memberships(actor_id, project_id);
CREATE INDEX idx_project_memberships_project ON project_memberships(project_id);

ALTER TABLE tasks ADD COLUMN created_by TEXT;
ALTER TABLE tasks ADD COLUMN owner_actor_id TEXT;
ALTER TABLE tasks ADD COLUMN build_status TEXT NOT NULL DEFAULT 'not_applicable';
ALTER TABLE tasks ADD COLUMN acceptance_status TEXT NOT NULL DEFAULT 'pending';

ALTER TABLE audit_events ADD COLUMN project_id TEXT;
CREATE INDEX idx_audit_project ON audit_events(project_id, id);