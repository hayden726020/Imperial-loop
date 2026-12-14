"""P7-S2 工作台会话与只读投影（team_chat 会话部分）。

实现冻结契约 §3.2.1 个人工作台 4 条服务入口与共享判定：
- ``create_workbench_conversation``
- ``list_workbench_conversations``
- ``update_workbench_conversation``
- ``list_conversation_messages``

写入口遵循 §3.1 固定校验顺序：身份预检 403 → 形式参数/空幂等键 422 →
项目/对象存在与归属 404 → 写授权 403 → 幂等回放 → CAS 409 → 写事务；
拒绝审计在退出写锁后独立落账。受限测试员在任何存在性查询前统一 404，
拒绝审计 ``project_id`` 恒为 NULL，不向目标项目写存在提示（§3.6）。
遵循 ADR-08 §5.2 内部核心模块约束。
"""
from __future__ import annotations

import hashlib
import json
import re

from sqlalchemy import func, select

from .models import (
    AgentIdentity,
    AgentProfile,
    EventReference,
    EventThread,
    EventThreadEvent,
    IdempotencyKey,
    MemoryArtifact,
    NotificationReadCursor,
    OrgAgentRoster,
    OrgDepartment,
    Project,
    ProjectMembership,
    RouterInbox,
    RouterScopeSession,
    Task,
    TeamChannel,
    TeamNotification,
    WorkbenchConversation,
)
from .service import (
    AGENT,
    DEVELOPER,
    SUPREME,
    TESTER,
    WORKER,
    ActorContext,
    DomainError,
    new_id,
    now,
)

_VISIBILITY = ("project_internal", "personal_private")
_CHANNEL_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
_NOTIFICATION_STATUSES = ("pending", "delivered", "read", "dismissed")
_NOTIFICATION_KINDS = (
    "handoff", "review_submitted", "acceptance_or_merge", "release_retestable",
    "bug_closed", "bug_reopened", "human_action_required", "watchdog_blocked",
    "ownership_changed", "approval_required",
)


def _membership_role(session, actor: ActorContext, project_id: str) -> str | None:
    if actor.actor_type == SUPREME:
        return SUPREME
    row = session.execute(
        select(ProjectMembership).where(
            ProjectMembership.project_id == project_id,
            ProjectMembership.actor_id == actor.actor_id,
        )
    ).scalar_one_or_none()
    return row.project_role if row is not None else None


def _restricted_tester(actor: ActorContext, project_role: str | None) -> bool:
    return actor.actor_type == TESTER or project_role == "tester"


def _audit_restricted(service, actor: ActorContext, action: str) -> None:
    """锁外落 ``auth.forbidden`` 拒绝审计（``project_id`` 恒为 NULL，§3.6）。"""
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="auth.forbidden",
            object_type="auth",
            object_id=actor.actor_id,
            project_id=None,
            payload={"attempted_action": action, "reason": "restricted tester scope"},
        )


def _raise_restricted(service, actor: ActorContext, action: str) -> None:
    """锁外落拒绝审计并抛 404 ``restricted_scope_forbidden``（全局受限测试员）。"""
    _audit_restricted(service, actor, action)
    raise DomainError(
        "restricted_scope_forbidden",
        "restricted tester scope is isolated and not exposed",
        404,
    )


def _int_param(value, *, name: str, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise DomainError("validation_error", f"{name} is invalid", 422)
    if maximum is not None and value > maximum:
        raise DomainError("validation_error", f"{name} is invalid", 422)
    return value


def _bool_param(value, *, name: str) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    raise DomainError("validation_error", f"{name} must be a boolean", 422)


def _conv(row: WorkbenchConversation) -> dict:
    return {
        "conversation_id": row.conversation_id,
        "project_id": row.project_id,
        "thread_id": row.thread_id,
        "owner_actor_id": row.owner_actor_id,
        "title": row.title,
        "visibility_scope": row.visibility_scope,
        "pinned": bool(row.pinned),
        "archived": bool(row.archived),
        "last_message_seq": row.last_message_seq,
        "last_message_at": row.last_message_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _message(row: RouterInbox) -> dict:
    return {
        "event_id": row.event_id,
        "seq_id": row.seq_id,
        "event_type": row.event_type,
        "sender_actor_id": row.sender_actor_id,
        "task_id": row.task_id,
        "conversation_ref": row.conversation_ref,
        "payload_ref": row.payload_ref,
        "payload_sha256": row.payload_sha256,
        "created_at": row.created_at,
    }


def _load_conversation(session, conversation_id: str) -> WorkbenchConversation:
    conv = session.get(WorkbenchConversation, conversation_id)
    if conv is None:
        raise DomainError("conversation_not_found", "conversation not found", 404)
    return conv


def create_workbench_conversation(service, actor: ActorContext, project_id: str,
                                  *, payload: dict, idempotency_key: str | None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "workbench.conversation.create")
    service._precheck_actor_type(actor, "workbench.conversation.create")

    title = payload.get("title")
    visibility_scope = payload.get("visibility_scope")
    if not isinstance(title, str) or not (1 <= len(title) <= 200):
        raise DomainError("validation_error", "title must be 1-200 characters", 422)
    if visibility_scope not in _VISIBILITY:
        raise DomainError("validation_error", "visibility_scope is invalid", 422)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if restricted:
        _raise_restricted(service, actor, "workbench.conversation.create")
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "workbench.conversation.create", project_id)

    idem_scope = f"workbench.conversation.create:{project_id}"
    hash_payload = {
        "title": title,
        "visibility_scope": visibility_scope,
        "owner_actor_id": actor.actor_id,
        "project_id": project_id,
    }
    with service._immediate_write_session() as session:
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action():
            thread_id = new_id("THR")
            conversation_id = new_id("WBC")
            session.add(EventThread(
                thread_id=thread_id,
                project_id=project_id,
                visibility_scope=visibility_scope,
                thread_kind="conversation",
                thread_key=conversation_id,
                created_at=now(),
                version=1,
            ))
            session.flush()
            row = WorkbenchConversation(
                conversation_id=conversation_id,
                project_id=project_id,
                thread_id=thread_id,
                owner_actor_id=actor.actor_id,
                title=title,
                visibility_scope=visibility_scope,
                pinned=0,
                archived=0,
                last_message_seq=0,
                last_message_at=None,
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
            return {"conversation": _conv(row)}

        result = service._idempotent(
            session, idem_scope, idempotency_key, hash_payload, action)
    result = dict(result)
    result["deduped"] = existing is not None
    return result


def list_workbench_conversations(service, actor: ActorContext, project_id: str,
                                 *, archived: bool | None = None,
                                 pinned: bool | None = None,
                                 limit: int = 50, offset: int = 0) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "workbench.conversation.read")
    limit = _int_param(limit, name="limit", minimum=1, maximum=200)
    offset = _int_param(offset, name="offset", minimum=0)
    archived = _bool_param(archived, name="archived")
    pinned = _bool_param(pinned, name="pinned")

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if restricted:
        _raise_restricted(service, actor, "workbench.conversation.read")
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "workbench.conversation.read", project_id)
        stmt = select(WorkbenchConversation).where(
            WorkbenchConversation.project_id == project_id)
        if actor.actor_type != SUPREME:
            stmt = stmt.where(WorkbenchConversation.owner_actor_id == actor.actor_id)
        if archived is not None:
            stmt = stmt.where(WorkbenchConversation.archived == (1 if archived else 0))
        if pinned is not None:
            stmt = stmt.where(WorkbenchConversation.pinned == (1 if pinned else 0))
        stmt = stmt.order_by(
            WorkbenchConversation.updated_at.desc()).limit(limit).offset(offset)
        rows = session.execute(stmt).scalars().all()
        return {
            "conversations": [_conv(row) for row in rows],
            "limit": limit,
            "offset": offset,
        }


def update_workbench_conversation(service, actor: ActorContext, conversation_id: str,
                                  *, payload: dict, idempotency_key: str | None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "workbench.conversation.update")
    service._precheck_actor_type(actor, "workbench.conversation.update")

    expected_version = _int_param(
        payload.get("expected_version"), name="expected_version", minimum=1)
    title = payload.get("title")
    pinned = _bool_param(payload.get("pinned"), name="pinned")
    archived = _bool_param(payload.get("archived"), name="archived")
    if title is not None and (not isinstance(title, str) or not (1 <= len(title) <= 200)):
        raise DomainError("validation_error", "title must be 1-200 characters", 422)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session:
        conv = _load_conversation(session, conversation_id)
        role = _membership_role(session, actor, conv.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = conv.project_id
        visibility_scope = conv.visibility_scope
        owner_actor_id = conv.owner_actor_id
    if restricted:
        _audit_restricted(service, actor, "workbench.conversation.update")
        raise DomainError("conversation_not_found", "conversation not found", 404)
    if actor.actor_type != SUPREME and role is None:
        raise DomainError("conversation_not_found", "conversation not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "workbench.conversation.update", project_id)

    if actor.actor_type != SUPREME:
        if visibility_scope == "personal_private" and owner_actor_id != actor.actor_id:
            raise DomainError("conversation_not_found", "conversation not found", 404)
        if visibility_scope == "project_internal" and owner_actor_id != actor.actor_id:
            raise DomainError(
                "conversation_owner_required",
                "only the owner may modify this conversation",
                403,
            )

    idem_scope = f"workbench.conversation.update:{conversation_id}"
    hash_payload = {
        "conversation_id": conversation_id,
        "title": title,
        "pinned": pinned,
        "archived": archived,
        "expected_version": expected_version,
    }
    with service._immediate_write_session() as session:
        conv = session.get(WorkbenchConversation, conversation_id)
        if conv is None:
            raise DomainError("conversation_not_found", "conversation not found", 404)
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action():
            if conv.version != expected_version:
                raise DomainError("stale_version", "expected_version is stale", 409)
            if title is not None:
                conv.title = title
            if pinned is not None:
                conv.pinned = 1 if pinned else 0
            if archived is not None:
                conv.archived = 1 if archived else 0
            conv.updated_at = now()
            conv.version = conv.version + 1
            session.flush()
            return {"conversation": _conv(conv)}

        result = service._idempotent(
            session, idem_scope, idempotency_key, hash_payload, action)
    result = dict(result)
    result["deduped"] = existing is not None
    return result


def list_conversation_messages(service, actor: ActorContext, conversation_id: str,
                               *, after_seq: int = 0, limit: int = 200) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "workbench.conversation.read")
    after_seq = _int_param(after_seq, name="after_seq", minimum=0)
    limit = _int_param(limit, name="limit", minimum=1, maximum=500)

    with service.database.session() as session:
        conv = _load_conversation(session, conversation_id)
        role = _membership_role(session, actor, conv.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = conv.project_id
        visibility_scope = conv.visibility_scope
        owner_actor_id = conv.owner_actor_id
    if restricted:
        _audit_restricted(service, actor, "workbench.conversation.read")
        raise DomainError("conversation_not_found", "conversation not found", 404)
    if actor.actor_type != SUPREME and role is None:
        raise DomainError("conversation_not_found", "conversation not found", 404)
    if (actor.actor_type != SUPREME and visibility_scope == "personal_private"
            and owner_actor_id != actor.actor_id):
        raise DomainError("conversation_not_found", "conversation not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "workbench.conversation.read", project_id)
        rows = session.execute(
            select(RouterInbox).where(
                RouterInbox.conversation_ref == f"conversation:{conversation_id}",
                RouterInbox.seq_id > after_seq,
            ).order_by(RouterInbox.seq_id).limit(limit)
        ).scalars().all()
        return {
            "conversation_id": conversation_id,
            "messages": [_message(row) for row in rows],
        }


# ---------------------------------------------------------------------------
# P7-S3 团队群聊：频道、人类/内阁消息、唯一 AI 发言门禁、通知与已读水线
# ---------------------------------------------------------------------------

def _channel(row: TeamChannel) -> dict:
    return {
        "channel_id": row.channel_id,
        "project_id": row.project_id,
        "thread_id": row.thread_id,
        "channel_key": row.channel_key,
        "display_name": row.display_name,
        "visibility_scope": row.visibility_scope,
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _channel_message(row: RouterInbox, speaker_kind: str | None = None) -> dict:
    data = _message(row)
    if speaker_kind is not None:
        data["speaker_kind"] = speaker_kind
    return data


def _artifact_projection(session, artifact_id: str | None) -> dict:
    """只读解析消息正文 artifact，安全降级为 ``None``/空列表，零写零审计。"""
    empty = {
        "speaker_kind": None,
        "body": None,
        "mention_actor_ids": [],
        "attachment_artifact_ids": [],
        "cabinet_report_ref": None,
    }
    if not artifact_id:
        return empty
    artifact = session.get(MemoryArtifact, artifact_id)
    if artifact is None or not isinstance(artifact.storage_ref, str):
        return empty
    try:
        payload = json.loads(artifact.storage_ref)
    except (TypeError, ValueError):
        return empty
    if not isinstance(payload, dict):
        return empty
    speaker_kind = payload.get("speaker_kind")
    body = payload.get("body")
    mentions = payload.get("mention_actor_ids")
    attachments = payload.get("attachment_artifact_ids")
    cabinet_ref = payload.get("cabinet_report_ref")
    return {
        "speaker_kind": speaker_kind if isinstance(speaker_kind, str) else None,
        "body": body if isinstance(body, str) else None,
        "mention_actor_ids": (
            [item for item in mentions if isinstance(item, str)]
            if isinstance(mentions, list) else []),
        "attachment_artifact_ids": (
            [item for item in attachments if isinstance(item, str)]
            if isinstance(attachments, list) else []),
        "cabinet_report_ref": cabinet_ref if isinstance(cabinet_ref, str) else None,
    }


def _notification(row: TeamNotification) -> dict:
    return {
        "notification_id": row.notification_id,
        "project_id": row.project_id,
        "channel_id": row.channel_id,
        "recipient_actor_id": row.recipient_actor_id,
        "event_id": row.event_id,
        "notification_kind": row.notification_kind,
        "dedupe_key": row.dedupe_key,
        "seq_id": row.seq_id,
        "status": row.status,
        "created_at": row.created_at,
        "delivered_at": row.delivered_at,
        "read_at": row.read_at,
        "version": row.version,
    }


def _read_cursor(row: NotificationReadCursor) -> dict:
    return {
        "project_id": row.project_id,
        "recipient_actor_id": row.recipient_actor_id,
        "channel_id": row.channel_id,
        "last_read_seq": row.last_read_seq,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _load_channel(session, channel_id: str) -> TeamChannel:
    channel = session.get(TeamChannel, channel_id)
    if channel is None:
        raise DomainError("not_found", "channel not found", 404)
    return channel


def _channel_scope_key(project_id: str, channel_id: str) -> str:
    return f"rk1/{project_id}/channel:{channel_id}/channel_public"


def _next_inbox_seq(session) -> int:
    return (session.execute(
        select(func.coalesce(func.max(RouterInbox.seq_id), 0))).scalar() or 0) + 1


def _mapping(value, name: str, *, max_items: int,
             prefix: str | None = None) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise DomainError("validation_error", f"{name} must be a list", 422)
    if len(value) > max_items:
        raise DomainError(
            "validation_error", f"{name} must have at most {max_items} entries", 422)
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise DomainError(
                "validation_error", f"{name} entries must be non-empty strings", 422)
        if prefix is not None and (
                not item.startswith(prefix) or len(item) < len(prefix) + 1):
            raise DomainError(
                "validation_error", f"{name} entries must use the {prefix}<id> form", 422)
    return list(value)


def _same_project_members(session, project_id: str, actor_ids: list) -> list:
    """校验 @ 提及对象存在且为同项目成员（``SUPREME`` 例外），去重保序。"""
    deduped: list = []
    for actor_id in actor_ids:
        if actor_id not in deduped:
            deduped.append(actor_id)
    for actor_id in deduped:
        identity = session.get(AgentIdentity, actor_id)
        if identity is None:
            raise DomainError("not_found", "mentioned actor not found", 404)
        if identity.actor_type == SUPREME:
            continue
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError("not_found", "mentioned actor not found", 404)
    return deduped


def _same_project_events(session, project_id: str, event_ids: list) -> None:
    for event_id in event_ids:
        row = session.get(RouterInbox, event_id)
        if row is None or row.project_id != project_id:
            raise DomainError("not_found", "reference event not found", 404)


def _same_project_artifacts(session, project_id: str, artifact_ids: list) -> None:
    for artifact_id in artifact_ids:
        row = session.get(MemoryArtifact, artifact_id)
        if row is None or row.project_id != project_id:
            raise DomainError("not_found", "attachment artifact not found", 404)


def _same_project_task(session, project_id: str, task_id: str | None) -> None:
    if task_id is None:
        return
    row = session.get(Task, task_id)
    if row is None or row.project_id != project_id:
        raise DomainError("not_found", "task not found", 404)


def create_team_channel(service, actor: ActorContext, project_id: str,
                        *, payload: dict, idempotency_key: str | None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.channel.create")
    service._precheck_actor_type(actor, "chat.channel.create")

    channel_key = payload.get("channel_key")
    display_name = payload.get("display_name")
    if not isinstance(channel_key, str) or not _CHANNEL_KEY_RE.match(channel_key):
        raise DomainError("validation_error", "channel_key is invalid", 422)
    if not isinstance(display_name, str) or not (1 <= len(display_name.strip()) <= 100):
        raise DomainError("validation_error", "display_name must be 1-100 characters", 422)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if restricted:
        _raise_restricted(service, actor, "chat.channel.create")
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.channel.create", project_id)

    idem_scope = f"chat.channel.create:{project_id}"
    hash_payload = {
        "channel_key": channel_key,
        "display_name": display_name,
        "project_id": project_id,
        "created_by": actor.actor_id,
    }
    with service._immediate_write_session() as session:
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action():
            dup = session.execute(select(TeamChannel).where(
                TeamChannel.project_id == project_id,
                TeamChannel.channel_key == channel_key)).scalar_one_or_none()
            if dup is not None:
                raise DomainError("chat_channel_conflict", "team channel already exists", 409)
            thread_id = new_id("THR")
            channel_id = new_id("TCH")
            session.add(EventThread(
                thread_id=thread_id,
                project_id=project_id,
                visibility_scope="channel_public",
                thread_kind="channel",
                thread_key=channel_id,
                created_at=now(),
                version=1,
            ))
            session.flush()
            row = TeamChannel(
                channel_id=channel_id,
                project_id=project_id,
                thread_id=thread_id,
                channel_key=channel_key,
                display_name=display_name,
                visibility_scope="channel_public",
                status="active",
                created_by=actor.actor_id,
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
            return {"channel": _channel(row)}

        result = service._idempotent(
            session, idem_scope, idempotency_key, hash_payload, action)
    result = dict(result)
    result["deduped"] = existing is not None
    return result


def list_team_channels(service, actor: ActorContext, project_id: str,
                       *, status: str | None = None,
                       limit: int = 50, offset: int = 0) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.channel.read")
    limit = _int_param(limit, name="limit", minimum=1, maximum=200)
    offset = _int_param(offset, name="offset", minimum=0)
    if status is not None and status not in ("active", "archived"):
        raise DomainError("validation_error", "status is invalid", 422)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        project_missing = project is None or not member_ok
    if restricted:
        _raise_restricted(service, actor, "chat.channel.read")
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.channel.read", project_id)
        stmt = select(TeamChannel).where(TeamChannel.project_id == project_id)
        if status is not None:
            stmt = stmt.where(TeamChannel.status == status)
        stmt = stmt.order_by(TeamChannel.created_at).limit(limit).offset(offset)
        rows = session.execute(stmt).scalars().all()
        return {
            "channels": [_channel(row) for row in rows],
            "limit": limit,
            "offset": offset,
        }


def get_team_channel(service, actor: ActorContext, channel_id: str) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.channel.read")
    with service.database.session() as session:
        channel = _load_channel(session, channel_id)
        role = _membership_role(session, actor, channel.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = channel.project_id
    if restricted:
        _audit_restricted(service, actor, "chat.channel.read")
        raise DomainError("not_found", "channel not found", 404)
    if actor.actor_type != SUPREME and role is None:
        raise DomainError("not_found", "channel not found", 404)
    with service.database.session() as session:
        service._authorize(session, actor, "chat.channel.read", project_id)
        channel = session.get(TeamChannel, channel_id)
        return {"channel": _channel(channel)}


def update_team_channel(service, actor: ActorContext, channel_id: str,
                        *, payload: dict, idempotency_key: str | None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.channel.update")
    service._precheck_actor_type(actor, "chat.channel.update")

    expected_version = _int_param(
        payload.get("expected_version"), name="expected_version", minimum=1)
    display_name = payload.get("display_name")
    status = payload.get("status")
    if display_name is not None and (
            not isinstance(display_name, str) or not (1 <= len(display_name.strip()) <= 100)):
        raise DomainError("validation_error", "display_name must be 1-100 characters", 422)
    if status is not None and status not in ("active", "archived"):
        raise DomainError("validation_error", "status is invalid", 422)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session:
        channel = _load_channel(session, channel_id)
        role = _membership_role(session, actor, channel.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = channel.project_id
    if restricted:
        _audit_restricted(service, actor, "chat.channel.update")
        raise DomainError("not_found", "channel not found", 404)
    if actor.actor_type != SUPREME and role is None:
        raise DomainError("not_found", "channel not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.channel.update", project_id)

    idem_scope = f"chat.channel.update:{channel_id}"
    hash_payload = {
        "channel_id": channel_id,
        "display_name": display_name,
        "status": status,
        "expected_version": expected_version,
    }
    with service._immediate_write_session() as session:
        channel = session.get(TeamChannel, channel_id)
        if channel is None:
            raise DomainError("not_found", "channel not found", 404)
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action():
            if channel.version != expected_version:
                raise DomainError("stale_version", "expected_version is stale", 409)
            if display_name is not None:
                channel.display_name = display_name
            if status is not None:
                channel.status = status
            channel.updated_at = now()
            channel.version = channel.version + 1
            session.flush()
            return {"channel": _channel(channel)}

        result = service._idempotent(
            session, idem_scope, idempotency_key, hash_payload, action)
    result = dict(result)
    result["deduped"] = existing is not None
    return result


def _cabinet_guard(session, actor: ActorContext, project_id: str,
                   sender_actor_id, permission_source) -> None:
    profiles = session.execute(select(AgentProfile).where(
        AgentProfile.project_id == project_id,
        AgentProfile.agent_identity_id == actor.actor_id,
        AgentProfile.role_kind == "router",
        AgentProfile.status == "active")).scalars().all()
    if not profiles:
        raise DomainError(
            "cabinet_speaker_forbidden", "agent is not an active cabinet router", 403)
    profile = profiles[0]
    roster = session.get(OrgAgentRoster, profile.roster_id) if profile.roster_id else None
    if (roster is None or roster.certification_status != "certified"
            or roster.agent_identity_id != actor.actor_id
            or roster.project_id != project_id):
        raise DomainError(
            "cabinet_speaker_forbidden", "agent roster is not certified for cabinet", 403)
    department = session.get(OrgDepartment, roster.department_id) if roster.department_id else None
    if (department is None or department.department_key != "cabinet"
            or department.project_id != project_id or department.status != "active"):
        raise DomainError(
            "cabinet_speaker_forbidden", "agent is not in an active cabinet department", 403)
    expected_source = f"{actor.actor_type}:{actor.actor_id}"
    if sender_actor_id is not None and sender_actor_id != actor.actor_id:
        raise DomainError(
            "cabinet_speaker_forbidden", "sender is not bound to router session", 403)
    if permission_source is not None and permission_source != expected_source:
        raise DomainError(
            "cabinet_speaker_forbidden", "permission source is not bound to router session", 403)
    if _active_cabinet_router_count(session, project_id) > 1:
        raise DomainError(
            "cabinet_router_ambiguous", "multiple active cabinet routers", 409)


def _active_cabinet_router_count(session, project_id: str) -> int:
    profiles = session.execute(select(AgentProfile).where(
        AgentProfile.project_id == project_id,
        AgentProfile.role_kind == "router",
        AgentProfile.status == "active")).scalars().all()
    count = 0
    for profile in profiles:
        roster = session.get(OrgAgentRoster, profile.roster_id) if profile.roster_id else None
        if (roster is None or roster.certification_status != "certified"
                or roster.agent_identity_id != profile.agent_identity_id
                or roster.project_id != project_id):
            continue
        department = session.get(
            OrgDepartment, roster.department_id) if roster.department_id else None
        if (department is not None and department.department_key == "cabinet"
                and department.project_id == project_id and department.status == "active"):
            count += 1
    return count


def _write_channel_message(service, actor: ActorContext, channel_id: str, project_id: str,
                           thread_id: str, *, body: str, reference_event_ids: list,
                           mention_actor_ids: list, attachment_artifact_ids: list,
                           task_id: str | None, cabinet_report_ref: str | None,
                           speaker_kind: str, idempotency_key: str) -> dict:
    scope_key = _channel_scope_key(project_id, channel_id)
    payload_obj = {
        "body": body,
        "speaker_kind": speaker_kind,
        "reference_event_ids": reference_event_ids,
        "mention_actor_ids": mention_actor_ids,
        "attachment_artifact_ids": attachment_artifact_ids,
        "task_id": task_id,
    }
    if cabinet_report_ref is not None:
        payload_obj["cabinet_report_ref"] = cabinet_report_ref
    storage_ref = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True)
    storage_sha = hashlib.sha256(storage_ref.encode("utf-8")).hexdigest()

    with service._immediate_write_session() as session:
        existing = session.execute(
            select(RouterInbox).where(
                RouterInbox.scope_key == scope_key,
                RouterInbox.idempotency_key == idempotency_key,
            )
        ).scalar_one_or_none()
        if existing is not None:
            if (existing.payload_sha256 != storage_sha
                    or existing.event_type != "message"
                    or existing.task_id != task_id
                    or (existing.reference_refs or []) != reference_event_ids
                    or existing.sender_actor_id != actor.actor_id):
                raise DomainError(
                    "chat_message_conflict",
                    "the same idempotency key was used with a different payload",
                    409,
                )
            return {"message": _channel_message(existing, speaker_kind), "deduped": True}

        channel_row = session.get(TeamChannel, channel_id)
        if channel_row is None:
            raise DomainError("not_found", "channel not found", 404)
        if channel_row.status != "active":
            raise DomainError(
                "chat_channel_conflict", "team channel is archived", 409)

        router_session_id = "RSESS-" + hashlib.sha256(
            ("rk1|" + scope_key).encode()).hexdigest()[:32]
        if session.get(RouterScopeSession, router_session_id) is None:
            existing_scope = session.execute(select(RouterScopeSession).where(
                RouterScopeSession.scope_key == scope_key)).scalar_one_or_none()
            if existing_scope is not None:
                raise DomainError(
                    "router_scope_session_conflict",
                    "scope_key maps to a different router session",
                    409,
                )
            session.add(RouterScopeSession(
                router_session_id=router_session_id,
                scope_key=scope_key,
                project_id=project_id,
                visibility_scope="channel_public",
                created_at=now(),
            ))
            session.flush()

        event_id = "EVT-" + hashlib.sha256(
            f"{scope_key}|{idempotency_key}".encode()).hexdigest()[:24]
        seq_id = _next_inbox_seq(session)
        artifact_id = new_id("ART")
        row = RouterInbox(
            event_id=event_id,
            event_type="message",
            seq_id=seq_id,
            sender_actor_id=actor.actor_id,
            permission_source=f"{actor.actor_type}:{actor.actor_id}",
            project_id=project_id,
            task_id=task_id,
            reference_refs=reference_event_ids,
            scope_key=scope_key,
            visibility_scope="channel_public",
            conversation_ref=f"channel:{channel_id}",
            idempotency_key=idempotency_key,
            payload_ref=artifact_id,
            payload_sha256=storage_sha,
            status="pending",
            created_at=now(),
            updated_at=now(),
            version=1,
        )
        session.add(row)
        session.flush()
        session.add(MemoryArtifact(
            artifact_id=artifact_id,
            project_id=project_id,
            task_id=task_id,
            session_id=None,
            event_id=event_id,
            artifact_kind="raw",
            storage_mode="inline",
            storage_ref=storage_ref,
            storage_sha256=storage_sha,
            raw_preserved=1,
            byte_size=len(storage_ref.encode("utf-8")),
            token_estimate=None,
            measurement_kind="unknown",
            visibility_scope="channel_public",
            retention_class="project",
            ttl_at=None,
            credential_scan="clean",
            idempotency_key=f"{channel_id}:{idempotency_key}",
            created_by=actor.actor_id,
            created_at=now(),
            version=1,
        ))
        session.flush()
        session.add(EventThreadEvent(
            event_id=event_id,
            thread_id=thread_id,
            project_id=project_id,
            visibility_scope="channel_public",
            linked_at=now(),
        ))
        for ref in reference_event_ids:
            session.add(EventReference(
                ref_id=new_id("ERF"),
                project_id=project_id,
                source_event_id=event_id,
                source_object_type="event",
                source_object_id=event_id,
                target_object_type="event",
                target_object_id=ref,
                relation="reply",
                created_at=now(),
            ))
        for recipient in mention_actor_ids:
            _create_notification_in_tx(
                session,
                project_id=project_id,
                channel_id=channel_id,
                recipient_actor_id=recipient,
                event_id=event_id,
                notification_kind="human_action_required",
                dedupe_key=f"mention:{event_id}:{recipient}",
            )
        session.flush()
        return {"message": _channel_message(row, speaker_kind), "deduped": False}


def post_channel_message_human(service, actor: ActorContext, channel_id: str,
                               *, payload: dict, idempotency_key: str | None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.message.create")
    service._precheck_actor_type(actor, "chat.message.create")

    body = payload.get("body")
    if not isinstance(body, str) or not (1 <= len(body) <= 20000):
        raise DomainError("validation_error", "body must be 1-20000 characters", 422)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
    reference_event_ids = _mapping(
        payload.get("reference_event_ids"), "reference_event_ids",
        max_items=20, prefix="EVT-")
    mention_actor_ids = _mapping(
        payload.get("mention_actor_ids"), "mention_actor_ids", max_items=20)
    attachment_artifact_ids = _mapping(
        payload.get("attachment_artifact_ids"), "attachment_artifact_ids", max_items=10)
    task_id = payload.get("task_id")
    if task_id is not None and not isinstance(task_id, str):
        raise DomainError("validation_error", "task_id is invalid", 422)

    with service.database.session() as session:
        channel = _load_channel(session, channel_id)
        role = _membership_role(session, actor, channel.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = channel.project_id
        thread_id = channel.thread_id
        member_denied = actor.actor_type != SUPREME and role is None
        if not restricted and not member_denied:
            mention_actor_ids = _same_project_members(
                session, project_id, mention_actor_ids)
            _same_project_events(session, project_id, reference_event_ids)
            _same_project_artifacts(session, project_id, attachment_artifact_ids)
            _same_project_task(session, project_id, task_id)
    if restricted:
        _audit_restricted(service, actor, "chat.message.create")
        raise DomainError("not_found", "channel not found", 404)
    if member_denied:
        raise DomainError("not_found", "channel not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.message.create", project_id)

    return _write_channel_message(
        service, actor, channel_id, project_id, thread_id,
        body=body,
        reference_event_ids=reference_event_ids,
        mention_actor_ids=mention_actor_ids,
        attachment_artifact_ids=attachment_artifact_ids,
        task_id=task_id,
        cabinet_report_ref=None,
        speaker_kind="human",
        idempotency_key=idempotency_key,
    )


def post_cabinet_message(service, actor: ActorContext, channel_id: str,
                         *, payload: dict, idempotency_key: str | None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.cabinet.speak")

    body = payload.get("body")
    if not isinstance(body, str) or not (1 <= len(body) <= 20000):
        raise DomainError("validation_error", "body must be 1-20000 characters", 422)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
    reference_event_ids = _mapping(
        payload.get("reference_event_ids"), "reference_event_ids",
        max_items=20, prefix="EVT-")
    mention_actor_ids = _mapping(
        payload.get("mention_actor_ids"), "mention_actor_ids", max_items=20)
    attachment_artifact_ids = _mapping(
        payload.get("attachment_artifact_ids"), "attachment_artifact_ids", max_items=10)
    task_id = payload.get("task_id")
    if task_id is not None and not isinstance(task_id, str):
        raise DomainError("validation_error", "task_id is invalid", 422)
    cabinet_report_ref = payload.get("cabinet_report_ref")
    if cabinet_report_ref is not None and (
            not isinstance(cabinet_report_ref, str) or not (1 <= len(cabinet_report_ref) <= 200)):
        raise DomainError("validation_error", "cabinet_report_ref is invalid", 422)
    sender_actor_id = payload.get("sender_actor_id")
    permission_source = payload.get("permission_source")

    with service.database.session() as session:
        channel = _load_channel(session, channel_id)
        role = _membership_role(session, actor, channel.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = channel.project_id
        thread_id = channel.thread_id
        member_denied = actor.actor_type != SUPREME and role is None
    if restricted:
        _audit_restricted(service, actor, "chat.cabinet.speak")
        raise DomainError("not_found", "channel not found", 404)
    if member_denied:
        raise DomainError("not_found", "channel not found", 404)

    if actor.actor_type == WORKER:
        with service.database.session() as session:
            service._authorize(session, actor, "chat.cabinet.speak", project_id)
        raise DomainError(
            "cabinet_speaker_forbidden", "only cabinet routers may speak", 403)
    if actor.actor_type != AGENT:
        raise DomainError(
            "cabinet_speaker_forbidden", "only cabinet routers may speak", 403)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.cabinet.speak", project_id)
        _cabinet_guard(session, actor, project_id, sender_actor_id, permission_source)
        mention_actor_ids = _same_project_members(
            session, project_id, mention_actor_ids)
        _same_project_events(session, project_id, reference_event_ids)
        _same_project_artifacts(session, project_id, attachment_artifact_ids)
        _same_project_task(session, project_id, task_id)

    return _write_channel_message(
        service, actor, channel_id, project_id, thread_id,
        body=body,
        reference_event_ids=reference_event_ids,
        mention_actor_ids=mention_actor_ids,
        attachment_artifact_ids=attachment_artifact_ids,
        task_id=task_id,
        cabinet_report_ref=cabinet_report_ref,
        speaker_kind="cabinet",
        idempotency_key=idempotency_key,
    )


def list_channel_messages(service, actor: ActorContext, channel_id: str,
                          *, after_seq: int = 0, limit: int = 200) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.channel.read")
    after_seq = _int_param(after_seq, name="after_seq", minimum=0)
    limit = _int_param(limit, name="limit", minimum=1, maximum=500)

    with service.database.session() as session:
        channel = _load_channel(session, channel_id)
        role = _membership_role(session, actor, channel.project_id)
        restricted = _restricted_tester(actor, role)
        project_id = channel.project_id
    if restricted:
        _audit_restricted(service, actor, "chat.channel.read")
        raise DomainError("not_found", "channel not found", 404)
    if actor.actor_type != SUPREME and role is None:
        raise DomainError("not_found", "channel not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.channel.read", project_id)
        rows = session.execute(
            select(RouterInbox).where(
                RouterInbox.conversation_ref == f"channel:{channel_id}",
                RouterInbox.seq_id > after_seq,
            ).order_by(RouterInbox.seq_id).limit(limit)
        ).scalars().all()
        messages = []
        for row in rows:
            projection = _artifact_projection(session, row.payload_ref)
            data = _channel_message(row, projection["speaker_kind"])
            data["body"] = projection["body"]
            data["mention_actor_ids"] = projection["mention_actor_ids"]
            data["attachment_artifact_ids"] = projection["attachment_artifact_ids"]
            data["cabinet_report_ref"] = projection["cabinet_report_ref"]
            messages.append(data)
        return {
            "channel_id": channel_id,
            "messages": messages,
        }


def _create_notification_in_tx(session, *, project_id: str, channel_id: str,
                               recipient_actor_id: str, event_id: str,
                               notification_kind: str, dedupe_key: str):
    existing = session.execute(select(TeamNotification).where(
        TeamNotification.project_id == project_id,
        TeamNotification.recipient_actor_id == recipient_actor_id,
        TeamNotification.dedupe_key == dedupe_key)).scalar_one_or_none()
    if existing is not None:
        return existing, False
    max_seq = session.execute(
        select(func.coalesce(func.max(TeamNotification.seq_id), 0)).where(
            TeamNotification.project_id == project_id,
            TeamNotification.recipient_actor_id == recipient_actor_id,
        )).scalar() or 0
    row = TeamNotification(
        notification_id=new_id("NTF"),
        project_id=project_id,
        channel_id=channel_id,
        recipient_actor_id=recipient_actor_id,
        event_id=event_id,
        notification_kind=notification_kind,
        dedupe_key=dedupe_key,
        seq_id=max_seq + 1,
        status="pending",
        created_at=now(),
        delivered_at=None,
        read_at=None,
        version=1,
    )
    session.add(row)
    session.flush()
    return row, True


def create_team_notification(service, actor: ActorContext, project_id: str, *,
                             channel_id: str, recipient_actor_id: str, event_id: str,
                             notification_kind: str, dedupe_key: str,
                             idempotency_key: str | None = None) -> dict:
    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        channel = session.get(TeamChannel, channel_id)
        event_row = session.get(RouterInbox, event_id)
        recipient = session.get(AgentIdentity, recipient_actor_id)
        recipient_member = None
        if recipient is not None and recipient.actor_type != SUPREME:
            recipient_member = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == recipient_actor_id,
                )
            ).scalar_one_or_none()
    if project is None or not member_ok:
        raise DomainError("project_not_found", "project not found", 404)
    if actor.actor_type not in (SUPREME, DEVELOPER, AGENT):
        service._deny(actor, "chat.notification.create", project_id, "role not allowed")
    if _restricted_tester(actor, role):
        _raise_restricted(service, actor, "chat.notification.create")
    if channel is None or channel.project_id != project_id:
        raise DomainError("not_found", "channel not found", 404)
    if event_row is None or event_row.project_id != project_id:
        raise DomainError("not_found", "event not found", 404)
    if recipient is None or (
            recipient.actor_type != SUPREME and recipient_member is None):
        raise DomainError("not_found", "notification recipient not found", 404)
    if not isinstance(dedupe_key, str) or not (8 <= len(dedupe_key) <= 200):
        raise DomainError("validation_error", "dedupe_key is invalid", 422)
    if notification_kind not in _NOTIFICATION_KINDS:
        raise DomainError("validation_error", "notification_kind is invalid", 422)

    with service._immediate_write_session() as session:
        row, created = _create_notification_in_tx(
            session,
            project_id=project_id,
            channel_id=channel_id,
            recipient_actor_id=recipient_actor_id,
            event_id=event_id,
            notification_kind=notification_kind,
            dedupe_key=dedupe_key,
        )
    return {"notification": _notification(row), "deduped": not created}


def _advance_cursor_in_tx(session, project_id: str, recipient_actor_id: str,
                          channel_id: str, seq: int) -> None:
    cursor = session.get(
        NotificationReadCursor, (project_id, recipient_actor_id, channel_id))
    if cursor is None:
        session.add(NotificationReadCursor(
            project_id=project_id,
            recipient_actor_id=recipient_actor_id,
            channel_id=channel_id,
            last_read_seq=seq,
            updated_at=now(),
            version=1,
        ))
        session.flush()
    elif seq > cursor.last_read_seq:
        cursor.last_read_seq = seq
        cursor.version = cursor.version + 1
        cursor.updated_at = now()
        session.flush()


def list_notifications(service, actor: ActorContext, project_id: str,
                       *, status: str | None = None, after_seq: int = 0,
                       limit: int = 50, offset: int = 0) -> dict:
    after_seq = _int_param(after_seq, name="after_seq", minimum=0)
    limit = _int_param(limit, name="limit", minimum=1, maximum=200)
    offset = _int_param(offset, name="offset", minimum=0)
    if status is not None and status not in _NOTIFICATION_STATUSES:
        raise DomainError("validation_error", "status is invalid", 422)

    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
    if project is None or not member_ok:
        raise DomainError("project_not_found", "project not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.notification.read", project_id)
        stmt = select(TeamNotification).where(
            TeamNotification.project_id == project_id,
            TeamNotification.recipient_actor_id == actor.actor_id,
            TeamNotification.seq_id > after_seq,
        )
        if status is not None:
            stmt = stmt.where(TeamNotification.status == status)
        stmt = stmt.order_by(TeamNotification.seq_id).limit(limit).offset(offset)
        rows = session.execute(stmt).scalars().all()
        items = []
        for row in rows:
            cursor = session.get(
                NotificationReadCursor,
                (row.project_id, row.recipient_actor_id, row.channel_id))
            last_read = cursor.last_read_seq if cursor is not None else 0
            data = _notification(row)
            data["is_unread"] = (
                row.status in ("pending", "delivered") and row.seq_id > last_read)
            data["last_read_seq"] = last_read
            items.append(data)
        return {"notifications": items, "limit": limit, "offset": offset}


def mark_notification_read(service, actor: ActorContext, notification_id: str,
                           *, payload: dict, idempotency_key: str | None) -> dict:
    expected_version = _int_param(
        payload.get("expected_version"), name="expected_version", minimum=1)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session:
        note = session.get(TeamNotification, notification_id)
        if note is None or note.recipient_actor_id != actor.actor_id:
            raise DomainError("notification_not_found", "notification not found", 404)
        role = _membership_role(session, actor, note.project_id)
        if actor.actor_type != SUPREME and role is None:
            raise DomainError("notification_not_found", "notification not found", 404)
        project_id = note.project_id

    with service.database.session() as session:
        service._authorize(session, actor, "chat.notification.mark", project_id)

    idem_scope = f"chat.notification.read:{notification_id}"
    hash_payload = {
        "notification_id": notification_id,
        "action": "read",
        "expected_version": expected_version,
    }
    with service._immediate_write_session() as session:
        note = session.get(TeamNotification, notification_id)
        if note is None:
            raise DomainError("notification_not_found", "notification not found", 404)
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action():
            if note.version != expected_version:
                raise DomainError("stale_version", "expected_version is stale", 409)
            if note.status == "read":
                return {"notification": _notification(note)}
            if note.status == "dismissed":
                raise DomainError("notification_conflict", "notification already dismissed", 409)
            if note.status == "pending":
                note.status = "delivered"
                note.delivered_at = now()
                note.version = note.version + 1
                session.flush()
            note.status = "read"
            note.read_at = now()
            note.version = note.version + 1
            session.flush()
            _advance_cursor_in_tx(
                session, note.project_id, note.recipient_actor_id,
                note.channel_id, note.seq_id)
            return {"notification": _notification(note)}

        result = service._idempotent(
            session, idem_scope, idempotency_key, hash_payload, action)
    result = dict(result)
    result["deduped"] = existing is not None
    return result


def dismiss_notification(service, actor: ActorContext, notification_id: str,
                         *, payload: dict, idempotency_key: str | None) -> dict:
    expected_version = _int_param(
        payload.get("expected_version"), name="expected_version", minimum=1)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)

    with service.database.session() as session:
        note = session.get(TeamNotification, notification_id)
        if note is None or note.recipient_actor_id != actor.actor_id:
            raise DomainError("notification_not_found", "notification not found", 404)
        role = _membership_role(session, actor, note.project_id)
        if actor.actor_type != SUPREME and role is None:
            raise DomainError("notification_not_found", "notification not found", 404)
        project_id = note.project_id

    with service.database.session() as session:
        service._authorize(session, actor, "chat.notification.mark", project_id)

    idem_scope = f"chat.notification.dismiss:{notification_id}"
    hash_payload = {
        "notification_id": notification_id,
        "action": "dismiss",
        "expected_version": expected_version,
    }
    with service._immediate_write_session() as session:
        note = session.get(TeamNotification, notification_id)
        if note is None:
            raise DomainError("notification_not_found", "notification not found", 404)
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == idem_scope,
                IdempotencyKey.key == idempotency_key,
            )
        ).scalar_one_or_none()

        def action():
            if note.version != expected_version:
                raise DomainError("stale_version", "expected_version is stale", 409)
            if note.status == "dismissed":
                return {"notification": _notification(note)}
            if note.status == "read":
                raise DomainError("notification_conflict", "notification already read", 409)
            note.status = "dismissed"
            note.version = note.version + 1
            session.flush()
            return {"notification": _notification(note)}

        result = service._idempotent(
            session, idem_scope, idempotency_key, hash_payload, action)
    result = dict(result)
    result["deduped"] = existing is not None
    return result


def advance_read_cursor(service, actor: ActorContext, project_id: str, channel_id: str,
                        *, payload: dict, idempotency_key: str | None = None) -> dict:
    if actor.actor_type == TESTER:
        _raise_restricted(service, actor, "chat.read_cursor.advance")
    last_read_seq = _int_param(
        payload.get("last_read_seq"), name="last_read_seq", minimum=0)
    expected_version = payload.get("expected_version")
    if expected_version is not None:
        expected_version = _int_param(
            expected_version, name="expected_version", minimum=1)

    with service.database.session() as session:
        channel = session.get(TeamChannel, channel_id)
        role = _membership_role(session, actor, project_id)
        restricted = _restricted_tester(actor, role)
        project = session.get(Project, project_id)
        member_ok = actor.actor_type == SUPREME or role is not None
        channel_valid = channel is not None and channel.project_id == project_id
        project_missing = project is None or not member_ok
    if restricted:
        _raise_restricted(service, actor, "chat.read_cursor.advance")
    if project_missing:
        raise DomainError("project_not_found", "project not found", 404)
    if not channel_valid:
        raise DomainError("not_found", "channel not found", 404)

    with service.database.session() as session:
        service._authorize(session, actor, "chat.read_cursor.advance", project_id)

    with service._immediate_write_session() as session:
        cursor = session.get(
            NotificationReadCursor, (project_id, actor.actor_id, channel_id))
        if cursor is None:
            if expected_version is not None:
                raise DomainError("stale_version", "expected_version is stale", 409)
            cursor = NotificationReadCursor(
                project_id=project_id,
                recipient_actor_id=actor.actor_id,
                channel_id=channel_id,
                last_read_seq=last_read_seq,
                updated_at=now(),
                version=1,
            )
            session.add(cursor)
        else:
            if expected_version is not None and cursor.version != expected_version:
                raise DomainError("stale_version", "expected_version is stale", 409)
            if last_read_seq < cursor.last_read_seq:
                raise DomainError(
                    "read_cursor_regression", "read cursor cannot move backwards", 422)
            if last_read_seq > cursor.last_read_seq:
                cursor.last_read_seq = last_read_seq
                cursor.version = cursor.version + 1
                cursor.updated_at = now()
        session.flush()
        return {"cursor": _read_cursor(cursor)}
