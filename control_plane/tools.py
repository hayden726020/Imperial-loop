"""P6-S4 理藩院 Tools / MCP 注册、授权与执行点鉴权（内部核心模块）。

严格遵循冻结契约 §4.4：
- 注册与审批分离（``pending -> approved`` 仅 SUPREME ``approve_tool``）；
- 授权绑定任务有效 Mandate、实例/会话与作用域，``active -> revoked/expired`` 单向；
- 执行点同时校验 approved 注册、active 未过期 grant、有效 Mandate、
  ``authorize_execution_point`` 令牌与 ``GuardedToolMcpGateway``；
- 只读入口零审计，跨项目 404，WORKER 命中 ``restricted_test`` 404；
- 写事务内只走一个 ``session.begin()``，拒绝审计在退出写锁后独立连接写入。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import git_adapter
from .models import (
    AgentInstance,
    AgentSession,
    IdempotencyKey,
    MemoryArtifact,
    Project,
    ProjectMembership,
    Task,
    TaskMandate,
    ToolAuthorizationGrant,
    ToolRegistryEntry,
)
from .service import (
    ACTION_ROLES,
    PROJECT_ROLE_CAP,
    SUPREME,
    WORKER,
    ActorContext,
    DomainError,
    new_id,
    now,
    payload_hash,
    verify_mandate_chain,
)

_TOOL_KINDS = ("tool", "mcp")
_RISK_LEVELS = ("low", "medium", "high")
_TOOL_STATUSES = ("pending", "approved", "disabled", "revoked")
_GRANT_STATUSES = ("active", "revoked", "expired")
_IDEMPOTENCY_UNIQUE = (
    "UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key"
)
_TOOL_CREATE_FIELDS = frozenset(
    {
        "tool_key",
        "display_name",
        "tool_kind",
        "provider",
        "risk_level",
        "credential_ref",
        "scopes",
        "idempotency_key",
    }
)
_TOOL_APPROVE_FIELDS = frozenset({"expected_version", "reason", "idempotency_key"})
_TOOL_STATUS_FIELDS = frozenset(
    {"status", "expected_version", "reason", "idempotency_key"}
)
_GRANT_FIELDS = frozenset(
    {
        "tool_id",
        "mandate_id",
        "agent_instance_id",
        "session_id",
        "action",
        "scope",
        "expires_at",
        "idempotency_key",
    }
)
_REVOKE_FIELDS = frozenset({"expected_version", "reason", "idempotency_key"})


def _is_lower_hex(value: str, length: int) -> bool:
    return (
        isinstance(value, str)
        and len(value) == length
        and all(char in "0123456789abcdef" for char in value)
    )


def _contains_secret(value) -> bool:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    return any(pattern.search(value) for pattern in git_adapter._SECRET_PATTERNS)


def _confirmed_project_id(service, project_id: str | None) -> str | None:
    """Project 未确认存在时不把无效 id 写入审计外键位。"""
    if project_id is None:
        return None
    with service.database.session() as session:
        return project_id if session.get(Project, project_id) is not None else None


def _reject_secret(service, actor: ActorContext, project_id: str | None, fields: dict):
    for field, value in fields.items():
        if _contains_secret(value):
            audit_project = _confirmed_project_id(service, project_id)
            with service.database.session() as session, session.begin():
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="tool.secret_rejected",
                    object_type="tool_registry",
                    object_id="pending",
                    project_id=audit_project,
                    payload={"field": field},
                )
            raise DomainError(
                "credential_material_detected",
                "credential material must not be stored",
                422,
            )


def _parse_ts(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise DomainError("validation_error", "expires_at is invalid", 422) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _authorize_readonly(
    service, session, actor: ActorContext, action: str, project_id: str | None
) -> None:
    """只读权限检查：绝不写 ``audit_events``，权限不足直接 403/404。"""
    allowed = ACTION_ROLES.get(action)
    if allowed is None or actor.actor_type not in allowed:
        raise DomainError(
            "forbidden", "actor is not permitted for this operation", 403
        )
    if project_id is not None and actor.actor_type != SUPREME:
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None:
            raise DomainError("not_found", "object not found", 404)
        project_cap = PROJECT_ROLE_CAP.get(
            membership.project_role, membership.project_role
        )
        if project_cap not in allowed:
            raise DomainError(
                "forbidden", "actor is not permitted for this operation", 403
            )


def _worker_hidden(session, actor: ActorContext, project_id: str) -> bool:
    """WORKER 命中项目内 ``restricted_test`` 资源时整体 404 隐藏。"""
    if actor.actor_type != WORKER:
        return False
    found = session.execute(
        select(MemoryArtifact.artifact_id)
        .where(
            MemoryArtifact.project_id == project_id,
            MemoryArtifact.visibility_scope == "restricted_test",
        )
        .limit(1)
    ).first()
    return found is not None


def _normalize_tool_create(payload) -> dict:
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    unknown = set(payload) - _TOOL_CREATE_FIELDS
    if unknown:
        raise DomainError(
            "validation_error",
            f"unsupported payload field(s): {sorted(unknown)}",
            422,
        )
    tool_key = payload.get("tool_key")
    if not isinstance(tool_key, str) or not 2 <= len(tool_key.strip()) <= 64:
        raise DomainError("validation_error", "tool_key is invalid", 422)
    display_name = payload.get("display_name")
    if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 200:
        raise DomainError("validation_error", "display_name is invalid", 422)
    tool_kind = payload.get("tool_kind")
    if tool_kind not in _TOOL_KINDS:
        raise DomainError("validation_error", "tool_kind is invalid", 422)
    provider = payload.get("provider")
    if not isinstance(provider, str) or not 1 <= len(provider.strip()) <= 100:
        raise DomainError("validation_error", "provider is invalid", 422)
    risk_level = payload.get("risk_level")
    if risk_level not in _RISK_LEVELS:
        raise DomainError("validation_error", "risk_level is invalid", 422)
    credential_ref = payload.get("credential_ref")
    if not isinstance(credential_ref, str) or not 1 <= len(credential_ref.strip()) <= 200:
        raise DomainError("validation_error", "credential_ref is invalid", 422)
    scopes = payload.get("scopes", [])
    if not isinstance(scopes, list) or len(scopes) > 64:
        raise DomainError("validation_error", "scopes must be a list", 422)
    normalized_scopes = []
    for scope in scopes:
        if not isinstance(scope, str) or not 1 <= len(scope.strip()) <= 100:
            raise DomainError("validation_error", "scope item is invalid", 422)
        normalized_scopes.append(scope.strip())
    normalized = {
        "tool_key": tool_key.strip(),
        "display_name": display_name.strip(),
        "tool_kind": tool_kind,
        "provider": provider.strip(),
        "risk_level": risk_level,
        "credential_ref": credential_ref.strip(),
        "scopes": normalized_scopes,
    }
    return normalized


def _optional_reason(value, *, required: bool = False) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise DomainError(
                "validation_error", "reason must be at least 8 characters", 422
            )
        return None
    if not isinstance(value, str) or not 8 <= len(value.strip()) <= 2000:
        raise DomainError(
            "validation_error", "reason must be 8-2000 characters", 422
        )
    return value.strip()


def _normalize_tool_approve(payload) -> dict:
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    unknown = set(payload) - _TOOL_APPROVE_FIELDS
    if unknown:
        raise DomainError(
            "validation_error",
            f"unsupported payload field(s): {sorted(unknown)}",
            422,
        )
    expected = payload.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 1:
        raise DomainError("validation_error", "expected_version is invalid", 422)
    return {
        "expected_version": expected,
        "reason": _optional_reason(payload.get("reason")),
    }


def _normalize_tool_status(payload) -> dict:
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    unknown = set(payload) - _TOOL_STATUS_FIELDS
    if unknown:
        raise DomainError(
            "validation_error",
            f"unsupported payload field(s): {sorted(unknown)}",
            422,
        )
    status = payload.get("status")
    if status not in ("disabled", "revoked"):
        raise DomainError(
            "validation_error",
            "status must be disabled or revoked; approved uses approve_tool",
            422,
        )
    expected = payload.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 1:
        raise DomainError("validation_error", "expected_version is invalid", 422)
    return {
        "status": status,
        "expected_version": expected,
        "reason": _optional_reason(
            payload.get("reason"), required=status == "revoked"
        ),
    }


def _normalize_grant(payload) -> dict:
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    unknown = set(payload) - _GRANT_FIELDS
    if unknown:
        raise DomainError(
            "validation_error",
            f"unsupported payload field(s): {sorted(unknown)}",
            422,
        )
    tool_id = payload.get("tool_id")
    mandate_id = payload.get("mandate_id")
    if not isinstance(tool_id, str) or not tool_id.strip():
        raise DomainError("validation_error", "tool_id is invalid", 422)
    if not isinstance(mandate_id, str) or not mandate_id.strip():
        raise DomainError("validation_error", "mandate_id is invalid", 422)
    for name in ("agent_instance_id", "session_id"):
        value = payload.get(name)
        if value is not None and (
            not isinstance(value, str) or not value.strip()
        ):
            raise DomainError("validation_error", f"{name} is invalid", 422)
    action = payload.get("action")
    if not isinstance(action, str) or not 2 <= len(action.strip()) <= 64:
        raise DomainError("validation_error", "action is invalid", 422)
    scope = payload.get("scope", {})
    if not isinstance(scope, dict):
        raise DomainError("validation_error", "scope must be an object", 422)
    expires_at = payload.get("expires_at")
    if expires_at is not None:
        if not isinstance(expires_at, str) or not expires_at.strip():
            raise DomainError("validation_error", "expires_at is invalid", 422)
        if _parse_ts(expires_at) <= datetime.now(timezone.utc):
            raise DomainError(
                "validation_error", "expires_at must be in the future", 422
            )
    return {
        "tool_id": tool_id.strip(),
        "mandate_id": mandate_id.strip(),
        "agent_instance_id": payload.get("agent_instance_id"),
        "session_id": payload.get("session_id"),
        "action": action.strip(),
        "scope": scope,
        "expires_at": expires_at,
    }


def _normalize_revoke(payload) -> dict:
    if not isinstance(payload, dict):
        raise DomainError("validation_error", "payload must be an object", 422)
    unknown = set(payload) - _REVOKE_FIELDS
    if unknown:
        raise DomainError(
            "validation_error",
            f"unsupported payload field(s): {sorted(unknown)}",
            422,
        )
    expected = payload.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int) or expected < 1:
        raise DomainError("validation_error", "expected_version is invalid", 422)
    return {
        "expected_version": expected,
        "reason": _optional_reason(payload.get("reason"), required=True),
    }


def _tool_view(row: ToolRegistryEntry) -> dict:
    try:
        scopes = json.loads(row.scopes_json)
    except (TypeError, ValueError):
        scopes = []
    return {
        "tool_id": row.id,
        "project_id": row.project_id,
        "tool_key": row.tool_key,
        "display_name": row.display_name,
        "tool_kind": row.tool_kind,
        "provider": row.provider,
        "risk_level": row.risk_level,
        "credential_ref": row.credential_ref,
        "scopes": scopes,
        "status": row.status,
        "status_reason": row.status_reason,
        "decided_by": row.decided_by,
        "decided_at": row.decided_at,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _grant_view(row: ToolAuthorizationGrant) -> dict:
    try:
        scope = json.loads(row.scope_json)
    except (TypeError, ValueError):
        scope = {}
    return {
        "authorization_id": row.id,
        "project_id": row.project_id,
        "tool_registry_id": row.tool_registry_id,
        "task_id": row.task_id,
        "mandate_id": row.mandate_id,
        "agent_instance_id": row.agent_instance_id,
        "session_id": row.session_id,
        "action": row.action,
        "scope": scope,
        "status": row.status,
        "granted_by": row.granted_by,
        "granted_at": row.granted_at,
        "expires_at": row.expires_at,
        "revoked_by": row.revoked_by,
        "revoked_at": row.revoked_at,
        "revoke_reason": row.revoke_reason,
        "version": row.version,
    }


def _require_tool(
    service, session, project_id: str, tool_id: str
) -> ToolRegistryEntry:
    tool = session.get(ToolRegistryEntry, tool_id)
    if tool is None or tool.project_id != project_id:
        raise DomainError("not_found", "tool not found", 404)
    return tool


def _require_task(service, session, task_id: str) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise DomainError("not_found", "task not found", 404)
    return task


def _tool_grant_in_tx(
    session, task_id: str, tool_id: str, action: str
) -> ToolAuthorizationGrant | None:
    return session.execute(
        select(ToolAuthorizationGrant)
        .where(
            ToolAuthorizationGrant.task_id == task_id,
            ToolAuthorizationGrant.tool_registry_id == tool_id,
            ToolAuthorizationGrant.action == action,
            ToolAuthorizationGrant.status == "active",
        )
        .order_by(
            ToolAuthorizationGrant.granted_at.desc(),
            ToolAuthorizationGrant.id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()


def _latest_grant_in_tx(session, task_id: str, tool_id: str, action: str):
    return session.execute(
        select(ToolAuthorizationGrant)
        .where(
            ToolAuthorizationGrant.task_id == task_id,
            ToolAuthorizationGrant.tool_registry_id == tool_id,
            ToolAuthorizationGrant.action == action,
        )
        .order_by(
            ToolAuthorizationGrant.granted_at.desc(),
            ToolAuthorizationGrant.id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()


def _active_mandate_for_task_in_tx(
    session, task: Task, mandate_id: str, *, action: str | None = None,
    tool_key: str | None = None,
) -> TaskMandate:
    mandate = session.get(TaskMandate, mandate_id)
    if (
        mandate is None
        or mandate.project_id != task.project_id
        or mandate.task_id != task.id
        or mandate.revision_id != task.current_revision_id
    ):
        raise DomainError(
            "tool_mandate_invalid", "task mandate is not valid for this task", 403
        )
    if mandate.status != "active":
        raise DomainError(
            "tool_mandate_invalid", "task mandate is not active", 403
        )
    if mandate.expires_at:
        parsed = _parse_ts(mandate.expires_at)
        if parsed <= datetime.now(timezone.utc):
            raise DomainError(
                "tool_mandate_invalid", "task mandate has expired", 403
            )
    try:
        verify_mandate_chain(session, mandate)
    except DomainError:
        raise DomainError(
            "tool_mandate_invalid", "task mandate chain is invalid", 403
        ) from None
    if action is not None and action not in list(mandate.allowed_actions or []):
        raise DomainError(
            "tool_scope_exceeded", "action is not permitted by mandate", 403
        )
    if tool_key is not None and tool_key not in list(mandate.allowed_tools or []):
        raise DomainError(
            "tool_scope_exceeded", "tool is not permitted by mandate", 403
        )
    return mandate


def _grant_scope_allows(
    grant: ToolAuthorizationGrant, tool_key: str, action: str, arguments: dict
) -> None:
    try:
        scope = json.loads(grant.scope_json or "{}")
    except (TypeError, ValueError):
        raise DomainError("tool_scope_exceeded", "grant scope is invalid", 403) from None
    if not isinstance(scope, dict):
        raise DomainError("tool_scope_exceeded", "grant scope is invalid", 403)
    allowed_actions = scope.get("allowed_actions")
    if allowed_actions is not None and (
        not isinstance(allowed_actions, list) or action not in allowed_actions
    ):
        raise DomainError(
            "tool_scope_exceeded", "action exceeds grant scope", 403
        )
    allowed_tools = scope.get("allowed_tools")
    if allowed_tools is not None and (
        not isinstance(allowed_tools, list) or tool_key not in allowed_tools
    ):
        raise DomainError(
            "tool_scope_exceeded", "tool exceeds grant scope", 403
        )
    allowed_keys = scope.get("allowed_argument_keys")
    if allowed_keys is not None:
        if not isinstance(allowed_keys, list) or not set(arguments).issubset(
            set(allowed_keys)
        ):
            raise DomainError(
                "tool_scope_exceeded", "arguments exceed grant scope", 403
            )


def register_tool(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "tool.registry.manage")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    normalized = _normalize_tool_create(payload)
    _reject_secret(
        service,
        actor,
        project_id,
        {
            "tool_key": normalized["tool_key"],
            "display_name": normalized["display_name"],
            "provider": normalized["provider"],
            "credential_ref": normalized["credential_ref"],
            "scopes": normalized["scopes"],
        },
    )
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _authorize_readonly(
            service, session, actor, "tool.registry.manage", project_id
        )
    request_payload = {
        "project_id": project_id,
        "actor_id": actor.actor_id,
        "payload": normalized,
    }
    try:
        with service.database.session() as session, session.begin():

            def action():
                duplicate = session.execute(
                    select(ToolRegistryEntry.id).where(
                        ToolRegistryEntry.project_id == project_id,
                        ToolRegistryEntry.tool_key == normalized["tool_key"],
                    )
                ).scalars().first()
                if duplicate is not None:
                    raise DomainError(
                        "tool_key_conflict", "tool_key already exists", 409
                    )
                ts = now()
                tool = ToolRegistryEntry(
                    id=new_id("TOOL"),
                    project_id=project_id,
                    tool_key=normalized["tool_key"],
                    display_name=normalized["display_name"],
                    tool_kind=normalized["tool_kind"],
                    provider=normalized["provider"],
                    risk_level=normalized["risk_level"],
                    credential_ref=normalized["credential_ref"],
                    scopes_json=json.dumps(normalized["scopes"], ensure_ascii=False),
                    status="pending",
                    status_reason=None,
                    decided_by=None,
                    decided_at=None,
                    created_by=actor.actor_id,
                    created_at=ts,
                    updated_at=ts,
                    version=1,
                )
                session.add(tool)
                session.flush()
                service._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="tool.registry.registered",
                    object_type="tool_registry",
                    object_id=tool.id,
                    project_id=project_id,
                    payload={"tool_key": tool.tool_key, "tool_kind": tool.tool_kind},
                )
                return {"tool": _tool_view(tool)}

            return service._idempotent(
                session,
                f"tool.registry.register:{project_id}:{actor.actor_id}",
                idempotency_key,
                request_payload,
                action,
            )
    except IntegrityError as exc:
        if (
            isinstance(exc.orig, sqlite3.IntegrityError)
            and _IDEMPOTENCY_UNIQUE in str(exc.orig)
        ):
            with service.database.session() as session:
                row = session.execute(
                    select(IdempotencyKey).where(
                        IdempotencyKey.scope
                        == f"tool.registry.register:{project_id}:{actor.actor_id}",
                        IdempotencyKey.key == idempotency_key,
                    )
                ).scalar_one_or_none()
                if row is not None:
                    if row.request_hash != payload_hash(request_payload):
                        raise DomainError(
                            "idempotency_conflict",
                            "same key with a different payload",
                            409,
                        ) from None
                    return json.loads(row.response_json)
        raise DomainError("tool_key_conflict", "tool_key already exists", 409) from exc


def list_tools(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    tool_kind: str | None = None,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    service._precheck_actor_type(actor, "tool.registry.read")
    if tool_kind is not None and tool_kind not in _TOOL_KINDS:
        raise DomainError("validation_error", "tool_kind is invalid", 422)
    if status is not None and status not in _TOOL_STATUSES:
        raise DomainError("validation_error", "status is invalid", 422)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise DomainError("validation_error", "limit is invalid", 422)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _authorize_readonly(service, session, actor, "tool.registry.read", project_id)
        if _worker_hidden(session, actor, project_id):
            raise DomainError("not_found", "object not found", 404)
        query = select(ToolRegistryEntry).where(
            ToolRegistryEntry.project_id == project_id
        )
        if tool_kind is not None:
            query = query.where(ToolRegistryEntry.tool_kind == tool_kind)
        if status is not None:
            query = query.where(ToolRegistryEntry.status == status)
        rows = session.execute(
            query.order_by(
                ToolRegistryEntry.created_at.asc(), ToolRegistryEntry.id.asc()
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_tool_view(row) for row in rows]}


def approve_tool(
    service,
    actor: ActorContext,
    project_id: str,
    tool_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "tool.registry.approve")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    normalized = _normalize_tool_approve(payload)
    _reject_secret(service, actor, project_id, {"reason": normalized["reason"]})
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _authorize_readonly(
            service, session, actor, "tool.registry.approve", project_id
        )
        _require_tool(service, session, project_id, tool_id)
    request_payload = {
        "project_id": project_id,
        "tool_id": tool_id,
        "actor_id": actor.actor_id,
        "payload": normalized,
    }
    with service.database.session() as session, session.begin():
        tool = _require_tool(service, session, project_id, tool_id)

        def action():
            if normalized["expected_version"] != tool.version:
                raise DomainError(
                    "stale_version", "tool changed before this request", 409
                )
            if tool.status not in ("pending", "disabled"):
                raise DomainError(
                    "tool_status_transition_invalid",
                    "only pending or disabled tools can be approved",
                    409,
                )
            previous = tool.status
            result = session.execute(
                update(ToolRegistryEntry)
                .where(
                    ToolRegistryEntry.id == tool.id,
                    ToolRegistryEntry.version == normalized["expected_version"],
                )
                .values(
                    status="approved",
                    status_reason=normalized["reason"],
                    decided_by=actor.actor_id,
                    decided_at=now(),
                    updated_at=now(),
                    version=ToolRegistryEntry.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "tool changed before this request", 409
                )
            session.refresh(tool)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="tool.registry.approved",
                object_type="tool_registry",
                object_id=tool.id,
                project_id=project_id,
                payload={
                    "from_status": previous,
                    "to_status": "approved",
                    "reason": normalized["reason"],
                },
            )
            return {"tool": _tool_view(tool)}

        return service._idempotent(
            session,
            f"tool.registry.approve:{project_id}:{tool_id}:{actor.actor_id}",
            idempotency_key,
            request_payload,
            action,
        )


def update_tool_status(
    service,
    actor: ActorContext,
    project_id: str,
    tool_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "tool.registry.status")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    normalized = _normalize_tool_status(payload)
    _reject_secret(service, actor, project_id, {"reason": normalized["reason"]})
    with service.database.session() as session:
        service._require(session, Project, project_id, "project")
        _authorize_readonly(
            service, session, actor, "tool.registry.status", project_id
        )
        _require_tool(service, session, project_id, tool_id)
    request_payload = {
        "project_id": project_id,
        "tool_id": tool_id,
        "actor_id": actor.actor_id,
        "payload": normalized,
    }
    with service.database.session() as session, session.begin():
        tool = _require_tool(service, session, project_id, tool_id)

        def action():
            if normalized["expected_version"] != tool.version:
                raise DomainError(
                    "stale_version", "tool changed before this request", 409
                )
            previous = tool.status
            target = normalized["status"]
            allowed = {
                ("pending", "disabled"),
                ("pending", "revoked"),
                ("approved", "disabled"),
                ("approved", "revoked"),
                ("disabled", "revoked"),
            }
            if (previous, target) not in allowed:
                raise DomainError(
                    "tool_status_transition_invalid",
                    f"invalid tool status transition: {previous} -> {target}",
                    409,
                )
            result = session.execute(
                update(ToolRegistryEntry)
                .where(
                    ToolRegistryEntry.id == tool.id,
                    ToolRegistryEntry.version == normalized["expected_version"],
                )
                .values(
                    status=target,
                    status_reason=normalized["reason"],
                    updated_at=now(),
                    version=ToolRegistryEntry.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "tool changed before this request", 409
                )
            session.refresh(tool)
            revoked_grant_ids: list[str] = []
            if target == "revoked":
                ts = now()
                grants = session.execute(
                    select(ToolAuthorizationGrant).where(
                        ToolAuthorizationGrant.tool_registry_id == tool.id,
                        ToolAuthorizationGrant.status == "active",
                    )
                ).scalars().all()
                for grant in grants:
                    grant.status = "revoked"
                    grant.revoked_by = actor.actor_id
                    grant.revoked_at = ts
                    grant.revoke_reason = normalized["reason"]
                    grant.version += 1
                    revoked_grant_ids.append(grant.id)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="tool.registry.status_changed",
                object_type="tool_registry",
                object_id=tool.id,
                project_id=project_id,
                payload={
                    "from_status": previous,
                    "to_status": target,
                    "reason": normalized["reason"],
                    "revoked_grant_ids": revoked_grant_ids,
                },
            )
            return {
                "tool": _tool_view(tool),
                "revoked_grant_ids": revoked_grant_ids,
            }

        return service._idempotent(
            session,
            f"tool.registry.status:{project_id}:{tool_id}:{actor.actor_id}",
            idempotency_key,
            request_payload,
            action,
        )


def grant_tool_authorization(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "tool.authorization.grant")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    normalized = _normalize_grant(payload)
    _reject_secret(
        service,
        actor,
        None,
        {"action": normalized["action"], "scope": normalized["scope"]},
    )
    with service.database.session() as session:
        task = _require_task(service, session, task_id)
        _authorize_readonly(
            service, session, actor, "tool.authorization.grant", task.project_id
        )
        _require_tool(service, session, task.project_id, normalized["tool_id"])
    request_payload = {
        "task_id": task_id,
        "actor_id": actor.actor_id,
        "payload": normalized,
    }
    with service.database.session() as session, session.begin():
        task = _require_task(service, session, task_id)
        tool = _require_tool(service, session, task.project_id, normalized["tool_id"])

        def action():
            if tool.status != "approved":
                raise DomainError(
                    "tool_not_approved", "tool is not approved", 409
                )
            _active_mandate_for_task_in_tx(
                session,
                task,
                normalized["mandate_id"],
                action=normalized["action"],
                tool_key=tool.tool_key,
            )
            instance_id = normalized["agent_instance_id"]
            session_id = normalized["session_id"]
            instance = None
            if instance_id is not None:
                instance = session.get(AgentInstance, instance_id)
                if instance is None or instance.project_id != task.project_id:
                    raise DomainError("not_found", "agent instance not found", 404)
                if not instance.bound_task_id or instance.bound_task_id != task.id:
                    raise DomainError(
                        "tool_mandate_invalid",
                        "agent instance is not bound to this task",
                        403,
                    )
            if session_id is not None:
                agent_session = session.get(AgentSession, session_id)
                if (
                    agent_session is None
                    or agent_session.project_id != task.project_id
                    or (
                        instance is not None
                        and agent_session.agent_instance_id != instance.id
                    )
                ):
                    raise DomainError("not_found", "agent session not found", 404)
                if not agent_session.task_id or agent_session.task_id != task.id:
                    raise DomainError(
                        "tool_mandate_invalid",
                        "agent session is not bound to this task",
                        403,
                    )
            existing_query = select(ToolAuthorizationGrant.id).where(
                ToolAuthorizationGrant.project_id == task.project_id,
                ToolAuthorizationGrant.tool_registry_id == tool.id,
                ToolAuthorizationGrant.task_id == task.id,
                ToolAuthorizationGrant.action == normalized["action"],
                ToolAuthorizationGrant.status == "active",
            )
            if instance_id is None:
                existing_query = existing_query.where(
                    ToolAuthorizationGrant.agent_instance_id.is_(None)
                )
            else:
                existing_query = existing_query.where(
                    ToolAuthorizationGrant.agent_instance_id == instance_id
                )
            if session_id is None:
                existing_query = existing_query.where(
                    ToolAuthorizationGrant.session_id.is_(None)
                )
            else:
                existing_query = existing_query.where(
                    ToolAuthorizationGrant.session_id == session_id
                )
            existing = session.execute(existing_query).scalars().first()
            if existing is not None:
                raise DomainError(
                    "tool_status_transition_invalid",
                    "an active authorization already exists for this scope",
                    409,
                )
            grant = ToolAuthorizationGrant(
                id=new_id("TOOLGR"),
                project_id=task.project_id,
                tool_registry_id=tool.id,
                task_id=task.id,
                mandate_id=normalized["mandate_id"],
                agent_instance_id=instance_id,
                session_id=session_id,
                action=normalized["action"],
                scope_json=json.dumps(normalized["scope"], ensure_ascii=False),
                status="active",
                granted_by=actor.actor_id,
                granted_at=now(),
                expires_at=normalized["expires_at"],
                version=1,
            )
            session.add(grant)
            try:
                session.flush()
            except IntegrityError as exc:
                if (
                    isinstance(exc.orig, sqlite3.IntegrityError)
                    and "tool_authorization_grants" in str(exc.orig)
                ):
                    raise DomainError(
                        "tool_status_transition_invalid",
                        "an active authorization already exists for this scope",
                        409,
                    ) from exc
                raise
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="tool.authorization.granted",
                object_type="tool_authorization",
                object_id=grant.id,
                project_id=task.project_id,
                payload={
                    "tool_id": tool.id,
                    "task_id": task.id,
                    "mandate_id": normalized["mandate_id"],
                    "action": normalized["action"],
                },
            )
            return {"authorization": _grant_view(grant)}

        return service._idempotent(
            session,
            f"tool.authorization.grant:{task_id}:{actor.actor_id}",
            idempotency_key,
            request_payload,
            action,
        )


def list_tool_authorizations(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    service._precheck_actor_type(actor, "tool.authorization.read")
    if status is not None and status not in _GRANT_STATUSES:
        raise DomainError("validation_error", "status is invalid", 422)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise DomainError("validation_error", "limit is invalid", 422)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise DomainError("validation_error", "offset is invalid", 422)
    with service.database.session() as session:
        task = _require_task(service, session, task_id)
        _authorize_readonly(
            service, session, actor, "tool.authorization.read", task.project_id
        )
        if _worker_hidden(session, actor, task.project_id):
            raise DomainError("not_found", "object not found", 404)
        query = select(ToolAuthorizationGrant).where(
            ToolAuthorizationGrant.task_id == task.id
        )
        if status is not None:
            query = query.where(ToolAuthorizationGrant.status == status)
        rows = session.execute(
            query.order_by(
                ToolAuthorizationGrant.granted_at.asc(),
                ToolAuthorizationGrant.id.asc(),
            )
            .offset(offset)
            .limit(limit)
        ).scalars().all()
        return {"items": [_grant_view(row) for row in rows]}


def revoke_tool_authorization(
    service,
    actor: ActorContext,
    grant_id: str,
    *,
    payload: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "tool.authorization.revoke")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    normalized = _normalize_revoke(payload)
    _reject_secret(service, actor, None, {"reason": normalized["reason"]})
    with service.database.session() as session:
        grant = session.get(ToolAuthorizationGrant, grant_id)
        if grant is None:
            raise DomainError("not_found", "authorization not found", 404)
        _authorize_readonly(
            service,
            session,
            actor,
            "tool.authorization.revoke",
            grant.project_id,
        )
    project_id = grant.project_id
    request_payload = {
        "grant_id": grant_id,
        "actor_id": actor.actor_id,
        "payload": normalized,
    }
    with service.database.session() as session, session.begin():
        grant = session.get(ToolAuthorizationGrant, grant_id)
        if grant is None or grant.project_id != project_id:
            raise DomainError("not_found", "authorization not found", 404)

        def action():
            if normalized["expected_version"] != grant.version:
                raise DomainError(
                    "stale_version", "authorization changed before request", 409
                )
            if grant.status == "revoked":
                raise DomainError(
                    "tool_authorization_revoked",
                    "authorization is already revoked",
                    409,
                )
            if grant.status == "expired":
                raise DomainError(
                    "tool_authorization_expired",
                    "authorization has expired",
                    409,
                )
            result = session.execute(
                update(ToolAuthorizationGrant)
                .where(
                    ToolAuthorizationGrant.id == grant.id,
                    ToolAuthorizationGrant.version == normalized["expected_version"],
                    ToolAuthorizationGrant.status == "active",
                )
                .values(
                    status="revoked",
                    revoked_by=actor.actor_id,
                    revoked_at=now(),
                    revoke_reason=normalized["reason"],
                    version=ToolAuthorizationGrant.version + 1,
                )
            )
            if result.rowcount != 1:
                raise DomainError(
                    "stale_version", "authorization changed before request", 409
                )
            session.refresh(grant)
            service._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="tool.authorization.revoked",
                object_type="tool_authorization",
                object_id=grant.id,
                project_id=project_id,
                payload={"reason": normalized["reason"]},
            )
            return {"authorization": _grant_view(grant)}

        return service._idempotent(
            session,
            f"tool.authorization.revoke:{grant_id}:{actor.actor_id}",
            idempotency_key,
            request_payload,
            action,
        )


def _expire_grant(service, grant_id: str) -> None:
    """到期单向 ``active -> expired``，独立事务提交后由调用方抛 409。"""
    with service.database.session() as session, session.begin():
        grant = session.get(ToolAuthorizationGrant, grant_id)
        if grant is None or grant.status != "active":
            return
        result = session.execute(
            update(ToolAuthorizationGrant)
            .where(
                ToolAuthorizationGrant.id == grant.id,
                ToolAuthorizationGrant.status == "active",
            )
            .values(status="expired", version=ToolAuthorizationGrant.version + 1)
        )
        if result.rowcount == 1:
            service._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="tool.authorization.expired",
                object_type="tool_authorization",
                object_id=grant.id,
                project_id=grant.project_id,
                payload={"expires_at": grant.expires_at},
            )


def invoke_registered_tool(
    service,
    actor: ActorContext,
    task_id: str,
    *,
    tool_key: str,
    action: str,
    arguments: dict,
    idempotency_key: str | None,
) -> dict:
    service._precheck_actor_type(actor, "tool.invoke")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise DomainError(
            "idempotency_key_required", "Idempotency-Key is required", 422
        )
    if not isinstance(tool_key, str) or not 2 <= len(tool_key.strip()) <= 64:
        raise DomainError("validation_error", "tool_key is invalid", 422)
    if not isinstance(action, str) or not 2 <= len(action.strip()) <= 64:
        raise DomainError("validation_error", "action is invalid", 422)
    if not isinstance(arguments, dict):
        raise DomainError("validation_error", "arguments must be an object", 422)
    tool_key = tool_key.strip()
    action = action.strip()
    _reject_secret(service, actor, None, {"arguments": arguments})
    scope = (
        f"tool.invoke:{task_id}:{actor.actor_id}:"
        f"{tool_key}:{action}"
    )
    request_payload = {
        "task_id": task_id,
        "actor_id": actor.actor_id,
        "tool_key": tool_key,
        "action": action,
        "arguments": arguments,
    }
    expected_hash = payload_hash(request_payload)
    project_id: str | None = None
    authorized = False
    expired_grant_id: str | None = None
    token = ""
    grant_id = ""
    grant_mandate_id = ""
    try:
        with service.database.session() as session:
            task = _require_task(service, session, task_id)
            project_id = task.project_id
            _authorize_readonly(
                service, session, actor, "tool.invoke", task.project_id
            )
            authorized = True
            existing_key = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing_key is not None:
                if existing_key.request_hash != expected_hash:
                    raise DomainError(
                        "idempotency_conflict",
                        "the same idempotency key was used with a different payload",
                        409,
                    )
                return json.loads(existing_key.response_json)
            tool = session.execute(
                select(ToolRegistryEntry).where(
                    ToolRegistryEntry.project_id == task.project_id,
                    ToolRegistryEntry.tool_key == tool_key,
                )
            ).scalar_one_or_none()
            if tool is None:
                raise DomainError(
                    "tool_not_registered", "tool is not registered", 404
                )
            if tool.status != "approved":
                raise DomainError(
                    "tool_not_approved", "tool is not approved", 409
                )
            grant = _tool_grant_in_tx(session, task.id, tool.id, action)
            if grant is not None and grant.expires_at is not None:
                if _parse_ts(grant.expires_at) <= datetime.now(timezone.utc):
                    expired_grant_id = grant.id
            if expired_grant_id is None:
                if grant is None:
                    latest = _latest_grant_in_tx(session, task.id, tool.id, action)
                    if latest is None:
                        raise DomainError(
                            "tool_authorization_missing",
                            "active tool authorization is required",
                            403,
                        )
                    if latest.status == "revoked":
                        raise DomainError(
                            "tool_authorization_revoked",
                            "tool authorization has been revoked",
                            409,
                        )
                    raise DomainError(
                        "tool_authorization_expired",
                        "tool authorization has expired",
                        409,
                    )
                mandate = _active_mandate_for_task_in_tx(
                    session,
                    task,
                    grant.mandate_id,
                    action=action,
                    tool_key=tool_key,
                )
                _grant_scope_allows(grant, tool_key, action, arguments)
                if not grant.agent_instance_id or not grant.session_id:
                    raise DomainError(
                        "unauthenticated_tool_bypass_denied",
                        "authorization must bind an execution point",
                        403,
                    )
                try:
                    token = service.authorize_execution_point(
                        actor,
                        mandate_id=grant.mandate_id,
                        expected_mandate_version=mandate.mandate_version,
                        agent_instance_id=grant.agent_instance_id,
                        session_id=grant.session_id,
                        project_id=task.project_id,
                        action=action,
                        tool_name=tool_key,
                    )["execution_token"]
                except DomainError as exc:
                    if exc.code == "mandate_scope_exceeded":
                        raise DomainError(
                            "tool_scope_exceeded",
                            "execution point scope is exceeded",
                            403,
                        ) from None
                    if exc.code.startswith("mandate") or exc.code in (
                        "invalid_daemon_binding",
                        "stale_session",
                        "cross_project_mandate_denied",
                    ):
                        raise DomainError(
                            "tool_mandate_invalid",
                            "task mandate is invalid for this execution point",
                            403,
                        ) from None
                    raise DomainError(
                        "unauthenticated_tool_bypass_denied",
                        "execution point could not be authenticated",
                        403,
                    ) from None
                grant_id = grant.id
                grant_mandate_id = grant.mandate_id
        if expired_grant_id is not None:
            _expire_grant(service, expired_grant_id)
            raise DomainError(
                "tool_authorization_expired",
                "authorization has expired",
                409,
            )

        from .adapters.boundaries import AuthorizedToolCall

        adapters = service._ensure_runtime_bindings()[0]
        result = adapters.tool_mcp.invoke_tool(
            AuthorizedToolCall(
                project_id=project_id,
                actor_id=actor.actor_id,
                action=action,
                tool_name=tool_key,
                arguments=arguments,
                execution_token=token,
                mandate_id=grant_mandate_id,
            )
        )
        try:
            with service.database.session() as session, session.begin():

                def action_call():
                    service._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="tool.invoke.executed",
                        object_type="tool_authorization",
                        object_id=grant_id,
                        project_id=project_id,
                        payload={
                            "tool_key": tool_key,
                            "action": action,
                            "redacted": result.redacted,
                        },
                    )
                    return {
                        "tool_call": {
                            "tool_key": tool_key,
                            "action": action,
                            "ok": result.ok,
                            "output": result.output,
                            "redacted": result.redacted,
                        },
                        "authorization_id": grant_id,
                        "task_id": task_id,
                    }

                return service._idempotent(
                    session,
                    scope,
                    idempotency_key,
                    request_payload,
                    action_call,
                )
        except IntegrityError as exc:
            if (
                isinstance(exc.orig, sqlite3.IntegrityError)
                and _IDEMPOTENCY_UNIQUE in str(exc.orig)
            ):
                with service.database.session() as session:
                    row = session.execute(
                        select(IdempotencyKey).where(
                            IdempotencyKey.scope == scope,
                            IdempotencyKey.key == idempotency_key,
                        )
                    ).scalar_one_or_none()
                    if row is not None:
                        if row.request_hash != expected_hash:
                            raise DomainError(
                                "idempotency_conflict",
                                "the same idempotency key was used with a different payload",
                                409,
                            ) from None
                        return json.loads(row.response_json)
            raise
    except DomainError as exc:
        if authorized and project_id is not None:
            service._record_rejection(
                actor, "tool.invoke", "tool_registry", tool_key, exc.code,
                project_id=project_id,
            )
        raise