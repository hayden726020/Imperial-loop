"""Phase 2 P2-S1 TDD 验收：Router 轻量队列/作用域隔离/原子领取/三态前置。

覆盖 P2-RTR-POS-01..03 / NEG-01..04 与 HTTP 正负向、RBAC。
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
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import ActorContext, DomainError
from tests.stage1.asgi_client import SyncASGIClient

_TS = "2026-12-07T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_GOV_TOKEN = "gov-token"
_GOV_TOKEN_HASH = hashlib.sha256(_GOV_TOKEN.encode()).hexdigest()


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


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES
              ('AGT-HUM', 'Hum', 'human', 'developer', 'active', 'developer', NULL, '{_TS}', '{_TS}', 1),
              ('AGT-WRK', 'Wrk', 'agent', 'worker_service', 'active', 'worker_service', NULL, '{_TS}', '{_TS}', 1),
              ('AGT-GOV', 'Gov', 'human', 'supreme_governor', 'active', 'supreme_governor', '{_GOV_TOKEN_HASH}', '{_TS}', '{_TS}', 1),
              ('PRJ', 'x', 'human', 'developer', 'active', 'developer', NULL, '{_TS}', '{_TS}', 1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A', 'A', '', 'active', '{_TS}', '{_TS}', 1),
              ('PRJ-B', 'B', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A', 'AGT-HUM', 'developer', 'AGT-HUM', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', '{_TS}');
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, created_at, updated_at)
            VALUES
              ('TASK-A1', 'PRJ-A', 'a1', 'g', 'P1', 'D1', '{_TS}', '{_TS}'),
              ('TASK-A2', 'PRJ-A', 'a2', 'g', 'P1', 'D1', '{_TS}', '{_TS}'),
              ('TASK-B1', 'PRJ-B', 'b1', 'g', 'P1', 'D1', '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class RouterInboxTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="imperial-p2-rit-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "router.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.runtime = RouterRuntimeService(self.database)
        self.human = ActorContext(actor_id="AGT-HUM", actor_type="developer", name="Hum")
        self.worker = ActorContext(actor_id="AGT-WRK", actor_type="worker_service", name="Wrk")
        self.governor = ActorContext(actor_id="AGT-GOV", actor_type="supreme_governor", name="Gov")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _enqueue_as(self, actor: ActorContext, key: str, *, project_id: str = "PRJ-A",
                    ref: str = "workbench:AGT-HUM", vis: str = "personal_private",
                    payload: str = "p-1", sender_actor_id: str | None = None,
                    permission_source: str | None = None, task_id: str | None = None,
                    reference_refs: list | None = None):
        return self.runtime.enqueue_router_event(
            actor,
            project_id=project_id,
            conversation_ref=ref,
            visibility_scope=vis,
            event_type="control",
            payload_ref=payload,
            payload_sha256="a" * 64,
            idempotency_key=key,
            sender_actor_id=sender_actor_id,
            permission_source=permission_source,
            task_id=task_id,
            reference_refs=reference_refs,
        )

    def _enqueue(self, key: str, *, project_id: str = "PRJ-A", ref: str = "workbench:AGT-HUM",
                 vis: str = "personal_private", payload: str = "p-1"):
        return self._enqueue_as(
            self.human, key, project_id=project_id, ref=ref, vis=vis, payload=payload
        )

    def test_pos_01_enqueue_seq_and_idempotent_replay(self) -> None:
        first = self._enqueue("k1")
        self.assertEqual(first["seq_id"], 1)
        replay = self._enqueue("k1")
        self.assertEqual(replay["event_id"], first["event_id"])
        self.assertTrue(replay["deduped"])
        second = self._enqueue("k2")
        self.assertEqual(second["seq_id"], 2)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM router_inbox"), 2
        )
        session_row = _scalar(
            self.db_path,
            "SELECT scope_key FROM router_scope_sessions WHERE router_session_id = ?",
            (first["router_session_id"],),
        )
        self.assertEqual(session_row, first["scope_key"])

    def test_neg_01_scope_validation(self) -> None:
        # channel:/conversation: are format-valid opaque refs in Phase 2 (§1.1.1):
        # they succeed without existence checks and must NOT bind execution_channels.
        ok_channel = self._enqueue("ok-chn", ref="channel:CHN-1")
        self.assertTrue(ok_channel["event_id"])
        ok_conv = self._enqueue("ok-conv", ref="conversation:CONV-1")
        self.assertTrue(ok_conv["event_id"])
        cases = [
            dict(ref="workbench:NOPE"),
            dict(ref="workbench:AGT-HUM:extra"),
            dict(ref="badkind:AGT-HUM"),
            dict(vis="public"),
            dict(ref="workbench:AGT-HUM/../x"),
        ]
        for kwargs in cases:
            with self.assertRaises(DomainError) as ctx:
                self._enqueue("bad", **kwargs)
            self.assertEqual(ctx.exception.code, "router_scope_invalid", kwargs)
        with self.assertRaises(DomainError) as ctx:
            self._enqueue("bad", project_id="PRJ-NOPE")
        self.assertEqual(ctx.exception.code, "router_scope_invalid")

    def test_neg_02_payload_invalid(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.runtime.enqueue_router_event(
                self.human, project_id="PRJ-A",
                conversation_ref="workbench:AGT-HUM",
                visibility_scope="personal_private",
                event_type="control", payload_ref="",
                payload_sha256="a" * 64, idempotency_key="x",
            )
        self.assertEqual(ctx.exception.code, "router_payload_ref_invalid")
        with self.assertRaises(DomainError) as ctx:
            self.runtime.enqueue_router_event(
                self.human, project_id="PRJ-A",
                conversation_ref="workbench:AGT-HUM",
                visibility_scope="personal_private",
                event_type="control", payload_ref="p",
                payload_sha256="A" * 64, idempotency_key="x",
            )
        self.assertEqual(ctx.exception.code, "router_payload_ref_invalid")

    def test_pos_02_busy_scope_batch_absorbs_pending(self) -> None:
        specs = [
            ("AGT-HUM", "developer:AGT-HUM", "TASK-A1", ["EVT-R1"]),
            ("AGT-WRK", "worker_service:AGT-WRK", "TASK-A2", []),
            ("AGT-GOV", "supreme_governor:AGT-GOV", None, ["EVT-R2", "EVT-R3"]),
            ("AGT-HUM", "developer:AGT-HUM", None, []),
            ("AGT-WRK", "worker_service:AGT-WRK", "TASK-A1", ["EVT-R4"]),
        ]
        scope_key = None
        for index, (sender, source, task_id, refs) in enumerate(specs):
            created = self._enqueue_as(
                self.governor, f"busy-{index}",
                sender_actor_id=sender, permission_source=source,
                task_id=task_id, reference_refs=refs,
            )
            scope_key = created["scope_key"]
        claimed = self.runtime.claim_router_inbox(
            self.governor, scope_keys=[scope_key], max_batch=10
        )
        items = claimed["items"]
        self.assertEqual(len(items), 5)
        self.assertTrue(claimed["batch_id"])
        self.assertEqual({item["batch_id"] for item in items}, {claimed["batch_id"]})
        for item, (sender, source, task_id, refs) in zip(items, specs):
            self.assertEqual(item["sender_actor_id"], sender)
            self.assertEqual(item["permission_source"], source)
            self.assertEqual(item["task_id"], task_id)
            self.assertEqual(item["reference_refs"], refs)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(DISTINCT batch_id) FROM router_inbox"), 1
        )

    def test_pos_03_reclaim_fencing_and_idempotent_completion(self) -> None:
        created = self._enqueue_as(
            self.governor, "p3", sender_actor_id="AGT-HUM",
            permission_source="developer:AGT-HUM",
        )
        scope_key = created["scope_key"]
        event_id = created["event_id"]
        first = self.runtime.claim_router_inbox(
            self.governor, scope_keys=[scope_key], lease_seconds=1
        )
        token1 = first["items"][0]["fencing_token"]
        self.assertEqual(token1, 1)
        self.assertEqual(first["items"][0]["attempt_count"], 1)
        _execute(
            self.db_path,
            "UPDATE router_inbox SET lease_expires_at = ? WHERE event_id = ?",
            ("2000-01-01T00:00:00+00:00", event_id),
        )
        second = self.runtime.claim_router_inbox(
            self.governor, scope_keys=[scope_key], lease_seconds=60
        )
        token2 = second["items"][0]["fencing_token"]
        self.assertEqual(token2, 2)
        self.assertEqual(second["items"][0]["attempt_count"], 2)
        with self.assertRaises(DomainError) as ctx:
            self.runtime.complete_router_event(
                self.governor, event_id=event_id, fencing_token=token1, status="done"
            )
        self.assertEqual(ctx.exception.code, "router_fencing_stale")
        self.assertEqual(
            _scalar(self.db_path, "SELECT status FROM router_inbox WHERE event_id = ?",
                    (event_id,)),
            "processing",
        )
        done = self.runtime.complete_router_event(
            self.governor, event_id=event_id, fencing_token=token2, status="done"
        )
        self.assertEqual(done["event"]["status"], "done")
        self.assertEqual(done["event"]["fencing_token"], token2)
        replay = self.runtime.complete_router_event(
            self.governor, event_id=event_id, fencing_token=token2, status="done"
        )
        self.assertEqual(replay["event"], done["event"])

    def test_neg_02_batch_authorization_is_per_message(self) -> None:
        high = self._enqueue_as(
            self.governor, "auth-high", sender_actor_id="AGT-HUM",
            permission_source="developer:AGT-HUM",
        )
        low = self._enqueue_as(
            self.governor, "auth-low", sender_actor_id="AGT-WRK",
            permission_source="worker_service:AGT-WRK",
        )
        claimed = self.runtime.claim_router_inbox(
            self.governor, scope_keys=[high["scope_key"]], max_batch=10
        )
        verdict = self.runtime.authorize_router_batch(
            self.governor, batch_id=claimed["batch_id"]
        )
        by_event = {item["event_id"]: item for item in verdict["items"]}
        self.assertTrue(by_event[high["event_id"]]["authorized"])
        self.assertEqual(by_event[high["event_id"]]["status"], "processing")
        self.assertFalse(by_event[low["event_id"]]["authorized"])
        self.assertEqual(by_event[low["event_id"]]["error_code"], "forbidden")
        self.assertEqual(by_event[low["event_id"]]["status"], "failed")
        self.assertEqual(
            _scalar(self.db_path, "SELECT status FROM router_inbox WHERE event_id = ?",
                    (high["event_id"],)),
            "processing",
        )
        self.assertEqual(
            _scalar(self.db_path, "SELECT status FROM router_inbox WHERE event_id = ?",
                    (low["event_id"],)),
            "failed",
        )
        self.assertEqual(
            _scalar(self.db_path, "SELECT last_error_code FROM router_inbox WHERE event_id = ?",
                    (low["event_id"],)),
            "forbidden",
        )
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events WHERE actor_id = ? AND action = ?",
                    ("AGT-WRK", "auth.forbidden")),
            1,
        )

    def test_neg_03_scope_violation_and_head_block(self) -> None:
        a = self._enqueue("a")
        self._enqueue("b")
        with self.assertRaises(DomainError) as ctx:
            self.runtime.claim_router_inbox(self.human, scope_keys=[a["scope_key"], "rk1/PRJ-B/x/y"])
        self.assertEqual(ctx.exception.code, "router_batch_scope_violation")
        claimed = self.runtime.claim_router_inbox(self.human, scope_keys=[a["scope_key"]])
        # head still unexpired processing -> 409, never bypass
        with self.assertRaises(DomainError) as ctx:
            self.runtime.claim_router_inbox(self.human, scope_keys=[a["scope_key"]])
        self.assertEqual(ctx.exception.code, "router_inbox_lease_conflict")
        token = claimed["items"][0]["fencing_token"]
        done = self.runtime.complete_router_event(
            self.human, event_id=a["event_id"], fencing_token=token, status="done"
        )
        self.assertEqual(done["event"]["status"], "done")
        replay = self.runtime.complete_router_event(
            self.human, event_id=a["event_id"], fencing_token=token, status="done"
        )
        self.assertEqual(replay["event"], done["event"])

    def test_neg_04_rbac_and_cross_project_404(self) -> None:
        # worker_service has a project membership in PRJ-A yet remains a
        # restricted identity for Router entry (§4.5).
        with self.assertRaises(DomainError) as ctx:
            self.runtime.enqueue_router_event(
                self.worker, project_id="PRJ-A",
                conversation_ref="workbench:AGT-WRK",
                visibility_scope="personal_private",
                event_type="control", payload_ref="p",
                payload_sha256="b" * 64, idempotency_key="w",
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events WHERE actor_id = ? AND action = ?",
                    ("AGT-WRK", "auth.forbidden")),
            1,
        )
        event = self._enqueue("a")
        with self.assertRaises(DomainError) as ctx:
            self.runtime.get_router_inbox_event(self.human, event["event_id"], project_id="PRJ-B")
        self.assertEqual(ctx.exception.code, "router_event_not_found")
        with self.assertRaises(DomainError) as ctx:
            self.runtime.get_router_inbox_event(self.human, "EVT-NOPE")
        self.assertEqual(ctx.exception.code, "router_event_not_found")
        with self.assertRaises(DomainError) as ctx:
            self.runtime.get_router_inbox_event(self.worker, event["event_id"])
        self.assertEqual(ctx.exception.code, "forbidden")

    def test_neg_05_task_scope_and_impersonation(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self._enqueue_as(self.governor, "t-cross", task_id="TASK-B1")
        self.assertEqual(ctx.exception.code, "router_scope_invalid")
        with self.assertRaises(DomainError) as ctx:
            self._enqueue_as(self.governor, "t-missing", task_id="TASK-NOPE")
        self.assertEqual(ctx.exception.code, "router_scope_invalid")
        ok = self._enqueue_as(self.governor, "t-ok", task_id="TASK-A1")
        self.assertEqual(ok["event"]["task_id"], "TASK-A1")
        with self.assertRaises(DomainError) as ctx:
            self._enqueue_as(
                self.human, "impersonate", sender_actor_id="AGT-GOV",
                permission_source="supreme_governor:AGT-GOV",
            )
        self.assertEqual(ctx.exception.code, "forbidden")

    def test_http_positive_negative_and_worker_rbac(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        try:
            headers = {"Authorization": f"Bearer {_GOV_TOKEN}",
                       "Idempotency-Key": "http-1"}
            created = client.post(
                "/api/v1/projects/PRJ-A/router/messages",
                json={
                    "conversation_ref": "workbench:AGT-HUM",
                    "visibility_scope": "personal_private",
                    "event_type": "control",
                    "payload_ref": "http-p",
                    "payload_sha256": "c" * 64,
                    "idempotency_key": "http-1",
                },
                headers=headers,
            )
            self.assertEqual(created.status_code, 200, created.text)
            body = created.json()["event"]
            got = client.get(
                f"/api/v1/router/inbox/{body['event_id']}",
                headers=headers,
            )
            self.assertEqual(got.status_code, 200, got.text)
            self.assertEqual(got.json()["event"]["event_id"], body["event_id"])
            missing = client.get(
                "/api/v1/router/inbox/EVT-NOPE", headers=headers
            )
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(missing.json()["error"]["code"], "router_event_not_found")
            bad = client.post(
                "/api/v1/projects/PRJ-A/router/messages",
                json={"conversation_ref": "bad", "visibility_scope": "personal_private",
                      "event_type": "control", "payload_ref": "p",
                      "payload_sha256": "d" * 64, "idempotency_key": "z"},
                headers=headers,
            )
            self.assertEqual(bad.status_code, 422, bad.text)
            self.assertEqual(bad.json()["error"]["code"], "router_scope_invalid")
            bad_payload = client.post(
                "/api/v1/projects/PRJ-A/router/messages",
                json={"conversation_ref": "workbench:AGT-HUM",
                      "visibility_scope": "personal_private",
                      "event_type": "control", "payload_ref": "",
                      "payload_sha256": "d" * 64, "idempotency_key": "zp"},
                headers=headers,
            )
            self.assertEqual(bad_payload.status_code, 422, bad_payload.text)
            self.assertEqual(bad_payload.json()["error"]["code"], "router_payload_ref_invalid")
            bad_visibility = client.post(
                "/api/v1/projects/PRJ-A/router/messages",
                json={"conversation_ref": "workbench:AGT-HUM",
                      "visibility_scope": "public",
                      "event_type": "control", "payload_ref": "p",
                      "payload_sha256": "d" * 64, "idempotency_key": "zv"},
                headers=headers,
            )
            self.assertEqual(bad_visibility.status_code, 422, bad_visibility.text)
            self.assertEqual(bad_visibility.json()["error"]["code"], "router_scope_invalid")

            worker_actor = client.post(
                "/api/v1/actors",
                json={"name": "Wrk", "actor_type": "worker_service"},
                headers=headers,
            )
            self.assertEqual(worker_actor.status_code, 200, worker_actor.text)
            worker_id = worker_actor.json()["actor"]["id"]
            worker_token = worker_actor.json()["token"]
            granted = client.post(
                "/api/v1/projects/PRJ-A/members",
                json={"actor_id": worker_id, "project_role": "worker_service"},
                headers={**headers, "Idempotency-Key": "http-member-1"},
            )
            self.assertEqual(granted.status_code, 200, granted.text)
            worker_headers = {
                "Authorization": f"Bearer {worker_token}",
                "Idempotency-Key": "http-worker-1",
            }
            denied_post = client.post(
                "/api/v1/projects/PRJ-A/router/messages",
                json={
                    "conversation_ref": "workbench:AGT-HUM",
                    "visibility_scope": "personal_private",
                    "event_type": "control",
                    "payload_ref": "worker-p",
                    "payload_sha256": "e" * 64,
                    "idempotency_key": "http-worker-1",
                },
                headers=worker_headers,
            )
            self.assertEqual(denied_post.status_code, 403, denied_post.text)
            self.assertEqual(denied_post.json()["error"]["code"], "forbidden")
            denied_get = client.get(
                f"/api/v1/router/inbox/{body['event_id']}",
                headers=worker_headers,
            )
            self.assertEqual(denied_get.status_code, 403, denied_get.text)
            self.assertEqual(denied_get.json()["error"]["code"], "forbidden")
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
