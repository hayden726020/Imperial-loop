from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import urlparse

from sqlalchemy import create_engine, event, func, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from .db import Database
from .kernel_guard import (
    DEFAULT_REQUIRED_COMPONENTS,
    MandatoryKernelGuard,
    build_default_kernel_components,
)
from .models import (
    AcceptanceReview,
    AccountPoolEntry,
    AdmissionDecision,
    AgentIdentity,
    AgentInstance,
    AgentProfile,
    AgentSession,
    AuditEvent,
    BudgetLedgerEvent,
    BudgetPool,
    BudgetReservation,
    CabinetReport,
    CapabilityEvidenceRecord,
    CiCheckResult,
    DeliveryModuleSnapshot,
    EnvironmentActiveRelease,
    ExecutionAttempt,
    ExecutionLease,
    GitDelivery,
    IdempotencyKey,
    LeaseHandoff,
    MandateEvent,
    MergeApproval,
    MergeRecord,
    NodeLifecycleState,
    OrgAgentRoster,
    Project,
    ProjectAutonomousPolicy,
    ProjectMembership,
    ProjectModuleRule,
    ReleaseApproval,
    ReleaseBuild,
    ReleaseDeployment,
    ReviewLayerResult,
    RuntimeCapabilityAdmission,
    SchedulerFairnessState,
    SideEffectCheck,
    SubPrdAdmission,
    Task,
    TaskBudgetEnvelope,
    TaskEvent,
    TaskMandate,
    TaskRevision,
    UnownedClaimQueue,
    Worker,
    WorkerHeartbeat,
    WorkerInstance,
    WorkerPoolQueue,
)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


_PROCESS_EXECUTION_KEY = secrets.token_bytes(32)


def mandate_is_expired(row: TaskMandate) -> bool:
    if not row.expires_at:
        return False
    expires = datetime.fromisoformat(row.expires_at)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= datetime.now(timezone.utc)


def verify_mandate_chain(session: Session, mandate: TaskMandate) -> None:
    """三源 Mandate 复核的公共撤销链检查（供 events/memory/watchdog 复用）。"""
    cursor: TaskMandate | None = mandate
    seen: set[str] = set()
    while cursor is not None:
        if cursor.id in seen:
            raise DomainError("mandate_revoked", "mandate chain is cyclic", 403)
        seen.add(cursor.id)
        if cursor.status != "active" or mandate_is_expired(cursor):
            raise DomainError(
                "mandate_revoked",
                "the mandate chain contains a revoked or expired link",
                403,
            )
        if cursor.parent_mandate_id is None:
            if cursor.id != mandate.root_mandate_id:
                raise DomainError(
                    "mandate_revoked", "mandate root chain is inconsistent", 403
                )
            break
        cursor = session.get(TaskMandate, cursor.parent_mandate_id)
    if cursor is None:
        raise DomainError("mandate_revoked", "mandate chain is broken", 403)


def recheck_bound_mandates(
    session: Session,
    *,
    task_id: str | None = None,
    session_id: str | None = None,
    agent_instance_id: str | None = None,
    mandate_id: str | None = None,
) -> dict:
    """§3.4 三源绑定 Mandate 复核：任务根 / Session / 实例 / 包绑定。

    非空项逐一核验存在、`status='active'`、未过期且祖先撤销链有效；
    任一失效抛 ``async_mandate_invalid``(403)。三源全空放行。
    """
    sources: list[str] = []
    mandate_ids: list[str] = []

    def _check(row: TaskMandate | None, source: str) -> None:
        if row is None or row.status != "active" or mandate_is_expired(row):
            raise DomainError(
                "async_mandate_invalid",
                f"bound mandate is invalid: {source}",
                403,
                details={"source": source},
            )
        try:
            verify_mandate_chain(session, row)
        except DomainError as exc:
            raise DomainError(
                "async_mandate_invalid",
                exc.message,
                403,
                details={"source": source, "reason": exc.code},
            ) from exc
        sources.append(source)
        mandate_ids.append(row.id)

    if task_id:
        task = session.get(Task, task_id)
        root = None
        if task is not None:
            root = session.execute(
                select(TaskMandate)
                .where(
                    TaskMandate.task_id == task_id,
                    TaskMandate.parent_mandate_id.is_(None),
                    TaskMandate.status == "active",
                )
                .order_by(TaskMandate.created_at)
            ).scalars().first()
        _check(root, "task")
    if session_id:
        bound_session = session.get(AgentSession, session_id)
        if bound_session is None:
            raise DomainError(
                "async_mandate_invalid",
                "bound session is missing",
                403,
                details={"source": "session"},
            )
        if bound_session.mandate_id:
            _check(session.get(TaskMandate, bound_session.mandate_id), "session")
        else:
            _check(None, "session")
    if agent_instance_id:
        instance = session.get(AgentInstance, agent_instance_id)
        if instance is None:
            raise DomainError(
                "async_mandate_invalid",
                "bound agent instance is missing",
                403,
                details={"source": "agent_instance"},
            )
        if instance.bound_mandate_id:
            _check(
                session.get(TaskMandate, instance.bound_mandate_id),
                "agent_instance",
            )
        else:
            _check(None, "agent_instance")
    if mandate_id:
        _check(session.get(TaskMandate, mandate_id), "mandate")
    return {"sources": sources, "mandate_ids": mandate_ids}


def sign_execution_token(payload: dict) -> str:
    """签发进程内不可伪造的执行令牌（HMAC-SHA256）。

    密钥仅存活于当前进程内存，重启后旧令牌自然失效；伪造者不持有密钥时
    无法构造可通过校验的令牌。用于 ``AuthorizedToolCall`` 等受控边界凭证。
    """
    message = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    return hmac.new(_PROCESS_EXECUTION_KEY, message, hashlib.sha256).hexdigest()


def verify_execution_token(token: str, payload: dict) -> bool:
    if not isinstance(token, str) or not token:
        return False
    return hmac.compare_digest(sign_execution_token(payload), token)


@dataclass(frozen=True)
class ActorContext:
    actor_id: str
    actor_type: str
    name: str


SUPREME = "supreme_governor"
DEVELOPER = "developer"
TESTER = "tester"
AGENT = "agent_service"
WORKER = "worker_service"
ACTOR_TYPES = {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}

GUI_CAPABILITIES = (
    "workbench-conversation",
    "chat-channel-read",
    "task-create",
    "merge-approve",
    "mandate-edit",
    "workbench-admin",
    "bug-center",
    "bug-detail",
    "bug-retest",
)

ACTION_ROLES = {
    "workbench.conversation.create": {SUPREME, DEVELOPER},
    "workbench.conversation.read": {SUPREME, DEVELOPER, AGENT, WORKER},
    "workbench.conversation.update": {SUPREME, DEVELOPER},
    "gui.workbench.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.link.write": {SUPREME, DEVELOPER, AGENT},
    "task.graph.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.task_board.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.bug_center.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.bug_detail.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.delivery.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.resources.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.token_board.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.registry.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.knowledge_skill.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.todo.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.health.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.search.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "gui.diagnostics.export": {SUPREME, DEVELOPER},
    "chat.channel.create": {SUPREME, DEVELOPER},
    "chat.channel.update": {SUPREME, DEVELOPER},
    "chat.channel.read": {SUPREME, DEVELOPER, AGENT, WORKER},
    "chat.message.create": {SUPREME, DEVELOPER},
    "chat.cabinet.speak": {AGENT},
    "chat.notification.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "chat.notification.mark": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "chat.read_cursor.advance": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "project.create": {SUPREME},
    "project.list": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "project.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "actor.create": {SUPREME},
    "actor.list": {SUPREME},
    "actor.read": {SUPREME},
    "member.add": {SUPREME},
    "member.list": {SUPREME},
    "worker.create": {SUPREME, WORKER},
    "worker.list": {SUPREME, WORKER},
    "worker.read": {SUPREME, WORKER},
    "worker.discover": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "worker.queue.manage": {SUPREME, DEVELOPER, AGENT},
    "worker.pool.claim": {SUPREME, WORKER},
    "worker.heartbeat": {SUPREME, WORKER},
    "worker.instance.create": {SUPREME, WORKER},
    "worker.instance.read": {SUPREME, WORKER},
    "worker.instance.discover": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "worker.instance.heartbeat": {SUPREME, WORKER},
    "worker.instance.pause": {SUPREME, WORKER},
    "worker.instance.resume": {SUPREME, WORKER},
    "worker.instance.offline": {SUPREME, WORKER},
    "lease.acquire": {SUPREME, WORKER},
    "lease.renew": {SUPREME, WORKER},
    "lease.release": {SUPREME, WORKER},
    "lease.revoke": {SUPREME, DEVELOPER},
    "lease.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "lease.handoff.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.create": {SUPREME, DEVELOPER},
    "task.list": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "task.update": {SUPREME, DEVELOPER},
    "task.pause": {SUPREME, DEVELOPER},
    "task.resume": {SUPREME, DEVELOPER},
    "task.cancel": {SUPREME, DEVELOPER},
    "revision.create": {SUPREME, DEVELOPER},
    "revision.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "attempt.create": {SUPREME, AGENT, WORKER},
    "attempt.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "attempt.transition": {SUPREME, AGENT, WORKER},
    "acceptance.create": {SUPREME, TESTER},
    "acceptance.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "merge.gate.check": {SUPREME, DEVELOPER, TESTER},
    "bug.report.create": {SUPREME, DEVELOPER, TESTER, AGENT},
    "bug.report.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "bug.fix.dispatch": {SUPREME, AGENT},
    "bug.retest.create": {SUPREME, TESTER},
    "bug.close": {SUPREME, TESTER},
    "bug.reopen": {SUPREME, TESTER},
    "bug.target.bind": {SUPREME, TESTER},
    "bug.target.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "acceptance.layer.review": {SUPREME, TESTER},
    "merge.approval.m3": {SUPREME},
    "module.rule.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "module.rule.manage": {SUPREME, DEVELOPER},
    "ci.check.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "ci.check.record": {SUPREME, DEVELOPER, AGENT},
    "release.build.create": {SUPREME, AGENT},
    "release.build.verify": {SUPREME, AGENT},
    "release.build.revoke": {SUPREME},
    "release.approval.create": {SUPREME},
    "release.deploy": {SUPREME, AGENT},
    "release.rollback": {SUPREME, AGENT},
    "release.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "router.message.create": {SUPREME, DEVELOPER, TESTER, AGENT},
    "router.inbox.read": {SUPREME, DEVELOPER, TESTER, AGENT},
    "event.thread.create": {SUPREME, DEVELOPER, AGENT},
    "event.thread.link": {SUPREME, DEVELOPER, AGENT},
    "event.thread.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "event.subscription.create": {SUPREME, DEVELOPER, AGENT, WORKER},
    "event.subscription.manage": {SUPREME, DEVELOPER, AGENT, WORKER},
    "event.reference.create": {SUPREME, DEVELOPER, AGENT},
    "event.reference.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "event.route": {SUPREME, DEVELOPER, AGENT},
    "event.delivery.claim": {SUPREME, DEVELOPER, AGENT, WORKER},
    "event.delivery.ack": {SUPREME, DEVELOPER, AGENT, WORKER},
    "event.delivery.fail": {SUPREME, DEVELOPER, AGENT, WORKER},
    "event.delivery.decline": {SUPREME, DEVELOPER, AGENT, WORKER},
    "event.async.start": {SUPREME, DEVELOPER, AGENT},
    "event.async.complete": {SUPREME, DEVELOPER, AGENT},
    "event.async.cancel": {SUPREME, DEVELOPER, AGENT, TESTER},
    "event.async.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "channel.create": {SUPREME, DEVELOPER},
    "channel.update": {SUPREME, DEVELOPER},
    "channel.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "admission.decide": {SUPREME, DEVELOPER},
    "admission.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "subprd.register": {SUPREME, DEVELOPER},
    "subprd.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "dispatch.gate.check": {SUPREME, DEVELOPER, TESTER},
    "git.delivery.create": {SUPREME, DEVELOPER, AGENT},
    "capability.evidence.record": {SUPREME, DEVELOPER, AGENT},
    "capability.evidence.revoke": {SUPREME, DEVELOPER},
    "capability.admission.evaluate": {SUPREME, DEVELOPER, AGENT},
    "task.priority.band.set": {SUPREME, DEVELOPER},
    "scheduler.fairness.configure": {SUPREME, DEVELOPER},
    "autonomy.delegation.write": {SUPREME, DEVELOPER, AGENT},
    "autonomy.delegation.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "autonomy.node.manage": {SUPREME, DEVELOPER},
    "autonomy.node.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "autonomy.event.write": {SUPREME, DEVELOPER, AGENT},
    "autonomy.escalation.sweep": {SUPREME, DEVELOPER, AGENT},
    "autonomy.watchdog.run": {SUPREME, DEVELOPER, AGENT},
    "autonomy.watchdog.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "autonomy.side_effect.verify": {SUPREME, DEVELOPER, AGENT},
    "autonomy.relay.write": {SUPREME, DEVELOPER, AGENT},
    "dmr.evaluate": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "git.delivery.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "delivery.summary.read": {SUPREME, DEVELOPER, TESTER, AGENT},
    "agent.activity.read": {SUPREME, DEVELOPER, TESTER, AGENT},
    "merge.record.create": {SUPREME, AGENT},
    "merge.record.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "ci.remote.record": {SUPREME, DEVELOPER, AGENT},
    "ci.remote.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "branch.protection.record": {SUPREME},
    "branch.protection.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "merge.trusted.check": {SUPREME, DEVELOPER, TESTER},
    "cabinet.report.create": {SUPREME, AGENT},
    "cabinet.report.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "org.department.manage": {SUPREME},
    "org.department.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "org.roster.register": {SUPREME, AGENT},
    "org.roster.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "org.certification.manage": {SUPREME},
    "account.pool.create": {SUPREME, AGENT},
    "account.pool.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "account.pool.approve": {SUPREME},
    "quota.policy.manage": {SUPREME},
    "quota.policy.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "governance.evaluate": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "governance.usage.record": {SUPREME, AGENT},
    "governance.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "governance.quota.report": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "account.pool.governance.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.entry.create": {SUPREME, AGENT},
    "knowledge.entry.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.entry.version.create": {SUPREME, AGENT},
    "knowledge.entry.submit": {SUPREME, AGENT},
    "knowledge.entry.review": {SUPREME},
    "knowledge.search": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.ref.record": {SUPREME, DEVELOPER, TESTER, AGENT},
    "knowledge.ref.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "knowledge.events.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "skill.create": {SUPREME, AGENT},
    "skill.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "skill.version.create": {SUPREME, AGENT},
    "skill.submit": {SUPREME, AGENT},
    "skill.review": {SUPREME},
    "skill.events.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "skill.security.review": {SUPREME, TESTER},
    "skill.security.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "tool.registry.manage": {SUPREME, DEVELOPER},
    "tool.registry.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "tool.registry.approve": {SUPREME},
    "tool.registry.status": {SUPREME, DEVELOPER},
    "tool.authorization.grant": {SUPREME, DEVELOPER},
    "tool.authorization.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "tool.authorization.revoke": {SUPREME, DEVELOPER},
    "tool.invoke": {SUPREME, DEVELOPER, AGENT, WORKER},
    "agent.profile.create": {SUPREME, DEVELOPER, AGENT},
    "agent.instance.spawn": {SUPREME, DEVELOPER, AGENT, WORKER},
    "agent.instance.rebuild": {SUPREME, DEVELOPER, AGENT, WORKER},
    "agent.instance.transition": {SUPREME, DEVELOPER, AGENT, WORKER},
    "agent.session.open": {SUPREME, DEVELOPER, AGENT, WORKER},
    "agent.session.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
    "agent.session.rotate": {SUPREME, DEVELOPER, AGENT, WORKER},
    "mandate.issue": {SUPREME, DEVELOPER, TESTER},
    "mandate.derive": {SUPREME, DEVELOPER, AGENT},
    "mandate.revoke": {SUPREME, DEVELOPER},
    "budget.pool.create": {SUPREME, DEVELOPER},
    "budget.envelope.allocate": {SUPREME, DEVELOPER, AGENT},
    "budget.reserve": {SUPREME, DEVELOPER, AGENT, WORKER},
    "budget.dispatch": {SUPREME, DEVELOPER, AGENT, WORKER},
    "budget.settle": {SUPREME, DEVELOPER, AGENT, WORKER},
    "budget.release": {SUPREME, DEVELOPER, AGENT, WORKER},
    "budget.hold_unknown": {SUPREME, DEVELOPER, AGENT, WORKER},
    "budget.reconcile": {SUPREME, DEVELOPER, TESTER, AGENT},
    "budget.recover": {SUPREME, DEVELOPER, AGENT},
    "memory.context.assess": {SUPREME, DEVELOPER, AGENT},
    "memory.context.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "memory.budget.configure": {SUPREME, DEVELOPER},
    "memory.artifact.write": {SUPREME, DEVELOPER, AGENT},
    "memory.artifact.spill": {SUPREME, DEVELOPER, AGENT},
    "memory.artifact.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "memory.reference.write": {SUPREME, DEVELOPER, AGENT},
    "memory.recall": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "memory.context.record": {SUPREME, DEVELOPER, AGENT, WORKER},
    "session.checkpoint.write": {SUPREME, DEVELOPER, AGENT, WORKER},
    "session.checkpoint.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "session.rotate": {SUPREME, DEVELOPER, AGENT},
    "session.recover": {SUPREME, DEVELOPER, AGENT},
    "session.handoff.read": {SUPREME, DEVELOPER, AGENT, WORKER, TESTER},
    "audit.read": {SUPREME, DEVELOPER, TESTER, AGENT, WORKER},
}

PROJECT_ROLE_CAP = {
    "project_lead": DEVELOPER,
    "developer": DEVELOPER,
    "tester": TESTER,
    "agent_service": AGENT,
    "worker_service": WORKER,
}
PROJECT_ROLE_VALUES = set(PROJECT_ROLE_CAP)

RESOURCE_LIMIT_UNITS = {
    "cpu_percent": (0.0, 100.0),
    "memory_mb": (0.0, None),
    "disk_mb": (0.0, None),
    "slots": (0.0, None),
}
EXECUTION_TRANSITIONS = {
    "start_execution": ("pending", "running"),
    "execution_succeeded": ("running", "succeeded"),
    "execution_failed": ("running", "failed"),
}
LIMIT_METRIC_ALIASES = {
    "cpu_percent": ("host_cpu_percent", "cpu_percent"),
    "memory_mb": ("host_memory_used_mb", "memory_mb"),
    "disk_mb": ("disk_used_mb", "disk_mb"),
}

TRANSITION_ROLES = {
    "ready": {SUPREME, DEVELOPER},
    "start_execution": {SUPREME, DEVELOPER, AGENT, WORKER},
    "execution_succeeded": {SUPREME, DEVELOPER, AGENT, WORKER},
    "execution_failed": {SUPREME, DEVELOPER, AGENT, WORKER},
    "start_test": {SUPREME, DEVELOPER, TESTER, AGENT},
    "test_passed": {SUPREME, DEVELOPER, TESTER, AGENT},
    "test_failed": {SUPREME, DEVELOPER, TESTER, AGENT},
    "begin_merge": {SUPREME, DEVELOPER},
    "merge": {SUPREME, DEVELOPER},
    "begin_build": {SUPREME, DEVELOPER},
    "build_succeeded": {SUPREME, DEVELOPER},
    "build_failed": {SUPREME, DEVELOPER},
    "begin_release": {SUPREME, DEVELOPER},
    "release": {SUPREME, DEVELOPER},
    "begin_acceptance": {SUPREME, DEVELOPER, TESTER},
    "user_accepted": {SUPREME, DEVELOPER, TESTER},
    "user_rejected": {SUPREME, DEVELOPER, TESTER},
    "reopen": {SUPREME, DEVELOPER},
    "block": {SUPREME, DEVELOPER, AGENT},
    "cancel": {SUPREME, DEVELOPER},
}

TASK_TRANSITIONS = {
    "ready": ({"draft"}, {"lifecycle_status": "ready"}),
    "start_execution": (
        {"ready"},
        {"lifecycle_status": "running", "execution_status": "running"},
    ),
    "execution_succeeded": (
        {"running"},
        {"lifecycle_status": "awaiting_test", "execution_status": "succeeded"},
    ),
    "execution_failed": (
        {"running"},
        {"lifecycle_status": "failed", "execution_status": "failed"},
    ),
    "start_test": (
        {"awaiting_test"},
        {"lifecycle_status": "testing", "test_status": "running"},
    ),
    "test_passed": (
        {"testing"},
        {"lifecycle_status": "test_passed", "test_status": "passed"},
    ),
    "test_failed": (
        {"testing"},
        {"lifecycle_status": "test_failed", "test_status": "failed"},
    ),
    "begin_merge": (
        {"test_passed"},
        {"lifecycle_status": "merge_pending", "merge_status": "pending"},
    ),
    "merge": (
        {"merge_pending"},
        {"lifecycle_status": "merged", "merge_status": "merged"},
    ),
    "begin_build": (
        {"merged"},
        {"lifecycle_status": "build_pending", "build_status": "pending"},
    ),
    "build_succeeded": (
        {"build_pending"},
        {"lifecycle_status": "built", "build_status": "succeeded"},
    ),
    "build_failed": (
        {"build_pending"},
        {"lifecycle_status": "build_failed", "build_status": "failed"},
    ),
    "begin_release": (
        {"built"},
        {"lifecycle_status": "release_pending", "release_status": "pending"},
    ),
    "release": (
        {"release_pending"},
        {"lifecycle_status": "released", "release_status": "released"},
    ),
    "begin_acceptance": (
        {"released"},
        {"lifecycle_status": "awaiting_acceptance", "acceptance_status": "in_review"},
    ),
    "user_accepted": (
        {"awaiting_acceptance"},
        {"lifecycle_status": "accepted", "acceptance_status": "accepted"},
    ),
    "user_rejected": (
        {"awaiting_acceptance"},
        {"lifecycle_status": "acceptance_rejected", "acceptance_status": "rejected"},
    ),
    "reopen": (
        {"failed", "test_failed", "build_failed", "acceptance_rejected", "blocked"},
        {
            "lifecycle_status": "ready",
            "execution_status": "pending",
            "test_status": "pending",
            "merge_status": "not_applicable",
            "build_status": "not_applicable",
            "release_status": "not_applicable",
            "acceptance_status": "pending",
        },
    ),
    "block": (
        {
            "draft",
            "ready",
            "running",
            "awaiting_test",
            "testing",
            "test_passed",
            "merge_pending",
            "merged",
            "build_pending",
            "built",
            "release_pending",
            "released",
            "awaiting_acceptance",
        },
        {"lifecycle_status": "blocked"},
    ),
    "cancel": (
        {
            "draft",
            "ready",
            "running",
            "awaiting_test",
            "testing",
            "test_passed",
            "merge_pending",
            "merged",
            "build_pending",
            "built",
            "release_pending",
            "released",
            "awaiting_acceptance",
            "blocked",
        },
        {"lifecycle_status": "cancelled"},
    ),
}

ATTEMPT_TRANSITIONS = {
    "running": ({"pending"}, "running"),
    "succeeded": ({"running"}, "succeeded"),
    "failed": ({"running"}, "failed"),
    "cancelled": ({"pending", "running"}, "cancelled"),
}

RECLAIM_TASK_RESET_REASONS = frozenset(
    {
        "worker_offline",
        "worker_paused",
        "resource_exceeded",
        "lease_expired",
        "new_boot",
        "manual_revoke",
        "voluntary_release",
    }
)

HANDOFF_REASONS = frozenset(
    {
        "worker_offline",
        "worker_paused",
        "resource_exceeded",
        "lease_expired",
        "new_boot",
        "task_transition",
        "revision_superseded",
        "manual_revoke",
    }
)

QUEUE_PRIORITIES = frozenset({"P0", "P1", "P2", "P3"})

AGENT_PROFILE_ROLE_KINDS = frozenset(
    {"planner", "coder", "reviewer", "tester", "patrol", "router", "custom"}
)
AGENT_INSTANCE_TERMINAL_STATUSES = frozenset({"stopped", "failed", "recycled"})
AGENT_INSTANCE_TRANSITIONS = {
    "created": frozenset({"starting", "stopped", "failed", "recycled"}),
    "starting": frozenset({"running", "idle", "failed", "stopped"}),
    "running": frozenset({"idle", "paused", "stopped", "failed"}),
    "idle": frozenset({"running", "paused", "stopped", "recycled"}),
    "paused": frozenset({"resuming", "stopped", "failed", "recycled"}),
    "resuming": frozenset({"running", "idle", "failed", "stopped"}),
    "stopped": frozenset({"recycled"}),
    "failed": frozenset({"recycled"}),
    "recycled": frozenset(),
}
AGENT_INSTANCE_SLOT_STATUSES = frozenset(
    {"created", "starting", "running", "idle", "resuming"}
)

QUEUE_SKIP_CODES = frozenset(
    {
        "lease_conflict",
        "invalid_lease",
        "stale_epoch",
        "stale_fencing_token",
        "task_not_queueable",
        "not_found",
        "revision_mismatch",
        "worker_offline",
    }
)


PRIORITY_BANDS = ("urgent", "normal", "background")
PRIORITY_BAND_ORDER = {"urgent": 0, "normal": 1, "background": 2}
PRIORITY_BAND_TO_LEGACY = {"urgent": "P0", "normal": "P2", "background": "P3"}
LEGACY_TO_PRIORITY_BAND = {
    "P0": "urgent",
    "P1": "normal",
    "P2": "normal",
    "P3": "background",
}
ACTIVITY_ACTION_TEXT = {
    "draft": "整理任务草稿",
    "ready": "等待启动执行",
    "running": "正在执行任务",
    "awaiting_test": "等待测试",
    "testing": "正在测试",
    "test_passed": "测试已通过，等待合并",
    "test_failed": "测试失败，等待返工",
    "failed": "执行失败，等待返工",
    "merge_pending": "正在合并",
    "merged": "已合并",
    "build_pending": "正在构建",
    "built": "构建完成",
    "build_failed": "构建失败，等待返工",
    "release_pending": "正在发布",
    "released": "已发布，等待验收",
    "awaiting_acceptance": "等待用户验收",
    "accepted": "已通过验收",
    "acceptance_rejected": "验收未通过，等待返工",
    "blocked": "受阻，等待处理",
    "cancelling": "正在取消",
    "cancelled": "已取消",
}
DMR_DIFFICULTIES = frozenset({"D1", "D2", "D3", "D4"})
DMR_MERGE_RISKS = frozenset({"M1", "M2", "M3"})
DMR_RELEASE_RISKS = frozenset({"R0", "R1", "R2", "R3"})
DMR_MERGE_ORDER = {"M0": 0, "M1": 1, "M2": 2, "M3": 3}

_LEGACY_DIFFICULTY_ALIASES = {
    "low": "D1",
    "easy": "D1",
    "medium": "D2",
    "normal": "D2",
    "high": "D3",
    "hard": "D4",
}


def _normalize_legacy_difficulty(value: str | None) -> str | None:
    """将 Stage 1 英文难度别名规范化为 D1-D4；其余值原样返回交由 DMR 校验处理。"""
    if not isinstance(value, str):
        return value
    return _LEGACY_DIFFICULTY_ALIASES.get(value.strip().lower(), value)


def _validate_dmr_fields(
    *,
    difficulty: str | None = None,
    target_merge_risk: str | None = None,
    target_release_risk: str | None = None,
    merge_level: str | None = None,
    release_level: str | None = None,
) -> None:
    if merge_level is not None or release_level is not None:
        raise DomainError(
            "dmr_dimension_conflation_rejected",
            "a single merge/release field must not override D/M/R dimensions",
            422,
        )
    if difficulty is not None and difficulty not in DMR_DIFFICULTIES:
        if difficulty in DMR_MERGE_RISKS or difficulty in DMR_RELEASE_RISKS:
            raise DomainError(
                "dmr_dimension_conflation_rejected",
                "difficulty must not carry merge or release enums",
                422,
            )
        raise DomainError("invalid_difficulty", "difficulty must be D1-D4", 422)
    if target_merge_risk is not None and target_merge_risk not in DMR_MERGE_RISKS:
        if (
            target_merge_risk in DMR_DIFFICULTIES
            or target_merge_risk in DMR_RELEASE_RISKS
        ):
            raise DomainError(
                "dmr_dimension_conflation_rejected",
                "target_merge_risk must not carry difficulty or release enums",
                422,
            )
        raise DomainError("invalid_merge_risk", "target_merge_risk must be M1-M3", 422)
    if target_release_risk is not None and target_release_risk not in DMR_RELEASE_RISKS:
        if (
            target_release_risk in DMR_DIFFICULTIES
            or target_release_risk in DMR_MERGE_RISKS
        ):
            raise DomainError(
                "dmr_dimension_conflation_rejected",
                "target_release_risk must not carry difficulty or merge enums",
                422,
            )
        raise DomainError(
            "invalid_release_risk", "target_release_risk must be R0-R3", 422
        )


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    value = uuid.uuid7() if hasattr(uuid, "uuid7") else uuid.uuid4()
    return f"{prefix}-{value}"


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def payload_hash(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def content_hash(values: dict) -> str:
    encoded = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _project(row: Project) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _actor(row: AgentIdentity) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "kind": row.kind,
        "role": row.role,
        "actor_type": row.actor_type,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _worker(row: Worker) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "status": row.status,
        "capabilities": row.capabilities,
        "resource_limits": row.resource_limits,
        "owner_actor_id": row.owner_actor_id,
        "registered_at": row.registered_at,
        "last_seen_at": row.last_seen_at,
        "version": row.version,
    }


def _instance(row: WorkerInstance) -> dict:
    return {
        "instance_id": row.instance_id,
        "worker_id": row.worker_id,
        "boot_id": row.boot_id,
        "status": row.status,
        "capabilities": row.capabilities,
        "resource_limits": row.resource_limits,
        "last_metrics": row.last_metrics,
        "started_at": row.started_at,
        "last_heartbeat_at": row.last_heartbeat_at,
        "stopped_at": row.stopped_at,
        "version": row.version,
    }


def _heartbeat(row: WorkerHeartbeat) -> dict:
    return {
        "id": row.id,
        "worker_id": row.worker_id,
        "instance_id": row.instance_id,
        "status": row.status,
        "metrics": row.metrics,
        "beat_at": row.beat_at,
        "created_at": row.created_at,
    }


def _lease(row: ExecutionLease) -> dict:
    return {
        "lease_id": row.lease_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "attempt_id": row.attempt_id,
        "worker_id": row.worker_id,
        "worker_instance_id": row.worker_instance_id,
        "agent_instance_id": row.agent_instance_id,
        "session_id": row.session_id,
        "mandate_id": row.mandate_id,
        "budget_reservation_id": row.budget_reservation_id,
        "epoch": row.epoch,
        "fencing_token": row.fencing_token,
        "status": row.status,
        "acquired_at": row.acquired_at,
        "renewed_at": row.renewed_at,
        "expires_at": row.expires_at,
        "released_at": row.released_at,
        "revoked_at": row.revoked_at,
        "revoked_reason": row.revoked_reason,
        "version": row.version,
    }


def _task(row: Task) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "title": row.title,
        "goal": row.goal,
        "priority": row.priority,
        "difficulty": row.difficulty,
        "lifecycle_status": row.lifecycle_status,
        "execution_status": row.execution_status,
        "test_status": row.test_status,
        "merge_status": row.merge_status,
        "build_status": row.build_status,
        "release_status": row.release_status,
        "acceptance_status": row.acceptance_status,
        "created_by": row.created_by,
        "owner_actor_id": row.owner_actor_id,
        "paused_from_status": row.paused_from_status,
        "pause_reason": row.pause_reason,
        "cancellation_state": row.cancellation_state,
        "cancel_requested_at": row.cancel_requested_at,
        "cancel_terminated_at": row.cancel_terminated_at,
        "cancel_side_effects_json": row.cancel_side_effects_json,
        "priority_band": row.priority_band,
        "target_merge_risk": row.target_merge_risk,
        "target_release_risk": row.target_release_risk,
        "initiator_id": row.initiator_id,
        "current_owner_id": row.current_owner_id,
        "origin_type": row.origin_type,
        "origin_ref": row.origin_ref,
        "owner_version": row.owner_version,
        "current_revision_id": row.current_revision_id,
        "current_revision_no": row.current_revision_no,
        "version": row.version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _revision(row: TaskRevision) -> dict:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "revision_no": row.revision_no,
        "title": row.title,
        "goal": row.goal,
        "constraints": row.constraints,
        "acceptance_criteria": row.acceptance_criteria,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "content_hash": row.content_hash,
    }


def _event(row: TaskEvent) -> dict:
    # §3.8 脱敏：事件读投影对 payload 复用单套脱敏原语（函数内延迟导入避免与
    # diagnostics.py 循环导入），绝不改写数据库存储，不破坏 head_sha / task_id /
    # event_type 等正常业务字段。
    from .diagnostics import redact_value

    payload = row.payload
    return {
        "id": row.id,
        "event_id": row.event_id,
        "task_id": row.task_id,
        "event_type": row.event_type,
        "actor_id": row.actor_id,
        "payload": redact_value(payload) if payload is not None else payload,
        "created_at": row.created_at,
    }


def _attempt(row: ExecutionAttempt) -> dict:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "worker_id": row.worker_id,
        "agent_id": row.agent_id,
        "lease_id": row.lease_id,
        "agent_instance_id": row.agent_instance_id,
        "session_id": row.session_id,
        "lease_epoch": row.lease_epoch,
        "fencing_token": row.fencing_token,
        "status": row.status,
        "attempt_no": row.attempt_no,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "evidence": row.evidence,
        "created_at": row.created_at,
    }


def _agent_profile(row: AgentProfile) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "profile_key": row.profile_key,
        "display_name": row.display_name,
        "role_kind": row.role_kind,
        "agent_identity_id": row.agent_identity_id,
        "roster_id": row.roster_id,
        "allowed_actions": list(row.allowed_actions),
        "allowed_tools": list(row.allowed_tools),
        "allowed_executors": list(row.allowed_executors),
        "allowed_path_prefixes": list(row.allowed_path_prefixes),
        "max_concurrent_instances": row.max_concurrent_instances,
        "status": row.status,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _agent_instance(row: AgentInstance) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "profile_id": row.profile_id,
        "node_id": row.node_id,
        "daemon_instance_id": row.daemon_instance_id,
        "parent_instance_id": row.parent_instance_id,
        "bound_task_id": row.bound_task_id,
        "bound_mandate_id": row.bound_mandate_id,
        "current_session_id": row.current_session_id,
        "lifecycle_status": row.lifecycle_status,
        "stop_reason": row.stop_reason,
        "started_at": row.started_at,
        "last_active_at": row.last_active_at,
        "ended_at": row.ended_at,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _agent_session(row: AgentSession) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "agent_instance_id": row.agent_instance_id,
        "profile_id": row.profile_id,
        "task_id": row.task_id,
        "mandate_id": row.mandate_id,
        "seq_no": row.seq_no,
        "previous_session_id": row.previous_session_id,
        "executor_kind": row.executor_kind,
        "external_thread_ref": row.external_thread_ref,
        "status": row.status,
        "handoff_ref": row.handoff_ref,
        "evidence_summary": dict(row.evidence_summary or {}),
        "opened_at": row.opened_at,
        "closed_at": row.closed_at,
        "close_reason": row.close_reason,
        "version": row.version,
    }


def _mandate(row: TaskMandate) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "parent_mandate_id": row.parent_mandate_id,
        "root_mandate_id": row.root_mandate_id,
        "granted_by_actor_id": row.granted_by_actor_id,
        "human_grantor_id": row.human_grantor_id,
        "target_profile_id": row.target_profile_id,
        "allowed_actions": list(row.allowed_actions),
        "allowed_tools": list(row.allowed_tools),
        "allowed_executors": list(row.allowed_executors),
        "allowed_path_prefixes": list(row.allowed_path_prefixes),
        "max_merge_risk": row.max_merge_risk,
        "max_release_risk": row.max_release_risk,
        "budget_envelope": dict(row.budget_envelope or {}),
        "status": row.status,
        "mandate_version": row.mandate_version,
        "expires_at": row.expires_at,
        "revoked_by": row.revoked_by,
        "revoked_at": row.revoked_at,
        "revoke_reason": row.revoke_reason,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _mandate_event(row: MandateEvent) -> dict:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "mandate_id": row.mandate_id,
        "task_id": row.task_id,
        "event_type": row.event_type,
        "mandate_version": row.mandate_version,
        "actor_id": row.actor_id,
        "payload": dict(row.payload or {}),
        "created_at": row.created_at,
    }


def _handoff(row: LeaseHandoff) -> dict:
    return {
        "handoff_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "from_lease_id": row.from_lease_id,
        "from_attempt_id": row.from_attempt_id,
        "from_fencing_token": row.from_fencing_token,
        "to_lease_id": row.to_lease_id,
        "to_attempt_id": row.to_attempt_id,
        "to_fencing_token": row.to_fencing_token,
        "handoff_reason": row.handoff_reason,
        "handoff_reason_detail": row.handoff_reason_detail,
        "reclaimed_at": row.reclaimed_at,
        "handed_off_at": row.handed_off_at,
        "created_by": row.created_by,
    }


def _audit(row: AuditEvent) -> dict:
    return {
        "id": row.id,
        "audit_id": row.audit_id,
        "actor_type": row.actor_type,
        "actor_id": row.actor_id,
        "action": row.action,
        "object_type": row.object_type,
        "object_id": row.object_id,
        "project_id": row.project_id,
        "payload": row.payload,
        "created_at": row.created_at,
    }


MODULE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
CHECK_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
RUN_REF_RE = re.compile(r"^[A-Za-z0-9._:/#-]{1,200}$")
REVIEW_LAYERS = ("security", "architecture", "regression")
ALL_REVIEW_LAYERS = ("functional",) + REVIEW_LAYERS
TIER_ORDER = {"M1": 1, "M2": 2, "M3": 3}


def _tier_max(values) -> str:
    highest = "M1"
    for value in values:
        if TIER_ORDER[value] > TIER_ORDER[highest]:
            highest = value
    return highest


def _validate_module_path(value) -> str:
    if not isinstance(value, str):
        raise DomainError("validation_error", "path_prefix is invalid", 422)
    normalized = value.strip()
    parts = normalized.rstrip("/").split("/")
    if (
        not 1 <= len(normalized) <= 200
        or normalized.startswith(("/", "\\"))
        or "\\" in normalized
        or re.match(r"^[A-Za-z]:", normalized)
        or ".." in parts
        or any(part in {"", "."} for part in parts)
    ):
        raise DomainError("validation_error", "path_prefix is invalid", 422)
    return normalized


def _validate_check_name(value) -> str:
    if not isinstance(value, str) or not CHECK_NAME_RE.match(value):
        raise DomainError("validation_error", "check_name is invalid", 422)
    return value


def _validate_run_ref(value) -> str:
    if not isinstance(value, str) or not RUN_REF_RE.match(value):
        raise DomainError("validation_error", "run_ref is invalid", 422)
    return value


def _sha40(value, field: str) -> str:
    if not isinstance(value, str) or not re.match(r"^[0-9a-f]{40}$", value):
        raise DomainError("validation_error", f"{field} must be 40 lowercase hex", 422)
    return value


def _sha256_value(value, field: str) -> str:
    if not isinstance(value, str) or not re.match(r"^[0-9a-f]{64}$", value):
        raise DomainError("validation_error", f"{field} must be 64 lowercase hex", 422)
    return value


def _path_matches(prefix: str, path: str) -> bool:
    if prefix.endswith("/"):
        return path.startswith(prefix)
    return path == prefix


def _is_https_entry(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and bool(parsed.netloc)
        and not parsed.username
        and not parsed.password
    )


def _delivery_snapshot(session: Session, delivery: GitDelivery | None):
    if delivery is None:
        return None
    return session.execute(
        select(DeliveryModuleSnapshot).where(
            DeliveryModuleSnapshot.delivery_id == delivery.id
        )
    ).scalar_one_or_none()


def evaluate_multimodule_requirements(session: Session, delivery: GitDelivery | None) -> dict:
    snapshot = _delivery_snapshot(session, delivery)
    if snapshot is None:
        return {
            "matched_modules": [],
            "required_ci_checks": [],
            "required_review_layers": ["functional"],
            "min_merge_tier": "M1",
            "frozen": False,
        }
    layers = [
        layer
        for layer in ALL_REVIEW_LAYERS
        if layer in set(snapshot.required_review_layers)
    ]
    return {
        "matched_modules": list(snapshot.matched_modules),
        "required_ci_checks": list(snapshot.required_ci_checks),
        "required_review_layers": layers,
        "min_merge_tier": snapshot.min_merge_tier,
        "frozen": True,
    }


def freeze_delivery_snapshot(
    session: Session, delivery: GitDelivery, rules: list[ProjectModuleRule]
) -> DeliveryModuleSnapshot:
    matched: list[str] = []
    checks: list[str] = []
    layers: list[str] = []
    tiers: list[str] = []
    for rule in rules:
        hit = any(
            _path_matches(prefix, path)
            for prefix in rule.path_prefixes
            for path in delivery.changed_files
        )
        if not hit:
            continue
        matched.append(rule.module_key)
        checks.extend(rule.required_ci_checks)
        layers.extend(rule.required_review_layers)
        tiers.append(rule.min_merge_tier)
    row = DeliveryModuleSnapshot(
        id=new_id("DMS"),
        project_id=delivery.project_id,
        task_id=delivery.task_id,
        delivery_id=delivery.id,
        head_sha=delivery.head_sha,
        matched_modules=sorted(set(matched)),
        required_ci_checks=sorted(set(checks)),
        required_review_layers=[
            layer for layer in REVIEW_LAYERS if layer in set(layers)
        ],
        min_merge_tier=_tier_max(tiers),
        created_at=now(),
    )
    session.add(row)
    session.flush()
    return row


def module_gate_reasons(
    session: Session, delivery: GitDelivery | None, review_id: str | None
) -> list[str]:
    requirements = evaluate_multimodule_requirements(session, delivery)
    if (
        not requirements["matched_modules"]
        and not requirements["required_ci_checks"]
        and requirements["min_merge_tier"] == "M1"
    ):
        return []
    reasons: list[str] = []
    checks = {
        row.check_name: row
        for row in session.execute(
            select(CiCheckResult).where(CiCheckResult.delivery_id == delivery.id)
        ).scalars().all()
    }
    for name in requirements["required_ci_checks"]:
        row = checks.get(name)
        if row is not None and row.status == "failed":
            reasons.append("module_ci_failed")
        elif row is None or row.status != "passed":
            reasons.append("module_ci_missing")
    layer_rows = []
    if review_id:
        layer_rows = session.execute(
            select(ReviewLayerResult).where(ReviewLayerResult.review_id == review_id)
        ).scalars().all()
    for layer in requirements["required_review_layers"]:
        rows = [row for row in layer_rows if row.layer == layer]
        if any(row.verdict == "failed" for row in rows):
            reasons.append("review_layer_failed")
        elif not any(row.verdict == "passed" for row in rows):
            reasons.append("review_layer_missing")
    return list(dict.fromkeys(reasons))


def m3_approval_reasons(
    session: Session, delivery: GitDelivery, revision_no: int
) -> list[str]:
    approval = session.execute(
        select(MergeApproval)
        .where(
            MergeApproval.task_id == delivery.task_id,
            MergeApproval.delivery_id == delivery.id,
            MergeApproval.head_sha == delivery.head_sha,
            MergeApproval.revision_no == revision_no,
        )
        .order_by(MergeApproval.created_at.desc(), MergeApproval.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if approval is not None:
        return []
    stale = session.execute(
        select(MergeApproval.id)
        .where(
            MergeApproval.task_id == delivery.task_id,
            MergeApproval.revision_no == revision_no,
        )
        .limit(1)
    ).scalars().first()
    return ["m3_approval_stale" if stale else "m3_approval_missing"]


def delivery_submitter_for_review(
    session: Session, task_id: str, revision_id: str, head_sha
) -> str | None:
    if not isinstance(head_sha, str) or not head_sha:
        return None
    delivery = latest_delivery_for_revision(session, task_id, revision_id, head_sha=head_sha)
    if delivery is None:
        return None
    snapshot = _delivery_snapshot(session, delivery)
    if snapshot is None:
        return None
    non_empty = bool(
        snapshot.matched_modules
        or snapshot.required_ci_checks
        or snapshot.required_review_layers
        or snapshot.min_merge_tier != "M1"
    )
    return delivery.submitted_by if non_empty else None


def latest_delivery_for_revision(
    session: Session, task_id: str, revision_id: str, *, head_sha: str | None = None
) -> GitDelivery | None:
    statement = select(GitDelivery).where(
        GitDelivery.task_id == task_id,
        GitDelivery.revision_id == revision_id,
    )
    if head_sha is not None:
        statement = statement.where(GitDelivery.head_sha == head_sha)
    return session.execute(
        statement.order_by(
            GitDelivery.created_at.desc(), GitDelivery.id.desc()
        ).limit(1)
    ).scalar_one_or_none()


def record_functional_layer(
    session: Session, review, *, reviewer_actor_id: str | None = None
) -> ReviewLayerResult:
    row = ReviewLayerResult(
        id=new_id("LYR"),
        project_id=review.project_id,
        task_id=review.task_id,
        revision_id=review.revision_id,
        revision_no=review.revision_no,
        review_id=review.id,
        layer="functional",
        verdict=review.verdict,
        head_sha=review.head_sha,
        reviewer_actor_id=reviewer_actor_id or review.reviewer_actor_id,
        evidence_sha256=review.evidence_sha256,
        failure_reason=review.failure_reason,
        created_at=now(),
    )
    session.add(row)
    session.flush()
    return row


def _module_rule_view(row: ProjectModuleRule) -> dict:
    return {
        "rule_id": row.id,
        "project_id": row.project_id,
        "module_key": row.module_key,
        "path_prefixes": row.path_prefixes,
        "required_ci_checks": row.required_ci_checks,
        "required_review_layers": row.required_review_layers,
        "min_merge_tier": row.min_merge_tier,
        "created_by": row.created_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
    }


def _validate_rule_fields(payload: dict, *, creating: bool) -> dict:
    fields: dict = {}
    if creating or "module_key" in payload:
        module_key = payload.get("module_key")
        if not isinstance(module_key, str) or not MODULE_KEY_RE.match(module_key):
            raise DomainError("validation_error", "module_key is invalid", 422)
        fields["module_key"] = module_key
    if creating or "path_prefixes" in payload:
        prefixes = payload.get("path_prefixes")
        if not isinstance(prefixes, list) or not 1 <= len(prefixes) <= 64:
            raise DomainError("validation_error", "path_prefixes is invalid", 422)
        fields["path_prefixes"] = [_validate_module_path(item) for item in prefixes]
    if creating or "required_ci_checks" in payload:
        checks = payload.get("required_ci_checks")
        if not isinstance(checks, list) or not 1 <= len(checks) <= 64:
            raise DomainError(
                "validation_error", "required_ci_checks is invalid", 422
            )
        normalized = [_validate_check_name(item) for item in checks]
        if len(set(normalized)) != len(normalized):
            raise DomainError(
                "validation_error", "required_ci_checks must be unique", 422
            )
        fields["required_ci_checks"] = sorted(normalized)
    if creating or "required_review_layers" in payload:
        layers = payload.get("required_review_layers", [])
        if (
            not isinstance(layers, list)
            or len(layers) > len(REVIEW_LAYERS)
            or any(layer not in REVIEW_LAYERS for layer in layers)
        ):
            raise DomainError(
                "validation_error", "required_review_layers is invalid", 422
            )
        if len(set(layers)) != len(layers):
            raise DomainError(
                "validation_error", "required_review_layers must be unique", 422
            )
        fields["required_review_layers"] = [
            layer for layer in REVIEW_LAYERS if layer in set(layers)
        ]
    if creating or "min_merge_tier" in payload:
        tier = payload.get("min_merge_tier", "M1")
        if tier not in TIER_ORDER:
            raise DomainError("validation_error", "min_merge_tier is invalid", 422)
        fields["min_merge_tier"] = tier
    return fields


class _LayerSelfAcceptance(Exception):
    pass


def _ci_check_view(row: CiCheckResult) -> dict:
    return {
        "ci_check_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "delivery_id": row.delivery_id,
        "head_sha": row.head_sha,
        "check_name": row.check_name,
        "status": row.status,
        "exit_code": row.exit_code,
        "evidence_sha256": row.evidence_sha256,
        "run_ref": row.run_ref,
        "recorded_by": row.recorded_by,
        "version": row.version,
        "created_at": row.created_at,
    }


def _layer_view(row: ReviewLayerResult) -> dict:
    return {
        "layer_result_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "revision_id": row.revision_id,
        "revision_no": row.revision_no,
        "review_id": row.review_id,
        "layer": row.layer,
        "verdict": row.verdict,
        "head_sha": row.head_sha,
        "reviewer_actor_id": row.reviewer_actor_id,
        "evidence_sha256": row.evidence_sha256,
        "failure_reason": row.failure_reason,
        "created_at": row.created_at,
    }


def _m3_view(row: MergeApproval) -> dict:
    return {
        "approval_id": row.id,
        "project_id": row.project_id,
        "task_id": row.task_id,
        "delivery_id": row.delivery_id,
        "head_sha": row.head_sha,
        "revision_no": row.revision_no,
        "approved_by": row.approved_by,
        "approval_ref": row.approval_ref,
        "created_at": row.created_at,
    }


class LedgerService:
    def __init__(
        self,
        database: Database,
        *,
        offline_seconds: float = 15.0,
        lease_ttl_seconds: int = 60,
    ):
        self.database = database
        self.offline_seconds = float(offline_seconds)
        self.lease_ttl_seconds = int(lease_ttl_seconds)
        self.adapters = None
        self._kernel_guard = None

    def _ensure_runtime_bindings(self):
        """惰性装配默认合规适配器注册表与强制内核守卫。

        ``create_app`` 会以已校验的自定义 ``adapters`` 与守卫通过
        ``bind_runtime`` 覆盖这里构建的默认本地确定性实现。
        """
        if self.adapters is None:
            from .adapters.boundaries import build_default_adapter_registry

            self.adapters = build_default_adapter_registry(self)
        if self._kernel_guard is None:
            self._kernel_guard = MandatoryKernelGuard(
                self.database,
                components=build_default_kernel_components(self.database),
                adapters=self.adapters,
            )
        return self.adapters, self._kernel_guard

    def bind_runtime(self, *, adapters=None, kernel_guard=None):
        if adapters is not None:
            self.adapters = adapters
        if kernel_guard is not None:
            self._kernel_guard = kernel_guard
        return self

    def _verify_kernel_gate(self) -> None:
        """关键派发/合并入口首次写库前的强制内核核验；不合规即 Fail-Closed。"""
        _, guard = self._ensure_runtime_bindings()
        guard.adapters = self.adapters
        guard.verify_ready()

    @contextmanager
    def _immediate_write_session(self):
        """Yield a session whose transaction acquires the database write lock
        before any read. For SQLite this issues ``BEGIN IMMEDIATE`` so that the
        read of the parent's current allocation followed by the child insert is
        atomic across independent connections, service instances and processes
        sharing the same database file; the lock is held before the parent
        mandate row and running allocations are read."""
        url = self.database.url
        if not url.startswith("sqlite") or ":memory:" in url or url in (
            "sqlite:",
            "sqlite://",
        ):
            with self.database.session() as session, session.begin():
                yield session
            return
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _connect(dbapi_connection, _record):
            dbapi_connection.isolation_level = None
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()

        @event.listens_for(engine, "begin")
        def _begin(connection):
            connection.exec_driver_sql("BEGIN IMMEDIATE")

        factory = sessionmaker(bind=engine, expire_on_commit=False)
        session = factory()
        try:
            with session.begin():
                yield session
        finally:
            session.close()
            engine.dispose()

    def _idempotent(self, session: Session, scope: str, key: str | None, payload: dict, action):
        if not key or not key.strip():
            raise DomainError("idempotency_key_required", "Idempotency-Key is required", 422)
        digest = payload_hash(payload)
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.request_hash != digest:
                raise DomainError(
                    "idempotency_conflict",
                    "the same idempotency key was used with a different payload",
                )
            return json.loads(existing.response_json)
        result = action()
        session.add(
            IdempotencyKey(
                scope=scope,
                key=key,
                request_hash=digest,
                response_status=200,
                response_json=json.dumps(result, ensure_ascii=False),
                created_at=now(),
            )
        )
        return result

    def _require(self, session: Session, model, object_id: str, label: str):
        row = session.get(model, object_id)
        if row is None:
            raise DomainError("not_found", f"{label} not found: {object_id}", 404)
        return row

    def _audit(
        self,
        session: Session,
        *,
        actor_type: str,
        actor_id: str,
        action: str,
        object_type: str,
        object_id: str,
        payload: dict,
        project_id: str | None = None,
    ) -> None:
        session.add(
            AuditEvent(
                audit_id=new_id("AUD"),
                actor_type=actor_type,
                actor_id=actor_id,
                action=action,
                object_type=object_type,
                object_id=object_id,
                project_id=project_id,
                payload=payload,
                created_at=now(),
            )
        )

    def _deny(self, actor: ActorContext | None, action: str, project_id: str | None, reason: str):
        with self.database.session(allow_reentrant=True) as session, session.begin():
            self._audit(
                session,
                actor_type=actor.actor_type if actor else "anonymous",
                actor_id=actor.actor_id if actor else "anonymous",
                action="auth.forbidden",
                object_type="auth",
                object_id=actor.actor_id if actor else "anonymous",
                project_id=project_id,
                payload={"attempted_action": action, "reason": reason},
            )
        raise DomainError("forbidden", "actor is not permitted for this operation", 403)

    def _deny_auth(self, reason: str):
        with self.database.session(allow_reentrant=True) as session, session.begin():
            self._audit(
                session,
                actor_type="anonymous",
                actor_id="anonymous",
                action="auth.denied",
                object_type="auth",
                object_id="anonymous",
                payload={"reason": reason},
            )
        raise DomainError("unauthorized", "valid actor token is required", 401)

    def _precheck_actor_type(self, actor: ActorContext, action: str) -> None:
        """在读取目标资源前先做全局角色预检。

        越权角色不得通过 404/403 的差异探测目标资源是否存在；有权角色仍
        随后由 ``_require`` 与 ``_authorize`` 处理存在性与项目隔离。
        """
        allowed = ACTION_ROLES.get(action)
        if allowed is None or actor.actor_type not in allowed:
            self._deny(actor, action, None, "role not allowed")

    def _authorize(
        self,
        session: Session,
        actor: ActorContext,
        action: str,
        project_id: str | None = None,
    ) -> None:
        allowed = ACTION_ROLES.get(action)
        if allowed is None:
            self._deny(actor, action, project_id, "action is not registered")
        if actor.actor_type not in allowed:
            self._deny(actor, action, project_id, "role not allowed")
        if project_id is not None and actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                self._deny(actor, action, project_id, "project membership required")
            project_cap = PROJECT_ROLE_CAP.get(
                membership.project_role, membership.project_role
            )
            if allowed is not None and project_cap not in allowed:
                self._deny(actor, action, project_id, "project role not allowed")

    def _authorize_transition(
        self, session: Session, actor: ActorContext, project_id: str, transition: str
    ) -> None:
        allowed = TRANSITION_ROLES.get(transition, set())
        if actor.actor_type not in allowed:
            self._deny(actor, f"transition:{transition}", project_id, "role not allowed")
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            if membership is None:
                self._deny(
                    actor, f"transition:{transition}", project_id, "project membership required"
                )
            project_cap = PROJECT_ROLE_CAP.get(
                membership.project_role, membership.project_role
            )
            if project_cap not in allowed:
                self._deny(
                    actor, f"transition:{transition}", project_id, "project role not allowed"
                )

    def _task_event(
        self,
        session: Session,
        *,
        task_id: str,
        event_type: str,
        actor_id: str,
        payload: dict,
        idempotency_key: str | None = None,
    ) -> TaskEvent:
        event = TaskEvent(
            event_id=new_id("EVT"),
            task_id=task_id,
            event_type=event_type,
            actor_id=actor_id,
            payload=payload,
            idempotency_key=idempotency_key,
            created_at=now(),
        )
        session.add(event)
        return event

    def has_governor(self) -> bool:
        with self.database.session() as session:
            row = session.execute(
                select(AgentIdentity).where(AgentIdentity.actor_type == SUPREME).limit(1)
            ).scalar_one_or_none()
            return row is not None

    def bootstrap_actor(self, name: str = "supreme-governor") -> tuple[dict, str]:
        with self.database.session() as session, session.begin():
            existing = session.execute(
                select(AgentIdentity).where(AgentIdentity.actor_type == SUPREME).limit(1)
            ).scalar_one_or_none()
            if existing is not None:
                raise DomainError("already_bootstrapped", "a supreme governor already exists")
            token = secrets.token_urlsafe(32)
            actor = AgentIdentity(
                id=new_id("AG"),
                name=name,
                kind="human",
                role=SUPREME,
                status="active",
                actor_type=SUPREME,
                token_hash=token_digest(token),
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(actor)
            session.flush()
            self._audit(
                session,
                actor_type=SUPREME,
                actor_id=actor.id,
                action="auth.bootstrap",
                object_type="actor",
                object_id=actor.id,
                payload={"name": name},
            )
            return _actor(actor), token

    def ensure_env_bootstrap(self, token: str) -> bool:
        if not token or self.has_governor():
            return False
        with self.database.session() as session, session.begin():
            actor = AgentIdentity(
                id=new_id("AG"),
                name="bootstrap-governor",
                kind="human",
                role=SUPREME,
                status="active",
                actor_type=SUPREME,
                token_hash=token_digest(token),
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(actor)
            self._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="auth.bootstrap-env",
                object_type="actor",
                object_id=actor.id,
                payload={"name": "bootstrap-governor"},
            )
        return True

    def authenticate(self, token: str | None) -> ActorContext:
        if not token:
            self._deny_auth("missing token")
        row = None
        with self.database.session() as session:
            row = session.execute(
                select(AgentIdentity).where(
                    AgentIdentity.token_hash == token_digest(token),
                    AgentIdentity.status == "active",
                )
            ).scalar_one_or_none()
        if row is None:
            self._deny_auth("invalid or disabled token")
        return ActorContext(actor_id=row.id, actor_type=row.actor_type, name=row.name)

    def me(self, actor: ActorContext) -> dict:
        with self.database.session() as session:
            result = _actor(self._require(session, AgentIdentity, actor.actor_id, "actor"))
            memberships = session.execute(
                select(ProjectMembership)
                .where(ProjectMembership.actor_id == actor.actor_id)
                .order_by(ProjectMembership.created_at)
            ).scalars().all()
            result["memberships"] = [
                {
                    "project_id": item.project_id,
                    "project_role": item.project_role,
                }
                for item in memberships
            ]
            roles = [item.project_role for item in memberships]
            restricted = (
                actor.actor_type == TESTER
                or (actor.actor_type != SUPREME and bool(roles)
                    and all(role == "tester" for role in roles))
            )
            if restricted:
                result["gui_capabilities"] = ["bug-center", "bug-detail", "bug-retest"]
            elif actor.actor_type == SUPREME:
                result["gui_capabilities"] = list(GUI_CAPABILITIES)
            elif actor.actor_type == DEVELOPER:
                result["gui_capabilities"] = [
                    "workbench-conversation", "chat-channel-read", "task-create",
                    "mandate-edit", "bug-center", "bug-detail", "bug-retest"]
            else:
                result["gui_capabilities"] = [
                    "chat-channel-read", "bug-center", "bug-detail"]
            return result

    def create_actor(self, actor: ActorContext, *, name: str, actor_type: str) -> dict:
        if actor_type not in ACTOR_TYPES:
            raise DomainError("invalid_actor_type", "invalid actor_type", 422)
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "actor.create")
            token = secrets.token_urlsafe(32)
            kind = "human" if actor_type in {SUPREME, DEVELOPER, TESTER} else "agent"
            row = AgentIdentity(
                id=new_id("AG"),
                name=name,
                kind=kind,
                role=actor_type,
                status="active",
                actor_type=actor_type,
                token_hash=token_digest(token),
                created_at=now(),
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="actor.created",
                object_type="actor",
                object_id=row.id,
                payload={"name": name, "actor_type": actor_type},
            )
            return {"actor": _actor(row), "token": token}

    def list_actors(self, actor: ActorContext) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "actor.list")
            rows = session.execute(select(AgentIdentity).order_by(AgentIdentity.created_at)).scalars().all()
            return [_actor(row) for row in rows]

    def get_actor(self, actor: ActorContext, actor_id: str) -> dict:
        with self.database.session() as session:
            self._authorize(session, actor, "actor.read")
            return _actor(self._require(session, AgentIdentity, actor_id, "actor"))

    def create_project(
        self, actor: ActorContext, *, name: str, description: str, idempotency_key: str | None
    ) -> dict:
        payload = {"name": name, "description": description, "actor_id": actor.actor_id}
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "project.create")

            def action():
                project = Project(
                    id=new_id("PRJ"),
                    name=name,
                    description=description,
                    status="active",
                    created_at=now(),
                    updated_at=now(),
                    version=1,
                )
                session.add(project)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="project.created",
                    object_type="project",
                    object_id=project.id,
                    project_id=project.id,
                    payload={"name": name},
                )
                return {"project": _project(project)}
            return self._idempotent(session, "project.create", idempotency_key, payload, action)

    def list_projects(self, actor: ActorContext) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "project.list")
            if actor.actor_type == SUPREME:
                rows = session.execute(select(Project).order_by(Project.created_at)).scalars().all()
            else:
                rows = session.execute(
                    select(Project)
                    .join(
                        ProjectMembership,
                        ProjectMembership.project_id == Project.id,
                    )
                    .where(ProjectMembership.actor_id == actor.actor_id)
                    .order_by(Project.created_at)
                ).scalars().all()
            return [_project(row) for row in rows]

    def get_project(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            project = self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "project.read", project_id)
            return _project(project)

    def add_member(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        actor_id: str,
        project_role: str,
        idempotency_key: str | None,
    ) -> dict:
        if project_role not in PROJECT_ROLE_VALUES:
            raise DomainError("invalid_project_role", "invalid project_role", 422)
        payload = {
            "project_id": project_id,
            "actor_id": actor_id,
            "project_role": project_role,
            "granted_by": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "member.add", project_id)

            def action():
                self._require(session, Project, project_id, "project")
                member = self._require(session, AgentIdentity, actor_id, "actor")
                existing = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == project_id,
                        ProjectMembership.actor_id == actor_id,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise DomainError("conflict", "actor is already a project member")
                membership = ProjectMembership(
                    project_id=project_id,
                    actor_id=actor_id,
                    project_role=project_role,
                    granted_by=actor.actor_id,
                    created_at=now(),
                )
                session.add(membership)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="member.granted",
                    object_type="actor",
                    object_id=member.id,
                    project_id=project_id,
                    payload={"project_role": project_role},
                )
                session.flush()
                return {"membership": {
                    "project_id": project_id,
                    "actor_id": actor_id,
                    "project_role": project_role,
                    "granted_by": actor.actor_id,
                    "created_at": membership.created_at,
                }}
            return self._idempotent(
                session, f"member.add:{project_id}", idempotency_key, payload, action
            )

    def list_members(self, actor: ActorContext, project_id: str) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "member.list", project_id)
            rows = session.execute(
                select(ProjectMembership)
                .where(ProjectMembership.project_id == project_id)
                .order_by(ProjectMembership.created_at)
            ).scalars().all()
            return [
                {
                    "project_id": row.project_id,
                    "actor_id": row.actor_id,
                    "project_role": row.project_role,
                    "granted_by": row.granted_by,
                    "created_at": row.created_at,
                }
                for row in rows
            ]

    def _parse_time(self, value: str | None) -> datetime | None:
        if not value:
            return None
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _check_worker_owner(self, session: Session, actor: ActorContext, worker: Worker) -> None:
        if actor.actor_type == SUPREME:
            return
        if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
            return
        self._deny(actor, "worker.owner", None, "worker ownership required")

    @classmethod
    def _validate_limits(
        cls, raw: dict | None, *, field: str = "resource_limits", require_complete: bool = False
    ) -> dict:
        if raw is None:
            if require_complete:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field} is required and must declare cpu_percent and memory_mb",
                    422,
                )
            return {}
        if not isinstance(raw, dict):
            raise DomainError(
                "invalid_resource_limit", f"{field} must be a JSON object", 422
            )
        unknown = sorted(set(raw) - set(RESOURCE_LIMIT_UNITS))
        if unknown:
            raise DomainError(
                "invalid_resource_limit",
                f"{field} has unsupported keys: {', '.join(unknown)}",
                422,
            )
        normalized: dict = {}
        for key, (low, high) in RESOURCE_LIMIT_UNITS.items():
            if key not in raw:
                continue
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise DomainError(
                    "invalid_resource_limit", f"{field}.{key} must be numeric", 422
                )
            number = float(value)
            if not math.isfinite(number) or number < low:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field}.{key} must be finite and >= {low}",
                    422,
                )
            if high is not None and number > high:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field}.{key} must be <= {high}",
                    422,
                )
            if key == "slots" and not number.is_integer():
                raise DomainError("invalid_resource_limit", "slots must be an integer", 422)
            normalized[key] = number if key == "cpu_percent" else int(number)
        if require_complete:
            missing = {"cpu_percent", "memory_mb"} - set(normalized)
            if missing:
                raise DomainError(
                    "invalid_resource_limit",
                    f"{field} must declare {', '.join(sorted(missing))}",
                    422,
                )
        return normalized

    @classmethod
    def _normalize_limits(cls, raw: dict | None) -> dict:
        return cls._validate_limits(raw)

    @classmethod
    def _effective_limits(cls, worker_limits: dict | None, instance_limits: dict | None) -> dict:
        worker_norm = cls._validate_limits(worker_limits, require_complete=True)
        instance_norm = cls._validate_limits(instance_limits)
        effective = dict(worker_norm)
        for key, value in instance_norm.items():
            if key in effective:
                effective[key] = min(effective[key], value)
            else:
                raise DomainError("invalid_resource_limit", f"worker has not authorized {key}", 422)
        return effective

    @classmethod
    def _limit_violations(cls, metrics: dict | None, limits: dict | None) -> list[str]:
        normalized_limits = cls._normalize_limits(limits)
        if not isinstance(metrics, dict):
            return ["metrics:missing"]
        violations: list[str] = []
        for key, (low, high) in RESOURCE_LIMIT_UNITS.items():
            if key not in normalized_limits:
                continue
            # Slot ownership is counted from active leases, never trusted from
            # telemetry. If a daemon advertises slots, it must still respect the cap.
            if key == "slots" and key not in metrics:
                continue
            candidates = LIMIT_METRIC_ALIASES.get(key, (key,))
            metric_key = next((name for name in candidates if name in metrics), None)
            if metric_key is None:
                violations.append(f"{key}:missing")
                continue
            value = metrics[metric_key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                violations.append(f"{key}:invalid")
                continue
            number = float(value)
            if not math.isfinite(number) or number < low:
                violations.append(f"{key}:invalid")
                continue
            if high is not None and number > high:
                violations.append(f"{key}:invalid")
                continue
            if number > normalized_limits[key]:
                violations.append(f"{key}:exceeded")
        return violations

    def _worker_project_ids(self, session: Session, worker_id: str) -> set[str]:
        rows = session.execute(
            select(Task.project_id)
            .join(ExecutionLease, ExecutionLease.task_id == Task.id)
            .where(ExecutionLease.worker_id == worker_id)
            .distinct()
        ).scalars().all()
        return set(rows)

    def _check_worker_visible(
        self,
        session: Session,
        actor: ActorContext,
        worker: Worker,
        project_id: str | None = None,
    ) -> None:
        if actor.actor_type == SUPREME:
            return
        if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
            return
        if project_id is not None:
            self._authorize(session, actor, "worker.discover", project_id)
            if project_id in self._worker_project_ids(session, worker.id):
                return
            self._deny(actor, "worker.discover", project_id, "worker not visible in project")
        memberships = set(
            session.execute(
                select(ProjectMembership.project_id).where(
                    ProjectMembership.actor_id == actor.actor_id
                )
            ).scalars().all()
        )
        if memberships & self._worker_project_ids(session, worker.id):
            return
        self._deny(actor, "worker.discover", None, "worker not visible to actor")

    def _record_handoff(
        self, session: Session, task: Task, actor: ActorContext, lease: ExecutionLease
    ) -> None:
        covered = select(LeaseHandoff.from_lease_id).where(
            LeaseHandoff.from_lease_id.isnot(None)
        )
        prior = session.execute(
            select(ExecutionLease)
            .where(
                ExecutionLease.task_id == task.id,
                ExecutionLease.status.in_(["revoked", "expired"]),
                ExecutionLease.lease_id.notin_(covered),
            )
            .order_by(ExecutionLease.epoch.desc())
        ).scalars().first()
        if prior is None:
            return
        raw = prior.revoked_reason or ""
        if raw and raw != "manual_revoke" and raw in HANDOFF_REASONS:
            handoff_reason, detail = raw, None
        else:
            handoff_reason, detail = "manual_revoke", (raw or None)
        row = LeaseHandoff(
            id=new_id("HOF"),
            project_id=task.project_id,
            task_id=task.id,
            revision_id=lease.revision_id,
            from_lease_id=prior.lease_id,
            from_attempt_id=prior.attempt_id,
            from_fencing_token=prior.fencing_token,
            to_lease_id=lease.lease_id,
            to_attempt_id=lease.attempt_id,
            to_fencing_token=lease.fencing_token,
            handoff_reason=handoff_reason,
            handoff_reason_detail=detail,
            reclaimed_at=prior.revoked_at,
            handed_off_at=now(),
            created_by=actor.actor_id,
        )
        session.add(row)
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="lease.handoff",
            object_type="lease_handoff",
            object_id=row.id,
            project_id=task.project_id,
            payload={
                "task_id": task.id,
                "from_lease_id": prior.lease_id,
                "from_fencing_token": prior.fencing_token,
                "to_lease_id": lease.lease_id,
                "to_fencing_token": lease.fencing_token,
                "handoff_reason": handoff_reason,
            },
        )
        self._task_event(
            session,
            task_id=task.id,
            event_type="lease.handoff.recorded",
            actor_id=actor.actor_id,
            payload={
                "handoff_id": row.id,
                "from_lease_id": prior.lease_id,
                "to_lease_id": lease.lease_id,
                "to_fencing_token": lease.fencing_token,
            },
        )

    def _legacy_lease_gate(
        self, session: Session, lease: ExecutionLease | None
    ) -> None:
        """§5.1.4 双轨门禁：旧活跃租约不得进入新 Runtime 执行链路。"""
        if lease is None or lease.status != "active":
            return
        if lease.mandate_id is None or lease.budget_reservation_id is None:
            raise DomainError(
                "legacy_lease_upgrade_required",
                "legacy lease requires a bound Task Mandate and budget reservation",
                409,
            )

    def _active_lease_for_instance(
        self, session: Session, agent_instance_id: str
    ) -> ExecutionLease | None:
        return session.execute(
            select(ExecutionLease).where(
                ExecutionLease.agent_instance_id == agent_instance_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()

    def _active_lease_for_session(
        self, session: Session, session_id: str
    ) -> ExecutionLease | None:
        return session.execute(
            select(ExecutionLease).where(
                ExecutionLease.session_id == session_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()

    def _task_dispatch_gate(self, task: Task) -> None:
        """§4.1.1：暂停/取消态禁止获租、入队与派发。"""
        if task.cancellation_state != "none" or task.lifecycle_status in {
            "cancelling",
            "cancelled",
        }:
            raise DomainError(
                "task_cancelled_or_stopping",
                "task is cancelling or cancelled",
                409,
            )
        if task.lifecycle_status == "paused":
            raise DomainError("task_paused", "task is paused", 409)

    def _task_writeback_gate(self, task: Task) -> None:
        """§4.1.1/§4.1.1(3)：暂停与取消三态阻断旧执行结果写回。"""
        self._task_dispatch_gate(task)

    def _max_fencing_token(self, session: Session, task_id: str) -> int:
        value = session.execute(
            select(func.max(ExecutionLease.fencing_token)).where(
                ExecutionLease.task_id == task_id
            )
        ).scalar()
        return int(value or 0)

    def _hold_reservation_conservative(
        self, session: Session, reservation: BudgetReservation, *, reason: str
    ) -> None:
        """把已派发未终结的预留转为 conservative_held，避免未知用量被释放。"""
        if reservation.status != "reserved":
            return
        pool = session.get(BudgetPool, reservation.pool_id)
        envelope = session.get(TaskBudgetEnvelope, reservation.envelope_id)
        if pool is None or envelope is None:
            return
        chain = self._lock_budget_chain(session, pool, envelope)
        ts = now()
        held_calls = reservation.reserved_calls
        held_tokens = reservation.reserved_tokens
        held_cost_micros = reservation.reserved_cost_micros
        pool.active_slots_held -= reservation.reserved_slots
        pool.reserved_calls -= reservation.reserved_calls
        pool.reserved_tokens -= reservation.reserved_tokens
        pool.reserved_cost_micros -= reservation.reserved_cost_micros
        pool.conservative_held_calls += held_calls
        pool.conservative_held_tokens += held_tokens
        pool.conservative_held_cost_micros += held_cost_micros
        pool.version += 1
        pool.updated_at = ts
        for env_row in chain:
            env_row.active_slots_held -= reservation.reserved_slots
            env_row.reserved_calls -= reservation.reserved_calls
            env_row.reserved_tokens -= reservation.reserved_tokens
            env_row.reserved_cost_micros -= reservation.reserved_cost_micros
            env_row.conservative_held_calls += held_calls
            env_row.conservative_held_tokens += held_tokens
            env_row.conservative_held_cost_micros += held_cost_micros
            env_row.version += 1
            env_row.updated_at = ts
        reservation.held_calls = held_calls
        reservation.held_tokens = held_tokens
        reservation.held_cost_micros = held_cost_micros
        reservation.usage_kind = "unknown"
        reservation.status = "conservative_held"
        reservation.active_slot_held = 0
        reservation.updated_at = ts
        reservation.version += 1
        self._budget_ledger(
            session,
            event_kind="hold_unknown",
            reservation_id=reservation.id,
            project_id=reservation.project_id,
            pool_id=reservation.pool_id,
            envelope_id=reservation.envelope_id,
            actor_type="system",
            actor_id="system",
            before=None,
            after=self._budget_snapshot(pool),
            payload={"reason": reason},
        )

    def _reclaim_lease(
        self,
        session: Session,
        lease: ExecutionLease,
        *,
        status: str = "revoked",
        reason: str,
        reset_reason: str | None = None,
        audit_actor_type: str = "system",
        audit_actor_id: str = "system",
    ) -> None:
        task = session.get(Task, lease.task_id)
        attempt = session.get(ExecutionAttempt, lease.attempt_id)
        timestamp = now()
        reset_key = reason if reset_reason is None else reset_reason
        reset_task = (
            task is not None
            and reset_key in RECLAIM_TASK_RESET_REASONS
            and task.lifecycle_status == "running"
        )
        lease.status = status
        if status == "released":
            lease.released_at = timestamp
        else:
            lease.revoked_at = timestamp
            lease.revoked_reason = reason
        lease.version += 1
        if attempt is not None and attempt.status in {"pending", "running"}:
            evidence = dict(attempt.evidence or {})
            evidence.update(
                {
                    "interrupted": True,
                    "reclaim_reason": reason,
                    "reclaimed_at": timestamp,
                    "fencing_token": lease.fencing_token,
                }
            )
            attempt.status = "failed"
            attempt.finished_at = timestamp
            attempt.evidence = evidence
        if reset_task:
            task.lifecycle_status = "ready"
            task.execution_status = "pending"
            task.updated_at = timestamp
            task.version += 1
            self._task_event(
                session,
                task_id=task.id,
                event_type="lease.handoff_reclaimed",
                actor_id="system",
                payload={
                    "lease_id": lease.lease_id,
                    "attempt_id": lease.attempt_id,
                    "fencing_token": lease.fencing_token,
                    "reason": reason,
                },
            )
        if (
            task is not None
            and task.lifecycle_status == "ready"
            and reset_key in RECLAIM_TASK_RESET_REASONS
        ):
            self._requeue_after_reclaim(session, task, lease, reason)
        if status == "expired":
            self._audit(
                session,
                actor_type=audit_actor_type,
                actor_id=audit_actor_id,
                action="lease.expired",
                object_type="lease",
                object_id=lease.lease_id,
                project_id=task.project_id if task is not None else None,
                payload={"reason": "ttl"},
            )
        elif status == "released":
            self._audit(
                session,
                actor_type=audit_actor_type,
                actor_id=audit_actor_id,
                action="lease.released",
                object_type="lease",
                object_id=lease.lease_id,
                project_id=task.project_id if task is not None else None,
                payload={
                    "reason": reason,
                    "epoch": lease.epoch,
                    "fencing_token": lease.fencing_token,
                },
            )
        else:
            self._audit(
                session,
                actor_type=audit_actor_type,
                actor_id=audit_actor_id,
                action="lease.revoked",
                object_type="lease",
                object_id=lease.lease_id,
                project_id=task.project_id if task is not None else None,
                payload={"reason": reason},
            )
        self._audit(
            session,
            actor_type="system",
            actor_id="system",
            action="lease.handoff_reclaimed",
            object_type="lease",
            object_id=lease.lease_id,
            project_id=task.project_id if task is not None else None,
            payload={
                "task_id": lease.task_id,
                "attempt_id": lease.attempt_id,
                "fencing_token": lease.fencing_token,
                "reason": reason,
                "task_reset": reset_task,
            },
        )

    def _fail_daemon_agent_instances(
        self, session: Session, daemon_instance_id: str, *, stop_reason: str
    ) -> None:
        timestamp = now()
        active_agent_instances = session.execute(
            select(AgentInstance).where(
                AgentInstance.daemon_instance_id == daemon_instance_id,
                AgentInstance.lifecycle_status.notin_(
                    AGENT_INSTANCE_TERMINAL_STATUSES
                ),
            )
        ).scalars().all()
        for inst in active_agent_instances:
            active_sessions = session.execute(
                select(AgentSession).where(
                    AgentSession.agent_instance_id == inst.id,
                    AgentSession.status == "active",
                )
            ).scalars().all()
            for sess in active_sessions:
                sess.status = "aborted"
                sess.closed_at = timestamp
                sess.close_reason = stop_reason
                sess.version += 1
            inst.lifecycle_status = "failed"
            inst.stop_reason = stop_reason
            inst.current_session_id = None
            inst.ended_at = timestamp
            inst.updated_at = timestamp
            inst.version += 1
            self._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="agent.instance.failed",
                object_type="agent_instance",
                object_id=inst.id,
                project_id=inst.project_id,
                payload={
                    "daemon_instance_id": daemon_instance_id,
                    "stop_reason": stop_reason,
                },
            )

    def _revoke_active_leases(
        self, session: Session, *, task_id: str | None = None,
        instance_id: str | None = None, reason: str,
    ) -> None:
        query = select(ExecutionLease).where(ExecutionLease.status == "active")
        if task_id is not None:
            query = query.where(ExecutionLease.task_id == task_id)
        if instance_id is not None:
            query = query.where(ExecutionLease.worker_instance_id == instance_id)
        leases = session.execute(query).scalars().all()
        for lease in leases:
            self._reclaim_lease(session, lease, reason=reason)

    def sweep_state(self) -> None:
        with self.database.session() as session, session.begin():
            self._sweep(session)

    def _sweep(self, session: Session) -> None:
        current = datetime.now(timezone.utc)
        instances = session.execute(
            select(WorkerInstance).where(
                WorkerInstance.status.in_(["starting", "online", "paused", "resource_exceeded"])
            )
        ).scalars().all()
        for instance in instances:
            last = self._parse_time(instance.last_heartbeat_at or instance.started_at)
            if last is not None and (current - last).total_seconds() > self.offline_seconds:
                instance.status = "offline"
                instance.stopped_at = now()
                instance.version += 1
                worker = session.get(Worker, instance.worker_id)
                if worker is not None:
                    remaining = session.execute(
                        select(WorkerInstance.instance_id).where(
                            WorkerInstance.worker_id == instance.worker_id,
                            WorkerInstance.instance_id != instance.instance_id,
                            WorkerInstance.status.in_(
                                ["starting", "online", "paused", "resource_exceeded"]
                            ),
                        )
                    ).first()
                    if remaining is None:
                        worker.status = "offline"
                        worker.version += 1
                self._audit(
                    session,
                    actor_type="system",
                    actor_id="system",
                    action="worker.instance.offline",
                    object_type="worker_instance",
                    object_id=instance.instance_id,
                    payload={
                        "reason": "heartbeat_timeout",
                        "last_heartbeat_at": instance.last_heartbeat_at,
                    },
                )
                self._revoke_active_leases(
                    session, instance_id=instance.instance_id, reason="worker_offline"
                )
                self._fail_daemon_agent_instances(
                    session, instance.instance_id, stop_reason="node_offline"
                )
        leases = session.execute(
            select(ExecutionLease).where(ExecutionLease.status == "active")
        ).scalars().all()
        for lease in leases:
            expires = self._parse_time(lease.expires_at)
            if expires is not None and expires <= current:
                self._reclaim_lease(session, lease, status="expired", reason="lease_expired")

    def _sweep_committed(self) -> None:
        with self.database.session() as session, session.begin():
            self._sweep(session)

    def _record_rejection(
        self,
        actor: ActorContext,
        action: str,
        object_type: str,
        object_id: str,
        code: str,
        project_id: str | None = None,
    ) -> None:
        with self.database.session(allow_reentrant=True) as session, session.begin():
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action=f"{action}.rejected",
                object_type=object_type,
                object_id=object_id,
                project_id=project_id,
                payload={"code": code},
            )

    def _current_instance_id(self, session: Session, worker_id: str) -> str | None:
        rows = session.execute(
            select(WorkerInstance).where(WorkerInstance.worker_id == worker_id)
        ).scalars().all()
        if not rows:
            return None
        current = max(rows, key=lambda item: (item.started_at or "", item.instance_id))
        return current.instance_id

    def _assert_not_superseded(self, session: Session, instance: WorkerInstance) -> None:
        current_id = self._current_instance_id(session, instance.worker_id)
        if current_id is not None and current_id != instance.instance_id:
            raise DomainError(
                "instance_superseded",
                "worker instance was replaced by a newer boot",
                409,
            )

    def _check_execution_owner(
        self, session: Session, actor: ActorContext, worker: Worker, project_id: str | None
    ) -> None:
        if worker.owner_actor_id and worker.owner_actor_id == actor.actor_id:
            if actor.actor_type == WORKER:
                return
        self._deny(
            actor, "execution.owner", project_id, "execution facts require lease-owning worker"
        )

    def create_worker(
        self,
        actor: ActorContext,
        *,
        name: str,
        capabilities: list[str],
        resource_limits: dict,
        owner_actor_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        owner = owner_actor_id
        if actor.actor_type == WORKER and owner is None:
            owner = actor.actor_id
        if isinstance(resource_limits, dict) and "memory_mb" in resource_limits:
            resource_limits = dict(resource_limits)
            resource_limits.setdefault("cpu_percent", 100)
        try:
            normalized_limits = self._validate_limits(
                resource_limits, require_complete=True
            )
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.resource_limit", "worker", "pending", exc.code
            )
            raise
        payload = {
            "name": name,
            "capabilities": capabilities,
            "resource_limits": normalized_limits,
            "owner_actor_id": owner,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "worker.create")
            if owner is not None:
                owner_row = self._require(session, AgentIdentity, owner, "owner actor")
                if owner_row.actor_type != WORKER:
                    raise DomainError("invalid_worker_owner", "owner must be worker_service", 422)

            def action():
                worker = Worker(
                    id=new_id("WRK"),
                    name=name,
                    status="offline",
                    capabilities=capabilities,
                    resource_limits=normalized_limits,
                    owner_actor_id=owner,
                    registered_at=now(),
                    last_seen_at=None,
                    version=1,
                )
                session.add(worker)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="worker.registered",
                    object_type="worker",
                    object_id=worker.id,
                    payload={"name": name},
                )
                return {"worker": _worker(worker)}
            return self._idempotent(session, "worker.create", idempotency_key, payload, action)

    def list_workers(self, actor: ActorContext, project_id: str | None = None) -> list[dict]:
        with self.database.session() as session:
            if actor.actor_type == SUPREME:
                rows = session.execute(
                    select(Worker).order_by(Worker.registered_at)
                ).scalars().all()
            elif project_id is not None:
                self._authorize(session, actor, "worker.discover", project_id)
                worker_ids = session.execute(
                    select(ExecutionLease.worker_id)
                    .join(Task, Task.id == ExecutionLease.task_id)
                    .where(Task.project_id == project_id)
                    .distinct()
                ).scalars().all()
                rows = session.execute(
                    select(Worker)
                    .where(Worker.id.in_(worker_ids))
                    .order_by(Worker.registered_at)
                ).scalars().all()
            else:
                self._authorize(session, actor, "worker.list")
                if actor.actor_type == WORKER:
                    rows = session.execute(
                        select(Worker)
                        .where(Worker.owner_actor_id == actor.actor_id)
                        .order_by(Worker.registered_at)
                    ).scalars().all()
                else:
                    rows = session.execute(
                        select(Worker).order_by(Worker.registered_at)
                    ).scalars().all()
            return [_worker(row) for row in rows]

    def get_worker(
        self, actor: ActorContext, worker_id: str, project_id: str | None = None
    ) -> dict:
        with self.database.session() as session:
            worker = self._require(session, Worker, worker_id, "worker")
            self._check_worker_visible(session, actor, worker, project_id)
            return _worker(worker)

    def heartbeat(
        self,
        actor: ActorContext,
        worker_id: str,
        *,
        status: str,
        metrics: dict,
        idempotency_key: str | None,
    ) -> dict:
        raise DomainError(
            "worker_heartbeat_deprecated",
            "worker-level heartbeats are closed; use /worker-instances/{id}/heartbeats",
            409,
        )

    def list_heartbeats(self, actor: ActorContext, worker_id: str) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "worker.read")
            self._require(session, Worker, worker_id, "worker")
            rows = session.execute(
                select(WorkerHeartbeat)
                .where(WorkerHeartbeat.worker_id == worker_id)
                .order_by(WorkerHeartbeat.beat_at, WorkerHeartbeat.id)
            ).scalars().all()
            return [_heartbeat(row) for row in rows]

    def register_worker_instance(
        self,
        actor: ActorContext,
        worker_id: str,
        *,
        boot_id: str,
        capabilities: list[str],
        resource_limits: dict,
        idempotency_key: str | None,
    ) -> dict:
        try:
            normalized_limits = self._validate_limits(resource_limits)
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.instance.resource_limit", "worker", worker_id, exc.code
            )
            raise
        payload = {
            "worker_id": worker_id,
            "boot_id": boot_id,
            "capabilities": capabilities,
            "resource_limits": normalized_limits,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            worker = self._require(session, Worker, worker_id, "worker")
            self._authorize(session, actor, "worker.instance.create")
            self._check_worker_owner(session, actor, worker)

            def action():
                existing = session.execute(
                    select(WorkerInstance).where(
                        WorkerInstance.worker_id == worker_id,
                        WorkerInstance.boot_id == boot_id,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return {"instance": _instance(existing)}

                session.execute(
                    update(Worker)
                    .where(Worker.id == worker_id)
                    .values(version=Worker.version)
                )
                active_instances = session.execute(
                    select(WorkerInstance)
                    .where(
                        WorkerInstance.worker_id == worker_id,
                        WorkerInstance.status.in_(
                            ["starting", "online", "paused", "resource_exceeded"]
                        ),
                    )
                    .order_by(WorkerInstance.started_at)
                ).scalars().all()
                effective = self._effective_limits(worker.resource_limits, normalized_limits)
                worker_slots = self._normalize_limits(worker.resource_limits).get("slots")
                new_slots = int(effective.get("slots", 1))
                if worker_slots is not None and new_slots > worker_slots:
                    raise DomainError(
                        "resource_slot_exceeded",
                        "instance slots exceed the worker hard limit",
                        409,
                    )
                for old in active_instances:
                    old.status = "offline"
                    old.stopped_at = now()
                    old.version += 1
                    self._revoke_active_leases(
                        session, instance_id=old.instance_id, reason="new_boot"
                    )
                    self._fail_daemon_agent_instances(
                        session, old.instance_id, stop_reason="daemon_new_boot"
                    )
                    self._audit(
                        session,
                        actor_type="system",
                        actor_id="system",
                        action="worker.instance.offline",
                        object_type="worker_instance",
                        object_id=old.instance_id,
                        payload={"reason": "new_boot", "boot_id": boot_id},
                    )
                instance = WorkerInstance(
                    instance_id=new_id("INS"),
                    worker_id=worker_id,
                    boot_id=boot_id,
                    status="online",
                    capabilities=capabilities,
                    resource_limits=effective,
                    last_metrics={},
                    started_at=now(),
                    last_heartbeat_at=now(),
                    stopped_at=None,
                    version=1,
                )
                session.add(instance)
                worker.status = "online"
                worker.last_seen_at = now()
                worker.version += 1
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="worker.instance.registered",
                    object_type="worker_instance",
                    object_id=instance.instance_id,
                    payload={
                        "worker_id": worker_id,
                        "boot_id": boot_id,
                        "effective_limits": effective,
                    },
                )
                session.flush()
                return {"instance": _instance(instance)}
            return self._idempotent(
                session, f"worker.instance:{worker_id}", idempotency_key, payload, action
            )

    def list_worker_instances(
        self, actor: ActorContext, worker_id: str, project_id: str | None = None
    ) -> list[dict]:
        with self.database.session() as session, session.begin():
            worker = self._require(session, Worker, worker_id, "worker")
            if actor.actor_type == SUPREME or actor.actor_type == WORKER:
                self._authorize(session, actor, "worker.instance.read")
                self._check_worker_owner(session, actor, worker)
            else:
                self._check_worker_visible(session, actor, worker, project_id)
            self._sweep(session)
            rows = session.execute(
                select(WorkerInstance)
                .where(WorkerInstance.worker_id == worker_id)
                .order_by(WorkerInstance.started_at)
            ).scalars().all()
            return [_instance(row) for row in rows]

    def get_worker_instance(
        self, actor: ActorContext, instance_id: str, project_id: str | None = None
    ) -> dict:
        with self.database.session() as session, session.begin():
            instance = self._require(session, WorkerInstance, instance_id, "worker instance")
            worker = self._require(session, Worker, instance.worker_id, "worker")
            if actor.actor_type == SUPREME or actor.actor_type == WORKER:
                self._authorize(session, actor, "worker.instance.read")
                self._check_worker_owner(session, actor, worker)
            else:
                self._check_worker_visible(session, actor, worker, project_id)
            self._sweep(session)
            return _instance(instance)

    def heartbeat_instance(
        self,
        actor: ActorContext,
        instance_id: str,
        *,
        status: str,
        metrics: dict,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "instance_id": instance_id,
            "status": status,
            "metrics": metrics,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                instance = self._require(session, WorkerInstance, instance_id, "worker instance")
                worker = self._require(session, Worker, instance.worker_id, "worker")
                self._authorize(session, actor, "worker.instance.heartbeat")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if instance.status in {"revoked", "offline"}:
                        has_bound_agents = (
                            session.execute(
                                select(AgentInstance.id)
                                .where(AgentInstance.daemon_instance_id == instance_id)
                                .limit(1)
                            ).first()
                            is not None
                        )
                        if has_bound_agents:
                            self._assert_not_superseded(session, instance)
                        raise DomainError("worker_offline", "worker instance is offline or revoked")
                    if instance.status == "paused":
                        raise DomainError("worker_paused", "worker instance is paused")
                    if instance.status == "resource_exceeded":
                        raise DomainError(
                            "resource_exceeded", "worker instance exceeded hard limits; resume required"
                        )
                    self._assert_not_superseded(session, instance)
                    limits = self._effective_limits(worker.resource_limits, instance.resource_limits)
                    violations = self._limit_violations(metrics, limits)
                    target = "resource_exceeded" if violations else status
                    expected_version = instance.version
                    expected_status = instance.status
                    beat = WorkerHeartbeat(
                        id=new_id("HBT"),
                        worker_id=worker.id,
                        instance_id=instance_id,
                        status=target,
                        metrics=metrics,
                        beat_at=now(),
                        idempotency_key=idempotency_key or "",
                        created_at=now(),
                    )
                    session.add(beat)
                    result = session.execute(
                        update(WorkerInstance)
                        .where(
                            WorkerInstance.instance_id == instance_id,
                            WorkerInstance.version == expected_version,
                            WorkerInstance.status == expected_status,
                        )
                        .values(
                            status=target,
                            last_metrics=metrics,
                            last_heartbeat_at=beat.beat_at,
                            version=expected_version + 1,
                        )
                    )
                    if result.rowcount != 1:
                        raise DomainError(
                            "instance_state_conflict",
                            "instance state changed before heartbeat write",
                            409,
                        )
                    session.refresh(instance)
                    worker.status = "paused" if violations else "online"
                    worker.last_seen_at = beat.beat_at
                    worker.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="worker.instance.heartbeat",
                        object_type="worker_instance",
                        object_id=instance_id,
                        payload={"status": target, "violations": violations},
                    )
                    if violations:
                        self._revoke_active_leases(
                            session, instance_id=instance_id, reason="resource_exceeded"
                        )
                    session.flush()
                    return {
                        "worker": _worker(worker),
                        "instance": _instance(instance),
                        "heartbeat": _heartbeat(beat),
                    }
                return self._idempotent(
                    session, f"worker.instance.heartbeat:{instance_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.instance.heartbeat", "worker_instance", instance_id, exc.code
            )
            raise

    def _set_instance_status(
        self,
        actor: ActorContext,
        instance_id: str,
        target: str,
        *,
        idempotency_key: str | None,
    ) -> dict:
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                instance = self._require(session, WorkerInstance, instance_id, "worker instance")
                worker = self._require(session, Worker, instance.worker_id, "worker")
                self._authorize(session, actor, "worker.instance.pause")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if target == "online" and instance.status not in {
                        "paused", "resource_exceeded", "offline"
                    }:
                        raise DomainError("invalid_instance_transition", "cannot resume this instance")
                    if target == "online":
                        self._assert_not_superseded(session, instance)
                    expected_version = instance.version
                    expected_status = instance.status
                    timestamp = now()
                    result = session.execute(
                        update(WorkerInstance)
                        .where(
                            WorkerInstance.instance_id == instance_id,
                            WorkerInstance.version == expected_version,
                            WorkerInstance.status == expected_status,
                        )
                        .values(
                            status=target,
                            stopped_at=(
                                timestamp
                                if target == "offline"
                                else None if target == "online" else instance.stopped_at
                            ),
                            last_heartbeat_at=(
                                timestamp if target == "online" else instance.last_heartbeat_at
                            ),
                            version=expected_version + 1,
                        )
                    )
                    if result.rowcount != 1:
                        raise DomainError(
                            "instance_state_conflict",
                            "instance state changed before status write",
                            409,
                        )
                    session.refresh(instance)
                    worker.status = target
                    worker.version += 1
                    if target in {"paused", "offline"}:
                        self._revoke_active_leases(
                            session, instance_id=instance_id, reason=f"worker_{target}"
                        )
                        if target == "offline":
                            self._fail_daemon_agent_instances(
                                session, instance_id, stop_reason="node_offline"
                            )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action=f"worker.instance.{target}",
                        object_type="worker_instance",
                        object_id=instance_id,
                        payload={"status": target},
                    )
                    session.flush()
                    return {"worker": _worker(worker), "instance": _instance(instance)}

                return self._idempotent(
                    session,
                    f"worker.instance.status:{instance_id}",
                    idempotency_key,
                    {"target": target},
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.instance.status", "worker_instance", instance_id, exc.code
            )
            raise

    def pause_worker_instance(self, actor: ActorContext, instance_id: str, *, idempotency_key: str | None):
        return self._set_instance_status(actor, instance_id, "paused", idempotency_key=idempotency_key)

    def resume_worker_instance(self, actor: ActorContext, instance_id: str, *, idempotency_key: str | None):
        return self._set_instance_status(actor, instance_id, "online", idempotency_key=idempotency_key)

    def offline_worker_instance(self, actor: ActorContext, instance_id: str, *, idempotency_key: str | None):
        return self._set_instance_status(actor, instance_id, "offline", idempotency_key=idempotency_key)

    def _active_lease(
        self, session: Session, lease_id: str, epoch: int
    ) -> ExecutionLease:
        lease = self._require(session, ExecutionLease, lease_id, "lease")
        if lease.epoch != epoch:
            raise DomainError("stale_epoch", "lease epoch is stale")
        if lease.status == "revoked":
            raise DomainError("lease_revoked", "lease has been revoked")
        if lease.status != "active":
            raise DomainError("lease_expired", "lease is not active")
        expires = self._parse_time(lease.expires_at)
        if expires is not None and expires <= datetime.now(timezone.utc):
            raise DomainError("lease_expired", "lease has expired")
        return lease

    def acquire_lease(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        worker_id: str,
        worker_instance_id: str,
        revision_id: str,
        ttl_seconds: int | None,
        idempotency_key: str | None,
        agent_instance_id: str | None = None,
        session_id: str | None = None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "worker_id": worker_id,
            "worker_instance_id": worker_instance_id,
            "revision_id": revision_id,
            "ttl_seconds": ttl_seconds,
            "actor_id": actor.actor_id,
        }
        if agent_instance_id is not None:
            payload["agent_instance_id"] = agent_instance_id
        if session_id is not None:
            payload["session_id"] = session_id
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "lease.acquire", task_probe.project_id)
                session.execute(
                    update(Task)
                    .where(Task.id == task_id)
                    .values(updated_at=Task.updated_at)
                )

                def action():
                    return self._acquire_lease_locked(
                        session,
                        actor,
                        task_id,
                        worker_id=worker_id,
                        worker_instance_id=worker_instance_id,
                        revision_id=revision_id,
                        ttl_seconds=ttl_seconds,
                        idempotency_key=idempotency_key,
                        agent_instance_id=agent_instance_id,
                        session_id=session_id,
                    )
                return self._idempotent(
                    session, f"lease.acquire:{task_id}", idempotency_key, payload, action
                )
        except IntegrityError as exc:
            raise DomainError("lease_conflict", "concurrent lease acquisition") from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError("lease_conflict", "concurrent lease acquisition") from exc
            raise
        except DomainError as exc:
            self._record_rejection(actor, "lease.acquire", "task", task_id, exc.code)
            raise

    def _acquire_lease_locked(
        self,
        session: Session,
        actor: ActorContext,
        task_id: str,
        *,
        worker_id: str,
        worker_instance_id: str,
        revision_id: str,
        ttl_seconds: int | None,
        idempotency_key: str | None,
        agent_instance_id: str | None = None,
        session_id: str | None = None,
        mandate_id: str | None = None,
        budget_reservation_id: str | None = None,
    ) -> dict:
        task = self._require(session, Task, task_id, "task")
        self._task_dispatch_gate(task)
        revision = self._require(session, TaskRevision, revision_id, "revision")
        worker = self._require(session, Worker, worker_id, "worker")
        instance = self._require(session, WorkerInstance, worker_instance_id, "worker instance")
        self._check_worker_owner(session, actor, worker)
        if agent_instance_id is not None:
            agent_inst = self._require_agent_instance(session, agent_instance_id)
            if (
                agent_inst.project_id != task.project_id
                or agent_inst.node_id != worker.id
                or agent_inst.daemon_instance_id != instance.instance_id
            ):
                raise DomainError(
                    "invalid_daemon_binding",
                    "agent_instance_id does not match project, node_id, or daemon_instance_id",
                    422,
                )
        else:
            agent_inst = None
            if session_id is not None:
                raise DomainError(
                    "invalid_daemon_binding",
                    "session_id requires a valid agent_instance_id",
                    422,
                )
        if instance.worker_id != worker.id or instance.status != "online":
            if agent_inst is not None:
                self._assert_not_superseded(session, instance)
            raise DomainError("worker_offline", "worker instance is not online")
        self._assert_not_superseded(session, instance)
        if revision.task_id != task_id or revision_id != task.current_revision_id:
            raise DomainError("revision_mismatch", "lease must target current revision")
        if task.lifecycle_status not in {"ready", "running"}:
            raise DomainError("invalid_lease", "task is not ready for a lease")
        active = session.execute(
            select(ExecutionLease).where(
                ExecutionLease.task_id == task_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()
        if active is not None:
            raise DomainError("lease_conflict", "task already has an active lease")
        resolved_session_id = None
        if agent_inst is None:
            active_instance = session.execute(
                select(ExecutionLease).where(
                    ExecutionLease.worker_instance_id == worker_instance_id,
                    ExecutionLease.status == "active",
                    ExecutionLease.agent_instance_id.is_(None),
                )
            ).scalar_one_or_none()
            if active_instance is not None:
                raise DomainError("lease_conflict", "instance already has an active lease")
        else:
            if (
                agent_inst.lifecycle_status in AGENT_INSTANCE_TERMINAL_STATUSES
                or agent_inst.lifecycle_status == "paused"
            ):
                raise DomainError(
                    "agent_instance_not_active",
                    "agent instance is not in an active state",
                    409,
                )
            if (
                agent_inst.bound_task_id is not None
                and agent_inst.bound_task_id != task_id
            ):
                raise DomainError(
                    "lease_conflict", "agent instance is bound to another task", 409
                )
            active_agent_lease = session.execute(
                select(ExecutionLease).where(
                    ExecutionLease.agent_instance_id == agent_inst.id,
                    ExecutionLease.status == "active",
                )
            ).scalar_one_or_none()
            if active_agent_lease is not None:
                raise DomainError(
                    "lease_conflict", "agent instance already has an active lease"
                )
            resolved_session_id = (
                session_id if session_id is not None else agent_inst.current_session_id
            )
            if resolved_session_id is not None:
                sess = session.get(AgentSession, resolved_session_id)
                if sess is None:
                    raise DomainError(
                        "not_found", f"agent session not found: {resolved_session_id}", 404
                    )
                if sess.agent_instance_id != agent_inst.id:
                    raise DomainError(
                        "invalid_daemon_binding",
                        "session does not belong to agent_instance_id",
                        422,
                    )
                if sess.status != "active" or (
                    agent_inst.current_session_id is not None
                    and sess.id != agent_inst.current_session_id
                ):
                    raise DomainError(
                        "stale_session",
                        "session is not the current active session",
                        409,
                    )
        limits = self._effective_limits(worker.resource_limits, instance.resource_limits)
        if set(RESOURCE_LIMIT_UNITS) - set(limits):
            raise DomainError("resource_exceeded", "worker resource configuration is incomplete")
        occupied = session.execute(
            select(func.count()).select_from(ExecutionLease).where(
                ExecutionLease.worker_id == worker_id,
                ExecutionLease.status == "active",
            )
        ).scalar_one()
        if limits["slots"] < 1 or occupied >= limits["slots"]:
            raise DomainError("resource_slot_exceeded", "no authorized execution slot available")
        if self._limit_violations(instance.last_metrics, limits):
            raise DomainError("resource_exceeded", "latest host metrics do not permit admission")
        epoch = session.execute(
            select(func.max(ExecutionLease.epoch)).where(
                ExecutionLease.task_id == task_id
            )
        ).scalar() or 0
        epoch += 1
        attempt_no = session.execute(
            select(func.max(ExecutionAttempt.attempt_no)).where(
                ExecutionAttempt.task_id == task_id
            )
        ).scalar() or 0
        attempt_id = new_id("ATT")
        lease_id = new_id("LSE")
        attempt = ExecutionAttempt(
            id=attempt_id,
            task_id=task_id,
            revision_id=revision_id,
            worker_id=worker_id,
            agent_id=actor.actor_id,
            lease_id=lease_id,
            worker_instance_id=worker_instance_id,
            agent_instance_id=agent_inst.id if agent_inst is not None else None,
            session_id=resolved_session_id,
            lease_epoch=epoch,
            fencing_token=epoch,
            status="pending",
            attempt_no=attempt_no + 1,
            started_at=None,
            finished_at=None,
            evidence={},
            idempotency_key=idempotency_key or "",
            created_at=now(),
        )
        session.add(attempt)
        session.flush()
        ttl = int(ttl_seconds or self.lease_ttl_seconds)
        expires = datetime.now(timezone.utc) + timedelta(seconds=ttl)
        lease = ExecutionLease(
            lease_id=lease_id,
            task_id=task_id,
            revision_id=revision_id,
            attempt_id=attempt_id,
            worker_id=worker_id,
            worker_instance_id=worker_instance_id,
            agent_instance_id=agent_inst.id if agent_inst is not None else None,
            session_id=resolved_session_id,
            mandate_id=mandate_id,
            budget_reservation_id=budget_reservation_id,
            epoch=epoch,
            fencing_token=epoch,
            status="active",
            acquired_at=now(),
            renewed_at=None,
            expires_at=expires.isoformat(),
            released_at=None,
            revoked_at=None,
            revoked_reason=None,
            created_by=actor.actor_id,
            version=1,
        )
        session.add(lease)
        if agent_inst is not None:
            ts = now()
            if agent_inst.bound_task_id is None:
                agent_inst.bound_task_id = task_id
            agent_inst.lifecycle_status = "running"
            agent_inst.started_at = agent_inst.started_at or ts
            agent_inst.last_active_at = ts
            agent_inst.updated_at = ts
            agent_inst.version += 1
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="lease.acquired",
            object_type="lease",
            object_id=lease_id,
            project_id=task.project_id,
            payload={
                "task_id": task_id,
                "epoch": epoch,
                "fencing_token": epoch,
                "instance_id": worker_instance_id,
                **(
                    {"agent_instance_id": agent_inst.id}
                    if agent_inst is not None
                    else {}
                ),
            },
        )
        session.flush()
        self._record_handoff(session, task, actor, lease)
        return {"attempt": _attempt(attempt), "lease": _lease(lease)}

    def renew_lease(
        self,
        actor: ActorContext,
        lease_id: str,
        *,
        epoch: int,
        ttl_seconds: int | None,
        idempotency_key: str | None,
        fencing_token: int | None = None,
    ) -> dict:
        payload = {"lease_id": lease_id, "epoch": epoch, "fencing_token": fencing_token, "ttl_seconds": ttl_seconds, "actor_id": actor.actor_id}
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                lease = self._require(session, ExecutionLease, lease_id, "lease")
                worker = self._require(session, Worker, lease.worker_id, "worker")
                self._authorize(session, actor, "lease.renew")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if fencing_token is not None and fencing_token != epoch:
                        raise DomainError("validation_error", "fencing_token must equal epoch", 422)
                    current = self._active_lease(session, lease_id, epoch)
                    instance = self._require(
                        session, WorkerInstance, current.worker_instance_id, "worker instance"
                    )
                    if instance.status != "online":
                        raise DomainError("worker_offline", "lease instance is not online")
                    self._assert_not_superseded(session, instance)
                    ttl = int(ttl_seconds or self.lease_ttl_seconds)
                    current.expires_at = (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()
                    current.renewed_at = now()
                    current.version += 1
                    self._audit(
                        session, actor_type=actor.actor_type, actor_id=actor.actor_id,
                        action="lease.renewed", object_type="lease", object_id=lease_id,
                        payload={"epoch": epoch, "expires_at": current.expires_at},
                    )
                    session.flush()
                    return {"lease": _lease(current)}
                return self._idempotent(session, f"lease.renew:{lease_id}", idempotency_key, payload, action)
        except DomainError as exc:
            self._record_rejection(actor, "lease.renew", "lease", lease_id, exc.code)
            raise

    def release_lease(
        self, actor: ActorContext, lease_id: str, *, epoch: int, idempotency_key: str | None,
        fencing_token: int | None = None,
    ) -> dict:
        payload = {"lease_id": lease_id, "epoch": epoch, "fencing_token": fencing_token, "actor_id": actor.actor_id}
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                lease = self._require(session, ExecutionLease, lease_id, "lease")
                worker = self._require(session, Worker, lease.worker_id, "worker")
                self._authorize(session, actor, "lease.release")
                self._check_worker_owner(session, actor, worker)

                def action():
                    if fencing_token is not None and fencing_token != epoch:
                        raise DomainError("validation_error", "fencing_token must equal epoch", 422)
                    current = self._active_lease(session, lease_id, epoch)
                    instance = self._require(
                        session, WorkerInstance, current.worker_instance_id, "worker instance"
                    )
                    if instance.status != "online":
                        raise DomainError("worker_offline", "lease instance is not online")
                    self._assert_not_superseded(session, instance)
                    self._reclaim_lease(
                        session,
                        current,
                        status="released",
                        reason="voluntary_release",
                        audit_actor_type=actor.actor_type,
                        audit_actor_id=actor.actor_id,
                    )
                    session.flush()
                    return {"lease": _lease(current)}
                return self._idempotent(session, f"lease.release:{lease_id}", idempotency_key, payload, action)
        except DomainError as exc:
            self._record_rejection(actor, "lease.release", "lease", lease_id, exc.code)
            raise

    def revoke_lease(
        self, actor: ActorContext, lease_id: str, *, reason: str, idempotency_key: str | None
    ) -> dict:
        payload = {"lease_id": lease_id, "reason": reason, "actor_id": actor.actor_id}
        with self.database.session() as session, session.begin():
            lease = self._require(session, ExecutionLease, lease_id, "lease")
            task = self._require(session, Task, lease.task_id, "task")
            self._authorize(session, actor, "lease.revoke", task.project_id)
            def action():
                if lease.status == "active":
                    self._reclaim_lease(
                        session,
                        lease,
                        reason=reason,
                        reset_reason="manual_revoke",
                        audit_actor_type=actor.actor_type,
                        audit_actor_id=actor.actor_id,
                    )
                else:
                    lease.status = "revoked"
                    lease.revoked_at = now()
                    lease.revoked_reason = reason
                    lease.version += 1
                    self._audit(
                        session, actor_type=actor.actor_type, actor_id=actor.actor_id,
                        action="lease.revoked", object_type="lease", object_id=lease_id,
                        project_id=task.project_id, payload={"reason": reason},
                    )
                session.flush()
                return {"lease": _lease(lease)}
            return self._idempotent(session, f"lease.revoke:{lease_id}", idempotency_key, payload, action)

    def get_lease(self, actor: ActorContext, lease_id: str) -> dict:
        with self.database.session() as session:
            lease = self._require(session, ExecutionLease, lease_id, "lease")
            task = self._require(session, Task, lease.task_id, "task")
            self._authorize(session, actor, "lease.read", task.project_id)
            return _lease(lease)

    def list_lease_handoffs(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "lease.handoff.read", task.project_id)
            rows = session.execute(
                select(LeaseHandoff)
                .where(LeaseHandoff.task_id == task_id)
                .order_by(LeaseHandoff.handed_off_at, LeaseHandoff.id)
            ).scalars().all()
            return {"items": [_handoff(row) for row in rows]}

    def get_lease_handoff(self, actor: ActorContext, handoff_id: str) -> dict:
        with self.database.session() as session:
            row = session.get(LeaseHandoff, handoff_id)
            if row is None:
                raise DomainError("not_found", "lease handoff not found", 404)
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == row.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    raise DomainError("not_found", "lease handoff not found", 404)
            return _handoff(row)

    def execution_handoff_state(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "lease.handoff.read", task.project_id)
            active = session.execute(
                select(ExecutionLease).where(
                    ExecutionLease.task_id == task_id,
                    ExecutionLease.status == "active",
                )
            ).scalar_one_or_none()
            latest = session.execute(
                select(ExecutionLease)
                .where(ExecutionLease.task_id == task_id)
                .order_by(ExecutionLease.epoch.desc())
            ).scalars().first()
            last_reclaimed = session.execute(
                select(ExecutionLease)
                .where(
                    ExecutionLease.task_id == task_id,
                    ExecutionLease.status.in_(["revoked", "expired"]),
                )
                .order_by(ExecutionLease.revoked_at.desc(), ExecutionLease.epoch.desc())
            ).scalars().first()
            last_handoff = session.execute(
                select(LeaseHandoff)
                .where(LeaseHandoff.task_id == task_id)
                .order_by(LeaseHandoff.handed_off_at.desc(), LeaseHandoff.id.desc())
            ).scalars().first()
            admission = session.execute(
                select(AdmissionDecision)
                .where(
                    AdmissionDecision.task_id == task_id,
                    AdmissionDecision.revision_id == task.current_revision_id,
                    AdmissionDecision.decision == "admitted",
                )
                .order_by(AdmissionDecision.created_at.desc())
            ).scalars().first()
            subprd = session.execute(
                select(SubPrdAdmission).where(
                    SubPrdAdmission.task_id == task_id,
                    SubPrdAdmission.revision_id == task.current_revision_id,
                )
            ).scalars().first()
            relay_ready = (
                active is None
                and task.lifecycle_status in {"ready", "running"}
                and admission is not None
                and subprd is not None
            )
            if active is not None:
                waiting_reason = "active_lease"
            elif task.lifecycle_status == "blocked":
                waiting_reason = "blocked"
            elif task.lifecycle_status not in {"ready", "running"}:
                waiting_reason = "lifecycle_not_ready"
            elif not relay_ready:
                waiting_reason = "admission_missing"
            else:
                waiting_reason = None
            return {
                "task_id": task.id,
                "project_id": task.project_id,
                "revision_id": task.current_revision_id,
                "revision_no": task.current_revision_no,
                "lifecycle_status": task.lifecycle_status,
                "execution_status": task.execution_status,
                "waiting_reason": waiting_reason,
                "relay_ready": relay_ready,
                "active_lease_id": active.lease_id if active is not None else None,
                "latest_fencing_token": latest.fencing_token if latest is not None else None,
                "last_recovered_lease_id": (
                    last_reclaimed.lease_id if last_reclaimed is not None else None
                ),
                "last_handoff_id": last_handoff.id if last_handoff is not None else None,
            }

    @staticmethod
    def _queue_entry(row: WorkerPoolQueue) -> dict:
        return {
            "entry_id": row.id,
            "project_id": row.project_id,
            "task_id": row.task_id,
            "revision_id": row.revision_id,
            "revision_no": row.revision_no,
            "priority": row.priority,
            "status": row.status,
            "enqueued_at": row.enqueued_at,
            "claimed_lease_id": row.claimed_lease_id,
            "claimed_by_worker_id": row.claimed_by_worker_id,
            "cancel_reason": row.cancel_reason,
            "requeue_count": row.requeue_count,
            "last_requeue_reason": row.last_requeue_reason,
            "last_requeue_at": row.last_requeue_at,
            "created_by": row.created_by,
        }

    def _instance_fresh(self, instance: WorkerInstance) -> bool:
        parsed = self._parse_time(instance.last_heartbeat_at)
        if parsed is None:
            return False
        elapsed = (datetime.now(timezone.utc) - parsed).total_seconds()
        return elapsed <= getattr(self, "offline_seconds", 15.0)

    def enqueue_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        priority: str | None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "priority": priority,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "worker.queue.manage", task.project_id)

                def action():
                    refreshed = self._require(session, Task, task_id, "task")
                    self._task_dispatch_gate(refreshed)
                    if expected_revision_no != refreshed.current_revision_no:
                        raise DomainError("stale_revision", "expected revision is stale")
                    if (
                        refreshed.lifecycle_status != "ready"
                        or refreshed.execution_status != "pending"
                    ):
                        raise DomainError("task_not_queueable", "task is not queueable")
                    active = session.execute(
                        select(ExecutionLease).where(
                            ExecutionLease.task_id == task_id,
                            ExecutionLease.status == "active",
                        )
                    ).scalar_one_or_none()
                    if active is not None:
                        raise DomainError("active_lease_exists", "task already has an active lease")
                    admission = session.execute(
                        select(AdmissionDecision).where(
                            AdmissionDecision.task_id == task_id,
                            AdmissionDecision.revision_id == refreshed.current_revision_id,
                            AdmissionDecision.decision == "admitted",
                        )
                    ).scalars().first()
                    subprd = session.execute(
                        select(SubPrdAdmission).where(
                            SubPrdAdmission.task_id == task_id,
                            SubPrdAdmission.revision_id == refreshed.current_revision_id,
                        )
                    ).scalars().first()
                    if admission is None or subprd is None:
                        raise DomainError("dispatch_not_ready", "admission or sub-PRD is not ready")
                    chosen = priority or refreshed.priority
                    if chosen not in QUEUE_PRIORITIES:
                        raise DomainError("invalid_queue_priority", "priority must be P0-P3", 422)
                    band = LEGACY_TO_PRIORITY_BAND.get(chosen, refreshed.priority_band)
                    duplicate = session.execute(
                        select(WorkerPoolQueue).where(
                            WorkerPoolQueue.task_id == task_id,
                            WorkerPoolQueue.status == "queued",
                        )
                    ).scalar_one_or_none()
                    if duplicate is not None:
                        raise DomainError("duplicate_queue_entry", "task already has a queued entry")
                    row = WorkerPoolQueue(
                        id=new_id("WPQ"),
                        project_id=refreshed.project_id,
                        task_id=task_id,
                        revision_id=refreshed.current_revision_id,
                        revision_no=refreshed.current_revision_no,
                        priority=chosen,
                        priority_band=band,
                        starvation_promoted=0,
                        status="queued",
                        enqueued_at=now(),
                        claimed_lease_id=None,
                        claimed_by_worker_id=None,
                        cancel_reason=None,
                        requeue_count=0,
                        last_requeue_reason=None,
                        last_requeue_at=None,
                        created_by=actor.actor_id,
                        version=1,
                    )
                    session.add(row)
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="worker.pool.enqueued",
                        object_type="worker_pool_queue",
                        object_id=row.id,
                        project_id=refreshed.project_id,
                        payload={"task_id": task_id, "priority": chosen, "priority_band": band},
                    )
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="worker.pool.enqueued",
                        actor_id=actor.actor_id,
                        payload={"entry_id": row.id, "priority": chosen},
                    )
                    session.flush()
                    return {"entry": self._queue_entry(row)}

                return self._idempotent(
                    session,
                    f"worker.pool.enqueue:{task.project_id}:{actor.actor_id}:{task_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(actor, "worker.queue.manage", "task", task_id, exc.code)
            raise

    def _evidence_view(self, row: CapabilityEvidenceRecord) -> dict:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "profile_id": row.profile_id,
            "capability_key": row.capability_key,
            "executor_kind": row.executor_kind,
            "model_id": row.model_id,
            "env_fingerprint": row.env_fingerprint,
            "verified_tools": list(row.verified_tools_json or []),
            "safety_test_passed": int(row.safety_test_passed),
            "status": row.status,
            "verified_at": row.verified_at,
            "expires_at": row.expires_at,
            "revoked_at": row.revoked_at,
            "version": row.version,
        }

    def record_capability_evidence(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        profile_id: str,
        capability_key: str,
        executor_kind: str,
        model_id: str,
        env_fingerprint: str,
        verified_tools: list[str],
        safety_test_passed: bool,
        evidence_ref: str,
        evidence_sha256: str,
        certification_event_id: str | None = None,
        expires_at: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        key = capability_key.strip() if isinstance(capability_key, str) else ""
        if not 2 <= len(key) <= 64:
            raise DomainError("validation_error", "capability_key is invalid", 422)
        if not isinstance(model_id, str) or not 1 <= len(model_id.strip()) <= 128:
            raise DomainError("validation_error", "model_id is invalid", 422)
        if not isinstance(env_fingerprint, str) or not 2 <= len(env_fingerprint.strip()) <= 128:
            raise DomainError("validation_error", "env_fingerprint is invalid", 422)
        if not isinstance(evidence_ref, str) or not evidence_ref.strip():
            raise DomainError("validation_error", "evidence_ref is required", 422)
        if not isinstance(evidence_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", evidence_sha256
        ):
            raise DomainError("validation_error", "evidence_sha256 is invalid", 422)
        payload = {
            "project_id": project_id,
            "profile_id": profile_id,
            "capability_key": key,
            "executor_kind": executor_kind,
            "model_id": model_id.strip(),
            "env_fingerprint": env_fingerprint.strip(),
            "verified_tools": list(verified_tools or []),
            "safety_test_passed": bool(safety_test_passed),
            "evidence_ref": evidence_ref.strip(),
            "evidence_sha256": evidence_sha256,
            "certification_event_id": certification_event_id,
            "expires_at": expires_at,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "capability.evidence.record", project_id)

            def action():
                profile = self._require(session, AgentProfile, profile_id, "agent profile")
                if profile.project_id != project_id:
                    raise DomainError(
                        "capability_factor_mismatch",
                        "profile does not belong to the project",
                        409,
                    )
                row = CapabilityEvidenceRecord(
                    id=new_id("CEV"),
                    project_id=project_id,
                    profile_id=profile_id,
                    capability_key=key,
                    executor_kind=executor_kind,
                    model_id=model_id.strip(),
                    env_fingerprint=env_fingerprint.strip(),
                    verified_tools_json=list(verified_tools or []),
                    safety_test_passed=1 if safety_test_passed else 0,
                    certification_event_id=certification_event_id,
                    evidence_ref=evidence_ref.strip(),
                    evidence_sha256=evidence_sha256,
                    status="verified",
                    verified_by=actor.actor_id,
                    verified_at=now(),
                    expires_at=expires_at,
                    revoked_at=None,
                    revoke_reason=None,
                    version=1,
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="capability.evidence.recorded",
                    object_type="capability_evidence",
                    object_id=row.id,
                    project_id=project_id,
                    payload={"profile_id": profile_id, "capability_key": key},
                )
                return {"evidence": self._evidence_view(row)}

            return self._idempotent(
                session, f"capability.evidence.record:{project_id}", idempotency_key, payload, action
            )

    def revoke_capability_evidence(
        self,
        actor: ActorContext,
        evidence_id: str,
        *,
        expected_version: int,
        reason: str,
        idempotency_key: str | None,
    ) -> dict:
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("validation_error", "reason is required", 422)
        payload = {
            "evidence_id": evidence_id,
            "expected_version": expected_version,
            "reason": reason.strip(),
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            row_probe = self._require(
                session, CapabilityEvidenceRecord, evidence_id, "capability evidence"
            )
            self._authorize(
                session, actor, "capability.evidence.revoke", row_probe.project_id
            )

            def action():
                row = self._require(
                    session, CapabilityEvidenceRecord, evidence_id, "capability evidence"
                )
                if row.version != expected_version:
                    raise DomainError(
                        "version_conflict", "capability evidence version changed", 409
                    )
                if row.status != "revoked":
                    row.status = "revoked"
                    row.revoked_at = now()
                    row.revoke_reason = reason.strip()
                    row.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="capability.evidence.revoked",
                        object_type="capability_evidence",
                        object_id=evidence_id,
                        project_id=row.project_id,
                        payload={"reason": reason.strip()},
                    )
                session.flush()
                return {"evidence": self._evidence_view(row)}

            return self._idempotent(
                session,
                f"capability.evidence.revoke:{evidence_id}",
                idempotency_key,
                payload,
                action,
            )

    def _claim_candidate_binding(
        self,
        session: Session,
        *,
        task: Task,
        revision_id: str,
        project_id: str,
        profile_id: str | None,
        mandate_id: str | None,
        agent_instance_id: str | None,
        executor_kind: str | None,
    ) -> dict | None:
        """解析候选任务的 Mandate / Agent 实例 / Profile / 活跃会话绑定。

        任一层解析失败或与显式参数不一致即视为不合规候选，返回 ``None``，
        绝不放行获租。"""
        if mandate_id is not None:
            mandate = session.get(TaskMandate, mandate_id)
            if (
                mandate is None
                or mandate.task_id != task.id
                or mandate.revision_id != revision_id
                or mandate.status != "active"
            ):
                return None
        else:
            mandate = session.execute(
                select(TaskMandate)
                .where(
                    TaskMandate.task_id == task.id,
                    TaskMandate.revision_id == revision_id,
                    TaskMandate.status == "active",
                )
                .order_by(TaskMandate.created_at.desc(), TaskMandate.id.desc())
            ).scalars().first()
        if mandate is None:
            return None
        if (
            profile_id is not None
            and mandate.target_profile_id is not None
            and mandate.target_profile_id != profile_id
        ):
            return None
        if agent_instance_id is not None:
            instance = session.get(AgentInstance, agent_instance_id)
            if (
                instance is None
                or instance.project_id != project_id
                or instance.bound_task_id != task.id
            ):
                return None
        else:
            instance = session.execute(
                select(AgentInstance)
                .where(
                    AgentInstance.project_id == project_id,
                    AgentInstance.bound_task_id == task.id,
                )
                .order_by(AgentInstance.created_at.desc(), AgentInstance.id.desc())
            ).scalars().first()
        if instance is None:
            return None
        profile = session.get(AgentProfile, instance.profile_id)
        if (
            profile is None
            or profile.project_id != project_id
            or profile.status != "active"
        ):
            return None
        if profile_id is not None and profile.id != profile_id:
            return None
        if instance.bound_mandate_id not in (None, mandate.id):
            return None
        if (
            mandate.target_profile_id is not None
            and mandate.target_profile_id != profile.id
        ):
            return None
        session_row = session.execute(
            select(AgentSession)
            .where(
                AgentSession.agent_instance_id == instance.id,
                AgentSession.status == "active",
            )
            .order_by(AgentSession.seq_no.desc())
        ).scalars().first()
        if session_row is None:
            return None
        if session_row.task_id not in (None, task.id):
            return None
        if session_row.mandate_id not in (None, mandate.id):
            return None
        resolved_executor = executor_kind or session_row.executor_kind
        if resolved_executor != session_row.executor_kind:
            return None
        envelope = session.execute(
            select(TaskBudgetEnvelope).where(TaskBudgetEnvelope.task_id == task.id)
        ).scalars().first()
        if envelope is None or envelope.mandate_id != mandate.id:
            return None
        return {
            "profile_id": profile.id,
            "mandate_id": mandate.id,
            "mandate_version": mandate.mandate_version,
            "agent_instance_id": instance.id,
            "session_id": session_row.id,
            "executor_kind": resolved_executor,
            "envelope_id": envelope.id,
            "envelope": envelope,
        }

    def _candidate_budget_available(self, session: Session, binding: dict) -> bool:
        """候选任务预算池与信封余量预检（只读，不写任何预留残留）。"""
        envelope = binding["envelope"]
        pool = session.get(BudgetPool, envelope.pool_id)
        if pool is None or pool.status != "active":
            return False
        chain = self._envelope_chain(session, envelope)
        token_cap = bool(pool.enforce_token_cap)
        cost_cap = bool(pool.enforce_cost_cap)
        for row in [pool, *chain]:
            if row.active_slots_held + 1 > row.max_concurrent_slots:
                return False
            occupied_calls = (
                row.reserved_calls
                + row.settled_calls
                + row.conservative_held_calls
            )
            if occupied_calls + 1 > row.max_calls:
                return False
            if token_cap:
                occupied_tokens = (
                    row.reserved_tokens
                    + row.settled_tokens
                    + row.conservative_held_tokens
                )
                if occupied_tokens + 1 > row.max_total_tokens:
                    return False
            if cost_cap:
                occupied_cost = (
                    row.reserved_cost_micros
                    + row.settled_cost_micros
                    + row.conservative_held_cost_micros
                )
                if occupied_cost + 1 > row.max_cost_micros:
                    return False
        return True

    def _persist_capability_denials(self, decisions: list[dict]) -> None:
        """在主事务之外用独立短事务持久化 denied 准入审计，保证回滚不丢失。"""
        for item in decisions:
            try:
                with self.database.session() as session:
                    task = session.get(Task, item["task_id"])
                    if task is None:
                        continue
                    self._write_capability_admission(
                        task=task,
                        revision_id=item["revision_id"],
                        profile_id=item["profile_id"],
                        agent_instance_id=item["agent_instance_id"],
                        mandate_id=item["mandate_id"],
                        executor_kind=item["executor_kind"],
                        model_id=item["model_id"],
                        env_fingerprint=item["env_fingerprint"],
                        required_capabilities=item["required_capabilities"],
                        decision=item["decision"],
                        actor=item["actor"],
                    )
            except Exception:
                continue

    def _decide_capability(
        self,
        session: Session,
        *,
        actor: ActorContext,
        task: Task,
        revision_id: str,
        profile_id: str,
        mandate_id: str,
        node_id: str,
        daemon_instance_id: str,
        executor_kind: str,
        model_id: str,
        model_capabilities: list[str],
        available_tools: list[str],
        env_fingerprint: str,
        required_capabilities: list[str],
        required_tools: list[str] | None,
        agent_instance_id: str | None,
    ) -> dict:
        profile = session.get(AgentProfile, profile_id)
        if (
            profile is None
            or profile.project_id != task.project_id
            or profile.status != "active"
        ):
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        mandate = session.get(TaskMandate, mandate_id)
        if (
            mandate is None
            or mandate.task_id != task.id
            or mandate.revision_id != revision_id
            or mandate.status != "active"
        ):
            return {"verdict": "denied", "code": "mandate_required", "matched": []}
        profile_actions = set(profile.allowed_actions or [])
        mandate_actions = set(mandate.allowed_actions or [])
        if (
            profile_actions
            and mandate_actions
            and not (profile_actions & mandate_actions)
        ):
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        if profile.allowed_executors and executor_kind not in profile.allowed_executors:
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        if mandate.allowed_executors and executor_kind not in mandate.allowed_executors:
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        required = list(required_capabilities or [])
        if not set(required) <= set(model_capabilities or []):
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        required_tools_set = set(required_tools or [])
        profile_tools = set(profile.allowed_tools or [])
        if not required_tools_set <= set(available_tools or []) or not required_tools_set <= profile_tools:
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        node = session.get(Worker, node_id)
        instance = session.get(WorkerInstance, daemon_instance_id)
        if (
            node is None
            or instance is None
            or instance.worker_id != node.id
            or instance.status != "online"
        ):
            return {"verdict": "denied", "code": "capability_factor_mismatch", "matched": []}
        matched: list[str] = []
        for capability in required:
            rows = session.execute(
                select(CapabilityEvidenceRecord).where(
                    CapabilityEvidenceRecord.project_id == task.project_id,
                    CapabilityEvidenceRecord.profile_id == profile_id,
                    CapabilityEvidenceRecord.capability_key == capability,
                    CapabilityEvidenceRecord.executor_kind == executor_kind,
                    CapabilityEvidenceRecord.model_id == model_id,
                    CapabilityEvidenceRecord.env_fingerprint == env_fingerprint,
                )
            ).scalars().all()
            if not rows:
                return {"verdict": "denied", "code": "capability_evidence_missing", "matched": []}
            now_dt = datetime.now(timezone.utc)
            valid = []
            revoked_or_expired = False
            for row in rows:
                if row.status in {"revoked", "expired"}:
                    revoked_or_expired = True
                    continue
                expires = self._parse_time(row.expires_at)
                if expires is not None and expires <= now_dt:
                    revoked_or_expired = True
                    continue
                if int(row.safety_test_passed) == 1:
                    valid.append(row)
            if not valid:
                if revoked_or_expired:
                    return {
                        "verdict": "denied",
                        "code": "capability_evidence_revoked_or_expired",
                        "matched": [],
                    }
                return {"verdict": "denied", "code": "capability_evidence_missing", "matched": []}
            matched.append(valid[0].id)
        return {"verdict": "admitted", "code": None, "matched": matched}

    def _write_capability_admission(
        self,
        *,
        task: Task,
        revision_id: str,
        profile_id: str,
        agent_instance_id: str,
        mandate_id: str,
        executor_kind: str,
        model_id: str,
        env_fingerprint: str,
        required_capabilities: list[str],
        decision: dict,
        actor: ActorContext,
    ) -> None:
        fingerprint = {
            "task_id": task.id,
            "revision_id": revision_id,
            "profile_id": profile_id,
            "agent_instance_id": agent_instance_id,
            "mandate_id": mandate_id,
            "executor_kind": executor_kind,
            "model_id": model_id,
            "env_fingerprint": env_fingerprint,
            "required_capabilities": list(required_capabilities or []),
            "verdict": decision["verdict"],
            "denial_code": decision["code"],
            "matched_evidence_ids": decision["matched"],
        }
        digest = hashlib.sha256(
            json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        with self.database.session() as session, session.begin():
            session.add(
                RuntimeCapabilityAdmission(
                    id=new_id("RCA"),
                    project_id=task.project_id,
                    task_id=task.id,
                    revision_id=revision_id,
                    profile_id=profile_id,
                    agent_instance_id=agent_instance_id,
                    mandate_id=mandate_id,
                    executor_kind=executor_kind,
                    model_id=model_id,
                    env_fingerprint=env_fingerprint,
                    required_capabilities_json=list(required_capabilities or []),
                    matched_evidence_ids_json=list(decision["matched"]),
                    verdict=decision["verdict"],
                    denial_code=decision["code"],
                    decision_sha256=digest,
                    created_by=actor.actor_id,
                    created_at=now(),
                )
            )

    def evaluate_capability_admission(
        self,
        actor: ActorContext,
        *,
        task_id: str,
        revision_id: str,
        profile_id: str,
        mandate_id: str,
        node_id: str,
        daemon_instance_id: str,
        executor_kind: str,
        model_id: str,
        model_capabilities: list[str],
        available_tools: list[str],
        env_fingerprint: str,
        required_capabilities: list[str],
        required_tools: list[str] | None = None,
        agent_instance_id: str | None = None,
        legacy_tier_override: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        if legacy_tier_override is not None and str(legacy_tier_override).strip():
            raise DomainError(
                "legacy_t_tier_admission_forbidden",
                "legacy T1-T4 tier cannot be used for admission",
                422,
            )
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(
                session, actor, "capability.admission.evaluate", task.project_id
            )
            resolved_instance = agent_instance_id
            if resolved_instance is None:
                resolved_instance = session.execute(
                    select(AgentInstance.id).where(
                        AgentInstance.bound_task_id == task_id,
                        AgentInstance.project_id == task.project_id,
                    )
                ).scalars().first()
            if resolved_instance is None:
                raise DomainError(
                    "validation_error", "agent_instance_id is required", 422
                )
            decision = self._decide_capability(
                session,
                actor=actor,
                task=task,
                revision_id=revision_id,
                profile_id=profile_id,
                mandate_id=mandate_id,
                node_id=node_id,
                daemon_instance_id=daemon_instance_id,
                executor_kind=executor_kind,
                model_id=model_id,
                model_capabilities=list(model_capabilities or []),
                available_tools=list(available_tools or []),
                env_fingerprint=env_fingerprint,
                required_capabilities=list(required_capabilities or []),
                required_tools=required_tools,
                agent_instance_id=resolved_instance,
            )
        self._write_capability_admission(
            task=task,
            revision_id=revision_id,
            profile_id=profile_id,
            agent_instance_id=resolved_instance,
            mandate_id=mandate_id,
            executor_kind=executor_kind,
            model_id=model_id,
            env_fingerprint=env_fingerprint,
            required_capabilities=list(required_capabilities or []),
            decision=decision,
            actor=actor,
        )
        if decision["verdict"] == "denied":
            status = 403 if decision["code"] == "mandate_required" else 409
            raise DomainError(
                decision["code"], "capability admission denied", status
            )
        return {
            "verdict": "admitted",
            "denial_code": None,
            "matched_evidence_ids": decision["matched"],
            "required_capabilities": list(required_capabilities or []),
        }

    def _queue_wait_seconds(self, row: WorkerPoolQueue) -> float:
        parsed = self._parse_time(row.enqueued_at)
        if parsed is None:
            return 0.0
        return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())

    def _fairness_state(self, session: Session, project_id: str) -> SchedulerFairnessState:
        row = session.get(SchedulerFairnessState, project_id)
        if row is None:
            row = SchedulerFairnessState(
                project_id=project_id,
                consecutive_non_background_dispatches=0,
                max_non_background_streak=4,
                background_max_wait_seconds=300,
                last_background_dispatched_at=None,
                updated_at=now(),
                version=1,
            )
            session.add(row)
            session.flush()
        return row

    def configure_scheduler_fairness(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        max_non_background_streak: int,
        background_max_wait_seconds: int,
        expected_version: int,
        idempotency_key: str | None,
    ) -> dict:
        if (
            isinstance(max_non_background_streak, bool)
            or not isinstance(max_non_background_streak, int)
            or max_non_background_streak < 1
        ):
            raise DomainError(
                "validation_error", "max_non_background_streak is invalid", 422
            )
        if (
            isinstance(background_max_wait_seconds, bool)
            or not isinstance(background_max_wait_seconds, int)
            or background_max_wait_seconds < 1
        ):
            raise DomainError(
                "validation_error", "background_max_wait_seconds is invalid", 422
            )
        payload = {
            "project_id": project_id,
            "max_non_background_streak": max_non_background_streak,
            "background_max_wait_seconds": background_max_wait_seconds,
            "expected_version": expected_version,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "scheduler.fairness.configure", project_id)

            def action():
                row = session.get(SchedulerFairnessState, project_id)
                if row is None:
                    if expected_version != 0:
                        raise DomainError("version_conflict", "fairness state not found", 409)
                    row = SchedulerFairnessState(
                        project_id=project_id,
                        consecutive_non_background_dispatches=0,
                        max_non_background_streak=max_non_background_streak,
                        background_max_wait_seconds=background_max_wait_seconds,
                        last_background_dispatched_at=None,
                        updated_at=now(),
                        version=1,
                    )
                    session.add(row)
                else:
                    if row.version != expected_version:
                        raise DomainError("version_conflict", "fairness version changed", 409)
                    row.max_non_background_streak = max_non_background_streak
                    row.background_max_wait_seconds = background_max_wait_seconds
                    row.version += 1
                    row.updated_at = now()
                session.flush()
                return {
                    "fairness": {
                        "project_id": row.project_id,
                        "consecutive_non_background_dispatches": row.consecutive_non_background_dispatches,
                        "max_non_background_streak": row.max_non_background_streak,
                        "background_max_wait_seconds": row.background_max_wait_seconds,
                        "version": row.version,
                    }
                }

            return self._idempotent(
                session,
                f"scheduler.fairness.configure:{project_id}",
                idempotency_key,
                payload,
                action,
            )

    def enqueue_worker_queue(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        priority_band: str,
        idempotency_key: str | None,
    ) -> dict:
        if priority_band not in PRIORITY_BAND_ORDER:
            raise DomainError("invalid_priority_band", "priority_band is invalid", 422)
        return self.enqueue_task(
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            priority=PRIORITY_BAND_TO_LEGACY[priority_band],
            idempotency_key=idempotency_key,
        )

    def set_task_priority_band(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        priority_band: str,
        expected_version: int,
        preempt_running: bool = False,
        idempotency_key: str | None,
    ) -> dict:
        if priority_band not in PRIORITY_BAND_ORDER:
            raise DomainError("invalid_priority_band", "priority_band is invalid", 422)
        if preempt_running:
            raise DomainError(
                "priority_preemption_not_supported",
                "priority change must not preempt a running task",
                409,
            )
        payload = {
            "task_id": task_id,
            "priority_band": priority_band,
            "expected_version": expected_version,
            "preempt_running": preempt_running,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            task_probe = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.priority.band.set", task_probe.project_id)

            def action():
                task = self._require(session, Task, task_id, "task")
                if task.version != expected_version:
                    raise DomainError("version_conflict", "task version changed", 409)
                task.priority_band = priority_band
                task.priority = PRIORITY_BAND_TO_LEGACY[priority_band]
                rows = session.execute(
                    select(WorkerPoolQueue).where(
                        WorkerPoolQueue.task_id == task_id,
                        WorkerPoolQueue.status == "queued",
                    )
                ).scalars().all()
                for row in rows:
                    row.priority_band = priority_band
                    row.priority = PRIORITY_BAND_TO_LEGACY[priority_band]
                    row.version += 1
                task.version += 1
                task.updated_at = now()
                self._task_event(
                    session,
                    task_id=task_id,
                    event_type="task.priority_band_changed",
                    actor_id=actor.actor_id,
                    payload={
                        "priority_band": priority_band,
                        "queued_entries": len(rows),
                    },
                )
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="task.priority_band.changed",
                    object_type="task",
                    object_id=task_id,
                    project_id=task.project_id,
                    payload={"priority_band": priority_band},
                )
                session.flush()
                return {
                    "task": _task(task),
                    "updated_queue_entries": len(rows),
                }

            return self._idempotent(
                session,
                f"task.priority_band:{task_id}",
                idempotency_key,
                payload,
                action,
            )

    def cancel_queue_entry(
        self, actor: ActorContext, entry_id: str, *, idempotency_key: str | None = None
    ) -> dict:
        with self.database.session() as session, session.begin():
            row = session.get(WorkerPoolQueue, entry_id)
            if row is None:
                raise DomainError("not_found", "queue entry not found", 404)
            if actor.actor_type != SUPREME:
                membership = session.execute(
                    select(ProjectMembership).where(
                        ProjectMembership.project_id == row.project_id,
                        ProjectMembership.actor_id == actor.actor_id,
                    )
                ).scalar_one_or_none()
                if membership is None:
                    raise DomainError("not_found", "queue entry not found", 404)
            self._authorize(session, actor, "worker.queue.manage", row.project_id)
            if row.status != "queued":
                raise DomainError("entry_not_cancellable", "queue entry is not queued")
            row.status = "cancelled"
            row.cancel_reason = "manual_cancel"
            row.version += 1
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="worker.pool.cancelled",
                object_type="worker_pool_queue",
                object_id=row.id,
                project_id=row.project_id,
                payload={"task_id": row.task_id, "reason": "manual_cancel"},
            )
            self._task_event(
                session,
                task_id=row.task_id,
                event_type="worker.pool.cancelled",
                actor_id=actor.actor_id,
                payload={"entry_id": row.id, "reason": "manual_cancel"},
            )
            session.flush()
            return {"entry": self._queue_entry(row)}

    def worker_pool_view(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "worker.discover", project_id)
            worker_ids = session.execute(
                select(ExecutionLease.worker_id)
                .join(Task, Task.id == ExecutionLease.task_id)
                .where(Task.project_id == project_id)
                .distinct()
            ).scalars().all()
            items = []
            for worker_id in worker_ids:
                worker = session.get(Worker, worker_id)
                if worker is None:
                    continue
                occupied = session.execute(
                    select(func.count()).select_from(ExecutionLease).where(
                        ExecutionLease.worker_id == worker_id,
                        ExecutionLease.status == "active",
                    )
                ).scalar_one()
                instances = session.execute(
                    select(WorkerInstance).where(WorkerInstance.worker_id == worker_id)
                ).scalars().all()
                payload_instances = []
                online_slots = []
                saw_paused = False
                saw_exceeded = False
                for instance in instances:
                    fresh = self._instance_fresh(instance)
                    if instance.status == "paused":
                        saw_paused = True
                    if instance.status == "resource_exceeded":
                        saw_exceeded = True
                    effective = None
                    try:
                        effective = self._effective_limits(
                            worker.resource_limits, instance.resource_limits
                        )
                    except DomainError:
                        effective = None
                    payload_instances.append(
                        {
                            "instance_id": instance.instance_id,
                            "status": instance.status,
                            "online": instance.status == "online" and fresh,
                            "paused": instance.status == "paused",
                            "resource_exceeded": instance.status == "resource_exceeded",
                            "last_heartbeat_at": instance.last_heartbeat_at,
                            "effective_limits": effective,
                        }
                    )
                    if (
                        instance.status == "online"
                        and fresh
                        and effective is not None
                        and set(RESOURCE_LIMIT_UNITS) <= set(effective)
                        and not self._limit_violations(instance.last_metrics, effective)
                    ):
                        online_slots.append(effective)
                slots_total = worker.resource_limits.get("slots", 0)
                slots_remaining = max(0, slots_total - occupied)
                eligible = False
                unavailable_reason = None
                if not online_slots:
                    if saw_paused:
                        unavailable_reason = "worker_paused"
                    elif saw_exceeded:
                        unavailable_reason = "worker_resource_limit_exceeded"
                    else:
                        unavailable_reason = "worker_offline"
                elif slots_remaining <= 0:
                    unavailable_reason = "slot_exhausted"
                else:
                    eligible = True
                items.append(
                    {
                        "worker_id": worker.id,
                        "name": worker.name,
                        "status": worker.status,
                        "owner_actor_id": worker.owner_actor_id,
                        "capabilities": worker.capabilities,
                        "resource_limits": worker.resource_limits,
                        "active_leases": occupied,
                        "slots_total": slots_total,
                        "slots_remaining": slots_remaining,
                        "instances": payload_instances,
                        "eligible": eligible,
                        "unavailable_reason": unavailable_reason,
                    }
                )
            return {"items": items}

    def worker_queue_view(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "worker.discover", project_id)
            rows = session.execute(
                select(WorkerPoolQueue)
                .where(
                    WorkerPoolQueue.project_id == project_id,
                    WorkerPoolQueue.status == "queued",
                )
                .order_by(
                    WorkerPoolQueue.priority,
                    WorkerPoolQueue.enqueued_at,
                    WorkerPoolQueue.id,
                )
            ).scalars().all()
            return {"items": [self._queue_entry(row) for row in rows]}

    def _require_project_worker(self, session: Session, actor: ActorContext, project_id: str) -> None:
        if actor.actor_type == SUPREME:
            return
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None or membership.project_role != "worker_service":
            self._deny(
                actor, "worker.pool.claim", project_id, "worker must be a project worker member"
            )

    # ------------------------------------------------------------------
    # ADR-08 §7 核心共享事务原语与强制内核守卫
    # ------------------------------------------------------------------
    def kernel_components(self) -> dict:
        return build_default_kernel_components(self.database)

    def verify_mandatory_kernel(
        self,
        *,
        required_components=DEFAULT_REQUIRED_COMPONENTS,
        components=None,
        security_flags=None,
        adapters=None,
    ) -> dict:
        guard = MandatoryKernelGuard(
            self.database,
            components=components
            if components is not None
            else build_default_kernel_components(self.database),
            adapters=adapters,
            security_flags=security_flags,
        )
        return guard.verify_ready(required_components=required_components)

    def _invoke_executor_capability(self, executor_kind: str | None) -> None:
        """在 T1 写事务释放后调用外部执行器能力探测（不持 SQLite 写锁）。"""
        adapters = self.adapters
        if adapters is None:
            return
        executors = adapters.executors
        executor = executors.get(executor_kind) if executor_kind else None
        if executor is None:
            executor = next(iter(executors.values()))
        executor.probe_capabilities()

    def _claim_t2_violation(
        self, session: Session, task, lease, captured: dict
    ) -> tuple[str | None, int]:
        """T2 复核认领意向：revision/epoch/fencing/Mandate 仍有效才允许跃迁。"""
        if task is None:
            return "not_found", 404
        if task.lifecycle_status not in {"ready", "running"}:
            return "invalid_lease", 409
        if task.current_revision_id != captured["revision_id"]:
            return "revision_mismatch", 409
        if lease is None or lease.status != "active":
            return "lease_revoked", 409
        if int(lease.epoch) != int(captured["epoch"]) or int(
            lease.fencing_token
        ) != int(captured["fencing_token"]):
            return "stale_fencing_token", 409
        budget = captured.get("budget") or {}
        mandate_id = budget.get("mandate_id")
        if mandate_id is not None:
            mandate = session.get(TaskMandate, mandate_id)
            if mandate is None:
                return "mandate_revoked", 403
            if mandate.status == "revoked":
                return "mandate_revoked", 403
            if mandate.status == "expired":
                return "mandate_expired", 403
            if mandate.status != "active":
                return "mandate_superseded", 409
            expected = budget.get("expected_mandate_version")
            if expected is not None and int(mandate.mandate_version) != int(expected):
                return "mandate_superseded", 409
        return None, 200

    def _compensate_claim(self, session: Session, captured: dict, reason: str) -> None:
        """T2 复核失败时撤销租约、回退队列并释放预算，保证账本不撕裂。"""
        lease = session.get(ExecutionLease, captured["lease_id"])
        if lease is not None and lease.status == "active":
            lease.status = "revoked"
            lease.revoked_at = now()
            lease.revoked_reason = reason
            lease.version += 1
        row = session.get(WorkerPoolQueue, captured["entry_id"])
        if row is not None and row.status == "claimed":
            row.status = "queued"
            row.claimed_lease_id = None
            row.claimed_by_worker_id = None
            row.starvation_promoted = 0
            row.requeue_count += 1
            row.last_requeue_reason = reason
            row.last_requeue_at = now()
            row.version += 1
        reservation_id = captured.get("reservation_id")
        if reservation_id is None:
            return
        res = session.get(BudgetReservation, reservation_id)
        if res is None or res.status != "reserved":
            return
        pool = session.get(BudgetPool, res.pool_id)
        envelope = session.get(TaskBudgetEnvelope, res.envelope_id)
        if pool is None or envelope is None:
            return
        chain = self._lock_budget_chain(session, pool, envelope)
        ts = now()
        pool.active_slots_held -= res.reserved_slots
        pool.reserved_calls -= res.reserved_calls
        pool.reserved_tokens -= res.reserved_tokens
        pool.reserved_cost_micros -= res.reserved_cost_micros
        pool.version += 1
        pool.updated_at = ts
        for env_row in chain:
            env_row.active_slots_held -= res.reserved_slots
            env_row.reserved_calls -= res.reserved_calls
            env_row.reserved_tokens -= res.reserved_tokens
            env_row.reserved_cost_micros -= res.reserved_cost_micros
            env_row.version += 1
            env_row.updated_at = ts
        res.status = "released"
        res.active_slot_held = 0
        res.usage_kind = "unknown"
        res.updated_at = ts
        res.version += 1
        self._budget_ledger(
            session,
            event_kind="release",
            reservation_id=res.id,
            project_id=res.project_id,
            pool_id=res.pool_id,
            envelope_id=res.envelope_id,
            actor_type="system",
            actor_id="system",
            before=None,
            after=self._budget_snapshot(pool),
            payload={"reason": reason},
        )
        session.flush()

    def _drop_idempotency(
        self, session: Session, scope: str, key: str | None
    ) -> None:
        if not key or not key.strip():
            return
        row = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if row is not None:
            session.delete(row)

    def _update_idempotent_response(
        self, session: Session, scope: str, key: str | None, result: dict
    ) -> None:
        if not key or not key.strip():
            return
        row = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == scope, IdempotencyKey.key == key
            )
        ).scalar_one_or_none()
        if row is not None:
            row.response_json = json.dumps(result, ensure_ascii=False)
            session.flush()

    def _active_task_mandate(
        self, session: Session, task: Task
    ) -> TaskMandate | None:
        return session.execute(
            select(TaskMandate)
            .where(
                TaskMandate.task_id == task.id,
                TaskMandate.revision_id == task.current_revision_id,
                TaskMandate.status == "active",
            )
            .order_by(TaskMandate.created_at, TaskMandate.id)
            .limit(1)
        ).scalar_one_or_none()

    def _merge_t2_violation(
        self, session: Session, task, delivery, captured: dict
    ) -> tuple[str | None, int]:
        """T2 复核合并意向：revision/base/head 与 Mandate 仍有效才允许跃迁。"""
        if task is None:
            return "not_found", 404
        if task.lifecycle_status not in {"test_passed", "merge_pending"}:
            return "merge_gate_not_ready", 409
        if (
            task.current_revision_id != captured["revision_id"]
            or int(task.current_revision_no) != int(captured["revision_no"])
        ):
            return "stale_revision", 409
        if delivery is None or delivery.task_id != task.id:
            return "not_found", 404
        if delivery.revision_id != captured["revision_id"]:
            return "delivery_mismatch", 409
        if delivery.head_sha != captured["head_sha"]:
            return "head_sha_mismatch", 409
        if delivery.base_sha != captured["base_sha"]:
            return "base_sha_mismatch", 409
        mandate_id = captured.get("mandate_id")
        if mandate_id is not None:
            mandate = session.get(TaskMandate, mandate_id)
            if mandate is None or mandate.status == "revoked":
                return "mandate_revoked", 403
            if mandate.status == "expired":
                return "mandate_expired", 403
            if mandate.status != "active":
                return "mandate_superseded", 409
            if int(mandate.mandate_version) != int(captured["mandate_version"]):
                return "mandate_superseded", 409
        return None, 200

    def _call_git_ci_merge(self, captured: dict, payload: dict) -> str | None:
        """在 T1 写事务释放后调用外部 Git/CI 适配器，期间不持有 SQLite 写锁。"""
        adapters = self.adapters
        if adapters is None:
            return None
        git_ci = adapters.git_ci
        repo_path = payload.get("repo_path") or captured.get("repo_path")
        target_branch = payload.get("target_branch") or captured.get("target_branch")
        head_ref = captured["head_sha"]
        check = git_ci.check_merge_clean(repo_path, target_branch, head_ref)
        if not isinstance(check, dict) or check.get("clean") is not True:
            raise DomainError(
                "merge_conflict", "git merge is not clean", 409
            )
        merged = git_ci.execute_controlled_merge(
            repo_path,
            target_branch,
            head_ref,
            expected_base_sha=captured["base_sha"],
            message=f"Merge task {captured['task_id']}",
        )
        if isinstance(merged, dict) and merged.get("merge_sha"):
            return str(merged["merge_sha"])
        return None

    def _reserve_budget_locked(
        self,
        session: Session,
        actor: ActorContext,
        *,
        envelope_id: str,
        mandate_id: str,
        expected_mandate_version: int,
        agent_instance_id: str,
        session_id: str,
        executor_kind: str,
        bound_enforcement_mode: str,
        bound_tokens: int,
        slots: int = 1,
        calls: int = 1,
        bound_cost_micros: int = 0,
        lease_id: str | None = None,
        attempt_id: str | None = None,
        idempotency_key: str | None = None,
        dry_run: bool = False,
    ) -> dict:
        """在既有活跃 ``Session`` 内完成多维原子预算预留（复合事务内层原语）。

        ``dry_run=True`` 只执行全部前置校验与维度余量检查，不写任何预算增量，
        用于队列候选资格预检。"""
        envelope = self._require(
            session, TaskBudgetEnvelope, envelope_id, "task budget envelope"
        )
        self._authorize(session, actor, "budget.reserve", envelope.project_id)
        pool = self._require(session, BudgetPool, envelope.pool_id, "budget pool")
        if pool.status != "active":
            raise DomainError("budget_pool_not_active", "budget pool is not active", 409)
        mandate = self._require(session, TaskMandate, mandate_id, "task mandate")
        if mandate.project_id != envelope.project_id:
            raise DomainError(
                "cross_project_mandate_denied",
                "mandate project does not match envelope project",
                403,
            )
        if mandate.task_id != envelope.task_id:
            raise DomainError(
                "mandate_scope_exceeded",
                "mandate does not belong to envelope task",
                403,
            )
        if mandate.status == "revoked":
            raise DomainError("mandate_revoked", "task mandate has been revoked", 403)
        if mandate.status == "expired":
            raise DomainError("mandate_expired", "task mandate has expired", 403)
        if mandate.status != "active":
            raise DomainError("mandate_superseded", "task mandate is not active", 409)
        if mandate.mandate_version != expected_mandate_version:
            raise DomainError(
                "mandate_superseded",
                "mandate version does not match expected version",
                409,
            )
        if mandate.allowed_executors and executor_kind not in mandate.allowed_executors:
            raise DomainError(
                "mandate_scope_exceeded",
                "executor_kind is not permitted by mandate",
                403,
            )
        if bound_enforcement_mode not in self.BOUND_ENFORCEMENT_MODES:
            raise DomainError(
                "validation_error", "invalid bound_enforcement_mode", 422
            )
        self._budget_int(slots, "slots", minimum=1)
        self._budget_int(calls, "calls", minimum=1)
        self._budget_int(bound_tokens, "bound_tokens")
        self._budget_int(bound_cost_micros, "bound_cost_micros")
        if pool.enforce_token_cap and (
            bound_enforcement_mode == "unenforceable" or bound_tokens <= 0
        ):
            raise DomainError(
                "budget_bound_unenforceable",
                "executor channel cannot enforce the declared token bound",
                409,
            )
        instance = self._require(session, AgentInstance, agent_instance_id, "agent instance")
        if instance.project_id != envelope.project_id:
            raise DomainError(
                "cross_project_reservation_denied",
                "agent instance belongs to another project",
                403,
            )
        agent_session = self._require(session, AgentSession, session_id, "agent session")
        if agent_session.agent_instance_id != instance.id:
            raise DomainError(
                "validation_error", "session does not belong to agent instance", 422
            )
        if lease_id is not None:
            lease = self._require(session, ExecutionLease, lease_id, "execution lease")
            if lease.task_id != envelope.task_id:
                raise DomainError(
                    "validation_error", "lease does not belong to envelope task", 422
                )
        if attempt_id is not None:
            attempt = self._require(session, ExecutionAttempt, attempt_id, "execution attempt")
            if attempt.task_id != envelope.task_id:
                raise DomainError(
                    "validation_error", "attempt does not belong to envelope task", 422
                )
        chain = self._lock_budget_chain(session, pool, envelope)
        if chain[0].id != envelope.root_envelope_id:
            raise DomainError(
                "validation_error", "envelope root chain is inconsistent", 422
            )
        dimension_requests = {
            "slots": slots,
            "calls": calls,
            "tokens": bound_tokens,
            "cost_micros": bound_cost_micros,
        }
        self._budget_check_dimensions(
            pool,
            dimension_requests=dimension_requests,
            token_cap_enabled=bool(pool.enforce_token_cap),
            cost_cap_enabled=bool(pool.enforce_cost_cap),
            error_code="budget_exceeded",
            entity_kind="budget_pool",
        )
        for env_row in chain:
            self._budget_check_dimensions(
                env_row,
                dimension_requests=dimension_requests,
                token_cap_enabled=bool(pool.enforce_token_cap),
                cost_cap_enabled=bool(pool.enforce_cost_cap),
                error_code="parent_budget_exceeded",
                entity_kind="task_budget_envelope",
            )
        if dry_run:
            return {"reservation": None, "pool": self._budget_pool_view(pool)}
        before_pool = self._budget_snapshot(pool)
        ts = now()
        self._budget_apply_reserve_delta(
            pool, slots=slots, calls=calls, tokens=bound_tokens, cost=bound_cost_micros
        )
        pool.updated_at = ts
        for env_row in chain:
            self._budget_apply_reserve_delta(
                env_row,
                slots=slots,
                calls=calls,
                tokens=bound_tokens,
                cost=bound_cost_micros,
            )
            env_row.updated_at = ts
        reservation = BudgetReservation(
            id=new_id("BRV"),
            project_id=envelope.project_id,
            pool_id=pool.id,
            envelope_id=envelope.id,
            root_envelope_id=envelope.root_envelope_id,
            task_id=envelope.task_id,
            mandate_id=mandate.id,
            lease_id=lease_id,
            attempt_id=attempt_id,
            agent_instance_id=agent_instance_id,
            session_id=session_id,
            executor_kind=executor_kind,
            bound_enforcement_mode=bound_enforcement_mode,
            status="reserved",
            dispatch_committed=0,
            active_slot_held=1,
            usage_kind="pending",
            overrun_recorded=0,
            reserved_slots=slots,
            reserved_calls=calls,
            reserved_tokens=bound_tokens,
            reserved_cost_micros=bound_cost_micros,
            reserve_idempotency_key=idempotency_key or new_id("BRK"),
            created_at=ts,
            updated_at=ts,
            version=1,
        )
        session.add(reservation)
        session.flush()
        self._budget_ledger(
            session,
            event_kind="reserve",
            reservation_id=reservation.id,
            project_id=envelope.project_id,
            pool_id=pool.id,
            envelope_id=envelope.id,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            before={"pool": before_pool},
            after={"pool": self._budget_snapshot(pool)},
            payload={
                "slots": slots,
                "calls": calls,
                "bound_tokens": bound_tokens,
                "bound_cost_micros": bound_cost_micros,
            },
        )
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="budget.reserve",
            object_type="budget_reservation",
            object_id=reservation.id,
            project_id=envelope.project_id,
            payload={
                "pool_id": pool.id,
                "envelope_id": envelope.id,
                "bound_tokens": bound_tokens,
            },
        )
        return {
            "reservation": self._budget_reservation_view(reservation),
            "pool": self._budget_pool_view(pool),
        }

    def claim_next_v2(
        self,
        actor: ActorContext,
        instance_id: str | None = None,
        *,
        project_id: str,
        ttl_seconds: int | None,
        max_candidates: int | None,
        idempotency_key: str | None,
        budget: dict | None = None,
        node_id: str | None = None,
        daemon_instance_id: str | None = None,
        agent_instance_id: str | None = None,
        profile_id: str | None = None,
        mandate_id: str | None = None,
        executor_kind: str | None = None,
        model_id: str | None = None,
        model_capabilities: list[str] | None = None,
        available_tools: list[str] | None = None,
        env_fingerprint: str | None = None,
        required_capabilities: list[str] | None = None,
        required_tools: list[str] | None = None,
        priority_band: str | None = None,
    ) -> dict:
        """两阶段复合认领：T1 提交认领意向并释放写锁 → 外部执行器能力探测
        → 锁外 T2 复核 revision/epoch/fencing/Mandate 后提交成功跃迁。"""
        self._verify_kernel_gate()
        resolved_instance = instance_id or daemon_instance_id
        if not resolved_instance:
            raise DomainError("validation_error", "worker instance is required", 422)
        instance_id = resolved_instance
        captured: dict = {}
        denied_decisions: list[dict] = []
        payload = {
            "instance_id": instance_id,
            "project_id": project_id,
            "ttl_seconds": ttl_seconds,
            "max_candidates": max_candidates,
            "budget": budget,
            "node_id": node_id,
            "agent_instance_id": agent_instance_id,
            "profile_id": profile_id,
            "mandate_id": mandate_id,
            "executor_kind": executor_kind,
            "model_id": model_id,
            "model_capabilities": model_capabilities,
            "available_tools": available_tools,
            "env_fingerprint": env_fingerprint,
            "required_capabilities": required_capabilities,
            "required_tools": required_tools,
            "priority_band": priority_band,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.core_transaction():
                with self.database.session() as session, session.begin():
                    instance = self._require(
                        session, WorkerInstance, instance_id, "worker instance"
                    )
                    self._require(session, Project, project_id, "project")
                    self._authorize(session, actor, "worker.pool.claim", project_id)
                    worker = self._require(session, Worker, instance.worker_id, "worker")
                    self._check_worker_owner(session, actor, worker)
                    self._require_project_worker(session, actor, project_id)
                    session.execute(
                        update(Worker)
                        .where(Worker.id == worker.id)
                        .values(version=Worker.version)
                    )

                    def action():
                        self._assert_not_superseded(session, instance)
                        if instance.status == "paused":
                            raise DomainError("worker_paused", "worker instance is paused")
                        if instance.status == "resource_exceeded":
                            raise DomainError(
                                "worker_resource_limit_exceeded",
                                "worker instance is over limits",
                            )
                        if instance.status != "online" or not self._instance_fresh(instance):
                            raise DomainError(
                                "worker_unavailable", "worker instance is unavailable"
                            )
                        limits = self._effective_limits(
                            worker.resource_limits, instance.resource_limits
                        )
                        if not set(RESOURCE_LIMIT_UNITS) <= set(limits):
                            raise DomainError(
                                "worker_resource_limit_exceeded",
                                "worker resource configuration is incomplete",
                            )
                        if self._limit_violations(instance.last_metrics, limits):
                            raise DomainError(
                                "worker_resource_limit_exceeded",
                                "latest host metrics do not permit admission",
                            )
                        occupied = session.execute(
                            select(func.count())
                            .select_from(ExecutionLease)
                            .where(
                                ExecutionLease.worker_id == worker.id,
                                ExecutionLease.status == "active",
                            )
                        ).scalar_one()
                        if limits["slots"] < 1 or occupied >= worker.resource_limits["slots"]:
                            raise DomainError(
                                "resource_slot_exceeded", "no execution slot available"
                            )
                        rows = session.execute(
                            select(WorkerPoolQueue)
                            .where(
                                WorkerPoolQueue.project_id == project_id,
                                WorkerPoolQueue.status == "queued",
                            )
                            .order_by(
                                WorkerPoolQueue.enqueued_at,
                                WorkerPoolQueue.id,
                            )
                        ).scalars().all()
                        fairness = self._fairness_state(session, project_id)
                        v2_mode = bool(
                            required_capabilities
                            or node_id
                            or daemon_instance_id
                            or agent_instance_id
                            or profile_id
                            or mandate_id
                            or executor_kind
                            or model_id
                            or env_fingerprint
                            or priority_band
                            or required_tools
                        )
                        if not v2_mode and max_candidates:
                            rows = rows[:max_candidates]
                        bindings: dict[str, dict] = {}
                        eligible: list[WorkerPoolQueue] = []
                        for row in rows:
                            task = session.get(Task, row.task_id)
                            if task is None or task.lifecycle_status != "ready":
                                continue
                            if task.current_revision_id != row.revision_id:
                                continue
                            if not v2_mode:
                                eligible.append(row)
                                continue
                            binding = self._claim_candidate_binding(
                                session,
                                task=task,
                                revision_id=row.revision_id,
                                project_id=project_id,
                                profile_id=profile_id,
                                mandate_id=mandate_id,
                                agent_instance_id=agent_instance_id,
                                executor_kind=executor_kind,
                            )
                            if binding is None:
                                continue
                            if model_id is None or env_fingerprint is None:
                                continue
                            required_caps = list(required_capabilities or [])
                            decision = self._decide_capability(
                                session,
                                actor=actor,
                                task=task,
                                revision_id=row.revision_id,
                                profile_id=binding["profile_id"],
                                mandate_id=binding["mandate_id"],
                                node_id=node_id or worker.id,
                                daemon_instance_id=instance_id,
                                executor_kind=binding["executor_kind"],
                                model_id=model_id,
                                model_capabilities=list(model_capabilities or []),
                                available_tools=list(available_tools or []),
                                env_fingerprint=env_fingerprint,
                                required_capabilities=required_caps,
                                required_tools=required_tools,
                                agent_instance_id=binding["agent_instance_id"],
                            )
                            if decision["verdict"] != "admitted":
                                denied_decisions.append(
                                    {
                                        "task_id": task.id,
                                        "revision_id": row.revision_id,
                                        "profile_id": binding["profile_id"],
                                        "agent_instance_id": binding[
                                            "agent_instance_id"
                                        ],
                                        "mandate_id": binding["mandate_id"],
                                        "executor_kind": binding["executor_kind"],
                                        "model_id": model_id,
                                        "env_fingerprint": env_fingerprint,
                                        "required_capabilities": required_caps,
                                        "decision": decision,
                                        "actor": actor,
                                    }
                                )
                                continue
                            if budget is not None:
                                try:
                                    self._reserve_budget_locked(
                                        session,
                                        actor,
                                        envelope_id=binding["envelope_id"],
                                        mandate_id=binding["mandate_id"],
                                        expected_mandate_version=binding[
                                            "mandate_version"
                                        ],
                                        agent_instance_id=binding["agent_instance_id"],
                                        session_id=binding["session_id"],
                                        executor_kind=binding["executor_kind"],
                                        bound_enforcement_mode=budget.get(
                                            "bound_enforcement_mode", "native_hard_cap"
                                        ),
                                        bound_tokens=budget.get("bound_tokens", 1),
                                        slots=budget.get("slots", 1),
                                        calls=budget.get("calls", 1),
                                        bound_cost_micros=budget.get(
                                            "bound_cost_micros", 0
                                        ),
                                        dry_run=True,
                                    )
                                except DomainError as exc:
                                    if exc.code in {
                                        "budget_exceeded",
                                        "parent_budget_exceeded",
                                        "budget_conservative_hold_blocked",
                                    }:
                                        continue
                                    raise
                            elif not self._candidate_budget_available(session, binding):
                                continue
                            bindings[row.id] = binding
                            eligible.append(row)
                        if not eligible:
                            raise DomainError(
                                "no_eligible_queued_task",
                                "no eligible queued task",
                                409,
                            )
                        oldest_background = next(
                            (row for row in eligible if row.priority_band == "background"),
                            None,
                        )
                        promote_background = False
                        if oldest_background is not None:
                            waited = self._queue_wait_seconds(oldest_background)
                            promote_background = (
                                fairness.consecutive_non_background_dispatches
                                >= fairness.max_non_background_streak
                                or waited >= fairness.background_max_wait_seconds
                            )
                        while eligible:
                            if promote_background and oldest_background in eligible:
                                row = oldest_background
                                promoted = True
                            else:
                                row = min(
                                    eligible,
                                    key=lambda item: (
                                        PRIORITY_BAND_ORDER.get(item.priority_band, 1),
                                        item.enqueued_at,
                                        item.id,
                                    ),
                                )
                                promoted = False
                            binding = bindings.get(row.id)
                            try:
                                bundle = self._acquire_lease_locked(
                                    session,
                                    actor,
                                    row.task_id,
                                    worker_id=worker.id,
                                    worker_instance_id=instance_id,
                                    revision_id=row.revision_id,
                                    ttl_seconds=ttl_seconds,
                                    idempotency_key=f"{idempotency_key or 'queue'}:{row.id}",
                                    agent_instance_id=(
                                        binding["agent_instance_id"]
                                        if binding is not None
                                        else (budget or {}).get("agent_instance_id")
                                    ),
                                    session_id=(
                                        binding["session_id"]
                                        if binding is not None
                                        else (budget or {}).get("session_id")
                                    ),
                                    mandate_id=(
                                        binding["mandate_id"]
                                        if binding is not None
                                        else (budget or {}).get("mandate_id")
                                    ),
                                )
                            except DomainError as exc:
                                if exc.code in QUEUE_SKIP_CODES:
                                    eligible.remove(row)
                                    if row is oldest_background:
                                        oldest_background = next(
                                            (
                                                item
                                                for item in eligible
                                                if item.priority_band == "background"
                                            ),
                                            None,
                                        )
                                        if oldest_background is None:
                                            promote_background = False
                                        else:
                                            promote_background = (
                                                fairness.consecutive_non_background_dispatches
                                                >= fairness.max_non_background_streak
                                                or self._queue_wait_seconds(
                                                    oldest_background
                                                )
                                                >= fairness.background_max_wait_seconds
                                            )
                                    continue
                                raise
                            row.status = "claimed"
                            row.claimed_lease_id = bundle["lease"]["lease_id"]
                            row.claimed_by_worker_id = worker.id
                            row.version += 1
                            if row.priority_band == "background":
                                if promoted:
                                    row.starvation_promoted = 1
                                fairness.consecutive_non_background_dispatches = 0
                                fairness.last_background_dispatched_at = now()
                            else:
                                fairness.consecutive_non_background_dispatches += 1
                            fairness.version += 1
                            fairness.updated_at = now()
                            reservation = None
                            if budget is not None:
                                if binding is not None:
                                    reserve_budget = {
                                        "envelope_id": binding["envelope_id"],
                                        "mandate_id": binding["mandate_id"],
                                        "expected_mandate_version": binding[
                                            "mandate_version"
                                        ],
                                        "agent_instance_id": binding[
                                            "agent_instance_id"
                                        ],
                                        "session_id": binding["session_id"],
                                        "executor_kind": binding["executor_kind"],
                                        "bound_enforcement_mode": budget.get(
                                            "bound_enforcement_mode", "native_hard_cap"
                                        ),
                                        "bound_tokens": budget.get("bound_tokens", 1),
                                        "slots": budget.get("slots", 1),
                                        "calls": budget.get("calls", 1),
                                        "bound_cost_micros": budget.get(
                                            "bound_cost_micros", 0
                                        ),
                                    }
                                else:
                                    reserve_budget = dict(budget)
                                reservation = self._reserve_budget_locked(
                                    session,
                                    actor,
                                    lease_id=bundle["lease"]["lease_id"],
                                    attempt_id=bundle["attempt"]["id"],
                                    **reserve_budget,
                                )
                                lease_row = session.get(
                                    ExecutionLease, bundle["lease"]["lease_id"]
                                )
                                if lease_row is not None and reservation is not None:
                                    lease_row.budget_reservation_id = reservation[
                                        "reservation"
                                    ]["id"]
                                    lease_row.mandate_id = reserve_budget.get(
                                        "mandate_id"
                                    )
                            self._audit(
                                session,
                                actor_type=actor.actor_type,
                                actor_id=actor.actor_id,
                                action="worker.pool.claim.intent",
                                object_type="worker_pool_queue",
                                object_id=row.id,
                                project_id=project_id,
                                payload={
                                    "task_id": row.task_id,
                                    "lease_id": row.claimed_lease_id,
                                    "fencing_token": bundle["lease"]["fencing_token"],
                                    "budget_reservation_id": (
                                        reservation["reservation"]["id"]
                                        if reservation
                                        else None
                                    ),
                                },
                            )
                            captured.update(
                                {
                                    "task_id": row.task_id,
                                    "lease_id": bundle["lease"]["lease_id"],
                                    "attempt_id": bundle["attempt"]["id"],
                                    "revision_id": row.revision_id,
                                    "epoch": bundle["lease"]["fencing_token"],
                                    "fencing_token": bundle["lease"]["fencing_token"],
                                    "entry_id": row.id,
                                    "reservation_id": (
                                        reservation["reservation"]["id"]
                                        if reservation
                                        else None
                                    ),
                                    "budget": dict(budget) if budget else None,
                                }
                            )
                            session.flush()
                            return {
                                "claimed": {
                                    "lease": bundle["lease"],
                                    "attempt": bundle["attempt"],
                                    "entry": self._queue_entry(row),
                                    "budget": reservation,
                                },
                                "reason": None,
                            }
                        raise DomainError(
                            "no_eligible_queued_task",
                            "no eligible queued task",
                            409,
                        )

                    scope = (
                        f"worker.pool.claim.v2:{project_id}:{worker.id}:{instance_id}"
                    )
                    result = self._idempotent(
                        session,
                        scope,
                        idempotency_key,
                        payload,
                        action,
                    )
            if result.get("claimed") is not None and captured:
                try:
                    self._invoke_executor_capability(
                        (captured.get("budget") or {}).get("executor_kind")
                    )
                except Exception:
                    with self.database.core_transaction():
                        with self.database.session() as session, session.begin():
                            self._compensate_claim(
                                session, captured, "executor_capability_failed"
                            )
                            self._audit(
                                session,
                                actor_type=actor.actor_type,
                                actor_id=actor.actor_id,
                                action="worker.pool.claim.executor_failed",
                                object_type="worker_pool_queue",
                                object_id=captured["entry_id"],
                                project_id=project_id,
                                payload={"reason": "executor_capability_failed"},
                            )
                            self._drop_idempotency(
                                session, scope, idempotency_key
                            )
                    raise
                failure = None
                with self.database.core_transaction():
                    with self.database.session() as session, session.begin():
                        task = session.get(Task, captured["task_id"])
                        lease = session.get(ExecutionLease, captured["lease_id"])
                        code, status_code = self._claim_t2_violation(
                            session, task, lease, captured
                        )
                        if code is not None:
                            self._compensate_claim(session, captured, code)
                            self._audit(
                                session,
                                actor_type=actor.actor_type,
                                actor_id=actor.actor_id,
                                action="worker.pool.claim.conservative_held",
                                object_type="worker_pool_queue",
                                object_id=captured["entry_id"],
                                project_id=project_id,
                                payload={"reason": code},
                            )
                            self._drop_idempotency(
                                session, scope, idempotency_key
                            )
                            failure = DomainError(
                                code, f"claim recheck failed: {code}", status_code
                            )
                        else:
                            self._audit(
                                session,
                                actor_type=actor.actor_type,
                                actor_id=actor.actor_id,
                                action="worker.pool.claimed",
                                object_type="worker_pool_queue",
                                object_id=captured["entry_id"],
                                project_id=project_id,
                                payload={
                                    "task_id": captured["task_id"],
                                    "lease_id": captured["lease_id"],
                                    "fencing_token": captured["fencing_token"],
                                    "budget_reservation_id": captured["reservation_id"],
                                },
                            )
                            self._task_event(
                                session,
                                task_id=captured["task_id"],
                                event_type="worker.pool.claimed",
                                actor_id=actor.actor_id,
                                payload={
                                    "entry_id": captured["entry_id"],
                                    "lease_id": captured["lease_id"],
                                },
                            )
                            session.flush()
                if failure is not None:
                    self._record_rejection(
                        actor,
                        "worker.pool.claim",
                        "worker_instance",
                        instance_id,
                        failure.code,
                    )
                    raise failure
            return result
        except IntegrityError as exc:
            raise DomainError("lease_conflict", "concurrent composite claim") from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError("lease_conflict", "concurrent composite claim") from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "worker.pool.claim", "worker_instance", instance_id, exc.code
            )
            raise

        finally:
            self._persist_capability_denials(denied_decisions)

    def register_controlled_merge_v2(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        """两阶段复合受控合并：T1 提交合并意向并释放写锁 → 外部 Git/CI
        适配器调用（期间不持 SQLite 写事务）→ T2 新事务复核 revision/base/
        head/Mandate 后原子写 merge_records、tasks 与审计；复核失败进入
        conservative_held 且不写成功跃迁。"""
        self._verify_kernel_gate()
        captured: dict = {}
        request_payload = {
            "task_id": task_id,
            "actor_id": actor.actor_id,
            "payload": payload,
        }
        try:
            with self.database.core_transaction():
                with self.database.session() as session, session.begin():
                    task = self._require(session, Task, task_id, "task")
                    self._authorize(session, actor, "merge.record.create", task.project_id)
                    scope = (
                        f"merge.record.v2:{task.project_id}:{actor.actor_id}:{task_id}"
                    )
                    captured["scope"] = scope

                    def action():
                        if task.lifecycle_status not in {"test_passed", "merge_pending"}:
                            raise DomainError(
                                "merge_gate_not_ready",
                                "task is not in a mergeable state (Merge Gate)",
                                409,
                            )
                        if (
                            payload.get("expected_revision_no") != task.current_revision_no
                            or not task.current_revision_id
                        ):
                            raise DomainError(
                                "stale_revision", "revision is not current", 409
                            )
                        delivery = session.get(GitDelivery, payload.get("delivery_id"))
                        if delivery is None or delivery.task_id != task_id:
                            raise DomainError("not_found", "delivery not found", 404)
                        if delivery.revision_id != task.current_revision_id:
                            raise DomainError(
                                "delivery_mismatch", "delivery revision is not current", 409
                            )
                        if payload.get("head_sha") != delivery.head_sha:
                            raise DomainError(
                                "head_sha_mismatch", "head_sha does not match delivery", 409
                            )
                        if payload.get("expected_base_sha") != delivery.base_sha:
                            raise DomainError(
                                "base_sha_mismatch", "base_sha does not match delivery", 409
                            )
                        if payload.get("xingbu_verdict") != "passed":
                            raise DomainError(
                                "merge_gate_rejected",
                                "Merge Gate verdict is not passed",
                                403,
                            )
                        ci_summary = payload.get("ci_check_summary")
                        if not isinstance(ci_summary, str) or not ci_summary.strip():
                            raise DomainError(
                                "validation_error", "ci_check_summary is required", 422
                            )
                        level = payload.get("merge_level")
                        if level not in {"M1", "M2", "M3"}:
                            raise DomainError(
                                "validation_error", "merge_level is invalid", 422
                            )
                        approval_ref = payload.get("m3_approval_ref")
                        if level == "M3":
                            if not isinstance(approval_ref, str) or not approval_ref.strip():
                                raise DomainError(
                                    "validation_error", "M3 approval_ref is required", 422
                                )
                            approval_ref = approval_ref.strip()
                        else:
                            approval_ref = None
                        merge_sha = payload.get("merge_sha")
                        mandate = self._active_task_mandate(session, task)
                        captured.update(
                            {
                                "task_id": task_id,
                                "project_id": task.project_id,
                                "delivery_id": delivery.id,
                                "revision_id": task.current_revision_id,
                                "revision_no": task.current_revision_no,
                                "base_sha": delivery.base_sha,
                                "head_sha": delivery.head_sha,
                                "target_branch": payload.get("target_branch")
                                or delivery.branch_name,
                                "repo_path": delivery.worktree_ref,
                                "merge_sha": merge_sha,
                                "merge_level": level,
                                "approval_ref": approval_ref,
                                "ci_summary": ci_summary,
                                "mandate_id": (
                                    mandate.id if mandate is not None else None
                                ),
                                "mandate_version": (
                                    mandate.mandate_version
                                    if mandate is not None
                                    else None
                                ),
                            }
                        )
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="merge.record.intent",
                            object_type="merge_record",
                            object_id=f"intent:{delivery.id}",
                            project_id=task.project_id,
                            payload={
                                "task_id": task_id,
                                "delivery_id": delivery.id,
                                "revision_no": task.current_revision_no,
                                "base_sha": delivery.base_sha,
                                "head_sha": delivery.head_sha,
                                "merge_level": level,
                                "mandate_id": (
                                    mandate.id if mandate is not None else None
                                ),
                            },
                        )
                        session.flush()
                        return {
                            "merge_pending": True,
                            "task_id": task_id,
                            "delivery_id": delivery.id,
                            "revision_no": task.current_revision_no,
                        }

                    result = self._idempotent(
                        session,
                        scope,
                        idempotency_key,
                        request_payload,
                        action,
                    )
            if not result.get("merge_pending"):
                return result
            external_failure = None
            external_merge_sha = None
            try:
                external_merge_sha = self._call_git_ci_merge(captured, payload)
            except DomainError as exc:
                external_failure = exc
            except Exception as exc:
                external_failure = DomainError(
                    "merge_gate_rejected",
                    f"external merge adapter failed: {exc}",
                    503,
                )
            failure = None
            with self.database.core_transaction():
                with self.database.session() as session, session.begin():
                    task = session.get(Task, captured["task_id"])
                    delivery = session.get(GitDelivery, captured["delivery_id"])
                    if external_failure is not None:
                        code, status_code = (
                            external_failure.code,
                            external_failure.status_code,
                        )
                    else:
                        code, status_code = self._merge_t2_violation(
                            session, task, delivery, captured
                        )
                    if code is not None:
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="merge.record.conservative_held",
                            object_type="merge_record",
                            object_id=captured["delivery_id"],
                            project_id=captured["project_id"],
                            payload={"reason": code},
                        )
                        self._drop_idempotency(
                            session, captured["scope"], idempotency_key
                        )
                        failure = external_failure or DomainError(
                            code,
                            f"merge recheck failed: {code}",
                            status_code,
                        )
                    else:
                        record = MergeRecord(
                            id=new_id("MRG"),
                            project_id=task.project_id,
                            task_id=task_id,
                            revision_id=captured["revision_id"],
                            revision_no=captured["revision_no"],
                            delivery_id=delivery.id,
                            merge_level=captured["merge_level"],
                            target_branch=captured["target_branch"],
                            expected_base_sha=captured["base_sha"],
                            head_sha=captured["head_sha"],
                            merge_sha=external_merge_sha or payload.get("merge_sha"),
                            xingbu_review_ref=payload.get("xingbu_review_ref"),
                            xingbu_verdict="passed",
                            ci_check_summary=captured["ci_summary"],
                            m3_approval_ref=captured["approval_ref"],
                            merged_by=actor.actor_id,
                            merge_sha256=payload.get("merge_sha256"),
                            idempotency_key=idempotency_key or "",
                            created_at=now(),
                        )
                        session.add(record)
                        session.flush()
                        task.lifecycle_status = "merged"
                        task.merge_status = "merged"
                        task.updated_at = now()
                        task.version += 1
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="merge.recorded",
                            object_type="merge_record",
                            object_id=record.id,
                            project_id=task.project_id,
                            payload={
                                "task_id": task_id,
                                "delivery_id": delivery.id,
                                "merge_level": captured["merge_level"],
                            },
                        )
                        self._task_event(
                            session,
                            task_id=task_id,
                            event_type="merge.recorded",
                            actor_id=actor.actor_id,
                            payload={"merge_record_id": record.id},
                        )
                        session.flush()
                        result = {
                            "merge": {
                                "merge_id": record.id,
                                "task_id": record.task_id,
                                "revision_id": record.revision_id,
                                "delivery_id": record.delivery_id,
                                "merge_level": record.merge_level,
                                "merge_sha": record.merge_sha,
                            },
                            "task": _task(task),
                        }
                        self._update_idempotent_response(
                            session, captured["scope"], idempotency_key, result
                        )
            if failure is not None:
                self._record_rejection(
                    actor, "merge.record.create", "task", task_id, failure.code
                )
                raise failure
            return result
        except IntegrityError as exc:
            raise DomainError("conflict", "merge record conflicts", 409) from exc
        except DomainError as exc:
            self._record_rejection(
                actor, "merge.record.create", "task", task_id, exc.code
            )
            raise

    def claim_next(
        self,
        actor: ActorContext,
        instance_id: str,
        *,
        project_id: str,
        ttl_seconds: int | None,
        max_candidates: int | None,
        idempotency_key: str | None,
    ) -> dict:
        self._verify_kernel_gate()
        payload = {
            "instance_id": instance_id,
            "project_id": project_id,
            "ttl_seconds": ttl_seconds,
            "max_candidates": max_candidates,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                instance = self._require(session, WorkerInstance, instance_id, "worker instance")
                self._require(session, Project, project_id, "project")
                self._authorize(session, actor, "worker.pool.claim", project_id)
                worker = self._require(session, Worker, instance.worker_id, "worker")
                self._check_worker_owner(session, actor, worker)
                self._require_project_worker(session, actor, project_id)
                session.execute(
                    update(Worker)
                    .where(Worker.id == worker.id)
                    .values(version=Worker.version)
                )

                def action():
                    self._assert_not_superseded(session, instance)
                    if instance.status == "paused":
                        raise DomainError("worker_paused", "worker instance is paused")
                    if instance.status == "resource_exceeded":
                        raise DomainError(
                            "worker_resource_limit_exceeded", "worker instance is over limits"
                        )
                    if instance.status != "online" or not self._instance_fresh(instance):
                        raise DomainError("worker_unavailable", "worker instance is unavailable")
                    limits = self._effective_limits(
                        worker.resource_limits, instance.resource_limits
                    )
                    if not set(RESOURCE_LIMIT_UNITS) <= set(limits):
                        raise DomainError(
                            "worker_resource_limit_exceeded",
                            "worker resource configuration is incomplete",
                        )
                    if self._limit_violations(instance.last_metrics, limits):
                        raise DomainError(
                            "worker_resource_limit_exceeded",
                            "latest host metrics do not permit admission",
                        )
                    occupied = session.execute(
                        select(func.count()).select_from(ExecutionLease).where(
                            ExecutionLease.worker_id == worker.id,
                            ExecutionLease.status == "active",
                        )
                    ).scalar_one()
                    if limits["slots"] < 1 or occupied >= worker.resource_limits["slots"]:
                        raise DomainError("resource_slot_exceeded", "no execution slot available")
                    rows = session.execute(
                        select(WorkerPoolQueue)
                        .where(
                            WorkerPoolQueue.project_id == project_id,
                            WorkerPoolQueue.status == "queued",
                        )
                        .order_by(
                            WorkerPoolQueue.priority,
                            WorkerPoolQueue.enqueued_at,
                            WorkerPoolQueue.id,
                        )
                        .limit(max_candidates or 5)
                    ).scalars().all()
                    for row in rows:
                        task = session.get(Task, row.task_id)
                        if task is None or task.lifecycle_status != "ready":
                            continue
                        if task.current_revision_id != row.revision_id:
                            continue
                        try:
                            bundle = self._acquire_lease_locked(
                                session,
                                actor,
                                row.task_id,
                                worker_id=worker.id,
                                worker_instance_id=instance_id,
                                revision_id=row.revision_id,
                                ttl_seconds=ttl_seconds,
                                idempotency_key=f"{idempotency_key or 'queue'}:{row.id}",
                            )
                        except DomainError as exc:
                            if exc.code in QUEUE_SKIP_CODES:
                                continue
                            raise
                        row.status = "claimed"
                        row.claimed_lease_id = bundle["lease"]["lease_id"]
                        row.claimed_by_worker_id = worker.id
                        row.version += 1
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="worker.pool.claimed",
                            object_type="worker_pool_queue",
                            object_id=row.id,
                            project_id=project_id,
                            payload={
                                "task_id": row.task_id,
                                "lease_id": row.claimed_lease_id,
                                "fencing_token": bundle["lease"]["fencing_token"],
                            },
                        )
                        self._task_event(
                            session,
                            task_id=row.task_id,
                            event_type="worker.pool.claimed",
                            actor_id=actor.actor_id,
                            payload={
                                "entry_id": row.id,
                                "lease_id": row.claimed_lease_id,
                            },
                        )
                        session.flush()
                        return {
                            "claimed": {
                                "lease": bundle["lease"],
                                "attempt": bundle["attempt"],
                                "entry": self._queue_entry(row),
                            },
                            "reason": None,
                        }
                    return {"claimed": None, "reason": "empty"}

                return self._idempotent(
                    session,
                    f"worker.pool.claim:{project_id}:{worker.id}:{instance_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except IntegrityError as exc:
            raise DomainError("lease_conflict", "concurrent queue claim") from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError("lease_conflict", "concurrent queue claim") from exc
            raise
        except DomainError as exc:
            self._record_rejection(actor, "worker.pool.claim", "worker_instance", instance_id, exc.code)
            raise

    def _cancel_queued_for_task(
        self, session: Session, task: Task, *, reason: str, actor_id: str
    ) -> None:
        rows = session.execute(
            select(WorkerPoolQueue).where(
                WorkerPoolQueue.task_id == task.id,
                WorkerPoolQueue.status == "queued",
            )
        ).scalars().all()
        for row in rows:
            row.status = "cancelled"
            row.cancel_reason = reason
            row.version += 1
            self._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="worker.pool.cancelled",
                object_type="worker_pool_queue",
                object_id=row.id,
                project_id=task.project_id,
                payload={"task_id": task.id, "reason": reason},
            )
            self._task_event(
                session,
                task_id=task.id,
                event_type="worker.pool.cancelled",
                actor_id=actor_id,
                payload={"entry_id": row.id, "reason": reason},
            )

    def _requeue_after_reclaim(
        self, session: Session, task: Task, lease: ExecutionLease, reason: str
    ) -> None:
        prior = session.execute(
            select(WorkerPoolQueue)
            .where(
                WorkerPoolQueue.task_id == task.id,
                WorkerPoolQueue.status == "claimed",
                WorkerPoolQueue.claimed_lease_id == lease.lease_id,
            )
            .order_by(WorkerPoolQueue.version.desc())
        ).scalars().first()
        if prior is None:
            return
        prior.starvation_promoted = 0
        prior.version += 1
        existing = session.execute(
            select(WorkerPoolQueue.id).where(
                WorkerPoolQueue.task_id == task.id,
                WorkerPoolQueue.status == "queued",
            )
        ).first()
        if existing is not None:
            return
        row = WorkerPoolQueue(
            id=new_id("WPQ"),
            project_id=task.project_id,
            task_id=task.id,
            revision_id=task.current_revision_id,
            revision_no=task.current_revision_no,
            priority=prior.priority,
            priority_band=prior.priority_band,
            starvation_promoted=0,
            status="queued",
            enqueued_at=prior.enqueued_at,
            claimed_lease_id=None,
            claimed_by_worker_id=None,
            cancel_reason=None,
            requeue_count=prior.requeue_count + 1,
            last_requeue_reason=reason,
            last_requeue_at=now(),
            created_by=lease.created_by,
            version=1,
        )
        session.add(row)
        self._audit(
            session,
            actor_type="system",
            actor_id="system",
            action="worker.pool.requeued",
            object_type="worker_pool_queue",
            object_id=row.id,
            project_id=task.project_id,
            payload={
                "task_id": task.id,
                "reason": reason,
                "requeue_count": row.requeue_count,
            },
        )
        self._task_event(
            session,
            task_id=task.id,
            event_type="worker.pool.requeued",
            actor_id="system",
            payload={"entry_id": row.id, "reason": reason},
        )

    def _new_revision(
        self,
        session: Session,
        actor: ActorContext,
        task: Task,
        *,
        expected_revision_no: int,
        title: str,
        goal: str,
        priority: str,
        difficulty: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        idempotency_key: str | None,
        claim_owner_id: str | None = None,
        expected_owner_version: int | None = None,
    ) -> dict:
        if task.current_revision_no != expected_revision_no:
            raise DomainError("revision_conflict", "current revision changed before this request")
        self._revoke_active_leases(
            session, task_id=task.id, reason="revision_superseded"
        )
        superseded = session.execute(
            select(TaskMandate).where(
                TaskMandate.task_id == task.id,
                TaskMandate.revision_id == task.current_revision_id,
                TaskMandate.status == "active",
            )
        ).scalars().all()
        for mandate in superseded:
            mandate.status = "superseded"
            mandate.updated_at = now()
        self._cancel_queued_for_task(
            session,
            task,
            reason="revision_superseded",
            actor_id=actor.actor_id,
        )
        new_no = expected_revision_no + 1
        revision = TaskRevision(
            id=new_id("REV"),
            task_id=task.id,
            revision_no=new_no,
            title=title,
            goal=goal,
            constraints=constraints,
            acceptance_criteria=acceptance_criteria,
            created_by=actor.actor_id,
            created_at=now(),
            content_hash=content_hash(
                {
                    "title": title,
                    "goal": goal,
                    "constraints": constraints,
                    "acceptance_criteria": acceptance_criteria,
                    "priority": priority,
                    "difficulty": difficulty,
                }
            ),
        )
        session.add(revision)
        session.flush()
        values = {
            "title": title,
            "goal": goal,
            "priority": priority,
            "difficulty": difficulty,
            "current_revision_id": revision.id,
            "current_revision_no": new_no,
            "version": Task.version + 1,
            "updated_at": now(),
        }
        where_clause = [
            Task.id == task.id,
            Task.current_revision_no == expected_revision_no,
            Task.version == task.version,
        ]
        if claim_owner_id is not None:
            values["current_owner_id"] = claim_owner_id
            values["owner_actor_id"] = claim_owner_id
            values["owner_version"] = Task.owner_version + 1
            if expected_owner_version is not None:
                where_clause.append(Task.owner_version == expected_owner_version)
        result = session.execute(update(Task).where(*where_clause).values(**values))
        if result.rowcount != 1:
            raise DomainError("revision_conflict", "current revision changed before this request")
        session.refresh(task)
        self._task_event(
            session,
            task_id=task.id,
            event_type="revision.created",
            actor_id=actor.actor_id,
            payload={"revision_id": revision.id, "revision_no": new_no},
            idempotency_key=idempotency_key,
        )
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="revision.created",
            object_type="task",
            object_id=task.id,
            project_id=task.project_id,
            payload={"revision_no": new_no},
        )
        session.flush()
        return {"revision": _revision(revision), "task": _task(task)}

    def create_task(
        self,
        actor: ActorContext,
        *,
        project_id: str,
        title: str,
        goal: str,
        priority: str,
        difficulty: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        target_merge_risk: str | None = None,
        target_release_risk: str | None = None,
        merge_level: str | None = None,
        release_level: str | None = None,
        origin_type: str | None = None,
        origin_ref: str | None = None,
        current_owner_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        resolved_origin_type = origin_type or "human"
        if resolved_origin_type not in ("human", "agent_event", "subtask", "bug_case"):
            raise DomainError("validation_error", "invalid origin_type", 422)
        merge_risk = target_merge_risk or "M1"
        release_risk = target_release_risk or "R0"
        difficulty = _normalize_legacy_difficulty(difficulty)
        _validate_dmr_fields(
            difficulty=difficulty,
            target_merge_risk=merge_risk,
            target_release_risk=release_risk,
            merge_level=merge_level,
            release_level=release_level,
        )
        payload = {
            "project_id": project_id,
            "title": title,
            "goal": goal,
            "priority": priority,
            "difficulty": difficulty,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "target_merge_risk": merge_risk,
            "target_release_risk": release_risk,
            "origin_type": resolved_origin_type,
            "origin_ref": origin_ref,
            "current_owner_id": current_owner_id,
            "created_by": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "task.create", project_id)

            def action():
                self._require(session, Project, project_id, "project")
                actor_identity = session.get(AgentIdentity, actor.actor_id)
                initiator_id = None
                if (
                    resolved_origin_type == "human"
                    and actor_identity is not None
                    and actor_identity.kind == "human"
                ):
                    initiator_id = actor.actor_id
                resolved_owner_id = current_owner_id
                if resolved_owner_id is None and initiator_id is not None:
                    resolved_owner_id = initiator_id
                task = Task(
                    id=new_id("TASK"),
                    project_id=project_id,
                    title=title,
                    goal=goal,
                    priority=priority,
                    difficulty=difficulty,
                    priority_band=LEGACY_TO_PRIORITY_BAND.get(priority, "normal"),
                    target_merge_risk=merge_risk,
                    target_release_risk=release_risk,
                    lifecycle_status="draft",
                    execution_status="pending",
                    test_status="pending",
                    merge_status="not_applicable",
                    build_status="not_applicable",
                    release_status="not_applicable",
                    acceptance_status="pending",
                    created_by=actor.actor_id,
                    owner_actor_id=resolved_owner_id,
                    initiator_id=initiator_id,
                    current_owner_id=resolved_owner_id,
                    origin_type=resolved_origin_type,
                    origin_ref=origin_ref,
                    owner_version=1,
                    current_revision_id=None,
                    current_revision_no=0,
                    version=1,
                    created_at=now(),
                    updated_at=now(),
                )
                session.add(task)
                session.flush()
                revision = TaskRevision(
                    id=new_id("REV"),
                    task_id=task.id,
                    revision_no=1,
                    title=title,
                    goal=goal,
                    constraints=constraints,
                    acceptance_criteria=acceptance_criteria,
                    created_by=actor.actor_id,
                    created_at=now(),
                    content_hash=content_hash(
                        {
                            "title": title,
                            "goal": goal,
                            "constraints": constraints,
                            "acceptance_criteria": acceptance_criteria,
                            "priority": priority,
                            "difficulty": difficulty,
                        }
                    ),
                )
                session.add(revision)
                session.flush()
                task.current_revision_id = revision.id
                task.current_revision_no = 1
                self._task_event(
                    session,
                    task_id=task.id,
                    event_type="task.created",
                    actor_id=actor.actor_id,
                    payload={"revision_id": revision.id, "revision_no": 1},
                    idempotency_key=idempotency_key,
                )
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="task.created",
                    object_type="task",
                    object_id=task.id,
                    project_id=project_id,
                    payload={"revision_id": revision.id},
                )
                session.flush()
                return {"task": _task(task), "revision": _revision(revision)}
            return self._idempotent(session, "task.create", idempotency_key, payload, action)

    def list_tasks(
        self,
        actor: ActorContext,
        *,
        project_id: str | None,
        lifecycle_status: str | None,
        limit: int,
        offset: int,
    ) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "task.list", project_id)
            query = select(Task)
            if project_id is not None:
                query = query.where(Task.project_id == project_id)
            elif actor.actor_type != SUPREME:
                memberships = session.execute(
                    select(ProjectMembership.project_id).where(
                        ProjectMembership.actor_id == actor.actor_id
                    )
                ).scalars().all()
                if not memberships:
                    return []
                query = query.where(Task.project_id.in_(memberships))
            if lifecycle_status is not None:
                query = query.where(Task.lifecycle_status == lifecycle_status)
            rows = session.execute(
                query.order_by(Task.created_at).offset(offset).limit(limit)
            ).scalars().all()
            return [_task(row) for row in rows]

    def get_task(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task.project_id)
            result = _task(task)
            if task.current_revision_id:
                revision = session.get(TaskRevision, task.current_revision_id)
                result["revision"] = _revision(revision) if revision else None
            else:
                result["revision"] = None
            return result

    def get_task_delivery_summary(self, actor: ActorContext, task_id: str) -> dict:
        """契约 §4.3：``DeliverySummary`` 权威只读投影。

        可用性、门禁、风险与证据全部取自权威账本；``try_entry`` 仅当权威
        门禁全通过且存在真实部署记录时给出，否则 ``unavailable_reason``
        必填，两者严格互斥。模型或备注自述不得覆盖门禁结论。
        """
        from . import xingbu

        with self.database.session() as session:
            self._precheck_actor_type(actor, "delivery.summary.read")
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "delivery.summary.read", task.project_id)

            delivery = session.execute(
                select(GitDelivery)
                .where(
                    GitDelivery.task_id == task.id,
                    GitDelivery.revision_id == task.current_revision_id,
                )
                .order_by(GitDelivery.created_at.desc(), GitDelivery.id.desc())
            ).scalars().first()

            generated_at = now()
            risk_warnings = [
                "外部分支保护未配置，已按 ADR-09_FINAL 后移至 Phase 6；当前状态不得视为 PASS。"
            ]
            authority = {
                "read_only": True,
                "sources": [
                    "git_deliveries",
                    "ci_check_results",
                    "merge_records",
                    "merge_approvals",
                    "acceptance_reviews",
                    "release_builds",
                    "release_deployments",
                    "environment_active_releases",
                    "release_approvals",
                ],
            }

            if delivery is None:
                risk_warnings.append("当前无已验证可试用入口：no_delivery_record")
                return {
                    "task_id": task.id,
                    "delivery_id": None,
                    "artifact_ref": None,
                    "build_ref": None,
                    "source_revision": None,
                    "plain_summary": "该任务尚无交付记录。",
                    "diff_stat": {
                        "changed_files": 0,
                        "diff_summary": "",
                        "file_list": [],
                    },
                    "machine_status_badge": (
                        "0 个文件变更 · 尚无自动检查记录 · 合并门禁未评估"
                    ),
                    "try_entry": None,
                    "unavailable_reason": "no_delivery_record",
                    "risk_plain_warning": risk_warnings,
                    "evidence_refs": [],
                    "external_branch_protection_status": "DEFERRED_TO_PHASE_6",
                    "ci_checks": {
                        "total": 0,
                        "passed": 0,
                        "failed": 0,
                        "pending": 0,
                        "all_passed": False,
                    },
                    "merge_status": {
                        "merged": False,
                        "merge_id": None,
                        "merge_sha": None,
                        "merge_level": None,
                    },
                    "m3_approval_status": "not_required",
                    "review_status": "missing",
                    "r3_approval_status": "not_required",
                    "gate": {
                        "allowed": False,
                        "reasons": ["missing_delivery_record"],
                    },
                    "available": False,
                    "generated_at": generated_at,
                    "authority": authority,
                }

            changed = list(delivery.changed_files or [])
            ci_rows = session.execute(
                select(CiCheckResult)
                .where(
                    CiCheckResult.delivery_id == delivery.id,
                    CiCheckResult.head_sha == delivery.head_sha,
                )
                .order_by(CiCheckResult.created_at, CiCheckResult.id)
            ).scalars().all()
            ci_passed = sum(1 for row in ci_rows if row.status == "passed")
            ci_failed = sum(1 for row in ci_rows if row.status == "failed")
            ci_pending = sum(1 for row in ci_rows if row.status == "pending")
            ci_all_passed = bool(ci_rows) and ci_passed == len(ci_rows)

            reasons, latest_review = xingbu.evaluate_merge_gate(
                self,
                session,
                task,
                expected_revision_no=task.current_revision_no,
                base_sha=delivery.base_sha,
                head_sha=delivery.head_sha,
            )
            requirements = evaluate_multimodule_requirements(session, delivery)
            if latest_review is not None:
                reasons.extend(
                    module_gate_reasons(session, delivery, latest_review.id)
                )

            effective_merge = self._effective_merge_risk(session, task, delivery)
            m3_required = effective_merge == "M3" or (
                requirements["min_merge_tier"] == "M3"
                and bool(requirements["matched_modules"])
            )
            if m3_required:
                m3_codes = m3_approval_reasons(
                    session, delivery, task.current_revision_no
                )
                if "m3_approval_stale" in m3_codes:
                    m3_status = "stale"
                elif "m3_approval_missing" in m3_codes:
                    m3_status = "missing"
                else:
                    m3_status = "approved"
                reasons.extend(m3_codes)
            else:
                m3_status = "not_required"

            if not ci_all_passed:
                reasons.append("ci_checks_not_passed")
            reasons = list(dict.fromkeys(reasons))
            gate_allowed = not reasons

            merge = session.execute(
                select(MergeRecord)
                .where(MergeRecord.delivery_id == delivery.id)
                .order_by(MergeRecord.created_at.desc(), MergeRecord.id.desc())
            ).scalars().first()

            build = session.execute(
                select(ReleaseBuild)
                .where(
                    ReleaseBuild.project_id == task.project_id,
                    ReleaseBuild.git_commit_sha == delivery.head_sha,
                )
                .order_by(ReleaseBuild.created_at.desc(), ReleaseBuild.id.desc())
            ).scalars().first()
            deployment = None
            if build is not None:
                deployment = session.execute(
                    select(ReleaseDeployment)
                    .where(
                        ReleaseDeployment.project_id == task.project_id,
                        ReleaseDeployment.build_id == build.id,
                    )
                    .order_by(
                        ReleaseDeployment.deployed_at.desc(),
                        ReleaseDeployment.id.desc(),
                    )
                ).scalars().first()

            active_release = None
            r3_approval = None
            r3_required = task.target_release_risk == "R3" or (
                deployment is not None
                and (
                    deployment.target_env == "production"
                    or deployment.release_level == "R3"
                )
            )
            if deployment is not None and build is not None:
                active_release = session.execute(
                    select(EnvironmentActiveRelease).where(
                        EnvironmentActiveRelease.project_id == task.project_id,
                        EnvironmentActiveRelease.target_env == deployment.target_env,
                        EnvironmentActiveRelease.active_build_id == build.id,
                        EnvironmentActiveRelease.active_deployment_id == deployment.id,
                    )
                ).scalars().first()
                if r3_required:
                    r3_approval = session.execute(
                        select(ReleaseApproval)
                        .where(
                            ReleaseApproval.project_id == task.project_id,
                            ReleaseApproval.build_id == build.id,
                            ReleaseApproval.artifact_sha256 == build.artifact_sha256,
                            ReleaseApproval.target_env == deployment.target_env,
                            ReleaseApproval.release_level == "R3",
                        )
                        .order_by(
                            ReleaseApproval.created_at.desc(),
                            ReleaseApproval.id.desc(),
                        )
                    ).scalars().first()
            r3_status = (
                "approved"
                if r3_approval is not None
                else ("missing" if r3_required else "not_required")
            )

            evidence_refs = [
                {
                    "kind": "delivery",
                    "ref": delivery.id,
                    "sha256": delivery.delivery_sha256,
                }
            ]
            for row in ci_rows:
                evidence_refs.append(
                    {"kind": "ci_check", "ref": row.id, "sha256": row.evidence_sha256}
                )
            if latest_review is not None:
                evidence_refs.append(
                    {
                        "kind": "acceptance_review",
                        "ref": latest_review.id,
                        "sha256": latest_review.evidence_sha256,
                    }
                )
            if merge is not None:
                evidence_refs.append(
                    {
                        "kind": "merge_record",
                        "ref": merge.id,
                        "sha256": merge.merge_sha256,
                    }
                )
            if build is not None:
                evidence_refs.append(
                    {
                        "kind": "release_build",
                        "ref": build.id,
                        "sha256": build.artifact_sha256,
                    }
                )
            if deployment is not None:
                evidence_refs.append(
                    {
                        "kind": "release_deployment",
                        "ref": deployment.id,
                        "sha256": deployment.artifact_sha256,
                    }
                )

            try_entry = None
            unavailable_reason = None
            if not gate_allowed:
                unavailable_reason = (
                    "authoritative_gate_denied:" + ",".join(reasons)
                )
            elif build is None:
                unavailable_reason = "no_verified_build_record"
            elif build.status != "verified" or build.signature_status != "verified":
                unavailable_reason = "build_not_verified_or_revoked"
            elif deployment is None:
                unavailable_reason = "no_verified_deployment_record"
            elif (
                deployment.artifact_sha256 != build.artifact_sha256
                or active_release is None
            ):
                unavailable_reason = "deployment_not_active_or_rolled_back"
            elif r3_status == "missing":
                unavailable_reason = "r3_approval_missing"
            elif not _is_https_entry(deployment.deployment_ref):
                unavailable_reason = "no_verified_preview_url"
            else:
                try_entry = {
                    "kind": "deployment",
                    "url": deployment.deployment_ref,
                    "ref": deployment.id,
                    "build_id": build.id,
                    "target_env": deployment.target_env,
                    "release_level": deployment.release_level,
                }

            if gate_allowed:
                risk_warnings.append(
                    "自动检查与权威门禁已通过；真实试用入口以权威部署记录为准。"
                )
            else:
                risk_warnings.append(
                    "权威合并门禁未通过：" + "、".join(reasons)
                )
            if m3_status in {"missing", "stale"}:
                risk_warnings.append("M3 审批未完成：" + m3_status)
            if unavailable_reason == "build_not_verified_or_revoked":
                risk_warnings.append(
                    "构建未验证或已撤销（build_not_verified_or_revoked），"
                    "不得给出可试用入口。"
                )
            if unavailable_reason == "deployment_not_active_or_rolled_back":
                risk_warnings.append(
                    "部署非活跃或已回滚（deployment_not_active_or_rolled_back），"
                    "不得给出可试用入口。"
                )
            if r3_status == "missing":
                risk_warnings.append("R3 审批未完成：r3_approval_missing")
            if unavailable_reason is not None:
                risk_warnings.append(
                    "当前无已验证可试用入口：" + unavailable_reason
                )

            plain_summary = (
                f"本次交付修改 {len(changed)} 个文件（{delivery.diff_summary}）；"
                f"自动检查 {ci_passed}/{len(ci_rows)} 通过；"
                f"证据 {len(evidence_refs)} 份。"
            )
            machine_status_badge = (
                f"{len(changed)} 个文件变更 · "
                f"自动检查 {ci_passed}/{len(ci_rows)} 通过 · "
                f"合并门禁 {'通过' if gate_allowed else '未通过'}"
            )

            return {
                "task_id": task.id,
                "delivery_id": delivery.id,
                "artifact_ref": f"{delivery.branch_name}@{delivery.head_sha}",
                "build_ref": build.id if build is not None else None,
                "source_revision": {
                    "revision_no": delivery.revision_no,
                    "head_sha": delivery.head_sha,
                },
                "plain_summary": plain_summary,
                "diff_stat": {
                    "changed_files": len(changed),
                    "diff_summary": delivery.diff_summary,
                    "file_list": changed,
                },
                "machine_status_badge": machine_status_badge,
                "try_entry": try_entry,
                "unavailable_reason": unavailable_reason,
                "risk_plain_warning": risk_warnings,
                "evidence_refs": evidence_refs,
                "external_branch_protection_status": "DEFERRED_TO_PHASE_6",
                "ci_checks": {
                    "total": len(ci_rows),
                    "passed": ci_passed,
                    "failed": ci_failed,
                    "pending": ci_pending,
                    "all_passed": ci_all_passed,
                },
                "merge_status": {
                    "merged": merge is not None,
                    "merge_id": merge.id if merge is not None else None,
                    "merge_sha": merge.merge_sha if merge is not None else None,
                    "merge_level": merge.merge_level if merge is not None else None,
                },
                "m3_approval_status": m3_status,
                "review_status": (
                    latest_review.verdict
                    if latest_review is not None
                    else "missing"
                ),
                "r3_approval_status": r3_status,
                "gate": {"allowed": gate_allowed, "reasons": reasons},
                "available": try_entry is not None,
                "generated_at": generated_at,
                "authority": authority,
            }

    def list_project_agent_activity(
        self, actor: ActorContext, project_id: str, *, limit: int = 50
    ) -> dict:
        """契约 §4.2：从权威任务/事件/交付只读投影 Agent 直白活动。

        ``failure_reason`` 与 ``next_step`` 仅取自权威事件 payload，不编造。
        """
        with self.database.session() as session:
            self._precheck_actor_type(actor, "agent.activity.read")
            project = self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "agent.activity.read", project.id)
            tasks = session.execute(
                select(Task)
                .where(Task.project_id == project_id)
                .order_by(Task.updated_at.desc(), Task.id.desc())
                .limit(limit)
            ).scalars().all()

            items = []
            for task in tasks:
                latest_event = session.execute(
                    select(TaskEvent)
                    .where(TaskEvent.task_id == task.id)
                    .order_by(TaskEvent.created_at.desc(), TaskEvent.id.desc())
                ).scalars().first()
                payload = latest_event.payload if latest_event is not None else {}
                if not isinstance(payload, dict):
                    payload = {}

                failure_reason = payload.get("failure_reason")
                if not isinstance(failure_reason, str) or not failure_reason.strip():
                    failure_reason = None
                next_step = payload.get("next_step")
                if not isinstance(next_step, str) or not next_step.strip():
                    next_step = None

                delivery = session.execute(
                    select(GitDelivery)
                    .where(GitDelivery.task_id == task.id)
                    .order_by(GitDelivery.created_at.desc(), GitDelivery.id.desc())
                ).scalars().first()
                merge = session.execute(
                    select(MergeRecord)
                    .where(MergeRecord.task_id == task.id)
                    .order_by(MergeRecord.created_at.desc(), MergeRecord.id.desc())
                ).scalars().first()

                agent_id = (
                    (latest_event.actor_id if latest_event is not None else None)
                    or task.current_owner_id
                    or task.owner_actor_id
                    or task.created_by
                )
                identity = (
                    session.get(AgentIdentity, agent_id) if agent_id else None
                )

                outcome = None
                if merge is not None:
                    outcome = (
                        f"已合并 {merge.merge_sha[:12]}（{merge.merge_level}）"
                    )
                elif delivery is not None:
                    outcome = (
                        f"已提交交付 {delivery.id}"
                        f"（{len(delivery.changed_files or [])} 个文件）"
                    )
                elif task.lifecycle_status == "accepted":
                    outcome = "已通过用户验收"

                items.append(
                    {
                        "task_id": task.id,
                        "task_title": task.title,
                        "project_id": task.project_id,
                        "lifecycle_status": task.lifecycle_status,
                        "agent_actor_id": agent_id,
                        "agent_name": identity.name if identity is not None else None,
                        "current_action": ACTIVITY_ACTION_TEXT.get(
                            task.lifecycle_status, f"状态：{task.lifecycle_status}"
                        ),
                        "progress": (
                            f"版本 {task.version} · 修订 {task.current_revision_no} · "
                            f"执行 {task.execution_status} · 测试 {task.test_status}"
                        ),
                        "failure_reason": failure_reason,
                        "next_step": next_step,
                        "outcome": outcome,
                        "engineering_details": {
                            "priority_band": task.priority_band,
                            "difficulty": task.difficulty,
                            "revision_no": task.current_revision_no,
                            "execution_status": task.execution_status,
                            "test_status": task.test_status,
                            "merge_status": task.merge_status,
                            "build_status": task.build_status,
                            "release_status": task.release_status,
                            "acceptance_status": task.acceptance_status,
                            "delivery_id": (
                                delivery.id if delivery is not None else None
                            ),
                            "head_sha": (
                                delivery.head_sha if delivery is not None else None
                            ),
                            "merge_id": merge.id if merge is not None else None,
                            "latest_event_type": (
                                latest_event.event_type
                                if latest_event is not None
                                else None
                            ),
                            "latest_event_at": (
                                latest_event.created_at
                                if latest_event is not None
                                else None
                            ),
                        },
                    }
                )

            return {
                "project_id": project_id,
                "generated_at": now(),
                "items": items,
                "authority": {
                    "read_only": True,
                    "sources": [
                        "tasks",
                        "task_events",
                        "git_deliveries",
                        "merge_records",
                    ],
                },
            }

    def list_revisions(self, actor: ActorContext, task_id: str) -> list[dict]:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "revision.read", task.project_id)
            rows = session.execute(
                select(TaskRevision)
                .where(TaskRevision.task_id == task_id)
                .order_by(TaskRevision.revision_no)
            ).scalars().all()
            return [_revision(row) for row in rows]

    def get_revision(self, actor: ActorContext, task_id: str, revision_no: int) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "revision.read", task.project_id)
            row = session.execute(
                select(TaskRevision).where(
                    TaskRevision.task_id == task_id,
                    TaskRevision.revision_no == revision_no,
                )
            ).scalar_one_or_none()
            if row is None:
                raise DomainError("not_found", f"revision not found: {revision_no}", 404)
            return _revision(row)

    def create_revision(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        title: str,
        goal: str,
        acceptance_criteria: list[str],
        constraints: list[str],
        claim_ownership: bool = False,
        expected_owner_version: int | None = None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "title": title,
            "goal": goal,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "claim_ownership": bool(claim_ownership),
            "expected_owner_version": expected_owner_version,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "revision.create", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if (
                        task.cancellation_state
                        in {"cancel_requested", "stopping", "terminated"}
                        or task.lifecycle_status in {"cancelling", "cancelled"}
                    ):
                        raise DomainError(
                            "task_cancel_preempts_revision",
                            "task cancellation preempts revision",
                            409,
                        )
                    if claim_ownership:
                        self._require_owner_eligible(
                            session, actor, task.project_id, actor.actor_id
                        )
                        if (
                            expected_owner_version is None
                            or task.owner_version != expected_owner_version
                        ):
                            raise DomainError(
                                "ownership_version_conflict",
                                "owner version changed before this request",
                                409,
                            )
                    return self._new_revision(
                        session,
                        actor,
                        task,
                        expected_revision_no=expected_revision_no,
                        title=title,
                        goal=goal,
                        priority=task.priority,
                        difficulty=task.difficulty,
                        acceptance_criteria=acceptance_criteria,
                        constraints=constraints,
                        idempotency_key=idempotency_key,
                        claim_owner_id=actor.actor_id if claim_ownership else None,
                        expected_owner_version=expected_owner_version,
                    )
                return self._idempotent(
                    session, f"task.revision:{task_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(actor, "revision.create", "task", task_id, exc.code)
            raise
        except IntegrityError as exc:
            raise DomainError("revision_conflict", "concurrent revision conflict") from exc

    def patch_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        title: str | None,
        goal: str | None,
        priority: str | None,
        difficulty: str | None,
        acceptance_criteria: list[str] | None,
        constraints: list[str] | None,
        target_merge_risk: str | None = None,
        target_release_risk: str | None = None,
        merge_level: str | None = None,
        release_level: str | None = None,
        claim_ownership: bool = False,
        expected_owner_version: int | None = None,
        idempotency_key: str | None,
    ) -> dict:
        difficulty = _normalize_legacy_difficulty(difficulty)
        _validate_dmr_fields(
            difficulty=difficulty,
            target_merge_risk=target_merge_risk,
            target_release_risk=target_release_risk,
            merge_level=merge_level,
            release_level=release_level,
        )
        payload = {
            "task_id": task_id,
            "expected_revision_no": expected_revision_no,
            "title": title,
            "goal": goal,
            "priority": priority,
            "difficulty": difficulty,
            "acceptance_criteria": acceptance_criteria,
            "constraints": constraints,
            "target_merge_risk": target_merge_risk,
            "target_release_risk": target_release_risk,
            "claim_ownership": bool(claim_ownership),
            "expected_owner_version": expected_owner_version,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.update", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if (
                        task.cancellation_state
                        in {"cancel_requested", "stopping", "terminated"}
                        or task.lifecycle_status in {"cancelling", "cancelled"}
                    ):
                        raise DomainError(
                            "task_cancel_preempts_revision",
                            "task cancellation preempts revision",
                            409,
                        )
                    current = session.get(TaskRevision, task.current_revision_id)
                    if current is None or current.revision_no != expected_revision_no:
                        raise DomainError(
                            "revision_conflict", "current revision changed before this request"
                        )
                    if claim_ownership:
                        self._require_owner_eligible(
                            session, actor, task.project_id, actor.actor_id
                        )
                        if (
                            expected_owner_version is None
                            or task.owner_version != expected_owner_version
                        ):
                            raise DomainError(
                                "ownership_version_conflict",
                                "owner version changed before this request",
                                409,
                            )
                    result = self._new_revision(
                        session,
                        actor,
                        task,
                        expected_revision_no=expected_revision_no,
                        title=title or current.title,
                        goal=goal or current.goal,
                        priority=priority or task.priority,
                        difficulty=difficulty or task.difficulty,
                        acceptance_criteria=(
                            acceptance_criteria
                            if acceptance_criteria is not None
                            else current.acceptance_criteria
                        ),
                        constraints=constraints if constraints is not None else current.constraints,
                        idempotency_key=idempotency_key,
                        claim_owner_id=actor.actor_id if claim_ownership else None,
                        expected_owner_version=expected_owner_version,
                    )
                    refreshed = self._require(session, Task, task_id, "task")
                    if target_merge_risk is not None:
                        refreshed.target_merge_risk = target_merge_risk
                    if target_release_risk is not None:
                        refreshed.target_release_risk = target_release_risk
                    if priority is not None:
                        refreshed.priority_band = LEGACY_TO_PRIORITY_BAND.get(
                            priority, refreshed.priority_band
                        )
                    session.flush()
                    return {"revision": result["revision"], "task": _task(refreshed)}
                return self._idempotent(
                    session, f"task.patch:{task_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(actor, "task.update", "task", task_id, exc.code)
            raise
        except IntegrityError as exc:
            raise DomainError("revision_conflict", "concurrent revision conflict") from exc

    def list_task_events(self, actor: ActorContext, task_id: str) -> list[dict]:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task.project_id)
            rows = session.execute(
                select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id)
            ).scalars().all()
            return [_event(row) for row in rows]

    def pause_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_version: int,
        reason: str,
        idempotency_key: str | None,
    ) -> dict:
        """§4.1.1 暂停：同事务撤活跃租约、取消排队，并记录暂停前状态。"""
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("validation_error", "reason is required", 422)
        payload = {
            "task_id": task_id,
            "expected_version": expected_version,
            "reason": reason.strip(),
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.pause", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if task.version != expected_version:
                        raise DomainError(
                            "version_conflict", "task version changed before this request"
                        )
                    if task.cancellation_state != "none":
                        raise DomainError(
                            "task_cancelled_or_stopping",
                            "task is cancelling or cancelled",
                            409,
                        )
                    if task.lifecycle_status not in {"ready", "running", "blocked"}:
                        raise DomainError(
                            "invalid_transition",
                            f"task cannot be paused from {task.lifecycle_status}",
                            409,
                        )
                    previous = task.lifecycle_status
                    self._revoke_active_leases(
                        session, task_id=task_id, reason="task_paused"
                    )
                    self._cancel_queued_for_task(
                        session,
                        task,
                        reason="task_paused",
                        actor_id=actor.actor_id,
                    )
                    task.paused_from_status = previous
                    task.pause_reason = reason.strip()
                    task.lifecycle_status = "paused"
                    task.version += 1
                    task.updated_at = now()
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="task.paused",
                        actor_id=actor.actor_id,
                        payload={"from": previous, "reason": reason.strip()},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="task.paused",
                        object_type="task",
                        object_id=task_id,
                        project_id=task.project_id,
                        payload={"from": previous, "reason": reason.strip()},
                    )
                    session.flush()
                    return {"task": _task(task)}

                return self._idempotent(
                    session, f"task.pause:{task_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(actor, "task.pause", "task", task_id, exc.code)
            raise

    def resume_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_version: int,
        mandate_id: str,
        idempotency_key: str | None,
    ) -> dict:
        """§4.1.1 恢复：仅 paused -> ready，并同事务重验 Mandate 与预算余量。"""
        payload = {
            "task_id": task_id,
            "expected_version": expected_version,
            "mandate_id": mandate_id,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.resume", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if task.version != expected_version:
                        raise DomainError(
                            "version_conflict", "task version changed before this request"
                        )
                    if task.lifecycle_status != "paused":
                        raise DomainError(
                            "invalid_transition",
                            f"task cannot be resumed from {task.lifecycle_status}",
                            409,
                        )
                    self._verify_active_mandate(
                        session,
                        mandate_id,
                        project_id=task.project_id,
                        task=task,
                        profile_id=self._resume_profile_id(
                            session, task, mandate_id
                        ),
                    )
                    envelope = session.execute(
                        select(TaskBudgetEnvelope).where(
                            TaskBudgetEnvelope.task_id == task.id
                        )
                    ).scalar_one_or_none()
                    if envelope is not None:
                        calls_used = (
                            envelope.reserved_calls
                            + envelope.settled_calls
                            + envelope.conservative_held_calls
                        )
                        tokens_used = (
                            envelope.reserved_tokens
                            + envelope.settled_tokens
                            + envelope.conservative_held_tokens
                        )
                        if (
                            calls_used >= envelope.max_calls
                            or tokens_used >= envelope.max_total_tokens
                        ):
                            raise DomainError(
                                "budget_exceeded",
                                "task budget has no remaining capacity",
                                409,
                            )
                    task.lifecycle_status = "ready"
                    task.execution_status = "pending"
                    task.paused_from_status = None
                    task.pause_reason = None
                    task.version += 1
                    task.updated_at = now()
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="task.resumed",
                        actor_id=actor.actor_id,
                        payload={"mandate_id": mandate_id},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="task.resumed",
                        object_type="task",
                        object_id=task_id,
                        project_id=task.project_id,
                        payload={"mandate_id": mandate_id},
                    )
                    session.flush()
                    return {"task": _task(task)}

                return self._idempotent(
                    session, f"task.resume:{task_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(actor, "task.resume", "task", task_id, exc.code)
            raise

    def _resume_profile_id(
        self, session: Session, task: Task, mandate_id: str
    ) -> str:
        mandate = session.get(TaskMandate, mandate_id)
        if mandate is not None and mandate.target_profile_id:
            return mandate.target_profile_id
        profile = session.execute(
            select(AgentProfile)
            .where(AgentProfile.project_id == task.project_id)
            .order_by(AgentProfile.created_at, AgentProfile.id)
        ).scalars().first()
        return profile.id if profile is not None else ""

    def request_task_cancel(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_version: int,
        reason: str,
        idempotency_key: str | None,
    ) -> dict:
        """§4.1.1(2) 取消三态：无外部进程直接终结；否则进入 cancelling。"""
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("validation_error", "reason is required", 422)
        payload = {
            "task_id": task_id,
            "expected_version": expected_version,
            "reason": reason.strip(),
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.cancel", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if task.version != expected_version:
                        raise DomainError(
                            "version_conflict", "task version changed before this request"
                        )
                    if (
                        task.cancellation_state
                        in {"cancel_requested", "stopping", "terminated"}
                        or task.lifecycle_status in {"cancelling", "cancelled"}
                    ):
                        return {"task": _task(task)}
                    active = session.execute(
                        select(ExecutionLease.lease_id).where(
                            ExecutionLease.task_id == task_id,
                            ExecutionLease.status == "active",
                        )
                    ).first()
                    dispatch_open = session.execute(
                        select(BudgetReservation.id).where(
                            BudgetReservation.task_id == task_id,
                            BudgetReservation.status == "reserved",
                            BudgetReservation.dispatch_committed == 1,
                        )
                    ).first()
                    timestamp = now()
                    self._revoke_active_leases(
                        session, task_id=task_id, reason="task_cancel_requested"
                    )
                    self._cancel_queued_for_task(
                        session,
                        task,
                        reason="task_cancel_requested",
                        actor_id=actor.actor_id,
                    )
                    if active is None and dispatch_open is None:
                        task.cancellation_state = "terminated"
                        task.lifecycle_status = "cancelled"
                        task.execution_status = "cancelled"
                        task.cancel_terminated_at = timestamp
                    else:
                        if task.cancellation_state == "none":
                            task.cancellation_state = "cancel_requested"
                        task.lifecycle_status = "cancelling"
                        task.cancel_requested_at = task.cancel_requested_at or timestamp
                    task.version += 1
                    task.updated_at = timestamp
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="task.cancel_requested",
                        actor_id=actor.actor_id,
                        payload={
                            "state": task.cancellation_state,
                            "reason": reason.strip(),
                            "active_lease": active is not None,
                            "dispatch_committed": dispatch_open is not None,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="task.cancel_requested",
                        object_type="task",
                        object_id=task_id,
                        project_id=task.project_id,
                        payload={
                            "state": task.cancellation_state,
                            "reason": reason.strip(),
                        },
                    )
                    session.flush()
                    return {"task": _task(task)}

                return self._idempotent(
                    session,
                    f"task.cancel:{task_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(actor, "task.cancel", "task", task_id, exc.code)
            raise

    def mark_task_cancel_stopping(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_version: int,
        turn_id: str,
        idempotency_key: str | None,
    ) -> dict:
        """§2.2 三态取消：外部取消派发点将 cancel_requested 确定性推进到 stopping。"""
        if not isinstance(turn_id, str) or not turn_id.strip():
            raise DomainError("validation_error", "turn_id is required", 422)
        payload = {
            "task_id": task_id,
            "expected_version": expected_version,
            "turn_id": turn_id,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.cancel", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if task.version != expected_version:
                        raise DomainError(
                            "version_conflict", "task version changed before this request"
                        )
                    if task.cancellation_state == "stopping":
                        return {"task": _task(task)}
                    if task.cancellation_state != "cancel_requested":
                        raise DomainError(
                            "invalid_transition",
                            "task is not pending cancellation termination",
                            409,
                        )
                    timestamp = now()
                    task.cancellation_state = "stopping"
                    if task.lifecycle_status not in {"cancelling", "cancelled"}:
                        task.lifecycle_status = "cancelling"
                    task.version += 1
                    task.updated_at = timestamp
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="task.cancel_stopping",
                        actor_id=actor.actor_id,
                        payload={"turn_id": turn_id},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="task.cancel_stopping",
                        object_type="task",
                        object_id=task_id,
                        project_id=task.project_id,
                        payload={"turn_id": turn_id},
                    )
                    session.flush()
                    return {"task": _task(task)}

                return self._idempotent(
                    session,
                    f"task.cancel.stopping:{task_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor, "task.cancel.stopping", "task", task_id, exc.code
            )
            raise

    def cancel_task_with_executor(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_version: int,
        turn_id: str,
        executor_kind: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        """§2.5 外部执行器取消：mark_stopping -> 锁外 cancel_turn -> 据回执终止。"""
        stopping = self.mark_task_cancel_stopping(
            actor,
            task_id,
            expected_version=expected_version,
            turn_id=turn_id,
            idempotency_key=idempotency_key,
        )
        project_id = stopping["task"]["project_id"]
        adapters = self.adapters
        if adapters is None:
            adapters, _ = self._ensure_runtime_bindings()
        executors = getattr(adapters, "executors", None)
        executor = None
        if executors:
            executor = executors.get(executor_kind) if executor_kind else None
            if executor is None and not executor_kind:
                executor = next(iter(executors.values()), None)
        if executor is None:
            raise DomainError(
                "executor_not_found",
                "external executor adapter is not available",
                404,
            )
        from .adapters.boundaries import TurnHandle

        handle = TurnHandle(
            turn_id=turn_id,
            executor_kind=executor_kind or "default",
            project_id=project_id,
        )
        receipt = executor.cancel_turn(handle)
        terminated = bool(getattr(receipt, "terminated", False))
        terminated_pids = list(getattr(receipt, "terminated_pids", ()))
        residual_pids = list(getattr(receipt, "residual_pids", ()))
        side_effects = list(getattr(receipt, "external_side_effects", ()))
        if not terminated or residual_pids:
            self._record_rejection(
                actor,
                "task.cancel.confirm",
                "task",
                task_id,
                "cancel_termination_unverified",
            )
            raise DomainError(
                "cancel_termination_unverified",
                "external executor did not confirm termination",
                422,
            )
        return self.confirm_task_cancel_terminated(
            actor,
            task_id,
            expected_version=stopping["task"]["version"],
            terminated_pids=terminated_pids,
            residual_pids=residual_pids,
            irreversible_side_effects=side_effects,
            idempotency_key=idempotency_key,
        )

    def confirm_task_cancel_terminated(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_version: int,
        terminated_pids: list[int],
        residual_pids: list[int],
        irreversible_side_effects: list[dict] | None = None,
        idempotency_key: str | None,
    ) -> dict:
        """§4.1.1(2) 终止核验：残留 PID 非空严禁谎报 terminated。"""
        payload = {
            "task_id": task_id,
            "expected_version": expected_version,
            "terminated_pids": terminated_pids,
            "residual_pids": residual_pids,
            "irreversible_side_effects": irreversible_side_effects,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(session, actor, "task.cancel", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if residual_pids:
                        raise DomainError(
                            "cancel_termination_unverified",
                            "residual processes are still alive",
                            422,
                        )
                    if task.version != expected_version:
                        raise DomainError(
                            "version_conflict", "task version changed before this request"
                        )
                    if task.cancellation_state == "terminated":
                        return {"task": _task(task)}
                    if task.cancellation_state not in {"cancel_requested", "stopping"}:
                        raise DomainError(
                            "invalid_transition",
                            "task is not pending cancellation",
                            409,
                        )
                    reservations = session.execute(
                        select(BudgetReservation).where(
                            BudgetReservation.task_id == task_id,
                            BudgetReservation.status == "reserved",
                            BudgetReservation.dispatch_committed == 1,
                        )
                    ).scalars().all()
                    for reservation in reservations:
                        self._hold_reservation_conservative(
                            session, reservation, reason="cancel_terminated"
                        )
                    timestamp = now()
                    task.cancel_side_effects_json = json.dumps(
                        irreversible_side_effects or [], ensure_ascii=False
                    )
                    task.cancel_terminated_at = timestamp
                    task.cancellation_state = "terminated"
                    task.lifecycle_status = "cancelled"
                    task.execution_status = "cancelled"
                    task.version += 1
                    task.updated_at = timestamp
                    self._task_event(
                        session,
                        task_id=task_id,
                        event_type="task.cancel_terminated",
                        actor_id=actor.actor_id,
                        payload={
                            "terminated_pids": terminated_pids,
                            "irreversible_side_effects": irreversible_side_effects
                            or [],
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="task.cancel_terminated",
                        object_type="task",
                        object_id=task_id,
                        project_id=task.project_id,
                        payload={"terminated_pids": terminated_pids},
                    )
                    session.flush()
                    return {"task": _task(task)}

                return self._idempotent(
                    session,
                    f"task.cancel.confirm:{task_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor, "task.cancel.confirm", "task", task_id, exc.code
            )
            raise

    def _worktree_head_sha(self, worktree_dir) -> str:
        import subprocess
        from pathlib import Path

        try:
            completed = subprocess.run(
                ["git", "-C", str(Path(worktree_dir)), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise DomainError(
                "invalid_worktree", "worktree git head is unavailable", 422
            ) from exc
        head = (completed.stdout or "").strip()
        if completed.returncode != 0 or re.fullmatch(r"[0-9a-f]{40}", head) is None:
            raise DomainError(
                "invalid_worktree", "worktree git head is unavailable", 422
            )
        return head

    def _verify_executor_turn_binding(
        self,
        *,
        task_id: str,
        revision_id: str,
        revision_no: int,
        mandate_id: str,
        expected_mandate_version: int,
        lease_id: str | None,
        lease_epoch: int | None,
        fencing_token: int | None,
        worktree_dir,
        expected_base_sha: str,
    ) -> None:
        """T2 锁外执行后的只读复核；任一项过期即 409，结算前零账本写。"""
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            if task.cancellation_state != "none" or task.lifecycle_status in {
                "cancelling",
                "cancelled",
            }:
                raise DomainError(
                    "lease_revoked",
                    "task entered cancellation during external execution",
                    409,
                )
            if (
                task.current_revision_id != revision_id
                or int(task.current_revision_no) != int(revision_no)
            ):
                raise DomainError(
                    "revision_mismatch",
                    "task revision moved during external execution",
                    409,
                )
            mandate = self._require(session, TaskMandate, mandate_id, "task mandate")
            if (
                mandate.task_id != task_id
                or mandate.revision_id != revision_id
                or mandate.status != "active"
            ):
                raise DomainError(
                    "mandate_superseded",
                    "mandate is no longer active for this revision",
                    409,
                )
            if int(mandate.mandate_version) != int(expected_mandate_version):
                raise DomainError(
                    "mandate_superseded",
                    "mandate version moved during external execution",
                    409,
                )
            if lease_id is not None:
                lease = self._require(
                    session, ExecutionLease, lease_id, "execution lease"
                )
                if lease.task_id != task_id or lease.revision_id != revision_id:
                    raise DomainError(
                        "stale_fencing_token", "lease binding is stale", 409
                    )
                if lease.status != "active":
                    raise DomainError(
                        "lease_revoked", "lease is no longer active", 409
                    )
                if lease_epoch is None or fencing_token is None:
                    raise DomainError(
                        "stale_fencing_token",
                        "lease epoch or fencing token is missing",
                        409,
                    )
                if (
                    int(lease.epoch) != int(lease_epoch)
                    or int(lease.fencing_token or 0) != int(fencing_token)
                ):
                    raise DomainError(
                        "stale_fencing_token", "fencing token is stale", 409
                    )
        head = self._worktree_head_sha(worktree_dir)
        if head != expected_base_sha:
            raise DomainError(
                "revision_mismatch",
                "worktree base moved during external execution",
                409,
            )

    def run_codex_executor_turn(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        revision_id: str,
        revision_no: int,
        mandate_id: str,
        expected_mandate_version: int,
        profile_id: str,
        agent_instance_id: str,
        session_id: str,
        envelope_id: str,
        prompt: str,
        expected_base_sha: str,
        lease_id: str | None = None,
        lease_epoch: int | None = None,
        fencing_token: int | None = None,
        attempt_id: str | None = None,
        capability_key: str = "codex.exec",
        model_id: str = "codex-cli",
        model_capabilities: list[str] | None = None,
        available_tools: list[str] | None = None,
        env_fingerprint: str = "local-sandbox",
        required_capabilities: list[str] | None = None,
        required_tools: list[str] | None = None,
        slots: int = 1,
        calls: int = 1,
        bound_tokens: int = 1000,
        bound_cost_micros: int = 0,
        timeout_seconds: float = 30.0,
        settlement_idempotency_key: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        """P2-EXE 两阶段编排：准入/预留/派发 → 锁外执行 → T2 复核 → 幂等结算。

        T1 阶段只调用既有原子预算原语，任何外部调用前已持久化
        ``dispatch_committed=1``；派发标记失败时即时补偿释放预留。外部执行
        期间不持写事务锁，T2 以只读事务复核修订、Mandate、租约纪元与 Fencing
        后才写结算账本。
        """
        from pathlib import Path

        from .adapters.boundaries import AuthorizedTurnRequest
        from .git_adapter import GitAdapterError, _validate_repo

        self._verify_kernel_gate()
        self._precheck_actor_type(actor, "capability.admission.evaluate")

        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(
                session, actor, "capability.admission.evaluate", task.project_id
            )
            instance = self._require(
                session, AgentInstance, agent_instance_id, "agent instance"
            )
            if instance.project_id != task.project_id:
                raise DomainError(
                    "forbidden",
                    "agent instance belongs to another project",
                    403,
                )
            node_id = instance.node_id
            daemon_instance_id = instance.daemon_instance_id

        if lease_id is not None and (
            isinstance(lease_epoch, bool)
            or not isinstance(lease_epoch, int)
            or isinstance(fencing_token, bool)
            or not isinstance(fencing_token, int)
        ):
            raise DomainError(
                "validation_error",
                "lease_epoch and fencing_token must be integers when lease_id is provided",
                422,
            )
        if re.fullmatch(r"[0-9a-f]{40}", expected_base_sha or "") is None:
            raise DomainError(
                "revision_mismatch",
                "expected_base_sha must be a 40-character lowercase hex sha",
                422,
            )

        adapters, _guard = self._ensure_runtime_bindings()
        executors = getattr(adapters, "executors", None) or {}
        executor = executors.get("codex_cli") if hasattr(executors, "get") else None
        if executor is None:
            raise DomainError(
                "executor_not_found", "codex_cli executor is not mounted", 404
            )
        waiter = getattr(executor, "wait_turn", None)
        if not callable(waiter):
            raise DomainError(
                "invalid_adapter_contract",
                "codex_cli executor must provide deterministic wait_turn",
                503,
            )
        caps = executor.probe_capabilities()
        if getattr(caps, "executor_kind", None) != "codex_cli":
            raise DomainError(
                "invalid_adapter_contract", "executor kind is not codex_cli", 503
            )
        bound_mode = str(getattr(caps, "bound_enforcement_mode", ""))
        if bound_mode != "unenforceable":
            raise DomainError(
                "invalid_adapter_contract",
                "codex_cli must honestly declare unenforceable bounds",
                503,
            )
        worktree_dir = getattr(executor, "worktree_dir", None)
        evidence_dir = getattr(executor, "evidence_dir", None)
        if worktree_dir is None or evidence_dir is None:
            raise DomainError(
                "invalid_adapter_contract",
                "codex_cli worktree/evidence binding is missing",
                503,
            )

        try:
            repo = _validate_repo(Path(worktree_dir))
        except GitAdapterError as exc:
            if exc.code == "forbidden_repo":
                raise DomainError(
                    "forbidden_repo",
                    "executor worktree must be an isolated repository",
                    403,
                ) from exc
            raise DomainError("invalid_worktree", str(exc), 422) from exc
        head = self._worktree_head_sha(repo)
        if head != expected_base_sha:
            raise DomainError(
                "revision_mismatch",
                "worktree base does not match expected_base_sha",
                409,
            )

        try:
            admission = self.evaluate_capability_admission(
                actor,
                task_id=task_id,
                revision_id=revision_id,
                profile_id=profile_id,
                mandate_id=mandate_id,
                node_id=node_id,
                daemon_instance_id=daemon_instance_id,
                executor_kind="codex_cli",
                model_id=model_id,
                model_capabilities=list(model_capabilities or [capability_key]),
                available_tools=list(available_tools or []),
                env_fingerprint=env_fingerprint,
                required_capabilities=list(
                    required_capabilities or [capability_key]
                ),
                required_tools=required_tools,
                agent_instance_id=agent_instance_id,
                idempotency_key=(
                    f"{idempotency_key}:admission" if idempotency_key else None
                ),
            )
        except DomainError as exc:
            if exc.code == "capability_evidence_missing":
                raise DomainError(exc.code, exc.message, 403) from exc
            raise

        reservation = self.reserve_budget(
            actor,
            envelope_id=envelope_id,
            mandate_id=mandate_id,
            expected_mandate_version=expected_mandate_version,
            agent_instance_id=agent_instance_id,
            session_id=session_id,
            lease_id=lease_id,
            attempt_id=attempt_id,
            executor_kind="codex_cli",
            bound_enforcement_mode=bound_mode,
            slots=slots,
            calls=calls,
            bound_tokens=bound_tokens,
            bound_cost_micros=bound_cost_micros,
            idempotency_key=(
                f"{idempotency_key}:reserve" if idempotency_key else None
            ),
        )["reservation"]
        try:
            self.mark_reservation_dispatched(
                actor,
                reservation["id"],
                external_request_ref=f"reservation://{reservation['id']}",
                idempotency_key=(
                    f"{idempotency_key}:dispatch" if idempotency_key else None
                ),
            )
        except DomainError:
            self.release_budget_reservation(
                actor,
                reservation["id"],
                reason="dispatch_failed",
                idempotency_key=(
                    f"{idempotency_key}:release" if idempotency_key else None
                ),
            )
            raise

        settlement_key = settlement_idempotency_key or (
            f"{idempotency_key}:settle" if idempotency_key else None
        )
        try:
            handle = executor.start_turn(
                AuthorizedTurnRequest(
                    project_id=instance.project_id,
                    actor_id=actor.actor_id,
                    task_id=task_id,
                    prompt=prompt,
                )
            )
        except Exception as exc:
            self.hold_unknown_usage(
                actor,
                reservation["id"],
                process_terminated_verified=True,
                reason="executor_start_failed",
                evidence_ref=None,
                idempotency_key=(
                    f"{idempotency_key}:hold_start" if idempotency_key else None
                ),
            )
            raise DomainError(
                "executor_start_failed", "external executor could not start", 503
            ) from exc

        wait_result = waiter(handle, timeout_seconds=timeout_seconds)
        usage = executor.collect_usage(handle)
        terminated = bool(wait_result.get("terminated", True))
        if not terminated:
            raise DomainError(
                "cancel_termination_unverified",
                "executor termination is not verified; active slot stays frozen",
                422,
            )

        events_path = None
        events_ref = ""
        events_sha = ""
        path_getter = getattr(executor, "events_path", None)
        if callable(path_getter):
            events_path = path_getter(handle)
        ref_getter = getattr(executor, "evidence_ref", None)
        if callable(ref_getter):
            events_ref = ref_getter(handle)
        sha_getter = getattr(executor, "evidence_sha256", None)
        if callable(sha_getter):
            events_sha = sha_getter(handle)
        if events_sha and events_ref:
            evidence_ref = f"{events_ref}#sha256:{events_sha}"
        else:
            evidence_ref = events_ref or "events://unknown/events.jsonl"

        self._verify_executor_turn_binding(
            task_id=task_id,
            revision_id=revision_id,
            revision_no=revision_no,
            mandate_id=mandate_id,
            expected_mandate_version=expected_mandate_version,
            lease_id=lease_id,
            lease_epoch=lease_epoch,
            fencing_token=fencing_token,
            worktree_dir=repo,
            expected_base_sha=expected_base_sha,
        )

        def _pre_write_check(session) -> None:
            """在结算/占位同一写事务内复核修订、取消态、租约与 Mandate，消除 TOCTOU。"""
            task_row = self._require(session, Task, task_id, "task")
            if task_row.cancellation_state != "none" or task_row.lifecycle_status in {
                "cancelling",
                "cancelled",
            }:
                raise DomainError(
                    "lease_revoked",
                    "task entered cancellation during external execution",
                    409,
                )
            if (
                task_row.current_revision_id != revision_id
                or int(task_row.current_revision_no) != int(revision_no)
            ):
                raise DomainError(
                    "revision_mismatch",
                    "task revision moved during external execution",
                    409,
                )
            mandate_row = self._require(
                session, TaskMandate, mandate_id, "task mandate"
            )
            if (
                mandate_row.task_id != task_id
                or mandate_row.revision_id != revision_id
                or mandate_row.status != "active"
                or int(mandate_row.mandate_version) != int(expected_mandate_version)
            ):
                raise DomainError(
                    "mandate_superseded",
                    "mandate is no longer active for this revision",
                    409,
                )
            if lease_id is not None:
                lease_row = self._require(
                    session, ExecutionLease, lease_id, "execution lease"
                )
                if (
                    lease_row.task_id != task_id
                    or lease_row.revision_id != revision_id
                ):
                    raise DomainError(
                        "stale_fencing_token", "lease binding is stale", 409
                    )
                if lease_row.status != "active":
                    raise DomainError(
                        "lease_revoked", "lease is no longer active", 409
                    )
                if lease_epoch is None or fencing_token is None:
                    raise DomainError(
                        "stale_fencing_token",
                        "lease epoch or fencing token is missing",
                        409,
                    )
                if (
                    int(lease_row.epoch) != int(lease_epoch)
                    or int(lease_row.fencing_token or 0) != int(fencing_token)
                ):
                    raise DomainError(
                        "stale_fencing_token", "fencing token is stale", 409
                    )

        timed_out = bool(wait_result.get("timed_out"))
        exit_code = wait_result.get("exit_code")
        usage_kind = usage.usage_kind
        if timed_out or exit_code not in (0, None) or usage_kind not in (
            "actual",
            "estimated",
        ):
            settlement = self.hold_unknown_usage(
                actor,
                reservation["id"],
                process_terminated_verified=True,
                reason="executor_usage_unknown",
                evidence_ref=evidence_ref,
                idempotency_key=settlement_key,
                _pre_write_check=_pre_write_check,
            )
            final_kind = "unknown"
        elif usage_kind == "actual":
            settlement = self.settle_budget_reservation(
                actor,
                reservation["id"],
                usage_kind="actual",
                actual_calls=usage.calls,
                actual_tokens=usage.tokens,
                actual_cost_micros=usage.cost_micros,
                evidence_ref=evidence_ref,
                idempotency_key=settlement_key,
                _pre_write_check=_pre_write_check,
            )
            final_kind = "actual"
        else:
            settlement = self.settle_budget_reservation(
                actor,
                reservation["id"],
                usage_kind="estimated",
                actual_calls=usage.calls,
                actual_tokens=usage.tokens,
                actual_cost_micros=usage.cost_micros,
                evidence_ref=evidence_ref,
                idempotency_key=settlement_key,
                _pre_write_check=_pre_write_check,
            )
            final_kind = "estimated"

        return {
            "task_id": task_id,
            "revision_id": revision_id,
            "turn_id": handle.turn_id,
            "executor_kind": "codex_cli",
            "worktree": str(repo),
            "admission": admission,
            "reservation": reservation,
            "usage": {
                "kind": final_kind,
                "calls": usage.calls,
                "tokens": usage.tokens,
                "cost_micros": usage.cost_micros,
            },
            "events": {
                "path": str(events_path) if events_path is not None else None,
                "ref": evidence_ref,
                "sha256": events_sha,
            },
            "termination": {
                "terminated": terminated,
                "residual_pids": list(wait_result.get("residual_pids") or []),
                "terminated_pids": list(
                    getattr(wait_result.get("receipt"), "terminated_pids", ()) or ()
                ),
                "timed_out": timed_out,
            },
            "settlement": settlement,
        }

    def transition_agent_instance(
        self,
        actor: ActorContext,
        agent_instance_id: str,
        *,
        target_status: str,
        expected_version: int,
        reason: str = "",
        mandate_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        """§4.2.1 Agent Instance 九态确定性状态机。"""
        payload = {
            "agent_instance_id": agent_instance_id,
            "target_status": target_status,
            "expected_version": expected_version,
            "reason": reason,
            "mandate_id": mandate_id,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                inst_probe = self._require_agent_instance(session, agent_instance_id)
                self._authorize(
                    session, actor, "agent.instance.transition", inst_probe.project_id
                )

                def action():
                    inst = self._require_agent_instance(session, agent_instance_id)
                    if inst.version != expected_version:
                        raise DomainError(
                            "version_conflict",
                            "agent instance version changed before this request",
                        )
                    allowed = AGENT_INSTANCE_TRANSITIONS.get(
                        inst.lifecycle_status, frozenset()
                    )
                    if target_status not in allowed:
                        raise DomainError(
                            "invalid_agent_lifecycle_transition",
                            f"transition {inst.lifecycle_status} -> {target_status} is not allowed",
                            409,
                        )
                    if target_status == "resuming" or (
                        inst.lifecycle_status == "resuming"
                        and target_status in {"running", "idle"}
                    ):
                        worker = self._require(
                            session, Worker, inst.node_id, "worker"
                        )
                        daemon = self._require(
                            session,
                            WorkerInstance,
                            inst.daemon_instance_id,
                            "worker instance",
                        )
                        if daemon.status != "online" or worker.status != "online":
                            raise DomainError(
                                "worker_offline", "node or daemon is not online", 409
                            )
                        self._assert_not_superseded(session, daemon)
                        effective_mandate = mandate_id or inst.bound_mandate_id
                        bound_task = (
                            session.get(Task, inst.bound_task_id)
                            if inst.bound_task_id is not None
                            else None
                        )
                        self._verify_active_mandate(
                            session,
                            effective_mandate,
                            project_id=inst.project_id,
                            task=bound_task,
                            profile_id=inst.profile_id,
                        )
                        if bound_task is not None:
                            envelope = session.execute(
                                select(TaskBudgetEnvelope).where(
                                    TaskBudgetEnvelope.task_id == bound_task.id
                                )
                            ).scalar_one_or_none()
                            if envelope is not None and (
                                envelope.reserved_tokens
                                + envelope.settled_tokens
                                + envelope.conservative_held_tokens
                                >= envelope.max_total_tokens
                            ):
                                raise DomainError(
                                    "budget_exceeded",
                                    "task budget has no remaining capacity",
                                    409,
                                )
                    timestamp = now()
                    if target_status == "failed":
                        active_leases = session.execute(
                            select(ExecutionLease).where(
                                ExecutionLease.agent_instance_id == inst.id,
                                ExecutionLease.status == "active",
                            )
                        ).scalars().all()
                        for lease in active_leases:
                            self._reclaim_lease(
                                session, lease, reason="agent_instance_failed"
                            )
                    inst.lifecycle_status = target_status
                    if reason:
                        inst.stop_reason = reason
                    if target_status in {"failed", "stopped", "recycled"}:
                        inst.ended_at = timestamp
                    if target_status == "recycled":
                        inst.current_session_id = None
                    inst.updated_at = timestamp
                    inst.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action=f"agent.instance.{target_status}",
                        object_type="agent_instance",
                        object_id=inst.id,
                        project_id=inst.project_id,
                        payload={"reason": reason},
                    )
                    session.flush()
                    return {"agent_instance": _agent_instance(inst)}

                return self._idempotent(
                    session,
                    f"agent.instance.transition:{agent_instance_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "agent.instance.transition",
                "agent_instance",
                agent_instance_id,
                exc.code,
            )
            raise

    def list_agent_sessions(
        self, actor: ActorContext, agent_instance_id: str
    ) -> list[dict]:
        """§4.2.2 失败轮转证据保留：返回完整只读历史会话。"""
        with self.database.session() as session:
            inst = self._require_agent_instance(session, agent_instance_id)
            self._authorize(session, actor, "agent.session.read", inst.project_id)
            rows = session.execute(
                select(AgentSession)
                .where(AgentSession.agent_instance_id == inst.id)
                .order_by(AgentSession.seq_no, AgentSession.id)
            ).scalars().all()
            return [_agent_session(row) for row in rows]

    def transition_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        transition: str,
        expected_lifecycle_status: str,
        expected_version: int,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        self._sweep_committed()
        try:
            return self._transition_task_core(
                actor,
                task_id,
                transition=transition,
                expected_lifecycle_status=expected_lifecycle_status,
                expected_version=expected_version,
                payload=payload,
                idempotency_key=idempotency_key,
            )
        except DomainError as exc:
            self._record_rejection(actor, "task.transition", "task", task_id, exc.code)
            raise

    def _transition_task_core(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        transition: str,
        expected_lifecycle_status: str,
        expected_version: int,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        rule = TASK_TRANSITIONS.get(transition)
        if rule is None:
            raise DomainError("invalid_transition", f"unknown transition: {transition}")
        allowed_from, values = rule
        request_payload = {
            "task_id": task_id,
            "transition": transition,
            "expected_lifecycle_status": expected_lifecycle_status,
            "expected_version": expected_version,
            "payload": payload,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            task_probe = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task_probe.project_id)
            self._authorize_transition(session, actor, task_probe.project_id, transition)

            def action():
                task = self._require(session, Task, task_id, "task")
                if task.version != expected_version:
                    raise DomainError("version_conflict", "task version changed before this request")
                if task.lifecycle_status not in allowed_from:
                    raise DomainError(
                        "invalid_transition",
                        f"transition {transition} not allowed from {task.lifecycle_status}",
                    )
                merge_record = None
                if transition in {"begin_merge", "merge"}:
                    from . import cabinet

                    merge_record = cabinet.require_current_merge_record(
                        self, session, task
                    )
                execution_rule = EXECUTION_TRANSITIONS.get(transition)
                execution_lease = None
                if execution_rule is not None:
                    self._task_writeback_gate(task)
                    execution_lease = session.execute(
                        select(ExecutionLease).where(
                            ExecutionLease.task_id == task_id,
                            ExecutionLease.status == "active",
                        )
                    ).scalar_one_or_none()
                    if execution_lease is None:
                        raise DomainError(
                            "lease_required",
                            "execution transitions require an active lease",
                        )
                    self._active_lease(
                        session, execution_lease.lease_id, execution_lease.epoch
                    )
                    if execution_lease.revision_id != task.current_revision_id:
                        raise DomainError(
                            "revision_mismatch", "lease does not target the current revision"
                        )
                    execution_worker = self._require(
                        session, Worker, execution_lease.worker_id, "worker"
                    )
                    self._check_execution_owner(
                        session, actor, execution_worker, task.project_id
                    )
                    execution_instance = self._require(
                        session,
                        WorkerInstance,
                        execution_lease.worker_instance_id,
                        "worker instance",
                    )
                    if execution_instance.status != "online":
                        raise DomainError("worker_offline", "lease instance is not online")
                    self._assert_not_superseded(session, execution_instance)
                    if execution_lease.agent_instance_id is not None:
                        exec_agent_inst = self._require(
                            session,
                            AgentInstance,
                            execution_lease.agent_instance_id,
                            "agent instance",
                        )
                        if exec_agent_inst.lifecycle_status in AGENT_INSTANCE_TERMINAL_STATUSES:
                            raise DomainError(
                                "agent_instance_not_active",
                                "agent instance is not active",
                                409,
                            )
                    if isinstance(payload, dict) and payload.get("session_id") is not None:
                        self._validate_writeback_session(
                            session, execution_lease, payload.get("session_id")
                        )
                    expected_attempt, target_attempt = execution_rule
                    if execution_lease.attempt_id is None:
                        raise DomainError("invalid_lease", "lease has no attempt")
                    attempt = session.get(ExecutionAttempt, execution_lease.attempt_id)
                    if attempt is None or attempt.status != expected_attempt:
                        raise DomainError(
                            "invalid_attempt_transition",
                            f"attempt is not {expected_attempt} for {transition}",
                        )
                    attempt_result = session.execute(
                        update(ExecutionAttempt)
                        .where(
                            ExecutionAttempt.id == attempt.id,
                            ExecutionAttempt.status == expected_attempt,
                        )
                        .values(
                            status=target_attempt,
                            started_at=attempt.started_at or (now() if target_attempt == "running" else None),
                            finished_at=(
                                now()
                                if target_attempt in {"succeeded", "failed", "cancelled"}
                                else None
                            ),
                        )
                    )
                    if attempt_result.rowcount != 1:
                        raise DomainError(
                            "invalid_attempt_transition",
                            "attempt state changed before this request",
                        )
                    session.refresh(attempt)
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="attempt.transition",
                        object_type="attempt",
                        object_id=attempt.id,
                        project_id=task.project_id,
                        payload={
                            "from": expected_attempt,
                            "to": target_attempt,
                            "via": "task_transition",
                            "lease_id": execution_lease.lease_id,
                            "lease_epoch": execution_lease.epoch,
                        },
                    )
                    if target_attempt in {"succeeded", "failed"}:
                        execution_lease.status = "released"
                        execution_lease.released_at = now()
                        execution_lease.version += 1
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="lease.released",
                            object_type="lease",
                            object_id=execution_lease.lease_id,
                            project_id=task.project_id,
                            payload={"reason": "attempt_finished"},
                        )
                elif transition in {"block", "cancel"}:
                    self._revoke_active_leases(
                        session, task_id=task_id, reason="task_transition"
                    )
                previous = task.lifecycle_status
                result = session.execute(
                    update(Task)
                    .where(
                        Task.id == task_id,
                        Task.version == expected_version,
                        Task.lifecycle_status == expected_lifecycle_status,
                    )
                    .values(**values, version=Task.version + 1, updated_at=now())
                )
                if result.rowcount != 1:
                    raise DomainError("version_conflict", "task state changed before this request")
                session.refresh(task)
                if task.lifecycle_status != "ready":
                    self._cancel_queued_for_task(
                        session,
                        task,
                        reason=f"task_transition:{transition}",
                        actor_id=actor.actor_id,
                    )
                event = self._task_event(
                    session,
                    task_id=task_id,
                    event_type="task.transition",
                    actor_id=actor.actor_id,
                    payload={
                        "transition": transition,
                        "from": previous,
                        "to": task.lifecycle_status,
                        "details": payload,
                        **(
                            {"merge_record_id": merge_record.id}
                            if merge_record is not None
                            else {}
                        ),
                    },
                    idempotency_key=idempotency_key,
                )
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="task.transition",
                    object_type="task",
                    object_id=task_id,
                    project_id=task.project_id,
                    payload={
                        "transition": transition,
                        "from": previous,
                        "to": task.lifecycle_status,
                        **(
                            {"merge_record_id": merge_record.id}
                            if merge_record is not None
                            else {}
                        ),
                    },
                )
                session.flush()
                return {"task": _task(task), "event": _event(event)}
            return self._idempotent(
                session, f"task.transition:{task_id}", idempotency_key, request_payload, action
            )

    def create_attempt(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        revision_id: str,
        worker_id: str,
        lease_id: str | None,
        idempotency_key: str | None,
    ) -> dict:
        raise DomainError(
            "lease_required",
            "create attempts through POST /tasks/{task_id}/leases",
            409,
        )

    def get_attempt(self, actor: ActorContext, attempt_id: str) -> dict:
        with self.database.session() as session:
            attempt = self._require(session, ExecutionAttempt, attempt_id, "attempt")
            task = self._require(session, Task, attempt.task_id, "task")
            self._authorize(session, actor, "attempt.read", task.project_id)
            return _attempt(attempt)

    def transition_attempt(
        self,
        actor: ActorContext,
        attempt_id: str,
        *,
        expected_status: str,
        status: str,
        evidence: dict,
        lease_id: str | None,
        lease_epoch: int | None,
        idempotency_key: str | None,
        session_id: str | None = None,
    ) -> dict:
        self._sweep_committed()
        try:
            return self._transition_attempt_core(
                actor,
                attempt_id,
                expected_status=expected_status,
                status=status,
                evidence=evidence,
                lease_id=lease_id,
                lease_epoch=lease_epoch,
                idempotency_key=idempotency_key,
                session_id=session_id,
            )
        except DomainError as exc:
            self._record_rejection(actor, "attempt.transition", "attempt", attempt_id, exc.code)
            raise

    def _transition_attempt_core(
        self,
        actor: ActorContext,
        attempt_id: str,
        *,
        expected_status: str,
        status: str,
        evidence: dict,
        lease_id: str | None,
        lease_epoch: int | None,
        idempotency_key: str | None,
        session_id: str | None = None,
    ) -> dict:
        rule = ATTEMPT_TRANSITIONS.get(status)
        if rule is None or expected_status not in rule[0]:
            raise DomainError(
                "invalid_attempt_transition",
                f"attempt transition {expected_status} -> {status} is not allowed",
            )
        payload = {
            "attempt_id": attempt_id,
            "expected_status": expected_status,
            "status": status,
            "evidence": evidence,
            "actor_id": actor.actor_id,
        }
        if session_id is not None:
            payload["session_id"] = session_id
        with self.database.session() as session, session.begin():
            attempt_probe = self._require(session, ExecutionAttempt, attempt_id, "attempt")
            task_probe = self._require(session, Task, attempt_probe.task_id, "task")
            self._authorize(session, actor, "attempt.transition", task_probe.project_id)
            self._task_writeback_gate(task_probe)
            if not lease_id or lease_epoch is None:
                raise DomainError("lease_required", "lease id and epoch are required")
            if int(lease_epoch) < self._max_fencing_token(session, task_probe.id):
                raise DomainError(
                    "stale_fencing_token", "fencing token is stale", 409
                )
            self._active_lease(session, lease_id, lease_epoch)
            if attempt_probe.revision_id != task_probe.current_revision_id:
                raise DomainError(
                    "revision_mismatch", "attempt revision is not current", 409
                )
            lease_probe = self._require(session, ExecutionLease, lease_id, "lease")
            worker_probe = self._require(session, Worker, lease_probe.worker_id, "worker")
            self._check_execution_owner(session, actor, worker_probe, task_probe.project_id)
            instance_probe = self._require(
                session, WorkerInstance, lease_probe.worker_instance_id, "worker instance"
            )
            if instance_probe.status != "online":
                raise DomainError("worker_offline", "lease instance is not online")
            self._assert_not_superseded(session, instance_probe)
            if lease_probe.agent_instance_id is not None:
                agent_inst_probe = self._require(
                    session, AgentInstance, lease_probe.agent_instance_id, "agent instance"
                )
                if agent_inst_probe.lifecycle_status in AGENT_INSTANCE_TERMINAL_STATUSES:
                    raise DomainError(
                        "agent_instance_not_active",
                        "agent instance is not active",
                        409,
                    )
            if session_id is not None:
                self._validate_writeback_session(session, lease_probe, session_id)
            if lease_probe.attempt_id != attempt_id:
                raise DomainError("invalid_lease", "lease does not belong to this attempt")
            if lease_probe.revision_id != attempt_probe.revision_id:
                raise DomainError("revision_mismatch", "lease revision mismatch")
            if lease_probe.worker_instance_id != attempt_probe.worker_instance_id:
                raise DomainError("stale_epoch", "lease instance mismatch")

            def action():
                attempt = self._require(session, ExecutionAttempt, attempt_id, "attempt")
                task = self._require(session, Task, attempt.task_id, "task")
                self._task_writeback_gate(task)
                if attempt.revision_id != task.current_revision_id:
                    raise DomainError(
                        "revision_mismatch", "attempt revision is not current", 409
                    )
                lease = self._require(session, ExecutionLease, lease_id, "lease")
                if attempt.status != expected_status:
                    raise DomainError(
                        "invalid_attempt_transition",
                        f"attempt status is {attempt.status}, expected {expected_status}",
                    )
                started_at = attempt.started_at
                if status == "running" and started_at is None:
                    started_at = now()
                finished_at = now() if status in {"succeeded", "failed", "cancelled"} else None
                result = session.execute(
                    update(ExecutionAttempt)
                    .where(
                        ExecutionAttempt.id == attempt_id,
                        ExecutionAttempt.status == expected_status,
                    )
                    .values(
                        status=status,
                        started_at=started_at,
                        finished_at=finished_at,
                        evidence=evidence,
                    )
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "invalid_attempt_transition", "attempt state changed before this request"
                    )
                session.refresh(attempt)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="attempt.transition",
                    object_type="attempt",
                    object_id=attempt_id,
                    project_id=task.project_id,
                    payload={
                        "from": expected_status,
                        "to": status,
                        "lease_id": lease_id,
                        "lease_epoch": lease_epoch,
                        "worker_id": lease_probe.worker_id,
                    },
                )
                if status in {"succeeded", "failed", "cancelled"}:
                    lease.status = "released"
                    lease.released_at = now()
                    lease.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="lease.released",
                        object_type="lease",
                        object_id=lease.lease_id,
                        project_id=task.project_id,
                        payload={"reason": "attempt_finished"},
                    )
                session.flush()
                return {"attempt": _attempt(attempt)}
            return self._idempotent(
                session, f"attempt.transition:{attempt_id}", idempotency_key, payload, action
            )

    def list_audit(
        self,
        actor: ActorContext,
        *,
        project_id: str | None,
        object_type: str | None,
        object_id: str | None,
        actor_id: str | None,
        limit: int,
    ) -> list[dict]:
        with self.database.session() as session:
            self._authorize(session, actor, "audit.read")
            if actor.actor_type != SUPREME:
                if project_id is not None:
                    self._authorize(session, actor, "audit.read", project_id)
                else:
                    project_ids = session.execute(
                        select(ProjectMembership.project_id).where(
                            ProjectMembership.actor_id == actor.actor_id
                        )
                    ).scalars().all()
                    if not project_ids:
                        return []
                    project_id = None
            query = select(AuditEvent)
            if project_id is not None:
                query = query.where(AuditEvent.project_id == project_id)
            elif actor.actor_type != SUPREME:
                query = query.where(AuditEvent.project_id.in_(project_ids))
            if object_type is not None:
                query = query.where(AuditEvent.object_type == object_type)
            if object_id is not None:
                query = query.where(AuditEvent.object_id == object_id)
            if actor_id is not None:
                query = query.where(AuditEvent.actor_id == actor_id)
            rows = session.execute(query.order_by(AuditEvent.id).limit(limit)).scalars().all()
            return [_audit(row) for row in rows]

    def submit_acceptance_review(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import xingbu

        return xingbu.submit_acceptance(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_acceptance_reviews(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import xingbu

        return xingbu.list_reviews(self, actor, task_id, limit=limit, offset=offset)

    def get_acceptance_review(self, actor: ActorContext, review_id: str) -> dict:
        from . import xingbu

        return xingbu.get_review(self, actor, review_id)

    def _matched_module_tier(self, path: str, prefixes: list[str]) -> str | None:
        best: str | None = None
        for prefix in prefixes or []:
            normalized = str(prefix).rstrip("/")
            if path == normalized or path.startswith(normalized + "/"):
                return path
        return best

    def _effective_merge_risk(self, session: Session, task: Task, delivery) -> str:
        effective = task.target_merge_risk
        if delivery is None:
            return effective
        changed_files = list(delivery.changed_files or [])
        rules = session.execute(
            select(ProjectModuleRule).where(
                ProjectModuleRule.project_id == task.project_id
            )
        ).scalars().all()
        for rule in rules:
            if not any(
                self._matched_module_tier(path, list(rule.path_prefixes or []))
                for path in changed_files
            ):
                continue
            if DMR_MERGE_ORDER[rule.min_merge_tier] > DMR_MERGE_ORDER[effective]:
                effective = rule.min_merge_tier
        return effective

    def evaluate_orthogonal_dmr(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        delivery_id: str | None = None,
        target_env: str | None = None,
        mandate_id: str | None = None,
    ) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "dmr.evaluate", task.project_id)
            if task.difficulty not in DMR_DIFFICULTIES:
                raise DomainError(
                    "dmr_dimension_conflation_rejected",
                    "difficulty is not an orthogonal D value",
                    422,
                )
            delivery = None
            if delivery_id is not None:
                delivery = session.get(GitDelivery, delivery_id)
                if delivery is None or delivery.task_id != task.id:
                    raise DomainError("not_found", "delivery not found", 404)
            effective_merge = self._effective_merge_risk(session, task, delivery)
            effective_release = (
                "R3" if target_env == "production" else task.target_release_risk
            )
            mandate_allowed = True
            if mandate_id is not None:
                mandate = session.get(TaskMandate, mandate_id)
                if mandate is None:
                    raise DomainError("not_found", "mandate not found", 404)
                release_order = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}
                mandate_allowed = (
                    DMR_MERGE_ORDER[effective_merge]
                    <= DMR_MERGE_ORDER[mandate.max_merge_risk]
                    and release_order[effective_release]
                    <= release_order[mandate.max_release_risk]
                )
            return {
                "difficulty": task.difficulty,
                "effective_merge_risk": effective_merge,
                "effective_release_risk": effective_release,
                "m3_approval_required": effective_merge == "M3",
                "r3_approval_required": effective_release == "R3",
                "mandate_allowed": mandate_allowed,
            }

    def check_merge_gate(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        base_sha: str,
        head_sha: str,
    ) -> dict:
        from . import xingbu

        result = xingbu.check_merge_gate(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            base_sha=base_sha,
            head_sha=head_sha,
        )
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            delivery = session.execute(
                select(GitDelivery).where(
                    GitDelivery.task_id == task_id,
                    GitDelivery.head_sha == head_sha,
                )
            ).scalars().first()
            if (
                delivery is not None
                and self._effective_merge_risk(session, task, delivery) == "M3"
                and m3_approval_reasons(
                    session, delivery, task.current_revision_no
                )
            ):
                codes = {item["code"] for item in result["reasons"]}
                if "m3_approval_required" not in codes:
                    result["reasons"].append(
                        {
                            "code": "m3_approval_required",
                            "message": "M3 approval is required",
                        }
                    )
                    result["allowed"] = False
                    result["decision"] = "denied"
                    result["code"] = "merge_gate_denied"
        return result

    def create_channel(
        self, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import admission

        return admission.create_channel(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def record_remote_ci_evidence(
        self, actor: ActorContext, delivery_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import git_trust

        return git_trust.record_remote_ci_evidence(
            self, actor, delivery_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_remote_ci_evidence(
        self, actor: ActorContext, delivery_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import git_trust

        return git_trust.list_remote_ci_evidence(
            self, actor, delivery_id, limit=limit, offset=offset
        )

    def record_branch_protection_evidence(
        self, actor: ActorContext, project_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import git_trust

        return git_trust.record_branch_protection_evidence(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_branch_protection_evidence(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        branch: str | None,
        limit: int,
        offset: int,
    ) -> dict:
        from . import git_trust

        return git_trust.list_branch_protection_evidence(
            self, actor, project_id, branch=branch, limit=limit, offset=offset
        )

    def check_trusted_merge_gate(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        base_sha: str,
        head_sha: str,
        require_remote_ci: bool = True,
        require_branch_protection: bool = True,
    ) -> dict:
        from . import git_trust

        return git_trust.check_trusted_merge_gate(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            base_sha=base_sha,
            head_sha=head_sha,
            require_remote_ci=require_remote_ci,
            require_branch_protection=require_branch_protection,
        )

    def update_channel(
        self, actor: ActorContext, channel_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import admission

        return admission.update_channel(
            self, actor, channel_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_channels(
        self, actor: ActorContext, project_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import admission

        return admission.list_channels(self, actor, project_id, limit=limit, offset=offset)

    def get_channel(self, actor: ActorContext, channel_id: str) -> dict:
        from . import admission

        return admission.get_channel(self, actor, channel_id)

    def create_admission(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        idempotency_key: str | None,
    ) -> dict:
        from . import admission

        return admission.create_admission(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            idempotency_key=idempotency_key,
        )

    def list_admissions(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import admission

        return admission.list_admissions(self, actor, task_id, limit=limit, offset=offset)

    def get_admission(self, actor: ActorContext, decision_id: str) -> dict:
        from . import admission

        return admission.get_admission(self, actor, decision_id)

    def register_sub_prd(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import admission

        return admission.register_sub_prd(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_sub_prds(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import admission

        return admission.list_sub_prds(self, actor, task_id, limit=limit, offset=offset)

    def get_sub_prd(self, actor: ActorContext, admission_id: str) -> dict:
        from . import admission

        return admission.get_sub_prd(self, actor, admission_id)

    def check_dispatch_gate(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        expected_revision_no: int,
        worker_id: str | None,
    ) -> dict:
        from . import admission

        return admission.check_dispatch_gate(
            self,
            actor,
            task_id,
            expected_revision_no=expected_revision_no,
            worker_id=worker_id,
        )

    def create_delivery(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._task_writeback_gate(task)
            attempt = session.get(ExecutionAttempt, payload.get("attempt_id"))
            if attempt is not None and attempt.task_id == task_id:
                revision = session.get(TaskRevision, task.current_revision_id)
                handed_off = session.execute(
                    select(LeaseHandoff.id).where(
                        LeaseHandoff.from_attempt_id == attempt.id
                    )
                ).scalars().first()
                preflight_safe = (
                    handed_off is None
                    and revision is not None
                    and payload.get("revision_id") == task.current_revision_id
                    and payload.get("revision_no") == task.current_revision_no
                    and attempt.revision_id == revision.id
                    and attempt.status == "succeeded"
                )
                if preflight_safe:
                    requested = payload.get("fencing_token")
                    if requested is not None and int(requested) < self._max_fencing_token(
                        session, task_id
                    ):
                        raise DomainError(
                            "stale_fencing_token", "fencing token is stale", 409
                        )
        from . import cabinet

        return cabinet.create_delivery(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_deliveries(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import cabinet

        return cabinet.list_deliveries(self, actor, task_id, limit=limit, offset=offset)

    def get_delivery(self, actor: ActorContext, delivery_id: str) -> dict:
        from . import cabinet, gui_views
        from .team_chat import _restricted_tester

        missing = False
        denied = False
        with self.database.session() as session:
            row = session.get(GitDelivery, delivery_id)
            if row is None:
                missing = True
            else:
                task = session.get(Task, row.task_id)
                project_id = task.project_id if task is not None else row.project_id
                role = None
                member_ok = actor.actor_type == SUPREME
                if actor.actor_type != SUPREME:
                    membership = session.execute(
                        select(ProjectMembership).where(
                            ProjectMembership.project_id == project_id,
                            ProjectMembership.actor_id == actor.actor_id,
                        )
                    ).scalar_one_or_none()
                    role = membership.project_role if membership is not None else None
                    member_ok = membership is not None
                if (member_ok and _restricted_tester(actor, role)
                        and not gui_views.bug_delivery_authorized(session, actor, row)):
                    denied = True
        if missing:
            raise DomainError("not_found", "delivery not found", 404)
        if denied:
            gui_views.audit_restricted_forbidden(self, actor, "git.delivery.read")
            raise DomainError("not_found", "delivery not found", 404)
        return cabinet.get_delivery(self, actor, delivery_id)

    def create_merge(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
        require_remote_evidence: bool = False,
    ) -> dict:
        mandate_id = payload.get("mandate_id")
        if mandate_id is not None:
            with self.database.session() as session:
                task = self._require(session, Task, task_id, "task")
                mandate = session.get(TaskMandate, mandate_id)
                if mandate is None or mandate.task_id != task_id:
                    raise DomainError("not_found", "mandate not found", 404)
                delivery = session.get(GitDelivery, payload.get("delivery_id"))
                effective_merge = self._effective_merge_risk(session, task, delivery)
                if DMR_MERGE_ORDER[effective_merge] > DMR_MERGE_ORDER[
                    mandate.max_merge_risk
                ]:
                    raise DomainError(
                        "mandate_risk_ceiling_exceeded",
                        "effective merge risk exceeds the mandate ceiling",
                        403,
                    )
        from . import cabinet

        return cabinet.create_merge(
            self,
            actor,
            task_id,
            payload=payload,
            idempotency_key=idempotency_key,
            require_remote_evidence=require_remote_evidence,
        )

    def list_merges(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import cabinet

        return cabinet.list_merges(self, actor, task_id, limit=limit, offset=offset)

    def get_merge(self, actor: ActorContext, merge_id: str) -> dict:
        from . import cabinet

        return cabinet.get_merge(self, actor, merge_id)

    def create_report(
        self, actor: ActorContext, task_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        from . import cabinet

        return cabinet.create_report(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_reports(
        self, actor: ActorContext, task_id: str, *, limit: int, offset: int
    ) -> dict:
        from . import cabinet

        return cabinet.list_reports(self, actor, task_id, limit=limit, offset=offset)

    def get_report(self, actor: ActorContext, report_id: str) -> dict:
        from . import cabinet

        return cabinet.get_report(self, actor, report_id)

    def list_module_rules(self, actor: ActorContext, project_id: str) -> dict:
        with self.database.session() as session:
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "module.rule.read", project_id)
            rows = session.execute(
                select(ProjectModuleRule)
                .where(ProjectModuleRule.project_id == project_id)
                .order_by(ProjectModuleRule.module_key)
            ).scalars().all()
            return {"items": [_module_rule_view(row) for row in rows]}

    def create_module_rule(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        with self.database.session() as session, session.begin():
            self._require(session, Project, project_id, "project")
            self._authorize(session, actor, "module.rule.manage", project_id)
            request_payload = {
                "project_id": project_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }

            def action():
                fields = _validate_rule_fields(payload, creating=True)
                existing = session.execute(
                    select(ProjectModuleRule).where(
                        ProjectModuleRule.project_id == project_id,
                        ProjectModuleRule.module_key == fields["module_key"],
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise DomainError(
                        "module_rule_exists", "module rule already exists", 409
                    )
                row = ProjectModuleRule(
                    id=new_id("MOD"),
                    project_id=project_id,
                    module_key=fields["module_key"],
                    path_prefixes=fields["path_prefixes"],
                    required_ci_checks=fields["required_ci_checks"],
                    required_review_layers=fields["required_review_layers"],
                    min_merge_tier=fields["min_merge_tier"],
                    created_by=actor.actor_id,
                    created_at=now(),
                    updated_at=now(),
                    version=1,
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="module.rule.created",
                    object_type="module_rule",
                    object_id=row.id,
                    project_id=project_id,
                    payload={
                        "module_key": row.module_key,
                        "min_merge_tier": row.min_merge_tier,
                    },
                )
                return {"rule": _module_rule_view(row)}

            return self._idempotent(
                session,
                f"module.rule.create:{project_id}:{actor.actor_id}",
                idempotency_key,
                request_payload,
                action,
            )

    def update_module_rule(
        self, actor: ActorContext, rule_id: str, *, payload: dict, idempotency_key: str | None
    ) -> dict:
        with self.database.session() as session, session.begin():
            row = session.get(ProjectModuleRule, rule_id)
            if row is None:
                raise DomainError("not_found", "module rule not found", 404)
            self._authorize(session, actor, "module.rule.manage", row.project_id)
            request_payload = {
                "rule_id": rule_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }

            def action():
                expected = payload.get("expected_version")
                if (
                    isinstance(expected, bool)
                    or not isinstance(expected, int)
                    or expected < 1
                ):
                    raise DomainError(
                        "validation_error", "expected_version is invalid", 422
                    )
                fields = _validate_rule_fields(payload, creating=False)
                if not fields:
                    raise DomainError(
                        "validation_error", "no updatable fields", 422
                    )
                values = dict(fields)
                values["updated_at"] = now()
                values["version"] = ProjectModuleRule.version + 1
                result = session.execute(
                    update(ProjectModuleRule)
                    .where(
                        ProjectModuleRule.id == rule_id,
                        ProjectModuleRule.version == expected,
                    )
                    .values(**values)
                )
                if result.rowcount != 1:
                    raise DomainError(
                        "version_conflict", "module rule changed before this request", 409
                    )
                session.refresh(row)
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="module.rule.updated",
                    object_type="module_rule",
                    object_id=row.id,
                    project_id=row.project_id,
                    payload={
                        "module_key": row.module_key,
                        "min_merge_tier": row.min_merge_tier,
                        "version": row.version,
                    },
                )
                return {"rule": _module_rule_view(row)}

            try:
                return self._idempotent(
                    session,
                    f"module.rule.update:{rule_id}:{actor.actor_id}",
                    idempotency_key,
                    request_payload,
                    action,
                )
            except IntegrityError as exc:
                raise DomainError(
                    "module_rule_exists", "module rule already exists", 409
                ) from exc

    def delete_module_rule(
        self, actor: ActorContext, rule_id: str, *, idempotency_key: str | None
    ) -> dict:
        with self.database.session() as session, session.begin():
            row = session.get(ProjectModuleRule, rule_id)
            if row is None:
                raise DomainError("not_found", "module rule not found", 404)
            self._authorize(session, actor, "module.rule.manage", row.project_id)
            project_id = row.project_id
            module_key = row.module_key
            request_payload = {"rule_id": rule_id, "actor_id": actor.actor_id}

            def action():
                session.delete(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="module.rule.deleted",
                    object_type="module_rule",
                    object_id=rule_id,
                    project_id=project_id,
                    payload={"module_key": module_key},
                )
                return {"deleted": True, "rule_id": rule_id}

            return self._idempotent(
                session,
                f"module.rule.delete:{rule_id}:{actor.actor_id}",
                idempotency_key,
                request_payload,
                action,
            )

    def record_ci_check(
        self,
        actor: ActorContext,
        delivery_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        with self.database.session() as session, session.begin():
            delivery = session.get(GitDelivery, delivery_id)
            if delivery is None:
                raise DomainError("not_found", "delivery not found", 404)
            task = session.get(Task, delivery.task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            self._authorize(session, actor, "ci.check.record", delivery.project_id)
            request_payload = {
                "delivery_id": delivery_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }
            scope = f"ci.check:{delivery.project_id}:{actor.actor_id}:{delivery_id}"

            def action():
                head_sha = _sha40(payload.get("head_sha"), "head_sha")
                if head_sha != delivery.head_sha:
                    raise DomainError(
                        "head_sha_mismatch", "head_sha does not match delivery", 409
                    )
                check_name = _validate_check_name(payload.get("check_name"))
                status = payload.get("status")
                if status not in {"pending", "passed", "failed"}:
                    raise DomainError("validation_error", "status is invalid", 422)
                exit_code = payload.get("exit_code")
                if exit_code is not None and (
                    isinstance(exit_code, bool)
                    or not isinstance(exit_code, int)
                    or not 0 <= exit_code <= 255
                ):
                    raise DomainError("validation_error", "exit_code is invalid", 422)
                if status == "passed" and exit_code != 0:
                    raise DomainError(
                        "validation_error", "passed requires exit_code 0", 422
                    )
                if status == "failed" and (exit_code is None or exit_code == 0):
                    raise DomainError(
                        "validation_error", "failed requires a non-zero exit_code", 422
                    )
                evidence = _sha256_value(
                    payload.get("evidence_sha256"), "evidence_sha256"
                )
                run_ref = _validate_run_ref(payload.get("run_ref"))
                existing = session.execute(
                    select(CiCheckResult).where(
                        CiCheckResult.delivery_id == delivery.id,
                        CiCheckResult.check_name == check_name,
                        CiCheckResult.head_sha == head_sha,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    if (
                        existing.status == status
                        and existing.exit_code == exit_code
                    ):
                        return {"ci_check": _ci_check_view(existing)}
                    if existing.status != "pending":
                        raise DomainError(
                            "ci_check_final",
                            "terminal CI check cannot be changed",
                            409,
                        )
                    result = session.execute(
                        update(CiCheckResult)
                        .where(
                            CiCheckResult.id == existing.id,
                            CiCheckResult.version == existing.version,
                            CiCheckResult.status == "pending",
                        )
                        .values(
                            status=status,
                            exit_code=exit_code,
                            evidence_sha256=evidence,
                            run_ref=run_ref,
                            recorded_by=actor.actor_id,
                            version=CiCheckResult.version + 1,
                        )
                    )
                    if result.rowcount != 1:
                        raise DomainError(
                            "ci_check_conflict",
                            "CI check changed before this request",
                            409,
                        )
                    session.refresh(existing)
                    row = existing
                else:
                    row = CiCheckResult(
                        id=new_id("CIC"),
                        project_id=delivery.project_id,
                        task_id=delivery.task_id,
                        delivery_id=delivery.id,
                        head_sha=head_sha,
                        check_name=check_name,
                        status=status,
                        exit_code=exit_code,
                        evidence_sha256=evidence,
                        run_ref=run_ref,
                        recorded_by=actor.actor_id,
                        version=1,
                        created_at=now(),
                    )
                    session.add(row)
                    session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="ci.check.recorded",
                    object_type="ci_check",
                    object_id=row.id,
                    project_id=delivery.project_id,
                    payload={
                        "delivery_id": delivery.id,
                        "check_name": row.check_name,
                        "status": row.status,
                        "head_sha": row.head_sha,
                    },
                )
                return {"ci_check": _ci_check_view(row)}

            return self._idempotent(
                session, scope, idempotency_key, request_payload, action
            )

    def list_ci_checks(self, actor: ActorContext, delivery_id: str) -> dict:
        with self.database.session() as session:
            delivery = session.get(GitDelivery, delivery_id)
            if delivery is None:
                raise DomainError("not_found", "delivery not found", 404)
            task = session.get(Task, delivery.task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            self._authorize(session, actor, "ci.check.read", delivery.project_id)
            rows = session.execute(
                select(CiCheckResult)
                .where(CiCheckResult.delivery_id == delivery.id)
                .order_by(CiCheckResult.check_name, CiCheckResult.created_at)
            ).scalars().all()
            return {
                "delivery_id": delivery.id,
                "items": [_ci_check_view(row) for row in rows],
            }

    def submit_layer_review(
        self,
        actor: ActorContext,
        review_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        project_id = ""
        task_id = ""
        attempt_id = ""
        try:
            with self.database.session() as session, session.begin():
                review = session.get(AcceptanceReview, review_id)
                if review is None:
                    raise DomainError(
                        "not_found", "acceptance review not found", 404
                    )
                task = session.get(Task, review.task_id)
                if task is None:
                    raise DomainError("not_found", "task not found", 404)
                project_id = task.project_id
                task_id = task.id
                attempt_id = review.attempt_id
                self._authorize(session, actor, "acceptance.layer.review", project_id)
                request_payload = {
                    "review_id": review_id,
                    "actor_id": actor.actor_id,
                    "payload": payload,
                }
                scope = f"acceptance.layer:{project_id}:{actor.actor_id}:{review_id}"

                def action():
                    layer = payload.get("layer")
                    if layer == "functional":
                        raise DomainError(
                            "layer_reserved",
                            "functional layer is derived from acceptance reviews",
                            409,
                        )
                    if layer not in REVIEW_LAYERS:
                        raise DomainError("validation_error", "layer is invalid", 422)
                    if review.verdict != "passed":
                        raise DomainError(
                            "functional_not_passed",
                            "functional review is not passed",
                            409,
                        )
                    revision = session.get(TaskRevision, review.revision_id)
                    if (
                        revision is None
                        or review.revision_no != task.current_revision_no
                        or revision.id != task.current_revision_id
                    ):
                        raise DomainError(
                            "stale_layer_review",
                            "review revision is not current",
                            409,
                        )
                    delivery = latest_delivery_for_revision(
                        session, task.id, revision.id
                    )
                    if delivery is None or delivery.head_sha != review.head_sha:
                        raise DomainError(
                            "stale_layer_review",
                            "review head is not the latest delivery",
                            409,
                        )
                    head_sha = _sha40(payload.get("head_sha"), "head_sha")
                    if head_sha != review.head_sha:
                        raise DomainError(
                            "head_sha_mismatch",
                            "head_sha does not match the current delivery",
                            409,
                        )
                    evidence = _sha256_value(
                        payload.get("evidence_sha256"), "evidence_sha256"
                    )
                    verdict = payload.get("verdict")
                    if verdict not in {"passed", "failed"}:
                        raise DomainError(
                            "validation_error", "verdict is invalid", 422
                        )
                    failure_reason = payload.get("failure_reason", "")
                    if verdict == "passed" and failure_reason:
                        raise DomainError(
                            "validation_error",
                            "passed requires an empty failure_reason",
                            422,
                        )
                    if verdict == "failed" and (
                        not isinstance(failure_reason, str)
                        or not failure_reason.strip()
                    ):
                        raise DomainError(
                            "validation_error",
                            "failed requires failure_reason",
                            422,
                        )
                    attempt = session.get(ExecutionAttempt, review.attempt_id)
                    if attempt is None:
                        raise DomainError(
                            "invalid_state", "review attempt is missing", 409
                        )
                    submitted_by = delivery_submitter_for_review(
                        session, task.id, revision.id, review.head_sha
                    )
                    from . import xingbu

                    try:
                        xingbu._assert_isolation(
                            self,
                            session,
                            actor,
                            task,
                            revision,
                            attempt,
                            delivery_submitter=submitted_by,
                        )
                    except xingbu._SelfAcceptance as exc:
                        raise _LayerSelfAcceptance(exc.matched_field) from exc
                    existing_rows = session.execute(
                        select(ReviewLayerResult).where(
                            ReviewLayerResult.review_id == review.id
                        )
                    ).scalars().all()
                    if any(
                        row.reviewer_actor_id == actor.actor_id
                        and row.layer != layer
                        for row in existing_rows
                    ):
                        raise DomainError(
                            "layer_reviewer_conflict",
                            "different layers require different reviewers",
                            403,
                        )
                    current = next(
                        (
                            row
                            for row in existing_rows
                            if row.layer == layer
                            and row.reviewer_actor_id == actor.actor_id
                        ),
                        None,
                    )
                    if current is not None:
                        if current.verdict == verdict and current.head_sha == head_sha:
                            return {"layer_result": _layer_view(current)}
                        raise DomainError(
                            "duplicate_layer_review",
                            "layer review already exists",
                            409,
                        )
                    row = ReviewLayerResult(
                        id=new_id("LYR"),
                        project_id=project_id,
                        task_id=task_id,
                        revision_id=review.revision_id,
                        revision_no=review.revision_no,
                        review_id=review.id,
                        layer=layer,
                        verdict=verdict,
                        head_sha=head_sha,
                        reviewer_actor_id=actor.actor_id,
                        evidence_sha256=evidence,
                        failure_reason=failure_reason,
                        created_at=now(),
                    )
                    session.add(row)
                    session.flush()
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="acceptance.layer.reviewed",
                        object_type="review_layer_result",
                        object_id=row.id,
                        project_id=project_id,
                        payload={
                            "review_id": review.id,
                            "layer": row.layer,
                            "verdict": row.verdict,
                            "head_sha": row.head_sha,
                        },
                    )
                    return {"layer_result": _layer_view(row)}

                return self._idempotent(
                    session, scope, idempotency_key, request_payload, action
                )
        except _LayerSelfAcceptance as exc:
            with self.database.session() as session, session.begin():
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="acceptance.self_review_rejected",
                    object_type="acceptance_review",
                    object_id=review_id,
                    project_id=project_id or None,
                    payload={
                        "review_id": review_id,
                        "attempt_id": attempt_id,
                        "matched_field": exc.args[0] if exc.args else "",
                    },
                )
            raise DomainError(
                "self_acceptance_forbidden", "reviewer must be independent", 403
            )

    def list_layer_reviews(self, actor: ActorContext, review_id: str) -> dict:
        with self.database.session() as session:
            review = session.get(AcceptanceReview, review_id)
            if review is None:
                raise DomainError("not_found", "acceptance review not found", 404)
            task = session.get(Task, review.task_id)
            if task is None:
                raise DomainError("not_found", "task not found", 404)
            self._authorize(session, actor, "acceptance.read", task.project_id)
            rows = session.execute(
                select(ReviewLayerResult)
                .where(ReviewLayerResult.review_id == review.id)
                .order_by(ReviewLayerResult.created_at)
            ).scalars().all()
            return {
                "review_id": review.id,
                "items": [_layer_view(row) for row in rows],
            }

    def create_m3_approval(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        with self.database.session() as session, session.begin():
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "merge.approval.m3", task.project_id)
            project_id = task.project_id
            request_payload = {
                "task_id": task_id,
                "actor_id": actor.actor_id,
                "payload": payload,
            }
            scope = f"merge.approval:{project_id}:{actor.actor_id}:{task_id}"

            def action():
                expected = payload.get("expected_revision_no")
                if (
                    expected != task.current_revision_no
                    or not task.current_revision_id
                ):
                    raise DomainError(
                        "stale_m3_approval", "revision is not current", 409
                    )
                delivery = session.get(GitDelivery, payload.get("delivery_id"))
                if delivery is None or delivery.task_id != task_id:
                    raise DomainError("not_found", "delivery not found", 404)
                if delivery.revision_id != task.current_revision_id:
                    raise DomainError(
                        "stale_m3_approval",
                        "delivery revision is not current",
                        409,
                    )
                head_sha = _sha40(payload.get("head_sha"), "head_sha")
                if head_sha != delivery.head_sha:
                    raise DomainError(
                        "stale_m3_approval",
                        "head_sha does not match the delivery",
                        409,
                    )
                approval_ref = payload.get("approval_ref")
                if not isinstance(approval_ref, str) or not approval_ref.strip():
                    raise DomainError(
                        "validation_error", "approval_ref is required", 422
                    )
                approval_ref = approval_ref.strip()
                if len(approval_ref) > 500:
                    raise DomainError(
                        "validation_error", "approval_ref is too long", 422
                    )
                existing = session.execute(
                    select(MergeApproval).where(
                        MergeApproval.task_id == task_id,
                        MergeApproval.delivery_id == delivery.id,
                        MergeApproval.head_sha == head_sha,
                        MergeApproval.revision_no == task.current_revision_no,
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise DomainError(
                        "duplicate_m3_approval",
                        "M3 approval already exists",
                        409,
                    )
                row = MergeApproval(
                    id=new_id("M3A"),
                    project_id=project_id,
                    task_id=task_id,
                    delivery_id=delivery.id,
                    head_sha=head_sha,
                    revision_no=task.current_revision_no,
                    approved_by=actor.actor_id,
                    approval_ref=approval_ref,
                    created_at=now(),
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="merge.approval.recorded",
                    object_type="merge_approval",
                    object_id=row.id,
                    project_id=project_id,
                    payload={
                        "delivery_id": row.delivery_id,
                        "head_sha": row.head_sha,
                        "revision_no": row.revision_no,
                    },
                )
                return {"approval": _m3_view(row)}

            return self._idempotent(
                session, scope, idempotency_key, request_payload, action
            )

    def list_m3_approvals(self, actor: ActorContext, task_id: str) -> dict:
        with self.database.session() as session:
            task = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "merge.gate.check", task.project_id)
            rows = session.execute(
                select(MergeApproval)
                .where(MergeApproval.task_id == task_id)
                .order_by(MergeApproval.created_at)
            ).scalars().all()
            return {"items": [_m3_view(row) for row in rows]}

    def create_bug_report(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.create_report(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_bug_reports(
        self, actor: ActorContext, project_id: str, *, limit: int = 20, offset: int = 0
    ) -> dict:
        from . import bugs

        return bugs.list_reports(
            self, actor, project_id, limit=limit, offset=offset
        )

    def get_bug_report(self, actor: ActorContext, report_id: str) -> dict:
        from . import bugs

        return bugs.get_report(self, actor, report_id)

    def list_bug_cases(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        module_key: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import bugs

        return bugs.list_cases(
            self,
            actor,
            project_id,
            status=status,
            module_key=module_key,
            limit=limit,
            offset=offset,
        )

    def get_bug_case(self, actor: ActorContext, case_id: str) -> dict:
        from . import bugs

        return bugs.get_case(self, actor, case_id)

    def dispatch_fix_task(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.dispatch_fix_task(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_fix_tasks(self, actor: ActorContext, case_id: str) -> dict:
        from . import bugs

        return bugs.list_fix_tasks(self, actor, case_id)

    def submit_bug_retest(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.submit_retest(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_bug_retests(
        self, actor: ActorContext, case_id: str, *, retest_round: int | None = None
    ) -> dict:
        from . import bugs

        return bugs.list_retests(
            self, actor, case_id, retest_round=retest_round
        )

    def close_bug_case(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.close_case(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def reopen_bug_case(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.reopen_case(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def bind_bug_target_release(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import bugs

        return bugs.bind_bug_target_release(
            self, actor, case_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_bug_target_releases(
        self,
        actor: ActorContext,
        case_id: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        from . import bugs

        return bugs.list_bug_target_releases(
            self, actor, case_id, limit=limit, offset=offset
        )

    def get_bug_center(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        module_key: str | None = None,
        target_env: str | None = None,
        reporter_actor_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_bug_center(
            self, actor, project_id,
            status=status, module_key=module_key, target_env=target_env,
            reporter_actor_id=reporter_actor_id, limit=limit, offset=offset,
        )

    def get_bug_case_detail(self, actor: ActorContext, case_id: str) -> dict:
        from . import gui_views

        return gui_views.get_bug_case_detail(self, actor, case_id)

    def get_delivery_center(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_delivery_center(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def get_resources_overview(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_resources_overview(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def get_token_board(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_token_board(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def get_agent_registry(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_agent_registry(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def get_knowledge_skill_board(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_knowledge_skill_board(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def get_todo_center(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_todo_center(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def get_governance_health(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import gui_views

        return gui_views.get_governance_health(
            self, actor, project_id, limit=limit, offset=offset,
        )

    def global_search(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        q,
        kinds=None,
        limit: int = 20,
    ) -> dict:
        from . import diagnostics

        return diagnostics.global_search(
            self, actor, project_id, q=q, kinds=kinds, limit=limit,
        )

    def export_redacted_diagnostics(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        sections=None,
        time_from=None,
        time_to=None,
        limit: int = 500,
        export_format: str = "json",
    ) -> dict:
        from . import diagnostics

        return diagnostics.export_redacted_diagnostics(
            self, actor, project_id, sections=sections, time_from=time_from,
            time_to=time_to, limit=limit, export_format=export_format,
        )

    def submit_skill_security_review(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.submit_skill_security_review(
            self,
            actor,
            project_id,
            skill_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def list_skill_security_reviews(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_skill_security_reviews(
            self,
            actor,
            project_id,
            skill_id,
            limit=limit,
            offset=offset,
        )

    def register_tool(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import tools

        return tools.register_tool(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_tools(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        tool_kind: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import tools

        return tools.list_tools(
            self,
            actor,
            project_id,
            tool_kind=tool_kind,
            status=status,
            limit=limit,
            offset=offset,
        )

    def approve_tool(
        self,
        actor: ActorContext,
        project_id: str,
        tool_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import tools

        return tools.approve_tool(
            self,
            actor,
            project_id,
            tool_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def update_tool_status(
        self,
        actor: ActorContext,
        project_id: str,
        tool_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import tools

        return tools.update_tool_status(
            self,
            actor,
            project_id,
            tool_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def grant_tool_authorization(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import tools

        return tools.grant_tool_authorization(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_tool_authorizations(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import tools

        return tools.list_tool_authorizations(
            self,
            actor,
            task_id,
            status=status,
            limit=limit,
            offset=offset,
        )

    def revoke_tool_authorization(
        self,
        actor: ActorContext,
        grant_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import tools

        return tools.revoke_tool_authorization(
            self, actor, grant_id, payload=payload, idempotency_key=idempotency_key
        )

    def invoke_registered_tool(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        tool_key: str,
        action: str,
        arguments: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import tools

        return tools.invoke_registered_tool(
            self,
            actor,
            task_id,
            tool_key=tool_key,
            action=action,
            arguments=arguments,
            idempotency_key=idempotency_key,
        )

    def create_release_build(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.create_build(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_builds(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import release

        return release.list_builds(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def get_release_build(self, actor: ActorContext, build_id: str) -> dict:
        from . import release

        return release.get_build(self, actor, build_id)

    def verify_release_build(
        self,
        actor: ActorContext,
        build_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.verify_build(
            self, actor, build_id, payload=payload, idempotency_key=idempotency_key
        )

    def revoke_release_build(
        self,
        actor: ActorContext,
        build_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.revoke_build(
            self, actor, build_id, payload=payload, idempotency_key=idempotency_key
        )

    def create_release_approval(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.create_approval(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_approvals(self, actor: ActorContext, build_id: str) -> dict:
        from . import release

        return release.list_approvals(self, actor, build_id)

    def deploy_release(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        if (
            payload.get("target_env") == "production"
            and payload.get("release_level") != "R3"
        ):
            raise DomainError(
                "r3_approval_required",
                "production deployment requires an R3 owner approval",
                403,
            )
        from . import release

        return release.deploy(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_deployments(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        target_env: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import release

        return release.list_deployments(
            self,
            actor,
            project_id,
            target_env=target_env,
            limit=limit,
            offset=offset,
        )

    def get_active_release(
        self, actor: ActorContext, project_id: str, *, target_env: str
    ) -> dict:
        from . import release

        return release.get_active_release(
            self, actor, project_id, target_env=target_env
        )

    def rollback_release(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import release

        return release.rollback(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_release_rollbacks(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        target_env: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import release

        return release.list_rollbacks(
            self,
            actor,
            project_id,
            target_env=target_env,
            limit=limit,
            offset=offset,
        )

    def create_org_department(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.create_department(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_org_departments(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_departments(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def update_org_department(
        self,
        actor: ActorContext,
        project_id: str,
        department_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.update_department(
            self,
            actor,
            project_id,
            department_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def register_org_roster(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.register_roster(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_org_rosters(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        department_key: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_rosters(
            self,
            actor,
            project_id,
            department_key=department_key,
            status=status,
            limit=limit,
            offset=offset,
        )

    def certify_org_roster(
        self,
        actor: ActorContext,
        project_id: str,
        roster_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.certify_roster(
            self,
            actor,
            project_id,
            roster_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def list_org_certification_events(
        self, actor: ActorContext, project_id: str, roster_id: str
    ) -> dict:
        from . import org_governance

        return org_governance.list_certification_events(
            self, actor, project_id, roster_id
        )

    def create_account_pool_entry(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.create_account_entry(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_account_pool_entries(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_account_entries(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def decide_account_pool_entry(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.decide_account_entry(
            self,
            actor,
            project_id,
            entry_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def create_quota_policy(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.create_quota_policy(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_quota_policies(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_quota_policies(
            self, actor, project_id, limit=limit, offset=offset
        )

    def update_quota_policy(
        self,
        actor: ActorContext,
        project_id: str,
        policy_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.update_quota_policy(
            self,
            actor,
            project_id,
            policy_id,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def evaluate_governance_dispatch(
        self, actor: ActorContext, project_id: str, *, payload: dict
    ) -> dict:
        from . import org_governance

        return org_governance.evaluate_dispatch(
            self, actor, project_id, payload=payload
        )

    def record_quota_usage(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.record_quota_usage(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_quota_usage(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        department_key: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_quota_usage(
            self,
            actor,
            project_id,
            department_key=department_key,
            limit=limit,
            offset=offset,
        )

    def reserve_task_budget_with_governance(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import org_governance

        return org_governance.reserve_task_budget_with_governance(
            self, actor, task_id, payload=payload, idempotency_key=idempotency_key
        )

    def get_quota_usage_report(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        period: str,
        department_key: str | None = None,
    ) -> dict:
        from . import org_governance

        return org_governance.get_quota_usage_report(
            self,
            actor,
            project_id,
            period=period,
            department_key=department_key,
        )

    def list_account_governance(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        from . import org_governance

        return org_governance.list_account_governance(
            self,
            actor,
            project_id,
            status=status,
            limit=limit,
            offset=offset,
        )

    def create_knowledge_entry(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.create_knowledge_entry(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_knowledge_entries(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        q: str | None = None,
        category: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_knowledge_entries(
            self,
            actor,
            project_id,
            q=q,
            category=category,
            status=status,
            limit=limit,
            offset=offset,
        )

    def get_knowledge_entry(
        self, actor: ActorContext, project_id: str, entry_id: str
    ) -> dict:
        from . import knowledge

        return knowledge.get_knowledge_entry(self, actor, project_id, entry_id)

    def add_knowledge_version(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.add_knowledge_version(
            self, actor, project_id, entry_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def submit_knowledge_entry(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.submit_knowledge_entry(
            self, actor, project_id, entry_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def review_knowledge_entry(
        self,
        actor: ActorContext,
        project_id: str,
        entry_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.review_knowledge_entry(
            self, actor, project_id, entry_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def assess_task_context(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        revision_id: str | None = None,
        features: dict,
        policy_version: str,
        idempotency_key: str | None,
        evidence_complete: bool | None = None,
        expected_version: int | None = None,
    ) -> dict:
        from . import memory

        return memory.assess_task_context(
            self, actor, task_id, revision_id=revision_id,
            features=features, policy_version=policy_version,
            idempotency_key=idempotency_key,
            evidence_complete=evidence_complete,
            expected_version=expected_version,
        )

    def resolve_context_budget(
        self,
        actor: ActorContext,
        profile_id: str,
        *,
        difficulty: str,
        policy_version: str | None = None,
    ) -> dict:
        from . import memory

        return memory.resolve_context_budget(
            self, actor, profile_id, difficulty=difficulty,
            policy_version=policy_version,
        )

    def upsert_session_budget_config(
        self,
        actor: ActorContext,
        profile_id: str,
        *,
        difficulty: str,
        context_capacity_tokens: int,
        output_reserve_tokens: int,
        soft_compress_ratio: int,
        hard_rotate_ratio: int,
        policy_version: str,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.upsert_session_budget_config(
            self, actor, profile_id, difficulty=difficulty,
            context_capacity_tokens=context_capacity_tokens,
            output_reserve_tokens=output_reserve_tokens,
            soft_compress_ratio=soft_compress_ratio,
            hard_rotate_ratio=hard_rotate_ratio,
            policy_version=policy_version,
            idempotency_key=idempotency_key,
        )

    def persist_memory_artifact(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        task_id: str | None = None,
        session_id: str | None = None,
        event_id: str | None = None,
        artifact_kind: str,
        storage_ref: str,
        storage_sha256: str,
        byte_size: int,
        token_estimate: int | None = None,
        measurement_kind: str,
        visibility_scope: str,
        retention_class: str,
        ttl_at: str | None = None,
        inline_budget_bytes: int | None = None,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.persist_memory_artifact(
            self, actor, project_id, task_id=task_id, session_id=session_id,
            event_id=event_id, artifact_kind=artifact_kind,
            storage_ref=storage_ref, storage_sha256=storage_sha256,
            byte_size=byte_size, token_estimate=token_estimate,
            measurement_kind=measurement_kind,
            visibility_scope=visibility_scope,
            retention_class=retention_class, ttl_at=ttl_at,
            inline_budget_bytes=inline_budget_bytes,
            idempotency_key=idempotency_key,
        )

    def spill_memory_artifact(
        self,
        actor: ActorContext,
        artifact_id: str,
        *,
        storage_ref: str,
        storage_sha256: str,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.spill_memory_artifact(
            self, actor, artifact_id, storage_ref=storage_ref,
            storage_sha256=storage_sha256, idempotency_key=idempotency_key,
        )

    def get_memory_artifact(self, actor: ActorContext, artifact_id: str) -> dict:
        from . import memory

        return memory.get_memory_artifact(self, actor, artifact_id)

    def create_memory_reference(
        self,
        actor: ActorContext,
        artifact_id: str,
        *,
        target_object_type: str,
        target_object_id: str,
        relation: str,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.create_memory_reference(
            self, actor, artifact_id,
            target_object_type=target_object_type,
            target_object_id=target_object_id,
            relation=relation, idempotency_key=idempotency_key,
        )

    def recall_memory(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        anchor_object_type: str,
        anchor_object_id: str,
        task_id: str | None = None,
        session_id: str | None = None,
        max_hops: int = 2,
        max_artifacts: int = 16,
        max_bytes: int = 65536,
    ) -> dict:
        from . import memory

        return memory.recall_memory(
            self, actor, project_id,
            anchor_object_type=anchor_object_type,
            anchor_object_id=anchor_object_id, task_id=task_id,
            session_id=session_id, max_hops=max_hops,
            max_artifacts=max_artifacts, max_bytes=max_bytes,
        )

    def get_session_context_state(self, actor: ActorContext, session_id: str) -> dict:
        from . import memory

        return memory.get_session_context_state(self, actor, session_id)

    def record_context_usage(
        self,
        actor: ActorContext,
        session_id: str,
        *,
        used_tokens: int | None = None,
        measurement_kind: str,
        conservative_upper_bound_tokens: int | None = None,
        expected_version: int | None = None,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.record_context_usage(
            self, actor, session_id, used_tokens=used_tokens,
            measurement_kind=measurement_kind,
            conservative_upper_bound_tokens=conservative_upper_bound_tokens,
            expected_version=expected_version,
            idempotency_key=idempotency_key,
        )

    def checkpoint_session(
        self,
        actor: ActorContext,
        session_id: str,
        *,
        checkpoint_ref: str,
        checkpoint_sha256: str,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.checkpoint_session(
            self, actor, session_id,
            checkpoint_ref=checkpoint_ref,
            checkpoint_sha256=checkpoint_sha256,
            idempotency_key=idempotency_key,
        )

    def list_session_checkpoints(
        self,
        actor: ActorContext,
        session_id: str,
        *,
        limit: int = 50,
    ) -> dict:
        from . import memory

        return memory.list_session_checkpoints(
            self, actor, session_id, limit=limit)

    def rotate_session(
        self,
        actor: ActorContext,
        session_id: str,
        *,
        reason: str,
        handoff_packet: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.rotate_session(
            self, actor, session_id, reason=reason,
            handoff_packet=handoff_packet,
            idempotency_key=idempotency_key,
        )

    def get_session_handoff(
        self, actor: ActorContext, handoff_id: str
    ) -> dict:
        from . import memory

        return memory.get_session_handoff(self, actor, handoff_id)

    def recover_session(
        self,
        actor: ActorContext,
        handoff_id: str,
        *,
        new_session_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        from . import memory

        return memory.recover_session(
            self, actor, handoff_id,
            new_session_id=new_session_id,
            idempotency_key=idempotency_key,
        )

    def search_knowledge(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        q: str | None = None,
        category: str | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.search_knowledge(
            self,
            actor,
            project_id,
            q=q,
            category=category,
            status=status,
            limit=limit,
            offset=offset,
        )

    def create_knowledge_ref(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.create_knowledge_ref(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_knowledge_refs(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        source_type: str | None = None,
        source_id: str | None = None,
        ref_type: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_knowledge_refs(
            self,
            actor,
            project_id,
            source_type=source_type,
            source_id=source_id,
            ref_type=ref_type,
            limit=limit,
            offset=offset,
        )

    def list_knowledge_events(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_knowledge_events(
            self,
            actor,
            project_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit,
            offset=offset,
        )

    def create_skill(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.create_skill(
            self, actor, project_id, payload=payload, idempotency_key=idempotency_key
        )

    def list_skills(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_skills(
            self, actor, project_id, status=status, limit=limit, offset=offset
        )

    def get_skill(self, actor: ActorContext, project_id: str, skill_id: str) -> dict:
        from . import knowledge

        return knowledge.get_skill(self, actor, project_id, skill_id)

    def add_skill_version(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.add_skill_version(
            self, actor, project_id, skill_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def submit_skill(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.submit_skill(
            self, actor, project_id, skill_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def review_skill(
        self,
        actor: ActorContext,
        project_id: str,
        skill_id: str,
        *,
        payload: dict,
        idempotency_key: str | None,
    ) -> dict:
        from . import knowledge

        return knowledge.review_skill(
            self, actor, project_id, skill_id,
            payload=payload, idempotency_key=idempotency_key,
        )

    def list_skill_events(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        skill_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        from . import knowledge

        return knowledge.list_skill_events(
            self,
            actor,
            project_id,
            skill_id=skill_id,
            limit=limit,
            offset=offset,
        )

    def _require_agent_instance(
        self, session: Session, agent_instance_id: str
    ) -> AgentInstance:
        if not isinstance(agent_instance_id, str) or not agent_instance_id.strip():
            raise DomainError(
                "invalid_daemon_binding", "agent_instance_id is invalid", 422
            )
        row = session.get(AgentInstance, agent_instance_id)
        if row is not None:
            return row
        is_daemon_or_boot = (
            agent_instance_id.startswith("INS-")
            or session.get(WorkerInstance, agent_instance_id) is not None
            or session.execute(
                select(WorkerInstance.instance_id)
                .where(WorkerInstance.boot_id == agent_instance_id)
                .limit(1)
            ).first()
            is not None
        )
        if is_daemon_or_boot or not agent_instance_id.startswith("AIN-"):
            raise DomainError(
                "invalid_daemon_binding",
                "boot_id or worker_instance_id cannot be used as agent_instance_id",
                422,
            )
        raise DomainError(
            "not_found", f"agent instance not found: {agent_instance_id}", 404
        )

    def _validate_writeback_session(
        self, session: Session, lease: ExecutionLease, session_id: str
    ) -> AgentSession:
        if not isinstance(session_id, str) or not session_id.strip():
            raise DomainError("invalid_daemon_binding", "session_id is invalid", 422)
        sess = session.get(AgentSession, session_id)
        if sess is None:
            if not session_id.startswith("SES-"):
                raise DomainError(
                    "invalid_daemon_binding", "session_id format is invalid", 422
                )
            raise DomainError("not_found", f"agent session not found: {session_id}", 404)
        if (
            lease.agent_instance_id is not None
            and sess.agent_instance_id != lease.agent_instance_id
        ):
            raise DomainError(
                "invalid_daemon_binding",
                "session_id does not belong to lease agent_instance_id",
                422,
            )
        if sess.status != "active" or (
            lease.session_id is not None and sess.id != lease.session_id
        ):
            raise DomainError(
                "stale_session", "session is rotated or no longer active", 409
            )
        return sess

    def _verify_active_mandate(
        self,
        session: Session,
        mandate_id: str | None,
        *,
        project_id: str,
        task: Task | None,
        profile_id: str,
        executor_kind: str | None = None,
    ) -> TaskMandate:
        if not mandate_id:
            raise DomainError(
                "mandate_required",
                "active Task Mandate is required when a task is bound",
                403,
            )
        mandate = self._require(session, TaskMandate, mandate_id, "task mandate")
        if mandate.project_id != project_id:
            raise DomainError(
                "cross_project_mandate_denied",
                "mandate project does not match target project",
                403,
            )
        if mandate.status == "revoked":
            raise DomainError("mandate_revoked", "task mandate has been revoked", 403)
        if mandate.status == "expired":
            raise DomainError("mandate_expired", "task mandate has expired", 403)
        if mandate.expires_at:
            exp = self._parse_time(mandate.expires_at)
            if exp is not None and datetime.now(timezone.utc) >= exp:
                raise DomainError("mandate_expired", "task mandate has expired", 403)
        if mandate.status == "superseded":
            raise DomainError(
                "mandate_superseded", "task mandate has been superseded", 409
            )
        if mandate.status != "active":
            raise DomainError("mandate_revoked", "task mandate is not active", 403)
        if task is not None:
            if mandate.task_id != task.id:
                raise DomainError(
                    "mandate_scope_exceeded",
                    "mandate does not belong to target task",
                    403,
                )
            if mandate.revision_id != task.current_revision_id:
                raise DomainError(
                    "mandate_superseded",
                    "mandate revision does not match current task revision",
                    409,
                )
        if (
            mandate.target_profile_id is not None
            and mandate.target_profile_id != profile_id
        ):
            raise DomainError(
                "mandate_scope_exceeded",
                "mandate target_profile_id does not match profile",
                403,
            )
        if (
            executor_kind is not None
            and mandate.allowed_executors
            and executor_kind not in mandate.allowed_executors
        ):
            raise DomainError(
                "mandate_scope_exceeded",
                "executor_kind is not permitted by mandate",
                403,
            )
        return mandate

    def _occupied_node_slots(self, session: Session, node_id: str) -> int:
        legacy_leases = session.execute(
            select(func.count())
            .select_from(ExecutionLease)
            .where(
                ExecutionLease.worker_id == node_id,
                ExecutionLease.status == "active",
                ExecutionLease.agent_instance_id.is_(None),
            )
        ).scalar_one()
        active_inst_ids = set(
            session.execute(
                select(AgentInstance.id).where(
                    AgentInstance.node_id == node_id,
                    AgentInstance.lifecycle_status.in_(AGENT_INSTANCE_SLOT_STATUSES),
                )
            ).scalars().all()
        )
        leased_inst_ids = set(
            session.execute(
                select(ExecutionLease.agent_instance_id).where(
                    ExecutionLease.worker_id == node_id,
                    ExecutionLease.status == "active",
                    ExecutionLease.agent_instance_id.isnot(None),
                )
            ).scalars().all()
        )
        return int(legacy_leases) + len(active_inst_ids | leased_inst_ids)

    def _spawn_agent_instance_in_tx(
        self,
        session: Session,
        actor: ActorContext,
        project_id: str,
        *,
        profile_id: str,
        node_id: str,
        daemon_instance_id: str,
        parent_instance_id: str | None = None,
        bound_task_id: str | None = None,
        bound_mandate_id: str | None = None,
    ) -> AgentInstance:
        """事务内实例创建主体。

        调用方必须已开启事务；本函数严禁再次 ``begin()``。外层
        ``spawn_agent_instance`` 复用本实现并保留独立事务与幂等行为。
        """
        profile = self._require(session, AgentProfile, profile_id, "agent profile")
        if profile.project_id != project_id:
            raise DomainError(
                "forbidden", "profile does not belong to project", 403
            )
        if profile.status != "active":
            raise DomainError(
                "profile_disabled", "agent profile is disabled or archived", 409
            )
        worker = self._require(session, Worker, node_id, "worker")
        node_state = session.get(NodeLifecycleState, worker.id)
        if node_state is not None:
            if node_state.lifecycle_state == "offline":
                raise DomainError("node_offline", "node is offline", 409)
            if node_state.lifecycle_state == "draining":
                raise DomainError("node_draining", "node is draining", 409)
            if int(node_state.share_paused) == 1:
                raise DomainError(
                    "node_share_paused", "node share is paused", 409)
        if actor.actor_type == WORKER:
            self._check_worker_owner(session, actor, worker)
        daemon = self._require(
            session, WorkerInstance, daemon_instance_id, "worker instance"
        )
        if daemon.worker_id != worker.id:
            raise DomainError(
                "invalid_daemon_binding",
                "daemon_instance_id does not belong to node_id",
                422,
            )
        self._assert_not_superseded(session, daemon)
        if daemon.status != "online" or worker.status != "online":
            raise DomainError(
                "worker_offline", "node or daemon is not online", 409
            )
        if parent_instance_id is not None:
            parent_inst = self._require_agent_instance(session, parent_instance_id)
            if parent_inst.project_id != project_id:
                raise DomainError(
                    "cross_project_mandate_denied",
                    "parent instance belongs to another project",
                    403,
                )
        bound_task_resolved = bound_task_id
        task_row = None
        if bound_task_id is not None:
            task_row = self._require(session, Task, bound_task_id, "task")
            if task_row.project_id != project_id:
                raise DomainError(
                    "cross_project_mandate_denied",
                    "bound_task_id belongs to another project",
                    403,
                )
        if bound_mandate_id is not None:
            mandate_row = self._verify_active_mandate(
                session,
                bound_mandate_id,
                project_id=project_id,
                task=task_row,
                profile_id=profile.id,
            )
            if bound_task_resolved is None:
                bound_task_resolved = mandate_row.task_id
        limits = self._effective_limits(
            worker.resource_limits, daemon.resource_limits
        )
        if set(RESOURCE_LIMIT_UNITS) - set(limits):
            raise DomainError(
                "resource_exceeded",
                "worker resource configuration is incomplete",
                409,
            )
        occupied_slots = self._occupied_node_slots(session, worker.id)
        slot_cap = int(limits["slots"])
        if node_state is not None:
            if node_state.hard_slot_limit is not None:
                slot_cap = min(slot_cap, int(node_state.hard_slot_limit))
            if node_state.max_concurrent_slots_override is not None:
                slot_cap = min(
                    slot_cap, int(node_state.max_concurrent_slots_override))
        if slot_cap < 1 or occupied_slots >= slot_cap:
            raise DomainError(
                "resource_slot_exceeded",
                "node physical execution slots exhausted",
                409,
            )
        if self._limit_violations(daemon.last_metrics, limits):
            raise DomainError(
                "resource_exceeded",
                "latest host metrics do not permit spawn",
                409,
            )
        active_profile_count = session.execute(
            select(func.count())
            .select_from(AgentInstance)
            .where(
                AgentInstance.profile_id == profile.id,
                AgentInstance.lifecycle_status.notin_(
                    AGENT_INSTANCE_TERMINAL_STATUSES
                ),
            )
        ).scalar_one()
        if active_profile_count >= profile.max_concurrent_instances:
            raise DomainError(
                "profile_concurrency_exceeded",
                "profile max_concurrent_instances limit reached",
                409,
            )
        ts = now()
        row = AgentInstance(
            id=new_id("AIN"),
            project_id=project_id,
            profile_id=profile.id,
            node_id=worker.id,
            daemon_instance_id=daemon.instance_id,
            parent_instance_id=parent_instance_id,
            bound_task_id=bound_task_resolved,
            bound_mandate_id=bound_mandate_id,
            current_session_id=None,
            lifecycle_status="created",
            stop_reason=None,
            started_at=None,
            last_active_at=ts,
            ended_at=None,
            created_by=actor.actor_id,
            created_at=ts,
            updated_at=ts,
            version=1,
        )
        session.add(row)
        session.flush()
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="agent.instance.spawned",
            object_type="agent_instance",
            object_id=row.id,
            project_id=project_id,
            payload={
                "profile_id": profile.id,
                "node_id": worker.id,
                "daemon_instance_id": daemon.instance_id,
            },
        )
        return row

    def _evaluate_capability_admission_in_tx(
        self,
        session: Session,
        actor: ActorContext,
        *,
        task: Task,
        revision_id: str,
        profile_id: str,
        mandate_id: str,
        node_id: str,
        daemon_instance_id: str,
        executor_kind: str,
        model_id: str,
        model_capabilities: list[str],
        available_tools: list[str],
        env_fingerprint: str,
        required_capabilities: list[str],
        required_tools: list[str] | None,
        agent_instance_id: str,
    ) -> dict:
        """事务内能力准入判定与落账；调用方必须已开启事务，严禁 begin()。"""
        decision = self._decide_capability(
            session,
            actor=actor,
            task=task,
            revision_id=revision_id,
            profile_id=profile_id,
            mandate_id=mandate_id,
            node_id=node_id,
            daemon_instance_id=daemon_instance_id,
            executor_kind=executor_kind,
            model_id=model_id,
            model_capabilities=list(model_capabilities or []),
            available_tools=list(available_tools or []),
            env_fingerprint=env_fingerprint,
            required_capabilities=list(required_capabilities or []),
            required_tools=required_tools,
            agent_instance_id=agent_instance_id,
        )
        fingerprint = {
            "task_id": task.id,
            "revision_id": revision_id,
            "profile_id": profile_id,
            "agent_instance_id": agent_instance_id,
            "mandate_id": mandate_id,
            "executor_kind": executor_kind,
            "model_id": model_id,
            "env_fingerprint": env_fingerprint,
            "required_capabilities": list(required_capabilities or []),
            "verdict": decision["verdict"],
            "denial_code": decision["code"],
            "matched_evidence_ids": decision["matched"],
        }
        digest = hashlib.sha256(
            json.dumps(
                fingerprint, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        session.add(
            RuntimeCapabilityAdmission(
                id=new_id("RCA"),
                project_id=task.project_id,
                task_id=task.id,
                revision_id=revision_id,
                profile_id=profile_id,
                agent_instance_id=agent_instance_id,
                mandate_id=mandate_id,
                executor_kind=executor_kind,
                model_id=model_id,
                env_fingerprint=env_fingerprint,
                required_capabilities_json=list(required_capabilities or []),
                matched_evidence_ids_json=list(decision["matched"]),
                verdict=decision["verdict"],
                denial_code=decision["code"],
                decision_sha256=digest,
                created_by=actor.actor_id,
                created_at=now(),
            )
        )
        session.flush()
        return decision

    def _revoke_lease_in_tx(
        self,
        session: Session,
        lease: ExecutionLease,
        *,
        reason: str,
        actor: ActorContext | None = None,
        status: str = "revoked",
    ) -> None:
        """事务内核销租约；调用方必须已开启事务，本函数不写 ``lease_handoffs``。"""
        self._reclaim_lease(
            session,
            lease,
            status=status,
            reason=reason,
            audit_actor_type=actor.actor_type if actor else "system",
            audit_actor_id=actor.actor_id if actor else "system",
        )

    def _settle_reservations_in_tx(
        self,
        session: Session,
        *,
        instance_id: str,
        revoked_lease_ids: list[str],
        actor: ActorContext,
    ) -> dict:
        """实例排空时在同一写事务内按三类结算预算预留。

        调用方必须已开启写事务；本函数不 ``begin()``，也不调用
        ``settle_budget_reservation`` 等自带事务的外层公开入口。第 1 类
        未提交释放 active slot 与 reserved_*；第 2 类已提交 actual 按真实
        用量入 settled_*（差额归还）；第 3 类已提交 pending/unknown 全额转
        conservative_held_*，严禁当 0 释放。
        """
        scope = [BudgetReservation.agent_instance_id == instance_id]
        if revoked_lease_ids:
            scope.append(BudgetReservation.lease_id.in_(revoked_lease_ids))
        reservations = session.execute(
            select(BudgetReservation)
            .where(BudgetReservation.status == "reserved", or_(*scope))
            .order_by(
                BudgetReservation.pool_id,
                BudgetReservation.envelope_id,
                BudgetReservation.id,
            )
        ).scalars().all()
        released: list[str] = []
        settled: list[str] = []
        conservative_held: list[str] = []
        ts = now()
        for res in reservations:
            pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
            leaf = self._require(
                session, TaskBudgetEnvelope, res.envelope_id, "budget envelope")
            chain = self._lock_budget_chain(session, pool, leaf)
            before_pool = self._budget_snapshot(pool)
            pool.active_slots_held -= res.reserved_slots
            pool.reserved_calls -= res.reserved_calls
            pool.reserved_tokens -= res.reserved_tokens
            pool.reserved_cost_micros -= res.reserved_cost_micros
            for env_row in chain:
                env_row.active_slots_held -= res.reserved_slots
                env_row.reserved_calls -= res.reserved_calls
                env_row.reserved_tokens -= res.reserved_tokens
                env_row.reserved_cost_micros -= res.reserved_cost_micros
            if res.dispatch_committed == 0:
                event_kind = "release"
                res.status = "released"
                released.append(res.id)
            elif res.usage_kind == "actual":
                if (
                    res.actual_calls > res.reserved_calls
                    or res.actual_tokens > res.reserved_tokens
                    or res.actual_cost_micros > res.reserved_cost_micros
                ):
                    res.overrun_recorded = 1
                pool.settled_calls += res.actual_calls
                pool.settled_tokens += res.actual_tokens
                pool.settled_cost_micros += res.actual_cost_micros
                for env_row in chain:
                    env_row.settled_calls += res.actual_calls
                    env_row.settled_tokens += res.actual_tokens
                    env_row.settled_cost_micros += res.actual_cost_micros
                event_kind = "settle"
                res.status = "settled"
                res.settled_at = ts
                settled.append(res.id)
            else:
                pool.conservative_held_calls += res.reserved_calls
                pool.conservative_held_tokens += res.reserved_tokens
                pool.conservative_held_cost_micros += res.reserved_cost_micros
                for env_row in chain:
                    env_row.conservative_held_calls += res.reserved_calls
                    env_row.conservative_held_tokens += res.reserved_tokens
                    env_row.conservative_held_cost_micros += (
                        res.reserved_cost_micros)
                res.held_calls = res.reserved_calls
                res.held_tokens = res.reserved_tokens
                res.held_cost_micros = res.reserved_cost_micros
                res.usage_kind = "unknown"
                event_kind = "hold_unknown"
                res.status = "conservative_held"
                conservative_held.append(res.id)
            pool.version += 1
            pool.updated_at = ts
            for env_row in chain:
                env_row.version += 1
                env_row.updated_at = ts
            res.active_slot_held = 0
            res.settlement_idempotency_key = (
                f"instance_drained:{instance_id}:{res.id}")
            res.updated_at = ts
            res.version += 1
            self._budget_ledger(
                session,
                event_kind=event_kind,
                reservation_id=res.id,
                project_id=res.project_id,
                pool_id=res.pool_id,
                envelope_id=res.envelope_id,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                before={"pool": before_pool},
                after={"pool": self._budget_snapshot(pool)},
                payload={
                    "reason": "instance_drained",
                    "usage_kind": res.usage_kind,
                    "dispatch_committed": res.dispatch_committed,
                },
            )
        return {
            "released": released,
            "settled": settled,
            "conservative_held": conservative_held,
        }

    @staticmethod
    def _validate_str_list(values, field: str) -> list[str]:
        if not isinstance(values, list) or any(
            not isinstance(item, str) or not item.strip() for item in values
        ):
            raise DomainError("validation_error", f"{field} must be a list of strings", 422)
        return [item.strip() for item in values]

    def create_agent_profile(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        profile_key: str,
        display_name: str,
        role_kind: str,
        allowed_actions: list[str],
        allowed_tools: list[str],
        allowed_executors: list[str],
        allowed_path_prefixes: list[str],
        max_concurrent_instances: int = 1,
        agent_identity_id: str | None = None,
        roster_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        if not isinstance(profile_key, str) or not 2 <= len(profile_key.strip()) <= 64:
            raise DomainError("validation_error", "profile_key must be 2-64 chars", 422)
        if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 100:
            raise DomainError("validation_error", "display_name must be 1-100 chars", 422)
        if role_kind not in AGENT_PROFILE_ROLE_KINDS:
            raise DomainError("validation_error", "role_kind is invalid", 422)
        if (
            isinstance(max_concurrent_instances, bool)
            or not isinstance(max_concurrent_instances, int)
            or max_concurrent_instances < 1
        ):
            raise DomainError(
                "validation_error", "max_concurrent_instances must be >= 1", 422
            )
        norm_key = profile_key.strip()
        norm_name = display_name.strip()
        norm_actions = self._validate_str_list(allowed_actions, "allowed_actions")
        norm_tools = self._validate_str_list(allowed_tools, "allowed_tools")
        norm_executors = self._validate_str_list(allowed_executors, "allowed_executors")
        if not isinstance(allowed_path_prefixes, list):
            raise DomainError(
                "validation_error", "allowed_path_prefixes must be a list", 422
            )
        norm_prefixes = [_validate_module_path(item) for item in allowed_path_prefixes]
        payload = {
            "project_id": project_id,
            "profile_key": norm_key,
            "display_name": norm_name,
            "role_kind": role_kind,
            "allowed_actions": norm_actions,
            "allowed_tools": norm_tools,
            "allowed_executors": norm_executors,
            "allowed_path_prefixes": norm_prefixes,
            "max_concurrent_instances": max_concurrent_instances,
            "agent_identity_id": agent_identity_id,
            "roster_id": roster_id,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            self._authorize(session, actor, "agent.profile.create", project_id)
            self._require(session, Project, project_id, "project")

            def action():
                if agent_identity_id is not None:
                    self._require(
                        session, AgentIdentity, agent_identity_id, "agent identity"
                    )
                if roster_id is not None:
                    roster = self._require(
                        session, OrgAgentRoster, roster_id, "org roster"
                    )
                    if roster.project_id != project_id:
                        raise DomainError(
                            "validation_error",
                            "roster_id does not belong to project",
                            422,
                        )
                duplicate = session.execute(
                    select(AgentProfile).where(
                        AgentProfile.project_id == project_id,
                        AgentProfile.profile_key == norm_key,
                    )
                ).scalar_one_or_none()
                if duplicate is not None:
                    raise DomainError(
                        "conflict", "profile_key already exists in project", 409
                    )
                ts = now()
                row = AgentProfile(
                    id=new_id("PRF"),
                    project_id=project_id,
                    profile_key=norm_key,
                    display_name=norm_name,
                    role_kind=role_kind,
                    agent_identity_id=agent_identity_id,
                    roster_id=roster_id,
                    allowed_actions=norm_actions,
                    allowed_tools=norm_tools,
                    allowed_executors=norm_executors,
                    allowed_path_prefixes=norm_prefixes,
                    max_concurrent_instances=max_concurrent_instances,
                    status="active",
                    created_by=actor.actor_id,
                    created_at=ts,
                    updated_at=ts,
                    version=1,
                )
                session.add(row)
                session.flush()
                self._audit(
                    session,
                    actor_type=actor.actor_type,
                    actor_id=actor.actor_id,
                    action="agent.profile.created",
                    object_type="agent_profile",
                    object_id=row.id,
                    project_id=project_id,
                    payload={"profile_key": norm_key, "role_kind": role_kind},
                )
                return {"profile": _agent_profile(row)}

            return self._idempotent(
                session,
                f"agent.profile.create:{project_id}",
                idempotency_key,
                payload,
                action,
            )

    def spawn_agent_instance(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        profile_id: str,
        node_id: str,
        daemon_instance_id: str,
        parent_instance_id: str | None = None,
        bound_task_id: str | None = None,
        bound_mandate_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "project_id": project_id,
            "profile_id": profile_id,
            "node_id": node_id,
            "daemon_instance_id": daemon_instance_id,
            "parent_instance_id": parent_instance_id,
            "bound_task_id": bound_task_id,
            "bound_mandate_id": bound_mandate_id,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                self._authorize(session, actor, "agent.instance.spawn", project_id)
                self._require(session, Project, project_id, "project")
                session.execute(
                    update(Worker)
                    .where(Worker.id == node_id)
                    .values(version=Worker.version)
                )
                session.execute(
                    update(AgentProfile)
                    .where(AgentProfile.id == profile_id)
                    .values(version=AgentProfile.version)
                )

                def action():
                    row = self._spawn_agent_instance_in_tx(
                        session,
                        actor,
                        project_id,
                        profile_id=profile_id,
                        node_id=node_id,
                        daemon_instance_id=daemon_instance_id,
                        parent_instance_id=parent_instance_id,
                        bound_task_id=bound_task_id,
                        bound_mandate_id=bound_mandate_id,
                    )
                    return {"agent_instance": _agent_instance(row)}

                return self._idempotent(
                    session,
                    f"agent.instance.spawn:{project_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "agent.instance.spawn",
                "worker_instance",
                daemon_instance_id,
                exc.code,
                project_id=project_id,
            )
            raise

    def open_agent_session(
        self,
        actor: ActorContext,
        agent_instance_id: str,
        *,
        executor_kind: str,
        task_id: str | None = None,
        mandate_id: str | None = None,
        external_thread_ref: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        if not isinstance(executor_kind, str) or not executor_kind.strip():
            raise DomainError("validation_error", "executor_kind is required", 422)
        norm_executor = executor_kind.strip()
        payload = {
            "agent_instance_id": agent_instance_id,
            "executor_kind": norm_executor,
            "task_id": task_id,
            "mandate_id": mandate_id,
            "external_thread_ref": external_thread_ref,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        project_id_for_audit: str | None = None
        try:
            with self.database.session() as session, session.begin():
                inst_probe = self._require_agent_instance(session, agent_instance_id)
                project_id_for_audit = inst_probe.project_id
                self._authorize(
                    session, actor, "agent.session.open", inst_probe.project_id
                )
                session.execute(
                    update(AgentInstance)
                    .where(AgentInstance.id == inst_probe.id)
                    .values(updated_at=AgentInstance.updated_at)
                )

                def action():
                    inst = self._require(
                        session, AgentInstance, inst_probe.id, "agent instance"
                    )
                    worker = self._require(session, Worker, inst.node_id, "worker")
                    if actor.actor_type == WORKER:
                        self._check_worker_owner(session, actor, worker)
                    daemon = self._require(
                        session,
                        WorkerInstance,
                        inst.daemon_instance_id,
                        "worker instance",
                    )
                    self._assert_not_superseded(session, daemon)
                    if daemon.status != "online" or worker.status != "online":
                        raise DomainError(
                            "worker_offline", "node or daemon is not online", 409
                        )
                    if inst.lifecycle_status in AGENT_INSTANCE_TERMINAL_STATUSES:
                        raise DomainError(
                            "agent_instance_not_active",
                            "agent instance is in terminal state",
                            409,
                        )
                    profile = self._require(
                        session, AgentProfile, inst.profile_id, "agent profile"
                    )
                    if profile.status != "active":
                        raise DomainError(
                            "profile_disabled",
                            "agent profile is disabled or archived",
                            409,
                        )
                    if (
                        profile.allowed_executors
                        and norm_executor not in profile.allowed_executors
                    ):
                        raise DomainError(
                            "mandate_scope_exceeded",
                            "executor_kind is not allowed by profile",
                            403,
                        )
                    self._legacy_lease_gate(
                        session, self._active_lease_for_instance(session, inst.id)
                    )
                    existing_active = session.execute(
                        select(AgentSession).where(
                            AgentSession.agent_instance_id == inst.id,
                            AgentSession.status == "active",
                        )
                    ).scalar_one_or_none()
                    if existing_active is not None:
                        raise DomainError(
                            "active_session_conflict",
                            "agent instance already has an active session",
                            409,
                        )
                    if (
                        inst.bound_task_id is not None
                        and task_id is not None
                        and task_id != inst.bound_task_id
                    ):
                        raise DomainError(
                            "validation_error",
                            "task_id conflicts with instance bound_task_id",
                            422,
                        )
                    if (
                        inst.bound_mandate_id is not None
                        and mandate_id is not None
                        and mandate_id != inst.bound_mandate_id
                    ):
                        raise DomainError(
                            "validation_error",
                            "mandate_id conflicts with instance bound_mandate_id",
                            422,
                        )
                    effective_task_id = (
                        task_id if task_id is not None else inst.bound_task_id
                    )
                    effective_mandate_id = (
                        mandate_id if mandate_id is not None else inst.bound_mandate_id
                    )
                    task_row = None
                    if effective_task_id is not None:
                        task_row = self._require(session, Task, effective_task_id, "task")
                        if task_row.project_id != inst.project_id:
                            raise DomainError(
                                "cross_project_mandate_denied",
                                "task belongs to another project",
                                403,
                            )
                    if effective_task_id is not None or effective_mandate_id is not None:
                        mandate_row = self._verify_active_mandate(
                            session,
                            effective_mandate_id,
                            project_id=inst.project_id,
                            task=task_row,
                            profile_id=inst.profile_id,
                            executor_kind=norm_executor,
                        )
                        if effective_task_id is None:
                            effective_task_id = mandate_row.task_id

                    max_seq = (
                        session.execute(
                            select(func.max(AgentSession.seq_no)).where(
                                AgentSession.agent_instance_id == inst.id
                            )
                        ).scalar()
                        or 0
                    )
                    ts = now()
                    sess = AgentSession(
                        id=new_id("SES"),
                        project_id=inst.project_id,
                        agent_instance_id=inst.id,
                        profile_id=inst.profile_id,
                        task_id=effective_task_id,
                        mandate_id=effective_mandate_id,
                        seq_no=max_seq + 1,
                        previous_session_id=None,
                        executor_kind=norm_executor,
                        external_thread_ref=external_thread_ref,
                        status="active",
                        handoff_ref=None,
                        evidence_summary={},
                        opened_at=ts,
                        closed_at=None,
                        close_reason=None,
                        version=1,
                    )
                    session.add(sess)
                    session.flush()
                    inst.bound_task_id = effective_task_id
                    inst.bound_mandate_id = effective_mandate_id
                    inst.current_session_id = sess.id
                    inst.lifecycle_status = (
                        "running" if effective_task_id is not None else "idle"
                    )
                    inst.started_at = inst.started_at or ts
                    inst.last_active_at = ts
                    inst.updated_at = ts
                    inst.version += 1
                    if effective_task_id is not None:
                        self._task_event(
                            session,
                            task_id=effective_task_id,
                            event_type="agent.session.opened",
                            actor_id=actor.actor_id,
                            payload={
                                "agent_instance_id": inst.id,
                                "session_id": sess.id,
                                "seq_no": sess.seq_no,
                            },
                        )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="agent.session.opened",
                        object_type="agent_session",
                        object_id=sess.id,
                        project_id=inst.project_id,
                        payload={
                            "agent_instance_id": inst.id,
                            "seq_no": sess.seq_no,
                            "executor_kind": norm_executor,
                        },
                    )
                    session.flush()
                    return {
                        "session": _agent_session(sess),
                        "agent_instance": _agent_instance(inst),
                    }

                return self._idempotent(
                    session,
                    f"agent.session.open:{inst_probe.id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "agent.session.open",
                "agent_instance",
                str(agent_instance_id),
                exc.code,
                project_id=project_id_for_audit,
            )
            raise

    def _rotate_session_in_tx(
        self,
        session: Session,
        actor: ActorContext,
        inst: AgentInstance,
        *,
        expected_session_id: str,
        close_reason: str,
        handoff_ref: str | None = None,
        evidence_summary: dict | None = None,
        executor_kind: str | None = None,
        external_thread_ref: str | None = None,
        conflict_code: str = "stale_session",
        active_lease_policy: str = "rebind",
        version_conflict_code: str = "version_conflict",
    ) -> dict:
        """同事务 Session 轮转主体。

        调用方必须已开启事务；本函数严禁再次 ``begin()``。既有
        ``rotate_agent_session`` 保持 ``rebind`` 语义，Phase 4
        ``rotate_session`` 传 ``active_lease_policy='conflict'`` 以在旧租约
        未核销时零脏写拒绝。
        """
        expected_inst_version = inst.version
        worker = self._require(session, Worker, inst.node_id, "worker")
        if actor.actor_type == WORKER:
            self._check_worker_owner(session, actor, worker)
        daemon = self._require(
            session,
            WorkerInstance,
            inst.daemon_instance_id,
            "worker instance",
        )
        self._assert_not_superseded(session, daemon)
        if daemon.status != "online" or worker.status != "online":
            raise DomainError(
                "worker_offline", "node or daemon is not online", 409
            )
        if inst.lifecycle_status in AGENT_INSTANCE_TERMINAL_STATUSES:
            raise DomainError(
                "agent_instance_not_active",
                "agent instance is in terminal state",
                409,
            )
        profile = self._require(
            session, AgentProfile, inst.profile_id, "agent profile"
        )
        if profile.status != "active":
            raise DomainError(
                "profile_disabled",
                "agent profile is disabled or archived",
                409,
            )
        old_sess = session.get(AgentSession, expected_session_id)
        if (
            old_sess is None
            or old_sess.agent_instance_id != inst.id
            or old_sess.status != "active"
            or inst.current_session_id != old_sess.id
        ):
            raise DomainError(
                conflict_code,
                "expected_session_id is not the current active session",
                409,
            )
        next_executor = (
            executor_kind.strip()
            if isinstance(executor_kind, str) and executor_kind.strip()
            else old_sess.executor_kind
        )
        if (
            profile.allowed_executors
            and next_executor not in profile.allowed_executors
        ):
            raise DomainError(
                "mandate_scope_exceeded",
                "executor_kind is not allowed by profile",
                403,
            )
        effective_task_id = inst.bound_task_id or old_sess.task_id
        effective_mandate_id = inst.bound_mandate_id or old_sess.mandate_id
        if effective_task_id is not None or effective_mandate_id is not None:
            task_row = (
                self._require(session, Task, effective_task_id, "task")
                if effective_task_id is not None
                else None
            )
            self._verify_active_mandate(
                session,
                effective_mandate_id,
                project_id=inst.project_id,
                task=task_row,
                profile_id=inst.profile_id,
                executor_kind=next_executor,
            )

        active_lease = session.execute(
            select(ExecutionLease).where(
                ExecutionLease.agent_instance_id == inst.id,
                ExecutionLease.status == "active",
            )
        ).scalar_one_or_none()
        if active_lease is not None and active_lease_policy == "conflict":
            raise DomainError(
                "session_rotation_conflict",
                "agent instance still holds an active execution lease",
                409,
            )

        ts = now()
        old_sess.status = "rotated"
        old_sess.closed_at = ts
        old_sess.close_reason = close_reason.strip()
        if handoff_ref is not None:
            old_sess.handoff_ref = handoff_ref
        if evidence_summary is not None:
            old_sess.evidence_summary = dict(evidence_summary)
        old_sess.version += 1
        session.flush()

        new_sess = AgentSession(
            id=new_id("SES"),
            project_id=inst.project_id,
            agent_instance_id=inst.id,
            profile_id=inst.profile_id,
            task_id=effective_task_id,
            mandate_id=effective_mandate_id,
            seq_no=old_sess.seq_no + 1,
            previous_session_id=old_sess.id,
            executor_kind=next_executor,
            external_thread_ref=external_thread_ref,
            status="active",
            handoff_ref=handoff_ref,
            evidence_summary=(
                dict(evidence_summary)
                if evidence_summary is not None
                else {}
            ),
            opened_at=ts,
            closed_at=None,
            close_reason=None,
            version=1,
        )
        session.add(new_sess)
        session.flush()

        inst_result = session.execute(
            update(AgentInstance)
            .where(
                AgentInstance.id == inst.id,
                AgentInstance.version == expected_inst_version,
            )
            .values(
                current_session_id=new_sess.id,
                last_active_at=ts,
                updated_at=ts,
                version=expected_inst_version + 1,
            )
        )
        if inst_result.rowcount != 1:
            raise DomainError(
                version_conflict_code,
                "agent instance version changed during session rotation",
                409,
            )
        session.refresh(inst)

        if active_lease is not None:
            active_lease.session_id = new_sess.id
            active_lease.version += 1
            if active_lease.attempt_id:
                attempt = session.get(
                    ExecutionAttempt, active_lease.attempt_id
                )
                if attempt is not None:
                    attempt.session_id = new_sess.id

        if effective_task_id is not None:
            self._task_event(
                session,
                task_id=effective_task_id,
                event_type="agent.session.rotated",
                actor_id=actor.actor_id,
                payload={
                    "agent_instance_id": inst.id,
                    "previous_session_id": old_sess.id,
                    "new_session_id": new_sess.id,
                    "seq_no": new_sess.seq_no,
                },
            )
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="agent.session.rotated",
            object_type="agent_instance",
            object_id=inst.id,
            project_id=inst.project_id,
            payload={
                "previous_session_id": old_sess.id,
                "new_session_id": new_sess.id,
                "seq_no": new_sess.seq_no,
            },
        )
        session.flush()
        return {
            "old_sess": old_sess,
            "new_sess": new_sess,
            "inst": inst,
        }

    def rotate_agent_session(
        self,
        actor: ActorContext,
        agent_instance_id: str,
        *,
        expected_session_id: str,
        close_reason: str,
        handoff_ref: str | None = None,
        evidence_summary: dict | None = None,
        executor_kind: str | None = None,
        external_thread_ref: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        if not isinstance(close_reason, str) or not close_reason.strip():
            raise DomainError("validation_error", "close_reason is required", 422)
        if evidence_summary is not None and not isinstance(evidence_summary, dict):
            raise DomainError(
                "validation_error", "evidence_summary must be a JSON object", 422
            )
        payload = {
            "agent_instance_id": agent_instance_id,
            "expected_session_id": expected_session_id,
            "close_reason": close_reason.strip(),
            "handoff_ref": handoff_ref,
            "evidence_summary": evidence_summary,
            "executor_kind": executor_kind,
            "external_thread_ref": external_thread_ref,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        project_id_for_audit: str | None = None
        try:
            with self.database.session() as session, session.begin():
                inst_probe = self._require_agent_instance(session, agent_instance_id)
                project_id_for_audit = inst_probe.project_id
                self._authorize(
                    session, actor, "agent.session.rotate", inst_probe.project_id
                )
                session.execute(
                    update(AgentInstance)
                    .where(AgentInstance.id == inst_probe.id)
                    .values(updated_at=AgentInstance.updated_at)
                )

                def action():
                    inst = self._require(
                        session, AgentInstance, inst_probe.id, "agent instance"
                    )
                    rows = self._rotate_session_in_tx(
                        session,
                        actor,
                        inst,
                        expected_session_id=expected_session_id,
                        close_reason=close_reason,
                        handoff_ref=handoff_ref,
                        evidence_summary=evidence_summary,
                        executor_kind=executor_kind,
                        external_thread_ref=external_thread_ref,
                    )
                    return {
                        "previous_session": _agent_session(rows["old_sess"]),
                        "new_session": _agent_session(rows["new_sess"]),
                        "agent_instance": _agent_instance(rows["inst"]),
                    }

                return self._idempotent(
                    session,
                    f"agent.session.rotate:{inst_probe.id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "agent.session.rotate",
                "agent_instance",
                str(agent_instance_id),
                exc.code,
                project_id=project_id_for_audit,
            )
            raise

    def rebuild_agent_instance_on_daemon(
        self,
        actor: ActorContext,
        old_agent_instance_id: str,
        *,
        target_node_id: str,
        target_daemon_instance_id: str,
        executor_kind: str,
        handoff_ref: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        if not isinstance(executor_kind, str) or not executor_kind.strip():
            raise DomainError("validation_error", "executor_kind is required", 422)
        norm_executor = executor_kind.strip()
        payload = {
            "old_agent_instance_id": old_agent_instance_id,
            "target_node_id": target_node_id,
            "target_daemon_instance_id": target_daemon_instance_id,
            "executor_kind": norm_executor,
            "handoff_ref": handoff_ref,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        project_id_for_audit: str | None = None
        try:
            with self.database.session() as session, session.begin():
                old_probe = self._require_agent_instance(session, old_agent_instance_id)
                project_id_for_audit = old_probe.project_id
                self._authorize(
                    session, actor, "agent.instance.rebuild", old_probe.project_id
                )
                session.execute(
                    update(Worker)
                    .where(Worker.id == target_node_id)
                    .values(version=Worker.version)
                )
                session.execute(
                    update(AgentProfile)
                    .where(AgentProfile.id == old_probe.profile_id)
                    .values(version=AgentProfile.version)
                )

                def action():
                    old_inst = self._require(
                        session, AgentInstance, old_probe.id, "agent instance"
                    )
                    target_worker = self._require(
                        session, Worker, target_node_id, "worker"
                    )
                    if actor.actor_type == WORKER:
                        self._check_worker_owner(session, actor, target_worker)
                    target_daemon = self._require(
                        session,
                        WorkerInstance,
                        target_daemon_instance_id,
                        "worker instance",
                    )
                    if target_daemon.worker_id != target_worker.id:
                        raise DomainError(
                            "invalid_daemon_binding",
                            "target_daemon_instance_id does not belong to target_node_id",
                            422,
                        )
                    self._assert_not_superseded(session, target_daemon)
                    if target_daemon.status != "online" or target_worker.status != "online":
                        raise DomainError(
                            "worker_offline", "target node or daemon is not online", 409
                        )

                    old_daemon = self._require(
                        session,
                        WorkerInstance,
                        old_inst.daemon_instance_id,
                        "worker instance",
                    )
                    old_superseded = (
                        self._current_instance_id(session, old_daemon.worker_id)
                        != old_daemon.instance_id
                    )
                    if (
                        old_daemon.status == "online"
                        and not old_superseded
                        and old_inst.lifecycle_status
                        not in AGENT_INSTANCE_TERMINAL_STATUSES
                    ):
                        raise DomainError(
                            "invalid_daemon_binding",
                            "old daemon is still online and not superseded",
                            422,
                        )

                    ts = now()
                    dangling_leases = session.execute(
                        select(ExecutionLease).where(
                            ExecutionLease.agent_instance_id == old_inst.id,
                            ExecutionLease.status == "active",
                        )
                    ).scalars().all()
                    for lease in dangling_leases:
                        self._reclaim_lease(session, lease, reason="new_boot")

                    last_old_sess = session.execute(
                        select(AgentSession)
                        .where(AgentSession.agent_instance_id == old_inst.id)
                        .order_by(AgentSession.seq_no.desc())
                        .limit(1)
                    ).scalar_one_or_none()

                    active_old_sessions = session.execute(
                        select(AgentSession).where(
                            AgentSession.agent_instance_id == old_inst.id,
                            AgentSession.status == "active",
                        )
                    ).scalars().all()
                    for sess in active_old_sessions:
                        sess.status = "aborted"
                        sess.closed_at = ts
                        sess.close_reason = "daemon_rebuild"
                        sess.version += 1

                    if old_inst.lifecycle_status != "recycled":
                        old_inst.lifecycle_status = "recycled"
                        old_inst.stop_reason = old_inst.stop_reason or "daemon_rebuild"
                        old_inst.current_session_id = None
                        old_inst.ended_at = old_inst.ended_at or ts
                        old_inst.updated_at = ts
                        old_inst.version += 1
                    session.flush()

                    profile = self._require(
                        session, AgentProfile, old_inst.profile_id, "agent profile"
                    )
                    if profile.status != "active":
                        raise DomainError(
                            "profile_disabled",
                            "agent profile is disabled or archived",
                            409,
                        )
                    if (
                        profile.allowed_executors
                        and norm_executor not in profile.allowed_executors
                    ):
                        raise DomainError(
                            "mandate_scope_exceeded",
                            "executor_kind is not allowed by profile",
                            403,
                        )

                    effective_task_id = old_inst.bound_task_id
                    effective_mandate_id = old_inst.bound_mandate_id
                    if effective_task_id is not None or effective_mandate_id is not None:
                        task_row = (
                            self._require(session, Task, effective_task_id, "task")
                            if effective_task_id is not None
                            else None
                        )
                        self._verify_active_mandate(
                            session,
                            effective_mandate_id,
                            project_id=old_inst.project_id,
                            task=task_row,
                            profile_id=profile.id,
                            executor_kind=norm_executor,
                        )

                    limits = self._effective_limits(
                        target_worker.resource_limits, target_daemon.resource_limits
                    )
                    if set(RESOURCE_LIMIT_UNITS) - set(limits):
                        raise DomainError(
                            "resource_exceeded",
                            "worker resource configuration is incomplete",
                            409,
                        )
                    occupied_slots = self._occupied_node_slots(session, target_worker.id)
                    if limits["slots"] < 1 or occupied_slots >= limits["slots"]:
                        raise DomainError(
                            "resource_slot_exceeded",
                            "target node physical execution slots exhausted",
                            409,
                        )
                    if self._limit_violations(target_daemon.last_metrics, limits):
                        raise DomainError(
                            "resource_exceeded",
                            "latest host metrics do not permit rebuild",
                            409,
                        )
                    active_profile_count = session.execute(
                        select(func.count())
                        .select_from(AgentInstance)
                        .where(
                            AgentInstance.profile_id == profile.id,
                            AgentInstance.lifecycle_status.notin_(
                                AGENT_INSTANCE_TERMINAL_STATUSES
                            ),
                        )
                    ).scalar_one()
                    if active_profile_count >= profile.max_concurrent_instances:
                        raise DomainError(
                            "profile_concurrency_exceeded",
                            "profile max_concurrent_instances limit reached",
                            409,
                        )

                    new_inst = AgentInstance(
                        id=new_id("AIN"),
                        project_id=old_inst.project_id,
                        profile_id=profile.id,
                        node_id=target_worker.id,
                        daemon_instance_id=target_daemon.instance_id,
                        parent_instance_id=old_inst.parent_instance_id,
                        bound_task_id=effective_task_id,
                        bound_mandate_id=effective_mandate_id,
                        current_session_id=None,
                        lifecycle_status=(
                            "running" if effective_task_id is not None else "idle"
                        ),
                        stop_reason=None,
                        started_at=ts,
                        last_active_at=ts,
                        ended_at=None,
                        created_by=actor.actor_id,
                        created_at=ts,
                        updated_at=ts,
                        version=1,
                    )
                    session.add(new_inst)
                    session.flush()

                    inherited_handoff = (
                        handoff_ref
                        or (last_old_sess.handoff_ref if last_old_sess else None)
                        or f"rebuild:{old_inst.id}"
                    )
                    inherited_evidence = {
                        "rebuilt_from_instance_id": old_inst.id,
                        "rebuilt_from_session_id": (
                            last_old_sess.id if last_old_sess is not None else None
                        ),
                    }
                    if last_old_sess is not None and isinstance(
                        last_old_sess.evidence_summary, dict
                    ):
                        inherited_evidence["prior_evidence"] = dict(
                            last_old_sess.evidence_summary
                        )

                    new_sess = AgentSession(
                        id=new_id("SES"),
                        project_id=old_inst.project_id,
                        agent_instance_id=new_inst.id,
                        profile_id=profile.id,
                        task_id=effective_task_id,
                        mandate_id=effective_mandate_id,
                        seq_no=1,
                        previous_session_id=None,
                        executor_kind=norm_executor,
                        external_thread_ref=None,
                        status="active",
                        handoff_ref=inherited_handoff,
                        evidence_summary=inherited_evidence,
                        opened_at=ts,
                        closed_at=None,
                        close_reason=None,
                        version=1,
                    )
                    session.add(new_sess)
                    session.flush()
                    new_inst.current_session_id = new_sess.id

                    if effective_task_id is not None:
                        self._task_event(
                            session,
                            task_id=effective_task_id,
                            event_type="agent.instance.rebuilt",
                            actor_id=actor.actor_id,
                            payload={
                                "old_instance_id": old_inst.id,
                                "new_instance_id": new_inst.id,
                                "session_id": new_sess.id,
                            },
                        )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="agent.instance.rebuilt",
                        object_type="agent_instance",
                        object_id=new_inst.id,
                        project_id=old_inst.project_id,
                        payload={
                            "old_instance_id": old_inst.id,
                            "target_node_id": target_worker.id,
                            "target_daemon_instance_id": target_daemon.instance_id,
                            "session_id": new_sess.id,
                        },
                    )
                    session.flush()
                    return {
                        "old_instance": _agent_instance(old_inst),
                        "new_instance": _agent_instance(new_inst),
                        "session": _agent_session(new_sess),
                    }

                return self._idempotent(
                    session,
                    f"agent.instance.rebuild:{old_probe.id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "agent.instance.rebuild",
                "agent_instance",
                str(old_agent_instance_id),
                exc.code,
                project_id=project_id_for_audit,
            )
            raise

    # ------------------------------------------------------------------
    # Phase 1 Slice 2: RBAC & Task Mandate (contracts §2)
    # ------------------------------------------------------------------

    @staticmethod
    def _risk_rank(value: str) -> int:
        if (
            isinstance(value, str)
            and len(value) == 2
            and value[0] in ("M", "R")
            and value[1].isdigit()
        ):
            return int(value[1])
        return -1

    @staticmethod
    def _norm_relative_path(value: str | None) -> str | None:
        if not isinstance(value, str):
            return None
        p = value.strip()
        if not p:
            return None
        if p.startswith("/") or "\\" in p:
            return None
        if len(p) >= 2 and p[0].isalpha() and p[1] == ":":
            return None
        parts: list[str] = []
        for seg in p.split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                return None
            parts.append(seg)
        if not parts:
            return None
        return "/".join(parts)

    @classmethod
    def _path_in_prefixes(cls, norm_path: str, prefixes: list[str]) -> bool:
        for prefix in prefixes:
            p = cls._norm_relative_path(prefix)
            if p is None:
                continue
            p = p.rstrip("/")
            if norm_path == p or norm_path.startswith(p + "/"):
                return True
        return False

    @staticmethod
    def _intersect_str_scope(mandate_values, profile_values) -> list[str]:
        allowed = set(profile_values or [])
        result: list[str] = []
        for value in mandate_values or []:
            if value in allowed and value not in result:
                result.append(value)
        return result

    @classmethod
    def _intersect_path_prefixes(cls, mandate_prefixes, profile_prefixes) -> list[str]:
        mandate_items: list[tuple[str, str]] = []
        for p in mandate_prefixes or []:
            n = cls._norm_relative_path(p)
            if n is not None:
                mandate_items.append((n.rstrip("/"), p))
        profile_items: list[tuple[str, str]] = []
        for p in profile_prefixes or []:
            n = cls._norm_relative_path(p)
            if n is not None:
                profile_items.append((n.rstrip("/"), p))
        result: list[str] = []
        for norm_a, orig_a in mandate_items:
            for norm_b, orig_b in profile_items:
                if norm_a == norm_b:
                    cand = orig_a
                elif norm_a.startswith(norm_b + "/"):
                    cand = orig_a
                elif norm_b.startswith(norm_a + "/"):
                    cand = orig_b
                else:
                    continue
                if cand not in result:
                    result.append(cand)
        return result

    @staticmethod
    def _validate_budget_envelope(budget_envelope) -> dict:
        dims = ("max_concurrent_slots", "max_calls", "max_total_tokens", "max_cost_micros")
        if not isinstance(budget_envelope, dict):
            raise DomainError("validation_error", "budget_envelope must be an object", 422)
        missing = [d for d in dims if d not in budget_envelope]
        if missing:
            raise DomainError(
                "validation_error", f"budget_envelope missing: {', '.join(missing)}", 422
            )
        normalized: dict = {}
        for d in dims:
            v = budget_envelope[d]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise DomainError(
                    "validation_error",
                    f"budget_envelope.{d} must be a non-negative number",
                    422,
                )
            normalized[d] = int(v)
        return normalized

    def _assert_grantor_capable(
        self,
        session: Session,
        actor: ActorContext,
        project_id: str,
        actions: list[str],
        max_merge_risk: str,
        max_release_risk: str,
    ) -> None:
        for action in actions:
            roles = ACTION_ROLES.get(action)
            if roles is None or actor.actor_type not in roles:
                raise DomainError(
                    "mandate_escalation_denied",
                    f"grantor cannot grant action: {action}",
                    403,
                )
        if actor.actor_type != SUPREME:
            membership = session.execute(
                select(ProjectMembership).where(
                    ProjectMembership.project_id == project_id,
                    ProjectMembership.actor_id == actor.actor_id,
                )
            ).scalar_one_or_none()
            project_cap = (
                PROJECT_ROLE_CAP.get(membership.project_role, membership.project_role)
                if membership is not None
                else None
            )
            for action in actions:
                roles = ACTION_ROLES.get(action)
                if project_cap is not None and (
                    roles is None or project_cap not in roles
                ):
                    raise DomainError(
                        "mandate_escalation_denied",
                        f"grantor project role cannot grant action: {action}",
                        403,
                    )
        if max_merge_risk == "M3" and actor.actor_type != SUPREME:
            raise DomainError(
                "mandate_escalation_denied",
                "only supreme governor may grant M3 merge risk",
                403,
            )
        if max_release_risk == "R3" and actor.actor_type != SUPREME:
            raise DomainError(
                "mandate_escalation_denied",
                "only supreme governor may grant R3 release risk",
                403,
            )

    @staticmethod
    def _revalidate_grantor_caps(
        grantor: AgentIdentity,
        membership: ProjectMembership | None,
        action: str,
        max_merge_risk: str,
        max_release_risk: str,
    ) -> None:
        roles = ACTION_ROLES.get(action)
        if roles is None or grantor.actor_type not in roles:
            raise DomainError(
                "mandate_scope_exceeded",
                f"grantor global role no longer permits action: {action}",
                403,
            )
        if grantor.actor_type != SUPREME:
            if membership is None:
                raise DomainError(
                    "mandate_revoked", "human grantor membership removed", 403
                )
            project_cap = PROJECT_ROLE_CAP.get(
                membership.project_role, membership.project_role
            )
            if project_cap not in roles:
                raise DomainError(
                    "mandate_scope_exceeded",
                    f"grantor project role no longer permits action: {action}",
                    403,
                )
        if max_merge_risk == "M3" and grantor.actor_type != SUPREME:
            raise DomainError(
                "mandate_scope_exceeded",
                "grantor no longer permitted M3 merge risk",
                403,
            )
        if max_release_risk == "R3" and grantor.actor_type != SUPREME:
            raise DomainError(
                "mandate_scope_exceeded",
                "grantor no longer permitted R3 release risk",
                403,
            )

    @staticmethod
    def _human_capable_actions(
        grantor_actor_type: str,
        project_cap: str | None,
        actions: list[str],
    ) -> list[str]:
        """Filter actions by the grantor's *current* first and second layer
        caps: the global ``HumanActorCap`` (actor_type) and the project
        ``ProjectMemberCap`` (PROJECT_ROLE_CAP). ``SUPREME`` is exempt from the
        project-membership constraint but is still bounded by registered
        actions; it must not gain cross-project Mandate exemption here."""
        result: list[str] = []
        for action in actions:
            roles = ACTION_ROLES.get(action)
            if roles is None or grantor_actor_type not in roles:
                continue
            if grantor_actor_type != SUPREME:
                if project_cap is None or project_cap not in roles:
                    continue
            result.append(action)
        return result

    def _assert_monotonic_convergence(
        self,
        parent: TaskMandate,
        actions: list[str],
        tools: list[str],
        executors: list[str],
        paths: list[str],
        budget: dict,
        max_merge_risk: str | None,
        max_release_risk: str | None,
        expires_at: str | None,
        parent_remaining_budget: dict,
    ) -> None:
        if not set(actions) <= set(parent.allowed_actions):
            raise DomainError(
                "mandate_escalation_denied", "child actions exceed parent", 403
            )
        if not set(tools) <= set(parent.allowed_tools):
            raise DomainError(
                "mandate_escalation_denied", "child tools exceed parent", 403
            )
        if not set(executors) <= set(parent.allowed_executors):
            raise DomainError(
                "mandate_escalation_denied", "child executors exceed parent", 403
            )
        for pp in paths:
            norm = self._norm_relative_path(pp)
            if norm is None or not self._path_in_prefixes(
                norm, parent.allowed_path_prefixes
            ):
                raise DomainError(
                    "mandate_escalation_denied",
                    f"child path prefix not within parent: {pp}",
                    403,
                )
        child_mmr = max_merge_risk if max_merge_risk is not None else parent.max_merge_risk
        child_mrr = max_release_risk if max_release_risk is not None else parent.max_release_risk
        if self._risk_rank(child_mmr) > self._risk_rank(parent.max_merge_risk):
            raise DomainError(
                "mandate_escalation_denied", "child merge risk exceeds parent", 403
            )
        if self._risk_rank(child_mrr) > self._risk_rank(parent.max_release_risk):
            raise DomainError(
                "mandate_escalation_denied", "child release risk exceeds parent", 403
            )
        if parent.expires_at is not None:
            if expires_at is None:
                raise DomainError(
                    "mandate_escalation_denied", "child must not outlive parent", 403
                )
            parent_exp = self._parse_time(parent.expires_at)
            child_exp = self._parse_time(expires_at)
            if child_exp is not None and parent_exp is not None and child_exp > parent_exp:
                raise DomainError(
                    "mandate_escalation_denied", "child expires after parent", 403
                )
        for d in ("max_concurrent_slots", "max_calls", "max_total_tokens", "max_cost_micros"):
            if budget.get(d, 0) > parent_remaining_budget.get(d, 0):
                raise DomainError(
                    "mandate_escalation_denied",
                    f"child budget {d} exceeds parent available allocation",
                    403,
                )

    def _collect_active_descendants(self, session: Session, root_id: str) -> list[TaskMandate]:
        result: list[TaskMandate] = []
        frontier = [root_id]
        seen = {root_id}
        while frontier:
            children = session.execute(
                select(TaskMandate).where(TaskMandate.parent_mandate_id.in_(frontier))
            ).scalars().all()
            next_frontier: list[str] = []
            for child in children:
                if child.id in seen:
                    continue
                seen.add(child.id)
                result.append(child)
                next_frontier.append(child.id)
            frontier = next_frontier
        return result

    def _mandate_event_row(
        self,
        session: Session,
        mandate: TaskMandate,
        event_type: str,
        actor_id: str,
        payload: dict | None = None,
    ) -> MandateEvent:
        event = MandateEvent(
            id=new_id("MNE"),
            project_id=mandate.project_id,
            mandate_id=mandate.id,
            task_id=mandate.task_id,
            event_type=event_type,
            mandate_version=mandate.mandate_version,
            actor_id=actor_id,
            payload=dict(payload or {}),
            created_at=now(),
        )
        session.add(event)
        return event

    def _record_mandate_rejection(
        self,
        actor: ActorContext,
        mandate_id: str | None,
        agent_instance_id: str,
        action: str,
        code: str,
        project_id: str | None,
    ) -> None:
        with self.database.session() as session, session.begin():
            self._audit(
                session,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                action="mandate.auth.denied",
                object_type="task_mandate",
                object_id=mandate_id or "none",
                project_id=project_id,
                payload={
                    "code": code,
                    "action": action,
                    "agent_instance_id": agent_instance_id,
                },
            )
            if mandate_id is not None:
                mandate = session.get(TaskMandate, mandate_id)
                if mandate is not None:
                    session.add(
                        MandateEvent(
                            id=new_id("MNE"),
                            project_id=mandate.project_id,
                            mandate_id=mandate.id,
                            task_id=mandate.task_id,
                            event_type="auth_denied",
                            mandate_version=mandate.mandate_version,
                            actor_id=actor.actor_id,
                            payload={"code": code, "action": action},
                            created_at=now(),
                        )
                    )

    def issue_task_mandate(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        revision_id: str,
        target_profile_id: str | None = None,
        allowed_actions: list[str],
        allowed_tools: list[str],
        allowed_executors: list[str],
        allowed_path_prefixes: list[str],
        budget_envelope: dict,
        max_merge_risk: str = "M1",
        max_release_risk: str = "R0",
        expires_at: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        actions = self._validate_str_list(allowed_actions, "allowed_actions")
        tools = self._validate_str_list(allowed_tools, "allowed_tools")
        executors = self._validate_str_list(allowed_executors, "allowed_executors")
        paths = self._validate_str_list(allowed_path_prefixes, "allowed_path_prefixes")
        for pp in paths:
            if self._norm_relative_path(pp) is None:
                raise DomainError(
                    "mandate_escalation_denied",
                    "path prefix contains traversal or absolute component",
                    403,
                )
        budget = self._validate_budget_envelope(budget_envelope)
        if max_merge_risk not in ("M0", "M1", "M2", "M3"):
            raise DomainError("validation_error", "invalid max_merge_risk", 422)
        if max_release_risk not in ("R0", "R1", "R2", "R3"):
            raise DomainError("validation_error", "invalid max_release_risk", 422)
        payload = {
            "task_id": task_id,
            "revision_id": revision_id,
            "target_profile_id": target_profile_id,
            "allowed_actions": actions,
            "allowed_tools": tools,
            "allowed_executors": executors,
            "allowed_path_prefixes": paths,
            "budget_envelope": budget,
            "max_merge_risk": max_merge_risk,
            "max_release_risk": max_release_risk,
            "expires_at": expires_at,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        project_id_for_audit: str | None = None
        try:
            with self.database.session() as session, session.begin():
                task_probe = self._require(session, Task, task_id, "task")
                project_id_for_audit = task_probe.project_id
                self._authorize(session, actor, "mandate.issue", task_probe.project_id)

                def action():
                    task = self._require(session, Task, task_id, "task")
                    revision = self._require(
                        session, TaskRevision, revision_id, "task revision"
                    )
                    if revision.task_id != task.id:
                        raise DomainError(
                            "revision_mismatch", "revision does not belong to task", 409
                        )
                    self._assert_grantor_capable(
                        session,
                        actor,
                        task.project_id,
                        actions,
                        max_merge_risk,
                        max_release_risk,
                    )
                    if target_profile_id is not None:
                        profile = self._require(
                            session, AgentProfile, target_profile_id, "agent profile"
                        )
                        if profile.project_id != task.project_id:
                            raise DomainError(
                                "cross_project_mandate_denied",
                                "profile belongs to another project",
                                403,
                            )
                    ts = now()
                    mandate_id = new_id("MND")
                    mandate = TaskMandate(
                        id=mandate_id,
                        project_id=task.project_id,
                        task_id=task.id,
                        revision_id=revision.id,
                        parent_mandate_id=None,
                        root_mandate_id=mandate_id,
                        granted_by_actor_id=actor.actor_id,
                        human_grantor_id=actor.actor_id,
                        target_profile_id=target_profile_id,
                        allowed_actions=actions,
                        allowed_tools=tools,
                        allowed_executors=executors,
                        allowed_path_prefixes=paths,
                        max_merge_risk=max_merge_risk,
                        max_release_risk=max_release_risk,
                        budget_envelope=budget,
                        status="active",
                        mandate_version=1,
                        expires_at=expires_at,
                        created_at=ts,
                        updated_at=ts,
                    )
                    session.add(mandate)
                    session.flush()
                    self._mandate_event_row(session, mandate, "issued", actor.actor_id)
                    self._task_event(
                        session,
                        task_id=task.id,
                        event_type="mandate.issued",
                        actor_id=actor.actor_id,
                        payload={"mandate_id": mandate.id},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="mandate.issued",
                        object_type="task_mandate",
                        object_id=mandate.id,
                        project_id=task.project_id,
                        payload={"revision_id": revision.id},
                    )
                    session.flush()
                    return {"mandate": _mandate(mandate)}

                return self._idempotent(
                    session,
                    f"mandate.issue:{task_id}:{revision_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "mandate.issue",
                "task_mandate",
                task_id,
                exc.code,
                project_id=project_id_for_audit,
            )
            raise

    def derive_child_mandate(
        self,
        actor: ActorContext,
        parent_mandate_id: str,
        *,
        child_task_id: str,
        child_revision_id: str,
        target_profile_id: str,
        allowed_actions: list[str],
        allowed_tools: list[str],
        allowed_executors: list[str],
        allowed_path_prefixes: list[str],
        budget_envelope: dict,
        max_merge_risk: str | None = None,
        max_release_risk: str | None = None,
        expires_at: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        actions = self._validate_str_list(allowed_actions, "allowed_actions")
        tools = self._validate_str_list(allowed_tools, "allowed_tools")
        executors = self._validate_str_list(allowed_executors, "allowed_executors")
        paths = self._validate_str_list(allowed_path_prefixes, "allowed_path_prefixes")
        for pp in paths:
            if self._norm_relative_path(pp) is None:
                raise DomainError(
                    "mandate_escalation_denied",
                    "child path prefix contains traversal or absolute component",
                    403,
                )
        budget = self._validate_budget_envelope(budget_envelope)
        if max_merge_risk is not None and max_merge_risk not in ("M0", "M1", "M2", "M3"):
            raise DomainError("validation_error", "invalid max_merge_risk", 422)
        if max_release_risk is not None and max_release_risk not in ("R0", "R1", "R2", "R3"):
            raise DomainError("validation_error", "invalid max_release_risk", 422)
        payload = {
            "parent_mandate_id": parent_mandate_id,
            "child_task_id": child_task_id,
            "child_revision_id": child_revision_id,
            "target_profile_id": target_profile_id,
            "allowed_actions": actions,
            "allowed_tools": tools,
            "allowed_executors": executors,
            "allowed_path_prefixes": paths,
            "budget_envelope": budget,
            "max_merge_risk": max_merge_risk,
            "max_release_risk": max_release_risk,
            "expires_at": expires_at,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        project_id_for_audit: str | None = None
        try:
            with self._immediate_write_session() as session:
                parent_probe = self._require(
                    session, TaskMandate, parent_mandate_id, "parent mandate"
                )
                project_id_for_audit = parent_probe.project_id
                self._authorize(session, actor, "mandate.derive", parent_probe.project_id)

                def action():
                    parent = self._require(
                        session, TaskMandate, parent_mandate_id, "parent mandate"
                    )
                    if parent.status != "active":
                        raise DomainError(
                            "mandate_revoked", "parent mandate is not active", 403
                        )
                    child_task = self._require(session, Task, child_task_id, "child task")
                    if child_task.project_id != parent.project_id:
                        raise DomainError(
                            "cross_project_mandate_denied",
                            "child task belongs to another project",
                            403,
                        )
                    child_revision = self._require(
                        session, TaskRevision, child_revision_id, "child revision"
                    )
                    if child_revision.task_id != child_task.id:
                        raise DomainError(
                            "revision_mismatch",
                            "child revision does not belong to child task",
                            409,
                        )
                    budget_dims = (
                        "max_concurrent_slots",
                        "max_calls",
                        "max_total_tokens",
                        "max_cost_micros",
                    )
                    parent_budget = dict(parent.budget_envelope or {})
                    active_children = session.execute(
                        select(TaskMandate).where(
                            TaskMandate.parent_mandate_id == parent.id,
                            TaskMandate.status == "active",
                        )
                    ).scalars().all()
                    allocation_reference = datetime.now(timezone.utc)
                    allocated = {d: 0 for d in budget_dims}
                    for active_child in active_children:
                        if active_child.expires_at:
                            child_expiry = self._parse_time(active_child.expires_at)
                            if (
                                child_expiry is not None
                                and allocation_reference >= child_expiry
                            ):
                                continue
                        for d in budget_dims:
                            allocated[d] += int(
                                (active_child.budget_envelope or {}).get(d, 0)
                            )
                    parent_remaining_budget = {
                        d: max(0, int(parent_budget.get(d, 0)) - allocated[d])
                        for d in budget_dims
                    }
                    self._assert_monotonic_convergence(
                        parent,
                        actions,
                        tools,
                        executors,
                        paths,
                        budget,
                        max_merge_risk,
                        max_release_risk,
                        expires_at,
                        parent_remaining_budget,
                    )
                    if target_profile_id is not None:
                        profile = self._require(
                            session, AgentProfile, target_profile_id, "agent profile"
                        )
                        if profile.project_id != parent.project_id:
                            raise DomainError(
                                "cross_project_mandate_denied",
                                "profile belongs to another project",
                                403,
                            )
                    eff_mmr = max_merge_risk if max_merge_risk is not None else parent.max_merge_risk
                    eff_mrr = max_release_risk if max_release_risk is not None else parent.max_release_risk
                    ts = now()
                    child_id = new_id("MND")
                    child = TaskMandate(
                        id=child_id,
                        project_id=parent.project_id,
                        task_id=child_task.id,
                        revision_id=child_revision.id,
                        parent_mandate_id=parent.id,
                        root_mandate_id=parent.root_mandate_id,
                        granted_by_actor_id=actor.actor_id,
                        human_grantor_id=parent.human_grantor_id,
                        target_profile_id=target_profile_id,
                        allowed_actions=actions,
                        allowed_tools=tools,
                        allowed_executors=executors,
                        allowed_path_prefixes=paths,
                        max_merge_risk=eff_mmr,
                        max_release_risk=eff_mrr,
                        budget_envelope=budget,
                        status="active",
                        mandate_version=1,
                        expires_at=expires_at,
                        created_at=ts,
                        updated_at=ts,
                    )
                    session.add(child)
                    session.flush()
                    self._mandate_event_row(
                        session,
                        child,
                        "derived",
                        actor.actor_id,
                        payload={"parent_mandate_id": parent.id},
                    )
                    self._task_event(
                        session,
                        task_id=child_task.id,
                        event_type="mandate.derived",
                        actor_id=actor.actor_id,
                        payload={"mandate_id": child.id, "parent_mandate_id": parent.id},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="mandate.derived",
                        object_type="task_mandate",
                        object_id=child.id,
                        project_id=parent.project_id,
                        payload={"parent_mandate_id": parent.id},
                    )
                    session.flush()
                    return {"mandate": _mandate(child)}

                return self._idempotent(
                    session,
                    f"mandate.derive:{parent_mandate_id}:{child_task_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "mandate.derive",
                "task_mandate",
                parent_mandate_id,
                exc.code,
                project_id=project_id_for_audit,
            )
            raise

    def revoke_task_mandate(
        self,
        actor: ActorContext,
        mandate_id: str,
        *,
        expected_mandate_version: int,
        reason: str,
        idempotency_key: str | None,
    ) -> dict:
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("validation_error", "reason is required", 422)
        payload = {
            "mandate_id": mandate_id,
            "expected_mandate_version": expected_mandate_version,
            "reason": reason.strip(),
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        project_id_for_audit: str | None = None
        try:
            with self.database.session() as session, session.begin():
                probe = self._require(session, TaskMandate, mandate_id, "task mandate")
                project_id_for_audit = probe.project_id
                self._authorize(session, actor, "mandate.revoke", probe.project_id)

                def action():
                    mandate = self._require(
                        session, TaskMandate, mandate_id, "task mandate"
                    )
                    if expected_mandate_version != mandate.mandate_version:
                        raise DomainError(
                            "mandate_superseded", "mandate_version mismatch", 409
                        )
                    descendants = self._collect_active_descendants(session, mandate.id)
                    ts = now()
                    cascaded_mandate_ids: list[str] = []
                    revoked_lease_ids: list[str] = []
                    for m in [mandate] + descendants:
                        if m.status != "active":
                            continue
                        m.status = "revoked"
                        m.mandate_version += 1
                        m.revoked_by = actor.actor_id
                        m.revoked_at = ts
                        m.revoke_reason = reason.strip()
                        m.updated_at = ts
                        cascaded_mandate_ids.append(m.id)
                        instance_ids = session.execute(
                            select(AgentInstance.id).where(
                                AgentInstance.bound_mandate_id == m.id
                            )
                        ).scalars().all()
                        for iid in instance_ids:
                            leases = session.execute(
                                select(ExecutionLease).where(
                                    ExecutionLease.agent_instance_id == iid,
                                    ExecutionLease.status == "active",
                                )
                            ).scalars().all()
                            for lease in leases:
                                self._reclaim_lease(
                                    session,
                                    lease,
                                    status="revoked",
                                    reason="mandate_revoked",
                                    audit_actor_type=actor.actor_type,
                                    audit_actor_id=actor.actor_id,
                                )
                                revoked_lease_ids.append(lease.lease_id)
                        self._mandate_event_row(
                            session,
                            m,
                            "revoked",
                            actor.actor_id,
                            payload={"reason": reason.strip()},
                        )
                        self._task_event(
                            session,
                            task_id=m.task_id,
                            event_type="mandate.revoked",
                            actor_id=actor.actor_id,
                            payload={"mandate_id": m.id, "reason": reason.strip()},
                        )
                        self._audit(
                            session,
                            actor_type=actor.actor_type,
                            actor_id=actor.actor_id,
                            action="mandate.revoked",
                            object_type="task_mandate",
                            object_id=m.id,
                            project_id=m.project_id,
                            payload={"reason": reason.strip()},
                        )
                    session.flush()
                    return {
                        "mandate": _mandate(mandate),
                        "cascaded_mandate_ids": cascaded_mandate_ids,
                        "revoked_lease_ids": revoked_lease_ids,
                    }

                return self._idempotent(
                    session,
                    f"mandate.revoke:{mandate_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "mandate.revoke",
                "task_mandate",
                mandate_id,
                exc.code,
                project_id=project_id_for_audit,
            )
            raise

    def authorize_execution_point(
        self,
        actor: ActorContext,
        *,
        mandate_id: str | None,
        expected_mandate_version: int | None,
        agent_instance_id: str,
        session_id: str,
        project_id: str,
        action: str,
        tool_name: str | None = None,
        target_path: str | None = None,
        executor_kind: str | None = None,
    ) -> dict:
        try:
            with self.database.session() as session, session.begin():
                if actor.actor_type not in {SUPREME, DEVELOPER, AGENT, WORKER}:
                    raise DomainError(
                        "forbidden", "actor is not permitted to authorize execution", 403
                    )
                if not isinstance(action, str) or not action.strip():
                    raise DomainError("validation_error", "action is required", 422)
                inst = self._require_agent_instance(session, agent_instance_id)
                if inst.project_id != project_id:
                    raise DomainError(
                        "cross_project_mandate_denied",
                        "agent instance belongs to another project",
                        403,
                    )
                sess = self._require(session, AgentSession, session_id, "agent session")
                if sess.agent_instance_id != inst.id:
                    raise DomainError(
                        "invalid_daemon_binding",
                        "session does not belong to agent instance",
                        422,
                    )
                if sess.status != "active":
                    raise DomainError("stale_session", "session is not active", 409)
                self._legacy_lease_gate(
                    session,
                    self._active_lease_for_session(session, session_id)
                    or self._active_lease_for_instance(session, inst.id),
                )
                if not mandate_id:
                    raise DomainError(
                        "mandate_required", "active Task Mandate is required", 403
                    )
                mandate_row = self._require(
                    session, TaskMandate, mandate_id, "task mandate"
                )
                task_row = self._require(session, Task, mandate_row.task_id, "task")
                mandate = self._verify_active_mandate(
                    session,
                    mandate_id,
                    project_id=project_id,
                    task=task_row,
                    profile_id=inst.profile_id,
                    executor_kind=executor_kind,
                )
                if (
                    expected_mandate_version is not None
                    and mandate.mandate_version != expected_mandate_version
                ):
                    raise DomainError(
                        "mandate_superseded", "mandate_version mismatch", 409
                    )
                grantor = self._require(
                    session, AgentIdentity, mandate.human_grantor_id, "human grantor"
                )
                if grantor.kind != "human" or grantor.status != "active":
                    raise DomainError(
                        "mandate_revoked", "human grantor is not active", 403
                    )
                grantor_membership = None
                if grantor.actor_type != SUPREME:
                    grantor_membership = session.execute(
                        select(ProjectMembership).where(
                            ProjectMembership.project_id == project_id,
                            ProjectMembership.actor_id == grantor.id,
                        )
                    ).scalar_one_or_none()
                    if grantor_membership is None:
                        raise DomainError(
                            "mandate_revoked", "human grantor membership removed", 403
                        )
                self._revalidate_grantor_caps(
                    grantor,
                    grantor_membership,
                    action,
                    mandate.max_merge_risk,
                    mandate.max_release_risk,
                )
                if action not in mandate.allowed_actions:
                    raise DomainError(
                        "mandate_scope_exceeded", f"action not allowed: {action}", 403
                    )
                if tool_name is not None and (
                    not mandate.allowed_tools or tool_name not in mandate.allowed_tools
                ):
                    raise DomainError(
                        "mandate_scope_exceeded", f"tool not allowed: {tool_name}", 403
                    )
                if (
                    executor_kind is not None
                    and mandate.allowed_executors
                    and executor_kind not in mandate.allowed_executors
                ):
                    raise DomainError(
                        "mandate_scope_exceeded",
                        f"executor not allowed: {executor_kind}",
                        403,
                    )
                if target_path is not None:
                    norm = self._norm_relative_path(target_path)
                    if norm is None or not self._path_in_prefixes(
                        norm, mandate.allowed_path_prefixes
                    ):
                        raise DomainError(
                            "mandate_scope_exceeded",
                            f"path not allowed: {target_path}",
                            403,
                        )
                profile = self._require(
                    session, AgentProfile, inst.profile_id, "agent profile"
                )
                if profile.project_id != project_id:
                    raise DomainError(
                        "cross_project_mandate_denied",
                        "agent profile belongs to another project",
                        403,
                    )
                if profile.status != "active":
                    raise DomainError(
                        "mandate_scope_exceeded",
                        "agent profile is not active",
                        403,
                    )
                profile_actions = list(profile.allowed_actions or [])
                profile_tools = list(profile.allowed_tools or [])
                profile_executors = list(profile.allowed_executors or [])
                profile_prefixes = list(profile.allowed_path_prefixes or [])
                if action not in profile_actions:
                    raise DomainError(
                        "mandate_scope_exceeded",
                        f"action not allowed by profile: {action}",
                        403,
                    )
                if tool_name is not None and tool_name not in profile_tools:
                    raise DomainError(
                        "mandate_scope_exceeded",
                        f"tool not allowed by profile: {tool_name}",
                        403,
                    )
                if executor_kind is not None and executor_kind not in profile_executors:
                    raise DomainError(
                        "mandate_scope_exceeded",
                        f"executor not allowed by profile: {executor_kind}",
                        403,
                    )
                if target_path is not None:
                    norm = self._norm_relative_path(target_path)
                    if norm is None or not self._path_in_prefixes(
                        norm, profile_prefixes
                    ):
                        raise DomainError(
                            "mandate_scope_exceeded",
                            f"path not allowed by profile: {target_path}",
                            403,
                        )
                grantor_project_cap = None
                if grantor.actor_type != SUPREME:
                    grantor_project_cap = PROJECT_ROLE_CAP.get(
                        grantor_membership.project_role,
                        grantor_membership.project_role,
                    )
                effective_scope = {
                    "actions": self._human_capable_actions(
                        grantor.actor_type,
                        grantor_project_cap,
                        self._intersect_str_scope(
                            mandate.allowed_actions, profile_actions
                        ),
                    ),
                    "tools": self._intersect_str_scope(
                        mandate.allowed_tools, profile_tools
                    ),
                    "executors": self._intersect_str_scope(
                        mandate.allowed_executors, profile_executors
                    ),
                    "path_prefixes": self._intersect_path_prefixes(
                        mandate.allowed_path_prefixes, profile_prefixes
                    ),
                }
                return {
                    "authorized": True,
                    "mandate_version": mandate.mandate_version,
                    "effective_scope": effective_scope,
                    "execution_token": sign_execution_token(
                        {
                            "actor_id": actor.actor_id,
                            "project_id": project_id,
                            "action": action,
                            "tool_name": tool_name,
                            "target_path": target_path,
                            "mandate_id": mandate_id,
                        }
                    ),
                }
        except DomainError as exc:
            self._record_mandate_rejection(
                actor, mandate_id, agent_instance_id, action, exc.code, project_id
            )
            raise

    # ------------------------------------------------------------------
    # Phase 1 Slice 3: Multi-dimensional atomic Budget Engine (contracts §3)
    # ------------------------------------------------------------------

    BOUND_ENFORCEMENT_MODES = (
        "native_hard_cap",
        "gateway_hard_cap",
        "deterministic_local",
        "unenforceable",
    )
    BUDGET_DIMENSIONS = ("slots", "calls", "tokens", "cost_micros")

    @staticmethod
    def _budget_pool_view(row: BudgetPool) -> dict:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "pool_key": row.pool_key,
            "account_entry_id": row.account_entry_id,
            "max_concurrent_slots": row.max_concurrent_slots,
            "max_calls": row.max_calls,
            "max_total_tokens": row.max_total_tokens,
            "max_cost_micros": row.max_cost_micros,
            "enforce_token_cap": bool(row.enforce_token_cap),
            "enforce_cost_cap": bool(row.enforce_cost_cap),
            "active_slots_held": row.active_slots_held,
            "reserved_calls": row.reserved_calls,
            "settled_calls": row.settled_calls,
            "conservative_held_calls": row.conservative_held_calls,
            "reserved_tokens": row.reserved_tokens,
            "settled_tokens": row.settled_tokens,
            "conservative_held_tokens": row.conservative_held_tokens,
            "reserved_cost_micros": row.reserved_cost_micros,
            "settled_cost_micros": row.settled_cost_micros,
            "conservative_held_cost_micros": row.conservative_held_cost_micros,
            "status": row.status,
            "version": row.version,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _budget_envelope_view(row: TaskBudgetEnvelope) -> dict:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "pool_id": row.pool_id,
            "task_id": row.task_id,
            "mandate_id": row.mandate_id,
            "parent_envelope_id": row.parent_envelope_id,
            "root_envelope_id": row.root_envelope_id,
            "max_concurrent_slots": row.max_concurrent_slots,
            "max_calls": row.max_calls,
            "max_total_tokens": row.max_total_tokens,
            "max_cost_micros": row.max_cost_micros,
            "active_slots_held": row.active_slots_held,
            "reserved_calls": row.reserved_calls,
            "settled_calls": row.settled_calls,
            "conservative_held_calls": row.conservative_held_calls,
            "reserved_tokens": row.reserved_tokens,
            "settled_tokens": row.settled_tokens,
            "conservative_held_tokens": row.conservative_held_tokens,
            "reserved_cost_micros": row.reserved_cost_micros,
            "settled_cost_micros": row.settled_cost_micros,
            "conservative_held_cost_micros": row.conservative_held_cost_micros,
            "version": row.version,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _budget_reservation_view(row: BudgetReservation) -> dict:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "pool_id": row.pool_id,
            "envelope_id": row.envelope_id,
            "root_envelope_id": row.root_envelope_id,
            "task_id": row.task_id,
            "mandate_id": row.mandate_id,
            "lease_id": row.lease_id,
            "attempt_id": row.attempt_id,
            "agent_instance_id": row.agent_instance_id,
            "session_id": row.session_id,
            "executor_kind": row.executor_kind,
            "bound_enforcement_mode": row.bound_enforcement_mode,
            "status": row.status,
            "dispatch_committed": row.dispatch_committed,
            "active_slot_held": row.active_slot_held,
            "usage_kind": row.usage_kind,
            "overrun_recorded": row.overrun_recorded,
            "reserved_slots": row.reserved_slots,
            "reserved_calls": row.reserved_calls,
            "reserved_tokens": row.reserved_tokens,
            "reserved_cost_micros": row.reserved_cost_micros,
            "actual_calls": row.actual_calls,
            "actual_tokens": row.actual_tokens,
            "actual_cost_micros": row.actual_cost_micros,
            "held_calls": row.held_calls,
            "held_tokens": row.held_tokens,
            "held_cost_micros": row.held_cost_micros,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "settled_at": row.settled_at,
            "version": row.version,
        }

    @staticmethod
    def _budget_snapshot(row) -> dict:
        return {
            "active_slots_held": row.active_slots_held,
            "reserved_calls": row.reserved_calls,
            "settled_calls": row.settled_calls,
            "conservative_held_calls": row.conservative_held_calls,
            "reserved_tokens": row.reserved_tokens,
            "settled_tokens": row.settled_tokens,
            "conservative_held_tokens": row.conservative_held_tokens,
            "reserved_cost_micros": row.reserved_cost_micros,
            "settled_cost_micros": row.settled_cost_micros,
            "conservative_held_cost_micros": row.conservative_held_cost_micros,
        }

    def _budget_ledger(
        self,
        session: Session,
        *,
        event_kind: str,
        reservation_id: str | None,
        project_id: str,
        pool_id: str | None,
        envelope_id: str | None,
        actor_type: str,
        actor_id: str,
        before: dict | None,
        after: dict | None,
        payload: dict | None,
    ) -> None:
        session.add(
            BudgetLedgerEvent(
                id=new_id("BLE"),
                reservation_id=reservation_id,
                project_id=project_id,
                pool_id=pool_id,
                envelope_id=envelope_id,
                event_kind=event_kind,
                before_json=json.dumps(before or {}, ensure_ascii=False, sort_keys=True),
                after_json=json.dumps(after or {}, ensure_ascii=False, sort_keys=True),
                payload_json=json.dumps(
                    payload or {}, ensure_ascii=False, sort_keys=True
                ),
                actor_type=actor_type,
                actor_id=actor_id,
                created_at=now(),
            )
        )

    def _envelope_chain(
        self, session: Session, leaf: TaskBudgetEnvelope
    ) -> list[TaskBudgetEnvelope]:
        chain: list[TaskBudgetEnvelope] = []
        seen: set[str] = set()
        current: TaskBudgetEnvelope | None = leaf
        while current is not None:
            if current.id in seen:
                raise DomainError(
                    "validation_error", "cyclic task budget envelope chain", 422
                )
            seen.add(current.id)
            chain.append(current)
            if current.parent_envelope_id is None:
                break
            current = self._require(
                session,
                TaskBudgetEnvelope,
                current.parent_envelope_id,
                "parent budget envelope",
            )
        chain.reverse()
        return chain

    def _lock_budget_chain(
        self, session: Session, pool: BudgetPool, leaf: TaskBudgetEnvelope
    ) -> list[TaskBudgetEnvelope]:
        """固定锁序：① budget_pools 行 → ② root→leaf 信封链行。

        SQLite 在 BEGIN IMMEDIATE 下写事务互斥；按此顺序加载行固化单事务
        内的锁序，防止未来多库后端下的死锁。"""
        chain = self._envelope_chain(session, leaf)
        session.execute(select(BudgetPool).where(BudgetPool.id == pool.id))
        session.flush()
        for env_row in chain:
            session.execute(
                select(TaskBudgetEnvelope).where(TaskBudgetEnvelope.id == env_row.id)
            )
            session.flush()
        return chain

    @staticmethod
    def _budget_dimension_values(
        row, dimension: str
    ) -> tuple[int, int, int]:
        """返回 (occupied, conservative_held, limit)：occupied = settled + reserved + conservative_held；
        slots 维度 occupied 即 active_slots_held。"""
        if dimension == "slots":
            return row.active_slots_held, 0, row.max_concurrent_slots
        if dimension == "calls":
            occupied = (
                row.reserved_calls
                + row.settled_calls
                + row.conservative_held_calls
            )
            return occupied, row.conservative_held_calls, row.max_calls
        if dimension == "tokens":
            occupied = (
                row.reserved_tokens
                + row.settled_tokens
                + row.conservative_held_tokens
            )
            return occupied, row.conservative_held_tokens, row.max_total_tokens
        occupied = (
            row.reserved_cost_micros
            + row.settled_cost_micros
            + row.conservative_held_cost_micros
        )
        return occupied, row.conservative_held_cost_micros, row.max_cost_micros

    def _budget_check_dimensions(
        self,
        row,
        *,
        dimension_requests: dict,
        token_cap_enabled: bool,
        cost_cap_enabled: bool,
        error_code: str,
        entity_kind: str,
    ) -> None:
        for dimension in self.BUDGET_DIMENSIONS:
            if dimension == "tokens" and not token_cap_enabled:
                continue
            if dimension == "cost_micros" and not cost_cap_enabled:
                continue
            request = dimension_requests.get(dimension, 0)
            occupied, held, limit = self._budget_dimension_values(row, dimension)
            if occupied + request <= limit:
                continue
            details: dict = {"dimension": dimension, "entity": entity_kind}
            if dimension != "slots" and held > 0:
                details["conservative_held_calls"] = row.conservative_held_calls
                details["conservative_held_tokens"] = row.conservative_held_tokens
                details["conservative_held_cost_micros"] = (
                    row.conservative_held_cost_micros
                )
                raise DomainError(
                    "budget_conservative_hold_blocked",
                    "conservative held usage exhausts the remaining budget",
                    409,
                    details,
                )
            raise DomainError(
                error_code,
                f"budget {dimension} limit exceeded",
                409,
                details,
            )

    @staticmethod
    def _budget_apply_reserve_delta(
        row, *, slots: int, calls: int, tokens: int, cost: int
    ) -> None:
        row.active_slots_held += slots
        row.reserved_calls += calls
        row.reserved_tokens += tokens
        row.reserved_cost_micros += cost
        row.version += 1

    @staticmethod
    def _budget_int(value, name: str, *, minimum: int = 0) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
            raise DomainError("validation_error", f"invalid {name}", 422)
        return value

    def _create_budget_pool(self, actor, project_id, *, pool_key, max_concurrent_slots, max_calls, max_total_tokens, max_cost_micros, enforce_token_cap, enforce_cost_cap, account_entry_id, idempotency_key) -> dict:
        payload = {
            "project_id": project_id,
            "pool_key": pool_key,
            "max_concurrent_slots": max_concurrent_slots,
            "max_calls": max_calls,
            "max_total_tokens": max_total_tokens,
            "max_cost_micros": max_cost_micros,
            "enforce_token_cap": bool(enforce_token_cap),
            "enforce_cost_cap": bool(enforce_cost_cap),
            "account_entry_id": account_entry_id,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self.database.session() as session, session.begin():
                project_probe = self._require(session, Project, project_id, "project")
                self._authorize(
                    session, actor, "budget.pool.create", project_probe.id
                )

                def action():
                    if (
                        not isinstance(pool_key, str)
                        or not 1 <= len(pool_key.strip()) <= 64
                    ):
                        raise DomainError("validation_error", "invalid pool_key", 422)
                    self._budget_int(max_concurrent_slots, "max_concurrent_slots", minimum=1)
                    self._budget_int(max_calls, "max_calls")
                    self._budget_int(max_total_tokens, "max_total_tokens")
                    self._budget_int(max_cost_micros, "max_cost_micros")
                    if account_entry_id is not None:
                        entry = self._require(
                            session, AccountPoolEntry, account_entry_id, "account pool entry"
                        )
                        if entry.project_id != project_id:
                            raise DomainError(
                                "validation_error",
                                "account pool entry belongs to another project",
                                422,
                            )
                    existing = session.execute(
                        select(BudgetPool).where(
                            BudgetPool.project_id == project_id,
                            BudgetPool.pool_key == pool_key.strip(),
                        )
                    ).scalar_one_or_none()
                    if existing is not None:
                        raise DomainError(
                            "validation_error", "budget pool_key already exists", 422
                        )
                    ts = now()
                    pool = BudgetPool(
                        id=new_id("BPL"),
                        project_id=project_id,
                        pool_key=pool_key.strip(),
                        account_entry_id=account_entry_id,
                        max_concurrent_slots=max_concurrent_slots,
                        max_calls=max_calls,
                        max_total_tokens=max_total_tokens,
                        max_cost_micros=max_cost_micros,
                        enforce_token_cap=1 if enforce_token_cap else 0,
                        enforce_cost_cap=1 if enforce_cost_cap else 0,
                        status="active",
                        version=1,
                        created_by=actor.actor_id,
                        created_at=ts,
                        updated_at=ts,
                    )
                    session.add(pool)
                    session.flush()
                    self._budget_ledger(
                        session,
                        event_kind="pool_created",
                        reservation_id=None,
                        project_id=project_id,
                        pool_id=pool.id,
                        envelope_id=None,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before=None,
                        after=self._budget_snapshot(pool),
                        payload={"pool_key": pool.pool_key},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.pool.create",
                        object_type="budget_pool",
                        object_id=pool.id,
                        project_id=project_id,
                        payload={"pool_key": pool.pool_key},
                    )
                    return {"pool": self._budget_pool_view(pool)}

                return self._idempotent(
                    session, "budget.pool.create", idempotency_key, payload, action
                )
        except IntegrityError as exc:
            raise DomainError("validation_error", "budget pool already exists", 422) from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent budget pool creation", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "budget.pool.create", "project", project_id, exc.code
            )
            raise

    def create_budget_pool(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        pool_key: str,
        max_concurrent_slots: int,
        max_calls: int,
        max_total_tokens: int,
        max_cost_micros: int = 0,
        enforce_token_cap: bool = True,
        enforce_cost_cap: bool = False,
        account_entry_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        return self._create_budget_pool(
            actor,
            project_id,
            pool_key=pool_key,
            max_concurrent_slots=max_concurrent_slots,
            max_calls=max_calls,
            max_total_tokens=max_total_tokens,
            max_cost_micros=max_cost_micros,
            enforce_token_cap=enforce_token_cap,
            enforce_cost_cap=enforce_cost_cap,
            account_entry_id=account_entry_id,
            idempotency_key=idempotency_key,
        )

    def allocate_task_budget_envelope(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        pool_id: str,
        mandate_id: str,
        parent_envelope_id: str | None = None,
        max_concurrent_slots: int,
        max_calls: int,
        max_total_tokens: int,
        max_cost_micros: int = 0,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "task_id": task_id,
            "pool_id": pool_id,
            "mandate_id": mandate_id,
            "parent_envelope_id": parent_envelope_id,
            "max_concurrent_slots": max_concurrent_slots,
            "max_calls": max_calls,
            "max_total_tokens": max_total_tokens,
            "max_cost_micros": max_cost_micros,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                task_probe = self._require(session, Task, task_id, "task")
                self._authorize(
                    session, actor, "budget.envelope.allocate", task_probe.project_id
                )

                def action():
                    task = self._require(session, Task, task_id, "task")
                    pool = self._require(session, BudgetPool, pool_id, "budget pool")
                    if pool.project_id != task.project_id:
                        raise DomainError(
                            "validation_error",
                            "budget pool belongs to another project",
                            422,
                        )
                    if pool.status != "active":
                        raise DomainError(
                            "budget_pool_not_active", "budget pool is not active", 409
                        )
                    mandate = self._require(session, TaskMandate, mandate_id, "task mandate")
                    if mandate.project_id != task.project_id:
                        raise DomainError(
                            "cross_project_mandate_denied",
                            "mandate project does not match task project",
                            403,
                        )
                    if mandate.task_id != task.id:
                        raise DomainError(
                            "mandate_scope_exceeded",
                            "mandate does not belong to target task",
                            403,
                        )
                    if mandate.status != "active":
                        raise DomainError(
                            "mandate_superseded", "task mandate is not active", 409
                        )
                    self._budget_int(
                        max_concurrent_slots, "max_concurrent_slots", minimum=1
                    )
                    self._budget_int(max_calls, "max_calls")
                    self._budget_int(max_total_tokens, "max_total_tokens")
                    self._budget_int(max_cost_micros, "max_cost_micros")
                    ts = now()
                    envelope_id = new_id("ENV")
                    parent: TaskBudgetEnvelope | None = None
                    if parent_envelope_id is None:
                        root_envelope_id = envelope_id
                    else:
                        parent = self._require(
                            session,
                            TaskBudgetEnvelope,
                            parent_envelope_id,
                            "parent budget envelope",
                        )
                        if parent.pool_id != pool.id:
                            raise DomainError(
                                "validation_error",
                                "parent envelope belongs to another budget pool",
                                422,
                            )
                        if parent.project_id != task.project_id:
                            raise DomainError(
                                "validation_error",
                                "parent envelope belongs to another project",
                                422,
                            )
                        root_envelope_id = parent.root_envelope_id
                        # §3.4 固定锁序：① budget_pools 行 → ② root→parent 信封链行。
                        # BEGIN IMMEDIATE 下双并发划拨在此串行化，杜绝同时读到旧合计双双超分。
                        self._lock_budget_chain(session, pool, parent)
                        sibling_occupied = {
                            "slots": 0,
                            "calls": 0,
                            "tokens": 0,
                            "cost_micros": 0,
                        }
                        sibling_allocated = {
                            "slots": 0,
                            "calls": 0,
                            "tokens": 0,
                            "cost_micros": 0,
                        }
                        siblings = session.execute(
                            select(TaskBudgetEnvelope).where(
                                TaskBudgetEnvelope.parent_envelope_id == parent.id
                            )
                        ).scalars().all()
                        for sibling in siblings:
                            sibling_task = session.get(Task, sibling.task_id)
                            cancelled = (
                                sibling_task is not None
                                and sibling_task.lifecycle_status == "cancelled"
                            )
                            if cancelled:
                                # 取消子信封按其实际占用计入，不按未用配额
                                sibling_allocated["slots"] += sibling.active_slots_held
                                sibling_allocated["calls"] += (
                                    sibling.reserved_calls
                                    + sibling.settled_calls
                                    + sibling.conservative_held_calls
                                )
                                sibling_allocated["tokens"] += (
                                    sibling.reserved_tokens
                                    + sibling.settled_tokens
                                    + sibling.conservative_held_tokens
                                )
                                sibling_allocated["cost_micros"] += (
                                    sibling.reserved_cost_micros
                                    + sibling.settled_cost_micros
                                    + sibling.conservative_held_cost_micros
                                )
                            else:
                                sibling_allocated["slots"] += sibling.max_concurrent_slots
                                sibling_allocated["calls"] += sibling.max_calls
                                sibling_allocated["tokens"] += sibling.max_total_tokens
                                sibling_allocated["cost_micros"] += sibling.max_cost_micros
                            sibling_occupied["slots"] += sibling.active_slots_held
                            sibling_occupied["calls"] += (
                                sibling.reserved_calls
                                + sibling.settled_calls
                                + sibling.conservative_held_calls
                            )
                            sibling_occupied["tokens"] += (
                                sibling.reserved_tokens
                                + sibling.settled_tokens
                                + sibling.conservative_held_tokens
                            )
                            sibling_occupied["cost_micros"] += (
                                sibling.reserved_cost_micros
                                + sibling.settled_cost_micros
                                + sibling.conservative_held_cost_micros
                            )
                        # 父信封自身直接占用 = 父聚合占用 − 已向上归集的子孙实际占用，
                        # 避免把子信封消耗与父直接预留重复相加
                        parent_direct = {
                            "slots": max(
                                0, parent.active_slots_held - sibling_occupied["slots"]
                            ),
                            "calls": max(
                                0,
                                (
                                    parent.reserved_calls
                                    + parent.settled_calls
                                    + parent.conservative_held_calls
                                )
                                - sibling_occupied["calls"],
                            ),
                            "tokens": max(
                                0,
                                (
                                    parent.reserved_tokens
                                    + parent.settled_tokens
                                    + parent.conservative_held_tokens
                                )
                                - sibling_occupied["tokens"],
                            ),
                            "cost_micros": max(
                                0,
                                (
                                    parent.reserved_cost_micros
                                    + parent.settled_cost_micros
                                    + parent.conservative_held_cost_micros
                                )
                                - sibling_occupied["cost_micros"],
                            ),
                        }
                        limits = {
                            "slots": parent.max_concurrent_slots,
                            "calls": parent.max_calls,
                            "tokens": parent.max_total_tokens,
                            "cost_micros": parent.max_cost_micros,
                        }
                        requests = {
                            "slots": max_concurrent_slots,
                            "calls": max_calls,
                            "tokens": max_total_tokens,
                            "cost_micros": max_cost_micros,
                        }
                        for dimension in self.BUDGET_DIMENSIONS:
                            if (
                                sibling_allocated[dimension]
                                + parent_direct[dimension]
                                + requests[dimension]
                                > limits[dimension]
                            ):
                                raise DomainError(
                                    "parent_budget_exceeded",
                                    "envelope allocation exceeds parent envelope limit",
                                    409,
                                    {"dimension": dimension},
                                )
                    envelope = TaskBudgetEnvelope(
                        id=envelope_id,
                        project_id=task.project_id,
                        pool_id=pool.id,
                        task_id=task.id,
                        mandate_id=mandate.id,
                        parent_envelope_id=parent.id if parent is not None else None,
                        root_envelope_id=root_envelope_id,
                        max_concurrent_slots=max_concurrent_slots,
                        max_calls=max_calls,
                        max_total_tokens=max_total_tokens,
                        max_cost_micros=max_cost_micros,
                        version=1,
                        created_at=ts,
                        updated_at=ts,
                    )
                    session.add(envelope)
                    session.flush()
                    self._budget_ledger(
                        session,
                        event_kind="envelope_allocated",
                        reservation_id=None,
                        project_id=task.project_id,
                        pool_id=pool.id,
                        envelope_id=envelope.id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before=None,
                        after=self._budget_snapshot(envelope),
                        payload={"parent_envelope_id": parent_envelope_id},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.envelope.allocate",
                        object_type="task_budget_envelope",
                        object_id=envelope.id,
                        project_id=task.project_id,
                        payload={"pool_id": pool.id, "mandate_id": mandate.id},
                    )
                    return {
                        "envelope": self._budget_envelope_view(envelope),
                        "parent_envelope": (
                            self._budget_envelope_view(parent) if parent else None
                        ),
                    }

                return self._idempotent(
                    session,
                    "budget.envelope.allocate",
                    idempotency_key,
                    payload,
                    action,
                )
        except IntegrityError as exc:
            raise DomainError(
                "validation_error", "envelope allocation conflict", 422
            ) from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent envelope allocation", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "budget.envelope.allocate", "task", task_id, exc.code
            )
            raise

    def reserve_budget(
        self,
        actor: ActorContext,
        *,
        envelope_id: str,
        mandate_id: str,
        expected_mandate_version: int,
        agent_instance_id: str,
        session_id: str,
        lease_id: str | None = None,
        attempt_id: str | None = None,
        executor_kind: str,
        bound_enforcement_mode: str,
        slots: int = 1,
        calls: int = 1,
        bound_tokens: int,
        bound_cost_micros: int = 0,
        idempotency_key: str | None,
    ) -> dict:
        """单事务多维原子预留；沿叶子->根信封->预算池同步扣占余量。"""
        payload = {
            "envelope_id": envelope_id,
            "mandate_id": mandate_id,
            "expected_mandate_version": expected_mandate_version,
            "agent_instance_id": agent_instance_id,
            "session_id": session_id,
            "lease_id": lease_id,
            "attempt_id": attempt_id,
            "executor_kind": executor_kind,
            "bound_enforcement_mode": bound_enforcement_mode,
            "slots": slots,
            "calls": calls,
            "bound_tokens": bound_tokens,
            "bound_cost_micros": bound_cost_micros,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                envelope_probe = self._require(
                    session, TaskBudgetEnvelope, envelope_id, "task budget envelope"
                )
                self._authorize(
                    session, actor, "budget.reserve", envelope_probe.project_id
                )

                def action():
                    envelope = self._require(
                        session, TaskBudgetEnvelope, envelope_id, "task budget envelope"
                    )
                    pool = self._require(
                        session, BudgetPool, envelope.pool_id, "budget pool"
                    )
                    if pool.status != "active":
                        raise DomainError(
                            "budget_pool_not_active", "budget pool is not active", 409
                        )
                    mandate = self._require(
                        session, TaskMandate, mandate_id, "task mandate"
                    )
                    if mandate.project_id != envelope.project_id:
                        raise DomainError(
                            "cross_project_mandate_denied",
                            "mandate project does not match envelope project",
                            403,
                        )
                    if mandate.task_id != envelope.task_id:
                        raise DomainError(
                            "mandate_scope_exceeded",
                            "mandate does not belong to envelope task",
                            403,
                        )
                    if mandate.status == "revoked":
                        raise DomainError(
                            "mandate_revoked", "task mandate has been revoked", 403
                        )
                    if mandate.status == "expired":
                        raise DomainError(
                            "mandate_expired", "task mandate has expired", 403
                        )
                    if mandate.expires_at:
                        exp = self._parse_time(mandate.expires_at)
                        if exp is not None and datetime.now(timezone.utc) >= exp:
                            raise DomainError(
                                "mandate_expired", "task mandate has expired", 403
                            )
                    if mandate.status != "active":
                        raise DomainError(
                            "mandate_superseded", "task mandate is not active", 409
                        )
                    if mandate.mandate_version != expected_mandate_version:
                        raise DomainError(
                            "mandate_superseded",
                            "mandate version does not match expected version",
                            409,
                        )
                    if (
                        mandate.allowed_executors
                        and executor_kind not in mandate.allowed_executors
                    ):
                        raise DomainError(
                            "mandate_scope_exceeded",
                            "executor_kind is not permitted by mandate",
                            403,
                        )
                    instance = self._require(
                        session, AgentInstance, agent_instance_id, "agent instance"
                    )
                    if instance.project_id != envelope.project_id:
                        raise DomainError(
                            "cross_project_reservation_denied",
                            "agent instance belongs to another project",
                            403,
                        )
                    agent_session = self._require(
                        session, AgentSession, session_id, "agent session"
                    )
                    if agent_session.agent_instance_id != instance.id:
                        raise DomainError(
                            "validation_error",
                            "session does not belong to agent instance",
                            422,
                        )
                    if agent_session.project_id != envelope.project_id:
                        raise DomainError(
                            "cross_project_reservation_denied",
                            "session belongs to another project",
                            403,
                        )
                    if (
                        agent_session.mandate_id is not None
                        and agent_session.mandate_id != mandate.id
                    ):
                        raise DomainError(
                            "mandate_scope_exceeded",
                            "session is bound to another mandate",
                            403,
                        )
                    if lease_id is not None:
                        lease = self._require(
                            session, ExecutionLease, lease_id, "execution lease"
                        )
                        if lease.mandate_id is None:
                            lease.mandate_id = mandate_id
                        if lease.task_id != envelope.task_id:
                            raise DomainError(
                                "validation_error",
                                "lease does not belong to envelope task",
                                422,
                            )
                    if attempt_id is not None:
                        attempt = self._require(
                            session, ExecutionAttempt, attempt_id, "execution attempt"
                        )
                        if attempt.task_id != envelope.task_id:
                            raise DomainError(
                                "validation_error",
                                "attempt does not belong to envelope task",
                                422,
                            )
                    if bound_enforcement_mode not in self.BOUND_ENFORCEMENT_MODES:
                        raise DomainError(
                            "validation_error", "invalid bound_enforcement_mode", 422
                        )
                    self._budget_int(slots, "slots", minimum=1)
                    self._budget_int(calls, "calls", minimum=1)
                    self._budget_int(bound_tokens, "bound_tokens")
                    self._budget_int(bound_cost_micros, "bound_cost_micros")
                    if pool.enforce_token_cap and (
                        bound_enforcement_mode == "unenforceable" or bound_tokens <= 0
                    ):
                        raise DomainError(
                            "budget_bound_unenforceable",
                            "executor channel cannot enforce the declared token bound",
                            409,
                            {
                                "pool_id": pool.id,
                                "bound_enforcement_mode": bound_enforcement_mode,
                            },
                        )
                    if pool.enforce_cost_cap and (
                        bound_enforcement_mode == "unenforceable"
                    ):
                        raise DomainError(
                            "budget_bound_unenforceable",
                            "executor channel cannot enforce the declared cost bound",
                            409,
                            {
                                "pool_id": pool.id,
                                "bound_enforcement_mode": bound_enforcement_mode,
                            },
                        )
                    chain = self._lock_budget_chain(session, pool, envelope)
                    if chain[0].id != envelope.root_envelope_id:
                        raise DomainError(
                            "validation_error",
                            "envelope root chain is inconsistent",
                            422,
                        )
                    dimension_requests = {
                        "slots": slots,
                        "calls": calls,
                        "tokens": bound_tokens,
                        "cost_micros": bound_cost_micros,
                    }
                    worker_row = session.get(Worker, instance.node_id)
                    worker_slots = (
                        (worker_row.resource_limits or {}).get("slots")
                        if worker_row
                        else None
                    )
                    daemon_row = session.get(
                        WorkerInstance, instance.daemon_instance_id
                    )
                    daemon_slots = (
                        (daemon_row.resource_limits or {}).get("slots")
                        if daemon_row
                        else None
                    )
                    caps = [
                        value
                        for value in (worker_slots, daemon_slots)
                        if isinstance(value, (int, float)) and not isinstance(value, bool)
                    ]
                    if caps:
                        node_cap = math.floor(min(caps))
                        occupied = self._occupied_node_slots(session, instance.node_id)
                        if occupied + slots > node_cap:
                            raise DomainError(
                                "budget_exceeded",
                                "node physical slots exhausted",
                                409,
                                {
                                    "dimension": "node_slots",
                                    "node_id": instance.node_id,
                                    "node_cap": node_cap,
                                    "occupied": occupied,
                                },
                            )
                    self._budget_check_dimensions(
                        pool,
                        dimension_requests=dimension_requests,
                        token_cap_enabled=bool(pool.enforce_token_cap),
                        cost_cap_enabled=bool(pool.enforce_cost_cap),
                        error_code="budget_exceeded",
                        entity_kind="budget_pool",
                    )
                    for env_row in chain:
                        self._budget_check_dimensions(
                            env_row,
                            dimension_requests=dimension_requests,
                            token_cap_enabled=bool(pool.enforce_token_cap),
                            cost_cap_enabled=bool(pool.enforce_cost_cap),
                            error_code="parent_budget_exceeded",
                            entity_kind="task_budget_envelope",
                        )
                    before_pool = self._budget_snapshot(pool)
                    ts = now()
                    self._budget_apply_reserve_delta(
                        pool,
                        slots=slots,
                        calls=calls,
                        tokens=bound_tokens,
                        cost=bound_cost_micros,
                    )
                    pool.updated_at = ts
                    for env_row in chain:
                        self._budget_apply_reserve_delta(
                            env_row,
                            slots=slots,
                            calls=calls,
                            tokens=bound_tokens,
                            cost=bound_cost_micros,
                        )
                        env_row.updated_at = ts
                    reservation = BudgetReservation(
                        id=new_id("BRV"),
                        project_id=envelope.project_id,
                        pool_id=pool.id,
                        envelope_id=envelope.id,
                        root_envelope_id=envelope.root_envelope_id,
                        task_id=envelope.task_id,
                        mandate_id=mandate.id,
                        lease_id=lease_id,
                        attempt_id=attempt_id,
                        agent_instance_id=agent_instance_id,
                        session_id=session_id,
                        executor_kind=executor_kind,
                        bound_enforcement_mode=bound_enforcement_mode,
                        status="reserved",
                        dispatch_committed=0,
                        active_slot_held=1,
                        usage_kind="pending",
                        overrun_recorded=0,
                        reserved_slots=slots,
                        reserved_calls=calls,
                        reserved_tokens=bound_tokens,
                        reserved_cost_micros=bound_cost_micros,
                        reserve_idempotency_key=idempotency_key or "",
                        created_at=ts,
                        updated_at=ts,
                        version=1,
                    )
                    session.add(reservation)
                    session.flush()
                    if lease_id is not None:
                        lease_row = session.get(ExecutionLease, lease_id)
                        if lease_row is not None:
                            lease_row.mandate_id = mandate.id
                            lease_row.budget_reservation_id = reservation.id
                    self._budget_ledger(
                        session,
                        event_kind="reserve",
                        reservation_id=reservation.id,
                        project_id=envelope.project_id,
                        pool_id=pool.id,
                        envelope_id=envelope.id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before={"pool": before_pool},
                        after={"pool": self._budget_snapshot(pool)},
                        payload={
                            "slots": slots,
                            "calls": calls,
                            "bound_tokens": bound_tokens,
                            "bound_cost_micros": bound_cost_micros,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.reserve",
                        object_type="budget_reservation",
                        object_id=reservation.id,
                        project_id=envelope.project_id,
                        payload={
                            "pool_id": pool.id,
                            "envelope_id": envelope.id,
                            "bound_tokens": bound_tokens,
                        },
                    )
                    return {
                        "reservation": self._budget_reservation_view(reservation),
                        "envelope": self._budget_envelope_view(envelope),
                        "pool": self._budget_pool_view(pool),
                    }

                return self._idempotent(
                    session, "budget.reserve", idempotency_key, payload, action
                )
        except IntegrityError as exc:
            raise DomainError(
                "idempotency_conflict", "concurrent budget reservation", 409
            ) from exc
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent budget reservation timed out", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "budget.reserve", "task_budget_envelope", envelope_id, exc.code
            )
            raise

    def mark_reservation_dispatched(
        self,
        actor: ActorContext,
        reservation_id: str,
        *,
        external_request_ref: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        """派发临界点持久化 dispatch_committed=1；此后禁止无对账证据直接 release。"""
        payload = {
            "reservation_id": reservation_id,
            "external_request_ref": external_request_ref,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                res_probe = self._require(
                    session, BudgetReservation, reservation_id, "budget reservation"
                )
                self._authorize(
                    session, actor, "budget.dispatch", res_probe.project_id
                )

                def action():
                    res = self._require(
                        session, BudgetReservation, reservation_id, "budget reservation"
                    )
                    if res.status != "reserved":
                        raise DomainError(
                            "invalid_reservation_transition",
                            "reservation is not in reserved status",
                            409,
                            {"status": res.status},
                        )
                    pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
                    chain = self._lock_budget_chain(
                        session, pool, session.get(TaskBudgetEnvelope, res.envelope_id)
                    )
                    ts = now()
                    res.dispatch_committed = 1
                    res.updated_at = ts
                    res.version += 1
                    pool.version += 1
                    pool.updated_at = ts
                    for env_row in chain:
                        env_row.version += 1
                        env_row.updated_at = ts
                    self._budget_ledger(
                        session,
                        event_kind="dispatch",
                        reservation_id=res.id,
                        project_id=res.project_id,
                        pool_id=res.pool_id,
                        envelope_id=res.envelope_id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before=None,
                        after=None,
                        payload={
                            "external_request_ref": external_request_ref,
                            "dispatch_committed": 1,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.dispatch",
                        object_type="budget_reservation",
                        object_id=res.id,
                        project_id=res.project_id,
                        payload={"external_request_ref": external_request_ref},
                    )
                    return {"reservation": self._budget_reservation_view(res)}

                return self._idempotent(
                    session, "budget.dispatch", idempotency_key, payload, action
                )
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent budget dispatch timed out", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "budget.dispatch", "budget_reservation", reservation_id, exc.code
            )
            raise

    def settle_budget_reservation(
        self,
        actor: ActorContext,
        reservation_id: str,
        *,
        usage_kind: str,
        actual_calls: int,
        actual_tokens: int,
        actual_cost_micros: int = 0,
        evidence_ref: str,
        idempotency_key: str | None,
        _pre_write_check: Callable[[Session], None] | None = None,
    ) -> dict:
        payload = {
            "reservation_id": reservation_id,
            "usage_kind": usage_kind,
            "actual_calls": actual_calls,
            "actual_tokens": actual_tokens,
            "actual_cost_micros": actual_cost_micros,
            "evidence_ref": evidence_ref,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                res_probe = self._require(
                    session, BudgetReservation, reservation_id, "budget reservation"
                )
                self._authorize(
                    session, actor, "budget.settle", res_probe.project_id
                )

                def action():
                    res = self._require(
                        session, BudgetReservation, reservation_id, "budget reservation"
                    )
                    if _pre_write_check is not None:
                        _pre_write_check(session)
                    if usage_kind not in ("actual", "estimated"):
                        raise DomainError(
                            "invalid_reservation_transition",
                            "usage_kind must be actual or estimated for settlement",
                            409,
                            {"usage_kind": usage_kind},
                        )
                    self._budget_int(actual_calls, "actual_calls")
                    self._budget_int(actual_tokens, "actual_tokens")
                    self._budget_int(actual_cost_micros, "actual_cost_micros")
                    if not isinstance(evidence_ref, str) or not evidence_ref.strip():
                        raise DomainError(
                            "validation_error",
                            "evidence_ref is required for settlement",
                            422,
                        )
                    if res.status != "reserved":
                        raise DomainError(
                            "invalid_reservation_transition",
                            "reservation is not in reserved status",
                            409,
                            {"status": res.status},
                        )
                    pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
                    chain = self._lock_budget_chain(
                        session, pool, session.get(TaskBudgetEnvelope, res.envelope_id)
                    )
                    before_pool = self._budget_snapshot(pool)
                    ts = now()
                    if usage_kind == "estimated":
                        # 契约第 418 行：estimated 仅保守高估扣减，不冒充精确值——
                        # 严禁写 actual_* 精确列、严禁累加 settled_* 聚合；释放执行槽、
                        # 全额冲销预留，按 max(reserved, estimated) 转入保守占用桶，
                        # status=conservative_held（settled_at 保持 None），可凭证据
                        # reconcile_conservative_hold 核销
                        held_calls = max(res.reserved_calls, actual_calls)
                        held_tokens = max(res.reserved_tokens, actual_tokens)
                        held_cost_micros = max(
                            res.reserved_cost_micros, actual_cost_micros
                        )
                        overran = (
                            actual_calls > res.reserved_calls
                            or actual_tokens > res.reserved_tokens
                            or actual_cost_micros > res.reserved_cost_micros
                        )
                        pool.active_slots_held -= res.reserved_slots
                        pool.reserved_calls -= res.reserved_calls
                        pool.reserved_tokens -= res.reserved_tokens
                        pool.reserved_cost_micros -= res.reserved_cost_micros
                        pool.conservative_held_calls += held_calls
                        pool.conservative_held_tokens += held_tokens
                        pool.conservative_held_cost_micros += held_cost_micros
                        pool.version += 1
                        pool.updated_at = ts
                        for env_row in chain:
                            env_row.active_slots_held -= res.reserved_slots
                            env_row.reserved_calls -= res.reserved_calls
                            env_row.reserved_tokens -= res.reserved_tokens
                            env_row.reserved_cost_micros -= res.reserved_cost_micros
                            env_row.conservative_held_calls += held_calls
                            env_row.conservative_held_tokens += held_tokens
                            env_row.conservative_held_cost_micros += held_cost_micros
                            env_row.version += 1
                            env_row.updated_at = ts
                        res.held_calls = held_calls
                        res.held_tokens = held_tokens
                        res.held_cost_micros = held_cost_micros
                        res.usage_kind = usage_kind
                        res.status = "conservative_held"
                        res.active_slot_held = 0
                        if overran:
                            res.overrun_recorded = 1
                        res.settlement_idempotency_key = idempotency_key
                        res.updated_at = ts
                        res.version += 1
                    else:
                        # actual：真实精确用量结算（契约第 431 行）
                        overran = (
                            actual_calls > res.reserved_calls
                            or actual_tokens > res.reserved_tokens
                            or actual_cost_micros > res.reserved_cost_micros
                        )
                        pool.active_slots_held -= res.reserved_slots
                        pool.reserved_calls -= res.reserved_calls
                        pool.reserved_tokens -= res.reserved_tokens
                        pool.reserved_cost_micros -= res.reserved_cost_micros
                        pool.settled_calls += actual_calls
                        pool.settled_tokens += actual_tokens
                        pool.settled_cost_micros += actual_cost_micros
                        pool.version += 1
                        pool.updated_at = ts
                        for env_row in chain:
                            env_row.active_slots_held -= res.reserved_slots
                            env_row.reserved_calls -= res.reserved_calls
                            env_row.reserved_tokens -= res.reserved_tokens
                            env_row.reserved_cost_micros -= res.reserved_cost_micros
                            env_row.settled_calls += actual_calls
                            env_row.settled_tokens += actual_tokens
                            env_row.settled_cost_micros += actual_cost_micros
                            env_row.version += 1
                            env_row.updated_at = ts
                        res.actual_calls = actual_calls
                        res.actual_tokens = actual_tokens
                        res.actual_cost_micros = actual_cost_micros
                        res.usage_kind = usage_kind
                        res.status = "settled"
                        res.active_slot_held = 0
                        if overran:
                            res.overrun_recorded = 1
                        res.settlement_idempotency_key = idempotency_key
                        res.settled_at = ts
                        res.updated_at = ts
                        res.version += 1
                    self._budget_ledger(
                        session,
                        event_kind="settle",
                        reservation_id=res.id,
                        project_id=res.project_id,
                        pool_id=res.pool_id,
                        envelope_id=res.envelope_id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before={"pool": before_pool},
                        after={"pool": self._budget_snapshot(pool)},
                        payload={
                            "usage_kind": usage_kind,
                            "actual_calls": actual_calls,
                            "actual_tokens": actual_tokens,
                            "actual_cost_micros": actual_cost_micros,
                            "overrun_recorded": res.overrun_recorded,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.settle",
                        object_type="budget_reservation",
                        object_id=res.id,
                        project_id=res.project_id,
                        payload={"usage_kind": usage_kind, "overrun_recorded": res.overrun_recorded},
                    )
                    return {
                        "reservation": self._budget_reservation_view(res),
                        "pool": self._budget_pool_view(pool),
                    }

                return self._idempotent(
                    session, "budget.settle", idempotency_key, payload, action
                )
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent budget settlement timed out", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "budget.settle", "budget_reservation", reservation_id, exc.code
            )
            raise

    def release_budget_reservation(
        self,
        actor: ActorContext,
        reservation_id: str,
        *,
        reason: str,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "reservation_id": reservation_id,
            "reason": reason,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                res_probe = self._require(
                    session, BudgetReservation, reservation_id, "budget reservation"
                )
                self._authorize(
                    session, actor, "budget.release", res_probe.project_id
                )

                def action():
                    res = self._require(
                        session, BudgetReservation, reservation_id, "budget reservation"
                    )
                    if not isinstance(reason, str) or not reason.strip():
                        raise DomainError(
                            "validation_error", "reason is required for release", 422
                        )
                    if res.dispatch_committed == 1:
                        raise DomainError(
                            "reservation_already_dispatched",
                            "reservation has been dispatched; use hold_unknown_usage and reconcile",
                            409,
                        )
                    if res.status != "reserved":
                        raise DomainError(
                            "invalid_reservation_transition",
                            "reservation is not in reserved status",
                            409,
                            {"status": res.status},
                        )
                    pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
                    chain = self._lock_budget_chain(
                        session, pool, session.get(TaskBudgetEnvelope, res.envelope_id)
                    )
                    before_pool = self._budget_snapshot(pool)
                    ts = now()
                    pool.active_slots_held -= res.reserved_slots
                    pool.reserved_calls -= res.reserved_calls
                    pool.reserved_tokens -= res.reserved_tokens
                    pool.reserved_cost_micros -= res.reserved_cost_micros
                    pool.version += 1
                    pool.updated_at = ts
                    for env_row in chain:
                        env_row.active_slots_held -= res.reserved_slots
                        env_row.reserved_calls -= res.reserved_calls
                        env_row.reserved_tokens -= res.reserved_tokens
                        env_row.reserved_cost_micros -= res.reserved_cost_micros
                        env_row.version += 1
                        env_row.updated_at = ts
                    res.status = "released"
                    res.active_slot_held = 0
                    res.usage_kind = "unknown"
                    res.updated_at = ts
                    res.version += 1
                    self._budget_ledger(
                        session,
                        event_kind="release",
                        reservation_id=res.id,
                        project_id=res.project_id,
                        pool_id=res.pool_id,
                        envelope_id=res.envelope_id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before={"pool": before_pool},
                        after={"pool": self._budget_snapshot(pool)},
                        payload={"reason": reason},
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.release",
                        object_type="budget_reservation",
                        object_id=res.id,
                        project_id=res.project_id,
                        payload={"reason": reason},
                    )
                    return {
                        "reservation": self._budget_reservation_view(res),
                        "pool": self._budget_pool_view(pool),
                    }

                return self._idempotent(
                    session, "budget.release", idempotency_key, payload, action
                )
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent budget release timed out", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor, "budget.release", "budget_reservation", reservation_id, exc.code
            )
            raise

    def hold_unknown_usage(
        self,
        actor: ActorContext,
        reservation_id: str,
        *,
        process_terminated_verified: bool,
        reason: str,
        evidence_ref: str | None = None,
        idempotency_key: str | None,
        _pre_write_check: Callable[[Session], None] | None = None,
    ) -> dict:
        payload = {
            "reservation_id": reservation_id,
            "process_terminated_verified": bool(process_terminated_verified),
            "reason": reason,
            "evidence_ref": evidence_ref,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                res_probe = self._require(
                    session, BudgetReservation, reservation_id, "budget reservation"
                )
                self._authorize(
                    session, actor, "budget.hold_unknown", res_probe.project_id
                )

                def action():
                    res = self._require(
                        session, BudgetReservation, reservation_id, "budget reservation"
                    )
                    if _pre_write_check is not None:
                        _pre_write_check(session)
                    if not isinstance(reason, str) or not reason.strip():
                        raise DomainError(
                            "validation_error",
                            "reason is required for unknown usage hold",
                            422,
                        )
                    if res.status != "reserved":
                        raise DomainError(
                            "invalid_reservation_transition",
                            "reservation is not in reserved status",
                            409,
                            {"status": res.status},
                        )
                    if res.dispatch_committed != 1:
                        raise DomainError(
                            "invalid_reservation_transition",
                            "unknown usage hold requires a dispatched reservation",
                            409,
                        )
                    pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
                    chain = self._lock_budget_chain(
                        session, pool, session.get(TaskBudgetEnvelope, res.envelope_id)
                    )
                    before_pool = self._budget_snapshot(pool)
                    ts = now()
                    pool.reserved_calls -= res.reserved_calls
                    pool.reserved_tokens -= res.reserved_tokens
                    pool.reserved_cost_micros -= res.reserved_cost_micros
                    pool.conservative_held_calls += res.reserved_calls
                    pool.conservative_held_tokens += res.reserved_tokens
                    pool.conservative_held_cost_micros += res.reserved_cost_micros
                    if process_terminated_verified:
                        pool.active_slots_held -= res.reserved_slots
                    pool.version += 1
                    pool.updated_at = ts
                    for env_row in chain:
                        env_row.reserved_calls -= res.reserved_calls
                        env_row.reserved_tokens -= res.reserved_tokens
                        env_row.reserved_cost_micros -= res.reserved_cost_micros
                        env_row.conservative_held_calls += res.reserved_calls
                        env_row.conservative_held_tokens += res.reserved_tokens
                        env_row.conservative_held_cost_micros += res.reserved_cost_micros
                        if process_terminated_verified:
                            env_row.active_slots_held -= res.reserved_slots
                        env_row.version += 1
                        env_row.updated_at = ts
                    res.held_calls = res.reserved_calls
                    res.held_tokens = res.reserved_tokens
                    res.held_cost_micros = res.reserved_cost_micros
                    res.status = "conservative_held"
                    res.usage_kind = "unknown"
                    if process_terminated_verified:
                        res.active_slot_held = 0
                    res.updated_at = ts
                    res.version += 1
                    self._budget_ledger(
                        session,
                        event_kind="hold_unknown",
                        reservation_id=res.id,
                        project_id=res.project_id,
                        pool_id=res.pool_id,
                        envelope_id=res.envelope_id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before={"pool": before_pool},
                        after={"pool": self._budget_snapshot(pool)},
                        payload={
                            "reason": reason,
                            "process_terminated_verified": bool(
                                process_terminated_verified
                            ),
                            "evidence_ref": evidence_ref,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.hold_unknown",
                        object_type="budget_reservation",
                        object_id=res.id,
                        project_id=res.project_id,
                        payload={
                            "reason": reason,
                            "process_terminated_verified": bool(
                                process_terminated_verified
                            ),
                        },
                    )
                    return {
                        "reservation": self._budget_reservation_view(res),
                        "pool": self._budget_pool_view(pool),
                    }

                return self._idempotent(
                    session, "budget.hold_unknown", idempotency_key, payload, action
                )
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent unknown usage hold timed out", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor,
                "budget.hold_unknown",
                "budget_reservation",
                reservation_id,
                exc.code,
            )
            raise

    def reconcile_conservative_hold(
        self,
        actor: ActorContext,
        reservation_id: str,
        *,
        resolution: str,
        verified_calls: int,
        verified_tokens: int,
        verified_cost_micros: int,
        evidence_ref: str,
        evidence_sha256: str,
        idempotency_key: str | None,
    ) -> dict:
        payload = {
            "reservation_id": reservation_id,
            "resolution": resolution,
            "verified_calls": verified_calls,
            "verified_tokens": verified_tokens,
            "verified_cost_micros": verified_cost_micros,
            "evidence_ref": evidence_ref,
            "evidence_sha256": evidence_sha256,
            "actor_id": actor.actor_id,
        }
        self._sweep_committed()
        try:
            with self._immediate_write_session() as session:
                res_probe = self._require(
                    session, BudgetReservation, reservation_id, "budget reservation"
                )
                self._authorize(
                    session, actor, "budget.reconcile", res_probe.project_id
                )

                def action():
                    res = self._require(
                        session, BudgetReservation, reservation_id, "budget reservation"
                    )
                    if resolution not in ("reconciled_settled", "reconciled_released"):
                        raise DomainError(
                            "validation_error", "invalid resolution", 422
                        )
                    if not isinstance(evidence_ref, str) or not evidence_ref.strip():
                        raise DomainError(
                            "reconciliation_evidence_required",
                            "verifiable evidence_ref is required for reconciliation",
                            422,
                        )
                    if (
                        not isinstance(evidence_sha256, str)
                        or re.fullmatch(r"[0-9a-fA-F]{64}", evidence_sha256) is None
                    ):
                        raise DomainError(
                            "reconciliation_evidence_required",
                            "evidence_sha256 must be a 64-character hex digest",
                            422,
                        )
                    try:
                        self._budget_int(verified_calls, "verified_calls")
                        self._budget_int(verified_tokens, "verified_tokens")
                        self._budget_int(verified_cost_micros, "verified_cost_micros")
                    except DomainError:
                        raise DomainError(
                            "reconciliation_evidence_required",
                            "verified amounts must be non-negative integers",
                            422,
                        ) from None
                    if res.status != "conservative_held":
                        raise DomainError(
                            "invalid_reservation_transition",
                            "reservation is not in conservative_held status",
                            409,
                            {"status": res.status},
                        )
                    pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
                    chain = self._lock_budget_chain(
                        session, pool, session.get(TaskBudgetEnvelope, res.envelope_id)
                    )
                    before_pool = self._budget_snapshot(pool)
                    ts = now()
                    if resolution == "reconciled_settled":
                        pool.conservative_held_calls -= res.held_calls
                        pool.conservative_held_tokens -= res.held_tokens
                        pool.conservative_held_cost_micros -= res.held_cost_micros
                        pool.settled_calls += verified_calls
                        pool.settled_tokens += verified_tokens
                        pool.settled_cost_micros += verified_cost_micros
                        res.actual_calls = verified_calls
                        res.actual_tokens = verified_tokens
                        res.actual_cost_micros = verified_cost_micros
                        res.usage_kind = "actual"
                    else:
                        pool.conservative_held_calls -= res.held_calls
                        pool.conservative_held_tokens -= res.held_tokens
                        pool.conservative_held_cost_micros -= res.held_cost_micros
                    pool.version += 1
                    pool.updated_at = ts
                    for env_row in chain:
                        env_row.conservative_held_calls -= res.held_calls
                        env_row.conservative_held_tokens -= res.held_tokens
                        env_row.conservative_held_cost_micros -= res.held_cost_micros
                        if resolution == "reconciled_settled":
                            env_row.settled_calls += verified_calls
                            env_row.settled_tokens += verified_tokens
                            env_row.settled_cost_micros += verified_cost_micros
                        env_row.version += 1
                        env_row.updated_at = ts
                    res.status = resolution
                    res.reconciliation_evidence_ref = evidence_ref
                    res.reconciliation_evidence_sha256 = evidence_sha256
                    res.updated_at = ts
                    res.version += 1
                    self._budget_ledger(
                        session,
                        event_kind="reconcile",
                        reservation_id=res.id,
                        project_id=res.project_id,
                        pool_id=res.pool_id,
                        envelope_id=res.envelope_id,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        before={"pool": before_pool},
                        after={"pool": self._budget_snapshot(pool)},
                        payload={
                            "resolution": resolution,
                            "verified_calls": verified_calls,
                            "verified_tokens": verified_tokens,
                            "verified_cost_micros": verified_cost_micros,
                            "evidence_ref": evidence_ref,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="budget.reconcile",
                        object_type="budget_reservation",
                        object_id=res.id,
                        project_id=res.project_id,
                        payload={"resolution": resolution},
                    )
                    return {
                        "reservation": self._budget_reservation_view(res),
                        "pool": self._budget_pool_view(pool),
                    }

                return self._idempotent(
                    session, "budget.reconcile", idempotency_key, payload, action
                )
        except OperationalError as exc:
            if "database is locked" in str(exc).lower():
                raise DomainError(
                    "budget_conflict", "concurrent reconciliation timed out", 409
                ) from exc
            raise
        except DomainError as exc:
            self._record_rejection(
                actor,
                "budget.reconcile",
                "budget_reservation",
                reservation_id,
                exc.code,
            )
            raise

    def recover_dangling_reservations(self, actor: ActorContext | None = None) -> dict:
        with self._immediate_write_session() as session:
            rows = (
                session.execute(
                    select(BudgetReservation)
                    .where(BudgetReservation.status == "reserved")
                    .order_by(BudgetReservation.created_at)
                )
                .scalars()
                .all()
            )
            released_ids: list[str] = []
            held_ids: list[str] = []
            ts = now()
            actor_type = actor.actor_type if actor else "system"
            actor_id = actor.actor_id if actor else "system"
            for res in rows:
                lease = (
                    session.get(ExecutionLease, res.lease_id) if res.lease_id else None
                )
                lease_dangling = lease is not None and lease.status in (
                    "revoked",
                    "expired",
                )
                daemon_dead = False
                if res.agent_instance_id:
                    instance = session.get(AgentInstance, res.agent_instance_id)
                    if instance is not None:
                        daemon = session.get(
                            WorkerInstance, instance.daemon_instance_id
                        )
                        daemon_dead = (
                            daemon is None or daemon.status == "offline"
                        )
                if not (lease_dangling or daemon_dead):
                    continue
                pool = self._require(session, BudgetPool, res.pool_id, "budget pool")
                chain = self._lock_budget_chain(
                    session, pool, session.get(TaskBudgetEnvelope, res.envelope_id)
                )
                before_pool = self._budget_snapshot(pool)
                if res.dispatch_committed == 0:
                    pool.active_slots_held -= res.reserved_slots
                    pool.reserved_calls -= res.reserved_calls
                    pool.reserved_tokens -= res.reserved_tokens
                    pool.reserved_cost_micros -= res.reserved_cost_micros
                    pool.version += 1
                    pool.updated_at = ts
                    for env_row in chain:
                        env_row.active_slots_held -= res.reserved_slots
                        env_row.reserved_calls -= res.reserved_calls
                        env_row.reserved_tokens -= res.reserved_tokens
                        env_row.reserved_cost_micros -= res.reserved_cost_micros
                        env_row.version += 1
                        env_row.updated_at = ts
                    res.status = "released"
                    res.active_slot_held = 0
                    res.usage_kind = "unknown"
                    released_ids.append(res.id)
                    ledger_kind = "recover_release"
                else:
                    pool.reserved_calls -= res.reserved_calls
                    pool.reserved_tokens -= res.reserved_tokens
                    pool.reserved_cost_micros -= res.reserved_cost_micros
                    pool.conservative_held_calls += res.reserved_calls
                    pool.conservative_held_tokens += res.reserved_tokens
                    pool.conservative_held_cost_micros += res.reserved_cost_micros
                    if daemon_dead:
                        pool.active_slots_held -= res.reserved_slots
                    pool.version += 1
                    pool.updated_at = ts
                    for env_row in chain:
                        env_row.reserved_calls -= res.reserved_calls
                        env_row.reserved_tokens -= res.reserved_tokens
                        env_row.reserved_cost_micros -= res.reserved_cost_micros
                        env_row.conservative_held_calls += res.reserved_calls
                        env_row.conservative_held_tokens += res.reserved_tokens
                        env_row.conservative_held_cost_micros += res.reserved_cost_micros
                        if daemon_dead:
                            env_row.active_slots_held -= res.reserved_slots
                        env_row.version += 1
                        env_row.updated_at = ts
                    res.held_calls = res.reserved_calls
                    res.held_tokens = res.reserved_tokens
                    res.held_cost_micros = res.reserved_cost_micros
                    res.status = "conservative_held"
                    res.usage_kind = "unknown"
                    if daemon_dead:
                        res.active_slot_held = 0
                    held_ids.append(res.id)
                    ledger_kind = "recover_hold"
                res.updated_at = ts
                res.version += 1
                self._budget_ledger(
                    session,
                    event_kind=ledger_kind,
                    reservation_id=res.id,
                    project_id=res.project_id,
                    pool_id=res.pool_id,
                    envelope_id=res.envelope_id,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    before={"pool": before_pool},
                    after={"pool": self._budget_snapshot(pool)},
                    payload={"dangling": True},
                )
                self._audit(
                    session,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    action="budget.recover",
                    object_type="budget_reservation",
                    object_id=res.id,
                    project_id=res.project_id,
                    payload={"result": ledger_kind},
                )
            return {
                "scanned": len(rows),
                "released": released_ids,
                "conservative_held": held_ids,
            }

    # ------------------------------------------------------------------
    # Phase 1 Slice C: ADR-08 §4 human ownership / §5 unowned autonomy
    # ------------------------------------------------------------------

    def _require_owner_eligible(
        self,
        session: Session,
        actor: ActorContext,
        project_id: str,
        candidate_id: str,
    ) -> AgentIdentity:
        identity = session.get(AgentIdentity, candidate_id)
        if identity is None or identity.kind != "human" or identity.status != "active":
            raise DomainError(
                "invalid_task_owner_role",
                "task owner must be an enabled human identity",
                403,
            )
        if identity.actor_type == SUPREME:
            return identity
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == candidate_id,
            )
        ).scalar_one_or_none()
        if membership is None or membership.project_role not in (
            "project_lead",
            "developer",
        ):
            raise DomainError(
                "invalid_task_owner_role",
                "task owner must be an in-project development lead/developer",
                403,
            )
        return identity

    def change_task_ownership(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        mode: str,
        expected_owner_version: int,
        target_owner_id: str | None = None,
        reason: str = "",
        idempotency_key: str | None,
    ) -> dict:
        """项目内有权人类成员自然接手/转接；单事务乐观锁，绝不中断 Worker，
        绝不修改已签发 Mandate 或预算上限（ADR-08 §3.8 / 契约 §4）。"""
        if mode not in ("takeover", "transfer"):
            raise DomainError("validation_error", "invalid ownership mode", 422)
        payload = {
            "task_id": task_id,
            "mode": mode,
            "expected_owner_version": expected_owner_version,
            "target_owner_id": target_owner_id,
            "reason": reason,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as probe_session:
                task_probe = self._require(probe_session, Task, task_id, "task")
                self._require_owner_eligible(
                    probe_session, actor, task_probe.project_id, actor.actor_id
                )
            with self._immediate_write_session() as session:

                def action():
                    task = self._require(session, Task, task_id, "task")
                    if mode == "takeover":
                        new_owner = actor.actor_id
                    else:
                        if not target_owner_id:
                            raise DomainError(
                                "validation_error",
                                "target_owner_id is required for transfer",
                                422,
                            )
                        new_owner = target_owner_id
                    self._require_owner_eligible(
                        session, actor, task.project_id, new_owner
                    )
                    if task.owner_version != expected_owner_version:
                        raise DomainError(
                            "ownership_version_conflict",
                            "owner version changed before this request",
                            409,
                        )
                    previous = task.current_owner_id
                    task.current_owner_id = new_owner
                    task.owner_actor_id = new_owner
                    task.owner_version += 1
                    task.version += 1
                    task.updated_at = now()
                    event_type = (
                        "task.ownership.takeover"
                        if mode == "takeover"
                        else "task.ownership.transfer"
                    )
                    self._task_event(
                        session,
                        task_id=task.id,
                        event_type=event_type,
                        actor_id=actor.actor_id,
                        payload={
                            "previous_owner_id": previous,
                            "current_owner_id": new_owner,
                            "mode": mode,
                            "reason": reason,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action=event_type,
                        object_type="task",
                        object_id=task.id,
                        project_id=task.project_id,
                        payload={
                            "previous_owner_id": previous,
                            "current_owner_id": new_owner,
                        },
                    )
                    queue_row = session.execute(
                        select(UnownedClaimQueue).where(
                            UnownedClaimQueue.task_id == task.id,
                            UnownedClaimQueue.status.in_(
                                ("awaiting_claim", "timed_out_suspended")
                            ),
                        )
                    ).scalars().first()
                    if queue_row is not None:
                        queue_row.status = "claimed"
                        queue_row.claimed_by = new_owner
                        queue_row.claimed_at = now()
                        queue_row.version += 1
                    session.flush()
                    return {
                        "task": _task(task),
                        "previous_owner_id": previous,
                        "current_owner_id": new_owner,
                    }

                return self._idempotent(
                    session, f"task.ownership:{task_id}", idempotency_key, payload, action
                )
        except DomainError as exc:
            self._record_rejection(actor, "task.ownership", "task", task_id, exc.code)
            raise

    def _require_human_project_lead(
        self, session: Session, actor: ActorContext, project_id: str
    ) -> None:
        identity = session.get(AgentIdentity, actor.actor_id)
        if identity is None or identity.kind != "human" or identity.status != "active":
            self._deny(actor, "autonomous_policy.manage", project_id, "human identity required")
        if identity.actor_type == SUPREME:
            return
        membership = session.execute(
            select(ProjectMembership).where(
                ProjectMembership.project_id == project_id,
                ProjectMembership.actor_id == actor.actor_id,
            )
        ).scalar_one_or_none()
        if membership is None or membership.project_role != "project_lead":
            self._deny(
                actor,
                "autonomous_policy.manage",
                project_id,
                "project_lead role required",
            )

    @staticmethod
    def _policy_view(row: ProjectAutonomousPolicy) -> dict:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "status": row.status,
            "allowed_event_sources": list(row.allowed_event_sources_json),
            "allowed_actions": list(row.allowed_actions_json),
            "allowed_tools": list(row.allowed_tools_json),
            "allowed_executors": list(row.allowed_executors_json),
            "allowed_path_prefixes": list(row.allowed_path_prefixes_json),
            "max_difficulty": row.max_difficulty,
            "max_merge_risk": row.max_merge_risk,
            "max_release_risk": row.max_release_risk,
            "max_concurrent_slots": row.max_concurrent_slots,
            "max_calls": row.max_calls,
            "max_total_tokens": row.max_total_tokens,
            "max_cost_micros": row.max_cost_micros,
            "escalation_timeout_seconds": row.escalation_timeout_seconds,
            "approved_by_human_id": row.approved_by_human_id,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "version": row.version,
        }

    _DIFFICULTY_RANK = {"D1": 1, "D2": 2, "D3": 3}
    _MERGE_RANK = {"M0": 0, "M1": 1, "M2": 2, "M3": 3}
    _RELEASE_RANK = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}

    def upsert_project_autonomous_policy(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        allowed_event_sources: list[str],
        allowed_actions: list[str],
        allowed_tools: list[str],
        allowed_executors: list[str],
        allowed_path_prefixes: list[str],
        max_difficulty: str = "D2",
        max_merge_risk: str = "M1",
        max_release_risk: str = "R0",
        max_concurrent_slots: int = 1,
        max_calls: int,
        max_total_tokens: int,
        max_cost_micros: int = 0,
        escalation_timeout_seconds: int = 900,
        status: str = "active",
        idempotency_key: str | None,
    ) -> dict:
        if max_difficulty not in ("D1", "D2"):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "max_difficulty cannot exceed D2",
                403,
            )
        if max_merge_risk not in ("M0", "M1"):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "max_merge_risk cannot exceed M1",
                403,
            )
        if max_release_risk not in ("R0", "R1"):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "max_release_risk cannot exceed R1",
                403,
            )
        if status not in ("active", "disabled"):
            raise DomainError("validation_error", "invalid policy status", 422)
        self._budget_int(max_concurrent_slots, "max_concurrent_slots", minimum=1)
        self._budget_int(max_calls, "max_calls")
        self._budget_int(max_total_tokens, "max_total_tokens")
        self._budget_int(max_cost_micros, "max_cost_micros")
        self._budget_int(escalation_timeout_seconds, "escalation_timeout_seconds", minimum=1)
        payload = {
            "project_id": project_id,
            "allowed_event_sources": list(allowed_event_sources),
            "allowed_actions": list(allowed_actions),
            "allowed_tools": list(allowed_tools),
            "allowed_executors": list(allowed_executors),
            "allowed_path_prefixes": list(allowed_path_prefixes),
            "max_difficulty": max_difficulty,
            "max_merge_risk": max_merge_risk,
            "max_release_risk": max_release_risk,
            "max_concurrent_slots": max_concurrent_slots,
            "max_calls": max_calls,
            "max_total_tokens": max_total_tokens,
            "max_cost_micros": max_cost_micros,
            "escalation_timeout_seconds": escalation_timeout_seconds,
            "status": status,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                self._require(session, Project, project_id, "project")
                self._require_human_project_lead(session, actor, project_id)

                def action():
                    row = session.execute(
                        select(ProjectAutonomousPolicy).where(
                            ProjectAutonomousPolicy.project_id == project_id
                        )
                    ).scalar_one_or_none()
                    ts = now()
                    if row is None:
                        row = ProjectAutonomousPolicy(
                            id=new_id("PAP"),
                            project_id=project_id,
                            status=status,
                            allowed_event_sources_json=list(allowed_event_sources),
                            allowed_actions_json=list(allowed_actions),
                            allowed_tools_json=list(allowed_tools),
                            allowed_executors_json=list(allowed_executors),
                            allowed_path_prefixes_json=list(allowed_path_prefixes),
                            max_difficulty=max_difficulty,
                            max_merge_risk=max_merge_risk,
                            max_release_risk=max_release_risk,
                            max_concurrent_slots=max_concurrent_slots,
                            max_calls=max_calls,
                            max_total_tokens=max_total_tokens,
                            max_cost_micros=max_cost_micros,
                            escalation_timeout_seconds=escalation_timeout_seconds,
                            approved_by_human_id=actor.actor_id,
                            created_at=ts,
                            updated_at=ts,
                            version=1,
                        )
                        session.add(row)
                    else:
                        row.status = status
                        row.allowed_event_sources_json = list(allowed_event_sources)
                        row.allowed_actions_json = list(allowed_actions)
                        row.allowed_tools_json = list(allowed_tools)
                        row.allowed_executors_json = list(allowed_executors)
                        row.allowed_path_prefixes_json = list(allowed_path_prefixes)
                        row.max_difficulty = max_difficulty
                        row.max_merge_risk = max_merge_risk
                        row.max_release_risk = max_release_risk
                        row.max_concurrent_slots = max_concurrent_slots
                        row.max_calls = max_calls
                        row.max_total_tokens = max_total_tokens
                        row.max_cost_micros = max_cost_micros
                        row.escalation_timeout_seconds = escalation_timeout_seconds
                        row.approved_by_human_id = actor.actor_id
                        row.updated_at = ts
                        row.version += 1
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="autonomous_policy.upserted",
                        object_type="project_autonomous_policy",
                        object_id=row.id,
                        project_id=project_id,
                        payload={"status": status, "max_merge_risk": max_merge_risk},
                    )
                    session.flush()
                    return {"policy": self._policy_view(row)}

                return self._idempotent(
                    session, f"autonomous.policy:{project_id}", idempotency_key, payload, action
                )
        except DomainError:
            raise

    def create_autonomous_task(
        self,
        actor: ActorContext,
        project_id: str,
        *,
        event_source: str,
        origin_ref: str,
        title: str,
        goal: str,
        priority_band: str = "background",
        difficulty: str = "D1",
        target_profile_id: str,
        requested_actions: list[str],
        requested_tools: list[str],
        requested_executors: list[str],
        requested_path_prefixes: list[str],
        requested_budget: dict,
        acceptance_criteria: list[str],
        constraints: list[str],
        initiator_id: str | None = None,
        requested_merge_risk: str | None = None,
        requested_release_risk: str | None = None,
        pool_id: str | None = None,
        idempotency_key: str | None,
    ) -> dict:
        """基于已授权环境事件创建 initiator_id=None/current_owner_id=None 的无主
        任务及受 ProjectAutonomousPolicy 封顶的 Task Mandate 与预算信封。"""
        if actor.actor_type not in {SUPREME, DEVELOPER, AGENT}:
            raise DomainError(
                "forbidden", "actor is not permitted to create autonomous task", 403
            )
        if initiator_id is not None and str(initiator_id).strip():
            raise DomainError(
                "forged_human_initiator_rejected",
                "agent_event task must not carry a human initiator",
                422,
            )
        payload = {
            "project_id": project_id,
            "event_source": event_source,
            "origin_ref": origin_ref,
            "title": title,
            "goal": goal,
            "difficulty": difficulty,
            "target_profile_id": target_profile_id,
            "requested_actions": list(requested_actions),
            "requested_tools": list(requested_tools),
            "requested_executors": list(requested_executors),
            "requested_path_prefixes": list(requested_path_prefixes),
            "requested_budget": dict(requested_budget),
            "requested_merge_risk": requested_merge_risk,
            "requested_release_risk": requested_release_risk,
            "initiator_id": initiator_id,
            "pool_id": pool_id,
            "actor_id": actor.actor_id,
        }
        try:
            with self.database.session() as session, session.begin():
                if idempotency_key:
                    existing = session.execute(
                        select(IdempotencyKey).where(
                            IdempotencyKey.scope == f"autonomous.task:{project_id}",
                            IdempotencyKey.key == idempotency_key,
                        )
                    ).scalar_one_or_none()
                    if existing is not None:
                        return json.loads(existing.response_json)
                result = self._create_autonomous_task_in_tx(
                    session,
                    actor,
                    project_id=project_id,
                    event_source=event_source,
                    origin_ref=origin_ref,
                    title=title,
                    goal=goal,
                    priority_band=priority_band,
                    difficulty=difficulty,
                    target_profile_id=target_profile_id,
                    requested_actions=list(requested_actions),
                    requested_tools=list(requested_tools),
                    requested_executors=list(requested_executors),
                    requested_path_prefixes=list(requested_path_prefixes),
                    requested_budget=dict(requested_budget),
                    acceptance_criteria=list(acceptance_criteria),
                    constraints=list(constraints),
                    initiator_id=initiator_id,
                    requested_merge_risk=requested_merge_risk,
                    requested_release_risk=requested_release_risk,
                    pool_id=pool_id,
                )
                if idempotency_key:
                    session.add(
                        IdempotencyKey(
                            scope=f"autonomous.task:{project_id}",
                            key=idempotency_key,
                            request_hash=payload_hash(payload),
                            response_status=200,
                            response_json=json.dumps(result, ensure_ascii=False),
                            created_at=now(),
                        )
                    )
                return result
        except DomainError:
            raise


    def _create_autonomous_task_in_tx(
        self,
        session: Session,
        actor: ActorContext,
        *,
        project_id: str,
        event_source: str,
        origin_ref: str,
        title: str,
        goal: str,
        priority_band: str,
        difficulty: str,
        target_profile_id: str,
        requested_actions: list[str],
        requested_tools: list[str],
        requested_executors: list[str],
        requested_path_prefixes: list[str],
        requested_budget: dict,
        acceptance_criteria: list[str],
        constraints: list[str],
        initiator_id: str | None,
        requested_merge_risk: str | None,
        requested_release_risk: str | None,
        pool_id: str | None,
        enforce_source_whitelist: bool = True,
    ) -> dict:
        """基于已授权事件创建无主任务、受策略封顶的 Mandate 与预算信封。

        调用方必须已开启写事务；本函数不 ``begin()``，也不做幂等回放，
        由外层公开入口在自身事务内调用。
        """
        policy = session.execute(
            select(ProjectAutonomousPolicy).where(
                ProjectAutonomousPolicy.project_id == project_id
            )
        ).scalar_one_or_none()
        if policy is None or policy.status != "active":
            raise DomainError(
                "autonomous_policy_missing_or_disabled",
                "project autonomous policy is missing or disabled",
                403,
            )
        if enforce_source_whitelist and event_source not in list(
                policy.allowed_event_sources_json):
            raise DomainError(
                "unauthorized_autonomous_event_source",
                "event source is not whitelisted by policy",
                403,
            )
        if difficulty not in self._DIFFICULTY_RANK or (
            self._DIFFICULTY_RANK[difficulty]
            > self._DIFFICULTY_RANK[policy.max_difficulty]
        ):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested difficulty exceeds policy ceiling",
                403,
            )
        merge_req = requested_merge_risk or policy.max_merge_risk
        release_req = requested_release_risk or policy.max_release_risk
        if (
            merge_req not in self._MERGE_RANK
            or self._MERGE_RANK[merge_req] > self._MERGE_RANK[policy.max_merge_risk]
        ):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested merge risk exceeds policy ceiling",
                403,
            )
        if (
            release_req not in self._RELEASE_RANK
            or self._RELEASE_RANK[release_req]
            > self._RELEASE_RANK[policy.max_release_risk]
        ):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested release risk exceeds policy ceiling",
                403,
            )
        if not set(requested_actions) <= set(policy.allowed_actions_json):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested actions exceed policy ceiling",
                403,
            )
        if not set(requested_tools) <= set(policy.allowed_tools_json):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested tools exceed policy ceiling",
                403,
            )
        if not set(requested_executors) <= set(policy.allowed_executors_json):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested executors exceed policy ceiling",
                403,
            )
        allowed_prefixes = list(policy.allowed_path_prefixes_json)
        for prefix in requested_path_prefixes:
            if not any(
                (prefix == ap or prefix.startswith(ap))
                if ap.endswith("/")
                else (prefix == ap or prefix.startswith(ap + "/"))
                for ap in allowed_prefixes
            ):
                raise DomainError(
                    "autonomous_policy_ceiling_exceeded",
                    "requested path prefix exceeds policy ceiling",
                    403,
                )
        budget = self._validate_budget_envelope(requested_budget)
        if (
            budget["max_concurrent_slots"] > policy.max_concurrent_slots
            or budget["max_calls"] > policy.max_calls
            or budget["max_total_tokens"] > policy.max_total_tokens
            or budget["max_cost_micros"] > policy.max_cost_micros
        ):
            raise DomainError(
                "autonomous_policy_ceiling_exceeded",
                "requested budget exceeds policy ceiling",
                403,
            )
        if pool_id is None:
            pool = session.execute(
                select(BudgetPool)
                .where(
                    BudgetPool.project_id == project_id,
                    BudgetPool.status == "active",
                )
                .order_by(BudgetPool.created_at)
            ).scalars().first()
        else:
            pool = self._require(session, BudgetPool, pool_id, "budget pool")
            if pool.project_id != project_id:
                raise DomainError(
                    "validation_error", "budget pool belongs to another project", 422
                )
        if pool is None or pool.status != "active":
            raise DomainError(
                "budget_pool_not_active", "no active budget pool available", 409
            )
        profile = self._require(
            session, AgentProfile, target_profile_id, "agent profile"
        )
        if profile.project_id != project_id:
            raise DomainError(
                "cross_project_mandate_denied",
                "profile belongs to another project",
                403,
            )
        ts = now()
        task = Task(
            id=new_id("TASK"),
            project_id=project_id,
            title=title,
            goal=goal,
            priority=PRIORITY_BAND_TO_LEGACY.get(priority_band, "P2"),
            difficulty=difficulty,
            priority_band=priority_band,
            target_merge_risk=policy.max_merge_risk,
            target_release_risk=policy.max_release_risk,
            lifecycle_status="draft",
            execution_status="pending",
            test_status="pending",
            merge_status="not_applicable",
            build_status="not_applicable",
            release_status="not_applicable",
            acceptance_status="pending",
            created_by=actor.actor_id,
            owner_actor_id=None,
            initiator_id=None,
            current_owner_id=None,
            origin_type="agent_event",
            origin_ref=origin_ref,
            owner_version=1,
            current_revision_id=None,
            current_revision_no=0,
            version=1,
            created_at=ts,
            updated_at=ts,
        )
        session.add(task)
        session.flush()
        revision = TaskRevision(
            id=new_id("REV"),
            task_id=task.id,
            revision_no=1,
            title=title,
            goal=goal,
            constraints=constraints,
            acceptance_criteria=acceptance_criteria,
            created_by=actor.actor_id,
            created_at=ts,
            content_hash=content_hash(
                {
                    "title": title,
                    "goal": goal,
                    "constraints": constraints,
                    "acceptance_criteria": acceptance_criteria,
                    "difficulty": difficulty,
                }
            ),
        )
        session.add(revision)
        session.flush()
        task.current_revision_id = revision.id
        task.current_revision_no = 1
        mandate_id = new_id("MND")
        mandate = TaskMandate(
            id=mandate_id,
            project_id=project_id,
            task_id=task.id,
            revision_id=revision.id,
            parent_mandate_id=None,
            root_mandate_id=mandate_id,
            granted_by_actor_id=actor.actor_id,
            human_grantor_id=policy.approved_by_human_id,
            target_profile_id=target_profile_id,
            allowed_actions=list(requested_actions),
            allowed_tools=list(requested_tools),
            allowed_executors=list(requested_executors),
            allowed_path_prefixes=list(requested_path_prefixes),
            max_merge_risk=policy.max_merge_risk,
            max_release_risk=policy.max_release_risk,
            budget_envelope=budget,
            status="active",
            mandate_version=1,
            created_at=ts,
            updated_at=ts,
        )
        session.add(mandate)
        session.flush()
        envelope_id = new_id("ENV")
        envelope = TaskBudgetEnvelope(
            id=envelope_id,
            project_id=project_id,
            pool_id=pool.id,
            task_id=task.id,
            mandate_id=mandate.id,
            parent_envelope_id=None,
            root_envelope_id=envelope_id,
            max_concurrent_slots=budget["max_concurrent_slots"],
            max_calls=budget["max_calls"],
            max_total_tokens=budget["max_total_tokens"],
            max_cost_micros=budget["max_cost_micros"],
            active_slots_held=0,
            reserved_calls=0,
            settled_calls=0,
            conservative_held_calls=0,
            reserved_tokens=0,
            settled_tokens=0,
            conservative_held_tokens=0,
            reserved_cost_micros=0,
            settled_cost_micros=0,
            conservative_held_cost_micros=0,
            version=1,
            created_at=ts,
            updated_at=ts,
        )
        session.add(envelope)
        session.flush()
        self._task_event(
            session,
            task_id=task.id,
            event_type="task.autonomous.created",
            actor_id=actor.actor_id,
            payload={
                "revision_id": revision.id,
                "mandate_id": mandate.id,
                "event_source": event_source,
            },
        )
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="task.autonomous.created",
            object_type="task",
            object_id=task.id,
            project_id=project_id,
            payload={"mandate_id": mandate.id, "event_source": event_source},
        )
        session.flush()
        result = {
            "task": _task(task),
            "revision": _revision(revision),
            "mandate": _mandate(mandate),
            "envelope": self._budget_envelope_view(envelope),
        }
        return result

    def escalate_unowned_task(
        self,
        actor: ActorContext,
        task_id: str,
        *,
        escalation_reason: str,
        summary: str,
        idempotency_key: str | None,
    ) -> dict:
        if escalation_reason not in (
            "task_blocked",
            "budget_warning",
            "human_decision_required",
            "policy_ceiling_hit",
        ):
            raise DomainError("validation_error", "invalid escalation_reason", 422)
        payload = {
            "task_id": task_id,
            "escalation_reason": escalation_reason,
            "summary": summary,
            "actor_id": actor.actor_id,
        }
        with self.database.session() as session, session.begin():
            task_probe = self._require(session, Task, task_id, "task")
            self._authorize(session, actor, "task.read", task_probe.project_id)

            def action():
                return self._escalate_unowned_task_in_tx(
                    session,
                    actor,
                    task_id,
                    escalation_reason=escalation_reason,
                    summary=summary,
                    idempotency_key=idempotency_key,
                )

            return self._idempotent(
                session, f"unowned.escalate:{task_id}", idempotency_key, payload, action
            )


    def _escalate_unowned_task_in_tx(
        self,
        session: Session,
        actor: ActorContext,
        task_id: str,
        *,
        escalation_reason: str,
        summary: str,
        idempotency_key: str | None,
    ) -> dict:
        """事务内写群聊告警与无主待认领队列；调用方不得再次开启事务。"""
        task = self._require(session, Task, task_id, "task")
        if task.current_owner_id is not None:
            raise DomainError(
                "task_not_unowned", "task already has an owner", 409
            )
        if not task.current_revision_id:
            raise DomainError(
                "validation_error", "task has no current revision", 422
            )
        policy = session.execute(
            select(ProjectAutonomousPolicy).where(
                ProjectAutonomousPolicy.project_id == task.project_id
            )
        ).scalar_one_or_none()
        timeout_seconds = (
            policy.escalation_timeout_seconds if policy is not None else 900
        )
        ts = now()
        report_sha256 = content_hash(
            {
                "task_id": task.id,
                "escalation_reason": escalation_reason,
                "summary": summary,
            }
        )
        report = CabinetReport(
            id=new_id("CBR"),
            project_id=task.project_id,
            task_id=task.id,
            revision_id=task.current_revision_id,
            revision_no=task.current_revision_no,
            report_type="blocked",
            target_channel="group_chat",
            summary=summary,
            related_object_refs=[task.id],
            reported_by=actor.actor_id,
            report_sha256=report_sha256,
            idempotency_key=idempotency_key or "",
            created_at=ts,
        )
        session.add(report)
        session.flush()
        timeout_at = (
            datetime.fromisoformat(ts) + timedelta(seconds=timeout_seconds)
        ).isoformat()
        claim = UnownedClaimQueue(
            id=new_id("UCQ"),
            project_id=task.project_id,
            task_id=task.id,
            revision_id=task.current_revision_id,
            escalation_reason=escalation_reason,
            cabinet_report_id=report.id,
            status="awaiting_claim",
            escalated_at=ts,
            timeout_at=timeout_at,
            resource_settlement_json={},
            version=1,
        )
        session.add(claim)
        session.flush()
        self._task_event(
            session,
            task_id=task.id,
            event_type="task.unowned.escalated",
            actor_id=actor.actor_id,
            payload={
                "claim_entry_id": claim.id,
                "escalation_reason": escalation_reason,
            },
        )
        self._audit(
            session,
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action="task.unowned.escalated",
            object_type="unowned_claim_queue",
            object_id=claim.id,
            project_id=task.project_id,
            payload={"escalation_reason": escalation_reason},
        )
        session.flush()
        return {
            "cabinet_report": {
                "id": report.id,
                "report_type": report.report_type,
                "target_channel": report.target_channel,
                "summary": report.summary,
                "report_sha256": report.report_sha256,
            },
            "claim_entry": {
                "id": claim.id,
                "task_id": claim.task_id,
                "status": claim.status,
                "escalated_at": claim.escalated_at,
                "timeout_at": claim.timeout_at,
            },
        }


    def suspend_timed_out_unowned_task(
        self,
        actor: ActorContext,
        claim_entry_id: str,
        *,
        process_terminated_verified: bool,
        now_override: str | None = None,
        idempotency_key: str | None,
        verify_per_reservation: bool = False,
    ) -> dict:
        payload = {
            "claim_entry_id": claim_entry_id,
            "process_terminated_verified": bool(process_terminated_verified),
            "now_override": now_override,
            "actor_id": actor.actor_id,
        }
        if verify_per_reservation:
            payload["verify_per_reservation"] = True
        try:
            with self._immediate_write_session() as session:
                claim_probe = self._require(
                    session, UnownedClaimQueue, claim_entry_id, "unowned claim entry"
                )
                self._authorize(session, actor, "task.update", claim_probe.project_id)

                def action():
                    claim = self._require(
                        session, UnownedClaimQueue, claim_entry_id, "unowned claim entry"
                    )
                    if claim.status != "awaiting_claim":
                        raise DomainError(
                            "invalid_claim_status",
                            "claim entry is not awaiting claim",
                            409,
                        )
                    current = (
                        datetime.fromisoformat(now_override)
                        if now_override
                        else datetime.fromisoformat(now())
                    )
                    timeout_at = datetime.fromisoformat(claim.timeout_at)
                    if current < timeout_at:
                        raise DomainError(
                            "claim_timeout_not_reached",
                            "claim timeout has not been reached",
                            409,
                        )
                    task = self._require(session, Task, claim.task_id, "task")
                    if task.current_owner_id is not None:
                        raise DomainError(
                            "task_already_owned", "task already has an owner", 409
                        )
                    ts = now()
                    previous = task.lifecycle_status
                    self._revoke_active_leases(
                        session, task_id=task.id, reason="unowned_escalation_timeout"
                    )
                    self._cancel_queued_for_task(
                        session,
                        task,
                        reason="unowned_escalation_timeout",
                        actor_id=actor.actor_id,
                    )
                    task.lifecycle_status = "paused"
                    task.paused_from_status = previous
                    task.pause_reason = "unowned_escalation_timeout"
                    task.version += 1
                    task.updated_at = ts
                    active_instances = session.execute(
                        select(AgentInstance).where(
                            AgentInstance.bound_task_id == task.id,
                            AgentInstance.lifecycle_status.notin_(
                                AGENT_INSTANCE_TERMINAL_STATUSES
                            ),
                        )
                    ).scalars().all()
                    for inst in active_instances:
                        if inst.lifecycle_status != "paused":
                            inst.lifecycle_status = "paused"
                            inst.stop_reason = "unowned_escalation_timeout"
                            inst.updated_at = ts
                            inst.version += 1
                    reservations = session.execute(
                        select(BudgetReservation).where(
                            BudgetReservation.task_id == task.id,
                            BudgetReservation.status == "reserved",
                        )
                    ).scalars().all()
                    released_ids: list[str] = []
                    held_ids: list[str] = []
                    third_class_verified: list[bool] = []
                    settled_ids: list[str] = []
                    released_tokens = 0
                    held_tokens = 0
                    settled_tokens = 0
                    freed_slots = 0
                    for res in reservations:
                        pool = self._require(
                            session, BudgetPool, res.pool_id, "budget pool"
                        )
                        envelope = self._require(
                            session, TaskBudgetEnvelope, res.envelope_id, "task budget envelope"
                        )
                        chain = self._lock_budget_chain(session, pool, envelope)
                        if res.dispatch_committed == 0:
                            pool.active_slots_held -= res.reserved_slots
                            pool.reserved_calls -= res.reserved_calls
                            pool.reserved_tokens -= res.reserved_tokens
                            pool.reserved_cost_micros -= res.reserved_cost_micros
                            for env_row in chain:
                                env_row.active_slots_held -= res.reserved_slots
                                env_row.reserved_calls -= res.reserved_calls
                                env_row.reserved_tokens -= res.reserved_tokens
                                env_row.reserved_cost_micros -= res.reserved_cost_micros
                                env_row.version += 1
                                env_row.updated_at = ts
                            res.status = "released"
                            res.active_slot_held = 0
                            res.usage_kind = "unknown"
                            released_ids.append(res.id)
                            released_tokens += res.reserved_tokens
                            freed_slots += res.reserved_slots
                        else:
                            pool.reserved_calls -= res.reserved_calls
                            pool.reserved_tokens -= res.reserved_tokens
                            pool.reserved_cost_micros -= res.reserved_cost_micros
                            if res.usage_kind == "actual":
                                if (
                                    res.actual_calls > res.reserved_calls
                                    or res.actual_tokens > res.reserved_tokens
                                    or res.actual_cost_micros
                                    > res.reserved_cost_micros
                                ):
                                    res.overrun_recorded = 1
                                pool.active_slots_held -= res.reserved_slots
                                pool.settled_calls += res.actual_calls
                                pool.settled_tokens += res.actual_tokens
                                pool.settled_cost_micros += res.actual_cost_micros
                                for env_row in chain:
                                    env_row.active_slots_held -= res.reserved_slots
                                    env_row.reserved_calls -= res.reserved_calls
                                    env_row.reserved_tokens -= res.reserved_tokens
                                    env_row.reserved_cost_micros -= res.reserved_cost_micros
                                    env_row.settled_calls += res.actual_calls
                                    env_row.settled_tokens += res.actual_tokens
                                    env_row.settled_cost_micros += res.actual_cost_micros
                                    env_row.version += 1
                                    env_row.updated_at = ts
                                res.status = "settled"
                                res.active_slot_held = 0
                                res.settled_at = ts
                                settled_ids.append(res.id)
                                settled_tokens += res.actual_tokens
                                freed_slots += res.reserved_slots
                            else:
                                res_verified = False
                                if process_terminated_verified:
                                    res_verified = True
                                elif verify_per_reservation:
                                    latest_stmt = select(
                                        SideEffectCheck.verdict
                                    ).where(
                                        SideEffectCheck.project_id
                                        == task.project_id,
                                        SideEffectCheck.task_id == task.id,
                                        SideEffectCheck.check_kind
                                        == "process_terminated",
                                    )
                                    if res.agent_instance_id:
                                        latest_stmt = latest_stmt.where(
                                            SideEffectCheck.agent_instance_id
                                            == res.agent_instance_id)
                                    latest_verdict = session.execute(
                                        latest_stmt.order_by(
                                            SideEffectCheck.checked_at.desc(),
                                            SideEffectCheck.check_id.desc(),
                                        ).limit(1)
                                    ).scalars().first()
                                    res_verified = latest_verdict in (
                                        "safe_to_retry", "already_applied")
                                third_class_verified.append(res_verified)
                                pool.conservative_held_calls += res.reserved_calls
                                pool.conservative_held_tokens += res.reserved_tokens
                                pool.conservative_held_cost_micros += res.reserved_cost_micros
                                if res_verified:
                                    pool.active_slots_held -= res.reserved_slots
                                for env_row in chain:
                                    env_row.reserved_calls -= res.reserved_calls
                                    env_row.reserved_tokens -= res.reserved_tokens
                                    env_row.reserved_cost_micros -= res.reserved_cost_micros
                                    env_row.conservative_held_calls += res.reserved_calls
                                    env_row.conservative_held_tokens += res.reserved_tokens
                                    env_row.conservative_held_cost_micros += res.reserved_cost_micros
                                    if res_verified:
                                        env_row.active_slots_held -= res.reserved_slots
                                    env_row.version += 1
                                    env_row.updated_at = ts
                                res.held_calls = res.reserved_calls
                                res.held_tokens = res.reserved_tokens
                                res.held_cost_micros = res.reserved_cost_micros
                                res.status = "conservative_held"
                                if res_verified:
                                    res.active_slot_held = 0
                                    freed_slots += res.reserved_slots
                                res.usage_kind = "unknown"
                                held_ids.append(res.id)
                                held_tokens += res.reserved_tokens
                        pool.version += 1
                        pool.updated_at = ts
                        res.version += 1
                        res.updated_at = ts
                    settlement_verified = (
                        all(third_class_verified)
                        if held_ids
                        else bool(process_terminated_verified)
                    )
                    settlement = {
                        "released_reservation_ids": released_ids,
                        "released_tokens": released_tokens,
                        "settled_reservation_ids": settled_ids,
                        "settled_tokens": settled_tokens,
                        "conservative_held_reservation_ids": held_ids,
                        "conservative_held_tokens": held_tokens,
                        "freed_slots": freed_slots,
                        "process_terminated_verified": settlement_verified,
                    }
                    claim.status = "timed_out_suspended"
                    claim.suspended_at = ts
                    claim.resource_settlement_json = settlement
                    claim.version += 1
                    self._task_event(
                        session,
                        task_id=task.id,
                        event_type="task.unowned.suspended",
                        actor_id=actor.actor_id,
                        payload={
                            "claim_entry_id": claim.id,
                            "resource_settlement": settlement,
                        },
                    )
                    self._audit(
                        session,
                        actor_type=actor.actor_type,
                        actor_id=actor.actor_id,
                        action="task.unowned.suspended",
                        object_type="unowned_claim_queue",
                        object_id=claim.id,
                        project_id=task.project_id,
                        payload={"resource_settlement": settlement},
                    )
                    session.flush()
                    return {
                        "claim_entry": {
                            "id": claim.id,
                            "status": claim.status,
                            "suspended_at": claim.suspended_at,
                            "resource_settlement": settlement,
                        },
                        "task": _task(task),
                    }

                return self._idempotent(
                    session,
                    f"unowned.suspend:{claim_entry_id}",
                    idempotency_key,
                    payload,
                    action,
                )
        except DomainError as exc:
            self._record_rejection(
                actor,
                "unowned.suspend",
                "unowned_claim_queue",
                claim_entry_id,
                exc.code,
            )
            raise

    def health(self) -> dict:
        state = self.database.schema_state()
        return {
            "status": "ok",
            "database": "ok",
            "service": "control-plane",
            **state,
        }
