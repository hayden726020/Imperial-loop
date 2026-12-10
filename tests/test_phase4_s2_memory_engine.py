"""P4-S2 严格 TDD：Memory Engine（Inline & Spill、Chain of Recall、授权隔离）。

覆盖 P4-MEM-POS-01/02/03、P4-MEM-NEG-01/02/03 与 5 入口/幂等/409/防存在性
探测/召回硬限。全部使用临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TS = "2026-12-09T00:00:00+00:00"
_TOKENS = {
    "gov": "p4s2-gov-token",
    "dev": "p4s2-dev-token",
    "agt": "p4s2-agt-token",
    "wrk": "p4s2-wrk-token",
    "tst": "p4s2-tst-token",
}
_HASHES = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in _TOKENS.items()}
_SHA = "a" * 64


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
               '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-A1', 'TSK-A1', 1, 'A1', 'A1', 'AGT-DEV', '{_TS}', 'a' * 64);
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase4S2MemoryEngineTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p4-s2-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "s2.db"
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

    def _persist(self, *, actor=None, project_id="PRJ-A", artifact_kind="raw",
                 storage_ref=None, storage_sha256=_SHA, byte_size=1000,
                 token_estimate=None, measurement_kind="unknown",
                 visibility_scope="project_internal", retention_class="task",
                 ttl_at=None, inline_budget_bytes=None, idempotency_key,
                 task_id=None, session_id=None, event_id=None):
        if storage_ref is None:
            storage_ref = f"artifact://{idempotency_key}"
        return self._memory().persist_memory_artifact(
            self.service, actor or self.developer, project_id,
            task_id=task_id, session_id=session_id, event_id=event_id,
            artifact_kind=artifact_kind, storage_ref=storage_ref,
            storage_sha256=storage_sha256, byte_size=byte_size,
            token_estimate=token_estimate, measurement_kind=measurement_kind,
            visibility_scope=visibility_scope, retention_class=retention_class,
            ttl_at=ttl_at, inline_budget_bytes=inline_budget_bytes,
            idempotency_key=idempotency_key)

    def _ref(self, artifact_id, *, target_object_type, target_object_id,
             relation="derived_from", idempotency_key, actor=None):
        return self._memory().create_memory_reference(
            self.service, actor or self.developer, artifact_id,
            target_object_type=target_object_type,
            target_object_id=target_object_id,
            relation=relation, idempotency_key=idempotency_key)

    # P4-MEM-POS-01
    def test_persist_inline_and_auto_spill(self) -> None:
        inline = self._persist(byte_size=1000, idempotency_key="art-inline")
        view = inline["artifact"]
        self.assertEqual(view["storage_mode"], "inline")
        self.assertEqual(view["raw_preserved"], 1)
        self.assertIsNone(inline["spill_artifact_id"])

        spilled = self._persist(byte_size=100000, idempotency_key="art-big")
        sv = spilled["artifact"]
        self.assertEqual(sv["storage_mode"], "spill")
        self.assertEqual(sv["raw_preserved"], 1)
        spill_id = spilled["spill_artifact_id"]
        self.assertIsNotNone(spill_id)
        self.assertEqual(spilled["spill"]["storage_sha256"], _SHA)
        edge = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM memory_references WHERE source_artifact_id=? "
            "AND target_object_type='memory_artifact' AND target_object_id=? "
            "AND relation='spill_of'",
            (spill_id, sv["artifact_id"]))
        self.assertEqual(edge, 1)

    # P4-MEM-POS-02 / P4-MEM-NEG-03（硬限内截断）
    def test_recall_chain_and_truncation(self) -> None:
        a = self._persist(byte_size=10, idempotency_key="rc-a")["artifact"]["artifact_id"]
        b = self._persist(byte_size=10, idempotency_key="rc-b")["artifact"]["artifact_id"]
        c = self._persist(byte_size=10, idempotency_key="rc-c")["artifact"]["artifact_id"]
        self._ref(b, target_object_type="memory_artifact", target_object_id=a,
                  idempotency_key="rc-ref1")
        self._ref(c, target_object_type="memory_artifact", target_object_id=b,
                  idempotency_key="rc-ref2")

        full = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="memory_artifact", anchor_object_id=a, max_hops=2)
        ids = {item["artifact_id"] for item in full["artifacts"]}
        self.assertEqual(ids, {a, b, c})
        self.assertFalse(full["truncated"])

        short = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="memory_artifact", anchor_object_id=a, max_hops=1)
        self.assertEqual({i["artifact_id"] for i in short["artifacts"]}, {a, b})
        self.assertTrue(short["truncated"])

        capped = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="memory_artifact", anchor_object_id=a,
            max_hops=2, max_artifacts=1)
        self.assertEqual(len(capped["artifacts"]), 1)
        self.assertTrue(capped["truncated"])

    # P4-MEM-POS-03
    def test_knowledge_candidate_isolation(self) -> None:
        self._persist(artifact_kind="knowledge_candidate",
                      measurement_kind="estimated", token_estimate=5,
                      idempotency_key="kc-1")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM memory_artifacts "
                    "WHERE artifact_kind='knowledge_candidate'"), 1)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM knowledge_entries"), 0)

    # P4-MEM-NEG-01
    def test_reference_scope_violations(self) -> None:
        a = self._persist(idempotency_key="sc-a")["artifact"]["artifact_id"]
        b = self._persist(project_id="PRJ-B", actor=self.governor,
                          idempotency_key="sc-b")["artifact"]["artifact_id"]
        with self.assertRaises(DomainError) as cross:
            self._ref(a, target_object_type="memory_artifact",
                      target_object_id=b, idempotency_key="sc-x",
                      actor=self.governor)
        self.assertEqual(cross.exception.code, "memory_artifact_scope_violation")
        self.assertEqual(cross.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_references"), 0)

        vis_a = self._persist(idempotency_key="sc-vis-a")["artifact"]["artifact_id"]
        vis_b = self._persist(visibility_scope="restricted_test",
                              idempotency_key="sc-vis-b")["artifact"]["artifact_id"]
        with self.assertRaises(DomainError) as vis:
            self._ref(vis_a, target_object_type="memory_artifact",
                      target_object_id=vis_b, idempotency_key="sc-vis-x")
        self.assertEqual(vis.exception.code, "memory_artifact_scope_violation")

        with self.assertRaises(DomainError) as nf:
            self._memory().recall_memory(
                self.service, self.tester, "PRJ-B",
                anchor_object_type="memory_artifact", anchor_object_id=a)
        self.assertEqual(nf.exception.status_code, 404)

    # P4-MEM-NEG-02
    def test_worker_restricted_and_role_precheck(self) -> None:
        normal = self._persist(idempotency_key="wr-n")["artifact"]["artifact_id"]
        restricted = self._persist(visibility_scope="restricted_test",
                                   idempotency_key="wr-r")["artifact"]["artifact_id"]
        self._ref(normal, target_object_type="task", target_object_id="TSK-A1",
                  relation="correlation", idempotency_key="wr-ref-n")
        self._ref(restricted, target_object_type="task", target_object_id="TSK-A1",
                  relation="correlation", idempotency_key="wr-ref-r")

        with self.assertRaises(DomainError) as getr:
            self._memory().get_memory_artifact(self.service, self.worker, restricted)
        self.assertEqual(getr.exception.code, "memory_artifact_not_found")
        self.assertEqual(getr.exception.status_code, 404)

        worker_recall = self._memory().recall_memory(
            self.service, self.worker, "PRJ-A",
            anchor_object_type="task", anchor_object_id="TSK-A1", max_hops=1)
        wids = {i["artifact_id"] for i in worker_recall["artifacts"]}
        self.assertIn(normal, wids)
        self.assertNotIn(restricted, wids)

        dev_recall = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="task", anchor_object_id="TSK-A1", max_hops=1)
        dids = {i["artifact_id"] for i in dev_recall["artifacts"]}
        self.assertIn(restricted, dids)

        with self.assertRaises(DomainError) as probe:
            self._ref("ART-NOPE", target_object_type="task",
                      target_object_id="TSK-A1", idempotency_key="wr-nope",
                      actor=self.tester)
        self.assertEqual(probe.exception.status_code, 403)

    # P4-MEM-NEG-03（凭据阻断）
    def test_secret_forbidden(self) -> None:
        with self.assertRaises(DomainError) as secret:
            self._persist(storage_ref="artifact://password=hunter2",
                          idempotency_key="sec-1")
        self.assertEqual(secret.exception.code, "memory_secret_forbidden")
        self.assertEqual(secret.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_artifacts"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events "
                    "WHERE action='memory.secret.rejected'"), 1)

    # P4-MEM-NEG-03（召回硬限）
    def test_recall_hard_limits(self) -> None:
        a = self._persist(idempotency_key="hl-a")["artifact"]["artifact_id"]
        for kwargs in (
            {"max_hops": 5},
            {"max_artifacts": 65},
            {"max_bytes": 262145},
        ):
            with self.assertRaises(DomainError) as ctx:
                self._memory().recall_memory(
                    self.service, self.developer, "PRJ-A",
                    anchor_object_type="memory_artifact",
                    anchor_object_id=a, **kwargs)
            self.assertEqual(ctx.exception.code, "memory_recall_limit_exceeded")
            self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(DomainError) as zero:
            self._memory().recall_memory(
                self.service, self.developer, "PRJ-A",
                anchor_object_type="memory_artifact",
                anchor_object_id=a, max_hops=0)
        self.assertEqual(zero.exception.code, "validation_error")
        self.assertEqual(zero.exception.status_code, 422)

    def test_form_validation(self) -> None:
        cases = (
            {"storage_ref": "x" * 501},
            {"storage_sha256": "ZZZ"},
            {"measurement_kind": "actual", "token_estimate": None},
            {"retention_class": "ephemeral", "ttl_at": None},
            {"inline_budget_bytes": 0},
            {"byte_size": -1},
            {"visibility_scope": "global"},
        )
        for index, override in enumerate(cases):
            with self.assertRaises(DomainError) as ctx:
                self._persist(idempotency_key=f"form-{index}", **override)
            self.assertEqual(ctx.exception.code, "validation_error", override)
            self.assertEqual(ctx.exception.status_code, 422, override)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_artifacts"), 0)

    def test_idempotency_and_explicit_spill(self) -> None:
        first = self._persist(byte_size=500, measurement_kind="estimated",
                              token_estimate=10, idempotency_key="idem-1")
        replay = self._persist(byte_size=500, measurement_kind="estimated",
                               token_estimate=10, idempotency_key="idem-1")
        self.assertFalse(first["deduped"])
        self.assertTrue(replay["deduped"])
        self.assertEqual(first["artifact"]["artifact_id"],
                         replay["artifact"]["artifact_id"])
        with self.assertRaises(DomainError) as conflict:
            self._persist(byte_size=600, measurement_kind="estimated",
                          token_estimate=10, idempotency_key="idem-1")
        self.assertEqual(conflict.exception.code, "idempotency_conflict")
        self.assertEqual(conflict.exception.status_code, 409)

        source = first["artifact"]["artifact_id"]
        with self.assertRaises(DomainError) as badsha:
            self._memory().spill_memory_artifact(
                self.service, self.developer, source,
                storage_ref=first["artifact"]["storage_ref"],
                storage_sha256="b" * 64, idempotency_key="spill-bad")
        self.assertEqual(badsha.exception.code, "validation_error")
        self.assertEqual(badsha.exception.status_code, 422)

        spilled = self._memory().spill_memory_artifact(
            self.service, self.developer, source,
            storage_ref=first["artifact"]["storage_ref"],
            storage_sha256=_SHA, idempotency_key="spill-ok")
        self.assertEqual(spilled["artifact"]["artifact_kind"], "spill")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT storage_mode FROM memory_artifacts "
                    f"WHERE artifact_id='{source}'"), "spill")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM memory_references "
                    f"WHERE source_artifact_id='{spilled['artifact']['artifact_id']}' "
                    f"AND target_object_id='{source}' AND relation='spill_of'"), 1)

    def test_get_artifact_and_404(self) -> None:
        created = self._persist(idempotency_key="get-1")["artifact"]["artifact_id"]
        view = self._memory().get_memory_artifact(
            self.service, self.developer, created)
        self.assertEqual(view["artifact_id"], created)
        with self.assertRaises(DomainError) as nf:
            self._memory().get_memory_artifact(
                self.service, self.developer, "ART-MISSING")
        self.assertEqual(nf.exception.code, "memory_artifact_not_found")
        self.assertEqual(nf.exception.status_code, 404)

    def _exec(self, script: str) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(script)
            conn.commit()
        finally:
            conn.close()

    def _seed_peer_project(self) -> None:
        self._exec(
            f"""
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               current_revision_id, created_at, updated_at)
            VALUES
              ('TSK-B1', 'PRJ-B', 'B1', 'B1', 'normal', 'easy', 'REV-B1',
               '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-B1', 'TSK-B1', 1, 'B1', 'B1', 'AGT-GOV', '{_TS}', 'a' * 64);
            INSERT INTO event_threads
              (thread_id, project_id, visibility_scope, thread_kind,
               thread_key, created_at, version)
            VALUES
              ('THR-B', 'PRJ-B', 'project_internal', 'environment',
               'thread-b', '{_TS}', 1);
            INSERT INTO knowledge_entries
              (id, project_id, knowledge_key, title, summary, body, category,
               visibility_scope, status, current_version_no, created_by,
               created_at, updated_at, version)
            VALUES
              ('KNE-B', 'PRJ-B', 'k-b', 't', 's', 'b', 'lesson', 'project',
               'approved', 1, 'AGT-GOV', '{_TS}', '{_TS}', 1);
            INSERT INTO skills
              (id, project_id, skill_key, name, summary, status,
               current_version_no, created_by, created_at, updated_at, version)
            VALUES
              ('SKL-B', 'PRJ-B', 's-b', 'n', 's', 'active', 1, 'AGT-GOV',
               '{_TS}', '{_TS}', 1);
            INSERT INTO audit_events
              (audit_id, actor_type, actor_id, action, object_type, object_id,
               project_id, payload_json, created_at)
            VALUES
              ('AUD-B', 'developer', 'AGT-DEV', 'probe', 'task', 'TSK-B1',
               'PRJ-B', '{{}}', '{_TS}');
            """
        )

    def _seed_events(self) -> None:
        self._exec(
            f"""
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id, permission_source,
               project_id, reference_refs_json, scope_key, visibility_scope,
               conversation_ref, idempotency_key, payload_ref, payload_sha256,
               status, created_at, updated_at, version)
            VALUES
              ('EVT-1', 'task.brief', 1, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-evt-1', 'project_internal', 'conv://1', 'idem-evt-1',
               'ref://1', '{'a' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-2', 'task.brief', 2, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-evt-2', 'project_internal', 'conv://2', 'idem-evt-2',
               'ref://2', '{'b' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-R', 'task.brief', 3, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-evt-r', 'restricted_test', 'conv://r', 'idem-evt-r',
               'ref://r', '{'c' * 64}', 'done', '{_TS}', '{_TS}', 1);
            INSERT INTO event_references
              (ref_id, project_id, source_event_id, source_object_type,
               source_object_id, target_object_type, target_object_id,
               relation, created_at)
            VALUES
              ('EREF-1', 'PRJ-A', 'EVT-1', 'event', 'EVT-1', 'event', 'EVT-2',
               'correlation', '{_TS}');
            """
        )

    def _seed_r3_chain(self) -> None:
        self._exec(
            f"""
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id, permission_source,
               project_id, reference_refs_json, scope_key, visibility_scope,
               conversation_ref, idempotency_key, payload_ref, payload_sha256,
               status, created_at, updated_at, version)
            VALUES
              ('EVT-1', 'task.brief', 11, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-1', 'project_internal', 'conv://r3-1', 'idem-r3-1',
               'ref://r3-1', '{'a' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-2', 'task.brief', 12, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-2', 'project_internal', 'conv://r3-2', 'idem-r3-2',
               'ref://r3-2', '{'b' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-3', 'task.brief', 13, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-3', 'project_internal', 'conv://r3-3', 'idem-r3-3',
               'ref://r3-3', '{'c' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-E', 'task.brief', 14, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-e', 'project_internal', 'conv://r3-e', 'idem-r3-e',
               'ref://r3-e', '{'d' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-EE', 'task.brief', 15, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-ee', 'project_internal', 'conv://r3-ee', 'idem-r3-ee',
               'ref://r3-ee', '{'e' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-R', 'task.brief', 16, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-r', 'restricted_test', 'conv://r3-r', 'idem-r3-r',
               'ref://r3-r', '{'f' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-4', 'task.brief', 17, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3-evt-4', 'project_internal', 'conv://r3-4', 'idem-r3-4',
               'ref://r3-4', '{'1' * 64}', 'done', '{_TS}', '{_TS}', 1);
            INSERT INTO event_references
              (ref_id, project_id, source_event_id, source_object_type,
               source_object_id, target_object_type, target_object_id,
               relation, created_at)
            VALUES
              ('EREF-R3-1', 'PRJ-A', 'EVT-1', 'event', 'EVT-1', 'event', 'EVT-2',
               'correlation', '{_TS}'),
              ('EREF-R3-2', 'PRJ-A', 'EVT-2', 'event', 'EVT-2', 'event', 'EVT-3',
               'correlation', '{_TS}'),
              ('EREF-R3-3', 'PRJ-A', 'EVT-1', 'event', 'EVT-1', 'event', 'EVT-E',
               'correlation', '{_TS}'),
              ('EREF-R3-4', 'PRJ-A', 'EVT-2', 'event', 'EVT-2', 'event', 'EVT-EE',
               'correlation', '{_TS}'),
              ('EREF-R3-5', 'PRJ-A', 'EVT-1', 'event', 'EVT-1', 'event', 'EVT-R',
               'correlation', '{_TS}'),
              ('EREF-R3-6', 'PRJ-A', 'EVT-R', 'event', 'EVT-R', 'event', 'EVT-4',
               'correlation', '{_TS}');
            """
        )

    def _seed_r3_empty_branch(self) -> None:
        self._exec(
            f"""
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id, permission_source,
               project_id, reference_refs_json, scope_key, visibility_scope,
               conversation_ref, idempotency_key, payload_ref, payload_sha256,
               status, created_at, updated_at, version)
            VALUES
              ('EVT-1', 'task.brief', 11, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3e-evt-1', 'project_internal', 'conv://r3e-1', 'idem-r3e-1',
               'ref://r3e-1', '{'a' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-2', 'task.brief', 12, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3e-evt-2', 'project_internal', 'conv://r3e-2', 'idem-r3e-2',
               'ref://r3e-2', '{'b' * 64}', 'done', '{_TS}', '{_TS}', 1),
              ('EVT-EE', 'task.brief', 13, 'AGT-DEV', 'member', 'PRJ-A', '[]',
               'p4s2-r3e-evt-ee', 'project_internal', 'conv://r3e-ee', 'idem-r3e-ee',
               'ref://r3e-ee', '{'c' * 64}', 'done', '{_TS}', '{_TS}', 1);
            INSERT INTO event_references
              (ref_id, project_id, source_event_id, source_object_type,
               source_object_id, target_object_type, target_object_id,
               relation, created_at)
            VALUES
              ('EREF-R3E-0', 'PRJ-A', NULL, 'task', 'TSK-A1', 'event', 'EVT-1',
               'task', '{_TS}'),
              ('EREF-R3E-1', 'PRJ-A', 'EVT-1', 'event', 'EVT-1', 'event', 'EVT-2',
               'correlation', '{_TS}'),
              ('EREF-R3E-2', 'PRJ-A', 'EVT-2', 'event', 'EVT-2', 'event', 'EVT-EE',
               'correlation', '{_TS}');
            """
        )

    def test_r3_knowledge_entry_same_project_reference(self) -> None:
        self._exec(
            f"""
            INSERT INTO knowledge_entries
              (id, project_id, knowledge_key, title, summary, body, category,
               visibility_scope, status, current_version_no, created_by,
               created_at, updated_at, version)
            VALUES
              ('KNE-A', 'PRJ-A', 'k-a', 't', 's', 'b', 'lesson', 'project',
               'approved', 1, 'AGT-DEV', '{_TS}', '{_TS}', 1);
            """
        )
        a = self._persist(idempotency_key="r3-kne-a")["artifact"]["artifact_id"]
        edge = self._ref(a, target_object_type="knowledge_entry",
                         target_object_id="KNE-A", relation="derived_from",
                         idempotency_key="r3-kne-edge")
        self.assertEqual(edge["reference"]["target_object_type"],
                         "knowledge_entry")
        self.assertEqual(edge["reference"]["target_object_id"], "KNE-A")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_references"), 1)

    def test_r3_recall_event_chain_zero_hop_and_truncation(self) -> None:
        self._seed_r3_chain()
        ids = {
            event_id: self._persist(
                event_id=event_id,
                idempotency_key=f"r3-chain-{event_id}")["artifact"]["artifact_id"]
            for event_id in ("EVT-1", "EVT-2", "EVT-3", "EVT-4")
        }

        one = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="event", anchor_object_id="EVT-1", max_hops=1)
        one_ids = {i["artifact_id"] for i in one["artifacts"]}
        self.assertEqual(one_ids, {ids["EVT-1"], ids["EVT-2"]})
        self.assertNotIn(ids["EVT-3"], one_ids)
        self.assertTrue(one["truncated"])

        two = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="event", anchor_object_id="EVT-1", max_hops=2)
        two_ids = {i["artifact_id"] for i in two["artifacts"]}
        self.assertIn(ids["EVT-3"], two_ids)
        self.assertFalse(two["truncated"])

    def test_r3_recall_no_false_truncation_on_empty_event(self) -> None:
        self._seed_r3_empty_branch()
        result = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="task", anchor_object_id="TSK-A1", max_hops=1)
        self.assertEqual(result["count"], 0)
        self.assertFalse(result["truncated"])

    def test_r3_worker_restricted_event_isolation(self) -> None:
        self._seed_r3_chain()
        e4 = self._persist(event_id="EVT-4",
                           idempotency_key="r3-wrk-evt4")["artifact"]["artifact_id"]

        worker = self._memory().recall_memory(
            self.service, self.worker, "PRJ-A",
            anchor_object_type="event", anchor_object_id="EVT-1", max_hops=2)
        self.assertNotIn(e4, {i["artifact_id"] for i in worker["artifacts"]})
        self.assertFalse(worker["truncated"])

        developer = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="event", anchor_object_id="EVT-1", max_hops=2)
        self.assertIn(e4, {i["artifact_id"] for i in developer["artifacts"]})

    def test_r3_recall_artifact_anchor_filter_keeps_expanding(self) -> None:
        anchor = self._persist(idempotency_key="r3-af-anchor")["artifact"]["artifact_id"]
        neighbor = self._persist(
            task_id="TSK-A1",
            idempotency_key="r3-af-neighbor")["artifact"]["artifact_id"]
        self._ref(anchor, target_object_type="memory_artifact",
                  target_object_id=neighbor, idempotency_key="r3-af-ref")

        filtered = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="memory_artifact", anchor_object_id=anchor,
            task_id="TSK-A1", max_hops=1)
        self.assertEqual(
            {i["artifact_id"] for i in filtered["artifacts"]}, {neighbor})
        self.assertNotIn(anchor, {i["artifact_id"] for i in filtered["artifacts"]})

        empty = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="memory_artifact", anchor_object_id=anchor,
            session_id="SESS-NONE", max_hops=1)
        self.assertEqual(empty["count"], 0)

    def test_r3_persist_foreign_key_empty_strings(self) -> None:
        cases = (
            {"task_id": ""},
            {"session_id": " "},
            {"event_id": ""},
        )
        for index, override in enumerate(cases):
            with self.assertRaises(DomainError) as ctx:
                self._persist(idempotency_key=f"r3-empty-{index}", **override)
            self.assertEqual(ctx.exception.code, "validation_error", override)
            self.assertEqual(ctx.exception.status_code, 422, override)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_artifacts"), 0)

    def test_r2_spill_secret_audit_project_and_404_code(self) -> None:
        b_art = self._persist(project_id="PRJ-B", actor=self.governor,
                              idempotency_key="r2-b-art")["artifact"]["artifact_id"]
        with self.assertRaises(DomainError) as probe:
            self._memory().get_memory_artifact(self.service, self.tester, b_art)
        self.assertEqual(probe.exception.code, "memory_artifact_not_found")
        self.assertEqual(probe.exception.status_code, 404)

        with self.assertRaises(DomainError) as secret:
            self._memory().spill_memory_artifact(
                self.service, self.governor, b_art,
                storage_ref="artifact://password=hunter2",
                storage_sha256=_SHA, idempotency_key="r2-spill-secret")
        self.assertEqual(secret.exception.code, "memory_secret_forbidden")
        self.assertEqual(secret.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events "
                    "WHERE action='memory.secret.rejected' "
                    "AND project_id='PRJ-B' AND object_id=?",
                    (b_art,)), 1)

    def test_r2_resolve_target_all_types_and_scope(self) -> None:
        a = self._persist(idempotency_key="r2-types-a")["artifact"]["artifact_id"]
        missing = (
            ("thread", "THR-MISSING"), ("agent_instance", "AGI-MISSING"),
            ("async_tool", "AST-MISSING"), ("delivery", "DLV-MISSING"),
            ("evidence", "ev-missing"), ("audit", "AUD-MISSING"),
            ("git_delivery", "GDL-MISSING"), ("knowledge_entry", "KNE-MISSING"),
            ("skill", "SKL-MISSING"),
        )
        for index, (otype, oid) in enumerate(missing):
            with self.assertRaises(DomainError) as nf:
                self._ref(a, target_object_type=otype, target_object_id=oid,
                          idempotency_key=f"r2-miss-{index}")
            self.assertEqual(nf.exception.status_code, 404, otype)

        evidence_edge = self._ref(
            a, target_object_type="evidence",
            target_object_id="sha256:" + "b" * 64,
            idempotency_key="r2-evidence-edge")
        self.assertEqual(evidence_edge["reference"]["target_object_type"],
                         "evidence")

        self._seed_peer_project()
        for index, (otype, oid) in enumerate((
                ("thread", "THR-B"), ("knowledge_entry", "KNE-B"),
                ("skill", "SKL-B"), ("audit", "AUD-B"))):
            with self.assertRaises(DomainError) as cross:
                self._ref(a, target_object_type=otype, target_object_id=oid,
                          idempotency_key=f"r2-cross-{index}")
            self.assertEqual(cross.exception.status_code, 404, otype)
            self.assertEqual(cross.exception.code,
                             "memory_artifact_not_found", otype)
            with self.assertRaises(DomainError) as sup:
                self._ref(a, target_object_type=otype, target_object_id=oid,
                          idempotency_key=f"r2-sup-{index}",
                          actor=self.governor)
            self.assertEqual(sup.exception.code,
                             "memory_artifact_scope_violation", otype)
            self.assertEqual(sup.exception.status_code, 422, otype)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_references"), 1)

    def test_r2_reference_idempotency_precedence_and_duplicate_edge(self) -> None:
        a = self._persist(idempotency_key="r2-idem-a")["artifact"]["artifact_id"]
        first = self._ref(a, target_object_type="task", target_object_id="TSK-A1",
                          relation="correlation", idempotency_key="r2-idem")
        with self.assertRaises(DomainError) as conflict:
            self._ref(a, target_object_type="task",
                      target_object_id="TSK-MISSING", relation="correlation",
                      idempotency_key="r2-idem")
        self.assertEqual(conflict.exception.code, "idempotency_conflict")
        self.assertEqual(conflict.exception.status_code, 409)

        repeat = self._ref(a, target_object_type="task",
                           target_object_id="TSK-A1", relation="correlation",
                           idempotency_key="r2-idem-dup")
        self.assertEqual(repeat["reference"]["mem_ref_id"],
                         first["reference"]["mem_ref_id"])
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_references"), 1)

    def test_r2_persist_foreign_keys_and_spill_kind(self) -> None:
        self._seed_peer_project()
        with self.assertRaises(DomainError) as nf:
            self._persist(task_id="TSK-MISSING", idempotency_key="r2-fk-1")
        self.assertEqual(nf.exception.code, "not_found")
        self.assertEqual(nf.exception.status_code, 404)

        with self.assertRaises(DomainError) as denied:
            self._persist(task_id="TSK-B1", idempotency_key="r2-fk-2")
        self.assertEqual(denied.exception.status_code, 404)

        with self.assertRaises(DomainError) as cross:
            self._persist(task_id="TSK-B1", actor=self.governor,
                          idempotency_key="r2-fk-3")
        self.assertEqual(cross.exception.code, "memory_artifact_scope_violation")
        self.assertEqual(cross.exception.status_code, 422)

        spill_kind = self._persist(artifact_kind="spill", byte_size=100000,
                                   idempotency_key="r2-kind-spill")
        self.assertEqual(spill_kind["artifact"]["storage_mode"], "spill")
        self.assertIsNone(spill_kind["spill_artifact_id"])
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_artifacts "
                    "WHERE idempotency_key='r2-kind-spill'"), 1)

    def test_r2_recall_event_references_and_filters(self) -> None:
        self._seed_events()
        mounted = self._persist(event_id="EVT-2",
                                idempotency_key="r2-ev-art")["artifact"]["artifact_id"]
        via_event = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="event", anchor_object_id="EVT-1", max_hops=1)
        self.assertIn(mounted, {i["artifact_id"] for i in via_event["artifacts"]})

        a1 = self._persist(task_id="TSK-A1", idempotency_key="r2-flt-a1")["artifact"]["artifact_id"]
        a2 = self._persist(idempotency_key="r2-flt-a2")["artifact"]["artifact_id"]
        self._ref(a1, target_object_type="task", target_object_id="TSK-A1",
                  idempotency_key="r2-flt-ref1")
        self._ref(a2, target_object_type="task", target_object_id="TSK-A1",
                  idempotency_key="r2-flt-ref2")

        filtered = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="task", anchor_object_id="TSK-A1",
            task_id="TSK-A1", max_hops=1)
        self.assertEqual({i["artifact_id"] for i in filtered["artifacts"]}, {a1})

        empty = self._memory().recall_memory(
            self.service, self.developer, "PRJ-A",
            anchor_object_type="task", anchor_object_id="TSK-A1",
            session_id="SESS-NONE", max_hops=1)
        self.assertEqual(empty["count"], 0)

        with self.assertRaises(DomainError) as blank:
            self._memory().recall_memory(
                self.service, self.developer, "PRJ-A",
                anchor_object_type="task", anchor_object_id="TSK-A1",
                task_id="")
        self.assertEqual(blank.exception.code, "validation_error")
        self.assertEqual(blank.exception.status_code, 422)

    def test_r2_recall_project_and_anchor_validation(self) -> None:
        self._seed_peer_project()
        with self.assertRaises(DomainError) as nf:
            self._memory().recall_memory(
                self.service, self.governor, "PRJ-NOPE",
                anchor_object_type="task", anchor_object_id="TSK-A1")
        self.assertEqual(nf.exception.status_code, 404)

        with self.assertRaises(DomainError) as missing_anchor:
            self._memory().recall_memory(
                self.service, self.developer, "PRJ-A",
                anchor_object_type="task", anchor_object_id="TSK-MISSING")
        self.assertEqual(missing_anchor.exception.status_code, 404)

        with self.assertRaises(DomainError) as cross_anchor:
            self._memory().recall_memory(
                self.service, self.developer, "PRJ-A",
                anchor_object_type="task", anchor_object_id="TSK-B1")
        self.assertEqual(cross_anchor.exception.status_code, 404)

        self._seed_events()
        with self.assertRaises(DomainError) as hidden:
            self._memory().recall_memory(
                self.service, self.worker, "PRJ-A",
                anchor_object_type="event", anchor_object_id="EVT-R")
        self.assertEqual(hidden.exception.status_code, 404)

    def test_r2_secret_patterns(self) -> None:
        cases = (
            "artifact://ghp_" + "A" * 20,
            "artifact://github_pat_" + "B" * 20,
            "artifact://sk-" + "C" * 20,
            "artifact://AIza" + "D" * 20,
            "artifact://AKIA" + "E" * 16,
            "artifact://~/.ssh/id_rsa",
            "artifact://.aws/credentials",
            "artifact://.codex/auth",
        )
        for index, ref in enumerate(cases):
            with self.assertRaises(DomainError) as ctx:
                self._persist(storage_ref=ref, idempotency_key=f"r2-sec-{index}")
            self.assertEqual(ctx.exception.code, "memory_secret_forbidden", ref)
            self.assertEqual(ctx.exception.status_code, 422, ref)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM audit_events "
                    "WHERE action='memory.secret.rejected'"), len(cases))
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM memory_artifacts"), 0)

    def test_http_routes_s2(self) -> None:
        from control_plane.api import create_app
        from tests.stage1.asgi_client import SyncASGIClient

        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        try:
            created = client.post(
                "/api/v1/projects/PRJ-A/memory/artifacts",
                json={"artifact_kind": "raw", "storage_ref": "artifact://http-1",
                      "storage_sha256": _SHA, "byte_size": 10,
                      "measurement_kind": "unknown",
                      "visibility_scope": "project_internal",
                      "retention_class": "task"},
                headers={**dev, "Idempotency-Key": "http-art-1"})
            self.assertEqual(created.status_code, 200, created.text)
            art_id = created.json()["artifact"]["artifact_id"]
            got = client.get(
                f"/api/v1/memory/artifacts/{art_id}", headers=dev)
            self.assertEqual(got.status_code, 200, got.text)
            ref = client.post(
                f"/api/v1/memory/artifacts/{art_id}/references",
                json={"target_object_type": "task",
                      "target_object_id": "TSK-A1",
                      "relation": "correlation"},
                headers={**dev, "Idempotency-Key": "http-ref-1"})
            self.assertEqual(ref.status_code, 200, ref.text)
            spill = client.post(
                f"/api/v1/memory/artifacts/{art_id}/spill",
                json={"storage_ref": "artifact://http-1",
                      "storage_sha256": _SHA},
                headers={**dev, "Idempotency-Key": "http-spill-1"})
            self.assertEqual(spill.status_code, 200, spill.text)
            recall = client.post(
                "/api/v1/projects/PRJ-A/memory/recall",
                json={"anchor_object_type": "task",
                      "anchor_object_id": "TSK-A1"},
                headers=dev)
            self.assertEqual(recall.status_code, 200, recall.text)
            hard = client.post(
                "/api/v1/projects/PRJ-A/memory/recall",
                json={"anchor_object_type": "task",
                      "anchor_object_id": "TSK-A1", "max_hops": 9},
                headers=dev)
            self.assertEqual(hard.status_code, 422, hard.text)
            self.assertEqual(
                hard.json()["error"]["code"], "memory_recall_limit_exceeded")
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
