"""P7-S8 共享 E2E 夹具：真实 SQLite + 真实服务链路 + 本地隔离 Git + ASGI + Node。

设计纪律（与 P7-S7 夹具一致，并对齐契约 §5.3 单机可实测边界）：

- **真实 SQLite**：使用 ``control_plane.db.Database`` 在 ``tempfile`` 临时库上真实
  执行 ``migrations/001``→``023`` 全量迁移，绝不使用内存假库或 Mock 响应。
- **真实服务链路**：直接驱动 ``LedgerService`` 与 ``gui_views``/``team_chat``/
  ``task_graph``/``intent``/``diagnostics`` 真实模块，状态真实落库。
- **真实 Git**：``make_git_repo`` 在临时目录执行真实 ``git init/commit/diff``，产出
  真实 ``commit_sha`` 与真实 ``diff --stat``。
- **真实 ASGI**：``asgi_client`` 用 ``create_app`` 构造真实 FastAPI 应用，经
  ``SyncASGIClient``（httpx ASGITransport）真实走路由；沙箱拒绝 socket 时
  ``skipTest`` 如实跳过，绝不伪绿。
- **真实 Node**：``run_node_harness`` 以真实子进程运行 ``control_plane/web/app.js``，
  显式 ``encoding="utf-8"``，未设 ``PYTHONUTF8`` 时 Windows 默认代码页亦可全绿。

绝不硬编码本机路径、用户名、主机名、凭据；需要示例时使用 ``<redacted-*>``。
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.service import (
    AGENT,
    DEVELOPER,
    SUPREME,
    TESTER,
    WORKER,
    ActorContext,
    DomainError,
    LedgerService,
)

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations"
WEB_DIR = ROOT / "control_plane" / "web"
APP_JS = WEB_DIR / "app.js"
INDEX_HTML = WEB_DIR / "index.html"
STYLES_CSS = WEB_DIR / "styles.css"

_TS = "2026-12-15T00:00:00+00:00"
_SHA40 = "b" * 40
_SHA64 = "a" * 64

SIX_STATES = ("loading", "empty", "partial", "forbidden", "stale", "retryable")


# --------------------------------------------------------------------------- #
# SQLite 直插辅助（仅用于播种身份/项目/成员等前置事实；业务写入一律走真实服务）
# --------------------------------------------------------------------------- #
def execute_sql(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def count_rows(db_path: Path, sql: str, params: tuple = ()) -> int:
    return int(scalar(db_path, sql, params) or 0)


def insert_row(db_path: Path, table: str, values: dict) -> None:
    cols = list(values)
    encoded = []
    for name in cols:
        value = values[name]
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        encoded.append(value)
    placeholders = ", ".join("?" for _ in cols)
    execute_sql(
        db_path,
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})",
        tuple(encoded),
    )


class E2EBase(unittest.TestCase):
    """真实 SQLite + 真实服务链路的 E2E 基类。"""

    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7e2e-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "p7e2e.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=MIGRATIONS)
        self._seed()
        self.service = LedgerService(self.database)
        self.gui = importlib.import_module("control_plane.gui_views")
        self.team_chat = importlib.import_module("control_plane.team_chat")
        self.task_graph = importlib.import_module("control_plane.task_graph")
        self.intent = importlib.import_module("control_plane.intent")
        self.diagnostics = importlib.import_module("control_plane.diagnostics")
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.dev2 = ActorContext("AGT-DEV2", DEVELOPER, "Dev2")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.agent = ActorContext("AGT-AGT", AGENT, "Ag")
        self.outsider = ActorContext("AGT-OUT", DEVELOPER, "Out")
        self._key_seq = 0

    def tearDown(self) -> None:
        try:
            self.database.dispose()
        finally:
            self._tmp.cleanup()

    # ---- 身份 / 项目 / 成员播种（真实 SQLite INSERT） ----
    def _seed(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(f"""
                INSERT INTO agent_identities
                  (id, name, kind, role, status, actor_type, token_hash,
                   created_at, updated_at, version)
                VALUES
                  ('AGT-GOV','Gov','human','supreme_governor','active','supreme_governor',NULL,'{_TS}','{_TS}',1),
                  ('AGT-DEV','Dev','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
                  ('AGT-DEV2','Dev2','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
                  ('AGT-TEST','Test','human','tester','active','tester',NULL,'{_TS}','{_TS}',1),
                  ('AGT-WRK','Wrk','agent','worker_service','active','worker_service',NULL,'{_TS}','{_TS}',1),
                  ('AGT-AGT','Ag','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
                  ('AGT-OUT','Out','human','developer','active','developer',NULL,'{_TS}','{_TS}',1);
                INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
                VALUES ('PRJ-A','A','','active','{_TS}','{_TS}',1),
                       ('PRJ-B','B','','active','{_TS}','{_TS}',1);
                INSERT INTO project_memberships
                  (project_id, actor_id, project_role, granted_by, created_at)
                VALUES
                  ('PRJ-A','AGT-DEV','developer','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-DEV2','developer','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-TEST','tester','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-WRK','worker_service','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-AGT','agent_service','AGT-GOV','{_TS}'),
                  ('PRJ-B','AGT-OUT','developer','AGT-GOV','{_TS}');
            """)
            conn.commit()
        finally:
            conn.close()

    def next_key(self, prefix: str) -> str:
        self._key_seq += 1
        return f"{prefix}-{self._key_seq}"

    # ------------------------------------------------------------------ #
    # 真实任务生命周期链路（create→ready→lease→execute→test→delivery→review→gate）
    # ------------------------------------------------------------------ #
    def create_ready_task(self, key: str, *, actor: ActorContext | None = None,
                          project: str = "PRJ-A", difficulty: str = "D2",
                          merge_risk: str = "M1") -> dict:
        actor = actor or self.dev
        task = self.service.create_task(
            actor,
            project_id=project,
            title=f"任务-{key}",
            goal=f"目标-{key}",
            priority="P2",
            difficulty=difficulty,
            acceptance_criteria=["验收-1"],
            constraints=[],
            target_merge_risk=merge_risk,
            idempotency_key=f"{key}-task",
        )["task"]
        return self._transition(task["id"], "ready", "draft", actor, f"{key}-ready")

    def _transition(self, task_id: str, transition: str, from_status: str,
                    actor: ActorContext, key: str) -> dict:
        current = self.service.get_task(self.dev, task_id)
        result = self.service.transition_task(
            actor,
            task_id,
            transition=transition,
            expected_lifecycle_status=from_status,
            expected_version=current["version"],
            payload={},
            idempotency_key=key,
        )
        return result["task"]

    def succeeded_attempt(self, key: str, *, merge_risk: str = "M1") -> dict:
        task = self.create_ready_task(key, merge_risk=merge_risk)
        worker = self.service.create_worker(
            self.worker,
            name=f"w-{key}",
            capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192,
                            "disk_mb": 10240, "slots": 1},
            owner_actor_id=self.worker.actor_id,
            idempotency_key=f"{key}-worker",
        )["worker"]
        instance = self.service.register_worker_instance(
            self.worker,
            worker["id"],
            boot_id=f"boot-{key}",
            capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192},
            idempotency_key=f"{key}-instance",
        )["instance"]
        self.service.heartbeat_instance(
            self.worker,
            instance["instance_id"],
            status="online",
            metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
            idempotency_key=f"{key}-beat",
        )
        lease = self.service.acquire_lease(
            self.worker,
            task["id"],
            worker_id=worker["id"],
            worker_instance_id=instance["instance_id"],
            revision_id=task["current_revision_id"],
            ttl_seconds=300,
            idempotency_key=f"{key}-lease",
        )
        task = self._transition(task["id"], "start_execution", "ready",
                                self.worker, f"{key}-start")
        task = self._transition(task["id"], "execution_succeeded", "running",
                                self.worker, f"{key}-exec")
        return {"task": task, "attempt_id": lease["attempt"]["id"],
                "lease": lease.get("lease", {}), "worker": worker,
                "instance": instance}

    def prepare_testing_task(self, key: str, *, merge_risk: str = "M1") -> dict:
        sc = self.succeeded_attempt(key, merge_risk=merge_risk)
        task = self._transition(sc["task"]["id"], "start_test", "awaiting_test",
                                self.tester, f"{key}-test")
        sc["task"] = task
        return sc

    @staticmethod
    def delivery_payload(task: dict, attempt_id: str, *, base_sha: str,
                         head_sha: str, changed_files: list[str],
                         diff_summary: str) -> dict:
        return {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "branch_name": "feat/p7-e2e",
            "worktree_ref": "wt-p7e2e",
            "changed_files": changed_files,
            "diff_summary": diff_summary,
        }

    @staticmethod
    def review_payload(task: dict, attempt_id: str, *, base_sha: str,
                       head_sha: str, verdict: str = "passed",
                       failure_reason: str = "") -> dict:
        return {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "branch_name": "feat/p7-e2e",
            "verdict": verdict,
            "commands": [{
                "command": "python -B -m unittest tests.stage7_gui_e2e -q",
                "working_dir": ".",
                "exit_code": 0 if verdict == "passed" else 1,
                "output_summary": (
                    "128 tests passed in 4.20s" if verdict == "passed"
                    else "128 tests run: 3 failed in 4.20s"),
                "env_summary": "Python 3.14 / SQLite / temp workspace",
                "started_at": _TS,
                "finished_at": _TS,
            }],
            "failure_reason": failure_reason,
        }

    def full_chain_to_gate(self, key: str, *, base_sha: str, head_sha: str,
                           changed_files: list[str] | None = None,
                           diff_summary: str = "") -> dict:
        """完整链路：真实任务→租约执行→测试→交付→独立验收→Merge Gate。"""
        sc = self.prepare_testing_task(key)
        task, attempt_id = sc["task"], sc["attempt_id"]
        changed_files = changed_files or ["feature.py"]
        delivery = self.service.create_delivery(
            self.dev, task["id"],
            payload=self.delivery_payload(
                task, attempt_id, base_sha=base_sha, head_sha=head_sha,
                changed_files=changed_files, diff_summary=diff_summary),
            idempotency_key=f"{key}-delivery",
        )["delivery"]
        reviewed = self.service.submit_acceptance_review(
            self.tester, task["id"],
            payload=self.review_payload(
                task, attempt_id, base_sha=base_sha, head_sha=head_sha),
            idempotency_key=f"{key}-review",
        )
        gate = self.service.check_merge_gate(
            self.tester, task["id"],
            expected_revision_no=reviewed["task"]["current_revision_no"],
            base_sha=base_sha, head_sha=head_sha,
        )
        return {"task": reviewed["task"], "delivery": delivery,
                "review": reviewed.get("review", {}), "gate": gate,
                "attempt_id": attempt_id}

    # ------------------------------------------------------------------ #
    # 真实本地隔离 Git 仓库
    # ------------------------------------------------------------------ #
    def make_git_repo(self, key: str, *, filename: str = "feature.py",
                      base_content: str = "BASE = 1\n",
                      head_content: str = "FEATURE = 42\n") -> dict:
        git = shutil.which("git")
        if not git:  # pragma: no cover - 环境缺失
            self.skipTest("git 不可用")
        repo = self.root / f"repo-{key}"
        repo.mkdir()

        def run(*args: str) -> str:
            completed = subprocess.run(
                [git, *args], cwd=str(repo), capture_output=True,
                encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return (completed.stdout or "").strip()

        run("init", "-q")
        run("config", "user.email", "p7e2e@example.invalid")
        run("config", "user.name", "P7E2E")
        (repo / "README.md").write_text("base\n", encoding="utf-8")
        run("add", "README.md")
        run("commit", "-q", "-m", "init")
        base = run("rev-parse", "HEAD")
        (repo / filename).write_text(head_content, encoding="utf-8")
        run("add", filename)
        run("commit", "-q", "-m", "feat: apply change")
        head = run("rev-parse", "HEAD")
        diff_stat = run("diff", "--stat", f"{base}..{head}")
        return {"repo": repo, "base": base, "head": head,
                "diff_stat": diff_stat, "changed_files": [filename]}

    # ------------------------------------------------------------------ #
    # 真实 FastAPI ASGI（httpx ASGITransport）
    # ------------------------------------------------------------------ #
    def asgi_client(self):
        """构造真实 ASGI 客户端；沙箱拒绝 socket 时如实跳过。"""
        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover - 环境缺失
            self.skipTest(f"ASGI client unavailable: {exc}")
        app_path = self.root / "asgi.db"
        try:
            app = create_app(f"sqlite:///{app_path.as_posix()}")
        except OSError as exc:  # pragma: no cover - 沙箱 socket 受限
            self.skipTest(f"socket unavailable: {exc}")
        self.addCleanup(lambda: app.state.database.dispose())
        return SyncASGIClient(app), app

    # ------------------------------------------------------------------ #
    # 真实 Node 运行 app.js
    # ------------------------------------------------------------------ #
    def node_binary(self) -> str:
        node = shutil.which("node")
        if not node:  # pragma: no cover - 环境缺失
            self.skipTest("node 不可用")
        return node

    def run_node_harness(self, harness_source: str, scenario: dict) -> dict:
        node = self.node_binary()
        harness = self.root / "harness.js"
        harness.write_text(harness_source, encoding="utf-8", newline="\n")
        scenario_path = self.root / "scenario.json"
        scenario_path.write_text(
            json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
        completed = subprocess.run(
            [node, str(harness), str(APP_JS), str(scenario_path)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=120, cwd=str(WEB_DIR))
        payload = (completed.stdout or "").strip()
        self.assertTrue(payload, f"node stderr: {completed.stderr}")
        data = json.loads(payload)
        self.assertIsNone(data.get("error"), data.get("error"))
        self.assertTrue(data.get("ok"), data)
        return data.get("out", {})
