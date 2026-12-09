"""P4-S1 严格 TDD：确定性 D1–D4 评估与 Profile×D 预算解析/配置写入。

覆盖 P4-BUDGET-POS-01/02、P4-BUDGET-NEG-01/03（含 AGENT 调大预算 403、
越界 422、旧评估 CAS 写回 409、同键同载 deduped / 异载 409、跨项目 404、
HTTP 路由）。全部临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane import models
from control_plane.api import create_app
from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient

_TS = "2026-12-09T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TOKENS = {
    "gov": "p4-gov-token",
    "dev": "p4-dev-token",
    "agt": "p4-agt-token",
    "wrk": "p4-wrk-token",
    "tst": "p4-tst-token",
}
_HASHES = {key: hashlib.sha256(value.encode()).hexdigest() for key, value in _TOKENS.items()}


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash,
               created_at, updated_at, version)
            VALUES
              ('AGT-GOV', 'Gov', 'human', 'supreme_governor', 'active',
               'supreme_governor', '{_HASHES['gov']}', '{_TS}', '{_TS}', 1),
              ('AGT-DEV', 'Dev', 'human', 'developer', 'active',
               'developer', '{_HASHES['dev']}', '{_TS}', '{_TS}', 1),
              ('AGT-AGT', 'Agt', 'agent', 'agent_service', 'active',
               'agent_service', '{_HASHES['agt']}', '{_TS}', '{_TS}', 1),
              ('AGT-WRK', 'Wrk', 'agent', 'worker_service', 'active',
               'worker_service', '{_HASHES['wrk']}', '{_TS}', '{_TS}', 1),
              ('AGT-TST', 'Tst', 'human', 'tester', 'active',
               'tester', '{_HASHES['tst']}', '{_TS}', '{_TS}', 1);
            INSERT INTO projects
              (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A', 'A', '', 'active', '{_TS}', '{_TS}', 1),
              ('PRJ-B', 'B', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A', 'AGT-DEV', 'developer', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-AGT', 'agent_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-TST', 'tester', 'AGT-GOV', '{_TS}');
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               current_revision_id, created_at, updated_at)
            VALUES
              ('TSK-A1', 'PRJ-A', 'A1', 'A1', 'normal', 'easy', 'REV-A1',
               '{_TS}', '{_TS}'),
              ('TSK-A2', 'PRJ-A', 'A2', 'A2', 'normal', 'easy', NULL,
               '{_TS}', '{_TS}'),
              ('TSK-A3', 'PRJ-A', 'A3', 'A3', 'normal', 'easy', NULL,
               '{_TS}', '{_TS}'),
              ('TSK-B1', 'PRJ-B', 'B1', 'B1', 'normal', 'easy', 'REV-B1',
               '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-A1', 'TSK-A1', 1, 'A1', 'A1', 'AGT-DEV', '{_TS}', 'a' * 64),
              ('REV-B1', 'TSK-B1', 1, 'B1', 'B1', 'AGT-DEV', '{_TS}', 'b' * 64);
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               created_by, created_at, updated_at)
            VALUES
              ('PRF-ROUTER', 'PRJ-A', 'router-1', 'Router', 'router',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-TESTER', 'PRJ-A', 'tester-1', 'Tester', 'tester',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-REVIEWER', 'PRJ-A', 'reviewer-1', 'Reviewer', 'reviewer',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-PLANNER', 'PRJ-A', 'planner-1', 'Planner', 'planner',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-CUSTOM', 'PRJ-A', 'custom-1', 'Custom', 'custom',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-B', 'PRJ-B', 'router-b', 'RouterB', 'router',
               'AGT-DEV', '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase4S1AssessmentBudgetTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p4-s1-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "s1.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.service = LedgerService(self.database)
        self.governor = ActorContext(
            actor_id="AGT-GOV", actor_type="supreme_governor", name="Gov")
        self.developer = ActorContext(
            actor_id="AGT-DEV", actor_type="developer", name="Dev")
        self.agent = ActorContext(
            actor_id="AGT-AGT", actor_type="agent_service", name="Agt")
        self.worker = ActorContext(
            actor_id="AGT-WRK", actor_type="worker_service", name="Wrk")
        self.tester = ActorContext(
            actor_id="AGT-TST", actor_type="tester", name="Tst")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    @staticmethod
    def _memory():
        from control_plane import memory

        return memory

    def _features(self, scope: int, dependency: int, clarity: int,
                  verification: int) -> dict:
        return {
            "scope": scope,
            "dependency": dependency,
            "clarity": clarity,
            "verification": verification,
        }

    def _assess(self, task_id: str, features: dict, key: str, *,
                revision_id: str | None = None, actor: ActorContext | None = None,
                evidence_complete: bool | None = None,
                expected_version: int | None = None):
        return self._memory().assess_task_context(
            self.service,
            actor or self.developer,
            task_id,
            revision_id=revision_id,
            features=features,
            policy_version="pv-local-1",
            idempotency_key=key,
            evidence_complete=evidence_complete,
            expected_version=expected_version,
        )

    # P4-BUDGET-POS-01
    def test_assessment_matrix_and_subtask_independence(self) -> None:
        d1 = self._assess("TSK-A1", self._features(0, 0, 0, 0), "asm-d1",
                          revision_id="REV-A1")
        d2 = self._assess("TSK-A2", self._features(1, 1, 1, 0), "asm-d2")
        d3 = self._assess("TSK-A3", self._features(2, 2, 1, 1), "asm-d3")
        d4 = self._assess("TSK-A3", self._features(3, 3, 3, 3), "asm-d4")
        self.assertEqual(d1["assessment"]["difficulty"], "D1")
        self.assertEqual(d2["assessment"]["difficulty"], "D2")
        self.assertEqual(d3["assessment"]["difficulty"], "D3")
        self.assertEqual(d4["assessment"]["difficulty"], "D4")
        self.assertEqual(d4["assessment"]["evidence_complete"], 1)
        ids = {d1["assessment"]["assessment_id"],
               d2["assessment"]["assessment_id"],
               d3["assessment"]["assessment_id"],
               d4["assessment"]["assessment_id"]}
        self.assertEqual(len(ids), 4)

    # P4-BUDGET-NEG-01
    def test_missing_features_conservative_d3(self) -> None:
        partial = self._assess(
            "TSK-A2", {"scope": 0, "dependency": 0}, "asm-missing")
        view = partial["assessment"]
        self.assertEqual(view["clarity_score"], 3)
        self.assertEqual(view["verification_score"], 3)
        self.assertEqual(view["evidence_complete"], 0)
        self.assertEqual(view["difficulty"], "D3")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT clarity_score FROM context_assessments"
                    f" WHERE assessment_id='{view['assessment_id']}'"),
            3)
        floor = self._assess(
            "TSK-A3", self._features(0, 0, 0, 0), "asm-floor",
            evidence_complete=False)
        self.assertEqual(floor["assessment"]["difficulty"], "D3")
        self.assertEqual(floor["assessment"]["evidence_complete"], 0)

    def test_idempotency_dedupe_and_conflict(self) -> None:
        first = self._assess("TSK-A1", self._features(1, 1, 1, 1), "asm-idem",
                             revision_id="REV-A1")
        replay = self._assess("TSK-A1", self._features(1, 1, 1, 1), "asm-idem",
                              revision_id="REV-A1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(
            first["assessment"]["assessment_id"],
            replay["assessment"]["assessment_id"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM context_assessments WHERE task_id='TSK-A1'"),
            1)
        with self.assertRaises(DomainError) as ctx:
            self._assess("TSK-A1", self._features(2, 2, 2, 2), "asm-idem",
                         revision_id="REV-A1")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_cross_project_and_missing_task_404(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self._assess("TSK-B1", self._features(0, 0, 0, 0), "asm-b",
                         revision_id="REV-B1")
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(DomainError) as missing:
            self._assess("TSK-NOPE", self._features(0, 0, 0, 0), "asm-nope")
        self.assertEqual(missing.exception.status_code, 404)

    # P4-BUDGET-POS-02（解析部分）
    def test_resolve_budget_default_matrix_and_configured(self) -> None:
        frontier = self._memory().resolve_context_budget(
            self.service, self.developer, "PRF-PLANNER", difficulty="D4")
        self.assertEqual(frontier["source"], "default_matrix")
        self.assertIsNone(frontier["config_id"])
        self.assertEqual(frontier["profile_tier"], "frontier")
        self.assertEqual(frontier["context_capacity_tokens"], 196608)
        self.assertEqual(frontier["output_reserve_tokens"], 24576)
        self.assertEqual(frontier["soft_compress_tokens"], 117964)
        self.assertEqual(frontier["hard_rotate_tokens"], 167116)

        economy = self._memory().resolve_context_budget(
            self.service, self.developer, "PRF-ROUTER", difficulty="D1")
        self.assertEqual(economy["profile_tier"], "economy")
        self.assertEqual(economy["context_capacity_tokens"], 32768)
        self.assertEqual(economy["output_reserve_tokens"], 4096)

        configured = self._memory().upsert_session_budget_config(
            self.service, self.developer, "PRF-TESTER",
            difficulty="D3", context_capacity_tokens=50000,
            output_reserve_tokens=6000, soft_compress_ratio=50,
            hard_rotate_ratio=80, policy_version="pv-c1",
            idempotency_key="cfg-1")
        config_id = configured["config"]["config_id"]
        resolved = self._memory().resolve_context_budget(
            self.service, self.developer, "PRF-TESTER",
            difficulty="D3", policy_version="pv-c1")
        self.assertEqual(resolved["source"], "configured")
        self.assertEqual(resolved["config_id"], config_id)
        self.assertEqual(resolved["context_capacity_tokens"], 50000)
        self.assertEqual(resolved["soft_compress_tokens"], 25000)
        self.assertEqual(resolved["hard_rotate_tokens"], 40000)
        latest = self._memory().resolve_context_budget(
            self.service, self.developer, "PRF-TESTER", difficulty="D3")
        self.assertEqual(latest["source"], "configured")
        self.assertEqual(latest["config_id"], config_id)
        with self.assertRaises(DomainError) as ctx:
            self._memory().resolve_context_budget(
                self.service, self.developer, "PRF-TESTER",
                difficulty="D3", policy_version="pv-unknown")
        self.assertEqual(ctx.exception.code, "context_budget_not_configured")
        self.assertEqual(ctx.exception.status_code, 422)

    # P4-BUDGET-NEG-03
    def test_budget_configure_permissions_and_bounds(self) -> None:
        for actor in (self.agent, self.worker, self.tester):
            with self.assertRaises(DomainError) as ctx:
                self._memory().upsert_session_budget_config(
                    self.service, actor, "PRF-PLANNER", difficulty="D4",
                    context_capacity_tokens=262144,
                    output_reserve_tokens=1024, soft_compress_ratio=60,
                    hard_rotate_ratio=85, policy_version="pv-raise",
                    idempotency_key=f"cfg-deny-{actor.actor_id}")
            self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_budget_configs"), 0)

        invalid_cases = (
            {"context_capacity_tokens": 512, "output_reserve_tokens": 100,
             "soft_compress_ratio": 60, "hard_rotate_ratio": 85},
            {"context_capacity_tokens": 65536, "output_reserve_tokens": 65536,
             "soft_compress_ratio": 60, "hard_rotate_ratio": 85},
            {"context_capacity_tokens": 65536, "output_reserve_tokens": 100,
             "soft_compress_ratio": 80, "hard_rotate_ratio": 70},
            {"context_capacity_tokens": 1024, "output_reserve_tokens": 100,
             "soft_compress_ratio": 10, "hard_rotate_ratio": 100},
        )
        for index, case in enumerate(invalid_cases):
            with self.assertRaises(DomainError) as ctx:
                self._memory().upsert_session_budget_config(
                    self.service, self.developer, "PRF-PLANNER",
                    difficulty="D4", policy_version="pv-bad",
                    idempotency_key=f"cfg-bad-{index}", **case)
            self.assertEqual(ctx.exception.code, "validation_error", case)
            self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_budget_configs"), 0)

        with self.assertRaises(DomainError) as cross:
            self._memory().upsert_session_budget_config(
                self.service, self.developer, "PRF-B", difficulty="D1",
                context_capacity_tokens=65536, output_reserve_tokens=8192,
                soft_compress_ratio=60, hard_rotate_ratio=85,
                policy_version="pv-b", idempotency_key="cfg-b")
        self.assertEqual(cross.exception.status_code, 404)

    def test_budget_upsert_deduped_and_conflict(self) -> None:
        first = self._memory().upsert_session_budget_config(
            self.service, self.developer, "PRF-TESTER",
            difficulty="D3", context_capacity_tokens=50000,
            output_reserve_tokens=6000, soft_compress_ratio=50,
            hard_rotate_ratio=80, policy_version="pv-dedup",
            idempotency_key="cfg-dedup")
        self.assertFalse(first["deduped"])
        replay = self._memory().upsert_session_budget_config(
            self.service, self.developer, "PRF-TESTER",
            difficulty="D3", context_capacity_tokens=50000,
            output_reserve_tokens=6000, soft_compress_ratio=50,
            hard_rotate_ratio=80, policy_version="pv-dedup",
            idempotency_key="cfg-dedup")
        self.assertTrue(replay["deduped"])
        self.assertEqual(
            first["config"]["config_id"], replay["config"]["config_id"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_budget_configs"), 1)
        with self.assertRaises(DomainError) as ctx:
            self._memory().upsert_session_budget_config(
                self.service, self.developer, "PRF-TESTER",
                difficulty="D3", context_capacity_tokens=51000,
                output_reserve_tokens=6000, soft_compress_ratio=50,
                hard_rotate_ratio=80, policy_version="pv-dedup",
                idempotency_key="cfg-dedup")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_features_and_form_validation(self) -> None:
        with self.assertRaises(DomainError) as unknown:
            self._assess(
                "TSK-A2", {**self._features(0, 0, 0, 0), "bogus": 1},
                "asm-unknown")
        self.assertEqual(unknown.exception.code, "validation_error")
        self.assertEqual(unknown.exception.status_code, 422)
        with self.assertRaises(DomainError) as bad_evidence:
            self._assess(
                "TSK-A2", self._features(0, 0, 0, 0), "asm-evidence",
                evidence_complete="yes")
        self.assertEqual(bad_evidence.exception.code, "validation_error")
        self.assertEqual(bad_evidence.exception.status_code, 422)
        with self.assertRaises(DomainError) as blank_rev:
            self._assess(
                "TSK-A2", self._features(0, 0, 0, 0), "asm-blank-rev",
                revision_id="   ")
        self.assertEqual(blank_rev.exception.code, "validation_error")
        self.assertEqual(blank_rev.exception.status_code, 422)

    def test_stale_assessment_cas_conflict(self) -> None:
        created = self._assess(
            "TSK-A1", self._features(1, 1, 1, 1), "asm-stale-1",
            revision_id="REV-A1")
        old_id = created["assessment"]["assessment_id"]
        replaced = self._assess(
            "TSK-A1", self._features(2, 2, 2, 2), "asm-stale-2",
            revision_id="REV-A1")
        new_id = replaced["assessment"]["assessment_id"]
        self.assertNotEqual(old_id, new_id)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT superseded_by FROM context_assessments"
                    f" WHERE assessment_id='{old_id}'"), new_id)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM context_assessments"
                    f" WHERE assessment_id='{old_id}'"), 2)

        with self.assertRaises(DomainError) as ctx:
            self._assess(
                "TSK-A1", self._features(2, 2, 2, 2), "asm-stale-3",
                revision_id="REV-A1", expected_version=2)
        self.assertEqual(ctx.exception.code, "context_assessment_stale")
        self.assertEqual(ctx.exception.status_code, 409)

        with self.assertRaises(DomainError) as missing:
            self._assess(
                "TSK-A2", self._features(0, 0, 0, 0), "asm-stale-none",
                expected_version=1)
        self.assertEqual(missing.exception.code, "context_assessment_stale")
        self.assertEqual(missing.exception.status_code, 409)

        memory = self._memory()
        with self.database.session() as session:
            with session.begin():
                old_row = session.get(models.ContextAssessment, old_id)
                self.assertIsNotNone(old_row)
                with self.assertRaises(DomainError) as cas:
                    memory._supersede_active_assessment(
                        session, old_row, new_id, expected_version=1)
                self.assertEqual(cas.exception.code, "context_assessment_stale")
                self.assertEqual(cas.exception.status_code, 409)

        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM context_assessments"
                    " WHERE task_id='TSK-A1'"), 2)

    def test_http_routes(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev_headers = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        try:
            created = client.post(
                "/api/v1/tasks/TSK-A1/context-assessment",
                json={"revision_id": "REV-A1", "scope": 3, "dependency": 3,
                      "clarity": 3, "verification": 3,
                      "evidence_complete": True, "policy_version": "pv-http"},
                headers={**dev_headers, "Idempotency-Key": "http-asm-1"},
            )
            self.assertEqual(created.status_code, 200, created.text)
            self.assertEqual(
                created.json()["assessment"]["difficulty"], "D4")
            missing_key = client.post(
                "/api/v1/tasks/TSK-A2/context-assessment",
                json={"scope": 0, "dependency": 0, "clarity": 0,
                      "verification": 0, "evidence_complete": True,
                      "policy_version": "pv-http"},
                headers=dev_headers,
            )
            self.assertEqual(missing_key.status_code, 422, missing_key.text)
            invalid_score = client.post(
                "/api/v1/tasks/TSK-A2/context-assessment",
                json={"scope": 4, "dependency": 0, "clarity": 0,
                      "verification": 0, "evidence_complete": True,
                      "policy_version": "pv-http"},
                headers={**dev_headers, "Idempotency-Key": "http-asm-bad"},
            )
            self.assertEqual(invalid_score.status_code, 422, invalid_score.text)
            cross = client.post(
                "/api/v1/tasks/TSK-B1/context-assessment",
                json={"scope": 0, "dependency": 0, "clarity": 0,
                      "verification": 0, "evidence_complete": True,
                      "policy_version": "pv-http"},
                headers={**dev_headers, "Idempotency-Key": "http-asm-b"},
            )
            self.assertEqual(cross.status_code, 404, cross.text)

            budget = client.get(
                "/api/v1/profiles/PRF-PLANNER/context-budget?difficulty=D2",
                headers=dev_headers,
            )
            self.assertEqual(budget.status_code, 200, budget.text)
            self.assertEqual(budget.json()["source"], "default_matrix")
            self.assertEqual(
                budget.json()["context_capacity_tokens"], 131072)

            upserted = client.post(
                "/api/v1/profiles/PRF-PLANNER/context-budget",
                json={"difficulty": "D2", "context_capacity_tokens": 70000,
                      "output_reserve_tokens": 8000, "soft_compress_ratio": 55,
                      "hard_rotate_ratio": 82, "policy_version": "pv-http-cfg"},
                headers={**dev_headers, "Idempotency-Key": "http-cfg-1"},
            )
            self.assertEqual(upserted.status_code, 200, upserted.text)
            self.assertEqual(upserted.json()["config"]["policy_version"],
                             "pv-http-cfg")
            denied = client.post(
                "/api/v1/profiles/PRF-PLANNER/context-budget",
                json={"difficulty": "D2", "context_capacity_tokens": 70000,
                      "output_reserve_tokens": 8000, "soft_compress_ratio": 55,
                      "hard_rotate_ratio": 82, "policy_version": "pv-http-agt"},
                headers={"Authorization": f"Bearer {_TOKENS['agt']}",
                         "Idempotency-Key": "http-cfg-agt"},
            )
            self.assertEqual(denied.status_code, 403, denied.text)
            cross_budget = client.get(
                "/api/v1/profiles/PRF-B/context-budget?difficulty=D1",
                headers=dev_headers,
            )
            self.assertEqual(cross_budget.status_code, 404, cross_budget.text)
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
