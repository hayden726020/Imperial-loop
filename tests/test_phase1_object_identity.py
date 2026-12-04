"""Phase 1 Slice 1 TDD 验收测试：契约第 1 节「① 对象身份契约」（P1-ID-POS-01/02, P1-ID-NEG-01/02/03）。

全部使用 tempfile 隔离临时 SQLite 数据库，零仓库写入。
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService


class Phase1ObjectIdentityContractTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-identity-", ignore_cleanup_errors=True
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

        self.project = self.service.create_project(
            self.governor,
            name="Phase1 Identity Project",
            description="Slice 1 object identity contract",
            idempotency_key="p1-id-prj",
        )["project"]
        for member in (self.developer, self.tester, self.agent, self.worker):
            self.service.add_member(
                self.governor,
                self.project["id"],
                actor_id=member.actor_id,
                project_role=member.actor_type,
                idempotency_key=f"p1-id-mem-{member.actor_id}",
            )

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

    def _create_ready_task(self, key: str, title: str = "Identity task") -> dict:
        created = self.service.create_task(
            self.developer,
            project_id=self.project["id"],
            title=title,
            goal="Verify object identity slice",
            priority="P1",
            difficulty="D3",
            acceptance_criteria=["deterministic assertion"],
            constraints=["no cross-slice overreach"],
            idempotency_key=f"task-{key}",
        )["task"]
        return self.service.transition_task(
            self.developer,
            created["id"],
            transition="ready",
            expected_lifecycle_status="draft",
            expected_version=created["version"],
            payload={},
            idempotency_key=f"task-ready-{key}",
        )["task"]

    def _insert_mandate(
        self,
        mandate_id: str,
        task: dict,
        *,
        profile_id: str | None = None,
        status: str = "active",
        expires_at: str | None = None,
    ) -> str:
        ts = "2026-11-30T00:00:00+00:00"
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute(
                """
                INSERT INTO task_mandates (
                    id, project_id, task_id, revision_id, parent_mandate_id,
                    root_mandate_id, granted_by_actor_id, human_grantor_id,
                    target_profile_id, allowed_actions_json, allowed_tools_json,
                    allowed_executors_json, allowed_path_prefixes_json,
                    max_merge_risk, max_release_risk, budget_envelope_json,
                    status, mandate_version, expires_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 'M1', 'R0', ?, ?, 1, ?, ?, ?)
                """,
                (
                    mandate_id,
                    self.project["id"],
                    task["id"],
                    task["current_revision_id"],
                    mandate_id,
                    self.developer.actor_id,
                    self.developer.actor_id,
                    profile_id,
                    json.dumps(["attempt.transition", "task.read"]),
                    json.dumps(["read_file", "edit_file"]),
                    json.dumps(["codex_cli", "local_deterministic"]),
                    json.dumps(["control_plane/"]),
                    json.dumps(
                        {
                            "max_concurrent_slots": 2,
                            "max_calls": 10,
                            "max_total_tokens": 20000,
                            "max_cost_micros": 0,
                        }
                    ),
                    status,
                    expires_at,
                    ts,
                    ts,
                ),
            )
            conn.commit()
        return mandate_id

    def _assert_domain_error(
        self, code: str, status_code: int, fn
    ) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status_code, status_code)
        return ctx.exception

    def test_p1_id_pos_01_same_node_multi_agent_instance_concurrent_leases(
        self,
    ) -> None:
        """P1-ID-POS-01: 同节点 slots=2 派生双实例并存双活跃租约，且旧路径单守护进程互斥保留。"""
        wrk_1, ins_1 = self._create_online_node("wrk-pos01", slots=2, boot_id="boot-1")

        prf_created = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-dual",
            display_name="Dual Slot Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition", "task.read"],
            allowed_tools=["read_file", "edit_file"],
            allowed_executors=["codex_cli", "local_deterministic"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=2,
            idempotency_key="prf-pos01",
        )
        prf_replay = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-dual",
            display_name="Dual Slot Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition", "task.read"],
            allowed_tools=["read_file", "edit_file"],
            allowed_executors=["codex_cli", "local_deterministic"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=2,
            idempotency_key="prf-pos01",
        )
        prf_1 = prf_created["profile"]
        self.assertEqual(prf_1["id"], prf_replay["profile"]["id"])
        self.assertTrue(prf_1["id"].startswith("PRF-"))

        task_1 = self._create_ready_task("pos01-1", "Task 1")
        task_2 = self._create_ready_task("pos01-2", "Task 2")
        mnd_1 = self._insert_mandate("MND-pos01-1", task_1, profile_id=prf_1["id"])
        mnd_2 = self._insert_mandate("MND-pos01-2", task_2, profile_id=prf_1["id"])

        ain_1 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_1["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=task_1["id"],
            bound_mandate_id=mnd_1,
            idempotency_key="spawn-ain-1",
        )["agent_instance"]
        ain_2 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_1["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=task_2["id"],
            bound_mandate_id=mnd_2,
            idempotency_key="spawn-ain-2",
        )["agent_instance"]

        self.assertTrue(ain_1["id"].startswith("AIN-"))
        self.assertTrue(ain_2["id"].startswith("AIN-"))
        self.assertNotEqual(ain_1["id"], ain_2["id"])
        self.assertNotEqual(ain_1["id"], ins_1["instance_id"])
        self.assertNotEqual(ain_2["id"], ins_1["instance_id"])

        ses_1 = self.service.open_agent_session(
            self.worker,
            ain_1["id"],
            executor_kind="codex_cli",
            task_id=task_1["id"],
            mandate_id=mnd_1,
            external_thread_ref="ext-thread-1",
            idempotency_key="open-ses-1",
        )["session"]
        ses_2 = self.service.open_agent_session(
            self.worker,
            ain_2["id"],
            executor_kind="codex_cli",
            task_id=task_2["id"],
            mandate_id=mnd_2,
            external_thread_ref="ext-thread-2",
            idempotency_key="open-ses-2",
        )["session"]
        self.assertEqual(ses_1["seq_no"], 1)
        self.assertEqual(ses_2["seq_no"], 1)

        lease_1 = self.service.acquire_lease(
            self.worker,
            task_1["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=task_1["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_1["id"],
            session_id=ses_1["id"],
            idempotency_key="lease-pos01-1",
        )["lease"]
        lease_2 = self.service.acquire_lease(
            self.worker,
            task_2["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=task_2["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_2["id"],
            session_id=ses_2["id"],
            idempotency_key="lease-pos01-2",
        )["lease"]

        self.assertEqual(lease_1["status"], "active")
        self.assertEqual(lease_2["status"], "active")
        self.assertEqual(lease_1["agent_instance_id"], ain_1["id"])
        self.assertEqual(lease_2["agent_instance_id"], ain_2["id"])

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            indexes = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }
            self.assertNotIn("uq_active_lease_per_instance", indexes)
            self.assertIn("uq_active_lease_per_legacy_daemon", indexes)
            self.assertIn("uq_active_lease_per_agent_instance", indexes)
            self.assertIn("uq_active_session_per_agent_instance", indexes)

            active_rows = conn.execute(
                """
                SELECT agent_instance_id, session_id
                FROM execution_leases
                WHERE worker_instance_id = ? AND status = 'active'
                ORDER BY acquired_at, lease_id
                """,
                (ins_1["instance_id"],),
            ).fetchall()
        self.assertEqual(len(active_rows), 2)
        self.assertEqual(
            {row[0] for row in active_rows}, {ain_1["id"], ain_2["id"]}
        )
        self.assertEqual(
            {row[1] for row in active_rows}, {ses_1["id"], ses_2["id"]}
        )

        # 旧路径 agent_instance_id=None 单守护进程租约互斥保持不变
        wrk_leg, ins_leg = self._create_online_node(
            "wrk-pos01-legacy", slots=2, boot_id="boot-leg"
        )
        task_leg_1 = self._create_ready_task("pos01-leg-1")
        task_leg_2 = self._create_ready_task("pos01-leg-2")
        self.service.acquire_lease(
            self.worker,
            task_leg_1["id"],
            worker_id=wrk_leg["id"],
            worker_instance_id=ins_leg["instance_id"],
            revision_id=task_leg_1["current_revision_id"],
            ttl_seconds=60,
            idempotency_key="lease-leg-1",
        )
        self._assert_domain_error(
            "lease_conflict",
            409,
            lambda: self.service.acquire_lease(
                self.worker,
                task_leg_2["id"],
                worker_id=wrk_leg["id"],
                worker_instance_id=ins_leg["instance_id"],
                revision_id=task_leg_2["current_revision_id"],
                ttl_seconds=60,
                idempotency_key="lease-leg-2",
            ),
        )

    def test_p1_id_pos_02_rotate_agent_session_preserves_instance_and_rechecks_mandate(
        self,
    ) -> None:
        """P1-ID-POS-02: Session 轮转同事务推进 seq_no+1、保持实例与任务/Mandate 不断链并重验 Mandate。"""
        wrk_1, ins_1 = self._create_online_node("wrk-pos02", slots=1, boot_id="boot-1")
        prf_1 = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-rotate",
            display_name="Session Rotate Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=1,
            idempotency_key="prf-pos02",
        )["profile"]
        task_1 = self._create_ready_task("pos02-1")
        mnd_1 = self._insert_mandate("MND-pos02-1", task_1, profile_id=prf_1["id"])

        ain_1 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_1["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=task_1["id"],
            bound_mandate_id=mnd_1,
            idempotency_key="spawn-pos02",
        )["agent_instance"]
        opened = self.service.open_agent_session(
            self.worker,
            ain_1["id"],
            executor_kind="codex_cli",
            task_id=task_1["id"],
            mandate_id=mnd_1,
            external_thread_ref="codex-thread-01",
            idempotency_key="open-pos02",
        )
        ses_1 = opened["session"]
        self.assertEqual(opened["agent_instance"]["lifecycle_status"], "running")
        self.assertEqual(opened["agent_instance"]["current_session_id"], ses_1["id"])

        lease_1 = self.service.acquire_lease(
            self.worker,
            task_1["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=task_1["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_1["id"],
            session_id=ses_1["id"],
            idempotency_key="lease-pos02",
        )["lease"]
        self.assertEqual(lease_1["session_id"], ses_1["id"])

        rotated = self.service.rotate_agent_session(
            self.worker,
            ain_1["id"],
            expected_session_id=ses_1["id"],
            close_reason="context_checkpoint",
            handoff_ref="handoff://checkpoint-1",
            evidence_summary={"completed_steps": 3},
            external_thread_ref="codex-thread-02",
            idempotency_key="rotate-pos02-1",
        )
        prev_ses = rotated["previous_session"]
        new_ses = rotated["new_session"]
        updated_ain = rotated["agent_instance"]

        self.assertEqual(prev_ses["id"], ses_1["id"])
        self.assertEqual(prev_ses["status"], "rotated")
        self.assertEqual(prev_ses["close_reason"], "context_checkpoint")
        self.assertIsNotNone(prev_ses["closed_at"])

        self.assertTrue(new_ses["id"].startswith("SES-"))
        self.assertNotEqual(new_ses["id"], ses_1["id"])
        self.assertEqual(new_ses["status"], "active")
        self.assertEqual(new_ses["seq_no"], 2)
        self.assertEqual(new_ses["previous_session_id"], ses_1["id"])
        self.assertEqual(new_ses["task_id"], task_1["id"])
        self.assertEqual(new_ses["mandate_id"], mnd_1)

        self.assertEqual(updated_ain["id"], ain_1["id"])
        self.assertEqual(updated_ain["bound_task_id"], task_1["id"])
        self.assertEqual(updated_ain["bound_mandate_id"], mnd_1)
        self.assertEqual(updated_ain["current_session_id"], new_ses["id"])

        refreshed_lease = self.service.get_lease(self.worker, lease_1["lease_id"])
        self.assertEqual(refreshed_lease["session_id"], new_ses["id"])

        # 若 Mandate 已撤销，轮转重验失败并整笔回滚（保持单活跃会话不变量）
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "UPDATE task_mandates SET status='revoked' WHERE id=?", (mnd_1,)
            )
            conn.commit()

        self._assert_domain_error(
            "mandate_revoked",
            403,
            lambda: self.service.rotate_agent_session(
                self.worker,
                ain_1["id"],
                expected_session_id=new_ses["id"],
                close_reason="second_checkpoint",
                idempotency_key="rotate-pos02-revoked",
            ),
        )
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            active_sessions = conn.execute(
                "SELECT id, seq_no FROM agent_sessions WHERE agent_instance_id=? AND status='active'",
                (ain_1["id"],),
            ).fetchall()
        self.assertEqual(active_sessions, [(new_ses["id"], 2)])

    def test_p1_id_neg_01_daemon_new_boot_supersedes_old_generation_and_rebuilds(
        self,
    ) -> None:
        """P1-ID-NEG-01: 守护进程新 boot_id 注册后旧代际与实例/会话/租约失活，旧写回全部确定性拒绝并记录审计。"""
        wrk_1, ins_1 = self._create_online_node("wrk-neg01", slots=2, boot_id="boot-1")
        prf_1 = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-fencing",
            display_name="Daemon Fencing Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=2,
            idempotency_key="prf-neg01",
        )["profile"]
        task_1 = self._create_ready_task("neg01-1")
        mnd_1 = self._insert_mandate("MND-neg01-1", task_1, profile_id=prf_1["id"])

        ain_1 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_1["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=task_1["id"],
            bound_mandate_id=mnd_1,
            idempotency_key="spawn-neg01",
        )["agent_instance"]
        ses_1 = self.service.open_agent_session(
            self.worker,
            ain_1["id"],
            executor_kind="codex_cli",
            task_id=task_1["id"],
            mandate_id=mnd_1,
            idempotency_key="open-neg01",
        )["session"]
        bundle_1 = self.service.acquire_lease(
            self.worker,
            task_1["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=task_1["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_1["id"],
            session_id=ses_1["id"],
            idempotency_key="lease-neg01",
        )
        lease_1 = bundle_1["lease"]
        attempt_1 = bundle_1["attempt"]
        task_running = self.service.transition_task(
            self.worker,
            task_1["id"],
            transition="start_execution",
            expected_lifecycle_status="ready",
            expected_version=task_1["version"],
            payload={},
            idempotency_key="start-neg01",
        )["task"]
        self.assertEqual(task_running["lifecycle_status"], "running")

        # 同一 WRK-1 注册新守护进程代际 INS-2 (boot-2)
        ins_2 = self.service.register_worker_instance(
            self.worker,
            wrk_1["id"],
            boot_id="boot-2",
            capabilities=["git", "python"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": 2},
            idempotency_key="ins-neg01-boot2",
        )["instance"]
        self.service.heartbeat_instance(
            self.worker,
            ins_2["instance_id"],
            status="online",
            metrics={"cpu_percent": 4.0, "memory_mb": 200, "disk_used_mb": 200},
            idempotency_key="beat-neg01-boot2",
        )
        self.assertNotEqual(ins_2["instance_id"], ins_1["instance_id"])

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            ins1_status = conn.execute(
                "SELECT status FROM worker_instances WHERE instance_id=?",
                (ins_1["instance_id"],),
            ).fetchone()[0]
            ain1_row = conn.execute(
                "SELECT lifecycle_status, stop_reason, current_session_id FROM agent_instances WHERE id=?",
                (ain_1["id"],),
            ).fetchone()
            ses1_row = conn.execute(
                "SELECT status, close_reason FROM agent_sessions WHERE id=?",
                (ses_1["id"],),
            ).fetchone()
            lease1_row = conn.execute(
                "SELECT status, revoked_reason FROM execution_leases WHERE lease_id=?",
                (lease_1["lease_id"],),
            ).fetchone()
        self.assertEqual(ins1_status, "offline")
        self.assertEqual(ain1_row, ("failed", "daemon_new_boot", None))
        self.assertEqual(ses1_row, ("aborted", "daemon_new_boot"))
        self.assertEqual(lease1_row, ("revoked", "new_boot"))

        # 旧代际发起心跳、派生实例、轮转会话、续租与结果写回全部确定性拒绝
        self._assert_domain_error(
            "instance_superseded",
            409,
            lambda: self.service.heartbeat_instance(
                self.worker,
                ins_1["instance_id"],
                status="online",
                metrics={"cpu_percent": 2.0, "memory_mb": 100, "disk_used_mb": 100},
                idempotency_key="old-beat-neg01",
            ),
        )
        self._assert_domain_error(
            "instance_superseded",
            409,
            lambda: self.service.spawn_agent_instance(
                self.developer,
                self.project["id"],
                profile_id=prf_1["id"],
                node_id=wrk_1["id"],
                daemon_instance_id=ins_1["instance_id"],
                idempotency_key="old-spawn-neg01",
            ),
        )
        self._assert_domain_error(
            "instance_superseded",
            409,
            lambda: self.service.rotate_agent_session(
                self.worker,
                ain_1["id"],
                expected_session_id=ses_1["id"],
                close_reason="stale_rotate",
                idempotency_key="old-rotate-neg01",
            ),
        )
        self._assert_domain_error(
            "lease_revoked",
            409,
            lambda: self.service.renew_lease(
                self.worker,
                lease_1["lease_id"],
                epoch=lease_1["epoch"],
                ttl_seconds=60,
                idempotency_key="old-renew-neg01",
            ),
        )
        self._assert_domain_error(
            "lease_revoked",
            409,
            lambda: self.service.transition_attempt(
                self.worker,
                attempt_1["id"],
                expected_status="running",
                status="succeeded",
                evidence={"dirty": True},
                lease_id=lease_1["lease_id"],
                lease_epoch=lease_1["epoch"],
                idempotency_key="old-attempt-neg01",
            ),
        )

        # TASK-1 无旧代际脏写入（保持换代回收后的 ready/pending），审计账本完整记录拒绝事件
        task_after = self.service.get_task(self.developer, task_1["id"])
        self.assertEqual(task_after["lifecycle_status"], "ready")
        self.assertEqual(task_after["execution_status"], "pending")
        att_after = self.service.get_attempt(self.developer, attempt_1["id"])
        self.assertEqual(att_after["status"], "failed")
        self.assertNotIn("dirty", att_after["evidence"])

        audits = self.service.list_audit(
            self.governor,
            project_id=None,
            object_type=None,
            object_id=None,
            actor_id=None,
            limit=500,
        )
        audit_actions = {item["action"] for item in audits}
        self.assertIn("worker.instance.heartbeat.rejected", audit_actions)
        self.assertIn("agent.instance.spawn.rejected", audit_actions)
        self.assertIn("agent.session.rotate.rejected", audit_actions)
        self.assertIn("lease.renew.rejected", audit_actions)
        self.assertIn("attempt.transition.rejected", audit_actions)

        # 受控重建：在新在线 INS-2 上将旧 AIN-1 收口为 recycled 并派生新实例与首条继承证据 Session
        rebuilt = self.service.rebuild_agent_instance_on_daemon(
            self.developer,
            ain_1["id"],
            target_node_id=wrk_1["id"],
            target_daemon_instance_id=ins_2["instance_id"],
            executor_kind="codex_cli",
            handoff_ref="handoff://rebuild-from-ins1",
            idempotency_key="rebuild-neg01",
        )
        self.assertEqual(rebuilt["old_instance"]["lifecycle_status"], "recycled")
        self.assertNotEqual(rebuilt["new_instance"]["id"], ain_1["id"])
        self.assertEqual(
            rebuilt["new_instance"]["daemon_instance_id"], ins_2["instance_id"]
        )
        self.assertEqual(rebuilt["session"]["seq_no"], 1)
        self.assertEqual(rebuilt["session"]["status"], "active")
        self.assertEqual(
            rebuilt["session"]["handoff_ref"], "handoff://rebuild-from-ins1"
        )

    def test_p1_id_neg_02_resource_slot_and_profile_concurrency_hard_limits(
        self,
    ) -> None:
        """P1-ID-NEG-02: 物理槽上限 resource_slot_exceeded 与 Profile 并发上限 profile_concurrency_exceeded。"""
        wrk_1, ins_1 = self._create_online_node("wrk-neg02-slots", slots=2, boot_id="b1")
        prf_wide = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-wide",
            display_name="Wide Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=4,
            idempotency_key="prf-neg02-wide",
        )["profile"]

        t1 = self._create_ready_task("neg02-1")
        t2 = self._create_ready_task("neg02-2")
        t3 = self._create_ready_task("neg02-3")
        m1 = self._insert_mandate("MND-neg02-1", t1, profile_id=prf_wide["id"])
        m2 = self._insert_mandate("MND-neg02-2", t2, profile_id=prf_wide["id"])
        m3 = self._insert_mandate("MND-neg02-3", t3, profile_id=prf_wide["id"])

        ain_1 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_wide["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=t1["id"],
            bound_mandate_id=m1,
            idempotency_key="spawn-neg02-1",
        )["agent_instance"]
        ain_2 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_wide["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=t2["id"],
            bound_mandate_id=m2,
            idempotency_key="spawn-neg02-2",
        )["agent_instance"]
        s1 = self.service.open_agent_session(
            self.worker,
            ain_1["id"],
            executor_kind="codex_cli",
            task_id=t1["id"],
            mandate_id=m1,
            idempotency_key="open-neg02-1",
        )["session"]
        s2 = self.service.open_agent_session(
            self.worker,
            ain_2["id"],
            executor_kind="codex_cli",
            task_id=t2["id"],
            mandate_id=m2,
            idempotency_key="open-neg02-2",
        )["session"]
        self.service.acquire_lease(
            self.worker,
            t1["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=t1["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_1["id"],
            session_id=s1["id"],
            idempotency_key="lease-neg02-1",
        )
        self.service.acquire_lease(
            self.worker,
            t2["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=t2["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_2["id"],
            session_id=s2["id"],
            idempotency_key="lease-neg02-2",
        )

        # 第 3 个实例在已占满 2 槽的 WRK-1 请求占槽派生被拒绝
        self._assert_domain_error(
            "resource_slot_exceeded",
            409,
            lambda: self.service.spawn_agent_instance(
                self.developer,
                self.project["id"],
                profile_id=prf_wide["id"],
                node_id=wrk_1["id"],
                daemon_instance_id=ins_1["instance_id"],
                bound_task_id=t3["id"],
                bound_mandate_id=m3,
                idempotency_key="spawn-neg02-3",
            ),
        )
        # 在已满 2 条活跃租约时请求第 3 条租约同样确定性抛 resource_slot_exceeded
        self._assert_domain_error(
            "resource_slot_exceeded",
            409,
            lambda: self.service.acquire_lease(
                self.worker,
                t3["id"],
                worker_id=wrk_1["id"],
                worker_instance_id=ins_1["instance_id"],
                revision_id=t3["current_revision_id"],
                ttl_seconds=60,
                idempotency_key="lease-neg02-3",
            ),
        )

        # Profile max_concurrent_instances=1 下并发派生第 2 个活跃实例抛 profile_concurrency_exceeded
        wrk_2, ins_2 = self._create_online_node(
            "wrk-neg02-profile", slots=4, boot_id="b1"
        )
        prf_single = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-single",
            display_name="Single Instance Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=1,
            idempotency_key="prf-neg02-single",
        )["profile"]

        ain_single_1 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_single["id"],
            node_id=wrk_2["id"],
            daemon_instance_id=ins_2["instance_id"],
            idempotency_key="spawn-single-1",
        )["agent_instance"]
        self.service.open_agent_session(
            self.worker,
            ain_single_1["id"],
            executor_kind="codex_cli",
            idempotency_key="open-single-1",
        )

        self._assert_domain_error(
            "profile_concurrency_exceeded",
            409,
            lambda: self.service.spawn_agent_instance(
                self.developer,
                self.project["id"],
                profile_id=prf_single["id"],
                node_id=wrk_2["id"],
                daemon_instance_id=ins_2["instance_id"],
                idempotency_key="spawn-single-2",
            ),
        )

        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            active_leases_wrk1 = conn.execute(
                "SELECT count(*) FROM execution_leases WHERE worker_id=? AND status='active'",
                (wrk_1["id"],),
            ).fetchone()[0]
            active_prf_single = conn.execute(
                """
                SELECT count(*) FROM agent_instances
                WHERE profile_id=?
                  AND lifecycle_status NOT IN ('stopped', 'failed', 'recycled')
                """,
                (prf_single["id"],),
            ).fetchone()[0]
            conn.execute(
                "UPDATE agent_profiles SET status='disabled' WHERE id=?",
                (prf_wide["id"],),
            )
            conn.commit()
        self.assertLessEqual(active_leases_wrk1, 2)
        self.assertEqual(active_leases_wrk1, 2)
        self.assertLessEqual(active_prf_single, 1)
        self.assertEqual(active_prf_single, 1)

        self._assert_domain_error(
            "profile_disabled",
            409,
            lambda: self.service.spawn_agent_instance(
                self.developer,
                self.project["id"],
                profile_id=prf_wide["id"],
                node_id=wrk_2["id"],
                daemon_instance_id=ins_2["instance_id"],
                idempotency_key="spawn-disabled-prf",
            ),
        )

    def test_p1_id_neg_03_forged_daemon_binding_and_stale_session_rejected(
        self,
    ) -> None:
        """P1-ID-NEG-03: 伪造 boot_id/INS-1 作 agent_instance_id 及旧 rotated 会话操作均被确定性拒绝。"""
        wrk_1, ins_1 = self._create_online_node("wrk-neg03-a", slots=2, boot_id="boot-neg03")
        wrk_2, ins_2 = self._create_online_node("wrk-neg03-b", slots=2, boot_id="boot-other")
        prf_1 = self.service.create_agent_profile(
            self.developer,
            self.project["id"],
            profile_key="coder-neg03",
            display_name="Session Guard Coder",
            role_kind="coder",
            allowed_actions=["attempt.transition"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            max_concurrent_instances=2,
            idempotency_key="prf-neg03",
        )["profile"]
        task_1 = self._create_ready_task("neg03-1")
        mnd_1 = self._insert_mandate("MND-neg03-1", task_1, profile_id=prf_1["id"])

        # daemon_instance_id 不属于 node_id -> invalid_daemon_binding (422)
        self._assert_domain_error(
            "invalid_daemon_binding",
            422,
            lambda: self.service.spawn_agent_instance(
                self.developer,
                self.project["id"],
                profile_id=prf_1["id"],
                node_id=wrk_1["id"],
                daemon_instance_id=ins_2["instance_id"],
                idempotency_key="spawn-mismatch-daemon",
            ),
        )

        # 将 boot_id 或 INS-1 直接传入 agent_instance_id -> invalid_daemon_binding (422)
        for forged_id in ("boot-neg03", ins_1["instance_id"]):
            self._assert_domain_error(
                "invalid_daemon_binding",
                422,
                lambda fid=forged_id: self.service.open_agent_session(
                    self.worker,
                    fid,
                    executor_kind="codex_cli",
                    idempotency_key=f"forged-open-{fid}",
                ),
            )
            self._assert_domain_error(
                "invalid_daemon_binding",
                422,
                lambda fid=forged_id: self.service.rotate_agent_session(
                    self.worker,
                    fid,
                    expected_session_id="SES-fake",
                    close_reason="forged",
                    idempotency_key=f"forged-rotate-{fid}",
                ),
            )
            self._assert_domain_error(
                "invalid_daemon_binding",
                422,
                lambda fid=forged_id: self.service.acquire_lease(
                    self.worker,
                    task_1["id"],
                    worker_id=wrk_1["id"],
                    worker_instance_id=ins_1["instance_id"],
                    revision_id=task_1["current_revision_id"],
                    ttl_seconds=60,
                    agent_instance_id=fid,
                    idempotency_key=f"forged-lease-{fid}",
                ),
            )

        ain_1 = self.service.spawn_agent_instance(
            self.developer,
            self.project["id"],
            profile_id=prf_1["id"],
            node_id=wrk_1["id"],
            daemon_instance_id=ins_1["instance_id"],
            bound_task_id=task_1["id"],
            bound_mandate_id=mnd_1,
            idempotency_key="spawn-neg03-ok",
        )["agent_instance"]
        ses_1 = self.service.open_agent_session(
            self.worker,
            ain_1["id"],
            executor_kind="codex_cli",
            task_id=task_1["id"],
            mandate_id=mnd_1,
            idempotency_key="open-neg03-ses1",
        )["session"]

        # 已有 active 会话时非幂等重复调用 open_agent_session -> active_session_conflict (409)
        self._assert_domain_error(
            "active_session_conflict",
            409,
            lambda: self.service.open_agent_session(
                self.worker,
                ain_1["id"],
                executor_kind="codex_cli",
                task_id=task_1["id"],
                mandate_id=mnd_1,
                idempotency_key="open-neg03-dup",
            ),
        )

        bundle = self.service.acquire_lease(
            self.worker,
            task_1["id"],
            worker_id=wrk_1["id"],
            worker_instance_id=ins_1["instance_id"],
            revision_id=task_1["current_revision_id"],
            ttl_seconds=60,
            agent_instance_id=ain_1["id"],
            session_id=ses_1["id"],
            idempotency_key="lease-neg03",
        )
        lease_1 = bundle["lease"]
        attempt_1 = bundle["attempt"]

        rotated = self.service.rotate_agent_session(
            self.worker,
            ain_1["id"],
            expected_session_id=ses_1["id"],
            close_reason="rotate_once",
            idempotency_key="rotate-neg03-1",
        )
        ses_2 = rotated["new_session"]
        self.assertEqual(rotated["previous_session"]["status"], "rotated")
        self.assertEqual(ses_2["status"], "active")

        # 使用已置为 rotated 的旧 SES-1 再次调用 rotate_agent_session -> stale_session (409)
        self._assert_domain_error(
            "stale_session",
            409,
            lambda: self.service.rotate_agent_session(
                self.worker,
                ain_1["id"],
                expected_session_id=ses_1["id"],
                close_reason="stale_rotate_again",
                idempotency_key="rotate-neg03-stale",
            ),
        )

        # 使用已置为 rotated 的旧 SES-1 提交执行结果 -> stale_session (409)
        self._assert_domain_error(
            "stale_session",
            409,
            lambda: self.service.transition_attempt(
                self.worker,
                attempt_1["id"],
                expected_status="pending",
                status="running",
                evidence={},
                lease_id=lease_1["lease_id"],
                lease_epoch=lease_1["epoch"],
                session_id=ses_1["id"],
                idempotency_key="attempt-neg03-stale-ses",
            ),
        )

        # 新活跃 SES-2 正常推进执行状态成功
        progressed = self.service.transition_attempt(
            self.worker,
            attempt_1["id"],
            expected_status="pending",
            status="running",
            evidence={"session_verified": ses_2["id"]},
            lease_id=lease_1["lease_id"],
            lease_epoch=lease_1["epoch"],
            session_id=ses_2["id"],
            idempotency_key="attempt-neg03-active-ses",
        )["attempt"]
        self.assertEqual(progressed["status"], "running")

        # 数据库部分唯一索引 uq_active_session_per_agent_instance 保证单实例活跃会话数恒 <= 1
        with contextlib.closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            active_count = conn.execute(
                "SELECT count(*) FROM agent_sessions WHERE agent_instance_id=? AND status='active'",
                (ain_1["id"],),
            ).fetchone()[0]
            self.assertEqual(active_count, 1)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO agent_sessions (
                        id, project_id, agent_instance_id, profile_id, task_id, mandate_id,
                        seq_no, previous_session_id, executor_kind, status,
                        evidence_summary_json, opened_at, version
                    ) VALUES (?, ?, ?, ?, ?, ?, 99, ?, 'codex_cli', 'active', '{}', '2026-11-30T00:00:00+00:00', 1)
                    """,
                    (
                        "SES-dup-active",
                        self.project["id"],
                        ain_1["id"],
                        prf_1["id"],
                        task_1["id"],
                        mnd_1,
                        ses_2["id"],
                    ),
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
