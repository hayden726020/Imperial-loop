"""P2-S5（E2E-A/B/C）收口验收：离线确定性模拟 + 合法宿主 linked Worktree。

严格区分证据口径：
- 本文件全部使用 ``tempfile`` 隔离目录、本地 Python 子进程模拟 ``codex exec --json``
  与临时 git 仓库/宿主 linked ``git worktree add``；**不代表真实在线 Codex E2E-A**。
- 真实在线 ``codex exec`` 在断网沙箱内为 ``[暂不可行]``，由 ``codex --version`` /
  ``codex login status`` 探针与报告如实标注，不以离线 PASS 冒充在线 PASS。
- 外部分支保护保持 ``DEFERRED_TO_PHASE_6``，不标 PASS。

用例覆盖：
- E2E-A：Router 真实入队/领取/回奏 → 意图/控制 → 静态装配 Codex 适配器 →
  合法宿主 linked worktree 改码提交（源仓 HEAD 零污染）→ 原子预留/派发/actual
  幂等结算 → git_deliveries → 角色 B 独立测试/审查（同身份自审 403）→ CI 全通过 →
  受控合并 → 构建/签名/活跃部署 → ``DeliverySummary`` 与 ``agent-activity``。
- E2E-B：失败注入（测试/CI/审查）→ 不放行 → 新修订返工 → 复验通过，两次证据可追溯。
- E2E-C：硬帽不可强制 409 零派发；未知用量保守占用/缺证据 422/补充证据恢复；
  越权与跨项目 403 且零偷跑；三态取消抢占修订 409 零修订落库。
- 另含 1 条 ASGI HTTP 全链路由用例（沙箱回环受限时如实记录）。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.router_runtime import RouterRuntimeService
from control_plane.service import DomainError
from tests.stage1.asgi_client import SyncASGIClient
from tests.test_phase2_executor_budget import (
    _SIMULATOR,
    _bind_adapter,
    _build_scenario,
    _git_ok,
    _make_worktree,
    _row,
    _scalar,
    _write_simulator,
)
from tests.test_phase2_gui_p0 import _seed as _gui_seed
from tests.test_phase2_gui_p0 import _TOKENS as _GUI_TOKENS

_TS = "2026-12-08T00:00:00+00:00"
_SHA256 = "a" * 64
_ARTIFACT_SHA = "1" * 64
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_CAPABILITY = "codex.exec"
_ENV_FP = "local-sandbox-p2s3"
_MODEL = "codex-cli"
_ACTUAL_TOKENS = 100 + 20 + 5 + 30 + 10
_BUDGET_ENVELOPE = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 1000000,
}

_FAIL_SIMULATOR = r'''
import json
import os
import subprocess
import sys


def emit(obj):
    print(json.dumps(obj), flush=True)


emit({"type": "runtime.started", "pid": os.getpid()})
with open(os.path.join(os.getcwd(), "artifact.txt"), "w", encoding="utf-8") as fh:
    fh.write("artifact-buggy\n")
test_source = (
    "import unittest\n"
    "class Probe(unittest.TestCase):\n"
    "    def test_ok(self):\n"
    "        self.assertEqual(1, 2)\n"
)
with open(os.path.join(os.getcwd(), "test_probe.py"), "w", encoding="utf-8") as fh:
    fh.write(test_source)
result = subprocess.run(
    [sys.executable, "-B", "-m", "unittest", "test_probe", "-v"],
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
)
emit({"type": "test.completed", "exit": result.returncode})
emit({
    "type": "turn.completed",
    "usage": {
        "input_tokens": 100,
        "cached_input_tokens": 20,
        "cache_write_input_tokens": 5,
        "output_tokens": 30,
        "reasoning_output_tokens": 10,
    },
})
'''


def _execute(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _make_linked_worktree(root: Path, key: str) -> tuple[Path, Path, str]:
    """在临时源仓经真实 ``git worktree add`` 建 linked worktree。"""
    source = root / f"src-{key}"
    source.mkdir()
    _git_ok(source, "init", "-q")
    _git_ok(source, "config", "user.email", "p2s5@example.invalid")
    _git_ok(source, "config", "user.name", "P2S5")
    (source / "README.md").write_text("base\n", encoding="utf-8")
    _git_ok(source, "add", "README.md")
    _git_ok(source, "commit", "-q", "-m", "init")
    base = _git_ok(source, "rev-parse", "HEAD")
    linked = root / f"linked-{key}"
    _git_ok(
        source,
        "worktree",
        "add",
        "-q",
        "-b",
        f"feat/{key}",
        str(linked),
        base,
    )
    return source, linked, base


def _git_common_dir(worktree: Path) -> Path:
    raw = _git_ok(worktree, "rev-parse", "--git-common-dir")
    return (worktree / raw).resolve()


def _run_test_probe(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "test_probe", "-v"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )


class _E2EMixin:
    maxDiff = None

    def _prepare_scenario(
        self,
        key: str,
        *,
        enforce_token: bool = False,
        enforce_cost: bool = False,
        record_evidence: bool = True,
        max_calls: int = 10,
        sim_mode: str = "ok",
        timeout: float = 30.0,
        extra_env: dict | None = None,
        repo: Path | None = None,
        base: str | None = None,
        simulator_source: str | None = None,
    ) -> dict:
        sc = _build_scenario(
            self.root,
            key,
            enforce_token=enforce_token,
            record_evidence=record_evidence,
            max_calls=max_calls,
            enforce_cost=enforce_cost,
        )
        if repo is None:
            repo, base = _make_worktree(self.root, key)
            assert base is not None
        evidence = self.root / f"ev-{key}"
        evidence.mkdir()
        simulator = self.root / f"sim-{key}.py"
        simulator.write_text(
            simulator_source or _write_simulator(self.root, key).read_text(
                encoding="utf-8"
            ),
            encoding="utf-8",
            newline="\n",
        )
        env = {
            "SIM_MODE": sim_mode,
            "SIM_DB": str(sc["db_path"]),
            "SIM_LEASE": sc["lease_row"]["lease_id"],
            "SIM_TASK": sc["task"]["id"],
            "SIM_MARKER": str(self.root / f"marker-{key}"),
        }
        env.update(extra_env or {})
        adapter = _bind_adapter(
            sc["service"],
            simulator,
            repo,
            evidence,
            env=env,
            timeout=timeout,
        )
        sc.update(
            {
                "repo": repo,
                "base": base,
                "evidence": evidence,
                "simulator": simulator,
                "adapter": adapter,
                "env": env,
                "timeout": timeout,
            }
        )
        self.addCleanup(sc["database"].engine.dispose)
        return sc

    def _run_turn(
        self,
        sc: dict,
        *,
        settlement_key: str,
        idempotency_key: str,
        actor=None,
        bound_tokens: int = 1000,
        timeout: float | None = None,
    ) -> dict:
        return sc["service"].run_codex_executor_turn(
            actor if actor is not None else sc["agent"],
            sc["task"]["id"],
            revision_id=sc["task"]["current_revision_id"],
            revision_no=sc["task"]["current_revision_no"],
            mandate_id=sc["mandate"]["id"],
            expected_mandate_version=sc["mandate"]["mandate_version"],
            profile_id=sc["profile"]["id"],
            agent_instance_id=sc["agent_instance"]["id"],
            session_id=sc["session"]["id"],
            envelope_id=sc["envelope"]["id"],
            prompt="perform deterministic local work",
            expected_base_sha=sc["base"],
            lease_id=sc["lease_row"]["lease_id"],
            lease_epoch=int(sc["lease_row"]["epoch"]),
            fencing_token=int(sc["lease_row"]["fencing_token"]),
            attempt_id=sc["attempt"]["id"],
            capability_key=_CAPABILITY,
            model_capabilities=[_CAPABILITY],
            available_tools=["read_file"],
            required_capabilities=[_CAPABILITY],
            required_tools=["read_file"],
            env_fingerprint=_ENV_FP,
            bound_tokens=bound_tokens,
            timeout_seconds=sc["timeout"] if timeout is None else timeout,
            settlement_idempotency_key=settlement_key,
            idempotency_key=idempotency_key,
        )

    def _transition(
        self, sc: dict, transition: str, *, actor, from_status: str
    ) -> dict:
        current = sc["service"].get_task(sc["developer"], sc["task"]["id"])
        result = sc["service"].transition_task(
            actor,
            sc["task"]["id"],
            transition=transition,
            expected_lifecycle_status=from_status,
            expected_version=current["version"],
            payload={},
            idempotency_key=f"{sc['key']}-{transition}-v{current['version']}",
        )
        sc["task"] = result["task"]
        return result["task"]

    def _create_delivery(
        self,
        sc: dict,
        *,
        head_sha: str,
        base_sha: str,
        key: str,
        changed_files: list[str],
        actor=None,
    ) -> dict:
        return sc["service"].create_delivery(
            actor if actor is not None else sc["developer"],
            sc["task"]["id"],
            payload={
                "revision_id": sc["task"]["current_revision_id"],
                "revision_no": sc["task"]["current_revision_no"],
                "attempt_id": sc["attempt"]["id"],
                "base_sha": base_sha,
                "head_sha": head_sha,
                "branch_name": "feat/p2-s5",
                "worktree_ref": f"wt-{sc['key']}",
                "changed_files": changed_files,
                "diff_summary": "e2e artifact + probe test",
                "fencing_token": int(sc["lease_row"]["fencing_token"]),
            },
            idempotency_key=key,
        )["delivery"]

    def _review(
        self,
        sc: dict,
        *,
        head_sha: str,
        base_sha: str,
        verdict: str,
        exit_code: int,
        key: str,
        failure_reason: str = "",
    ) -> dict:
        return sc["service"].submit_acceptance_review(
            sc["tester"],
            sc["task"]["id"],
            payload={
                "revision_id": sc["task"]["current_revision_id"],
                "revision_no": sc["task"]["current_revision_no"],
                "attempt_id": sc["attempt"]["id"],
                "base_sha": base_sha,
                "head_sha": head_sha,
                "branch_name": "feat/p2-s5",
                "verdict": verdict,
                "commands": [
                    {
                        "command": "python -B -m unittest test_probe -v",
                        "working_dir": ".",
                        "exit_code": exit_code,
                        "output_summary": (
                            "probe ok" if exit_code == 0 else "probe failed"
                        ),
                        "env_summary": "local python",
                        "started_at": _TS,
                        "finished_at": _TS,
                    }
                ],
                "failure_reason": failure_reason,
            },
            idempotency_key=key,
        )["review"]

    def _ci(
        self,
        sc: dict,
        delivery_id: str,
        *,
        head_sha: str,
        status: str,
        exit_code: int,
        evidence_sha256: str,
        key: str,
    ) -> dict:
        return sc["service"].record_ci_check(
            sc["developer"],
            delivery_id,
            payload={
                "head_sha": head_sha,
                "check_name": "unit-test",
                "status": status,
                "exit_code": exit_code,
                "evidence_sha256": evidence_sha256,
                "run_ref": f"local/{key}",
            },
            idempotency_key=key,
        )["ci_check"]

    def _merge_build_deploy(
        self,
        sc: dict,
        delivery_id: str,
        review_id: str,
        *,
        head_sha: str,
        base_sha: str,
        key: str,
        version_tag: str,
        merge_actor=None,
    ) -> dict:
        merge = sc["service"].create_merge(
            merge_actor if merge_actor is not None else sc["governor"],
            sc["task"]["id"],
            payload={
                "merge_level": "M1",
                "expected_revision_no": sc["task"]["current_revision_no"],
                "delivery_id": delivery_id,
                "expected_base_sha": base_sha,
                "head_sha": head_sha,
                "merge_sha": "d" * 40,
                "target_branch": "main",
                "xingbu_review_ref": review_id,
                "xingbu_verdict": "passed",
                "ci_check_summary": "unit-test passed",
            },
            idempotency_key=f"{key}-merge",
        )["merge"]
        build = sc["service"].create_release_build(
            sc["governor"],
            sc["project"]["id"],
            payload={
                "version_tag": version_tag,
                "git_commit_sha": head_sha,
                "merge_record_id": merge["merge_id"],
                "artifact_uri": f"artifact://{key}",
                "artifact_sha256": _ARTIFACT_SHA,
                "signature_ref": f"sig-{key}",
                "signature_status": "verified",
                "platform_compat": {
                    "web": {"status": "verified", "note": "local sandbox"},
                    "desktop": {"status": "not_applicable", "note": ""},
                    "mobile": {"status": "not_applicable", "note": ""},
                },
            },
            idempotency_key=f"{key}-build",
        )["build"]
        verified = sc["service"].verify_release_build(
            sc["governor"],
            build["build_id"],
            payload={"outcome": "verified"},
            idempotency_key=f"{key}-build-verify",
        )["build"]
        deployed = sc["service"].deploy_release(
            sc["governor"],
            sc["project"]["id"],
            payload={
                "build_id": verified["build_id"],
                "target_env": "staging",
                "release_level": "R1",
                "deployment_ref": "https://preview.example.invalid/e2e",
            },
            idempotency_key=f"{key}-deploy",
        )
        return {
            "merge": merge,
            "build": verified,
            "deployment": deployed["deployment"],
            "active_release": deployed["active_release"],
        }


class Phase2E2EATest(_E2EMixin, unittest.TestCase):
    """E2E-A：离线确定性 + 合法宿主 linked Worktree 全链闭环。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-s5-a-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_e2e_a_offline_deterministic_and_host_worktree_closure(self) -> None:
        source, linked, base = _make_linked_worktree(self.root, "e2ea")
        sc = self._prepare_scenario("e2ea", repo=linked, base=base, sim_mode="write")
        service = sc["service"]

        self.assertEqual(_git_common_dir(linked), (source / ".git").resolve())
        self.assertEqual(
            _git_ok(source, "rev-parse", "HEAD"), base
        )
        self.assertFalse((Path.cwd() / "artifact.txt").exists())
        guard = service._kernel_guard
        self.assertIsNotNone(guard)
        self.assertTrue(guard.verify_ready()["ready"])
        self.assertIs(
            service.adapters.executors["codex_cli"], sc["adapter"]
        )

        runtime = RouterRuntimeService(sc["database"])
        inbound = runtime.enqueue_router_event(
            sc["developer"],
            project_id=sc["project"]["id"],
            conversation_ref=f"workbench:{sc['developer'].actor_id}",
            visibility_scope="personal_private",
            event_type="control",
            payload_ref="intent:e2e-a-inbound",
            payload_sha256=_SHA256,
            idempotency_key="router-e2ea-in",
            task_id=sc["task"]["id"],
        )
        self.assertFalse(inbound["deduped"])
        in_batch = runtime.claim_router_inbox(
            sc["developer"], scope_keys=[inbound["scope_key"]], max_batch=1
        )
        self.assertIsNotNone(in_batch["batch_id"])
        in_auth = runtime.authorize_router_batch(
            sc["developer"], batch_id=in_batch["batch_id"]
        )
        self.assertTrue(in_auth["items"][0]["authorized"])
        in_done = runtime.complete_router_event(
            sc["developer"],
            event_id=inbound["event_id"],
            fencing_token=int(in_batch["items"][0]["fencing_token"]),
            status="done",
        )
        self.assertEqual(in_done["event"]["status"], "done")
        self.assertEqual(in_done["event"]["task_id"], sc["task"]["id"])

        self._transition(sc, "start_execution", actor=sc["worker"], from_status="ready")
        result = self._run_turn(
            sc, settlement_key="settle-e2ea", idempotency_key="run-e2ea"
        )
        self.assertEqual(result["executor_kind"], "codex_cli")
        self.assertEqual(result["usage"]["kind"], "actual")
        self.assertEqual(result["usage"]["tokens"], _ACTUAL_TOKENS)
        self.assertEqual(result["termination"]["residual_pids"], [])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT active_slots_held FROM task_budget_envelopes WHERE id = ?",
                (sc["envelope"]["id"],),
            ),
            0,
        )
        settled_count = _scalar(
            sc["db_path"],
            "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
            (sc["task"]["id"],),
        )
        replay_settle = service.settle_budget_reservation(
            sc["agent"],
            result["reservation"]["id"],
            usage_kind="actual",
            actual_calls=result["usage"]["calls"],
            actual_tokens=result["usage"]["tokens"],
            actual_cost_micros=result["usage"]["cost_micros"],
            evidence_ref=result["events"]["ref"],
            idempotency_key="settle-e2ea",
        )
        self.assertEqual(replay_settle["reservation"]["status"], "settled")
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
                (sc["task"]["id"],),
            ),
            settled_count,
        )

        artifact = linked / "artifact.txt"
        self.assertTrue(artifact.is_file())
        self.assertEqual(artifact.read_text(encoding="utf-8").strip(), "artifact-v1")
        events_path = Path(result["events"]["path"])
        self.assertTrue(events_path.is_file())
        self.assertEqual(
            result["events"]["sha256"],
            hashlib.sha256(events_path.read_bytes()).hexdigest(),
        )
        events = [
            json.loads(line)
            for line in events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(events[-1]["type"], "turn.completed")
        self.assertIn("test.completed", [item["type"] for item in events])

        _git_ok(linked, "add", "artifact.txt", "test_probe.py")
        _git_ok(linked, "commit", "-q", "-m", "e2e-a artifact")
        head = _git_ok(linked, "rev-parse", "HEAD")
        self.assertNotEqual(head, base)
        self.assertEqual(_git_ok(source, "rev-parse", "HEAD"), base)
        self.assertFalse((source / "artifact.txt").exists())

        self._transition(
            sc, "execution_succeeded", actor=sc["worker"], from_status="running"
        )
        self._transition(
            sc, "start_test", actor=sc["tester"], from_status="awaiting_test"
        )

        service.create_module_rule(
            sc["developer"],
            sc["project"]["id"],
            payload={
                "module_key": "e2e-artifact",
                "path_prefixes": ["artifact.txt"],
                "required_ci_checks": ["unit-test"],
                "required_review_layers": [],
                "min_merge_tier": "M1",
            },
            idempotency_key="rule-e2ea",
        )
        delivery = self._create_delivery(
            sc,
            head_sha=head,
            base_sha=base,
            key="delivery-e2ea",
            changed_files=["artifact.txt", "test_probe.py"],
            actor=sc["governor"],
        )
        self.assertTrue(delivery["delivery_id"])

        probe = _run_test_probe(linked)
        self.assertEqual(probe.returncode, 0, probe.stderr)
        with self.assertRaises(DomainError) as ctx:
            sc["service"].submit_acceptance_review(
                sc["governor"],
                sc["task"]["id"],
                payload={
                    "revision_id": sc["task"]["current_revision_id"],
                    "revision_no": sc["task"]["current_revision_no"],
                    "attempt_id": sc["attempt"]["id"],
                    "base_sha": base,
                    "head_sha": head,
                    "branch_name": "feat/p2-s5",
                    "verdict": "passed",
                    "commands": [
                        {
                            "command": "python -B -m unittest test_probe -v",
                            "working_dir": ".",
                            "exit_code": 0,
                            "output_summary": "probe ok",
                            "env_summary": "local python",
                            "started_at": _TS,
                            "finished_at": _TS,
                        }
                    ],
                    "failure_reason": "",
                },
                idempotency_key="review-self-e2ea",
            )
        self.assertEqual(ctx.exception.code, "self_acceptance_forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

        review = self._review(
            sc,
            head_sha=head,
            base_sha=base,
            verdict="passed",
            exit_code=0,
            key="review-e2ea",
        )
        self.assertEqual(review["verdict"], "passed")

        ci = self._ci(
            sc,
            delivery["delivery_id"],
            head_sha=head,
            status="passed",
            exit_code=0,
            evidence_sha256=result["events"]["sha256"],
            key="ci-e2ea",
        )
        self.assertEqual(ci["status"], "passed")

        released = self._merge_build_deploy(
            sc,
            delivery["delivery_id"],
            review["review_id"],
            head_sha=head,
            base_sha=base,
            key="e2ea",
            version_tag="v-e2e-a",
            merge_actor=sc["agent"],
        )
        self.assertEqual(released["build"]["status"], "verified")
        self.assertEqual(released["deployment"]["target_env"], "staging")

        summary = service.get_task_delivery_summary(
            sc["developer"], sc["task"]["id"]
        )
        self.assertEqual(summary["delivery_id"], delivery["delivery_id"])
        self.assertTrue(summary["gate"]["allowed"], summary["gate"])
        self.assertIsNotNone(summary["try_entry"])
        self.assertIsNone(summary["unavailable_reason"])
        self.assertEqual(
            summary["try_entry"]["url"],
            "https://preview.example.invalid/e2e",
        )
        self.assertEqual(summary["diff_stat"]["changed_files"], 2)
        self.assertNotIn("\n", summary["machine_status_badge"])
        self.assertEqual(
            summary["external_branch_protection_status"], "DEFERRED_TO_PHASE_6"
        )
        self.assertNotEqual(summary["external_branch_protection_status"], "PASS")
        self.assertEqual(summary["r3_approval_status"], "not_required")
        kinds = {item["kind"] for item in summary["evidence_refs"]}
        self.assertTrue(
            {"delivery", "ci_check", "acceptance_review", "merge_record",
             "release_build", "release_deployment"}.issubset(kinds),
            kinds,
        )
        self.assertIn(result["events"]["sha256"], {
            item["sha256"] for item in summary["evidence_refs"]
        })

        activity = service.list_project_agent_activity(
            sc["developer"], sc["project"]["id"]
        )
        by_task = {item["task_id"]: item for item in activity["items"]}
        self.assertIn(sc["task"]["id"], by_task)
        self.assertTrue(by_task[sc["task"]["id"]]["current_action"])
        self.assertTrue(by_task[sc["task"]["id"]]["outcome"])

        outbound = runtime.enqueue_router_event(
            sc["developer"],
            project_id=sc["project"]["id"],
            conversation_ref="conversation:delivery-summary-e2ea",
            visibility_scope="personal_private",
            event_type="control",
            payload_ref=f"delivery_summary:{sc['task']['id']}",
            payload_sha256=result["events"]["sha256"],
            idempotency_key="router-e2ea-out",
            task_id=sc["task"]["id"],
        )
        self.assertFalse(outbound["deduped"])
        out_batch = runtime.claim_router_inbox(
            sc["developer"], scope_keys=[outbound["scope_key"]], max_batch=1
        )
        self.assertIsNotNone(out_batch["batch_id"])
        out_auth = runtime.authorize_router_batch(
            sc["developer"], batch_id=out_batch["batch_id"]
        )
        self.assertTrue(out_auth["items"][0]["authorized"])
        done = runtime.complete_router_event(
            sc["developer"],
            event_id=outbound["event_id"],
            fencing_token=int(out_batch["items"][0]["fencing_token"]),
            status="done",
        )
        self.assertEqual(done["event"]["status"], "done")
        replay = runtime.get_router_inbox_event(
            sc["developer"], outbound["event_id"], project_id=sc["project"]["id"]
        )
        self.assertEqual(replay["event"]["status"], "done")
        self.assertEqual(replay["event"]["task_id"], sc["task"]["id"])

        sc["database"].engine.dispose()
        _git_ok(source, "worktree", "remove", "--force", str(linked))
        self.assertFalse(linked.exists())
        self.assertEqual(_git_ok(source, "rev-parse", "HEAD"), base)


class Phase2E2EBTest(_E2EMixin, unittest.TestCase):
    """E2E-B：失败注入 → 证据返工 → 复验通过。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-s5-b-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_e2e_b_failure_injection_rework_and_reverification(self) -> None:
        sc = self._prepare_scenario(
            "e2eb",
            sim_mode="fail",
            simulator_source=_FAIL_SIMULATOR,
        )
        service = sc["service"]
        self._transition(sc, "start_execution", actor=sc["worker"], from_status="ready")

        failed_run = self._run_turn(
            sc, settlement_key="settle-e2eb-1", idempotency_key="run-e2eb-1"
        )
        self.assertEqual(failed_run["usage"]["kind"], "actual")
        _git_ok(sc["repo"], "add", "artifact.txt", "test_probe.py")
        _git_ok(sc["repo"], "commit", "-q", "-m", "buggy artifact")
        bad_head = _git_ok(sc["repo"], "rev-parse", "HEAD")
        probe = _run_test_probe(sc["repo"])
        self.assertNotEqual(probe.returncode, 0)
        self._transition(
            sc, "execution_succeeded", actor=sc["worker"], from_status="running"
        )
        self._transition(
            sc, "start_test", actor=sc["tester"], from_status="awaiting_test"
        )

        failed_delivery = self._create_delivery(
            sc,
            head_sha=bad_head,
            base_sha=sc["base"],
            key="delivery-e2eb-1",
            changed_files=["artifact.txt", "test_probe.py"],
        )
        failed_review = self._review(
            sc,
            head_sha=bad_head,
            base_sha=sc["base"],
            verdict="failed",
            exit_code=1,
            key="review-e2eb-1",
            failure_reason="unit probe failed",
        )
        self._ci(
            sc,
            failed_delivery["delivery_id"],
            head_sha=bad_head,
            status="failed",
            exit_code=1,
            evidence_sha256=failed_run["events"]["sha256"],
            key="ci-e2eb-1",
        )
        _execute(
            sc["db_path"],
            "INSERT INTO task_events "
            "(event_id, task_id, event_type, actor_id, payload_json, "
            " idempotency_key, created_at) "
            "VALUES ('EVT-E2EB-CLAIM', ?, 'task.note', ?, ?, "
            " 'evt-e2eb-claim', ?)",
            (
                sc["task"]["id"],
                sc["agent"].actor_id,
                json.dumps(
                    {
                        "self_claimed_available": True,
                        "self_claim": "delivery is ready to try",
                    }
                ),
                _TS,
            ),
        )
        self._transition(
            sc, "reopen", actor=sc["developer"], from_status="test_failed"
        )

        blocked = service.get_task_delivery_summary(
            sc["developer"], sc["task"]["id"]
        )
        self.assertFalse(blocked["gate"]["allowed"], blocked["gate"])
        self.assertIsNone(blocked["try_entry"])
        self.assertTrue(blocked["unavailable_reason"])
        self.assertFalse(blocked["available"])
        with self.assertRaises(DomainError) as ctx:
            service.create_merge(
                sc["governor"],
                sc["task"]["id"],
                payload={
                    "merge_level": "M1",
                    "expected_revision_no": sc["task"]["current_revision_no"],
                    "delivery_id": failed_delivery["delivery_id"],
                    "expected_base_sha": sc["base"],
                    "head_sha": bad_head,
                    "merge_sha": "d" * 40,
                    "target_branch": "main",
                    "xingbu_review_ref": failed_review["review_id"],
                    "xingbu_verdict": "passed",
                    "ci_check_summary": "unit-test failed before rework",
                },
                idempotency_key="merge-e2eb-blocked",
            )
        self.assertIn(
            ctx.exception.status_code,
            {403, 409},
            f"{ctx.exception.code}: {ctx.exception.message}",
        )

        old_mandate_id = sc["mandate"]["id"]
        old_instance_id = sc["agent_instance"]["id"]
        redo = service.create_revision(
            sc["developer"],
            sc["task"]["id"],
            expected_revision_no=sc["task"]["current_revision_no"],
            title="rework e2e-b",
            goal="fix failing probe",
            acceptance_criteria=["probe passes"],
            constraints=["isolated worktree only"],
            idempotency_key="revision-e2eb-2",
        )
        sc["task"] = redo["task"]
        self.assertEqual(sc["task"]["current_revision_no"], 2)
        sc["mandate"] = service.issue_task_mandate(
            sc["developer"],
            sc["task"]["id"],
            revision_id=sc["task"]["current_revision_id"],
            allowed_actions=["task.read"],
            allowed_tools=["read_file"],
            allowed_executors=["codex_cli"],
            allowed_path_prefixes=["control_plane/"],
            budget_envelope=_BUDGET_ENVELOPE,
            idempotency_key="mnd-e2eb-2",
        )["mandate"]
        old_instance_row = _row(
            sc["db_path"],
            "SELECT bound_mandate_id FROM agent_instances WHERE id = ?",
            (old_instance_id,),
        )
        self.assertEqual(old_instance_row["bound_mandate_id"], old_mandate_id)
        old_instance_state = _row(
            sc["db_path"],
            "SELECT lifecycle_status, version FROM agent_instances WHERE id = ?",
            (old_instance_id,),
        )
        stopped_old = service.transition_agent_instance(
            sc["developer"],
            old_instance_id,
            target_status="stopped",
            expected_version=int(old_instance_state["version"]),
            reason="revision_superseded_rework",
            idempotency_key="stop-e2eb-1",
        )
        self.assertEqual(stopped_old["agent_instance"]["lifecycle_status"], "stopped")
        old_instance_row_after = _row(
            sc["db_path"],
            "SELECT bound_mandate_id FROM agent_instances WHERE id = ?",
            (old_instance_id,),
        )
        self.assertEqual(old_instance_row_after["bound_mandate_id"], old_mandate_id)
        new_instance = service.spawn_agent_instance(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            node_id=sc["worker_row"]["id"],
            daemon_instance_id=sc["daemon"]["instance_id"],
            bound_task_id=sc["task"]["id"],
            bound_mandate_id=sc["mandate"]["id"],
            idempotency_key="spawn-e2eb-2",
        )["agent_instance"]
        self.assertNotEqual(new_instance["id"], old_instance_id)
        sc["agent_instance"] = new_instance
        sc["session"] = service.open_agent_session(
            sc["worker"],
            new_instance["id"],
            executor_kind="codex_cli",
            task_id=sc["task"]["id"],
            mandate_id=sc["mandate"]["id"],
            idempotency_key="open-e2eb-2",
        )["session"]
        new_lease = service.acquire_lease(
            sc["worker"],
            sc["task"]["id"],
            worker_id=sc["worker_row"]["id"],
            worker_instance_id=sc["daemon"]["instance_id"],
            revision_id=sc["task"]["current_revision_id"],
            ttl_seconds=300,
            idempotency_key="lease-e2eb-2",
            agent_instance_id=sc["agent_instance"]["id"],
            session_id=sc["session"]["id"],
        )
        self.assertTrue(new_lease)
        sc["lease_row"] = _row(
            sc["db_path"],
            "SELECT lease_id, epoch, fencing_token, status FROM execution_leases "
            "WHERE task_id = ? AND status = 'active'",
            (sc["task"]["id"],),
        )
        sc["attempt"] = _row(
            sc["db_path"],
            "SELECT id, status, revision_id, fencing_token FROM execution_attempts "
            "WHERE task_id = ? ORDER BY id DESC LIMIT 1",
            (sc["task"]["id"],),
        )
        sc["base"] = bad_head
        sc["simulator"].write_text(_SIMULATOR, encoding="utf-8", newline="\n")
        sc["env"]["SIM_MODE"] = "write"
        sc["adapter"] = _bind_adapter(
            service,
            sc["simulator"],
            sc["repo"],
            sc["evidence"],
            env=sc["env"],
            timeout=sc["timeout"],
        )
        self._transition(
            sc, "start_execution", actor=sc["worker"], from_status="ready"
        )

        fixed_run = self._run_turn(
            sc, settlement_key="settle-e2eb-2", idempotency_key="run-e2eb-2"
        )
        self.assertEqual(fixed_run["usage"]["kind"], "actual")
        _git_ok(sc["repo"], "add", "artifact.txt", "test_probe.py")
        _git_ok(sc["repo"], "commit", "-q", "-m", "fixed artifact")
        good_head = _git_ok(sc["repo"], "rev-parse", "HEAD")
        self.assertNotEqual(good_head, bad_head)
        probe = _run_test_probe(sc["repo"])
        self.assertEqual(probe.returncode, 0, probe.stderr)

        self._transition(
            sc, "execution_succeeded", actor=sc["worker"], from_status="running"
        )
        self._transition(
            sc, "start_test", actor=sc["tester"], from_status="awaiting_test"
        )
        good_delivery = self._create_delivery(
            sc,
            head_sha=good_head,
            base_sha=bad_head,
            key="delivery-e2eb-2",
            changed_files=["artifact.txt", "test_probe.py"],
        )
        review = self._review(
            sc,
            head_sha=good_head,
            base_sha=bad_head,
            verdict="passed",
            exit_code=0,
            key="review-e2eb-2",
        )
        self._ci(
            sc,
            good_delivery["delivery_id"],
            head_sha=good_head,
            status="passed",
            exit_code=0,
            evidence_sha256=fixed_run["events"]["sha256"],
            key="ci-e2eb-2",
        )
        self._merge_build_deploy(
            sc,
            good_delivery["delivery_id"],
            review["review_id"],
            head_sha=good_head,
            base_sha=bad_head,
            key="e2eb",
            version_tag="v-e2e-b",
        )

        summary = service.get_task_delivery_summary(
            sc["developer"], sc["task"]["id"]
        )
        self.assertEqual(summary["source_revision"]["revision_no"], 2)
        self.assertTrue(summary["gate"]["allowed"], summary["gate"])
        self.assertIsNotNone(summary["try_entry"])
        self.assertIsNone(summary["unavailable_reason"])
        self.assertEqual(summary["review_status"], "passed")
        self.assertEqual(
            summary["external_branch_protection_status"], "DEFERRED_TO_PHASE_6"
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM ci_check_results WHERE task_id = ?",
                (sc["task"]["id"],),
            ),
            2,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(DISTINCT evidence_sha256) FROM ci_check_results "
                "WHERE task_id = ?",
                (sc["task"]["id"],),
            ),
            2,
        )


class Phase2E2ECTest(_E2EMixin, unittest.TestCase):
    """E2E-C：预算不可强制/未知用量/越权/三态取消。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-s5-c-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_e2e_c_budget_unknown_privilege_and_cancel_guards(self) -> None:
        hard = self._prepare_scenario("e2ec-hard", enforce_token=True)
        marker = Path(hard["env"]["SIM_MARKER"])
        with self.assertRaises(DomainError) as ctx:
            self._run_turn(
                hard, settlement_key="settle-e2ec-hard", idempotency_key="run-e2ec-hard"
            )
        self.assertEqual(ctx.exception.code, "budget_bound_unenforceable")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertFalse(marker.exists())
        self.assertEqual(hard["adapter"].started_turns, [])
        self.assertEqual(
            _scalar(
                hard["db_path"],
                "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
                (hard["task"]["id"],),
            ),
            0,
        )

        unknown = self._prepare_scenario(
            "e2ec-unknown",
            max_calls=1,
            sim_mode="sleep",
            timeout=8.0,
            extra_env={"SIM_SLEEP": "20"},
        )
        result = self._run_turn(
            unknown,
            settlement_key="settle-e2ec-unknown",
            idempotency_key="run-e2ec-unknown",
        )
        self.assertEqual(result["usage"]["kind"], "unknown")
        self.assertTrue(result["termination"]["terminated"])
        self.assertEqual(result["termination"]["residual_pids"], [])
        self.assertEqual(
            _row(
                unknown["db_path"],
                "SELECT status, usage_kind, held_tokens FROM budget_reservations "
                "WHERE id = ?",
                (result["reservation"]["id"],),
            ),
            {
                "status": "conservative_held",
                "usage_kind": "unknown",
                "held_tokens": 1000,
            },
        )
        with self.assertRaises(DomainError) as ctx:
            unknown["service"].reserve_budget(
                unknown["agent"],
                envelope_id=unknown["envelope"]["id"],
                mandate_id=unknown["mandate"]["id"],
                expected_mandate_version=unknown["mandate"]["mandate_version"],
                agent_instance_id=unknown["agent_instance"]["id"],
                session_id=unknown["session"]["id"],
                executor_kind="codex_cli",
                bound_enforcement_mode="unenforceable",
                slots=1,
                calls=1,
                bound_tokens=500,
                idempotency_key="blocked-e2ec",
            )
        self.assertEqual(ctx.exception.code, "budget_conservative_hold_blocked")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as ctx:
            unknown["service"].reconcile_conservative_hold(
                unknown["agent"],
                result["reservation"]["id"],
                resolution="reconciled_released",
                verified_calls=1,
                verified_tokens=1000,
                verified_cost_micros=0,
                evidence_ref="",
                evidence_sha256=_SHA256,
                idempotency_key="recon-e2ec-missing",
            )
        self.assertEqual(ctx.exception.code, "reconciliation_evidence_required")
        self.assertEqual(ctx.exception.status_code, 422)
        reconciled = unknown["service"].reconcile_conservative_hold(
            unknown["agent"],
            result["reservation"]["id"],
            resolution="reconciled_released",
            verified_calls=1,
            verified_tokens=1000,
            verified_cost_micros=0,
            evidence_ref=result["events"]["ref"],
            evidence_sha256=result["events"]["sha256"],
            idempotency_key="recon-e2ec-ok",
        )
        self.assertEqual(reconciled["reservation"]["status"], "reconciled_released")
        restored = unknown["service"].reserve_budget(
            unknown["agent"],
            envelope_id=unknown["envelope"]["id"],
            mandate_id=unknown["mandate"]["id"],
            expected_mandate_version=unknown["mandate"]["mandate_version"],
            agent_instance_id=unknown["agent_instance"]["id"],
            session_id=unknown["session"]["id"],
            executor_kind="codex_cli",
            bound_enforcement_mode="unenforceable",
            slots=1,
            calls=1,
            bound_tokens=500,
            idempotency_key="reserve-e2ec-restored",
        )
        self.assertTrue(restored["reservation"]["id"])
        self.assertEqual(restored["reservation"]["status"], "reserved")

        privileged = self._prepare_scenario("e2ec-auth")
        with self.assertRaises(DomainError) as ctx:
            self._run_turn(
                privileged,
                settlement_key="settle-e2ec-auth",
                idempotency_key="run-e2ec-auth",
                actor=privileged["worker"],
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(privileged["adapter"].started_turns, [])

        with self.assertRaises(DomainError) as ctx:
            privileged["service"].run_codex_executor_turn(
                privileged["worker"],
                "TASK-DOES-NOT-EXIST",
                revision_id="REV-DOES-NOT-EXIST",
                revision_no=1,
                mandate_id=privileged["mandate"]["id"],
                expected_mandate_version=privileged["mandate"]["mandate_version"],
                profile_id=privileged["profile"]["id"],
                agent_instance_id=privileged["agent_instance"]["id"],
                session_id=privileged["session"]["id"],
                envelope_id=privileged["envelope"]["id"],
                prompt="probe",
                expected_base_sha=privileged["base"],
                idempotency_key="run-e2ec-auth-missing",
            )
        self.assertEqual(ctx.exception.status_code, 403)

        other = privileged["service"].create_project(
            privileged["governor"],
            name="P2S5 Other",
            description="cross project",
            idempotency_key="prj-e2ec-other",
        )["project"]
        other_task = privileged["service"].create_task(
            privileged["governor"],
            project_id=other["id"],
            title="other",
            goal="other",
            priority="P2",
            difficulty="D1",
            acceptance_criteria=["a"],
            constraints=["c"],
            idempotency_key="task-e2ec-other",
        )["task"]
        with self.assertRaises(DomainError) as ctx:
            privileged["service"].run_codex_executor_turn(
                privileged["worker"],
                other_task["id"],
                revision_id=other_task["current_revision_id"],
                revision_no=other_task["current_revision_no"],
                mandate_id=privileged["mandate"]["id"],
                expected_mandate_version=privileged["mandate"]["mandate_version"],
                profile_id=privileged["profile"]["id"],
                agent_instance_id=privileged["agent_instance"]["id"],
                session_id=privileged["session"]["id"],
                envelope_id=privileged["envelope"]["id"],
                prompt="probe",
                expected_base_sha=privileged["base"],
                idempotency_key="run-e2ec-cross",
            )
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(privileged["adapter"].started_turns, [])

        with self.assertRaises(DomainError) as ctx:
            privileged["service"].run_codex_executor_turn(
                privileged["developer"],
                other_task["id"],
                revision_id=other_task["current_revision_id"],
                revision_no=other_task["current_revision_no"],
                mandate_id=privileged["mandate"]["id"],
                expected_mandate_version=privileged["mandate"]["mandate_version"],
                profile_id=privileged["profile"]["id"],
                agent_instance_id=privileged["agent_instance"]["id"],
                session_id=privileged["session"]["id"],
                envelope_id=privileged["envelope"]["id"],
                prompt="probe",
                expected_base_sha=privileged["base"],
                idempotency_key="run-e2ec-cross-dev",
            )
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(privileged["adapter"].started_turns, [])

        cancel = self._prepare_scenario(
            "e2ec-cancel",
            sim_mode="sleep",
            timeout=60.0,
            extra_env={"SIM_SLEEP": "60"},
        )
        current = cancel["service"].get_task(
            cancel["developer"], cancel["task"]["id"]
        )
        cancel["service"].request_task_cancel(
            cancel["developer"],
            cancel["task"]["id"],
            expected_version=current["version"],
            reason="e2e-c cancel",
            idempotency_key="cancel-e2ec",
        )
        revisions_before = _scalar(
            cancel["db_path"],
            "SELECT COUNT(*) FROM task_revisions WHERE task_id = ?",
            (cancel["task"]["id"],),
        )
        with self.assertRaises(DomainError) as ctx:
            cancel["service"].create_revision(
                cancel["developer"],
                cancel["task"]["id"],
                expected_revision_no=cancel["task"]["current_revision_no"],
                title="should be preempted",
                goal="should be preempted",
                acceptance_criteria=["a"],
                constraints=["c"],
                idempotency_key="revision-e2ec",
            )
        self.assertEqual(ctx.exception.code, "task_cancel_preempts_revision")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(
                cancel["db_path"],
                "SELECT COUNT(*) FROM task_revisions WHERE task_id = ?",
                (cancel["task"]["id"],),
            ),
            revisions_before,
        )

        from control_plane.adapters.boundaries import AuthorizedTurnRequest

        handle = cancel["adapter"].start_turn(
            AuthorizedTurnRequest(
                project_id=cancel["project"]["id"],
                actor_id=cancel["agent"].actor_id,
                task_id=cancel["task"]["id"],
                prompt="sleeping turn for three-state cancel",
            )
        )
        after_cancel = cancel["service"].get_task(
            cancel["developer"], cancel["task"]["id"]
        )
        self.assertEqual(after_cancel["cancellation_state"], "cancel_requested")
        stopping = cancel["service"].mark_task_cancel_stopping(
            cancel["developer"],
            cancel["task"]["id"],
            expected_version=after_cancel["version"],
            turn_id=handle.turn_id,
            idempotency_key="stop-e2ec",
        )
        self.assertEqual(stopping["task"]["cancellation_state"], "stopping")
        terminated = cancel["service"].cancel_task_with_executor(
            cancel["developer"],
            cancel["task"]["id"],
            expected_version=stopping["task"]["version"],
            turn_id=handle.turn_id,
            executor_kind="codex_cli",
            idempotency_key="cte-e2ec",
        )
        self.assertEqual(terminated["task"]["cancellation_state"], "terminated")
        self.assertEqual(terminated["task"]["lifecycle_status"], "cancelled")
        self.assertEqual(
            _row(
                cancel["db_path"],
                "SELECT cancellation_state FROM tasks WHERE id = ?",
                (cancel["task"]["id"],),
            )["cancellation_state"],
            "terminated",
        )


class Phase2E2EHttpTest(unittest.TestCase):
    """E2E-A HTTP 路由闭环（断网沙箱可能回环受限，如实记录）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-s5-http-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "e2e-http.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _gui_seed(self.db_path)
        self.app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        self.client = SyncASGIClient(self.app)

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _headers(self, token: str, key: str = "k-e2e") -> dict:
        return {"X-Actor-Token": token, "Idempotency-Key": key}

    def test_http_route_closure(self) -> None:
        dev = self._headers(_GUI_TOKENS["AGT-DEV"])
        intent = self.client.post(
            "/api/v1/intents",
            json={
                "project_id": "PRJ-A",
                "intent_text": (
                    "创建任务：标题：「E2E 路由」；目标：「闭环」；验收：「返回」"
                ),
            },
            headers=dev,
        )
        self.assertEqual(intent.status_code, 200, intent.text)
        self.assertEqual(intent.json()["classification"], "command")

        queued = self.client.post(
            "/api/v1/projects/PRJ-A/router/messages",
            json={
                "conversation_ref": "workbench:AGT-DEV",
                "visibility_scope": "personal_private",
                "event_type": "control",
                "payload_ref": "chat:e2e-http",
                "payload_sha256": "9" * 64,
            },
            headers=dev,
        )
        self.assertEqual(queued.status_code, 200, queued.text)
        event_id = queued.json()["event_id"]
        inbox = self.client.get(
            f"/api/v1/router/inbox/{event_id}?project_id=PRJ-A", headers=dev
        )
        self.assertEqual(inbox.status_code, 200, inbox.text)
        self.assertEqual(inbox.json()["event"]["event_id"], event_id)

        summary = self.client.get(
            "/api/v1/tasks/TASK-READY/delivery-summary", headers=dev
        )
        self.assertEqual(summary.status_code, 200, summary.text)
        body = summary.json()
        self.assertTrue(body["gate"]["allowed"], body["gate"])
        self.assertIsNotNone(body["try_entry"])
        self.assertIn("2", body["machine_status_badge"])
        self.assertNotIn("\n", body["machine_status_badge"])
        self.assertEqual(
            body["external_branch_protection_status"],
            "DEFERRED_TO_PHASE_6",
        )
        activity = self.client.get(
            "/api/v1/projects/PRJ-A/agent-activity", headers=dev
        )
        self.assertEqual(activity.status_code, 200, activity.text)
        self.assertTrue(activity.json()["items"])

        worker = self._headers(_GUI_TOKENS["AGT-WRK"])
        denied = self.client.get(
            "/api/v1/tasks/TASK-MISSING/delivery-summary", headers=worker
        )
        self.assertEqual(denied.status_code, 403, denied.text)
        anonymous = self.client.get("/api/v1/tasks/TASK-READY/delivery-summary")
        self.assertEqual(anonymous.status_code, 401, anonymous.text)


if __name__ == "__main__":
    unittest.main()
