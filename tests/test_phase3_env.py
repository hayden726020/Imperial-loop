"""P3-S1（P3-ENV）TDD 验收：Phase 3 事件与通信最小契约服务/HTTP 层。

覆盖 §5.7 P3-ENV-POS-01..02 与 P3-ENV-NEG-01..04（服务层与 HTTP 路由层）：
Thread 创建/事件关联/Reference Graph、订阅不授予权限、跨项目/跨可见性
404 vs 422 统一铁律、Reference 自环/成环与非法 object_type、无权角色探测
先 403 不泄露存在性。全部临时库 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.events import EventRuntimeService
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import ActorContext, DomainError
from tests.stage1.asgi_client import SyncASGIClient

_TS = "2026-12-08T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TOKENS = {
    "gov": "p3-gov-token",
    "dev": "p3-dev-token",
    "wrk": "p3-wrk-token",
    "tst": "p3-tst-token",
    "pm": "p3-pm-token",
}
_HASHES = {
    key: hashlib.sha256(value.encode()).hexdigest() for key, value in _TOKENS.items()
}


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
              ('AGT-WRK', 'Wrk', 'agent', 'worker_service', 'active',
               'worker_service', '{_HASHES['wrk']}', '{_TS}', '{_TS}', 1),
              ('AGT-TST', 'Tst', 'human', 'tester', 'active',
               'tester', '{_HASHES['tst']}', '{_TS}', '{_TS}', 1),
              ('AGT-PM', 'Pm', 'human', 'project_lead', 'active',
               'developer', '{_HASHES['pm']}', '{_TS}', '{_TS}', 1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A', 'A', '', 'active', '{_TS}', '{_TS}', 1),
              ('PRJ-B', 'B', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A', 'AGT-DEV', 'developer', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-TST', 'tester', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-PM', 'project_lead', 'AGT-GOV', '{_TS}');
            INSERT INTO audit_events
              (audit_id, actor_type, actor_id, action, object_type, object_id,
               project_id, payload_json, created_at)
            VALUES
              ('AUD-SEED', 'developer', 'AGT-DEV', 'seed', 'seed', 'AGT-DEV',
               'PRJ-A', '{{}}', '{_TS}');
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, created_at, updated_at)
            VALUES
              ('TSK-A', 'PRJ-A', 'A', 'A', 'normal', 'easy', '{_TS}', '{_TS}'),
              ('TSK-B', 'PRJ-B', 'B', 'B', 'normal', 'easy', '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by, created_at, content_hash)
            VALUES
              ('REV-A', 'TSK-A', 1, 'A', 'A', 'AGT-DEV', '{_TS}', 'a' * 64),
              ('REV-B', 'TSK-B', 1, 'B', 'B', 'AGT-DEV', '{_TS}', 'b' * 64);
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, root_mandate_id,
               granted_by_actor_id, human_grantor_id, allowed_actions_json,
               budget_envelope_json, status, created_at, updated_at)
            VALUES
              ('MND-B', 'PRJ-B', 'TSK-B', 'REV-B', 'MND-B', 'AGT-GOV', 'AGT-GOV',
               '[]', '{{}}', 'active', '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase3EnvTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p3-env-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "env.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.router = RouterRuntimeService(self.database)
        self.events = EventRuntimeService(self.database)
        self.governor = ActorContext(
            actor_id="AGT-GOV", actor_type="supreme_governor", name="Gov")
        self.developer = ActorContext(
            actor_id="AGT-DEV", actor_type="developer", name="Dev")
        self.worker = ActorContext(
            actor_id="AGT-WRK", actor_type="worker_service", name="Wrk")
        self.tester = ActorContext(
            actor_id="AGT-TST", actor_type="tester", name="Tst")
        self.project_lead = ActorContext(
            actor_id="AGT-PM", actor_type="developer", name="Pm")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _thread(self, actor: ActorContext, *, project_id: str = "PRJ-A",
                vis: str = "channel_public", key: str = "tk-1",
                kind: str = "channel"):
        return self.events.create_event_thread(
            actor, project_id, thread_key=key, thread_kind=kind,
            visibility_scope=vis, idempotency_key=f"th-{project_id}-{key}")

    def _event(self, *, project_id: str = "PRJ-A", vis: str = "channel_public",
               ref: str = "channel:CHN-1", key: str = "ev-1"):
        return self.router.enqueue_router_event(
            self.governor, project_id=project_id, conversation_ref=ref,
            visibility_scope=vis, event_type="control", payload_ref="p",
            payload_sha256="a" * 64, idempotency_key=f"{project_id}-{key}")

    def test_env_pos_01_create_link_reference(self) -> None:
        thread = self._thread(self.developer, key="tk-1")
        event = self._event(key="ev-1")
        linked = self.events.link_event_thread(
            self.developer, event["event_id"], thread["thread_id"],
            idempotency_key="ln-1")
        self.assertTrue(linked["linked"])
        reference = self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="event", source_object_id=event["event_id"],
            target_object_type="thread", target_object_id=thread["thread_id"],
            relation="thread", idempotency_key="rf-1")
        self.assertTrue(reference["ref_id"])
        self.assertEqual(_scalar(self.db_path, "SELECT COUNT(*) FROM event_threads"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_thread_events"
                    " WHERE event_id = ?", (event["event_id"],)),
            1)
        # event_id 与 router_inbox 主键恒等（复用统一事件主键，不建第二套消息系统）
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)),
            1)
        listed = self.events.list_event_references(
            self.developer, "PRJ-A", object_type="event",
            object_id=event["event_id"])
        self.assertEqual(listed["count"], 1)

    def test_env_pos_02_subscription_does_not_grant_permission(self) -> None:
        thread = self._thread(self.developer, key="tk-2")
        subscription = self.events.subscribe_thread(
            self.developer, thread["thread_id"], subscriber_actor_id="AGT-WRK",
            idempotency_key="sub-1")
        self.assertTrue(subscription["subscription_id"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM event_subscriptions WHERE subscription_id = ?",
                    (subscription["subscription_id"],)),
            "active")
        with self.assertRaises(DomainError) as ctx:
            self._thread(self.worker, key="tk-w")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(_scalar(self.db_path, "SELECT COUNT(*) FROM event_threads"), 1)
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE actor_id = ? AND action = ?",
                    ("AGT-WRK", "auth.forbidden")),
            1,
        )

    def test_env_neg_01_thread_event_scope_404_vs_422(self) -> None:
        event = self._event(key="ev-a")
        thread_b = self._thread(self.governor, project_id="PRJ-B", key="tk-b")
        # ① 无权访问另一项目（DEVELOPER 非 PRJ-B 成员）→ 404，零落库
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.developer, event["event_id"], thread_b["thread_id"],
                idempotency_key="ln-x1")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(_scalar(self.db_path, "SELECT COUNT(*) FROM event_thread_events"), 0)
        # ② 有权访问两端（SUPREME）但跨项目 → 422
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.governor, event["event_id"], thread_b["thread_id"],
                idempotency_key="ln-x2")
        self.assertEqual(ctx.exception.code, "thread_event_scope_violation")
        # ③ 同项目但跨可见性 → 422
        thread_private = self._thread(
            self.governor, project_id="PRJ-A", vis="personal_private", key="tk-p")
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.developer, event["event_id"], thread_private["thread_id"],
                idempotency_key="ln-x3")
        self.assertEqual(ctx.exception.code, "thread_event_scope_violation")
        self.assertEqual(_scalar(self.db_path, "SELECT COUNT(*) FROM event_thread_events"), 0)

    def test_env_neg_02_reference_cycle_and_invalid_type(self) -> None:
        event_a = self._event(key="ev-c1")
        event_b = self._event(key="ev-c2")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event_a["event_id"],
                target_object_type="event", target_object_id=event_a["event_id"],
                relation="causal", idempotency_key="cy-1")
        self.assertEqual(ctx.exception.code, "event_reference_cycle")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="bogus", source_object_id="X",
                target_object_type="event", target_object_id=event_a["event_id"],
                relation="causal", idempotency_key="cy-2")
        self.assertEqual(ctx.exception.code, "validation_error")
        self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="event", source_object_id=event_a["event_id"],
            target_object_type="event", target_object_id=event_b["event_id"],
            relation="causal", idempotency_key="cy-3")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event_b["event_id"],
                target_object_type="event", target_object_id=event_a["event_id"],
                relation="causal", idempotency_key="cy-4")
        self.assertEqual(ctx.exception.code, "event_reference_cycle")

    def test_env_neg_03_unauthorized_probe_is_403_first(self) -> None:
        # WORKER 无权 event.thread.link：探测不存在 thread 先 403，不先 404
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.worker, "EVT-NOPE", "THR-NOPE", idempotency_key="probe-1")
        self.assertEqual(ctx.exception.code, "forbidden")
        # TESTER 无权 event.subscription.create：探测不存在 thread 先 403
        with self.assertRaises(DomainError) as ctx:
            self.events.subscribe_thread(
                self.tester, "THR-NOPE", subscriber_actor_id="AGT-WRK",
                idempotency_key="probe-2")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events WHERE action = ?",
                    ("auth.forbidden",)),
            2,
        )

    def test_env_neg_04_reference_scope_and_read_filter(self) -> None:
        event = self._event(key="ev-r")
        thread_b = self._thread(self.governor, project_id="PRJ-B", key="tk-rb")
        # 有权访问两端（SUPREME）跨项目写边 → 422
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.governor, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="thread", target_object_id=thread_b["thread_id"],
                relation="thread", idempotency_key="rs-1")
        self.assertEqual(ctx.exception.code, "event_reference_scope_violation")
        # 无权访问另一项目（DEVELOPER 非 PRJ-B）跨项目写边 → 404
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="thread", target_object_id=thread_b["thread_id"],
                relation="thread", idempotency_key="rs-2")
        self.assertEqual(ctx.exception.code, "not_found")
        # 读跨项目 → 404
        with self.assertRaises(DomainError) as ctx:
            self.events.list_event_references(self.developer, "PRJ-B")
        self.assertEqual(ctx.exception.code, "not_found")
        # 读不存在对象 → 404
        with self.assertRaises(DomainError) as ctx:
            self.events.list_event_references(
                self.developer, "PRJ-A", object_type="event", object_id="EVT-NOPE")
        self.assertEqual(ctx.exception.code, "not_found")

    def test_object_project_audit_revision_evidence(self) -> None:
        event = self._event(key="ev-obj")
        ref_audit = self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="audit", source_object_id="AUD-SEED",
            target_object_type="event", target_object_id=event["event_id"],
            relation="correlation", idempotency_key="obj-audit")
        self.assertTrue(ref_audit["ref_id"])
        ref_rev = self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="revision", source_object_id="REV-A",
            target_object_type="event", target_object_id=event["event_id"],
            relation="correlation", idempotency_key="obj-rev")
        self.assertTrue(ref_rev["ref_id"])
        evid = "sha256:" + "b" * 64
        ref_evid = self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="evidence", source_object_id=evid,
            target_object_type="event", target_object_id=event["event_id"],
            relation="evidence", idempotency_key="obj-evid")
        self.assertTrue(ref_evid["ref_id"])
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="evidence", source_object_id="evidence:oops",
                target_object_type="event", target_object_id=event["event_id"],
                relation="evidence", idempotency_key="obj-evid-bad")
        self.assertEqual(ctx.exception.code, "validation_error")
        self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="revision", source_object_id="REV-B",
                target_object_type="event", target_object_id=event["event_id"],
                relation="correlation", idempotency_key="obj-rev-x")
        self.assertEqual(ctx.exception.code, "not_found")

    def test_router_messages_thread_id(self) -> None:
        thread = self._thread(self.developer, key="rth-1")
        linked = self.router.enqueue_router_event(
            self.developer, project_id="PRJ-A",
            conversation_ref="channel:CHN-R", visibility_scope="channel_public",
            event_type="control", payload_ref="p", payload_sha256="a" * 64,
            idempotency_key="rt-ev-1", thread_id=thread["thread_id"])
        self.assertFalse(linked["deduped"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_thread_events WHERE event_id = ?",
                    (linked["event_id"],)),
            1)
        replay = self.router.enqueue_router_event(
            self.developer, project_id="PRJ-A",
            conversation_ref="channel:CHN-R", visibility_scope="channel_public",
            event_type="control", payload_ref="p", payload_sha256="a" * 64,
            idempotency_key="rt-ev-1", thread_id=thread["thread_id"])
        self.assertTrue(replay["deduped"])
        before = _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self.router.enqueue_router_event(
                self.developer, project_id="PRJ-A",
                conversation_ref="channel:CHN-R", visibility_scope="channel_public",
                event_type="control", payload_ref="p", payload_sha256="a" * 64,
                idempotency_key="rt-ev-2", thread_id="THR-NOPE")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox"), before)
        thread_b = self._thread(self.governor, project_id="PRJ-B", key="rtb-1")
        with self.assertRaises(DomainError) as ctx:
            self.router.enqueue_router_event(
                self.developer, project_id="PRJ-A",
                conversation_ref="channel:CHN-R", visibility_scope="channel_public",
                event_type="control", payload_ref="p", payload_sha256="a" * 64,
                idempotency_key="rt-ev-3", thread_id=thread_b["thread_id"])
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox"), before)
        with self.assertRaises(DomainError) as ctx:
            self.router.enqueue_router_event(
                self.governor, project_id="PRJ-A",
                conversation_ref="channel:CHN-R", visibility_scope="channel_public",
                event_type="control", payload_ref="p", payload_sha256="a" * 64,
                idempotency_key="rt-ev-4", thread_id=thread_b["thread_id"])
        self.assertEqual(ctx.exception.code, "thread_event_scope_violation")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox"), before)
        thread_private = self._thread(
            self.governor, project_id="PRJ-A", vis="personal_private",
            key="rtp-1")
        with self.assertRaises(DomainError) as ctx:
            self.router.enqueue_router_event(
                self.developer, project_id="PRJ-A",
                conversation_ref="channel:CHN-R", visibility_scope="channel_public",
                event_type="control", payload_ref="p", payload_sha256="a" * 64,
                idempotency_key="rt-ev-5",
                thread_id=thread_private["thread_id"])
        self.assertEqual(ctx.exception.code, "thread_event_scope_violation")

    def test_thread_idempotency_and_conflict(self) -> None:
        first = self.events.create_event_thread(
            self.developer, "PRJ-A", thread_key="idem-1", thread_kind="channel",
            visibility_scope="channel_public", idempotency_key="idem-k1")
        self.assertFalse(first["deduped"])
        replay = self.events.create_event_thread(
            self.developer, "PRJ-A", thread_key="idem-1", thread_kind="channel",
            visibility_scope="channel_public", idempotency_key="idem-k1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["thread_id"], first["thread_id"])
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_thread(
                self.developer, "PRJ-A", thread_key="idem-2",
                thread_kind="channel", visibility_scope="channel_public",
                idempotency_key="idem-k1")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_thread(
                self.developer, "PRJ-A", thread_key="idem-1",
                thread_kind="channel", visibility_scope="channel_public",
                idempotency_key="idem-k2")
        self.assertEqual(ctx.exception.code, "thread_key_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_subscription_permission_and_mandate(self) -> None:
        thread = self._thread(self.developer, key="sub-sec")
        with self.assertRaises(DomainError) as ctx:
            self.events.subscribe_thread(
                self.worker, thread["thread_id"],
                subscriber_actor_id="AGT-DEV", idempotency_key="sub-other")
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(DomainError) as ctx:
            self.events.subscribe_thread(
                self.developer, thread["thread_id"],
                subscriber_actor_id="AGT-WRK", mandate_id="MND-NOPE",
                idempotency_key="sub-mnd-x")
        self.assertEqual(ctx.exception.code, "event_subscription_forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(DomainError) as ctx:
            self.events.subscribe_thread(
                self.developer, thread["thread_id"],
                subscriber_actor_id="AGT-WRK", mandate_id="MND-B",
                idempotency_key="sub-mnd-b")
        self.assertEqual(ctx.exception.code, "event_subscription_forbidden")
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.rejected'"),
            2)
        restricted = self._thread(
            self.governor, project_id="PRJ-A", vis="restricted_test",
            key="sub-restricted")
        with self.assertRaises(DomainError) as ctx:
            self.events.get_event_thread(self.worker, restricted["thread_id"])
        self.assertEqual(ctx.exception.code, "not_found")
        with self.assertRaises(DomainError) as ctx:
            self.events.subscribe_thread(
                self.worker, restricted["thread_id"],
                subscriber_actor_id="AGT-WRK", idempotency_key="sub-restricted")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.message, "thread not found")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_subscriptions"
                    " WHERE thread_id = ?", (restricted["thread_id"],)),
            0)

    def test_unsubscribe_thread_path_mismatch(self) -> None:
        thread_a = self._thread(self.developer, key="unsub-a")
        thread_b = self._thread(self.developer, key="unsub-b")
        subscription = self.events.subscribe_thread(
            self.developer, thread_a["thread_id"],
            subscriber_actor_id="AGT-WRK", idempotency_key="unsub-sub")
        with self.assertRaises(DomainError) as ctx:
            self.events.unsubscribe_thread(
                self.developer, subscription["subscription_id"],
                thread_id=thread_b["thread_id"], idempotency_key="unsub-x")
        self.assertEqual(ctx.exception.code, "event_subscription_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        ok = self.events.unsubscribe_thread(
            self.developer, subscription["subscription_id"],
            thread_id=thread_a["thread_id"], idempotency_key="unsub-ok")
        self.assertEqual(ok["subscription"]["status"], "revoked")

    def test_scope_and_cycle_rejections_are_audited(self) -> None:
        event = self._event(key="aud-ev")
        thread_b = self._thread(self.governor, project_id="PRJ-B", key="aud-tb")
        before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = 'event.rejected'")
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.governor, event["event_id"], thread_b["thread_id"],
                idempotency_key="aud-link")
        self.assertEqual(ctx.exception.code, "thread_event_scope_violation")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.governor, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="thread",
                target_object_id=thread_b["thread_id"],
                relation="thread", idempotency_key="aud-ref")
        self.assertEqual(ctx.exception.code, "event_reference_scope_violation")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="event", target_object_id=event["event_id"],
                relation="causal", idempotency_key="aud-cycle")
        self.assertEqual(ctx.exception.code, "event_reference_cycle")
        after = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = 'event.rejected'")
        self.assertEqual(after - before, 3)

    def test_reference_uniform_404_message_and_worker_filter(self) -> None:
        event = self._event(key="uni-ev")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id="EVT-NOPE",
                target_object_type="event", target_object_id=event["event_id"],
                relation="correlation", idempotency_key="uni-src")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.message, "object not found")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="event", target_object_id="EVT-NOPE",
                relation="correlation", idempotency_key="uni-tgt")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.message, "object not found")

        restricted = self._thread(
            self.governor, project_id="PRJ-A", vis="restricted_test",
            key="uni-restricted")
        restricted_event = self._event(
            vis="restricted_test", ref="channel:CHN-R", key="uni-rev")
        self.events.link_event_thread(
            self.governor, restricted_event["event_id"],
            restricted["thread_id"], idempotency_key="uni-lnk")
        self.events.create_event_reference(
            self.governor, "PRJ-A",
            source_object_type="event",
            source_object_id=restricted_event["event_id"],
            target_object_type="thread",
            target_object_id=restricted["thread_id"],
            relation="thread", idempotency_key="uni-ref")
        worker_list = self.events.list_event_references(self.worker, "PRJ-A")
        self.assertEqual(worker_list["count"], 0)
        self.assertEqual(worker_list["references"], [])
        for viewer in (self.tester, self.project_lead, self.developer):
            listed = self.events.list_event_references(viewer, "PRJ-A")
            self.assertEqual(listed["count"], 1)
        with self.assertRaises(DomainError) as ctx:
            self.events.list_event_references(
                self.worker, "PRJ-A", object_type="thread",
                object_id=restricted["thread_id"])
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.message, "object not found")

    def test_write_entry_idempotency_keys(self) -> None:
        thread = self._thread(self.developer, key="idem-w")
        event = self._event(key="idem-ev")
        first = self.events.link_event_thread(
            self.developer, event["event_id"], thread["thread_id"],
            idempotency_key="idem-ln")
        self.assertTrue(first["linked"])
        self.assertFalse(first["deduped"])
        replay = self.events.link_event_thread(
            self.developer, event["event_id"], thread["thread_id"],
            idempotency_key="idem-ln")
        self.assertTrue(replay["linked"])
        self.assertTrue(replay["deduped"])
        other = self._thread(self.developer, key="idem-w2")
        before = _scalar(self.db_path,
                         "SELECT COUNT(*) FROM event_thread_events")
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.developer, event["event_id"], other["thread_id"],
                idempotency_key="idem-ln")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_thread_events"), before)
        duplicate = self.events.link_event_thread(
            self.developer, event["event_id"], thread["thread_id"],
            idempotency_key="idem-ln-2")
        self.assertFalse(duplicate["linked"])

        sub = self.events.subscribe_thread(
            self.developer, thread["thread_id"], subscriber_actor_id="AGT-WRK",
            idempotency_key="idem-sub")
        self.assertFalse(sub["deduped"])
        sub_replay = self.events.subscribe_thread(
            self.developer, thread["thread_id"], subscriber_actor_id="AGT-WRK",
            idempotency_key="idem-sub")
        self.assertTrue(sub_replay["deduped"])
        before_subs = _scalar(self.db_path,
                              "SELECT COUNT(*) FROM event_subscriptions")
        with self.assertRaises(DomainError) as ctx:
            self.events.subscribe_thread(
                self.developer, thread["thread_id"],
                subscriber_actor_id="AGT-TST", idempotency_key="idem-sub")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_subscriptions"), before_subs)

        revoked = self.events.unsubscribe_thread(
            self.developer, sub["subscription_id"],
            thread_id=thread["thread_id"], reason="r1",
            idempotency_key="idem-unsub")
        self.assertEqual(revoked["subscription"]["status"], "revoked")
        self.assertFalse(revoked["deduped"])
        revoked_replay = self.events.unsubscribe_thread(
            self.developer, sub["subscription_id"],
            thread_id=thread["thread_id"], reason="r1",
            idempotency_key="idem-unsub")
        self.assertTrue(revoked_replay["deduped"])
        with self.assertRaises(DomainError) as ctx:
            self.events.unsubscribe_thread(
                self.developer, sub["subscription_id"],
                thread_id=thread["thread_id"], reason="r2",
                idempotency_key="idem-unsub")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")

        ref = self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="event", source_object_id=event["event_id"],
            target_object_type="thread", target_object_id=thread["thread_id"],
            relation="thread", idempotency_key="idem-ref")
        self.assertFalse(ref["deduped"])
        ref_replay = self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="event", source_object_id=event["event_id"],
            target_object_type="thread", target_object_id=thread["thread_id"],
            relation="thread", idempotency_key="idem-ref")
        self.assertTrue(ref_replay["deduped"])
        before_refs = _scalar(self.db_path,
                              "SELECT COUNT(*) FROM event_references")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="thread",
                target_object_id=other["thread_id"],
                relation="thread", idempotency_key="idem-ref")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_references"), before_refs)

    def test_router_thread_link_cap_and_revoke_audit(self) -> None:
        thread = self._thread(self.developer, key="cap-t")
        before = _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self.router.enqueue_router_event(
                self.tester, project_id="PRJ-A",
                conversation_ref="channel:CHN-CAP",
                visibility_scope="channel_public", event_type="control",
                payload_ref="p", payload_sha256="d" * 64,
                idempotency_key="cap-ev", thread_id=thread["thread_id"])
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox"), before)
        legacy = self.router.enqueue_router_event(
            self.tester, project_id="PRJ-A",
            conversation_ref="channel:CHN-CAP",
            visibility_scope="channel_public", event_type="control",
            payload_ref="p", payload_sha256="d" * 64,
            idempotency_key="cap-ev-compat")
        self.assertTrue(legacy["event_id"])

        sub = self.events.subscribe_thread(
            self.developer, thread["thread_id"], subscriber_actor_id="AGT-WRK",
            idempotency_key="cap-sub")
        self.events.unsubscribe_thread(
            self.developer, sub["subscription_id"],
            thread_id=thread["thread_id"], reason="cap-reason",
            idempotency_key="cap-unsub")
        payload_row = _scalar(
            self.db_path,
            "SELECT payload_json FROM audit_events"
            " WHERE action = 'event.subscription.revoked'"
            " ORDER BY id DESC LIMIT 1")
        self.assertIsNotNone(payload_row)
        payload = json.loads(payload_row)
        self.assertEqual(payload["subscription_id"], sub["subscription_id"])
        self.assertEqual(payload["thread_id"], thread["thread_id"])
        self.assertEqual(payload["subscriber_actor_id"], "AGT-WRK")
        self.assertEqual(payload["reason"], "cap-reason")
        self.assertEqual(payload["status"], "revoked")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT object_type FROM audit_events"
                    " WHERE action = 'event.subscription.revoked'"),
            "event_subscription")

    def test_http_routes_and_rbac(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        try:
            dev_headers = {
                "Authorization": f"Bearer {_TOKENS['dev']}",
                "Idempotency-Key": "http-th-1",
            }
            created = client.post(
                "/api/v1/projects/PRJ-A/threads",
                json={"thread_key": "http-tk", "thread_kind": "channel",
                      "visibility_scope": "channel_public"},
                headers=dev_headers,
            )
            self.assertEqual(created.status_code, 200, created.text)
            thread_id = created.json()["thread"]["thread_id"]
            got = client.get(f"/api/v1/threads/{thread_id}", headers=dev_headers)
            self.assertEqual(got.status_code, 200, got.text)
            self.assertEqual(got.json()["thread"]["thread_id"], thread_id)
            missing = client.get("/api/v1/threads/THR-NOPE", headers=dev_headers)
            self.assertEqual(missing.status_code, 404, missing.text)
            worker_headers = {
                "Authorization": f"Bearer {_TOKENS['wrk']}",
                "Idempotency-Key": "http-w-1",
            }
            denied = client.post(
                "/api/v1/projects/PRJ-A/threads",
                json={"thread_key": "w-tk", "thread_kind": "channel",
                      "visibility_scope": "channel_public"},
                headers=worker_headers,
            )
            self.assertEqual(denied.status_code, 403, denied.text)
            self.assertEqual(denied.json()["error"]["code"], "forbidden")
            event = self._event(key="ev-http")
            linked = client.post(
                f"/api/v1/threads/{thread_id}/events",
                json={"event_id": event["event_id"]},
                headers={**dev_headers, "Idempotency-Key": "http-ln-1"},
            )
            self.assertEqual(linked.status_code, 200, linked.text)
            subscribed = client.post(
                f"/api/v1/threads/{thread_id}/subscriptions",
                json={"subscriber_actor_id": "AGT-WRK"},
                headers={**dev_headers, "Idempotency-Key": "http-sub-1"},
            )
            self.assertEqual(subscribed.status_code, 200, subscribed.text)
            subscription_id = subscribed.json()["subscription"]["subscription_id"]
            unsubscribed = client.request(
                "DELETE",
                f"/api/v1/threads/{thread_id}/subscriptions/{subscription_id}"
                "?reason=done",
                headers={**dev_headers, "Idempotency-Key": "http-unsub-1"},
            )
            self.assertEqual(unsubscribed.status_code, 200, unsubscribed.text)
            referenced = client.post(
                "/api/v1/projects/PRJ-A/references",
                json={"source_object_type": "event",
                      "source_object_id": event["event_id"],
                      "target_object_type": "thread",
                      "target_object_id": thread_id, "relation": "thread"},
                headers={**dev_headers, "Idempotency-Key": "http-ref-1"},
            )
            self.assertEqual(referenced.status_code, 200, referenced.text)
            listed = client.get(
                "/api/v1/projects/PRJ-A/references"
                f"?object_type=event&object_id={event['event_id']}",
                headers=dev_headers,
            )
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertGreaterEqual(listed.json()["count"], 1)
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
