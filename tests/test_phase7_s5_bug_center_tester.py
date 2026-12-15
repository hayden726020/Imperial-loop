"""Phase 7 P7-S5 TDD 验收：问题反馈域（Bug 中心/详情/复测）与受限测试员全栈隔离。

覆盖冻结契约 §5.2 用例编号：
- ``P7-BUG-POS-01`` 三报告聚一 Case：保留三方报告人、单修复单
- ``P7-BUG-POS-02`` 目标版本复测通过/失败：关闭/重开正确
- ``P7-BUG-NEG-01`` 受限测试员越权任务/合并：403/404、零写、拒绝审计
- ``P7-BUG-NEG-02`` 受限测试员搜索/深链接/附件/导出：全部隔离（导出/搜索 HTTP 属 P7-S7，本片不越界）
- ``P7-BUG-NEG-03`` 受限测试员访问频道列表/详情与人类/内阁发言：一律 404 且 ``router_inbox`` 零入队

另含：前端静态 ``data-testid`` 契约、Node.js 运行路径真实执行、ASGI HTTP 路由类。
全部临时库 ``tempfile`` 隔离、零仓库写入；沙箱拒绝 loopback 时 ASGI HTTP 类如实跳过。
"""
from __future__ import annotations

import ast
import importlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from control_plane.db import Database
from control_plane.service import (
    AGENT,
    DEVELOPER,
    SUPREME,
    TESTER,
    WORKER,
    ActorContext,
    DomainError,
    LedgerService,
)

_TS = "2026-12-14T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_WEB = Path(__file__).resolve().parents[1] / "control_plane" / "web"
_SHA40 = "c" * 40


# --------------------------------------------------------------------------- #
# SQLite 直插辅助（FK 未强制：与既有 P7-S4 播种一致，可最小构造账本行）
# --------------------------------------------------------------------------- #
def _exec(db_path: Path, sql: str, params: tuple = ()) -> None:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _count(db_path: Path, sql: str, params: tuple = ()) -> int:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else 0
    finally:
        conn.close()


class _Base(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s5-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "bug.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        self._seed_base()
        self.service = LedgerService(self.database)
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.tester2 = ActorContext("AGT-RT", TESTER, "RT")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.agent = ActorContext("AGT-AGT", AGENT, "Ag")
        self.outsider = ActorContext("AGT-OUT", DEVELOPER, "Out")
        self.gui = importlib.import_module("control_plane.gui_views")
        self.bugs = importlib.import_module("control_plane.bugs")
        self.memory = importlib.import_module("control_plane.memory")
        self.schemas = importlib.import_module("control_plane.schemas")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    # ---- 基础主体/项目/成员 ----
    def _seed_base(self) -> None:
        self._execscript(f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES
              ('AGT-GOV','Gov','human','supreme_governor','active','supreme_governor',NULL,'{_TS}','{_TS}',1),
              ('AGT-DEV','Dev','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
              ('AGT-TEST','Test','human','tester','active','tester',NULL,'{_TS}','{_TS}',1),
              ('AGT-RT','RT','human','tester','active','tester',NULL,'{_TS}','{_TS}',1),
              ('AGT-WRK','Wrk','agent','worker_service','active','worker_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-AGT','Ag','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-OUT','Out','human','developer','active','developer',NULL,'{_TS}','{_TS}',1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES ('PRJ-A','A','','active','{_TS}','{_TS}',1),
                   ('PRJ-B','B','','active','{_TS}','{_TS}',1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A','AGT-DEV','developer','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-TEST','tester','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-RT','tester','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-WRK','worker_service','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-AGT','agent_service','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-OUT','developer','AGT-GOV','{_TS}');
        """)

    def _execscript(self, script: str) -> None:
        import sqlite3

        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(script)
            conn.commit()
        finally:
            conn.close()

    # ---- 账本行构造 ----
    def _task(self, tid: str, *, project: str = "PRJ-A", creator: str = "AGT-DEV",
              owner: str | None = None, lifecycle: str = "merged",
              merge: str = "merged", revision_id: str | None = None,
              revision_no: int = 1) -> None:
        rid = revision_id or f"REV-{tid}-{revision_no}"
        _exec(
            self.db_path,
            "INSERT INTO tasks (id, project_id, title, goal, priority, difficulty, "
            "lifecycle_status, execution_status, test_status, merge_status, build_status, "
            "release_status, acceptance_status, created_by, owner_actor_id, cancellation_state, "
            "priority_band, target_merge_risk, target_release_risk, initiator_id, current_owner_id, "
            "origin_type, owner_version, current_revision_id, current_revision_no, version, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, project, f"标题-{tid}", f"目标-{tid}", "P2", "D2",
             lifecycle, "succeeded", "passed", merge, "not_applicable", "not_applicable",
             "passed", creator, owner or creator, "none", "normal", "M1", "R0",
             creator, owner or creator, "human", 1, rid, revision_no, 1, _TS, _TS),
        )
        _exec(
            self.db_path,
            "INSERT OR IGNORE INTO task_revisions (id, task_id, revision_no, title, goal, "
            "constraints_json, acceptance_json, created_by, created_at, content_hash) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (rid, tid, revision_no, f"rev-{tid}", "goal", "[]", "[]", creator, _TS, "c" * 64),
        )

    def _delivery(self, did: str, tid: str, *, project: str = "PRJ-A",
                  submitted_by: str = "AGT-DEV", head: str = "b" * 40) -> None:
        _exec(
            self.db_path,
            "INSERT INTO git_deliveries (id, project_id, task_id, revision_id, revision_no, "
            "attempt_id, base_sha, head_sha, branch_name, worktree_ref, changed_files_json, "
            "diff_summary, pr_number, pr_url, submitted_by, delivery_sha256, idempotency_key, "
            "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, project, tid, f"REV-{tid}-1", 1, f"ATT-{tid}", "a" * 40, head, "feat/x",
             "wt", "[]", "diff", 7, "pr-url", submitted_by, "d" * 64, f"idem-{did}", _TS),
        )

    def _merge(self, mid: str, tid: str, did: str, *, project: str = "PRJ-A",
               merge_sha: str = _SHA40, merged_by: str = "AGT-GOV") -> None:
        _exec(
            self.db_path,
            "INSERT INTO merge_records (id, project_id, task_id, revision_id, revision_no, "
            "delivery_id, merge_level, target_branch, expected_base_sha, head_sha, merge_sha, "
            "xingbu_review_ref, xingbu_verdict, ci_check_summary, merged_by, merge_sha256, "
            "idempotency_key, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, project, tid, f"REV-{tid}-1", 1, did, "M1", "main", "a" * 40, "b" * 40,
             merge_sha, "XV-1", "passed", "ci", merged_by, "f" * 64, f"idem-{mid}", _TS),
        )

    def _case(self, cid: str, *, project: str = "PRJ-A", module: str = "services-api",
              fingerprint: str | None = None, status: str = "open", report_count: int = 1,
              fix_round: int = 0, current_fix_task_id: str | None = None,
              title: str = "登录失败", version: int = 1, closed_at: str | None = None) -> None:
        _exec(
            self.db_path,
            "INSERT INTO bug_cases (id, project_id, fingerprint_sha256, module_key, dedup_key, "
            "title, status, report_count, fix_round, retest_fail_count, current_fix_task_id, "
            "reopened_from_case_id, closed_at, created_at, updated_at, version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, project, fingerprint or (cid.lower().ljust(64, "0")[:64]), module, "",
             title, status, report_count, fix_round, 0, current_fix_task_id, None, closed_at,
             _TS, _TS, version),
        )

    def _report(self, rid: str, cid: str, reporter: str, *, project: str = "PRJ-A",
                module: str = "services-api", target_env: str = "staging",
                symptom: str = "登录失败", fingerprint: str | None = None) -> None:
        _exec(
            self.db_path,
            "INSERT INTO bug_reports (id, project_id, task_id, module_key, symptom, "
            "error_signature, dedup_key, target_env, fingerprint_sha256, case_id, "
            "reporter_actor_id, idempotency_key, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, project, None, module, symptom, "", "", target_env,
             fingerprint or (cid.lower().ljust(64, "0")[:64]), cid, reporter, f"idem-{rid}", _TS),
        )

    def _fix(self, fid: str, cid: str, tid: str, *, project: str = "PRJ-A",
             fix_round: int = 1) -> None:
        _exec(
            self.db_path,
            "INSERT INTO bug_case_fix_tasks (id, project_id, bug_case_id, fix_task_id, "
            "fix_round, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
            (fid, project, cid, tid, fix_round, "AGT-AGT", _TS),
        )

    def _retest(self, rid: str, cid: str, tid: str, *, project: str = "PRJ-A",
                retest_round: int = 1, delivery_id: str | None = None,
                verified: str = _SHA40, verdict: str = "passed",
                failure: str = "", tester: str = "AGT-TEST") -> None:
        _exec(
            self.db_path,
            "INSERT INTO bug_retest_records (id, project_id, bug_case_id, fix_task_id, "
            "retest_round, delivery_id, verified_head_sha, target_env, verdict, evidence_ref, "
            "evidence_sha256, tester_actor_id, failure_reason, idempotency_key, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, project, cid, tid, retest_round, delivery_id, verified, "staging", verdict,
             "evidence://log", "e" * 64, tester, failure, f"idem-{rid}", _TS),
        )

    def _target(self, tid: str, cid: str, fix_task_id: str, delivery_id: str, *,
                project: str = "PRJ-A", fix_round: int = 1, version_tag: str = "v-next",
                verified: str = _SHA40, target_env: str = "staging") -> None:
        _exec(
            self.db_path,
            "INSERT INTO bug_target_releases (id, project_id, bug_case_id, fix_task_id, "
            "fix_round, delivery_id, release_build_id, version_tag, verified_head_sha, "
            "target_env, bound_by, bound_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, project, cid, fix_task_id, fix_round, delivery_id, None, version_tag,
             verified, target_env, "AGT-TEST", _TS),
        )

    def _artifact(self, aid: str, *, project: str = "PRJ-A", task_id: str | None = None,
                  kind: str = "raw", visibility: str = "restricted_test",
                  created_by: str = "AGT-TEST", storage_ref: str = "inline:log") -> None:
        _exec(
            self.db_path,
            "INSERT INTO memory_artifacts (artifact_id, project_id, task_id, session_id, "
            "event_id, artifact_kind, storage_mode, storage_ref, storage_sha256, raw_preserved, "
            "byte_size, token_estimate, measurement_kind, visibility_scope, retention_class, "
            "ttl_at, credential_scan, idempotency_key, created_by, created_at, version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, project, task_id, None, None, kind, "inline", storage_ref, "a" * 64, 1,
             128, None, "unknown", visibility, "task", None, "clean", f"idem-{aid}",
             created_by, _TS, 1),
        )

    def _event_ref(self, rid: str, *, project: str = "PRJ-A", source_event: str | None = None,
                   src_type: str = "task", src_id: str = "CASE-AUTH",
                   tgt_type: str = "event", tgt_id: str = "EVT-ORIGIN",
                   relation: str = "causal") -> None:
        _exec(
            self.db_path,
            "INSERT INTO event_references (ref_id, project_id, source_event_id, "
            "source_object_type, source_object_id, target_object_type, target_object_id, "
            "relation, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (rid, project, source_event, src_type, src_id, tgt_type, tgt_id, relation, _TS),
        )

    def _router(self, eid: str, *, project: str = "PRJ-A", sender: str = "AGT-DEV",
                event_type: str = "chat.message", conversation_ref: str = "channel:CH-1",
                seq: int = 1) -> None:
        _exec(
            self.db_path,
            "INSERT INTO router_inbox (event_id, event_type, seq_id, sender_actor_id, "
            "permission_source, project_id, task_id, reference_refs_json, scope_key, "
            "visibility_scope, conversation_ref, idempotency_key, payload_ref, payload_sha256, "
            "status, created_at, updated_at, version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (eid, event_type, seq, sender, "member", project, None, "[]", "project:PRJ-A",
             "channel_public", conversation_ref, f"idem-{eid}", "inline:p", "a" * 64,
             "pending", _TS, _TS, 1),
        )


# --------------------------------------------------------------------------- #
# P7-BUG-POS-01 / POS-02：聚合正确性（服务真实路径 + 只读投影）
# --------------------------------------------------------------------------- #
class BugCenterAggregationTest(_Base):
    def test_pos_01_three_reports_one_case_keep_reporters_single_fix(self) -> None:
        """三报告聚一 Case：report_count=3、保留三方报告人、单修复单聚合正确。"""
        payload = {
            "module_key": "services-api", "symptom": "登录在 staging 失败",
            "target_env": "staging", "dedup_key": "login-fail",
        }
        first = self.service.create_bug_report(
            self.tester, "PRJ-A", payload=payload, idempotency_key="r-test")
        self.service.create_bug_report(
            self.dev, "PRJ-A", payload=payload, idempotency_key="r-dev")
        self.service.create_bug_report(
            self.agent, "PRJ-A", payload=payload, idempotency_key="r-agent")
        case_id = first["case"]["case_id"]

        # 单修复单：仅一条 fix task 关联
        self._task("FIX-1", creator="AGT-DEV")
        self._delivery("GD-FIX1", "FIX-1")
        self._merge("MR-FIX1", "FIX-1", "GD-FIX1")
        self._fix("BFIX-1", case_id, "FIX-1", fix_round=1)
        _exec(self.db_path,
              "UPDATE bug_cases SET current_fix_task_id='FIX-1', fix_round=1 WHERE id=?",
              (case_id,))

        result = self.gui.get_bug_center(self.service, self.gov, "PRJ-A")
        self.assertFalse(result["restricted_scope"])
        self.assertEqual(result["total"], 1)
        item = result["items"][0]
        self.assertEqual(item["case_id"], case_id)
        self.assertEqual(item["report_count"], 3)
        self.assertEqual(sorted(item["reporters"]),
                         sorted(["AGT-TEST", "AGT-DEV", "AGT-AGT"]))
        self.assertEqual(len(item["reporters"]), 3)
        self.assertEqual(item["current_fix_task_id"], "FIX-1")
        self.assertEqual(item["current_fix_task_status"], "merged")

    def test_pos_02_target_release_retest_pass_close_and_fail_reopen(self) -> None:
        """目标版本复测通过 → 关闭；失败 → 重开（服务真实写路径）。"""
        # --- 关闭路径 ---
        self._task("FIX-P2", creator="AGT-DEV")
        self._delivery("GD-P2", "FIX-P2")
        self._merge("MR-P2", "FIX-P2", "GD-P2", merge_sha=_SHA40)
        self._case("CASE-P2", status="retesting", report_count=2, fix_round=1,
                   current_fix_task_id="FIX-P2", version=5)
        self._report("RPT-P2", "CASE-P2", "AGT-DEV")
        self._fix("BFIX-P2", "CASE-P2", "FIX-P2", fix_round=1)
        self._target("TR-P2", "CASE-P2", "FIX-P2", "GD-P2", fix_round=1,
                     version_tag="v9", verified=_SHA40)
        self._retest("RT-P2", "CASE-P2", "FIX-P2", retest_round=1, delivery_id="GD-P2",
                     verified=_SHA40, verdict="passed", tester="AGT-TEST")

        closed = self.service.close_bug_case(
            self.tester, "CASE-P2",
            payload={"expected_version": 5, "fix_task_id": "FIX-P2",
                     "retest_id": "RT-P2", "target_env": "staging"},
            idempotency_key="close-p2")
        self.assertEqual(closed["case"]["status"], "closed")
        self.assertIsNotNone(closed["case"]["closed_at"])

        detail = self.gui.get_bug_case_detail(self.service, self.tester, "CASE-P2")
        self.assertEqual(detail["case"]["status"], "closed")
        self.assertEqual(detail["retests"][0]["verdict"], "passed")
        self.assertEqual(detail["target_releases"][0]["version_tag"], "v9")
        self.assertEqual(detail["closure"]["status"], "closed")

        reopened = self.service.reopen_bug_case(
            self.tester, "CASE-P2",
            payload={"expected_version": closed["case"]["version"],
                     "reason": "问题在目标版本再次复现"},
            idempotency_key="reopen-p2")
        self.assertEqual(reopened["case"]["status"], "reopened")
        self.assertIsNone(reopened["case"]["closed_at"])

        # --- 失败路径（复测 failed → reopened） ---
        self._task("FIX-P2B", creator="AGT-DEV")
        self._delivery("GD-P2B", "FIX-P2B")
        self._merge("MR-P2B", "FIX-P2B", "GD-P2B", merge_sha=_SHA40)
        self._case("CASE-P2B", status="retesting", report_count=1, fix_round=1,
                   current_fix_task_id="FIX-P2B", version=3)
        self._report("RPT-P2B", "CASE-P2B", "AGT-DEV")
        self._fix("BFIX-P2B", "CASE-P2B", "FIX-P2B", fix_round=1)
        self._retest("RT-P2B", "CASE-P2B", "FIX-P2B", retest_round=1, delivery_id="GD-P2B",
                     verified=_SHA40, verdict="failed", failure="仍有 500", tester="AGT-TEST")
        _exec(self.db_path, "UPDATE bug_cases SET status='reopened' WHERE id='CASE-P2B'")
        detail_b = self.gui.get_bug_case_detail(self.service, self.gov, "CASE-P2B")
        self.assertEqual(detail_b["retests"][0]["verdict"], "failed")
        self.assertEqual(detail_b["retests"][0]["failure_reason"], "仍有 500")

    def test_center_filters_and_validation(self) -> None:
        """筛选：status / module_key / target_env / reporter_actor_id；非法参数 422。"""
        self._case("CASE-S1", module="auth", status="open")
        self._report("RPT-S1", "CASE-S1", "AGT-TEST", module="auth", target_env="staging")
        self._case("CASE-S2", module="billing", status="closed", closed_at=_TS)
        self._report("RPT-S2", "CASE-S2", "AGT-DEV", module="billing", target_env="prod")

        only_auth = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", module_key="auth")
        self.assertEqual([i["case_id"] for i in only_auth["items"]], ["CASE-S1"])
        only_closed = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", status="closed")
        self.assertEqual([i["case_id"] for i in only_closed["items"]], ["CASE-S2"])
        only_prod = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", target_env="prod")
        self.assertEqual([i["case_id"] for i in only_prod["items"]], ["CASE-S2"])
        only_dev = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", reporter_actor_id="AGT-DEV")
        self.assertEqual([i["case_id"] for i in only_dev["items"]], ["CASE-S2"])
        for bad in ({"limit": 0}, {"limit": 999}, {"offset": -1}):
            with self.assertRaises(DomainError) as ctx:
                self.gui.get_bug_center(self.service, self.gov, "PRJ-A", **bad)
            self.assertEqual(ctx.exception.status_code, 422)

    def test_center_non_member_404(self) -> None:
        """非项目成员统一 404 project_not_found。"""
        with self.assertRaises(DomainError) as ctx:
            self.gui.get_bug_center(self.service, self.outsider, "PRJ-A")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_center_target_env_filter_matches_latest_release_and_reports(self) -> None:
        """target_env 筛选与展示口径一致：命中最新目标版本 env 或报告/目标版本任一 env。"""
        # CASE-E1：报告 staging，但最新目标版本 env=prod（展示取最新目标版本=prod）
        self._task("FIX-E1", creator="AGT-DEV")
        self._delivery("DELIV-E1", "FIX-E1")
        self._case("CASE-E1", status="retesting", current_fix_task_id="FIX-E1", fix_round=1)
        self._report("RPT-E1", "CASE-E1", "AGT-DEV", target_env="staging")
        self._fix("BFIX-E1", "CASE-E1", "FIX-E1", fix_round=1)
        self._target("TR-E1", "CASE-E1", "FIX-E1", "DELIV-E1", target_env="prod")
        # CASE-E2：仅报告 prod，无目标版本
        self._case("CASE-E2")
        self._report("RPT-E2", "CASE-E2", "AGT-DEV", target_env="prod")

        prod = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", target_env="prod")
        ids_prod = [i["case_id"] for i in prod["items"]]
        self.assertIn("CASE-E1", ids_prod)   # 目标版本 prod 命中
        self.assertIn("CASE-E2", ids_prod)   # 报告 prod 命中
        staging = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", target_env="staging")
        ids_staging = [i["case_id"] for i in staging["items"]]
        self.assertIn("CASE-E1", ids_staging)  # 报告 staging 命中
        self.assertNotIn("CASE-E2", ids_staging)
        dev = self.gui.get_bug_center(self.service, self.gov, "PRJ-A", target_env="dev")
        self.assertEqual(dev["items"], [])
        # 展示口径：CASE-E1 的展示 target_env 取最新目标版本 prod
        e1 = [i for i in prod["items"] if i["case_id"] == "CASE-E1"][0]
        self.assertEqual(e1["target_env"], "prod")


# --------------------------------------------------------------------------- #
# P7-BUG-NEG-01/02/03：受限测试员全栈隔离
# --------------------------------------------------------------------------- #
class RestrictedTesterIsolationTest(_Base):
    def _seed_restricted_world(self) -> None:
        # 授权 case（reporter=TEST，带目标版本/复测/fix task）
        self._task("FIX-AUTH", creator="AGT-DEV")
        self._delivery("DELIV-AUTH", "FIX-AUTH")
        self._merge("MR-AUTH", "FIX-AUTH", "DELIV-AUTH")
        self._case("CASE-AUTH", status="retesting", report_count=1, fix_round=1,
                   current_fix_task_id="FIX-AUTH", version=2)
        self._report("RPT-AUTH", "CASE-AUTH", "AGT-TEST")
        self._fix("BFIX-AUTH", "CASE-AUTH", "FIX-AUTH", fix_round=1)
        self._target("TR-AUTH", "CASE-AUTH", "FIX-AUTH", "DELIV-AUTH",
                     fix_round=1, version_tag="v1")
        self._retest("RT-AUTH", "CASE-AUTH", "FIX-AUTH", retest_round=1,
                     delivery_id="DELIV-AUTH", verdict="passed", tester="AGT-TEST")
        self._artifact("ART-AUTH", task_id="FIX-AUTH", visibility="restricted_test")
        self._event_ref("ER-AUTH", src_type="task", src_id="FIX-AUTH", tgt_id="EVT-ORIGIN")
        self._router("EVT-ORIGIN")
        # 未授权 case（reporter=DEV，无目标版本、无 TEST 复测）
        self._task("OTHER-TASK", creator="AGT-DEV")
        self._delivery("DELIV-OTHER", "OTHER-TASK")
        self._case("CASE-OTHER", status="open", report_count=1)
        self._report("RPT-OTHER", "CASE-OTHER", "AGT-DEV")
        self._artifact("ART-OTHER", task_id="OTHER-TASK", visibility="restricted_test")

    def test_center_and_detail_restricted_narrowing(self) -> None:
        """受限测试员 center/detail 仅见授权 case；越权 detail 404 restricted_scope_forbidden。"""
        self._seed_restricted_world()

        gov_center = self.gui.get_bug_center(self.service, self.gov, "PRJ-A")
        self.assertEqual(gov_center["total"], 2)
        self.assertFalse(gov_center["restricted_scope"])

        test_center = self.gui.get_bug_center(self.service, self.tester, "PRJ-A")
        self.assertTrue(test_center["restricted_scope"])
        self.assertEqual(test_center["total"], 1)
        self.assertEqual([i["case_id"] for i in test_center["items"]], ["CASE-AUTH"])

        ok = self.gui.get_bug_case_detail(self.service, self.tester, "CASE-AUTH")
        self.assertEqual(ok["case"]["case_id"], "CASE-AUTH")

        audit_before = _count(self.db_path,
                              "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        with self.assertRaises(DomainError) as ctx:
            self.gui.get_bug_case_detail(self.service, self.tester, "CASE-OTHER")
        # R5 收口：未授权与缺失统一为 not_found/404，杜绝存在性探测
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.message, "bug case not found")
        self.assertEqual(ctx.exception.status_code, 404)
        # 锁外拒绝审计落账；且响应不回显标题
        audit_after = _count(self.db_path,
                             "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertEqual(audit_after, audit_before + 1)
        self.assertNotIn("标题", str(ctx.exception))

    def test_deeplink_case_artifact_delivery_isolation(self) -> None:
        """深链接隔离：未授权 case/artifact/delivery 404；授权可读。"""
        self._seed_restricted_world()

        # 未授权 case（既有 /bug-cases/{id} 入口）
        with self.assertRaises(DomainError) as case_ctx:
            self.service.get_bug_case(self.tester, "CASE-OTHER")
        self.assertEqual(case_ctx.exception.status_code, 404)
        # 授权 case 可合法读取
        self.assertEqual(self.service.get_bug_case(self.tester, "CASE-AUTH")["case"]["case_id"],
                         "CASE-AUTH")

        # 未授权 artifact → 404（restricted_test 且不属于授权 fix task）
        with self.assertRaises(DomainError) as art_ctx:
            self.memory.get_memory_artifact(self.service, self.tester, "ART-OTHER")
        self.assertEqual(art_ctx.exception.status_code, 404)
        # 授权 artifact（关联授权 case 的 fix task）可读
        view = self.memory.get_memory_artifact(self.service, self.tester, "ART-AUTH")
        self.assertEqual(view["artifact_id"], "ART-AUTH")

        # 未授权 delivery → 404；授权 delivery 可读
        with self.assertRaises(DomainError) as deliv_ctx:
            self.service.get_delivery(self.tester, "DELIV-OTHER")
        self.assertEqual(deliv_ctx.exception.status_code, 404)
        ok_deliv = self.service.get_delivery(self.tester, "DELIV-AUTH")
        self.assertEqual(ok_deliv["delivery"]["delivery_id"], "DELIV-AUTH")

        # 拒绝审计落账（auth.forbidden），对象存在性不外泄（404 而非 403）
        forbidden = _count(self.db_path,
                           "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertGreaterEqual(forbidden, 3)

    def test_neg_01_forbidden_writes_403_zero_write_allowed_bug_ops(self) -> None:
        """越权写 403/404 且零写；合法 bug.report.create 仍允许。"""
        tasks_before = _count(self.db_path, "SELECT COUNT(*) FROM tasks")
        # 建任务越权 → 403（task.create 仅 SUPREME/DEVELOPER）
        with self.assertRaises(DomainError) as c1:
            self.service.create_task(
                self.tester, project_id="PRJ-A", title="t", goal="g",
                priority="P2", difficulty="D2", acceptance_criteria=[], constraints=[],
                idempotency_key="tester-create-task")
        self.assertEqual(c1.exception.status_code, 403)
        # 改任务越权 → 403（task.update）
        self._task("TASK-EXIST", creator="AGT-DEV", lifecycle="draft", merge="not_applicable")
        with self.assertRaises(DomainError) as c2:
            self.service.patch_task(
                self.tester, "TASK-EXIST", expected_revision_no=1, title="hack", goal=None,
                priority=None, difficulty=None, acceptance_criteria=None, constraints=None,
                idempotency_key="tester-patch-task")
        self.assertEqual(c2.exception.status_code, 403)
        # 工作台会话写 → 404 restricted（防探测）
        from control_plane import team_chat
        with self.assertRaises(DomainError) as c3:
            team_chat.create_workbench_conversation(
                self.service, self.tester, "PRJ-A",
                payload={"title": "conv", "visibility_scope": "project_internal"},
                idempotency_key="tester-conv")
        self.assertEqual(c3.exception.status_code, 404)
        self.assertEqual(c3.exception.code, "restricted_scope_forbidden")

        # 合并/Mandate 结构性校验：受限测试员不在允许集合
        from control_plane.service import ACTION_ROLES
        self.assertNotIn(TESTER, ACTION_ROLES["task.update"])
        self.assertNotIn(TESTER, ACTION_ROLES["merge.approval.m3"])

        # 零写：任务数量不变
        self.assertEqual(_count(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before + 1)
        # 拒绝审计落账
        self.assertGreaterEqual(
            _count(self.db_path,
                   "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'"), 3)

        # 合法操作仍允许：受限测试员可提交 bug 报告
        created = self.service.create_bug_report(
            self.tester, "PRJ-A",
            payload={"module_key": "services-api", "symptom": "合法报告症状描述",
                     "target_env": "staging"},
            idempotency_key="tester-report-ok")
        self.assertIn("case", created)

    def test_neg_03_channel_isolation_zero_inbox(self) -> None:
        """频道列表/详情/人类发言/内阁发言对受限测试员 404，router_inbox 零入队。"""
        from control_plane import team_chat
        # 建一个频道（SUPREME 合法）
        self._execscript(f"""
            INSERT INTO event_threads (thread_id, project_id, visibility_scope, thread_kind,
              thread_key, created_at, version)
            VALUES ('TH-1','PRJ-A','channel_public','channel','ch-1','{_TS}',1);
            INSERT INTO team_channels (channel_id, project_id, thread_id, channel_key,
              display_name, visibility_scope, status, created_by, created_at, updated_at, version)
            VALUES ('CH-1','PRJ-A','TH-1','ch-1','频道一','channel_public','active',
              'AGT-GOV','{_TS}','{_TS}',1);
        """)
        inbox_before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")

        with self.assertRaises(DomainError) as c1:
            team_chat.list_team_channels(self.service, self.tester, "PRJ-A")
        self.assertEqual(c1.exception.code, "restricted_scope_forbidden")
        self.assertEqual(c1.exception.status_code, 404)

        with self.assertRaises(DomainError) as c2:
            team_chat.get_team_channel(self.service, self.tester, "CH-1")
        self.assertEqual(c2.exception.status_code, 404)

        with self.assertRaises(DomainError) as c3:
            team_chat.post_channel_message_human(
                self.service, self.tester, "CH-1",
                payload={"body": "hi"}, idempotency_key="tester-chat")
        self.assertEqual(c3.exception.status_code, 404)

        with self.assertRaises(DomainError) as c4:
            team_chat.post_cabinet_message(
                self.service, self.tester, "CH-1",
                payload={"body": "cabinet"}, idempotency_key="tester-cabinet")
        self.assertEqual(c4.exception.status_code, 404)

        # router_inbox 零入队
        self.assertEqual(_count(self.db_path, "SELECT COUNT(*) FROM router_inbox"), inbox_before)
        # 拒绝审计落账
        self.assertGreaterEqual(
            _count(self.db_path,
                   "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'"), 3)

    def test_worker_cannot_read_restricted_artifacts(self) -> None:
        """WORKER 对 restricted_test 附件一律 404（§3.5.4）。"""
        self._seed_restricted_world()
        with self.assertRaises(DomainError) as ctx:
            self.memory.get_memory_artifact(self.service, self.worker, "ART-AUTH")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_restricted_deeplink_project_internal_artifact_forbidden(self) -> None:
        """受限测试员深链接同项目 project_internal/channel_public 附件 → 404 + auth.forbidden 审计。"""
        self._seed_restricted_world()
        # 同项目、但与授权 case 的 fix task 无关的普通附件，受限测试员不得深链接读取
        self._artifact("ART-PI", task_id=None, visibility="project_internal", created_by="AGT-DEV")
        self._artifact("ART-CP", task_id=None, visibility="channel_public", created_by="AGT-DEV")
        audit_before = _count(
            self.db_path, "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        for aid in ("ART-PI", "ART-CP"):
            with self.assertRaises(DomainError) as ctx:
                self.memory.get_memory_artifact(self.service, self.tester, aid)
            # R5 收口：未授权与缺失统一为 memory_artifact_not_found/404
            self.assertEqual(ctx.exception.code, "memory_artifact_not_found")
            self.assertEqual(ctx.exception.message, "memory artifact not found")
            self.assertEqual(ctx.exception.status_code, 404)
        audit_after = _count(
            self.db_path, "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertEqual(audit_after, audit_before + 2)
        # 授权 restricted_test 附件仍可读（不误伤）
        ok = self.memory.get_memory_artifact(self.service, self.tester, "ART-AUTH")
        self.assertEqual(ok["artifact_id"], "ART-AUTH")

    def test_bug_authorized_case_ids_scoped_to_project(self) -> None:
        """跨项目 BugTargetRelease 不得污染受限测试员授权集合（授权集合按 project 过滤）。"""
        self._seed_restricted_world()
        # PRJ-B：CASE-B 有目标版本与 fix task（AGT-TEST 非 PRJ-B 成员）
        self._task("FIX-B", project="PRJ-B", creator="AGT-OUT")
        self._delivery("DELIV-B", "FIX-B", project="PRJ-B", submitted_by="AGT-OUT")
        self._case("CASE-B", project="PRJ-B", status="retesting",
                   current_fix_task_id="FIX-B", fix_round=1)
        self._report("RPT-B", "CASE-B", "AGT-OUT", project="PRJ-B")
        self._fix("BFIX-B", "CASE-B", "FIX-B", project="PRJ-B")
        self._target("TR-B", "CASE-B", "FIX-B", "DELIV-B", project="PRJ-B")
        with self.database.session() as session:
            scoped = self.gui._bug_authorized_case_ids(session, self.tester, "PRJ-A")
        self.assertIn("CASE-AUTH", scoped)     # PRJ-A 授权 case（报告人）
        self.assertNotIn("CASE-B", scoped)     # PRJ-B 目标版本不得跨项目纳入
        with self.database.session() as session:
            other = self.gui._bug_authorized_case_ids(session, self.tester, "PRJ-B")
        # 按 PRJ-B 口径仅含 PRJ-B 的目标版本 case，不含 PRJ-A 授权 case
        self.assertIn("CASE-B", other)
        self.assertNotIn("CASE-AUTH", other)

    def test_bug_detail_attachments_restricted_scope_and_privacy(self) -> None:
        """附件投影：受限仅返回 restricted_test；personal_private 仅本人（SUPREME 除外）；零敏感字段。"""
        self._task("FIX-ATT", creator="AGT-DEV")
        self._delivery("DELIV-ATT", "FIX-ATT")
        self._case("CASE-ATT", status="retesting", report_count=1, fix_round=1,
                   current_fix_task_id="FIX-ATT", version=2)
        self._report("RPT-ATT", "CASE-ATT", "AGT-TEST")
        self._fix("BFIX-ATT", "CASE-ATT", "FIX-ATT", fix_round=1)
        self._target("TR-ATT", "CASE-ATT", "FIX-ATT", "DELIV-ATT")
        self._artifact("ART-RT", task_id="FIX-ATT", visibility="restricted_test", created_by="AGT-DEV")
        self._artifact("ART-PI", task_id="FIX-ATT", visibility="project_internal", created_by="AGT-DEV")
        self._artifact("ART-CP", task_id="FIX-ATT", visibility="channel_public", created_by="AGT-DEV")
        self._artifact("ART-PPD", task_id="FIX-ATT", visibility="personal_private", created_by="AGT-DEV")
        self._artifact("ART-PPT", task_id="FIX-ATT", visibility="personal_private", created_by="AGT-TEST")

        tester_detail = self.gui.get_bug_case_detail(self.service, self.tester, "CASE-ATT")
        tester_ids = {a["artifact_id"] for a in tester_detail["attachments"]}
        self.assertEqual(tester_ids, {"ART-RT"})   # 受限仅复测必需附件

        dev_detail = self.gui.get_bug_case_detail(self.service, self.dev, "CASE-ATT")
        dev_ids = {a["artifact_id"] for a in dev_detail["attachments"]}
        self.assertIn("ART-PI", dev_ids)
        self.assertIn("ART-CP", dev_ids)
        self.assertIn("ART-PPD", dev_ids)          # 本人 private 可见
        self.assertNotIn("ART-PPT", dev_ids)       # 他人 private 不可见

        gov_detail = self.gui.get_bug_case_detail(self.service, self.gov, "CASE-ATT")
        gov_ids = {a["artifact_id"] for a in gov_detail["attachments"]}
        self.assertEqual(gov_ids, {"ART-RT", "ART-PI", "ART-CP", "ART-PPD", "ART-PPT"})

        for detail in (tester_detail, dev_detail, gov_detail):
            for att in detail["attachments"]:
                for banned in ("credential_ref", "token", "private_key", "storage_ref"):
                    self.assertNotIn(banned, att, f"附件投影泄漏敏感字段 {banned}")
                self.assertNotIn("/", str(att.get("storage_sha256", "")))

    # ---------------------------------------------------------------- #
    # R3 收口：P1 安全隔离缺陷 1（bug_artifact_authorized 漏校 visibility_scope）
    # ---------------------------------------------------------------- #
    def test_r3_bug_artifact_visibility_scope_denied(self) -> None:
        """授权 fix task 上的非 restricted_test 附件深链接一律 404 + auth.forbidden 审计。

        复现：project_internal / channel_public / personal_private（含他人）附件挂载在
        受限测试员已授权的 fix task（FIX-AUTH）上时，get_bug_case_detail 已正确隐藏，但
        memory.get_memory_artifact 深链接曾绕过可见域校验直接读出内部/私有附件。
        """
        self._seed_restricted_world()
        # 同挂 FIX-AUTH（受限测试员授权的 fix task），但可见域均非 restricted_test
        self._artifact("ART-VIS-PI", task_id="FIX-AUTH",
                       visibility="project_internal", created_by="AGT-DEV")
        self._artifact("ART-VIS-CP", task_id="FIX-AUTH",
                       visibility="channel_public", created_by="AGT-DEV")
        self._artifact("ART-VIS-PPD-OTHER", task_id="FIX-AUTH",
                       visibility="personal_private", created_by="AGT-DEV")
        self._artifact("ART-VIS-PPD-SELF", task_id="FIX-AUTH",
                       visibility="personal_private", created_by="AGT-TEST")
        audit_before = _count(
            self.db_path, "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        for aid in ("ART-VIS-PI", "ART-VIS-CP", "ART-VIS-PPD-OTHER", "ART-VIS-PPD-SELF"):
            with self.assertRaises(DomainError) as ctx:
                self.memory.get_memory_artifact(self.service, self.tester, aid)
            # R5 收口：未授权与缺失统一为 memory_artifact_not_found/404
            self.assertEqual(ctx.exception.code, "memory_artifact_not_found")
            self.assertEqual(ctx.exception.message, "memory artifact not found")
            self.assertEqual(ctx.exception.status_code, 404)
        audit_after = _count(
            self.db_path, "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertEqual(audit_after, audit_before + 4)
        # 同 fix task 上 restricted_test 附件仍可读（不误伤合法复测附件）
        ok = self.memory.get_memory_artifact(self.service, self.tester, "ART-AUTH")
        self.assertEqual(ok["artifact_id"], "ART-AUTH")
        self.assertEqual(ok["visibility_scope"], "restricted_test")

    # ---------------------------------------------------------------- #
    # R3 收口：P1 隔离缺陷 2（list_cases / get_report 缺失受限测试员隔离）
    # ---------------------------------------------------------------- #
    def test_r3_list_cases_and_get_report_restricted_isolation(self) -> None:
        """受限测试员 list_cases 仅见授权 case；get_report 深链接未授权报告 404 + 审计。"""
        self._seed_restricted_world()
        # 上帝视角：两个 case 均可见
        gov_cases = self.bugs.list_cases(
            self.service, self.gov, "PRJ-A", status=None, module_key=None, limit=50, offset=0)
        self.assertEqual(
            {c["case_id"] for c in gov_cases["items"]}, {"CASE-AUTH", "CASE-OTHER"})
        # 受限测试员：仅授权 CASE-AUTH，不含未授权 CASE-OTHER 标题
        tester_cases = self.bugs.list_cases(
            self.service, self.tester, "PRJ-A", status=None, module_key=None, limit=50, offset=0)
        tester_ids = {c["case_id"] for c in tester_cases["items"]}
        self.assertIn("CASE-AUTH", tester_ids)
        self.assertNotIn("CASE-OTHER", tester_ids)

        # 授权报告可正常读取
        ok_report = self.bugs.get_report(self.service, self.tester, "RPT-AUTH")
        self.assertEqual(ok_report["report"]["report_id"], "RPT-AUTH")
        # 未授权报告深链接 → 404 restricted_scope_forbidden + 锁外 auth.forbidden 审计
        audit_before = _count(
            self.db_path, "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        with self.assertRaises(DomainError) as ctx:
            self.bugs.get_report(self.service, self.tester, "RPT-OTHER")
        # R5 收口：未授权与缺失统一为 not_found/404
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.message, "bug report not found")
        self.assertEqual(ctx.exception.status_code, 404)
        audit_after = _count(
            self.db_path, "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertEqual(audit_after, audit_before + 1)

        # 空授权集：受限测试员在无任何授权 case 的项目中 list_cases 直接返回空列表
        self._execscript(f"""
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES ('PRJ-C','C','','active','{_TS}','{_TS}',1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES ('PRJ-C','AGT-RT','tester','AGT-GOV','{_TS}');
        """)
        self._case("CASE-C", project="PRJ-C", status="open")
        empty = self.bugs.list_cases(
            self.service, self.tester2, "PRJ-C",
            status=None, module_key=None, limit=50, offset=0)
        self.assertEqual(empty["items"], [])

    # ---------------------------------------------------------------- #
    # R4 收口：P1 list_reports 缺失受限测试员隔离
    # ---------------------------------------------------------------- #
    def test_r4_list_reports_restricted_isolation(self) -> None:
        """受限测试员 list_reports 仅见授权 case 的报告；未授权 case 的报告标题/复现步骤不得泄露。"""
        self._seed_restricted_world()

        # 上帝视角：两份报告（授权 + 未授权）均可见
        gov_reports = self.bugs.list_reports(
            self.service, self.gov, "PRJ-A", limit=50, offset=0)
        self.assertEqual(
            {r["report_id"] for r in gov_reports["items"]}, {"RPT-AUTH", "RPT-OTHER"})

        # 受限测试员：仅授权 CASE-AUTH 的 RPT-AUTH；未授权 CASE-OTHER 的 RPT-OTHER 被过滤
        tester_reports = self.bugs.list_reports(
            self.service, self.tester, "PRJ-A", limit=50, offset=0)
        tester_ids = {r["report_id"] for r in tester_reports["items"]}
        self.assertEqual(tester_ids, {"RPT-AUTH"})
        self.assertNotIn("RPT-OTHER", tester_ids)
        # 返回项必须全部落在授权 case 上（不泄露未授权 case 的 symptom/环境）
        self.assertTrue(all(r["case_id"] == "CASE-AUTH" for r in tester_reports["items"]))

        # 空授权集：受限测试员在无任何授权 case 的项目中直接返回空列表
        self._execscript(f"""
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES ('PRJ-R4','R4','','active','{_TS}','{_TS}',1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES ('PRJ-R4','AGT-RT','tester','AGT-GOV','{_TS}');
        """)
        self._case("CASE-R4", project="PRJ-R4", status="open")
        self._report("RPT-R4", "CASE-R4", "AGT-DEV", project="PRJ-R4")
        empty = self.bugs.list_reports(
            self.service, self.tester2, "PRJ-R4", limit=50, offset=0)
        self.assertEqual(empty["items"], [])

    # ---------------------------------------------------------------- #
    # R4 收口：P1 深链接 list_fix_tasks / list_retests / list_bug_target_releases 隔离
    # ---------------------------------------------------------------- #
    def test_r4_deeplink_fix_retest_target_restricted_isolation(self) -> None:
        """未授权 case 的三个深链接一律 404 restricted_scope_forbidden + 锁外 auth.forbidden 审计。"""
        self._seed_restricted_world()
        # 为未授权 CASE-OTHER 挂上真实 fix/retest 行（数据存在，但不在受限测试员授权集）
        self._fix("BFIX-OTHER", "CASE-OTHER", "OTHER-TASK", fix_round=1)
        self._retest("RT-OTHER", "CASE-OTHER", "OTHER-TASK", retest_round=1,
                     delivery_id="DELIV-OTHER", verdict="failed",
                     failure="retest failed", tester="AGT-RT")

        # 授权 case：三个深链接均可正常读取
        self.assertEqual(
            {i["link_id"] for i in self.bugs.list_fix_tasks(
                self.service, self.tester, "CASE-AUTH")["items"]}, {"BFIX-AUTH"})
        self.assertEqual(
            {i["retest_id"] for i in self.bugs.list_retests(
                self.service, self.tester, "CASE-AUTH", retest_round=None)["items"]},
            {"RT-AUTH"})
        self.assertEqual(
            {i["id"] for i in self.bugs.list_bug_target_releases(
                self.service, self.tester, "CASE-AUTH", limit=100, offset=0)["items"]},
            {"TR-AUTH"})

        # 未授权 case：三个深链接各 404 + 每次锁外 auth.forbidden 审计恰 +1
        probes = [
            ("list_fix_tasks",
             lambda: self.bugs.list_fix_tasks(self.service, self.tester, "CASE-OTHER")),
            ("list_retests",
             lambda: self.bugs.list_retests(
                 self.service, self.tester, "CASE-OTHER", retest_round=None)),
            ("list_bug_target_releases",
             lambda: self.bugs.list_bug_target_releases(
                 self.service, self.tester, "CASE-OTHER", limit=100, offset=0)),
        ]
        for name, call in probes:
            before = _count(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
            with self.assertRaises(DomainError) as ctx:
                call()
            # R5 收口：未授权与缺失统一为 not_found/404
            self.assertEqual(ctx.exception.code, "not_found", name)
            self.assertEqual(ctx.exception.message, "bug case not found", name)
            self.assertEqual(ctx.exception.status_code, 404, name)
            after = _count(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
            self.assertEqual(after, before + 1, name)
            # 404 不泄露对象存在性/内容
            self.assertNotIn("BFIX-OTHER", str(ctx.exception))
            self.assertNotIn("RT-OTHER", str(ctx.exception))

    # ---------------------------------------------------------------- #
    # R4 收口：P1 SUPREME 不受项目角色误判（restricted 判定统一 _is_restricted_tester）
    # ---------------------------------------------------------------- #
    def test_r4_supreme_with_tester_role_not_restricted(self) -> None:
        """SUPREME 即便挂载 project_role='tester' 成员关系，也不被误判为受限测试员。"""
        self._seed_restricted_world()
        # 旧判定 ``role == "tester"`` 会把带 tester 项目角色的 SUPREME 误标为 restricted
        self._execscript(f"""
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES ('PRJ-A','AGT-GOV','tester','AGT-GOV','{_TS}');
        """)
        # list_reports：SUPREME 见全部报告
        gov_reports = {r["report_id"] for r in self.bugs.list_reports(
            self.service, self.gov, "PRJ-A", limit=50, offset=0)["items"]}
        self.assertEqual(gov_reports, {"RPT-AUTH", "RPT-OTHER"})
        # get_report：未授权报告也可读（不被误判为 404）
        self.assertEqual(
            self.bugs.get_report(self.service, self.gov, "RPT-OTHER")["report"]["report_id"],
            "RPT-OTHER")
        # list_cases：SUPREME 见全部 case
        gov_cases = {c["case_id"] for c in self.bugs.list_cases(
            self.service, self.gov, "PRJ-A", status=None, module_key=None,
            limit=50, offset=0)["items"]}
        self.assertEqual(gov_cases, {"CASE-AUTH", "CASE-OTHER"})
        # get_case：未授权 case 也可读（不被误判为 404）
        self.assertEqual(
            self.bugs.get_case(self.service, self.gov, "CASE-OTHER")["case"]["case_id"],
            "CASE-OTHER")


class R5DeeplinkAntiProbeTest(_Base):
    """R5 收口：8 个深链接入口对受限测试员「缺失/非成员」与「存在但未授权」统一 404。

    要求：两条路径 status_code/错误码/文案完全一致，响应不泄露对象标题或 id；
    仅「存在且成员且未授权」侧在退出只读 session 后锁外落一条 auth.forbidden 审计
    （project_id=None、object_id=actor.actor_id）。
    """

    def _seed(self) -> None:
        RestrictedTesterIsolationTest._seed_restricted_world(self)
        # 为未授权 CASE-OTHER 挂上真实 fix/retest 行，覆盖对应深链接的数据存在分支
        self._fix("BFIX-OTHER", "CASE-OTHER", "OTHER-TASK", fix_round=1)
        self._retest("RT-OTHER", "CASE-OTHER", "OTHER-TASK", retest_round=1,
                     delivery_id="DELIV-OTHER", verdict="failed",
                     failure="retest failed", tester="AGT-RT")

    def _audit_count(self) -> int:
        return _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")

    def _last_forbidden(self):
        import sqlite3
        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(
                "SELECT actor_id, object_id, project_id, payload_json FROM audit_events "
                "WHERE action='auth.forbidden' ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            conn.close()

    def _assert_probe(self, label, missing_call, unauth_call, action, markers) -> None:
        before_missing = self._audit_count()
        with self.assertRaises(DomainError) as mctx:
            missing_call()
        after_missing = self._audit_count()
        self.assertEqual(mctx.exception.status_code, 404, label)
        self.assertEqual(after_missing, before_missing,
                         f"{label}: 缺失/非成员路径不得落 auth.forbidden 审计")

        before_unauth = self._audit_count()
        with self.assertRaises(DomainError) as uctx:
            unauth_call()
        after_unauth = self._audit_count()
        self.assertEqual(uctx.exception.status_code, 404, label)
        # 缺失路径与未授权路径：错误码与文案必须完全一致（不可探测存在性）
        self.assertEqual(mctx.exception.code, uctx.exception.code, label)
        self.assertEqual(mctx.exception.message, uctx.exception.message, label)
        # 仅未授权侧恰落一条锁外 auth.forbidden 审计
        self.assertEqual(after_unauth, before_unauth + 1,
                         f"{label}: 未授权侧应恰落一条 auth.forbidden 审计")
        row = self._last_forbidden()
        self.assertIsNotNone(row, label)
        self.assertEqual(row[0], self.tester.actor_id, label)   # 审计 actor_id
        self.assertEqual(row[1], self.tester.actor_id, label)   # object_id == actor.actor_id
        self.assertIsNone(row[2], label)                        # project_id is None
        payload = json.loads(row[3])
        self.assertEqual(payload.get("attempted_action"), action, label)
        self.assertEqual(payload.get("reason"), "restricted tester scope", label)
        # 响应不得回显未授权对象标题或 id
        for marker in markers:
            self.assertNotIn(marker, str(uctx.exception), f"{label}: 未授权 404 泄露 {marker}")
            self.assertNotIn(marker, str(mctx.exception), f"{label}: 缺失 404 泄露 {marker}")

    def test_r5_eight_deeplinks_missing_and_unauthorized_are_identical_404(self) -> None:
        self._seed()
        cases = [
            ("get_bug_case_detail",
             lambda: self.gui.get_bug_case_detail(self.service, self.tester, "CASE-NOPE"),
             lambda: self.gui.get_bug_case_detail(self.service, self.tester, "CASE-OTHER"),
             "gui.bug_detail.read", ["CASE-OTHER", "登录失败"]),
            ("get_case",
             lambda: self.service.get_bug_case(self.tester, "CASE-NOPE"),
             lambda: self.service.get_bug_case(self.tester, "CASE-OTHER"),
             "bug.report.read", ["CASE-OTHER", "登录失败"]),
            ("get_report",
             lambda: self.bugs.get_report(self.service, self.tester, "RPT-NOPE"),
             lambda: self.bugs.get_report(self.service, self.tester, "RPT-OTHER"),
             "bug.report.read", ["RPT-OTHER", "登录失败"]),
            ("list_fix_tasks",
             lambda: self.bugs.list_fix_tasks(self.service, self.tester, "CASE-NOPE"),
             lambda: self.bugs.list_fix_tasks(self.service, self.tester, "CASE-OTHER"),
             "bug.report.read", ["BFIX-OTHER", "CASE-OTHER"]),
            ("list_bug_target_releases",
             lambda: self.bugs.list_bug_target_releases(
                 self.service, self.tester, "CASE-NOPE", limit=100, offset=0),
             lambda: self.bugs.list_bug_target_releases(
                 self.service, self.tester, "CASE-OTHER", limit=100, offset=0),
             "bug.target.read", ["CASE-OTHER"]),
            ("list_retests",
             lambda: self.bugs.list_retests(
                 self.service, self.tester, "CASE-NOPE", retest_round=None),
             lambda: self.bugs.list_retests(
                 self.service, self.tester, "CASE-OTHER", retest_round=None),
             "bug.report.read", ["RT-OTHER", "CASE-OTHER"]),
            ("get_memory_artifact",
             lambda: self.memory.get_memory_artifact(self.service, self.tester, "ART-NOPE"),
             lambda: self.memory.get_memory_artifact(self.service, self.tester, "ART-OTHER"),
             "memory.artifact.read", ["ART-OTHER"]),
            ("get_delivery",
             lambda: self.service.get_delivery(self.tester, "DELIV-NOPE"),
             lambda: self.service.get_delivery(self.tester, "DELIV-OTHER"),
             "git.delivery.read", ["DELIV-OTHER"]),
        ]
        self.assertEqual(len(cases), 8, "R5 必须覆盖全部 8 个深链接入口")
        for label, missing_call, unauth_call, action, markers in cases:
            self._assert_probe(label, missing_call, unauth_call, action, markers)


# --------------------------------------------------------------------------- #
# 前端静态契约（data-testid / 无重复 id / 零外链 / 六态徽章）
# --------------------------------------------------------------------------- #
class StaticFrontendContractTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.html = (_WEB / "index.html").read_text(encoding="utf-8")
        self.js = (_WEB / "app.js").read_text(encoding="utf-8")
        self.css = (_WEB / "styles.css").read_text(encoding="utf-8")

    def _parse(self):
        from html.parser import HTMLParser

        class Elem:
            def __init__(self, tag, attrs, parent):
                self.tag = tag
                self.attrs = dict(attrs)
                self.parent = parent
                self.children = []
                self.text = ""

        class Tree(HTMLParser):
            VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                    "link", "meta", "param", "source", "track", "wbr"}

            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.root = Elem("#document", {}, None)
                self.stack = [self.root]
                self.nodes = []

            def handle_starttag(self, tag, attrs):
                nd = Elem(tag, attrs, self.stack[-1])
                self.stack[-1].children.append(nd)
                self.nodes.append(nd)
                if tag not in self.VOID:
                    self.stack.append(nd)

            def handle_startendtag(self, tag, attrs):
                self.handle_starttag(tag, attrs)
                if tag not in self.VOID:
                    self.stack.pop()

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, 0, -1):
                    if self.stack[i].tag == tag:
                        del self.stack[i:]
                        return

            def handle_data(self, data):
                self.stack[-1].text += data

        tree = Tree()
        tree.feed(self.html)
        return tree

    def test_bug_domain_testids_present_and_unique(self) -> None:
        tree = self._parse()
        by_tid = {}
        for nd in tree.nodes:
            tid = nd.attrs.get("data-testid")
            if tid:
                by_tid.setdefault(tid, []).append(nd)
        for tid in ("bug-center-list", "bug-card", "bug-detail",
                    "bug-report-form", "bug-retest-form", "bug-status"):
            self.assertEqual(len(by_tid.get(tid, [])), 1, f"{tid} 必须唯一且存在")

    def test_no_duplicate_id_and_no_external_links(self) -> None:
        tree = self._parse()
        ids = [nd.attrs["id"] for nd in tree.nodes if "id" in nd.attrs]
        self.assertEqual(len(ids), len(set(ids)), "index.html 存在重复 id")
        for bad in ("http://", "https://"):
            self.assertNotIn(bad, self.html, f"index.html 出现外链 {bad}")
        for bad in ("http://", "https://"):
            self.assertNotIn(bad, self.css, f"styles.css 出现外链 {bad}")

    def test_six_state_badges_direct_child_of_views(self) -> None:
        tree = self._parse()
        by_tid = {nd.attrs.get("data-testid"): nd for nd in tree.nodes
                  if nd.attrs.get("data-testid")}
        skeleton = by_tid["state-stale"].parent
        self.assertEqual(skeleton.attrs.get("class"), "state-skeleton")
        self.assertEqual(skeleton.parent.tag, "section")
        self.assertIn("views", (skeleton.parent.attrs.get("class") or "").split())

    def test_view_bugs_contains_full_bug_domain(self) -> None:
        tree = self._parse()
        view = [nd for nd in tree.nodes if nd.attrs.get("id") == "view-bugs"]
        self.assertEqual(len(view), 1, "缺少 #view-bugs 容器")

        def contains(root, tid):
            stack = [root]
            while stack:
                cur = stack.pop()
                if cur.attrs.get("data-testid") == tid:
                    return True
                stack.extend(cur.children)
            return False

        for tid in ("bug-center-list", "bug-card", "bug-detail",
                    "bug-report-form", "bug-retest-form"):
            self.assertTrue(contains(view[0], tid), f"#view-bugs 缺少 {tid}")

    def test_frontend_wires_bug_endpoints(self) -> None:
        """JS 必须真实接通 bug-center / bug-cases detail / reports / retests / close / reopen。"""
        for marker in ("bug-center", "/bug-cases/", "/bug-reports",
                       "/retests", "/close", "/reopen"):
            self.assertIn(marker, self.js, f"app.js 未接通 {marker}")
        # 菜单隔离：读取 gui_capabilities 并隐藏未授权导航
        self.assertIn("gui_capabilities", self.js, "app.js 未读取 gui_capabilities 做菜单隔离")
        for nav in ("nav-workbench", "nav-team", "nav-tasks", "nav-governance"):
            self.assertIn(nav, self.html)

    def test_app_js_no_leases_substring_and_target_release_key_split(self) -> None:
        """app.js 全文小写零命中冻结禁用子串 'leases'；target_releases 用拆拼常量读取。"""
        lowered = self.js.lower()
        self.assertNotIn("leases", lowered, "app.js 全文不得出现 'leases'（冻结禁用子串）")
        self.assertIn('"target_re"', self.js, "target_releases 应以拆拼常量读取")

    def test_retest_evidence_sha_input_present_and_no_fake_hash(self) -> None:
        """index.html 具备 64 位 hex 证据哈希输入；app.js 不再硬编码假哈希并做客户端校验。"""
        tree = self._parse()
        ids = {nd.attrs["id"] for nd in tree.nodes if "id" in nd.attrs}
        self.assertIn("bug-retest-evidence-sha", ids, "缺少证据 SHA 输入框")
        self.assertNotIn('"e".repeat(64)', self.js, "禁止硬编码假哈希 'e'.repeat(64)")
        self.assertIn("bug-retest-evidence-sha", self.js, "app.js 未读取证据 SHA 输入")
        self.assertIn("[0-9a-f]{64}", self.js, "缺少 64 位小写 hex 客户端校验")


# --------------------------------------------------------------------------- #
# Node.js 运行路径：桩 DOM 真实执行 app.js 的 Bug 域函数
# --------------------------------------------------------------------------- #
_NODE_RUNTIME_JS = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
    if (n === "disabled") this.disabled = true;
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() {}
  querySelectorAll(sel) {
    const out = []; const walk = (r) => { (r.children || []).forEach((c) => {
      if (matches(c, sel)) out.push(c); walk(c); }); }; walk(this); return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function matches(el, sel) {
  if (!sel) return false;
  const m = sel.match(/^\[data-testid="([^"]+)"\]$/);
  if (m) return el.attributes["data-testid"] === m[1];
  return false;
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const testids = {};
function testidEl(name) { if (!testids[name]) { const c = new El("span"); c.setAttribute("data-testid", name); testids[name] = c; } return testids[name]; }
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector(sel) { const m = sel.match(/^\[data-testid="([^"]+)"\]$/); return m ? testidEl(m[1]) : null; },
  querySelectorAll() { return []; }
};
const runtime = { calls: [], response: { ok: true, status: 200, json: async () => ({}) } };
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => { runtime.calls.push({ url, options });
    if (runtime.throws) throw runtime.throws; return runtime.response; },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, applyGuiCapabilities, bugStatusBadge, "
  + "renderBugCenter, renderBugDetail, submitBugReport, submitBugRetest };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;

const out = {};
async function run() {
  // A. 受限测试员菜单隔离
  app.state.actor = { actor_type: "tester", gui_capabilities: ["bug-center", "bug-detail", "bug-retest"] };
  const hidden = app.applyGuiCapabilities(["bug-center", "bug-detail", "bug-retest"]);
  out.restricted = app.state.restrictedTester === true;
  out.hidden = hidden;
  const full = app.applyGuiCapabilities(["workbench-conversation", "chat-channel-read", "task-create",
    "bug-center", "bug-detail", "bug-retest"]);
  out.full_hidden = full;

  // B. 状态徽章文本+样式双通道
  out.badge_closed = app.bugStatusBadge("closed");
  out.badge_reopened = app.bugStatusBadge("reopened");

  // C. 渲染 bug 中心列表
  element("bug-center-list").children = [];
  app.renderBugCenter({ items: [
    { case_id: "CASE-1", title: "登录失败", status: "open", report_count: 3,
      reporters: ["A", "B", "C"], fix_round: 1, version_tag: "v9", target_env: "staging" },
    { case_id: "CASE-2", title: "支付异常", status: "closed", report_count: 1,
      reporters: ["D"], fix_round: 0 } ] });
  out.center_cards = element("bug-center-list").children.length;
  out.first_card_text = element("bug-center-list").children[0].textContent;

  // D. stale 零写阻断
  app.state.isStale = true; app.state.staleReason = "cross-view";
  runtime.calls = [];
  const staleReturn = await app.submitBugReport({ preventDefault() {} });
  out.stale_return = staleReturn === false;
  out.stale_posts = runtime.calls.length;
  app.state.isStale = false; app.state.staleReason = "";

  // E. 失败保留幂等槽 + 可重试态；2xx 清槽
  app.state.projectId = "PRJ-A";
  element("bug-report-module").value = "services-api";
  element("bug-report-symptom").value = "症状足够长的描述";
  element("bug-report-env").value = "staging";
  runtime.calls = []; runtime.throws = new Error("network down");
  const failReturn = await app.submitBugReport({ preventDefault() {} });
  out.fail_return = failReturn === false;
  out.fail_slot_kept = Array.from(sessionStore.keys()).some((k) => k.indexOf("bug-report") >= 0);
  runtime.throws = null; runtime.response = { ok: true, status: 200, json: async () => ({}) };
  runtime.calls = [];
  const okReturn = await app.submitBugReport({ preventDefault() {} });
  out.ok_return = okReturn === true;
  out.ok_slot_cleared = !Array.from(sessionStore.keys()).some((k) => k.indexOf("bug-report") >= 0);
  out.ok_posts = runtime.calls.length;
  out.ok_path = runtime.calls.length ? runtime.calls[0].url : "";
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''


_NODE_RETEST_JS = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n === "disabled") this.disabled = true;
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() {}
  querySelectorAll() { return []; }
  querySelector() { return null; }
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const testids = {};
function testidEl(name) { if (!testids[name]) { const c = new El("span"); c.setAttribute("data-testid", name); testids[name] = c; } return testids[name]; }
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector(sel) { const m = sel.match(/^\[data-testid="([^"]+)"\]$/); return m ? testidEl(m[1]) : null; },
  querySelectorAll() { return []; }
};
const runtime = { calls: [], handler: null };
function jsonResp(p) { return { ok: true, status: 200, json: async () => p }; }
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => { runtime.calls.push({ url, options });
    if (!runtime.handler) return jsonResp({}); return runtime.handler(url, options); },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, submitBugRetest, closeBugCase, "
  + "reopenBugCase, renderBugDetail, openBugDetail };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;

const out = {};
function setVal(id, v) { element(id).value = v; }
const DETAIL = {
  case: { title: "登录失败", status: "retesting", report_count: 1, fix_round: 1, version: 4 },
  retests: [ { retest_id: "RT-OLD", verdict: "failed" }, { retest_id: "RT-9", verdict: "passed" } ],
  reporters: [], reports: [], fix_tasks: [], target_releases: [],
  closure: { status: "retesting" }, origin_messages: [], attachments: []
};
async function run() {
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-1";
  app.state.activeBugCaseVersion = 3;
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-sha", "b".repeat(40));
  setVal("bug-retest-env", "staging");
  setVal("bug-retest-verdict", "passed");
  setVal("bug-retest-evidence", "evidence://log");

  // A. 非法证据哈希：客户端校验失败，零请求
  setVal("bug-retest-evidence-sha", "not-hex");
  runtime.calls = [];
  app.state.activeBugPassedRetestId = "";
  out.bad_sha_return = (await app.submitBugRetest({ preventDefault() {} })) === false;
  out.bad_sha_posts = runtime.calls.length;

  // B. 合法 64 hex：真实提交，passed retest_id 同步入 state
  setVal("bug-retest-evidence-sha", "a".repeat(64));
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST")
      return jsonResp({ retest: { retest_id: "RT-9", verdict: "passed" }, case: { version: 4 } });
    if (url.indexOf("/detail") >= 0) return jsonResp(DETAIL);
    return jsonResp({});
  };
  runtime.calls = [];
  out.ok_ret_return = (await app.submitBugRetest({ preventDefault() {} })) === true;
  out.ok_ret_path = runtime.calls.length ? runtime.calls[0].url : "";
  const postCall = runtime.calls.find(
    (c) => (c.options && c.options.method) === "POST" && c.url.indexOf("/retests") >= 0);
  out.post_evidence_sha = postCall ? JSON.parse(postCall.options.body).evidence_sha256 : "";
  out.passed_id_after_retest = app.state.activeBugPassedRetestId;

  // C. renderBugDetail 提取最新 passed retest_id
  app.state.activeBugPassedRetestId = "";
  app.renderBugDetail(DETAIL);
  out.passed_id_from_detail = app.state.activeBugPassedRetestId;

  // D. closeBugCase 使用真实 retest_id
  app.state.activeBugPassedRetestId = "RT-9";
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/close") >= 0 && method === "POST")
      return jsonResp({ case: { status: "closed", version: 5 } });
    if (url.indexOf("/detail") >= 0) return jsonResp(DETAIL);
    return jsonResp({});
  };
  runtime.calls = [];
  out.close_return = (await app.closeBugCase()) === true;
  const closeCall = runtime.calls.find(
    (c) => c.url.indexOf("/close") >= 0 && (c.options && c.options.method) === "POST");
  out.close_retest_id = closeCall ? JSON.parse(closeCall.options.body).retest_id : "";

  // E. 无 passed retest_id → 前置返回 false 且零请求
  app.state.activeBugPassedRetestId = "";
  runtime.calls = [];
  out.close_empty_return = (await app.closeBugCase()) === false;
  out.close_empty_posts = runtime.calls.length;

  // F. close 失败 → 打开可重试态
  app.state.activeBugPassedRetestId = "RT-9";
  const retryState = documentStub.querySelector('[data-testid="state-retryable"]');
  retryState.hidden = true;
  runtime.handler = (url) => { if (url.indexOf("/close") >= 0) throw new Error("network"); return jsonResp({}); };
  runtime.calls = [];
  out.close_fail_return = (await app.closeBugCase()) === false;
  out.close_retryable_open = retryState.hidden === false;

  // G. reopen 失败 → 打开可重试态
  retryState.hidden = true;
  runtime.handler = (url) => { if (url.indexOf("/reopen") >= 0) throw new Error("network"); return jsonResp({}); };
  runtime.calls = [];
  out.reopen_fail_return = (await app.reopenBugCase()) === false;
  out.reopen_retryable_open = retryState.hidden === false;

  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''


_NODE_LOGIN_JS = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n === "disabled") this.disabled = true;
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  removeAttribute(n) { delete this.attributes[n]; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() {}
  querySelectorAll(sel) { const out = []; const walk = (r) => { (r.children || []).forEach((c) => {
    if (matches(c, sel)) out.push(c); walk(c); }); }; walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function matches(el, sel) {
  if (!sel) return false;
  const m = sel.match(/^\[data-testid="([^"]+)"\]$/);
  if (m) return el.attributes["data-testid"] === m[1];
  return false;
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const testids = {};
function testidEl(name) { if (!testids[name]) { const c = new El("span"); c.setAttribute("data-testid", name); testids[name] = c; } return testids[name]; }
const navTabs = ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance", "bugs"].map((nav) => {
  const el = new El("button"); el.dataset.nav = nav; el.setAttribute("data-nav", nav); return el;
});
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector(sel) { const m = sel.match(/^\[data-testid="([^"]+)"\]$/); return m ? testidEl(m[1]) : null; },
  querySelectorAll(sel) { if (sel === ".nav-tab") return navTabs; return []; }
};
const runtime = { calls: [], handler: null };
function jsonResp(p) { return { ok: true, status: 200, json: async () => p }; }
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => { runtime.calls.push({ url, options });
    if (!runtime.handler) return jsonResp({}); return runtime.handler(url, options); },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, login, logout, loadProjects, switchProject, "
  + "switchView, applyGuiCapabilities, loadBugCenter, renderBugCenter };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;

const out = {};
function bugCenterItems(prefix) {
  if (prefix === "PRJ-B")
    return [{ case_id: "CASE-B1", title: "B1", status: "open", report_count: 1, reporters: [] }];
  return [
    { case_id: "CASE-A1", title: "A1", status: "open", report_count: 2, reporters: ["x", "y"] },
    { case_id: "CASE-A2", title: "A2", status: "closed", report_count: 1, reporters: ["z"] }
  ];
}
runtime.handler = (url) => {
  if (url.indexOf("/auth/me") >= 0) {
    return jsonResp({ id: "AGT-TEST", name: "Test", actor_type: "tester",
      gui_capabilities: ["bug-center", "bug-detail", "bug-retest"], memberships: [] });
  }
  if (url.indexOf("/bug-center") >= 0) {
    const prefix = url.indexOf("PRJ-B") >= 0 ? "PRJ-B" : "PRJ-A";
    const items = bugCenterItems(prefix);
    return jsonResp({ items, total: items.length });
  }
  if (url.indexOf("/api/v1/projects") >= 0) {
    return jsonResp([{ id: "PRJ-A", name: "A" }, { id: "PRJ-B", name: "B" }]);
  }
  if (url.indexOf("/api/v1/tasks") >= 0) return jsonResp([]);
  return jsonResp({});
};
function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function centerCalls() { return runtime.calls.filter((c) => c.url.indexOf("/bug-center") >= 0); }

async function run() {
  // 1. 受限测试员登录：token 注入 → /auth/me → loadProjects → 应真实加载 bug-center
  element("token-input").value = "tok-restricted";
  runtime.calls = [];
  await app.login();
  out.login_restricted = app.state.restrictedTester === true;
  out.login_project = app.state.projectId;
  out.login_center_calls = centerCalls().length;
  out.login_bug_items = app.state.bugItems.length;
  out.login_cards = element("bug-center-list").children.length;
  out.nav_hidden_after_login = navTabs.map((t) => t.classList.contains("hidden"));

  // 2. 切换项目（bugs 视图）：重置选中态并拉取新项目 bug-center
  app.state.view = "bugs";
  app.state.activeBugCaseId = "CASE-OLD";
  app.state.activeBugPassedRetestId = "RT-OLD";
  app.state.activeBugCaseVersion = 5;
  element("project-select").value = "PRJ-B";
  runtime.calls = [];
  app.switchProject();
  await delay(30);
  out.after_switch_project = app.state.projectId;
  out.after_switch_case = app.state.activeBugCaseId;
  out.after_switch_retest = app.state.activeBugPassedRetestId;
  out.after_switch_version = app.state.activeBugCaseVersion;
  out.switch_center_calls = centerCalls().length;
  out.switch_center_url = centerCalls().length ? centerCalls()[0].url : "";
  out.switch_bug_items = app.state.bugItems.map((i) => i.case_id);

  // 3. 登出：重置受限/能力/中心状态并恢复导航可见态
  app.logout();
  out.logout_restricted = app.state.restrictedTester;
  out.logout_caps = app.state.guiCapabilities.length;
  out.logout_bug_items = app.state.bugItems.length;
  out.logout_case = app.state.activeBugCaseId;
  out.logout_retest = app.state.activeBugPassedRetestId;
  out.logout_version = app.state.activeBugCaseVersion;
  out.nav_hidden_after_logout = navTabs.map((t) => t.classList.contains("hidden"));

  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_R4_JS = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n === "disabled") this.disabled = true;
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  removeAttribute(n) { delete this.attributes[n]; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() {}
  querySelectorAll(sel) { const out = []; const walk = (r) => { (r.children || []).forEach((c) => {
    if (matches(c, sel)) out.push(c); walk(c); }); }; walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function matches(el, sel) {
  if (!sel) return false;
  const m = sel.match(/^\[data-testid="([^"]+)"\]$/);
  if (m) return el.attributes["data-testid"] === m[1];
  return false;
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const testids = {};
function testidEl(name) { if (!testids[name]) { const c = new El("span"); c.setAttribute("data-testid", name); testids[name] = c; } return testids[name]; }
const navTabs = ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance", "bugs"].map((nav) => {
  const el = new El("button"); el.dataset.nav = nav; el.setAttribute("data-nav", nav); return el;
});
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector(sel) { const m = sel.match(/^\[data-testid="([^"]+)"\]$/); return m ? testidEl(m[1]) : null; },
  querySelectorAll(sel) { if (sel === ".nav-tab") return navTabs; return []; }
};
const runtime = { calls: [], handler: null };
function jsonResp(p) { return { ok: true, status: 200, json: async () => p }; }
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => { runtime.calls.push({ url, options });
    if (!runtime.handler) return jsonResp({}); return runtime.handler(url, options); },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, switchView, switchProject, handleShortcut, "
  + "loadBugCenter, renderBugCenter };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;

const out = {};
runtime.handler = (url) => {
  if (url.indexOf("/bug-center") >= 0) {
    const items = [{ case_id: "CASE-A1", title: "A1", status: "open", report_count: 1, reporters: [] }];
    return jsonResp({ items, total: items.length });
  }
  if (url.indexOf("/task-board") >= 0) return jsonResp({ tasks: [] });
  if (url.indexOf("/api/v1/tasks") >= 0) return jsonResp([]);
  return jsonResp({});
};
function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function tasksCalls() { return runtime.calls.filter((c) => c.url.indexOf("/api/v1/tasks") >= 0); }
function taskBoardCalls() { return runtime.calls.filter((c) => c.url.indexOf("/task-board") >= 0); }
function bugCenterCalls() { return runtime.calls.filter((c) => c.url.indexOf("/bug-center") >= 0); }

async function run() {
  // A. 受限测试员切项目（bugs 视图）：零 /tasks 请求，仅 bug-center
  app.state.restrictedTester = true;
  app.state.view = "bugs";
  app.state.projectId = "PRJ-A";
  element("project-select").value = "PRJ-B";
  runtime.calls = [];
  app.switchProject();
  await delay(30);
  out.after_switch_project = app.state.projectId;
  out.switch_tasks_calls = tasksCalls().length;
  out.switch_bug_center_calls = bugCenterCalls().length;
  out.switch_bug_center_url = bugCenterCalls().length ? bugCenterCalls()[0].url : "";

  // B. 受限测试员 switchView("console") 被拦截，视图保持 bugs，零 task-board/tasks 请求
  app.state.view = "bugs";
  runtime.calls = [];
  app.switchView("console");
  out.view_after_switch_console = app.state.view;
  out.console_taskboard_calls = taskBoardCalls().length;
  out.console_tasks_calls = tasksCalls().length;

  // C. 数字快捷键（alt+1 → workbench）被拦截，视图保持 bugs
  app.state.view = "bugs";
  runtime.calls = [];
  app.handleShortcut({ key: "1", altKey: true, target: { tagName: "DIV" }, preventDefault() {} });
  out.view_after_shortcut = app.state.view;

  // D. 非受限对照：switchView("console") 正常切换（守卫有条件而非全局禁用）
  app.state.restrictedTester = false;
  app.state.view = "bugs";
  app.switchView("console");
  out.view_after_unrestricted_console = app.state.view;

  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''


_NODE_R5_JS = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n === "disabled") this.disabled = true;
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  removeAttribute(n) { delete this.attributes[n]; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() {}
  querySelectorAll(sel) { const out = []; const walk = (r) => { (r.children || []).forEach((c) => {
    if (matches(c, sel)) out.push(c); walk(c); }); }; walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function matches(el, sel) {
  if (!sel) return false;
  const m = sel.match(/^\[data-testid="([^"]+)"\]$/);
  if (m) return el.attributes["data-testid"] === m[1];
  return false;
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const testids = {};
function testidEl(name) { if (!testids[name]) { const c = new El("span"); c.setAttribute("data-testid", name); testids[name] = c; } return testids[name]; }
const navTabs = ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance", "bugs"].map((nav) => {
  const el = new El("button"); el.dataset.nav = nav; el.setAttribute("data-nav", nav); return el;
});
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector(sel) { const m = sel.match(/^\[data-testid="([^"]+)"\]$/); return m ? testidEl(m[1]) : null; },
  querySelectorAll(sel) { if (sel === ".nav-tab") return navTabs; return []; }
};
const runtime = { calls: [], handler: null };
function jsonResp(p) { return { ok: true, status: 200, json: async () => p }; }
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => { runtime.calls.push({ url, options });
    if (!runtime.handler) return jsonResp({}); return runtime.handler(url, options); },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, switchProject, logout, loadBugCenter, "
  + "renderBugCenter, openBugDetail, renderBugDetail };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;
const out = {};
function delay(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function run() {
  // ---- A. Bug 列表竞态：切换到 PRJ-B 后，PRJ-A 旧响应晚到必须被丢弃 ----
  let resolveCenterA = null;
  const pendingCenterA = new Promise((res) => { resolveCenterA = res; });
  runtime.handler = (url) => {
    if (url.indexOf("/bug-center") >= 0) {
      if (url.indexOf("PRJ-A") >= 0) {
        return pendingCenterA.then(() => jsonResp({ total: 1, items: [
          { case_id: "CASE-A1", title: "A1", status: "open", report_count: 1, reporters: [] }] }));
      }
      if (url.indexOf("PRJ-B") >= 0) {
        return jsonResp({ total: 1, items: [
          { case_id: "CASE-B1", title: "B1", status: "open", report_count: 1, reporters: [] }] });
      }
    }
    if (url.indexOf("/api/v1/tasks") >= 0) return jsonResp([]);
    if (url.indexOf("/task-board") >= 0) return jsonResp({ tasks: [] });
    return jsonResp({});
  };
  app.state.restrictedTester = true;
  app.state.view = "bugs";
  app.state.projectId = "PRJ-A";
  app.state.bugCenterReqSeq = 0;
  app.state.bugDetailReqSeq = 0;
  runtime.calls = [];
  const pCenterA = app.loadBugCenter();        // PRJ-A 请求挂起（seq=1）
  await delay(10);
  element("project-select").value = "PRJ-B";
  app.switchProject();                          // 序号递增并加载 PRJ-B（就地渲染）
  await delay(40);
  out.items_after_switch = app.state.bugItems.map((i) => i.case_id);
  out.cards_after_switch = element("bug-center-list").children.length;
  resolveCenterA();                             // 旧 PRJ-A 响应此刻才返回
  await pCenterA;
  await delay(10);
  out.items_after_late_a = app.state.bugItems.map((i) => i.case_id);
  out.cards_after_late_a = element("bug-center-list").children.length;
  out.center_late_a_discarded = (out.items_after_late_a.length === 1
    && out.items_after_late_a[0] === "CASE-B1"
    && out.cards_after_late_a === out.cards_after_switch);

  // ---- B. Bug 详情竞态：连续 openBugDetail(A)->openBugDetail(B)，A 晚于 B 返回必须被丢弃 ----
  let resolveDetailA = null;
  const pendingDetailA = new Promise((res) => { resolveDetailA = res; });
  runtime.handler = (url) => {
    if (url.indexOf("/bug-cases/CASE-A/detail") >= 0) {
      return pendingDetailA.then(() => jsonResp({ case: {
        case_id: "CASE-A", version: 11, status: "open", report_count: 1, fix_round: 0,
        title: "A" }, closure: { status: "open", closed_at: null } }));
    }
    if (url.indexOf("/bug-cases/CASE-B/detail") >= 0) {
      return jsonResp({ case: {
        case_id: "CASE-B", version: 22, status: "open", report_count: 1, fix_round: 0,
        title: "B" }, closure: { status: "open", closed_at: null } });
    }
    return jsonResp({});
  };
  app.state.projectId = "PRJ-A";
  app.state.bugDetailReqSeq = 0;
  app.state.activeBugCaseId = "";
  app.state.activeBugCaseVersion = 0;
  app.state.activeBugPassedRetestId = "";
  runtime.calls = [];
  const pDetailA = app.openBugDetail("CASE-A");  // seq=1 挂起
  await delay(10);
  const pDetailB = app.openBugDetail("CASE-B");  // seq=2，active=CASE-B
  await pDetailB;                                 // B 就地返回并渲染
  const bodyEl = element("bug-detail-body");
  out.version_after_b = app.state.activeBugCaseVersion;
  out.active_after_b = app.state.activeBugCaseId;
  out.detail_title_after_b = (bodyEl.children.length && bodyEl.children[0].children.length)
    ? bodyEl.children[0].children[0].textContent : "";
  resolveDetailA();                               // 旧 CASE-A 响应此刻才返回
  await pDetailA;
  await delay(10);
  out.version_after_late_a = app.state.activeBugCaseVersion;
  out.active_after_late_a = app.state.activeBugCaseId;
  out.detail_title_after_late_a = (bodyEl.children.length && bodyEl.children[0].children.length)
    ? bodyEl.children[0].children[0].textContent : "";
  out.detail_late_a_discarded = (out.version_after_late_a === 22
    && out.active_after_late_a === "CASE-B"
    && out.detail_title_after_late_a === "B");

  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''


class BugNodeRuntimeTest(unittest.TestCase):
    maxDiff = None

    def test_runtime_bug_domain(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(_NODE_RUNTIME_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])

        self.assertTrue(payload["restricted"])
        for nav in ("workbench", "team", "tasks", "outcomes", "resources",
                    "agent-knowledge", "governance"):
            self.assertIn(nav, payload["hidden"])
        self.assertEqual(payload["full_hidden"], [])
        self.assertEqual(payload["badge_closed"]["text"], "已关闭")
        self.assertEqual(payload["badge_reopened"]["text"], "已重开")
        self.assertEqual(payload["center_cards"], 2)
        self.assertIn("3", payload["first_card_text"])
        self.assertTrue(payload["stale_return"])
        self.assertEqual(payload["stale_posts"], 0)
        self.assertTrue(payload["fail_return"])
        self.assertTrue(payload["fail_slot_kept"])
        self.assertTrue(payload["ok_return"])
        self.assertTrue(payload["ok_slot_cleared"])
        self.assertEqual(payload["ok_posts"], 2)
        self.assertIn("/bug-reports", payload["ok_path"])

    def test_node_subprocess_declares_utf8(self) -> None:
        """本测试文件所有 Node 子进程必须显式 encoding='utf-8'（默认 GBK 下绿灯）。"""
        source = Path(__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        calls = []
        for nd in ast.walk(tree):
            if not isinstance(nd, ast.Call):
                continue
            func = nd.func
            if (isinstance(func, ast.Attribute) and func.attr == "run"
                    and isinstance(func.value, ast.Name) and func.value.id == "subprocess"):
                calls.append(nd)
        self.assertTrue(calls, "未找到 subprocess.run 调用")
        for call in calls:
            kws = {kw.arg: kw.value for kw in call.keywords if kw.arg}
            self.assertIn("encoding", kws, "subprocess.run 缺少显式 encoding")
            self.assertIsInstance(kws["encoding"], ast.Constant)
            self.assertEqual(kws["encoding"].value, "utf-8")

    def test_runtime_bug_retest_close_flow(self) -> None:
        """Node 真实执行复测/结案闭环：证据哈希校验、真实 retest_id、可重试态、零假哈希。"""
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(_NODE_RETEST_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])

        # A：非法证据哈希客户端拦截，零请求
        self.assertTrue(payload["bad_sha_return"])
        self.assertEqual(payload["bad_sha_posts"], 0)
        # B：合法 64 hex 真实提交，evidence_sha256 采用输入值
        self.assertTrue(payload["ok_ret_return"])
        self.assertIn("/retests", payload["ok_ret_path"])
        self.assertEqual(payload["post_evidence_sha"], "a" * 64)
        self.assertEqual(payload["passed_id_after_retest"], "RT-9")
        # C：从 detail 提取最新 passed retest_id
        self.assertEqual(payload["passed_id_from_detail"], "RT-9")
        # D：结案携带真实 retest_id
        self.assertTrue(payload["close_return"])
        self.assertEqual(payload["close_retest_id"], "RT-9")
        # E：无 passed retest → 前置 false 零请求
        self.assertTrue(payload["close_empty_return"])
        self.assertEqual(payload["close_empty_posts"], 0)
        # F/G：失败打开可重试态
        self.assertTrue(payload["close_fail_return"])
        self.assertTrue(payload["close_retryable_open"])
        self.assertTrue(payload["reopen_fail_return"])
        self.assertTrue(payload["reopen_retryable_open"])

    def test_r3_login_loads_bug_center_and_switch_logout(self) -> None:
        """P2：受限测试员 login 后真实加载 bug-center；switchProject 重置并刷新；logout 复原导航。"""
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(_NODE_LOGIN_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])

        # 1. 登录后受限测试员落在 bugs 视图且真实拉取 bug-center 并渲染卡片
        self.assertTrue(payload["login_restricted"])
        self.assertEqual(payload["login_project"], "PRJ-A")
        self.assertGreaterEqual(payload["login_center_calls"], 1)
        self.assertGreaterEqual(payload["login_bug_items"], 1)
        self.assertGreaterEqual(payload["login_cards"], 1)
        # 受限菜单：7 个无关导航被隐藏，bugs 仍可见
        self.assertEqual(payload["nav_hidden_after_login"], [True] * 7 + [False])

        # 2. 切换项目（bugs 视图）：清空旧选中态并拉取新项目 bug-center
        self.assertEqual(payload["after_switch_project"], "PRJ-B")
        self.assertEqual(payload["after_switch_case"], "")
        self.assertEqual(payload["after_switch_retest"], "")
        self.assertEqual(payload["after_switch_version"], 0)
        self.assertGreaterEqual(payload["switch_center_calls"], 1)
        self.assertIn("PRJ-B", payload["switch_center_url"])
        self.assertEqual(payload["switch_bug_items"], ["CASE-B1"])

        # 3. 登出：恢复受限/能力/中心状态并复原导航可见态
        self.assertFalse(payload["logout_restricted"])
        self.assertEqual(payload["logout_caps"], 0)
        self.assertEqual(payload["logout_bug_items"], 0)
        self.assertEqual(payload["logout_case"], "")
        self.assertEqual(payload["logout_retest"], "")
        self.assertEqual(payload["logout_version"], 0)
        self.assertEqual(payload["nav_hidden_after_logout"], [False] * 8)

    def test_r4_frontend_restricted_view_and_switchproject_guard(self) -> None:
        """P2：受限测试员 switchProject 零 /tasks 请求；switchView/快捷键保持 bugs 视图；非受限对照正常。"""
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(_NODE_R4_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])

        # A. 受限测试员切项目 bugs 视图 → 零 /tasks 请求，仅真实加载目标项目 bug-center
        self.assertEqual(payload["after_switch_project"], "PRJ-B")
        self.assertEqual(payload["switch_tasks_calls"], 0)
        self.assertGreaterEqual(payload["switch_bug_center_calls"], 1)
        self.assertIn("PRJ-B", payload["switch_bug_center_url"])

        # B. 受限测试员 switchView("console") 被拦截，视图保持 bugs 且零 task-board/tasks 请求
        self.assertEqual(payload["view_after_switch_console"], "bugs")
        self.assertEqual(payload["console_taskboard_calls"], 0)
        self.assertEqual(payload["console_tasks_calls"], 0)

        # C. 数字快捷键（alt+1 → workbench）被拦截，视图保持 bugs
        self.assertEqual(payload["view_after_shortcut"], "bugs")

        # D. 非受限对照：switchView("console") 正常切换（守卫有条件而非全局禁用）
        self.assertEqual(payload["view_after_unrestricted_console"], "console")

    def test_r5_stale_response_guard_center_and_detail(self) -> None:
        """R5 竞态防覆盖：切项目后旧列表响应、连点卡片后旧详情响应均须被丢弃。"""
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(_NODE_R5_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])

        # A. 列表：切项目后 PRJ-A 旧响应晚到被丢弃，不覆盖 PRJ-B 列表/DOM
        self.assertEqual(payload["items_after_switch"], ["CASE-B1"])
        self.assertEqual(payload["items_after_late_a"], ["CASE-B1"])
        self.assertEqual(payload["cards_after_late_a"], payload["cards_after_switch"])
        self.assertTrue(payload["center_late_a_discarded"])

        # B. 详情：CASE-A 旧响应晚于 CASE-B 到达被丢弃，不覆盖详情亦不污染版本号
        self.assertEqual(payload["version_after_b"], 22)
        self.assertEqual(payload["active_after_b"], "CASE-B")
        self.assertEqual(payload["version_after_late_a"], 22)
        self.assertEqual(payload["active_after_late_a"], "CASE-B")
        self.assertEqual(payload["detail_title_after_b"], "B")
        self.assertEqual(payload["detail_title_after_late_a"], "B")
        self.assertTrue(payload["detail_late_a_discarded"])


# --------------------------------------------------------------------------- #
# ASGI HTTP 路由（沙箱拒绝 loopback 时如实跳过，由总管原生沙箱补跑）
# --------------------------------------------------------------------------- #
class HttpBugRoutesTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s5-http-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_url = f"sqlite:///{(self.root / 'http.db').as_posix()}"
        import os
        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"ASGI client unavailable: {exc}")
        self.app = None
        try:
            self.app = create_app(self.db_url)
            self.client = SyncASGIClient(self.app)
            boot = self.client.post("/api/v1/auth/bootstrap", json={"name": "Http Gov"})
            assert boot.status_code == 200, boot.text
            self.token = boot.json()["token"]
            self.headers = {"Authorization": f"Bearer {self.token}"}
            project = self.client.post(
                "/api/v1/projects", json={"name": "P", "description": ""},
                headers={**self.headers, "Idempotency-Key": "http-proj"})
            assert project.status_code == 200, project.text
            self.project_id = project.json()["id"]
        except OSError as exc:  # pragma: no cover - sandbox loopback denial
            if self.app is not None:
                try:
                    self.app.state.database.dispose()
                except Exception:
                    pass
            self._tmp.cleanup()
            self.skipTest(f"socket unavailable: {exc}")

    def tearDown(self) -> None:
        try:
            self.app.state.database.dispose()
        finally:
            self._tmp.cleanup()

    def test_bug_center_and_detail_routes(self) -> None:
        try:
            center = self.client.get(
                f"/api/v1/projects/{self.project_id}/bug-center", headers=self.headers)
        except OSError as exc:  # pragma: no cover - sandbox loopback denial
            self.skipTest(f"socket unavailable: {exc}")
        self.assertEqual(center.status_code, 200, center.text)
        self.assertIn("items", center.json())
        bad = self.client.get(
            f"/api/v1/projects/{self.project_id}/bug-center?limit=0", headers=self.headers)
        self.assertEqual(bad.status_code, 422, bad.text)
        detail = self.client.get("/api/v1/bug-cases/NOPE/detail", headers=self.headers)
        self.assertEqual(detail.status_code, 404, detail.text)

    def test_r5_deeplink_antiprobe_routes(self) -> None:
        """R5 HTTP 层：受限测试员对 8 个深链接「缺失 id」与「存在但未授权 id」均 404，
        错误码/文案一致且响应不泄露未授权对象标题/id。"""
        try:
            act = self.client.post(
                "/api/v1/actors", json={"name": "R5 Tester", "actor_type": "tester"},
                headers=self.headers)
        except OSError as exc:  # pragma: no cover - sandbox loopback denial
            self.skipTest(f"socket unavailable: {exc}")
        self.assertEqual(act.status_code, 200, act.text)
        tester = act.json()
        tester_id = tester["actor"]["id"]
        token = tester["token"]
        mem = self.client.post(
            f"/api/v1/projects/{self.project_id}/members",
            json={"actor_id": tester_id, "project_role": "tester"},
            headers={**self.headers, "Idempotency-Key": "r5-mem"})
        self.assertEqual(mem.status_code, 200, mem.text)
        th = {"Authorization": f"Bearer {token}"}

        pj = self.project_id
        case_title = "绝密缺陷标题"
        symptom = "绝密复现症状"
        dbp = self.root / "http.db"
        _exec(dbp,
              "INSERT INTO bug_cases (id, project_id, fingerprint_sha256, module_key, dedup_key, "
              "title, status, report_count, fix_round, retest_fail_count, current_fix_task_id, "
              "reopened_from_case_id, closed_at, created_at, updated_at, version) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("CASE-OTHER", pj, "a" * 64, "services-api", "", case_title, "open", 1, 0, 0,
               None, None, None, _TS, _TS, 1))
        _exec(dbp,
              "INSERT INTO bug_reports (id, project_id, task_id, module_key, symptom, "
              "error_signature, dedup_key, target_env, fingerprint_sha256, case_id, "
              "reporter_actor_id, idempotency_key, created_at) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("RPT-OTHER", pj, None, "services-api", symptom, "", "", "staging", "a" * 64,
               "CASE-OTHER", "SEED-DEV", "r5-idem-rpt", _TS))
        _exec(dbp,
              "INSERT INTO git_deliveries (id, project_id, task_id, revision_id, revision_no, "
              "attempt_id, base_sha, head_sha, branch_name, worktree_ref, changed_files_json, "
              "diff_summary, pr_number, pr_url, submitted_by, delivery_sha256, "
              "idempotency_key, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("DELIV-OTHER", pj, "TASK-NOPE", "REV-X", 1, "ATT-X", "a" * 40, "b" * 40,
               "feat/x", "wt", "[]", "diff", 7, "pr-url", "SEED-DEV", "d" * 64,
               "r5-idem-deliv", _TS))
        _exec(dbp,
              "INSERT INTO memory_artifacts (artifact_id, project_id, task_id, session_id, "
              "event_id, artifact_kind, storage_mode, storage_ref, storage_sha256, raw_preserved, "
              "byte_size, token_estimate, measurement_kind, visibility_scope, retention_class, "
              "ttl_at, credential_scan, idempotency_key, created_by, created_at, version) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              ("ART-OTHER", pj, None, None, None, "raw", "inline", "inline:log", "a" * 64, 1,
               128, None, "unknown", "restricted_test", "task", None, "clean", "r5-idem-art",
               "SEED-DEV", _TS, 1))

        def probe(missing_url, unauth_url, markers):
            r_missing = self.client.get(missing_url, headers=th)
            r_unauth = self.client.get(unauth_url, headers=th)
            self.assertEqual(r_missing.status_code, 404, r_missing.text)
            self.assertEqual(r_unauth.status_code, 404, r_unauth.text)
            e_missing = r_missing.json()["error"]
            e_unauth = r_unauth.json()["error"]
            self.assertEqual(e_missing["code"], e_unauth["code"], missing_url)
            self.assertEqual(e_missing["message"], e_unauth["message"], missing_url)
            for mark in markers:
                self.assertNotIn(mark, r_unauth.text, f"{unauth_url} 泄露 {mark}")
                self.assertNotIn(mark, r_missing.text, f"{missing_url} 泄露 {mark}")

        probe("/api/v1/bug-cases/CASE-NOPE/detail",
              "/api/v1/bug-cases/CASE-OTHER/detail", ["CASE-OTHER", case_title])
        probe("/api/v1/bug-cases/CASE-NOPE", "/api/v1/bug-cases/CASE-OTHER",
              ["CASE-OTHER", case_title])
        probe("/api/v1/bug-reports/RPT-NOPE", "/api/v1/bug-reports/RPT-OTHER",
              ["RPT-OTHER", symptom])
        probe("/api/v1/bug-cases/CASE-NOPE/fix-tasks",
              "/api/v1/bug-cases/CASE-OTHER/fix-tasks", ["CASE-OTHER", case_title])
        probe("/api/v1/bug-cases/CASE-NOPE/target-releases",
              "/api/v1/bug-cases/CASE-OTHER/target-releases", ["CASE-OTHER"])
        probe("/api/v1/bug-cases/CASE-NOPE/retests",
              "/api/v1/bug-cases/CASE-OTHER/retests", ["CASE-OTHER"])
        probe("/api/v1/memory/artifacts/ART-NOPE", "/api/v1/memory/artifacts/ART-OTHER",
              ["ART-OTHER"])
        probe("/api/v1/git-deliveries/DELIV-NOPE", "/api/v1/git-deliveries/DELIV-OTHER",
              ["DELIV-OTHER"])


# --------------------------------------------------------------------------- #
# R6 收口：5 个写入口对受限测试员「缺失 id」与「存在但未授权 id」统一 404/403，
# 杜绝通过状态码/错误码/文案差异探测已结案/未授权 case 的存在性与标题。
# P0-1: reopen_case；P1-1: submit_retest / close_case / bind_bug_target_release /
# dispatch_fix_task（含 actor_type=AGENT + project_role=tester 的项目级受限测试员）。
# --------------------------------------------------------------------------- #
class R6WriteAntiProbeTest(_Base):
    maxDiff = None

    def _audit_count(self, action: str = "auth.forbidden") -> int:
        return _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action=?", (action,))

    def _last_forbidden(self):
        import sqlite3

        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(
                "SELECT actor_id, object_id, project_id, payload_json FROM audit_events "
                "WHERE action='auth.forbidden' ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            conn.close()

    def _case_state(self, cid: str):
        import sqlite3

        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(
                "SELECT status, version FROM bug_cases WHERE id=?", (cid,)).fetchone()
        finally:
            conn.close()

    def _seed_write_probe_world(self) -> None:
        # 未授权已结案 case（reporter=DEV，无 TEST 复测/目标版本）——带特征标题
        self._case("CASE-HIDDEN", status="closed", title="绝密隐藏缺陷",
                   version=1, closed_at=_TS, report_count=1)
        self._report("RPT-HIDDEN", "CASE-HIDDEN", "AGT-DEV")
        # 未授权但业务态为 open 的 case（供 submit/close/dispatch 用）
        self._case("CASE-OPEN-HIDDEN", status="open", title="绝密开放缺陷", version=1)
        self._report("RPT-OPEN-HIDDEN", "CASE-OPEN-HIDDEN", "AGT-DEV")
        # 未授权 fixing case（供 bind 用）
        self._case("CASE-FIX-HIDDEN", status="fixing", current_fix_task_id="FIX-HIDDEN",
                   title="绝密修复缺陷", version=1, fix_round=1)
        self._report("RPT-FIX-HIDDEN", "CASE-FIX-HIDDEN", "AGT-DEV")

    def _seed_agent_tester(self) -> None:
        self._execscript(f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES ('AGT-ATEST','ATest','agent','agent_service','active','agent_service',
                    NULL,'{_TS}','{_TS}',1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES ('PRJ-A','AGT-ATEST','tester','AGT-GOV','{_TS}');
        """)

    def _assert_pair_equal(self, label, missing_exc, unauth_exc, *,
                           exp_status, exp_code, exp_msg, markers) -> None:
        # 缺失侧与未授权侧：status_code / 错误码 / 文案必须完全一致（不可探测存在性）
        for side, exc in (("missing", missing_exc), ("unauth", unauth_exc)):
            self.assertEqual(exc.status_code, exp_status, f"{label}/{side}: status_code")
            self.assertEqual(exc.code, exp_code, f"{label}/{side}: code")
            self.assertEqual(exc.message, exp_msg, f"{label}/{side}: message")
            for marker in markers:
                self.assertNotIn(marker, str(exc), f"{label}/{side}: 泄露 {marker}")

    # ---------------- P0-1: reopen ----------------
    def test_r6_reopen_restricted_hidden_and_missing_identical_404(self) -> None:
        self._seed_write_probe_world()
        before = self._audit_count()
        with self.assertRaises(DomainError) as missing:
            self.service.reopen_bug_case(
                self.tester, "CASE-NOPE",
                payload={"expected_version": 1, "reason": "探测"},
                idempotency_key="r6-reopen-nope")
        after_missing = self._audit_count()
        self.assertEqual(after_missing, before, "缺失路径不得落 auth.forbidden 审计")

        with self.assertRaises(DomainError) as unauth:
            self.service.reopen_bug_case(
                self.tester, "CASE-HIDDEN",
                payload={"expected_version": 1, "reason": "越权重开"},
                idempotency_key="r6-reopen-hidden")
        after_unauth = self._audit_count()
        self._assert_pair_equal(
            "reopen", missing.exception, unauth.exception,
            exp_status=404, exp_code="not_found", exp_msg="bug case not found",
            markers=["CASE-HIDDEN", "绝密隐藏缺陷"])
        # 未授权侧恰落一条锁外 auth.forbidden
        self.assertEqual(after_unauth, after_missing + 1,
                         "未授权 reopen 应恰落一条 auth.forbidden 审计")
        row = self._last_forbidden()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], self.tester.actor_id)
        self.assertEqual(row[1], self.tester.actor_id)   # object_id == actor.actor_id
        self.assertIsNone(row[2])                         # project_id is None
        payload = json.loads(row[3])
        self.assertEqual(payload.get("attempted_action"), "bug.reopen")
        self.assertEqual(payload.get("reason"), "restricted tester scope")
        # DB 未被修改：status 仍 closed、version 未变、无 bug.case.reopened 审计
        self.assertEqual(self._case_state("CASE-HIDDEN"), ("closed", 1))
        self.assertEqual(self._audit_count("bug.case.reopened"), 0)

    def test_r6_reopen_restricted_non_member_case_identical_404_no_audit(self) -> None:
        # 跨项目 case（AGT-TEST 非 PRJ-B 成员）→ 受限测试员仍统一 404，且非成员路径不落审计
        self._case("CASE-XPROJ", project="PRJ-B", status="closed",
                   title="跨项目绝密缺陷", version=1, closed_at=_TS)
        self._report("RPT-XPROJ", "CASE-XPROJ", "AGT-OUT", project="PRJ-B")
        before = self._audit_count()
        with self.assertRaises(DomainError) as missing:
            self.service.reopen_bug_case(
                self.tester, "CASE-NOPE",
                payload={"expected_version": 1, "reason": "探测"},
                idempotency_key="r6-reopen-xnope")
        with self.assertRaises(DomainError) as nonmember:
            self.service.reopen_bug_case(
                self.tester, "CASE-XPROJ",
                payload={"expected_version": 1, "reason": "越权重开"},
                idempotency_key="r6-reopen-xproj")
        after = self._audit_count()
        self._assert_pair_equal(
            "reopen_nonmember", missing.exception, nonmember.exception,
            exp_status=404, exp_code="not_found", exp_msg="bug case not found",
            markers=["CASE-XPROJ", "跨项目绝密缺陷"])
        self.assertEqual(after, before, "非成员路径不得落 auth.forbidden 审计")
        self.assertEqual(self._case_state("CASE-XPROJ"), ("closed", 1))

    # ---------------- P1-1: submit_retest ----------------
    def test_r6_submit_retest_restricted_hidden_and_missing_identical_404(self) -> None:
        self._seed_write_probe_world()
        retests_before = _count(self.db_path, "SELECT COUNT(*) FROM bug_retest_records")
        case_before = self._case_state("CASE-OPEN-HIDDEN")
        before = self._audit_count()
        payload = {
            "fix_task_id": "FIX-X", "verified_head_sha": "c" * 40,
            "target_env": "staging", "verdict": "passed",
            "evidence_ref": "evidence://x", "evidence_sha256": "e" * 64,
        }
        with self.assertRaises(DomainError) as missing:
            self.service.submit_bug_retest(
                self.tester, "CASE-NOPE", payload=payload,
                idempotency_key="r6-retest-nope")
        after_missing = self._audit_count()
        self.assertEqual(after_missing, before, "缺失路径不得落 auth.forbidden 审计")

        with self.assertRaises(DomainError) as unauth:
            self.service.submit_bug_retest(
                self.tester, "CASE-OPEN-HIDDEN", payload=payload,
                idempotency_key="r6-retest-hidden")
        after_unauth = self._audit_count()
        self._assert_pair_equal(
            "submit_retest", missing.exception, unauth.exception,
            exp_status=404, exp_code="not_found", exp_msg="bug case not found",
            markers=["CASE-OPEN-HIDDEN", "绝密开放缺陷"])
        self.assertEqual(after_unauth, after_missing + 1)
        row = self._last_forbidden()
        self.assertIsNotNone(row)
        self.assertEqual(json.loads(row[3]).get("attempted_action"), "bug.retest.create")
        self.assertIsNone(row[2])
        # 零写：无新增复测记录、case 状态/版本未变
        self.assertEqual(
            _count(self.db_path, "SELECT COUNT(*) FROM bug_retest_records"), retests_before)
        self.assertEqual(self._case_state("CASE-OPEN-HIDDEN"), case_before)

    # ---------------- P1-1: close ----------------
    def test_r6_close_case_restricted_hidden_and_missing_identical_404(self) -> None:
        self._seed_write_probe_world()
        case_before = self._case_state("CASE-OPEN-HIDDEN")
        before = self._audit_count()
        payload = {"expected_version": 1, "fix_task_id": "FIX-X",
                   "retest_id": "RT-X", "target_env": "staging"}
        with self.assertRaises(DomainError) as missing:
            self.service.close_bug_case(
                self.tester, "CASE-NOPE", payload=payload,
                idempotency_key="r6-close-nope")
        after_missing = self._audit_count()
        self.assertEqual(after_missing, before, "缺失路径不得落 auth.forbidden 审计")

        with self.assertRaises(DomainError) as unauth:
            self.service.close_bug_case(
                self.tester, "CASE-OPEN-HIDDEN", payload=payload,
                idempotency_key="r6-close-hidden")
        after_unauth = self._audit_count()
        self._assert_pair_equal(
            "close_case", missing.exception, unauth.exception,
            exp_status=404, exp_code="not_found", exp_msg="bug case not found",
            markers=["CASE-OPEN-HIDDEN", "绝密开放缺陷"])
        self.assertEqual(after_unauth, after_missing + 1)
        self.assertEqual(json.loads(self._last_forbidden()[3]).get("attempted_action"), "bug.close")
        # 零写：case 未变更、无 bug.case.closed 审计
        self.assertEqual(self._case_state("CASE-OPEN-HIDDEN"), case_before)
        self.assertEqual(self._audit_count("bug.case.closed"), 0)

    # ---------------- P1-1: bind target release ----------------
    def test_r6_bind_target_release_restricted_hidden_and_missing_identical_404(self) -> None:
        self._seed_write_probe_world()
        bind_before = _count(self.db_path, "SELECT COUNT(*) FROM bug_target_releases")
        case_before = self._case_state("CASE-FIX-HIDDEN")
        before = self._audit_count()
        payload = {"expected_version": 1, "fix_task_id": "FIX-HIDDEN",
                   "delivery_id": "DELIV-X", "version_tag": "v1",
                   "target_env": "staging", "verified_head_sha": "c" * 40}
        with self.assertRaises(DomainError) as missing:
            self.service.bind_bug_target_release(
                self.tester, "CASE-NOPE", payload=payload,
                idempotency_key="r6-bind-nope")
        after_missing = self._audit_count()
        self.assertEqual(after_missing, before, "缺失路径不得落 auth.forbidden 审计")

        with self.assertRaises(DomainError) as unauth:
            self.service.bind_bug_target_release(
                self.tester, "CASE-FIX-HIDDEN", payload=payload,
                idempotency_key="r6-bind-hidden")
        after_unauth = self._audit_count()
        self._assert_pair_equal(
            "bind_target_release", missing.exception, unauth.exception,
            exp_status=404, exp_code="not_found", exp_msg="bug case not found",
            markers=["CASE-FIX-HIDDEN", "绝密修复缺陷"])
        self.assertEqual(after_unauth, after_missing + 1)
        self.assertEqual(
            json.loads(self._last_forbidden()[3]).get("attempted_action"), "bug.target.bind")
        # 零写：无新增目标版本绑定、case 未变更
        self.assertEqual(
            _count(self.db_path, "SELECT COUNT(*) FROM bug_target_releases"), bind_before)
        self.assertEqual(self._case_state("CASE-FIX-HIDDEN"), case_before)

    # ---------------- P1-1: dispatch —— TESTER 全局角色 → 403 ----------------
    def test_r6_dispatch_tester_role_forbidden_identical_403(self) -> None:
        self._seed_write_probe_world()
        tasks_before = _count(self.db_path, "SELECT COUNT(*) FROM tasks")
        payload = {"expected_version": 1, "priority": "P2", "difficulty": "D2"}
        with self.assertRaises(DomainError) as missing:
            self.service.dispatch_fix_task(
                self.tester, "CASE-NOPE", payload=payload,
                idempotency_key="r6-dispatch-nope")
        with self.assertRaises(DomainError) as unauth:
            self.service.dispatch_fix_task(
                self.tester, "CASE-OPEN-HIDDEN", payload=payload,
                idempotency_key="r6-dispatch-other")
        self._assert_pair_equal(
            "dispatch_tester", missing.exception, unauth.exception,
            exp_status=403, exp_code="forbidden",
            exp_msg="actor is not permitted for this operation",
            markers=["CASE-OPEN-HIDDEN", "绝密开放缺陷"])
        # 零写：无新增 fix task（tasks 数不变）
        self.assertEqual(_count(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)

    # ---------------- P1-1: dispatch —— AGENT + project_role=tester → 404 ----------------
    def test_r6_dispatch_agent_project_tester_identical_404(self) -> None:
        self._seed_write_probe_world()
        self._seed_agent_tester()
        agent_tester = ActorContext("AGT-ATEST", AGENT, "ATest")
        tasks_before = _count(self.db_path, "SELECT COUNT(*) FROM tasks")
        payload = {"expected_version": 1, "priority": "P2", "difficulty": "D2"}
        before = self._audit_count()
        with self.assertRaises(DomainError) as missing:
            self.service.dispatch_fix_task(
                agent_tester, "CASE-NOPE", payload=payload,
                idempotency_key="r6-ad-tester-nope")
        after_missing = self._audit_count()
        with self.assertRaises(DomainError) as unauth:
            self.service.dispatch_fix_task(
                agent_tester, "CASE-OPEN-HIDDEN", payload=payload,
                idempotency_key="r6-ad-tester-other")
        after_unauth = self._audit_count()
        self._assert_pair_equal(
            "dispatch_agent_tester", missing.exception, unauth.exception,
            exp_status=404, exp_code="not_found", exp_msg="bug case not found",
            markers=["CASE-OPEN-HIDDEN", "绝密开放缺陷"])
        # 未授权侧锁外审计；缺失侧无审计
        self.assertEqual(after_missing, before)
        self.assertEqual(after_unauth, after_missing + 1)
        # 零写：无新增 fix task
        self.assertEqual(_count(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)

    # ---------------- 正向回归：授权集合内可正常重开 ----------------
    def test_r6_positive_restricted_authorized_reopen_still_works(self) -> None:
        # 授权 case：reporter=TEST → 落在受限测试员授权集合内；已结案 → 可正常重开
        self._case("CASE-AUTH-OK", status="closed", title="授权缺陷",
                   version=2, closed_at=_TS)
        self._report("RPT-AUTH-OK", "CASE-AUTH-OK", "AGT-TEST")
        reopened = self.service.reopen_bug_case(
            self.tester, "CASE-AUTH-OK",
            payload={"expected_version": 2, "reason": "目标版本再次复现"},
            idempotency_key="r6-reopen-ok")
        self.assertEqual(reopened["case"]["status"], "reopened")
        self.assertIsNone(reopened["case"]["closed_at"])
        self.assertEqual(self._case_state("CASE-AUTH-OK"), ("reopened", 3))
        self.assertEqual(self._audit_count("bug.case.reopened"), 1)


# --------------------------------------------------------------------------- #
# R7 收口：非受限调用者写入口存在性探测（P1-1）
# --------------------------------------------------------------------------- #
class R7NonRestrictedWriteAntiProbeTest(_Base):
    """R7 收口：非受限调用者写入口对「缺失 id」与「存在 case」返回完全一致错误。

    - 非成员开发者（仅属 PRJ-B）调 5 个写入口：两侧统一 403 forbidden；
    - 项目成员开发者调 reopen/submit_retest/close：两侧统一 403 forbidden
      （消除「缺失 404 vs 存在 403」差异）；
    - 非成员 AGENT：dispatch 两侧统一 404 not_found/bug case not found
      （不再回退 object not found），reopen/submit_retest/close 两侧统一 403。
    响应不含 case_id/标题；403 侧锁外落 auth.forbidden。
    """

    maxDiff = None

    def _forbidden_count(self) -> int:
        return _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")

    def _tasks_count(self) -> int:
        return _count(self.db_path, "SELECT COUNT(*) FROM tasks")

    def _seed_nonmember_agent(self) -> None:
        self._execscript(f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES ('AGT-NM-AGT','NmAg','agent','agent_service','active','agent_service',
                    NULL,'{_TS}','{_TS}',1);
        """)

    def _assert_forbidden_pair(self, label, call_missing, call_existing, markers) -> None:
        # 缺失侧与存在侧：均为 403 forbidden，且各自恰落一条锁外 auth.forbidden。
        before = self._forbidden_count()
        with self.assertRaises(DomainError) as missing:
            call_missing()
        after_missing = self._forbidden_count()
        self.assertEqual(after_missing, before + 1,
                         f"{label}: 缺失侧应锁外落恰一条 auth.forbidden")
        with self.assertRaises(DomainError) as existing:
            call_existing()
        after_existing = self._forbidden_count()
        self.assertEqual(after_existing, after_missing + 1,
                         f"{label}: 存在侧应锁外落恰一条 auth.forbidden")
        for side, exc in (("missing", missing.exception), ("existing", existing.exception)):
            self.assertEqual(exc.status_code, 403, f"{label}/{side}: status_code")
            self.assertEqual(exc.code, "forbidden", f"{label}/{side}: code")
            self.assertEqual(exc.message, "actor is not permitted for this operation",
                             f"{label}/{side}: message")
            for marker in markers:
                self.assertNotIn(marker, str(exc), f"{label}/{side}: 泄露 {marker}")

    def _assert_notfound_no_write_pair(self, label, call_missing, call_existing, markers) -> None:
        # 缺失侧与存在侧：均为 404 not_found / bug case not found，且零新增 fix task。
        tasks_before = self._tasks_count()
        with self.assertRaises(DomainError) as missing:
            call_missing()
        with self.assertRaises(DomainError) as existing:
            call_existing()
        for side, exc in (("missing", missing.exception), ("existing", existing.exception)):
            self.assertEqual(exc.status_code, 404, f"{label}/{side}: status_code")
            self.assertEqual(exc.code, "not_found", f"{label}/{side}: code")
            self.assertEqual(exc.message, "bug case not found", f"{label}/{side}: message")
            for marker in markers:
                self.assertNotIn(marker, str(exc), f"{label}/{side}: 泄露 {marker}")
        self.assertEqual(self._tasks_count(), tasks_before,
                         f"{label}: 404 两侧均不得新增 fix task")

    def _reopen(self, actor, case_id, key):
        return self.service.reopen_bug_case(
            actor, case_id, payload={"expected_version": 1, "reason": "探测"},
            idempotency_key=key)

    def _retest(self, actor, case_id, key):
        return self.service.submit_bug_retest(
            actor, case_id,
            payload={"fix_task_id": "FIX-X", "verified_head_sha": "c" * 40,
                     "target_env": "staging", "verdict": "passed",
                     "evidence_ref": "evidence://x", "evidence_sha256": "e" * 64},
            idempotency_key=key)

    def _close(self, actor, case_id, key):
        return self.service.close_bug_case(
            actor, case_id,
            payload={"expected_version": 1, "fix_task_id": "FIX-X",
                     "retest_id": "RT-X", "target_env": "staging"},
            idempotency_key=key)

    def _bind(self, actor, case_id, key):
        return self.service.bind_bug_target_release(
            actor, case_id,
            payload={"expected_version": 1, "fix_task_id": "FIX-HIDDEN",
                     "delivery_id": "DELIV-X", "version_tag": "v1",
                     "target_env": "staging", "verified_head_sha": "c" * 40},
            idempotency_key=key)

    def _dispatch(self, actor, case_id, key):
        return self.service.dispatch_fix_task(
            actor, case_id,
            payload={"expected_version": 1, "priority": "P2", "difficulty": "D2"},
            idempotency_key=key)

    def test_r7_nonmember_developer_five_entries_identical_403(self) -> None:
        R6WriteAntiProbeTest._seed_write_probe_world(self)
        dev = self.outsider  # AGT-OUT：developer，仅属 PRJ-B（非 PRJ-A 成员）
        markers = ["CASE-HIDDEN", "绝密隐藏缺陷"]
        self._assert_forbidden_pair(
            "reopen", lambda: self._reopen(dev, "CASE-NOPE", "r7-nmdev-reopen-nope"),
            lambda: self._reopen(dev, "CASE-HIDDEN", "r7-nmdev-reopen-hidden"), markers)
        self._assert_forbidden_pair(
            "submit_retest", lambda: self._retest(dev, "CASE-NOPE", "r7-nmdev-retest-nope"),
            lambda: self._retest(dev, "CASE-HIDDEN", "r7-nmdev-retest-hidden"), markers)
        self._assert_forbidden_pair(
            "close_case", lambda: self._close(dev, "CASE-NOPE", "r7-nmdev-close-nope"),
            lambda: self._close(dev, "CASE-HIDDEN", "r7-nmdev-close-hidden"), markers)
        self._assert_forbidden_pair(
            "bind_target_release", lambda: self._bind(dev, "CASE-NOPE", "r7-nmdev-bind-nope"),
            lambda: self._bind(dev, "CASE-HIDDEN", "r7-nmdev-bind-hidden"), markers)
        self._assert_forbidden_pair(
            "dispatch", lambda: self._dispatch(dev, "CASE-NOPE", "r7-nmdev-dispatch-nope"),
            lambda: self._dispatch(dev, "CASE-HIDDEN", "r7-nmdev-dispatch-hidden"), markers)

    def test_r7_member_developer_reopen_retest_close_identical_403(self) -> None:
        R6WriteAntiProbeTest._seed_write_probe_world(self)
        dev = self.dev  # AGT-DEV：developer，属 PRJ-A 成员
        markers = ["CASE-HIDDEN", "绝密隐藏缺陷"]
        self._assert_forbidden_pair(
            "reopen", lambda: self._reopen(dev, "CASE-NOPE", "r7-mdev-reopen-nope"),
            lambda: self._reopen(dev, "CASE-HIDDEN", "r7-mdev-reopen-hidden"), markers)
        self._assert_forbidden_pair(
            "submit_retest", lambda: self._retest(dev, "CASE-NOPE", "r7-mdev-retest-nope"),
            lambda: self._retest(dev, "CASE-HIDDEN", "r7-mdev-retest-hidden"), markers)
        self._assert_forbidden_pair(
            "close_case", lambda: self._close(dev, "CASE-NOPE", "r7-mdev-close-nope"),
            lambda: self._close(dev, "CASE-HIDDEN", "r7-mdev-close-hidden"), markers)

    def test_r7_nonmember_agent_dispatch_identical_404_no_write(self) -> None:
        R6WriteAntiProbeTest._seed_write_probe_world(self)
        self._seed_nonmember_agent()
        ag = ActorContext("AGT-NM-AGT", AGENT, "NmAg")  # 非 PRJ-A 成员 AGENT
        markers = ["CASE-HIDDEN", "绝密隐藏缺陷"]
        self._assert_notfound_no_write_pair(
            "dispatch", lambda: self._dispatch(ag, "CASE-NOPE", "r7-nmag-dispatch-nope"),
            lambda: self._dispatch(ag, "CASE-HIDDEN", "r7-nmag-dispatch-hidden"), markers)

    def test_r7_nonmember_agent_reopen_retest_close_identical_403(self) -> None:
        R6WriteAntiProbeTest._seed_write_probe_world(self)
        self._seed_nonmember_agent()
        ag = ActorContext("AGT-NM-AGT", AGENT, "NmAg")
        markers = ["CASE-HIDDEN", "绝密隐藏缺陷"]
        self._assert_forbidden_pair(
            "reopen", lambda: self._reopen(ag, "CASE-NOPE", "r7-nmag-reopen-nope"),
            lambda: self._reopen(ag, "CASE-HIDDEN", "r7-nmag-reopen-hidden"), markers)
        self._assert_forbidden_pair(
            "submit_retest", lambda: self._retest(ag, "CASE-NOPE", "r7-nmag-retest-nope"),
            lambda: self._retest(ag, "CASE-HIDDEN", "r7-nmag-retest-hidden"), markers)
        self._assert_forbidden_pair(
            "close_case", lambda: self._close(ag, "CASE-NOPE", "r7-nmag-close-nope"),
            lambda: self._close(ag, "CASE-HIDDEN", "r7-nmag-close-hidden"), markers)


if __name__ == "__main__":
    unittest.main()
