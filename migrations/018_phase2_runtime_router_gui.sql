-- Phase 2 P2-S1 single append-only migration: Router lightweight queue and
-- scope isolation schema (router_scope_sessions, router_inbox).
-- Frozen contract: docs/contracts/phase2-runtime-gui-p0-contracts.md §1.
-- No existing table, column, index, trigger or migration is rewritten.

CREATE TABLE router_scope_sessions (
    router_session_id TEXT PRIMARY KEY,
    scope_key TEXT NOT NULL UNIQUE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'channel_public',
                             'personal_private', 'restricted_test')
    ),
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE router_inbox (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    seq_id INTEGER NOT NULL UNIQUE,
    sender_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    permission_source TEXT NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    reference_refs_json TEXT NOT NULL DEFAULT '[]',
    scope_key TEXT NOT NULL,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'channel_public',
                             'personal_private', 'restricted_test')
    ),
    conversation_ref TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_ref TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK (
        length(payload_sha256) = 64
        AND payload_sha256 = lower(payload_sha256)
        AND payload_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'processing', 'done', 'failed', 'dead_letter')
    ),
    claim_owner TEXT,
    claim_at TEXT,
    lease_expires_at TEXT,
    fencing_token INTEGER NOT NULL DEFAULT 0 CHECK (fencing_token >= 0),
    batch_id TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    last_error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE UNIQUE INDEX uq_router_inbox_scope_idem
    ON router_inbox(scope_key, idempotency_key);
CREATE INDEX idx_router_inbox_claim
    ON router_inbox(scope_key, status, seq_id);
CREATE INDEX idx_router_inbox_lease
    ON router_inbox(status, lease_expires_at);
CREATE INDEX idx_router_inbox_batch
    ON router_inbox(batch_id);

CREATE TRIGGER trg_router_inbox_identity_immutable
BEFORE UPDATE ON router_inbox
WHEN OLD.event_id IS NOT NEW.event_id
     OR OLD.seq_id IS NOT NEW.seq_id
     OR OLD.scope_key IS NOT NEW.scope_key
     OR OLD.idempotency_key IS NOT NEW.idempotency_key
     OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT RAISE(ABORT, 'router_inbox identity is immutable'); END;

CREATE TRIGGER trg_router_scope_sessions_identity_immutable
BEFORE UPDATE ON router_scope_sessions
WHEN OLD.router_session_id IS NOT NEW.router_session_id
     OR OLD.scope_key IS NOT NEW.scope_key
BEGIN SELECT RAISE(ABORT, 'router_scope_sessions identity is immutable'); END;
