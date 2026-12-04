"""Phase 1 切片 B（ADR-08 §1–§3）TDD 验收：能力准入、三档调度与 D/M/R 正交。

覆盖 P1-ADR08-T-POS-01..02 / NEG-01..02、P-POS-01..02 / NEG-01..02、
DMR-POS-01 / NEG-01..02。全部使用 tempfile 隔离临时 SQLite，零仓库写入。
"""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService

_TS = "2026-12-04T00:00:00+00:00"
_BUDGET_ENVELOPE = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 0,
}
_BASE = "a" * 40
_HEAD = "b" * 40
_SHA256 = "c" * 64


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _execute(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _build(tmp: Path, *, slots: int = 2) -> dict:
    db_path = tmp / "tpdmr.db"
    database = Database(f"sqlite:///{db_path.as_posix()}")
    database.migrate()
    service = LedgerService(database, offline_seconds=30.0, lease_ttl_seconds=120)

    _, gov_token = service.bootstrap_actor("Governor")
    governor = service.authenticate(gov_token)
    developer = service.authenticate(
        service.create_actor(governor, name="Dev", actor_type="developer")["token"]
    )
    worker = service.authenticate(
        service.create_actor(governor, name="Worker", actor_type="worker_service")[
            "token"
        ]
    )
    project = service.create_project(
        governor, name="TPDMR Project", description="tpdmr", idempotency_key="prj"
    )["project"]
    for member, role in ((developer, "developer"), (worker, "worker_service")):
        service.add_member(
            governor,
            project["id"],
            actor_id=member.actor_id,
            project_role=role,
            idempotency_key=f"mem-{member.actor_id}",
        )

    def make_node(tag: str) -> tuple[dict, str]:
        row = service.create_worker(
            worker,
            name=f"wrk-{tag}",
            capabilities=["git"],
            resource_limits={
                "cpu_percent": 80,
                "memory_mb": 8192,
                "disk_mb": 10240,
                "slots": slots,
            },
            idempotency_key=f"wrk-{tag}",
        )["worker"]
        instance = service.register_worker_instance(
            worker,
            row["id"],
            boot_id=f"boot-{tag}",
            capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": slots},
            idempotency_key=f"ins-{tag}",
        )["instance"]
        service.heartbeat_instance(
            worker,
            instance["instance_id"],
            status="online",
            metrics={"cpu_percent": 5.0, "memory_mb": 256, "disk_used_mb": 200},
            idempotency_key=f"beat-{tag}",
        )
        return row, instance["instance_id"]

    worker1, daemon1 = make_node("one")
    worker2, daemon2 = make_node("two")

    created = service.create_task(
        developer,
        project_id=project["id"],
        title="TPDMR Task",
        goal="tpdmr",
        priority="P2",
        difficulty="D2",
        acceptance_criteria=["assert"],
        constraints=["scope"],
        target_merge_risk="M1",
        target_release_risk="R0",
        idempotency_key="task",
    )["task"]
    task = service.transition_task(
        developer,
        created["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=created["version"],
        payload={},
        idempotency_key="task-ready",
    )["task"]

    profile = service.create_agent_profile(
        developer,
        project["id"],
        profile_key="prf",
        display_name="Profile",
        role_kind="coder",
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        max_concurrent_instances=2,
        idempotency_key="prf",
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
        max_merge_risk="M1",
        max_release_risk="R0",
        idempotency_key="mnd",
    )["mandate"]
    pool = service.create_budget_pool(
        developer,
        project["id"],
        pool_key="pool",
        max_concurrent_slots=2,
        max_calls=10,
        max_total_tokens=10000,
        max_cost_micros=0,
        enforce_token_cap=True,
        enforce_cost_cap=False,
        idempotency_key="pool",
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
        idempotency_key="env",
    )["envelope"]
    agent_instance = service.spawn_agent_instance(
        developer,
        project["id"],
        profile_id=profile["id"],
        node_id=worker1["id"],
        daemon_instance_id=daemon1,
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key="spawn",
    )["agent_instance"]
    session = service.open_agent_session(
        worker,
        agent_instance["id"],
        executor_kind="codex_cli",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key="open",
    )["session"]

    return {
        "tmp": tmp,
        "db_path": db_path,
        "database": database,
        "service": service,
        "governor": governor,
        "developer": developer,
        "worker": worker,
        "project": project,
        "task": task,
        "profile": profile,
        "mandate": mandate,
        "pool": pool,
        "envelope": envelope,
        "agent_instance": agent_instance,
        "session": session,
        "worker1": worker1,
        "daemon1": daemon1,
        "worker2": worker2,
        "daemon2": daemon2,
    }


def _queue_entry(sc: dict, task: dict, *, band: str, priority: str, enqueued_at: str, tag: str) -> str:
    entry_id = f"WPQ-{tag}"
    _execute(
        sc["db_path"],
        "INSERT INTO worker_pool_queue (id, project_id, task_id, revision_id, revision_no, "
        "priority, priority_band, starvation_promoted, status, enqueued_at, claimed_lease_id, "
        "claimed_by_worker_id, cancel_reason, requeue_count, last_requeue_reason, "
        "last_requeue_at, created_by, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
        "?, ?, ?, ?, ?, ?)",
        (
            entry_id,
            sc["project"]["id"],
            task["id"],
            task["current_revision_id"],
            task["current_revision_no"],
            priority,
            band,
            0,
            "queued",
            enqueued_at,
            None,
            None,
            None,
            0,
            None,
            None,
            sc["developer"].actor_id,
            1,
        ),
    )
    return entry_id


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
    }


class Phase1Adr08TpdMrTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sc = _build(Path(self._tmp.name))
        self.addCleanup(self.sc["database"].dispose)

    # ---------- helpers ----------
    def _new_ready_task(self, tag: str, *, difficulty="D2", merge="M1", release="R0", priority="P2") -> dict:
        sc = self.sc
        created = sc["service"].create_task(
            sc["developer"],
            project_id=sc["project"]["id"],
            title=f"Task {tag}",
            goal=tag,
            priority=priority,
            difficulty=difficulty,
            acceptance_criteria=["a"],
            constraints=["c"],
            target_merge_risk=merge,
            target_release_risk=release,
            idempotency_key=f"task-{tag}",
        )["task"]
        return sc["service"].transition_task(
            sc["developer"],
            created["id"],
            transition="ready",
            expected_lifecycle_status="draft",
            expected_version=created["version"],
            payload={},
            idempotency_key=f"ready-{tag}",
        )["task"]

    def _claim(self, task: dict, key: str):
        return self.sc["service"].claim_next_v2(
            self.sc["worker"],
            self.sc["daemon1"],
            project_id=self.sc["project"]["id"],
            ttl_seconds=120,
            max_candidates=10,
            idempotency_key=key,
        )

    def _record_edit_evidence(self, key: str = "cev-edit") -> dict:
        sc = self.sc
        return sc["service"].record_capability_evidence(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            capability_key="code_edit",
            executor_kind="codex_cli",
            model_id="model-A",
            env_fingerprint="env-win-sbx",
            verified_tools=["read_file"],
            safety_test_passed=True,
            evidence_ref=f"evidence/{key}.json",
            evidence_sha256=_SHA256,
            idempotency_key=key,
        )["evidence"]

    def _prepare_v2_candidate(
        self,
        tag: str,
        *,
        band: str,
        priority: str,
        enqueued_at: str,
        merge: str = "M1",
        release: str = "R0",
        budget_calls: int = 5,
        reserved_calls: int = 0,
        with_mandate: bool = True,
        with_instance: bool = True,
    ) -> dict:
        sc = self.sc
        service = sc["service"]
        task = self._new_ready_task(
            tag, merge=merge, release=release, priority=priority
        )
        _queue_entry(
            sc,
            task,
            band=band,
            priority=priority,
            enqueued_at=enqueued_at,
            tag=tag,
        )
        ctx: dict = {"task": task, "entry": f"WPQ-{tag}"}
        if with_mandate:
            mandate = service.issue_task_mandate(
                sc["developer"],
                task["id"],
                revision_id=task["current_revision_id"],
                target_profile_id=sc["profile"]["id"],
                allowed_actions=["task.read"],
                allowed_tools=["read_file"],
                allowed_executors=["codex_cli"],
                allowed_path_prefixes=["control_plane/"],
                budget_envelope=_BUDGET_ENVELOPE,
                max_merge_risk=merge,
                max_release_risk=release,
                idempotency_key=f"mnd-{tag}",
            )["mandate"]
            envelope = service.allocate_task_budget_envelope(
                sc["developer"],
                task["id"],
                pool_id=sc["pool"]["id"],
                mandate_id=mandate["id"],
                parent_envelope_id=None,
                max_concurrent_slots=2,
                max_calls=budget_calls,
                max_total_tokens=3000,
                max_cost_micros=0,
                idempotency_key=f"env-{tag}",
            )["envelope"]
            if reserved_calls:
                _execute(
                    sc["db_path"],
                    "UPDATE task_budget_envelopes SET reserved_calls = ? WHERE id = ?",
                    (reserved_calls, envelope["id"]),
                )
            ctx.update(mandate=mandate, envelope=envelope)
        if with_instance and with_mandate:
            instance = service.spawn_agent_instance(
                sc["developer"],
                sc["project"]["id"],
                profile_id=sc["profile"]["id"],
                node_id=sc["worker1"]["id"],
                daemon_instance_id=sc["daemon1"],
                bound_task_id=task["id"],
                bound_mandate_id=ctx["mandate"]["id"],
                idempotency_key=f"spawn-{tag}",
            )["agent_instance"]
            session = service.open_agent_session(
                sc["worker"],
                instance["id"],
                executor_kind="codex_cli",
                task_id=task["id"],
                mandate_id=ctx["mandate"]["id"],
                idempotency_key=f"sess-{tag}",
            )["session"]
            ctx.update(agent_instance=instance, session=session)
        return ctx

    def _claim_v2(self, key: str):
        sc = self.sc
        return sc["service"].claim_next_v2(
            sc["worker"],
            sc["daemon1"],
            project_id=sc["project"]["id"],
            ttl_seconds=120,
            max_candidates=10,
            idempotency_key=key,
            profile_id=sc["profile"]["id"],
            executor_kind="codex_cli",
            model_id="model-A",
            model_capabilities=["code_edit"],
            available_tools=["read_file"],
            env_fingerprint="env-win-sbx",
            required_capabilities=["code_edit"],
            required_tools=["read_file"],
        )

    def _evaluate_cap(self, *, model="model-A", model_caps=None, tools=None, env="env-win-sbx",
                      required=None, required_tools=None, mandate_id=None, legacy=None,
                      agent_instance_id=None):
        sc = self.sc
        return sc["service"].evaluate_capability_admission(
            sc["developer"],
            task_id=sc["task"]["id"],
            revision_id=sc["task"]["current_revision_id"],
            profile_id=sc["profile"]["id"],
            mandate_id=mandate_id or sc["mandate"]["id"],
            node_id=sc["worker1"]["id"],
            daemon_instance_id=sc["daemon1"],
            executor_kind="codex_cli",
            model_id=model,
            model_capabilities=model_caps if model_caps is not None else ["code_edit"],
            available_tools=tools if tools is not None else ["read_file"],
            env_fingerprint=env,
            required_capabilities=required if required is not None else ["code_edit"],
            required_tools=required_tools if required_tools is not None else ["read_file"],
            agent_instance_id=agent_instance_id or sc["agent_instance"]["id"],
            legacy_tier_override=legacy,
            idempotency_key=None,
        )

    # ---------- §1 T 能力准入 ----------
    def test_p1_adr08_t_pos_01_six_factor_and_model_switch(self):
        sc = self.sc
        service = sc["service"]
        first = service.record_capability_evidence(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            capability_key="code_edit",
            executor_kind="codex_cli",
            model_id="model-A",
            env_fingerprint="env-win-sbx",
            verified_tools=["read_file"],
            safety_test_passed=True,
            evidence_ref="evidence/a.json",
            evidence_sha256=_SHA256,
            idempotency_key="cev-a",
        )["evidence"]
        second = service.record_capability_evidence(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            capability_key="code_edit",
            executor_kind="codex_cli",
            model_id="model-B",
            env_fingerprint="env-win-sbx",
            verified_tools=["read_file"],
            safety_test_passed=True,
            evidence_ref="evidence/b.json",
            evidence_sha256=_SHA256,
            idempotency_key="cev-b",
        )["evidence"]

        admitted_a = self._evaluate_cap(model="model-A")
        self.assertEqual(admitted_a["verdict"], "admitted")
        self.assertEqual(admitted_a["matched_evidence_ids"], [first["id"]])
        admitted_b = self._evaluate_cap(model="model-B")
        self.assertEqual(admitted_b["verdict"], "admitted")
        self.assertEqual(admitted_b["matched_evidence_ids"], [second["id"]])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM runtime_capability_admissions WHERE verdict = 'admitted'",
            ),
            2,
        )

    def test_p1_adr08_t_pos_02_legacy_roster_tiers_stay_readable(self):
        sc = self.sc
        service = sc["service"]
        extra = service.authenticate(
            service.create_actor(sc["governor"], name="ExtraRoster", actor_type="agent_service")[
                "token"
            ]
        )
        identities = [
            sc["governor"].actor_id,
            sc["developer"].actor_id,
            sc["worker"].actor_id,
            extra.actor_id,
        ]
        _execute(
            sc["db_path"],
            "INSERT INTO org_departments (id, project_id, department_key, display_name, "
            "max_active_agents, allowed_tiers_json, status, created_by, created_at, "
            "updated_at, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("DEP-1", sc["project"]["id"], "works", "Works", 4, '["T1","T2","T3","T4"]',
             "active", sc["governor"].actor_id, _TS, _TS, 1),
        )
        for tier, identity_id in zip(("T1", "T2", "T3", "T4"), identities):
            _execute(
                sc["db_path"],
                "INSERT INTO org_agent_rosters (id, project_id, department_id, "
                "agent_identity_id, instance_id, position_key, capability_tier, "
                "certification_status, certified_by, certified_at, created_by, "
                "created_at, updated_at, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"ROS-{tier}", sc["project"]["id"], "DEP-1",
                    identity_id, None, f"pos-{tier}", tier, "certified",
                    sc["governor"].actor_id, _TS, sc["governor"].actor_id, _TS, _TS, 1,
                ),
            )
        tiers = [
            _scalar(
                sc["db_path"],
                "SELECT capability_tier FROM org_agent_rosters WHERE id = ?",
                (f"ROS-{tier}",),
            )
            for tier in ("T1", "T2", "T3", "T4")
        ]
        self.assertEqual(tiers, ["T1", "T2", "T3", "T4"])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='org_agent_rosters'",
            ),
            1,
        )

    def test_p1_adr08_t_neg_01_model_tools_env_change_rejected(self):
        sc = self.sc
        sc["service"].record_capability_evidence(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            capability_key="code_edit",
            executor_kind="codex_cli",
            model_id="model-A",
            env_fingerprint="env-win-sbx",
            verified_tools=["read_file"],
            safety_test_passed=True,
            evidence_ref="evidence/a.json",
            evidence_sha256=_SHA256,
            idempotency_key="cev-only-a",
        )
        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap(model="model-unverified")
        self.assertEqual(ctx.exception.code, "capability_evidence_missing")
        self.assertEqual(ctx.exception.status_code, 409)

        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap(tools=[], required_tools=["read_file"])
        self.assertEqual(ctx.exception.code, "capability_factor_mismatch")
        self.assertEqual(ctx.exception.status_code, 409)

        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap(env="env-other")
        self.assertEqual(ctx.exception.code, "capability_evidence_missing")

        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM runtime_capability_admissions WHERE verdict = 'denied'",
            ),
            3,
        )

    def test_p1_adr08_t_neg_02_legacy_tier_cannot_bypass(self):
        sc = self.sc
        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap()
        self.assertEqual(ctx.exception.code, "capability_evidence_missing")
        self.assertEqual(ctx.exception.status_code, 409)

        evidence = sc["service"].record_capability_evidence(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            capability_key="code_edit",
            executor_kind="codex_cli",
            model_id="model-A",
            env_fingerprint="env-win-sbx",
            verified_tools=["read_file"],
            safety_test_passed=False,
            evidence_ref="evidence/unsafe.json",
            evidence_sha256=_SHA256,
            idempotency_key="cev-unsafe",
        )["evidence"]
        self.assertEqual(evidence["safety_test_passed"], 0)
        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap()
        self.assertEqual(ctx.exception.code, "capability_evidence_missing")

        good = sc["service"].record_capability_evidence(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            capability_key="code_edit",
            executor_kind="codex_cli",
            model_id="model-A",
            env_fingerprint="env-win-sbx",
            verified_tools=["read_file"],
            safety_test_passed=True,
            evidence_ref="evidence/good.json",
            evidence_sha256=_SHA256,
            idempotency_key="cev-good",
        )["evidence"]
        sc["service"].revoke_capability_evidence(
            sc["developer"],
            good["id"],
            expected_version=good["version"],
            reason="revoked for test",
            idempotency_key="cev-revoke",
        )
        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap()
        self.assertEqual(ctx.exception.code, "capability_evidence_revoked_or_expired")

        with self.assertRaises(DomainError) as ctx:
            self._evaluate_cap(legacy="T3")
        self.assertEqual(ctx.exception.code, "legacy_t_tier_admission_forbidden")
        self.assertEqual(ctx.exception.status_code, 422)

    # ---------- §2 P 三档与公平调度 ----------
    def test_p1_adr08_p_pos_01_urgent_after_release_without_preemption(self):
        sc = self.sc
        service = sc["service"]
        bg = self._new_ready_task("bg", priority="P3")
        norm = self._new_ready_task("norm", priority="P2")
        later = self._new_ready_task("later", priority="P2")
        _execute(
            sc["db_path"],
            "UPDATE tasks SET priority_band = 'background' WHERE id = ?",
            (bg["id"],),
        )
        lease = service.acquire_lease(
            sc["worker"],
            bg["id"],
            worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"],
            revision_id=bg["current_revision_id"],
            ttl_seconds=120,
            idempotency_key="bg-acquire",
        )["lease"]
        _queue_entry(sc, norm, band="normal", priority="P2",
                     enqueued_at="2026-12-04T00:00:01+00:00", tag="norm")
        _queue_entry(sc, later, band="normal", priority="P2",
                     enqueued_at="2026-12-04T00:00:02+00:00", tag="later")

        current = service.get_task(sc["developer"], later["id"])
        service.set_task_priority_band(
            sc["developer"],
            later["id"],
            priority_band="urgent",
            expected_version=current["version"],
            idempotency_key="later-urgent",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM execution_leases WHERE lease_id = ?", (lease["lease_id"],)),
            "active",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT priority_band FROM tasks WHERE id = ?", (later["id"],)),
            "urgent",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT priority FROM worker_pool_queue WHERE task_id = ?", (later["id"],)),
            "P0",
        )

        service.release_lease(
            sc["worker"], lease["lease_id"], epoch=lease["epoch"], idempotency_key="bg-release"
        )
        claimed = self._claim(norm, "claim-pos1")
        self.assertEqual(claimed["claimed"]["lease"]["task_id"], later["id"])

    def test_p1_adr08_p_pos_02_background_starvation_promotion(self):
        sc = self.sc
        service = sc["service"]
        fairness = service.configure_scheduler_fairness(
            sc["developer"],
            sc["project"]["id"],
            max_non_background_streak=2,
            background_max_wait_seconds=1_000_000_000,
            expected_version=0,
            idempotency_key="fairness",
        )["fairness"]
        self.assertEqual(fairness["max_non_background_streak"], 2)

        bg = self._new_ready_task("bg1", priority="P3")
        tasks = [self._new_ready_task(f"urg{i}", priority="P0") for i in range(1, 5)]
        _execute(sc["db_path"], "UPDATE tasks SET priority_band = 'background' WHERE id = ?", (bg["id"],))
        _queue_entry(sc, bg, band="background", priority="P3",
                     enqueued_at="2026-12-04T00:00:00+00:00", tag="bg1")
        for index, task in enumerate(tasks, start=1):
            _queue_entry(sc, task, band="urgent", priority="P0",
                         enqueued_at=f"2026-12-04T00:00:0{index}+00:00", tag=f"urg{index}")

        claimed_ids = []
        for index in range(3):
            result = self._claim(tasks[0], f"claim-fair-{index}")
            claimed = result["claimed"]
            claimed_ids.append(claimed["lease"]["task_id"])
            attempt = claimed["attempt"]
            lease = claimed["lease"]
            service.transition_attempt(
                sc["worker"], attempt["id"], expected_status="pending", status="running",
                evidence={}, lease_id=lease["lease_id"], lease_epoch=lease["epoch"],
                idempotency_key=f"run-fair-{index}",
            )
            service.transition_attempt(
                sc["worker"], attempt["id"], expected_status="running", status="succeeded",
                evidence={}, lease_id=lease["lease_id"], lease_epoch=lease["epoch"],
                idempotency_key=f"done-fair-{index}",
            )

        self.assertEqual(claimed_ids[:2], [tasks[0]["id"], tasks[1]["id"]])
        self.assertEqual(claimed_ids[2], bg["id"])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT starvation_promoted FROM worker_pool_queue WHERE task_id = ?",
                (bg["id"],),
            ),
            1,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT consecutive_non_background_dispatches FROM scheduler_fairness_states "
                "WHERE project_id = ?",
                (sc["project"]["id"],),
            ),
            0,
        )

    def test_p1_adr08_p_neg_01_urgent_cannot_bypass_hard_limits(self):
        sc = self.sc
        service = sc["service"]
        mandate_base = self._new_ready_task("mnd-neg", priority="P2")
        neg_mandate = service.issue_task_mandate(
            sc["developer"],
            mandate_base["id"],
            revision_id=mandate_base["current_revision_id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=_BUDGET_ENVELOPE,
            max_merge_risk="M1",
            max_release_risk="R0",
            idempotency_key="mnd-neg",
        )["mandate"]
        service.revoke_task_mandate(
            sc["developer"],
            neg_mandate["id"],
            expected_mandate_version=neg_mandate["mandate_version"],
            reason="revoked for admission test",
            idempotency_key="revoke-mnd-neg",
        )
        with self.assertRaises(DomainError) as ctx:
            service.evaluate_capability_admission(
                sc["developer"],
                task_id=sc["task"]["id"],
                revision_id=sc["task"]["current_revision_id"],
                profile_id=sc["profile"]["id"],
                mandate_id=neg_mandate["id"],
                node_id=sc["worker1"]["id"],
                daemon_instance_id=sc["daemon1"],
                executor_kind="codex_cli",
                model_id="model-A",
                model_capabilities=["code_edit"],
                available_tools=["read_file"],
                env_fingerprint="env-win-sbx",
                required_capabilities=["code_edit"],
                required_tools=["read_file"],
                agent_instance_id=sc["agent_instance"]["id"],
                idempotency_key=None,
            )
        self.assertEqual(ctx.exception.code, "mandate_required")
        self.assertEqual(ctx.exception.status_code, 403)

        over = _claim_budget(sc, "over")
        over["calls"] = 999
        _queue_entry(
            sc, sc["task"], band="urgent", priority="P0",
            enqueued_at="2026-12-04T00:00:00+00:00", tag="neg-base",
        )
        with self.assertRaises(DomainError) as ctx:
            service.claim_next_v2(
                sc["worker"], sc["daemon1"], project_id=sc["project"]["id"],
                ttl_seconds=120, max_candidates=5, idempotency_key="over-budget", budget=over,
            )
        self.assertIn(ctx.exception.code, {"budget_exceeded", "parent_budget_exceeded"})

        with self.assertRaises(DomainError) as ctx:
            service.claim_next_v2(
                sc["worker"], sc["daemon1"], project_id=sc["project"]["id"],
                ttl_seconds=120, max_candidates=5, idempotency_key="no-evidence",
                profile_id=sc["profile"]["id"],
                mandate_id=sc["mandate"]["id"],
                agent_instance_id=sc["agent_instance"]["id"],
                executor_kind="codex_cli",
                model_id="model-A",
                model_capabilities=["code_edit"],
                available_tools=["read_file"],
                env_fingerprint="env-win-sbx",
                required_capabilities=["code_edit"],
                required_tools=["read_file"],
            )
        self.assertEqual(ctx.exception.code, "no_eligible_queued_task")
        self.assertEqual(ctx.exception.status_code, 409)

        full = self._new_ready_task("slot-full", priority="P0")
        _execute(sc["db_path"], "UPDATE tasks SET priority_band = 'urgent' WHERE id = ?", (full["id"],))
        _queue_entry(sc, full, band="urgent", priority="P0",
                     enqueued_at="2026-12-04T00:00:01+00:00", tag="slot-full")
        held = service.acquire_lease(
            sc["worker"], sc["task"]["id"], worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"], revision_id=sc["task"]["current_revision_id"],
            ttl_seconds=120, idempotency_key="fill-slot",
        )["lease"]
        self.assertEqual(held["status"], "active")
        with self.assertRaises(DomainError) as ctx:
            service.claim_next_v2(
                sc["worker"], sc["daemon1"], project_id=sc["project"]["id"],
                ttl_seconds=120, max_candidates=5, idempotency_key="slot-blocked",
            )
        self.assertIn(ctx.exception.code, {"resource_slot_exceeded", "no_eligible_queued_task"})
        self.assertEqual(ctx.exception.status_code, 409)

    def test_p1_adr08_p_neg_02_invalid_band_and_preemption_rejected(self):
        sc = self.sc
        service = sc["service"]
        version = service.get_task(sc["developer"], sc["task"]["id"])["version"]
        for bad in ("P0", "super_urgent"):
            with self.assertRaises(DomainError) as ctx:
                service.set_task_priority_band(
                    sc["developer"], sc["task"]["id"], priority_band=bad,
                    expected_version=version, idempotency_key=f"bad-{bad}",
                )
            self.assertEqual(ctx.exception.code, "invalid_priority_band")
            self.assertEqual(ctx.exception.status_code, 422)

        lease = service.acquire_lease(
            sc["worker"], sc["task"]["id"], worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"], revision_id=sc["task"]["current_revision_id"],
            ttl_seconds=120, idempotency_key="preempt-lease",
        )["lease"]
        with self.assertRaises(DomainError) as ctx:
            service.set_task_priority_band(
                sc["developer"], sc["task"]["id"], priority_band="urgent",
                expected_version=version, preempt_running=True, idempotency_key="preempt",
            )
        self.assertEqual(ctx.exception.code, "priority_preemption_not_supported")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT status FROM execution_leases WHERE lease_id = ?", (lease["lease_id"],)),
            "active",
        )

    def test_p1_adr08_p_rework_invalid_mandate_not_admitted(self):
        sc = self.sc
        _queue_entry(
            sc, sc["task"], band="urgent", priority="P0",
            enqueued_at="2026-12-04T00:00:00+00:00", tag="nobind",
        )
        with self.assertRaises(DomainError) as ctx:
            self._claim_v2("claim-nobind")
        self.assertEqual(ctx.exception.code, "no_eligible_queued_task")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT status FROM worker_pool_queue WHERE id = 'WPQ-nobind'",
            ),
            "queued",
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM execution_leases WHERE task_id = ?",
                (sc["task"]["id"],),
            ),
            0,
        )

    def test_p1_adr08_p_rework_budget_exhausted_urgent_skipped(self):
        sc = self.sc
        _execute(
            sc["db_path"],
            "UPDATE workers SET resource_limits_json = ? WHERE id = ?",
            (
                '{"cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": 4}',
                sc["worker1"]["id"],
            ),
        )
        _execute(
            sc["db_path"],
            "UPDATE worker_instances SET resource_limits_json = ? WHERE instance_id = ?",
            ('{"cpu_percent": 80, "memory_mb": 8192, "slots": 4}', sc["daemon1"]),
        )
        _execute(
            sc["db_path"],
            "UPDATE agent_profiles SET max_concurrent_instances = 4 WHERE id = ?",
            (sc["profile"]["id"],),
        )
        self._record_edit_evidence("cev-budget")
        blocked = self._prepare_v2_candidate(
            "budgetA", band="urgent", priority="P0",
            enqueued_at="2026-12-04T00:00:00+00:00",
            budget_calls=1, reserved_calls=1,
        )
        allowed = self._prepare_v2_candidate(
            "budgetB", band="normal", priority="P2",
            enqueued_at="2026-12-04T00:00:01+00:00",
        )
        claimed = self._claim_v2("claim-budget")
        self.assertEqual(
            claimed["claimed"]["lease"]["task_id"], allowed["task"]["id"]
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT status FROM worker_pool_queue WHERE id = ?",
                (blocked["entry"],),
            ),
            "queued",
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM execution_leases WHERE task_id = ?",
                (blocked["task"]["id"],),
            ),
            0,
        )

    def test_p1_adr08_p_rework_ineligible_background_no_pseudo_promotion(self):
        sc = self.sc
        service = sc["service"]
        service.configure_scheduler_fairness(
            sc["developer"], sc["project"]["id"],
            max_non_background_streak=1,
            background_max_wait_seconds=1_000_000_000,
            expected_version=0, idempotency_key="fair-rework",
        )
        self._record_edit_evidence("cev-fair")
        self._prepare_v2_candidate(
            "ineligible-bg", band="background", priority="P3",
            enqueued_at="2026-12-04T00:00:00+00:00",
            with_mandate=False, with_instance=False,
        )
        urgent = self._prepare_v2_candidate(
            "eligible-urg", band="urgent", priority="P0",
            enqueued_at="2026-12-04T00:00:01+00:00",
        )
        claimed = self._claim_v2("claim-fair")
        self.assertEqual(claimed["claimed"]["lease"]["task_id"], urgent["task"]["id"])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT starvation_promoted FROM worker_pool_queue WHERE id = ?",
                (urgent["entry"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT consecutive_non_background_dispatches FROM scheduler_fairness_states "
                "WHERE project_id = ?",
                (sc["project"]["id"],),
            ),
            1,
        )

    def test_p1_adr08_p_rework_all_denied_no_eligible(self):
        sc = self.sc
        _queue_entry(
            sc, sc["task"], band="normal", priority="P2",
            enqueued_at="2026-12-04T00:00:00+00:00", tag="deny-all",
        )
        with self.assertRaises(DomainError) as ctx:
            self._claim_v2("claim-deny-all")
        self.assertEqual(ctx.exception.code, "no_eligible_queued_task")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertGreaterEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM runtime_capability_admissions "
                "WHERE verdict = 'denied'",
            ),
            1,
        )

    # ---------- §3 D/M/R ----------
    def _delivery(self, task: dict, tag: str, changed_files: list[str]) -> dict:
        sc = self.sc
        acquired = sc["service"].acquire_lease(
            sc["worker"], task["id"], worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"], revision_id=task["current_revision_id"],
            ttl_seconds=120, idempotency_key=f"dlv-lease-{tag}",
        )
        attempt = acquired["attempt"]
        lease = acquired["lease"]
        sc["service"].transition_attempt(
            sc["worker"], attempt["id"], expected_status="pending", status="running",
            evidence={}, lease_id=lease["lease_id"], lease_epoch=lease["epoch"],
            idempotency_key=f"dlv-run-{tag}",
        )
        sc["service"].transition_attempt(
            sc["worker"], attempt["id"], expected_status="running", status="succeeded",
            evidence={}, lease_id=lease["lease_id"], lease_epoch=lease["epoch"],
            idempotency_key=f"dlv-done-{tag}",
        )
        return sc["service"].create_delivery(
            sc["developer"],
            task["id"],
            payload={
                "revision_id": task["current_revision_id"],
                "revision_no": task["current_revision_no"],
                "attempt_id": attempt["id"],
                "base_sha": _BASE,
                "head_sha": _HEAD,
                "branch_name": f"feat/tpdmr-{tag}",
                "worktree_ref": ".runtime/worktrees/v22-migration",
                "changed_files": changed_files,
                "diff_summary": "tpdmr delivery",
                "fencing_token": lease["fencing_token"],
            },
            idempotency_key=f"dlv-{tag}",
        )["delivery"]

    def test_p1_adr08_dmr_pos_01_d1_hits_m3_but_r_stays_r0(self):
        sc = self.sc
        service = sc["service"]
        service.create_module_rule(
            sc["developer"], sc["project"]["id"],
            payload={
                "module_key": "security",
                "path_prefixes": ["control_plane/security"],
                "required_ci_checks": ["unit-test"],
                "required_review_layers": ["security"],
                "min_merge_tier": "M3",
            },
            idempotency_key="rule-m3",
        )
        task = self._new_ready_task("dmr", difficulty="D1", merge="M1", release="R0")
        delivery = self._delivery(task, "dmr", ["control_plane/security/policy.py"])
        result = service.evaluate_orthogonal_dmr(
            sc["developer"], task["id"], delivery_id=delivery["delivery_id"], target_env="staging",
            mandate_id=sc["mandate"]["id"],
        )
        self.assertEqual(result["difficulty"], "D1")
        self.assertEqual(result["effective_merge_risk"], "M3")
        self.assertEqual(result["effective_release_risk"], "R0")
        self.assertTrue(result["m3_approval_required"])
        self.assertFalse(result["r3_approval_required"])
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT difficulty FROM tasks WHERE id = ?", (task["id"],)),
            "D1",
        )
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT target_release_risk FROM tasks WHERE id = ?", (task["id"],)),
            "R0",
        )
        approval = service.create_m3_approval(
            sc["governor"], task["id"],
            payload={
                "expected_revision_no": task["current_revision_no"],
                "delivery_id": delivery["delivery_id"],
                "head_sha": _HEAD,
                "approval_ref": "APR-1",
            },
            idempotency_key="m3-approve",
        )["approval"]
        self.assertTrue(approval["approval_id"])

    def test_p1_adr08_dmr_pos_01_gate_allowed_after_independent_review(self):
        sc = self.sc
        service = sc["service"]
        service.create_module_rule(
            sc["developer"], sc["project"]["id"],
            payload={
                "module_key": "security",
                "path_prefixes": ["control_plane/security"],
                "required_ci_checks": ["unit-test"],
                "required_review_layers": ["security"],
                "min_merge_tier": "M3",
            },
            idempotency_key="rule-gate",
        )
        tester = service.authenticate(
            service.create_actor(
                sc["governor"], name="TesterGate", actor_type="tester"
            )["token"]
        )
        service.add_member(
            sc["governor"], sc["project"]["id"], actor_id=tester.actor_id,
            project_role="tester", idempotency_key="mem-tester",
        )
        task = self._new_ready_task("gate", difficulty="D1", merge="M1", release="R0")
        lease = service.acquire_lease(
            sc["worker"], task["id"], worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"], revision_id=task["current_revision_id"],
            ttl_seconds=120, idempotency_key="gate-lease",
        )
        current = service.get_task(sc["developer"], task["id"])
        service.transition_task(
            sc["worker"], task["id"], transition="start_execution",
            expected_lifecycle_status="ready", expected_version=current["version"],
            payload={}, idempotency_key="gate-start",
        )
        current = service.get_task(sc["developer"], task["id"])
        service.transition_task(
            sc["worker"], task["id"], transition="execution_succeeded",
            expected_lifecycle_status="running", expected_version=current["version"],
            payload={}, idempotency_key="gate-exec",
        )
        current = service.get_task(sc["developer"], task["id"])
        service.transition_task(
            tester, task["id"], transition="start_test",
            expected_lifecycle_status="awaiting_test", expected_version=current["version"],
            payload={}, idempotency_key="gate-test",
        )
        delivery = service.create_delivery(
            sc["developer"], task["id"],
            payload={
                "revision_id": task["current_revision_id"],
                "revision_no": task["current_revision_no"],
                "attempt_id": lease["attempt"]["id"],
                "base_sha": _BASE,
                "head_sha": _HEAD,
                "branch_name": "feat/gate",
                "worktree_ref": ".runtime/worktrees/v22-migration",
                "changed_files": ["control_plane/security/policy.py"],
                "diff_summary": "gate delivery",
                "fencing_token": lease["lease"]["fencing_token"],
            },
            idempotency_key="gate-delivery",
        )["delivery"]
        reviewed = service.submit_acceptance_review(
            tester, task["id"],
            payload={
                "revision_id": task["current_revision_id"],
                "revision_no": task["current_revision_no"],
                "attempt_id": lease["attempt"]["id"],
                "base_sha": _BASE,
                "head_sha": _HEAD,
                "branch_name": "feat/gate",
                "verdict": "passed",
                "commands": [
                    {
                        "command": "python -m unittest tests",
                        "working_dir": ".",
                        "exit_code": 0,
                        "output_summary": "gate suite passed",
                        "env_summary": "Python 3.14 / temp SQLite",
                        "started_at": _TS,
                        "finished_at": _TS,
                    }
                ],
                "failure_reason": "",
            },
            idempotency_key="gate-review",
        )
        review_id = reviewed["review"]["review_id"]
        service.record_ci_check(
            sc["developer"], delivery["delivery_id"],
            payload={
                "head_sha": _HEAD,
                "check_name": "unit-test",
                "status": "passed",
                "exit_code": 0,
                "evidence_sha256": _SHA256,
                "run_ref": "local/gate",
            },
            idempotency_key="gate-ci",
        )
        service.submit_layer_review(
            sc["governor"], review_id,
            payload={
                "layer": "security",
                "verdict": "passed",
                "head_sha": _HEAD,
                "evidence_sha256": _SHA256,
                "failure_reason": "",
            },
            idempotency_key="gate-layer",
        )
        service.create_m3_approval(
            sc["governor"], task["id"],
            payload={
                "expected_revision_no": task["current_revision_no"],
                "delivery_id": delivery["delivery_id"],
                "head_sha": _HEAD,
                "approval_ref": "APR-GATE",
            },
            idempotency_key="gate-m3",
        )
        gate = service.check_merge_gate(
            sc["developer"], task["id"],
            expected_revision_no=task["current_revision_no"],
            base_sha=_BASE, head_sha=_HEAD,
        )
        self.assertTrue(gate["allowed"], gate)
        self.assertEqual(gate["reasons"], [])

    def test_p1_adr08_dmr_neg_01_low_d_cannot_skip_m3_or_mandate(self):
        sc = self.sc
        service = sc["service"]
        service.create_module_rule(
            sc["developer"], sc["project"]["id"],
            payload={
                "module_key": "security",
                "path_prefixes": ["control_plane/security"],
                "required_ci_checks": ["unit-test"],
                "required_review_layers": ["security"],
                "min_merge_tier": "M3",
            },
            idempotency_key="rule-m3-neg",
        )
        task = self._new_ready_task("dmr-neg", difficulty="D1", merge="M1", release="R0")
        delivery = self._delivery(task, "dmr-neg", ["control_plane/security/policy.py"])
        gate = service.check_merge_gate(
            sc["developer"], task["id"],
            expected_revision_no=task["current_revision_no"],
            base_sha=_BASE, head_sha=_HEAD,
        )
        self.assertFalse(gate["allowed"])
        self.assertIn("m3_approval_required", [r["code"] for r in gate["reasons"]])

        merge_mandate = service.issue_task_mandate(
            sc["developer"],
            task["id"],
            revision_id=task["current_revision_id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=_BUDGET_ENVELOPE,
            max_merge_risk="M1",
            max_release_risk="R0",
            idempotency_key="mnd-dmr-neg",
        )["mandate"]
        with self.assertRaises(DomainError) as ctx:
            service.create_merge(
                sc["developer"], task["id"],
                payload={
                    "merge_level": "M1",
                    "expected_revision_no": task["current_revision_no"],
                    "delivery_id": delivery["delivery_id"],
                    "expected_base_sha": _BASE,
                    "head_sha": _HEAD,
                    "merge_sha": "d" * 40,
                    "target_branch": "main",
                    "xingbu_review_ref": "ACR-1",
                    "ci_check_summary": "ok",
"mandate_id": merge_mandate["id"],
                },
                idempotency_key="merge-m1-mandate",
            )
        self.assertEqual(ctx.exception.code, "mandate_risk_ceiling_exceeded")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(
            _scalar(sc["db_path"], "SELECT COUNT(*) FROM merge_records"), 0
        )

    def test_p1_adr08_dmr_neg_02_low_dm_cannot_skip_r3_and_conflation_rejected(self):
        sc = self.sc
        service = sc["service"]
        with self.assertRaises(DomainError) as ctx:
            service.deploy_release(
                sc["developer"], sc["project"]["id"],
                payload={
                    "build_id": "RELB-MISSING",
                    "release_level": "R0",
                    "target_env": "production",
                    "deployment_ref": "dep-1",
                },
                idempotency_key="prod-r0",
            )
        self.assertEqual(ctx.exception.code, "r3_approval_required")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(_scalar(sc["db_path"], "SELECT COUNT(*) FROM release_deployments"), 0)

        with self.assertRaises(DomainError) as ctx:
            service.create_task(
                sc["developer"], project_id=sc["project"]["id"], title="bad",
                goal="bad", priority="P2", difficulty="M2",
                acceptance_criteria=["a"], constraints=["c"], idempotency_key="bad-difficulty",
            )
        self.assertEqual(ctx.exception.code, "dmr_dimension_conflation_rejected")
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(DomainError) as ctx:
            service.create_task(
                sc["developer"], project_id=sc["project"]["id"], title="bad2",
                goal="bad2", priority="P2", difficulty="D1",
                acceptance_criteria=["a"], constraints=["c"],
                target_merge_risk="R3", idempotency_key="bad-merge",
            )
        self.assertEqual(ctx.exception.code, "dmr_dimension_conflation_rejected")
        self.assertEqual(ctx.exception.status_code, 422)

        with self.assertRaises(DomainError) as ctx:
            service.patch_task(
                sc["developer"], sc["task"]["id"],
                expected_revision_no=sc["task"]["current_revision_no"],
                title=None, goal=None, priority=None, difficulty=None,
                acceptance_criteria=None, constraints=None,
                target_release_risk="M2", idempotency_key="bad-patch",
            )
        self.assertEqual(ctx.exception.code, "dmr_dimension_conflation_rejected")

    def test_p1_adr08_dmr_rework_m0_mandate_ceiling(self):
        sc = self.sc
        service = sc["service"]
        task = self._new_ready_task("m0", difficulty="D1", merge="M1", release="R0")
        mandate = service.issue_task_mandate(
            sc["developer"],
            task["id"],
            revision_id=task["current_revision_id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=_BUDGET_ENVELOPE,
            max_merge_risk="M0",
            max_release_risk="R0",
            idempotency_key="mnd-m0",
        )["mandate"]
        evaluated = service.evaluate_orthogonal_dmr(
            sc["developer"], task["id"], mandate_id=mandate["id"]
        )
        self.assertEqual(evaluated["effective_merge_risk"], "M1")
        self.assertFalse(evaluated["mandate_allowed"])
        with self.assertRaises(DomainError) as ctx:
            service.create_merge(
                sc["developer"],
                task["id"],
                payload={"mandate_id": mandate["id"], "delivery_id": None},
                idempotency_key="merge-m0",
            )
        self.assertEqual(ctx.exception.code, "mandate_risk_ceiling_exceeded")
        self.assertEqual(ctx.exception.status_code, 403)

    def test_p1_adr08_t_rework_executor_intersection(self):
        sc = self.sc
        service = sc["service"]
        self._record_edit_evidence("cev-exec")
        with self.assertRaises(DomainError) as ctx:
            service.evaluate_capability_admission(
                sc["developer"],
                task_id=sc["task"]["id"],
                revision_id=sc["task"]["current_revision_id"],
                profile_id=sc["profile"]["id"],
                mandate_id=sc["mandate"]["id"],
                node_id=sc["worker1"]["id"],
                daemon_instance_id=sc["daemon1"],
                executor_kind="other_cli",
                model_id="model-A",
                model_capabilities=["code_edit"],
                available_tools=["read_file"],
                env_fingerprint="env-win-sbx",
                required_capabilities=["code_edit"],
                required_tools=["read_file"],
                agent_instance_id=sc["agent_instance"]["id"],
                idempotency_key=None,
            )
        self.assertEqual(ctx.exception.code, "capability_factor_mismatch")
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()