"""P3-S4（P3-ASYNC）TDD 验收：异步工具调用、取消优先、重启恢复与 E2E 收口。

覆盖 §5.7 P3-ASYNC-POS-01..02 / NEG-01..03、§5.3 身份预检先于存在性探测、
4 条 ASGI HTTP 路由、文件型 SQLite 重启后从 ``event_deliveries``（waiting）
与 ``async_tool_calls`` 恢复幂等续投。全部使用 tempfile SQLite，零仓库写入。
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.events import EventRuntimeService
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient
from tests.test_phase3_route import (
    _MIGRATIONS,
    _TOKENS,
    _execute,
    _scalar,
    _seed,
)

_REQ_SHA = "a" * 64
_RES_SHA = "b" * 64


class Phase3AsyncToolTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p3-async-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "async.db"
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
    def _thread(self, key: str, *, project_id: str = "PRJ-A",
                vis: str = "channel_public",
                actor: ActorContext | None = None) -> dict:
        actor = actor or self.governor
        return self.events.create_event_thread(
            actor, project_id, thread_key=key, thread_kind="channel",
            visibility_scope=vis, idempotency_key=f"th-{project_id}-{key}")

    def _event(self, key: str, *, project_id: str = "PRJ-A",
               vis: str = "channel_public",
               ref: str = "channel:CHN-1") -> dict:
        return self.router.enqueue_router_event(
            self.governor, project_id=project_id, conversation_ref=ref,
            visibility_scope=vis, event_type="control", payload_ref="p",
            payload_sha256=_REQ_SHA, idempotency_key=f"{project_id}-{key}")

    def _link(self, event: dict, thread: dict, key: str) -> dict:
        return self.events.link_event_thread(
            self.governor, event["event_id"], thread["thread_id"],
            idempotency_key=key)

    def _subscribe(self, thread: dict, subscriber: str = "AGT-WRK",
                   key: str = "sub-1") -> dict:
        return self.events.subscribe_thread(
            self.developer, thread["thread_id"],
            subscriber_actor_id=subscriber, idempotency_key=key)

    def _route(self, event: dict, key: str,
               actor: ActorContext | None = None) -> dict:
        actor = actor or self.developer
        return self.events.route_event(
            actor, event["event_id"], idempotency_key=key)

    def _scenario(self, suffix: str, *, subscriber: str = "AGT-WRK"):
        thread = self._thread(f"th-{suffix}")
        event = self._event(f"ev-{suffix}")
        self._link(event, thread, f"ln-{suffix}")
        subscription = self._subscribe(
            thread, subscriber, f"sub-{suffix}")
        routed = self._route(event, f"rt-{suffix}")
        return thread, event, subscription, routed

    def _start(self, event_id: str, *, key: str = "start-1",
               tool_name: str = "long.build", request_ref: str = "req-1",
               request_sha256: str = _REQ_SHA,
               task_id: str | None = None,
               agent_instance_id: str | None = None,
               session_id: str | None = None,
               actor: ActorContext | None = None) -> dict:
        actor = actor or self.developer
        return self.events.start_async_tool_call(
            actor, event_id, tool_name=tool_name, request_ref=request_ref,
            request_sha256=request_sha256, task_id=task_id,
            agent_instance_id=agent_instance_id, session_id=session_id,
            idempotency_key=key)

    def _complete(self, call_id: str, *, fencing_token: int = 1,
                  result_ref: str = "res-1",
                  result_sha256: str = _RES_SHA,
                  expected_version: int | None = None,
                  key: str = "complete-1",
                  actor: ActorContext | None = None) -> dict:
        actor = actor or self.developer
        return self.events.complete_async_tool_call(
            actor, call_id, fencing_token=fencing_token,
            result_ref=result_ref, result_sha256=result_sha256,
            expected_version=expected_version, idempotency_key=key)

    def _cancel(self, call_id: str, *, reason: str = "user cancelled",
                expected_version: int | None = None,
                key: str = "cancel-1",
                actor: ActorContext | None = None) -> dict:
        actor = actor or self.developer
        return self.events.cancel_async_tool_call(
            actor, call_id, reason=reason, expected_version=expected_version,
            idempotency_key=key)

    def _get(self, call_id: str,
             actor: ActorContext | None = None) -> dict:
        actor = actor or self.developer
        return self.events.get_async_tool_call(actor, call_id)

    def _audit_count(self, action: str) -> int:
        return _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action = ?", (action,))

    def _call_row(self, call_id: str):
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.row_factory = sqlite3.Row
            return conn.execute(
                "SELECT * FROM async_tool_calls WHERE call_id = ?",
                (call_id,)).fetchone()
        finally:
            conn.close()

    def _async_call_count(self) -> int:
        return _scalar(
            self.db_path, "SELECT COUNT(*) FROM async_tool_calls")

    def _router_event_row(self, event_id: str):
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.row_factory = sqlite3.Row
            return conn.execute(
                "SELECT * FROM router_inbox WHERE event_id = ?",
                (event_id,)).fetchone()
        finally:
            conn.close()

    def _reference_count(self, call_id: str, source_event_id: str) -> int:
        return _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM event_references WHERE relation = ?"
            " AND target_object_type = 'async_tool' AND target_object_id = ?"
            " AND source_event_id = ?",
            ("async_tool", call_id, source_event_id))

    # ------------------------------------------------------------------
    # P3-ASYNC-POS-01: async start, new events route meanwhile, complete
    # emits a NEW ``tool.result`` router_inbox row (original untouched) and
    # links it to ``call_id`` via event_references.
    # ------------------------------------------------------------------
    def test_async_pos_01_start_route_and_complete_emits_tool_result(self) -> None:
        thread, event, _subscription, _routed = self._scenario("pos01")

        started = self._start(event["event_id"], key="start-pos01")
        self.assertEqual(started["status"], "running")
        self.assertEqual(started["fencing_token"], 1)
        self.assertEqual(started["version"], 1)
        self.assertEqual(started["event_id"], event["event_id"])
        self.assertEqual(started["project_id"], "PRJ-A")
        self.assertFalse(started["deduped"])
        call_id = started["call_id"]
        row = self._call_row(call_id)
        self.assertEqual(row["status"], "running")
        self.assertEqual(row["request_sha256"], _REQ_SHA)
        self.assertEqual(row["fencing_token"], 1)
        self.assertEqual(
            self._reference_count(call_id, event["event_id"]), 1)

        # A new event while waiting routes and delivers normally.
        event2 = self._event("ev-pos01-2")
        self._link(event2, thread, "ln-pos01-2")
        routed2 = self._route(event2, "rt-pos01-2")
        self.assertEqual(routed2["route_outcome"], "pass_through")
        self.assertEqual(len(routed2["deliveries"]), 1)

        original_before = self._router_event_row(event["event_id"])
        done = self._complete(
            call_id, key="complete-pos01", expected_version=1)
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["result_ref"], "res-1")
        self.assertEqual(done["result_sha256"], _RES_SHA)
        self.assertEqual(done["version"], 2)
        self.assertFalse(done["deduped"])

        # Original trigger row is never overwritten.
        original_after = self._router_event_row(event["event_id"])
        self.assertEqual(original_after["event_type"], "control")
        self.assertEqual(original_after["seq_id"], original_before["seq_id"])

        # Exactly one NEW tool.result row, same scope/project/visibility.
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.result'"), 1)
        result_event_id = _scalar(
            self.db_path,
            "SELECT event_id FROM router_inbox WHERE event_type = 'tool.result'")
        self.assertNotEqual(result_event_id, event["event_id"])
        result_row = self._router_event_row(result_event_id)
        self.assertEqual(result_row["project_id"], "PRJ-A")
        self.assertEqual(result_row["scope_key"], original_before["scope_key"])
        self.assertEqual(
            result_row["visibility_scope"], original_before["visibility_scope"])
        self.assertEqual(result_row["task_id"], original_before["task_id"])
        self.assertGreater(result_row["seq_id"], original_before["seq_id"])
        self.assertEqual(self._reference_count(call_id, result_event_id), 1)
        self.assertEqual(self._audit_count("event.async.completed"), 1)

    # ------------------------------------------------------------------
    # P3-ASYNC-POS-02: cancel (tester allowed) is priority; late result is
    # rejected ``async_tool_cancelled`` with zero dirty writes and no result.
    # ------------------------------------------------------------------
    def test_async_pos_02_cancel_priority_and_tester_cancel(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("pos02")
        started = self._start(event["event_id"], key="start-pos02")
        call_id = started["call_id"]
        rejected_before = self._audit_count("event.rejected")

        cancelled = self._cancel(
            call_id, reason="superseded", key="cancel-pos02",
            actor=self.tester, expected_version=1)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertIsNotNone(cancelled["cancel_requested_at"])
        self.assertEqual(cancelled["fencing_token"], 2)
        self.assertEqual(cancelled["version"], 2)
        self.assertEqual(self._audit_count("event.async.cancelled"), 1)
        cancel_row = self._call_row(call_id)
        self.assertEqual(cancel_row["status"], "cancelled")
        self.assertIsNone(cancel_row["result_ref"])
        self.assertIsNone(cancel_row["result_sha256"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.cancelled'"), 1)
        cancel_event_id = _scalar(
            self.db_path,
            "SELECT event_id FROM router_inbox"
            " WHERE event_type = 'tool.cancelled'")
        self.assertEqual(self._reference_count(call_id, cancel_event_id), 1)

        version_before = self._call_row(call_id)["version"]
        fencing_before = self._call_row(call_id)["fencing_token"]
        with self.assertRaises(DomainError) as ctx:
            self._complete(
                call_id, fencing_token=2, key="late-result-pos02")
        self.assertEqual(ctx.exception.code, "async_tool_cancelled")
        self.assertEqual(ctx.exception.status_code, 409)
        after = self._call_row(call_id)
        self.assertEqual(after["status"], "cancelled")
        self.assertEqual(after["version"], version_before)
        self.assertEqual(after["fencing_token"], fencing_before)
        self.assertIsNone(after["result_ref"])
        self.assertEqual(
            self._audit_count("event.rejected"), rejected_before + 1)

    # ------------------------------------------------------------------
    # P3-ASYNC-NEG-01: stale fencing / stale version / already terminal
    # results are ``async_tool_result_stale`` 409 with zero writes.
    # ------------------------------------------------------------------
    def test_async_neg_01_stale_fencing_and_version_rejected(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("neg01")
        started = self._start(event["event_id"], key="start-neg01")
        call_id = started["call_id"]
        rejected_before = self._audit_count("event.rejected")

        with self.assertRaises(DomainError) as ctx:
            self._complete(call_id, fencing_token=99, key="stale-fencing")
        self.assertEqual(ctx.exception.code, "async_tool_result_stale")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            self._audit_count("event.rejected"), rejected_before + 1)
        row = self._call_row(call_id)
        self.assertEqual(row["status"], "running")
        self.assertIsNone(row["result_ref"])

        with self.assertRaises(DomainError) as ctx:
            self._complete(call_id, expected_version=99, key="stale-version")
        self.assertEqual(ctx.exception.code, "async_tool_result_stale")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self._call_row(call_id)["status"], "running")

        first = self._complete(call_id, key="complete-neg01")
        self.assertEqual(first["status"], "completed")
        terminal_version = self._call_row(call_id)["version"]
        with self.assertRaises(DomainError) as ctx:
            self._complete(call_id, key="complete-again-neg01")
        self.assertEqual(ctx.exception.code, "async_tool_result_stale")
        self.assertEqual(ctx.exception.status_code, 409)
        terminal = self._call_row(call_id)
        self.assertEqual(terminal["status"], "completed")
        self.assertEqual(terminal["version"], terminal_version)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.result'"), 1)

    # ------------------------------------------------------------------
    # P3-ASYNC-NEG-02: file-backed restart recovers waiting deliveries and
    # running calls without losing facts or duplicating side effects.
    # ------------------------------------------------------------------
    def test_async_neg_02_restart_recovers_waiting_deliveries_and_calls(self) -> None:
        _thread, event, subscription, _routed = self._scenario("neg02")
        started = self._start(event["event_id"], key="start-neg02")
        call_id = started["call_id"]
        _execute(
            self.db_path,
            "UPDATE event_deliveries SET status = 'waiting'")
        self.assertEqual(
            _scalar(self.db_path,
                         "SELECT COUNT(*) FROM event_deliveries"
                         " WHERE status = 'waiting'"), 1)

        # Destroy and rebuild the runtime (simulated process restart).
        url = self.database.url
        self.database.dispose()
        self.database = Database(url)
        self.router = RouterRuntimeService(self.database)
        self.events = EventRuntimeService(self.database)

        recovered = self._call_row(call_id)
        self.assertEqual(recovered["status"], "running")
        self.assertEqual(recovered["request_sha256"], _REQ_SHA)
        self.assertEqual(
            _scalar(self.db_path,
                         "SELECT COUNT(*) FROM event_deliveries"), 1)

        resumed = self.events.resume_event_deliveries(
            self.worker, subscription_id=subscription["subscription_id"])
        self.assertTrue(resumed["resumed"])
        claim = self.events.claim_event_deliveries(
            self.worker, subscription_id=subscription["subscription_id"],
            max_batch=10, lease_seconds=60)
        self.assertEqual(len(claim["deliveries"]), 1)
        self.assertEqual(claim["deliveries"][0]["attempt_count"], 1)

        # No duplicate side effect on a second claim (unexpired lease).
        replay_claim = self.events.claim_event_deliveries(
            self.worker, subscription_id=subscription["subscription_id"],
            max_batch=10, lease_seconds=60)
        self.assertEqual(replay_claim["deliveries"], [])

        completed = self._complete(call_id, key="complete-neg02")
        self.assertEqual(completed["status"], "completed")
        replay_complete = self._complete(call_id, key="complete-neg02")
        self.assertTrue(replay_complete["deduped"])
        self.assertEqual(replay_complete["call_id"], call_id)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.result'"), 1)

    # ------------------------------------------------------------------
    # P3-ASYNC-NEG-03: idempotent replay / same-key-different-payload 409,
    # role precheck 403 before any existence probe, cross-project 404.
    # ------------------------------------------------------------------
    def test_async_neg_03_idempotency_replay_and_precheck(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("neg03")

        first = self._start(event["event_id"], key="start-idem")
        call_id = first["call_id"]
        replay = self._start(event["event_id"], key="start-idem")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["call_id"], call_id)
        self.assertEqual(self._async_call_count(), 1)
        with self.assertRaises(DomainError) as ctx:
            self._start(
                event["event_id"], key="start-idem", tool_name="different")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

        completed = self._complete(call_id, key="complete-idem")
        self.assertEqual(completed["status"], "completed")
        replay_completed = self._complete(call_id, key="complete-idem")
        self.assertTrue(replay_completed["deduped"])
        self.assertEqual(replay_completed["call_id"], call_id)
        self.assertEqual(replay_completed["result_sha256"], _RES_SHA)
        with self.assertRaises(DomainError) as ctx:
            self._complete(call_id, key="complete-idem", result_ref="other")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")

        thread2, event2, _sub2, _routed2 = self._scenario("neg03-cancel")
        cancel_call = self._start(
            event2["event_id"], key="start-cancel")["call_id"]
        cancelled = self._cancel(cancel_call, key="cancel-idem")
        self.assertEqual(cancelled["status"], "cancelled")
        replay_cancel = self._cancel(cancel_call, key="cancel-idem")
        self.assertTrue(replay_cancel["deduped"])
        with self.assertRaises(DomainError) as ctx:
            self._cancel(cancel_call, key="cancel-idem", reason="different")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")

        # Role precheck: forbidden actor_type gets 403 before existence probe.
        for action in (
            lambda: self._start("EVT-DOES-NOT-EXIST", key="w-start",
                                actor=self.worker),
            lambda: self._complete("CALL-DOES-NOT-EXIST", key="w-complete",
                                   actor=self.worker),
            lambda: self._cancel("CALL-DOES-NOT-EXIST", key="w-cancel",
                                 actor=self.worker),
            lambda: self._start("EVT-DOES-NOT-EXIST", key="t-start",
                                actor=self.tester),
            lambda: self._complete("CALL-DOES-NOT-EXIST", key="t-complete",
                                   actor=self.tester),
        ):
            with self.assertRaises(DomainError) as ctx:
                action()
            self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM async_tool_calls"), 2)

        # Cross-project call: a caller outside PRJ-B gets uniform 404.
        thread_b = self._thread("th-neg03-b", project_id="PRJ-B")
        event_b = self._event("ev-neg03-b", project_id="PRJ-B",
                              ref="channel:CHN-B")
        self._link(event_b, thread_b, "ln-neg03-b")
        call_b = self._start(
            event_b["event_id"], key="start-neg03-b",
            actor=self.governor)["call_id"]
        rejected_before = self._audit_count("event.rejected")
        for action in (
            lambda: self._get(call_b, actor=self.developer),
            lambda: self._complete(call_b, key="x-complete-b",
                                   actor=self.developer),
            lambda: self._cancel(call_b, key="x-cancel-b",
                                 actor=self.developer),
        ):
            with self.assertRaises(DomainError) as ctx:
                action()
            self.assertEqual(ctx.exception.code, "async_tool_not_found")
            self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(
            self._audit_count("event.rejected"), rejected_before)

    # ------------------------------------------------------------------
    # Optional task_id cross-project guard: unauthorized 404, authorized 422.
    # ------------------------------------------------------------------
    def test_async_start_task_scope_guard(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("task")

        with self.assertRaises(DomainError) as ctx:
            self._start(event["event_id"], key="task-cross-unauth",
                        task_id="TSK-B", actor=self.developer)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(self._async_call_count(), 0)

        with self.assertRaises(DomainError) as ctx:
            self._start(event["event_id"], key="task-cross-auth",
                        task_id="TSK-B", actor=self.governor)
        self.assertEqual(ctx.exception.code, "validation_error")
        self.assertEqual(ctx.exception.status_code, 422)
        rejected_payload = _scalar(
            self.db_path,
            "SELECT payload_json FROM audit_events"
            " WHERE action = 'event.rejected'"
            " ORDER BY created_at DESC, audit_id DESC LIMIT 1")
        self.assertIn("TSK-B", rejected_payload)
        self.assertIn("task", rejected_payload)

        ok = self._start(event["event_id"], key="task-same",
                         task_id="TSK-A", actor=self.developer)
        self.assertEqual(ok["task_id"], "TSK-A")

    # ------------------------------------------------------------------
    # P3-ASYNC-POS-03: a ``pending`` call may be cancelled (§5.4), the
    # cancellation row carries a stable ``async-cancel:<call_id>`` payload_ref
    # while the human reason stays only in the audit payload; cancel returns
    # the emitted cancel event id.
    # ------------------------------------------------------------------
    def test_async_pos_03_cancel_pending_and_stable_cancel_payload_ref(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("pos03")
        started = self._start(event["event_id"], key="start-pos03")
        call_id = started["call_id"]
        self.assertEqual(self._call_row(call_id)["status"], "running")
        _execute(
            self.db_path,
            "UPDATE async_tool_calls SET status = 'pending'"
            " WHERE call_id = ?", (call_id,))
        self.assertEqual(self._call_row(call_id)["status"], "pending")

        reason = "cancel a pending call"
        cancelled = self._cancel(
            call_id, reason=reason, key="cancel-pos03", expected_version=1)
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(cancelled["version"], 2)
        self.assertEqual(cancelled["fencing_token"], 2)
        self.assertIsNotNone(cancelled["cancel_requested_at"])
        self.assertIn("cancel_event_id", cancelled)
        self.assertTrue(cancelled["cancel_event_id"].startswith("EVT-"))

        cancel_row = self._router_event_row(cancelled["cancel_event_id"])
        self.assertIsNotNone(cancel_row)
        self.assertEqual(cancel_row["event_type"], "tool.cancelled")
        self.assertEqual(
            cancel_row["payload_ref"], f"async-cancel:{call_id}")
        self.assertEqual(
            cancel_row["payload_sha256"],
            hashlib.sha256(reason.encode()).hexdigest())
        self.assertEqual(
            self._reference_count(call_id, cancelled["cancel_event_id"]), 1)

    # ------------------------------------------------------------------
    # P3-ASYNC-POS-04: complete returns the emitted ``tool.result`` event id,
    # retained across idempotent replay.
    # ------------------------------------------------------------------
    def test_async_pos_04_complete_returns_result_event_id(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("pos04")
        call_id = self._start(event["event_id"], key="start-pos04")["call_id"]
        done = self._complete(call_id, key="complete-pos04")
        self.assertEqual(done["status"], "completed")
        self.assertIn("result_event_id", done)
        result_event_id = done["result_event_id"]
        self.assertTrue(result_event_id.startswith("EVT-"))
        result_row = self._router_event_row(result_event_id)
        self.assertIsNotNone(result_row)
        self.assertEqual(result_row["event_type"], "tool.result")
        self.assertEqual(
            self._reference_count(call_id, result_event_id), 1)
        replay = self._complete(call_id, key="complete-pos04")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["result_event_id"], result_event_id)

    # ------------------------------------------------------------------
    # P3-ASYNC-NEG-04: a genuinely late result (original fencing 1) after a
    # cancel is ``async_tool_cancelled`` with zero writes; cancelling a
    # completed call is stale; re-cancelling a cancelled call with a fresh
    # idempotency key is cancelled — all 409 with no extra events.
    # ------------------------------------------------------------------
    def test_async_neg_04_cancel_priority_late_fencing_and_terminal_cancel(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("neg04a")
        call_id = self._start(event["event_id"], key="start-neg04a")["call_id"]
        self._cancel(call_id, key="cancel-neg04a")
        rejected_before = self._audit_count("event.rejected")
        result_before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM router_inbox WHERE event_type = 'tool.result'")
        with self.assertRaises(DomainError) as ctx:
            self._complete(call_id, fencing_token=1, key="late-neg04a")
        self.assertEqual(ctx.exception.code, "async_tool_cancelled")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            self._audit_count("event.rejected"), rejected_before + 1)
        row = self._call_row(call_id)
        self.assertEqual(row["status"], "cancelled")
        self.assertEqual(row["fencing_token"], 2)
        self.assertIsNone(row["result_ref"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.result'"), result_before)

        _t2, e2, _s2, _r2 = self._scenario("neg04b")
        call2 = self._start(e2["event_id"], key="start-neg04b")["call_id"]
        self._complete(call2, key="complete-neg04b")
        version_before = self._call_row(call2)["version"]
        cancelled_before = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM router_inbox"
            " WHERE event_type = 'tool.cancelled'")
        with self.assertRaises(DomainError) as ctx:
            self._cancel(call2, key="cancel-neg04b")
        self.assertEqual(ctx.exception.code, "async_tool_result_stale")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(self._call_row(call2)["status"], "completed")
        self.assertEqual(self._call_row(call2)["version"], version_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.cancelled'"), cancelled_before)

        _t3, e3, _s3, _r3 = self._scenario("neg04c")
        call3 = self._start(e3["event_id"], key="start-neg04c")["call_id"]
        self._cancel(call3, key="cancel-neg04c")
        cancelled_after = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM router_inbox"
            " WHERE event_type = 'tool.cancelled'")
        with self.assertRaises(DomainError) as ctx:
            self._cancel(call3, key="cancel-neg04c-again",
                         reason="another reason")
        self.assertEqual(ctx.exception.code, "async_tool_cancelled")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox"
                    " WHERE event_type = 'tool.cancelled'"), cancelled_after)

    # ------------------------------------------------------------------
    # P3-ASYNC-NEG-05: WORKER may read a ``channel_public`` call but a
    # ``restricted_test`` call is uniformly hidden (404, no existence leak).
    # ------------------------------------------------------------------
    def test_async_neg_05_worker_visibility_restricted_vs_public(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("neg05pub")
        public_call = self._start(
            event["event_id"], key="start-neg05pub")["call_id"]
        seen = self._get(public_call, actor=self.worker)
        self.assertEqual(seen["call_id"], public_call)

        thread_res = self._thread("th-neg05res", vis="restricted_test")
        event_res = self._event(
            "ev-neg05res", vis="restricted_test", ref="channel:CHN-R")
        self._link(event_res, thread_res, "ln-neg05res")
        restricted_call = self._start(
            event_res["event_id"], key="start-neg05res",
            actor=self.governor)["call_id"]
        self.assertEqual(
            self._get(restricted_call, actor=self.governor)["call_id"],
            restricted_call)
        with self.assertRaises(DomainError) as ctx:
            self._get(restricted_call, actor=self.worker)
        self.assertEqual(ctx.exception.code, "async_tool_not_found")
        self.assertEqual(ctx.exception.status_code, 404)

    # ------------------------------------------------------------------
    # P3-ASYNC-NEG-06: file-backed SQLite, a real two-thread race between
    # cancel and complete leaves exactly ONE winner, the loser a deterministic
    # 409 (never ``OperationalError``), and exactly one emitted event.
    # ------------------------------------------------------------------
    def test_async_neg_06_concurrent_cancel_vs_complete_single_winner(self) -> None:
        _thread, event, _subscription, _routed = self._scenario("neg06")
        call_id = self._start(event["event_id"], key="start-neg06")["call_id"]
        barrier = threading.Barrier(2)
        outcomes: dict[str, tuple] = {}

        def _run(name: str, fn) -> None:
            barrier.wait()
            try:
                outcomes[name] = ("ok", fn())
            except DomainError as exc:
                outcomes[name] = ("err", (exc.code, exc.status_code))
            except BaseException as exc:  # noqa: BLE001 - surface any crash
                outcomes[name] = ("crash", repr(exc))

        def _cancel_thread() -> None:
            _run("cancel", lambda: self._cancel(
                call_id, key="cancel-neg06", actor=self.developer))

        def _complete_thread() -> None:
            _run("complete", lambda: self._complete(
                call_id, key="complete-neg06", actor=self.developer))

        threads = [
            threading.Thread(target=_cancel_thread),
            threading.Thread(target=_complete_thread),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)

        self.assertEqual(
            sorted(kind for kind, _ in outcomes.values()), ["err", "ok"],
            outcomes)
        loser = next(val[1] for val in outcomes.values() if val[0] == "err")
        self.assertEqual(loser[1], 409, outcomes)
        self.assertIn(
            loser[0], ("async_tool_cancelled", "async_tool_result_stale"),
            outcomes)
        final_status = self._call_row(call_id)["status"]
        self.assertIn(final_status, ("cancelled", "completed"))
        total_events = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM router_inbox"
            " WHERE event_type IN ('tool.result', 'tool.cancelled')")
        self.assertEqual(total_events, 1, outcomes)

    # ------------------------------------------------------------------
    # Phase 3 full-chain E2E: the completed result event links to the thread,
    # routes pass-through, is claimed and acked; list_event_references proves
    # the call is linked to BOTH the original trigger and the result event.
    # ------------------------------------------------------------------
    def test_async_e2e_result_event_thread_route_claim_ack(self) -> None:
        thread = self._thread("th-e2e")
        event = self._event("ev-e2e")
        self._link(event, thread, "ln-e2e")
        subscription = self._subscribe(thread, "AGT-WRK", "sub-e2e")
        call_id = self._start(event["event_id"], key="start-e2e")["call_id"]
        done = self._complete(call_id, key="complete-e2e")
        result_event_id = done["result_event_id"]

        self.events.link_event_thread(
            self.governor, result_event_id, thread["thread_id"],
            idempotency_key="ln-e2e-result")
        routed = self.events.route_event(
            self.developer, result_event_id, idempotency_key="rt-e2e-result")
        self.assertEqual(routed["route_outcome"], "pass_through")
        self.assertEqual(len(routed["deliveries"]), 1)

        claim = self.events.claim_event_deliveries(
            self.worker, subscription_id=subscription["subscription_id"],
            max_batch=10, lease_seconds=60)
        self.assertEqual(len(claim["deliveries"]), 1)
        claimed = claim["deliveries"][0]
        self.assertEqual(claimed["event_id"], result_event_id)
        acked = self.events.ack_event_delivery(
            self.worker, claimed["delivery_id"],
            fencing_token=claimed["fencing_token"],
            idempotency_key="ack-e2e")
        self.assertEqual(acked["status"], "acked")

        refs = self.events.list_event_references(
            self.governor, "PRJ-A", object_type="async_tool",
            object_id=call_id, relation="async_tool")
        source_events = {row["source_event_id"] for row in refs["references"]}
        self.assertIn(event["event_id"], source_events)
        self.assertIn(result_event_id, source_events)

    # ------------------------------------------------------------------
    # HTTP routes (loopback may be sandbox-denied; kept for native rerun).
    # ------------------------------------------------------------------
    def test_http_async_tool_routes(self) -> None:
        thread, event, _subscription, _routed = self._scenario("http")
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        try:
            headers = {"Authorization": f"Bearer {_TOKENS['dev']}"}
            started = client.post(
                f"/api/v1/events/{event['event_id']}/async-tools",
                json={"tool_name": "long.build", "request_ref": "req-http",
                      "request_sha256": _REQ_SHA},
                headers={**headers, "Idempotency-Key": "http-start"})
            self.assertEqual(started.status_code, 200, started.text)
            call_id = started.json()["call_id"]

            completed = client.post(
                f"/api/v1/async-tools/{call_id}/complete",
                json={"fencing_token": 1, "result_ref": "res-http",
                      "result_sha256": _RES_SHA},
                headers={**headers, "Idempotency-Key": "http-complete"})
            self.assertEqual(completed.status_code, 200, completed.text)
            self.assertEqual(completed.json()["status"], "completed")

            fetched = client.get(
                f"/api/v1/async-tools/{call_id}", headers=headers)
            self.assertEqual(fetched.status_code, 200, fetched.text)
            self.assertEqual(fetched.json()["call_id"], call_id)

            thread2, event2, _sub2, _routed2 = self._scenario("http-cancel")
            cancel_call = self._start(
                event2["event_id"], key="http-cancel-start")["call_id"]
            cancelled = client.post(
                f"/api/v1/async-tools/{cancel_call}/cancel",
                json={"reason": "http-cancel"},
                headers={**headers, "Idempotency-Key": "http-cancel"})
            self.assertEqual(cancelled.status_code, 200, cancelled.text)
            self.assertEqual(cancelled.json()["status"], "cancelled")

            wrk_headers = {
                "Authorization": f"Bearer {_TOKENS['wrk']}",
                "Idempotency-Key": "http-start-wrk",
            }
            denied = client.post(
                f"/api/v1/events/{event['event_id']}/async-tools",
                json={"tool_name": "long.build", "request_ref": "req-w",
                      "request_sha256": _REQ_SHA},
                headers=wrk_headers)
            self.assertEqual(denied.status_code, 403, denied.text)

            bad = client.post(
                f"/api/v1/events/{event['event_id']}/async-tools",
                json={"tool_name": "long.build", "request_ref": "req-bad",
                      "request_sha256": _REQ_SHA, "unexpected": "x"},
                headers={**headers, "Idempotency-Key": "http-start-bad"})
            self.assertEqual(bad.status_code, 422, bad.text)
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
