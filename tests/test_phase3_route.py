"""P3-S2（P3-ROUTE）TDD 验收：Trigger fast/slow、Pass-through 与回流、防误派。

覆盖 §5.7 P3-ROUTE-POS-01..03 / NEG-01..03、`POST /events/{event_id}/route`
及 RBAC 403/404/409、终态投递不复活，并回归 P3-S1 的幂等顺序修复。
全部使用 tempfile SQLite，零仓库写入。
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
from control_plane.intent import classify_intent, submit_intent
from control_plane.intent_route import (
    IntentRoutePolicy,
    IntentRoutingService,
    SlowPathCandidate,
    SlowPathTimeout,
)
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient

_TS = "2026-12-08T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TOKENS = {
    "gov": "p3r-gov-token",
    "dev": "p3r-dev-token",
    "wrk": "p3r-wrk-token",
    "tst": "p3r-tst-token",
    "pm": "p3r-pm-token",
    "out": "p3r-out-token",
}
_HASHES = {key: hashlib.sha256(value.encode()).hexdigest() for key, value in _TOKENS.items()}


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
               'developer', '{_HASHES['pm']}', '{_TS}', '{_TS}', 1),
              ('AGT-OUT', 'Out', 'agent', 'worker_service', 'active',
               'worker_service', '{_HASHES['out']}', '{_TS}', '{_TS}', 1);
            INSERT INTO projects
              (id, name, description, status, created_at, updated_at, version)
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
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               created_at, updated_at)
            VALUES
              ('TSK-A', 'PRJ-A', 'A', 'A', 'normal', 'easy', '{_TS}', '{_TS}'),
              ('TSK-A2', 'PRJ-A', 'A2', 'A2', 'normal', 'easy', '{_TS}', '{_TS}'),
              ('TSK-B', 'PRJ-B', 'B', 'B', 'normal', 'easy', '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by, created_at,
               content_hash)
            VALUES
              ('REV-A', 'TSK-A', 1, 'A', 'A', 'AGT-DEV', '{_TS}', '{'a' * 64}'),
              ('REV-A2', 'TSK-A2', 1, 'A2', 'A2', 'AGT-DEV', '{_TS}', '{'c' * 64}'),
              ('REV-B', 'TSK-B', 1, 'B', 'B', 'AGT-DEV', '{_TS}', '{'b' * 64}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, root_mandate_id,
               granted_by_actor_id, human_grantor_id, allowed_actions_json,
               budget_envelope_json, status, created_at, updated_at,
               expires_at)
            VALUES
              ('MND-A', 'PRJ-A', 'TSK-A', 'REV-A', 'MND-A', 'AGT-GOV',
               'AGT-GOV', '[]', '{{}}', 'active', '{_TS}', '{_TS}', NULL),
              ('MND-EXPIRED', 'PRJ-A', 'TSK-A2', 'REV-A2', 'MND-EXPIRED',
               'AGT-GOV', 'AGT-GOV', '[]', '{{}}', 'active', '{_TS}', '{_TS}',
               '2000-01-01T00:00:00+00:00'),
              ('MND-B', 'PRJ-B', 'TSK-B', 'REV-B', 'MND-B', 'AGT-GOV',
               'AGT-GOV', '[]', '{{}}', 'active', '{_TS}', '{_TS}', NULL);
            INSERT INTO audit_events
              (audit_id, actor_type, actor_id, action, object_type, object_id,
               project_id, payload_json, created_at)
            VALUES
              ('AUD-SEED', 'developer', 'AGT-DEV', 'seed', 'seed', 'AGT-DEV',
               'PRJ-A', '{{}}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class _StubSlowPath:
    def __init__(self, candidate=None, error: Exception | None = None) -> None:
        self.candidate = candidate
        self.error = error
        self.calls = 0

    def propose(self, text: str) -> SlowPathCandidate:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.candidate


class Phase3RouteTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p3-route-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "route.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.router = RouterRuntimeService(self.database)
        self.events = EventRuntimeService(self.database)
        self.ledger = LedgerService(self.database)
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

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _thread(self, actor: ActorContext | None = None, *, project_id: str = "PRJ-A",
                vis: str = "channel_public", key: str = "tk-1"):
        actor = actor or self.developer
        return self.events.create_event_thread(
            actor, project_id, thread_key=key, thread_kind="channel",
            visibility_scope=vis, idempotency_key=f"th-{project_id}-{key}")

    def _event(self, *, project_id: str = "PRJ-A", vis: str = "channel_public",
               ref: str = "channel:CHN-1", key: str = "ev-1"):
        return self.router.enqueue_router_event(
            self.governor, project_id=project_id, conversation_ref=ref,
            visibility_scope=vis, event_type="control", payload_ref="p",
            payload_sha256="a" * 64, idempotency_key=f"{project_id}-{key}")

    def _link(self, event: dict, thread: dict, *, key: str = "ln-1"):
        return self.events.link_event_thread(
            self.governor, event["event_id"], thread["thread_id"],
            idempotency_key=key)

    def _subscribe(self, thread: dict, subscriber: str = "AGT-WRK",
                   *, mandate_id: str | None = None, key: str = "sub-1"):
        return self.events.subscribe_thread(
            self.developer, thread["thread_id"],
            subscriber_actor_id=subscriber, mandate_id=mandate_id,
            idempotency_key=key)

    def _route(self, event: dict, *, key: str = "rt-1", actor: ActorContext | None = None):
        actor = actor or self.developer
        return self.events.route_event(actor, event["event_id"], idempotency_key=key)

    # ------------------------------------------------------------------
    # P3-ROUTE-POS
    # ------------------------------------------------------------------
    def test_route_pos_01_pass_through_materializes_delivery(self) -> None:
        thread = self._thread(key="rt-pass")
        event = self._event(key="rt-pass-ev")
        self._link(event, thread, key="rt-pass-ln")
        subscription = self._subscribe(thread, key="rt-pass-sub")
        before_scope = _scalar(
            self.db_path, "SELECT scope_key FROM router_inbox WHERE event_id = ?",
            (event["event_id"],))
        before_seq = _scalar(
            self.db_path, "SELECT seq_id FROM router_inbox WHERE event_id = ?",
            (event["event_id"],))
        result = self._route(event, key="rt-pass-key")
        self.assertEqual(result["route_outcome"], "pass_through")
        self.assertFalse(result["deduped"])
        self.assertEqual(len(result["deliveries"]), 1)
        row = json.loads(json.dumps(result["deliveries"][0]))
        self.assertEqual(row["subscription_id"], subscription["subscription_id"])
        self.assertEqual(row["status"], "pending")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM event_deliveries"
                    " WHERE subscription_id = ? AND event_id = ?",
                    (subscription["subscription_id"], event["event_id"])),
            "pending")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT attempt_count FROM event_deliveries"
                    " WHERE subscription_id = ? AND event_id = ?",
                    (subscription["subscription_id"], event["event_id"])),
            0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT fencing_token FROM event_deliveries"
                    " WHERE subscription_id = ? AND event_id = ?",
                    (subscription["subscription_id"], event["event_id"])),
            0)
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.route.pass_through'"),
            1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT scope_key FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)),
            before_scope)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT seq_id FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)),
            before_seq)

    def test_route_pos_02_fallback_keeps_identity_and_no_deliveries(self) -> None:
        thread = self._thread(key="rt-fb")
        event = self._event(key="rt-fb-ev")
        self._link(event, thread, key="rt-fb-ln")
        before_scope = _scalar(
            self.db_path, "SELECT scope_key FROM router_inbox WHERE event_id = ?",
            (event["event_id"],))
        before_seq = _scalar(
            self.db_path, "SELECT seq_id FROM router_inbox WHERE event_id = ?",
            (event["event_id"],))
        result = self._route(event, key="rt-fb-key")
        self.assertEqual(result["route_outcome"], "fallback_to_router")
        self.assertEqual(result["deliveries"], [])
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT scope_key FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)),
            before_scope)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT seq_id FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)),
            before_seq)
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.route.fallback'"),
            1)

    def test_route_pos_03_discussion_and_query_never_create_tasks(self) -> None:
        tasks_before = _scalar(self.db_path, "SELECT COUNT(*) FROM tasks")
        budgets_before = _scalar(
            self.db_path, "SELECT COUNT(*) FROM task_budget_envelopes")
        status, body = submit_intent(
            self.ledger, self.developer, "PRJ-A", "我们讨论一下派单方案", "intent-disc")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "not_task")
        self.assertFalse(body["dispatch"])
        status, body = submit_intent(
            self.ledger, self.developer, "PRJ-A", "查询", "intent-query")
        self.assertEqual(status, 200)
        self.assertEqual(body["classification"], "query")
        self.assertFalse(body["dispatch"])
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM task_budget_envelopes"),
            budgets_before)

    # ------------------------------------------------------------------
    # P3-ROUTE-NEG
    # ------------------------------------------------------------------
    def test_route_neg_01_cross_project_and_overreach_subscription(self) -> None:
        thread_b = self._thread(self.governor, project_id="PRJ-B", key="rtb")
        with self.assertRaises(DomainError) as ctx:
            self._subscribe(thread_b, subscriber="AGT-WRK", key="rt-cross")
        self.assertEqual(ctx.exception.code, "not_found")
        thread = self._thread(key="rt-over")
        with self.assertRaises(DomainError) as ctx:
            self._subscribe(thread, subscriber="AGT-OUT", key="rt-over-sub")
        self.assertEqual(ctx.exception.code, "event_subscription_forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_subscriptions"
                    " WHERE subscriber_actor_id = 'AGT-OUT'"),
            0)

    def test_route_neg_02_revoked_and_paused_are_skipped(self) -> None:
        thread = self._thread(key="rt-rev")
        event = self._event(key="rt-rev-ev")
        self._link(event, thread, key="rt-rev-ln")
        sub_revoked = self._subscribe(thread, key="rt-rev-sub")
        self.events.unsubscribe_thread(
            self.developer, sub_revoked["subscription_id"],
            thread_id=thread["thread_id"], reason="done",
            idempotency_key="rt-rev-unsub")
        result = self._route(event, key="rt-rev-key")
        self.assertEqual(result["route_outcome"], "fallback_to_router")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 0)

        thread2 = self._thread(key="rt-pause")
        event2 = self._event(key="rt-pause-ev")
        self._link(event2, thread2, key="rt-pause-ln")
        sub_paused = self._subscribe(thread2, key="rt-pause-sub")
        _execute(self.db_path,
                 "UPDATE event_subscriptions SET status = 'paused'"
                 " WHERE subscription_id = ?",
                 (sub_paused["subscription_id"],))
        result = self._route(event2, key="rt-pause-key")
        self.assertEqual(result["route_outcome"], "fallback_to_router")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"
                    " WHERE event_id = ?", (event2["event_id"],)),
            0)

    def test_route_neg_03_ambiguity_falls_back_to_clarification(self) -> None:
        ambiguous = "派单：执行"
        self.assertEqual(classify_intent(ambiguous).kind, "clarification")
        stub = _StubSlowPath(error=SlowPathTimeout("timeout"))
        service = IntentRoutingService(
            self.ledger, slow_path=stub,
            policy=IntentRoutePolicy(allow_slow_path=True))
        tasks_before = _scalar(self.db_path, "SELECT COUNT(*) FROM tasks")
        status, body = service.submit(
            self.developer, "PRJ-A", ambiguous, "amb-1")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "clarification_required")
        self.assertEqual(body["reason_code"], "slow_path_timeout")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'intent.slow_path.fallback'"),
            1)

    def test_slow_path_not_invoked_without_project_access(self) -> None:
        for project_id, expected in (("PRJ-Z", 404), ("PRJ-B", 403)):
            stub = _StubSlowPath(candidate=SlowPathCandidate(
                kind="command",
                params={"title": "X", "goal": "Y", "acceptance": ["Z"]},
                confidence=0.99, reason_code="slow"))
            service = IntentRoutingService(
                self.ledger, slow_path=stub,
                policy=IntentRoutePolicy(allow_slow_path=True))
            accepted_before = _scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events"
                " WHERE action = 'intent.slow_path.accepted'")
            fallback_before = _scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events"
                " WHERE action = 'intent.slow_path.fallback'")
            status, _body = service.submit(
                self.developer, project_id, "派单：执行", f"deny-{project_id}")
            self.assertEqual(status, expected)
            self.assertEqual(stub.calls, 0)
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT COUNT(*) FROM audit_events"
                        " WHERE action = 'intent.slow_path.accepted'"),
                accepted_before)
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT COUNT(*) FROM audit_events"
                        " WHERE action = 'intent.slow_path.fallback'"),
                fallback_before)

    def test_worker_slow_candidate_writes_no_accepted_audit(self) -> None:
        stub = _StubSlowPath(candidate=SlowPathCandidate(
            kind="command",
            params={"title": "X", "goal": "Y", "acceptance": ["Z"]},
            confidence=0.99, reason_code="slow"))
        service = IntentRoutingService(
            self.ledger, slow_path=stub,
            policy=IntentRoutePolicy(allow_slow_path=True))
        tasks_before = _scalar(self.db_path, "SELECT COUNT(*) FROM tasks")
        accepted_before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events"
            " WHERE action = 'intent.slow_path.accepted'")
        with self.assertRaises(DomainError) as ctx:
            service.submit(self.worker, "PRJ-A", "派单：执行", "w-slow")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(stub.calls, 1)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'intent.slow_path.accepted'"),
            accepted_before)

    def test_slow_path_is_not_called_on_non_clarification(self) -> None:
        stub = _StubSlowPath(
            candidate=SlowPathCandidate(
                kind="command", params={
                    "title": "X", "goal": "Y", "acceptance": ["Z"]},
                confidence=0.99, reason_code="slow_command"))
        service = IntentRoutingService(
            self.ledger, slow_path=stub,
            policy=IntentRoutePolicy(allow_slow_path=True))
        service.submit(self.developer, "PRJ-A", "我们讨论一下派单方案", "disc-1")
        service.submit(self.developer, "PRJ-A", "查询", "query-1")
        self.assertEqual(stub.calls, 0)

    def test_slow_path_low_confidence_and_unavailable_fall_back(self) -> None:
        tasks_before = _scalar(self.db_path, "SELECT COUNT(*) FROM tasks")
        low = _StubSlowPath(candidate=SlowPathCandidate(
            kind="command",
            params={"title": "X", "goal": "Y", "acceptance": ["Z"]},
            confidence=0.1, reason_code="unsure"))
        service = IntentRoutingService(
            self.ledger, slow_path=low,
            policy=IntentRoutePolicy(allow_slow_path=True, min_confidence=0.6))
        status, body = service.submit(
            self.developer, "PRJ-A", "派单：执行", "low-1")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "clarification_required")
        self.assertEqual(body["reason_code"], "slow_path_low_confidence")

        broken = _StubSlowPath(error=RuntimeError("offline"))
        service = IntentRoutingService(
            self.ledger, slow_path=broken,
            policy=IntentRoutePolicy(allow_slow_path=True))
        status, body = service.submit(
            self.developer, "PRJ-A", "派单：执行", "broken-1")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "clarification_required")
        self.assertEqual(body["reason_code"], "slow_path_unavailable")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)

    def test_slow_candidate_reenters_unified_authorization(self) -> None:
        candidate = SlowPathCandidate(
            kind="command",
            params={"title": "Slow task", "goal": "G", "acceptance": ["A"]},
            confidence=0.95, reason_code="slow_command")
        service = IntentRoutingService(
            self.ledger, slow_path=_StubSlowPath(candidate),
            policy=IntentRoutePolicy(allow_slow_path=True))
        status, body = service.submit(
            self.developer, "PRJ-A", "派单：执行", "slow-ok")
        self.assertEqual(status, 200)
        self.assertEqual(body["classification"], "command")
        self.assertEqual(body["status"], "created")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT title FROM tasks WHERE id = ?",
                    (body["task"]["id"],)),
            "Slow task")
        tasks_before = _scalar(self.db_path, "SELECT COUNT(*) FROM tasks")
        with self.assertRaises(DomainError) as ctx:
            service.submit(self.worker, "PRJ-A", "派单：执行", "slow-worker")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before)

    def test_slow_invalid_or_escalating_candidate_is_rejected(self) -> None:
        truncated = _StubSlowPath(candidate=SlowPathCandidate(
            kind="command", params={"title": "X"}, confidence=0.99,
            reason_code="bad"))
        service = IntentRoutingService(
            self.ledger, slow_path=truncated,
            policy=IntentRoutePolicy(allow_slow_path=True))
        status, body = service.submit(
            self.developer, "PRJ-A", "派单：执行", "bad-1")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "clarification_required")
        self.assertEqual(body["reason_code"], "slow_path_invalid")

        escalating = _StubSlowPath(candidate=SlowPathCandidate(
            kind="command",
            params={"title": "X", "goal": "Y", "acceptance": ["Z"],
                    "actor_type": "supreme_governor"},
            confidence=0.99, reason_code="bad"))
        service = IntentRoutingService(
            self.ledger, slow_path=escalating,
            policy=IntentRoutePolicy(allow_slow_path=True))
        status, body = service.submit(
            self.developer, "PRJ-A", "派单：执行", "bad-2")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "clarification_required")
        self.assertEqual(body["reason_code"], "slow_path_invalid")

    # ------------------------------------------------------------------
    # route_event idempotency / terminal / RBAC / scope
    # ------------------------------------------------------------------
    def test_route_idempotency_and_conflict(self) -> None:
        thread = self._thread(key="rt-idem")
        event = self._event(key="rt-idem-ev")
        self._link(event, thread, key="rt-idem-ln")
        self._subscribe(thread, key="rt-idem-sub")
        first = self._route(event, key="rt-idem-key")
        self.assertFalse(first["deduped"])
        replay = self._route(event, key="rt-idem-key")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["route_outcome"], first["route_outcome"])
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 1)
        other = self._event(key="rt-idem-ev2")
        with self.assertRaises(DomainError) as ctx:
            self._route(other, key="rt-idem-key")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 1)

    def test_terminal_delivery_is_not_resurrected(self) -> None:
        for terminal in ("acked", "declined", "dead_letter"):
            thread = self._thread(key=f"rt-term-{terminal}")
            event = self._event(key=f"rt-term-ev-{terminal}")
            self._link(event, thread, key=f"rt-term-ln-{terminal}")
            sub = self._subscribe(thread, key=f"rt-term-sub-{terminal}")
            _execute(
                self.db_path,
                "INSERT INTO event_deliveries"
                " (delivery_id, event_id, subscription_id, project_id, status,"
                "  attempt_count, idempotency_key, claim_owner, claim_at,"
                "  lease_expires_at, next_retry_at, fencing_token,"
                "  last_error_code, created_at, updated_at, version)"
                " VALUES (?, ?, ?, 'PRJ-A', ?, 2, 'seed:key', NULL, NULL,"
                "  NULL, NULL, 3, NULL, ?, ?, 5)",
                (f"DLV-SEED-{terminal}", event["event_id"],
                 sub["subscription_id"], terminal, _TS, _TS))
            result = self._route(event, key=f"rt-term-key-{terminal}")
            self.assertEqual(result["route_outcome"], "fallback_to_router")
            self.assertEqual(result["deliveries"], [])
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT status FROM event_deliveries"
                        " WHERE delivery_id = ?", (f"DLV-SEED-{terminal}",)),
                terminal)
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT version FROM event_deliveries"
                        " WHERE delivery_id = ?", (f"DLV-SEED-{terminal}",)),
                5)
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT COUNT(*) FROM event_deliveries"
                        " WHERE event_id = ?", (event["event_id"],)),
                1)
            payload = json.loads(_scalar(
                self.db_path,
                "SELECT payload_json FROM audit_events"
                " WHERE action = 'event.route.fallback'"
                " ORDER BY rowid DESC LIMIT 1"))
            self.assertIn("scope_key", payload)
            self.assertIn("seq_id", payload)

        # one terminal subscription is skipped while a live one is still
        # delivered; the terminal row stays untouched
        thread = self._thread(key="rt-term-mix")
        event = self._event(key="rt-term-mix-ev")
        self._link(event, thread, key="rt-term-mix-ln")
        terminal_sub = self._subscribe(
            thread, subscriber="AGT-WRK", key="rt-term-mix-a")
        live_sub = self._subscribe(
            thread, subscriber="AGT-TST", key="rt-term-mix-b")
        _execute(
            self.db_path,
            "INSERT INTO event_deliveries"
            " (delivery_id, event_id, subscription_id, project_id, status,"
            "  attempt_count, idempotency_key, claim_owner, claim_at,"
            "  lease_expires_at, next_retry_at, fencing_token,"
            "  last_error_code, created_at, updated_at, version)"
            " VALUES ('DLV-MIX', ?, ?, 'PRJ-A', 'acked', 2, 'seed:mix',"
            "  NULL, NULL, NULL, NULL, 3, NULL, ?, ?, 5)",
            (event["event_id"], terminal_sub["subscription_id"], _TS, _TS))
        result = self._route(event, key="rt-term-mix-key")
        self.assertEqual(result["route_outcome"], "pass_through")
        self.assertEqual(len(result["deliveries"]), 1)
        self.assertEqual(
            result["deliveries"][0]["subscription_id"],
            live_sub["subscription_id"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM event_deliveries"
                    " WHERE delivery_id = 'DLV-MIX'"), "acked")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM event_deliveries"
                    " WHERE delivery_id = 'DLV-MIX'"), 5)

    def test_route_rbac_and_not_found(self) -> None:
        thread = self._thread(key="rt-rbac")
        event = self._event(key="rt-rbac-ev")
        self._link(event, thread, key="rt-rbac-ln")
        for denied in (self.worker, self.tester):
            with self.assertRaises(DomainError) as ctx:
                self._route(event, key=f"rt-rbac-{denied.actor_id}",
                            actor=denied)
            self.assertEqual(ctx.exception.code, "forbidden")
            self.assertEqual(ctx.exception.status_code, 403)
            # denied role probing a missing event id must hit 403 before 404
            with self.assertRaises(DomainError) as ctx:
                self._route({"event_id": "EVT-NOPE"},
                            key=f"rt-rbac-nope-{denied.actor_id}",
                            actor=denied)
            self.assertEqual(ctx.exception.code, "forbidden")
            self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(DomainError) as ctx:
            self._route({"event_id": "EVT-NOPE"}, key="rt-rbac-missing")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.message, "event not found")
        event_b = self._event(project_id="PRJ-B", key="rt-rbac-b")
        with self.assertRaises(DomainError) as ctx:
            self._route(event_b, key="rt-rbac-cross")
        self.assertEqual(ctx.exception.code, "not_found")

    def test_route_requires_idempotency_key(self) -> None:
        thread = self._thread(key="rt-key")
        event = self._event(key="rt-key-ev")
        self._link(event, thread, key="rt-key-ln")
        with self.assertRaises(DomainError) as ctx:
            self.events.route_event(
                self.developer, event["event_id"], idempotency_key="")
        self.assertEqual(ctx.exception.code, "idempotency_key_required")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_route_scope_and_eligibility_filters(self) -> None:
        # cross-project subscription: an unprivileged caller must see the
        # uniform 404 and leave no reject audit (no cross-project leakage)
        thread = self._thread(key="rt-scope")
        event = self._event(key="rt-scope-ev")
        self._link(event, thread, key="rt-scope-ln")
        _execute(
            self.db_path,
            "INSERT INTO event_subscriptions"
            " (subscription_id, thread_id, subscriber_actor_id, project_id,"
            "  visibility_scope, mandate_id, status, created_by, created_at,"
            "  updated_at, version)"
            " VALUES ('SUB-BAD', ?, 'AGT-WRK', 'PRJ-B', 'channel_public',"
            "  NULL, 'active', 'AGT-GOV', ?, ?, 1)",
            (thread["thread_id"], _TS, _TS))
        before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = 'event.rejected'")
        with self.assertRaises(DomainError) as ctx:
            self._route(event, key="rt-scope-key")
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.message, "event not found")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.rejected'"),
            before)

        # caller privileged on both projects -> explicit scope violation 422
        with self.assertRaises(DomainError) as ctx:
            self._route(event, key="rt-scope-key-gov", actor=self.governor)
        self.assertEqual(
            ctx.exception.code, "event_pass_through_scope_violation")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.rejected'"),
            before + 1)

        # expired mandate and lost membership -> skipped, fallback
        for suffix, inject in (
            ("mandate", lambda t: _execute(
                self.db_path,
                "INSERT INTO event_subscriptions"
                " (subscription_id, thread_id, subscriber_actor_id, project_id,"
                "  visibility_scope, mandate_id, status, created_by, created_at,"
                "  updated_at, version)"
                " VALUES (?, ?, 'AGT-WRK', 'PRJ-A', 'channel_public',"
                "  'MND-EXPIRED', 'active', 'AGT-GOV', ?, ?, 1)",
                (f"SUB-{suffix}", t["thread_id"], _TS, _TS))),
        ):
            t = self._thread(key=f"rt-elig-{suffix}")
            e = self._event(key=f"rt-elig-ev-{suffix}")
            self._link(e, t, key=f"rt-elig-ln-{suffix}")
            inject(t)
            result = self._route(e, key=f"rt-elig-key-{suffix}")
            self.assertEqual(result["route_outcome"], "fallback_to_router")
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT COUNT(*) FROM event_deliveries"
                        " WHERE event_id = ?", (e["event_id"],)),
                0)

        t2 = self._thread(key="rt-elig-lost")
        e2 = self._event(key="rt-elig-ev-lost")
        self._link(e2, t2, key="rt-elig-ln-lost")
        self._subscribe(t2, key="rt-elig-sub-lost")
        _execute(self.db_path,
                 "DELETE FROM project_memberships"
                 " WHERE project_id = 'PRJ-A' AND actor_id = 'AGT-WRK'")
        result = self._route(e2, key="rt-elig-key-lost")
        self.assertEqual(result["route_outcome"], "fallback_to_router")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"
                    " WHERE event_id = ?", (e2["event_id"],)),
            0)

    def test_restricted_test_is_not_passed_through_to_worker(self) -> None:
        thread = self._thread(self.governor, vis="restricted_test", key="rt-restricted")
        event = self._event(vis="restricted_test", ref="channel:CHN-R",
                            key="rt-restricted-ev")
        self._link(event, thread, key="rt-restricted-ln")
        self._subscribe(thread, subscriber="AGT-WRK", key="rt-restricted-sub")
        result = self._route(event, key="rt-restricted-key", actor=self.governor)
        self.assertEqual(result["route_outcome"], "fallback_to_router")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM event_deliveries"), 0)

    # ------------------------------------------------------------------
    # P3-S1 P2 regression: idempotency precedes 422 rejections
    # ------------------------------------------------------------------
    def test_p3s1_idempotency_precedes_scope_and_cycle_rejections(self) -> None:
        event = self._event(key="p2-ev")
        thread_a = self._thread(key="p2-ta")
        thread_b = self._thread(self.governor, project_id="PRJ-B", key="p2-tb")
        self.events.link_event_thread(
            self.governor, event["event_id"], thread_a["thread_id"],
            idempotency_key="p2-link")
        before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = 'event.rejected'")
        with self.assertRaises(DomainError) as ctx:
            self.events.link_event_thread(
                self.governor, event["event_id"], thread_b["thread_id"],
                idempotency_key="p2-link")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.rejected'"),
            before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_thread_events"
                    " WHERE thread_id = ?", (thread_b["thread_id"],)),
            0)

        self.events.create_event_reference(
            self.governor, "PRJ-A",
            source_object_type="event", source_object_id=event["event_id"],
            target_object_type="thread", target_object_id=thread_a["thread_id"],
            relation="thread", idempotency_key="p2-ref")
        before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = 'event.rejected'")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.governor, "PRJ-A",
                source_object_type="event", source_object_id=event["event_id"],
                target_object_type="thread",
                target_object_id=thread_b["thread_id"],
                relation="thread", idempotency_key="p2-ref")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.rejected'"),
            before)

        event_b = self._event(key="p2-ev-b")
        self.events.create_event_reference(
            self.developer, "PRJ-A",
            source_object_type="event", source_object_id=event["event_id"],
            target_object_type="event", target_object_id=event_b["event_id"],
            relation="causal", idempotency_key="p2-cycle")
        before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = 'event.rejected'")
        with self.assertRaises(DomainError) as ctx:
            self.events.create_event_reference(
                self.developer, "PRJ-A",
                source_object_type="event", source_object_id=event_b["event_id"],
                target_object_type="event",
                target_object_id=event["event_id"],
                relation="causal", idempotency_key="p2-cycle")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events"
                    " WHERE action = 'event.rejected'"),
            before)

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def test_http_route_endpoint_and_rbac(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        try:
            dev_headers = {"Authorization": f"Bearer {_TOKENS['dev']}"}
            thread = self._thread(key="http-rt")
            event = self._event(key="http-rt-ev")
            self._link(event, thread, key="http-rt-ln")
            self._subscribe(thread, key="http-rt-sub")
            routed = client.post(
                f"/api/v1/events/{event['event_id']}/route",
                headers={**dev_headers, "Idempotency-Key": "http-rt-1"})
            self.assertEqual(routed.status_code, 200, routed.text)
            self.assertEqual(routed.json()["route_outcome"], "pass_through")
            replay = client.post(
                f"/api/v1/events/{event['event_id']}/route",
                headers={**dev_headers, "Idempotency-Key": "http-rt-1"})
            self.assertEqual(replay.status_code, 200, replay.text)
            self.assertTrue(replay.json()["deduped"])
            missing = client.post(
                "/api/v1/events/EVT-NOPE/route",
                headers={**dev_headers, "Idempotency-Key": "http-rt-2"})
            self.assertEqual(missing.status_code, 404, missing.text)
            denied = client.post(
                f"/api/v1/events/{event['event_id']}/route",
                headers={"Authorization": f"Bearer {_TOKENS['wrk']}",
                         "Idempotency-Key": "http-rt-3"})
            self.assertEqual(denied.status_code, 403, denied.text)
            no_key = client.post(
                f"/api/v1/events/{event['event_id']}/route",
                headers=dev_headers)
            self.assertEqual(no_key.status_code, 422, no_key.text)
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
