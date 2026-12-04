"""ADR-08 §7 TDD 验收测试：核心共享事务与 MandatoryKernelGuard 失效阻断。

覆盖 P1-ADR08-TX-POS-01（跨模块单事务复合认领与受控合并原子落盘，外部
适配器两阶段围栏）、P1-ADR08-TX-NEG-01（事务中途整笔回滚、同一
``core_transaction`` 内顺序两次 ``begin()`` 阻断、T2 复核失败账本不撕裂）、
P1-ADR08-TX-NEG-02（核心强制服务缺失/真实外键关闭/bypass 标志/未挂载引擎
Fail-Closed，且必须走真实派发入口验证阻断）。

全部临时库用 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine, event
from sqlalchemy import text as sa_text

from control_plane.adapters.boundaries import (
    CancelTerminationReceipt,
    ExecutorCapabilityDescriptor,
    TurnHandle,
    UsageReceipt,
    build_adapter_registry,
    build_default_adapter_registry,
)
from control_plane.api import create_app
from control_plane.db import Database
from control_plane.kernel_guard import (
    KernelUnavailableError,
    MandatoryKernelGuard,
    build_default_kernel_components,
)
from control_plane.service import DomainError, LedgerService


class _LockProbeExecutor:
    """实现 ExecutorAdapterProtocol，并在外部回调中独立写库证明写锁已释放。"""

    def __init__(self, db_path: Path, effects=None):
        self.db_path = str(db_path)
        self.effects = effects
        self.calls: list[str] = []

    def _probe_lock(self) -> None:
        conn = sqlite3.connect(self.db_path, timeout=0.5)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS lock_probe (marker TEXT)")
            conn.execute(
                "INSERT INTO lock_probe (marker) VALUES ('executor')"
            )
            conn.commit()
        finally:
            conn.close()

    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        self._probe_lock()
        self.calls.append("probe_capabilities")
        if self.effects is not None:
            self.effects()
        return ExecutorCapabilityDescriptor(
            executor_kind="codex_cli",
            bound_enforcement_mode="native_hard_cap",
            supports_cancel=True,
            supports_usage_actual=True,
            supports_usage_estimated=True,
        )

    def start_turn(self, req) -> TurnHandle:
        return TurnHandle(
            turn_id="TURN-codex", executor_kind="codex_cli", project_id=req.project_id
        )

    def cancel_turn(self, handle) -> CancelTerminationReceipt:
        return CancelTerminationReceipt(turn_id=handle.turn_id, terminated=True)

    def collect_usage(self, handle) -> UsageReceipt:
        return UsageReceipt(turn_id=handle.turn_id, usage_kind="actual")


class _LockProbeGitCi:
    """实现 GitCiAdapterProtocol，在外部回调中独立写库证明写锁已释放。"""

    def __init__(self, db_path: Path, effects=None):
        self.db_path = str(db_path)
        self.effects = effects
        self.calls: list[str] = []

    def _probe_lock(self, marker: str) -> None:
        conn = sqlite3.connect(self.db_path, timeout=0.5)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS lock_probe (marker TEXT)")
            conn.execute(
                "INSERT INTO lock_probe (marker) VALUES (?)", (marker,)
            )
            conn.commit()
        finally:
            conn.close()

    def inspect_delivery_diff(self, repo_path, base_ref, head_ref) -> dict:
        return {}

    def check_merge_clean(self, repo_path, target_branch, head_ref) -> dict:
        self._probe_lock("git_ci")
        self.calls.append("check_merge_clean")
        if self.effects is not None:
            self.effects()
        return {"clean": True, "conflict_files": []}

    def execute_controlled_merge(
        self, repo_path, target_branch, head_ref, *, expected_base_sha, message
    ) -> dict:
        self._probe_lock("git_ci_merge")
        self.calls.append("execute_controlled_merge")
        return {"merge_sha": "d" * 40}

    def run_or_fetch_ci_checks(self, repo_path, argv, *, timeout_seconds) -> list[dict]:
        return []

    def inspect_branch_protection(self, repo_path, branch) -> dict:
        return {"supported": False, "verified": False}


class _BoomComponent:
    def __init__(self, name: str):
        self.name = name

    def health_check(self):
        raise RuntimeError(f"{self.name} initialization failed")


_TS = "2026-12-03T00:00:00+00:00"
_BUDGET_ENVELOPE = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 1000000,
}


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _build_scenario(root: Path, key: str) -> dict:
    db_path = root / f"{key}.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    database = Database(db_url)
    database.migrate()
    service = LedgerService(database, offline_seconds=30.0, lease_ttl_seconds=60)

    _, gov_token = service.bootstrap_actor("Governor")
    governor = service.authenticate(gov_token)
    developer = service.authenticate(
        service.create_actor(governor, name=f"Dev-{key}", actor_type="developer")["token"]
    )
    agent = service.authenticate(
        service.create_actor(
            governor, name=f"Agent-{key}", actor_type="agent_service"
        )["token"]
    )
    worker = service.authenticate(
        service.create_actor(
            governor, name=f"Worker-{key}", actor_type="worker_service"
        )["token"]
    )

    project = service.create_project(
        governor, name=f"TX Project {key}", description="tx", idempotency_key=f"prj-{key}"
    )["project"]
    for member, role in (
        (developer, "developer"),
        (agent, "agent_service"),
        (worker, "worker_service"),
    ):
        service.add_member(
            governor,
            project["id"],
            actor_id=member.actor_id,
            project_role=role,
            idempotency_key=f"mem-{member.actor_id}-{key}",
        )

    worker_row = service.create_worker(
        worker,
        name=f"wrk-{key}",
        capabilities=["git"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 10240,
            "slots": 2,
        },
        idempotency_key=f"wrk-{key}",
    )["worker"]
    daemon = service.register_worker_instance(
        worker,
        worker_row["id"],
        boot_id=f"boot-{key}",
        capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": 2},
        idempotency_key=f"ins-{key}",
    )["instance"]
    service.heartbeat_instance(
        worker,
        daemon["instance_id"],
        status="online",
        metrics={"cpu_percent": 5.0, "memory_mb": 256, "disk_used_mb": 200},
        idempotency_key=f"beat-{key}",
    )

    created = service.create_task(
        developer,
        project_id=project["id"],
        title=f"Task {key}",
        goal="tx",
        priority="P1",
        difficulty="D3",
        acceptance_criteria=["assert"],
        constraints=["scope"],
        idempotency_key=f"task-{key}",
    )["task"]
    task = service.transition_task(
        developer,
        created["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=created["version"],
        payload={},
        idempotency_key=f"task-ready-{key}",
    )["task"]

    profile = service.create_agent_profile(
        developer,
        project["id"],
        profile_key=f"prf-{key}",
        display_name=f"Profile {key}",
        role_kind="coder",
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        max_concurrent_instances=2,
        idempotency_key=f"prf-{key}",
    )["profile"]
    mandate = service.issue_task_mandate(
        developer,
        task["id"],
        revision_id=task["current_revision_id"],
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        budget_envelope=_BUDGET_ENVELOPE,
        idempotency_key=f"mnd-{key}",
    )["mandate"]
    pool = service.create_budget_pool(
        developer,
        project["id"],
        pool_key=f"pool-{key}",
        max_concurrent_slots=2,
        max_calls=10,
        max_total_tokens=10000,
        max_cost_micros=0,
        enforce_token_cap=True,
        enforce_cost_cap=False,
        idempotency_key=f"pool-{key}",
    )["pool"]
    envelope = service.allocate_task_budget_envelope(
        developer,
        task["id"],
        pool_id=pool["id"],
        mandate_id=mandate["id"],
        parent_envelope_id=None,
        max_concurrent_slots=2,
        max_calls=5,
        max_total_tokens=3000,
        max_cost_micros=0,
        idempotency_key=f"env-{key}",
    )["envelope"]
    agent_instance = service.spawn_agent_instance(
        developer,
        project["id"],
        profile_id=profile["id"],
        node_id=worker_row["id"],
        daemon_instance_id=daemon["instance_id"],
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key=f"spawn-{key}",
    )["agent_instance"]
    session = service.open_agent_session(
        worker,
        agent_instance["id"],
        executor_kind="codex_cli",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key=f"open-{key}",
    )["session"]

    entry_id = f"WPQ-{key}"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        conn.execute(
            "INSERT INTO worker_pool_queue (id, project_id, task_id, revision_id, "
            "revision_no, priority, status, enqueued_at, claimed_lease_id, "
            "claimed_by_worker_id, cancel_reason, requeue_count, last_requeue_reason, "
            "last_requeue_at, created_by, version) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry_id,
                project["id"],
                task["id"],
                task["current_revision_id"],
                task["current_revision_no"],
                "P1",
                "queued",
                _TS,
                None,
                None,
                None,
                0,
                None,
                None,
                developer.actor_id,
                1,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "db_path": db_path,
        "db_url": db_url,
        "database": database,
        "service": service,
        "governor": governor,
        "developer": developer,
        "agent": agent,
        "worker": worker,
        "project": project,
        "task": task,
        "mandate": mandate,
        "pool": pool,
        "envelope": envelope,
        "agent_instance": agent_instance,
        "session": session,
        "worker_id": worker_row["id"],
        "instance_id": daemon["instance_id"],
        "entry_id": entry_id,
    }


def _claim_budget(sc: dict, key: str) -> dict:
    return {
        "envelope_id": sc["envelope"]["id"],
        "mandate_id": sc["mandate"]["id"],
        "expected_mandate_version": sc["mandate"]["mandate_version"],
        "agent_instance_id": sc["agent_instance"]["id"],
        "session_id": sc["session"]["id"],
        "executor_kind": "codex_cli",
        "bound_enforcement_mode": "native_hard_cap",
        "slots": 1,
        "calls": 1,
        "bound_tokens": 1000,
        "bound_cost_micros": 0,
        "idempotency_key": key,
    }


def _attach_probe_registry(sc: dict, executor=None, git_ci=None):
    service = sc["service"]
    default = getattr(service, "adapters", None) or build_default_adapter_registry(service)
    registry = build_adapter_registry(
        executors={"codex_cli": executor or _LockProbeExecutor(sc["db_path"])},
        tool_mcp=default.tool_mcp,
        skills=default.skills,
        git_ci=git_ci or _LockProbeGitCi(sc["db_path"]),
        model_clients=default.model_clients,
    )
    service.adapters = registry
    return registry


def _insert_delivery(sc: dict, delivery_id: str, *, base_sha: str, head_sha: str) -> None:
    conn = sqlite3.connect(str(sc["db_path"]))
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        conn.execute(
            "INSERT INTO git_deliveries (id, project_id, task_id, revision_id, "
            "revision_no, attempt_id, base_sha, head_sha, branch_name, "
            "worktree_ref, changed_files_json, diff_summary, pr_number, pr_url, "
            "submitted_by, delivery_sha256, idempotency_key, created_at) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                delivery_id,
                sc["project"]["id"],
                sc["task"]["id"],
                sc["task"]["current_revision_id"],
                sc["task"]["current_revision_no"],
                "ATT-legacy",
                base_sha,
                head_sha,
                "feat/tx-pos",
                "/tmp/wt",
                "[]",
                "tx delivery",
                None,
                None,
                sc["developer"].actor_id,
                "c" * 64,
                delivery_id.lower(),
                _TS,
            ),
        )
        conn.execute(
            "UPDATE tasks SET lifecycle_status = 'test_passed', "
            "merge_status = 'pending' WHERE id = ?",
            (sc["task"]["id"],),
        )
        conn.commit()
    finally:
        conn.close()


def _merge_payload(sc: dict, *, delivery_id: str, base_sha: str, head_sha: str) -> dict:
    return {
        "expected_revision_no": sc["task"]["current_revision_no"],
        "delivery_id": delivery_id,
        "expected_base_sha": base_sha,
        "head_sha": head_sha,
        "merge_sha": "d" * 40,
        "target_branch": "feat/tx-pos",
        "xingbu_review_ref": "XINGBU-TX-1",
        "xingbu_verdict": "passed",
        "ci_check_summary": "pytest: passed",
        "merge_level": "M1",
        "m3_approval_ref": None,
        "merge_sha256": "e" * 64,
    }


def _assert_rollback_invariants(testcase: unittest.TestCase, sc: dict) -> None:
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT status FROM worker_pool_queue WHERE id = ?",
            (sc["entry_id"],),
        ),
        "queued",
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT active_slots_held FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        ),
        0,
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT reserved_tokens FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        ),
        0,
    )
    testcase.assertEqual(
        _scalar(sc["db_path"], "SELECT COUNT(*) FROM execution_leases"), 0
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
            (sc["task"]["id"],),
        ),
        0,
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT lifecycle_status FROM tasks WHERE id = ?",
            (sc["task"]["id"],),
        ),
        "ready",
    )


def _assert_no_tear_after_t2(testcase: unittest.TestCase, sc: dict) -> None:
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT status FROM worker_pool_queue WHERE id = ?",
            (sc["entry_id"],),
        ),
        "queued",
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT COUNT(*) FROM execution_leases WHERE status = 'active'",
        ),
        0,
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT active_slots_held FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        ),
        0,
    )
    testcase.assertEqual(
        _scalar(
            sc["db_path"],
            "SELECT reserved_tokens FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        ),
        0,
    )
    testcase.assertEqual(
        _scalar(sc["db_path"], "SELECT COUNT(*) FROM merge_records"), 0
    )


class Phase1Adr08KernelTxTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-adr08-tx-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_p1_adr08_tx_pos_01_composite_claim_and_merge(self) -> None:
        sc = _build_scenario(self.root, "pos")
        service = sc["service"]
        try:
            probe = _LockProbeExecutor(sc["db_path"])
            git_ci = _LockProbeGitCi(sc["db_path"])
            _attach_probe_registry(sc, executor=probe, git_ci=git_ci)

            result = service.claim_next_v2(
                sc["worker"],
                sc["instance_id"],
                project_id=sc["project"]["id"],
                ttl_seconds=60,
                max_candidates=5,
                idempotency_key="claim-pos",
                budget=_claim_budget(sc, "brv-pos"),
            )
            claimed = result["claimed"]
            self.assertIsNotNone(claimed)
            self.assertEqual(claimed["lease"]["fencing_token"], 1)
            self.assertEqual(claimed["budget"]["reservation"]["status"], "reserved")
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT status FROM worker_pool_queue WHERE id = ?",
                    (sc["entry_id"],),
                ),
                "claimed",
            )
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                    (sc["pool"]["id"],),
                ),
                1,
            )
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT reserved_tokens FROM budget_pools WHERE id = ?",
                    (sc["pool"]["id"],),
                ),
                1000,
            )
            self.assertEqual(
                _scalar(sc["db_path"], "SELECT COUNT(*) FROM execution_leases"), 1
            )
            self.assertGreaterEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM audit_events WHERE action = 'worker.pool.claimed'",
                ),
                1,
            )
            # 外部执行器回调确实发生，且回调中独立写库成功 => 未持 SQLite 写事务锁。
            self.assertIn("probe_capabilities", probe.calls)
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM lock_probe WHERE marker = 'executor'",
                ),
                1,
            )

            attempt_id = claimed["attempt"]["id"]
            base_sha = "a" * 40
            head_sha = "b" * 40
            delivery_id = "DLV-pos"
            _insert_delivery(sc, delivery_id, base_sha=base_sha, head_sha=head_sha)

            merged = service.register_controlled_merge_v2(
                sc["agent"],
                sc["task"]["id"],
                payload=_merge_payload(
                    sc, delivery_id=delivery_id, base_sha=base_sha, head_sha=head_sha
                ),
                idempotency_key="merge-pos",
            )
            self.assertEqual(merged["task"]["lifecycle_status"], "merged")
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM merge_records WHERE task_id = ?",
                    (sc["task"]["id"],),
                ),
                1,
            )
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT lifecycle_status FROM tasks WHERE id = ?",
                    (sc["task"]["id"],),
                ),
                "merged",
            )
            self.assertGreaterEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM audit_events WHERE action = 'merge.recorded'",
                ),
                1,
            )
            # Git-CI 外部回调在锁外执行并独立写库成功。
            self.assertIn("check_merge_clean", git_ci.calls)
            self.assertGreaterEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM lock_probe WHERE marker = 'git_ci'",
                ),
                1,
            )
            self.assertIsNotNone(attempt_id)
        finally:
            sc["database"].dispose()

    def test_p1_adr08_tx_neg_01_atomic_rollback(self) -> None:
        sc = _build_scenario(self.root, "neg1a")
        service = sc["service"]
        try:
            _attach_probe_registry(sc)
            over_budget = _claim_budget(sc, "brv-over")
            over_budget["calls"] = 999
            with self.assertRaises(DomainError) as ctx:
                service.claim_next_v2(
                    sc["worker"],
                    sc["instance_id"],
                    project_id=sc["project"]["id"],
                    ttl_seconds=60,
                    max_candidates=5,
                    idempotency_key="claim-neg1a",
                    budget=over_budget,
                )
            self.assertIn(ctx.exception.code, {"budget_exceeded", "parent_budget_exceeded"})
            _assert_rollback_invariants(self, sc)
        finally:
            sc["database"].dispose()

    def test_p1_adr08_tx_neg_01_sequential_split_begin_blocked(self) -> None:
        sc = _build_scenario(self.root, "neg1b")
        database = sc["database"]
        try:
            with database.core_transaction():
                with database.session() as session, session.begin():
                    session.execute(sa_text("SELECT 1"))
                with self.assertRaises(DomainError) as ctx:
                    with database.session() as session2, session2.begin():
                        session2.execute(sa_text("SELECT 1"))
            self.assertEqual(
                ctx.exception.code, "nested_split_transaction_detected"
            )
            self.assertEqual(ctx.exception.status_code, 500)
        finally:
            database.dispose()

    def test_p1_adr08_tx_neg_01_t2_recheck_failure_no_tear(self) -> None:
        sc = _build_scenario(self.root, "neg1d")
        service = sc["service"]

        def revoke_mandate() -> None:
            conn = sqlite3.connect(str(sc["db_path"]), timeout=5)
            try:
                conn.execute(
                    "UPDATE task_mandates SET status = 'revoked' WHERE id = ?",
                    (sc["mandate"]["id"],),
                )
                conn.commit()
            finally:
                conn.close()

        try:
            _attach_probe_registry(
                sc, executor=_LockProbeExecutor(sc["db_path"], effects=revoke_mandate)
            )
            with self.assertRaises(DomainError) as ctx:
                service.claim_next_v2(
                    sc["worker"],
                    sc["instance_id"],
                    project_id=sc["project"]["id"],
                    ttl_seconds=60,
                    max_candidates=5,
                    idempotency_key="claim-neg1d",
                    budget=_claim_budget(sc, "brv-neg1d"),
                )
            self.assertEqual(ctx.exception.code, "mandate_revoked")
            _assert_no_tear_after_t2(self, sc)
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM audit_events "
                    "WHERE action = 'worker.pool.claimed'",
                ),
                0,
            )
        finally:
            sc["database"].dispose()

    def test_p1_adr08_tx_merge_t2_recheck_failure_no_tear(self) -> None:
        sc = _build_scenario(self.root, "neg1e")
        service = sc["service"]

        def advance_revision() -> None:
            conn = sqlite3.connect(str(sc["db_path"]), timeout=5)
            try:
                conn.execute(
                    "UPDATE tasks SET current_revision_no = current_revision_no + 1 "
                    "WHERE id = ?",
                    (sc["task"]["id"],),
                )
                conn.commit()
            finally:
                conn.close()

        try:
            _attach_probe_registry(
                sc, git_ci=_LockProbeGitCi(sc["db_path"], effects=advance_revision)
            )
            service.claim_next_v2(
                sc["worker"],
                sc["instance_id"],
                project_id=sc["project"]["id"],
                ttl_seconds=60,
                max_candidates=5,
                idempotency_key="claim-neg1e",
                budget=_claim_budget(sc, "brv-neg1e"),
            )
            base_sha = "a" * 40
            head_sha = "b" * 40
            delivery_id = "DLV-neg1e"
            _insert_delivery(sc, delivery_id, base_sha=base_sha, head_sha=head_sha)
            with self.assertRaises(DomainError) as ctx:
                service.register_controlled_merge_v2(
                    sc["agent"],
                    sc["task"]["id"],
                    payload=_merge_payload(
                        sc,
                        delivery_id=delivery_id,
                        base_sha=base_sha,
                        head_sha=head_sha,
                    ),
                    idempotency_key="merge-neg1e",
                )
            self.assertEqual(ctx.exception.code, "stale_revision")
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM merge_records WHERE task_id = ?",
                    (sc["task"]["id"],),
                ),
                0,
            )
            self.assertEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT lifecycle_status FROM tasks WHERE id = ?",
                    (sc["task"]["id"],),
                ),
                "test_passed",
            )
        finally:
            sc["database"].dispose()

    def test_p1_adr08_tx_neg_02_mandatory_kernel_fail_closed(self) -> None:
        sc = _build_scenario(self.root, "neg2")
        service = sc["service"]
        try:
            components = service.kernel_components()
            report = service.verify_mandatory_kernel(components=components)
            self.assertTrue(report["ready"])

            missing_budget = {
                k: v for k, v in components.items() if k != "budget_engine"
            }
            with self.assertRaises(KernelUnavailableError) as ctx:
                service.verify_mandatory_kernel(components=missing_budget)
            self.assertEqual(ctx.exception.code, "mandatory_service_unavailable")
            self.assertEqual(ctx.exception.component, "budget_engine")

            bad_rbac = dict(components)
            bad_rbac["rbac_mandate"] = _BoomComponent("rbac_mandate")
            with self.assertRaises(KernelUnavailableError) as ctx:
                service.verify_mandatory_kernel(components=bad_rbac)
            self.assertEqual(ctx.exception.component, "rbac_mandate")

            missing_merge = {
                k: v for k, v in components.items() if k != "merge_gate"
            }
            with self.assertRaises(KernelUnavailableError) as ctx:
                service.verify_mandatory_kernel(components=missing_merge)
            self.assertEqual(ctx.exception.component, "merge_gate")

            with self.assertRaises(KernelUnavailableError) as ctx:
                service.verify_mandatory_kernel(
                    components=components,
                    security_flags={"bypass_mandate": True},
                )
            self.assertEqual(
                ctx.exception.code, "security_invariant_bypass_forbidden"
            )

            os.environ["IMPERIAL_DISABLE_BUDGET"] = "1"
            try:
                with self.assertRaises(KernelUnavailableError) as ctx:
                    service.verify_mandatory_kernel(components=components)
                self.assertEqual(
                    ctx.exception.code, "security_invariant_bypass_forbidden"
                )
            finally:
                del os.environ["IMPERIAL_DISABLE_BUDGET"]

            with self.assertRaises(KernelUnavailableError) as ctx:
                service.verify_mandatory_kernel(
                    components=components,
                    required_components=(
                        "database_integrity",
                        "auth_identity",
                        "event_engine",
                    ),
                )
            self.assertEqual(ctx.exception.component, "event_engine")

            bad_app_db = self.root / "bad-app.db"
            with self.assertRaises(KernelUnavailableError) as ctx:
                create_app(
                    f"sqlite:///{bad_app_db.as_posix()}", kernel_components={}
                )
            self.assertEqual(ctx.exception.code, "mandatory_service_unavailable")
            bad_app_db.unlink()

            bypass_app_db = self.root / "bypass-app.db"
            with self.assertRaises(KernelUnavailableError) as ctx:
                create_app(
                    f"sqlite:///{bypass_app_db.as_posix()}",
                    security_flags={"disable_auth": True},
                )
            self.assertEqual(
                ctx.exception.code, "security_invariant_bypass_forbidden"
            )
            bypass_app_db.unlink()

            # 真实 SQLite 连接关闭外键：真实 PRAGMA foreign_keys 返回 0 即阻断。
            off_engine = create_engine(
                sc["db_url"], connect_args={"check_same_thread": False}
            )

            @event.listens_for(off_engine, "connect")
            def _force_off(dbapi_connection, _record):
                dbapi_connection.execute("PRAGMA foreign_keys=OFF")

            fake_db = SimpleNamespace(engine=off_engine, url=sc["db_url"])
            guard = MandatoryKernelGuard(
                fake_db,
                components=build_default_kernel_components(sc["database"]),
                adapters=None,
            )
            try:
                with self.assertRaises(KernelUnavailableError) as ctx:
                    guard.verify_ready()
                self.assertEqual(ctx.exception.code, "mandatory_service_unavailable")
                self.assertEqual(ctx.exception.component, "database_integrity")
            finally:
                off_engine.dispose()
        finally:
            sc["database"].dispose()

    def test_p1_adr08_tx_neg_02_dispatch_entries_gated(self) -> None:
        sc = _build_scenario(self.root, "neg2b")
        service = sc["service"]
        try:
            _attach_probe_registry(sc)
            os.environ["IMPERIAL_DISABLE_BUDGET"] = "1"
            try:
                with self.assertRaises(KernelUnavailableError) as ctx:
                    service.claim_next(
                        sc["worker"],
                        sc["instance_id"],
                        project_id=sc["project"]["id"],
                        ttl_seconds=60,
                        max_candidates=5,
                        idempotency_key="gated-claim",
                    )
                self.assertEqual(
                    ctx.exception.code, "security_invariant_bypass_forbidden"
                )
                with self.assertRaises(KernelUnavailableError) as ctx:
                    service.claim_next_v2(
                        sc["worker"],
                        sc["instance_id"],
                        project_id=sc["project"]["id"],
                        ttl_seconds=60,
                        max_candidates=5,
                        idempotency_key="gated-claim-v2",
                        budget=_claim_budget(sc, "brv-gated"),
                    )
                self.assertEqual(
                    ctx.exception.code, "security_invariant_bypass_forbidden"
                )
            finally:
                del os.environ["IMPERIAL_DISABLE_BUDGET"]
            _assert_rollback_invariants(self, sc)

            missing_merge_components = {
                k: v
                for k, v in service.kernel_components().items()
                if k != "merge_gate"
            }
            service._kernel_guard = MandatoryKernelGuard(
                service.database,
                components=missing_merge_components,
                adapters=getattr(service, "adapters", None),
            )
            base_sha = "a" * 40
            head_sha = "b" * 40
            delivery_id = "DLV-gated"
            _insert_delivery(sc, delivery_id, base_sha=base_sha, head_sha=head_sha)
            with self.assertRaises(KernelUnavailableError) as ctx:
                service.register_controlled_merge_v2(
                    sc["agent"],
                    sc["task"]["id"],
                    payload=_merge_payload(
                        sc,
                        delivery_id=delivery_id,
                        base_sha=base_sha,
                        head_sha=head_sha,
                    ),
                    idempotency_key="merge-gated",
                )
            self.assertEqual(ctx.exception.code, "mandatory_service_unavailable")
            self.assertEqual(ctx.exception.component, "merge_gate")
            self.assertEqual(
                _scalar(sc["db_path"], "SELECT COUNT(*) FROM merge_records"), 0
            )
        finally:
            sc["database"].dispose()


if __name__ == "__main__":
    unittest.main()