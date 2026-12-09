"""P3-S3（P3-DELIV）TDD 验收：持久投递、幂等消费、重试/死信、退回/受阻、背压与唤醒恢复。

覆盖 §5.7 P3-DELIV-POS-01..02 / NEG-01..04、§5.3 存在性探测防泄露、
4 条 ASGI HTTP 路由、waiting/blocked 挂起恢复与过期租约崩溃重领。
全部使用 tempfile SQLite，零仓库写入。
"""
from __future__ import annotations

import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import tempfile

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.events import EventRuntimeService
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient
from tests.test_phase3_route import (
    _MIGRATIONS,
    _TOKENS,
    _TS,
    _execute,
    _scalar,
    _seed,
)


def _deliveries(result: dict) -> list[dict]:
    return list(result.get("deliveries", []))


class Phase3DeliveryTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p3-deliv-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "deliv.db"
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

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _scenario(self, suffix: str, *, vis: str = "channel_public",
                  subscriber: str = "AGT-WRK", ref: str = "channel:CHN-1"):
        thread = self.events.create_event_thread(
            self.governor, "PRJ-A", thread_key=f"th-{suffix}",
            thread_kind="channel", visibility_scope=vis,
            idempotency_key=f"thk-{suffix}")
        event = self.router.enqueue_router_event(
            self.governor, project_id="PRJ-A", conversation_ref=ref,
            visibility_scope=vis, event_type="control", payload_ref="p",
            payload_sha256="a" * 64, idempotency_key=f"evk-{suffix}")
        self.events.link_event_thread(
            self.governor, event["event_id"], thread["thread_id"],
            idempotency_key=f"lnk-{suffix}")
        subscription = self.events.subscribe_thread(
            self.developer, thread["thread_id"],
            subscriber_actor_id=subscriber, idempotency_key=f"subk-{suffix}")
        routed = self.events.route_event(
            self.developer, event["event_id"], idempotency_key=f"rtk-{suffix}")
        return thread, event, subscription, routed

    def _scenario_two_events(self, suffix: str):
        thread = self.events.create_event_thread(
            self.governor, "PRJ-A", thread_key=f"th-{suffix}",
            thread_kind="channel", visibility_scope="channel_public",
            idempotency_key=f"thk-{suffix}")
        subscription = self.events.subscribe_thread(
            self.developer, thread["thread_id"],
            subscriber_actor_id="AGT-WRK", idempotency_key=f"subk-{suffix}")
        events = []
        for index in (1, 2):
            event = self.router.enqueue_router_event(
                self.governor, project_id="PRJ-A",
                conversation_ref="channel:CHN-1",
                visibility_scope="channel_public", event_type="control",
                payload_ref="p", payload_sha256="a" * 64,
                idempotency_key=f"evk-{suffix}-{index}")
            self.events.link_event_thread(
                self.governor, event["event_id"], thread["thread_id"],
                idempotency_key=f"lnk-{suffix}-{index}")
            self.events.route_event(
                self.developer, event["event_id"],
                idempotency_key=f"rtk-{suffix}-{index}")
            events.append(event)
        return thread, subscription, events

    def _claim(self, subscription: dict, *, max_batch: int = 10,
               lease_seconds: int = 60, actor: ActorContext | None = None):
        actor = actor or self.worker
        return self.events.claim_event_deliveries(
            actor, subscription_id=subscription["subscription_id"],
            max_batch=max_batch, lease_seconds=lease_seconds)

    def _ack(self, delivery_id: str, fencing_token: int, key: str,
             actor: ActorContext | None = None):
        actor = actor or self.worker
        return self.events.ack_event_delivery(
            actor, delivery_id, fencing_token=fencing_token,
            idempotency_key=key)

    def _fail(self, delivery_id: str, fencing_token: int, *,
              error_code: str = "boom", retryable: bool = True,
              blocked: bool = False, actor: ActorContext | None = None):
        actor = actor or self.worker
        return self.events.fail_event_delivery(
            actor, delivery_id, fencing_token=fencing_token,
            error_code=error_code, retryable=retryable, blocked=blocked)

    def _decline(self, delivery_id: str, fencing_token: int, key: str,
                 reason: str = "not applicable",
                 actor: ActorContext | None = None):
        actor = actor or self.worker
        return self.events.decline_event_delivery(
            actor, delivery_id, fencing_token=fencing_token,
            reason=reason, idempotency_key=key)

    def _delivery_status(self, delivery_id: str):
        return _scalar(
            self.db_path,
            "SELECT status FROM event_deliveries WHERE delivery_id = ?",
            (delivery_id,))

    def _delivery_version(self, delivery_id: str):
        return _scalar(
            self.db_path,
            "SELECT version FROM event_deliveries WHERE delivery_id = ?",
            (delivery_id,))

    def _delivery_row(self, delivery_id: str):
        conn = __import__("sqlite3").connect(str(self.db_path))
        try:
            conn.row_factory = __import__("sqlite3").Row
            return conn.execute(
                "SELECT * FROM event_deliveries WHERE delivery_id = ?",
                (delivery_id,)).fetchone()
        finally:
            conn.close()

    def _audit_count(self, action: str) -> int:
        return _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = ?", (action,))

    # ------------------------------------------------------------------
    # P3-DELIV-POS-01: repeated claim/delivery idempotency + fencing
    # ------------------------------------------------------------------
    def test_deliv_pos_01_repeated_claim_idempotent_and_fencing(self) -> None:
        _thread, _event, subscription, routed = self._scenario("pos01")
        delivery_id = routed["deliveries"][0]["delivery_id"]

        first = self._claim(subscription)
        self.assertEqual(len(_deliveries(first)), 1)
        self.assertEqual(first["deliveries"][0]["status"], "delivered")
        self.assertEqual(first["deliveries"][0]["attempt_count"], 1)
        self.assertEqual(first["deliveries"][0]["fencing_token"], 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"), 1)

        replay = self._claim(subscription)
        self.assertEqual(_deliveries(replay), [])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"), 1)

        acked = self._ack(delivery_id, 1, "ack-pos01")
        self.assertEqual(acked["status"], "acked")
        self.assertFalse(acked["deduped"])
        version_after_ack = self._delivery_version(delivery_id)

        replay_ack = self._ack(delivery_id, 1, "ack-pos01")
        self.assertTrue(replay_ack["deduped"])
        self.assertEqual(
            self._delivery_version(delivery_id), version_after_ack)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"), 1)

    # ------------------------------------------------------------------
    # P3-DELIV-POS-02: ordering restored by (scope_key, seq_id)
    # ------------------------------------------------------------------
    def test_deliv_pos_02_orders_by_scope_and_seq(self) -> None:
        _thread, subscription, events = self._scenario_two_events("pos02")
        result = self._claim(subscription, max_batch=10)
        deliveries = _deliveries(result)
        self.assertEqual(len(deliveries), 2)
        seqs = []
        for item in deliveries:
            seq = _scalar(
                self.db_path,
                "SELECT seq_id FROM router_inbox WHERE event_id = ?",
                (item["event_id"],))
            seqs.append(seq)
        self.assertEqual(seqs, sorted(seqs))
        self.assertLess(seqs[0], seqs[1])

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-01: bounded backpressure at subscription / scope
    # ------------------------------------------------------------------
    def test_deliv_neg_01_backpressure_and_recovery(self) -> None:
        thread = self.events.create_event_thread(
            self.governor, "PRJ-A", thread_key="th-neg01",
            thread_kind="channel", visibility_scope="channel_public",
            idempotency_key="thk-neg01")
        subscription = self.events.subscribe_thread(
            self.developer, thread["thread_id"],
            subscriber_actor_id="AGT-WRK", idempotency_key="subk-neg01")
        self.events.subscription_queue_limit = 1
        first_event = self.router.enqueue_router_event(
            self.governor, project_id="PRJ-A",
            conversation_ref="channel:CHN-BP1",
            visibility_scope="channel_public", event_type="control",
            payload_ref="p", payload_sha256="a" * 64,
            idempotency_key="evk-neg01-1")
        self.events.link_event_thread(
            self.governor, first_event["event_id"], thread["thread_id"],
            idempotency_key="lnk-neg01-1")
        first_route = self.events.route_event(
            self.developer, first_event["event_id"],
            idempotency_key="rtk-neg01-1")
        first_delivery = first_route["deliveries"][0]["delivery_id"]

        second_event = self.router.enqueue_router_event(
            self.governor, project_id="PRJ-A",
            conversation_ref="channel:CHN-BP1",
            visibility_scope="channel_public", event_type="control",
            payload_ref="p", payload_sha256="a" * 64,
            idempotency_key="evk-neg01-2")
        self.events.link_event_thread(
            self.governor, second_event["event_id"], thread["thread_id"],
            idempotency_key="lnk-neg01-2")
        with self.assertRaises(DomainError) as ctx:
            self.events.route_event(
                self.developer, second_event["event_id"],
                idempotency_key="rtk-neg01-2")
        self.assertEqual(ctx.exception.code, "event_backpressure_exceeded")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"
                    " WHERE event_id = ?", (second_event["event_id"],)), 0)

        # consuming the first delivery releases the backpressure
        claim = self._claim(subscription)
        self._ack(first_delivery, claim["deliveries"][0]["fencing_token"],
                  "ack-neg01")
        recovered = self.events.route_event(
            self.developer, second_event["event_id"],
            idempotency_key="rtk-neg01-2b")
        self.assertEqual(len(_deliveries(recovered)), 1)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-02: retry exhaustion to dead_letter
    # ------------------------------------------------------------------
    def test_deliv_neg_02_retry_exhaustion_dead_letter(self) -> None:
        _thread, _event, subscription, routed = self._scenario("neg02")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        self.events.max_delivery_attempts = 2

        first = self._claim(subscription)
        fencing = first["deliveries"][0]["fencing_token"]
        failed = self._fail(delivery_id, fencing, retryable=True)
        self.assertEqual(failed["status"], "failed")
        self.assertIsNotNone(
            _scalar(self.db_path,
                    "SELECT next_retry_at FROM event_deliveries"
                    " WHERE delivery_id = ?", (delivery_id,)))

        _execute(self.db_path,
                 "UPDATE event_deliveries SET next_retry_at = ?"
                 " WHERE delivery_id = ?",
                 ("2000-01-01T00:00:00+00:00", delivery_id))
        second = self._claim(subscription)
        fencing2 = second["deliveries"][0]["fencing_token"]
        self.assertGreater(fencing2, fencing)
        exhausted = self._fail(delivery_id, fencing2, retryable=True)
        self.assertEqual(exhausted["status"], "dead_letter")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT last_error_code FROM event_deliveries"
                    " WHERE delivery_id = ?", (delivery_id,)), "boom")
        self.assertGreaterEqual(
            self._audit_count("event.delivery.dead_letter"), 1)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-03: stale fencing / stale version -> 409 zero writes
    # ------------------------------------------------------------------
    def test_deliv_neg_03_stale_fencing_rejected(self) -> None:
        _thread, _event, subscription, routed = self._scenario("neg03")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        version = claim["deliveries"][0]["version"]

        with self.assertRaises(DomainError) as ctx:
            self._ack(delivery_id, fencing + 1, "ack-neg03-stale")
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self._delivery_status(delivery_id), "delivered")
        self.assertEqual(self._delivery_version(delivery_id), version)

        acked = self._ack(delivery_id, fencing, "ack-neg03-ok")
        self.assertEqual(acked["status"], "acked")
        version_after_ack = self._delivery_version(delivery_id)
        replay_same = self._ack(delivery_id, fencing, "ack-neg03-ok")
        self.assertTrue(replay_same["deduped"])
        self.assertEqual(
            self._delivery_version(delivery_id), version_after_ack)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-04: decline falls back to router, identity preserved
    # ------------------------------------------------------------------
    def test_deliv_neg_04_decline_falls_back_to_router(self) -> None:
        _thread, event, subscription, routed = self._scenario("neg04")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        before_scope = _scalar(
            self.db_path, "SELECT scope_key FROM router_inbox WHERE event_id = ?",
            (event["event_id"],))
        before_seq = _scalar(
            self.db_path, "SELECT seq_id FROM router_inbox WHERE event_id = ?",
            (event["event_id"],))
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        declined = self._decline(delivery_id, fencing, "dec-neg04", "no fit")
        self.assertEqual(declined["status"], "declined")
        self.assertEqual(declined["route_outcome"], "fallback_to_router")
        self.assertEqual(self._delivery_status(delivery_id), "declined")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT scope_key FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)), before_scope)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT seq_id FROM router_inbox WHERE event_id = ?",
                    (event["event_id"],)), before_seq)
        self.assertGreaterEqual(
            self._audit_count("event.delivery.declined"), 1)
        self.assertGreaterEqual(
            self._audit_count("event.route.fallback"), 1)

    # ------------------------------------------------------------------
    # §5.3: role precheck (403) before object existence (404)
    # ------------------------------------------------------------------
    def test_deliv_denied_before_subscription_probe(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.events.claim_event_deliveries(
                self.tester, subscription_id="SUB-NOPE", max_batch=10,
                lease_seconds=60)
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

        with self.assertRaises(DomainError) as ctx:
            self.events.claim_event_deliveries(
                self.worker, subscription_id="SUB-NOPE", max_batch=10,
                lease_seconds=60)
        self.assertEqual(ctx.exception.code, "event_subscription_not_found")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_deliv_worker_cannot_claim_other_subscription(self) -> None:
        thread, _event, subscription, _routed = self._scenario(
            "worker-own", subscriber="AGT-TST")
        with self.assertRaises(DomainError) as ctx:
            self._claim(subscription, actor=self.worker)
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

    # ------------------------------------------------------------------
    # dynamic wake-up: waiting suspend + resume
    # ------------------------------------------------------------------
    def test_deliv_waiting_suspend_and_resume(self) -> None:
        _thread, _event, subscription, _routed = self._scenario("wait")
        suspended = self.events.suspend_event_deliveries(
            self.worker, subscription_id=subscription["subscription_id"],
            reason="no environment")
        self.assertEqual(suspended["suspended"], True)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"
                    " WHERE status = 'waiting'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT attempt_count FROM event_deliveries"), 0)
        self.assertEqual(self._claim(subscription)["deliveries"], [])

        resumed = self.events.resume_event_deliveries(
            self.worker, subscription_id=subscription["subscription_id"])
        self.assertEqual(resumed["resumed"], True)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"
                    " WHERE status = 'pending'"), 1)
        claim = self._claim(subscription)
        self.assertEqual(len(claim["deliveries"]), 1)

    # ------------------------------------------------------------------
    # subscriber loss during claim -> blocked, resume re-pends
    # ------------------------------------------------------------------
    def test_deliv_blocked_on_subscriber_loss_and_resume(self) -> None:
        _thread, _event, subscription, _routed = self._scenario("block")
        _execute(self.db_path,
                 "DELETE FROM project_memberships"
                 " WHERE project_id = 'PRJ-A' AND actor_id = 'AGT-WRK'")
        claim = self._claim(subscription, actor=self.developer)
        self.assertEqual(claim["deliveries"], [])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM event_deliveries"), "blocked")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT last_error_code FROM event_deliveries"),
            "event_subscription_forbidden")

        _execute(self.db_path,
                 "INSERT INTO project_memberships"
                 " (project_id, actor_id, project_role, granted_by, created_at)"
                 " VALUES ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', ?)",
                 (_TS,))
        self.events.resume_event_deliveries(
            self.developer, subscription_id=subscription["subscription_id"])
        claim2 = self._claim(subscription, actor=self.developer)
        self.assertEqual(len(claim2["deliveries"]), 1)

    # ------------------------------------------------------------------
    # crashed consumer: expired lease re-claim
    # ------------------------------------------------------------------
    def test_deliv_expired_lease_reclaim(self) -> None:
        _thread, _event, subscription, _routed = self._scenario("lease")
        first = self._claim(subscription, lease_seconds=60)
        delivery_id = first["deliveries"][0]["delivery_id"]
        self.assertEqual(first["deliveries"][0]["attempt_count"], 1)
        _execute(self.db_path,
                 "UPDATE event_deliveries SET lease_expires_at = ?"
                 " WHERE delivery_id = ?",
                 ("2000-01-01T00:00:00+00:00", delivery_id))
        second = self._claim(subscription)
        self.assertEqual(len(second["deliveries"]), 1)
        self.assertEqual(second["deliveries"][0]["attempt_count"], 2)
        self.assertGreater(
            second["deliveries"][0]["fencing_token"],
            first["deliveries"][0]["fencing_token"])

    # ------------------------------------------------------------------
    # R2 helpers: independent thread/event/subscription builders
    # ------------------------------------------------------------------
    def _thread(self, key: str, *, vis: str = "channel_public",
                project_id: str = "PRJ-A", actor: ActorContext | None = None):
        return self.events.create_event_thread(
            actor or self.governor, project_id, thread_key=f"r2-{key}",
            thread_kind="channel", visibility_scope=vis,
            idempotency_key=f"r2-th-{project_id}-{key}")

    def _event(self, key: str, *, project_id: str = "PRJ-A",
               vis: str = "channel_public", ref: str = "channel:CHN-R2",
               actor: ActorContext | None = None):
        return self.router.enqueue_router_event(
            actor or self.governor, project_id=project_id,
            conversation_ref=ref, visibility_scope=vis, event_type="control",
            payload_ref="p", payload_sha256="a" * 64,
            idempotency_key=f"r2-ev-{project_id}-{key}")

    def _link(self, event: dict, thread: dict, key: str,
              actor: ActorContext | None = None):
        return self.events.link_event_thread(
            actor or self.governor, event["event_id"], thread["thread_id"],
            idempotency_key=f"r2-ln-{key}")

    def _subscribe(self, thread: dict, subscriber: str = "AGT-WRK",
                   key: str = "s", actor: ActorContext | None = None):
        return self.events.subscribe_thread(
            actor or self.developer, thread["thread_id"],
            subscriber_actor_id=subscriber,
            idempotency_key=f"r2-sub-{key}")

    def _route(self, event: dict, key: str,
               actor: ActorContext | None = None):
        return self.events.route_event(
            actor or self.developer, event["event_id"],
            idempotency_key=f"r2-rt-{key}")

    # ------------------------------------------------------------------
    # P3-DELIV-POS-01 (R2): different-key ack replay is a zero-side-effect
    # dedupe; same-key different-payload is an idempotency conflict.
    # ------------------------------------------------------------------
    def test_deliv_pos_01_acked_replay_with_new_key_deduped(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-ack-replay")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        first = self._ack(delivery_id, fencing, "r2-ack-replay-k1")
        self.assertEqual(first["status"], "acked")
        version_after = self._delivery_version(delivery_id)
        audit_after = self._audit_count("event.delivery.acked")
        replay = self._ack(delivery_id, fencing, "r2-ack-replay-k2")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["status"], "acked")
        self.assertEqual(self._delivery_version(delivery_id), version_after)
        self.assertEqual(
            self._audit_count("event.delivery.acked"), audit_after)

    def test_deliv_pos_01_ack_idempotency_conflict(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-ack-conf")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        self._ack(delivery_id, fencing, "r2-ack-conf-key")
        with self.assertRaises(DomainError) as ctx:
            self.events.ack_event_delivery(
                self.worker, delivery_id, fencing_token=fencing,
                idempotency_key="r2-ack-conf-key", expected_version=999)
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    # ------------------------------------------------------------------
    # P3-DELIV-POS-01 (R2): a terminal delivery is never revived; a new
    # delivery for the same subscription needs a new event_id; a declined
    # event can still route to a different subscription.
    # ------------------------------------------------------------------
    def test_deliv_pos_01_terminal_not_revived_on_reroute(self) -> None:
        thread, event, subscription, routed = self._scenario("r2-terminal")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        self._ack(delivery_id, fencing, "r2-terminal-ack")
        status_before = self._delivery_status(delivery_id)
        version_before = self._delivery_version(delivery_id)
        rerouted = self.events.route_event(
            self.developer, event["event_id"],
            idempotency_key="r2-terminal-route2")
        self.assertEqual(rerouted["route_outcome"], "fallback_to_router")
        self.assertEqual(rerouted["deliveries"], [])
        self.assertEqual(self._delivery_status(delivery_id), status_before)
        self.assertEqual(self._delivery_version(delivery_id), version_before)

        new_event = self._event("r2-terminal-ev2")
        self._link(new_event, thread, "r2-terminal-ln2")
        rerouted_new = self._route(new_event, "r2-terminal-rt-new")
        self.assertEqual(len(_deliveries(rerouted_new)), 1)
        new_delivery_id = rerouted_new["deliveries"][0]["delivery_id"]
        self.assertNotEqual(new_delivery_id, delivery_id)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT event_id FROM event_deliveries"
                    " WHERE delivery_id = ?", (new_delivery_id,)),
            new_event["event_id"])

    def test_deliv_pos_01_declined_event_routes_to_other_subscription(
            self) -> None:
        thread = self._thread("r2-two-sub")
        sub1 = self._subscribe(thread, "AGT-WRK", "r2-two-sub-a")
        sub2 = self._subscribe(thread, "AGT-TST", "r2-two-sub-b")
        event = self._event("r2-two-sub-ev")
        self._link(event, thread, "r2-two-sub-ln")
        routed = self._route(event, "r2-two-sub-rt")
        self.assertEqual(len(_deliveries(routed)), 2)
        by_sub = {d["subscription_id"]: d for d in _deliveries(routed)}
        delivery1 = by_sub[sub1["subscription_id"]]["delivery_id"]
        claim = self._claim(sub1)
        fencing = claim["deliveries"][0]["fencing_token"]
        self._decline(delivery1, fencing, "r2-two-sub-dec")
        status1 = self._delivery_status(delivery1)
        version1 = self._delivery_version(delivery1)
        rerouted = self._route(event, "r2-two-sub-rt2")
        rerouted_subs = [d["subscription_id"]
                         for d in _deliveries(rerouted)]
        self.assertIn(sub2["subscription_id"], rerouted_subs)
        self.assertNotIn(sub1["subscription_id"], rerouted_subs)
        self.assertEqual(self._delivery_status(delivery1), status1)
        self.assertEqual(self._delivery_version(delivery1), version1)

    # ------------------------------------------------------------------
    # P3-DELIV-POS-02 (R2): out-of-order arrival is restored by
    # (scope_key, seq_id); an unexpired head-of-line lease blocks later seqs.
    # ------------------------------------------------------------------
    def test_deliv_pos_02_out_of_order_route_restores_seq_order(self) -> None:
        thread = self._thread("r2-ooo")
        subscription = self._subscribe(thread, "AGT-WRK", "r2-ooo-sub")
        first = self._event("r2-ooo-1")
        second = self._event("r2-ooo-2")
        self._link(second, thread, "r2-ooo-ln2")
        self._route(second, "r2-ooo-rt2")
        self._link(first, thread, "r2-ooo-ln1")
        self._route(first, "r2-ooo-rt1")
        claimed = self._claim(subscription, max_batch=10)
        deliveries = _deliveries(claimed)
        self.assertEqual(len(deliveries), 2)
        seqs = [
            _scalar(self.db_path,
                    "SELECT seq_id FROM router_inbox WHERE event_id = ?",
                    (item["event_id"],))
            for item in deliveries
        ]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(
            seqs[0],
            _scalar(self.db_path,
                    "SELECT seq_id FROM router_inbox WHERE event_id = ?",
                    (first["event_id"],)))

    def test_deliv_pos_02_head_of_line_lease_blocks_later_seq(self) -> None:
        thread = self._thread("r2-hol")
        subscription = self._subscribe(thread, "AGT-WRK", "r2-hol-sub")
        first = self._event("r2-hol-1")
        second = self._event("r2-hol-2")
        self._link(first, thread, "r2-hol-ln1")
        self._route(first, "r2-hol-rt1")
        self._link(second, thread, "r2-hol-ln2")
        self._route(second, "r2-hol-rt2")
        first_claim = self._claim(subscription, max_batch=1)
        self.assertEqual(len(_deliveries(first_claim)), 1)
        second_claim = self._claim(subscription, max_batch=10)
        self.assertEqual(_deliveries(second_claim), [])
        seq2_delivery = _scalar(
            self.db_path,
            "SELECT delivery_id FROM event_deliveries WHERE event_id = ?",
            (second["event_id"],))
        self.assertEqual(self._delivery_status(seq2_delivery), "pending")

    def test_deliv_pos_02_ack_newer_seq_rejects_older_with_audit(self) -> None:
        thread = self._thread("r2-ackorder")
        subscription = self._subscribe(thread, "AGT-WRK", "r2-ackorder-sub")
        first = self._event("r2-ackorder-1")
        second = self._event("r2-ackorder-2")
        for event, key in ((first, "1"), (second, "2")):
            self._link(event, thread, f"r2-ackorder-ln{key}")
            self._route(event, f"r2-ackorder-rt{key}")
        claimed = self._claim(subscription, max_batch=10)
        by_event = {d["event_id"]: d for d in _deliveries(claimed)}
        delivery1 = by_event[first["event_id"]]["delivery_id"]
        delivery2 = by_event[second["event_id"]]["delivery_id"]
        self._ack(delivery2, by_event[second["event_id"]]["fencing_token"],
                  "r2-ackorder-ack2")
        rejected_before = self._audit_count("event.rejected")
        status1 = self._delivery_status(delivery1)
        version1 = self._delivery_version(delivery1)
        with self.assertRaises(DomainError) as ctx:
            self._ack(delivery1, by_event[first["event_id"]]["fencing_token"],
                      "r2-ackorder-ack1")
        self.assertEqual(
            ctx.exception.code, "event_delivery_stale_version")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self._delivery_status(delivery1), status1)
        self.assertEqual(self._delivery_version(delivery1), version1)
        self.assertGreaterEqual(
            self._audit_count("event.rejected"), rejected_before + 1)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-01 (R2): scope-level backpressure across subscriptions.
    # ------------------------------------------------------------------
    def test_deliv_neg_01_scope_backpressure_across_subscriptions(self) -> None:
        self.events.scope_queue_limit = 1
        self.events.subscription_queue_limit = 10
        thread1 = self._thread("r2-bp-1")
        sub1 = self._subscribe(thread1, "AGT-WRK", "r2-bp-1")
        event1 = self._event("r2-bp-1", ref="channel:CHN-R2BP")
        self._link(event1, thread1, "r2-bp-1")
        routed1 = self._route(event1, "r2-bp-1")
        self.assertEqual(len(_deliveries(routed1)), 1)

        thread2 = self._thread("r2-bp-2")
        sub2 = self._subscribe(thread2, "AGT-TST", "r2-bp-2")
        event2 = self._event("r2-bp-2", ref="channel:CHN-R2BP")
        self._link(event2, thread2, "r2-bp-2")
        rejected_before = self._audit_count("event.rejected")
        with self.assertRaises(DomainError) as ctx:
            self._route(event2, "r2-bp-2")
        self.assertEqual(ctx.exception.code, "event_backpressure_exceeded")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertGreaterEqual(
            self._audit_count("event.rejected"), rejected_before + 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries WHERE event_id = ?",
                    (event2["event_id"],)), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries WHERE event_id = ?",
                    (event1["event_id"],)), 1)

        claim = self._claim(sub1)
        self._ack(routed1["deliveries"][0]["delivery_id"],
                  claim["deliveries"][0]["fencing_token"], "r2-bp-1-ack")
        recovered = self._route(event2, "r2-bp-2b")
        self.assertEqual(len(_deliveries(recovered)), 1)
        self.assertEqual(
            recovered["deliveries"][0]["subscription_id"],
            sub2["subscription_id"])

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-02 (R2): non-retryable first failure is a dead letter;
    # blocked can be explicitly promoted to dead_letter.
    # ------------------------------------------------------------------
    def test_deliv_neg_02_retryable_false_immediate_dead_letter(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-noretry")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        failed = self._fail(delivery_id, fencing, retryable=False)
        self.assertEqual(failed["status"], "dead_letter")
        self.assertEqual(self._delivery_status(delivery_id), "dead_letter")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT last_error_code FROM event_deliveries"
                    " WHERE delivery_id = ?", (delivery_id,)), "boom")
        self.assertGreaterEqual(
            self._audit_count("event.delivery.dead_letter"), 1)

    def test_deliv_neg_02_blocked_then_dead_letter(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-b2d")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        blocked = self._fail(delivery_id, fencing, error_code="blocked",
                             blocked=True)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(self._delivery_status(delivery_id), "blocked")
        self.assertGreaterEqual(
            self._audit_count("event.delivery.blocked"), 1)
        dead = self.events.dead_letter_blocked_delivery(
            self.worker, delivery_id, error_code="give-up")
        self.assertEqual(dead["status"], "dead_letter")
        self.assertEqual(self._delivery_status(delivery_id), "dead_letter")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT last_error_code FROM event_deliveries"
                    " WHERE delivery_id = ?", (delivery_id,)), "give-up")
        self.assertGreaterEqual(
            self._audit_count("event.delivery.dead_letter"), 1)
        rejected_before = self._audit_count("event.rejected")
        with self.assertRaises(DomainError) as ctx:
            self.events.dead_letter_blocked_delivery(
                self.worker, delivery_id, error_code="again")
        self.assertEqual(
            ctx.exception.code, "event_delivery_stale_version")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertGreaterEqual(
            self._audit_count("event.rejected"), rejected_before + 1)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-03 (R2): stale fencing/version rejections are audited.
    # ------------------------------------------------------------------
    def test_deliv_neg_03_stale_fencing_audited(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-stale-audit")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        version = claim["deliveries"][0]["version"]
        rejected_before = self._audit_count("event.rejected")
        with self.assertRaises(DomainError) as ctx:
            self._ack(delivery_id, fencing + 1, "r2-stale-ack")
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        with self.assertRaises(DomainError) as ctx:
            self._fail(delivery_id, fencing + 1)
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        with self.assertRaises(DomainError) as ctx:
            self._decline(delivery_id, fencing + 1, "r2-stale-dec")
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        self.assertGreaterEqual(
            self._audit_count("event.rejected"), rejected_before + 3)
        self.assertEqual(self._delivery_status(delivery_id), "delivered")
        self.assertEqual(self._delivery_version(delivery_id), version)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-04 (R2): decline requires the current claim owner.
    # ------------------------------------------------------------------
    def test_deliv_neg_04_decline_non_owner_forbidden(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-dec-owner")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        claim = self._claim(subscription)
        fencing = claim["deliveries"][0]["fencing_token"]
        with self.assertRaises(DomainError) as ctx:
            self._decline(delivery_id, fencing, "r2-dec-owner",
                          actor=self.developer)
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self._delivery_status(delivery_id), "delivered")

    # ------------------------------------------------------------------
    # recovery: expired lease re-claim invalidates the old fencing token.
    # ------------------------------------------------------------------
    def test_deliv_expired_lease_old_fencing_audited(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-lease-old")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        first = self._claim(subscription, lease_seconds=60)
        fencing1 = first["deliveries"][0]["fencing_token"]
        _execute(self.db_path,
                 "UPDATE event_deliveries SET lease_expires_at = ?"
                 " WHERE delivery_id = ?",
                 ("2000-01-01T00:00:00+00:00", delivery_id))
        second = self._claim(subscription)
        fencing2 = second["deliveries"][0]["fencing_token"]
        self.assertGreater(fencing2, fencing1)
        rejected_before = self._audit_count("event.rejected")
        with self.assertRaises(DomainError) as ctx:
            self._ack(delivery_id, fencing1, "r2-lease-old-ack")
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        with self.assertRaises(DomainError) as ctx:
            self._fail(delivery_id, fencing1)
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        with self.assertRaises(DomainError) as ctx:
            self._decline(delivery_id, fencing1, "r2-lease-old-dec")
        self.assertEqual(ctx.exception.code, "event_delivery_stale_fencing")
        self.assertGreaterEqual(
            self._audit_count("event.rejected"), rejected_before + 3)
        acked = self._ack(delivery_id, fencing2, "r2-lease-old-ok")
        self.assertEqual(acked["status"], "acked")

    # ------------------------------------------------------------------
    # a paused or revoked subscription claims nothing.
    # ------------------------------------------------------------------
    def test_deliv_paused_and_revoked_claim_empty(self) -> None:
        _thread, _event, subscription, _routed = self._scenario("r2-paused")
        _execute(self.db_path,
                 "UPDATE event_subscriptions SET status = 'paused'"
                 " WHERE subscription_id = ?",
                 (subscription["subscription_id"],))
        self.assertEqual(_deliveries(self._claim(subscription)), [])
        _execute(self.db_path,
                 "UPDATE event_subscriptions SET status = 'revoked'"
                 " WHERE subscription_id = ?",
                 (subscription["subscription_id"],))
        self.assertEqual(_deliveries(self._claim(subscription)), [])

    # ------------------------------------------------------------------
    # §5.3 existence-probe defence: tester is 403 before any 404.
    # ------------------------------------------------------------------
    def test_deliv_presence_probe_tester_403_first(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.events.ack_event_delivery(
                self.tester, "DLV-NOPE", fencing_token=1,
                idempotency_key="r2-probe-ack")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(DomainError) as ctx:
            self.events.fail_event_delivery(
                self.tester, "DLV-NOPE", fencing_token=1,
                error_code="x", retryable=True)
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(DomainError) as ctx:
            self.events.decline_event_delivery(
                self.tester, "DLV-NOPE", fencing_token=1, reason="x",
                idempotency_key="r2-probe-dec")
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(DomainError) as ctx:
            self.events.dead_letter_blocked_delivery(
                self.tester, "DLV-NOPE", error_code="x")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

    # ------------------------------------------------------------------
    # §5.3: WORKER cannot see restricted_test subscriptions/deliveries.
    # ------------------------------------------------------------------
    def test_deliv_worker_restricted_test_404(self) -> None:
        thread = self._thread("r2-restricted", vis="restricted_test")
        event = self._event("r2-restricted", vis="restricted_test")
        self._link(event, thread, "r2-restricted")
        subscription = self._subscribe(thread, "AGT-DEV", "r2-restricted")
        routed = self._route(event, "r2-restricted")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        with self.assertRaises(DomainError) as ctx:
            self._claim(subscription, actor=self.worker)
        self.assertEqual(
            ctx.exception.code, "event_subscription_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(DomainError) as ctx:
            self._ack(delivery_id, 1, "r2-restricted-ack",
                      actor=self.worker)
        self.assertEqual(ctx.exception.code, "not_found")
        with self.assertRaises(DomainError) as ctx:
            self._fail(delivery_id, 1, actor=self.worker)
        self.assertEqual(ctx.exception.code, "not_found")
        with self.assertRaises(DomainError) as ctx:
            self._decline(delivery_id, 1, "r2-restricted-dec",
                          actor=self.worker)
        self.assertEqual(ctx.exception.code, "not_found")

    # ------------------------------------------------------------------
    # §5.3: cross-project subscription/delivery access is a uniform 404.
    # ------------------------------------------------------------------
    def test_deliv_cross_project_404(self) -> None:
        thread = self.events.create_event_thread(
            self.governor, "PRJ-B", thread_key="r2-xproj",
            thread_kind="channel", visibility_scope="channel_public",
            idempotency_key="r2-xproj-th")
        event = self.router.enqueue_router_event(
            self.governor, project_id="PRJ-B",
            conversation_ref="channel:CHN-R2XP",
            visibility_scope="channel_public", event_type="control",
            payload_ref="p", payload_sha256="a" * 64,
            idempotency_key="r2-xproj-ev")
        self.events.link_event_thread(
            self.governor, event["event_id"], thread["thread_id"],
            idempotency_key="r2-xproj-ln")
        subscription = self.events.subscribe_thread(
            self.governor, thread["thread_id"],
            subscriber_actor_id="AGT-GOV", idempotency_key="r2-xproj-sub")
        routed = self.events.route_event(
            self.governor, event["event_id"], idempotency_key="r2-xproj-rt")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        with self.assertRaises(DomainError) as ctx:
            self._claim(subscription, actor=self.developer)
        self.assertEqual(
            ctx.exception.code, "event_subscription_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(DomainError) as ctx:
            self._ack(delivery_id, 1, "r2-xproj-ack",
                      actor=self.developer)
        self.assertEqual(ctx.exception.code, "not_found")
        with self.assertRaises(DomainError) as ctx:
            self._fail(delivery_id, 1, actor=self.developer)
        self.assertEqual(ctx.exception.code, "not_found")
        with self.assertRaises(DomainError) as ctx:
            self._decline(delivery_id, 1, "r2-xproj-dec",
                          actor=self.developer)
        self.assertEqual(ctx.exception.code, "not_found")

    # ------------------------------------------------------------------
    # concurrency: two independent BEGIN IMMEDIATE claims yield exactly one
    # delivery, no duplicate claim, no OperationalError.
    # ------------------------------------------------------------------
    def test_deliv_concurrent_claim_single_delivery(self) -> None:
        _thread, _event, subscription, _routed = self._scenario("r2-conc")
        url = f"sqlite:///{self.db_path.as_posix()}"
        barrier = threading.Barrier(2)
        results: list[dict] = []
        errors: list[BaseException] = []

        def _run() -> None:
            database = Database(url)
            try:
                service = EventRuntimeService(database)
                barrier.wait(timeout=10)
                results.append(service.claim_event_deliveries(
                    self.worker,
                    subscription_id=subscription["subscription_id"],
                    max_batch=10, lease_seconds=60))
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
            finally:
                database.dispose()

        threads = [threading.Thread(target=_run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(sum(len(_deliveries(r)) for r in results), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries"
                    " WHERE status = 'delivered'"), 1)

    # ------------------------------------------------------------------
    # deterministic CAS conflict -> event_delivery_lease_conflict 409.
    # ------------------------------------------------------------------
    def test_deliv_cas_conflict_lease_conflict_409(self) -> None:
        _thread, _event, subscription, routed = self._scenario("r2-cas")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        with mock.patch.object(
                self.events, "_cas_update_delivery", return_value=0):
            with self.assertRaises(DomainError) as ctx:
                self._claim(subscription)
        self.assertEqual(
            ctx.exception.code, "event_delivery_lease_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self._delivery_status(delivery_id), "pending")
        self.assertGreaterEqual(
            self._audit_count("event.rejected"), 1)

    # ------------------------------------------------------------------
    # P3-DELIV-NEG-01 (R3): a multi-subscription route whose batch of new
    # deliveries exceeds the scope watermark must reject with a clean 429
    # (not a SQLite ``database is locked``) and write zero business rows.
    # ------------------------------------------------------------------
    def test_deliv_neg_01_batch_scope_backpressure_no_deadlock(self) -> None:
        self.events.scope_queue_limit = 1
        self.events.subscription_queue_limit = 10
        thread = self._thread("r3-batch-bp")
        self._subscribe(thread, "AGT-WRK", "r3-batch-bp-a")
        self._subscribe(thread, "AGT-TST", "r3-batch-bp-b")
        event = self._event("r3-batch-bp")
        self._link(event, thread, "r3-batch-bp")
        rejected_before = self._audit_count("event.rejected")
        started = time.monotonic()
        with self.assertRaises(DomainError) as ctx:
            self._route(event, "r3-batch-bp")
        elapsed = time.monotonic() - started
        self.assertEqual(ctx.exception.code, "event_backpressure_exceeded")
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries WHERE event_id = ?",
                    (event["event_id"],)), 0)
        self.assertEqual(
            self._audit_count("event.rejected"), rejected_before + 1)

    # ------------------------------------------------------------------
    # P3-DELIV-POS-02 (R3): a head-of-line row that is non-terminal yet not
    # claimable (future retry ``failed``) occupies the queue head and blocks
    # every later seq in that scope_key; a different scope_key is unaffected;
    # once the head reaches a terminal state the later seq is claimable.
    # ------------------------------------------------------------------
    def test_deliv_pos_02_head_of_line_retry_blocks_later_seq(self) -> None:
        self.events.retry_base_seconds = 3600
        self.events.retry_max_seconds = 3600
        thread = self._thread("r3-hol-retry")
        subscription = self._subscribe(thread, "AGT-WRK", "r3-hol-retry-sub")
        first = self._event("r3-hol-retry-1")
        second = self._event("r3-hol-retry-2")
        self._link(first, thread, "r3-hol-retry-ln1")
        self._route(first, "r3-hol-retry-rt1")
        self._link(second, thread, "r3-hol-retry-ln2")
        self._route(second, "r3-hol-retry-rt2")
        first_claim = self._claim(subscription, max_batch=1)
        self.assertEqual(len(_deliveries(first_claim)), 1)
        seq1_delivery = first_claim["deliveries"][0]["delivery_id"]
        fencing = first_claim["deliveries"][0]["fencing_token"]
        failed = self._fail(seq1_delivery, fencing, error_code="retry",
                            retryable=True)
        self.assertEqual(failed["status"], "failed")
        blocked_claim = self._claim(subscription, max_batch=10)
        self.assertEqual(_deliveries(blocked_claim), [])
        seq2_delivery = _scalar(
            self.db_path,
            "SELECT delivery_id FROM event_deliveries WHERE event_id = ?",
            (second["event_id"],))
        self.assertEqual(self._delivery_status(seq2_delivery), "pending")

        other_thread = self._thread("r3-hol-other")
        other_sub = self._subscribe(
            other_thread, "AGT-WRK", "r3-hol-other-sub")
        other_event = self._event("r3-hol-other", ref="channel:CHN-R3-OTHER")
        self._link(other_event, other_thread, "r3-hol-other-ln")
        self._route(other_event, "r3-hol-other-rt")
        other_claim = self._claim(other_sub, max_batch=1)
        self.assertEqual(len(_deliveries(other_claim)), 1)
        self.assertEqual(
            other_claim["deliveries"][0]["event_id"],
            other_event["event_id"])

        _execute(self.db_path,
                 "UPDATE event_deliveries SET status = 'dead_letter',"
                 " next_retry_at = NULL WHERE delivery_id = ?",
                 (seq1_delivery,))
        recovered = self._claim(subscription, max_batch=10)
        self.assertEqual(len(_deliveries(recovered)), 1)
        self.assertEqual(
            recovered["deliveries"][0]["event_id"], second["event_id"])

    # ------------------------------------------------------------------
    # HTTP routes (loopback may be sandbox-denied; kept for native rerun)
    # ------------------------------------------------------------------
    def test_http_delivery_claim_ack_fail_decline(self) -> None:
        _thread, _event, subscription, routed = self._scenario("http")
        _t2, _e2, sub_fail, routed_fail = self._scenario("http-fail")
        _t3, _e3, sub_decline, routed_decline = self._scenario("http-decline")
        delivery_id = routed["deliveries"][0]["delivery_id"]
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        try:
            work = {"Authorization": f"Bearer {_TOKENS['wrk']}"}
            claimed = client.post(
                f"/api/v1/subscriptions/{subscription['subscription_id']}"
                "/deliveries/claim",
                json={"max_batch": 10, "lease_seconds": 60},
                headers=work)
            self.assertEqual(claimed.status_code, 200, claimed.text)
            body = claimed.json()
            self.assertEqual(len(body["deliveries"]), 1)
            fencing = body["deliveries"][0]["fencing_token"]
            acked = client.post(
                f"/api/v1/deliveries/{delivery_id}/ack",
                json={"fencing_token": fencing},
                headers={**work, "Idempotency-Key": "http-ack"})
            self.assertEqual(acked.status_code, 200, acked.text)
            self.assertEqual(acked.json()["status"], "acked")

            claimed_fail = client.post(
                f"/api/v1/subscriptions/{sub_fail['subscription_id']}"
                "/deliveries/claim",
                json={"max_batch": 10, "lease_seconds": 60}, headers=work)
            fail_fencing = claimed_fail.json()["deliveries"][0]["fencing_token"]
            failed = client.post(
                "/api/v1/deliveries/"
                f"{routed_fail['deliveries'][0]['delivery_id']}/fail",
                json={"fencing_token": fail_fencing,
                      "error_code": "http-err", "retryable": True},
                headers=work)
            self.assertEqual(failed.status_code, 200, failed.text)
            self.assertEqual(failed.json()["status"], "failed")

            claimed_decline = client.post(
                f"/api/v1/subscriptions/{sub_decline['subscription_id']}"
                "/deliveries/claim",
                json={"max_batch": 10, "lease_seconds": 60}, headers=work)
            decline_fencing = \
                claimed_decline.json()["deliveries"][0]["fencing_token"]
            declined = client.post(
                "/api/v1/deliveries/"
                f"{routed_decline['deliveries'][0]['delivery_id']}/decline",
                json={"fencing_token": decline_fencing, "reason": "http-no"},
                headers={**work, "Idempotency-Key": "http-decline"})
            self.assertEqual(declined.status_code, 200, declined.text)
            self.assertEqual(declined.json()["status"], "declined")
            self.assertEqual(
                declined.json()["route_outcome"], "fallback_to_router")
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
