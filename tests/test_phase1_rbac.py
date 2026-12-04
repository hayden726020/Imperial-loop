"""Phase 1 Slice 2 TDD 验收测试：契约第 2 节「② RBAC 与 Task Mandate 契约」
（P1-RBAC-POS-01, P1-RBAC-NEG-01/02/03/04）。

全部使用 tempfile 隔离临时 SQLite 数据库，零仓库写入。
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService


_CHILD_DERIVE_WORKER = '''
import json
import os
import sys
import time

sys.path.insert(0, os.getcwd())
from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService

params = json.loads(sys.argv[1])
database = Database(params["db_url"])
try:
    service = LedgerService(database, offline_seconds=30.0, lease_ttl_seconds=60)
    actor = ActorContext(
        actor_id=params["actor_id"], actor_type="developer", name="Developer"
    )
    with open(params["ready"], "w", encoding="utf-8") as handle:
        handle.write("ready")
    deadline = time.time() + 20
    while not os.path.exists(params["go"]):
        if time.time() > deadline:
            raise SystemExit("barrier timeout")
        time.sleep(0.001)
    started = time.time()
    try:
        service.derive_child_mandate(
            actor,
            params["parent_id"],
            child_task_id=params["child_task_id"],
            child_revision_id=params["child_revision_id"],
            target_profile_id=params["profile_id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=params["budget"],
            idempotency_key=params["key"],
        )
        code = "ok"
    except DomainError as exc:
        code = exc.code
    except Exception as exc:  # noqa: BLE001 - child records raw type
        code = type(exc).__name__
    ended = time.time()
    with open(params["result"], "w", encoding="utf-8") as handle:
        json.dump({"code": code, "t0": started, "t1": ended}, handle)
finally:
    database.dispose()
'''


_BUDGET = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 1000000,
}


class Phase1RbacMandateContractTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-rbac-", ignore_cleanup_errors=True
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
            name="Project A",
            description="RBAC slice project A",
            idempotency_key="rbac-prj-a",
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
                idempotency_key=f"rbac-mem-a-{member.actor_id}",
            )
        # 无普通成员的项目 B
        self.project_b = self.service.create_project(
            self.governor,
            name="Project B",
            description="RBAC slice project B",
            idempotency_key="rbac-prj-b",
        )["project"]

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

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
        self, project: dict, key: str, title: str = "RBAC task", *, actor=None
    ) -> dict:
        actor = actor or self.developer
        created = self.service.create_task(
            actor,
            project_id=project["id"],
            title=title,
            goal="Verify RBAC mandate slice",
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

    def _create_profile(
        self, key: str, *, actions=None, tools=None, executors=None, paths=None
    ) -> dict:
        return self.service.create_agent_profile(
            self.developer,
            self.project_a["id"],
            profile_key=key,
            display_name=f"RBAC Profile {key}",
            role_kind="coder",
            allowed_actions=actions if actions is not None else ["task.read"],
            allowed_tools=tools if tools is not None else ["read_file", "edit_file"],
            allowed_executors=executors if executors is not None else ["codex_cli"],
            allowed_path_prefixes=paths if paths is not None else ["control_plane/"],
            max_concurrent_instances=2,
            idempotency_key=f"prf-{key}",
        )["profile"]

    def _issue(
        self,
        actor,
        task: dict,
        *,
        profile_id: str | None = None,
        actions: list[str] | None = None,
        tools: list[str] | None = None,
        executors: list[str] | None = None,
        paths: list[str] | None = None,
        max_merge_risk: str = "M1",
        budget: dict | None = None,
        key: str,
    ) -> dict:
        return self.service.issue_task_mandate(
            actor,
            task["id"],
            revision_id=task["current_revision_id"],
            target_profile_id=profile_id,
            allowed_actions=actions if actions is not None else ["task.read"],
            allowed_tools=tools if tools is not None else ["read_file"],
            allowed_executors=executors if executors is not None else ["codex_cli"],
            allowed_path_prefixes=paths if paths is not None else ["control_plane/"],
            budget_envelope=budget or _BUDGET,
            max_merge_risk=max_merge_risk,
            idempotency_key=key,
        )["mandate"]

    def _assert_domain_error(self, code: str, status_code: int, fn) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status_code, status_code)
        return ctx.exception

    def _assert_domain_error_codes(self, codes: set[str], status_code: int, fn) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertIn(ctx.exception.code, codes)
        self.assertEqual(ctx.exception.status_code, status_code)
        return ctx.exception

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

    def test_p1_rbac_pos_01_issue_derive_and_authorize(self) -> None:
        """P1-RBAC-POS-01: 签发根 Mandate、收敛派生子 Mandate，执行点鉴权通过并返回收敛 scope。"""
        wrk, ins = self._create_online_node("wrk-rbac-pos01", slots=2, boot_id="b1")
        prf = self._create_profile("coder-pos01")
        task_1 = self._create_ready_task(self.project_a, "pos01-1", "Task 1")
        root = self._issue(
            self.developer, task_1, profile_id=prf["id"],
            tools=["read_file", "edit_file"], paths=["control_plane/"], key="issue-pos01-root",
        )
        task_2 = self._create_ready_task(self.project_a, "pos01-2", "Task 2")
        child = self.service.derive_child_mandate(
            self.developer,
            root["id"],
            child_task_id=task_2["id"],
            child_revision_id=task_2["current_revision_id"],
            target_profile_id=prf["id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/adapters/"],
            budget_envelope={
                "max_concurrent_slots": 1,
                "max_calls": 5,
                "max_total_tokens": 10000,
                "max_cost_micros": 500000,
            },
            idempotency_key="derive-pos01-child",
        )["mandate"]

        self.assertEqual(child["parent_mandate_id"], root["id"])
        self.assertEqual(child["root_mandate_id"], root["id"])
        self.assertEqual(child["allowed_tools"], ["read_file"])

        ain = self.service.spawn_agent_instance(
            self.developer,
            self.project_a["id"],
            profile_id=prf["id"],
            node_id=wrk["id"],
            daemon_instance_id=ins["instance_id"],
            bound_task_id=task_2["id"],
            bound_mandate_id=child["id"],
            idempotency_key="spawn-pos01",
        )["agent_instance"]
        ses = self.service.open_agent_session(
            self.worker,
            ain["id"],
            executor_kind="codex_cli",
            task_id=task_2["id"],
            mandate_id=child["id"],
            idempotency_key="open-pos01",
        )["session"]

        result = self.service.authorize_execution_point(
            self.agent,
            mandate_id=child["id"],
            expected_mandate_version=1,
            agent_instance_id=ain["id"],
            session_id=ses["id"],
            project_id=self.project_a["id"],
            action="task.read",
            tool_name="read_file",
            target_path="control_plane/adapters/base.py",
            executor_kind="codex_cli",
        )
        self.assertTrue(result["authorized"])
        self.assertEqual(result["mandate_version"], 1)
        self.assertEqual(result["effective_scope"]["tools"], ["read_file"])
        self.assertEqual(
            result["effective_scope"]["path_prefixes"], ["control_plane/adapters/"]
        )

    def test_p1_rbac_neg_01_cross_project_denied(self) -> None:
        """P1-RBAC-NEG-01: 跨项目复用 Mandate -> cross_project_mandate_denied；跨项目签发 -> forbidden。"""
        wrk, ins = self._create_online_node("wrk-rbac-neg01", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg01")
        task_a = self._create_ready_task(self.project_a, "neg01-a")
        mnd = self._issue(self.developer, task_a, profile_id=prf["id"], key="issue-neg01")
        ain = self.service.spawn_agent_instance(
            self.developer,
            self.project_a["id"],
            profile_id=prf["id"],
            node_id=wrk["id"],
            daemon_instance_id=ins["instance_id"],
            bound_task_id=task_a["id"],
            bound_mandate_id=mnd["id"],
            idempotency_key="spawn-neg01",
        )["agent_instance"]
        ses = self.service.open_agent_session(
            self.worker,
            ain["id"],
            executor_kind="codex_cli",
            task_id=task_a["id"],
            mandate_id=mnd["id"],
            idempotency_key="open-neg01",
        )["session"]

        self._assert_domain_error(
            "cross_project_mandate_denied",
            403,
            lambda: self.service.authorize_execution_point(
                self.agent,
                mandate_id=mnd["id"],
                expected_mandate_version=1,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_b["id"],
                action="task.read",
                tool_name="read_file",
                target_path="control_plane/base.py",
            ),
        )

        task_b = self._create_ready_task(self.project_b, "neg01-b", actor=self.governor)
        self._assert_domain_error(
            "forbidden",
            403,
            lambda: self.service.issue_task_mandate(
                self.developer,
                task_b["id"],
                revision_id=task_b["current_revision_id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=_BUDGET,
                idempotency_key="issue-neg01-b",
            ),
        )

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            cnt = conn.execute(
                "SELECT count(*) FROM task_mandates WHERE project_id=?",
                (self.project_b["id"],),
            ).fetchone()[0]
        self.assertEqual(cnt, 0)

        # 契约 §2.6 P1-RBAC-NEG-01：拒绝审计独立持久化，audit_events 必须新增记录
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            denied = conn.execute(
                "SELECT count(*) FROM audit_events "
                "WHERE project_id=? AND action='mandate.issue.rejected'",
                (self.project_b["id"],),
            ).fetchone()[0]
        self.assertGreaterEqual(denied, 1)

    def test_p1_rbac_neg_02_mandate_required_and_expired(self) -> None:
        """P1-RBAC-NEG-02: mandate_id=None -> mandate_required；已过期 -> mandate_expired。"""
        wrk, ins = self._create_online_node("wrk-rbac-neg02", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg02")
        task = self._create_ready_task(self.project_a, "neg02-1")
        mnd = self._issue(self.developer, task, profile_id=prf["id"], key="issue-neg02")
        ain = self.service.spawn_agent_instance(
            self.developer,
            self.project_a["id"],
            profile_id=prf["id"],
            node_id=wrk["id"],
            daemon_instance_id=ins["instance_id"],
            bound_task_id=task["id"],
            bound_mandate_id=mnd["id"],
            idempotency_key="spawn-neg02",
        )["agent_instance"]
        ses = self.service.open_agent_session(
            self.worker,
            ain["id"],
            executor_kind="codex_cli",
            task_id=task["id"],
            mandate_id=mnd["id"],
            idempotency_key="open-neg02",
        )["session"]

        self._assert_domain_error(
            "mandate_required",
            403,
            lambda: self.service.authorize_execution_point(
                self.agent,
                mandate_id=None,
                expected_mandate_version=None,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_a["id"],
                action="task.read",
            ),
        )

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE task_mandates SET status='expired' WHERE id=?", (mnd["id"],)
            )
            conn.commit()

        self._assert_domain_error(
            "mandate_expired",
            403,
            lambda: self.service.authorize_execution_point(
                self.agent,
                mandate_id=mnd["id"],
                expected_mandate_version=1,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_a["id"],
                action="task.read",
            ),
        )

    def test_p1_rbac_neg_03_escalation_denied(self) -> None:
        """P1-RBAC-NEG-03: 子任务扩权 / 路径穿越 / 低权限签署人越权均抛 mandate_escalation_denied。"""
        self._create_online_node("wrk-rbac-neg03", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg03")
        task_1 = self._create_ready_task(self.project_a, "neg03-1")
        root = self._issue(
            self.developer, task_1, profile_id=prf["id"],
            tools=["read_file"], paths=["control_plane/"], key="issue-neg03",
        )
        task_2 = self._create_ready_task(self.project_a, "neg03-2")

        small_budget = {
            "max_concurrent_slots": 1,
            "max_calls": 1,
            "max_total_tokens": 1,
            "max_cost_micros": 1,
        }
        # 子任务扩权（新增 run_command）
        self._assert_domain_error(
            "mandate_escalation_denied",
            403,
            lambda: self.service.derive_child_mandate(
                self.developer,
                root["id"],
                child_task_id=task_2["id"],
                child_revision_id=task_2["current_revision_id"],
                target_profile_id=prf["id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file", "run_command"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=small_budget,
                idempotency_key="derive-neg03-overscope",
            ),
        )
        # 路径穿越
        self._assert_domain_error(
            "mandate_escalation_denied",
            403,
            lambda: self.service.derive_child_mandate(
                self.developer,
                root["id"],
                child_task_id=task_2["id"],
                child_revision_id=task_2["current_revision_id"],
                target_profile_id=prf["id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/../migrations/"],
                budget_envelope=small_budget,
                idempotency_key="derive-neg03-traversal",
            ),
        )
        # tester 签发 task.update -> 越权
        self._assert_domain_error(
            "mandate_escalation_denied",
            403,
            lambda: self.service.issue_task_mandate(
                self.tester,
                task_1["id"],
                revision_id=task_1["current_revision_id"],
                allowed_actions=["task.update"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=_BUDGET,
                idempotency_key="issue-neg03-tester-update",
            ),
        )
        # tester 签发 M3 -> 越权
        self._assert_domain_error(
            "mandate_escalation_denied",
            403,
            lambda: self.service.issue_task_mandate(
                self.tester,
                task_1["id"],
                revision_id=task_1["current_revision_id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=_BUDGET,
                max_merge_risk="M3",
                idempotency_key="issue-neg03-tester-m3",
            ),
        )

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            cnt = conn.execute(
                "SELECT count(*) FROM task_mandates WHERE parent_mandate_id=?",
                (root["id"],),
            ).fetchone()[0]
        self.assertEqual(cnt, 0)

    def test_p1_rbac_neg_04_revoke_blocks_execution(self) -> None:
        """P1-RBAC-NEG-04: 撤销后 authorize / transition_attempt / rebuild 均被确定性拒绝。"""
        wrk, ins = self._create_online_node("wrk-rbac-neg04", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg04")
        task = self._create_ready_task(self.project_a, "neg04-1")
        mnd = self._issue(self.developer, task, profile_id=prf["id"], key="issue-neg04")
        ain = self.service.spawn_agent_instance(
            self.developer,
            self.project_a["id"],
            profile_id=prf["id"],
            node_id=wrk["id"],
            daemon_instance_id=ins["instance_id"],
            bound_task_id=task["id"],
            bound_mandate_id=mnd["id"],
            idempotency_key="spawn-neg04",
        )["agent_instance"]
        ses = self.service.open_agent_session(
            self.worker,
            ain["id"],
            executor_kind="codex_cli",
            task_id=task["id"],
            mandate_id=mnd["id"],
            idempotency_key="open-neg04",
        )["session"]
        bundle = self.service.acquire_lease(
            self.worker,
            task["id"],
            worker_id=wrk["id"],
            worker_instance_id=ins["instance_id"],
            revision_id=task["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain["id"],
            session_id=ses["id"],
            idempotency_key="lease-neg04",
        )
        lease = bundle["lease"]
        attempt = bundle["attempt"]
        self.service.transition_task(
            self.worker,
            task["id"],
            transition="start_execution",
            expected_lifecycle_status="ready",
            expected_version=task["version"],
            payload={},
            idempotency_key="start-neg04",
        )

        result = self.service.revoke_task_mandate(
            self.developer,
            mnd["id"],
            expected_mandate_version=1,
            reason="human decision",
            idempotency_key="revoke-neg04",
        )
        self.assertEqual(result["mandate"]["status"], "revoked")
        self.assertEqual(result["mandate"]["mandate_version"], 2)
        self.assertIn(mnd["id"], result["cascaded_mandate_ids"])
        self.assertIn(lease["lease_id"], result["revoked_lease_ids"])

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            mrow = conn.execute(
                "SELECT status, mandate_version FROM task_mandates WHERE id=?",
                (mnd["id"],),
            ).fetchone()
            lrow = conn.execute(
                "SELECT status FROM execution_leases WHERE lease_id=?",
                (lease["lease_id"],),
            ).fetchone()
        self.assertEqual(mrow, ("revoked", 2))
        self.assertEqual(lrow, ("revoked",))

        self._assert_domain_error(
            "mandate_revoked",
            403,
            lambda: self.service.authorize_execution_point(
                self.agent,
                mandate_id=mnd["id"],
                expected_mandate_version=1,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_a["id"],
                action="task.read",
            ),
        )
        self._assert_domain_error_codes(
            {"lease_revoked", "mandate_revoked"},
            409,
            lambda: self.service.transition_attempt(
                self.worker,
                attempt["id"],
                expected_status="pending",
                status="running",
                evidence={},
                lease_id=lease["lease_id"],
                lease_epoch=lease["epoch"],
                session_id=ses["id"],
                idempotency_key="attempt-neg04",
            ),
        )
        # 模拟失联：新 boot 换代使旧 daemon superseded，AIN-1 失活但保留 bound_mandate_id
        ins_2 = self.service.register_worker_instance(
            self.worker,
            wrk["id"],
            boot_id="boot-2",
            capabilities=["git", "python"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": 2},
            idempotency_key="ins-neg04-boot2",
        )["instance"]
        self.service.heartbeat_instance(
            self.worker,
            ins_2["instance_id"],
            status="online",
            metrics={"cpu_percent": 4.0, "memory_mb": 200, "disk_used_mb": 200},
            idempotency_key="beat-neg04-boot2",
        )
        self._assert_domain_error(
            "mandate_revoked",
            403,
            lambda: self.service.rebuild_agent_instance_on_daemon(
                self.developer,
                ain["id"],
                target_node_id=wrk["id"],
                target_daemon_instance_id=ins_2["instance_id"],
                executor_kind="codex_cli",
                idempotency_key="rebuild-neg04",
            ),
        )

    def test_p1_rbac_neg_05_profile_gate_at_execution_point(self) -> None:
        """契约 §2.1.1 第 3 层：执行点必须实时校验 ProfileAllow（prf.project_id == p
        且 prf.status == 'active'）；Profile 失效或跨项目归属时确定性拒绝。"""
        wrk, ins = self._create_online_node("wrk-rbac-neg05", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg05")
        task = self._create_ready_task(self.project_a, "neg05-1")
        mnd = self._issue(self.developer, task, profile_id=prf["id"], key="issue-neg05")
        ain = self.service.spawn_agent_instance(
            self.developer,
            self.project_a["id"],
            profile_id=prf["id"],
            node_id=wrk["id"],
            daemon_instance_id=ins["instance_id"],
            bound_task_id=task["id"],
            bound_mandate_id=mnd["id"],
            idempotency_key="spawn-neg05",
        )["agent_instance"]
        ses = self.service.open_agent_session(
            self.worker,
            ain["id"],
            executor_kind="codex_cli",
            task_id=task["id"],
            mandate_id=mnd["id"],
            idempotency_key="open-neg05",
        )["session"]

        def authorize() -> None:
            self.service.authorize_execution_point(
                self.agent,
                mandate_id=mnd["id"],
                expected_mandate_version=1,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_a["id"],
                action="task.read",
                tool_name="read_file",
                target_path="control_plane/base.py",
                executor_kind="codex_cli",
            )

        # Profile 被禁用后执行点必须实时拒绝（四层交集实时重算）
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE agent_profiles SET status='disabled' WHERE id=?", (prf["id"],)
            )
            conn.commit()
        self._assert_domain_error("mandate_scope_exceeded", 403, authorize)

        # Profile 归属项目与目标项目不一致 -> cross_project_mandate_denied
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE agent_profiles SET status='active', project_id=? WHERE id=?",
                (self.project_b["id"], prf["id"]),
            )
            conn.commit()
        self._assert_domain_error("cross_project_mandate_denied", 403, authorize)

    def test_p1_rbac_neg_06_revoke_writes_mandate_audit_events(self) -> None:
        """契约 §2.4.1：撤销级联事务必须同时写入 mandate_events、task_events
        与 audit_events；audit 缺失即违反同事务边界。"""
        self._create_online_node("wrk-rbac-neg06", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg06")
        task = self._create_ready_task(self.project_a, "neg06-1")
        mnd = self._issue(self.developer, task, profile_id=prf["id"], key="issue-neg06")

        result = self.service.revoke_task_mandate(
            self.developer,
            mnd["id"],
            expected_mandate_version=1,
            reason="audit chain verification",
            idempotency_key="revoke-neg06",
        )
        self.assertEqual(result["mandate"]["status"], "revoked")

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            audit_cnt = conn.execute(
                "SELECT count(*) FROM audit_events WHERE action='mandate.revoked' "
                "AND object_type='task_mandate' AND object_id=?",
                (mnd["id"],),
            ).fetchone()[0]
            task_evt_cnt = conn.execute(
                "SELECT count(*) FROM task_events WHERE event_type='mandate.revoked' "
                "AND task_id=?",
                (mnd["task_id"],),
            ).fetchone()[0]
            mandate_evt_cnt = conn.execute(
                "SELECT count(*) FROM mandate_events WHERE mandate_id=? "
                "AND event_type='revoked'",
                (mnd["id"],),
            ).fetchone()[0]
        self.assertGreaterEqual(audit_cnt, 1)
        self.assertGreaterEqual(task_evt_cnt, 1)
        self.assertEqual(mandate_evt_cnt, 1)

    def test_p1_rbac_append_only_and_issue_idempotent_replay(self) -> None:
        """契约 §2.1.2 append-only 触发器 + §2.2 issue 幂等重放语义。"""
        task = self._create_ready_task(self.project_a, "ao-idem-1")
        mnd = self._issue(self.developer, task, key="issue-ao-idem")
        replay = self._issue(self.developer, task, key="issue-ao-idem")
        self.assertEqual(replay["id"], mnd["id"])

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            mandate_cnt = conn.execute(
                "SELECT count(*) FROM task_mandates WHERE task_id=?", (task["id"],)
            ).fetchone()[0]
            issued_cnt = conn.execute(
                "SELECT count(*) FROM mandate_events WHERE mandate_id=? "
                "AND event_type='issued'",
                (mnd["id"],),
            ).fetchone()[0]
        self.assertEqual(mandate_cnt, 1)
        self.assertEqual(issued_cnt, 1)

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            with self.assertRaises(Exception) as upd_ctx:
                conn.execute(
                    "UPDATE mandate_events SET payload_json='{}' WHERE mandate_id=?",
                    (mnd["id"],),
                )
            self.assertIn("append-only", str(upd_ctx.exception))
            with self.assertRaises(Exception) as del_ctx:
                conn.execute(
                    "DELETE FROM mandate_events WHERE mandate_id=?", (mnd["id"],)
                )
            self.assertIn("append-only", str(del_ctx.exception))

    def test_p1_rbac_neg_07_empty_profile_whitelist_denies(self) -> None:
        """契约 §2.1.1 第 3 层：Profile 四项白名单的空集合不得当作通配放行；空
        actions/tools/executors/path 分别覆盖，对确有该维度请求的一律拒绝；省略可选
        参数不得绕过动作白名单（action 始终逐层校验）。"""
        wrk, ins = self._create_online_node("wrk-rbac-neg07", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg07")
        task = self._create_ready_task(self.project_a, "neg07-1")
        mnd = self._issue(
            self.developer, task, profile_id=prf["id"],
            tools=["read_file", "edit_file"], paths=["control_plane/"], key="issue-neg07",
        )
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "neg07")

        def authorize(**overrides):
            kwargs = dict(
                mandate_id=mnd["id"],
                expected_mandate_version=1,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_a["id"],
                action="task.read",
                tool_name="read_file",
                target_path="control_plane/base.py",
                executor_kind="codex_cli",
            )
            kwargs.update(overrides)
            return self.service.authorize_execution_point(self.agent, **kwargs)

        def set_col(col: str, val: str) -> None:
            with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
                conn.execute(
                    f"UPDATE agent_profiles SET {col}=? WHERE id=?", (val, prf["id"])
                )
                conn.commit()

        # 基线：四维全命中 -> 通过
        self.assertTrue(authorize()["authorized"])

        # 空 actions -> 任何动作拒绝
        set_col("allowed_actions_json", "[]")
        self._assert_domain_error("mandate_scope_exceeded", 403, lambda: authorize())
        set_col("allowed_actions_json", '["task.read"]')

        # 空 tools -> 带工具请求拒绝；省略 tool_name 的纯动作不涉及工具维度可过
        set_col("allowed_tools_json", "[]")
        self._assert_domain_error(
            "mandate_scope_exceeded", 403, lambda: authorize(tool_name="read_file")
        )
        self.assertTrue(authorize(tool_name=None)["authorized"])
        set_col("allowed_tools_json", '["read_file", "edit_file"]')

        # 空 executors -> 带执行器请求拒绝
        set_col("allowed_executors_json", "[]")
        self._assert_domain_error(
            "mandate_scope_exceeded", 403, lambda: authorize(executor_kind="codex_cli")
        )
        set_col("allowed_executors_json", '["codex_cli"]')

        # 空 paths -> 带路径请求拒绝
        set_col("allowed_path_prefixes_json", "[]")
        self._assert_domain_error(
            "mandate_scope_exceeded",
            403,
            lambda: authorize(target_path="control_plane/base.py"),
        )
        set_col("allowed_path_prefixes_json", '["control_plane/"]')

        # 恢复后通过
        self.assertTrue(authorize()["authorized"])

        # 省略可选参数不得绕过动作白名单：action 越出 profile.allowed_actions 仍拒绝
        set_col("allowed_actions_json", '["task.read"]')
        self._assert_domain_error(
            "mandate_scope_exceeded",
            403,
            lambda: authorize(
                action="task.update", tool_name=None, target_path=None, executor_kind=None
            ),
        )

    def test_p1_rbac_pos_02_effective_scope_is_intersection(self) -> None:
        """契约 §2.1.1：执行点 effective_scope 必须是四层交集的实际结果，不得原样返回
        单个 Mandate 列表；各维度取交集，路径取规范前缀交集（更窄者胜出），且返回完整
        交集而非仅本次请求项。"""
        wrk, ins = self._create_online_node("wrk-rbac-pos02", slots=3, boot_id="b1")
        # Profile 只允许 read_file，路径收窄到 adapters/
        prf = self._create_profile(
            "coder-pos02", tools=["read_file"], paths=["control_plane/adapters/"]
        )
        task = self._create_ready_task(self.project_a, "pos02-1")
        # Mandate 更宽：read_file+edit_file，路径 control_plane/
        mnd = self._issue(
            self.developer, task, profile_id=prf["id"],
            tools=["read_file", "edit_file"], paths=["control_plane/"], key="issue-pos02",
        )
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "pos02")
        result = self.service.authorize_execution_point(
            self.agent,
            mandate_id=mnd["id"],
            expected_mandate_version=1,
            agent_instance_id=ain["id"],
            session_id=ses["id"],
            project_id=self.project_a["id"],
            action="task.read",
            tool_name="read_file",
            target_path="control_plane/adapters/base.py",
            executor_kind="codex_cli",
        )
        self.assertTrue(result["authorized"])
        scope = result["effective_scope"]
        # Profile 只 read_file -> 交集不得含 edit_file
        self.assertEqual(scope["tools"], ["read_file"])
        # 路径取规范前缀交集：更窄的 adapters/ 胜出
        self.assertEqual(scope["path_prefixes"], ["control_plane/adapters/"])
        self.assertEqual(scope["actions"], ["task.read"])
        self.assertEqual(scope["executors"], ["codex_cli"])

        # 返回完整交集而非仅本次请求项：两层都含 read_file+edit_file，请求 read_file，返回两者
        prf2 = self._create_profile(
            "coder-pos02b", tools=["read_file", "edit_file"], paths=["control_plane/"]
        )
        task2 = self._create_ready_task(self.project_a, "pos02-2")
        mnd2 = self._issue(
            self.developer, task2, profile_id=prf2["id"],
            tools=["read_file", "edit_file"], paths=["control_plane/"], key="issue-pos02b",
        )
        ain2, ses2 = self._spawn_open(wrk, ins, prf2, task2, mnd2, "pos02b")
        result2 = self.service.authorize_execution_point(
            self.agent,
            mandate_id=mnd2["id"],
            expected_mandate_version=1,
            agent_instance_id=ain2["id"],
            session_id=ses2["id"],
            project_id=self.project_a["id"],
            action="task.read",
            tool_name="read_file",
            target_path="control_plane/base.py",
            executor_kind="codex_cli",
        )
        self.assertEqual(
            result2["effective_scope"]["tools"], ["read_file", "edit_file"]
        )

    def test_p1_rbac_neg_08_grantor_caps_revalidated_at_execution(self) -> None:
        """契约 §2.1.1 第 1/2 层：执行点必须实时重算授权人类的全局角色与项目成员角色
        上限；降权后即使 Mandate 仍 active 也拒绝；SUPREME 不受项目成员约束但不免跨
        项目 Mandate。"""
        wrk, ins = self._create_online_node("wrk-rbac-neg08", slots=3, boot_id="b1")
        prf = self._create_profile("coder-neg08", actions=["task.update", "task.read"])
        task = self._create_ready_task(self.project_a, "neg08-1")
        mnd = self._issue(
            self.developer, task, profile_id=prf["id"],
            actions=["task.update"], key="issue-neg08",
        )
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "neg08")

        def authorize_grantor(mandate_id: str, instance_id: str, session_id: str, action: str):
            return self.service.authorize_execution_point(
                self.agent,
                mandate_id=mandate_id,
                expected_mandate_version=1,
                agent_instance_id=instance_id,
                session_id=session_id,
                project_id=self.project_a["id"],
                action=action,
            )

        # 基线：developer 项目角色 developer + 全局 developer -> 允许 task.update
        self.assertTrue(
            authorize_grantor(mnd["id"], ain["id"], ses["id"], "task.update")["authorized"]
        )

        # 项目角色降为 tester -> 执行点实时拒绝 task.update
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE project_memberships SET project_role='tester' "
                "WHERE project_id=? AND actor_id=?",
                (self.project_a["id"], self.developer.actor_id),
            )
            conn.commit()
        self._assert_domain_error(
            "mandate_scope_exceeded",
            403,
            lambda: authorize_grantor(mnd["id"], ain["id"], ses["id"], "task.update"),
        )
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE project_memberships SET project_role='developer' "
                "WHERE project_id=? AND actor_id=?",
                (self.project_a["id"], self.developer.actor_id),
            )
            conn.commit()

        # 全局 actor_type 降为 tester -> 执行点实时拒绝 task.update
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE agent_identities SET actor_type='tester' WHERE id=?",
                (self.developer.actor_id,),
            )
            conn.commit()
        self._assert_domain_error(
            "mandate_scope_exceeded",
            403,
            lambda: authorize_grantor(mnd["id"], ain["id"], ses["id"], "task.update"),
        )
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE agent_identities SET actor_type='developer' WHERE id=?",
                (self.developer.actor_id,),
            )
            conn.commit()

        # SUPREME 授权人不因项目成员约束被误伤
        prf_s = self._create_profile("coder-neg08-sup", actions=["task.update", "task.read"])
        task_s = self._create_ready_task(self.project_a, "neg08-2")
        mnd_s = self._issue(
            self.governor, task_s, profile_id=prf_s["id"],
            actions=["task.update"], key="issue-neg08-sup",
        )
        ain_s, ses_s = self._spawn_open(wrk, ins, prf_s, task_s, mnd_s, "neg08-sup")
        self.assertTrue(
            authorize_grantor(mnd_s["id"], ain_s["id"], ses_s["id"], "task.update")[
                "authorized"
            ]
        )

    def test_p1_rbac_neg_09_child_budget_active_allocation(self) -> None:
        """契约 §2.1.1 第 5 点：子授权预算不得超过父当前可分配余量（须扣除活跃子授权
        已占用）；父额度被活跃子占满后新子超额拒绝；revoked 子不占用可释放额度；并发
        派生不得超分。"""
        import json
        import threading

        self._create_online_node("wrk-rbac-neg09", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg09")
        task_parent = self._create_ready_task(self.project_a, "neg09-parent")
        parent = self._issue(
            self.developer, task_parent, profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10), key="issue-neg09-parent",
        )

        def derive_under(parent_mandate: dict, child_key: str, max_calls: int) -> dict:
            t = self._create_ready_task(
                self.project_a, f"neg09-{parent_mandate['id'][-6:]}-{child_key}"
            )
            return self.service.derive_child_mandate(
                self.developer,
                parent_mandate["id"],
                child_task_id=t["id"],
                child_revision_id=t["current_revision_id"],
                target_profile_id=prf["id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=dict(_BUDGET, max_calls=max_calls),
                idempotency_key=f"derive-neg09-{parent_mandate['id'][-6:]}-{child_key}",
            )["mandate"]

        # 子 A 占用全额 10
        child_a = derive_under(parent, "a", 10)
        self.assertEqual(child_a["parent_mandate_id"], parent["id"])

        # 子 B 再要 10 -> 父余量 0，超额拒绝（修复前会错误放行）
        with self.assertRaises(DomainError) as ctx_b:
            derive_under(parent, "b", 10)
        self.assertEqual(ctx_b.exception.code, "mandate_escalation_denied")
        # 父余量 0，任何正额度都拒绝
        with self.assertRaises(DomainError) as ctx_b2:
            derive_under(parent, "b2", 1)
        self.assertEqual(ctx_b2.exception.code, "mandate_escalation_denied")

        # revoked 子不占用：撤销 A 后可再派生全额
        self.service.revoke_task_mandate(
            self.developer, child_a["id"], expected_mandate_version=1,
            reason="release budget", idempotency_key="revoke-neg09-a",
        )
        child_b = derive_under(parent, "b3", 10)
        self.assertEqual(child_b["parent_mandate_id"], parent["id"])

        # 顺序双子部分分配：A=6 后 B=6 超额（余量 4）
        task_p2 = self._create_ready_task(self.project_a, "neg09-parent2")
        parent2 = self._issue(
            self.developer, task_p2, profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10), key="issue-neg09-parent2",
        )
        derive_under(parent2, "a", 6)
        with self.assertRaises(DomainError) as ctx_p2:
            derive_under(parent2, "b", 6)
        self.assertEqual(ctx_p2.exception.code, "mandate_escalation_denied")

        # 并发派生竞争：两线程各要 10，最终活跃子额度之和不得超过父 10
        task_p3 = self._create_ready_task(self.project_a, "neg09-parent3")
        parent3 = self._issue(
            self.developer, task_p3, profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10), key="issue-neg09-parent3",
        )
        race_tasks = [
            self._create_ready_task(self.project_a, f"neg09-race-{i}") for i in range(2)
        ]
        results: list[str] = []

        def race_worker(idx: int) -> None:
            try:
                self.service.derive_child_mandate(
                    self.developer,
                    parent3["id"],
                    child_task_id=race_tasks[idx]["id"],
                    child_revision_id=race_tasks[idx]["current_revision_id"],
                    target_profile_id=prf["id"],
                    allowed_actions=["task.read"],
                    allowed_tools=["read_file"],
                    allowed_executors=["codex_cli"],
                    allowed_path_prefixes=["control_plane/"],
                    budget_envelope=dict(_BUDGET, max_calls=10),
                    idempotency_key=f"derive-neg09-race-{idx}",
                )
                results.append("ok")
            except DomainError:
                results.append("denied")
            except Exception as exc:  # noqa: BLE001 - 竞争环境记录原始异常类型
                results.append(type(exc).__name__)

        threads = [
            threading.Thread(target=race_worker, args=(i,)) for i in range(2)
        ]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT budget_envelope_json FROM task_mandates "
                "WHERE parent_mandate_id=? AND status='active'",
                (parent3["id"],),
            ).fetchall()
        total_alloc = sum(json.loads(r[0]).get("max_calls", 0) for r in rows)
        self.assertLessEqual(total_alloc, 10)
        self.assertIn("ok", results)


    def test_p1_rbac_pos_02b_effective_scope_cropped_by_grantor_caps(self) -> None:
        """阻断②：effective_scope.actions 必须按授权人当前第一层全局 actor_type 与
        第二层项目角色实时裁剪，不能只做 Profile∩Mandate；SUPREME 不受项目成员约束
        但仍需有效同项目 Mandate。"""
        wrk, ins = self._create_online_node("wrk-rbac-pos02b", slots=2, boot_id="b1")
        prf = self._create_profile(
            "coder-pos02b", actions=["task.read", "task.update"]
        )
        task = self._create_ready_task(self.project_a, "pos02b-1")
        mnd = self._issue(
            self.developer,
            task,
            profile_id=prf["id"],
            actions=["task.read", "task.update"],
            key="issue-pos02b",
        )
        ain, ses = self._spawn_open(wrk, ins, prf, task, mnd, "pos02b")

        def authorize(action: str) -> dict:
            return self.service.authorize_execution_point(
                self.agent,
                mandate_id=mnd["id"],
                expected_mandate_version=1,
                agent_instance_id=ain["id"],
                session_id=ses["id"],
                project_id=self.project_a["id"],
                action=action,
            )

        def sql(statement: str, params: tuple) -> None:
            with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
                conn.execute(statement, params)
                conn.commit()

        baseline = authorize("task.read")
        self.assertEqual(
            baseline["effective_scope"]["actions"], ["task.read", "task.update"]
        )

        sql(
            "UPDATE project_memberships SET project_role='tester' "
            "WHERE project_id=? AND actor_id=?",
            (self.project_a["id"], self.developer.actor_id),
        )
        project_degraded = authorize("task.read")
        self.assertEqual(
            project_degraded["effective_scope"]["actions"], ["task.read"]
        )
        sql(
            "UPDATE project_memberships SET project_role='developer' "
            "WHERE project_id=? AND actor_id=?",
            (self.project_a["id"], self.developer.actor_id),
        )

        sql(
            "UPDATE agent_identities SET actor_type='tester' WHERE id=?",
            (self.developer.actor_id,),
        )
        global_degraded = authorize("task.read")
        self.assertEqual(
            global_degraded["effective_scope"]["actions"], ["task.read"]
        )
        sql(
            "UPDATE agent_identities SET actor_type='developer' WHERE id=?",
            (self.developer.actor_id,),
        )

        self.assertEqual(
            authorize("task.read")["effective_scope"]["actions"],
            ["task.read", "task.update"],
        )

        prf_sup = self._create_profile(
            "coder-pos02b-sup", actions=["task.read", "task.update"]
        )
        task_sup = self._create_ready_task(self.project_a, "pos02b-2")
        mnd_sup = self._issue(
            self.governor,
            task_sup,
            profile_id=prf_sup["id"],
            actions=["task.read", "task.update"],
            key="issue-pos02b-sup",
        )
        ain_sup, ses_sup = self._spawn_open(
            wrk, ins, prf_sup, task_sup, mnd_sup, "pos02b-sup"
        )
        supreme = self.service.authorize_execution_point(
            self.agent,
            mandate_id=mnd_sup["id"],
            expected_mandate_version=1,
            agent_instance_id=ain_sup["id"],
            session_id=ses_sup["id"],
            project_id=self.project_a["id"],
            action="task.read",
        )
        self.assertEqual(
            supreme["effective_scope"]["actions"], ["task.read", "task.update"]
        )

    def test_p1_rbac_neg_09b_child_budget_cross_connection_atomic(self) -> None:
        """阻断④：多个独立 LedgerService 各自独立连接共享同一 SQLite 时，必须在读取
        父余量前取得数据库写锁并完成插入，竞争真实发生且总活跃分配不超父。"""
        contestants = 3
        self._create_online_node("wrk-rbac-neg09b", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg09b")
        task_parent = self._create_ready_task(self.project_a, "neg09b-parent")
        parent = self._issue(
            self.developer,
            task_parent,
            profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10),
            key="issue-neg09b-parent",
        )
        tasks = [
            self._create_ready_task(self.project_a, f"neg09b-race-{i}")
            for i in range(contestants)
        ]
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
                    services[idx].derive_child_mandate(
                        self.developer,
                        parent["id"],
                        child_task_id=tasks[idx]["id"],
                        child_revision_id=tasks[idx]["current_revision_id"],
                        target_profile_id=prf["id"],
                        allowed_actions=["task.read"],
                        allowed_tools=["read_file"],
                        allowed_executors=["codex_cli"],
                        allowed_path_prefixes=["control_plane/"],
                        budget_envelope=dict(_BUDGET, max_calls=10),
                        idempotency_key=f"derive-neg09b-race-{idx}",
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
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT budget_envelope_json FROM task_mandates "
                "WHERE parent_mandate_id=? AND status='active'",
                (parent["id"],),
            ).fetchall()
        total = sum(json.loads(row[0]).get("max_calls", 0) for row in rows)
        self.assertLessEqual(total, 10)
        self.assertEqual(sum(1 for r in results if r[0] == "ok"), 1)
        self.assertEqual(
            sum(1 for r in results if r[0] == "mandate_escalation_denied"),
            contestants - 1,
        )
        overlaps = sum(
            1
            for i in range(contestants)
            for j in range(i + 1, contestants)
            if results[i][1] < results[j][2] and results[j][1] < results[i][2]
        )
        self.assertGreaterEqual(overlaps, 1)

    def test_p1_rbac_neg_09c_child_budget_cross_process_atomic(self) -> None:
        """阻断④：独立 Python 进程各自打开同一 SQLite 竞争同父派生，必须由数据库层
        串行化；真实进程竞争（时间窗口重叠）且总分配不超父。"""
        contestants = 3
        repo_root = str(Path(__file__).resolve().parents[1])
        self._create_online_node("wrk-rbac-neg09c", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg09c")
        task_parent = self._create_ready_task(self.project_a, "neg09c-parent")
        parent = self._issue(
            self.developer,
            task_parent,
            profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10),
            key="issue-neg09c-parent",
        )
        tasks = [
            self._create_ready_task(self.project_a, f"neg09c-race-{i}")
            for i in range(contestants)
        ]
        script = Path(self._tmp.name) / "derive_worker.py"
        script.write_text(_CHILD_DERIVE_WORKER, encoding="utf-8")
        go_file = Path(self._tmp.name) / "go"
        children = []
        for idx in range(contestants):
            ready = Path(self._tmp.name) / f"ready-{idx}"
            result = Path(self._tmp.name) / f"result-{idx}.json"
            params = {
                "db_url": self.db_url,
                "actor_id": self.developer.actor_id,
                "parent_id": parent["id"],
                "child_task_id": tasks[idx]["id"],
                "child_revision_id": tasks[idx]["current_revision_id"],
                "profile_id": prf["id"],
                "budget": dict(_BUDGET, max_calls=10),
                "key": f"derive-neg09c-race-{idx}",
                "ready": str(ready),
                "go": str(go_file),
                "result": str(result),
            }
            proc = subprocess.Popen(
                [sys.executable, "-B", str(script), json.dumps(params)],
                cwd=repo_root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            children.append((proc, ready, result))
        try:
            deadline = time.time() + 30
            for _, ready, _ in children:
                while not ready.exists():
                    self.assertLess(
                        time.time(), deadline, "child never reached barrier"
                    )
                    time.sleep(0.002)
            go_file.write_text("go", encoding="utf-8")
            results = []
            for proc, _, result in children:
                _stdout, stderr = proc.communicate(timeout=90)
                self.assertEqual(
                    proc.returncode, 0, f"child failed: {stderr[-2000:]}"
                )
                results.append(json.loads(result.read_text(encoding="utf-8")))
        finally:
            for proc, _, _ in children:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT budget_envelope_json FROM task_mandates "
                "WHERE parent_mandate_id=? AND status='active'",
                (parent["id"],),
            ).fetchall()
        total = sum(json.loads(row[0]).get("max_calls", 0) for row in rows)
        self.assertLessEqual(total, 10)
        self.assertEqual(sum(1 for r in results if r["code"] == "ok"), 1)
        self.assertEqual(
            sum(1 for r in results if r["code"] == "mandate_escalation_denied"),
            contestants - 1,
        )
        overlaps = sum(
            1
            for i in range(contestants)
            for j in range(i + 1, contestants)
            if results[i]["t0"] < results[j]["t1"]
            and results[j]["t0"] < results[i]["t1"]
        )
        self.assertGreaterEqual(overlaps, 1)

    def test_p1_rbac_neg_09d_expired_active_child_and_grandchild_allocation(
        self,
    ) -> None:
        """阻断④ 追加：status=active 但 expires_at 已过的直接子不占用可分配余量；
        父只按直接子占用合计，不得重复计入孙授权。"""
        self._create_online_node("wrk-rbac-neg09d", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg09d")

        def envelope(max_calls: int) -> dict:
            return {
                "max_concurrent_slots": 0,
                "max_calls": max_calls,
                "max_total_tokens": 0,
                "max_cost_micros": 0,
            }

        def derive(parent_id: str, child_key: str, max_calls: int, **extra) -> dict:
            task = self._create_ready_task(self.project_a, f"neg09d-{child_key}")
            return self.service.derive_child_mandate(
                self.developer,
                parent_id,
                child_task_id=task["id"],
                child_revision_id=task["current_revision_id"],
                target_profile_id=prf["id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=envelope(max_calls),
                idempotency_key=f"derive-neg09d-{child_key}",
                **extra,
            )["mandate"]

        task_parent = self._create_ready_task(self.project_a, "neg09d-parent")
        parent = self._issue(
            self.developer,
            task_parent,
            profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10),
            key="issue-neg09d-parent",
        )
        child_a = derive(parent["id"], "parent-child-a", 6)
        derive(child_a["id"], "grandchild", 6)
        child_b = derive(parent["id"], "parent-child-b", 4)
        self.assertEqual(child_b["parent_mandate_id"], parent["id"])

        task_parent2 = self._create_ready_task(self.project_a, "neg09d-parent2")
        parent2 = self._issue(
            self.developer,
            task_parent2,
            profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10),
            key="issue-neg09d-parent2",
        )
        expired_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        child_expired = derive(parent2["id"], "expired", 10, expires_at=expired_at)
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            row = conn.execute(
                "SELECT status, expires_at FROM task_mandates WHERE id=?",
                (child_expired["id"],),
            ).fetchone()
        self.assertEqual(row[0], "active")
        self.assertIsNotNone(row[1])
        child_releasing = derive(parent2["id"], "after-expiry", 10)
        self.assertEqual(child_releasing["parent_mandate_id"], parent2["id"])

    def test_p1_rbac_neg_09e_failed_derive_rolls_back_completely(self) -> None:
        """阻断④ 追加：超额派生失败必须整笔回滚，不留半成品子行、事件或幂等键。"""
        self._create_online_node("wrk-rbac-neg09e", slots=2, boot_id="b1")
        prf = self._create_profile("coder-neg09e")
        task_parent = self._create_ready_task(self.project_a, "neg09e-parent")
        parent = self._issue(
            self.developer,
            task_parent,
            profile_id=prf["id"],
            budget=dict(_BUDGET, max_calls=10),
            key="issue-neg09e-parent",
        )
        task_a = self._create_ready_task(self.project_a, "neg09e-a")
        self.service.derive_child_mandate(
            self.developer,
            parent["id"],
            child_task_id=task_a["id"],
            child_revision_id=task_a["current_revision_id"],
            target_profile_id=prf["id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=dict(_BUDGET, max_calls=10),
            idempotency_key="derive-neg09e-a",
        )
        task_b = self._create_ready_task(self.project_a, "neg09e-b")
        with self.assertRaises(DomainError) as ctx:
            self.service.derive_child_mandate(
                self.developer,
                parent["id"],
                child_task_id=task_b["id"],
                child_revision_id=task_b["current_revision_id"],
                target_profile_id=prf["id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=dict(_BUDGET, max_calls=1),
                idempotency_key="derive-neg09e-b-fail",
            )
        self.assertEqual(ctx.exception.code, "mandate_escalation_denied")
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            child_rows = conn.execute(
                "SELECT COUNT(*) FROM task_mandates "
                "WHERE parent_mandate_id=? AND task_id=?",
                (parent["id"], task_b["id"]),
            ).fetchone()[0]
            event_rows = conn.execute(
                "SELECT COUNT(*) FROM mandate_events "
                "WHERE task_id=? AND event_type='derived'",
                (task_b["id"],),
            ).fetchone()[0]
            key_rows = conn.execute(
                "SELECT COUNT(*) FROM idempotency_keys WHERE scope=? AND key=?",
                (
                    f"mandate.derive:{parent['id']}:{task_b['id']}",
                    "derive-neg09e-b-fail",
                ),
            ).fetchone()[0]
        self.assertEqual(child_rows, 0)
        self.assertEqual(event_rows, 0)
        self.assertEqual(key_rows, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)