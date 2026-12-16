"""P7-S8 真实 E2E：``P7-E2E-GUI-C``（夜间离线、租约失效、fencing、取消与旧结果拒绝）。

覆盖冻结契约 §5.2 ``P7-E2E-GUI-C`` 与 §3.9/§4.6：

- Worker 掉线导致租约失效、``fencing_token`` 递增；检查点/交接包恢复后由新 Worker
  实例接手续跑，真实检查点不丢不重（``after_seq`` 补拉）；
- 取消三态 ``cancel_requested → stopping → terminated`` 与终止后服务端拒绝旧
  ``attempt_id`` / 旧 ``fencing_token`` / 旧 ``revision_no`` 写回（409）；
- 真实 Node 运行 ``control_plane/web/app.js``：前端收到旧 revision / stale 状态时
  切入 ``state-stale``、不渲染旧结果、禁用写动作。

全部真实 SQLite ``001``→``023``、真实服务链路、真实 Git、``tempfile`` 隔离。
"""
from __future__ import annotations

import unittest

from control_plane.service import DomainError
from tests.stage7_gui_e2e._e2e_helpers import E2EBase

_NODE_HARNESS = r"""
const fs = require('fs'); const vm = require('vm');
const appPath = process.argv[2];
const scenario = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
function el() {
  const attrs = {};
  const cls = new Set();
  return {
    _attrs: attrs, dataset: {}, style: {}, children: [],
    textContent: '', value: '', disabled: false, hidden: true, tabIndex: 0,
    classList: {
      add: (c) => cls.add(c), remove: (c) => cls.delete(c),
      contains: (c) => cls.has(c),
      toggle: (c, f) => (f === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c))
                                        : (f ? cls.add(c) : cls.delete(c))),
    },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    removeAttribute: (k) => { delete attrs[k]; },
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    appendChild: (c) => { this && 0; }, addEventListener: () => {},
    focus: () => { el._focused = true; }, querySelector: () => el(),
    querySelectorAll: () => [],
  };
}
const els = {};
const getEl = (id) => (els[id] || (els[id] = el()));
const staleEl = el(); staleEl.hidden = true;
const storage = () => { const m = {}; return {
  _m: m, getItem: (k) => (k in m ? m[k] : null),
  setItem: (k, v) => { m[k] = String(v); }, removeItem: (k) => { delete m[k]; } }; };
const localStorage = storage(); const sessionStorage = storage();
const document = {
  getElementById: getEl,
  querySelector: (sel) => (String(sel).indexOf('state-stale') >= 0 ? staleEl : null),
  querySelectorAll: () => [], createElement: () => el(), createRange: () => ({}),
  documentElement: { dataset: {} }, body: el(), activeElement: el(),
  addEventListener: () => {},
};
const sandbox = {
  console, JSON, Object, Array, Map, Set, String, Number, Boolean, Math, Date,
  Promise, Error, document, localStorage, sessionStorage,
  __SCENARIO__: scenario,
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getSelection = () => null; sandbox.confirm = () => true; sandbox.prompt = () => null;
vm.createContext(sandbox);
let src = fs.readFileSync(appPath, 'utf8');
src += "\n;var __OUT__ = (function(){ var out = {}; var op = (__SCENARIO__ && __SCENARIO__.op) || 'stale';"
  + " if (op === 'stale') {"
  + "   var fresh = applyTaskResult('T1', {task_id:'T1', revision_no:5, attempt_id:'ATT-5', lifecycle_status:'running'});"
  + "   var old = applyTaskResult('T1', {task_id:'T1', revision_no:4, attempt_id:'ATT-4', lifecycle_status:'running'});"
  + "   var leaseBad = applyTaskResult('T2', {task_id:'T2', revision_no:1, attempt_id:'ATT-9', lease_valid:false});"
  + "   var s = document.querySelector('[data-testid=\"state-stale\"]');"
  + "   out.fresh = fresh; out.old = old; out.leaseBad = leaseBad; out.isStale = state.isStale;"
  + "   out.staleHidden = s ? s.hidden : true;"
  + "   out.snapshotRevision = (state.taskSnapshots['T1'] || {}).revision_no;"
  + "   out.interventionDisabled = !!document.getElementById('task-intervention').disabled;"
  + " } return out; })();";
try {
  vm.runInContext(src, sandbox, { filename: 'app.js' });
  process.stdout.write(JSON.stringify({ ok: true, out: sandbox.__OUT__ }));
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
"""


class P7E2EGuiCOfflineCancelStaleTest(E2EBase):
    """P7-E2E-GUI-C：夜间离线、取消与旧结果拒绝。"""

    def _instance(self, key: str, boot: str) -> dict:
        worker = self.service.create_worker(
            self.worker, name=f"w-{key}", capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192,
                             "disk_mb": 10240, "slots": 1},
            owner_actor_id=self.worker.actor_id,
            idempotency_key=f"{key}-worker",
        )["worker"]
        instance = self.service.register_worker_instance(
            self.worker, worker["id"], boot_id=boot, capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192},
            idempotency_key=f"{key}-inst-{boot}",
        )["instance"]
        self.service.heartbeat_instance(
            self.worker, instance["instance_id"], status="online",
            metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
            idempotency_key=f"{key}-beat-{boot}",
        )
        return {"worker": worker, "instance": instance}

    def test_p7_e2e_gui_c_offline_fencing_handoff_and_after_seq(self) -> None:
        """掉线→租约失效→fencing 递增→新实例接手→after_seq 补拉不丢不重。"""
        task = self.create_ready_task("c-offline")
        first = self._instance("c-offline", "boot-a")
        lease1 = self.service.acquire_lease(
            self.worker, task["id"], worker_id=first["worker"]["id"],
            worker_instance_id=first["instance"]["instance_id"],
            revision_id=task["current_revision_id"], ttl_seconds=300,
            idempotency_key="c-offline-lease1",
        )
        attempt1 = lease1["attempt"]["id"]
        task = self._transition(task["id"], "start_execution", "ready",
                                self.worker, "c-offline-start")
        f1 = self.service.execution_handoff_state(self.dev, task["id"])["latest_fencing_token"]
        self.assertIsNotNone(f1, "执行中须有 fencing_token")

        # 掉线：租约失效，无 active lease，已回收
        self.service.offline_worker_instance(
            self.worker, first["instance"]["instance_id"],
            idempotency_key="c-offline-off")
        state = self.service.execution_handoff_state(self.dev, task["id"])
        self.assertIsNone(state["active_lease_id"], "掉线后不得再有 active lease")
        self.assertIsNotNone(state["last_recovered_lease_id"], "须记录已回收的旧租约")

        # 新 Worker 实例接手续跑：fencing 递增
        second = self._instance("c-offline2", "boot-b")
        lease2 = self.service.acquire_lease(
            self.worker, task["id"], worker_id=second["worker"]["id"],
            worker_instance_id=second["instance"]["instance_id"],
            revision_id=task["current_revision_id"], ttl_seconds=300,
            idempotency_key="c-offline-lease2",
        )
        attempt2 = lease2["attempt"]["id"]
        f2 = self.service.execution_handoff_state(self.dev, task["id"])["latest_fencing_token"]
        self.assertGreater(f2, f1, "新实例接手后 fencing_token 必须递增")

        task = self._transition(task["id"], "start_execution", "ready",
                                self.worker, "c-offline-start2")
        task = self._transition(task["id"], "execution_succeeded", "running",
                                self.worker, "c-offline-exec2")
        task = self._transition(task["id"], "start_test", "awaiting_test",
                                self.tester, "c-offline-test")
        repo = self.make_git_repo("c-offline")
        delivery = self.service.create_delivery(
            self.dev, task["id"],
            payload=self.delivery_payload(
                task, attempt2, base_sha=repo["base"], head_sha=repo["head"],
                changed_files=repo["changed_files"], diff_summary=repo["diff_stat"]),
            idempotency_key="c-offline-delivery",
        )["delivery"]
        self.assertTrue(delivery["delivery_id"], "新实例交付须成功")

        # 旧 attempt 写回被 409 拒绝
        stale_attempt_payload = self.delivery_payload(
            task, attempt1, base_sha=repo["base"], head_sha=repo["head"],
            changed_files=repo["changed_files"], diff_summary=repo["diff_stat"])
        with self.assertRaises(DomainError) as old_attempt:
            self.service.create_delivery(
                self.dev, task["id"], payload=stale_attempt_payload,
                idempotency_key="c-offline-old-attempt")
        self.assertEqual(old_attempt.exception.status_code, 409)
        self.assertIn(old_attempt.exception.code,
                      ("attempt_not_ready", "attempt_superseded"))

        # 旧 fencing_token 写回被 409 拒绝（旧 attempt 已 succeeded）
        stale_fence_payload = self.delivery_payload(
            task, attempt2, base_sha=repo["base"], head_sha=repo["head"],
            changed_files=repo["changed_files"], diff_summary=repo["diff_stat"])
        stale_fence_payload["fencing_token"] = 0
        with self.assertRaises(DomainError) as old_fence:
            self.service.create_delivery(
                self.dev, task["id"], payload=stale_fence_payload,
                idempotency_key="c-offline-old-fence")
        self.assertEqual(old_fence.exception.status_code, 409)
        self.assertEqual(old_fence.exception.code, "stale_fencing_token")

        # 旧 revision_no 写回被 409 拒绝（非取消态，直击 stale_revision）
        stale_rev_payload = self.delivery_payload(
            task, attempt2, base_sha=repo["base"], head_sha=repo["head"],
            changed_files=repo["changed_files"], diff_summary=repo["diff_stat"])
        stale_rev_payload["revision_no"] = stale_rev_payload["revision_no"] - 1
        with self.assertRaises(DomainError) as old_rev:
            self.service.create_delivery(
                self.dev, task["id"], payload=stale_rev_payload,
                idempotency_key="c-offline-old-rev")
        self.assertEqual(old_rev.exception.status_code, 409)
        self.assertEqual(old_rev.exception.code, "stale_revision")

        # after_seq 补拉：不丢不重
        channel = self.team_chat.create_team_channel(
            self.service, self.dev, "PRJ-A",
            payload={"channel_key": "prj-a-night", "display_name": "夜间同步"},
            idempotency_key="c-night-channel",
        )["channel"]
        channel_id = channel["channel_id"]
        seqs = []
        for idx in range(3):
            msg = self.team_chat.post_channel_message_human(
                self.service, self.dev, channel_id,
                payload={"body": f"检查点消息 {idx}", "reference_event_ids": [],
                         "mention_actor_ids": [], "attachment_artifact_ids": []},
                idempotency_key=f"c-night-msg-{idx}",
            )["message"]
            seqs.append(msg["seq_id"])
        pulled = self.team_chat.list_channel_messages(
            self.service, self.dev, channel_id, after_seq=seqs[0])
        got = [m["seq_id"] for m in pulled["messages"]]
        self.assertEqual(got, [seqs[1], seqs[2]],
                         "after_seq 补拉必须不丢、不重、按 seq 升序")

    def test_p7_e2e_gui_c_cancel_states_and_old_writes_rejected(self) -> None:
        """取消三态 cancel_requested→stopping→terminated，旧值写回 409。"""
        task = self.create_ready_task("c-cancel")
        worker = self._instance("c-cancel", "boot-c")
        lease = self.service.acquire_lease(
            self.worker, task["id"], worker_id=worker["worker"]["id"],
            worker_instance_id=worker["instance"]["instance_id"],
            revision_id=task["current_revision_id"], ttl_seconds=300,
            idempotency_key="c-cancel-lease",
        )
        attempt = lease["attempt"]["id"]
        task = self._transition(task["id"], "start_execution", "ready",
                                self.worker, "c-cancel-start")

        requested = self.service.request_task_cancel(
            self.dev, task["id"], expected_version=task["version"],
            reason="夜间离线取消", idempotency_key="c-cancel-1")["task"]
        self.assertEqual(requested["cancellation_state"], "cancel_requested")
        self.assertEqual(requested["lifecycle_status"], "cancelling")
        stopping = self.service.mark_task_cancel_stopping(
            self.dev, task["id"], expected_version=requested["version"],
            turn_id="turn-night-1", idempotency_key="c-cancel-2")["task"]
        self.assertEqual(stopping["cancellation_state"], "stopping")
        terminated = self.service.confirm_task_cancel_terminated(
            self.dev, task["id"], expected_version=stopping["version"],
            terminated_pids=[4321], residual_pids=[], idempotency_key="c-cancel-3")["task"]
        self.assertEqual(terminated["cancellation_state"], "terminated")
        self.assertEqual(terminated["lifecycle_status"], "cancelled")

        # 取消后旧 attempt / 旧 revision_no 写回 409
        repo = self.make_git_repo("c-cancel")
        good = self.delivery_payload(
            terminated, attempt, base_sha=repo["base"], head_sha=repo["head"],
            changed_files=repo["changed_files"], diff_summary=repo["diff_stat"])

        old_revision = dict(good)
        old_revision["revision_no"] = good["revision_no"] - 1
        with self.assertRaises(DomainError) as stale_rev:
            self.service.create_delivery(
                self.dev, task["id"], payload=old_revision,
                idempotency_key="c-cancel-old-rev")
        self.assertEqual(stale_rev.exception.status_code, 409)
        self.assertIn(stale_rev.exception.code,
                      ("task_cancelled_or_stopping", "stale_revision"))

        with self.assertRaises(DomainError) as old_attempt:
            self.service.create_delivery(
                self.dev, task["id"], payload=dict(good),
                idempotency_key="c-cancel-old-attempt")
        self.assertEqual(old_attempt.exception.status_code, 409)
        self.assertIn(old_attempt.exception.code,
                      ("task_cancelled_or_stopping", "attempt_not_ready",
                       "attempt_superseded", "stale_fencing_token"))

    def test_p7_e2e_gui_c_node_stale_guard(self) -> None:
        """真实 Node 运行 app.js：旧 revision 切入 state-stale，不渲染、禁用写动作。"""
        out = self.run_node_harness(_NODE_HARNESS, {"op": "stale"})
        self.assertTrue(out["fresh"], "同一 revision 的权威结果应被接受")
        self.assertFalse(out["old"], "旧 revision 结果必须被拒渲染")
        self.assertFalse(out["leaseBad"], "失效 lease 结果必须被拒渲染")
        self.assertTrue(out["isStale"], "拒渲染后须进入 stale 状态")
        self.assertFalse(out["staleHidden"], "须显示 state-stale")
        self.assertEqual(out["snapshotRevision"], 5, "旧结果不得覆盖当前 revision")
        self.assertTrue(out["interventionDisabled"], "stale 下必须禁用写动作")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()