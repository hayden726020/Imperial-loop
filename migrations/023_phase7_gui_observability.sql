-- Phase 7 P7-S1 唯一单份纯追加迁移（蓝图，DRAFT）
-- 契约：docs/contracts/phase7-gui-system-acceptance-contracts.md §2.3
-- 只新增对象，零 ALTER / 零 DROP / 零改写 001–022 任何字节。

CREATE TABLE workbench_conversations (
    conversation_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    thread_id TEXT NOT NULL UNIQUE REFERENCES event_threads(thread_id) ON DELETE RESTRICT,
    owner_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    visibility_scope TEXT NOT NULL CHECK (
        visibility_scope IN ('project_internal', 'personal_private')
    ),
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    last_message_seq INTEGER NOT NULL DEFAULT 0 CHECK (last_message_seq >= 0),
    last_message_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (length(trim(title)) BETWEEN 1 AND 200),
    CHECK (
        (last_message_seq = 0 AND last_message_at IS NULL)
        OR (last_message_seq > 0 AND last_message_at IS NOT NULL)
    )
);

CREATE TABLE team_channels (
    channel_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    thread_id TEXT NOT NULL UNIQUE REFERENCES event_threads(thread_id) ON DELETE RESTRICT,
    channel_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    visibility_scope TEXT NOT NULL DEFAULT 'channel_public'
        CHECK (visibility_scope = 'channel_public'),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (length(channel_key) BETWEEN 2 AND 64),
    CHECK (channel_key = lower(channel_key)),
    CHECK (channel_key NOT GLOB '*[^a-z0-9._-]*'),
    CHECK (channel_key GLOB '[a-z0-9]*'),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 100),
    UNIQUE (project_id, channel_key),
    UNIQUE (project_id, channel_id)
);

CREATE TABLE team_notifications (
    notification_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    channel_id TEXT NOT NULL,
    recipient_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    event_id TEXT NOT NULL REFERENCES router_inbox(event_id) ON DELETE RESTRICT,
    notification_kind TEXT NOT NULL CHECK (
        notification_kind IN (
            'handoff', 'review_submitted', 'acceptance_or_merge',
            'release_retestable', 'bug_closed', 'bug_reopened',
            'human_action_required', 'watchdog_blocked',
            'ownership_changed', 'approval_required'
        )
    ),
    dedupe_key TEXT NOT NULL,
    seq_id INTEGER NOT NULL CHECK (seq_id >= 1),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'delivered', 'read', 'dismissed')
    ),
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    read_at TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    CHECK (length(trim(dedupe_key)) BETWEEN 8 AND 200),
    CHECK (
        (status = 'pending' AND delivered_at IS NULL AND read_at IS NULL)
        OR (status = 'delivered' AND delivered_at IS NOT NULL AND read_at IS NULL)
        OR (status = 'read' AND delivered_at IS NOT NULL AND read_at IS NOT NULL)
        OR (status = 'dismissed' AND read_at IS NULL)
    ),
    UNIQUE (project_id, recipient_actor_id, dedupe_key),
    UNIQUE (project_id, recipient_actor_id, seq_id),
    FOREIGN KEY (project_id, channel_id)
        REFERENCES team_channels(project_id, channel_id) ON DELETE RESTRICT
);

CREATE TABLE notification_read_cursors (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    recipient_actor_id TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    channel_id TEXT NOT NULL,
    last_read_seq INTEGER NOT NULL DEFAULT 0 CHECK (last_read_seq >= 0),
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    PRIMARY KEY (project_id, recipient_actor_id, channel_id),
    FOREIGN KEY (project_id, channel_id)
        REFERENCES team_channels(project_id, channel_id) ON DELETE RESTRICT
);

CREATE TABLE task_links (
    link_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    parent_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    child_task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE RESTRICT,
    link_kind TEXT NOT NULL CHECK (
        link_kind IN ('subtask', 'dependency', 'follow_up', 'rework')
    ),
    created_by TEXT NOT NULL REFERENCES agent_identities(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (parent_task_id != child_task_id),
    UNIQUE (project_id, parent_task_id, child_task_id, link_kind)
);

CREATE INDEX idx_workbench_conversations_sidebar
    ON workbench_conversations(project_id, owner_actor_id, archived, pinned, updated_at);
CREATE INDEX idx_team_channels_project
    ON team_channels(project_id, status);
CREATE INDEX idx_team_notifications_inbox
    ON team_notifications(project_id, recipient_actor_id, status, seq_id);
CREATE INDEX idx_team_notifications_event
    ON team_notifications(event_id);
CREATE INDEX idx_notification_read_cursors_channel
    ON notification_read_cursors(project_id, channel_id);
CREATE INDEX idx_task_links_parent
    ON task_links(project_id, parent_task_id, link_kind);
CREATE INDEX idx_task_links_child
    ON task_links(project_id, child_task_id, link_kind);

CREATE TRIGGER trg_workbench_conversations_immutable
BEFORE UPDATE ON workbench_conversations
WHEN OLD.conversation_id != NEW.conversation_id
  OR OLD.project_id != NEW.project_id
  OR OLD.thread_id != NEW.thread_id
  OR OLD.owner_actor_id != NEW.owner_actor_id
  OR OLD.visibility_scope != NEW.visibility_scope
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_immutable_field');
END;

CREATE TRIGGER trg_workbench_conversations_version_monotonic
BEFORE UPDATE ON workbench_conversations
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_version_not_advanced');
END;

CREATE TRIGGER trg_workbench_conversations_last_msg_monotonic
BEFORE UPDATE OF last_message_seq ON workbench_conversations
WHEN NEW.last_message_seq < OLD.last_message_seq
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_last_message_seq_regression');
END;

CREATE TRIGGER trg_workbench_conversations_no_delete
BEFORE DELETE ON workbench_conversations
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_archive_only');
END;

CREATE TRIGGER trg_workbench_conversations_thread_integrity
BEFORE INSERT ON workbench_conversations
WHEN NOT EXISTS (
    SELECT 1 FROM event_threads
    WHERE thread_id = NEW.thread_id
      AND project_id = NEW.project_id
      AND thread_kind = 'conversation'
      AND visibility_scope = NEW.visibility_scope
)
OR EXISTS (SELECT 1 FROM team_channels WHERE thread_id = NEW.thread_id)
BEGIN
    SELECT RAISE(ABORT, 'workbench_conversation_thread_invalid');
END;

CREATE TRIGGER trg_team_channels_immutable
BEFORE UPDATE ON team_channels
WHEN OLD.channel_id != NEW.channel_id
  OR OLD.project_id != NEW.project_id
  OR OLD.thread_id != NEW.thread_id
  OR OLD.channel_key != NEW.channel_key
  OR OLD.visibility_scope != NEW.visibility_scope
  OR OLD.created_by != NEW.created_by
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'team_channel_immutable_field');
END;

CREATE TRIGGER trg_team_channels_version_monotonic
BEFORE UPDATE ON team_channels
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'team_channel_version_not_advanced');
END;

CREATE TRIGGER trg_team_channels_thread_integrity
BEFORE INSERT ON team_channels
WHEN NOT EXISTS (
    SELECT 1 FROM event_threads
    WHERE thread_id = NEW.thread_id
      AND project_id = NEW.project_id
      AND thread_kind = 'channel'
      AND visibility_scope = 'channel_public'
)
OR EXISTS (SELECT 1 FROM workbench_conversations WHERE thread_id = NEW.thread_id)
BEGIN
    SELECT RAISE(ABORT, 'team_channel_thread_invalid');
END;

CREATE TRIGGER trg_team_channels_no_delete
BEFORE DELETE ON team_channels
BEGIN
    SELECT RAISE(ABORT, 'team_channel_archive_only');
END;

CREATE TRIGGER trg_team_notifications_immutable
BEFORE UPDATE ON team_notifications
WHEN OLD.notification_id != NEW.notification_id
  OR OLD.project_id != NEW.project_id
  OR OLD.channel_id != NEW.channel_id
  OR OLD.recipient_actor_id != NEW.recipient_actor_id
  OR OLD.event_id != NEW.event_id
  OR OLD.notification_kind != NEW.notification_kind
  OR OLD.dedupe_key != NEW.dedupe_key
  OR OLD.seq_id != NEW.seq_id
  OR OLD.created_at != NEW.created_at
BEGIN
    SELECT RAISE(ABORT, 'team_notification_immutable_field');
END;

CREATE TRIGGER trg_team_notifications_insert_guard
BEFORE INSERT ON team_notifications
WHEN NEW.status != 'pending'
  OR NOT EXISTS (
      SELECT 1 FROM router_inbox
      WHERE event_id = NEW.event_id AND project_id = NEW.project_id
  )
BEGIN
    SELECT RAISE(ABORT, 'team_notification_insert_guard');
END;

-- 仅允许 pending→delivered|dismissed、delivered→read|dismissed 的正向跃迁；同态空写与状态回退一律拒绝。
CREATE TRIGGER trg_team_notifications_status_forward
BEFORE UPDATE OF status ON team_notifications
WHEN NOT (
    (OLD.status = 'pending' AND NEW.status IN ('delivered', 'dismissed'))
    OR (OLD.status = 'delivered' AND NEW.status IN ('read', 'dismissed'))
)
BEGIN
    SELECT RAISE(ABORT, 'team_notification_invalid_status_transition');
END;

CREATE TRIGGER trg_team_notifications_version_monotonic
BEFORE UPDATE ON team_notifications
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'team_notification_version_not_advanced');
END;

CREATE TRIGGER trg_team_notifications_no_delete
BEFORE DELETE ON team_notifications
BEGIN
    SELECT RAISE(ABORT, 'team_notification_append_only');
END;

CREATE TRIGGER trg_team_notifications_timestamps_immutable
BEFORE UPDATE ON team_notifications
WHEN (OLD.delivered_at IS NOT NULL AND (NEW.delivered_at IS NULL OR NEW.delivered_at != OLD.delivered_at))
  OR (OLD.read_at IS NOT NULL AND (NEW.read_at IS NULL OR NEW.read_at != OLD.read_at))
BEGIN
    SELECT RAISE(ABORT, 'team_notification_timestamp_immutable');
END;

CREATE TRIGGER trg_read_cursor_immutable
BEFORE UPDATE ON notification_read_cursors
WHEN OLD.project_id != NEW.project_id
  OR OLD.recipient_actor_id != NEW.recipient_actor_id
  OR OLD.channel_id != NEW.channel_id
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_immutable_field');
END;

CREATE TRIGGER trg_read_cursor_monotonic
BEFORE UPDATE OF last_read_seq ON notification_read_cursors
WHEN NEW.last_read_seq < OLD.last_read_seq
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_regression');
END;

CREATE TRIGGER trg_read_cursor_version_monotonic
BEFORE UPDATE ON notification_read_cursors
WHEN NEW.version < OLD.version + 1
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_version_not_advanced');
END;

CREATE TRIGGER trg_read_cursor_no_delete
BEFORE DELETE ON notification_read_cursors
BEGIN
    SELECT RAISE(ABORT, 'notification_read_cursor_no_delete');
END;

CREATE TRIGGER trg_task_links_no_update
BEFORE UPDATE ON task_links
BEGIN
    SELECT RAISE(ABORT, 'task_links_append_only');
END;

CREATE TRIGGER trg_task_links_no_delete
BEFORE DELETE ON task_links
BEGIN
    SELECT RAISE(ABORT, 'task_links_append_only');
END;

CREATE TRIGGER trg_task_links_project_integrity
BEFORE INSERT ON task_links
WHEN NOT EXISTS (
    SELECT 1 FROM tasks WHERE id = NEW.parent_task_id AND project_id = NEW.project_id
)
OR NOT EXISTS (
    SELECT 1 FROM tasks WHERE id = NEW.child_task_id AND project_id = NEW.project_id
)
BEGIN
    SELECT RAISE(ABORT, 'task_link_cross_project_forbidden');
END;
