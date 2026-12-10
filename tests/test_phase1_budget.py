"""Phase 1 Slice 3 TDD 验收测试：契约第 3 节「③ 多维原子预算契约」
（P1-BDG-POS-01, P1-BDG-NEG-01/02/03/04）与派单指定补充覆盖。

全部使用 tempfile 隔离临时 SQLite 数据库，零仓库写入。
"""
from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService


_BUDGET = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 1000000,
}


class Phase1BudgetEngineContractTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-budget-", ignore_cleanup_errors=True
        )
        self.db_path = Path(self._tmp.name) / "ledger.db"
        self.db_url = f"sqlite:///{self.db_path.as_posix()}"
        self.database = Database(self.db_url)
        self.database.migrate()
        self.service = LedgerService(
            self.database, offline_seconds=30.0, lease_ttl_seconds=60
        )

        _, gov_token = self.service.bootstrap_actor("Governor")
        self.governor = self.service.authenticate(gov_token)
        self.developer = self.service.authenticate(
            self.service.create_actor(
                self.governor, name="Developer", actor_type="developer"
            )["token"]
        )
        self.tester = self.service.authenticate(
            self.service.create_actor(
                self.governor, name="Tester", actor_type="tester"
            )["token"]
        )
        self.agent = self.service.authenticate(
            self.service.create_actor(
                self.governor, name="Agent", actor_type="agent_service"
            )["token"]
        )
        self.worker = self.service.authenticate(
            self.service.create_actor(
                self.governor, name="Worker", actor_type="worker_service"
            )["token"]
        )

        self.project_a = self.service.create_project(
            self.governor,
            name="Budget Project",
            description="Budget engine slice project",
            idempotency_key="bdg-prj-a",
        )["project"]
        for member, role in (
            (self.developer, "developer"),
            (self.tester, "tester"),
            (self.agent, "agent_service"),
            (self.worker, "worker_service"),
        ):
            self.service.add_member(
                self.governor,
                self.project_a["id"],
                actor_id=member.actor_id,
                project_role=role,
                idempotency_key=f"bdg-mem-{member.actor_id}",
            )

    def tearDown(self) -> None:
        self.database.dispose()

    # ------------------------------------------------------------------
    # helpers（与既有 Phase 1 套件同构）
    # ------------------------------------------------------------------

    def _create_online_node(
        self, name: str, *, slots: int = 2, boot_id: str = "boot-1"
    ) -> tuple[dict, dict]:
        worker_row = self.service.create_worker(
            self.worker,
            name=name,
            capabilities=["git", "python"],
            resource_limits={
                "cpu_percent": 80,
                "memory_mb": 8192,
                "disk_mb": 10240,
                "slots": slots,
            },
            idempotency_key=f"wrk-{name}",
        )["worker"]
        daemon_row = self.service.register_worker_instance(
            self.worker,
            worker_row["id"],
            boot_id=boot_id,
            capabilities=["git", "python"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": slots},
            idempotency_key=f"ins-{name}-{boot_id}",
        )["instance"]
        self.service.heartbeat_instance(
            self.worker,
            daemon_row["instance_id"],
            status="online",
            metrics={"cpu_percent": 5.0, "memory_mb": 256, "disk_used_mb": 200},
            idempotency_key=f"beat-{name}-{boot_id}",
        )
        return worker_row, daemon_row

    def _create_ready_task(
        self, project: dict, key: str, title: str = "Budget task", *, actor=None
    ) -> dict:
        actor = actor or self.developer
        created = self.service.create_task(
            actor,
            project_id=project["id"],
            title=title,
            goal="Verify budget engine slice",
            priority="P1",
            difficulty="D3",
            acceptance_criteria=["deterministic assertion"],
            constraints=["no cross-slice overreach"],
            idempotency_key=f"task-{key}",
        )["task"]
        return self.service.transition_task(
            actor,
            created["id"],
            transition="ready",
            expected_lifecycle_status="draft",
            expected_version=created["version"],
            payload={},
            idempotency_key=f"task-ready-{key}",
        )["task"]

    def _create_profile(self, key: str) -> dict:
        return self.service.create_agent_profile(
            self.developer,
            self.project_a["id"],
            profile_key=key,
            display_name=f"Budget Profile {key}",
            role_kind="coder",
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=2,
            idempotency_key=f"prf-{key}",
        )["profile"]

    def _issue(self, actor, task: dict, *, key: str) -> dict:
        return self.service.issue_task_mandate(
            actor,
            task["id"],
            revision_id=task["current_revision_id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=_BUDGET,
            idempotency_key=key,
        )["mandate"]

    def _spawn_open(
        self, wrk: dict, ins: dict, prf: dict, task: dict, mnd: dict, key: str
    ) -> tuple[dict, dict]:
        ain = self.service.spawn_agent_instance(
            self.developer,
            self.project_a["id"],
            profile_id=prf["id"],
            node_id=wrk["id"],
            daemon_instance_id=ins["instance_id"],
            bound_task_id=task["id"],
            bound_mandate_id=mnd["id"],
            idempotency_key=f"spawn-{key}",
        )["agent_instance"]
        ses = self.service.open_agent_session(
            self.worker,
            ain["id"],
            executor_kind="codex_cli",
            task_id=task["id"],
            mandate_id=mnd["id"],
            idempotency_key=f"open-{key}",
        )["session"]
        return ain, ses

    def _pool(
        self,
        key: str,
        *,
        slots: int = 2,
        calls: int = 10,
        tokens: int = 10000,
        cost: int = 0,
        enforce_token: bool = True,
        enforce_cost: bool = False,
    ) -> dict:
        return self.service.create_budget_pool(
            self.developer,
            self.project_a["id"],
            pool_key=key,
            max_concurrent_slots=slots,
            max_calls=calls,
            max_total_tokens=tokens,
            max_cost_micros=cost,
            enforce_token_cap=enforce_token,
            enforce_cost_cap=enforce_cost,
            idempotency_key=f"pool-{key}",
        )["pool"]

    def _envelope(
        self,
        key: str,
        task: dict,
        mnd: dict,
        pool: dict,
        *,
        parent_id: str | None = None,
        slots: int = 2,
        calls: int = 5,
        tokens: int = 3000,
        cost: int = 0,
    ) -> dict:
        return self.service.allocate_task_budget_envelope(
            self.developer,
            task["id"],
            pool_id=pool["id"],
            mandate_id=mnd["id"],
            parent_envelope_id=parent_id,
            max_concurrent_slots=slots,
            max_calls=calls,
            max_total_tokens=tokens,
            max_cost_micros=cost,
            idempotency_key=f"env-{key}",
        )["envelope"]

    def _reserve(
        self,
        env: dict,
        mnd: dict,
        ain: dict,
        ses: dict,
        *,
        tokens: int,
        slots: int = 1,
        calls: int = 1,
        cost: int = 0,
        mode: str = "native_hard_cap",
        lease_id: str | None = None,
        key: str,
    ) -> dict:
        return self.service.reserve_budget(
            self.agent,
            envelope_id=env["id"],
            mandate_id=mnd["id"],
            expected_mandate_version=mnd["mandate_version"],
            agent_instance_id=ain["id"],
            session_id=ses["id"],
            lease_id=lease_id,
            attempt_id=None,
            executor_kind="codex_cli",
            bound_enforcement_mode=mode,
            slots=slots,
            calls=calls,
            bound_tokens=tokens,
            bound_cost_micros=cost,
            idempotency_key=key,
        )["reservation"]

    def _assert_domain_error(
        self, code: str, status_code: int, fn
    ) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status_code, status_code)
        return ctx.exception

    def _scalar(self, sql: str, params: tuple = ()) -> object:
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            return conn.execute(sql, params).fetchone()[0]

    def _active_lease_id(self, task_id: str) -> str:
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            row = conn.execute(
                "SELECT lease_id FROM execution_leases "
                "WHERE task_id=? AND status='active' ORDER BY lease_id",
                (task_id,),
            ).fetchone()
        self.assertIsNotNone(row)
        return row[0]

    def _setup_chain(
        self, key: str, *, pool_tokens: int = 10000, root_tokens: int = 3000
    ):
        pool = self._pool(key, tokens=pool_tokens)
        root_task = self._create_ready_task(self.project_a, f"{key}-root")
        root_mnd = self._issue(self.developer, root_task, key=f"{key}-root-mnd")
        root_env = self._envelope(
            f"{key}-root", root_task, root_mnd, pool, tokens=root_tokens
        )
        return pool, root_task, root_mnd, root_env

    # ------------------------------------------------------------------
    # §3.6 契约验收矩阵
    # ------------------------------------------------------------------

    def test_p1_bdg_pos_01_reserve_settle_idempotent_rollup(self) -> None:
        """P1-BDG-POS-01: 预留-派发-结算-幂等重放；沿叶子->根逐层归集且池仅计 1 次。"""
        pool, _root_task, _root_mnd, root_env = self._setup_chain("pos01", pool_tokens=10000, root_tokens=6000)
        child_task = self._create_ready_task(self.project_a, "pos01-child")
        child_mnd = self._issue(self.developer, child_task, key="pos01-child-mnd")
        child_env = self._envelope(
            "pos01-child", child_task, child_mnd, pool,
            parent_id=root_env["id"], tokens=3000,
        )
        # 划拨子信封本身不在 budget_pools 产生消耗扣费
        self.assertEqual(
            self._scalar("SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)), 0
        )
        self.assertEqual(
            self._scalar("SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)), 0
        )

        wrk, ins = self._create_online_node("wrk-pos01", slots=2, boot_id="b1")
        prf = self._create_profile("coder-pos01")
        ain, ses = self._spawn_open(wrk, ins, prf, child_task, child_mnd, "pos01")
        res = self._reserve(child_env, child_mnd, ain, ses, tokens=2000, key="res-pos01")
        self.assertEqual(res["status"], "reserved")
        self.assertEqual(res["active_slot_held"], 1)
        self.service.mark_reservation_dispatched(
            self.agent, res["id"], idempotency_key="disp-pos01"
        )
        first = self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="actual",
            actual_calls=1,
            actual_tokens=1200,
            evidence_ref="receipt://codex/turn-completed",
            idempotency_key="settle-pos01",
        )
        second = self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="actual",
            actual_calls=1,
            actual_tokens=1200,
            evidence_ref="receipt://codex/turn-completed",
            idempotency_key="settle-pos01",
        )
        self.assertEqual(first, second)
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM task_budget_envelopes WHERE id=?",
                (child_env["id"],),
            ),
            1200,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM task_budget_envelopes WHERE id=?",
                (root_env["id"],),
            ),
            1200,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            1200,
        )
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM task_budget_envelopes WHERE id=?",
                (child_env["id"],),
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM task_budget_envelopes WHERE id=?",
                (root_env["id"],),
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slot_held FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            0,
        )

    def test_p1_bdg_neg_01_concurrent_double_reserve_one_exceeded(self) -> None:
        """P1-BDG-NEG-01: 双并发竞争同一预算，整笔拒绝超限方，失败方零残留。"""
        pool, task, mnd, env = self._setup_chain("neg01", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-neg01", slots=4, boot_id="b1")
        prf = self._create_profile("coder-neg01")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "neg01")

        contestants = 2
        databases = [Database(self.db_url) for _ in range(contestants)]
        services = [
            LedgerService(db, offline_seconds=30.0, lease_ttl_seconds=60)
            for db in databases
        ]
        barrier = threading.Barrier(contestants)
        results: list[tuple[str, float, float]] = []

        def contender(idx: int) -> None:
            try:
                barrier.wait(timeout=20)
                started = time.monotonic()
                try:
                    services[idx].reserve_budget(
                        self.agent,
                        envelope_id=env["id"],
                        mandate_id=mnd["id"],
                        expected_mandate_version=mnd["mandate_version"],
                        agent_instance_id=ain["id"],
                        session_id=ses["id"],
                        executor_kind="codex_cli",
                        bound_enforcement_mode="native_hard_cap",
                        slots=1,
                        calls=1,
                        bound_tokens=700,
                        idempotency_key=f"res-neg01-race-{idx}",
                    )
                    code = "ok"
                except DomainError as exc:
                    code = exc.code
                except Exception as exc:  # noqa: BLE001 - 竞争环境记录原始异常类型
                    code = type(exc).__name__
                ended = time.monotonic()
                results.append((code, started, ended))
            except Exception as exc:  # noqa: BLE001 - 屏障异常也要落结果
                results.append((type(exc).__name__, 0.0, 0.0))

        try:
            threads = [
                threading.Thread(target=contender, args=(i,))
                for i in range(contestants)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=40)
            for thread in threads:
                self.assertFalse(thread.is_alive())
        finally:
            for db in databases:
                db.dispose()

        self.assertEqual(len(results), contestants)
        self.assertEqual(sum(1 for r in results if r[0] == "ok"), 1)
        self.assertEqual(
            sum(1 for r in results if r[0] == "budget_exceeded"), contestants - 1
        )
        overlaps = sum(
            1
            for i in range(contestants)
            for j in range(i + 1, contestants)
            if results[i][1] < results[j][2] and results[j][1] < results[i][2]
        )
        self.assertGreaterEqual(overlaps, 1)
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            1,
        )
        self.assertEqual(
            self._scalar(
                "SELECT reserved_calls FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            1,
        )
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            700,
        )

    def test_p1_bdg_neg_02_unenforceable_bound_blocked(self) -> None:
        """P1-BDG-NEG-02: unenforceable 保守上界在调用发出前被确定性拒绝。"""
        pool, task, mnd, env = self._setup_chain("neg02", pool_tokens=5000, root_tokens=5000)
        wrk, ins = self._create_online_node("wrk-neg02", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg02")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "neg02")
        self._assert_domain_error(
            "budget_bound_unenforceable",
            409,
            lambda: self._reserve(
                env, mnd, ain, ses, tokens=100, mode="unenforceable", key="res-neg02"
            ),
        )
        self.assertEqual(self._scalar("SELECT COUNT(*) FROM budget_reservations"), 0)
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )

    def test_p1_bdg_neg_03_dispatched_release_blocked_conservative_hold(self) -> None:
        """P1-BDG-NEG-03: 已派发禁止直接释放，未知消耗保守占用并阻断新预留。"""
        pool, task, mnd, env = self._setup_chain("neg03", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-neg03", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg03")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "neg03")
        res = self._reserve(env, mnd, ain, ses, tokens=900, key="res-neg03")
        self.service.mark_reservation_dispatched(
            self.agent, res["id"], idempotency_key="disp-neg03"
        )
        # ① 已发出未知消耗禁止直接释放
        self._assert_domain_error(
            "reservation_already_dispatched",
            409,
            lambda: self.service.release_budget_reservation(
                self.agent, res["id"], reason="unknown", idempotency_key="rel-neg03"
            ),
        )
        # ② 确认进程终止后转保守占用并释放执行槽
        self.service.hold_unknown_usage(
            self.agent,
            res["id"],
            process_terminated_verified=True,
            reason="crash-after-dispatch",
            idempotency_key="hold-neg03",
        )
        self.assertEqual(
            self._scalar(
                "SELECT status FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            "conservative_held",
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slot_held FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            900,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        # ③ 缺失对账证据确定性拒绝
        self._assert_domain_error(
            "reconciliation_evidence_required",
            422,
            lambda: self.service.reconcile_conservative_hold(
                self.agent,
                res["id"],
                resolution="reconciled_settled",
                verified_calls=1,
                verified_tokens=0,
                verified_cost_micros=0,
                evidence_ref="",
                evidence_sha256="a" * 64,
                idempotency_key="rec-neg03",
            ),
        )
        # ④ 剩余可用额度不足，阻断新预留
        self._assert_domain_error(
            "budget_conservative_hold_blocked",
            409,
            lambda: self._reserve(env, mnd, ain, ses, tokens=200, key="res-neg03-2"),
        )

    def test_p1_bdg_neg_04_parent_exceeded_and_idempotency_conflict(self) -> None:
        """P1-BDG-NEG-04: 子信封上限拒绝突破父信封，幂等键异构重放拒绝。"""
        pool, _root_task, _root_mnd, root_env = self._setup_chain("neg04", pool_tokens=8000, root_tokens=3000)
        child_task = self._create_ready_task(self.project_a, "neg04-child")
        child_mnd = self._issue(self.developer, child_task, key="neg04-child-mnd")
        child_env = self._envelope(
            "neg04-child", child_task, child_mnd, pool,
            parent_id=root_env["id"], tokens=3000,
        )
        wrk, ins = self._create_online_node("wrk-neg04", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg04")
        ain, ses = self._spawn_open(wrk, ins, prf, child_task, child_mnd, "neg04")
        self._assert_domain_error(
            "parent_budget_exceeded",
            409,
            lambda: self._reserve(
                child_env, child_mnd, ain, ses, tokens=3500, key="res-neg04a"
            ),
        )
        res = self._reserve(child_env, child_mnd, ain, ses, tokens=600, key="res-neg04b")
        self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="actual",
            actual_calls=1,
            actual_tokens=500,
            evidence_ref="receipt://neg04/1",
            idempotency_key="settle-neg04",
        )
        self._assert_domain_error(
            "idempotency_conflict",
            409,
            lambda: self.service.settle_budget_reservation(
                self.agent,
                res["id"],
                usage_kind="actual",
                actual_calls=1,
                actual_tokens=400,
                evidence_ref="receipt://neg04/1",
                idempotency_key="settle-neg04",
            ),
        )

    # ------------------------------------------------------------------
    # 派单指定补充覆盖
    # ------------------------------------------------------------------

    def test_release_before_dispatch_returns_reserved(self) -> None:
        """dispatch_committed=0 的预留可正常释放，全部预留量返还可用池。"""
        pool, task, mnd, env = self._setup_chain("rel-ok", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-rel-ok", slots=2, boot_id="b1")
        prf = self._create_profile("coder-rel-ok")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "rel-ok")
        res = self._reserve(env, mnd, ain, ses, tokens=300, key="res-rel-ok")
        released = self.service.release_budget_reservation(
            self.agent, res["id"], reason="plan_changed", idempotency_key="rel-ok"
        )["reservation"]
        self.assertEqual(released["status"], "released")
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slot_held FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            0,
        )

    def test_hold_unknown_without_termination_keeps_slot_frozen(self) -> None:
        """未知消耗在进程终止未确认时保持执行槽冻结，预算全额转保守占用。"""
        pool, task, mnd, env = self._setup_chain("hold-freeze", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-hold-freeze", slots=2, boot_id="b1")
        prf = self._create_profile("coder-hold-freeze")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "hold-freeze")
        res = self._reserve(env, mnd, ain, ses, tokens=400, key="res-hold-freeze")
        self.service.mark_reservation_dispatched(
            self.agent, res["id"], idempotency_key="disp-hold-freeze"
        )
        self.service.hold_unknown_usage(
            self.agent,
            res["id"],
            process_terminated_verified=False,
            reason="process-still-running",
            idempotency_key="hold-freeze",
        )
        self.assertEqual(
            self._scalar(
                "SELECT status FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            "conservative_held",
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slot_held FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            1,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            1,
        )
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            400,
        )
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )

    def test_reconcile_to_settled_and_released(self) -> None:
        """凭完整对账证据将保守占用转 reconciled_settled / reconciled_released。"""
        pool, task, mnd, env = self._setup_chain("rec", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-rec", slots=4, boot_id="b1")
        prf = self._create_profile("coder-rec")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "rec")
        res_a = self._reserve(env, mnd, ain, ses, tokens=500, key="res-rec-a")
        self.service.mark_reservation_dispatched(
            self.agent, res_a["id"], idempotency_key="disp-rec-a"
        )
        self.service.hold_unknown_usage(
            self.agent,
            res_a["id"],
            process_terminated_verified=True,
            reason="crash-a",
            idempotency_key="hold-rec-a",
        )
        settled_view = self.service.reconcile_conservative_hold(
            self.agent,
            res_a["id"],
            resolution="reconciled_settled",
            verified_calls=1,
            verified_tokens=300,
            verified_cost_micros=0,
            evidence_ref="vendor://usage/2026-12",
            evidence_sha256="b" * 64,
            idempotency_key="rec-settle-a",
        )["reservation"]
        self.assertEqual(settled_view["status"], "reconciled_settled")
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            300,
        )
        self.assertEqual(
            self._scalar(
                "SELECT actual_tokens FROM budget_reservations WHERE id=?", (res_a["id"],)
            ),
            300,
        )
        res_b = self._reserve(env, mnd, ain, ses, tokens=100, key="res-rec-b")
        self.service.mark_reservation_dispatched(
            self.agent, res_b["id"], idempotency_key="disp-rec-b"
        )
        self.service.hold_unknown_usage(
            self.agent,
            res_b["id"],
            process_terminated_verified=True,
            reason="crash-b",
            idempotency_key="hold-rec-b",
        )
        released_view = self.service.reconcile_conservative_hold(
            self.agent,
            res_b["id"],
            resolution="reconciled_released",
            verified_calls=0,
            verified_tokens=0,
            verified_cost_micros=0,
            evidence_ref="vendor://usage/2026-12-b",
            evidence_sha256="c" * 64,
            idempotency_key="rec-release-b",
        )["reservation"]
        self.assertEqual(released_view["status"], "reconciled_released")
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            300,
        )

    def test_recover_dangling_reservations_both_branches(self) -> None:
        """租约吊销后按 dispatch_committed 分流 released / conservative_held。"""
        pool, task, mnd, env = self._setup_chain("recov", pool_tokens=2000, root_tokens=2000)
        wrk, ins = self._create_online_node("wrk-recov", slots=4, boot_id="b1")
        prf = self._create_profile("coder-recov")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "recov")
        self.service.acquire_lease(
            self.worker,
            task["id"],
            worker_id=wrk["id"],
            worker_instance_id=ins["instance_id"],
            revision_id=task["current_revision_id"],
            ttl_seconds=60,
            idempotency_key="lsn-recov-a",
            agent_instance_id=ain["id"],
            session_id=ses["id"],
        )
        lease_a = self._active_lease_id(task["id"])
        res_a = self._reserve(
            env, mnd, ain, ses, tokens=300, lease_id=lease_a, key="res-recov-a"
        )
        self.service.revoke_lease(
            self.developer, lease_a, reason="worker_offline", idempotency_key="rvk-a"
        )
        report = self.service.recover_dangling_reservations(self.governor)
        self.assertIn(res_a["id"], report["released"])
        self.assertEqual(
            self._scalar(
                "SELECT status FROM budget_reservations WHERE id=?", (res_a["id"],)
            ),
            "released",
        )
        self.service.acquire_lease(
            self.worker,
            task["id"],
            worker_id=wrk["id"],
            worker_instance_id=ins["instance_id"],
            revision_id=task["current_revision_id"],
            ttl_seconds=60,
            idempotency_key="lsn-recov-b",
            agent_instance_id=ain["id"],
            session_id=ses["id"],
        )
        lease_b = self._active_lease_id(task["id"])
        res_b = self._reserve(
            env, mnd, ain, ses, tokens=200, lease_id=lease_b, key="res-recov-b"
        )
        self.service.mark_reservation_dispatched(
            self.agent, res_b["id"], idempotency_key="disp-recov-b"
        )
        self.service.revoke_lease(
            self.developer, lease_b, reason="worker_offline", idempotency_key="rvk-b"
        )
        report2 = self.service.recover_dangling_reservations(self.governor)
        self.assertIn(res_b["id"], report2["conservative_held"])
        self.assertEqual(
            self._scalar(
                "SELECT status FROM budget_reservations WHERE id=?", (res_b["id"],)
            ),
            "conservative_held",
        )
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            200,
        )
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )

    def test_overrun_recorded_blocks_future_reservations(self) -> None:
        """真实超支如实记账 overrun_recorded=1，超限值保留并阻断后续预留。"""
        pool, task, mnd, env = self._setup_chain("ovr", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-ovr", slots=2, boot_id="b1")
        prf = self._create_profile("coder-ovr")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "ovr")
        res = self._reserve(env, mnd, ain, ses, tokens=500, key="res-ovr")
        self.service.mark_reservation_dispatched(
            self.agent, res["id"], idempotency_key="disp-ovr"
        )
        settled = self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="actual",
            actual_calls=1,
            actual_tokens=800,
            evidence_ref="receipt://ovr/1",
            idempotency_key="settle-ovr",
        )["reservation"]
        self.assertEqual(settled["overrun_recorded"], 1)
        self.assertEqual(settled["actual_tokens"], 800)
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            800,
        )
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self._assert_domain_error(
            "budget_exceeded",
            409,
            lambda: self._reserve(env, mnd, ain, ses, tokens=300, key="res-ovr-2"),
        )

    def test_budget_ledger_events_append_only_triggers(self) -> None:
        """budget_ledger_events 的 BEFORE UPDATE / BEFORE DELETE 触发器拒绝篡改。"""
        _pool, task, mnd, env = self._setup_chain("ledger", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-ledger", slots=2, boot_id="b1")
        prf = self._create_profile("coder-ledger")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "ledger")
        self._reserve(env, mnd, ain, ses, tokens=100, key="res-ledger")
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE budget_ledger_events SET event_kind='tampered'")
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM budget_ledger_events")

    def test_migration_016_upgrade_and_idempotent_rerun(self) -> None:
        """016 纯追加迁移升级与幂等重跑：版本集合推进且重复 migrate 零异常。"""
        db2 = Database(self.db_url)
        try:
            db2.migrate()
            db2.migrate()
            state = db2.schema_state()
            self.assertEqual(state["migrations"], 21)
            self.assertEqual(state["schema_version"], "021_phase5_autonomy_selfhealing")
        finally:
            db2.dispose()
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            names = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        self.assertTrue(
            {"budget_pools", "task_budget_envelopes", "budget_reservations",
             "budget_ledger_events"}.issubset(names)
        )

    def test_node_slot_cap_enforced(self) -> None:
        """节点物理槽 min(workers.slots, worker_instances.slots) 纳入并发槽校验。"""
        _pool, task, mnd, env = self._setup_chain("node", pool_tokens=1000, root_tokens=1000)
        wrk, ins = self._create_online_node("wrk-node", slots=1, boot_id="b1")
        prf = self._create_profile("coder-node")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "node")
        exc = self._assert_domain_error(
            "budget_exceeded",
            409,
            lambda: self._reserve(env, mnd, ain, ses, tokens=50, key="res-node"),
        )
        self.assertEqual(exc.details.get("dimension"), "node_slots")

    # ------------------------------------------------------------------
    # Grok 复核 P1 定点返工回归（P1-1 / P1-2）
    # ------------------------------------------------------------------

    def test_settle_estimated_conservative_hold_and_idempotent_replay(self) -> None:
        """P1-2: estimated 结算不冒充精确值：settled/actual 零写入，预留全额冲销，
        按 max(reserved, estimated) 转保守占用冻结，同键幂等重放零重复扣减。"""
        pool, task, mnd, env = self._setup_chain(
            "est-low", pool_tokens=1000, root_tokens=1000
        )
        wrk, ins = self._create_online_node("wrk-est-low", slots=2, boot_id="b1")
        prf = self._create_profile("coder-est-low")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "est-low")
        res = self._reserve(env, mnd, ain, ses, tokens=600, key="res-est-low")
        self.service.mark_reservation_dispatched(
            self.agent, res["id"], idempotency_key="disp-est-low"
        )
        held = self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="estimated",
            actual_calls=1,
            actual_tokens=200,
            evidence_ref="estimate://est-low/1",
            idempotency_key="settle-est-low",
        )["reservation"]
        self.assertEqual(held["status"], "conservative_held")
        self.assertEqual(held["usage_kind"], "estimated")
        self.assertEqual(held["active_slot_held"], 0)
        self.assertEqual(held["actual_calls"], 0)
        self.assertEqual(held["actual_tokens"], 0)
        self.assertEqual(held["actual_cost_micros"], 0)
        self.assertEqual(held["held_calls"], 1)
        self.assertEqual(held["held_tokens"], 600)
        self.assertEqual(
            self._scalar(
                "SELECT actual_tokens FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_at FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            None,
        )
        # 池与信封：预留全额冲销、settled_* 零写入、保守占用冻结 600
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            600,
        )
        self.assertEqual(
            self._scalar(
                "SELECT active_slots_held FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM task_budget_envelopes WHERE id=?",
                (env["id"],),
            ),
            600,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM task_budget_envelopes WHERE id=?",
                (env["id"],),
            ),
            0,
        )
        # 幂等重放：同键同回执返回首次快照，池计数零变化
        replay = self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="estimated",
            actual_calls=1,
            actual_tokens=200,
            evidence_ref="estimate://est-low/1",
            idempotency_key="settle-est-low",
        )["reservation"]
        self.assertEqual(replay["status"], "conservative_held")
        self.assertEqual(replay["held_tokens"], 600)
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            600,
        )

    def test_settle_estimated_overrun_then_reconcile_to_settled(self) -> None:
        """P1-2: 估算超预留冻结估算全额并置 overrun_recorded=1，settled 零写入；
        随后凭有效证据 reconcile_conservative_hold 核销为 reconciled_settled。"""
        pool, task, mnd, env = self._setup_chain(
            "est-over", pool_tokens=1000, root_tokens=1000
        )
        wrk, ins = self._create_online_node("wrk-est-over", slots=2, boot_id="b1")
        prf = self._create_profile("coder-est-over")
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "est-over")
        res = self._reserve(env, mnd, ain, ses, tokens=600, key="res-est-over")
        self.service.mark_reservation_dispatched(
            self.agent, res["id"], idempotency_key="disp-est-over"
        )
        self.service.settle_budget_reservation(
            self.agent,
            res["id"],
            usage_kind="estimated",
            actual_calls=1,
            actual_tokens=800,
            evidence_ref="estimate://est-over/1",
            idempotency_key="settle-est-over",
        )
        self.assertEqual(
            self._scalar(
                "SELECT status FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            "conservative_held",
        )
        self.assertEqual(
            self._scalar(
                "SELECT overrun_recorded FROM budget_reservations WHERE id=?",
                (res["id"],),
            ),
            1,
        )
        self.assertEqual(
            self._scalar(
                "SELECT held_tokens FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            800,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_at FROM budget_reservations WHERE id=?", (res["id"],)
            ),
            None,
        )
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            800,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            0,
        )
        evidence_sha = hashlib.sha256(b"estimate://est-over/1").hexdigest()
        reconciled = self.service.reconcile_conservative_hold(
            self.agent,
            res["id"],
            resolution="reconciled_settled",
            verified_calls=1,
            verified_tokens=800,
            verified_cost_micros=0,
            evidence_ref="estimate://est-over/1",
            evidence_sha256=evidence_sha,
            idempotency_key="rec-est-over",
        )["reservation"]
        self.assertEqual(reconciled["status"], "reconciled_settled")
        self.assertEqual(
            self._scalar(
                "SELECT conservative_held_tokens FROM budget_pools WHERE id=?",
                (pool["id"],),
            ),
            0,
        )
        self.assertEqual(
            self._scalar(
                "SELECT settled_tokens FROM budget_pools WHERE id=?", (pool["id"],)
            ),
            800,
        )

    def test_allocate_counts_parent_direct_usage_against_limit(self) -> None:
        """P1-1: 父信封自身直接占用纳入划拨合计（契约第 425 行），不再漏算超分。"""
        pool, root_task, root_mnd, root_env = self._setup_chain(
            "pd", pool_tokens=2000, root_tokens=1000
        )
        wrk, ins = self._create_online_node("wrk-pd", slots=2, boot_id="b1")
        prf = self._create_profile("coder-pd")
        root_ain, root_ses = self._spawn_open(wrk, ins, prf, root_task, root_mnd, "pd")
        direct = self._reserve(root_env, root_mnd, root_ain, root_ses, tokens=400, key="res-pd")
        self.assertEqual(direct["reserved_tokens"], 400)
        child_task = self._create_ready_task(self.project_a, "pd-child")
        child_mnd = self._issue(self.developer, child_task, key="pd-child-mnd")
        exc = self._assert_domain_error(
            "parent_budget_exceeded",
            409,
            lambda: self._envelope(
                "pd-child", child_task, child_mnd, pool,
                parent_id=root_env["id"], slots=1, calls=2, tokens=700,
            ),
        )
        self.assertEqual(exc.details.get("dimension"), "tokens")
        # 边界内仍可划拨：600 ≤ 1000 - 400（父直接占用）
        child_env = self._envelope(
            "pd-child-ok", child_task, child_mnd, pool,
            parent_id=root_env["id"], slots=1, calls=2, tokens=600,
        )
        self.assertEqual(child_env["max_total_tokens"], 600)
        # 划拨不冲销父信封自身直接预留
        self.assertEqual(
            self._scalar(
                "SELECT reserved_tokens FROM task_budget_envelopes WHERE id=?",
                (root_env["id"],),
            ),
            400,
        )

    def test_allocate_concurrent_races_parent_cap_zero_oversubscription(self) -> None:
        """P1-1: 文件型 SQLite 双并发划拨严格串行，超限方确定性拒绝，零超分残留。"""
        pool, _root_task, _root_mnd, root_env = self._setup_chain(
            "race", pool_tokens=4000, root_tokens=1000
        )
        child_task_a = self._create_ready_task(self.project_a, "race-child-a")
        child_mnd_a = self._issue(self.developer, child_task_a, key="race-child-a-mnd")
        child_task_b = self._create_ready_task(self.project_a, "race-child-b")
        child_mnd_b = self._issue(self.developer, child_task_b, key="race-child-b-mnd")

        contestants = 2
        databases = [Database(self.db_url) for _ in range(contestants)]
        services = [
            LedgerService(db, offline_seconds=30.0, lease_ttl_seconds=60)
            for db in databases
        ]
        barrier = threading.Barrier(contestants)
        results: list[tuple[str, float, float]] = []

        def contender(idx: int) -> None:
            task_row = child_task_a if idx == 0 else child_task_b
            mnd_row = child_mnd_a if idx == 0 else child_mnd_b
            try:
                barrier.wait(timeout=20)
                started = time.monotonic()
                try:
                    services[idx].allocate_task_budget_envelope(
                        self.developer,
                        task_row["id"],
                        pool_id=pool["id"],
                        mandate_id=mnd_row["id"],
                        parent_envelope_id=root_env["id"],
                        max_concurrent_slots=1,
                        max_calls=2,
                        max_total_tokens=700,
                        max_cost_micros=0,
                        idempotency_key=f"env-race-{idx}",
                    )
                    code = "ok"
                except DomainError as exc:
                    code = exc.code
                except Exception as exc:  # noqa: BLE001 - 竞争环境记录原始异常类型
                    code = type(exc).__name__
                ended = time.monotonic()
                results.append((code, started, ended))
            except Exception as exc:  # noqa: BLE001 - 屏障异常也要落结果
                results.append((type(exc).__name__, 0.0, 0.0))

        try:
            threads = [
                threading.Thread(target=contender, args=(i,))
                for i in range(contestants)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=40)
            for thread in threads:
                self.assertFalse(thread.is_alive())
        finally:
            for db in databases:
                db.dispose()

        self.assertEqual(len(results), contestants)
        self.assertEqual(sum(1 for r in results if r[0] == "ok"), 1)
        self.assertEqual(
            sum(1 for r in results if r[0] == "parent_budget_exceeded"),
            contestants - 1,
        )
        overlaps = sum(
            1
            for i in range(contestants)
            for j in range(i + 1, contestants)
            if results[i][1] < results[j][2] and results[j][1] < results[i][2]
        )
        self.assertGreaterEqual(overlaps, 1)
        # 终态零超分：父下子信封 Σ max 不得突破父信封上限
        self.assertEqual(
            self._scalar(
                "SELECT COALESCE(SUM(max_total_tokens), 0) FROM task_budget_envelopes "
                "WHERE parent_envelope_id=?",
                (root_env["id"],),
            ),
            700,
        )


if __name__ == "__main__":
    unittest.main()
