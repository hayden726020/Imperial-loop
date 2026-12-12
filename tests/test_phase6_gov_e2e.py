"""P6-S5（P6-GOV & E2E-G）严格 TDD：完整账号池/额度策略与逻辑部门收敛。

覆盖冻结契约 §6.3：
- `P6-GOV-POS-01`：账号 approved + 额度策略 + `evaluate_dispatch` 通过 →
  `016` 原子预留；未知用量 `conservative_held`，账本与池余量一致。
- `P6-GOV-POS-02`：未显式指定部门的项目正常调度；逻辑部门仅作视图，
  显式指定但项目零部门时确定性 `department_not_configured`。
- `P6-GOV-NEG-01`：硬限/账号未批准/部门禁用/层级不允许/策略缺失，
  全部确定性错误码且零预留。
- `P6-GOV-NEG-02`：未对账 `conservative_held` 阻断新预留，未知不按 0 释放。
- `P6-GOV-NEG-03`：无 `budget.reserve` 权限（全局角色或项目角色上限）
  必须稳定 403 域错误、零预留，且拒绝审计在写锁外落账。
- `P6-E2E-G-01`：S1–S5 本地确定性全链（证据桩，明确不冒充真实远端）。
- `P6-E2E-G-02`：外部分支保护未配置/伪造 CI/旧 SHA/自批 的阻断与挂起。
- 2 条新增只读 HTTP 路由：非法 `period` 422、跨项目 404、WORKER
  `restricted_test` 404、只读零审计。

本地证据桩只证明控制面账本，不冒充真实远端 Phase 6 退出验收。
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
from control_plane.adapters.boundaries import build_default_adapter_registry
from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService, now

from tests.test_phase6_delivery import (
    _case_with_merged_fix_task,
    _make_build,
    _verify_build,
    bind_payload,
    retest_payload,
)
from tests.test_phase6_git_trust import (
    delivery_payload,
    mergeable,
    prepare_testing_task,
    record_bp,
    record_ci,
    review_payload,
    trusted_gate,
)
from tests.test_phase6_skill_tool import (
    approve_tool,
    create_skill,
    grant_tool,
    invoke,
    make_execution_context,
    register_tool,
    security_review,
    submit_skill,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"
RESTRICTED_SHA = "6" * 64

GOV_RESERVE_FIELDS = (
    "department_key",
    "agent_roster_id",
    "account_entry_id",
    "model_tier",
    "estimated_units",
)
BUDGET = {
    "max_concurrent_slots": 4,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 0,
}


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-gov-", ignore_cleanup_errors=True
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


def _codes(items):
    return {item["code"] for item in items}


def _team(service):
    """复用 P6-S2 夹具的团队与项目（governor/developer/tester/agent/worker）。"""
    from tests.test_phase6_git_trust import setup_team as _setup

    return _setup(service)


def setup_governance(
    service,
    team,
    key,
    *,
    daily_limit_units=100,
    monthly_limit_units=1000,
    department_key="personnel",
    allowed_tiers=("D1", "D2"),
    max_active_agents=2,
    create_policy=True,
):
    project = team["project"]["id"]
    department = service.create_org_department(
        team["governor"],
        project,
        payload={
            "department_key": department_key,
            "display_name": f"Department {department_key}",
            "max_active_agents": max_active_agents,
            "allowed_tiers": list(allowed_tiers),
        },
        idempotency_key=f"{key}-dept",
    )["department"]
    roster = service.register_org_roster(
        team["governor"],
        project,
        payload={
            "department_id": department["department_id"],
            "agent_identity_id": team["agent"].actor_id,
            "position_key": "clerk",
            "capability_tier": "T1",
        },
        idempotency_key=f"{key}-roster",
    )["roster"]
    service.certify_org_roster(
        team["governor"],
        project,
        roster["roster_id"],
        payload={"outcome": "certify", "reason": ""},
        idempotency_key=f"{key}-cert",
    )
    account = service.create_account_pool_entry(
        team["agent"],
        project,
        payload={
            "account_key": f"acct-{key}",
            "provider": "vendor-a",
            "billing_mode": "subscription",
            "credential_ref": f"vault://team/{key}",
            "allowed_tiers": list(allowed_tiers),
        },
        idempotency_key=f"{key}-account",
    )["account"]
    service.decide_account_pool_entry(
        team["governor"],
        project,
        account["entry_id"],
        payload={"outcome": "approve", "reason": ""},
        idempotency_key=f"{key}-approve",
    )
    policy = None
    if create_policy:
        policy = service.create_quota_policy(
            team["governor"],
            project,
            payload={
                "department_key": department_key,
                "daily_limit_units": daily_limit_units,
                "monthly_limit_units": monthly_limit_units,
                "warn_ratio_pct": 80,
                "allowed_tiers": list(allowed_tiers),
            },
            idempotency_key=f"{key}-policy",
        )["policy"]
    return {
        "department": department,
        "roster": roster,
        "account": account,
        "policy": policy,
    }


def gov_context(service, team, tag):
    """与 P6-S4 执行点夹具同构，但节点 slots 放宽到 4，避免治理预留被
    单一执行点占满节点物理槽位（``_occupied_node_slots`` 计入活跃实例）。"""
    suffix = tag
    project = team["project"]["id"]
    task = service.create_task(
        team["developer"],
        project_id=project,
        title="Gov task",
        goal="governed budget reserve",
        priority="P2",
        difficulty="D2",
        acceptance_criteria=["reserve"],
        constraints=[],
        target_merge_risk="M1",
        target_release_risk="R0",
        idempotency_key=f"gov-task-{suffix}",
    )["task"]
    worker_row = service.create_worker(
        team["worker"],
        name=f"gov-worker-{suffix}",
        capabilities=["tools"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 10240,
            "slots": 4,
        },
        owner_actor_id=team["worker"].actor_id,
        idempotency_key=f"gov-worker-{suffix}",
    )["worker"]
    instance = service.register_worker_instance(
        team["worker"],
        worker_row["id"],
        boot_id=f"gov-boot-{suffix}",
        capabilities=["tools"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "slots": 4,
        },
        idempotency_key=f"gov-instance-{suffix}",
    )["instance"]
    service.heartbeat_instance(
        team["worker"],
        instance["instance_id"],
        status="online",
        metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
        idempotency_key=f"gov-beat-{suffix}",
    )
    profile = service.create_agent_profile(
        team["developer"],
        project,
        profile_key=f"gov-profile-{suffix}",
        display_name="Gov Profile",
        role_kind="coder",
        allowed_actions=["tool.invoke"],
        allowed_tools=["echo"],
        allowed_executors=["local_deterministic"],
        allowed_path_prefixes=[],
        idempotency_key=f"gov-profile-{suffix}",
    )["profile"]
    mandate = service.issue_task_mandate(
        team["developer"],
        task["id"],
        revision_id=task["current_revision_id"],
        allowed_actions=["tool.invoke"],
        allowed_tools=["echo"],
        allowed_executors=["local_deterministic"],
        allowed_path_prefixes=[],
        budget_envelope=BUDGET,
        idempotency_key=f"gov-mandate-{suffix}",
    )["mandate"]
    agent_instance = service.spawn_agent_instance(
        team["developer"],
        project,
        profile_id=profile["id"],
        node_id=worker_row["id"],
        daemon_instance_id=instance["instance_id"],
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key=f"gov-agent-{suffix}",
    )["agent_instance"]
    session = service.open_agent_session(
        team["worker"],
        agent_instance["id"],
        executor_kind="local_deterministic",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key=f"gov-session-{suffix}",
    )["session"]
    return {
        "task": task,
        "mandate": mandate,
        "agent_instance": agent_instance,
        "session": session,
    }


def budget_context(service, team, key, governance, *, tag=None):
    context = gov_context(service, team, tag=tag or key)
    project = team["project"]["id"]
    pool = service.create_budget_pool(
        team["developer"],
        project,
        pool_key=f"gov-pool-{key}",
        max_concurrent_slots=2,
        max_calls=10,
        max_total_tokens=20000,
        max_cost_micros=0,
        enforce_token_cap=True,
        enforce_cost_cap=False,
        idempotency_key=f"{key}-pool",
    )["pool"]
    envelope = service.allocate_task_budget_envelope(
        team["developer"],
        context["task"]["id"],
        pool_id=pool["id"],
        mandate_id=context["mandate"]["id"],
        max_concurrent_slots=2,
        max_calls=5,
        max_total_tokens=6000,
        max_cost_micros=0,
        idempotency_key=f"{key}-envelope",
    )["envelope"]
    return context, pool, envelope


def governance_payload(governance, context, envelope, **overrides):
    payload = {
        "department_key": "personnel",
        "agent_roster_id": governance["roster"]["roster_id"],
        "account_entry_id": governance["account"]["entry_id"],
        "model_tier": "D1",
        "estimated_units": 10,
        "envelope_id": envelope["id"],
        "mandate_id": context["mandate"]["id"],
        "expected_mandate_version": context["mandate"]["mandate_version"],
        "agent_instance_id": context["agent_instance"]["id"],
        "session_id": context["session"]["id"],
        "executor_kind": "local_deterministic",
        "bound_enforcement_mode": "native_hard_cap",
        "slots": 1,
        "calls": 1,
        "bound_tokens": 100,
        "bound_cost_micros": 0,
    }
    payload.update(overrides)
    return payload


def reserve_with_governance(
    service, team, context, governance, envelope, key, **overrides
):
    return service.reserve_task_budget_with_governance(
        team["agent"],
        context["task"]["id"],
        payload=governance_payload(governance, context, envelope, **overrides),
        idempotency_key=key,
    )


def _insert_restricted_artifact(db_url, project_id, actor_id, key):
    _sql(
        db_url,
        "INSERT INTO memory_artifacts (artifact_id, project_id, task_id, session_id, "
        "event_id, artifact_kind, storage_mode, storage_ref, storage_sha256, "
        "raw_preserved, byte_size, token_estimate, measurement_kind, visibility_scope, "
        "retention_class, ttl_at, credential_scan, idempotency_key, created_by, "
        "created_at, version) VALUES (?, ?, NULL, NULL, NULL, 'checkpoint', 'inline', "
        "'evidence/restricted', ?, 1, 10, 10, 'unknown', 'restricted_test', 'session', "
        "NULL, 'clean', ?, ?, ?, 1)",
        (
            f"ART-GOV-{key}",
            project_id,
            RESTRICTED_SHA,
            f"restricted-{key}",
            actor_id,
            "2026-12-11T00:00:00+00:00",
        ),
    )


# ---------------------------------------------------------------------------
# P6-GOV-POS-01：治理校验通过 → 原子预留 → 未知用量 conservative_held
# ---------------------------------------------------------------------------


def test_p6_gov_pos_01_governed_reservation_and_unknown_hold(env):
    _database, service, db_url = env
    team = _team(service)
    project = team["project"]["id"]
    governance = setup_governance(service, team, "pos1")
    context, pool, envelope = budget_context(service, team, "pos1", governance)

    evaluated = service.evaluate_governance_dispatch(
        team["tester"],
        project,
        payload={
            "department_key": "personnel",
            "agent_roster_id": governance["roster"]["roster_id"],
            "account_entry_id": governance["account"]["entry_id"],
            "model_tier": "D1",
            "estimated_units": 10,
        },
    )
    assert evaluated["allowed"] is True, evaluated["reasons"]
    assert evaluated["reasons"] == []

    service.record_quota_usage(
        team["agent"],
        project,
        payload={
            "department_key": "personnel",
            "policy_id": governance["policy"]["policy_id"],
            "agent_roster_id": governance["roster"]["roster_id"],
            "account_entry_id": governance["account"]["entry_id"],
            "model_tier": "D1",
            "units": 5,
            "usage_date": now()[:10],
        },
        idempotency_key="pos1-usage",
    )

    reserved = reserve_with_governance(
        service, team, context, governance, envelope, "pos1-reserve"
    )
    reservation = reserved["reservation"]
    assert reservation["status"] == "reserved"
    assert reservation["reserved_tokens"] == 100
    assert reserved["pool"]["active_slots_held"] == 1
    assert reserved["pool"]["reserved_tokens"] == 100
    assert _count(db_url, "budget_reservations") == 1

    replay = reserve_with_governance(
        service, team, context, governance, envelope, "pos1-reserve"
    )
    assert replay["reservation"]["id"] == reservation["id"]
    assert _count(db_url, "budget_reservations") == 1

    service.mark_reservation_dispatched(
        team["agent"], reservation["id"], idempotency_key="pos1-dispatch"
    )
    held = service.hold_unknown_usage(
        team["agent"],
        reservation["id"],
        process_terminated_verified=True,
        reason="executor crashed before usage receipt",
        idempotency_key="pos1-hold",
    )["reservation"]
    assert held["status"] == "conservative_held"
    assert held["usage_kind"] == "unknown"
    assert held["held_tokens"] == 100
    assert held["active_slot_held"] == 0
    assert _scalar(
        db_url,
        "SELECT reserved_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 0
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 100

    report = service.get_quota_usage_report(
        team["tester"], project, period="daily", department_key="personnel"
    )
    assert report["period"] == "daily"
    assert report["period_key"] == now()[:10]
    assert report["ledger"]["units"] == 5
    assert report["ledger"]["entry_count"] == 1
    assert report["reservations"]["actual_tokens"] == 0
    assert report["reservations"]["unknown_tokens"] == 100
    assert report["reservations"]["conservative_held_tokens"] == 100
    assert report["reservations"]["reserved_tokens"] == 0
    assert report["reservations"]["unknown_reservation_count"] == 1


# ---------------------------------------------------------------------------
# P6-GOV-POS-02：未指定部门正常调度；逻辑部门仅作视图
# ---------------------------------------------------------------------------


def test_p6_gov_pos_02_unconfigured_department_is_warning_and_logic_only(env):
    _database, service, db_url = env
    team = _team(service)
    project = team["project"]["id"]

    implicit = service.evaluate_governance_dispatch(
        team["tester"], project, payload={"model_tier": "D1", "estimated_units": 1}
    )
    assert implicit["allowed"] is True
    assert implicit["reasons"] == []
    assert _codes(implicit["warnings"]) == {
        "department_governance_missing",
        "account_governance_missing",
        "quota_policy_missing",
    }
    assert _count(db_url, "org_departments") == 0

    explicit = service.evaluate_governance_dispatch(
        team["tester"],
        project,
        payload={
            "department_key": "personnel",
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    assert explicit["allowed"] is False
    assert "department_not_configured" in _codes(explicit["reasons"])
    assert _count(db_url, "org_departments") == 0

    task = service.create_task(
        team["developer"],
        project_id=project,
        title="logic-only dispatch",
        goal="no department serial",
        priority="P2",
        difficulty="D1",
        acceptance_criteria=["dispatch"],
        constraints=[],
        target_merge_risk="M1",
        target_release_risk="R0",
        idempotency_key="pos2-task",
    )["task"]
    assert task["lifecycle_status"] == "draft"


# ---------------------------------------------------------------------------
# P6-GOV-NEG-01：硬限/账号/部门/层级/策略 全部确定性拒绝且零预留
# ---------------------------------------------------------------------------


def test_p6_gov_neg_01_quota_account_department_tier_and_policy(env):
    _database, service, db_url = env
    team = _team(service)
    project = team["project"]["id"]
    governance = setup_governance(service, team, "neg1", daily_limit_units=20)
    context, _pool, envelope = budget_context(service, team, "neg1", governance)

    before = _count(db_url, "budget_reservations")
    with pytest.raises(DomainError) as hard:
        reserve_with_governance(
            service, team, context, governance, envelope, "neg1-hard", estimated_units=200
        )
    assert hard.value.code == "quota_hard_limit_exceeded"
    assert hard.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before

    unconfigured = service.register_org_roster(
        team["governor"],
        project,
        payload={
            "department_id": governance["department"]["department_id"],
            "agent_identity_id": team["tester"].actor_id,
            "position_key": "clerk",
            "capability_tier": "T1",
        },
        idempotency_key="neg1-pending-roster",
    )["roster"]
    with pytest.raises(DomainError) as uncertified:
        reserve_with_governance(
            service,
            team,
            context,
            governance,
            envelope,
            "neg1-uncertified",
            agent_roster_id=unconfigured["roster_id"],
        )
    assert uncertified.value.code == "agent_not_certified"
    assert uncertified.value.status_code == 403
    assert _count(db_url, "budget_reservations") == before

    with pytest.raises(DomainError) as no_department:
        reserve_with_governance(
            service,
            team,
            context,
            governance,
            envelope,
            "neg1-no-department",
            department_key="war",
        )
    assert no_department.value.code == "department_not_configured"
    assert no_department.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before

    pending = service.create_account_pool_entry(
        team["agent"],
        project,
        payload={
            "account_key": "acct-neg1-pending",
            "provider": "vendor-a",
            "billing_mode": "api",
            "credential_ref": "vault://team/neg1-pending",
            "allowed_tiers": ["D1", "D2"],
        },
        idempotency_key="neg1-pending-account",
    )["account"]
    with pytest.raises(DomainError) as account:
        reserve_with_governance(
            service,
            team,
            context,
            governance,
            envelope,
            "neg1-account",
            account_entry_id=pending["entry_id"],
        )
    assert account.value.code == "account_not_approved"
    assert account.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before

    with pytest.raises(DomainError) as tier:
        reserve_with_governance(
            service, team, context, governance, envelope, "neg1-tier", model_tier="D4"
        )
    assert tier.value.code == "tier_not_allowed"
    assert tier.value.status_code == 403
    assert _count(db_url, "budget_reservations") == before

    other_project = service.create_project(
        team["governor"],
        name="Gov Other",
        description="",
        idempotency_key="neg1-other-project",
    )["project"]
    other_account = service.create_account_pool_entry(
        team["governor"],
        other_project["id"],
        payload={
            "account_key": "acct-neg1-other",
            "provider": "vendor-a",
            "billing_mode": "subscription",
            "credential_ref": "vault://team/neg1-other",
            "allowed_tiers": ["D1", "D2"],
        },
        idempotency_key="neg1-other-account",
    )["account"]
    with pytest.raises(DomainError) as cross:
        reserve_with_governance(
            service,
            team,
            context,
            governance,
            envelope,
            "neg1-cross",
            account_entry_id=other_account["entry_id"],
        )
    assert cross.value.code == "account_entry_missing"
    assert cross.value.status_code == 404
    assert _count(db_url, "budget_reservations") == before

    service.update_org_department(
        team["governor"],
        project,
        governance["department"]["department_id"],
        payload={"status": "disabled", "expected_version": 2},
        idempotency_key="neg1-disable",
    )
    with pytest.raises(DomainError) as disabled:
        reserve_with_governance(
            service, team, context, governance, envelope, "neg1-disabled"
        )
    assert disabled.value.code == "department_disabled"
    assert disabled.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before

    service.update_quota_policy(
        team["governor"],
        project,
        governance["policy"]["policy_id"],
        payload={"status": "disabled", "expected_version": 1},
        idempotency_key="neg1-policy-disable",
    )
    service.update_org_department(
        team["governor"],
        project,
        governance["department"]["department_id"],
        payload={"status": "active", "expected_version": 3},
        idempotency_key="neg1-reenable",
    )
    with pytest.raises(DomainError) as missing:
        reserve_with_governance(
            service, team, context, governance, envelope, "neg1-policy"
        )
    assert missing.value.code == "quota_policy_missing"
    assert missing.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before


# ---------------------------------------------------------------------------
# P6-GOV-NEG-02：未对账 conservative hold 阻断；未知不按 0 释放
# ---------------------------------------------------------------------------


def test_p6_gov_neg_02_bypass_and_conservative_hold_unreconciled(env):
    _database, service, db_url = env
    team = _team(service)
    governance = setup_governance(service, team, "neg2")
    context, pool, envelope = budget_context(service, team, "neg2", governance)

    before = _count(db_url, "budget_reservations")
    with pytest.raises(DomainError) as unenforceable:
        reserve_with_governance(
            service,
            team,
            context,
            governance,
            envelope,
            "neg2-unenforceable",
            bound_enforcement_mode="unenforceable",
        )
    assert unenforceable.value.code == "budget_bound_unenforceable"
    assert unenforceable.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before
    assert _scalar(
        db_url,
        "SELECT reserved_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 0
    assert _scalar(
        db_url,
        "SELECT COUNT(*) FROM audit_events WHERE action=? AND payload_json LIKE ?",
        ("governance.budget.reserve.rejected", '%"code": "budget_bound_unenforceable"%'),
    ) == 1

    direct = service.reserve_budget(
        team["agent"],
        envelope_id=envelope["id"],
        mandate_id=context["mandate"]["id"],
        expected_mandate_version=context["mandate"]["mandate_version"],
        agent_instance_id=context["agent_instance"]["id"],
        session_id=context["session"]["id"],
        executor_kind="local_deterministic",
        bound_enforcement_mode="native_hard_cap",
        bound_tokens=80,
        bound_cost_micros=0,
        idempotency_key="neg2-direct-reserve",
    )["reservation"]
    assert direct["status"] == "reserved"
    service.mark_reservation_dispatched(
        team["agent"], direct["id"], idempotency_key="neg2-direct-dispatch"
    )
    held = service.hold_unknown_usage(
        team["agent"],
        direct["id"],
        process_terminated_verified=True,
        reason="unknown usage must stay conservative",
        idempotency_key="neg2-hold",
    )["reservation"]
    assert held["status"] == "conservative_held"
    assert held["held_tokens"] == 80
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 80

    before = _count(db_url, "budget_reservations")
    with pytest.raises(DomainError) as unreconciled:
        reserve_with_governance(
            service, team, context, governance, envelope, "neg2-blocked"
        )
    assert unreconciled.value.code == "conservative_hold_unreconciled"
    assert unreconciled.value.status_code == 409
    assert _count(db_url, "budget_reservations") == before
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 80
    assert _scalar(
        db_url,
        "SELECT reserved_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 0

    reconciled = service.reconcile_conservative_hold(
        team["governor"],
        direct["id"],
        resolution="reconciled_settled",
        verified_calls=1,
        verified_tokens=60,
        verified_cost_micros=0,
        evidence_ref="evidence/reconciled-usage",
        evidence_sha256="7" * 64,
        idempotency_key="neg2-reconcile",
    )["reservation"]
    assert reconciled["status"] == "reconciled_settled"
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 0


# ---------------------------------------------------------------------------
# P6-GOV-NEG-02（续）：未知用量禁止按 0 释放；reconciled_released 后报告清零
# ---------------------------------------------------------------------------


def test_p6_gov_neg_02_unknown_usage_release_and_reconcile_report(env):
    _database, service, db_url = env
    team = _team(service)
    governance = setup_governance(service, team, "neg2r")
    project = team["project"]["id"]
    context, pool, envelope = budget_context(service, team, "neg2r", governance)

    governed = reserve_with_governance(
        service, team, context, governance, envelope, "neg2r-estimated"
    )["reservation"]
    estimated = service.settle_budget_reservation(
        team["agent"],
        governed["id"],
        usage_kind="estimated",
        actual_calls=1,
        actual_tokens=50,
        actual_cost_micros=0,
        evidence_ref="evidence/estimated-usage",
        idempotency_key="neg2r-est-settle",
    )["reservation"]
    assert estimated["status"] == "conservative_held"
    assert estimated["usage_kind"] == "estimated"
    assert estimated["held_tokens"] == 100
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 100

    held_report = service.get_quota_usage_report(
        team["tester"], project, period="daily", department_key="personnel"
    )
    assert held_report["reservations"]["estimated_tokens"] == 100
    assert held_report["reservations"]["conservative_held_tokens"] == 100

    audit_before = _count(db_url, "audit_events")
    with pytest.raises(DomainError) as zero_release:
        service.release_budget_reservation(
            team["governor"],
            governed["id"],
            reason="try to release unknown usage as zero",
            idempotency_key="neg2r-est-release",
        )
    assert zero_release.value.code == "invalid_reservation_transition"
    assert zero_release.value.status_code == 409
    with pytest.raises(DomainError) as zero_settle:
        service.settle_budget_reservation(
            team["governor"],
            governed["id"],
            usage_kind="unknown",
            actual_calls=0,
            actual_tokens=0,
            actual_cost_micros=0,
            evidence_ref="evidence/fake-zero-usage",
            idempotency_key="neg2r-est-unknown",
        )
    assert zero_settle.value.code == "invalid_reservation_transition"
    assert zero_settle.value.status_code == 409
    assert _count(db_url, "audit_events") == audit_before + 2
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 100

    released = service.reconcile_conservative_hold(
        team["governor"],
        governed["id"],
        resolution="reconciled_released",
        verified_calls=0,
        verified_tokens=0,
        verified_cost_micros=0,
        evidence_ref="evidence/reconciled-release",
        evidence_sha256="8" * 64,
        idempotency_key="neg2r-est-reconcile-release",
    )["reservation"]
    assert released["status"] == "reconciled_released"
    assert _scalar(
        db_url,
        "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
        (pool["id"],),
    ) == 0

    after = service.get_quota_usage_report(
        team["tester"], project, period="daily", department_key="personnel"
    )
    assert after["reservations"]["unknown_tokens"] == 0
    assert after["reservations"]["unknown_reservation_count"] == 0
    assert after["reservations"]["estimated_tokens"] == 0
    assert after["reservations"]["conservative_held_tokens"] == 0
    assert after["reservations"]["reconciled_released_count"] == 1


# ---------------------------------------------------------------------------
# P6-E2E-G-01：S1–S5 本地确定性全链（证据桩，不冒充真实远端）
# ---------------------------------------------------------------------------


def test_p6_e2e_g_01_local_deterministic_full_chain(env):
    _database, service, db_url = env
    team = _team(service)
    project = team["project"]["id"]

    for table in (
        "remote_ci_evidence",
        "branch_protection_evidence",
        "skill_security_reviews",
        "tool_registry_entries",
        "tool_authorization_grants",
        "bug_target_releases",
    ):
        assert _scalar(
            db_url,
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ) == 1

    task, delivery, review_id = mergeable(service, team, "e2e-git")
    record_ci(service, team["developer"], delivery, "e2e-ci")
    record_bp(service, team["governor"], project, "e2e-bp")
    gate = trusted_gate(service, team["tester"], task, delivery)
    assert gate["allowed"] is True
    merged = service.create_merge(
        team["agent"],
        task["id"],
        payload={
            "expected_revision_no": delivery["revision_no"],
            "delivery_id": delivery["delivery_id"],
            "merge_level": "M1",
            "target_branch": "main",
            "expected_base_sha": delivery["base_sha"],
            "head_sha": delivery["head_sha"],
            "merge_sha": "d" * 40,
            "xingbu_review_ref": review_id,
            "xingbu_verdict": "passed",
            "ci_check_summary": "local deterministic evidence stub",
        },
        idempotency_key="e2e-merge",
        require_remote_evidence=True,
    )
    assert merged["merge"]["merge_level"] == "M1"
    assert _count(db_url, "merge_records") == 1
    assert _count(db_url, "remote_ci_evidence") == 1
    assert _count(db_url, "branch_protection_evidence") == 1

    case, fix_task, fix_delivery = _case_with_merged_fix_task(service, team, "e2e-bug")
    version = service.get_bug_case(team["tester"], case["case_id"])["case"]["version"]
    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(version, fix_task["id"], fix_delivery["delivery_id"]),
        idempotency_key="e2e-bind",
    )
    retested = service.submit_bug_retest(
        team["tester"],
        case["case_id"],
        payload=retest_payload(fix_task["id"], delivery_id=fix_delivery["delivery_id"]),
        idempotency_key="e2e-retest",
    )
    close_version = service.get_bug_case(team["tester"], case["case_id"])["case"][
        "version"
    ]
    closed = service.close_bug_case(
        team["tester"],
        case["case_id"],
        payload={
            "expected_version": close_version,
            "fix_task_id": fix_task["id"],
            "retest_id": retested["retest"]["retest_id"],
            "target_env": "staging",
        },
        idempotency_key="e2e-close",
    )
    assert closed["case"]["status"] == "closed"

    build = _make_build(
        service, team["agent"], project, "e2e-build", "v9.9.9", "9" * 64
    )
    _verify_build(service, team["agent"], build["build_id"], "e2e-verify")
    deployed = service.deploy_release(
        team["agent"],
        project,
        payload={
            "build_id": build["build_id"],
            "target_env": "dev",
            "release_level": "R0",
            "deployment_ref": "e2e-deploy",
        },
        idempotency_key="e2e-deploy",
    )
    assert deployed["active_release"]["active_build_id"] == build["build_id"]

    build_v2 = _make_build(
        service, team["agent"], project, "e2e-build-2", "v9.9.10", "8" * 64
    )
    _verify_build(service, team["agent"], build_v2["build_id"], "e2e-verify-2")
    deployed_v2 = service.deploy_release(
        team["agent"],
        project,
        payload={
            "build_id": build_v2["build_id"],
            "target_env": "dev",
            "release_level": "R0",
            "deployment_ref": "e2e-deploy-2",
        },
        idempotency_key="e2e-deploy-2",
    )
    assert deployed_v2["active_release"]["active_build_id"] == build_v2["build_id"]

    rolled_back = service.rollback_release(
        team["agent"],
        project,
        payload={
            "target_build_id": build["build_id"],
            "target_env": "dev",
            "rollback_reason": "deterministic e2e rollback",
            "rollback_ref": "e2e-rollback",
        },
        idempotency_key="e2e-rollback",
    )
    assert rolled_back["active_release"]["active_build_id"] == build["build_id"]
    active = service.get_active_release(team["tester"], project, target_env="dev")
    assert active["active_release"]["active_build_id"] == build["build_id"]

    low = create_skill(service, team, "e2e-skill", "low")
    low = submit_skill(service, team, low, "e2e-skill")
    reviewed = security_review(service, team, low, "e2e-skill", "S1")
    assert reviewed["skill"]["status"] == "active"

    tool = register_tool(service, team, "e2e-tool")
    tool = approve_tool(service, team, tool, "e2e-tool")
    tool_context = make_execution_context(service, team, tag="e2e-tool")
    grant_tool(service, team, tool_context, tool, "e2e-tool")
    invoked = invoke(service, team, tool_context, key="e2e-invoke")
    assert invoked["tool_call"]["ok"] is True
    assert invoked["tool_call"]["tool_key"] == "echo"
    assert json.loads(invoked["tool_call"]["output"])["message"] == "hello"

    governance = setup_governance(service, team, "e2e-gov")
    context, _pool, envelope = budget_context(service, team, "e2e-gov", governance)
    reserved = reserve_with_governance(
        service, team, context, governance, envelope, "e2e-gov-reserve"
    )
    assert reserved["reservation"]["status"] == "reserved"
    report = service.get_quota_usage_report(team["tester"], project, period="monthly")
    assert report["period"] == "monthly"
    assert report["reservations"]["reserved_tokens"] == 100


# ---------------------------------------------------------------------------
# P6-E2E-G-02：外部证据缺失/伪造 CI/旧 SHA/自批 全部阻断
# ---------------------------------------------------------------------------


def test_p6_e2e_g_02_external_protection_forged_ci_old_sha_self_accept(env):
    _database, service, db_url = env
    team = _team(service)
    project = team["project"]["id"]
    task, delivery, _review = mergeable(service, team, "e2e-neg")

    blocked = trusted_gate(service, team["tester"], task, delivery)
    assert blocked["allowed"] is False
    assert {"remote_ci_evidence_required", "branch_protection_unverified"} <= _codes(
        blocked["reasons"]
    )

    record_ci(
        service,
        team["developer"],
        delivery,
        "e2e-local-ci",
        provider="local_deterministic",
    )
    forged = trusted_gate(service, team["tester"], task, delivery)
    assert forged["allowed"] is False
    assert "ci_evidence_forged" in _codes(forged["reasons"])

    record_bp(service, team["governor"], project, "e2e-protected")
    record_ci(service, team["developer"], delivery, "e2e-real-ci", run_id="e2e-run-2")
    allowed = trusted_gate(service, team["tester"], task, delivery)
    assert allowed["allowed"] is True

    stale_base = trusted_gate(
        service, team["tester"], task, delivery, base_sha="e" * 40
    )
    assert "base_sha_mismatch" in _codes(stale_base["reasons"])
    stale_head = trusted_gate(
        service, team["tester"], task, delivery, head_sha="f" * 40
    )
    assert "head_sha_mismatch" in _codes(stale_head["reasons"])

    reviews_before = _count(db_url, "acceptance_reviews")
    self_task, self_attempt = prepare_testing_task(
        service, team, "e2e-self", team["governor"]
    )
    service.create_delivery(
        team["governor"],
        self_task["id"],
        payload=delivery_payload(self_task, self_attempt),
        idempotency_key="e2e-self-delivery",
    )
    with pytest.raises(DomainError) as self_accept:
        service.submit_acceptance_review(
            team["governor"],
            self_task["id"],
            payload=review_payload(self_task, self_attempt),
            idempotency_key="e2e-self-review",
        )
    assert self_accept.value.code == "self_acceptance_forbidden"
    assert self_accept.value.status_code == 403
    assert _count(db_url, "merge_records") == 0
    assert _count(db_url, "acceptance_reviews") == reviews_before


# ---------------------------------------------------------------------------
# 只读报告/账号治理：服务层零审计、跨项目 404、WORKER restricted_test 404
# ---------------------------------------------------------------------------


def test_quota_report_service_readonly_restricted_and_cross_project(env):
    _database, service, db_url = env
    team = _team(service)
    project = team["project"]["id"]
    governance = setup_governance(service, team, "report")
    service.record_quota_usage(
        team["agent"],
        project,
        payload={
            "department_key": "personnel",
            "policy_id": governance["policy"]["policy_id"],
            "agent_roster_id": governance["roster"]["roster_id"],
            "account_entry_id": governance["account"]["entry_id"],
            "model_tier": "D1",
            "units": 3,
            "usage_date": now()[:10],
        },
        idempotency_key="report-usage",
    )
    outsider_result = service.create_actor(
        team["governor"], name="Report Outsider", actor_type="developer"
    )
    outsider_row = outsider_result["actor"]
    outsider = ActorContext(
        outsider_row["id"], outsider_row["actor_type"], outsider_row["name"]
    )
    before = _count(db_url, "audit_events")
    daily = service.get_quota_usage_report(
        team["tester"], project, period="daily", department_key="personnel"
    )
    monthly = service.get_quota_usage_report(team["tester"], project, period="monthly")
    assert daily["ledger"]["units"] == 3
    assert monthly["period_key"] == now()[:7]
    accounts = service.list_account_governance(
        team["tester"], project, status="approved", limit=50, offset=0
    )
    assert len(accounts["items"]) == 1
    assert accounts["items"][0]["status"] == "approved"
    assert _count(db_url, "audit_events") == before

    with pytest.raises(DomainError) as invalid:
        service.get_quota_usage_report(team["tester"], project, period="quarterly")
    assert invalid.value.code == "quota_report_period_invalid"
    assert invalid.value.status_code == 422

    with pytest.raises(DomainError) as cross_report:
        service.get_quota_usage_report(outsider, project, period="daily")
    assert cross_report.value.status_code == 404
    with pytest.raises(DomainError) as cross_accounts:
        service.list_account_governance(outsider, project, limit=50, offset=0)
    assert cross_accounts.value.status_code == 404

    _insert_restricted_artifact(db_url, project, team["governor_row"]["id"], "report")
    with pytest.raises(DomainError) as hidden_report:
        service.get_quota_usage_report(team["worker"], project, period="daily")
    assert hidden_report.value.code == "not_found"
    assert hidden_report.value.status_code == 404
    with pytest.raises(DomainError) as hidden_accounts:
        service.list_account_governance(team["worker"], project, limit=50, offset=0)
    assert hidden_accounts.value.status_code == 404
    assert _count(db_url, "audit_events") == before


# ---------------------------------------------------------------------------
# 治理预留幂等载荷纯度与账号治理参数双重校验
# ---------------------------------------------------------------------------


def test_governance_reserve_idempotency_and_account_validation(env):
    _database, service, db_url = env
    team = _team(service)
    governance = setup_governance(service, team, "idem")
    context, _pool, envelope = budget_context(service, team, "idem", governance)

    audit_before = _count(db_url, "audit_events")
    with pytest.raises(DomainError) as empty_key:
        reserve_with_governance(service, team, context, governance, envelope, "")
    assert empty_key.value.code == "idempotency_key_required"
    assert empty_key.value.status_code == 422
    assert _count(db_url, "budget_reservations") == 0
    assert _count(db_url, "audit_events") == audit_before

    first = reserve_with_governance(
        service, team, context, governance, envelope, "idem-key"
    )
    assert first["reservation"]["status"] == "reserved"
    replay = reserve_with_governance(
        service, team, context, governance, envelope, "idem-key"
    )
    assert replay["reservation"]["id"] == first["reservation"]["id"]

    polluted = reserve_with_governance(
        service,
        team,
        context,
        governance,
        envelope,
        "idem-key",
        idempotency_key="idem-key",
    )
    assert polluted["reservation"]["id"] == first["reservation"]["id"]
    assert _count(db_url, "budget_reservations") == 1

    with pytest.raises(DomainError) as conflict:
        reserve_with_governance(
            service,
            team,
            context,
            governance,
            envelope,
            "idem-key",
            estimated_units=11,
        )
    assert conflict.value.code == "idempotency_conflict"
    assert conflict.value.status_code == 409
    assert _count(db_url, "budget_reservations") == 1


# ---------------------------------------------------------------------------
# P6-GOV-NEG-03：写锁内授权自死锁回归（403 域错误 + 零预留 + 锁外审计）
# ---------------------------------------------------------------------------


def _count_where(db_url, table, where, params=()):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        statement = f"SELECT COUNT(*) FROM {table} WHERE {where}"
        return connection.execute(statement, params).fetchone()[0]


def _rejection_payloads(db_url, action):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        rows = connection.execute(
            "SELECT payload_json FROM audit_events WHERE action = ?", (action,)
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def _assert_forbidden_without_deadlock(
    db_url, call, *, budget_before, forbidden_before
):
    with pytest.raises(DomainError) as excinfo:
        call()

    assert excinfo.value.code == "forbidden"
    assert excinfo.value.status_code == 403
    assert _count(db_url, "budget_reservations") == budget_before
    assert (
        _count_where(db_url, "audit_events", "action = ?", ("auth.forbidden",))
        == forbidden_before
    )
    rejections = _rejection_payloads(db_url, "governance.budget.reserve.rejected")
    assert len(rejections) == 1
    assert rejections[0]["code"] == "forbidden"


def test_p6_gov_neg_03_tester_reserve_forbidden_without_write_lock(env):
    _database, service, db_url = env
    team = _team(service)
    governance = setup_governance(service, team, "neg3t")
    context, _pool, envelope = budget_context(service, team, "neg3t", governance)

    _assert_forbidden_without_deadlock(
        db_url,
        lambda: service.reserve_task_budget_with_governance(
            team["tester"],
            context["task"]["id"],
            payload=governance_payload(governance, context, envelope),
            idempotency_key="neg3t-tester",
        ),
        budget_before=_count(db_url, "budget_reservations"),
        forbidden_before=_count_where(
            db_url, "audit_events", "action = ?", ("auth.forbidden",)
        ),
    )


def test_p6_gov_neg_03_project_role_cap_reserve_forbidden(env):
    _database, service, db_url = env
    team = _team(service)
    governance = setup_governance(service, team, "neg3c")
    context, _pool, envelope = budget_context(service, team, "neg3c", governance)
    project = team["project"]["id"]
    capped = service.create_actor(
        team["governor"], name="Capped Developer", actor_type="developer"
    )["actor"]
    service.add_member(
        team["governor"],
        project,
        actor_id=capped["id"],
        project_role="tester",
        idempotency_key="neg3c-member",
    )
    capped_ctx = ActorContext(capped["id"], capped["actor_type"], capped["name"])

    _assert_forbidden_without_deadlock(
        db_url,
        lambda: service.reserve_task_budget_with_governance(
            capped_ctx,
            context["task"]["id"],
            payload=governance_payload(governance, context, envelope),
            idempotency_key="neg3c-capped",
        ),
        budget_before=_count(db_url, "budget_reservations"),
        forbidden_before=_count_where(
            db_url, "audit_events", "action = ?", ("auth.forbidden",)
        ),
    )


# ---------------------------------------------------------------------------
# 账号治理视图：服务层 status/limit/offset 参数双重校验
# ---------------------------------------------------------------------------


def test_account_governance_parameter_validation(env):
    _database, service, _db_url = env
    team = _team(service)
    project = team["project"]["id"]

    with pytest.raises(DomainError) as bad_status:
        service.list_account_governance(team["tester"], project, status="bogus")
    assert bad_status.value.code == "validation_error"
    assert bad_status.value.status_code == 422
    with pytest.raises(DomainError) as bad_limit:
        service.list_account_governance(team["tester"], project, limit=0)
    assert bad_limit.value.code == "validation_error"
    assert bad_limit.value.status_code == 422
    with pytest.raises(DomainError) as high_limit:
        service.list_account_governance(team["tester"], project, limit=101)
    assert high_limit.value.code == "validation_error"
    assert high_limit.value.status_code == 422
    with pytest.raises(DomainError) as bad_offset:
        service.list_account_governance(team["tester"], project, offset=-1)
    assert bad_offset.value.code == "validation_error"
    assert bad_offset.value.status_code == 422


# ---------------------------------------------------------------------------
# Schema 双重校验
# ---------------------------------------------------------------------------


def test_quota_report_query_schema_validation():
    valid = schemas.QuotaReportQuery(period="daily")
    assert valid.period == "daily"
    assert valid.department_key is None
    assert schemas.QuotaReportQuery(period="monthly", department_key="personnel")
    with pytest.raises(ValidationError):
        schemas.QuotaReportQuery(period="quarterly")
    with pytest.raises(ValidationError):
        schemas.QuotaReportQuery(period="daily", unexpected=True)


# ---------------------------------------------------------------------------
# HTTP：2 条新增只读路由（沙箱 loopback 受限时 skip）
# ---------------------------------------------------------------------------


def test_quota_report_and_accounts_http_routes(monkeypatch):
    from control_plane.api import create_app
    from tests.stage1.asgi_client import SyncASGIClient

    monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-gov-http-", ignore_cleanup_errors=True
    ) as directory:
        url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(url)
        try:
            service = app.state.service
            team = _team(service)
            project = team["project"]["id"]
            governance = setup_governance(service, team, "http")
            service.record_quota_usage(
                team["agent"],
                project,
                payload={
                    "department_key": "personnel",
                    "policy_id": governance["policy"]["policy_id"],
                    "agent_roster_id": governance["roster"]["roster_id"],
                    "account_entry_id": governance["account"]["entry_id"],
                    "model_tier": "D1",
                    "units": 2,
                    "usage_date": now()[:10],
                },
                idempotency_key="http-usage",
            )
            client = SyncASGIClient(app)
            tester_auth = {"Authorization": f"Bearer {team['tester_token']}"}
            outsider_result = service.create_actor(
                team["governor"], name="Http Outsider", actor_type="developer"
            )
            outsider_token = outsider_result["token"]
            outsider_auth = {"Authorization": f"Bearer {outsider_token}"}
            worker_auth = {"Authorization": f"Bearer {team['worker_token']}"}
            before = _count(url, "audit_events")
            try:
                daily = client.get(
                    f"/api/v1/projects/{project}/governance/quota-report",
                    params={"period": "daily", "department_key": "personnel"},
                    headers=tester_auth,
                )
                invalid = client.get(
                    f"/api/v1/projects/{project}/governance/quota-report",
                    params={"period": "quarterly"},
                    headers=tester_auth,
                )
                monthly = client.get(
                    f"/api/v1/projects/{project}/governance/quota-report",
                    params={"period": "monthly"},
                    headers=tester_auth,
                )
                accounts = client.get(
                    f"/api/v1/projects/{project}/governance/accounts",
                    headers=tester_auth,
                )
                cross = client.get(
                    f"/api/v1/projects/{project}/governance/quota-report",
                    params={"period": "daily"},
                    headers=outsider_auth,
                )
                _insert_restricted_artifact(
                    url, project, team["governor_row"]["id"], "http"
                )
                hidden = client.get(
                    f"/api/v1/projects/{project}/governance/accounts",
                    headers=worker_auth,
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

            assert daily.status_code == 200, daily.text
            assert daily.json()["ledger"]["units"] == 2
            assert invalid.status_code == 422, invalid.text
            assert invalid.json()["error"]["code"] == "quota_report_period_invalid"
            assert monthly.status_code == 200, monthly.text
            assert monthly.json()["period"] == "monthly"
            assert accounts.status_code == 200, accounts.text
            assert len(accounts.json()["items"]) == 1
            assert cross.status_code == 404, cross.text
            assert hidden.status_code == 404, hidden.text
            assert _count(url, "audit_events") == before
        finally:
            app.state.database.dispose()