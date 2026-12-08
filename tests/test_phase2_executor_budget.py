"""P2-S3（P2-EXE）TDD 验收：首种真实 CLI 执行器适配与原子预算对账。

覆盖 P2-EXE-POS-01..03 / NEG-01..04：
- 本地确定性 Python 子进程模拟 `codex exec --json` 的 JSONL 事件流与真实超时树杀；
- 隔离 Worktree 内改码与独立测试、独立验收审查；
- actual/estimated/unknown 结算、保守占用阻断与凭证据对账、结算幂等重放；
- 硬帽 unenforceable 派发前 409、缺能力证据 403、同身份自审 403、Fail-Closed；
- 旧 fencing / 过期修订复核 409 且账本零脏写。

断网沙箱内全部使用 tempfile 隔离目录、临时 git 仓库与本地 Python 子进程；
不进行外网或真实模型调用。真实 Codex 最小调用与宿主 Worktree 核验由总管另行补跑。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from control_plane.adapters.boundaries import (
    AuthorizedTurnRequest,
    StartupIntegrityError,
    build_adapter_registry,
    build_default_adapter_registry,
)
from control_plane.adapters.codex_cli import (
    CodexCliExecutorAdapter,
    build_codex_cli_registry,
    is_pid_alive,
    kill_process_tree,
    parse_codex_jsonl_usage,
)
from control_plane.db import Database
from control_plane.kernel_guard import KernelUnavailableError, MandatoryKernelGuard
from control_plane.service import DomainError, LedgerService

_TS = "2026-12-07T00:00:00+00:00"
_BUDGET = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 1000000,
}
_SHA256 = "a" * 64
_ENV_FP = "local-sandbox-p2s3"
_MODEL = "codex-cli"
_CAPABILITY = "codex.exec"
_ACTUAL_TOKENS = 100 + 20 + 5 + 30 + 10

_SIMULATOR = r'''
import json
import os
import subprocess
import sys
import time


def emit(obj):
    print(json.dumps(obj), flush=True)


marker = os.environ.get("SIM_MARKER")
if marker:
    with open(marker, "a", encoding="utf-8") as fh:
        fh.write("started\n")

mode = os.environ.get("SIM_MODE", "ok")
emit({"type": "runtime.started", "pid": os.getpid()})
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(180)"])
emit({"type": "process.spawned", "pid": child.pid})

if mode == "write":
    with open(os.path.join(os.getcwd(), "artifact.txt"), "w", encoding="utf-8") as fh:
        fh.write("artifact-v1\n")
    test_source = (
        "import unittest\n"
        "class Probe(unittest.TestCase):\n"
        "    def test_ok(self):\n"
        "        self.assertTrue(True)\n"
    )
    with open(
        os.path.join(os.getcwd(), "test_probe.py"), "w", encoding="utf-8"
    ) as fh:
        fh.write(test_source)
    result = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "test_probe", "-v"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    emit({"type": "test.completed", "exit": result.returncode})

if mode == "stale_fencing":
    import sqlite3

    conn = sqlite3.connect(os.environ["SIM_DB"])
    conn.execute(
        "UPDATE execution_leases SET fencing_token = fencing_token + 1 "
        "WHERE lease_id = ?",
        (os.environ["SIM_LEASE"],),
    )
    conn.commit()
    conn.close()

if mode == "stale_revision":
    import sqlite3

    conn = sqlite3.connect(os.environ["SIM_DB"])
    conn.execute(
        "UPDATE tasks SET current_revision_no = current_revision_no + 1 WHERE id = ?",
        (os.environ["SIM_TASK"],),
    )
    conn.commit()
    conn.close()

if mode == "revoked":
    import sqlite3

    conn = sqlite3.connect(os.environ["SIM_DB"])
    conn.execute(
        "UPDATE execution_leases SET status = 'revoked' WHERE lease_id = ?",
        (os.environ["SIM_LEASE"],),
    )
    conn.commit()
    conn.close()

if mode == "sleep":
    time.sleep(float(os.environ.get("SIM_SLEEP", "30")))
else:
    usage = {
        "input_tokens": int(os.environ.get("SIM_IN", "100")),
        "cached_input_tokens": int(os.environ.get("SIM_CACHED", "20")),
        "cache_write_input_tokens": int(os.environ.get("SIM_CACHE_WRITE", "5")),
        "output_tokens": int(os.environ.get("SIM_OUT", "30")),
        "reasoning_output_tokens": int(os.environ.get("SIM_REASONING", "10")),
    }
    emit({"type": "turn.completed", "usage": usage})

try:
    child.terminate()
    child.wait(timeout=5)
except Exception:
    pass
'''

_ORPHAN_SIMULATOR = r'''
import json
import os
import subprocess
import sys


def emit(obj):
    print(json.dumps(obj), flush=True)


emit({"type": "runtime.started", "pid": os.getpid()})
# 子进程继承父进程（模拟器）的 stdout/stderr 管道；主进程随即退出但不杀子进程，
# 从而构造"主进程已退、孤儿子进程仍持有管道写端"的真实场景。
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"])
emit({"type": "process.spawned", "pid": child.pid})
sys.exit(0)
'''


def _pid_alive(pid: int) -> bool:
    return is_pid_alive(pid)


def _wait_for_event(path: Path, event_type: str, timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:
                    if json.loads(line).get("type") == event_type:
                        return True
                except ValueError:
                    continue
        time.sleep(0.05)
    return False


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _row(db_path: Path, sql: str, params: tuple = ()) -> dict:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else {}
    finally:
        conn.close()


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        timeout=60,
    )


def _git_ok(repo: Path, *args: str) -> str:
    result = _git(repo, *args)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr}")
    return (result.stdout or "").strip()


def _make_worktree(root: Path, key: str) -> tuple[Path, str]:
    repo = root / f"wt-{key}"
    repo.mkdir()
    _git_ok(repo, "init", "-q")
    _git_ok(repo, "config", "user.email", "p2s3@example.invalid")
    _git_ok(repo, "config", "user.name", "P2S3")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    _git_ok(repo, "add", "README.md")
    _git_ok(repo, "commit", "-q", "-m", "init")
    base = _git_ok(repo, "rev-parse", "HEAD")
    return repo, base


def _write_simulator(root: Path, key: str) -> Path:
    path = root / f"sim-{key}.py"
    path.write_text(_SIMULATOR, encoding="utf-8", newline="\n")
    return path


def _build_scenario(
    root: Path,
    key: str,
    *,
    enforce_token: bool,
    record_evidence: bool,
    max_calls: int,
    enforce_cost: bool = False,
) -> dict:
    db_path = root / f"{key}.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    database = Database(db_url)
    database.migrate()
    service = LedgerService(database, offline_seconds=30.0, lease_ttl_seconds=300)

    _, governor_token = service.bootstrap_actor("Governor")
    governor = service.authenticate(governor_token)
    developer = service.authenticate(
        service.create_actor(governor, name=f"Dev-{key}", actor_type="developer")[
            "token"
        ]
    )
    tester = service.authenticate(
        service.create_actor(governor, name=f"Test-{key}", actor_type="tester")[
            "token"
        ]
    )
    agent = service.authenticate(
        service.create_actor(governor, name=f"Agent-{key}", actor_type="agent_service")[
            "token"
        ]
    )
    worker = service.authenticate(
        service.create_actor(governor, name=f"Worker-{key}", actor_type="worker_service")[
            "token"
        ]
    )

    project = service.create_project(
        governor,
        name=f"P2S3 Project {key}",
        description="p2s3 executor",
        idempotency_key=f"prj-{key}",
    )["project"]
    for member, role in (
        (developer, "developer"),
        (tester, "tester"),
        (agent, "agent_service"),
        (worker, "worker_service"),
    ):
        service.add_member(
            governor,
            project["id"],
            actor_id=member.actor_id,
            project_role=role,
            idempotency_key=f"mem-{member.actor_id}-{key}",
        )

    worker_row = service.create_worker(
        worker,
        name=f"wrk-{key}",
        capabilities=["git", "python"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 10240,
            "slots": 2,
        },
        idempotency_key=f"wrk-{key}",
    )["worker"]
    daemon = service.register_worker_instance(
        worker,
        worker_row["id"],
        boot_id=f"boot-{key}",
        capabilities=["git", "python"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": 2},
        idempotency_key=f"ins-{key}",
    )["instance"]
    service.heartbeat_instance(
        worker,
        daemon["instance_id"],
        status="online",
        metrics={"cpu_percent": 5.0, "memory_mb": 256, "disk_used_mb": 200},
        idempotency_key=f"beat-{key}",
    )

    created = service.create_task(
        developer,
        project_id=project["id"],
        title=f"Executor Task {key}",
        goal="run executor turn",
        priority="P1",
        difficulty="D3",
        acceptance_criteria=["real local subprocess"],
        constraints=["isolated worktree only"],
        idempotency_key=f"task-{key}",
    )["task"]
    task = service.transition_task(
        developer,
        created["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=created["version"],
        payload={},
        idempotency_key=f"task-ready-{key}",
    )["task"]

    profile = service.create_agent_profile(
        developer,
        project["id"],
        profile_key=f"prf-{key}",
        display_name=f"Profile {key}",
        role_kind="coder",
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        max_concurrent_instances=2,
        idempotency_key=f"prf-{key}",
    )["profile"]
    mandate = service.issue_task_mandate(
        developer,
        task["id"],
        revision_id=task["current_revision_id"],
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        budget_envelope=_BUDGET,
        idempotency_key=f"mnd-{key}",
    )["mandate"]
    pool = service.create_budget_pool(
        developer,
        project["id"],
        pool_key=f"pool-{key}",
        max_concurrent_slots=2,
        max_calls=max_calls,
        max_total_tokens=100000,
        max_cost_micros=0,
        enforce_token_cap=enforce_token,
        enforce_cost_cap=enforce_cost,
        idempotency_key=f"pool-{key}",
    )["pool"]
    envelope = service.allocate_task_budget_envelope(
        developer,
        task["id"],
        pool_id=pool["id"],
        mandate_id=mandate["id"],
        parent_envelope_id=None,
        max_concurrent_slots=2,
        max_calls=max_calls,
        max_total_tokens=100000,
        max_cost_micros=0,
        idempotency_key=f"env-{key}",
    )["envelope"]

    if record_evidence:
        service.record_capability_evidence(
            developer,
            project["id"],
            profile_id=profile["id"],
            capability_key=_CAPABILITY,
            executor_kind="codex_cli",
            model_id=_MODEL,
            env_fingerprint=_ENV_FP,
            verified_tools=["read_file"],
            safety_test_passed=True,
            evidence_ref="evidence/p2s3.json",
            evidence_sha256=_SHA256,
            idempotency_key=f"cev-{key}",
        )

    agent_instance = service.spawn_agent_instance(
        developer,
        project["id"],
        profile_id=profile["id"],
        node_id=worker_row["id"],
        daemon_instance_id=daemon["instance_id"],
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key=f"spawn-{key}",
    )["agent_instance"]
    session = service.open_agent_session(
        worker,
        agent_instance["id"],
        executor_kind="codex_cli",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key=f"open-{key}",
    )["session"]
    lease = service.acquire_lease(
        worker,
        task["id"],
        worker_id=worker_row["id"],
        worker_instance_id=daemon["instance_id"],
        revision_id=task["current_revision_id"],
        ttl_seconds=300,
        idempotency_key=f"lease-{key}",
        agent_instance_id=agent_instance["id"],
        session_id=session["id"],
    )
    lease_row = _row(
        db_path,
        "SELECT lease_id, epoch, fencing_token, status FROM execution_leases "
        "WHERE task_id = ?",
        (task["id"],),
    )
    attempt_row = _row(
        db_path,
        "SELECT id, status, revision_id, fencing_token FROM execution_attempts "
        "WHERE task_id = ?",
        (task["id"],),
    )
    return {
        "key": key,
        "db_path": db_path,
        "db_url": db_url,
        "database": database,
        "service": service,
        "governor": governor,
        "developer": developer,
        "tester": tester,
        "agent": agent,
        "worker": worker,
        "project": project,
        "task": task,
        "profile": profile,
        "mandate": mandate,
        "pool": pool,
        "envelope": envelope,
        "agent_instance": agent_instance,
        "session": session,
        "worker_row": worker_row,
        "daemon": daemon,
        "lease": lease,
        "lease_row": lease_row,
        "attempt": attempt_row,
    }


def _bind_adapter(
    service: LedgerService,
    simulator: Path,
    repo: Path,
    evidence: Path,
    *,
    env: dict,
    timeout: float,
    kill_tree=None,
    alive_probe=None,
):
    return build_codex_cli_registry(
        service,
        worktree_dir=repo,
        evidence_dir=evidence,
        command_builder=lambda prompt, events_path: [
            sys.executable,
            "-B",
            str(simulator),
            prompt,
        ],
        timeout_seconds=timeout,
        env=env,
        kill_tree=kill_tree,
        alive_probe=alive_probe,
    )


class Phase2ExecutorBudgetTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-exe-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ------------------------------------------------------------------
    # fixtures
    # ------------------------------------------------------------------
    def _prepare(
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
        kill_tree=None,
        alive_probe=None,
    ) -> dict:
        sc = _build_scenario(
            self.root,
            key,
            enforce_token=enforce_token,
            record_evidence=record_evidence,
            max_calls=max_calls,
            enforce_cost=enforce_cost,
        )
        repo, base = _make_worktree(self.root, key)
        evidence = self.root / f"ev-{key}"
        evidence.mkdir()
        simulator = _write_simulator(self.root, key)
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
            kill_tree=kill_tree,
            alive_probe=alive_probe,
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

    def _run(self, sc: dict, *, settlement_key: str, idempotency_key: str, actor=None) -> dict:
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
            bound_tokens=1000,
            timeout_seconds=sc["timeout"],
            settlement_idempotency_key=settlement_key,
            idempotency_key=idempotency_key,
        )

    def _transition(self, sc: dict, transition: str, *, actor, from_status: str) -> dict:
        current = sc["service"].get_task(sc["developer"], sc["task"]["id"])
        return sc["service"].transition_task(
            actor,
            sc["task"]["id"],
            transition=transition,
            expected_lifecycle_status=from_status,
            expected_version=current["version"],
            payload={},
            idempotency_key=f"{sc['key']}-{transition}",
        )["task"]

    # ------------------------------------------------------------ POS-01
    def test_pos_01_jsonl_actual_settlement_and_ledger(self) -> None:
        sc = self._prepare("pos01")
        result = self._run(sc, settlement_key="settle-pos01", idempotency_key="run-pos01")

        self.assertEqual(result["executor_kind"], "codex_cli")
        self.assertEqual(result["usage"]["kind"], "actual")
        self.assertEqual(result["usage"]["calls"], 1)
        self.assertEqual(result["usage"]["tokens"], _ACTUAL_TOKENS)
        self.assertEqual(result["usage"]["cost_micros"], 0)
        self.assertEqual(result["termination"]["residual_pids"], [])

        events_path = Path(result["events"]["path"])
        self.assertTrue(events_path.is_file())
        self.assertEqual(
            result["events"]["sha256"],
            hashlib.sha256(events_path.read_bytes()).hexdigest(),
        )
        lines = [
            json.loads(line)
            for line in events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(lines[-1]["type"], "turn.completed")
        self.assertIn("process.spawned", [item["type"] for item in lines])

        reservation = _row(
            sc["db_path"],
            "SELECT status, usage_kind, actual_tokens, active_slot_held, "
            "dispatch_committed FROM budget_reservations WHERE id = ?",
            (result["reservation"]["id"],),
        )
        self.assertEqual(reservation["status"], "settled")
        self.assertEqual(reservation["usage_kind"], "actual")
        self.assertEqual(reservation["actual_tokens"], _ACTUAL_TOKENS)
        self.assertEqual(reservation["active_slot_held"], 0)
        self.assertEqual(reservation["dispatch_committed"], 1)
        self.assertIn("events://", result["events"]["ref"])
        self.assertIn("sha256:", result["events"]["ref"])

        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT settled_tokens FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            _ACTUAL_TOKENS,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )
        for action in ("budget.reserve", "budget.dispatch", "budget.settle"):
            self.assertGreaterEqual(
                _scalar(
                    sc["db_path"],
                    "SELECT COUNT(*) FROM audit_events WHERE action = ?",
                    (action,),
                ),
                1,
            )
        self.assertEqual(sc["adapter"].started_turns, [result["turn_id"]])

    # ------------------------------------------------------------ POS-02
    def test_pos_02_isolated_worktree_jsonl_and_independent_review(self) -> None:
        sc = self._prepare("pos02", sim_mode="write")
        self._transition(sc, "start_execution", actor=sc["worker"], from_status="ready")
        result = self._run(sc, settlement_key="settle-pos02", idempotency_key="run-pos02")
        self.assertEqual(result["usage"]["kind"], "actual")
        self.assertEqual(result["usage"]["tokens"], _ACTUAL_TOKENS)

        artifact = sc["repo"] / "artifact.txt"
        self.assertTrue(artifact.is_file())
        self.assertEqual(artifact.read_text(encoding="utf-8").strip(), "artifact-v1")
        self.assertFalse((Path.cwd() / "artifact.txt").exists())
        events_text = Path(result["events"]["path"]).read_text(encoding="utf-8")
        self.assertIn('"type": "test.completed"', events_text)
        test_event = [
            json.loads(line)
            for line in events_text.splitlines()
            if line.strip() and json.loads(line)["type"] == "test.completed"
        ]
        self.assertEqual(test_event[0]["exit"], 0)

        _git_ok(sc["repo"], "add", "artifact.txt", "test_probe.py")
        _git_ok(sc["repo"], "commit", "-q", "-m", "p2s3 artifact")
        head = _git_ok(sc["repo"], "rev-parse", "HEAD")
        self.assertNotEqual(head, sc["base"])

        self._transition(
            sc, "execution_succeeded", actor=sc["worker"], from_status="running"
        )
        self._transition(sc, "start_test", actor=sc["tester"], from_status="awaiting_test")

        delivery = sc["service"].create_delivery(
            sc["developer"],
            sc["task"]["id"],
            payload={
                "revision_id": sc["task"]["current_revision_id"],
                "revision_no": sc["task"]["current_revision_no"],
                "attempt_id": sc["attempt"]["id"],
                "base_sha": sc["base"],
                "head_sha": head,
                "branch_name": "feat/p2-exe",
                "worktree_ref": f"wt-{sc['key']}",
                "changed_files": ["artifact.txt", "test_probe.py"],
                "diff_summary": "artifact + probe test",
                "fencing_token": int(sc["lease_row"]["fencing_token"]),
            },
            idempotency_key="delivery-pos02",
        )["delivery"]
        self.assertTrue(delivery["delivery_id"])

        review = sc["service"].submit_acceptance_review(
            sc["tester"],
            sc["task"]["id"],
            payload={
                "revision_id": sc["task"]["current_revision_id"],
                "revision_no": sc["task"]["current_revision_no"],
                "attempt_id": sc["attempt"]["id"],
                "base_sha": sc["base"],
                "head_sha": head,
                "branch_name": "feat/p2-exe",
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
            idempotency_key="accept-pos02",
        )
        self.assertEqual(review["review"]["verdict"], "passed")

    # ------------------------------------------------------------ POS-03
    def test_pos_03_settlement_idempotent_replay(self) -> None:
        sc = self._prepare("pos03")
        result = self._run(sc, settlement_key="settle-pos03", idempotency_key="run-pos03")
        first = result["settlement"]
        self.assertEqual(first["reservation"]["status"], "settled")
        before_pool = _row(
            sc["db_path"],
            "SELECT settled_tokens, reserved_tokens, active_slots_held, "
            "conservative_held_tokens FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        )
        replay = sc["service"].settle_budget_reservation(
            sc["agent"],
            result["reservation"]["id"],
            usage_kind="actual",
            actual_calls=1,
            actual_tokens=_ACTUAL_TOKENS,
            actual_cost_micros=0,
            evidence_ref=result["events"]["ref"],
            idempotency_key="settle-pos03",
        )
        self.assertEqual(replay, first)
        after_pool = _row(
            sc["db_path"],
            "SELECT settled_tokens, reserved_tokens, active_slots_held, "
            "conservative_held_tokens FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        )
        self.assertEqual(after_pool, before_pool)

    # ------------------------------------------------------------ NEG-01
    def test_neg_01_hard_cap_unenforceable_zero_dispatch(self) -> None:
        sc = self._prepare("neg01", enforce_token=True)
        marker = Path(sc["simulator"]).parent / "marker-neg01"
        with self.assertRaises(DomainError) as ctx:
            self._run(sc, settlement_key="settle-neg01", idempotency_key="run-neg01")
        self.assertEqual(ctx.exception.code, "budget_bound_unenforceable")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertFalse(marker.exists())
        self.assertEqual(sc["adapter"].started_turns, [])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
                (sc["task"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT reserved_tokens FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )

        cost_sc = self._prepare("neg01b", enforce_token=False, enforce_cost=True)
        cost_marker = Path(cost_sc["simulator"]).parent / "marker-neg01b"
        with self.assertRaises(DomainError) as ctx:
            self._run(
                cost_sc, settlement_key="settle-neg01b", idempotency_key="run-neg01b"
            )
        self.assertEqual(ctx.exception.code, "budget_bound_unenforceable")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertFalse(cost_marker.exists())
        self.assertEqual(cost_sc["adapter"].started_turns, [])
        self.assertEqual(
            _scalar(
                cost_sc["db_path"],
                "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
                (cost_sc["task"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                cost_sc["db_path"],
                "SELECT reserved_cost_micros FROM budget_pools WHERE id = ?",
                (cost_sc["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                cost_sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (cost_sc["pool"]["id"],),
            ),
            0,
        )

    # ------------------------------------------------------------ NEG-02
    def test_neg_02_unknown_usage_conservative_hold_and_reconcile(self) -> None:
        sc = self._prepare(
            "neg02",
            max_calls=1,
            sim_mode="sleep",
            timeout=12.0,
            extra_env={"SIM_SLEEP": "30"},
        )
        result = self._run(sc, settlement_key="settle-neg02", idempotency_key="run-neg02")
        self.assertEqual(result["usage"]["kind"], "unknown")
        self.assertTrue(result["termination"]["terminated"])
        self.assertEqual(result["termination"]["residual_pids"], [])

        events_path = Path(result["events"]["path"])
        events = [
            json.loads(line)
            for line in events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        spawned = [item for item in events if item.get("type") == "process.spawned"]
        self.assertTrue(
            spawned, "simulator must emit process.spawned before timeout tree-kill"
        )
        child_pid = int(spawned[0]["pid"])
        terminated_pids = [
            int(pid) for pid in result["termination"].get("terminated_pids", [])
        ]
        self.assertIn(child_pid, terminated_pids)
        self.assertFalse(_pid_alive(child_pid))
        reservation = _row(
            sc["db_path"],
            "SELECT status, usage_kind, active_slot_held, dispatch_committed, "
            "held_tokens FROM budget_reservations WHERE id = ?",
            (result["reservation"]["id"],),
        )
        self.assertEqual(reservation["status"], "conservative_held")
        self.assertEqual(reservation["usage_kind"], "unknown")
        self.assertEqual(reservation["active_slot_held"], 0)
        self.assertEqual(reservation["held_tokens"], 1000)
        pool = _row(
            sc["db_path"],
            "SELECT conservative_held_tokens, settled_tokens, active_slots_held "
            "FROM budget_pools WHERE id = ?",
            (sc["pool"]["id"],),
        )
        self.assertEqual(pool["conservative_held_tokens"], 1000)
        self.assertEqual(pool["settled_tokens"], 0)
        self.assertEqual(pool["active_slots_held"], 0)

        with self.assertRaises(DomainError) as ctx:
            sc["service"].reserve_budget(
                sc["agent"],
                envelope_id=sc["envelope"]["id"],
                mandate_id=sc["mandate"]["id"],
                expected_mandate_version=sc["mandate"]["mandate_version"],
                agent_instance_id=sc["agent_instance"]["id"],
                session_id=sc["session"]["id"],
                executor_kind="codex_cli",
                bound_enforcement_mode="unenforceable",
                slots=1,
                calls=1,
                bound_tokens=500,
                idempotency_key="blocked-neg02",
            )
        self.assertEqual(ctx.exception.code, "budget_conservative_hold_blocked")
        self.assertEqual(ctx.exception.status_code, 409)

        with self.assertRaises(DomainError) as ctx:
            sc["service"].reconcile_conservative_hold(
                sc["agent"],
                result["reservation"]["id"],
                resolution="reconciled_released",
                verified_calls=1,
                verified_tokens=1000,
                verified_cost_micros=0,
                evidence_ref="",
                evidence_sha256=_SHA256,
                idempotency_key="recon-missing",
            )
        self.assertEqual(ctx.exception.code, "reconciliation_evidence_required")
        self.assertEqual(ctx.exception.status_code, 422)

        reconciled = sc["service"].reconcile_conservative_hold(
            sc["agent"],
            result["reservation"]["id"],
            resolution="reconciled_released",
            verified_calls=1,
            verified_tokens=1000,
            verified_cost_micros=0,
            evidence_ref=result["events"]["ref"],
            evidence_sha256=result["events"]["sha256"],
            idempotency_key="recon-ok",
        )
        self.assertEqual(reconciled["reservation"]["status"], "reconciled_released")
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT conservative_held_tokens FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )

        residual_sc = self._prepare(
            "neg02b",
            max_calls=10,
            sim_mode="sleep",
            timeout=6.0,
            extra_env={"SIM_SLEEP": "30"},
            alive_probe=_ToggleProbe(),
        )
        self.addCleanup(_kill_remaining, residual_sc)
        with self.assertRaises(DomainError) as ctx:
            self._run(
                residual_sc,
                settlement_key="settle-neg02b",
                idempotency_key="run-neg02b",
            )
        self.assertEqual(ctx.exception.code, "cancel_termination_unverified")
        self.assertEqual(ctx.exception.status_code, 422)
        held = _row(
            residual_sc["db_path"],
            "SELECT active_slot_held, status FROM budget_reservations "
            "WHERE task_id = ?",
            (residual_sc["task"]["id"],),
        )
        self.assertEqual(held["status"], "reserved")
        self.assertEqual(held["active_slot_held"], 1)
        self.assertEqual(
            _scalar(
                residual_sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (residual_sc["pool"]["id"],),
            ),
            1,
        )
        _kill_remaining(residual_sc)

        toggle = _ToggleProbe()
        retry_sc = self._prepare(
            "neg02c",
            max_calls=10,
            sim_mode="sleep",
            timeout=3.0,
            extra_env={"SIM_SLEEP": "30"},
            alive_probe=toggle,
        )
        self.addCleanup(_kill_remaining, retry_sc)
        handle = retry_sc["adapter"].start_turn(
            AuthorizedTurnRequest(
                project_id=retry_sc["project"]["id"],
                actor_id=retry_sc["agent"].actor_id,
                task_id=retry_sc["task"]["id"],
                prompt="cancel retry probe",
            )
        )
        try:
            self.assertTrue(
                _wait_for_event(
                    retry_sc["adapter"].events_path(handle), "process.spawned"
                )
            )
            first = retry_sc["adapter"].cancel_turn(handle)
            self.assertFalse(
                first.terminated,
                "first cancel under a residual false-positive must not be cached as terminated",
            )
            toggle.alive = False
            _kill_remaining(retry_sc)
            second = retry_sc["adapter"].cancel_turn(handle)
            self.assertTrue(
                second.terminated,
                "a later verified cancel must recover terminated=True instead of dead-locking on the cache",
            )
            self.assertEqual(list(second.residual_pids), [])
        finally:
            toggle.alive = False
            _kill_remaining(retry_sc)

    def test_neg_02d_orphan_stdout_pipe_cancel_within_budget(self) -> None:
        """主进程先退、孤儿子进程仍持有 stdout 管道时，cancel_turn 须快速杀净孤儿。"""
        worktree = self.root / "orphan-wt"
        worktree.mkdir()
        evidence = self.root / "orphan-ev"
        evidence.mkdir()
        simulator = self.root / "orphan_sim.py"
        simulator.write_text(_ORPHAN_SIMULATOR, encoding="utf-8", newline="\n")
        adapter = CodexCliExecutorAdapter(
            worktree_dir=str(worktree),
            evidence_dir=str(evidence),
            command_builder=lambda prompt, events_path: [
                sys.executable,
                "-B",
                str(simulator),
                prompt,
            ],
            timeout_seconds=30.0,
        )
        handle = adapter.start_turn(
            AuthorizedTurnRequest(
                project_id="prj-orphan",
                actor_id="act-orphan",
                task_id="tsk-orphan",
                prompt="orphan stdout pipe probe",
            )
        )
        child_pid = None
        try:
            events_path = adapter.events_path(handle)
            self.assertTrue(
                _wait_for_event(events_path, "process.spawned", timeout=10.0),
                "orphan simulator must emit process.spawned",
            )
            spawned = [
                json.loads(line)
                for line in events_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            child_pid = int(
                [e for e in spawned if e.get("type") == "process.spawned"][0]["pid"]
            )
            # 主进程（模拟器）先退出；孤儿子进程仍持有继承的 stdout 管道。
            adapter._state(handle).process.wait(timeout=15)
            started = time.monotonic()
            receipt = adapter.cancel_turn(handle)
            elapsed = time.monotonic() - started
            self.assertTrue(
                receipt.terminated,
                "cancel_turn must confirm the orphan subtree terminated",
            )
            self.assertEqual(list(receipt.residual_pids), [])
            self.assertFalse(_pid_alive(child_pid))
            self.assertLess(
                elapsed,
                5.0,
                f"cancel_turn must not block on the inherited pipe (elapsed={elapsed:.2f}s)",
            )
        finally:
            if child_pid is not None:
                try:
                    adapter._kill_tree(child_pid)
                except Exception:
                    pass

    # ------------------------------------------------------------ NEG-03
    def test_neg_03_missing_evidence_self_acceptance_and_fail_closed(self) -> None:
        missing = self._prepare("neg03a", record_evidence=False)
        with self.assertRaises(DomainError) as ctx:
            self._run(
                missing, settlement_key="settle-neg03a", idempotency_key="run-neg03a"
            )
        self.assertEqual(ctx.exception.code, "capability_evidence_missing")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(missing["adapter"].started_turns, [])
        self.assertEqual(
            _scalar(
                missing["db_path"],
                "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
                (missing["task"]["id"],),
            ),
            0,
        )

        sc = self._prepare("neg03b", sim_mode="write")
        self._transition(sc, "start_execution", actor=sc["worker"], from_status="ready")
        self._run(sc, settlement_key="settle-neg03b", idempotency_key="run-neg03b")
        _git_ok(sc["repo"], "add", "artifact.txt", "test_probe.py")
        _git_ok(sc["repo"], "commit", "-q", "-m", "self review artifact")
        head = _git_ok(sc["repo"], "rev-parse", "HEAD")
        self._transition(
            sc, "execution_succeeded", actor=sc["worker"], from_status="running"
        )
        self._transition(sc, "start_test", actor=sc["tester"], from_status="awaiting_test")
        sc["service"].create_module_rule(
            sc["developer"],
            sc["project"]["id"],
            payload={
                "module_key": "self-acceptance-probe",
                "path_prefixes": ["artifact.txt"],
                "required_ci_checks": ["unit-test"],
                "required_review_layers": ["security"],
                "min_merge_tier": "M1",
            },
            idempotency_key="rule-self",
        )
        sc["service"].create_delivery(
            sc["governor"],
            sc["task"]["id"],
            payload={
                "revision_id": sc["task"]["current_revision_id"],
                "revision_no": sc["task"]["current_revision_no"],
                "attempt_id": sc["attempt"]["id"],
                "base_sha": sc["base"],
                "head_sha": head,
                "branch_name": "feat/p2-exe-self",
                "worktree_ref": f"wt-{sc['key']}",
                "changed_files": ["artifact.txt"],
                "diff_summary": "self review artifact",
                "fencing_token": int(sc["lease_row"]["fencing_token"]),
            },
            idempotency_key="delivery-self",
        )
        with self.assertRaises(DomainError) as ctx:
            sc["service"].submit_acceptance_review(
                sc["governor"],
                sc["task"]["id"],
                payload={
                    "revision_id": sc["task"]["current_revision_id"],
                    "revision_no": sc["task"]["current_revision_no"],
                    "attempt_id": sc["attempt"]["id"],
                    "base_sha": sc["base"],
                    "head_sha": head,
                    "branch_name": "feat/p2-exe-self",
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
                idempotency_key="accept-self",
            )
        self.assertEqual(ctx.exception.code, "self_acceptance_forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

        default = build_default_adapter_registry(sc["service"])
        with self.assertRaises(StartupIntegrityError):
            build_adapter_registry(
                executors={"broken": object()},
                tool_mcp=default.tool_mcp,
                skills=default.skills,
                git_ci=default.git_ci,
                model_clients=default.model_clients,
            )
        with self.assertRaises(StartupIntegrityError):
            build_codex_cli_registry(
                sc["service"],
                worktree_dir=sc["repo"],
                evidence_dir=sc["evidence"],
                command_builder=object(),
            )
        guard = MandatoryKernelGuard(sc["service"].database, components={})
        with self.assertRaises(KernelUnavailableError) as ctx:
            guard.verify_ready()
        self.assertEqual(ctx.exception.code, "mandatory_service_unavailable")

    # ------------------------------------------------------------ NEG-04
    def test_neg_04_stale_fencing_and_revision_zero_ledger_writes(self) -> None:
        stale_fencing = self._prepare("neg04a", sim_mode="stale_fencing")
        with self.assertRaises(DomainError) as ctx:
            self._run(
                stale_fencing,
                settlement_key="settle-neg04a",
                idempotency_key="run-neg04a",
            )
        self.assertEqual(ctx.exception.code, "stale_fencing_token")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(
                stale_fencing["db_path"],
                "SELECT settled_tokens FROM budget_pools WHERE id = ?",
                (stale_fencing["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                stale_fencing["db_path"],
                "SELECT COUNT(*) FROM budget_ledger_events "
                "WHERE event_kind = 'settle' AND reservation_id = ?",
                (self._only_reservation(stale_fencing),),
            ),
            0,
        )
        reservation = _row(
            stale_fencing["db_path"],
            "SELECT status, dispatch_committed FROM budget_reservations WHERE id = ?",
            (self._only_reservation(stale_fencing),),
        )
        self.assertEqual(reservation["status"], "reserved")
        self.assertEqual(reservation["dispatch_committed"], 1)

        stale_revision = self._prepare("neg04b", sim_mode="stale_revision")
        with self.assertRaises(DomainError) as ctx:
            self._run(
                stale_revision,
                settlement_key="settle-neg04b",
                idempotency_key="run-neg04b",
            )
        self.assertEqual(ctx.exception.code, "revision_mismatch")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(
                stale_revision["db_path"],
                "SELECT settled_tokens FROM budget_pools WHERE id = ?",
                (stale_revision["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                stale_revision["db_path"],
                "SELECT COUNT(*) FROM budget_ledger_events "
                "WHERE event_kind = 'settle' AND reservation_id = ?",
                (self._only_reservation(stale_revision),),
            ),
            0,
        )

        revoked = self._prepare("neg04c", sim_mode="revoked")
        with self.assertRaises(DomainError) as ctx:
            self._run(
                revoked,
                settlement_key="settle-neg04c",
                idempotency_key="run-neg04c",
            )
        self.assertEqual(ctx.exception.code, "lease_revoked")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(
                revoked["db_path"],
                "SELECT settled_tokens FROM budget_pools WHERE id = ?",
                (revoked["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                revoked["db_path"],
                "SELECT COUNT(*) FROM budget_ledger_events "
                "WHERE event_kind = 'settle' AND reservation_id = ?",
                (self._only_reservation(revoked),),
            ),
            0,
        )
        revoked_res = _row(
            revoked["db_path"],
            "SELECT status, dispatch_committed FROM budget_reservations WHERE id = ?",
            (self._only_reservation(revoked),),
        )
        self.assertEqual(revoked_res["status"], "reserved")
        self.assertEqual(revoked_res["dispatch_committed"], 1)

    def _only_reservation(self, sc: dict) -> str:
        return _scalar(
            sc["db_path"],
            "SELECT id FROM budget_reservations WHERE task_id = ?",
            (sc["task"]["id"],),
        )

    # ------------------------------------------------------------ NEG-05
    def test_neg_05_auth_precedence_and_forbidden_repo(self) -> None:
        sc = self._prepare("neg05")
        host = Path(__file__).resolve().parents[1]
        host_adapter = _bind_adapter(
            sc["service"],
            sc["simulator"],
            host,
            sc["evidence"],
            env=sc["env"],
            timeout=sc["timeout"],
        )

        with self.assertRaises(DomainError) as ctx:
            self._run(
                sc,
                settlement_key="settle-neg05a",
                idempotency_key="run-neg05a",
                actor=sc["tester"],
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

        outsider_token = sc["service"].create_actor(
            sc["governor"], name="Outsider-neg05", actor_type="developer"
        )["token"]
        outsider = sc["service"].authenticate(outsider_token)
        with self.assertRaises(DomainError) as ctx:
            self._run(
                sc,
                settlement_key="settle-neg05b",
                idempotency_key="run-neg05b",
                actor=outsider,
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

        with self.assertRaises(DomainError) as ctx:
            self._run(
                sc,
                settlement_key="settle-neg05c",
                idempotency_key="run-neg05c",
                actor=sc["agent"],
            )
        self.assertEqual(ctx.exception.code, "forbidden_repo")
        self.assertEqual(ctx.exception.status_code, 403)

        self.assertEqual(host_adapter.started_turns, [])
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM budget_reservations WHERE task_id = ?",
                (sc["task"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT reserved_tokens FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )


class _FirstTrueProbe:
    """首轮核验报告残留（模拟独立核验未确认终止），随后真实报告不存活。"""

    def __init__(self) -> None:
        self._first = True

    def __call__(self, pid: int) -> bool:
        if self._first:
            self._first = False
            return True
        return False


class _ToggleProbe:
    """可切换的存活探针：模拟首次核验误报残留，真实清理后恢复报告不存活。"""

    def __init__(self) -> None:
        self.alive = True

    def __call__(self, pid: int) -> bool:
        return self.alive


def _kill_remaining(sc: dict) -> None:
    """清理注入核验失败场景中可能仍存活的模拟器进程树。"""
    events = sc["evidence"].glob("*/events.jsonl")
    pids: list[int] = []
    for path in events:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("type") in {"runtime.started", "process.spawned"} and isinstance(
                item.get("pid"), int
            ):
                pids.append(item["pid"])
    for pid in sorted(set(pids)):
        kill_process_tree(pid)


class _ParserTest(unittest.TestCase):
    def test_parse_codex_jsonl_requires_turn_completed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="p2s3-jsonl-") as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "runtime.started", "pid": 1}),
                        json.dumps(
                            {
                                "type": "turn.completed",
                                "usage": {
                                    "input_tokens": 1,
                                    "cached_input_tokens": 2,
                                    "cache_write_input_tokens": 3,
                                    "output_tokens": 4,
                                    "reasoning_output_tokens": 5,
                                },
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            receipt = parse_codex_jsonl_usage(path)
            self.assertEqual(receipt.usage_kind, "actual")
            self.assertEqual(receipt.calls, 1)
            self.assertEqual(receipt.tokens, 15)

            path.write_text(
                json.dumps({"type": "runtime.started", "pid": 1}) + "\n",
                encoding="utf-8",
            )
            unknown = parse_codex_jsonl_usage(path)
            self.assertEqual(unknown.usage_kind, "unknown")
            self.assertEqual(unknown.calls, 0)
            self.assertEqual(unknown.tokens, 0)

            path.write_text("not-json\n{broken\n", encoding="utf-8")
            broken = parse_codex_jsonl_usage(path)
            self.assertEqual(broken.usage_kind, "unknown")


if __name__ == "__main__":
    unittest.main()
