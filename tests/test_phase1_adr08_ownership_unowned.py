"""Phase 1 切片 C（ADR-08 §4–§5）TDD 验收。

覆盖 P1-ADR08-OWN-POS-01..02 / OWN-NEG-01..02 / UNO-POS-01 / UNO-NEG-01..02：
人类归属原子接手转接与目标解耦、无主任务自主策略封顶、阻塞升级、超时挂起
与三分类资源结算（BRV-1/2/3）。全部使用 tempfile 隔离临时 SQLite，零仓库写入。
"""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService

_TS = "2026-12-04T00:00:00+00:00"


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _row(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _execute(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _build(tmp: Path) -> dict:
    db_path = tmp / "own.db"
    database = Database(f"sqlite:///{db_path.as_posix()}")
    database.migrate()
    service = LedgerService(database, offline_seconds=30.0, lease_ttl_seconds=120)

    _, gov_token = service.bootstrap_actor("Governor")
    governor = service.authenticate(gov_token)

    def mk(name: str, t: str):
        return service.authenticate(
            service.create_actor(governor, name=name, actor_type=t)["token"]
        )

    dev_a = mk("DevA", "developer")
    dev_b = mk("DevB", "developer")
    dev_c = mk("DevC", "developer")
    tester = mk("Tester", "tester")
    agent = mk("Agent", "agent_service")
    worker = mk("Worker", "worker_service")

    project = service.create_project(
        governor, name="Own", description="own", idempotency_key="prj"
    )["project"]
    for member, role in (
        (dev_a, "developer"),
        (dev_b, "developer"),
        (dev_c, "developer"),
        (tester, "tester"),
        (agent, "agent_service"),
        (worker, "worker_service"),
    ):
        service.add_member(
            governor,
            project["id"],
            actor_id=member.actor_id,
            project_role=role,
            idempotency_key=f"mem-{member.actor_id}",
        )

    w = service.create_worker(
        worker,
        name="wrk",
        capabilities=["git"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 100000,
            "slots": 8,
        },
        idempotency_key="wrk",
    )["worker"]
    daemon = service.register_worker_instance(
        worker,
        w["id"],
        boot_id="boot",
        capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": 8},
        idempotency_key="ins",
    )["instance"]["instance_id"]
    service.heartbeat_instance(
        worker,
        daemon,
        status="online",
        metrics={"cpu_percent": 5.0, "memory_mb": 256, "disk_used_mb": 200},
        idempotency_key="beat",
    )
    profile = service.create_agent_profile(
        dev_a,
        project["id"],
        profile_key="prf",
        display_name="Profile",
        role_kind="coder",
        allowed_actions=["task.read", "revision.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        max_concurrent_instances=8,
        idempotency_key="prf",
    )["profile"]

    return {
        "tmp": tmp,
        "db_path": db_path,
        "database": database,
        "service": service,
        "governor": governor,
        "dev_a": dev_a,
        "dev_b": dev_b,
        "dev_c": dev_c,
        "tester": tester,
        "agent": agent,
        "worker": worker,
        "project": project,
        "worker_row": w,
        "daemon": daemon,
        "profile": profile,
    }


def _insert_lease(sc: dict, task: dict, *, attempt_id: str, lease_id: str) -> None:
    ts = datetime.now().astimezone().isoformat()
    far = (datetime.now().astimezone() + timedelta(hours=1)).isoformat()
    _execute(
        sc["db_path"],
        "INSERT INTO execution_attempts (id, task_id, revision_id, worker_id, agent_id, "
        "lease_id, worker_instance_id, lease_epoch, fencing_token, agent_instance_id, "
        "session_id, status, attempt_no, started_at, finished_at, evidence_json, "
        "idempotency_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            attempt_id,
            task["id"],
            task["current_revision_id"],
            sc["worker_row"]["id"],
            sc["worker"].actor_id,
            None,
            sc["daemon"],
            1,
            1,
            None,
            None,
            "running",
            1,
            ts,
            None,
            "{}",
            f"att-{attempt_id}",
            ts,
        ),
    )
    _execute(
        sc["db_path"],
        "INSERT INTO execution_leases (lease_id, task_id, revision_id, attempt_id, worker_id, "
        "worker_instance_id, agent_instance_id, session_id, mandate_id, budget_reservation_id, "
        "epoch, fencing_token, status, acquired_at, renewed_at, expires_at, released_at, "
        "revoked_at, revoked_reason, created_by, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
        "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            lease_id,
            task["id"],
            task["current_revision_id"],
            attempt_id,
            sc["worker_row"]["id"],
            sc["daemon"],
            None,
            None,
            None,
            None,
            1,
            1,
            "active",
            ts,
            None,
            far,
            None,
            None,
            None,
            sc["worker"].actor_id,
            1,
        ),
    )


def _mk_task_mandate(sc: dict, *, tokens: int = 1000, calls: int = 5,
                     actions=None, tools=None) -> dict:
    service = sc["service"]
    pid = sc["project"]["id"]
    task = service.create_task(
        sc["dev_a"],
        project_id=pid,
        title="Own Task",
        goal="own",
        priority="P2",
        difficulty="D2",
        acceptance_criteria=["a"],
        constraints=["c"],
        target_merge_risk="M1",
        target_release_risk="R0",
        idempotency_key=f"task-{tokens}-{calls}",
    )["task"]
    mandate = service.issue_task_mandate(
        sc["dev_a"],
        task["id"],
        revision_id=task["current_revision_id"],
        target_profile_id=sc["profile"]["id"],
        allowed_actions=actions or ["task.read", "revision.read"],
        allowed_tools=tools or ["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        budget_envelope={
            "max_concurrent_slots": 4,
            "max_calls": calls,
            "max_total_tokens": tokens,
            "max_cost_micros": 0,
        },
        max_merge_risk="M1",
        max_release_risk="R0",
        idempotency_key=f"mnd-{task['id']}",
    )["mandate"]
    pool = service.create_budget_pool(
        sc["dev_a"],
        pid,
        pool_key=f"pool-{task['id']}",
        max_concurrent_slots=32,
        max_calls=1000,
        max_total_tokens=10_000_000,
        max_cost_micros=0,
        enforce_token_cap=True,
        enforce_cost_cap=False,
        idempotency_key=f"pool-{task['id']}",
    )["pool"]
    envelope = service.allocate_task_budget_envelope(
        sc["dev_a"],
        task["id"],
        pool_id=pool["id"],
        mandate_id=mandate["id"],
        parent_envelope_id=None,
        max_concurrent_slots=4,
        max_calls=calls,
        max_total_tokens=tokens,
        max_cost_micros=0,
        idempotency_key=f"env-{task['id']}",
    )["envelope"]
    inst = service.spawn_agent_instance(
        sc["dev_a"],
        pid,
        profile_id=sc["profile"]["id"],
        node_id=sc["worker_row"]["id"],
        daemon_instance_id=sc["daemon"],
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key=f"ain-{task['id']}",
    )["agent_instance"]
    sess = service.open_agent_session(
        sc["worker"],
        inst["id"],
        executor_kind="codex_cli",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key=f"ses-{task['id']}",
    )["session"]
    return {
        "task": task,
        "mandate": mandate,
        "envelope": envelope,
        "pool": pool,
        "instance": inst,
        "session": sess,
    }


def _setup_policy(sc: dict, *, status: str = "active", key: str = "pap") -> dict:
    service = sc["service"]
    return service.upsert_project_autonomous_policy(
        sc["governor"],
        sc["project"]["id"],
        allowed_event_sources=["patrol_drift"],
        allowed_actions=["task.read", "revision.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        max_difficulty="D2",
        max_merge_risk="M1",
        max_release_risk="R0",
        max_concurrent_slots=4,
        max_calls=20,
        max_total_tokens=5000,
        max_cost_micros=0,
        escalation_timeout_seconds=60,
        status=status,
        idempotency_key=key,
    )["policy"]


def _autonomous_scenario(sc: dict) -> dict:
    service = sc["service"]
    pid = sc["project"]["id"]
    policy = _setup_policy(sc)
    pool = service.create_budget_pool(
        sc["dev_a"],
        pid,
        pool_key="apool",
        max_concurrent_slots=32,
        max_calls=1000,
        max_total_tokens=10_000_000,
        max_cost_micros=0,
        enforce_token_cap=True,
        enforce_cost_cap=False,
        idempotency_key="apool",
    )["pool"]
    created = service.create_autonomous_task(
        sc["agent"],
        pid,
        event_source="patrol_drift",
        origin_ref="EVT-1",
        title="Uno Task",
        goal="uno",
        priority_band="background",
        difficulty="D1",
        target_profile_id=sc["profile"]["id"],
        requested_actions=["task.read", "revision.read"],
        requested_tools=["read_file"],
        requested_executors=["codex_cli"],
        requested_path_prefixes=["control_plane/"],
        requested_budget={
            "max_concurrent_slots": 4,
            "max_calls": 10,
            "max_total_tokens": 2000,
            "max_cost_micros": 0,
        },
        acceptance_criteria=["a"],
        constraints=["c"],
        idempotency_key="auto",
        pool_id=pool["id"],
    )
    task = created["task"]
    mandate = created["mandate"]
    envelope = created["envelope"]
    inst = service.spawn_agent_instance(
        sc["dev_a"],
        pid,
        profile_id=sc["profile"]["id"],
        node_id=sc["worker_row"]["id"],
        daemon_instance_id=sc["daemon"],
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key="ain-uno",
    )["agent_instance"]
    sess = service.open_agent_session(
        sc["worker"],
        inst["id"],
        executor_kind="codex_cli",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key="ses-uno",
    )["session"]
    common = {
        "envelope_id": envelope["id"],
        "mandate_id": mandate["id"],
        "expected_mandate_version": mandate["mandate_version"],
        "agent_instance_id": inst["id"],
        "session_id": sess["id"],
        "executor_kind": "codex_cli",
        "bound_enforcement_mode": "native_hard_cap",
        "slots": 1,
        "calls": 1,
        "bound_cost_micros": 0,
    }
    b1 = service.reserve_budget(
        sc["agent"], bound_tokens=500, idempotency_key="b1", **common
    )["reservation"]
    service.mark_reservation_dispatched(
        sc["agent"], b1["id"], external_request_ref="req1", idempotency_key="d1"
    )
    service.settle_budget_reservation(
        sc["agent"],
        b1["id"],
        usage_kind="actual",
        actual_calls=1,
        actual_tokens=300,
        actual_cost_micros=0,
        evidence_ref="ev1",
        idempotency_key="s1",
    )
    b2 = service.reserve_budget(
        sc["agent"], bound_tokens=500, idempotency_key="b2", **common
    )["reservation"]
    b3 = service.reserve_budget(
        sc["agent"], bound_tokens=400, idempotency_key="b3", **common
    )["reservation"]
    service.mark_reservation_dispatched(
        sc["agent"], b3["id"], external_request_ref="req3", idempotency_key="d3"
    )
    _insert_lease(sc, task, attempt_id="ATT-UNO", lease_id="LSE-UNO")
    esc = service.escalate_unowned_task(
        sc["agent"],
        task["id"],
        escalation_reason="human_decision_required",
        summary="blocked awaiting human",
        idempotency_key="esc",
    )
    claim = esc["claim_entry"]
    timeout_at = datetime.fromisoformat(claim["timeout_at"])
    now_override = (timeout_at + timedelta(seconds=1)).isoformat()
    service.suspend_timed_out_unowned_task(
        sc["governor"],
        claim["id"],
        process_terminated_verified=True,
        now_override=now_override,
        idempotency_key="sus",
    )
    return {
        "policy": policy,
        "pool": pool,
        "task": task,
        "mandate": mandate,
        "envelope": envelope,
        "instance": inst,
        "session": sess,
        "brv1": b1["id"],
        "brv2": b2["id"],
        "brv3": b3["id"],
        "claim_id": claim["id"],
    }


class Phase1Adr08OwnershipUnownedTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sc = _build(Path(self._tmp.name))
        self.addCleanup(self.sc["database"].dispose)

    # ================= ④ 人类归属与授权分离 =================
    def test_p1_adr08_own_pos_01_takeover_transfer_keeps_worker(self):
        sc = self.sc
        service = sc["service"]
        task = service.create_task(
            sc["dev_a"],
            project_id=sc["project"]["id"],
            title="T1",
            goal="g",
            priority="P2",
            difficulty="D2",
            acceptance_criteria=["a"],
            constraints=["c"],
            idempotency_key="t1",
        )["task"]
        self.assertEqual(task["initiator_id"], sc["dev_a"].actor_id)
        self.assertEqual(task["current_owner_id"], sc["dev_a"].actor_id)
        _insert_lease(sc, task, attempt_id="ATT-1", lease_id="LSE-1")
        _execute(
            sc["db_path"],
            "UPDATE tasks SET lifecycle_status='running', execution_status='running' WHERE id = ?",
            (task["id"],),
        )

        r1 = service.change_task_ownership(
            sc["dev_b"], task["id"], mode="takeover",
            expected_owner_version=1, idempotency_key="own1",
        )
        self.assertEqual(r1["current_owner_id"], sc["dev_b"].actor_id)
        self.assertEqual(r1["previous_owner_id"], sc["dev_a"].actor_id)
        r2 = service.change_task_ownership(
            sc["dev_b"], task["id"], mode="transfer",
            target_owner_id=sc["dev_c"].actor_id,
            expected_owner_version=2, idempotency_key="own2",
        )
        self.assertEqual(r2["current_owner_id"], sc["dev_c"].actor_id)
        row = _row(
            sc["db_path"],
            "SELECT initiator_id, current_owner_id, owner_version, current_revision_no, "
            "lifecycle_status FROM tasks WHERE id = ?", (task["id"],),
        )
        self.assertEqual(row[0], sc["dev_a"].actor_id)
        self.assertEqual(row[1], sc["dev_c"].actor_id)
        self.assertEqual(row[2], 3)
        self.assertEqual(row[3], 1)
        self.assertEqual(row[4], "running")
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM execution_leases WHERE lease_id = 'LSE-1'"),
            "active",
        )
        ev = _scalar(
            sc["db_path"],
            "SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type LIKE 'task.ownership.%'",
            (task["id"],),
        )
        self.assertGreaterEqual(ev, 2)

    def test_p1_adr08_own_pos_02_revision_decoupled_from_owner(self):
        sc = self.sc
        service = sc["service"]
        task = service.create_task(
            sc["dev_a"],
            project_id=sc["project"]["id"],
            title="T2",
            goal="g",
            priority="P2",
            difficulty="D2",
            acceptance_criteria=["a"],
            constraints=["c"],
            idempotency_key="t2",
        )["task"]
        service.change_task_ownership(
            sc["dev_b"], task["id"], mode="takeover",
            expected_owner_version=1, idempotency_key="o1",
        )
        service.change_task_ownership(
            sc["dev_b"], task["id"], mode="transfer",
            target_owner_id=sc["dev_c"].actor_id,
            expected_owner_version=2, idempotency_key="o2",
        )
        rev2 = service.create_revision(
            sc["dev_a"], task["id"], expected_revision_no=1,
            title="R2", goal="g2", acceptance_criteria=["a"], constraints=["c"],
            claim_ownership=False, idempotency_key="rev2",
        )
        self.assertEqual(rev2["revision"]["revision_no"], 2)
        row = _row(
            sc["db_path"],
            "SELECT current_owner_id, owner_version, current_revision_no FROM tasks WHERE id = ?",
            (task["id"],),
        )
        self.assertEqual(row[0], sc["dev_c"].actor_id)
        self.assertEqual(row[1], 3)
        self.assertEqual(row[2], 2)
        patched = service.patch_task(
            sc["dev_b"], task["id"], expected_revision_no=2,
            title=None, goal=None, priority=None, difficulty=None,
            acceptance_criteria=None, constraints=None,
            claim_ownership=True, expected_owner_version=3, idempotency_key="rev3",
        )
        self.assertEqual(patched["revision"]["revision_no"], 3)
        row = _row(
            sc["db_path"],
            "SELECT current_owner_id, owner_version FROM tasks WHERE id = ?",
            (task["id"],),
        )
        self.assertEqual(row[0], sc["dev_b"].actor_id)
        self.assertEqual(row[1], 4)

    def test_p1_adr08_own_neg_01_concurrent_and_role_and_initiator(self):
        sc = self.sc
        service = sc["service"]
        task = service.create_task(
            sc["dev_a"],
            project_id=sc["project"]["id"],
            title="T3",
            goal="g",
            priority="P2",
            difficulty="D2",
            acceptance_criteria=["a"],
            constraints=["c"],
            idempotency_key="t3",
        )["task"]
        barrier = threading.Barrier(2)
        results: list = []
        lock = threading.Lock()

        def contender(actor, key):
            barrier.wait()
            try:
                r = service.change_task_ownership(
                    actor, task["id"], mode="takeover",
                    expected_owner_version=1, idempotency_key=key,
                )
                with lock:
                    results.append(("ok", r["current_owner_id"]))
            except DomainError as exc:
                with lock:
                    results.append(("err", exc.code, exc.status_code))

        threads = [
            threading.Thread(target=contender, args=(sc["dev_b"], "c1")),
            threading.Thread(target=contender, args=(sc["dev_c"], "c2")),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ok = [r for r in results if r[0] == "ok"]
        err = [r for r in results if r[0] == "err"]
        self.assertEqual(len(ok), 1)
        self.assertEqual(len(err), 1)
        self.assertEqual(err[0][1], "ownership_version_conflict")
        self.assertEqual(err[0][2], 409)

        with self.assertRaises(DomainError) as cm:
            service.change_task_ownership(
                sc["tester"], task["id"], mode="takeover",
                expected_owner_version=0, idempotency_key="bad1",
            )
        self.assertIn(cm.exception.code, ("invalid_task_owner_role", "forbidden"))
        self.assertEqual(cm.exception.status_code, 403)

        outsider = service.authenticate(
            service.create_actor(sc["governor"], name="Outsider", actor_type="developer")["token"]
        )
        with self.assertRaises(DomainError) as cm2:
            service.change_task_ownership(
                outsider, task["id"], mode="takeover",
                expected_owner_version=0, idempotency_key="bad2",
            )
        self.assertEqual(cm2.exception.status_code, 403)

        with self.assertRaises(DomainError) as cm3:
            service.change_task_ownership(
                sc["dev_b"], task["id"], mode="transfer",
                target_owner_id=sc["tester"].actor_id,
                expected_owner_version=0, idempotency_key="bad3",
            )
        self.assertEqual(cm3.exception.code, "invalid_task_owner_role")
        self.assertEqual(cm3.exception.status_code, 403)

        conn = sqlite3.connect(str(sc["db_path"]))
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "UPDATE tasks SET initiator_id = ? WHERE id = ?",
                    (sc["dev_b"].actor_id, task["id"]),
                )
        finally:
            conn.close()

    def test_p1_adr08_own_neg_02_ownership_never_expands_mandate(self):
        sc = self.sc
        service = sc["service"]
        ctx = _mk_task_mandate(sc, tokens=1000, calls=5, actions=["task.read"], tools=["read_file"])
        before = _row(
            sc["db_path"],
            "SELECT status, max_merge_risk, max_release_risk, allowed_tools_json, "
            "budget_envelope_json, mandate_version FROM task_mandates WHERE id = ?",
            (ctx["mandate"]["id"],),
        )
        service.change_task_ownership(
            sc["governor"], ctx["task"]["id"], mode="takeover",
            expected_owner_version=1, idempotency_key="govtake",
        )
        after = _row(
            sc["db_path"],
            "SELECT status, max_merge_risk, max_release_risk, allowed_tools_json, "
            "budget_envelope_json, mandate_version FROM task_mandates WHERE id = ?",
            (ctx["mandate"]["id"],),
        )
        self.assertEqual(before, after)

        with self.assertRaises(DomainError) as cm:
            service.authorize_execution_point(
                sc["dev_a"],
                mandate_id=ctx["mandate"]["id"],
                expected_mandate_version=ctx["mandate"]["mandate_version"],
                agent_instance_id=ctx["instance"]["id"],
                session_id=ctx["session"]["id"],
                project_id=sc["project"]["id"],
                action="task.read",
                tool_name="edit_file",
                executor_kind="codex_cli",
            )
        self.assertEqual(cm.exception.code, "mandate_scope_exceeded")
        self.assertEqual(cm.exception.status_code, 403)

        with self.assertRaises(DomainError) as cm2:
            service.reserve_budget(
                sc["dev_a"],
                envelope_id=ctx["envelope"]["id"],
                mandate_id=ctx["mandate"]["id"],
                expected_mandate_version=ctx["mandate"]["mandate_version"],
                agent_instance_id=ctx["instance"]["id"],
                session_id=ctx["session"]["id"],
                executor_kind="codex_cli",
                bound_enforcement_mode="native_hard_cap",
                slots=1,
                calls=1,
                bound_tokens=1500,
                bound_cost_micros=0,
                idempotency_key="overbudget",
            )
        self.assertIn(cm2.exception.code, ("parent_budget_exceeded", "budget_exceeded"))
        self.assertEqual(cm2.exception.status_code, 409)

        _execute(
            sc["db_path"],
            "UPDATE tasks SET target_merge_risk = 'M3' WHERE id = ?",
            (ctx["task"]["id"],),
        )
        dmr = service.evaluate_orthogonal_dmr(
            sc["dev_a"], ctx["task"]["id"], mandate_id=ctx["mandate"]["id"]
        )
        self.assertTrue(dmr["m3_approval_required"])
        self.assertFalse(dmr["mandate_allowed"])

    # ================= ⑤ 无主任务策略与三分类结算 =================
    def test_p1_adr08_uno_pos_01_full_lifecycle_three_class(self):
        sc = self.sc
        service = sc["service"]
        scen = _autonomous_scenario(sc)
        self.assertIsNone(scen["task"]["initiator_id"])
        self.assertIsNone(scen["task"]["current_owner_id"])
        self.assertEqual(scen["mandate"]["human_grantor_id"], sc["governor"].actor_id)
        task_id = scen["task"]["id"]
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM unowned_claim_queue WHERE id = ?", (scen["claim_id"],)),
            "timed_out_suspended",
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT report_type FROM cabinet_reports WHERE id = "
                "(SELECT cabinet_report_id FROM unowned_claim_queue WHERE id = ?)",
                (scen["claim_id"],),
            ),
            "blocked",
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT target_channel FROM cabinet_reports WHERE id = "
                "(SELECT cabinet_report_id FROM unowned_claim_queue WHERE id = ?)",
                (scen["claim_id"],),
            ),
            "group_chat",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT lifecycle_status FROM tasks WHERE id = ?", (task_id,)),
            "paused",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM execution_leases WHERE lease_id = 'LSE-UNO'"),
            "revoked",
        )
        self.assertEqual(
            int(_scalar(sc["db_path"], "SELECT active_slots_held FROM budget_pools WHERE id = ?", (scen["pool"]["id"],))),
            0,
        )
        self.assertEqual(
            int(_scalar(sc["db_path"], "SELECT settled_tokens FROM task_budget_envelopes WHERE id = ?", (scen["envelope"]["id"],))),
            300,
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM budget_reservations WHERE id = ?", (scen["brv2"],)),
            "released",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM budget_reservations WHERE id = ?", (scen["brv3"],)),
            "conservative_held",
        )
        self.assertEqual(
            int(_scalar(sc["db_path"], "SELECT held_tokens FROM budget_reservations WHERE id = ?", (scen["brv3"],))),
            400,
        )
        self.assertEqual(
            int(_scalar(sc["db_path"], "SELECT conservative_held_tokens FROM task_budget_envelopes WHERE id = ?", (scen["envelope"]["id"],))),
            400,
        )
        service.change_task_ownership(
            sc["dev_a"], task_id, mode="takeover",
            expected_owner_version=1, idempotency_key="claimfinal",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM unowned_claim_queue WHERE id = ?", (scen["claim_id"],)),
            "claimed",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT current_owner_id FROM tasks WHERE id = ?", (task_id,)),
            sc["dev_a"].actor_id,
        )

    def test_p1_adr08_uno_neg_01_policy_ceiling_rejections(self):
        sc = self.sc
        service = sc["service"]
        _setup_policy(sc)
        pid = sc["project"]["id"]

        def attempt(**over):
            base = dict(
                event_source="patrol_drift",
                origin_ref="EVT-x",
                title="bad",
                goal="bad",
                priority_band="background",
                difficulty="D1",
                target_profile_id=sc["profile"]["id"],
                requested_actions=["task.read", "revision.read"],
                requested_tools=["read_file"],
                requested_executors=["codex_cli"],
                requested_path_prefixes=["control_plane/"],
                requested_budget={
                    "max_concurrent_slots": 4,
                    "max_calls": 10,
                    "max_total_tokens": 2000,
                    "max_cost_micros": 0,
                },
                acceptance_criteria=["a"],
                constraints=["c"],
            )
            base.update(over)
            return service.create_autonomous_task(
                sc["agent"], pid, idempotency_key=over.get("_key", "bad"), **{k: v for k, v in base.items() if not k.startswith("_")}
            )

        with self.assertRaises(DomainError) as cm:
            attempt(difficulty="D3", _key="bad-d3")
        self.assertEqual(cm.exception.code, "autonomous_policy_ceiling_exceeded")
        self.assertEqual(cm.exception.status_code, 403)

        with self.assertRaises(DomainError) as cm:
            attempt(requested_tools=["write_file"], _key="bad-tool")
        self.assertEqual(cm.exception.code, "autonomous_policy_ceiling_exceeded")

        with self.assertRaises(DomainError) as cm:
            attempt(
                requested_budget={
                    "max_concurrent_slots": 4,
                    "max_calls": 10,
                    "max_total_tokens": 999999,
                    "max_cost_micros": 0,
                },
                _key="bad-budget",
            )
        self.assertEqual(cm.exception.code, "autonomous_policy_ceiling_exceeded")

        with self.assertRaises(DomainError) as cm:
            attempt(event_source="random_chat", _key="bad-src")
        self.assertEqual(cm.exception.code, "unauthorized_autonomous_event_source")
        self.assertEqual(cm.exception.status_code, 403)

        _setup_policy(sc, status="disabled", key="pap-disabled")
        with self.assertRaises(DomainError) as cm:
            attempt(_key="bad-disabled")
        self.assertEqual(cm.exception.code, "autonomous_policy_missing_or_disabled")
        self.assertEqual(cm.exception.status_code, 403)

        self.assertEqual(
            int(_scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM tasks WHERE project_id = ? AND origin_type = 'agent_event'",
                (pid,),
            )),
            0,
        )

    def test_p1_adr08_uno_neg_02_forged_and_conservative_hold_guard(self):
        sc = self.sc
        service = sc["service"]
        _setup_policy(sc)
        with self.assertRaises(DomainError) as cm:
            service.create_autonomous_task(
                sc["agent"],
                sc["project"]["id"],
                event_source="patrol_drift",
                origin_ref="EVT-f",
                title="forge",
                goal="f",
                target_profile_id=sc["profile"]["id"],
                requested_actions=["task.read", "revision.read"],
                requested_tools=["read_file"],
                requested_executors=["codex_cli"],
                requested_path_prefixes=["control_plane/"],
                requested_budget={
                    "max_concurrent_slots": 4,
                    "max_calls": 10,
                    "max_total_tokens": 2000,
                    "max_cost_micros": 0,
                },
                acceptance_criteria=["a"],
                constraints=["c"],
                initiator_id=sc["dev_a"].actor_id,
                idempotency_key="forge",
            )
        self.assertEqual(cm.exception.code, "forged_human_initiator_rejected")
        self.assertEqual(cm.exception.status_code, 422)

        scen = _autonomous_scenario(sc)
        with self.assertRaises(DomainError) as cm2:
            service.release_budget_reservation(
                sc["governor"], scen["brv3"], reason="bad release", idempotency_key="rel3"
            )
        self.assertEqual(cm2.exception.code, "reservation_already_dispatched")
        self.assertEqual(cm2.exception.status_code, 409)

        with self.assertRaises(DomainError) as cm3:
            service.reconcile_conservative_hold(
                sc["governor"], scen["brv3"],
                resolution="reconciled_released",
                verified_calls=0, verified_tokens=0, verified_cost_micros=0,
                evidence_ref="", evidence_sha256="",
                idempotency_key="recon-empty",
            )
        self.assertEqual(cm3.exception.code, "reconciliation_evidence_required")
        self.assertEqual(cm3.exception.status_code, 422)

        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM budget_reservations WHERE id = ?", (scen["brv3"],)),
            "conservative_held",
        )
        self.assertEqual(
            int(_scalar(sc["db_path"], "SELECT held_tokens FROM budget_reservations WHERE id = ?", (scen["brv3"],))),
            400,
        )


if __name__ == "__main__":
    unittest.main()
