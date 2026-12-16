"""P7-S7 全局搜索与脱敏诊断导出（diagnostics）。

冻结契约 §3.2.6 / §3.8 / §3.10：

- ``global_search``：只读零审计、零写事务；逐对象鉴权，受限测试员强制收窄为
  已授权 ``bug``，``total`` 仅等于可见条数，不暴露未授权数量差。
- ``export_redacted_diagnostics``：404 防探测 -> 角色硬门禁 403 -> 参数 422 ->
  空导出 422 -> 完整构建后才写 ``gui.diagnostics.exported`` 审计（payload 不含内容）。

全部标题/摘要经白名单投影与递归脱敏：Token、Cookie、私钥、``credential_ref``、
宿主绝对路径、SSH 别名、内网/回环地址、会话/线程敏感 ID、推理草稿与证据 URL
凭据参数一律拒绝输出。

遵循 ADR-08 §5.2 内部核心模块约束（禁 Protocol / ABC）。
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone

from sqlalchemy import select

from .models import (
    AgentProfile,
    AuditEvent,
    BudgetPool,
    BugCase,
    BugReport,
    BugRetestRecord,
    BugTargetRelease,
    GitDelivery,
    MemoryArtifact,
    Project,
    RouterInbox,
    Skill,
    Task,
    TaskEvent,
    TaskMandate,
    TeamChannel,
    WatchdogFinding,
    WorkbenchConversation,
)
from .service import (
    DEVELOPER,
    PROJECT_ROLE_CAP,
    SUPREME,
    WORKER,
    ActorContext,
    DomainError,
    new_id,
    now,
)
from .team_chat import _membership_role, _restricted_tester

REDACTION_VERSION = "p7s7-redaction-v1"

SEARCH_KINDS = (
    "conversation",
    "channel_message",
    "task",
    "bug",
    "agent",
    "skill",
    "git_ci",
    "authorization",
)
EXPORT_SECTIONS = ("health", "tasks", "events", "audit", "watchdog", "budgets")
EXPORT_FORMATS = ("json", "zip")
_EXPORT_AUDIT_ACTION = "gui.diagnostics.exported"
_AUTHORIZATION_ACTIONS = ("auth.forbidden", "auth.denied", _EXPORT_AUDIT_ACTION)

# --------------------------------------------------------------------------- #
# 脱敏原语（§3.8 冻结清单）
# --------------------------------------------------------------------------- #
_SENSITIVE_KEY_FRAGMENTS = (
    "token",
    "cookie",
    "secret",
    "password",
    "passwd",
    "private_key",
    "credential",
    "api_key",
    "apikey",
    "authorization",
    "bootstrap",
    "ssh_key",
    "ssh_alias",
    "chain_of_thought",
    "reasoning",
    "thought",
    "draft",
    "session_id",
    "thread_id",
)
_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'<>|]*"
    r"|\\\\[^\s\"'<>|]+"
    r"|/(?:home|Users|root|opt|private|var|tmp)/[^\s\"'<>|]*)"
)
_URL_CRED_RE = re.compile(
    r"(?i)([?&](?:access_token|token|sig|signature|key|secret|password)=)[^&\s]+"
)
_PRIVATE_IP_RE = re.compile(
    r"\b(?:10\.\d{1,3}|192\.168\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3})"
    r"\.\d{1,3}(?::\d+)?"
)
_LOOPBACK_RE = re.compile(
    r"(?i)\b(?:localhost|127\.0\.0\.1|0\.0\.0\.0|::1)(?::\d+)?"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{6,}")
_SECRET_WORD_RE = re.compile(r"(?i)\bsecret[-_][A-Za-z0-9._\-]{4,}")
_TOKEN_TEXT_RE = re.compile(
    r"(?i)\b(?:token|secret|passwd|password|apikey|api_key)\b"
    r"(?:\s*(?:[:=]|is)\s*|\s+)[A-Za-z0-9._\-]{4,}"
)
_BARE_TOKEN_RE = re.compile(r"\b(?:ghp_|gho_|github_pat_)[A-Za-z0-9_]{6,}")
_BARE_SK_RE = re.compile(r"\bsk-[A-Za-z0-9][A-Za-z0-9._\-]{5,}")
_PRIVATE_KEY_HEADER_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_COOKIE_RE = re.compile(r"(?i)\bcookie\s*[:=]\s*[^\s;,\"']+")


def _like_pattern(text: str) -> str:
    """把用户输入转为 LIKE 字面模式：转义 ``%``/``_``/``\\`` 通配符。"""
    escaped = (
        text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )
    return f"%{escaped}%"


def _matches_text(text: str, *values) -> bool:
    """SQLite 之外的二次校验：大小写不敏感的字面子串匹配。"""
    needle = text.lower()
    return any(needle in str(value or "").lower() for value in values)


def is_sensitive_key(key) -> bool:
    """键名是否命中 §3.8 拒绝清单（大小写不敏感、按片段匹配）。"""
    lowered = str(key).lower()
    return any(fragment in lowered for fragment in _SENSITIVE_KEY_FRAGMENTS)


def redact_text(value):
    """对字符串做路径/地址/凭据/推理脱敏；非字符串原样返回。"""
    if not isinstance(value, str):
        return value
    text = _URL_CRED_RE.sub(r"\1[redacted]", value)
    text = _PRIVATE_KEY_HEADER_RE.sub("[redacted-key]", text)
    text = _BARE_TOKEN_RE.sub("[redacted-token]", text)
    text = _BARE_SK_RE.sub("[redacted-token]", text)
    text = _COOKIE_RE.sub("[redacted-cookie]", text)
    text = _ABS_PATH_RE.sub("[redacted-path]", text)
    text = _PRIVATE_IP_RE.sub("[redacted-host]", text)
    text = _LOOPBACK_RE.sub("[redacted-host]", text)
    text = _BEARER_RE.sub("[redacted-token]", text)
    text = _SECRET_WORD_RE.sub("[redacted-token]", text)
    text = _TOKEN_TEXT_RE.sub("[redacted-token]", text)
    return text


def redact_value(value, *, depth: int = 0):
    """递归脱敏：字典丢弃敏感键，列表逐项脱敏，抵御深层嵌套爆炸。"""
    if depth > 8:
        return "[redacted-depth]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            str(key): redact_value(item, depth=depth + 1)
            for key, item in value.items()
            if not is_sensitive_key(key)
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(item, depth=depth + 1) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact_text(str(value))


def redacted_audit_row(row: AuditEvent) -> dict:
    """审计白名单投影：省略原始 payload，仅保留脱敏后的公开键。"""
    return {
        "audit_id": row.audit_id,
        "action": row.action,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "created_at": row.created_at,
        "payload": redact_value(row.payload or {}),
    }


# --------------------------------------------------------------------------- #
# 公共项目判定
# --------------------------------------------------------------------------- #
def _project_role(service, actor: ActorContext, project_id: str) -> str | None:
    """项目存在性与成员校验；非成员/不存在统一 404（不泄露存在性）。"""
    with service.database.session() as session:
        role = _membership_role(session, actor, project_id)
        project = session.get(Project, project_id)
    member_ok = actor.actor_type == SUPREME or role is not None
    if project is None or not member_ok:
        raise DomainError("project_not_found", "project not found", 404)
    return role


def _restricted_case_ids(session, actor: ActorContext, project_id: str) -> set[str]:
    """受限测试员可见 bug_case：本人报告、本人复测或项目内已绑定目标版本。"""
    ids: set[str] = set()
    for (case_id,) in session.execute(
        select(BugReport.case_id).where(
            BugReport.reporter_actor_id == actor.actor_id,
            BugReport.project_id == project_id,
        )
    ).all():
        ids.add(case_id)
    for (case_id,) in session.execute(
        select(BugRetestRecord.bug_case_id).where(
            BugRetestRecord.tester_actor_id == actor.actor_id,
            BugRetestRecord.project_id == project_id,
        )
    ).all():
        ids.add(case_id)
    for (case_id,) in session.execute(
        select(BugTargetRelease.bug_case_id).where(
            BugTargetRelease.project_id == project_id)
    ).all():
        ids.add(case_id)
    return ids


# --------------------------------------------------------------------------- #
# 1. 全局搜索
# --------------------------------------------------------------------------- #
def _validate_search_scope(q, kinds, limit):
    if not isinstance(q, str):
        raise DomainError("search_scope_invalid", "search scope is invalid", 422)
    text = q.strip()
    if not (1 <= len(text) <= 200):
        raise DomainError("search_scope_invalid", "search scope is invalid", 422)
    if kinds is None:
        requested = list(SEARCH_KINDS)
    elif isinstance(kinds, (list, tuple, set)):
        requested = []
        for item in kinds:
            if not isinstance(item, str) or item not in SEARCH_KINDS:
                raise DomainError(
                    "search_scope_invalid", "search scope is invalid", 422)
            if item not in requested:
                requested.append(item)
        if not requested:
            raise DomainError(
                "search_scope_invalid", "search scope is invalid", 422)
    else:
        raise DomainError("search_scope_invalid", "search scope is invalid", 422)
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 100):
        raise DomainError("search_scope_invalid", "search scope is invalid", 422)
    return text, requested, limit


def _search_item(kind: str, object_id: str, title, snippet, status, updated_at) -> dict:
    return {
        "kind": kind,
        "object_id": object_id,
        "title": redact_text(title),
        "snippet": redact_text(snippet),
        "status": status,
        "updated_at": updated_at,
    }


def _search_conversations(session, actor, project_id, text):
    rows = session.execute(
        select(WorkbenchConversation)
        .where(
            WorkbenchConversation.project_id == project_id,
            WorkbenchConversation.title.like(_like_pattern(text), escape="\\"),
        )
        .order_by(
            WorkbenchConversation.updated_at.desc(),
            WorkbenchConversation.conversation_id.asc(),
        )
    ).scalars().all()
    items = []
    for row in rows:
        if not _matches_text(text, row.title):
            continue
        if row.visibility_scope == "personal_private":
            if actor.actor_type != SUPREME and row.owner_actor_id != actor.actor_id:
                continue
        items.append(_search_item(
            "conversation", row.conversation_id, row.title, row.title,
            "archived" if row.archived else "active", row.updated_at))
    return items


def _search_channel_messages(session, actor, project_id, text):
    channel_ids = [
        channel_id for (channel_id,) in session.execute(
            select(TeamChannel.channel_id).where(
                TeamChannel.project_id == project_id)
        ).all()
    ]
    refs = [f"channel:{channel_id}" for channel_id in channel_ids]
    rows = []
    if refs:
        rows = session.execute(
            select(RouterInbox)
            .where(
                RouterInbox.project_id == project_id,
                RouterInbox.conversation_ref.in_(refs),
                RouterInbox.visibility_scope != "personal_private",
            )
            .order_by(RouterInbox.seq_id.asc(), RouterInbox.event_id.asc())
        ).scalars().all()
    items = []
    event_ids: list[str] = []
    payload_refs: list[str] = []
    for row in rows:
        event_ids.append(row.event_id)
        if row.payload_ref:
            payload_refs.append(row.payload_ref)
        if not _matches_text(text, row.payload_ref, row.event_type):
            continue
        items.append(_search_item(
            "channel_message", row.event_id, row.event_type, row.payload_ref,
            row.status, row.updated_at))
    link = None
    if event_ids and payload_refs:
        link = (
            MemoryArtifact.event_id.in_(event_ids)
            | MemoryArtifact.storage_ref.in_(payload_refs)
        )
    elif event_ids:
        link = MemoryArtifact.event_id.in_(event_ids)
    elif payload_refs:
        link = MemoryArtifact.storage_ref.in_(payload_refs)
    if link is None:
        return items
    artifacts = session.execute(
        select(MemoryArtifact)
        .where(
            MemoryArtifact.project_id == project_id,
            MemoryArtifact.visibility_scope != "personal_private",
            link,
        )
        .order_by(MemoryArtifact.created_at.asc(), MemoryArtifact.artifact_id.asc())
    ).scalars().all()
    for artifact in artifacts:
        if not _matches_text(text, artifact.artifact_kind, artifact.storage_ref):
            continue
        items.append(_search_item(
            "channel_message", artifact.artifact_id,
            f"artifact:{artifact.artifact_kind or 'unknown'}",
            artifact.storage_ref, artifact.visibility_scope, artifact.created_at))
    return items


def _search_tasks(session, actor, project_id, text):
    rows = session.execute(
        select(Task)
        .where(
            Task.project_id == project_id,
            Task.title.like(_like_pattern(text), escape="\\")
            | Task.goal.like(_like_pattern(text), escape="\\"),
        )
        .order_by(Task.updated_at.desc(), Task.id.asc())
    ).scalars().all()
    return [
        _search_item("task", row.id, row.title, row.goal,
                     row.lifecycle_status, row.updated_at)
        for row in rows
        if _matches_text(text, row.title, row.goal)
    ]


def _search_bugs(session, actor, project_id, text, authorized):
    rows = session.execute(
        select(BugCase)
        .where(
            BugCase.project_id == project_id,
            BugCase.title.like(_like_pattern(text), escape="\\"),
        )
        .order_by(BugCase.updated_at.desc(), BugCase.id.asc())
    ).scalars().all()
    items = []
    for row in rows:
        if not _matches_text(text, row.title):
            continue
        if authorized is not None and row.id not in authorized:
            continue
        items.append(_search_item(
            "bug", row.id, row.title, row.title, row.status, row.updated_at))
    return items


def _search_agents(session, actor, project_id, text):
    rows = session.execute(
        select(AgentProfile)
        .where(
            AgentProfile.project_id == project_id,
            AgentProfile.display_name.like(_like_pattern(text), escape="\\")
            | AgentProfile.profile_key.like(_like_pattern(text), escape="\\"),
        )
        .order_by(AgentProfile.updated_at.desc(), AgentProfile.id.asc())
    ).scalars().all()
    return [
        _search_item("agent", row.id, row.display_name, row.profile_key,
                     row.status, row.updated_at)
        for row in rows
        if _matches_text(text, row.display_name, row.profile_key)
    ]


def _search_skills(session, actor, project_id, text):
    rows = session.execute(
        select(Skill)
        .where(
            Skill.project_id == project_id,
            Skill.name.like(_like_pattern(text), escape="\\")
            | Skill.summary.like(_like_pattern(text), escape="\\"),
        )
        .order_by(Skill.updated_at.desc(), Skill.id.asc())
    ).scalars().all()
    return [
        _search_item("skill", row.id, row.name, row.summary,
                     row.status, row.updated_at)
        for row in rows
        if _matches_text(text, row.name, row.summary)
    ]


def _search_git_ci(session, actor, project_id, text):
    rows = session.execute(
        select(GitDelivery)
        .where(
            GitDelivery.project_id == project_id,
            GitDelivery.branch_name.like(_like_pattern(text), escape="\\")
            | GitDelivery.diff_summary.like(_like_pattern(text), escape="\\"),
        )
        .order_by(GitDelivery.created_at.desc(), GitDelivery.id.asc())
    ).scalars().all()
    return [
        _search_item("git_ci", row.id, row.branch_name, row.diff_summary,
                     f"pr:{row.pr_number}" if row.pr_number else None,
                     row.created_at)
        for row in rows
        if _matches_text(text, row.branch_name, row.diff_summary)
    ]


def _is_authorization_action(action: str) -> bool:
    """越权/授权类审计动作：阻断、mandate 变更、诊断导出。"""
    if not action:
        return False
    return action in _AUTHORIZATION_ACTIONS or action.startswith("mandate.")


def _search_authorization(session, actor, project_id, text):
    rows = session.execute(
        select(AuditEvent)
        .where(AuditEvent.project_id == project_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    ).scalars().all()
    items = []
    for row in rows:
        if not _is_authorization_action(row.action):
            continue
        payload = row.payload or {}
        reason = str(payload.get("reason", ""))
        if not _matches_text(
                text, row.action, row.object_id, reason,
                json.dumps(payload, ensure_ascii=False)):
            continue
        items.append(_search_item(
            "authorization", row.audit_id, row.action, reason or row.action,
            "blocked", row.created_at))
    mandates = session.execute(
        select(TaskMandate)
        .where(TaskMandate.project_id == project_id)
        .order_by(TaskMandate.updated_at.desc(), TaskMandate.id.desc())
    ).scalars().all()
    for row in mandates:
        if not _matches_text(
                text, row.id, row.status, row.revoke_reason,
                row.max_merge_risk, row.max_release_risk):
            continue
        items.append(_search_item(
            "authorization", row.id, f"mandate:{row.status}",
            row.revoke_reason or "", row.status, row.updated_at))
    return items


def global_search(service, actor: ActorContext, project_id: str, *,
                  q, kinds=None, limit: int = 20) -> dict:
    """同项目可见对象搜索；逐对象鉴权，受限测试员仅授权 Bug。"""
    text, requested, limit = _validate_search_scope(q, kinds, limit)
    role = _project_role(service, actor, project_id)
    restricted = _restricted_tester(actor, role)
    effective = [kind for kind in requested if kind == "bug"] if restricted else requested

    with service.database.session() as session:
        service._authorize(session, actor, "gui.search.read", project_id)
        authorized = _restricted_case_ids(session, actor, project_id) if restricted else None
        collected: list[dict] = []
        if "conversation" in effective and actor.actor_type != WORKER:
            collected.extend(_search_conversations(session, actor, project_id, text))
        if "channel_message" in effective:
            collected.extend(_search_channel_messages(session, actor, project_id, text))
        if "task" in effective:
            collected.extend(_search_tasks(session, actor, project_id, text))
        if "bug" in effective:
            collected.extend(_search_bugs(session, actor, project_id, text, authorized))
        if "agent" in effective:
            collected.extend(_search_agents(session, actor, project_id, text))
        if "skill" in effective:
            collected.extend(_search_skills(session, actor, project_id, text))
        if "git_ci" in effective:
            collected.extend(_search_git_ci(session, actor, project_id, text))
        if "authorization" in effective:
            collected.extend(_search_authorization(session, actor, project_id, text))

    order = {kind: index for index, kind in enumerate(effective)}
    collected.sort(key=lambda item: (order.get(item["kind"], len(order)),
                                     item["object_id"]))
    return {
        "project_id": project_id,
        "query": text,
        "restricted_scope": restricted,
        "requested_kinds": requested,
        "effective_kinds": effective,
        "items": collected[:limit],
        "total": len(collected),
        "limit": limit,
    }


# --------------------------------------------------------------------------- #
# 2. 脱敏诊断导出
# --------------------------------------------------------------------------- #
def _deny_export(service, actor: ActorContext) -> None:
    """锁外独立事务落拒绝审计（``project_id`` 恒为 NULL），再抛 403。"""
    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="auth.forbidden",
            object_type="auth",
            object_id=actor.actor_id,
            project_id=None,
            payload={
                "attempted_action": "gui.diagnostics.export",
                "reason": "role not allowed",
            },
        )
    raise DomainError(
        "diagnostics_export_forbidden", "diagnostics export is forbidden", 403)


def _validate_sections(sections) -> list[str]:
    if sections is None:
        return list(EXPORT_SECTIONS)
    if not isinstance(sections, (list, tuple, set)):
        raise DomainError("validation_error", "sections is invalid", 422)
    resolved: list[str] = []
    for section in sections:
        if not isinstance(section, str) or section not in EXPORT_SECTIONS:
            raise DomainError("validation_error", "sections is invalid", 422)
        if section not in resolved:
            resolved.append(section)
    if not resolved:
        raise DomainError("validation_error", "sections is invalid", 422)
    return resolved


def _parse_iso(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise DomainError("validation_error", "time window is invalid", 422)
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        raise DomainError("validation_error", "time window is invalid", 422)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _validate_export_params(sections, time_from, time_to, limit, export_format):
    resolved = _validate_sections(sections)
    start = _parse_iso(time_from)
    end = _parse_iso(time_to)
    if start is not None and end is not None and start > end:
        raise DomainError("validation_error", "time window is invalid", 422)
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 5000):
        raise DomainError("validation_error", "limit is invalid", 422)
    if not isinstance(export_format, str) or export_format not in EXPORT_FORMATS:
        raise DomainError("validation_error", "export format is invalid", 422)
    return resolved, start, end


def _in_window(value, start, end) -> bool:
    try:
        parsed = _parse_iso(value)
    except DomainError:
        return False
    if parsed is None:
        return False
    if start is not None and parsed < start:
        return False
    if end is not None and parsed > end:
        return False
    return True


def _health_section(service) -> dict:
    raw = service.health()
    return {
        "status": raw.get("status"),
        "database": raw.get("database"),
        "service": raw.get("service"),
        "schema_version": raw.get("schema_version"),
        "migrations": raw.get("migrations"),
    }


def _measure(settled, reserved, held) -> dict:
    """预算三态：实际 / 未知 / 零；未知不当作零，保守占用单列。

    ``reserved`` 与 ``conservative_held`` 在 ``service.py`` 中是互斥的在途
    资源桶，二者相加才是完整保守占用，须与 P7-S6 ``_p7s6_budget_entry``
    保持同一口径（勿取 ``max`` 低估）。
    """
    conservative_hold = int(reserved or 0) + int(held or 0)
    settled_value = int(settled or 0)
    if settled_value > 0:
        return {"source": "actual", "value": settled_value,
                "conservative_hold": conservative_hold}
    if conservative_hold > 0:
        return {"source": "unknown", "value": None,
                "conservative_hold": conservative_hold}
    return {"source": "actual", "value": 0, "conservative_hold": 0}


def _collect_sections(service, project_id, sections, start, end, limit) -> dict:
    data: dict = {}
    counts: dict = {}
    if "health" in sections:
        data["health"] = _health_section(service)
        counts["health"] = 1
    with service.database.session() as session:
        task_ids = [
            task_id for (task_id,) in session.execute(
                select(Task.id).where(Task.project_id == project_id)).all()
        ]
        if "tasks" in sections:
            rows = session.execute(
                select(Task).where(Task.project_id == project_id)
                .order_by(Task.id.asc())).scalars().all()
            rows = [row for row in rows if _in_window(row.created_at, start, end)][:limit]
            data["tasks"] = [
                {
                    "task_id": row.id,
                    "title": redact_text(row.title),
                    "lifecycle_status": row.lifecycle_status,
                    "execution_status": row.execution_status,
                    "test_status": row.test_status,
                    "merge_status": row.merge_status,
                    "acceptance_status": row.acceptance_status,
                    "target_merge_risk": row.target_merge_risk,
                    "target_release_risk": row.target_release_risk,
                    "created_at": row.created_at,
                    "updated_at": row.updated_at,
                }
                for row in rows
            ]
            counts["tasks"] = len(rows)
        if "events" in sections:
            rows = []
            if task_ids:
                rows = session.execute(
                    select(TaskEvent).where(TaskEvent.task_id.in_(task_ids))
                    .order_by(TaskEvent.created_at.asc(), TaskEvent.event_id.asc())
                ).scalars().all()
            rows = [row for row in rows if _in_window(row.created_at, start, end)][:limit]
            data["events"] = [
                {
                    "event_id": row.event_id,
                    "task_id": row.task_id,
                    "event_type": row.event_type,
                    "actor_id": row.actor_id,
                    "created_at": row.created_at,
                }
                for row in rows
            ]
            counts["events"] = len(rows)
        if "audit" in sections:
            rows = session.execute(
                select(AuditEvent).where(AuditEvent.project_id == project_id)
                .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
            ).scalars().all()
            rows = [row for row in rows if _in_window(row.created_at, start, end)][:limit]
            data["audit"] = [redacted_audit_row(row) for row in rows]
            counts["audit"] = len(rows)
        if "watchdog" in sections:
            rows = session.execute(
                select(WatchdogFinding).where(WatchdogFinding.project_id == project_id)
                .order_by(WatchdogFinding.detected_at.asc(), WatchdogFinding.finding_id.asc())
            ).scalars().all()
            rows = [row for row in rows if _in_window(row.updated_at, start, end)][:limit]
            data["watchdog"] = [
                {
                    "finding_id": row.finding_id,
                    "task_id": row.task_id,
                    "finding_kind": row.finding_kind,
                    "status": row.status,
                    "attempt_count": row.attempt_count,
                    "last_error_code": row.last_error_code,
                    "blocked_reason": redact_text(row.blocked_reason or ""),
                    "evidence_ref": redact_text(row.evidence_ref or ""),
                    "detected_at": row.detected_at,
                    "updated_at": row.updated_at,
                }
                for row in rows
            ]
            counts["watchdog"] = len(rows)
        if "budgets" in sections:
            pools = session.execute(
                select(BudgetPool).where(BudgetPool.project_id == project_id)
                .order_by(BudgetPool.id.asc())).scalars().all()
            pools = [row for row in pools if _in_window(row.updated_at, start, end)][:limit]
            data["budgets"] = [
                {
                    "source": "budget_pool",
                    "id": row.id,
                    "pool_key": row.pool_key,
                    "status": row.status,
                    "tokens": _measure(
                        row.settled_tokens,
                        row.reserved_tokens,
                        row.conservative_held_tokens,
                    ),
                    "calls": _measure(
                        row.settled_calls,
                        row.reserved_calls,
                        row.conservative_held_calls,
                    ),
                }
                for row in pools
            ]
            counts["budgets"] = len(pools)
    return {"data": data, "row_counts": counts}


def _archive_manifest(package) -> dict:
    return {
        "export_id": package["export_id"],
        "project_id": package["project_id"],
        "generated_at": package["generated_at"],
        "redaction_version": package["redaction_version"],
        "sections": package["sections"],
        "row_counts": package["row_counts"],
        "export_format": package["export_format"],
    }


def _build_jsonl_zip(package) -> bytes:
    """内存完整构建 JSONL ZIP；失败直接抛错，绝不留下半截可下载文件。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for section in package["sections"]:
            value = package["data"].get(section, [])
            rows = value if isinstance(value, list) else [value]
            text = "\n".join(
                json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows)
            archive.writestr(f"{section}.jsonl", text + ("\n" if text else ""))
        archive.writestr("manifest.json", json.dumps(
            _archive_manifest(package), ensure_ascii=False, sort_keys=True))
    blob = buffer.getvalue()
    with zipfile.ZipFile(io.BytesIO(blob)) as check:
        if check.testzip() is not None:
            raise DomainError(
                "validation_error", "diagnostics archive is incomplete", 422)
    return blob


def export_redacted_diagnostics(
    service,
    actor: ActorContext,
    project_id: str,
    *,
    sections=None,
    time_from=None,
    time_to=None,
    limit: int = 500,
    export_format: str = "json",
) -> dict:
    """构建脱敏诊断导出包；完整构建成功后才写成功审计。"""
    role = _project_role(service, actor, project_id)
    if actor.actor_type not in (SUPREME, DEVELOPER):
        _deny_export(service, actor)
    if actor.actor_type != SUPREME:
        cap = PROJECT_ROLE_CAP.get(role, role)
        if cap not in (SUPREME, DEVELOPER):
            _deny_export(service, actor)

    resolved, start, end = _validate_export_params(
        sections, time_from, time_to, limit, export_format)

    collected = _collect_sections(service, project_id, resolved, start, end, limit)
    row_counts = collected["row_counts"]
    total_rows = sum(row_counts.values())
    if total_rows == 0:
        raise DomainError(
            "diagnostics_export_empty", "diagnostics export is empty", 422)

    package = {
        "export_id": new_id("EXP"),
        "project_id": project_id,
        "generated_at": now(),
        "redaction_version": REDACTION_VERSION,
        "sections": resolved,
        "row_counts": row_counts,
        "total_rows": total_rows,
        "export_format": export_format,
        "data": collected["data"],
    }
    if export_format == "zip":
        package["_archive_bytes"] = _build_jsonl_zip(package)

    with service.database.session(allow_reentrant=True) as session, session.begin():
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=_EXPORT_AUDIT_ACTION,
            object_type="project",
            object_id=project_id,
            project_id=project_id,
            payload={
                "sections": list(resolved),
                "row_counts": dict(row_counts),
                "redaction_version": REDACTION_VERSION,
                "export_format": export_format,
            },
        )
    return package