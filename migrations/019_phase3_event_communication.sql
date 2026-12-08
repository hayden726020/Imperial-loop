-- Phase 3 P3-S1 single append-only migration: event/thread/subscription/
-- delivery/reference/async-tool schema (6 side tables).
-- Frozen contract: docs/contracts/phase3-event-communication-contracts.md
-- §1.2/§1.3; authorized by TR-P3-MIGRATION-ASSERTIONS-001.
-- Reuses router_inbox.event_id as the single event identity; no second
-- message system and no existing table/column/index/trigger is rewritten.

CREATE TABLE event_threads (
    thread_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'channel_public',
                             'personal_private', 'restricted_test')
    ),
    thread_kind TEXT NOT NULL CHECK (
        thread_kind IN ('environment', 'channel', 'conversation')
    ),
    thread_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE event_thread_events (
    event_id TEXT NOT NULL REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    thread_id TEXT NOT NULL REFERENCES event_threads(thread_id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'channel_public',
                             'personal_private', 'restricted_test')
    ),
    linked_at TEXT NOT NULL,
    PRIMARY KEY (event_id, thread_id)
);

CREATE TABLE event_subscriptions (
    subscription_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL REFERENCES event_threads(thread_id) ON DELETE RESTRICT,
    subscriber_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'channel_public',
                             'personal_private', 'restricted_test')
    ),
    mandate_id TEXT REFERENCES task_mandates(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'paused', 'revoked')
    ),
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE event_deliveries (
    delivery_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    subscription_id TEXT NOT NULL REFERENCES event_subscriptions(subscription_id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'waiting', 'delivered', 'acked',
                   'declined', 'failed', 'blocked', 'dead_letter')
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    idempotency_key TEXT NOT NULL,
    claim_owner TEXT REFERENCES agent_identities(id) ON DELETE RESTRICT,
    claim_at TEXT,
    lease_expires_at TEXT,
    next_retry_at TEXT,
    fencing_token INTEGER NOT NULL DEFAULT 0 CHECK (fencing_token >= 0),
    last_error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE TABLE event_references (
    ref_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_event_id TEXT REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    source_object_type TEXT NOT NULL CHECK (
        source_object_type IN ('event', 'thread', 'task', 'revision',
                               'agent_instance', 'agent_session', 'async_tool',
                               'delivery', 'evidence', 'audit', 'git_delivery')
    ),
    source_object_id TEXT NOT NULL,
    target_object_type TEXT NOT NULL CHECK (
        target_object_type IN ('event', 'thread', 'task', 'revision',
                               'agent_instance', 'agent_session', 'async_tool',
                               'delivery', 'evidence', 'audit', 'git_delivery')
    ),
    target_object_id TEXT NOT NULL,
    relation TEXT NOT NULL CHECK (
        relation IN ('causal', 'reply', 'evidence', 'thread', 'task',
                     'async_tool', 'correlation')
    ),
    created_at TEXT NOT NULL
);

CREATE TABLE async_tool_calls (
    call_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    event_id TEXT NOT NULL REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    task_id TEXT REFERENCES tasks(id) ON DELETE RESTRICT,
    agent_instance_id TEXT REFERENCES agent_instances(id) ON DELETE RESTRICT,
    session_id TEXT REFERENCES agent_sessions(id) ON DELETE RESTRICT,
    tool_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'running', 'completed', 'cancelled', 'failed')
    ),
    request_ref TEXT NOT NULL,
    request_sha256 TEXT NOT NULL CHECK (
        length(request_sha256) = 64
        AND request_sha256 = lower(request_sha256)
        AND request_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    result_ref TEXT,
    result_sha256 TEXT CHECK (
        result_sha256 IS NULL
        OR (length(result_sha256) = 64
            AND result_sha256 = lower(result_sha256)
            AND result_sha256 NOT GLOB '*[^0-9a-f]*')
    ),
    cancel_requested_at TEXT,
    fencing_token INTEGER NOT NULL DEFAULT 1 CHECK (fencing_token >= 1),
    idempotency_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1)
);

CREATE UNIQUE INDEX uq_event_threads_project_key
    ON event_threads(project_id, thread_key);
CREATE UNIQUE INDEX uq_event_subscriptions_thread_actor
    ON event_subscriptions(thread_id, subscriber_actor_id);
CREATE UNIQUE INDEX uq_event_deliveries_subscription_event
    ON event_deliveries(subscription_id, event_id);
CREATE UNIQUE INDEX uq_event_references_edge
    ON event_references(project_id, source_object_type, source_object_id,
                        target_object_type, target_object_id, relation);
CREATE UNIQUE INDEX uq_async_tool_calls_project_idem
    ON async_tool_calls(project_id, idempotency_key);

CREATE INDEX idx_event_deliveries_claim
    ON event_deliveries(status, lease_expires_at, project_id);
CREATE INDEX idx_event_deliveries_event
    ON event_deliveries(event_id);
CREATE INDEX idx_event_references_source
    ON event_references(source_object_type, source_object_id, created_at);
CREATE INDEX idx_event_references_target
    ON event_references(target_object_type, target_object_id, created_at);
CREATE INDEX idx_async_tool_calls_event
    ON async_tool_calls(event_id);
CREATE INDEX idx_async_tool_calls_status
    ON async_tool_calls(status, project_id);

CREATE TRIGGER trg_event_threads_identity_immutable
BEFORE UPDATE ON event_threads
WHEN OLD.thread_id IS NOT NEW.thread_id
     OR OLD.project_id IS NOT NEW.project_id
     OR OLD.thread_key IS NOT NEW.thread_key
     OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT RAISE(ABORT, 'event_threads identity is immutable'); END;

CREATE TRIGGER trg_event_thread_events_identity_immutable
BEFORE UPDATE ON event_thread_events
WHEN OLD.event_id IS NOT NEW.event_id
     OR OLD.thread_id IS NOT NEW.thread_id
     OR OLD.project_id IS NOT NEW.project_id
     OR OLD.visibility_scope IS NOT NEW.visibility_scope
     OR OLD.linked_at IS NOT NEW.linked_at
BEGIN SELECT RAISE(ABORT, 'event_thread_events identity is immutable'); END;

CREATE TRIGGER trg_event_subscriptions_identity_immutable
BEFORE UPDATE ON event_subscriptions
WHEN OLD.subscription_id IS NOT NEW.subscription_id
     OR OLD.thread_id IS NOT NEW.thread_id
     OR OLD.subscriber_actor_id IS NOT NEW.subscriber_actor_id
     OR OLD.project_id IS NOT NEW.project_id
     OR OLD.visibility_scope IS NOT NEW.visibility_scope
     OR OLD.created_by IS NOT NEW.created_by
     OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT RAISE(ABORT, 'event_subscriptions identity is immutable'); END;

CREATE TRIGGER trg_event_deliveries_identity_immutable
BEFORE UPDATE ON event_deliveries
WHEN OLD.delivery_id IS NOT NEW.delivery_id
     OR OLD.event_id IS NOT NEW.event_id
     OR OLD.subscription_id IS NOT NEW.subscription_id
     OR OLD.project_id IS NOT NEW.project_id
     OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT RAISE(ABORT, 'event_deliveries identity is immutable'); END;

CREATE TRIGGER trg_async_tool_calls_identity_immutable
BEFORE UPDATE ON async_tool_calls
WHEN OLD.call_id IS NOT NEW.call_id
     OR OLD.event_id IS NOT NEW.event_id
     OR OLD.project_id IS NOT NEW.project_id
     OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT RAISE(ABORT, 'async_tool_calls identity is immutable'); END;

CREATE TRIGGER trg_event_references_append_only
BEFORE UPDATE ON event_references
WHEN OLD.ref_id IS NOT NEW.ref_id
     OR OLD.project_id IS NOT NEW.project_id
     OR OLD.source_event_id IS NOT NEW.source_event_id
     OR OLD.source_object_type IS NOT NEW.source_object_type
     OR OLD.source_object_id IS NOT NEW.source_object_id
     OR OLD.target_object_type IS NOT NEW.target_object_type
     OR OLD.target_object_id IS NOT NEW.target_object_id
     OR OLD.relation IS NOT NEW.relation
     OR OLD.created_at IS NOT NEW.created_at
BEGIN SELECT RAISE(ABORT, 'event_references is append-only'); END;

CREATE TRIGGER trg_event_references_no_delete
BEFORE DELETE ON event_references
BEGIN SELECT RAISE(ABORT, 'event_references is append-only'); END;
