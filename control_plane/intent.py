from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .models import IdempotencyKey, Project, ProjectMembership, Task, TaskRevision
from .service import (
    ActorContext,
    DomainError,
    LedgerService,
    _revision,
    _task,
    content_hash,
    new_id,
    now,
    payload_hash,
)

PAIRS = {'"': '"', "“": "”", "‘": "’", "「": "」", "『": "』", "`": "`"}
ADDRESS_RE = re.compile(r"^(陛下|总管)[:：,，\s]*")
CREATE_MARKERS = ("创建任务", "新建任务", "下旨", "立案")
RESERVED_MARKERS = ("派单", "执行任务")
QUERY_PREFIXES = ("查询", "查看", "列出", "有哪些", "显示", "请列出")
LIST_PREFIXES = ("列出", "有哪些", "查询")
QUESTION_WORDS = ("如何", "怎么", "为什么", "是否", "能否", "有哪些", "在哪里")
DISCUSSION_MARKERS = ("讨论", "建议", "引用", "据说", "方案", "风险", "先不", "不要执行")
CONDITION_WORDS = ("如果", "假设", "假如", "若", "要是")
IMPERATIVE_PREFIXES = ("请", "麻烦", "帮忙")

KNOWN_CANDIDATE = r"(?i:(?<![A-Za-z0-9_-])(?:TASK|ATT|LSE|REV|EVT|AUD)-(?:[0-9A-Fa-f]{4,}(?:-[0-9A-Fa-f]{4,}){2,}|[A-Za-z]{4})(?![A-Za-z0-9_-]))"
UNKNOWN_CANDIDATE = r"(?<![A-Za-z0-9_-])[A-Za-z]{2,10}-[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(?![A-Za-z0-9_-])"
CANDIDATE_RE = re.compile(f"(?:{KNOWN_CANDIDATE}|{UNKNOWN_CANDIDATE})")
LABEL_PATTERN = re.compile(r"(标题|目标|验收|约束)\s*[：:]")
VALID_ID_RE = re.compile(
    r"^(TASK|ATT|LSE|REV|EVT|AUD)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
SUPPORTED_PREFIXES = {"TASK", "ATT", "LSE"}


@dataclass(frozen=True)
class IntentDecision:
    kind: str
    reason_code: str
    http_status: int = 200
    title: str | None = None
    goal: str | None = None
    acceptance: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    object_ids: tuple[str, ...] = ()
    query_scope: str | None = None


def normalize_intent_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return re.sub(r"[ \t\f\v]+", " ", normalized).strip()


def _quote_ranges(text: str):
    closing = set(PAIRS.values())
    stack: list[str] = []
    opens: list[int] = []
    ranges: list[tuple[int, int]] = []
    for index, char in enumerate(text):
        if stack:
            if char in closing:
                if char == stack[-1]:
                    stack.pop()
                    ranges.append((opens.pop(), index))
                    continue
                return None
            if char in PAIRS:
                stack.append(PAIRS[char])
                opens.append(index)
            continue
        if char in PAIRS:
            stack.append(PAIRS[char])
            opens.append(index)
        elif char in closing:
            return None
    if stack:
        return None
    return ranges


def _mask(text: str, ranges: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in ranges:
        for index in range(start, end + 1):
            chars[index] = " "
    return "".join(chars)


def _first_sentence_end(masked: str) -> int:
    for index, char in enumerate(masked):
        if char in "。！？!?\n":
            return index
    return len(masked)


def _split_top_level(text: str) -> list[str]:
    ranges = _quote_ranges(text) or []
    skipping = {start: end for start, end in ranges}
    parts: list[str] = []
    start = 0
    index = 0
    while index < len(text):
        if index in skipping:
            index = skipping[index] + 1
            continue
        if text[index] == ";":
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return parts


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] in PAIRS and value[-1] == PAIRS[value[0]]:
        return value[1:-1].strip()
    return value


def _split_label_segments(segment: str) -> list[str] | None:
    ranges = _quote_ranges(segment)
    if ranges is None:
        return [segment]
    masked = _mask(segment, ranges)
    positions = [match.start() for match in LABEL_PATTERN.finditer(masked)]
    if not positions:
        return [segment]
    if masked[: positions[0]].strip():
        return None
    ends = positions[1:] + [len(segment)]
    return [segment[start:end] for start, end in zip(positions, ends)]


def _parse_command_fields(text: str):
    allowed = {"标题", "目标", "验收", "约束"}
    values: dict[str, str] = {}
    for raw in _split_top_level(text):
        segment = raw.strip()
        if not segment:
            continue
        pieces = _split_label_segments(segment)
        if pieces is None:
            return None, "invalid_field"
        for piece in pieces:
            part = piece.strip()
            if not part:
                continue
            separator = "：" if "：" in part else ":" if ":" in part else None
            if separator is None:
                return None, "invalid_field"
            label, value = part.split(separator, 1)
            label = label.strip()
            value = _unquote(value)
            if label not in allowed or label in values:
                return None, "invalid_field"
            if not value and label != "验收":
                return None, "invalid_field"
            values[label] = value
    for label, reason in (
        ("标题", "missing_title"),
        ("目标", "missing_goal"),
        ("验收", "missing_acceptance"),
    ):
        if label not in values:
            return None, reason
    acceptance = tuple(part.strip() for part in re.split(r"[,，]", values["验收"]) if part.strip())
    if not acceptance:
        return None, "missing_acceptance"
    constraints = tuple(
        part.strip() for part in re.split(r"[,，]", values.get("约束", "")) if part.strip()
    )
    return (values["标题"], values["目标"], acceptance, constraints), None


def _has_any(text: str, markers: tuple[str, ...]) -> bool:
    return any(marker in text for marker in markers)


def _query_marker(first: str, masked_first: str, masked_all: str | None = None) -> bool:
    tail = (masked_all if masked_all is not None else masked_first).rstrip()
    if tail.endswith(("?", "？")):
        return True
    if any(first.lstrip().startswith(prefix) for prefix in QUERY_PREFIXES):
        return True
    return any(first.lstrip().startswith(word) for word in QUESTION_WORDS)


def extract_candidates(text: str) -> list[str]:
    normalized = normalize_intent_text(text)
    ranges = _quote_ranges(normalized)
    masked = _mask(normalized, ranges or [])
    return [match.group(0) for match in CANDIDATE_RE.finditer(masked)]


def _query_object_ids(text: str):
    candidates = extract_candidates(text)
    valid = [candidate for candidate in candidates if VALID_ID_RE.match(candidate)]
    invalid = [candidate for candidate in candidates if not VALID_ID_RE.match(candidate)]
    if invalid:
        return IntentDecision("clarification", "invalid_object_id")
    if len(valid) >= 2:
        return IntentDecision("clarification", "multiple_object_ids")
    if len(valid) == 1:
        prefix = valid[0].split("-", 1)[0]
        if prefix not in SUPPORTED_PREFIXES:
            return IntentDecision("clarification", "unsupported_object_id")
        return IntentDecision("query", "question_marker", object_ids=(valid[0],), query_scope="detail")
    return IntentDecision("query", "question_marker", query_scope="none")


def _query_decision(normalized: str, first: str, reason_code: str) -> IntentDecision:
    decision = _query_object_ids(normalized)
    if decision.kind != "query":
        return decision
    scope = decision.query_scope
    if scope in (None, "none"):
        scope = "list" if any(first.lstrip().startswith(prefix) for prefix in LIST_PREFIXES) else "empty"
    return IntentDecision(
        "query",
        reason_code,
        object_ids=decision.object_ids,
        query_scope=scope,
    )


def _has_mixed_later(masked_later: str) -> bool:
    for match in re.finditer(r"[^。！？!?\n]+[。！？!?]?", masked_later):
        text = match.group(0).strip()
        if not text:
            continue
        if _query_marker(text, text):
            return True
        core = text.rstrip("。！？!? ").strip()
        if any(core.startswith(word) for word in CONDITION_WORDS):
            return True
        if _has_any(core, DISCUSSION_MARKERS):
            return True
    return False


def classify_intent(text: str) -> IntentDecision:
    normalized = normalize_intent_text(text)
    if not normalized:
        return IntentDecision("invalid", "empty_input", 422)
    ranges = _quote_ranges(normalized)
    if ranges is None:
        return IntentDecision("clarification", "unbalanced_quote")
    masked = _mask(normalized, ranges)
    boundary = _first_sentence_end(masked)
    first = normalized[:boundary]
    masked_first = masked[:boundary]
    address = ADDRESS_RE.match(first)
    start = address.end() if address else 0
    base = first[start:]

    if any(base.startswith(word) for word in CONDITION_WORDS):
        if _has_any(normalized, CREATE_MARKERS + RESERVED_MARKERS):
            if _query_marker(first, masked_first, masked):
                return _query_decision(normalized, first, "quoted_or_conditional_command")
            return IntentDecision("discussion", "quoted_or_conditional_command")
        if _query_marker(first, masked_first, masked):
            return _query_decision(normalized, first, "question_marker")
        return IntentDecision("discussion", "discussion_marker")

    for marker in RESERVED_MARKERS:
        if base.startswith(marker):
            return IntentDecision("clarification", "not_in_slice")

    for marker in CREATE_MARKERS:
        if base.startswith(marker):
            after_marker = base[len(marker):]
            padding = len(after_marker) - len(after_marker.lstrip(":：,， \t"))
            remainder = after_marker[padding:]
            later = masked[boundary:]
            if _has_mixed_later(later):
                return IntentDecision("clarification", "mixed_intent")
            fields, error = _parse_command_fields(remainder)
            if error is not None:
                return IntentDecision("invalid", error, 422)
            title, goal, acceptance, constraints = fields
            return IntentDecision(
                "command",
                "explicit_command_marker",
                title=title,
                goal=goal,
                acceptance=acceptance,
                constraints=constraints,
            )

    markers_present = _has_any(masked, CREATE_MARKERS + RESERVED_MARKERS)
    if markers_present:
        if _query_marker(first, masked_first, masked):
            return _query_decision(normalized, first, "question_marker")
        if _has_any(masked, DISCUSSION_MARKERS):
            return IntentDecision("discussion", "discussion_marker")
        return IntentDecision("discussion", "command_not_at_start")
    if _has_any(normalized, CREATE_MARKERS + RESERVED_MARKERS):
        if _query_marker(first, masked_first, masked):
            return _query_decision(normalized, first, "quoted_or_conditional_command")
        return IntentDecision("discussion", "quoted_or_conditional_command")

    if _query_marker(first, masked_first, masked):
        return _query_decision(normalized, first, "question_marker")
    if any(base.startswith(prefix) for prefix in IMPERATIVE_PREFIXES):
        return IntentDecision("discussion", "imperative_not_explicit")
    if _has_any(masked, DISCUSSION_MARKERS):
        return IntentDecision("discussion", "discussion_marker")
    return IntentDecision("discussion", "no_command_marker")


def _task_view(task: dict) -> dict:
    keys = (
        "id", "project_id", "title", "lifecycle_status", "execution_status",
        "test_status", "merge_status", "build_status", "release_status",
        "acceptance_status", "current_revision_no", "version", "updated_at",
    )
    return {key: task.get(key) for key in keys}


def _revision_view(revision: dict) -> dict:
    keys = ("id", "task_id", "revision_no", "created_by", "created_at", "content_hash")
    return {key: revision.get(key) for key in keys}


def _attempt_view(attempt: dict) -> dict:
    keys = ("id", "task_id", "revision_id", "status", "attempt_no", "started_at", "finished_at")
    return {key: attempt.get(key) for key in keys}


def _lease_view(lease: dict) -> dict:
    keys = (
        "lease_id", "task_id", "revision_id", "attempt_id", "status",
        "epoch", "acquired_at", "expires_at", "version",
    )
    return {key: lease.get(key) for key in keys}


def _not_found_body() -> dict:
    return {
        "classification": "query", "task": None, "revision": None,
        "dispatch": False, "read_objects": [], "items": [], "code": "not_found",
    }


def _forbidden_body() -> dict:
    return {
        "classification": "query", "task": None, "revision": None,
        "dispatch": False, "read_objects": [], "items": [], "code": "forbidden",
    }


def _audit_intent(
    service: LedgerService,
    actor: ActorContext,
    project_id: str,
    decision: IntentDecision,
    result_code: str,
    normalized: str,
    action: str = "intent.classified",
    read_object_types: list[str] | None = None,
    include_hash: bool = False,
    extra_payload: dict | None = None,
) -> None:
    query_reasons = {"invalid_object_id", "multiple_object_ids", "unsupported_object_id"}
    if decision.kind == "clarification":
        classification_code = "intent.query" if decision.reason_code in query_reasons else "intent.ambiguity"
    else:
        classification_code = f"intent.{decision.kind}"
    with service.database.session() as session, session.begin():
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        basis = f"role:{actor.actor_type}"
        if membership is not None:
            basis = f"{basis};project_role:{membership.project_role}"
        payload = {
            "classification_code": classification_code,
            "reason_code": decision.reason_code,
            "authorization_action": "task.create" if decision.kind == "command" else "project.read",
            "authorization_basis": basis,
            "result_code": result_code,
        }
        if read_object_types is not None:
            payload["read_object_types"] = read_object_types
        if include_hash:
            payload["intent_text_sha256"] = hashlib.sha256(normalized.encode()).hexdigest()
        if extra_payload:
            payload.update(extra_payload)
        service._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=action,
            object_type="intent",
            object_id=project_id,
            project_id=project_id,
            payload=payload,
        )


def _authorize_project(service: LedgerService, actor: ActorContext, project_id: str) -> tuple[int, dict] | None:
    try:
        with service.database.session() as session, session.begin():
            service._require(session, Project, project_id, "project")
            service._authorize(session, actor, "project.read", project_id)
        return None
    except DomainError as exc:
        if exc.status_code == 403:
            return 403, _forbidden_body()
        if exc.status_code == 404:
            return 404, _not_found_body()
        raise


def _command_create(service: LedgerService, actor: ActorContext, project_id: str, decision: IntentDecision, idempotency_key: str | None, normalized: str) -> dict:
    with service.database.session() as session, session.begin():
        service._require(session, Project, project_id, "project")
        service._authorize(session, actor, "project.read", project_id)
        service._authorize(session, actor, "task.create", project_id)

        def action():
            task = Task(
                id=new_id("TASK"), project_id=project_id, title=decision.title,
                goal=decision.goal, priority="P2", difficulty="D2",
                lifecycle_status="draft", execution_status="pending",
                test_status="pending", merge_status="not_applicable",
                build_status="not_applicable", release_status="not_applicable",
                acceptance_status="pending", created_by=actor.actor_id,
                owner_actor_id=actor.actor_id, current_revision_id=None,
                current_revision_no=0, version=1, created_at=now(), updated_at=now(),
            )
            session.add(task)
            session.flush()
            revision = TaskRevision(
                id=new_id("REV"), task_id=task.id, revision_no=1,
                title=decision.title or "", goal=decision.goal or "",
                constraints=list(decision.constraints),
                acceptance_criteria=list(decision.acceptance),
                created_by=actor.actor_id, created_at=now(),
                content_hash=content_hash({
                    "title": decision.title, "goal": decision.goal,
                    "constraints": list(decision.constraints),
                    "acceptance_criteria": list(decision.acceptance),
                    "priority": "P2", "difficulty": "D2",
                }),
            )
            session.add(revision)
            session.flush()
            task.current_revision_id = revision.id
            task.current_revision_no = 1
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            basis = f"role:{actor.actor_type}"
            if membership is not None:
                basis = f"{basis};project_role:{membership.project_role}"
            payload = {
                "revision_id": revision.id, "revision_no": 1,
                "classification_code": "intent.command",
                "reason_code": decision.reason_code,
                "authorization_action": "task.create",
                "authorization_basis": basis,
                "object_type": "task", "object_id": task.id,
                "result_code": "created",
                "intent_text_sha256": hashlib.sha256(normalized.encode()).hexdigest(),
            }
            service._task_event(session, task_id=task.id, event_type="task.created", actor_id=actor.actor_id, payload=payload, idempotency_key=idempotency_key)
            service._audit(session, actor_type=actor.actor_type, actor_id=actor.actor_id, action="task.created", object_type="task", object_id=task.id, project_id=project_id, payload=payload)
            session.flush()
            return {
                "classification": "command", "status": "created",
                "task": _task(task),
                "revision": _revision(revision),
                "dispatch": False, "read_objects": [], "items": [],
            }

        scope = f"intent.command:{project_id}:{actor.actor_id}"
        return service._idempotent(session, scope, idempotency_key, {"project_id": project_id, "normalized_intent_text": normalized}, action)


def _command_result(service: LedgerService, actor: ActorContext, project_id: str, decision: IntentDecision, idempotency_key: str | None, normalized: str) -> dict:
    payload = {"project_id": project_id, "normalized_intent_text": normalized}
    scope = f"intent.command:{project_id}:{actor.actor_id}"
    try:
        return _command_create(service, actor, project_id, decision, idempotency_key, normalized)
    except IntegrityError as exc:
        if not isinstance(exc.orig, sqlite3.IntegrityError):
            raise
        if str(exc.orig) != "UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key":
            raise
        with service.database.session() as session:
            service._require(session, Project, project_id, "project")
            service._authorize(session, actor, "project.read", project_id)
            service._authorize(session, actor, "task.create", project_id)
            existing = session.execute(
                select(IdempotencyKey).where(
                    IdempotencyKey.scope == scope,
                    IdempotencyKey.key == idempotency_key,
                )
            ).scalar_one_or_none()
            if existing is None:
                raise
            if existing.request_hash != payload_hash(payload):
                raise DomainError(
                    "idempotency_conflict",
                    "the same idempotency key was used with a different payload",
                )
            return json.loads(existing.response_json)


def _query_result(service: LedgerService, actor: ActorContext, project_id: str, decision: IntentDecision) -> tuple[int, dict]:
    try:
        with service.database.session() as session, session.begin():
            service._require(session, Project, project_id, "project")
            service._authorize(session, actor, "project.read", project_id)
    except DomainError as exc:
        if exc.status_code == 403:
            return 403, _forbidden_body()
        if exc.status_code == 404:
            return 404, _not_found_body()
        raise

    if decision.query_scope == "list":
        tasks = service.list_tasks(actor, project_id=project_id, lifecycle_status=None, limit=200, offset=0)
        read_objects = [{"type": "task", "id": task["id"]} for task in tasks]
        return 200, {
            "classification": "query", "status": "answered", "task": None, "revision": None,
            "dispatch": False, "read_objects": read_objects,
            "items": [_task_view(task) for task in tasks], "code": "answered",
        }
    if decision.query_scope in ("none", "empty"):
        return 200, {
            "classification": "query", "status": "answered", "task": None, "revision": None,
            "dispatch": False, "read_objects": [], "items": [], "code": "answered_empty",
        }
    object_id = decision.object_ids[0]
    prefix = object_id.split("-", 1)[0]
    try:
        if prefix == "TASK":
            row = service.get_task(actor, object_id)
            if row.get("project_id") != project_id:
                return 404, _not_found_body()
            return 200, {
                "classification": "query", "status": "answered", "task": None, "revision": None,
                "dispatch": False, "read_objects": [{"type": "task", "id": object_id}],
                "items": [{**_task_view(row), "revision": _revision_view(row["revision"]) if row.get("revision") else None}],
                "code": "answered",
            }
        if prefix == "ATT":
            row = service.get_attempt(actor, object_id)
            task = service.get_task(actor, row["task_id"])
            if task.get("project_id") != project_id:
                return 404, _not_found_body()
            return 200, {
                "classification": "query", "status": "answered", "task": None, "revision": None,
                "dispatch": False, "read_objects": [{"type": "attempt", "id": object_id}],
                "items": [_attempt_view(row)], "code": "answered",
            }
        if prefix == "LSE":
            row = service.get_lease(actor, object_id)
            task = service.get_task(actor, row["task_id"])
            if task.get("project_id") != project_id:
                return 404, _not_found_body()
            return 200, {
                "classification": "query", "status": "answered", "task": None, "revision": None,
                "dispatch": False, "read_objects": [{"type": "lease", "id": object_id}],
                "items": [_lease_view(row)], "code": "answered",
            }
    except DomainError as exc:
        if exc.status_code in (403, 404):
            return 404, _not_found_body()
        raise
    return 200, {
        "classification": "query", "status": "clarification_required", "task": None, "revision": None,
        "dispatch": False, "read_objects": [], "items": [], "reason_code": decision.reason_code,
    }


def submit_decision(service: LedgerService, actor: ActorContext, project_id: str, decision: IntentDecision, idempotency_key: str | None, normalized: str) -> tuple[int, dict]:
    """Route an already-classified decision through the unified gates.

    Both the deterministic fast path and an injected slow-path candidate call
    this exact entry, so authorization, idempotency, anti-misdispatch and state
    validation cannot diverge between them.
    """
    if decision.kind == "command":
        return 200, _command_result(service, actor, project_id, decision, idempotency_key, normalized)
    denied = _authorize_project(service, actor, project_id)
    if denied is not None:
        return denied
    if decision.kind == "query":
        status, body = _query_result(service, actor, project_id, decision)
        if status == 200:
            read_object_types = [item["type"] for item in body.get("read_objects", [])]
            _audit_intent(
                service, actor, project_id, decision, body["code"], normalized,
                read_object_types=read_object_types,
            )
        return status, body
    if decision.kind == "invalid":
        _audit_intent(service, actor, project_id, decision, "validation_error", normalized, "intent.rejected")
        return 422, {
            "classification": "invalid", "status": "validation_error",
            "task": None, "revision": None, "dispatch": False,
            "read_objects": [], "items": [], "reason_code": decision.reason_code,
            "code": "validation_error",
        }
    if decision.kind == "clarification":
        _audit_intent(service, actor, project_id, decision, "clarification_required", normalized)
        return 200, {
            "classification": "query" if decision.reason_code in {"invalid_object_id", "multiple_object_ids", "unsupported_object_id"} else "ambiguity",
            "status": "clarification_required", "task": None, "revision": None,
            "dispatch": False, "read_objects": [], "items": [],
            "reason_code": decision.reason_code, "code": "clarification_required",
        }
    _audit_intent(service, actor, project_id, decision, "not_task", normalized)
    return 200, {
        "classification": decision.kind, "status": "not_task", "task": None, "revision": None,
        "dispatch": False, "read_objects": [], "items": [], "code": "not_task",
    }


def submit_intent(service: LedgerService, actor: ActorContext, project_id: str, intent_text: str, idempotency_key: str | None) -> tuple[int, dict]:
    normalized = normalize_intent_text(intent_text)
    decision = classify_intent(intent_text)
    return submit_decision(service, actor, project_id, decision, idempotency_key, normalized)
