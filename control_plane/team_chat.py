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

from sqlalchemy import select

from .models import (
    EventThread,
    IdempotencyKey,
    Project,
    ProjectMembership,
    RouterInbox,
    WorkbenchConversation,
)
from .service import (
    SUPREME,
    TESTER,
    ActorContext,
    DomainError,
    new_id,
    now,
)

_VISIBILITY = ("project_internal", "personal_private")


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
