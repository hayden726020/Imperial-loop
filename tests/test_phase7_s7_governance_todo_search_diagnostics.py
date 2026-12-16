"""Phase 7 P7-S7 TDD 验收：治理、待办中心、健康面板、全局搜索、脱敏诊断导出。

覆盖冻结契约 ``docs/contracts/phase7-gui-system-acceptance-contracts.md``
（SHA-256 ``c1c44427822227f6886ac1749216d114f77f7bc1bef583c920930e276e71ee41``）
§1.1 ``GUI-018``、§1.5、§3.1-§3.6、§3.8-§3.10、§5.1-§5.2 中：

- ``P7-GOV-POS-01`` 待办聚合：验收 / 合并审批 / 发布审批 / Bug 复测 / 异常处理齐全，
  超时不等于批准，所有人工决策项 ``status='waiting'`` 且 ``timeout_auto_approve=False``。
- ``P7-GOV-NEG-01`` 全局搜索越权：不可见对话、群消息、跨项目对象不返回，越权数量差不暴露。
- ``P7-GOV-NEG-02`` 诊断导出含敏感键：递归脱敏、成功/拒绝审计落账，失败不留半截包。
- ``P7-BUG-NEG-02`` 受限测试员搜索与导出隔离：搜索仅授权 Bug，导出 403。
- 健康面板：真实操作者、策略版本、服务/数据库/队列/节点、备份诚实留标、越权阻断、Watchdog。
- 全部 404 / 403 / 422 错误码、只读零审计零写事务、ZIP 导出、ASGI HTTP 路由。

全部临时库 ``tempfile`` 隔离、零仓库写入；沙箱拒绝 loopback 时 ASGI HTTP 类如实跳过。
"""
from __future__ import annotations

import hashlib
import importlib
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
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

_TS = "2026-12-15T00:00:00+00:00"


def _recent_ts() -> str:
    """运行时取当前 UTC 时间戳；禁止在模块导入时固化，避免长跑超时漂移。"""
    return datetime.now(timezone.utc).isoformat()


def _stale_ts() -> str:
    """运行时取当前 UTC 时间戳减 10 天；保持旧/新证据的相对顺序恒定。"""
    return (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_SHA40 = "b" * 40
_SHA64 = "a" * 64
_SECRET = "SECRET-TOKEN-9f14"
_HOST_PATH = "C:" + "\\Us" + "ers\\" + "alice\\private\\notes.txt"
_LOOPBACK = "127.0.0.1:8080"
# P2-1 新增脱敏样本：运行时拼接，避免触发 verify_stage0 secret_scan。
_FORWARD_PATH = "C:" + "/Us" + "ers/alice/private/notes.txt"
_UNC_PATH = "\\" + "\\" + "fileserver" + "\\share\\secret-notes.txt"
_TMP_PATH = "/" + "tmp/" + "agent-workspace/notes.txt"
_PASSWORD_PHRASE = "password" + " is " + "hunt" + "er2"


# --------------------------------------------------------------------------- #
# SQLite 直插辅助（FK 未强制，与既有 P7-S4/S5/S6 播种一致）
# --------------------------------------------------------------------------- #
def _execute(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _count(db_path: Path, sql: str, params: tuple = ()) -> int:
    return int(_scalar(db_path, sql, params) or 0)


def _insert(db_path: Path, table: str, values: dict) -> None:
    cols = list(values)
    encoded = []
    for name in cols:
        value = values[name]
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        encoded.append(value)
    placeholders = ", ".join("?" for _ in cols)
    _execute(
        db_path,
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})",
        tuple(encoded),
    )


class _Base(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s7-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "p7s7.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        self._seed()
        self.service = LedgerService(self.database)
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.dev2 = ActorContext("AGT-DEV2", DEVELOPER, "Dev2")
        self.dev_tester = ActorContext("AGT-DEVT", DEVELOPER, "DevT")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.agent = ActorContext("AGT-AGT", AGENT, "Ag")
        self.outsider = ActorContext("AGT-OUT", DEVELOPER, "Out")
        self.gui = importlib.import_module("control_plane.gui_views")

    @property
    def diag(self):
        """延迟导入：红灯阶段允许 ``control_plane.diagnostics`` 尚不存在。"""
        return importlib.import_module("control_plane.diagnostics")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    # ---- 身份 / 项目 / 成员 ----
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
                  ('AGT-DEVT','DevT','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
                  ('AGT-TEST','Test','human','tester','active','tester',NULL,'{_TS}','{_TS}',1),
                  ('AGT-WRK','Wrk','agent','worker_service','active','worker_service',NULL,'{_TS}','{_TS}',1),
                  ('AGT-AGT','Ag','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
                  ('AGT-OUT','Out','human','developer','active','developer',NULL,'{_TS}','{_TS}',1);
                INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
                VALUES ('PRJ-A','A','','active','{_TS}','{_TS}',1),
                       ('PRJ-B','B','','active','{_TS}','{_TS}',1),
                       ('PRJ-EMPTY','Empty','','active','{_TS}','{_TS}',1);
                INSERT INTO project_memberships
                  (project_id, actor_id, project_role, granted_by, created_at)
                VALUES
                  ('PRJ-A','AGT-DEV','developer','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-DEV2','developer','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-DEVT','tester','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-TEST','tester','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-WRK','worker_service','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-AGT','agent_service','AGT-GOV','{_TS}'),
                  ('PRJ-B','AGT-OUT','developer','AGT-GOV','{_TS}'),
                  ('PRJ-EMPTY','AGT-DEV','developer','AGT-GOV','{_TS}');
            """)
            conn.commit()
        finally:
            conn.close()
        self._seed_ledger()

    # ---- 任务 / 审批 / 验收 ----
    def _task(self, tid: str, *, project: str = "PRJ-A",
              title: str | None = None, goal: str | None = None,
              creator: str = "AGT-DEV",
              lifecycle: str = "merged", merge: str = "merged",
              release: str = "not_applicable", acceptance: str = "passed",
              merge_risk: str = "M1", release_risk: str = "R0",
              updated_at: str = _TS) -> str:
        rid = f"REV-{tid}-1"
        _insert(self.db_path, "tasks", {
            "id": tid, "project_id": project, "title": title or f"标题-{tid}",
            "goal": goal or f"目标-{tid}", "priority": "P2", "difficulty": "D2",
            "lifecycle_status": lifecycle, "execution_status": "succeeded",
            "test_status": "passed", "merge_status": merge,
            "build_status": "not_applicable", "release_status": release,
            "acceptance_status": acceptance, "created_by": creator,
            "owner_actor_id": creator, "cancellation_state": "none",
            "priority_band": "normal", "target_merge_risk": merge_risk,
            "target_release_risk": release_risk, "initiator_id": creator,
            "current_owner_id": creator, "origin_type": "human", "owner_version": 1,
            "current_revision_id": rid, "current_revision_no": 1,
            "version": 1, "created_at": _TS, "updated_at": updated_at,
        })
        _insert(self.db_path, "task_revisions", {
            "id": rid, "task_id": tid, "revision_no": 1, "title": f"rev-{tid}",
            "goal": "goal", "created_by": creator, "created_at": _TS,
            "content_hash": "c" * 64,
        })
        return rid

    def _acceptance(self, aid: str, tid: str, *, verdict: str = "pending",
                    created_at: str = _TS, attempt: str | None = None) -> None:
        _insert(self.db_path, "acceptance_reviews", {
            "id": aid, "project_id": "PRJ-A", "task_id": tid,
            "revision_id": f"REV-{tid}-1", "revision_no": 1,
            "attempt_id": attempt or f"ATT-{tid}", "base_sha": "a" * 40,
            "head_sha": _SHA40,
            "branch_name": "feat/x", "reviewer_actor_id": "AGT-TEST",
            "developer_actor_id": "AGT-DEV", "verdict": verdict,
            "commands_json": [],
            "failure_reason": "" if verdict == "passed" else "rework required",
            "rework_round": 0,
            "max_rework_rounds": 3, "evidence_sha256": _SHA64,
            "idempotency_key": f"idem-{aid}", "created_at": created_at,
        })

    def _merge_approval(self, aid: str, tid: str, *, revision_no: int = 1,
                        delivery: str = "DL-1") -> None:
        _insert(self.db_path, "merge_approvals", {
            "id": aid, "project_id": "PRJ-A", "task_id": tid,
            "delivery_id": delivery, "head_sha": _SHA40,
            "revision_no": revision_no, "approved_by": "AGT-GOV",
            "approval_ref": f"MRG-{aid}", "created_at": _TS,
        })

    def _release_build(self, bid: str, *, created_at: str | None = None,
                       git_commit_sha: str | None = None,
                       artifact_sha256: str | None = None) -> None:
        created_at = created_at or _recent_ts()
        _insert(self.db_path, "release_builds", {
            "id": bid, "project_id": "PRJ-A", "version_tag": f"v-{bid}",
            "git_commit_sha": git_commit_sha or ("e" * 40),
            "merge_record_id": None,
            "artifact_uri": "artifact://v",
            "artifact_sha256": artifact_sha256 or ("f" * 64),
            "signature_ref": "sig://1", "signature_status": "verified",
            "platform_compat_json": {}, "status": "verified",
            "created_by": "AGT-GOV", "created_at": created_at,
            "updated_at": created_at, "version": 1,
        })

    def _delivery(self, did: str, tid: str, *, head_sha: str | None = None,
                  revision_id: str | None = None,
                  created_at: str | None = None) -> None:
        _insert(self.db_path, "git_deliveries", {
            "id": did, "project_id": "PRJ-A", "task_id": tid,
            "revision_id": revision_id or f"REV-{tid}-1", "revision_no": 1,
            "attempt_id": f"ATT-{did}", "base_sha": "a" * 40,
            "head_sha": head_sha or _SHA40, "branch_name": f"feat/{did}",
            "worktree_ref": f"wt-{did}", "changed_files_json": ["core.py"],
            "diff_summary": f"{did} diff", "pr_number": 7,
            "pr_url": f"evidence://pr/{did}", "submitted_by": "AGT-DEV",
            "delivery_sha256": "d" * 64, "idempotency_key": f"idem-{did}",
            "created_at": created_at or _recent_ts(),
        })

    def _deployment(self, dep_id: str, build_id: str, *,
                    target_env: str = "production",
                    release_level: str = "R3",
                    artifact_sha256: str | None = None,
                    deployed_at: str | None = None) -> None:
        _insert(self.db_path, "release_deployments", {
            "id": dep_id, "project_id": "PRJ-A", "build_id": build_id,
            "target_env": target_env, "release_level": release_level,
            "artifact_sha256": artifact_sha256 or ("f" * 64),
            "previous_build_id": None, "deployed_by": "AGT-GOV",
            "deployment_ref": f"DEP-{dep_id}",
            "idempotency_key": f"idem-{dep_id}",
            "deployed_at": deployed_at or _recent_ts(),
        })

    def _release_approval(self, aid: str, build_id: str, *,
                          target_env: str = "production",
                          release_level: str = "R3",
                          artifact_sha256: str = "f" * 64) -> None:
        _insert(self.db_path, "release_approvals", {
            "id": aid, "project_id": "PRJ-A", "build_id": build_id,
            "artifact_sha256": artifact_sha256, "target_env": target_env,
            "release_level": release_level, "approved_by": "AGT-GOV",
            "approval_ref": f"REL-{aid}", "created_at": _TS,
        })

    def _mandate(self, mid: str, *, tid: str = "TSK-NORMAL",
                 reason: str = "") -> None:
        _insert(self.db_path, "task_mandates", {
            "id": mid, "project_id": "PRJ-A", "task_id": tid,
            "revision_id": f"REV-{tid}-1", "parent_mandate_id": None,
            "root_mandate_id": mid, "granted_by_actor_id": "AGT-GOV",
            "human_grantor_id": "AGT-GOV", "target_profile_id": None,
            "allowed_actions_json": [], "allowed_tools_json": [],
            "allowed_executors_json": [], "allowed_path_prefixes_json": [],
            "max_merge_risk": "M1", "max_release_risk": "R1",
            "budget_envelope_json": {}, "status": "revoked",
            "mandate_version": 2, "expires_at": None,
            "revoked_by": "AGT-GOV", "revoked_at": _recent_ts(),
            "revoke_reason": reason, "created_at": _TS, "updated_at": _recent_ts(),
        })

    def _branch_evidence(self, eid: str, *, protected: int, verdict: str,
                         http_status: int, verified_at: str) -> None:
        _insert(self.db_path, "branch_protection_evidence", {
            "id": eid, "project_id": "PRJ-A", "provider": "github",
            "repo_ref": "org/repo", "branch": "main",
            "protected": protected, "required_checks_json": "[]",
            "ruleset_ref": None, "http_status": http_status,
            "verdict": verdict, "reason_code": "",
            "evidence_ref": f"evidence://{eid}", "evidence_sha256": _SHA64,
            "recorded_by": "AGT-GOV", "verified_at": verified_at,
        })

    # ---- Bug ----
    def _bug(self, cid: str, *, status: str = "retesting",
             title: str = "alpha bug 复测", reporter: str = "AGT-TEST") -> None:
        fix_task = f"TSK-{cid}-FIX"
        fingerprint = hashlib.sha256(cid.encode("utf-8")).hexdigest()
        _insert(self.db_path, "bug_cases", {
            "id": cid, "project_id": "PRJ-A", "fingerprint_sha256": fingerprint,
            "module_key": "core", "dedup_key": f"dedup-{cid}", "title": title,
            "status": status, "report_count": 1, "fix_round": 1,
            "retest_fail_count": 0, "current_fix_task_id": fix_task,
            "created_at": _TS, "updated_at": _TS, "version": 1,
        })
        _insert(self.db_path, "bug_reports", {
            "id": f"RPT-{cid}", "project_id": "PRJ-A", "module_key": "core",
            "symptom": "崩溃", "error_signature": "", "dedup_key": f"dedup-{cid}",
            "target_env": "staging", "fingerprint_sha256": fingerprint,
            "case_id": cid, "reporter_actor_id": reporter,
            "idempotency_key": f"idem-{cid}", "created_at": _TS,
        })

    # ---- 异常 / 未认领 / 策略 / 预算 ----
    def _watchdog(self, fid: str, *, status: str = "open") -> None:
        _insert(self.db_path, "watchdog_findings", {
            "finding_id": fid, "project_id": "PRJ-A", "task_id": "TSK-M3",
            "target_key": "agent-1", "finding_kind": "no_progress",
            "status": status, "attempt_count": 2, "max_retries": 3,
            "last_error_code": "lease_expired",
            "blocked_reason": f"write failed at {_HOST_PATH} via {_LOOPBACK}",
            "evidence_ref": f"https://ci.example.com/run/9?token={_SECRET}",
            "evidence_sha256": _SHA64, "idempotency_key": f"idem-{fid}",
            "detected_at": _TS, "updated_at": _TS, "version": 1,
        })

    def _unowned(self, uid: str, *, status: str = "awaiting_claim") -> None:
        _insert(self.db_path, "unowned_claim_queue", {
            "id": uid, "project_id": "PRJ-A", "task_id": "TSK-M3",
            "revision_id": "REV-TSK-M3-1",
            "escalation_reason": "human_decision_required",
            "cabinet_report_id": "CAB-1", "status": status,
            "escalated_at": _TS, "timeout_at": _TS,
            "resource_settlement_json": {}, "version": 1,
        })

    def _policy(self) -> None:
        _insert(self.db_path, "project_autonomous_policies", {
            "id": "POL-1", "project_id": "PRJ-A", "status": "active",
            "allowed_event_sources_json": ["router"], "allowed_actions_json": ["task.read"],
            "allowed_tools_json": ["read_file"], "allowed_executors_json": ["local_deterministic"],
            "allowed_path_prefixes_json": [], "max_difficulty": "D2",
            "max_merge_risk": "M1", "max_release_risk": "R1",
            "max_concurrent_slots": 2, "max_calls": 100, "max_total_tokens": 100000,
            "max_cost_micros": 0, "escalation_timeout_seconds": 60,
            "approved_by_human_id": "AGT-GOV", "created_at": _SECRET_SAFE_TS,
            "updated_at": _TS, "version": 3,
        })

    def _budget(self) -> None:
        _insert(self.db_path, "budget_pools", {
            "id": "BP-1", "project_id": "PRJ-A", "pool_key": "default",
            "max_concurrent_slots": 2, "max_calls": 100, "max_total_tokens": 10000,
            "max_cost_micros": 0, "enforce_token_cap": 1, "enforce_cost_cap": 0,
            "active_slots_held": 0, "reserved_calls": 0, "settled_calls": 0,
            "conservative_held_calls": 0, "reserved_tokens": 100,
            "settled_tokens": 0, "conservative_held_tokens": 100,
            "reserved_cost_micros": 0, "settled_cost_micros": 0,
            "conservative_held_cost_micros": 0, "status": "active", "version": 1,
            "created_by": "AGT-DEV", "created_at": _TS, "updated_at": _TS,
        })

    def _queue(self) -> None:
        _insert(self.db_path, "worker_pool_queue", {
            "id": "WQ-1", "project_id": "PRJ-A", "task_id": "TSK-M3",
            "revision_id": "REV-TSK-M3-1", "revision_no": 1, "priority": "P2",
            "priority_band": "normal", "starvation_promoted": 0,
            "status": "queued", "enqueued_at": _TS, "requeue_count": 0,
            "created_by": "AGT-DEV", "version": 1,
        })
        _insert(self.db_path, "workers", {
            "id": "WRK-1", "name": "node-1", "status": "online",
            "capabilities_json": ["python"], "resource_limits_json": {},
            "owner_actor_id": "AGT-WRK", "registered_at": _TS,
            "last_seen_at": _recent_ts(), "version": 1,
        })
        _insert(self.db_path, "node_lifecycle_states", {
            "node_id": "WRK-1", "lifecycle_state": "draining",
            "share_paused": 0, "updated_at": _TS, "version": 1,
        })

    def _seed_ledger(self) -> None:
        self._task("TSK-ACC", lifecycle="acceptance", merge="pending",
                   acceptance="pending", merge_risk="M1")
        self._task("TSK-ACC2", lifecycle="reviewing", merge="pending",
                   acceptance="rejected", merge_risk="M1")
        self._acceptance("ACC-1", "TSK-ACC", verdict="failed")
        self._acceptance("ACC-2", "TSK-ACC2", verdict="failed")
        self._task("TSK-M3", lifecycle="merge", merge="pending",
                   acceptance="pending", merge_risk="M3", updated_at=_stale_ts())
        self._task("TSK-R3", lifecycle="release", merge="merged",
                   release="pending", acceptance="passed",
                   release_risk="R3", updated_at=_recent_ts())
        self._task("TSK-NORMAL", title="alpha 任务",
                   lifecycle="accepted", merge="merged", acceptance="passed")
        self._bug("BUG-AUTH", status="retesting", title="alpha bug 复测")
        self._bug("BUG-OTHER", status="fixing", title="alpha bug 待修",
                  reporter="AGT-DEV")
        self._watchdog("WF-1", status="open")
        self._unowned("UQ-1", status="awaiting_claim")
        self._policy()
        self._budget()
        self._queue()

        # ---- 工作台会话（含 personal_private 与 worker owner）----
        for conv, thread, owner, title, scope in (
            ("CONV-PUB", "TH-CONV-PUB", "AGT-DEV", "alpha 公开会话", "project_internal"),
            ("CONV-PRIV", "TH-CONV-PRIV", "AGT-DEV2", "alpha 私有草稿", "personal_private"),
            ("CONV-WRK", "TH-CONV-WRK", "AGT-WRK", "alpha worker 会话", "project_internal"),
        ):
            _insert(self.db_path, "event_threads", {
                "thread_id": thread, "project_id": "PRJ-A",
                "visibility_scope": scope, "thread_kind": "conversation",
                "thread_key": thread, "created_at": _TS, "version": 1,
            })
            _insert(self.db_path, "workbench_conversations", {
                "conversation_id": conv, "project_id": "PRJ-A",
                "thread_id": thread, "owner_actor_id": owner, "title": title,
                "visibility_scope": scope, "pinned": 0, "archived": 0,
                "last_message_seq": 0, "created_at": _TS, "updated_at": _TS,
                "version": 1,
            })
        _insert(self.db_path, "event_threads", {
            "thread_id": "TH-CH-1", "project_id": "PRJ-A",
            "visibility_scope": "channel_public", "thread_kind": "channel",
            "thread_key": "CH-1", "created_at": _TS, "version": 1,
        })
        _insert(self.db_path, "team_channels", {
            "channel_id": "CH-1", "project_id": "PRJ-A", "thread_id": "TH-CH-1",
            "channel_key": "main", "display_name": "主频道",
            "visibility_scope": "channel_public", "status": "active",
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })
        for event, seq, scope, ref, payload, kind in (
            ("EVT-PUB1", 1, "channel_public", "channel:CH-1", "alpha 群消息摘要", "channel.message"),
            ("EVT-PRIV1", 2, "personal_private", "channel:CH-1", "alpha 私密摘要", "channel.message"),
            ("EVT-OTHER", 3, "channel_public", "channel:CH-OTHER", "alpha 跨项目摘要", "channel.message"),
        ):
            _insert(self.db_path, "router_inbox", {
                "event_id": event, "event_type": kind, "seq_id": seq,
                "sender_actor_id": "AGT-DEV", "permission_source": "human",
                "project_id": "PRJ-A", "reference_refs_json": [],
                "scope_key": f"scope:{seq}", "visibility_scope": scope,
                "conversation_ref": ref, "idempotency_key": f"idem-{event}",
                "payload_ref": payload, "payload_sha256": _SHA64,
                "status": "done", "fencing_token": 0, "attempt_count": 0,
                "created_at": _TS, "updated_at": _TS, "version": 1,
            })
        # 另一项目的频道事件（必须被项目隔离过滤）
        _insert(self.db_path, "event_threads", {
            "thread_id": "TH-CH-OTHER", "project_id": "PRJ-B",
            "visibility_scope": "channel_public", "thread_kind": "channel",
            "thread_key": "CH-OTHER", "created_at": _TS, "version": 1,
        })
        _insert(self.db_path, "team_channels", {
            "channel_id": "CH-OTHER", "project_id": "PRJ-B", "thread_id": "TH-CH-OTHER",
            "channel_key": "other", "display_name": "其他",
            "visibility_scope": "channel_public", "status": "active",
            "created_by": "AGT-OUT", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })
        _insert(self.db_path, "skills", {
            "id": "SK-1", "project_id": "PRJ-A", "skill_key": "alpha-skill",
            "name": "alpha 技能", "summary": "alpha 技能摘要",
            "status": "active", "current_version_no": 1,
            "created_by": "AGT-AGT", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })
        _insert(self.db_path, "agent_profiles", {
            "id": "PROFILE-1", "project_id": "PRJ-A", "profile_key": "alpha-profile",
            "display_name": "alpha agent profile", "role_kind": "coder",
            "allowed_actions_json": [], "allowed_tools_json": [],
            "allowed_executors_json": [], "allowed_path_prefixes_json": [],
            "max_concurrent_instances": 1, "status": "active",
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })
        _insert(self.db_path, "git_deliveries", {
            "id": "DL-1", "project_id": "PRJ-A", "task_id": "TSK-NORMAL",
            "revision_id": "REV-TSK-NORMAL-1", "revision_no": 1,
            "attempt_id": "ATT-TSK-NORMAL", "base_sha": "a" * 40,
            "head_sha": _SHA40, "branch_name": "feat/alpha",
            "worktree_ref": "wt-1", "changed_files_json": ["core.py"],
            "diff_summary": "alpha 修复 diff", "pr_number": 7,
            "pr_url": "evidence://pr/7", "submitted_by": "AGT-DEV",
            "delivery_sha256": "d" * 64, "idempotency_key": "idem-DL-1",
            "created_at": _TS,
        })
        # 审计：越权阻断（含敏感 payload）与普通动作
        _insert(self.db_path, "audit_events", {
            "audit_id": "AUD-1", "actor_type": "developer", "actor_id": "AGT-DEV",
            "action": "auth.forbidden", "object_type": "auth", "object_id": "AGT-DEV",
            "project_id": "PRJ-A",
            "payload_json": {
                "attempted_action": "merge.approval.m3",
                "reason": f"alpha denial token {_SECRET} at {_HOST_PATH} via {_LOOPBACK}",
                "token": _SECRET,
            },
            "created_at": _TS,
        })
        _insert(self.db_path, "audit_events", {
            "audit_id": "AUD-2", "actor_type": "developer", "actor_id": "AGT-DEV",
            "action": "task.transition", "object_type": "task",
            "object_id": "TSK-NORMAL", "project_id": "PRJ-A",
            "payload_json": {"note": "alpha moved", "credential_ref": "vault://secret"},
            "created_at": _TS,
        })
        _insert(self.db_path, "audit_events", {
            "audit_id": "AUD-3", "actor_type": "developer", "actor_id": "AGT-DEV",
            "action": "task.transition", "object_type": "task",
            "object_id": "TSK-ACC", "project_id": "PRJ-A",
            "payload_json": {"note": "second"}, "created_at": _TS,
        })


_SECRET_SAFE_TS = "2026-12-15T00:00:00+00:00"


# --------------------------------------------------------------------------- #
# 1. 待办中心（P7-GOV-POS-01）
# --------------------------------------------------------------------------- #
class TodoCenterTest(_Base):
    def test_aggregates_all_real_ledger_todos(self) -> None:
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        kinds = {item["kind"] for item in payload["items"]}
        self.assertEqual(
            kinds,
            {"acceptance", "merge_approval", "release_approval",
             "bug_retest", "anomaly"},
        )
        self.assertEqual(payload["counts"]["acceptance"], 2)
        self.assertEqual(payload["counts"]["merge_approval"], 1)
        self.assertEqual(payload["counts"]["release_approval"], 1)
        self.assertEqual(payload["counts"]["bug_retest"], 2)
        self.assertEqual(payload["counts"]["anomaly"], 2)
        self.assertEqual(payload["total"], 8)
        self.assertEqual(payload["limit"], 50)
        self.assertEqual(payload["offset"], 0)
        self.assertFalse(payload["restricted_scope"])
        self.assertFalse(payload["timeout_auto_approve"])

        bug_items = {i["object_id"] for i in payload["items"] if i["kind"] == "bug_retest"}
        self.assertEqual(bug_items, {"BUG-AUTH", "BUG-OTHER"})
        anomaly_ids = {i["object_id"] for i in payload["items"] if i["kind"] == "anomaly"}
        self.assertEqual(anomaly_ids, {"WF-1", "UQ-1"})

    def test_timeout_never_becomes_approval(self) -> None:
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        merge = [i for i in payload["items"] if i["kind"] == "merge_approval"][0]
        release = [i for i in payload["items"] if i["kind"] == "release_approval"][0]
        for item in payload["items"]:
            self.assertEqual(item["status"], "waiting", item)
            self.assertIs(item["timeout_auto_approve"], False, item)
        # 超期只提示，仍然是等待人工
        self.assertTrue(merge["is_overdue"], merge)
        self.assertEqual(merge["status"], "waiting")
        self.assertIs(merge["timeout_auto_approve"], False)
        self.assertFalse(release["is_overdue"], release)
        self.assertEqual(release["status"], "waiting")
        # 不出现摄政 / 代理审批语义
        text = json.dumps(payload, ensure_ascii=False)
        for forbidden in ("regent", "proxy_approval", "acting_approver",
                          "auto_approved", "approved_by_timeout"):
            self.assertNotIn(forbidden, text)

    def test_pagination_windows_items_but_reports_total(self) -> None:
        payload = self.service.get_todo_center(self.dev, "PRJ-A", limit=2, offset=1)
        self.assertEqual(len(payload["items"]), 2)
        self.assertEqual(payload["total"], 8)
        self.assertEqual(payload["limit"], 2)
        self.assertEqual(payload["offset"], 1)

    def test_restricted_tester_sees_only_authorized_retest(self) -> None:
        payload = self.service.get_todo_center(self.tester, "PRJ-A")
        self.assertTrue(payload["restricted_scope"])
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["counts"], {"bug_retest": 1})
        self.assertEqual([i["kind"] for i in payload["items"]], ["bug_retest"])
        self.assertEqual(payload["items"][0]["object_id"], "BUG-AUTH")
        text = json.dumps(payload, ensure_ascii=False)
        for forbidden in ("merge_approval", "release_approval", "acceptance",
                          "watchdog", "unowned", "WF-1", "UQ-1", "BUG-OTHER"):
            self.assertNotIn(forbidden, text)

    def test_project_404_and_pagination_422(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.service.get_todo_center(self.outsider, "PRJ-A")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(DomainError) as ctx:
            self.service.get_todo_center(self.dev, "PRJ-NOPE")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        for limit, offset in ((0, 0), (201, 0), (True, 0), (10, -1), (10, True)):
            with self.assertRaises(DomainError) as ctx:
                self.service.get_todo_center(
                    self.dev, "PRJ-A", limit=limit, offset=offset)
            self.assertEqual(ctx.exception.code, "validation_error")
            self.assertEqual(ctx.exception.status_code, 422)


# --------------------------------------------------------------------------- #
# 2. 治理健康面板（GUI-018）
# --------------------------------------------------------------------------- #
class GovernanceHealthTest(_Base):
    def test_authority_policy_service_and_health_sections(self) -> None:
        payload = self.service.get_governance_health(self.dev, "PRJ-A")
        self.assertFalse(payload["restricted_scope"])
        self.assertIs(payload["authority"]["supreme_only"], True)
        self.assertIs(payload["authority"]["regent_mode_supported"], False)
        current = payload["authority"]["current_actor"]
        self.assertEqual(current["actor_id"], "AGT-DEV")
        self.assertEqual(current["actor_type"], DEVELOPER)
        self.assertEqual(current["project_role"], "developer")

        self.assertEqual(payload["service_health"]["status"], "ok")
        self.assertEqual(payload["service_health"]["database"], "ok")
        self.assertIn("023", str(payload["service_health"]["schema_version"]))

        policy = payload["policy"]
        self.assertTrue(policy["configured"])
        self.assertEqual(policy["version"], 3)
        self.assertEqual(policy["escalation_timeout_seconds"], 60)
        self.assertEqual(policy["max_merge_risk"], "M1")

        queue = payload["queue_health"]
        self.assertEqual(queue["worker_pool_queue"]["total"], 1)
        self.assertEqual(queue["worker_pool_queue"]["by_status"], {"queued": 1})
        self.assertEqual(queue["unowned_claim_queue"]["by_status"],
                         {"awaiting_claim": 1})
        self.assertIn("event_deliveries", queue)
        self.assertEqual(queue["event_deliveries"]["total"], 0)

        nodes = payload["node_health"]
        self.assertEqual(nodes["workers"]["total"], 1)
        self.assertEqual(nodes["node_lifecycle_states"]["by_status"],
                         {"draining": 1})
        self.assertEqual(nodes["draining"], 1)
        self.assertEqual(nodes["online"], 0)

    def test_backup_status_is_honestly_unverified(self) -> None:
        payload = self.service.get_governance_health(self.dev, "PRJ-A")
        backup = payload["backup_status"]
        self.assertEqual(backup["status"], "unverified")
        self.assertEqual(backup["evidence_tag"], "[待验证]")
        self.assertNotIn("green", json.dumps(backup, ensure_ascii=False).lower())

    def test_policy_absent_is_not_faked(self) -> None:
        payload = self.service.get_governance_health(self.dev, "PRJ-EMPTY")
        self.assertFalse(payload["policy"]["configured"])
        self.assertIsNone(payload["policy"]["version"])

    def test_watchdog_and_authorization_blocks_are_redacted(self) -> None:
        payload = self.service.get_governance_health(self.dev, "PRJ-A")
        watchdog = payload["watchdog"]
        self.assertEqual(watchdog["open_count"], 1)
        self.assertEqual(len(watchdog["findings"]), 1)
        blocks = payload["authorization_blocks"]
        self.assertEqual(blocks["count"], 1)
        self.assertEqual(blocks["by_action"], {"auth.forbidden": 1})
        self.assertEqual(len(blocks["items"]), 1)
        text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn(_SECRET, text)
        self.assertNotIn("alice", text)
        self.assertNotIn(_LOOPBACK, text)
        self.assertNotIn("credential_ref", text)

    def test_recent_audit_redacted_and_paginated(self) -> None:
        payload = self.service.get_governance_health(self.dev, "PRJ-A", limit=1, offset=0)
        self.assertEqual(len(payload["recent_audit"]), 1)
        self.assertEqual(payload["recent_audit_total"], 3)
        for row in payload["recent_audit"]:
            self.assertNotIn("token", row.get("payload", {}))
            self.assertNotIn("credential_ref", row.get("payload", {}))
        full = self.service.get_governance_health(self.dev, "PRJ-A")
        text = json.dumps(full["recent_audit"], ensure_ascii=False)
        self.assertNotIn(_SECRET, text)
        self.assertNotIn("alice", text)
        self.assertNotIn("vault://secret", text)
        self.assertIn("alpha moved", text)

    def test_risk_banners_cover_real_risks(self) -> None:
        payload = self.service.get_governance_health(self.dev, "PRJ-A")
        codes = {b["code"] for b in payload["risk_banners"]}
        self.assertIn("branch_protection_unverified", codes)
        self.assertIn("pending_merge_approval", codes)
        self.assertIn("pending_release_approval", codes)
        self.assertIn("watchdog_open", codes)
        self.assertIn("authorization_blocked", codes)
        self.assertIn("backup_unverified", codes)
        for banner in payload["risk_banners"]:
            self.assertIn(banner["tone"], {"warning", "danger"})
            self.assertTrue(banner["plain_warning"])

    def test_restricted_tester_health_is_narrowed(self) -> None:
        payload = self.service.get_governance_health(self.tester, "PRJ-A")
        self.assertTrue(payload["restricted_scope"])
        for absent in ("service_health", "policy", "queue_health", "node_health",
                       "backup_status", "watchdog", "authorization_blocks",
                       "recent_audit"):
            self.assertNotIn(absent, payload)
        self.assertIs(payload["authority"]["supreme_only"], True)

    def test_health_404_and_422(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.service.get_governance_health(self.outsider, "PRJ-A")
        self.assertEqual(ctx.exception.code, "project_not_found")
        with self.assertRaises(DomainError) as ctx:
            self.service.get_governance_health(self.dev, "PRJ-NOPE")
        self.assertEqual(ctx.exception.code, "project_not_found")
        for limit, offset in ((0, 0), (201, 0), (True, 0), (10, -1)):
            with self.assertRaises(DomainError) as ctx:
                self.service.get_governance_health(
                    self.dev, "PRJ-A", limit=limit, offset=offset)
            self.assertEqual(ctx.exception.code, "validation_error")
            self.assertEqual(ctx.exception.status_code, 422)


# --------------------------------------------------------------------------- #
# 3. 全局搜索（P7-GOV-NEG-01 / P7-BUG-NEG-02）
# --------------------------------------------------------------------------- #
class GlobalSearchTest(_Base):
    def _search(self, actor, **kwargs):
        params = {"q": "alpha", "limit": 20}
        params.update(kwargs)
        return self.service.global_search(actor, "PRJ-A", **params)

    def test_covers_all_eight_visible_kinds(self) -> None:
        payload = self._search(self.dev)
        kinds = {item["kind"] for item in payload["items"]}
        self.assertEqual(
            kinds,
            {"conversation", "channel_message", "task", "bug", "agent",
             "skill", "git_ci", "authorization"},
        )
        self.assertEqual(payload["total"], len(payload["items"]))
        self.assertEqual(
            set(payload["effective_kinds"]),
            {"conversation", "channel_message", "task", "bug", "agent",
             "skill", "git_ci", "authorization"},
        )
        ids = {(i["kind"], i["object_id"]) for i in payload["items"]}
        self.assertIn(("conversation", "CONV-PUB"), ids)
        self.assertIn(("channel_message", "EVT-PUB1"), ids)
        self.assertIn(("task", "TSK-NORMAL"), ids)
        self.assertIn(("skill", "SK-1"), ids)
        self.assertIn(("git_ci", "DL-1"), ids)
        self.assertIn(("authorization", "AUD-1"), ids)
        self.assertIn(("agent", "PROFILE-1"), ids)

    def test_personal_private_and_worker_conversations_are_hidden(self) -> None:
        dev_payload = self._search(self.dev, kinds=["conversation"])
        dev_ids = {i["object_id"] for i in dev_payload["items"]}
        self.assertIn("CONV-PUB", dev_ids)
        self.assertNotIn("CONV-PRIV", dev_ids)
        gov_payload = self._search(self.gov, kinds=["conversation"])
        gov_ids = {i["object_id"] for i in gov_payload["items"]}
        self.assertIn("CONV-PRIV", gov_ids)
        owner_payload = self._search(self.dev2, kinds=["conversation"])
        owner_ids = {i["object_id"] for i in owner_payload["items"]}
        self.assertIn("CONV-PRIV", owner_ids)
        worker_payload = self._search(self.worker, kinds=["conversation"])
        self.assertEqual(worker_payload["items"], [])
        self.assertEqual(worker_payload["total"], 0)

    def test_channel_messages_are_project_scoped_and_non_private(self) -> None:
        payload = self._search(self.dev, kinds=["channel_message"])
        ids = {i["object_id"] for i in payload["items"]}
        self.assertEqual(ids, {"EVT-PUB1"})
        self.assertNotIn("EVT-PRIV1", ids)
        self.assertNotIn("EVT-OTHER", ids)

    def test_restricted_tester_search_is_bug_only_and_leak_free(self) -> None:
        payload = self.service.global_search(
            self.tester, "PRJ-A", q="alpha", kinds=None, limit=20)
        self.assertTrue(payload["restricted_scope"])
        self.assertEqual(payload["effective_kinds"], ["bug"])
        self.assertEqual([i["kind"] for i in payload["items"]], ["bug"])
        self.assertEqual([i["object_id"] for i in payload["items"]], ["BUG-AUTH"])
        # total 仅等于可见条数，不暴露未授权数量差
        self.assertEqual(payload["total"], 1)
        text = json.dumps(payload, ensure_ascii=False)
        for leaked in ("BUG-OTHER", "CONV-PUB", "EVT-PUB1", "AUD-1", "DL-1"):
            self.assertNotIn(leaked, text)
        # 请求非 bug 类型也只得到 bug
        narrowed = self.service.global_search(
            self.tester, "PRJ-A", q="alpha", kinds=["task", "skill"], limit=20)
        self.assertEqual(narrowed["effective_kinds"], [])
        self.assertEqual(narrowed["items"], [])
        self.assertEqual(narrowed["total"], 0)

    def test_snippets_are_redacted(self) -> None:
        payload = self._search(self.dev, kinds=["authorization"])
        item = payload["items"][0]
        self.assertNotIn(_SECRET, item["snippet"])
        self.assertNotIn("alice", item["snippet"])
        self.assertNotIn(_LOOPBACK, item["snippet"])
        self.assertIn("alpha", item["snippet"])

    def test_search_validation_422(self) -> None:
        cases = [
            {"q": "   "},
            {"q": "x" * 201},
            {"q": "alpha", "kinds": []},
            {"q": "alpha", "kinds": ["unknown"]},
            {"q": "alpha", "limit": 0},
            {"q": "alpha", "limit": 101},
            {"q": "alpha", "limit": True},
        ]
        for kwargs in cases:
            params = {"q": "alpha", "limit": 20}
            params.update(kwargs)
            with self.assertRaises(DomainError) as ctx:
                self.service.global_search(self.dev, "PRJ-A", **params)
            self.assertEqual(ctx.exception.code, "search_scope_invalid", kwargs)
            self.assertEqual(ctx.exception.status_code, 422, kwargs)
        with self.assertRaises(DomainError) as ctx:
            self.service.global_search(self.dev, "PRJ-A", q=None, limit=20)
        self.assertEqual(ctx.exception.code, "search_scope_invalid")

    def test_search_404_for_outsider_and_missing_project(self) -> None:
        for actor, pid in ((self.outsider, "PRJ-A"), (self.dev, "PRJ-NOPE")):
            with self.assertRaises(DomainError) as ctx:
                self.service.global_search(actor, pid, q="alpha", limit=20)
            self.assertEqual(ctx.exception.code, "project_not_found")
            self.assertEqual(ctx.exception.status_code, 404)

    def test_search_window_respects_limit(self) -> None:
        payload = self._search(self.dev, kinds=["task", "bug", "skill"], limit=1)
        self.assertEqual(len(payload["items"]), 1)
        self.assertEqual(payload["total"], 4)


# --------------------------------------------------------------------------- #
# 4. 脱敏诊断导出（P7-GOV-NEG-02 / P7-BUG-NEG-02）
# --------------------------------------------------------------------------- #
class DiagnosticsExportTest(_Base):
    def _export_count(self) -> int:
        return _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='gui.diagnostics.exported'")

    def test_supreme_export_redacts_sensitive_content(self) -> None:
        package = self.service.export_redacted_diagnostics(self.gov, "PRJ-A")
        self.assertEqual(package["project_id"], "PRJ-A")
        self.assertEqual(package["export_format"], "json")
        self.assertEqual(
            set(package["sections"]),
            {"health", "tasks", "events", "audit", "watchdog", "budgets"},
        )
        self.assertGreater(package["total_rows"], 0)
        text = json.dumps(package, ensure_ascii=False)
        self.assertNotIn(_SECRET, text)
        self.assertNotIn("alice", text)
        self.assertNotIn(_LOOPBACK, text)
        self.assertNotIn("vault://secret", text)
        self.assertNotIn(r"C:\\", text)
        # 白名单字段投影：不输出原始 payload / metadata 键
        self.assertNotIn("payload_json", text)
        self.assertNotIn("metadata", text)
        # 预算三态保留：未知不当零
        budgets = package["data"]["budgets"]
        self.assertTrue(budgets)
        tokens = budgets[0]["tokens"]
        self.assertEqual(tokens["source"], "unknown")
        self.assertIsNone(tokens["value"])
        self.assertEqual(tokens["conservative_hold"], 200)

    def test_successful_export_writes_audit_without_content(self) -> None:
        self.assertEqual(self._export_count(), 0)
        package = self.service.export_redacted_diagnostics(
            self.dev, "PRJ-A", sections=["tasks", "audit"], limit=10)
        self.assertEqual(self._export_count(), 1)
        audit_id = _scalar(
            self.db_path,
            "SELECT audit_id FROM audit_events WHERE action='gui.diagnostics.exported'")
        conn = sqlite3.connect(str(self.db_path))
        try:
            payload = json.loads(conn.execute(
                "SELECT payload_json FROM audit_events WHERE audit_id=?",
                (audit_id,)).fetchone()[0])
        finally:
            conn.close()
        self.assertEqual(payload["sections"], ["tasks", "audit"])
        self.assertEqual(payload["row_counts"], package["row_counts"])
        self.assertEqual(payload["redaction_version"], package["redaction_version"])
        self.assertEqual(payload["export_format"], "json")
        self.assertEqual(
            set(payload),
            {"sections", "row_counts", "redaction_version", "export_format"})
        self.assertNotIn(_SECRET, json.dumps(payload, ensure_ascii=False))

    def test_export_zip_builds_complete_archive(self) -> None:
        package = self.service.export_redacted_diagnostics(
            self.dev, "PRJ-A", export_format="zip", sections=["audit"])
        blob = package.pop("_archive_bytes")
        self.assertIsInstance(blob, bytes)
        with zipfile.ZipFile(__import__("io").BytesIO(blob)) as archive:
            names = set(archive.namelist())
            self.assertEqual(names, {"audit.jsonl", "manifest.json"})
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest["export_format"], "zip")
            self.assertEqual(manifest["sections"], ["audit"])
            lines = archive.read("audit.jsonl").decode("utf-8").strip().splitlines()
            self.assertEqual(len(lines), 3)
            self.assertNotIn(_SECRET, archive.read("audit.jsonl").decode("utf-8"))
        self.assertEqual(self._export_count(), 1)

    def test_export_forbidden_roles_403_with_audit(self) -> None:
        forbidden_audits = lambda: _count(  # noqa: E731
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        before = forbidden_audits()
        for actor in (self.tester, self.agent, self.worker, self.dev_tester):
            with self.assertRaises(DomainError) as ctx:
                self.service.export_redacted_diagnostics(actor, "PRJ-A")
            self.assertEqual(ctx.exception.code, "diagnostics_export_forbidden")


        self.assertEqual(forbidden_audits(), before + 4)
        self.assertEqual(self._export_count(), 0)
        null_project = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        self.assertGreaterEqual(null_project, before + 4 - 1)

    def test_export_empty_selection_422_without_success_audit(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.service.export_redacted_diagnostics(
                self.dev, "PRJ-EMPTY", sections=["tasks"])
        self.assertEqual(ctx.exception.code, "diagnostics_export_empty")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(self._export_count(), 0)

    def test_export_validation_422(self) -> None:
        cases = [
            {"sections": []},
            {"sections": ["unknown"]},
            {"sections": ["tasks"], "limit": 0},
            {"sections": ["tasks"], "limit": 5001},
            {"sections": ["tasks"], "limit": True},
            {"sections": ["tasks"], "export_format": "csv"},
            {"sections": ["tasks"], "time_from": "not-a-date"},
            {"sections": ["tasks"], "time_to": "not-a-date"},
            {"sections": ["tasks"], "time_from": "2026-12-15T00:00:00+00:00",
             "time_to": "2026-12-14T00:00:00+00:00"},
        ]
        for kwargs in cases:
            with self.assertRaises(DomainError) as ctx:
                self.service.export_redacted_diagnostics(self.dev, "PRJ-A", **kwargs)
            self.assertEqual(ctx.exception.code, "validation_error", kwargs)
            self.assertEqual(ctx.exception.status_code, 422, kwargs)
        self.assertEqual(self._export_count(), 0)

    def test_export_404_for_outsider_and_missing_project(self) -> None:
        for actor, pid in ((self.outsider, "PRJ-A"), (self.dev, "PRJ-NOPE")):
            with self.assertRaises(DomainError) as ctx:
                self.service.export_redacted_diagnostics(actor, pid)
            self.assertEqual(ctx.exception.code, "project_not_found")
            self.assertEqual(ctx.exception.status_code, 404)

    def test_time_window_filters_rows(self) -> None:
        package = self.service.export_redacted_diagnostics(
            self.dev, "PRJ-A", sections=["tasks"],
            time_from=_stale_ts(),
            time_to=_TS)
        self.assertEqual(package["row_counts"]["tasks"], 5)
        empty = None
        try:
            self.service.export_redacted_diagnostics(
                self.dev, "PRJ-A", sections=["tasks"],
                time_from="2030-01-01T00:00:00+00:00",
                time_to="2030-01-02T00:00:00+00:00")
        except DomainError as exc:
            empty = exc
        self.assertIsNotNone(empty)
        self.assertEqual(empty.code, "diagnostics_export_empty")


# --------------------------------------------------------------------------- #
# 5. 只读零审计零写事务
# --------------------------------------------------------------------------- #
class ReadOnlyNoAuditTest(_Base):
    def test_read_views_write_nothing(self) -> None:
        tables = (
            "audit_events", "tasks", "bug_cases", "watchdog_findings",
            "unowned_claim_queue", "workbench_conversations", "router_inbox",
            "project_autonomous_policies", "skills", "git_deliveries",
        )
        before = {t: _count(self.db_path, f"SELECT COUNT(*) FROM {t}") for t in tables}
        self.service.get_todo_center(self.dev, "PRJ-A")
        self.service.get_governance_health(self.dev, "PRJ-A")
        self.service.global_search(self.dev, "PRJ-A", q="alpha", limit=20)
        after = {t: _count(self.db_path, f"SELECT COUNT(*) FROM {t}") for t in tables}
        self.assertEqual(before, after)


# --------------------------------------------------------------------------- #
# 6. ASGI HTTP 路由
# --------------------------------------------------------------------------- #
class HttpRoutesTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s7-http-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "http.db"
        import os
        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"ASGI client unavailable: {exc}")
        self.app = None
        try:
            self.app = create_app(f"sqlite:///{self.db_path.as_posix()}")
            self.client = SyncASGIClient(self.app)
            boot = self.client.post("/api/v1/auth/bootstrap", json={"name": "S7 Gov"})
            assert boot.status_code == 200, boot.text
            self.token = boot.json()["token"]
            self.headers = {"Authorization": f"Bearer {self.token}"}
            project = self.client.post(
                "/api/v1/projects", json={"name": "P7", "description": ""},
                headers={**self.headers, "Idempotency-Key": "s7-proj"})
            assert project.status_code == 200, project.text
            self.project_id = project.json()["id"]
            self._seed_http()
        except OSError as exc:  # pragma: no cover
            if self.app is not None:
                try:
                    self.app.state.database.dispose()
                except Exception:
                    pass
            self._tmp.cleanup()
            self.skipTest(f"socket unavailable: {exc}")

    def tearDown(self) -> None:
        try:
            self.app.state.database.dispose()
        finally:
            self._tmp.cleanup()

    def _seed_http(self) -> None:
        pid = self.project_id
        _insert(self.db_path, "tasks", {
            "id": "TSK-HTTP", "project_id": pid, "title": "alpha http task",
            "goal": "goal", "priority": "P2", "difficulty": "D2",
            "lifecycle_status": "merged", "execution_status": "succeeded",
            "test_status": "passed", "merge_status": "merged",
            "build_status": "not_applicable", "release_status": "not_applicable",
            "acceptance_status": "passed", "created_by": "AGT-NONE",
            "owner_actor_id": "AGT-NONE", "cancellation_state": "none",
            "priority_band": "normal", "target_merge_risk": "M1",
            "target_release_risk": "R0", "origin_type": "human",
            "owner_version": 1, "current_revision_no": 0, "version": 1,
            "created_at": _TS, "updated_at": _TS,
        })
        _insert(self.db_path, "audit_events", {
            "audit_id": "AUD-HTTP", "actor_type": "human", "actor_id": "AGT-NONE",
            "action": "task.transition", "object_type": "task",
            "object_id": "TSK-HTTP", "project_id": pid,
            "payload_json": {"note": "alpha http"}, "created_at": _TS,
        })

    def _base(self) -> str:
        return f"/api/v1/projects/{self.project_id}"

    def test_four_routes_200_422_and_404(self) -> None:
        urls = (
            f"{self._base()}/todo-center",
            f"{self._base()}/governance/health",
            f"{self._base()}/search?q=alpha",
            f"{self._base()}/diagnostics/export",
        )
        for url in urls:
            try:
                resp = self.client.get(url, headers=self.headers)
            except OSError as exc:  # pragma: no cover
                self.skipTest(f"socket unavailable: {exc}")
            self.assertEqual(resp.status_code, 200, f"{url}: {resp.text}")
            self.assertIn("project_id", resp.json(), url)
            missing = self.client.get(
                url.replace(self.project_id, "PRJ-NOPE"), headers=self.headers)
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(missing.json()["error"]["code"], "project_not_found")
        for url in (f"{self._base()}/todo-center?limit=0",
                    f"{self._base()}/governance/health?offset=-1"):
            bad = self.client.get(url, headers=self.headers)
            self.assertEqual(bad.status_code, 422, bad.text)
        bad_search = self.client.get(
            f"{self._base()}/search?q=", headers=self.headers)
        self.assertEqual(bad_search.status_code, 422, bad_search.text)
        self.assertEqual(bad_search.json()["error"]["code"], "search_scope_invalid")
        bad_export = self.client.get(
            f"{self._base()}/diagnostics/export?sections=unknown",
            headers=self.headers)
        self.assertEqual(bad_export.status_code, 422, bad_export.text)
        self.assertEqual(bad_export.json()["error"]["code"], "validation_error")

    def test_search_accepts_repeated_and_comma_kinds(self) -> None:
        repeated = self.client.get(
            f"{self._base()}/search?q=alpha&kinds=task&kinds=bug",
            headers=self.headers)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(set(repeated.json()["effective_kinds"]), {"task", "bug"})
        comma = self.client.get(
            f"{self._base()}/search?q=alpha&kinds=task,authorization",
            headers=self.headers)
        self.assertEqual(comma.status_code, 200, comma.text)
        self.assertEqual(
            set(comma.json()["effective_kinds"]), {"task", "authorization"})

    def test_export_json_and_zip(self) -> None:
        as_json = self.client.get(
            f"{self._base()}/diagnostics/export?sections=tasks,audit",
            headers=self.headers)
        self.assertEqual(as_json.status_code, 200, as_json.text)
        self.assertEqual(as_json.headers["content-type"].split(";")[0],
                         "application/json")
        self.assertNotIn("_archive_bytes", as_json.json())
        as_zip = self.client.get(
            f"{self._base()}/diagnostics/export?format=zip&sections=tasks",
            headers=self.headers)
        self.assertEqual(as_zip.status_code, 200, as_zip.text)
        self.assertEqual(as_zip.headers["content-type"], "application/zip")
        with zipfile.ZipFile(__import__("io").BytesIO(as_zip.content)) as archive:
            self.assertIn("tasks.jsonl", archive.namelist())
            self.assertIn("manifest.json", archive.namelist())

    def test_tester_http_narrowed_and_export_403(self) -> None:
        try:
            act = self.client.post(
                "/api/v1/actors", json={"name": "S7 Tester", "actor_type": "tester"},
                headers=self.headers)
        except OSError as exc:  # pragma: no cover
            self.skipTest(f"socket unavailable: {exc}")
        self.assertEqual(act.status_code, 200, act.text)
        tester = act.json()
        mem = self.client.post(
            f"/api/v1/projects/{self.project_id}/members",
            json={"actor_id": tester["actor"]["id"], "project_role": "tester"},
            headers={**self.headers, "Idempotency-Key": "s7-mem"})
        self.assertEqual(mem.status_code, 200, mem.text)
        headers = {"Authorization": f"Bearer {tester['token']}"}
        todo = self.client.get(f"{self._base()}/todo-center", headers=headers)
        self.assertEqual(todo.status_code, 200, todo.text)
        self.assertTrue(todo.json()["restricted_scope"])
        health = self.client.get(f"{self._base()}/governance/health", headers=headers)
        self.assertEqual(health.status_code, 200, health.text)
        self.assertTrue(health.json()["restricted_scope"])
        search = self.client.get(f"{self._base()}/search?q=alpha", headers=headers)
        self.assertEqual(search.status_code, 200, search.text)
        self.assertEqual(search.json()["effective_kinds"], ["bug"])
        export = self.client.get(f"{self._base()}/diagnostics/export", headers=headers)
        self.assertEqual(export.status_code, 403, export.text)
        self.assertEqual(export.json()["error"]["code"], "diagnostics_export_forbidden")


# --------------------------------------------------------------------------- #
# 7. R2 后端纠偏回归（总管预审 + 裁决 secret_scan）
# --------------------------------------------------------------------------- #
class R2BackendCorrectionTest(_Base):
    """覆盖预审检出的 6 项后端偏差；每条断言均锁定行为而非实现细节。"""

    def test_latest_acceptance_review_wins(self) -> None:
        self._task("TSK-LATEST", lifecycle="acceptance", merge="pending",
                   acceptance="pending")
        self._acceptance("ACC-L1", "TSK-LATEST", verdict="failed",
                         created_at=_stale_ts(), attempt="ATT-L1")
        self._acceptance("ACC-L2", "TSK-LATEST", verdict="passed",
                         created_at=_recent_ts(), attempt="ATT-L2")
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        acceptance_ids = {
            item["object_id"] for item in payload["items"]
            if item["kind"] == "acceptance"
        }
        self.assertNotIn("TSK-LATEST", acceptance_ids)
        self.assertIn("TSK-ACC", acceptance_ids)
        self.assertIn("TSK-ACC2", acceptance_ids)
        self.assertEqual(payload["counts"]["acceptance"], 2)

    def test_latest_newer_failed_review_still_waits(self) -> None:
        self._task("TSK-REWORK", lifecycle="acceptance", merge="pending",
                   acceptance="pending")
        self._acceptance("ACC-R1", "TSK-REWORK", verdict="passed",
                         created_at=_stale_ts(), attempt="ATT-R1")
        self._acceptance("ACC-R2", "TSK-REWORK", verdict="failed",
                         created_at=_recent_ts(), attempt="ATT-R2")
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        acceptance = [
            item for item in payload["items"] if item["kind"] == "acceptance"
        ]
        by_id = {item["object_id"]: item for item in acceptance}
        self.assertIn("TSK-REWORK", by_id)
        self.assertEqual(by_id["TSK-REWORK"]["status"], "waiting")
        self.assertIs(by_id["TSK-REWORK"]["timeout_auto_approve"], False)

    def test_m3_merge_approval_clears_todo(self) -> None:
        self._merge_approval("MA-1", "TSK-M3", revision_no=1)
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        merge_ids = {
            item["object_id"] for item in payload["items"]
            if item["kind"] == "merge_approval"
        }
        self.assertNotIn("TSK-M3", merge_ids)
        self.assertEqual(payload["counts"]["merge_approval"], 0)
        self.assertFalse(payload["timeout_auto_approve"])
        health = self.service.get_governance_health(self.dev, "PRJ-A")
        banner_codes = {banner["code"] for banner in health["risk_banners"]}
        self.assertNotIn("pending_merge_approval", banner_codes)

    def test_r3_release_approval_clears_todo(self) -> None:
        self._delivery("DL-R3", "TSK-R3", head_sha="3" * 40)
        self._release_build("RB-1", git_commit_sha="3" * 40)
        self._deployment("DEP-1", "RB-1")
        self._release_approval("RA-1", "RB-1")
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        release_ids = {
            item["object_id"] for item in payload["items"]
            if item["kind"] == "release_approval"
        }
        self.assertNotIn("TSK-R3", release_ids)
        self.assertEqual(payload["counts"]["release_approval"], 0)
        health = self.service.get_governance_health(self.dev, "PRJ-A")
        banner_codes = {banner["code"] for banner in health["risk_banners"]}
        self.assertNotIn("pending_release_approval", banner_codes)

    def test_budget_conservative_hold_adds_both_buckets(self) -> None:
        cases = ((0, 100, 100, 200), (0, 7, 11, 18), (0, 0, 0, 0),
                 (5, 3, 4, 7), (0, 13, 0, 13))
        for settled, reserved, held, expected in cases:
            entry = self.diag._measure(settled, reserved, held)
            self.assertEqual(
                entry["conservative_hold"], expected,
                (settled, reserved, held))
        unknown = self.diag._measure(0, 7, 11)
        self.assertEqual(unknown["source"], "unknown")
        self.assertIsNone(unknown["value"])
        actual = self.diag._measure(9, 7, 11)
        self.assertEqual(actual["source"], "actual")
        self.assertEqual(actual["value"], 9)

    def test_percent_and_underscore_are_literal(self) -> None:
        self._task("TSK-PCT", title="进度 100% 完成", goal="含百分号 % 的目标",
                   lifecycle="accepted", merge="merged", acceptance="passed")
        self._task("TSK-UND", title="进度 50 百分比", goal="无下划线目标",
                   lifecycle="accepted", merge="merged", acceptance="passed")
        percent = self.service.global_search(
            self.dev, "PRJ-A", q="%", kinds=["task"], limit=50)
        self.assertEqual(
            [item["object_id"] for item in percent["items"]], ["TSK-PCT"])
        self.assertEqual(percent["total"], 1)
        underscore = self.service.global_search(
            self.dev, "PRJ-A", q="_", kinds=["task"], limit=50)
        self.assertEqual(underscore["items"], [])
        self.assertEqual(underscore["total"], 0)

    def test_authorization_search_covers_task_mandate_and_export_audit(self) -> None:
        self._mandate(
            "TM-1",
            reason=f"revoked during alpha-mandate review {_SECRET} at {_HOST_PATH}")
        _insert(self.db_path, "audit_events", {
            "audit_id": "AUD-M1", "actor_type": "developer", "actor_id": "AGT-DEV",
            "action": "mandate.revoked", "object_type": "mandate",
            "object_id": "TM-1", "project_id": "PRJ-A",
            "payload_json": {"reason": f"alpha-mandate revoke {_SECRET}"},
            "created_at": _TS,
        })
        _insert(self.db_path, "audit_events", {
            "audit_id": "AUD-X1", "actor_type": "developer", "actor_id": "AGT-DEV",
            "action": "gui.diagnostics.exported", "object_type": "project",
            "object_id": "PRJ-A", "project_id": "PRJ-A",
            "payload_json": {"sections": ["alpha-mandate"]},
            "created_at": _TS,
        })
        payload = self.service.global_search(
            self.dev, "PRJ-A", q="alpha-mandate", kinds=["authorization"],
            limit=50)
        object_ids = {item["object_id"] for item in payload["items"]}
        self.assertIn("TM-1", object_ids)
        self.assertIn("AUD-M1", object_ids)
        self.assertIn("AUD-X1", object_ids)
        text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn(_SECRET, text)
        self.assertNotIn("alice", text)
        for item in payload["items"]:
            self.assertNotIn(_SECRET, item["snippet"])
            self.assertNotIn("alice", item["snippet"])

    def test_redact_text_blocks_bare_credentials(self) -> None:
        samples = (
            ("ghp_abcdef1234567890", "ghp_"),
            ("gho_abcdef1234567890", "gho_"),
            ("github_pat_abcdef123456_xyz", "github_pat_"),
            ("sk-abcdef1234567890", "sk-"),
            ("-----BEGIN " + "RSA PRIVATE " + "KEY-----", "PRIVATE KEY"),
            ("cookie=sessionid=abc123", "abc123"),
        )
        for raw, marker in samples:
            out = self.diag.redact_text(f"前缀 {raw} 后缀")
            self.assertNotIn(marker, out, raw)
            self.assertIn("[redacted", out, raw)
        self.assertEqual(self.diag.redact_text(42), 42)
        self.assertIsNone(self.diag.redact_text(None))

    def test_health_uses_latest_branch_protection_evidence(self) -> None:
        self._branch_evidence(
            "BP-OLD", protected=1, verdict="protected", http_status=200,
            verified_at=_stale_ts())
        self._branch_evidence(
            "BP-NEW", protected=0, verdict="unprotected", http_status=200,
            verified_at=_recent_ts())
        payload = self.service.get_governance_health(self.dev, "PRJ-A")
        banner = [
            item for item in payload["risk_banners"]
            if item["code"] == "branch_protection_unverified"
        ][0]
        self.assertNotIn("账本标记已保护", banner["plain_warning"])
        self.assertIn("未核验", banner["plain_warning"])


# --------------------------------------------------------------------------- #
# 7.1 R3 发布门禁链路（P1-1）
# --------------------------------------------------------------------------- #
class R3ReleaseGateTest(_Base):
    """P1-1：R3 待办必须逐任务走完整链路（交付→构建→部署→批准）。

    仅当任务当前修订的 GitDelivery、匹配 head_sha 的 ReleaseBuild、该构建的
    ReleaseDeployment 与 (build_id, artifact_sha256, target_env, R3) 完全匹配的
    ReleaseApproval 同时存在时，任务才可退出待办与 ``pending_release_approval``
    风险横幅；任何无关构建批准都不得清掉其他 R3 任务。
    """

    def _release_items(self):
        payload = self.service.get_todo_center(self.dev, "PRJ-A")
        items = {
            item["object_id"]: item for item in payload["items"]
            if item["kind"] == "release_approval"
        }
        return items, payload

    def _banner_codes(self) -> set:
        health = self.service.get_governance_health(self.dev, "PRJ-A")
        return {banner["code"] for banner in health["risk_banners"]}

    def test_unrelated_latest_build_approval_does_not_clear_r3_todo(self) -> None:
        # 无关的最新构建即使拿到 R3 批准，也不得清掉 TSK-R3。
        self._release_build("RB-UNRELATED", git_commit_sha="9" * 40)
        self._release_approval("RA-UNRELATED", "RB-UNRELATED")
        items, payload = self._release_items()
        self.assertIn("TSK-R3", items)
        self.assertEqual(items["TSK-R3"]["status"], "waiting")
        self.assertIs(items["TSK-R3"]["timeout_auto_approve"], False)
        self.assertEqual(payload["counts"]["release_approval"], 1)
        self.assertIn("pending_release_approval", self._banner_codes())

    def test_matching_r3_chain_clears_only_its_task(self) -> None:
        self._task("TSK-R3B", lifecycle="release", merge="merged",
                   release="pending", acceptance="passed",
                   release_risk="R3", updated_at=_recent_ts())
        self._delivery("DL-R3", "TSK-R3", head_sha="3" * 40)
        self._release_build("RB-R3", git_commit_sha="3" * 40)
        self._deployment("DEP-R3", "RB-R3")
        self._release_approval("RA-R3", "RB-R3")
        items, payload = self._release_items()
        self.assertNotIn("TSK-R3", items)
        self.assertIn("TSK-R3B", items)
        self.assertEqual(items["TSK-R3B"]["status"], "waiting")
        self.assertEqual(payload["counts"]["release_approval"], 1)
        self.assertIn("pending_release_approval", self._banner_codes())

    def test_no_deployment_keeps_todo_even_with_build_approval(self) -> None:
        self._delivery("DL-NODEP", "TSK-R3", head_sha="4" * 40)
        self._release_build("RB-NODEP", git_commit_sha="4" * 40)
        self._release_approval("RA-NODEP", "RB-NODEP")
        items, payload = self._release_items()
        self.assertIn("TSK-R3", items)
        self.assertEqual(payload["counts"]["release_approval"], 1)
        self.assertIn("pending_release_approval", self._banner_codes())

    def test_approval_must_match_target_env(self) -> None:
        self._delivery("DL-ENV", "TSK-R3", head_sha="5" * 40)
        self._release_build("RB-ENV", git_commit_sha="5" * 40)
        self._deployment("DEP-ENV", "RB-ENV", target_env="staging")
        self._release_approval("RA-ENV", "RB-ENV", target_env="production")
        items, payload = self._release_items()
        self.assertIn("TSK-R3", items)
        self.assertEqual(payload["counts"]["release_approval"], 1)
        self.assertIn("pending_release_approval", self._banner_codes())

    def test_approval_must_match_artifact_sha256(self) -> None:
        self._delivery("DL-ART", "TSK-R3", head_sha="6" * 40)
        self._release_build("RB-ART", git_commit_sha="6" * 40)
        self._deployment("DEP-ART", "RB-ART")
        self._release_approval("RA-ART", "RB-ART", artifact_sha256="1" * 64)
        items, _payload = self._release_items()
        self.assertIn("TSK-R3", items)
        self.assertIn("pending_release_approval", self._banner_codes())

    def test_stale_revision_delivery_does_not_clear_todo(self) -> None:
        # 交付绑定的是旧修订；不得用旧交付的构建/部署/批准清掉当前修订待办。
        self._delivery("DL-STALE", "TSK-R3", head_sha="7" * 40,
                       revision_id="REV-TSK-R3-OLD")
        self._release_build("RB-STALE", git_commit_sha="7" * 40)
        self._deployment("DEP-STALE", "RB-STALE")
        self._release_approval("RA-STALE", "RB-STALE")
        items, _payload = self._release_items()
        self.assertIn("TSK-R3", items)
        self.assertIn("pending_release_approval", self._banner_codes())


# --------------------------------------------------------------------------- #
# 7.2 脱敏新增形态（P2-1）
# --------------------------------------------------------------------------- #
class RedactionCoverageTest(_Base):
    """P2-1：正斜杠 Windows 路径、UNC、``/tmp`` 与 ``password is`` 句式。"""

    def _seed_marker(self) -> None:
        samples = " ".join(
            (_FORWARD_PATH, _UNC_PATH, _TMP_PATH, _PASSWORD_PHRASE))
        self._task(
            "TSK-REDCT",
            title=f"redactmark 样本 {samples}",
            goal=f"redactmark 目标 {samples}",
            lifecycle="accepted", merge="merged", acceptance="passed")

    def test_redact_text_covers_paths_and_password_phrase(self) -> None:
        for sample in (_FORWARD_PATH, _UNC_PATH, _TMP_PATH):
            out = self.diag.redact_text(f"前缀 {sample} 后缀")
            self.assertEqual(out.count("[redacted-path]"), 1, out)
            self.assertNotIn(sample, out, sample)
        forward = self.diag.redact_text(_FORWARD_PATH)
        self.assertNotIn("C:", forward)
        self.assertNotIn("alice", forward)
        unc = self.diag.redact_text(_UNC_PATH)
        self.assertNotIn("fileserver", unc)
        self.assertNotIn("share", unc)
        tmp = self.diag.redact_text(_TMP_PATH)
        self.assertNotIn("agent-workspace", tmp)
        phrase = self.diag.redact_text(_PASSWORD_PHRASE)
        self.assertNotIn("hunt" + "er2", phrase)
        self.assertIn("[redacted-token]", phrase)
        # 既有行为零回退：反斜杠路径、URL 凭据、Bearer、Cookie、ghp_/sk-。
        self.assertEqual(self.diag.redact_text(_HOST_PATH), "[redacted-path]")
        self.assertIn("[redacted-path]", self.diag.redact_text(
            f"日志 {_HOST_PATH} 结束"))
        self.assertNotIn(_SECRET, self.diag.redact_text(
            f"https://ci.example.com/run/9?token={_SECRET}"))
        self.assertNotIn("abcdef1234567890", self.diag.redact_text(
            "Bearer abcdef1234567890"))
        self.assertNotIn("abc123", self.diag.redact_text(
            "cookie=sessionid=abc123"))
        self.assertNotIn("ghp_abcdef1234567890", self.diag.redact_text(
            "ghp_abcdef1234567890"))
        self.assertNotIn("sk-abcdef1234567890", self.diag.redact_text(
            "sk-abcdef1234567890"))

    def test_api_path_is_not_mistaken_for_tmp(self) -> None:
        api_path = "/api/v1/projects/PRJ-A/todo-center"
        self.assertEqual(self.diag.redact_text(api_path), api_path)
        self.assertEqual(
            self.diag.redact_text("/api/v1/diagnostics/export?limit=50"),
            "/api/v1/diagnostics/export?limit=50")

    def test_search_snippet_redacts_new_forms(self) -> None:
        self._seed_marker()
        payload = self.service.global_search(
            self.dev, "PRJ-A", q="redactmark", kinds=["task"], limit=50)
        self.assertEqual(payload["total"], 1)
        item = payload["items"][0]
        for sample in (_FORWARD_PATH, _UNC_PATH, _TMP_PATH):
            self.assertNotIn(sample, item["title"])
            self.assertNotIn(sample, item["snippet"])
        self.assertNotIn("hunt" + "er2", item["snippet"])
        self.assertNotIn("alice", item["snippet"])
        self.assertIn("[redacted-path]", item["snippet"])
        self.assertIn("[redacted-token]", item["snippet"])

    def test_diagnostics_export_redacts_new_forms(self) -> None:
        self._seed_marker()
        package = self.service.export_redacted_diagnostics(
            self.dev, "PRJ-A", sections=["tasks"])
        text = json.dumps(package, ensure_ascii=False)
        for sample in (_FORWARD_PATH, _UNC_PATH, _TMP_PATH):
            self.assertNotIn(sample, text)
        self.assertNotIn("hunt" + "er2", text)
        self.assertNotIn("alice", text)
        self.assertNotIn("fileserver", text)
        self.assertNotIn("agent-workspace", text)
        self.assertIn("[redacted-path]", text)


# --------------------------------------------------------------------------- #
# 8. R2 前端静态契约（GUI-018 治理与健康视图）
# --------------------------------------------------------------------------- #
_WEB_DIR = Path(__file__).resolve().parents[1] / "control_plane" / "web"
_APP_JS = _WEB_DIR / "app.js"
_INDEX_HTML = _WEB_DIR / "index.html"
_STYLES_CSS = _WEB_DIR / "styles.css"
_FROZEN_TESTIDS = (
    "risk-banner",
    "hard-block-banner",
    "confirm-dialog",
    "todo-center",
    "governance-health",
    "audit-log",
    "global-search",
    "diagnostics-export",
)
_APP_FORBIDDEN = (
    "leases",
    "innerhtml",
    "mock",
    "loadchat",
    "chat-feed",
    '"0".repeat(64)',
    '"e".repeat(64)',
)


class FrontendGovernanceContractTest(unittest.TestCase):
    maxDiff = None

    def _governance_block(self) -> str:
        text = _INDEX_HTML.read_text(encoding="utf-8")
        start = text.index('<div id="view-governance"')
        end = text.index("</main>", start)
        return text[start:end]

    def test_frozen_testids_present_exactly_once(self) -> None:
        block = self._governance_block()
        for name in _FROZEN_TESTIDS:
            marker = f'data-testid="{name}"'
            self.assertEqual(block.count(marker), 1, name)

    def test_single_polite_live_region(self) -> None:
        block = self._governance_block()
        self.assertEqual(len(re.findall(r'aria-live="polite"', block)), 1)
        self.assertNotIn('aria-live="assertive"', block)

    def test_no_duplicate_ids_or_testids(self) -> None:
        block = self._governance_block()
        ids = re.findall(r'\sid="([^"]+)"', block)
        testids = re.findall(r'data-testid="([^"]+)"', block)
        self.assertEqual(len(ids), len(set(ids)), sorted(ids))
        self.assertEqual(len(testids), len(set(testids)), sorted(testids))
        full = _INDEX_HTML.read_text(encoding="utf-8")
        all_ids = re.findall(r'\sid="([^"]+)"', full)
        self.assertEqual(len(all_ids), len(set(all_ids)), "文档存在重复 id")

    def test_no_external_links_inside_governance(self) -> None:
        block = self._governance_block()
        self.assertNotIn("http://", block)
        self.assertNotIn("https://", block)

    def test_buttons_have_readable_text_or_label(self) -> None:
        block = self._governance_block()
        for match in re.finditer(r"<button\b([^>]*)>(.*?)</button>", block, re.S):
            attrs, inner = match.group(1), match.group(2)
            readable = re.sub(r"<[^>]+>", "", inner).strip()
            has_label = "aria-label=" in attrs
            self.assertTrue(readable or has_label, match.group(0)[:120])

    def test_app_js_forbidden_tokens_are_zero(self) -> None:
        lowered = _APP_JS.read_text(encoding="utf-8").lower()
        for token in _APP_FORBIDDEN:
            self.assertNotIn(token, lowered, token)

    def test_frontend_files_use_lf_and_single_trailing_lf(self) -> None:
        for path in (_APP_JS, _INDEX_HTML, _STYLES_CSS):
            raw = path.read_bytes()
            self.assertNotIn(b"\r\n", raw, path.name)
            self.assertTrue(raw.endswith(b"\n"), path.name)
            self.assertFalse(raw.endswith(b"\n\n"), path.name)

    def test_styles_have_governance_tokens_and_breakpoints(self) -> None:
        css = _STYLES_CSS.read_text(encoding="utf-8")
        self.assertIn("governance-", css)
        self.assertIn("--gold", css)
        for width in ("1180px", "900px", "560px"):
            self.assertIn(width, css)

    def test_node_syntax_check_passes(self) -> None:
        node = shutil.which("node")
        if not node:  # pragma: no cover - 环境缺失
            self.skipTest("node 不可用")
        completed = subprocess.run(
            [node, "--check", str(_APP_JS)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)


# --------------------------------------------------------------------------- #
# 9. R2 前端运行路径（Node.js subprocess）
# --------------------------------------------------------------------------- #
_NODE_HARNESS = r"""
const fs = require("fs");
const vm = require("vm");
const [appPath, scenarioPath] = process.argv.slice(2);
const scenario = JSON.parse(fs.readFileSync(scenarioPath, "utf8"));
const calls = [];
let idSeq = 0;

function makeEl(id) {
  const el = {
    id: id || "",
    dataset: {},
    style: {},
    hidden: false,
    disabled: false,
    checked: false,
    value: "",
    tagName: "DIV",
    _classes: new Set(),
    _children: [],
    _text: "",
    _listeners: {}
  };
  Object.defineProperty(el, "textContent", {
    get: function () { return el._text; },
    set: function (value) {
      el._text = value === null || value === undefined ? "" : String(value);
    }
  });
  Object.defineProperty(el, "firstChild", {
    get: function () { return el._children.length ? el._children[0] : null; }
  });
  el.classList = {
    add: function () { for (const n of arguments) el._classes.add(n); },
    remove: function () { for (const n of arguments) el._classes.delete(n); },
    contains: function (n) { return el._classes.has(n); },
    toggle: function (n, force) {
      const on = force === undefined ? !el._classes.has(n) : Boolean(force);
      if (on) el._classes.add(n); else el._classes.delete(n);
      return on;
    }
  };
  el.appendChild = function (child) { el._children.push(child); return child; };
  el.removeChild = function (child) {
    const index = el._children.indexOf(child);
    if (index >= 0) el._children.splice(index, 1);
    return child;
  };
  el.replaceChildren = function () {
    el._children = Array.prototype.slice.call(arguments);
  };
  el.remove = function () { };
  el.setAttribute = function (key, value) { el.dataset[key] = String(value); };
  el.getAttribute = function (key) { return el.dataset[key]; };
  el.addEventListener = function (type, fn) { el._listeners[type] = fn; };
  el.focus = function () { sandbox.__focused = el; };
  el.click = function () {
    if (String(el.tagName) === "A") {
      if (!sandbox.__downloads) sandbox.__downloads = [];
      sandbox.__downloads.push({
        href: el.href || "",
        download: el.download || ""
      });
    }
    if (el._listeners.click) el._listeners.click({ preventDefault: function () { } });
  };
  el.querySelectorAll = function () { return []; };
  el.querySelector = function () { return null; };
  return el;
}

const elements = new Map();
const kindInputs = [];
const sectionInputs = [];
function getEl(id) {
  if (!elements.has(id)) elements.set(id, makeEl(id));
  return elements.get(id);
}
getEl("governance-confirm-dialog").hidden = true;
(scenario.kinds || []).forEach(function (item) {
  const input = makeEl("kind-" + item.value);
  input.dataset.kind = item.value;
  input.value = item.value;
  input.checked = Boolean(item.checked);
  kindInputs.push(input);
});
(scenario.sections || []).forEach(function (item) {
  const input = makeEl("section-" + item.value);
  input.dataset.section = item.value;
  input.value = item.value;
  input.checked = Boolean(item.checked);
  sectionInputs.push(input);
});

const documentStub = {
  documentElement: { dataset: {} },
  activeElement: null,
  getElementById: getEl,
  createElement: function (tag) {
    const el = makeEl("");
    el.tagName = String(tag).toUpperCase();
    return el;
  },
  querySelectorAll: function (selector) {
    if (String(selector).indexOf("[data-kind]") >= 0) return kindInputs;
    if (String(selector).indexOf("[data-section]") >= 0) return sectionInputs;
    return [];
  },
  querySelector: function () { return null; },
  addEventListener: function () { }
};

function storage() {
  const map = new Map();
  return {
    getItem: function (key) { return map.has(key) ? map.get(key) : null; },
    setItem: function (key, value) { map.set(key, String(value)); },
    removeItem: function (key) { map.delete(key); },
    clear: function () { map.clear(); }
  };
}

function response(spec) {
  return {
    ok: spec.status >= 200 && spec.status < 300,
    status: spec.status,
    json: async function () {
      if (spec.jsonError) throw new Error("body read failed");
      return spec.body;
    },
    blob: async function () {
      if (spec.blobError) throw new Error("blob read failed");
      return { size: 8, type: "application/zip" };
    },
    headers: { get: function () { return null; } }
  };
}

async function fakeFetch(url, options) {
  calls.push({ url: String(url), options: options || {} });
  const routes = scenario.routes || [];
  for (const route of routes) {
    if (String(url).indexOf(route.match) >= 0) {
      if (route.delay) {
        await new Promise(function (resolve) { setTimeout(resolve, route.delay); });
      }
      return response(route);
    }
  }
  return response({
    status: 404,
    body: { error: { code: "not_found", message: "no route" } }
  });
}

const sandbox = {
  console: console,
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  fetch: fakeFetch,
  document: documentStub,
  navigator: { clipboard: { writeText: async function () { } } },
  sessionStorage: storage(),
  localStorage: storage(),
  TextEncoder: TextEncoder,
  JSON: JSON,
  Math: Math,
  Date: Date,
  Promise: Promise,
  Map: Map,
  Set: Set,
  URLSearchParams: URLSearchParams,
  Blob: function (parts, options) {
    this._parts = parts || [];
    this.type = (options && options.type) || "";
    var size = 0;
    for (var i = 0; i < this._parts.length; i += 1) {
      size += String(this._parts[i]).length;
    }
    this.size = size;
  },
  URL: {
    createObjectURL: function (blob) {
      if (scenario.failDownload) throw new Error("download blocked");
      if (!sandbox.__objects) sandbox.__objects = [];
      sandbox.__objects.push(blob);
      return "blob:stub-" + sandbox.__objects.length;
    },
    revokeObjectURL: function () { }
  }
};
sandbox.window = {
  crypto: {
    randomUUID: function () { idSeq += 1; return "uuid-" + idSeq; },
    subtle: null
  },
  confirm: function () { return true; },
  addEventListener: function () { }
};
sandbox.globalThis = sandbox;

const context = vm.createContext(sandbox);
const source = fs.readFileSync(appPath, "utf8");
const tail = "\n;globalThis.__app = (function () {\n" +
  "  var wanted = ['loadGovernanceView', 'runGlobalSearch', " +
  "'requestDiagnosticsExport', 'acceptGovernanceConfirm', " +
  "'closeGovernanceConfirm', 'switchView', 'switchProject', 'logout', " +
  "'handleShortcut'];\n" +
  "  var app = { state: state };\n" +
  "  for (var i = 0; i < wanted.length; i += 1) {\n" +
  "    try { app[wanted[i]] = eval(wanted[i]); }\n" +
  "    catch (e) { app[wanted[i]] = null; }\n" +
  "  }\n" +
  "  return app;\n" +
  "})();";

function deepText(el) {
  let text = el._text || "";
  for (const child of el._children) text += " " + deepText(child);
  return text.replace(/\s+/g, " ").trim();
}

function findButton(root, page) {
  if (!root._children) return null;
  for (const child of root._children) {
    if (String(child.tagName) === "BUTTON"
        && child.dataset && child.dataset.page === page) {
      return child;
    }
    const nested = findButton(child, page);
    if (nested) return nested;
  }
  return null;
}

const out = {
  ok: false,
  calls: calls,
  error: null,
  state: null,
  dom: {},
  flags: {}
};

(async function () {
  try {
    vm.runInContext(source + tail, context, { filename: appPath });
    const app = sandbox.__app;
    out.flags.hasLoad = typeof app.loadGovernanceView === "function";
    out.flags.hasSearch = typeof app.runGlobalSearch === "function";
    out.flags.hasExport = typeof app.requestDiagnosticsExport === "function";
    if (scenario.action === "governance") {
      app.state.projectId = scenario.projectId;
      app.state.token = "token";
      app.state.restrictedTester = Boolean(scenario.restricted);
      app.state.actor = {
        actor_type: scenario.actorType || "developer", name: "T", id: "A"
      };
      const result = await app.loadGovernanceView();
      out.result = result;
      out.state = { governanceState: app.state.governanceState };
      out.dom.summary = deepText(getEl("governance-summary"));
      out.dom.todo = deepText(getEl("todo-center"));
      out.dom.health = deepText(getEl("governance-health"));
      out.dom.audit = deepText(getEl("governance-audit-log"));
      out.dom.risk = deepText(getEl("governance-risk-banner"));
      out.dom.hardBlock = deepText(getEl("governance-hard-block"));
      out.flags.hardBlockHidden = getEl("governance-hard-block").hidden;
      out.flags.healthProject = getEl("governance-health").dataset.projectId || "";
    } else if (scenario.action === "search") {
      app.state.projectId = scenario.projectId;
      app.state.token = "token";
      app.state.restrictedTester = Boolean(scenario.restricted);
      getEl("global-search-query").value = scenario.query;
      const result = await app.runGlobalSearch();
      out.result = result;
      out.dom.results = deepText(getEl("global-search-results"));
      out.dom.summary = deepText(getEl("governance-summary"));
    } else if (scenario.action === "export") {
      app.state.projectId = scenario.projectId;
      app.state.token = "token";
      documentStub.activeElement = getEl("diagnostics-export-button");
      const first = await app.requestDiagnosticsExport();
      out.result = { first: first };
      out.flags.dialogOpen = !getEl("governance-confirm-dialog").hidden;
      out.flags.callsBeforeAccept = calls.length;
      const accepted = await app.acceptGovernanceConfirm();
      out.result.accepted = accepted;
      out.flags.state = app.state.governanceState;
      out.flags.dialogHidden = getEl("governance-confirm-dialog").hidden;
      out.flags.hardBlockHidden = getEl("governance-hard-block").hidden;
      out.dom.hardBlock = deepText(getEl("governance-hard-block"));
      out.dom.summary = deepText(getEl("governance-summary"));
      out.flags.focusReturned =
        sandbox.__focused === getEl("diagnostics-export-button");
    } else if (scenario.action === "escape") {
      app.state.projectId = scenario.projectId;
      app.state.token = "token";
      documentStub.activeElement = getEl("diagnostics-export-button");
      await app.requestDiagnosticsExport();
      out.flags.dialogOpen = !getEl("governance-confirm-dialog").hidden;
      const closed = app.closeGovernanceConfirm();
      out.flags.closed = closed;
      out.flags.dialogHidden = getEl("governance-confirm-dialog").hidden;
      out.flags.focusReturned =
        sandbox.__focused === getEl("diagnostics-export-button");
      out.flags.calls = calls.length;
    } else if (scenario.action === "stale") {
      app.state.projectId = "PRJ-OLD";
      app.state.token = "token";
      app.state.restrictedTester = false;
      const slow = app.loadGovernanceView();
      await new Promise(function (resolve) { setTimeout(resolve, 5); });
      app.switchProject();
      out.flags.seqAfterSwitch = app.state.governanceReqSeq;
      app.state.projectId = "PRJ-NEW";
      const fast = app.loadGovernanceView();
      await Promise.all([slow, fast]);
      out.flags.healthProject =
        getEl("governance-health").dataset.projectId || "";
      out.flags.state = app.state.governanceState;
    } else if (scenario.action === "logout") {
      app.state.projectId = "PRJ-A";
      app.state.token = "token";
      app.state.restrictedTester = false;
      await app.loadGovernanceView();
      const seqBefore = app.state.governanceReqSeq;
      const pending = app.loadGovernanceView();
      app.logout();
      await pending;
      out.flags.seqBefore = seqBefore;
      out.flags.seqAfter = app.state.governanceReqSeq;
      out.flags.healthProject =
        getEl("governance-health").dataset.projectId || "";
      out.flags.token = app.state.token;
    } else if (scenario.action === "empty-export") {
      app.state.projectId = scenario.projectId;
      app.state.token = "token";
      documentStub.activeElement = getEl("diagnostics-export-button");
      const result = await app.requestDiagnosticsExport();
      out.result = result;
      out.flags.dialogOpen = !getEl("governance-confirm-dialog").hidden;
      out.flags.state = app.state.governanceState;
      out.flags.hardBlockHidden = getEl("governance-hard-block").hidden;
      out.dom.summary = deepText(getEl("governance-summary"));
    } else if (scenario.action === "stale-export") {
      app.state.projectId = scenario.projectId || "PRJ-A";
      app.state.token = "token";
      documentStub.activeElement = getEl("diagnostics-export-button");
      await app.requestDiagnosticsExport();
      const pending = app.acceptGovernanceConfirm();
      await new Promise(function (resolve) { setTimeout(resolve, 10); });
      if (scenario.staleMode === "logout") {
        app.logout();
      } else {
        app.state.projectId = "PRJ-NEW";
        app.state.governanceReqSeq += 1;
      }
      const settled = await pending;
      out.result = settled;
      out.flags.state = app.state.governanceState;
      out.flags.calls = calls.length;
      out.dom.summary = deepText(getEl("governance-summary"));
    } else if (scenario.action === "risk-switch") {
      app.state.projectId = "PRJ-OLD";
      app.state.token = "token";
      app.state.restrictedTester = false;
      app.state.view = "governance";
      await app.loadGovernanceView();
      out.dom.riskBefore = deepText(getEl("governance-risk-banner"));
      getEl("project-select").value = "PRJ-NEW";
      app.switchProject();
      await new Promise(function (resolve) {
        setTimeout(resolve, scenario.wait || 80);
      });
      out.dom.risk = deepText(getEl("governance-risk-banner"));
      out.dom.audit = deepText(getEl("governance-audit-log"));
      out.dom.results = deepText(getEl("global-search-results"));
      out.flags.state = app.state.governanceState;
      out.flags.healthProject =
        getEl("governance-health").dataset.projectId || "";
    } else if (scenario.action === "risk-logout") {
      app.state.projectId = "PRJ-A";
      app.state.token = "token";
      app.state.restrictedTester = false;
      await app.loadGovernanceView();
      out.dom.riskBefore = deepText(getEl("governance-risk-banner"));
      app.logout();
      out.dom.risk = deepText(getEl("governance-risk-banner"));
      out.dom.audit = deepText(getEl("governance-audit-log"));
      out.dom.results = deepText(getEl("global-search-results"));
      out.flags.state = app.state.governanceState;
    } else if (scenario.action === "pagination") {
      app.state.projectId = "PRJ-A";
      app.state.token = "token";
      app.state.restrictedTester = false;
      await app.loadGovernanceView();
      out.dom.todo = deepText(getEl("todo-center"));
      out.flags.firstUrl = (calls[0] || {}).url || "";
      out.flags.offset = app.state.governanceTodoOffset;
      const next = findButton(getEl("todo-center"), "next");
      out.flags.hasNext = Boolean(next);
      if (next) next.click();
      await new Promise(function (resolve) {
        setTimeout(resolve, scenario.wait || 80);
      });
      out.flags.callUrls = calls.map(function (call) { return call.url; });
      out.flags.offsetAfter = app.state.governanceTodoOffset;
      out.dom.todoAfter = deepText(getEl("todo-center"));
    }
    out.flags.downloads = sandbox.__downloads || [];
    out.flags.objectTexts = (sandbox.__objects || []).map(function (blob) {
      return blob && blob._parts ? blob._parts.join("") : "";
    });
    out.ok = true;
  } catch (error) {
    out.error = String((error && error.stack) || error);
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


class FrontendGovernanceRuntimeTest(unittest.TestCase):
    maxDiff = None

    _ALL_SECTION_INPUTS = [
        {"value": name, "checked": True}
        for name in ("health", "tasks", "events", "audit", "watchdog", "budgets")
    ]

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s7-fe-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.node = shutil.which("node")
        if not self.node:  # pragma: no cover - 环境缺失
            self.skipTest("node 不可用")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, scenario: dict) -> dict:
        scenario_path = self.root / "scenario.json"
        scenario_path.write_text(
            json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
        harness = self.root / "harness.js"
        harness.write_text(_NODE_HARNESS, encoding="utf-8")
        completed = subprocess.run(
            [self.node, str(harness), str(_APP_JS), str(scenario_path)],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=120, cwd=str(_WEB_DIR))
        payload = (completed.stdout or "").strip()
        self.assertTrue(payload, completed.stderr)
        data = json.loads(payload)
        self.assertIsNone(data.get("error"), data.get("error"))
        self.assertTrue(data.get("ok"), data)
        return data

    @staticmethod
    def _todo_payload(project_id: str, *, restricted: bool = False) -> dict:
        if restricted:
            return {
                "project_id": project_id, "restricted_scope": True,
                "items": [], "counts": {"bug_retest": 0}, "total": 0,
                "limit": 50, "offset": 0, "timeout_auto_approve": False,
            }
        return {
            "project_id": project_id, "restricted_scope": False,
            "items": [
                {
                    "kind": "acceptance", "object_id": "TSK-ACC",
                    "title": "提交验收任务", "task_id": "TSK-ACC",
                    "status": "waiting", "deadline": None, "is_overdue": False,
                    "timeout_auto_approve": False,
                },
                {
                    "kind": "merge_approval", "object_id": "TSK-M3",
                    "title": "M3 合并审批", "task_id": "TSK-M3",
                    "status": "waiting", "deadline": _recent_ts(),
                    "is_overdue": True, "timeout_auto_approve": False,
                },
            ],
            "counts": {
                "acceptance": 1, "merge_approval": 1, "release_approval": 0,
                "bug_retest": 0, "anomaly": 0,
            },
            "total": 2, "limit": 50, "offset": 0, "timeout_auto_approve": False,
        }

    @staticmethod
    def _health_payload(project_id: str, *, restricted: bool = False) -> dict:
        if restricted:
            return {
                "project_id": project_id, "restricted_scope": True,
                "authority": {
                    "supreme_only": True, "regent_mode_supported": False,
                    "current_actor": {
                        "actor_id": "AGT-TEST", "actor_type": "tester",
                        "project_role": "tester",
                    },
                },
                "risk_banners": [],
            }
        return {
            "project_id": project_id, "restricted_scope": False,
            "authority": {
                "supreme_only": True, "regent_mode_supported": False,
                "current_actor": {
                    "actor_id": "AGT-DEV", "actor_type": "developer",
                    "project_role": "developer",
                },
            },
            "service_health": {
                "status": "ok", "database": "ok", "service": "ok",
                "schema_version": "023", "migrations": 23,
            },
            "policy": {
                "configured": True, "version": 3, "status": "active",
                "max_merge_risk": "M1", "max_release_risk": "R1",
                "escalation_timeout_seconds": 60, "updated_at": _TS,
            },
            "queue_health": {
                "worker_pool_queue": {"total": 1, "by_status": {"queued": 1}},
                "unowned_claim_queue": {"total": 0, "by_status": {}},
                "event_deliveries": {"total": 0, "by_status": {}},
            },
            "node_health": {
                "workers": {"total": 1, "by_status": {"online": 1}},
                "node_lifecycle_states": {
                    "total": 1, "by_status": {"draining": 1}},
                "online": 0, "draining": 1, "offline": 0, "abnormal": 0,
            },
            "backup_status": {
                "status": "unverified", "evidence_tag": "[待验证]",
                "plain_warning": "无备份元数据表，备份状态未验证",
            },
            "watchdog": {
                "total": 0, "open_count": 0, "by_status": {}, "findings": [],
            },
            "authorization_blocks": {
                "count": 0, "by_action": {}, "items": [],
            },
            "recent_audit": [],
            "recent_audit_total": 0,
            "risk_banners": [{
                "code": "backup_unverified", "tone": "warning",
                "plain_warning": "无备份元数据表，备份状态未验证",
            }],
            "limit": 50, "offset": 0,
        }

    def test_load_governance_normal(self) -> None:
        data = self._run({
            "action": "governance", "projectId": "PRJ-A",
            "routes": [
                {"match": "/PRJ-A/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-A")},
                {"match": "/PRJ-A/governance/health", "status": 200,
                 "body": self._health_payload("PRJ-A")},
            ],
        })
        self.assertTrue(data["flags"]["hardBlockHidden"])
        self.assertEqual(data["state"]["governanceState"], "ok")
        self.assertIn("提交验收任务", data["dom"]["todo"])
        self.assertIn("等待中（超时不自动批准）", data["dom"]["todo"])
        health = data["dom"]["health"]
        self.assertIn("AGT-DEV", health)
        self.assertIn("最高管理员", health)
        self.assertIn("策略版本", health)
        self.assertIn("023", health)
        self.assertIn("[待验证]", health)
        self.assertIn("Watchdog", health)
        self.assertIn("越权阻断", health)
        self.assertIn("已加载", data["dom"]["summary"])
        self.assertEqual(data["flags"]["healthProject"], "PRJ-A")

    def test_load_governance_partial_degradation(self) -> None:
        data = self._run({
            "action": "governance", "projectId": "PRJ-A",
            "routes": [
                {"match": "/PRJ-A/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-A")},
                {"match": "/PRJ-A/governance/health", "status": 500,
                 "body": {"error": {"code": "internal_error",
                                    "message": "boom"}}},
            ],
        })
        self.assertEqual(data["state"]["governanceState"], "partial")
        self.assertIn("提交验收任务", data["dom"]["todo"])
        self.assertIn("部分可用", data["dom"]["summary"])
        self.assertIn("降级", data["dom"]["health"])

    def test_load_governance_restricted_tester(self) -> None:
        data = self._run({
            "action": "governance", "projectId": "PRJ-A", "restricted": True,
            "routes": [
                {"match": "/PRJ-A/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-A", restricted=True)},
                {"match": "/PRJ-A/governance/health", "status": 200,
                 "body": self._health_payload("PRJ-A", restricted=True)},
            ],
        })
        health = data["dom"]["health"]
        self.assertIn("受限", health)
        self.assertNotIn("策略版本", health)
        self.assertNotIn("queue_health", health)

    def test_run_global_search_encodes_query(self) -> None:
        data = self._run({
            "action": "search", "projectId": "PRJ-A", "query": "%",
            "kinds": [
                {"value": "task", "checked": True},
                {"value": "bug", "checked": False},
            ],
            "routes": [{
                "match": "/PRJ-A/search", "status": 200,
                "body": {
                    "project_id": "PRJ-A", "query": "%", "restricted_scope": False,
                    "items": [{
                        "kind": "task", "object_id": "TSK-PCT",
                        "title": "进度 100% 完成", "snippet": "含 % 的目标",
                        "status": "accepted", "updated_at": _TS,
                    }],
                    "total": 1, "limit": 20,
                },
            }],
        })
        self.assertEqual(data["result"]["status"], "ok")
        self.assertIn("进度 100% 完成", data["dom"]["results"])
        url = data["calls"][0]["url"]
        self.assertIn("q=%25", url)
        self.assertIn("kinds=task", url)

    def test_run_global_search_restricted_forces_bug(self) -> None:
        data = self._run({
            "action": "search", "projectId": "PRJ-A", "query": "alpha",
            "restricted": True,
            "kinds": [
                {"value": "task", "checked": True},
                {"value": "bug", "checked": True},
            ],
            "routes": [{
                "match": "/PRJ-A/search", "status": 200,
                "body": {
                    "project_id": "PRJ-A", "query": "alpha",
                    "restricted_scope": True,
                    "items": [], "total": 0, "limit": 20,
                },
            }],
        })
        url = data["calls"][0]["url"]
        self.assertIn("kinds=bug", url)
        self.assertNotIn("kinds=task", url)
        self.assertEqual(data["result"]["effective_kinds"], ["bug"])

    def test_request_export_requires_confirmation(self) -> None:
        data = self._run({
            "action": "export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 200,
                "body": {"export_id": "EXP-1", "project_id": "PRJ-A"},
            }],
        })
        self.assertTrue(data["flags"]["dialogOpen"])
        self.assertEqual(data["flags"]["callsBeforeAccept"], 0)
        self.assertEqual(data["result"]["first"], "confirm_required")
        self.assertEqual(data["result"]["accepted"]["status"], "ok")
        self.assertTrue(data["flags"]["dialogHidden"])
        self.assertTrue(data["flags"]["hardBlockHidden"])
        self.assertEqual(len(data["calls"]), 1)
        self.assertIn("/diagnostics/export", data["calls"][0]["url"])
        self.assertIn("format=json", data["calls"][0]["url"])

    def test_request_export_403_shows_hard_block(self) -> None:
        data = self._run({
            "action": "export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 403,
                "body": {"error": {
                    "code": "diagnostics_export_forbidden",
                    "message": "diagnostics export is forbidden"}},
            }],
        })
        self.assertEqual(data["result"]["accepted"]["status"], "forbidden")
        self.assertFalse(data["flags"]["hardBlockHidden"])
        self.assertIn("diagnostics_export_forbidden", data["dom"]["hardBlock"])
        self.assertIn("无权限", data["dom"]["summary"])

    def test_request_export_422_empty_is_explained(self) -> None:
        data = self._run({
            "action": "export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 422,
                "body": {"error": {
                    "code": "diagnostics_export_empty",
                    "message": "diagnostics export is empty"}},
            }],
        })
        self.assertEqual(data["result"]["accepted"]["status"], "empty")
        self.assertIn("没有可导出", data["dom"]["summary"])
        self.assertTrue(data["flags"]["hardBlockHidden"])

    def test_confirm_dialog_escape_returns_focus(self) -> None:
        data = self._run({
            "action": "escape", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [],
        })
        self.assertTrue(data["flags"]["dialogOpen"])
        self.assertTrue(data["flags"]["closed"])
        self.assertTrue(data["flags"]["dialogHidden"])
        self.assertTrue(data["flags"]["focusReturned"])
        self.assertEqual(data["flags"]["calls"], 0)

    def test_switch_project_drops_stale_governance_response(self) -> None:
        data = self._run({
            "action": "stale",
            "routes": [
                {"match": "/PRJ-OLD/governance/health", "status": 200,
                 "body": self._health_payload("PRJ-OLD"), "delay": 60},
                {"match": "/PRJ-OLD/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-OLD"), "delay": 60},
                {"match": "/PRJ-NEW/governance/health", "status": 200,
                 "body": self._health_payload("PRJ-NEW")},
                {"match": "/PRJ-NEW/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-NEW")},
                {"match": "/api/v1/projects", "status": 200,
                 "body": {"projects": []}},
                {"match": "/api/v1/tasks", "status": 200,
                 "body": {"tasks": []}},
            ],
        })
        self.assertEqual(data["flags"]["healthProject"], "PRJ-NEW")
        self.assertEqual(data["flags"]["state"], "ok")

    def test_logout_drops_governance_response(self) -> None:
        data = self._run({
            "action": "logout",
            "routes": [
                {"match": "/PRJ-A/governance/health", "status": 200,
                 "body": self._health_payload("PRJ-A")},
                {"match": "/PRJ-A/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-A")},
            ],
        })
        self.assertGreater(data["flags"]["seqAfter"], data["flags"]["seqBefore"])
        self.assertEqual(data["flags"]["healthProject"], "")
        self.assertEqual(data["flags"]["token"], "")

    def test_default_json_export_downloads_export_body(self) -> None:
        data = self._run({
            "action": "export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 200,
                "body": {"export_id": "EXP-9", "project_id": "PRJ-A"},
            }],
        })
        self.assertEqual(data["result"]["accepted"]["status"], "ok")
        self.assertIn("format=json", data["calls"][0]["url"])
        downloads = data["flags"]["downloads"]
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0]["download"], "diagnostics-EXP-9.json")
        self.assertTrue(downloads[0]["href"])
        self.assertIn("EXP-9", data["flags"]["objectTexts"][0])
        self.assertIn("诊断导出已完成", data["dom"]["summary"])

    def test_json_export_body_read_failure_is_not_success(self) -> None:
        data = self._run({
            "action": "export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 200,
                "jsonError": True, "body": {},
            }],
        })
        self.assertEqual(data["result"]["accepted"]["status"], "retryable")
        self.assertEqual(data["flags"]["downloads"], [])
        self.assertNotIn("诊断导出已完成", data["dom"]["summary"])
        self.assertEqual(data["flags"]["state"], "retryable")
        self.assertNotEqual(data["flags"]["state"], "ok")

    def test_export_download_trigger_failure_is_not_success(self) -> None:
        data = self._run({
            "action": "export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "failDownload": True,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 200,
                "body": {"export_id": "EXP-FAIL", "project_id": "PRJ-A"},
            }],
        })
        self.assertEqual(data["result"]["accepted"]["status"], "retryable")
        self.assertEqual(data["flags"]["downloads"], [])
        self.assertNotIn("诊断导出已完成", data["dom"]["summary"])

    def test_empty_section_selection_sends_zero_requests(self) -> None:
        data = self._run({
            "action": "empty-export", "projectId": "PRJ-A",
            "sections": [
                {"value": "health", "checked": False},
                {"value": "tasks", "checked": False},
                {"value": "events", "checked": False},
                {"value": "audit", "checked": False},
                {"value": "watchdog", "checked": False},
                {"value": "budgets", "checked": False},
            ],
            "routes": [],
        })
        self.assertEqual(data["result"], "empty")
        self.assertEqual(len(data["calls"]), 0)
        self.assertFalse(data["flags"]["dialogOpen"])
        self.assertEqual(data["flags"]["state"], "empty")
        self.assertIn("请至少选择一个导出范围", data["dom"]["summary"])
        self.assertIn("没有可导出的数据", data["dom"]["summary"])

    def test_switch_project_clears_stale_risk_banner_on_health_failure(self) -> None:
        old_health = self._health_payload("PRJ-OLD")
        old_health["risk_banners"] = [{
            "code": "old_project_risk", "tone": "warning",
            "plain_warning": "旧项目风险：待批 R3 发布审批",
        }]
        new_health = self._health_payload("PRJ-NEW")
        data = self._run({
            "action": "risk-switch",
            "routes": [
                {"match": "/PRJ-OLD/governance/health", "status": 200,
                 "body": old_health},
                {"match": "/PRJ-OLD/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-OLD")},
                {"match": "/PRJ-NEW/governance/health", "status": 500,
                 "body": {"error": {"code": "internal_error",
                                    "message": "boom"}}},
                {"match": "/PRJ-NEW/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-NEW")},
                {"match": "/api/v1/projects", "status": 200,
                 "body": {"projects": []}},
                {"match": "/api/v1/tasks", "status": 200,
                 "body": {"tasks": []}},
            ],
        })
        self.assertIn("old_project_risk", data["dom"]["riskBefore"])
        self.assertIn("旧项目风险", data["dom"]["riskBefore"])
        self.assertNotIn("old_project_risk", data["dom"]["risk"])
        self.assertNotIn("旧项目风险", data["dom"]["risk"])
        self.assertIn("降级", data["dom"]["risk"])
        self.assertNotIn("旧项目", data["dom"]["audit"])
        self.assertNotIn("旧项目", data["dom"]["results"])

    def test_logout_clears_stale_risk_banner(self) -> None:
        health = self._health_payload("PRJ-A")
        health["risk_banners"] = [{
            "code": "pending_release_approval", "tone": "warning",
            "plain_warning": "旧项目风险：存在待批 R3 发布审批",
        }]
        data = self._run({
            "action": "risk-logout",
            "routes": [
                {"match": "/PRJ-A/governance/health", "status": 200,
                 "body": health},
                {"match": "/PRJ-A/todo-center", "status": 200,
                 "body": self._todo_payload("PRJ-A")},
            ],
        })
        self.assertIn("pending_release_approval", data["dom"]["riskBefore"])
        self.assertEqual(data["dom"]["risk"], "")
        self.assertNotIn("旧项目风险", data["dom"]["risk"])

    def test_todo_pagination_uses_counts_and_offset(self) -> None:
        def page(items_ids, offset):
            return {
                "project_id": "PRJ-A", "restricted_scope": False,
                "items": [{
                    "kind": "acceptance", "object_id": tid,
                    "title": f"分页任务-{tid}", "task_id": tid,
                    "status": "waiting", "deadline": None,
                    "is_overdue": False, "timeout_auto_approve": False,
                } for tid in items_ids],
                "counts": {
                    "acceptance": 5, "merge_approval": 0,
                    "release_approval": 0, "bug_retest": 0, "anomaly": 0,
                },
                "total": 5, "limit": 50, "offset": offset,
                "timeout_auto_approve": False,
            }
        data = self._run({
            "action": "pagination",
            "routes": [
                {"match": "/PRJ-A/todo-center?limit=50&offset=2",
                 "status": 200, "body": page(["TSK-3", "TSK-4"], 2)},
                {"match": "/PRJ-A/todo-center", "status": 200,
                 "body": page(["TSK-1", "TSK-2"], 0)},
                {"match": "/PRJ-A/governance/health", "status": 200,
                 "body": self._health_payload("PRJ-A")},
            ],
        })
        self.assertIn("验收（5）", data["dom"]["todo"])
        self.assertIn("共 5 条", data["dom"]["todo"])
        self.assertIn("limit=50", data["flags"]["firstUrl"])
        self.assertIn("offset=0", data["flags"]["firstUrl"])
        self.assertTrue(data["flags"]["hasNext"])
        self.assertEqual(data["flags"]["offsetAfter"], 2)
        self.assertTrue(
            any("offset=2" in url for url in data["flags"]["callUrls"]),
            data["flags"]["callUrls"])
        self.assertIn("TSK-4", data["dom"]["todoAfter"])

    def test_stale_export_discards_completion_after_project_switch(self) -> None:
        data = self._run({
            "action": "stale-export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 200,
                "body": {"export_id": "EXP-OLD", "project_id": "PRJ-A"},
                "delay": 60,
            }],
        })
        self.assertEqual(data["result"]["status"], "stale")
        self.assertEqual(data["flags"]["downloads"], [])
        self.assertNotIn("诊断导出已完成", data["dom"]["summary"])

    def test_stale_export_discards_completion_after_logout(self) -> None:
        data = self._run({
            "action": "stale-export", "projectId": "PRJ-A",
            "sections": self._ALL_SECTION_INPUTS,
            "staleMode": "logout",
            "routes": [{
                "match": "/PRJ-A/diagnostics/export", "status": 200,
                "body": {"export_id": "EXP-OLD", "project_id": "PRJ-A"},
                "delay": 60,
            }],
        })
        self.assertEqual(data["result"]["status"], "stale")
        self.assertEqual(data["flags"]["downloads"], [])
        self.assertNotIn("诊断导出已完成", data["dom"]["summary"])


if __name__ == "__main__":
    unittest.main()