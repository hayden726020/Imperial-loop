"""P6-S4（P6-SKILL-TOOL）严格 TDD：礼部 Skill S1–S3 与理藩院 Tools/MCP。

覆盖冻结契约 §6.3：
- `P6-SKILL-POS-01`：S1 自动校验通过 approve+activate；S2 隔离验证后人工发布；
  S3 高风险由 supreme_governor 授权；Skill 不扩大工具权限。
- `P6-SKILL-NEG-01..02`：S2 未验证拒发布、S3 非最高管理员拒绝；未激活/篡改哈希
  Skill 被解析拒绝；凭据混入内容 422 零写入。
- `P6-TOOL-POS-01`：注册 MCP → SUPREME 审批 → 有效 Mandate 授权 → 执行点令牌调用。
- `P6-TOOL-NEG-01..03`：未注册/未审批、无授权/过期/撤销 Mandate、伪造令牌/越 scope。

另覆盖派单点名的 CAS、幂等冲突、跨项目 404、撤工具联撤 grant、只读零审计与
HTTP 路由；服务层直调同一入口。HTTP 仅在沙箱禁止 loopback socketpair
（WinError 10051）时 skip，业务断言不依赖网络。
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from control_plane import schemas
from control_plane.adapters.boundaries import (
    AuthorizedToolCall,
    build_default_adapter_registry,
)
from control_plane.db import Database
from control_plane.knowledge import _content_hash
from control_plane.service import ActorContext, DomainError, LedgerService

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"

EVID = "5" * 64
FUTURE = "2027-01-01T00:00:00+00:00"
PAST = "2026-12-01T00:00:00+00:00"
BUDGET = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 0,
}


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-skill-tool-", ignore_cleanup_errors=True
    ) as directory:
        url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        database = Database(url)
        database.migrate(migrations_dir=MIGRATIONS)
        service = LedgerService(database, offline_seconds=15, lease_ttl_seconds=60)
        service.bind_runtime(adapters=build_default_adapter_registry(service))
        try:
            yield database, service, url
        finally:
            database.dispose()


def _db_path(db_url):
    return Path(db_url.removeprefix("sqlite:///"))


def _count(db_url, table):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _scalar(db_url, statement, params=()):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        row = connection.execute(statement, params).fetchone()
        return row[0] if row else None


def _sql(db_url, statement, params=()):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        connection.execute(statement, params)
        connection.commit()


def _ctx(actor):
    return ActorContext(actor["id"], actor["actor_type"], actor["name"])


def setup_team(service):
    governor, governor_token = service.bootstrap_actor("Governor")
    governor_ctx = _ctx(governor)

    def create(name, actor_type):
        result = service.create_actor(governor_ctx, name=name, actor_type=actor_type)
        return result["actor"], result["token"]

    developer, developer_token = create("Developer", "developer")
    tester, tester_token = create("Tester", "tester")
    agent, agent_token = create("Agent", "agent_service")
    worker, worker_token = create("Worker", "worker_service")
    project = service.create_project(
        governor_ctx, name="P0 Project", description="", idempotency_key="project"
    )["project"]
    for actor in (developer, tester, agent, worker):
        service.add_member(
            governor_ctx,
            project["id"],
            actor_id=actor["id"],
            project_role=actor["actor_type"],
            idempotency_key=f"member-{actor['id']}",
        )
    other = service.create_project(
        governor_ctx, name="Other Project", description="", idempotency_key="other"
    )["project"]
    return {
        "governor": governor_ctx,
        "governor_row": governor,
        "governor_token": governor_token,
        "developer": _ctx(developer),
        "developer_row": developer,
        "developer_token": developer_token,
        "tester": _ctx(tester),
        "tester_row": tester,
        "tester_token": tester_token,
        "agent": _ctx(agent),
        "agent_row": agent,
        "agent_token": agent_token,
        "worker": _ctx(worker),
        "worker_row": worker,
        "worker_token": worker_token,
        "project": project,
        "other_project": other,
    }


def skill_payload(key, risk_level="low", instruction=None):
    return {
        "skill_key": f"sk-{key}",
        "name": f"Skill {key}",
        "summary": "skill summary",
        "instruction": instruction or f"instruction for {key}",
        "risk_level": risk_level,
    }


def create_skill(service, team, key, risk_level="low", instruction=None):
    return service.create_skill(
        team["agent"],
        team["project"]["id"],
        payload=skill_payload(key, risk_level, instruction),
        idempotency_key=f"{key}-skill",
    )["skill"]


def submit_skill(service, team, skill, key):
    return service.submit_skill(
        team["agent"],
        team["project"]["id"],
        skill["skill_id"],
        payload={"outcome": "submit", "expected_version": skill["version"]},
        idempotency_key=f"{key}-submit",
    )["skill"]


def review_skill(service, team, skill, key, outcome, actor=None, reason=""):
    return service.review_skill(
        actor or team["governor"],
        team["project"]["id"],
        skill["skill_id"],
        payload={
            "outcome": outcome,
            "reason": reason,
            "expected_version": skill["version"],
        },
        idempotency_key=f"{key}-review-{outcome}",
    )["skill"]


def security_review(
    service,
    team,
    skill,
    key,
    level,
    verdict="passed",
    actor=None,
    findings=None,
    evidence_ref="evidence/security-review",
    evidence_sha256=EVID,
):
    return service.submit_skill_security_review(
        actor or team["tester"],
        team["project"]["id"],
        skill["skill_id"],
        payload={
            "review_level": level,
            "verdict": verdict,
            "skill_version_no": skill["current_version_no"],
            "findings": findings if findings is not None else [],
            "evidence_ref": evidence_ref,
            "evidence_sha256": evidence_sha256,
        },
        idempotency_key=f"{key}-security-{level}",
    )


def make_execution_context(service, team, tool_key="echo", action="tool.invoke", tag=None):
    suffix = tag or tool_key
    project = team["project"]["id"]
    task = service.create_task(
        team["developer"],
        project_id=project,
        title="Tool task",
        goal="invoke registered tool",
        priority="P2",
        difficulty="D2",
        acceptance_criteria=["invoke"],
        constraints=[],
        target_merge_risk="M1",
        target_release_risk="R0",
        idempotency_key=f"task-{suffix}",
    )["task"]
    worker_row = service.create_worker(
        team["worker"],
        name=f"tool-worker-{suffix}",
        capabilities=["tools"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 10240,
            "slots": 1,
        },
        owner_actor_id=team["worker"].actor_id,
        idempotency_key=f"tool-worker-{suffix}",
    )["worker"]
    instance = service.register_worker_instance(
        team["worker"],
        worker_row["id"],
        boot_id=f"tool-boot-{suffix}",
        capabilities=["tools"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192},
        idempotency_key=f"tool-instance-{suffix}",
    )["instance"]
    service.heartbeat_instance(
        team["worker"],
        instance["instance_id"],
        status="online",
        metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
        idempotency_key=f"tool-beat-{suffix}",
    )
    profile = service.create_agent_profile(
        team["developer"],
        project,
        profile_key=f"tool-profile-{suffix}",
        display_name="Tool Profile",
        role_kind="coder",
        allowed_actions=[action],
        allowed_tools=[tool_key],
        allowed_executors=["local_deterministic"],
        allowed_path_prefixes=[],
        idempotency_key=f"tool-profile-{suffix}",
    )["profile"]
    mandate = service.issue_task_mandate(
        team["developer"],
        task["id"],
        revision_id=task["current_revision_id"],
        allowed_actions=[action],
        allowed_tools=[tool_key],
        allowed_executors=["local_deterministic"],
        allowed_path_prefixes=[],
        budget_envelope=BUDGET,
        idempotency_key=f"tool-mandate-{suffix}",
    )["mandate"]
    agent_instance = service.spawn_agent_instance(
        team["developer"],
        project,
        profile_id=profile["id"],
        node_id=worker_row["id"],
        daemon_instance_id=instance["instance_id"],
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key=f"tool-agent-{suffix}",
    )["agent_instance"]
    session = service.open_agent_session(
        team["worker"],
        agent_instance["id"],
        executor_kind="local_deterministic",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key=f"tool-session-{suffix}",
    )["session"]
    return {
        "task": task,
        "mandate": mandate,
        "agent_instance": agent_instance,
        "session": session,
    }


def tool_payload(key, *, tool_key="echo", tool_kind="mcp", scopes=None):
    return {
        "tool_key": tool_key,
        "display_name": f"Tool {key}",
        "tool_kind": tool_kind,
        "provider": "local-deterministic",
        "risk_level": "low",
        "credential_ref": f"vault://tools/{key}",
        "scopes": scopes or ["echo"],
    }


def register_tool(service, team, key, *, tool_key="echo", payload=None):
    return service.register_tool(
        team["developer"],
        team["project"]["id"],
        payload=payload or tool_payload(key, tool_key=tool_key),
        idempotency_key=f"{key}-register",
    )["tool"]


def approve_tool(service, team, tool, key):
    return service.approve_tool(
        team["governor"],
        team["project"]["id"],
        tool["tool_id"],
        payload={"expected_version": tool["version"], "reason": ""},
        idempotency_key=f"{key}-approve",
    )["tool"]


def grant_tool(service, team, context, tool, key, *, tool_key="echo", scope=None):
    return service.grant_tool_authorization(
        team["developer"],
        context["task"]["id"],
        payload={
            "tool_id": tool["tool_id"],
            "mandate_id": context["mandate"]["id"],
            "agent_instance_id": context["agent_instance"]["id"],
            "session_id": context["session"]["id"],
            "action": "tool.invoke",
            "scope": scope if scope is not None else {"allowed_argument_keys": ["message"]},
            "expires_at": FUTURE,
        },
        idempotency_key=f"{key}-grant",
    )["authorization"]


def invoke(service, team, context, tool_key="echo", arguments=None, key="invoke", actor=None):
    return service.invoke_registered_tool(
        actor or team["agent"],
        context["task"]["id"],
        tool_key=tool_key,
        action="tool.invoke",
        arguments=arguments if arguments is not None else {"message": "hello"},
        idempotency_key=key,
    )


def audit_count(db_url):
    return _count(db_url, "audit_events")


# ---------------------------------------------------------------------------
# P6-SKILL-POS-01：S1 自动、S2 隔离验证后发布、S3 最高管理员授权
# ---------------------------------------------------------------------------


def test_p6_skill_pos_01_s1_auto_s2_isolated_s3_governor(env):
    _database, service, db_url = env
    team = setup_team(service)

    low = create_skill(service, team, "s1", "low")
    low = submit_skill(service, team, low, "s1")
    s1 = security_review(service, team, low, "s1", "S1")
    assert s1["review"]["verdict"] == "passed"
    assert s1["review"]["review_level"] == "S1"
    assert s1["skill"]["status"] == "active"

    medium = create_skill(service, team, "s2", "medium")
    medium = submit_skill(service, team, medium, "s2")
    security_review(service, team, medium, "s2", "S2")
    medium = review_skill(service, team, medium, "s2", "approve")
    assert medium["status"] == "approved"
    medium = review_skill(service, team, medium, "s2-activate", "activate")
    assert medium["status"] == "active"

    high = create_skill(service, team, "s3", "high")
    high = submit_skill(service, team, high, "s3")
    security_review(
        service, team, high, "s3", "S3", actor=team["governor"],
    )
    high = review_skill(service, team, high, "s3-approve", "approve")
    high = review_skill(service, team, high, "s3-activate", "activate")
    assert high["status"] == "active"

    assert _count(db_url, "skill_security_reviews") == 3
    assert _count(db_url, "tool_registry_entries") == 0
    assert _count(db_url, "tool_authorization_grants") == 0

    listed = service.list_skill_security_reviews(
        team["tester"], team["project"]["id"], low["skill_id"], limit=50, offset=0
    )
    assert len(listed["items"]) == 1
    assert listed["items"][0]["review_level"] == "S1"


def test_skill_failed_rework_requires_new_version(env):
    _database, service, db_url = env
    team = setup_team(service)
    medium = create_skill(service, team, "rework", "medium")
    medium = submit_skill(service, team, medium, "rework")

    failed = security_review(
        service,
        team,
        medium,
        "rework",
        "S2",
        verdict="failed",
        findings=[{"reason": "isolation validation failed"}],
    )
    assert failed["skill"]["status"] == "rejected"
    assert failed["review"]["verdict"] == "failed"

    with pytest.raises(DomainError) as duplicate:
        service.submit_skill_security_review(
            team["tester"],
            team["project"]["id"],
            medium["skill_id"],
            payload={
                "review_level": "S2",
                "verdict": "passed",
                "skill_version_no": medium["current_version_no"],
                "findings": [],
                "evidence_ref": "evidence/retry",
                "evidence_sha256": EVID,
            },
            idempotency_key="rework-security-retry",
        )
    assert duplicate.value.code == "skill_security_review_failed"
    assert duplicate.value.status_code == 409

    version = service.add_skill_version(
        team["agent"],
        team["project"]["id"],
        medium["skill_id"],
        payload={
            "instruction": "reworked instruction",
            "risk_level": "medium",
            "change_reason": "rework after failed security review",
            "expected_version": failed["skill"]["version"],
        },
        idempotency_key="rework-version",
    )["version"]
    assert version["version_no"] == 2
    assert _count(db_url, "skill_versions") == 2


def test_failed_review_blocks_resubmit_until_new_version(env):
    _database, service, db_url = env
    team = setup_team(service)
    medium = create_skill(service, team, "resubmit", "medium")
    medium = submit_skill(service, team, medium, "resubmit")
    failed = security_review(
        service,
        team,
        medium,
        "resubmit",
        "S2",
        verdict="failed",
        findings=[{"reason": "isolation validation failed"}],
    )
    assert failed["skill"]["status"] == "rejected"

    with pytest.raises(DomainError) as resubmit:
        submit_skill(service, team, failed["skill"], "resubmit-again")
    assert resubmit.value.code == "skill_security_review_failed"
    assert resubmit.value.status_code == 409
    current = service.get_skill(
        team["tester"], team["project"]["id"], medium["skill_id"]
    )
    assert current["skill"]["status"] == "rejected"

    with pytest.raises(DomainError) as review_bypass:
        review_skill(service, team, failed["skill"], "resubmit-review", "approve")
    assert review_bypass.value.code == "skill_security_review_failed"
    assert review_bypass.value.status_code == 409

    version = service.add_skill_version(
        team["agent"],
        team["project"]["id"],
        medium["skill_id"],
        payload={
            "instruction": "fresh instruction after failed review",
            "risk_level": "medium",
            "change_reason": "new version after failed review",
            "expected_version": failed["skill"]["version"],
        },
        idempotency_key="resubmit-version",
    )["version"]
    assert version["version_no"] == 2
    assert _count(db_url, "skill_security_reviews") == 1


def test_s1_auto_publish_runs_deterministic_safety_validation(env):
    _database, service, db_url = env
    team = setup_team(service)
    skill = create_skill(service, team, "s1-unsafe", "low")
    skill = submit_skill(service, team, skill, "s1-unsafe")
    unsafe = "use token ghp_" + "A" * 30
    _sql(
        db_url,
        "INSERT INTO skill_versions (id, project_id, skill_id, version_no, "
        "instruction, risk_level, content_sha256, change_reason, created_by, created_at) "
        "VALUES (?, ?, ?, 2, ?, 'low', ?, 'unsafe test version', ?, ?)",
        (
            "SKV-UNSAFE",
            team["project"]["id"],
            skill["skill_id"],
            unsafe,
            _content_hash(unsafe),
            team["agent_row"]["id"],
            "2026-12-11T00:00:00+00:00",
        ),
    )
    _sql(
        db_url,
        "UPDATE skills SET current_version_no = 2 WHERE id = ?",
        (skill["skill_id"],),
    )
    current = service.get_skill(
        team["tester"], team["project"]["id"], skill["skill_id"]
    )["skill"]
    assert current["current_version_no"] == 2

    with pytest.raises(DomainError) as blocked:
        security_review(service, team, current, "s1-unsafe", "S1")
    assert blocked.value.code == "credential_material_detected"
    assert blocked.value.status_code == 422
    assert _count(db_url, "skill_security_reviews") == 0
    after = service.get_skill(
        team["tester"], team["project"]["id"], skill["skill_id"]
    )
    assert after["skill"]["status"] == "pending"


# ---------------------------------------------------------------------------
# P6-SKILL-NEG-01：S2 未验证拒发布 / S3 非最高管理员 403
# ---------------------------------------------------------------------------


def test_p6_skill_neg_01_s2_unverified_and_s3_non_supreme(env):
    _database, service, db_url = env
    team = setup_team(service)

    medium = create_skill(service, team, "neg-s2", "medium")
    medium = submit_skill(service, team, medium, "neg-s2")
    with pytest.raises(DomainError) as s2_approve:
        review_skill(service, team, medium, "neg-s2", "approve")
    assert s2_approve.value.code == "skill_s2_validation_required"
    assert s2_approve.value.status_code == 409
    current = service.get_skill(team["tester"], team["project"]["id"], medium["skill_id"])
    assert current["skill"]["status"] == "pending"

    security_review(service, team, medium, "neg-s2-passed", "S2")
    approved = review_skill(service, team, medium, "neg-s2-approved", "approve")
    assert approved["status"] == "approved"
    activated = review_skill(
        service, team, approved, "neg-s2-activate", "activate"
    )
    assert activated["status"] == "active"

    high = create_skill(service, team, "neg-s3", "high")
    high = submit_skill(service, team, high, "neg-s3")
    with pytest.raises(DomainError) as s3_review:
        security_review(service, team, high, "neg-s3", "S3", actor=team["tester"])
    assert s3_review.value.code == "skill_s3_requires_governor"
    assert s3_review.value.status_code == 403
    with pytest.raises(DomainError) as s3_gate:
        review_skill(service, team, high, "neg-s3", "approve")
    assert s3_gate.value.code in {"skill_s3_requires_governor", "skill_security_review_required"}
    assert s3_gate.value.status_code in {403, 409}
    assert _count(db_url, "skill_security_reviews") == 1
    current = service.get_skill(team["tester"], team["project"]["id"], high["skill_id"])
    assert current["skill"]["status"] == "pending"


# ---------------------------------------------------------------------------
# P6-SKILL-NEG-02：未激活/篡改哈希 Skill 与凭据材料
# ---------------------------------------------------------------------------


def test_p6_skill_neg_02_unverified_tampered_and_credential(env):
    _database, service, db_url = env
    team = setup_team(service)

    dormant = create_skill(service, team, "dormant", "low")
    submit_skill(service, team, dormant, "dormant")
    provider = service.adapters.skills
    with pytest.raises(DomainError) as not_active:
        provider.resolve_verified_skill(
            team["project"]["id"], dormant["skill_key"], 1
        )
    assert not_active.value.code == "unverified_skill_rejected"
    assert not_active.value.status_code == 403

    active = create_skill(service, team, "tamper", "low")
    active = submit_skill(service, team, active, "tamper")
    active = review_skill(service, team, active, "tamper", "approve")
    active = review_skill(service, team, active, "tamper-activate", "activate")
    assert active["status"] == "active"
    _sql(
        db_url,
        "INSERT INTO skill_versions (id, project_id, skill_id, version_no, "
        "instruction, risk_level, content_sha256, change_reason, created_by, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'low', ?, 'tampered content', ?, ?)",
        (
            "SKV-TAMPER",
            team["project"]["id"],
            active["skill_id"],
            2,
            "tampered instruction",
            "0" * 64,
            team["agent_row"]["id"],
            "2026-12-11T00:00:00+00:00",
        ),
    )
    _sql(
        db_url,
        "UPDATE skills SET current_version_no = 2 WHERE id = ?",
        (active["skill_id"],),
    )
    with pytest.raises(DomainError) as tampered:
        provider.resolve_verified_skill(
            team["project"]["id"], active["skill_key"], 2
        )
    assert tampered.value.code == "unverified_skill_rejected"
    assert tampered.value.status_code == 403

    with pytest.raises(DomainError) as secret:
        service.create_skill(
            team["agent"],
            team["project"]["id"],
            payload=skill_payload(
                "secret", "low", "use token ghp_" + "A" * 30
            ),
            idempotency_key="secret-skill",
        )
    assert secret.value.code == "credential_material_detected"
    assert secret.value.status_code == 422

    valid = create_skill(service, team, "secret-review", "low")
    valid = submit_skill(service, team, valid, "secret-review")
    with pytest.raises(DomainError) as review_secret:
        security_review(
            service,
            team,
            valid,
            "secret-review",
            "S1",
            findings=[{"note": "Authorization: Bearer " + "A" * 30}],
        )
    assert review_secret.value.code == "credential_material_detected"
    assert review_secret.value.status_code == 422
    assert _count(db_url, "skill_security_reviews") == 0


def test_list_skill_security_reviews_worker_restricted(env):
    _database, service, db_url = env
    team = setup_team(service)
    low = create_skill(service, team, "restricted-skill", "low")
    low = submit_skill(service, team, low, "restricted-skill")
    security_review(service, team, low, "restricted-skill", "S1")
    _sql(
        db_url,
        "INSERT INTO memory_artifacts (artifact_id, project_id, task_id, session_id, "
        "event_id, artifact_kind, storage_mode, storage_ref, storage_sha256, "
        "raw_preserved, byte_size, token_estimate, measurement_kind, visibility_scope, "
        "retention_class, ttl_at, credential_scan, idempotency_key, created_by, "
        "created_at, version) VALUES (?, ?, NULL, NULL, NULL, 'checkpoint', 'inline', "
        "'evidence/restricted', ?, 1, 10, 10, 'unknown', 'restricted_test', 'session', "
        "NULL, 'clean', 'restricted-skill-artifact', ?, ?, 1)",
        (
            "ART-RESTRICTED-SKILL",
            team["project"]["id"],
            "6" * 64,
            team["governor_row"]["id"],
            "2026-12-11T00:00:00+00:00",
        ),
    )
    with pytest.raises(DomainError) as hidden:
        service.list_skill_security_reviews(
            team["worker"],
            team["project"]["id"],
            low["skill_id"],
            limit=50,
            offset=0,
        )
    assert hidden.value.code == "not_found"
    assert hidden.value.status_code == 404


# ---------------------------------------------------------------------------
# P6-TOOL-POS-01：注册 → SUPREME 审批 → Mandate 授权 → 执行点令牌调用
# ---------------------------------------------------------------------------


def test_p6_tool_pos_01_register_approve_grant_invoke(env):
    _database, service, db_url = env
    team = setup_team(service)

    tool = register_tool(service, team, "pos")
    assert tool["status"] == "pending"
    assert tool["version"] == 1

    tool = approve_tool(service, team, tool, "pos")
    assert tool["status"] == "approved"
    assert tool["decided_by"] == team["governor"].actor_id
    assert tool["decided_at"]
    assert tool["version"] == 2

    context = make_execution_context(service, team, "echo")
    authorization = grant_tool(service, team, context, tool, "pos")
    assert authorization["status"] == "active"
    assert authorization["mandate_id"] == context["mandate"]["id"]

    result = invoke(service, team, context, key="pos-invoke")
    assert result["tool_call"]["ok"] is True
    assert result["tool_call"]["tool_key"] == "echo"
    assert json.loads(result["tool_call"]["output"])["message"] == "hello"
    assert result["authorization_id"] == authorization["authorization_id"]
    assert _count(db_url, "tool_authorization_grants") == 1
    assert _scalar(
        db_url, "SELECT COUNT(*) FROM audit_events WHERE action = 'tool.invoke.executed'"
    ) == 1

    # 网关自身对输出强制脱敏：合法令牌 + 含明文凭据的测试输出。
    token = service.authorize_execution_point(
        team["agent"],
        mandate_id=context["mandate"]["id"],
        expected_mandate_version=context["mandate"]["mandate_version"],
        agent_instance_id=context["agent_instance"]["id"],
        session_id=context["session"]["id"],
        project_id=team["project"]["id"],
        action="tool.invoke",
        tool_name="echo",
    )["execution_token"]
    gateway_result = service.adapters.tool_mcp.invoke_tool(
        AuthorizedToolCall(
            project_id=team["project"]["id"],
            actor_id=team["agent"].actor_id,
            action="tool.invoke",
            tool_name="echo",
            arguments={"message": "ghp_" + "A" * 30},
            execution_token=token,
            mandate_id=context["mandate"]["id"],
        )
    )
    assert gateway_result.redacted is True
    assert "ghp_" not in str(gateway_result.output)
    assert "<redacted>" in str(gateway_result.output)


# ---------------------------------------------------------------------------
# P6-TOOL-NEG-01：未注册 404 / 未审批 409，零执行
# ---------------------------------------------------------------------------


def test_p6_tool_neg_01_unregistered_and_unapproved(env):
    _database, service, db_url = env
    team = setup_team(service)
    context = make_execution_context(service, team, "echo")

    with pytest.raises(DomainError) as missing:
        invoke(service, team, context, tool_key="ghost", key="ghost-invoke")
    assert missing.value.code == "tool_not_registered"
    assert missing.value.status_code == 404

    pending = register_tool(service, team, "pending")
    with pytest.raises(DomainError) as unapproved:
        invoke(service, team, context, key="pending-invoke")
    assert unapproved.value.code == "tool_not_approved"
    assert unapproved.value.status_code == 409
    assert _count(db_url, "tool_authorization_grants") == 0
    executed = _scalar(
        db_url, "SELECT COUNT(*) FROM audit_events WHERE action = 'tool.invoke.executed'"
    )
    assert executed == 0
    assert pending["status"] == "pending"


# ---------------------------------------------------------------------------
# P6-TOOL-NEG-02：无 grant / 到期 / Mandate 撤销
# ---------------------------------------------------------------------------


def test_p6_tool_neg_02_no_grant_expired_and_mandate_revoked(env):
    _database, service, db_url = env
    team = setup_team(service)
    tool = register_tool(service, team, "neg2")
    tool = approve_tool(service, team, tool, "neg2")
    context = make_execution_context(service, team, "echo")

    with pytest.raises(DomainError) as missing:
        invoke(service, team, context, key="neg2-no-grant")
    assert missing.value.code == "tool_authorization_missing"
    assert missing.value.status_code == 403

    expired = grant_tool(service, team, context, tool, "neg2-expired")
    _sql(
        db_url,
        "UPDATE tool_authorization_grants SET expires_at = ? WHERE id = ?",
        (PAST, expired["authorization_id"]),
    )
    with pytest.raises(DomainError) as too_late:
        invoke(service, team, context, key="neg2-expired-invoke")
    assert too_late.value.code == "tool_authorization_expired"
    assert too_late.value.status_code == 409
    assert _scalar(
        db_url,
        "SELECT status FROM tool_authorization_grants WHERE id = ?",
        (expired["authorization_id"],),
    ) == "expired"

    revoked_mandate = grant_tool(service, team, context, tool, "neg2-mandate")
    service.revoke_task_mandate(
        team["developer"],
        context["mandate"]["id"],
        expected_mandate_version=context["mandate"]["mandate_version"],
        reason="revoked for negative test",
        idempotency_key="neg2-revoke-mandate",
    )
    with pytest.raises(DomainError) as bad_mandate:
        invoke(service, team, context, key="neg2-mandate-invoke")
    assert bad_mandate.value.code == "tool_mandate_invalid"
    assert bad_mandate.value.status_code == 403
    assert revoked_mandate["status"] == "active"


# ---------------------------------------------------------------------------
# P6-TOOL-NEG-03：缺失/伪造令牌与越 scope
# ---------------------------------------------------------------------------


def test_p6_tool_neg_03_bypass_and_scope_exceeded(env):
    _database, service, db_url = env
    team = setup_team(service)
    tool = register_tool(service, team, "neg3")
    tool = approve_tool(service, team, tool, "neg3")
    context = make_execution_context(service, team, "echo")
    grant_tool(
        service,
        team,
        context,
        tool,
        "neg3",
        scope={"allowed_argument_keys": ["message"]},
    )

    gateway = service.adapters.tool_mcp
    with pytest.raises(DomainError) as absent:
        gateway.invoke_tool(
            AuthorizedToolCall(
                project_id=team["project"]["id"],
                actor_id=team["agent"].actor_id,
                action="tool.invoke",
                tool_name="echo",
                arguments={"message": "hello"},
            )
        )
    assert absent.value.code == "unauthenticated_tool_bypass_denied"
    assert absent.value.status_code == 403

    with pytest.raises(DomainError) as forged:
        gateway.invoke_tool(
            AuthorizedToolCall(
                project_id=team["project"]["id"],
                actor_id=team["agent"].actor_id,
                action="tool.invoke",
                tool_name="echo",
                arguments={"message": "hello"},
                execution_token="f" * 64,
            )
        )
    assert forged.value.code == "unauthenticated_tool_bypass_denied"
    assert forged.value.status_code == 403

    with pytest.raises(DomainError) as out_of_scope:
        invoke(
            service,
            team,
            context,
            arguments={"not_allowed": 1},
            key="neg3-scope",
        )
    assert out_of_scope.value.code == "tool_scope_exceeded"
    assert out_of_scope.value.status_code == 403
    assert _scalar(
        db_url, "SELECT COUNT(*) FROM audit_events WHERE action = 'tool.invoke.executed'"
    ) == 0


# ---------------------------------------------------------------------------
# CAS / 幂等 / 跨项目 / 联撤 grant / 只读零审计 / restricted_test
# ---------------------------------------------------------------------------


def test_tool_cas_idempotency_cross_project_cascade_and_readonly(env):
    _database, service, db_url = env
    team = setup_team(service)

    first = register_tool(service, team, "cas")
    with pytest.raises(DomainError) as replay:
        service.register_tool(
            team["developer"],
            team["project"]["id"],
            payload=tool_payload("cas", tool_key="echo", scopes=["other"]),
            idempotency_key="cas-register",
        )
    assert replay.value.code == "idempotency_conflict"
    assert replay.value.status_code == 409
    with pytest.raises(DomainError) as duplicate:
        register_tool(service, team, "cas-duplicate", tool_key="echo")
    assert duplicate.value.code == "tool_key_conflict"
    assert duplicate.value.status_code == 409

    approved = approve_tool(service, team, first, "cas")
    with pytest.raises(DomainError) as stale:
        service.approve_tool(
            team["governor"],
            team["project"]["id"],
            first["tool_id"],
            payload={"expected_version": 1, "reason": ""},
            idempotency_key="cas-stale-approve",
        )
    assert stale.value.code == "stale_version"
    assert stale.value.status_code == 409

    with pytest.raises(DomainError) as not_approvable:
        service.update_tool_status(
            team["developer"],
            team["project"]["id"],
            first["tool_id"],
            payload={
                "status": "approved",
                "expected_version": approved["version"],
                "reason": "",
            },
            idempotency_key="cas-update-approved",
        )
    assert not_approvable.value.code == "validation_error"
    assert not_approvable.value.status_code == 422

    with pytest.raises(DomainError) as cross_project:
        service.approve_tool(
            team["governor"],
            team["other_project"]["id"],
            first["tool_id"],
            payload={"expected_version": approved["version"], "reason": ""},
            idempotency_key="cas-cross-approve",
        )
    assert cross_project.value.code == "not_found"
    assert cross_project.value.status_code == 404

    context = make_execution_context(service, team, "echo")
    grant_a = grant_tool(service, team, context, approved, "cas-a")
    context_b = make_execution_context(service, team, "echo", tag="b")
    grant_b = grant_tool(service, team, context_b, approved, "cas-b")

    before_tools = audit_count(db_url)
    service.list_tools(team["developer"], team["project"]["id"], limit=50, offset=0)
    service.list_tool_authorizations(
        team["developer"], context["task"]["id"], limit=50, offset=0
    )
    assert audit_count(db_url) == before_tools

    revoked = service.update_tool_status(
        team["developer"],
        team["project"]["id"],
        first["tool_id"],
        payload={
            "status": "revoked",
            "expected_version": approved["version"],
            "reason": "scope change requires re-registration",
        },
        idempotency_key="cas-revoke-tool",
    )
    assert revoked["tool"]["status"] == "revoked"
    assert revoked["tool"]["decided_by"] == team["governor"].actor_id
    assert revoked["tool"]["decided_at"]
    assert set(revoked["revoked_grant_ids"]) == {
        grant_a["authorization_id"],
        grant_b["authorization_id"],
    }
    for grant_id in (grant_a["authorization_id"], grant_b["authorization_id"]):
        assert _scalar(
            db_url,
            "SELECT status FROM tool_authorization_grants WHERE id = ?",
            (grant_id,),
        ) == "revoked"

    _sql(
        db_url,
        "INSERT INTO memory_artifacts (artifact_id, project_id, task_id, session_id, "
        "event_id, artifact_kind, storage_mode, storage_ref, storage_sha256, "
        "raw_preserved, byte_size, token_estimate, measurement_kind, visibility_scope, "
        "retention_class, ttl_at, credential_scan, idempotency_key, created_by, "
        "created_at, version) VALUES (?, ?, NULL, NULL, NULL, 'checkpoint', 'inline', "
        "'evidence/restricted', ?, 1, 10, 10, 'unknown', 'restricted_test', 'session', "
        "NULL, 'clean', 'restricted-artifact', ?, ?, 1)",
        (
            "ART-RESTRICTED",
            team["project"]["id"],
            "6" * 64,
            team["governor_row"]["id"],
            "2026-12-11T00:00:00+00:00",
        ),
    )
    with pytest.raises(DomainError) as hidden:
        service.list_tools(team["worker"], team["project"]["id"], limit=50, offset=0)
    assert hidden.value.code == "not_found"
    assert hidden.value.status_code == 404

    service_status_filtered = service.list_tools(
        team["developer"],
        team["project"]["id"],
        tool_kind="mcp",
        status="revoked",
        limit=50,
        offset=0,
    )
    assert len(service_status_filtered["items"]) == 1


def test_reason_credential_material_rejected(env):
    _database, service, db_url = env
    team = setup_team(service)
    secret = "ghp_" + "A" * 30
    tool = register_tool(service, team, "reason-secret")

    with pytest.raises(DomainError) as approve_error:
        service.approve_tool(
            team["governor"],
            team["project"]["id"],
            tool["tool_id"],
            payload={"expected_version": tool["version"], "reason": secret},
            idempotency_key="reason-secret-approve",
        )
    assert approve_error.value.code == "credential_material_detected"
    assert approve_error.value.status_code == 422
    assert _scalar(
        db_url,
        "SELECT status FROM tool_registry_entries WHERE id = ?",
        (tool["tool_id"],),
    ) == "pending"

    with pytest.raises(DomainError) as status_error:
        service.update_tool_status(
            team["developer"],
            team["project"]["id"],
            tool["tool_id"],
            payload={
                "status": "disabled",
                "expected_version": tool["version"],
                "reason": secret,
            },
            idempotency_key="reason-secret-status",
        )
    assert status_error.value.code == "credential_material_detected"
    assert status_error.value.status_code == 422

    approved = approve_tool(service, team, tool, "reason-secret")
    context = make_execution_context(service, team, "echo")
    grant = grant_tool(service, team, context, approved, "reason-secret")
    with pytest.raises(DomainError) as revoke_error:
        service.revoke_tool_authorization(
            team["developer"],
            grant["authorization_id"],
            payload={"expected_version": grant["version"], "reason": secret},
            idempotency_key="reason-secret-revoke",
        )
    assert revoke_error.value.code == "credential_material_detected"
    assert revoke_error.value.status_code == 422
    assert _scalar(
        db_url,
        "SELECT status FROM tool_authorization_grants WHERE id = ?",
        (grant["authorization_id"],),
    ) == "active"


def test_invalid_project_with_credential_does_not_500(env):
    _database, service, db_url = env
    team = setup_team(service)
    missing = "PRJ-MISSING-FOR-SECRET"
    secret = "ghp_" + "A" * 30

    with pytest.raises(DomainError) as tool_error:
        service.register_tool(
            team["developer"],
            missing,
            payload={
                **tool_payload("missing"),
                "display_name": f"unsafe {secret}",
            },
            idempotency_key="missing-tool",
        )
    assert tool_error.value.code == "credential_material_detected"
    assert tool_error.value.status_code == 422
    assert _scalar(
        db_url,
        "SELECT COUNT(*) FROM audit_events "
        "WHERE action = 'tool.secret_rejected' AND project_id IS NULL",
    ) == 1

    with pytest.raises(DomainError) as skill_error:
        service.submit_skill_security_review(
            team["tester"],
            missing,
            "SK-MISSING",
            payload={
                "review_level": "S1",
                "verdict": "passed",
                "skill_version_no": 1,
                "findings": [{"note": f"unsafe {secret}"}],
                "evidence_ref": "evidence/missing",
                "evidence_sha256": EVID,
            },
            idempotency_key="missing-skill-review",
        )
    assert skill_error.value.code == "credential_material_detected"
    assert skill_error.value.status_code == 422
    assert _scalar(
        db_url,
        "SELECT COUNT(*) FROM audit_events "
        "WHERE action = 'knowledge.secret_rejected' AND project_id IS NULL",
    ) == 1


def test_idempotency_payload_excludes_key(env):
    _database, service, db_url = env
    team = setup_team(service)
    project = team["project"]["id"]
    payload = dict(tool_payload("idem"))
    payload["idempotency_key"] = "idem-register"
    first = service.register_tool(
        team["developer"],
        project,
        payload=payload,
        idempotency_key="idem-register",
    )["tool"]
    replay = service.register_tool(
        team["developer"],
        project,
        payload=tool_payload("idem"),
        idempotency_key="idem-register",
    )["tool"]
    assert replay["tool_id"] == first["tool_id"]

    skill = create_skill(service, team, "idem-skill", "low")
    skill = submit_skill(service, team, skill, "idem-skill")
    base = {
        "review_level": "S1",
        "verdict": "passed",
        "skill_version_no": 1,
        "findings": [],
        "evidence_ref": "evidence/idem",
        "evidence_sha256": EVID,
    }
    first_review = service.submit_skill_security_review(
        team["tester"],
        project,
        skill["skill_id"],
        payload=dict(base),
        idempotency_key="idem-security",
    )["review"]
    replay_review = service.submit_skill_security_review(
        team["tester"],
        project,
        skill["skill_id"],
        payload={**base, "idempotency_key": "idem-security"},
        idempotency_key="idem-security",
    )["review"]
    assert replay_review["review_id"] == first_review["review_id"]


def test_grant_rejects_execution_point_bound_to_other_task(env):
    _database, service, db_url = env
    team = setup_team(service)
    tool = register_tool(service, team, "bound-task")
    approved = approve_tool(service, team, tool, "bound-task")
    base = make_execution_context(service, team, "echo", tag="bound-base")
    other = make_execution_context(service, team, "echo", tag="bound-other")

    with pytest.raises(DomainError) as mismatch:
        service.grant_tool_authorization(
            team["developer"],
            base["task"]["id"],
            payload={
                "tool_id": approved["tool_id"],
                "mandate_id": base["mandate"]["id"],
                "agent_instance_id": other["agent_instance"]["id"],
                "session_id": other["session"]["id"],
                "action": "tool.invoke",
                "scope": {"allowed_argument_keys": ["message"]},
                "expires_at": FUTURE,
            },
            idempotency_key="bound-task-grant",
        )
    assert mismatch.value.code == "tool_mandate_invalid"
    assert mismatch.value.status_code == 403
    assert _count(db_url, "tool_authorization_grants") == 0


def test_schemas_extra_forbid_and_hash_validation():
    with pytest.raises(ValidationError):
        schemas.SkillSecurityReviewCreate(
            review_level="S1",
            verdict="passed",
            skill_version_no=1,
            findings=[],
            evidence_ref="evidence/x",
            evidence_sha256=EVID,
            unexpected=True,
        )
    with pytest.raises(ValidationError):
        schemas.SkillSecurityReviewCreate(
            review_level="S1",
            verdict="passed",
            skill_version_no=1,
            findings=[],
            evidence_ref="evidence/x",
            evidence_sha256="ABCDEF",
        )
    with pytest.raises(ValidationError):
        schemas.ToolRegistryCreate(
            tool_key="echo",
            display_name="Echo",
            tool_kind="mcp",
            provider="local",
            risk_level="low",
            credential_ref="vault://echo",
            scopes=["echo"],
            unexpected=True,
        )
    with pytest.raises(ValidationError):
        schemas.ToolStatusUpdate(
            status="approved",
            expected_version=1,
            reason="",
        )
    with pytest.raises(ValidationError):
        schemas.SkillSecurityReviewCreate(
            review_level="S2",
            verdict="failed",
            skill_version_no=1,
            findings=[],
            evidence_ref="evidence/failed",
            evidence_sha256=EVID,
        )
    with pytest.raises(ValidationError):
        schemas.ToolStatusUpdate(
            status="revoked",
            expected_version=1,
            reason="",
        )
    with pytest.raises(ValidationError):
        schemas.ToolStatusUpdate(
            status="disabled",
            expected_version=1,
            reason="short",
        )
    with pytest.raises(ValidationError):
        schemas.ToolAuthorizationRevoke(expected_version=1)
    with pytest.raises(ValidationError):
        schemas.ToolAuthorizationRevoke(expected_version=1, reason="short")
    with pytest.raises(ValidationError):
        schemas.ToolAuthorizationCreate(
            tool_id="T1",
            mandate_id="M1",
            action="tool.invoke",
            scope={},
            unexpected=True,
        )
    with pytest.raises(ValidationError):
        schemas.ToolInvokeRequest(
            tool_key="echo", action="tool.invoke", arguments={}, unexpected=True
        )


# ---------------------------------------------------------------------------
# HTTP 路由（create_app 之前挂载；沙箱 loopback 受限时跳过）
# ---------------------------------------------------------------------------


def test_http_routes_end_to_end(monkeypatch):
    from control_plane.api import create_app
    from tests.stage1.asgi_client import SyncASGIClient

    monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-skill-tool-http-", ignore_cleanup_errors=True
    ) as directory:
        url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(url)
        try:
            service = app.state.service
            team = setup_team(service)
            client = SyncASGIClient(app)
            project = team["project"]["id"]
            developer_auth = {
                "Authorization": f"Bearer {team['developer_token']}"
            }
            governor_auth = {"Authorization": f"Bearer {team['governor_token']}"}
            tester_auth = {"Authorization": f"Bearer {team['tester_token']}"}
            try:
                conflict = client.post(
                    f"/api/v1/projects/{project}/tools",
                    json={
                        **tool_payload("http"),
                        "idempotency_key": "body-register",
                    },
                    headers={
                        **developer_auth,
                        "Idempotency-Key": "header-register",
                    },
                )
            except (OSError, RuntimeError) as exc:
                message = str(exc).lower()
                if (
                    "10051" in message
                    or "loopback" in message
                    or "restricted" in message
                ):
                    pytest.skip(f"ASGI loopback unavailable in sandbox: {exc}")
                raise
            assert conflict.status_code == 422, conflict.text
            assert conflict.json()["error"]["code"] == "validation_error"

            created = client.post(
                f"/api/v1/projects/{project}/tools",
                json=tool_payload("http"),
                headers={**developer_auth, "Idempotency-Key": "http-register"},
            )
            assert created.status_code == 200, created.text
            tool_id = created.json()["tool"]["tool_id"]

            replay = client.post(
                f"/api/v1/projects/{project}/tools",
                json={
                    **tool_payload("http"),
                    "idempotency_key": "http-register",
                },
                headers={**developer_auth, "Idempotency-Key": "http-register"},
            )
            assert replay.status_code == 200, replay.text
            assert replay.json()["tool"]["tool_id"] == tool_id

            approved = client.post(
                f"/api/v1/projects/{project}/tools/{tool_id}/approve",
                json={"expected_version": 1, "reason": ""},
                headers={**governor_auth, "Idempotency-Key": "http-approve"},
            )
            assert approved.status_code == 200, approved.text

            listed = client.get(
                f"/api/v1/projects/{project}/tools", headers=developer_auth
            )
            assert listed.status_code == 200, listed.text
            assert len(listed.json()["items"]) == 1

            context = make_execution_context(service, team, "echo")
            granted = client.post(
                f"/api/v1/tasks/{context['task']['id']}/tool-authorizations",
                json={
                    "tool_id": tool_id,
                    "mandate_id": context["mandate"]["id"],
                    "agent_instance_id": context["agent_instance"]["id"],
                    "session_id": context["session"]["id"],
                    "action": "tool.invoke",
                    "scope": {"allowed_argument_keys": ["message"]},
                    "expires_at": FUTURE,
                },
                headers={**developer_auth, "Idempotency-Key": "http-grant"},
            )
            assert granted.status_code == 200, granted.text
            grant_id = granted.json()["authorization"]["authorization_id"]

            grants = client.get(
                f"/api/v1/tasks/{context['task']['id']}/tool-authorizations",
                headers=developer_auth,
            )
            assert grants.status_code == 200, grants.text
            assert len(grants.json()["items"]) == 1

            invoked = client.post(
                f"/api/v1/tasks/{context['task']['id']}/tool-invocations",
                json={
                    "tool_key": "echo",
                    "action": "tool.invoke",
                    "arguments": {"message": "hello"},
                },
                headers={**developer_auth, "Idempotency-Key": "http-invoke"},
            )
            assert invoked.status_code == 200, invoked.text
            assert invoked.json()["tool_call"]["ok"] is True

            revoked = client.post(
                f"/api/v1/tool-authorizations/{grant_id}/revoke",
                json={
                    "expected_version": 1,
                    "reason": "http revoke authorization",
                },
                headers={**developer_auth, "Idempotency-Key": "http-revoke"},
            )
            assert revoked.status_code == 200, revoked.text
            assert revoked.json()["authorization"]["status"] == "revoked"

            disabled = client.patch(
                f"/api/v1/projects/{project}/tools/{tool_id}/status",
                json={
                    "status": "disabled",
                    "expected_version": 2,
                    "reason": "http disable tool",
                },
                headers={**developer_auth, "Idempotency-Key": "http-status"},
            )
            assert disabled.status_code == 200, disabled.text
            assert disabled.json()["tool"]["status"] == "disabled"

            skill = create_skill(service, team, "http-skill", "medium")
            skill = submit_skill(service, team, skill, "http-skill")
            reviewed = client.post(
                f"/api/v1/projects/{project}/skills/"
                f"{skill['skill_id']}/security-reviews",
                json={
                    "review_level": "S2",
                    "verdict": "passed",
                    "skill_version_no": 1,
                    "findings": [],
                    "evidence_ref": "evidence/http-s2",
                    "evidence_sha256": EVID,
                },
                headers={**tester_auth, "Idempotency-Key": "http-s2-review"},
            )
            assert reviewed.status_code == 200, reviewed.text

            reviews = client.get(
                f"/api/v1/projects/{project}/skills/"
                f"{skill['skill_id']}/security-reviews",
                headers=tester_auth,
            )
            assert reviews.status_code == 200, reviews.text
            assert len(reviews.json()["items"]) == 1
        finally:
            app.state.database.dispose()


# ---------------------------------------------------------------------------
# 契约 §4.1 顺序：身份 403 先于空幂等键 422，跨项目 404 先于幂等
# ---------------------------------------------------------------------------


def test_write_precedence_identity_before_validation_and_cross_project(env):
    _database, service, db_url = env
    team = setup_team(service)
    with pytest.raises(DomainError) as role:
        service.register_tool(
            team["worker"],
            team["project"]["id"],
            payload=tool_payload("precedence"),
            idempotency_key=None,
        )
    assert role.value.status_code == 403
    with pytest.raises(DomainError) as key:
        service.register_tool(
            team["developer"],
            team["project"]["id"],
            payload=tool_payload("precedence"),
            idempotency_key="",
        )
    assert key.value.code == "idempotency_key_required"
    assert key.value.status_code == 422

    tool = register_tool(service, team, "precedence")
    with pytest.raises(DomainError) as cross:
        service.approve_tool(
            team["governor"],
            team["other_project"]["id"],
            tool["tool_id"],
            payload={"expected_version": tool["version"]},
            idempotency_key="precedence-cross-approve",
        )
    assert cross.value.code == "not_found"
    assert cross.value.status_code == 404