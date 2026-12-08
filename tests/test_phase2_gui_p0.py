"""Phase 2 P2-S4 TDD 验收：GUI-P0 最小闭环与 ``DeliverySummary``。

覆盖 P2-GUI-POS-01..04 / NEG-01..03：
- POS-01 自然语言对话 → 同一确定性控制入口（``submit_intent``）与 Router 入队回执；
- POS-02 任务三档直白标签 + 六维状态 + 接手/转接；
- POS-03 ``DeliverySummary`` 权威投影字段、``diff_stat`` 与机器状态角标；
- POS-04 ``try_entry`` 仅来自真实部署记录，``unavailable_reason`` 互斥且必填；
- NEG-01 模型/备注自述「可用」不得覆盖权威门禁；
- NEG-02 越权高风险操作硬阻断 403；
- NEG-03 外部分支保护后移 Phase 6，绝不标 PASS；
- NEG-04 构建未验证/撤销、部署非活跃/已回滚、R3 审批缺失与 CI 非通过严格 fail-closed；
- NEG-05 WORKER 探测不存在资源时先 403，不泄露资源存在性；
- 静态契约：高风险操作显式确认与对话事件类型语义。

全部临时库使用 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.intent import submit_intent
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient

_TS = "2026-12-08T00:00:00+00:00"
_ROOT = Path(__file__).resolve().parents[1]
_MIGRATIONS = _ROOT / "migrations"
_WEB = _ROOT / "control_plane" / "web"

_BASE_SHA = "a" * 40
_HEAD_SHA = "b" * 40
_DENIED_HEAD = "e" * 40
_R3_HEAD = "3" * 40
_DELIVERY_SHA = "c" * 64
_CI_SHA = "d" * 64
_REVIEW_SHA = "f" * 64
_ARTIFACT_SHA = "1" * 64
_R3_DELIVERY_SHA = "4" * 64
_R3_CI_SHA = "5" * 64
_R3_REVIEW_SHA = "6" * 64
_R3_ARTIFACT_SHA = "7" * 64
_CONTENT_SHA = "0" * 64
_TS2 = "2026-12-08T00:01:00+00:00"
_TS3 = "2026-12-08T00:02:00+00:00"

_TOKENS = {
    "AGT-GOV": "gov-token",
    "AGT-DEV": "dev-token",
    "AGT-TEST": "test-token",
    "AGT-WRK": "wrk-token",
}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _execute(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _execute_ignoring_checks(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES
              ('AGT-GOV', 'Gov', 'human', 'supreme_governor', 'active', 'supreme_governor',
               '{_hash(_TOKENS["AGT-GOV"])}', '{_TS}', '{_TS}', 1),
              ('AGT-DEV', 'Dev', 'human', 'developer', 'active', 'developer',
               '{_hash(_TOKENS["AGT-DEV"])}', '{_TS}', '{_TS}', 1),
              ('AGT-TEST', 'Tes', 'human', 'tester', 'active', 'tester',
               '{_hash(_TOKENS["AGT-TEST"])}', '{_TS}', '{_TS}', 1),
              ('AGT-WRK', 'Wrk', 'agent', 'worker_service', 'active', 'worker_service',
               '{_hash(_TOKENS["AGT-WRK"])}', '{_TS}', '{_TS}', 1),
              ('AGT-AGENT', 'Age', 'agent', 'agent_service', 'active', 'agent_service',
               NULL, '{_TS}', '{_TS}', 1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A', 'A', '', 'active', '{_TS}', '{_TS}', 1),
              ('PRJ-B', 'B', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A', 'AGT-DEV', 'developer', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-TEST', 'tester', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-AGENT', 'agent_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-B', 'AGT-GOV', 'developer', 'AGT-GOV', '{_TS}');
            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json, owner_actor_id,
               registered_at, version)
            VALUES
              ('WRK-1', 'wrk', 'online', '[]', '{{}}', 'AGT-GOV', '{_TS}', 1);
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, lifecycle_status,
               execution_status, test_status, merge_status, build_status, release_status,
               acceptance_status, created_by, owner_actor_id, priority_band, target_merge_risk,
               target_release_risk, current_owner_id, owner_version, current_revision_id,
               current_revision_no, version, created_at, updated_at)
            VALUES
              ('TASK-READY', 'PRJ-A', 'ready', 'g', 'P2', 'D2', 'test_passed',
               'succeeded', 'passed', 'pending', 'not_applicable', 'not_applicable',
               'pending', 'AGT-DEV', 'AGT-DEV', 'normal', 'M1', 'R0', 'AGT-DEV', 1,
               'REV-READY', 1, 5, '{_TS}', '{_TS}'),
              ('TASK-NODELIVERY', 'PRJ-A', 'nod', 'g', 'P0', 'D1', 'ready',
               'pending', 'pending', 'not_applicable', 'not_applicable', 'not_applicable',
               'pending', 'AGT-DEV', 'AGT-DEV', 'urgent', 'M1', 'R0', 'AGT-DEV', 1,
               NULL, 0, 1, '{_TS}', '{_TS}'),
              ('TASK-DENIED', 'PRJ-A', 'denied', 'g', 'P3', 'D1', 'running',
               'running', 'testing', 'not_applicable', 'not_applicable', 'not_applicable',
               'pending', 'AGT-DEV', 'AGT-DEV', 'background', 'M1', 'R0', 'AGT-DEV', 1,
               'REV-DENIED', 1, 3, '{_TS}', '{_TS}'),
              ('TASK-ACT', 'PRJ-A', 'act', 'g', 'P1', 'D1', 'running',
               'running', 'pending', 'not_applicable', 'not_applicable', 'not_applicable',
               'pending', 'AGT-DEV', 'AGT-DEV', 'normal', 'M1', 'R0', 'AGT-DEV', 1,
               'REV-ACT', 1, 2, '{_TS}', '{_TS}'),
              ('TASK-B', 'PRJ-B', 'b', 'g', 'P2', 'D1', 'ready',
               'pending', 'pending', 'not_applicable', 'not_applicable', 'not_applicable',
               'pending', 'AGT-GOV', 'AGT-GOV', 'normal', 'M1', 'R0', 'AGT-GOV', 1,
               NULL, 0, 1, '{_TS}', '{_TS}'),
              ('TASK-R3', 'PRJ-A', 'r3', 'g', 'P2', 'D1', 'test_passed',
               'succeeded', 'passed', 'pending', 'not_applicable', 'not_applicable',
               'pending', 'AGT-DEV', 'AGT-DEV', 'normal', 'M1', 'R3', 'AGT-DEV', 1,
               'REV-R3', 1, 5, '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, constraints_json, acceptance_json,
               created_by, created_at, content_hash)
            VALUES
              ('REV-READY', 'TASK-READY', 1, 'ready', 'g', '[]', '["ok"]', 'AGT-DEV', '{_TS}', '{_CONTENT_SHA}'),
              ('REV-DENIED', 'TASK-DENIED', 1, 'denied', 'g', '[]', '["ok"]', 'AGT-DEV', '{_TS}', '{_CONTENT_SHA}'),
              ('REV-ACT', 'TASK-ACT', 1, 'act', 'g', '[]', '["ok"]', 'AGT-DEV', '{_TS}', '{_CONTENT_SHA}'),
              ('REV-R3', 'TASK-R3', 1, 'r3', 'g', '[]', '["ok"]', 'AGT-DEV', '{_TS}', '{_CONTENT_SHA}');
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, status, attempt_no,
               evidence_json, idempotency_key, created_at)
            VALUES
              ('ATT-READY', 'TASK-READY', 'REV-READY', 'WRK-1', 'AGT-AGENT', 'succeeded', 1,
               '{{}}', 'att-ready', '{_TS}'),
              ('ATT-ACT', 'TASK-ACT', 'REV-ACT', 'WRK-1', 'AGT-AGENT', 'running', 1,
               '{{}}', 'att-act', '{_TS}'),
              ('ATT-R3', 'TASK-R3', 'REV-R3', 'WRK-1', 'AGT-AGENT', 'succeeded', 1,
               '{{}}', 'att-r3', '{_TS}');
            INSERT INTO git_deliveries
              (id, project_id, task_id, revision_id, revision_no, attempt_id, base_sha,
               head_sha, branch_name, worktree_ref, changed_files_json, diff_summary,
               submitted_by, delivery_sha256, idempotency_key, created_at)
            VALUES
              ('DELIV-READY', 'PRJ-A', 'TASK-READY', 'REV-READY', 1, 'ATT-READY', '{_BASE_SHA}',
               '{_HEAD_SHA}', 'feat/ready', 'worktrees/ready', '["a.py", "b.py"]',
               '2 files changed, 10 insertions(+), 2 deletions(-)', 'AGT-AGENT',
               '{_DELIVERY_SHA}', 'deliv-ready', '{_TS}'),
              ('DELIV-DENIED', 'PRJ-A', 'TASK-DENIED', 'REV-DENIED', 1, 'ATT-ACT', '{_BASE_SHA}',
               '{_DENIED_HEAD}', 'feat/denied', 'worktrees/denied', '["c.py"]',
               '1 file changed, 1 insertion(+)', 'AGT-AGENT',
               '{_DELIVERY_SHA}', 'deliv-denied', '{_TS}'),
              ('DELIV-R3', 'PRJ-A', 'TASK-R3', 'REV-R3', 1, 'ATT-R3', '{_BASE_SHA}',
               '{_R3_HEAD}', 'feat/r3', 'worktrees/r3', '["r3.py"]',
               '1 file changed, 3 insertions(+)', 'AGT-AGENT',
               '{_R3_DELIVERY_SHA}', 'deliv-r3', '{_TS}');
            INSERT INTO acceptance_reviews
              (id, project_id, task_id, revision_id, revision_no, attempt_id, base_sha,
               head_sha, branch_name, reviewer_actor_id, developer_actor_id, verdict,
               commands_json, failure_reason, rework_round, max_rework_rounds,
               evidence_sha256, idempotency_key, created_at)
            VALUES
              ('REVIEW-READY', 'PRJ-A', 'TASK-READY', 'REV-READY', 1, 'ATT-READY',
               '{_BASE_SHA}', '{_HEAD_SHA}', 'feat/ready', 'AGT-TEST', 'AGT-AGENT',
               'passed', '[]', '', 0, 3, '{_REVIEW_SHA}', 'review-ready', '{_TS}'),
              ('REVIEW-DENIED', 'PRJ-A', 'TASK-DENIED', 'REV-DENIED', 1, 'ATT-ACT',
               '{_BASE_SHA}', '{_DENIED_HEAD}', 'feat/denied', 'AGT-TEST', 'AGT-AGENT',
               'failed', '[]', 'unit tests failed', 0, 3, '{_REVIEW_SHA}',
               'review-denied', '{_TS}'),
              ('REVIEW-R3', 'PRJ-A', 'TASK-R3', 'REV-R3', 1, 'ATT-R3',
               '{_BASE_SHA}', '{_R3_HEAD}', 'feat/r3', 'AGT-TEST', 'AGT-AGENT',
               'passed', '[]', '', 0, 3, '{_R3_REVIEW_SHA}',
               'review-r3', '{_TS}');
            INSERT INTO ci_check_results
              (id, project_id, task_id, delivery_id, head_sha, check_name, status,
               exit_code, evidence_sha256, run_ref, recorded_by, version, created_at)
            VALUES
              ('CI-READY', 'PRJ-A', 'TASK-READY', 'DELIV-READY', '{_HEAD_SHA}',
               'pytest', 'passed', 0, '{_CI_SHA}', 'run-ready', 'AGT-AGENT', 1, '{_TS}'),
              ('CI-DENIED', 'PRJ-A', 'TASK-DENIED', 'DELIV-DENIED', '{_DENIED_HEAD}',
               'pytest', 'failed', 1, '{_CI_SHA}', 'run-denied', 'AGT-AGENT', 1, '{_TS}'),
              ('CI-R3', 'PRJ-A', 'TASK-R3', 'DELIV-R3', '{_R3_HEAD}',
               'pytest', 'passed', 0, '{_R3_CI_SHA}', 'run-r3', 'AGT-AGENT', 1, '{_TS}');
            INSERT INTO release_builds
              (id, project_id, version_tag, git_commit_sha, artifact_uri, artifact_sha256,
               signature_ref, signature_status, platform_compat_json, status, created_by,
               created_at, updated_at, version)
            VALUES
              ('BUILD-READY', 'PRJ-A', 'v0.0.1', '{_HEAD_SHA}', 'https://example.com/artifact',
               '{_ARTIFACT_SHA}', 'sig-ready', 'verified', '{{}}', 'verified', 'AGT-AGENT',
               '{_TS}', '{_TS}', 1),
              ('BUILD-R3', 'PRJ-A', 'v0.0.3', '{_R3_HEAD}', 'https://example.com/artifact-r3',
               '{_R3_ARTIFACT_SHA}', 'sig-r3', 'verified', '{{}}', 'verified', 'AGT-AGENT',
               '{_TS}', '{_TS}', 1);
            INSERT INTO release_deployments
              (id, project_id, build_id, target_env, release_level, artifact_sha256,
               deployed_by, deployment_ref, idempotency_key, deployed_at)
            VALUES
              ('DEP-READY', 'PRJ-A', 'BUILD-READY', 'staging', 'R1', '{_ARTIFACT_SHA}',
               'AGT-AGENT', 'https://example.com/preview/ready', 'dep-ready', '{_TS}'),
              ('DEP-R3', 'PRJ-A', 'BUILD-R3', 'production', 'R3', '{_R3_ARTIFACT_SHA}',
               'AGT-AGENT', 'https://example.com/preview/r3', 'dep-r3', '{_TS}');
            INSERT INTO environment_active_releases
              (id, project_id, target_env, active_build_id, active_deployment_id,
               updated_at, version)
            VALUES
              ('EAR-READY', 'PRJ-A', 'staging', 'BUILD-READY', 'DEP-READY',
               '{_TS}', 1),
              ('EAR-R3', 'PRJ-A', 'production', 'BUILD-R3', 'DEP-R3',
               '{_TS}', 1);
            INSERT INTO task_events
              (event_id, task_id, event_type, actor_id, payload_json, idempotency_key, created_at)
            VALUES
              ('EVT-ACT-1', 'TASK-ACT', 'task.failed', 'AGT-AGENT',
               '{{"failure_reason": "tests failed", "next_step": "fix failing tests"}}',
               'evt-act-1', '{_TS}'),
              ('EVT-DENIED-1', 'TASK-DENIED', 'task.note', 'AGT-AGENT',
               '{{"self_claimed_available": true, "self_claim": "delivery is ready to try"}}',
               'evt-denied-1', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class GuiStaticContractTest(unittest.TestCase):
    """P2-GUI 静态资产契约：原界面增强、零 Node、安全 DOM。"""

    def test_static_gui_p0_hooks_present(self) -> None:
        html = (_WEB / "index.html").read_text(encoding="utf-8")
        script = (_WEB / "app.js").read_text(encoding="utf-8")
        styles = (_WEB / "styles.css").read_text(encoding="utf-8")

        for hook in (
            'id="chat-form"',
            'id="chat-log"',
            'id="chat-input"',
            'id="agent-activity"',
            'id="delivery-summary"',
            'id="detail-priority-band"',
            'id="risk-warning"',
            'id="ownership-actions"',
            'id="control-actions"',
        ):
            self.assertIn(hook, html, hook)

        for token in ("加急", "普通", "后台"):
            self.assertIn(token, script, token)
        self.assertIn("delivery-summary", script)
        self.assertIn("agent-activity", script)
        self.assertIn("router/messages", script)
        self.assertIn("/api/v1/intents", script)
        self.assertIn("fetch(", script)

        for token in ("--gold: #C4A052", "--graphite: #202428", "--porcelain: #F7F7F5", "8px"):
            self.assertIn(token, styles, token)
        self.assertIn("Imperial", html)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("mock", script.lower())

    def test_static_uses_only_safe_dom_api(self) -> None:
        script = (_WEB / "app.js").read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(unsafe, script)
        self.assertIn("textContent", script)

    def test_static_high_risk_confirmation_and_chat_event_type(self) -> None:
        script = (_WEB / "app.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(
            script.count("window.confirm("),
            2,
            "cancelTask 与 performTransition 均须显式影响范围确认",
        )
        self.assertIn("RISKY_TRANSITION_PROMPTS", script)
        self.assertIn('"control" : "chat"', script)
        self.assertIn("payload.task_id", script)


@unittest.skipUnless(_MIGRATIONS.is_dir(), "migrations directory missing")
class GuiProjectionTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-gui-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "gui.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.service = LedgerService(self.database)
        self.runtime = RouterRuntimeService(self.database)
        self.dev = ActorContext("AGT-DEV", "developer", "Dev")
        self.tester = ActorContext("AGT-TEST", "tester", "Tes")
        self.worker = ActorContext("AGT-WRK", "worker_service", "Wrk")
        self.governor = ActorContext("AGT-GOV", "supreme_governor", "Gov")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def test_pos_03_delivery_summary_projects_authoritative_fields(self) -> None:
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertEqual(summary["delivery_id"], "DELIV-READY")
        self.assertEqual(summary["source_revision"]["revision_no"], 1)
        self.assertEqual(summary["source_revision"]["head_sha"], _HEAD_SHA)
        self.assertEqual(summary["diff_stat"]["changed_files"], 2)
        self.assertEqual(len(summary["diff_stat"]["file_list"]), 2)
        self.assertIn("2", summary["machine_status_badge"])
        self.assertNotIn("\n", summary["machine_status_badge"])
        kinds = {item["kind"] for item in summary["evidence_refs"]}
        self.assertIn("delivery", kinds)
        self.assertIn("ci_check", kinds)
        self.assertIn("acceptance_review", kinds)
        hashes = {item["sha256"] for item in summary["evidence_refs"]}
        self.assertIn(_DELIVERY_SHA, hashes)
        self.assertIn(_CI_SHA, hashes)
        self.assertIn(_REVIEW_SHA, hashes)
        self.assertTrue(summary["plain_summary"])
        self.assertIn("2", summary["plain_summary"])

    def test_pos_04_try_entry_requires_authoritative_gate_and_is_exclusive(self) -> None:
        ready = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertTrue(ready["gate"]["allowed"], ready["gate"])
        self.assertIsNotNone(ready["try_entry"])
        self.assertIsNone(ready["unavailable_reason"])
        self.assertTrue(ready["available"])
        self.assertTrue(ready["try_entry"]["url"].startswith("https://"))
        self.assertEqual(ready["r3_approval_status"], "not_required")

        empty = self.service.get_task_delivery_summary(self.dev, "TASK-NODELIVERY")
        self.assertIsNone(empty["delivery_id"])
        self.assertIsNone(empty["try_entry"])
        self.assertTrue(empty["unavailable_reason"])
        self.assertFalse(empty["available"])
        self.assertEqual(empty["diff_stat"]["changed_files"], 0)

    def test_neg_01_self_claimed_available_cannot_override_denied_gate(self) -> None:
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-DENIED")
        self.assertFalse(summary["gate"]["allowed"], summary["gate"])
        self.assertIsNone(summary["try_entry"])
        self.assertTrue(summary["unavailable_reason"])
        self.assertFalse(summary["available"])
        events = self.service.list_task_events(self.dev, "TASK-DENIED")
        self.assertTrue(any(e["payload"].get("self_claimed_available") for e in events))

    def test_neg_03_external_branch_protection_deferred_not_pass(self) -> None:
        for task_id in ("TASK-READY", "TASK-NODELIVERY", "TASK-DENIED"):
            summary = self.service.get_task_delivery_summary(self.dev, task_id)
            self.assertEqual(
                summary["external_branch_protection_status"], "DEFERRED_TO_PHASE_6"
            )
            self.assertNotEqual(summary["external_branch_protection_status"], "PASS")
            self.assertTrue(summary["risk_plain_warning"], task_id)
            self.assertTrue(
                any("Phase 6" in line for line in summary["risk_plain_warning"]),
                summary["risk_plain_warning"],
            )

    def test_neg_04_revoked_or_unverified_build_blocks_try_entry(self) -> None:
        _execute(
            self.db_path,
            "UPDATE release_builds SET status = 'revoked' WHERE id = 'BUILD-READY'",
        )
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertIsNone(summary["try_entry"])
        self.assertEqual(
            summary["unavailable_reason"], "build_not_verified_or_revoked"
        )
        self.assertFalse(summary["available"])
        self.assertTrue(
            any(
                "build_not_verified_or_revoked" in line
                for line in summary["risk_plain_warning"]
            ),
            summary["risk_plain_warning"],
        )

        _execute(
            self.db_path,
            "UPDATE release_builds SET status = 'verified', "
            "signature_status = 'revoked' WHERE id = 'BUILD-READY'",
        )
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertIsNone(summary["try_entry"])
        self.assertEqual(
            summary["unavailable_reason"], "build_not_verified_or_revoked"
        )

    def test_neg_05_inactive_or_mismatched_deployment_blocks_try_entry(self) -> None:
        _execute(
            self.db_path,
            "INSERT INTO release_deployments "
            "(id, project_id, build_id, target_env, release_level, artifact_sha256, "
            " deployed_by, deployment_ref, idempotency_key, deployed_at) "
            "VALUES ('DEP-MISMATCH', 'PRJ-A', 'BUILD-READY', 'staging', 'R1', ?, "
            " 'AGT-AGENT', 'https://example.com/preview/mismatch', 'dep-mismatch', ?)",
            ("2" * 64, _TS2),
        )
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertIsNone(summary["try_entry"])
        self.assertEqual(
            summary["unavailable_reason"], "deployment_not_active_or_rolled_back"
        )
        self.assertFalse(summary["available"])

        _execute(
            self.db_path,
            "INSERT INTO release_deployments "
            "(id, project_id, build_id, target_env, release_level, artifact_sha256, "
            " deployed_by, deployment_ref, idempotency_key, deployed_at) "
            "VALUES ('DEP-ALT', 'PRJ-A', 'BUILD-READY', 'staging', 'R1', ?, "
            " 'AGT-AGENT', 'https://example.com/preview/alt', 'dep-alt', ?)",
            (_ARTIFACT_SHA, _TS3),
        )
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertIsNone(summary["try_entry"])
        self.assertEqual(
            summary["unavailable_reason"], "deployment_not_active_or_rolled_back"
        )
        self.assertTrue(
            any(
                "deployment_not_active_or_rolled_back" in line
                for line in summary["risk_plain_warning"]
            ),
            summary["risk_plain_warning"],
        )

    def test_neg_06_r3_approval_missing_blocks_try_entry(self) -> None:
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-R3")
        self.assertEqual(summary["r3_approval_status"], "missing")
        self.assertIsNone(summary["try_entry"])
        self.assertEqual(summary["unavailable_reason"], "r3_approval_missing")
        self.assertFalse(summary["available"])
        self.assertTrue(
            any("R3" in line for line in summary["risk_plain_warning"]),
            summary["risk_plain_warning"],
        )

        _execute(
            self.db_path,
            "INSERT INTO release_approvals "
            "(id, project_id, build_id, artifact_sha256, target_env, release_level, "
            " approved_by, approval_ref, created_at) "
            "VALUES ('APPR-R3', 'PRJ-A', 'BUILD-R3', ?, 'production', 'R3', "
            " 'AGT-GOV', 'appr-r3', ?)",
            (_R3_ARTIFACT_SHA, _TS),
        )
        approved = self.service.get_task_delivery_summary(self.dev, "TASK-R3")
        self.assertEqual(approved["r3_approval_status"], "approved")
        self.assertIsNotNone(approved["try_entry"])
        self.assertIsNone(approved["unavailable_reason"])

    def test_neg_07_ci_error_status_fails_closed(self) -> None:
        _execute_ignoring_checks(
            self.db_path,
            "UPDATE ci_check_results SET status = 'error', exit_code = 2 "
            "WHERE id = 'CI-READY'",
        )
        summary = self.service.get_task_delivery_summary(self.dev, "TASK-READY")
        self.assertFalse(summary["ci_checks"]["all_passed"])
        self.assertEqual(summary["ci_checks"]["passed"], 0)
        self.assertEqual(summary["ci_checks"]["total"], 1)
        self.assertIsNone(summary["try_entry"])

    def test_neg_08_worker_forbidden_before_existence_probe(self) -> None:
        with self.assertRaises(DomainError) as task_ctx:
            self.service.get_task_delivery_summary(self.worker, "TASK-MISSING")
        self.assertEqual(task_ctx.exception.status_code, 403)

        with self.assertRaises(DomainError) as project_ctx:
            self.service.list_project_agent_activity(self.worker, "PRJ-MISSING")
        self.assertEqual(project_ctx.exception.status_code, 403)

    def test_pos_02_priority_band_and_owner_metadata(self) -> None:
        detail = self.service.get_task(self.dev, "TASK-READY")
        self.assertEqual(detail["priority_band"], "normal")
        self.assertEqual(detail["owner_actor_id"], "AGT-DEV")
        self.assertEqual(detail["current_owner_id"], "AGT-DEV")
        self.assertIn(detail["priority_band"], {"urgent", "normal", "background"})
        urgent = self.service.get_task(self.dev, "TASK-NODELIVERY")
        self.assertEqual(urgent["priority_band"], "urgent")

    def test_pos_02_ownership_takeover_available_to_developer(self) -> None:
        detail = self.service.get_task(self.dev, "TASK-ACT")
        result = self.service.change_task_ownership(
            self.governor,
            "TASK-ACT",
            mode="takeover",
            expected_owner_version=detail["owner_version"],
            idempotency_key="takeover-1",
        )
        task = result.get("task") or result.get("ownership")
        self.assertEqual(task["current_owner_id"], "AGT-GOV")

    def test_pos_01_intent_and_router_replay_to_same_plane(self) -> None:
        status, body = submit_intent(
            self.service,
            self.dev,
            "PRJ-A",
            "创建任务：标题：「生成发布说明」；目标：「按提交生成说明」；验收：「包含版本号」",
            "intent-gui-1",
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(body["classification"], "command")
        self.assertEqual(body["status"], "created")
        created_id = body["task"]["id"]
        self.assertEqual(
            self.service.get_task(self.dev, created_id)["project_id"], "PRJ-A"
        )

        event = self.runtime.enqueue_router_event(
            self.dev,
            project_id="PRJ-A",
            conversation_ref="workbench:AGT-DEV",
            visibility_scope="personal_private",
            event_type="control",
            payload_ref="chat:1",
            payload_sha256="9" * 64,
            idempotency_key="router-gui-1",
            task_id=created_id,
        )
        self.assertTrue(event["event_id"].startswith("EVT-"))
        self.assertTrue(event["scope_key"].startswith("rk1/PRJ-A/"))
        self.assertEqual(event["event"]["task_id"], created_id)

    def test_neg_02_rbac_hard_block_for_worker_and_tester(self) -> None:
        with self.assertRaises(DomainError) as worker_ctx:
            self.service.get_task_delivery_summary(self.worker, "TASK-READY")
        self.assertEqual(worker_ctx.exception.status_code, 403)

        with self.assertRaises(DomainError) as worker_act_ctx:
            self.service.list_project_agent_activity(self.worker, "PRJ-A")
        self.assertEqual(worker_act_ctx.exception.status_code, 403)

        with self.assertRaises(DomainError) as tester_ctx:
            self.service.pause_task(
                self.tester,
                "TASK-READY",
                expected_version=5,
                reason="gui pause",
                idempotency_key="pause-1",
            )
        self.assertEqual(tester_ctx.exception.status_code, 403)

        with self.assertRaises(DomainError) as missing_ctx:
            self.service.get_task_delivery_summary(self.dev, "TASK-MISSING")
        self.assertEqual(missing_ctx.exception.status_code, 404)

        with self.assertRaises(DomainError) as cross_ctx:
            self.service.get_task_delivery_summary(self.dev, "TASK-B")
        self.assertEqual(cross_ctx.exception.status_code, 403)

    def test_pos_02_agent_activity_projects_authoritative_fields(self) -> None:
        activity = self.service.list_project_agent_activity(self.dev, "PRJ-A")
        self.assertEqual(activity["project_id"], "PRJ-A")
        self.assertTrue(activity["items"])
        by_task = {item["task_id"]: item for item in activity["items"]}
        failed = by_task["TASK-ACT"]
        self.assertEqual(failed["failure_reason"], "tests failed")
        self.assertEqual(failed["next_step"], "fix failing tests")
        self.assertEqual(failed["agent_actor_id"], "AGT-AGENT")
        self.assertTrue(failed["current_action"])
        self.assertTrue(failed["progress"])
        self.assertIn("engineering_details", failed)
        ready = by_task["TASK-READY"]
        self.assertTrue(ready["outcome"])
        self.assertIsNone(ready["failure_reason"])


@unittest.skipUnless(_MIGRATIONS.is_dir(), "migrations directory missing")
class GuiHttpTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-gui-http-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "gui-http.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        self.client = SyncASGIClient(self.app)

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _headers(self, token: str, key: str = "k-1") -> dict:
        return {"X-Actor-Token": token, "Idempotency-Key": key}

    def test_http_delivery_and_activity_routes_with_rbac(self) -> None:
        dev = self._headers(_TOKENS["AGT-DEV"])
        summary = self.client.get(
            "/api/v1/tasks/TASK-READY/delivery-summary", headers=dev
        )
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json()["delivery_id"], "DELIV-READY")

        activity = self.client.get(
            "/api/v1/projects/PRJ-A/agent-activity", headers=dev
        )
        self.assertEqual(activity.status_code, 200, activity.text)
        self.assertTrue(activity.json()["items"])

        worker = self._headers(_TOKENS["AGT-WRK"])
        denied = self.client.get(
            "/api/v1/tasks/TASK-READY/delivery-summary", headers=worker
        )
        self.assertEqual(denied.status_code, 403, denied.text)

        tester = self._headers(_TOKENS["AGT-TEST"])
        blocked = self.client.post(
            "/api/v1/tasks/TASK-READY/pause",
            json={"expected_version": 5, "reason": "gui pause"},
            headers=tester,
        )
        self.assertEqual(blocked.status_code, 403, blocked.text)

        missing = self.client.get(
            "/api/v1/tasks/TASK-MISSING/delivery-summary", headers=dev
        )
        self.assertEqual(missing.status_code, 404, missing.text)

        anonymous = self.client.get("/api/v1/tasks/TASK-READY/delivery-summary")
        self.assertEqual(anonymous.status_code, 401, anonymous.text)


if __name__ == "__main__":
    unittest.main()