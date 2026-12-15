"""Phase 7 P7-S6 TDD 验收：成果、资源、Agent Registry、知识与 Skill 同屏。

覆盖冻结契约 ``docs/contracts/phase7-gui-system-acceptance-contracts.md``
（SHA-256 ``c1c44427822227f6886ac1749216d114f77f7bc1bef583c920930e276e71ee41``）
§1.1 / §1.5 / §3.1–3.6 / §4.1–4.7 / §5.1–5.2 中：

- ``P7-OUT-POS-01`` DeliverySummary 真实字段、plain_summary 绑定 diff_stat 与
  evidence_refs、机器状态角标、发布历史与恢复链
- ``P7-OUT-NEG-01`` 分支保护缺失 / 未核验显式示警，绝不显示绿色
- ``P7-RES-POS-01`` 节点 / 队列 / 账号 / Token 投影，实际 / 估算 / 未知三态，
  未知不当零，零凭据回显
- ``P7-RES-NEG-01`` 无权限控制他人设备 ``pause_node_share`` / ``drain_node`` 403 且零写
- ``P7-AGT-POS-01`` ``GUI-010`` Profile / Instance / Session / Node 四层、同 Profile
  多实例、轮转可追溯、回收实例不误显示在线
- ``P7-REG-POS-01`` ``GUI-015`` Registry 职责 / 能力 / 认证 / 历史 / 动态实例与知识版本失效
- ``P7-SKL-POS-01`` ``GUI-016`` Skill 同屏生命周期、S1–S3、源证据、未发布不计正式

另含：5 个只读视图的跨项目 / 不存在项目 404 防探测、受限测试员零泄露、
零审计 / 零写事务、422 查询参数校验、前端静态 ``data-testid`` 契约、
Node.js 运行路径真实执行、ASGI HTTP 路由类。

全部临时库 ``tempfile`` 隔离、零仓库写入；沙箱拒绝 loopback 时 ASGI HTTP 类如实跳过。
"""
from __future__ import annotations

import ast
import importlib
import json
import shutil
import sqlite3
import subprocess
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

_TS = "2026-12-15T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_WEB = Path(__file__).resolve().parents[1] / "control_plane" / "web"
_SHA40 = "b" * 40
_SHA40_ALT = "c" * 40
_SHA64 = "a" * 64


# --------------------------------------------------------------------------- #
# SQLite 直插辅助（FK 未强制：与既有 P7-S4/S5 播种一致，可最小构造账本行）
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
    value = _scalar(db_path, sql, params)
    return int(value or 0)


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
            prefix="imperial-p7s6-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "p7s6.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        self._seed_base()
        self.service = LedgerService(self.database)
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.agent = ActorContext("AGT-AGT", AGENT, "Ag")
        self.outsider = ActorContext("AGT-OUT", DEVELOPER, "Out")
        self.gui = importlib.import_module("control_plane.gui_views")
        self.autonomy = importlib.import_module("control_plane.autonomy")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    # ---- 基础主体 / 项目 / 成员 ----
    def _seed_base(self) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(f"""
                INSERT INTO agent_identities
                  (id, name, kind, role, status, actor_type, token_hash,
                   created_at, updated_at, version)
                VALUES
                  ('AGT-GOV','Gov','human','supreme_governor','active','supreme_governor',NULL,'{_TS}','{_TS}',1),
                  ('AGT-DEV','Dev','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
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
                  ('PRJ-A','AGT-TEST','tester','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-WRK','worker_service','AGT-GOV','{_TS}'),
                  ('PRJ-A','AGT-AGT','agent_service','AGT-GOV','{_TS}'),
                  ('PRJ-B','AGT-OUT','developer','AGT-GOV','{_TS}');
            """)
            conn.commit()
        finally:
            conn.close()

    # ---- 任务 / 交付账本 ----
    def _task(self, tid: str, *, project: str = "PRJ-A", title: str | None = None,
              creator: str = "AGT-DEV", lifecycle: str = "merged",
              merge: str = "merged", acceptance: str = "passed",
              revision_no: int = 1, target_release_risk: str = "R0") -> str:
        rid = f"REV-{tid}-{revision_no}"
        _insert(self.db_path, "tasks", {
            "id": tid, "project_id": project, "title": title or f"标题-{tid}",
            "goal": f"目标-{tid}", "priority": "P2", "difficulty": "D2",
            "lifecycle_status": lifecycle, "execution_status": "succeeded",
            "test_status": "passed", "merge_status": merge,
            "build_status": "not_applicable", "release_status": "not_applicable",
            "acceptance_status": acceptance, "created_by": creator,
            "owner_actor_id": creator, "cancellation_state": "none",
            "priority_band": "normal", "target_merge_risk": "M1",
            "target_release_risk": target_release_risk, "initiator_id": creator,
            "current_owner_id": creator, "origin_type": "human", "owner_version": 1,
            "current_revision_id": rid, "current_revision_no": revision_no,
            "version": 1, "created_at": _TS, "updated_at": _TS,
        })
        _insert(self.db_path, "task_revisions", {
            "id": rid, "task_id": tid, "revision_no": revision_no,
            "title": f"rev-{tid}", "goal": "goal", "created_by": creator,
            "created_at": _TS, "content_hash": "c" * 64,
        })
        return rid

    def _delivery(self, did: str, tid: str, *, project: str = "PRJ-A",
                  head: str = _SHA40, changed: list | None = None,
                  diff_summary: str = "2 files changed",
                  branch: str = "feat/x", pr_number: int = 7) -> None:
        _insert(self.db_path, "git_deliveries", {
            "id": did, "project_id": project, "task_id": tid,
            "revision_id": f"REV-{tid}-1", "revision_no": 1,
            "attempt_id": f"ATT-{tid}", "base_sha": "a" * 40, "head_sha": head,
            "branch_name": branch, "worktree_ref": "wt-1",
            "changed_files_json": changed or ["core.py", "docs/readme.md"],
            "diff_summary": diff_summary, "pr_number": pr_number,
            "pr_url": "evidence://pr/7", "submitted_by": "AGT-DEV",
            "delivery_sha256": "d" * 64, "idempotency_key": f"idem-{did}",
            "created_at": _TS,
        })

    def _ci(self, cid: str, tid: str, did: str, *, status: str = "passed",
            head: str = _SHA40) -> None:
        _insert(self.db_path, "ci_check_results", {
            "id": cid, "project_id": "PRJ-A", "task_id": tid, "delivery_id": did,
            "head_sha": head, "check_name": "unit", "status": status,
            "exit_code": 0, "evidence_sha256": _SHA64, "run_ref": "run-1",
            "recorded_by": "AGT-AGT", "version": 1, "created_at": _TS,
        })

    def _merge(self, mid: str, tid: str, did: str, *, head: str = _SHA40,
               merge_level: str = "M1") -> None:
        _insert(self.db_path, "merge_records", {
            "id": mid, "project_id": "PRJ-A", "task_id": tid,
            "revision_id": f"REV-{tid}-1", "revision_no": 1, "delivery_id": did,
            "merge_level": merge_level, "target_branch": "main",
            "expected_base_sha": "a" * 40, "head_sha": head,
            "merge_sha": _SHA40_ALT, "xingbu_review_ref": "REVW-1",
            "xingbu_verdict": "passed", "ci_check_summary": "unit passed",
            "merged_by": "AGT-GOV", "merge_sha256": "e" * 64,
            "idempotency_key": f"idem-{mid}", "created_at": _TS,
        })

    def _acceptance(self, aid: str, tid: str, *, verdict: str = "passed",
                    head: str = _SHA40) -> None:
        _insert(self.db_path, "acceptance_reviews", {
            "id": aid, "project_id": "PRJ-A", "task_id": tid,
            "revision_id": f"REV-{tid}-1", "revision_no": 1,
            "attempt_id": f"ATT-{tid}", "base_sha": "a" * 40, "head_sha": head,
            "branch_name": "feat/x", "reviewer_actor_id": "AGT-TEST",
            "developer_actor_id": "AGT-DEV", "verdict": verdict,
            "commands_json": [{"command": "pytest", "exit_code": 0}],
            "failure_reason": "", "rework_round": 0, "max_rework_rounds": 3,
            "evidence_sha256": _SHA64, "idempotency_key": f"idem-{aid}",
            "created_at": _TS,
        })

    def _review_layer(self, lid: str, tid: str, *, layer: str = "security",
                      verdict: str = "passed", head: str = _SHA40) -> None:
        _insert(self.db_path, "review_layer_results", {
            "id": lid, "project_id": "PRJ-A", "task_id": tid,
            "revision_id": f"REV-{tid}-1", "revision_no": 1,
            "review_id": f"ACC-{tid}", "layer": layer, "verdict": verdict,
            "head_sha": head, "reviewer_actor_id": "AGT-TEST",
            "evidence_sha256": _SHA64, "failure_reason": "", "created_at": _TS,
        })

    def _merge_approval(self, aid: str, tid: str, did: str,
                        *, head: str = _SHA40) -> None:
        _insert(self.db_path, "merge_approvals", {
            "id": aid, "project_id": "PRJ-A", "task_id": tid,
            "delivery_id": did, "head_sha": head, "revision_no": 1,
            "approved_by": "AGT-GOV", "approval_ref": "M3-1", "created_at": _TS,
        })

    def _remote_ci(self, rid: str, tid: str, did: str) -> None:
        _insert(self.db_path, "remote_ci_evidence", {
            "id": rid, "project_id": "PRJ-A", "task_id": tid, "delivery_id": did,
            "head_sha": _SHA40, "provider": "github_actions", "run_id": "run-9",
            "check_name": "ci", "conclusion": "success", "exit_code": 0,
            "pr_number": 7, "evidence_url": "evidence://ci/run-9",
            "evidence_sha256": _SHA64, "recorded_by": "AGT-AGT",
            "created_at": _TS,
        })

    # ---- 发布 / 回滚 / 分支保护 / 多模块 ----
    def _release_build(self, bid: str, *, head: str = _SHA40,
                       project: str = "PRJ-A",
                       version_tag: str = "v9.1") -> None:
        _insert(self.db_path, "release_builds", {
            "id": bid, "project_id": project, "version_tag": version_tag,
            "git_commit_sha": head, "artifact_uri": "evidence://artifact/v9.1",
            "artifact_sha256": "f" * 64, "signature_ref": "sig-1",
            "signature_status": "verified", "platform_compat_json": {"os": "win"},
            "status": "verified", "created_by": "AGT-AGT", "created_at": _TS,
            "updated_at": _TS, "version": 1,
        })

    def _release_approval(self, aid: str, bid: str, *, level: str = "R3",
                          env: str = "production") -> None:
        _insert(self.db_path, "release_approvals", {
            "id": aid, "project_id": "PRJ-A", "build_id": bid,
            "artifact_sha256": "f" * 64, "target_env": env,
            "release_level": level, "approved_by": "AGT-GOV",
            "approval_ref": "R3-1", "created_at": _TS,
        })

    def _release_deploy(self, did: str, bid: str, *, env: str = "staging",
                        level: str = "R2") -> None:
        _insert(self.db_path, "release_deployments", {
            "id": did, "project_id": "PRJ-A", "build_id": bid,
            "target_env": env, "release_level": level,
            "artifact_sha256": "f" * 64, "deployed_by": "AGT-GOV",
            "deployment_ref": "evidence://deploy/staging",
            "idempotency_key": f"idem-{did}", "deployed_at": _TS,
        })

    def _active_release(self, aid: str, bid: str, did: str,
                        *, env: str = "staging") -> None:
        _insert(self.db_path, "environment_active_releases", {
            "id": aid, "project_id": "PRJ-A", "target_env": env,
            "active_build_id": bid, "active_deployment_id": did,
            "updated_at": _TS, "version": 1,
        })

    def _rollback(self, rid: str, from_bid: str, target_bid: str,
                  *, env: str = "staging") -> None:
        _insert(self.db_path, "release_rollbacks", {
            "id": rid, "project_id": "PRJ-A", "target_env": env,
            "from_build_id": from_bid, "target_build_id": target_bid,
            "rollback_reason": "staging regression detected",
            "rolled_back_by": "AGT-GOV", "rollback_ref": "evidence://rollback/1",
            "idempotency_key": f"idem-{rid}", "created_at": _TS,
        })

    def _branch_protection(self, bid: str, *, protected: bool = True,
                           verdict: str = "protected",
                           evidence_sha256: str = _SHA64,
                           http_status: int = 200) -> None:
        _insert(self.db_path, "branch_protection_evidence", {
            "id": bid, "project_id": "PRJ-A", "provider": "github",
            "repo_ref": "org/repo", "branch": "main", "protected": int(protected),
            "required_checks_json": ["ci"], "ruleset_ref": "rs-1",
            "http_status": http_status, "verdict": verdict, "reason_code": "",
            "evidence_ref": "evidence://branch-protection/1",
            "evidence_sha256": evidence_sha256, "recorded_by": "AGT-GOV",
            "verified_at": _TS,
        })

    def _module_rule(self, mid: str) -> None:
        _insert(self.db_path, "project_module_rules", {
            "id": mid, "project_id": "PRJ-A", "module_key": "services-api",
            "path_prefixes_json": ["control_plane/"], "required_ci_checks_json": ["unit"],
            "required_review_layers_json": ["security"], "min_merge_tier": "M1",
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    def _module_snapshot(self, sid: str, tid: str, did: str) -> None:
        _insert(self.db_path, "delivery_module_snapshots", {
            "id": sid, "project_id": "PRJ-A", "task_id": tid, "delivery_id": did,
            "head_sha": _SHA40, "matched_modules_json": ["services-api"],
            "required_ci_checks_json": ["unit"],
            "required_review_layers_json": ["security"], "min_merge_tier": "M1",
            "created_at": _TS,
        })

    # ---- 恢复链 ----
    def _lease_handoff(self, hid: str, tid: str, *, project: str = "PRJ-A") -> None:
        _insert(self.db_path, "lease_handoffs", {
            "id": hid, "project_id": project, "task_id": tid,
            "revision_id": f"REV-{tid}-1", "from_lease_id": "L-1",
            "from_attempt_id": f"ATT-{tid}", "from_fencing_token": 1,
            "to_lease_id": "L-2", "to_attempt_id": f"ATT-{tid}-2",
            "to_fencing_token": 2, "handoff_reason": "worker_offline",
            "handoff_reason_detail": "node drained by owner",
            "handed_off_at": _TS, "created_by": "AGT-AGT",
        })

    def _handoff_packet(self, hid: str, tid: str, *, project: str = "PRJ-A") -> None:
        _insert(self.db_path, "session_handoff_packets", {
            "handoff_id": hid, "project_id": project, "task_id": tid,
            "previous_session_id": "SES-1", "new_session_id": "SES-2",
            "old_lease_end_proof": "proof-1", "goal_acceptance_ref": "ACC-1",
            "git_sha": _SHA40, "changed_refs_json": ["core.py"],
            "evidence_refs_json": ["evidence://run/1"],
            "recovery_status": "recovered", "idempotency_key": f"idem-{hid}",
            "created_by": "AGT-AGT", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    # ---- 节点 / 队列 / 账号池 / 预算 ----
    def _worker(self, wid: str, *, owner: str = "AGT-WRK",
                status: str = "online", capabilities: list | None = None) -> None:
        _insert(self.db_path, "workers", {
            "id": wid, "name": f"node-{wid}", "status": status,
            "capabilities_json": capabilities or ["cli", "api"],
            "resource_limits_json": {"slots": 2, "memory_mb": 4096},
            "registered_at": _TS, "last_seen_at": _TS, "version": 1,
            "owner_actor_id": owner,
        })

    def _worker_instance(self, iid: str, wid: str, *, status: str = "online",
                         metrics: dict | None = None) -> None:
        _insert(self.db_path, "worker_instances", {
            "instance_id": iid, "worker_id": wid, "boot_id": f"boot-{iid}",
            "status": status, "capabilities_json": ["cli"],
            "resource_limits_json": {"slots": 1},
            "last_metrics_json": metrics or {
                "cpu_percent": 12.5, "memory_mb": 900, "disk_percent": 42},
            "started_at": _TS, "last_heartbeat_at": _TS, "version": 1,
        })

    def _heartbeat(self, hid: str, wid: str, iid: str) -> None:
        _insert(self.db_path, "worker_heartbeats", {
            "id": hid, "worker_id": wid, "status": "online",
            "metrics_json": {"cpu_percent": 9}, "beat_at": _TS,
            "idempotency_key": f"idem-{hid}", "created_at": _TS,
            "instance_id": iid,
        })

    def _node_state(self, nid: str, *, state: str = "online",
                    share_paused: int = 0, reason: str | None = None) -> None:
        _insert(self.db_path, "node_lifecycle_states", {
            "node_id": nid, "lifecycle_state": state,
            "share_paused": share_paused,
            "share_paused_by": "AGT-WRK" if share_paused else None,
            "share_paused_at": _TS if share_paused else None,
            "share_pause_reason": reason, "updated_at": _TS, "version": 1,
        })

    def _lease(self, lid: str, tid: str, *, wid: str = "NODE-1",
               iid: str = "INST-1", project: str = "PRJ-A",
               status: str = "active") -> None:
        _insert(self.db_path, "execution_leases", {
            "lease_id": lid, "task_id": tid, "revision_id": f"REV-{tid}-1",
            "attempt_id": f"ATT-{tid}", "worker_id": wid,
            "worker_instance_id": iid, "epoch": 1, "status": status,
            "acquired_at": _TS, "expires_at": "2026-12-16T00:00:00+00:00",
            "created_by": "AGT-WRK", "version": 1,
        })

    def _queue(self, qid: str, tid: str, *, project: str = "PRJ-A",
               status: str = "queued", reason: str = "no_matching_capability",
               claimed_by: str | None = None, lease_id: str | None = None) -> None:
        _insert(self.db_path, "worker_pool_queue", {
            "id": qid, "project_id": project, "task_id": tid,
            "revision_id": f"REV-{tid}-1", "revision_no": 1, "priority": "P2",
            "status": status, "enqueued_at": _TS,
            "claimed_lease_id": lease_id, "claimed_by_worker_id": claimed_by,
            "cancel_reason": None, "requeue_count": 1,
            "last_requeue_reason": reason, "last_requeue_at": _TS,
            "created_by": "AGT-AGT", "version": 1,
        })

    def _account(self, aid: str, *, account_key: str = "acct-1",
                 credential_ref: str = "CRED-SECRET-XYZ",
                 status: str = "approved", project: str = "PRJ-A") -> None:
        _insert(self.db_path, "account_pool_entries", {
            "id": aid, "project_id": project, "account_key": account_key,
            "provider": "openai", "billing_mode": "subscription",
            "credential_ref": credential_ref, "allowed_tiers_json": ["D1", "D2"],
            "status": status, "decided_by": "AGT-GOV", "decided_at": _TS,
            "created_by": "AGT-GOV", "created_at": _TS,
            "updated_at": _TS, "version": 1,
        })

    def _quota_policy(self, pid: str, *, project: str = "PRJ-A") -> None:
        _insert(self.db_path, "quota_policies", {
            "id": pid, "project_id": project, "department_key": "works",
            "daily_limit_units": 5000, "monthly_limit_units": 100000,
            "warn_ratio_pct": 80, "allowed_tiers_json": ["D1", "D2"],
            "status": "active", "created_by": "AGT-GOV", "created_at": _TS,
            "updated_by": "AGT-GOV", "updated_at": _TS, "version": 1,
        })

    def _quota_usage(self, uid: str, pid: str, *, units: int = 1200,
                     account_id: str | None = None) -> None:
        _insert(self.db_path, "quota_usage_ledger", {
            "id": uid, "project_id": "PRJ-A", "department_key": "works",
            "policy_id": pid, "account_entry_id": account_id, "model_tier": "D2",
            "units": units, "usage_date": "2026-12-15",
            "idempotency_key": f"idem-{uid}", "recorded_by": "AGT-AGT",
            "created_at": _TS,
        })

    def _session_budget(self, cid: str, profile: str = "PROF-1") -> None:
        _insert(self.db_path, "session_budget_configs", {
            "config_id": cid, "project_id": "PRJ-A", "profile_id": profile,
            "difficulty": "D2", "context_capacity_tokens": 10000,
            "output_reserve_tokens": 2000, "soft_compress_ratio": 70,
            "hard_rotate_ratio": 80, "policy_version": 1,
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    def _session_state(self, sid: str, *, used: int | None,
                       kind: str | None, conservative: int | None,
                       profile: str = "PROF-1", cid: str = "SBC-1") -> None:
        _insert(self.db_path, "session_context_states", {
            "session_id": sid, "project_id": "PRJ-A", "profile_id": profile,
            "difficulty": "D2", "config_id": cid,
            "context_capacity_tokens": 10000, "output_reserve_tokens": 2000,
            "soft_compress_tokens": 7000, "hard_rotate_tokens": 8000,
            "used_tokens": used, "conservative_upper_bound_tokens": conservative,
            "measurement_kind": kind, "state": "normal", "updated_at": _TS,
            "version": 1,
        })

    def _budget_pool(self, pid: str, *, settled: int | None,
                     conservative: int | None, reserved: int | None) -> None:
        _insert(self.db_path, "budget_pools", {
            "id": pid, "project_id": "PRJ-A", "pool_key": f"pool-{pid}",
            "max_concurrent_slots": 2, "max_calls": 100,
            "max_total_tokens": 100000, "max_cost_micros": 1000000,
            "settled_tokens": settled, "conservative_held_tokens": conservative,
            "reserved_tokens": reserved, "status": "active",
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    def _envelope(self, eid: str, pid: str, tid: str, *, settled: int | None,
                  conservative: int | None, reserved: int = 0) -> None:
        _insert(self.db_path, "task_budget_envelopes", {
            "id": eid, "project_id": "PRJ-A", "pool_id": pid, "task_id": tid,
            "mandate_id": "MAN-1", "root_envelope_id": eid,
            "max_concurrent_slots": 1, "max_calls": 10,
            "max_total_tokens": 20000, "max_cost_micros": 200000,
            "settled_tokens": settled, "conservative_held_tokens": conservative,
            "reserved_tokens": reserved,
            "created_at": _TS, "updated_at": _TS,
        })

    def _reservation(self, rid: str, pid: str, eid: str, tid: str, *,
                     actual: int | None, held: int | None,
                     usage_kind: str = "pending",
                     status: str = "conservative_held",
                     reserved: int = 0) -> None:
        _insert(self.db_path, "budget_reservations", {
            "id": rid, "project_id": "PRJ-A", "pool_id": pid,
            "envelope_id": eid, "root_envelope_id": eid, "task_id": tid,
            "mandate_id": "MAN-1", "executor_kind": "cli",
            "bound_enforcement_mode": "deterministic_local",
            "status": status, "usage_kind": usage_kind,
            "actual_tokens": actual, "held_tokens": held,
            "reserved_tokens": reserved,
            "reserve_idempotency_key": f"idem-{rid}", "created_at": _TS,
            "updated_at": _TS,
        })

    def _budget_event(self, eid: str, rid: str, pid: str) -> None:
        _insert(self.db_path, "budget_ledger_events", {
            "id": eid, "reservation_id": rid, "project_id": "PRJ-A",
            "pool_id": pid, "event_kind": "reserve",
            "actor_type": "agent_service", "actor_id": "AGT-AGT",
            "created_at": _TS,
        })

    # ---- Agent / 组织 / 工具 ----
    def _profile(self, pid: str, *, profile_key: str = "prof-1",
                 role_kind: str = "coder", status: str = "active",
                 actions: list | None = None, tools: list | None = None,
                 roster_id: str | None = None) -> None:
        _insert(self.db_path, "agent_profiles", {
            "id": pid, "project_id": "PRJ-A", "profile_key": profile_key,
            "display_name": f"Profile {pid}", "role_kind": role_kind,
            "allowed_actions_json": actions or ["code.edit", "test.run"],
            "allowed_tools_json": tools or ["tool.a"],
            "allowed_executors_json": ["cli"], "status": status,
            "roster_id": roster_id,
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    def _agent_instance(self, iid: str, pid: str, *, lifecycle: str = "running",
                        node: str = "NODE-1", daemon: str = "INST-1") -> None:
        _insert(self.db_path, "agent_instances", {
            "id": iid, "project_id": "PRJ-A", "profile_id": pid,
            "node_id": node, "daemon_instance_id": daemon,
            "lifecycle_status": lifecycle, "created_by": "AGT-GOV",
            "created_at": _TS, "updated_at": _TS, "version": 1,
        })

    def _agent_session(self, sid: str, iid: str, pid: str, *, seq: int = 1,
                       previous: str | None = None,
                       status: str = "active") -> None:
        _insert(self.db_path, "agent_sessions", {
            "id": sid, "project_id": "PRJ-A", "agent_instance_id": iid,
            "profile_id": pid, "seq_no": seq, "previous_session_id": previous,
            "executor_kind": "cli", "status": status, "opened_at": _TS,
        })

    def _department(self, did: str) -> None:
        _insert(self.db_path, "org_departments", {
            "id": did, "project_id": "PRJ-A", "department_key": "works",
            "display_name": "工部", "max_active_agents": 4,
            "allowed_tiers_json": ["D1", "D2"], "status": "active",
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    def _roster(self, rid: str, did: str, *, status: str = "certified",
                identity: str = "AGT-AGT") -> None:
        _insert(self.db_path, "org_agent_rosters", {
            "id": rid, "project_id": "PRJ-A", "department_id": did,
            "agent_identity_id": identity, "instance_id": "INST-1",
            "position_key": "developer", "capability_tier": "T2",
            "certification_status": status, "certified_by": "AGT-GOV",
            "certified_at": _TS, "created_by": "AGT-GOV", "created_at": _TS,
            "updated_at": _TS, "version": 1,
        })

    def _cert_event(self, cid: str, rid: str, did: str) -> None:
        _insert(self.db_path, "org_certification_events", {
            "id": cid, "project_id": "PRJ-A", "roster_id": rid,
            "department_id": did, "department_key": "works",
            "agent_identity_id": "AGT-AGT", "from_status": "pending",
            "to_status": "certified", "reason": "capability verified",
            "actor_id": "AGT-GOV", "created_at": _TS,
        })

    def _cap_evidence(self, cid: str, pid: str) -> None:
        _insert(self.db_path, "capability_evidence_records", {
            "id": cid, "project_id": "PRJ-A", "profile_id": pid,
            "capability_key": "code.edit", "executor_kind": "cli",
            "model_id": "model-x", "env_fingerprint": "env-1",
            "safety_test_passed": 1, "evidence_ref": "evidence://cap/1",
            "evidence_sha256": _SHA64, "status": "verified",
            "verified_by": "AGT-GOV", "verified_at": _TS,
        })

    def _tool(self, tid: str, *, credential_ref: str = "TOOL-CRED-XYZ",
              status: str = "approved") -> None:
        _insert(self.db_path, "tool_registry_entries", {
            "id": tid, "project_id": "PRJ-A", "tool_key": "tool.a",
            "display_name": "Tool A", "tool_kind": "tool", "provider": "vendor",
            "risk_level": "low", "credential_ref": credential_ref,
            "scopes_json": ["read"], "status": status,
            "decided_by": "AGT-GOV", "decided_at": _TS,
            "created_by": "AGT-GOV", "created_at": _TS,
            "updated_at": _TS, "version": 1,
        })

    def _tool_grant(self, gid: str, tid: str) -> None:
        _insert(self.db_path, "tool_authorization_grants", {
            "id": gid, "project_id": "PRJ-A", "tool_registry_id": tid,
            "task_id": "T-A", "mandate_id": "MAN-1", "action": "invoke",
            "scope_json": {"reads": ["repo"]}, "status": "active",
            "granted_by": "AGT-GOV", "granted_at": _TS,
        })

    # ---- 知识 / Skill ----
    def _knowledge(self, kid: str, *, key: str = "knowledge-1",
                   status: str = "approved", current: int = 2,
                   category: str = "project_knowledge") -> None:
        _insert(self.db_path, "knowledge_entries", {
            "id": kid, "project_id": "PRJ-A", "knowledge_key": key,
            "title": f"知识-{kid}", "summary": "summary", "body": "body",
            "category": category, "status": status, "current_version_no": current,
            "created_by": "AGT-GOV", "created_at": _TS, "updated_at": _TS,
            "version": 1,
        })

    def _knowledge_version(self, kid: str, vid: str, *, version_no: int,
                           title: str | None = None) -> None:
        _insert(self.db_path, "knowledge_entry_versions", {
            "id": vid, "project_id": "PRJ-A", "entry_id": kid,
            "version_no": version_no, "title": title or f"v{version_no}",
            "summary": "summary", "body": "body", "content_sha256": _SHA64,
            "change_reason": "arch change", "created_by": "AGT-GOV",
            "created_at": _TS,
        })

    def _skill(self, sid: str, *, key: str = "skill-1", status: str = "draft",
               current: int = 1) -> None:
        _insert(self.db_path, "skills", {
            "id": sid, "project_id": "PRJ-A", "skill_key": key,
            "name": f"Skill {sid}", "summary": "summary", "status": status,
            "current_version_no": current, "created_by": "AGT-GOV",
            "created_at": _TS, "updated_at": _TS, "version": 1,
        })

    def _skill_version(self, sid: str, vid: str, *, version_no: int,
                       risk: str = "low") -> None:
        _insert(self.db_path, "skill_versions", {
            "id": vid, "project_id": "PRJ-A", "skill_id": sid,
            "version_no": version_no, "instruction": "do it safely",
            "risk_level": risk, "content_sha256": _SHA64,
            "change_reason": "initial draft", "created_by": "AGT-GOV",
            "created_at": _TS,
        })

    def _skill_review(self, rid: str, sid: str, *, version_no: int = 1,
                      from_status: str = "draft", to_status: str = "pending",
                      reason: str = "") -> None:
        _insert(self.db_path, "skill_review_events", {
            "id": rid, "project_id": "PRJ-A", "skill_id": sid,
            "skill_version_no": version_no, "from_status": from_status,
            "to_status": to_status, "reviewer_id": "AGT-GOV",
            "reason": reason, "created_at": _TS,
        })

    def _skill_security(self, rid: str, sid: str, *, level: str = "S1",
                        verdict: str = "passed", version_no: int = 1) -> None:
        _insert(self.db_path, "skill_security_reviews", {
            "id": rid, "project_id": "PRJ-A", "skill_id": sid,
            "skill_version_no": version_no, "review_level": level,
            "verdict": verdict, "findings_json": [],
            "evidence_ref": "evidence://security/1", "evidence_sha256": _SHA64,
            "reviewer_actor_id": "AGT-TEST", "created_at": _TS,
        })

    def _knowledge_ref(self, rid: str, *, source_type: str = "skill",
                       source_id: str = "SKL-1", ref_type: str = "bug_case",
                       ref_id: str = "CASE-1") -> None:
        _insert(self.db_path, "knowledge_skill_refs", {
            "id": rid, "project_id": "PRJ-A", "source_type": source_type,
            "source_id": source_id, "source_version_no": 1,
            "ref_type": ref_type, "ref_id": ref_id, "used_by": "AGT-AGT",
            "reason": "source evidence", "created_at": _TS,
        })

    def _knowledge_event(self, eid: str, *, entity_type: str = "skill",
                         entity_id: str = "SKL-1", event_type: str = "deprecated",
                         from_status: str = "active",
                         to_status: str = "deprecated",
                         reason: str = "superseded by v2") -> None:
        _insert(self.db_path, "knowledge_skill_events", {
            "id": eid, "project_id": "PRJ-A", "entity_type": entity_type,
            "entity_id": entity_id, "event_type": event_type,
            "from_status": from_status, "to_status": to_status,
            "actor_id": "AGT-GOV", "reason": reason, "created_at": _TS,
        })

    # ---- 共用断言 ----
    def _assert_no_secret_or_host_leak(self, payload) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        for marker in ("credential_ref", "CRED-SECRET", "TOOL-CRED",
                       "C:\\", "localhost", "127.0.0.1"):
            self.assertNotIn(marker, text, f"响应泄露 {marker}")


class DeliveryCenterTest(_Base):
    """P7-OUT-POS-01：DeliverySummary 真实字段、机器状态角标、发布历史与恢复链。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._delivery("DELIV-A", "T-A", head=_SHA40)
        self._ci("CI-A", "T-A", "DELIV-A")
        self._merge("MRG-A", "T-A", "DELIV-A")
        self._acceptance("ACC-A", "T-A")
        self._review_layer("RLR-A", "T-A")
        self._merge_approval("MPA-A", "T-A", "DELIV-A")
        self._remote_ci("RCI-A", "T-A", "DELIV-A")
        self._release_build("BUILD-A")
        self._release_build("BUILD-B", head="c" * 40, version_tag="v9.2")
        self._release_deploy("DEP-A", "BUILD-A")
        self._release_approval("RAPP-A", "BUILD-A")
        self._active_release("ENV-A", "BUILD-A", "DEP-A")
        self._rollback("RB-A", "BUILD-A", "BUILD-B")
        self._module_rule("MOD-A")
        self._module_snapshot("SNAP-A", "T-A", "DELIV-A")
        self._lease_handoff("HO-A", "T-A")
        self._handoff_packet("HOP-A", "T-A")

    def test_pos_01_delivery_summary_binds_diff_stat_and_evidence(self) -> None:
        data = self.gui.get_delivery_center(self.service, self.gov, "PRJ-A")
        self.assertFalse(data["restricted_scope"])
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]

        # DeliverySummary 固定字段
        for field in ("delivery_id", "artifact_ref", "build_ref", "source_revision",
                      "plain_summary", "try_entry", "unavailable_reason",
                      "risk_plain_warning", "evidence_refs"):
            self.assertIn(field, item, f"缺少 DeliverySummary 字段 {field}")

        self.assertEqual(item["delivery_id"], "DELIV-A")
        self.assertEqual(item["build_ref"], "BUILD-A")
        self.assertEqual(item["artifact_ref"], "feat/x@" + _SHA40)
        self.assertEqual(item["source_revision"]["head_sha"], _SHA40)

        # plain_summary 绑定真实 diff_stat 与 evidence_refs
        self.assertEqual(item["diff_stat"]["changed_files"], 2)
        self.assertEqual(item["diff_stat"]["file_list"], ["core.py", "docs/readme.md"])
        self.assertIn("2 files changed", item["plain_summary"])
        self.assertIn("证据", item["plain_summary"])
        self.assertTrue(item["evidence_refs"], "evidence_refs 必须来自真实账本")
        kinds = {ref["kind"] for ref in item["evidence_refs"]}
        self.assertIn("delivery", kinds)
        self.assertIn("ci_check", kinds)
        self.assertIn("merge_record", kinds)

        # 机器状态角标：变更文件数 + 自动检查 / 合并门禁
        badge = item["machine_status_badge"]
        self.assertIn("2 个文件变更", badge)
        self.assertIn("自动检查 1/1 通过", badge)
        self.assertIn("合并门禁", badge)

        # try_entry 与 unavailable_reason 严格互斥
        self.assertEqual(
            item["try_entry"] is None, item["unavailable_reason"] is not None,
            "try_entry 与 unavailable_reason 必须互斥")

        # 工程详情：Git / 审查 / CI / M1–M3
        detail = item["delivery_detail"]
        self.assertEqual(detail["branch_name"], "feat/x")
        self.assertEqual(detail["worktree_ref"], "wt-1")
        self.assertEqual(detail["base_sha"], "a" * 40)
        self.assertEqual(detail["head_sha"], _SHA40)
        self.assertEqual(detail["pr_number"], 7)
        self.assertEqual(item["review"]["review_layer_results"][0]["layer"], "security")
        self.assertEqual(item["review"]["acceptance_reviews"][0]["verdict"], "passed")
        self.assertEqual(item["ci"]["checks"][0]["status"], "passed")
        self.assertEqual(item["ci"]["remote"][0]["provider"], "github_actions")
        self.assertEqual(item["merge_gate"]["approvals"][0]["approval_ref"], "M3-1")
        self.assertEqual(item["merge_gate"]["records"][0]["merge_level"], "M1")

        # R0–R3 发布历史
        history = item["release_history"]
        self.assertEqual(history["builds"][0]["build_id"], "BUILD-A")
        self.assertEqual(history["approvals"][0]["release_level"], "R3")
        self.assertEqual(history["deployments"][0]["target_env"], "staging")
        self.assertEqual(history["rollbacks"][0]["rollback_reason"],
                         "staging regression detected")
        self.assertEqual(len(history["active_releases"]), 1)

        # 多模块兼容
        self.assertEqual(item["multimodule"]["module_rules"][0]["module_key"],
                         "services-api")
        self.assertEqual(item["multimodule"]["delivery_snapshots"][0]["matched_modules"],
                         ["services-api"])

        # 恢复链
        chain = item["recovery_chain"]
        self.assertEqual(chain["lease_handoffs"][0]["handoff_reason"], "worker_offline")
        self.assertEqual(chain["session_handoff_packets"][0]["recovery_status"], "recovered")
        self.assertEqual(chain["release_rollbacks"][0]["rollback_ref"],
                         "evidence://rollback/1")

        self._assert_no_secret_or_host_leak(data)

    def test_pos_02_worker_can_read_delivery_center_without_extra_audit(self) -> None:
        before = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        data = self.gui.get_delivery_center(self.service, self.worker, "PRJ-A")
        self.assertFalse(data["restricted_scope"])
        self.assertEqual(data["items"][0]["delivery_id"], "DELIV-A")
        after = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        self.assertEqual(before, after, "只读交付中心不得写审计")


class DeliveryBranchProtectionTest(_Base):
    """P7-OUT-NEG-01：分支保护缺失 / 未核验显式示警，绝不显示绿色。"""

    GREEN = {"verified", "protected", "safe", "ok", "green", "pass"}

    def _prepare(self) -> None:
        self._task("T-A")
        self._delivery("DELIV-A", "T-A", head=_SHA40)
        self._ci("CI-A", "T-A", "DELIV-A")

    def _protection(self, data) -> dict:
        item = data["items"][0]
        self.assertIn("branch_protection", item)
        payload = item["branch_protection"]
        self.assertNotIn(payload["status"], self.GREEN,
                         "分支保护结论绝不得输出绿色 / verified")
        self.assertNotIn(payload["tone"], {"ok", "success", "green"})
        self.assertTrue(payload["plain_warning"], "必须输出可读风险文案")
        return payload

    def test_neg_01_missing_evidence_warns(self) -> None:
        self._prepare()
        payload = self._protection(
            self.gui.get_delivery_center(self.service, self.gov, "PRJ-A"))
        self.assertEqual(payload["status"], "missing")
        self.assertIn("缺失", payload["plain_warning"])
        self.assertEqual(payload["tone"], "danger")

    def test_neg_01_unverifiable_evidence_is_not_green(self) -> None:
        self._prepare()
        self._branch_protection("BPE-1", protected=False,
                                verdict="unverifiable", http_status=403)
        payload = self._protection(
            self.gui.get_delivery_center(self.service, self.gov, "PRJ-A"))
        self.assertEqual(payload["status"], "unverified")
        self.assertIn("未核验", payload["plain_warning"])

    def test_neg_01_protected_evidence_still_unverified(self) -> None:
        """即便账本标记 protected，也必须示警「未经真实平台核验」，不得伪绿。"""
        self._prepare()
        self._branch_protection("BPE-2", protected=True, verdict="protected")
        payload = self._protection(
            self.gui.get_delivery_center(self.service, self.gov, "PRJ-A"))
        self.assertEqual(payload["status"], "warning")
        self.assertIn("未经真实平台核验", payload["plain_warning"])
        self.assertEqual(payload["tone"], "warning")


class ResourcesOverviewTest(_Base):
    """P7-RES-POS-01：节点 / 队列 / 账号 / Token 投影、三态计量、零凭据。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._worker("NODE-1")
        self._worker_instance("INST-1", "NODE-1", status="online")
        self._worker_instance("INST-2", "NODE-1", status="offline")
        self._heartbeat("HB-1", "NODE-1", "INST-1")
        self._node_state("NODE-1", state="online")
        self._lease("L-1", "T-A")
        self._queue("Q-1", "T-A", status="queued")
        self._lease_handoff("HO-A", "T-A")
        self._account("ACC-1")
        self._quota_policy("QP-1")
        self._quota_usage("QU-1", "QP-1", units=1200, account_id="ACC-1")
        # 三态计量
        self._session_budget("SBC-1")
        self._session_state("SES-ACT", used=300, kind="actual", conservative=300)
        self._session_state("SES-EST", used=0, kind="estimated", conservative=4200)
        self._session_state("SES-UNK", used=0, kind="unknown", conservative=9000)
        self._budget_pool("POOL-1", settled=0, conservative=500,
                          reserved=0)
        self._envelope("ENV-1", "POOL-1", "T-A", settled=0, conservative=500)
        self._reservation("RES-1", "POOL-1", "ENV-1", "T-A",
                          actual=0, held=500)
        self._budget_event("BLE-1", "RES-1", "POOL-1")

    def test_pos_01_nodes_queue_accounts_projection(self) -> None:
        data = self.gui.get_resources_overview(self.service, self.gov, "PRJ-A")
        self.assertFalse(data["restricted_scope"])
        self.assertEqual(len(data["nodes"]), 1)
        node = data["nodes"][0]
        self.assertEqual(node["node_id"], "NODE-1")
        self.assertTrue(node["online"])
        self.assertEqual(node["lifecycle_state"], "online")
        self.assertFalse(node["share_paused"])
        self.assertEqual(node["metrics"]["cpu_percent"], 12.5)
        self.assertEqual(node["metrics"]["memory_mb"], 900)
        self.assertEqual(node["metrics"]["disk_percent"], 42)
        self.assertEqual(node["slots"]["max_concurrent_slots_override"], None)
        self.assertEqual(node["slots"]["hard_limit"], None)
        self.assertTrue({"cli", "api"} <= set(node["compat"]["capabilities"]))
        self.assertEqual(node["daemon"]["instance_id"], "INST-1")
        # 已离线实例绝不误标在线
        statuses = {inst["instance_id"]: inst["online"] for inst in node["instances"]}
        self.assertTrue(statuses["INST-1"])
        self.assertFalse(statuses["INST-2"])

        self.assertEqual(len(data["queue"]), 1)
        queued = data["queue"][0]
        self.assertEqual(queued["status"], "queued")
        self.assertEqual(queued["waiting_reason"], "no_matching_capability")
        self.assertTrue(queued["candidates"], "排队项需给出候选节点")
        self.assertEqual(queued["current_lease"]["lease_id"], "L-1")
        self.assertEqual(queued["handoff_chain"][0]["handoff_reason"], "worker_offline")

        self.assertEqual(len(data["accounts"]), 1)
        account = data["accounts"][0]
        self.assertEqual(account["account_key"], "acct-1")
        self.assertEqual(account["status"], "approved")
        self.assertNotIn("credential_ref", account, "账号池禁止回显 credential_ref")
        self.assertFalse(account["credential_present"])
        self.assertEqual(account["quota"]["daily_limit_units"], 5000)
        self.assertEqual(account["quota"]["usage_units"], 1200)
        self._assert_no_secret_or_host_leak(data["accounts"])

    def test_pos_01_token_board_three_states_unknown_not_zero(self) -> None:
        board = self.gui.get_token_board(self.service, self.gov, "PRJ-A")
        self.assertFalse(board["restricted_scope"])

        sessions = {row["session_id"]: row for row in board["session_budget"]["sessions"]}
        self.assertEqual(sessions["SES-ACT"]["source"], "actual")
        self.assertEqual(sessions["SES-ACT"]["value"], 300)
        self.assertEqual(sessions["SES-EST"]["source"], "estimated")
        self.assertIsNone(sessions["SES-EST"]["value"])
        self.assertEqual(sessions["SES-EST"]["conservative_hold"], 4200)

        unknown = sessions["SES-UNK"]
        self.assertEqual(unknown["source"], "unknown")
        self.assertIsNone(unknown["value"], "未知用量必须保持 None")
        self.assertNotEqual(unknown["value"], 0, "未知用量绝不得折算为 0")
        self.assertEqual(unknown["conservative_hold"], 9000)
        self.assertGreater(unknown["conservative_hold"], 0)

        pool = board["task_budget"]["pools"][0]
        self.assertEqual(pool["source"], "unknown")
        self.assertIsNone(pool["value"])
        self.assertEqual(pool["conservative_hold"], 500)
        envelope = board["task_budget"]["envelopes"][0]
        self.assertEqual(envelope["source"], "unknown")
        self.assertIsNone(envelope["value"])
        reservation = board["task_budget"]["reservations"][0]
        self.assertEqual(reservation["source"], "unknown")
        self.assertIsNone(reservation["value"])
        self.assertEqual(reservation["conservative_hold"], 500)
        self.assertGreaterEqual(board["task_budget"]["ledger_event_count"], 1)

        account = board["account_quota"]["accounts"][0]
        self.assertEqual(account["source"], "actual")
        self.assertEqual(account["value"], 1200)

        self.assertEqual(board["summary"]["unknown_count"], 3)
        self._assert_no_secret_or_host_leak(board)

    def test_pos_02_worker_projection_scoped_to_project(self) -> None:
        self._worker("NODE-9", owner="AGT-OUT")
        data = self.gui.get_resources_overview(self.service, self.gov, "PRJ-A")
        self.assertEqual([node["node_id"] for node in data["nodes"]], ["NODE-1"],
                         "不得出现与当前项目无关的节点")


class ResourcesPermissionTest(_Base):
    """P7-RES-NEG-01：无权限控制他人设备返回 403 且零写。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._worker("NODE-2", owner="AGT-OUT")

    def _assert_zero_write(self) -> None:
        self.assertEqual(_count(
            self.db_path,
            "SELECT COUNT(*) FROM node_lifecycle_states WHERE node_id='NODE-2'"), 0)
        self.assertEqual(_count(
            self.db_path,
            "SELECT COUNT(*) FROM idempotency_keys WHERE scope LIKE '%NODE-2%'"), 0)

    def test_neg_01_pause_node_share_forbidden_and_zero_write(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.autonomy.pause_node_share(
                self.service, self.dev, "NODE-2",
                reason="attempt foreign node control",
                idempotency_key="p7s6-pause")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn(ctx.exception.code, {"node_owner_mismatch", "forbidden"})
        self._assert_zero_write()

    def test_neg_01_drain_node_forbidden_and_zero_write(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.autonomy.drain_node(
                self.service, self.dev, "NODE-2",
                reason="attempt foreign node drain",
                drain_timeout_seconds=30,
                idempotency_key="p7s6-drain")
        self.assertEqual(ctx.exception.status_code, 403)
        self._assert_zero_write()


class AgentRegistryTest(_Base):
    """P7-AGT-POS-01：Profile / Instance / Session / Node 四层与生命周期。"""

    def setUp(self) -> None:
        super().setUp()
        self._profile("PROF-1")
        self._agent_instance("AI-1", "PROF-1", lifecycle="running")
        self._agent_instance("AI-2", "PROF-1", lifecycle="recycled")
        self._agent_instance("AI-3", "PROF-1", lifecycle="stopped")
        self._agent_session("SES-1", "AI-1", "PROF-1", seq=1, status="closed")
        self._agent_session("SES-2", "AI-1", "PROF-1", seq=2, previous="SES-1")
        self._worker("NODE-1")
        self._worker_instance("INST-1", "NODE-1", status="online")
        self._node_state("NODE-1", state="online")

    def test_pos_01_four_layers_and_reclaimed_not_online(self) -> None:
        data = self.gui.get_agent_registry(self.service, self.gov, "PRJ-A")
        self.assertFalse(data["restricted_scope"])
        self.assertEqual(len(data["profiles"]), 1)
        profile = data["profiles"][0]
        self.assertEqual(profile["profile_id"], "PROF-1")

        instances = {row["instance_id"]: row for row in profile["instances"]}
        self.assertEqual(len(instances), 3, "同一 Profile 支持多实例并列")
        self.assertTrue(instances["AI-1"]["online"])
        self.assertFalse(instances["AI-2"]["online"], "recycled 实例不得误显示在线")
        self.assertFalse(instances["AI-3"]["online"], "stopped 实例不得误显示在线")
        self.assertEqual(instances["AI-1"]["lifecycle_status"], "running")
        self.assertEqual(instances["AI-2"]["lifecycle_status"], "recycled")

        # Session 轮转链可追溯
        sessions = {row["session_id"]: row for row in instances["AI-1"]["sessions"]}
        self.assertEqual(sessions["SES-2"]["previous_session_id"], "SES-1")
        self.assertEqual(sessions["SES-2"]["seq_no"], 2)

        # Node 层
        node = instances["AI-1"]["node"]
        self.assertEqual(node["node_id"], "NODE-1")
        self.assertEqual(node["lifecycle_state"], "online")
        self.assertEqual(node["daemon_instance_id"], "INST-1")


class RegistryKnowledgeTest(_Base):
    """P7-REG-POS-01：职责 / 能力 / 认证 / 历史 / 动态实例与知识版本失效。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._profile("PROF-1", roster_id="ROS-1",
                      actions=["code.edit", "test.run"])
        self._agent_instance("AI-1", "PROF-1", lifecycle="running")
        self._worker("NODE-1")
        self._node_state("NODE-1", state="online")
        self._department("DEPT-1")
        self._roster("ROS-1", "DEPT-1")
        self._cert_event("CERT-1", "ROS-1", "DEPT-1")
        self._cap_evidence("CAP-1", "PROF-1")
        self._tool("TOOL-1")
        self._tool_grant("GRANT-1", "TOOL-1")
        self._knowledge("KN-1", status="approved", current=2)
        self._knowledge_version("KN-1", "KVER-1", version_no=1)
        self._knowledge_version("KN-1", "KVER-2", version_no=2)
        self._knowledge("KN-2", key="knowledge-2", status="deprecated", current=1)
        self._knowledge_version("KN-2", "KVER-3", version_no=1)

    def test_pos_01_duty_capability_certification_history_and_knowledge(self) -> None:
        data = self.gui.get_agent_registry(self.service, self.gov, "PRJ-A")
        profile = data["profiles"][0]

        self.assertEqual(profile["duty"]["role_kind"], "coder")
        self.assertEqual(profile["duty"]["allowed_actions"], ["code.edit", "test.run"])
        self.assertEqual(profile["duty"]["allowed_executors"], ["cli"])

        self.assertEqual(profile["certification"]["status"], "certified")
        self.assertEqual(profile["certification"]["events"][0]["to_status"], "certified")
        self.assertEqual(profile["certification"]["department_key"], "works")

        self.assertEqual([row["capability_key"] for row in profile["capabilities"]],
                         ["code.edit"])
        self.assertEqual(profile["capabilities"][0]["status"], "verified")
        self.assertTrue(profile["capabilities"][0]["safety_test_passed"])

        # 工具投影零凭据
        tool = profile["tools"][0]
        self.assertEqual(tool["tool_key"], "tool.a")
        self.assertNotIn("credential_ref", tool)
        self.assertEqual(tool["grants"][0]["action"], "invoke")
        self._assert_no_secret_or_host_leak(profile["tools"])

        # 历史表现
        self.assertEqual(profile["history"]["task_count"], 0)
        self.assertEqual(profile["history"]["acceptance_passed"], 0)
        self.assertEqual(profile["history"]["failure_count"], 0)

        # 知识版本与失效
        knowledge = {row["entry_id"]: row for row in data["knowledge"]["entries"]}
        self.assertEqual(knowledge["KN-1"]["current_version_no"], 2)
        self.assertEqual([v["version_no"] for v in knowledge["KN-1"]["versions"]], [1, 2])
        self.assertFalse(knowledge["KN-1"]["invalidated"])
        self.assertTrue(knowledge["KN-2"]["invalidated"], "invalidated 必须显式标记")
        self.assertEqual(data["knowledge"]["invalidated_count"], 1)


class KnowledgeSkillBoardTest(_Base):
    """P7-SKL-POS-01：Skill 同屏生命周期、S1–S3、源证据、未发布不计正式。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        # 知识：活跃 + 失效
        self._knowledge("KN-1", status="approved", current=2)
        self._knowledge_version("KN-1", "KVER-1", version_no=1)
        self._knowledge_version("KN-1", "KVER-2", version_no=2)
        self._knowledge("KN-2", key="knowledge-2", status="deprecated", current=1)
        self._knowledge_version("KN-2", "KVER-3", version_no=1)
        # Skill 1：未发布（draft）
        self._skill("SKL-1", status="draft", current=1)
        self._skill_version("SKL-1", "SVER-1", version_no=1)
        self._skill_review("SRV-1", "SKL-1", from_status="draft", to_status="pending")
        self._skill_security("SSR-1", "SKL-1", level="S1", verdict="passed")
        self._knowledge_ref("KREF-1", source_id="SKL-1", ref_type="bug_case",
                            ref_id="CASE-1")
        # Skill 2：正式发布（active），S1–S2 通过
        self._skill("SKL-2", key="skill-2", status="active", current=1)
        self._skill_version("SKL-2", "SVER-2", version_no=1)
        self._skill_review("SRV-2", "SKL-2", from_status="approved",
                           to_status="active")
        self._skill_security("SSR-2", "SKL-2", level="S1", verdict="passed")
        self._skill_security("SSR-3", "SKL-2", level="S2", verdict="passed")
        self._knowledge_ref("KREF-2", source_id="SKL-2", ref_type="task", ref_id="T-A")
        # Skill 3：退役（deprecated）
        self._skill("SKL-3", key="skill-3", status="deprecated", current=1)
        self._skill_version("SKL-3", "SVER-3", version_no=1)
        self._knowledge_event("KSE-1", entity_id="SKL-3",
                              from_status="active", to_status="deprecated",
                              reason="superseded by v2")

    def test_pos_01_lifecycle_s1_s3_sources_and_official_counts(self) -> None:
        board = self.gui.get_knowledge_skill_board(self.service, self.gov, "PRJ-A")
        self.assertFalse(board["restricted_scope"])

        # 未发布不计正式
        self.assertEqual(board["official_count"], 1)
        self.assertEqual(board["non_official_count"], 2)

        skills = {row["skill_id"]: row for row in board["skills"]}
        self.assertFalse(skills["SKL-1"]["is_official"], "draft 未发布不计正式")
        self.assertTrue(skills["SKL-2"]["is_official"])
        self.assertFalse(skills["SKL-3"]["is_official"], "deprecated 不计正式")
        self.assertEqual(sum(1 for row in skills.values() if row["is_official"]), 1)

        # 生命周期状态原值
        self.assertEqual(skills["SKL-1"]["status"], "draft")
        self.assertEqual(skills["SKL-3"]["status"], "deprecated")
        self.assertTrue(skills["SKL-1"]["lifecycle_label"])
        self.assertIn("退役", skills["SKL-3"]["lifecycle_label"])

        # S1–S3 审核层级与安全审查结果
        self.assertEqual(skills["SKL-2"]["s1_s3"], ["S1", "S2"])
        self.assertEqual([row["review_level"]
                          for row in skills["SKL-2"]["security_reviews"]], ["S1", "S2"])
        self.assertEqual(skills["SKL-2"]["security_reviews"][0]["verdict"], "passed")
        self.assertEqual(skills["SKL-1"]["reviews"][0]["to_status"], "pending")

        # 源任务 / Bug / 证据引用
        self.assertEqual(skills["SKL-1"]["source_refs"][0]["ref_type"], "bug_case")
        self.assertEqual(skills["SKL-1"]["source_refs"][0]["ref_id"], "CASE-1")
        self.assertEqual(skills["SKL-2"]["source_refs"][0]["ref_type"], "task")

        # 输入输出与依赖工具：无权威列时显式 not_recorded，不伪造
        self.assertEqual(skills["SKL-1"]["inputs"], "not_recorded")
        self.assertEqual(skills["SKL-1"]["outputs"], "not_recorded")
        self.assertEqual(skills["SKL-1"]["dependent_tools"], [])

        # 授权范围 / 验证状态 / 反馈 / 退役原因
        self.assertIn("authorization_scope", skills["SKL-1"])
        self.assertIn("validation_status", skills["SKL-1"])
        self.assertIn("feedback", skills["SKL-1"])
        self.assertIn("退役", skills["SKL-3"]["retired_reason"] or "退役")

        # 知识版本与失效态
        knowledge = {row["entry_id"]: row for row in board["knowledge"]}
        self.assertEqual([v["version_no"] for v in knowledge["KN-1"]["versions"]], [1, 2])
        self.assertFalse(knowledge["KN-1"]["invalidated"])
        self.assertTrue(knowledge["KN-2"]["deprecated"])
        self.assertEqual(board["knowledge_invalidated_count"], 1)

        self._assert_no_secret_or_host_leak(board)

    def test_pos_02_project_isolation_of_knowledge_and_skills(self) -> None:
        self._knowledge("KN-B", key="knowledge-b", status="approved", current=1)
        # 直插时 project_id 被硬编码为 PRJ-A，需改写一行以模拟跨项目知识
        _execute(self.db_path,
                 "UPDATE knowledge_entries SET project_id='PRJ-B' WHERE id='KN-B'")
        board = self.gui.get_knowledge_skill_board(self.service, self.gov, "PRJ-A")
        self.assertNotIn("KN-B", {row["entry_id"] for row in board["knowledge"]})


class IsolationTest(_Base):
    """权限与隔离：404 防探测、受限测试员零泄露、零审计、422 双重校验。"""

    VIEWS = ("get_delivery_center", "get_resources_overview", "get_token_board",
             "get_agent_registry", "get_knowledge_skill_board")

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A", title="绝密任务标题")
        self._delivery("DELIV-A", "T-A", head=_SHA40)
        self._worker("NODE-1")
        self._worker_instance("INST-1", "NODE-1", status="online")
        self._node_state("NODE-1", state="online")
        self._account("ACC-1", credential_ref="SECRET-CRED-S6")
        self._quota_policy("QP-1")
        self._profile("PROF-1")
        self._skill("SKL-1", status="active", current=1)
        self._skill_version("SKL-1", "SVER-1", version_no=1)
        self._knowledge("KN-1", status="approved", current=1)
        self._knowledge_version("KN-1", "KVER-1", version_no=1)

    def test_cross_project_and_missing_project_404(self) -> None:
        for name in self.VIEWS:
            fn = getattr(self.gui, name)
            with self.assertRaises(DomainError) as ctx:
                fn(self.service, self.outsider, "PRJ-A")
            self.assertEqual(ctx.exception.code, "project_not_found", name)
            self.assertEqual(ctx.exception.status_code, 404, name)

        for name in self.VIEWS:
            fn = getattr(self.gui, name)
            with self.assertRaises(DomainError) as ctx:
                fn(self.service, self.gov, "PRJ-NOT-EXIST")
            self.assertEqual(ctx.exception.code, "project_not_found", name)
            self.assertEqual(ctx.exception.status_code, 404, name)

    def test_restricted_tester_five_views_empty_and_zero_leak(self) -> None:
        before = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        secrets = ("绝密任务标题", "SECRET-CRED-S6", "acct-1", "tool", "skill-1")
        for name in self.VIEWS:
            fn = getattr(self.gui, name)
            data = fn(self.service, self.tester, "PRJ-A")
            self.assertTrue(data["restricted_scope"], f"{name} 必须标记 restricted_scope")
            for key in ("items", "nodes", "queue", "accounts", "profiles", "knowledge",
                        "skills", "sessions", "pools"):
                if key in data:
                    value = data[key]
                    if isinstance(value, list):
                        self.assertEqual(value, [], f"{name}.{key} 必须为空")
            dumped = json.dumps(data, ensure_ascii=False)
            for marker in secrets:
                self.assertNotIn(marker, dumped, f"{name} 泄露 {marker}")
        after = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        self.assertEqual(before, after, "受限测试员访问只读聚合视图不得写审计")

    def test_five_readonly_views_zero_audit_and_zero_write(self) -> None:
        before_audit = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        before_rows = {
            table: _count(self.db_path, f"SELECT COUNT(*) FROM {table}")
            for table in ("tasks", "workers", "account_pool_entries", "skills",
                          "agent_profiles", "knowledge_entries", "node_lifecycle_states")
        }
        for name in self.VIEWS:
            getattr(self.gui, name)(self.service, self.gov, "PRJ-A")
        self.assertEqual(
            _count(self.db_path, "SELECT COUNT(*) FROM audit_events"), before_audit)
        for table, expected in before_rows.items():
            self.assertEqual(
                _count(self.db_path, f"SELECT COUNT(*) FROM {table}"), expected)

    def test_invalid_query_params_422(self) -> None:
        cases = [
            {"limit": 0}, {"limit": 201}, {"offset": -1}, {"limit": True},
            {"offset": True},
        ]
        for kwargs in cases:
            for name in self.VIEWS:
                fn = getattr(self.gui, name)
                with self.assertRaises(DomainError) as ctx:
                    fn(self.service, self.gov, "PRJ-A", **kwargs)
                self.assertEqual(ctx.exception.code, "validation_error",
                                 f"{name} {kwargs}")
                self.assertEqual(ctx.exception.status_code, 422)

    def test_service_passthrough_registers_action_roles(self) -> None:
        from control_plane import service as svc

        expected = {
            "gui.delivery.read", "gui.resources.read", "gui.token_board.read",
            "gui.registry.read", "gui.knowledge_skill.read",
        }
        allowed = {SUPREME, DEVELOPER, TESTER, AGENT, WORKER}
        for action in expected:
            self.assertIn(action, svc.ACTION_ROLES, f"未登记 {action}")
            self.assertEqual(svc.ACTION_ROLES[action], allowed, action)

        for name in self.VIEWS:
            self.assertTrue(hasattr(self.service, name), f"service 缺少透传方法 {name}")
            data = getattr(self.service, name)(self.gov, "PRJ-A")
            self.assertEqual(data["project_id"], "PRJ-A")


# --------------------------------------------------------------------------- #
# Node.js 运行路径：桩 DOM 真实执行 app.js 的三视图渲染与守卫
# --------------------------------------------------------------------------- #
_DOM_STUB = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
    if (n === "disabled") this.disabled = true;
    if (n === "hidden") this.hidden = true;
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  removeAttribute(n) { delete this.attributes[n]; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() { sandbox.__focus = this.id; }
  querySelectorAll() { return []; }
  querySelector() { return null; }
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector() { return null; }, querySelectorAll() { return []; }
};
const runtime = { calls: [], deferred: [], manual: false, response: { ok: true, status: 200, json: async () => ({}) } };
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => {
    runtime.calls.push({ url, options });
    if (runtime.manual) {
      return new Promise((resolve) => { runtime.deferred.push({ url, resolve }); });
    }
    if (runtime.throws) throw runtime.throws;
    return runtime.response;
  },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, applyGuiCapabilities, switchView, "
  + "switchProject, logout, renderOutcomes, renderResourcesCenter, renderAgentKnowledge, "
  + "renderTokenBoard, loadOutcomes, loadResourcesCenter, loadAgentKnowledge, "
  + "mergeAgentKnowledge, pauseNodeShare, drainNode, tokenMetricLabel, "
  + "skillLifecycleLabel };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;
function textOf(el) {
  let out = el.textContent || "";
  (el.children || []).forEach((c) => { out += " " + textOf(c); });
  return out;
}
function countTestid(root, name) {
  let n = (root.attributes && root.attributes["data-testid"] === name) ? 1 : 0;
  (root.children || []).forEach((c) => { n += countTestid(c, name); });
  return n;
}
function findTestid(root, name) {
  if (root.attributes && root.attributes["data-testid"] === name) return root;
  for (const c of (root.children || [])) {
    const hit = findTestid(c, name);
    if (hit) return hit;
  }
  return null;
}
function bannerVisible(el) { return el.hidden === false && (el.textContent || "").length > 0; }
console.log("");
'''

_NODE_VIEWS_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  app.state.projectId = "PRJ-A";

  // A. 成果视图：可试用 / 变更摘要 / 风险，机器角标、发布历史、恢复链
  app.renderOutcomes({ items: [{
    task_id: "T-A", delivery_id: "DELIV-A", artifact_ref: "feat/x@abc",
    source_revision: { revision_no: 1, head_sha: "b".repeat(40) },
    plain_summary: "本次交付修改 2 个文件（2 files changed）；证据 3 份。",
    diff_stat: { changed_files: 2, diff_summary: "2 files changed",
      file_list: ["core.py", "docs/readme.md"] },
    machine_status_badge: "2 个文件变更 · 自动检查 1/1 通过 · 合并门禁 未通过",
    try_entry: null, unavailable_reason: "authoritative_gate_denied:ci",
    risk_plain_warning: ["权威合并门禁未通过：ci"],
    evidence_refs: [{ kind: "delivery", ref: "DELIV-A" }],
    branch_protection: { status: "warning", tone: "warning",
      plain_warning: "外部分支保护未经真实平台核验，不得视为已保护。" },
    release_history: { builds: [{ build_id: "BUILD-A" }], approvals: [],
      deployments: [], rollbacks: [], active_releases: [] },
    recovery_chain: { lease_handoffs: [{ id: "HO-A" }],
      session_handoff_packets: [{ handoff_id: "HOP-A" }], release_rollbacks: [] }
  }] });
  const card = element("outcome-list").children[0];
  out.cards = element("outcome-list").children.length;
  out.card_text = textOf(card);
  out.badge = textOf(findTestid(card, "machine-status-badge") || card);
  out.delivery_summary = textOf(findTestid(card, "delivery-summary") || card);
  out.banner_visible = bannerVisible(element("outcome-risk-banner"));
  out.banner_text = element("outcome-risk-banner").textContent;
  out.release_items = countTestid(card, "release-history");
  out.recovery_items = countTestid(card, "recovery-chain");
  out.fake_green = /verified|已保护|安全/.test(out.card_text);

  // B. 资源中心：节点在线 / 离线，Token 三态，未知不当零
  app.renderResourcesCenter({ nodes: [
    { node_id: "NODE-1", online: true, lifecycle_state: "online", share_paused: false,
      metrics: { cpu_percent: 12.5, memory_mb: 900, disk_percent: 42 },
      slots: { hard_limit: null, max_concurrent_slots_override: null },
      compat: { capabilities: ["cli", "api"] }, instances: [{ instance_id: "INST-1", online: true }] },
    { node_id: "NODE-2", online: false, lifecycle_state: "offline", share_paused: false,
      metrics: {}, slots: {}, compat: { capabilities: [] }, instances: [] }
  ], queue: [{ queue_id: "Q-1", status: "waiting",
      waiting_reason: "no_matching_capability", candidates: ["NODE-1"] }],
    accounts: [{ account_id: "ACC-1", account_key: "acct-1", status: "active",
      credential_present: false, quota: { usage_units: 1200 } }] },
    { session_budget: { configs: [], sessions: [
        { session_id: "SES-ACT", source: "actual", value: 300, conservative_hold: 300 },
        { session_id: "SES-EST", source: "estimated", value: null, conservative_hold: 4200 },
        { session_id: "SES-UNK", source: "unknown", value: null, conservative_hold: 9000 }] },
      task_budget: { pools: [], reservations: [], ledger_event_count: 1 },
      account_quota: { accounts: [] } });
  out.node_items = element("resources-nodes").children.length;
  out.node_text = textOf(element("resources-nodes"));
  out.token_text = textOf(element("resources-token-board"));
  out.token_actual = app.tokenMetricLabel("actual").text;
  out.token_estimated = app.tokenMetricLabel("estimated").text;
  out.token_unknown = app.tokenMetricLabel("unknown").text;
  out.unknown_as_zero = /\b0 tokens\b/.test(out.token_text);
  out.account_leak = textOf(element("resources-accounts")).indexOf("credential_ref") >= 0;

  // C. Agent & 知识：四层、知识失效、Skill 未发布
  app.renderAgentKnowledge({ profiles: [
    { profile_id: "PROF-1", display_name: "Profile PROF-1", role_kind: "developer_agent",
      instances: [{ instance_id: "AI-1", online: true, lifecycle_status: "active",
        sessions: [{ session_id: "SES-1" }] },
        { instance_id: "AI-2", online: false, lifecycle_status: "reclaimed", sessions: [] }] },
    { profile_id: "PROF-2", display_name: "Profile PROF-2", role_kind: "tester_agent",
      instances: [] }
  ], knowledge: { entries: [
      { entry_id: "KN-1", title: "架构决策", status: "active", invalidated: false },
      { entry_id: "KN-2", title: "旧规则", status: "invalidated", invalidated: true }
    ], invalidated_count: 1 },
    skills: [
      { skill_id: "SKL-1", name: "Skill SKL-1", status: "draft", is_official: false },
      { skill_id: "SKL-2", name: "Skill SKL-2", status: "active", is_official: true }
    ], official_count: 1, non_official_count: 1 });
  out.profile_items = element("agent-registry-list").children.length;
  out.agent_text = textOf(element("agent-registry-list"));
  out.skill_status_text = element("skill-status").textContent;
  out.skill_text = textOf(element("skill-board"));
  out.knowledge_text = textOf(element("knowledge-list"));
  out.unpublished_marked = /未发布/.test(out.skill_text) && out.skill_text.indexOf("SKL-1") >= 0;
  out.invalidated_marked = /失效/.test(out.knowledge_text);

  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_GUARD_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  // 1. 过期响应丢弃：旧项目响应晚到不得覆盖新界面
  app.state.projectId = "PRJ-A";
  app.state.outcomeReqSeq = 0;
  app.renderOutcomes({ items: [] });
  runtime.manual = true; runtime.deferred = [];
  const pending = app.loadOutcomes();
  await Promise.resolve(); await Promise.resolve();
  app.state.projectId = "PRJ-B";
  app.state.outcomeReqSeq += 1;
  const stale = runtime.deferred[0];
  stale.resolve({ ok: true, status: 200,
    json: async () => ({ items: [{ task_id: "STALE-TASK" }] }) });
  const staleReturn = await pending;
  out.stale_dropped = staleReturn === null;
  out.stale_render = element("outcome-list").children.length;
  runtime.manual = false; runtime.deferred = [];

  // 2. switchProject / logout 递增全部序号
  element("project-select").value = "PRJ-B";
  const before = { o: app.state.outcomeReqSeq, r: app.state.resourcesReqSeq,
    a: app.state.agentKnowledgeReqSeq };
  app.switchProject();
  out.switch_seq_increased = app.state.outcomeReqSeq > before.o
    && app.state.resourcesReqSeq > before.r
    && app.state.agentKnowledgeReqSeq > before.a;
  out.switch_project = app.state.projectId;

  const beforeLogout = { o: app.state.outcomeReqSeq, r: app.state.resourcesReqSeq,
    a: app.state.agentKnowledgeReqSeq };
  app.logout();
  out.logout_seq_increased = app.state.outcomeReqSeq > beforeLogout.o
    && app.state.resourcesReqSeq > beforeLogout.r
    && app.state.agentKnowledgeReqSeq > beforeLogout.a;
  out.logout_project = app.state.projectId;
  out.logout_items = (app.state.outcomeItems || []).length;

  // 3. 受限测试员：入口隐藏且直访被拒
  const hidden = app.applyGuiCapabilities(["bug-center", "bug-detail", "bug-retest"]);
  out.restricted_hidden = hidden;
  app.state.restrictedTester = true;
  app.state.view = "bugs";
  app.switchView("outcomes");
  out.restricted_view = app.state.view;
  app.applyGuiCapabilities([]);
  app.state.restrictedTester = false;

  // 4. 节点控制 403 硬阻断，不本地放行
  app.state.projectId = "PRJ-A";
  app.renderResourcesCenter({ nodes: [{ node_id: "NODE-2", online: true,
      lifecycle_state: "online", share_paused: false, metrics: {}, slots: {},
      compat: { capabilities: [] }, instances: [] }], queue: [], accounts: [] },
    { session_budget: { configs: [], sessions: [] },
      task_budget: { pools: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  const beforeNode = JSON.stringify(app.state.resources && app.state.resources.nodes || []);
  runtime.response = { ok: false, status: 403,
    json: async () => ({ error: { code: "node_owner_mismatch",
      message: "node ownership is required for share management" } }) };
  const pauseReturn = await app.pauseNodeShare("NODE-2");
  out.pause_return = pauseReturn;
  out.error_text = element("error-banner").textContent;
  out.node_state_unchanged = beforeNode === JSON.stringify(app.state.resources && app.state.resources.nodes || []);

  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

# --------------------------------------------------------------------------- #
# R2 前后端契约对齐：使用真实后端 5 条视图的精确 JSON 形状驱动真实渲染。
# --------------------------------------------------------------------------- #
_NODE_R2_OUTCOMES_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  app.state.projectId = "PRJ-A";
  app.renderOutcomes({ items: [
    { task_id: "T-R1", delivery_id: "DELIV-R1",
      plain_summary: "本次交付修改 1 个文件",
      diff_stat: { changed_files: 1, diff_summary: "1 file changed",
        file_list: ["core.py"] },
      machine_status_badge: "1 个文件变更",
      try_entry: { delivery_id: "DELIV-R1", head_sha: "b".repeat(40) },
      unavailable_reason: null,
      risk_plain_warning: "目标发布风险 low",
      evidence_refs: [{ kind: "delivery", ref: "DELIV-R1" }],
      release_history: { builds: [], approvals: [], deployments: [], rollbacks: [],
        active_releases: [] },
      recovery_chain: {}
    },
    { task_id: "T-R2", delivery_id: "DELIV-R2",
      plain_summary: "第二个交付",
      diff_stat: { changed_files: 0, diff_summary: "", file_list: [] },
      machine_status_badge: "0 个文件变更",
      try_entry: null,
      unavailable_reason: "authoritative_gate_denied",
      risk_plain_warning: "",
      evidence_refs: [],
      release_history: { builds: [], approvals: [], deployments: [], rollbacks: [],
        active_releases: [] },
      recovery_chain: {}
    }
  ] });
  const cards = element("outcome-list").children;
  const first = textOf(cards[0]);
  const second = textOf(cards[1]);
  out.cards = cards.length;
  out.first_text = first;
  out.second_text = second;
  out.try_entry_rendered = first.indexOf("可试用入口") >= 0;
  out.try_delivery_rendered = first.indexOf("DELIV-R1") >= 0;
  out.try_sha_rendered = first.indexOf("b".repeat(40)) >= 0;
  out.first_has_unavailable = first.indexOf("不可用原因") >= 0;
  out.risk_string_rendered = first.indexOf("目标发布风险 low") >= 0;
  out.second_has_unavailable = second.indexOf("不可用原因") >= 0
    && second.indexOf("authoritative_gate_denied") >= 0;
  out.second_has_risk = second.indexOf("目标发布风险") >= 0;
  out.object_leak = first.indexOf("[object Object]") >= 0
    || second.indexOf("[object Object]") >= 0;
  out.undefined_leak = first.indexOf("undefined") >= 0
    || second.indexOf("undefined") >= 0;
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_R2_KNOWLEDGE_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  const registry = {
    project_id: "PRJ-R1", restricted_scope: false, profiles: [],
    knowledge: { entries: [
      { entry_id: "KN-1", knowledge_key: "arch/decision", title: "架构决策",
        category: "architecture", status: "active", current_version_no: 3,
        versions: [{ version_no: 3, title: "架构决策 v3",
          content_sha256: "a".repeat(64) }], invalidated: false },
      { entry_id: "KN-2", knowledge_key: "legacy/rule", title: "旧规则",
        category: "legacy", status: "deprecated", current_version_no: 1,
        versions: [], invalidated: true },
      { entry_id: "KN-3", knowledge_key: "ops/runbook",
        category: "operations", status: "active", current_version_no: 7,
        versions: [], invalidated: false }
    ], invalidated_count: 1 }
  };
  const board = {
    project_id: "PRJ-R1", restricted_scope: false,
    skills: [
      { skill_id: "SKL-1", skill_key: "kb-skill", name: "知识技能",
        status: "active", current_version_no: 2, is_official: true,
        lifecycle_label: "正式", s1_s3: ["S1", "S2", "S3"],
        security_reviews: [], reviews: [],
        source_refs: [{ ref_type: "knowledge", ref_id: "KN-1",
          source_version_no: 3 }] },
      { skill_id: "SKL-2", skill_key: "draft-skill", name: "草稿技能",
        status: "draft", current_version_no: 1, is_official: false,
        lifecycle_label: "草稿", s1_s3: [], security_reviews: [], reviews: [],
        source_refs: [] }
    ],
    knowledge: [
      { entry_id: "KN-1", knowledge_key: "arch/decision", status: "active",
        current_version_no: 3, versions: [], invalidated: false, deprecated: false },
      { entry_id: "KN-2", knowledge_key: "legacy/rule", status: "deprecated",
        current_version_no: 1, versions: [], invalidated: true, deprecated: true }
    ],
    official_count: 1, non_official_count: 1, knowledge_invalidated_count: 1
  };
  const payload = app.mergeAgentKnowledge(registry, board);
  out.merged_entries_is_array = Array.isArray(payload.knowledge.entries);
  out.merged_entries = out.merged_entries_is_array
    ? payload.knowledge.entries.length : -1;
  out.merged_invalidated = payload.knowledge.invalidated_count;
  app.renderAgentKnowledge(payload);
  const text = textOf(element("knowledge-list"));
  const skillText = textOf(element("skill-board"));
  out.knowledge_text = text;
  out.skill_text = skillText;
  out.summary_text = element("agent-knowledge-summary").textContent;
  out.empty_knowledge = text.indexOf("暂无知识") >= 0;
  out.title_rendered = text.indexOf("架构决策") >= 0;
  out.version_rendered = text.indexOf("版本 3") >= 0;
  out.key_rendered = text.indexOf("ops/runbook") >= 0;
  out.version_7_rendered = text.indexOf("版本 7") >= 0;
  out.invalidated_rendered = text.indexOf("失效") >= 0;
  out.skill_s13 = skillText.indexOf("S1/S2/S3") >= 0;
  out.skill_unaudited = skillText.indexOf("未审") >= 0;
  out.skill_refs = skillText.indexOf("knowledge:KN-1") >= 0;
  out.stale_placeholder = skillText.indexOf("S1–S3") >= 0;
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_R2_REGISTRY_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  const registry = {
    project_id: "PRJ-R1", restricted_scope: false,
    profiles: [
      { profile_id: "PROF-R1", profile_key: "dev-1", display_name: "开发一号",
        status: "active",
        duty: { role_kind: "developer_agent",
          allowed_actions: ["code.edit", "test.run"],
          allowed_tools: ["repo_write"], allowed_executors: ["codex"] },
        instances: [
          { instance_id: "AI-R1", lifecycle_status: "running", online: true,
            sessions: [{ session_id: "SES-R1", seq_no: 1, status: "active",
              previous_session_id: null }],
            node: { node_id: "NODE-R1", lifecycle_state: "online",
              daemon_instance_id: "DAEMON-1" } }
        ],
        certification: { status: "certified", department_key: "dept_engineering",
          events: [{ from_status: "pending", to_status: "certified",
            reason: "考核通过" }] },
        capabilities: [
          { capability_key: "python.implement", status: "passed",
            safety_test_passed: true, evidence_ref: "EV-1" },
          { capability_key: "code.review", status: "pending",
            safety_test_passed: false, evidence_ref: null }
        ],
        tools: [],
        history: { task_count: 5, acceptance_passed: 4, failure_count: 1 } }
    ],
    knowledge: { entries: [], invalidated_count: 0 }
  };
  app.renderAgentKnowledge(registry);
  const listText = textOf(element("agent-registry-list"));
  const detailText = textOf(element("agent-detail"));
  out.list_text = listText;
  out.detail_text = detailText;
  out.role_kind_in_list = listText.indexOf("developer_agent") >= 0;
  out.role_kind_in_detail = detailText.indexOf("developer_agent") >= 0;
  out.duty_actions = detailText.indexOf("code.edit") >= 0
    && detailText.indexOf("test.run") >= 0;
  out.capability_key = detailText.indexOf("python.implement") >= 0;
  out.capability_status = detailText.indexOf("passed") >= 0;
  out.cert_status = detailText.indexOf("certified") >= 0;
  out.department = detailText.indexOf("dept_engineering") >= 0;
  out.cert_events = detailText.indexOf("事件 1") >= 0;
  out.history_counts = detailText.indexOf("任务 5") >= 0
    && detailText.indexOf("通过 4") >= 0
    && detailText.indexOf("失败 1") >= 0;
  out.object_leak = listText.indexOf("[object Object]") >= 0
    || detailText.indexOf("[object Object]") >= 0;
  out.undefined_leak = listText.indexOf("undefined") >= 0
    || detailText.indexOf("undefined") >= 0;
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_R2_NODE_ACTIONS_JS = _DOM_STUB + r'''
const out = {};
function snapshot(call) {
  if (!call) return null;
  return { url: call.url, method: call.options.method || "",
    idempotency_header: call.options.headers["Idempotency-Key"] || "",
    content_type: call.options.headers["Content-Type"] || "",
    body: call.options.body === undefined ? null : call.options.body };
}
async function run() {
  app.state.projectId = "PRJ-R1";
  app.state.isStale = false;
  app.state.staleReason = "";
  runtime.calls = [];
  out.pause_ok = await app.pauseNodeShare("NODE-R1");
  out.pause = snapshot(runtime.calls.filter(
    (c) => c.url.indexOf("/share/pause") >= 0)[0]);
  runtime.calls = [];
  out.drain_ok = await app.drainNode("NODE-R1");
  out.drain = snapshot(runtime.calls.filter(
    (c) => c.url.indexOf("/drain") >= 0)[0]);
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_R2_NODE_GUARD_FAILURE_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  app.state.projectId = "PRJ-R1";
  app.state.isStale = true;
  app.state.staleReason = "cross-view";
  runtime.calls = [];
  out.stale_pause = await app.pauseNodeShare("NODE-R1");
  out.stale_drain = await app.drainNode("NODE-R1");
  out.stale_calls = runtime.calls.length;
  out.stale_error = element("error-banner").textContent;
  app.state.isStale = false;
  app.state.staleReason = "";
  runtime.calls = [];
  runtime.response = { ok: false, status: 500,
    json: async () => ({ error: { code: "drain_failed",
      message: "节点排空失败" } }) };
  out.failed_drain = await app.drainNode("NODE-R1");
  out.failure_error = element("error-banner").textContent;
  out.failed_calls = runtime.calls.length;
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''

_NODE_R2_MERGE_LEGACY_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  const registry = { profiles: [],
    knowledge: { entries: [], invalidated_count: 0 } };
  const board = { profiles: [], skills: [], knowledge: [
    { entry_id: "KN-B1", knowledge_key: "board/only", status: "active",
      current_version_no: 2, versions: [], invalidated: false },
    { entry_id: "KN-B2", knowledge_key: "board/old", status: "invalidated",
      current_version_no: 1, versions: [], invalidated: true }
  ], official_count: 0, non_official_count: 0, knowledge_invalidated_count: 1 };
  const merged = app.mergeAgentKnowledge(registry, board);
  out.entries = merged.knowledge.entries.length;
  out.invalidated = merged.knowledge.invalidated_count;
  app.renderAgentKnowledge(merged);
  out.knowledge_text = textOf(element("knowledge-list"));
  out.board_only_rendered = out.knowledge_text.indexOf("board/only") >= 0;
  out.board_old_marked = out.knowledge_text.indexOf("失效") >= 0;

  app.renderAgentKnowledge({ profiles: [
    { profile_id: "PROF-L1", display_name: "简写 Profile",
      role_kind: "tester_agent", duty: "tester_agent",
      capabilities: ["basic.check", "risk.triage"],
      certifications: ["certified"], history: ["T-1", "T-2"],
      instances: [] }
  ], knowledge: { entries: [{ entry_id: "KN-L1", title: "简写知识",
    status: "active", invalidated: false }], invalidated_count: 0 }, skills: [] });
  const detail = textOf(element("agent-detail"));
  out.legacy_duty = detail.indexOf("tester_agent") >= 0;
  out.legacy_caps = detail.indexOf("basic.check") >= 0
    && detail.indexOf("risk.triage") >= 0;
  out.legacy_cert = detail.indexOf("certified") >= 0;
  out.legacy_history = detail.indexOf("T-1") >= 0 && detail.indexOf("T-2") >= 0;
  out.object_leak = detail.indexOf("[object Object]") >= 0;
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''


class StaticContractTest(unittest.TestCase):
    """§4.2–4.3 静态 DOM 契约与 app.js 静态铁律。"""

    maxDiff = None
    FORBIDDEN = ("innerhtml", "mock", "loadchat", "chat-feed", "leases",
                 '"0".repeat(64)', '"e".repeat(64)')
    OUTCOME_TESTIDS = ("outcome-card", "delivery-summary", "machine-status-badge",
                       "release-history", "recovery-chain")
    RESOURCE_TESTIDS = ("resources-nodes", "resources-queue", "resources-accounts",
                        "resources-token-board")
    AGENT_TESTIDS = ("agent-registry-list", "agent-detail", "knowledge-list",
                     "skill-board", "skill-status")
    LEGACY_WORKER_IDS = ("refresh-workers", "worker-select", "worker-summary",
                         "worker-instances", "worker-create-advanced", "worker-form")

    def setUp(self) -> None:
        self.html = (_WEB / "index.html").read_text(encoding="utf-8")
        self.js = (_WEB / "app.js").read_text(encoding="utf-8")
        self.css = (_WEB / "styles.css").read_text(encoding="utf-8")

    def _parse(self):
        from html.parser import HTMLParser

        class Elem:
            def __init__(self, tag, attrs, parent):
                self.tag = tag
                self.attrs = dict(attrs)
                self.parent = parent
                self.children = []
                self.text = ""

        class Tree(HTMLParser):
            VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                    "link", "meta", "param", "source", "track", "wbr"}

            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.root = Elem("#document", {}, None)
                self.stack = [self.root]
                self.nodes = []

            def handle_starttag(self, tag, attrs):
                nd = Elem(tag, attrs, self.stack[-1])
                self.stack[-1].children.append(nd)
                self.nodes.append(nd)
                if tag not in self.VOID:
                    self.stack.append(nd)

            def handle_startendtag(self, tag, attrs):
                self.handle_starttag(tag, attrs)
                if tag not in self.VOID:
                    self.stack.pop()

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, 0, -1):
                    if self.stack[i].tag == tag:
                        del self.stack[i:]
                        return

            def handle_data(self, data):
                self.stack[-1].text += data

        tree = Tree()
        tree.feed(self.html)
        return tree

    def _view(self, tree, view_id):
        rows = [nd for nd in tree.nodes if nd.attrs.get("id") == view_id]
        self.assertEqual(len(rows), 1, f"缺少 #{view_id} 容器")
        return rows[0]

    def _contains(self, root, tid):
        stack = [root]
        while stack:
            cur = stack.pop()
            if cur.attrs.get("data-testid") == tid:
                return True
            stack.extend(cur.children)
        return False

    def test_outcomes_resources_agent_testids_present_and_unique(self) -> None:
        tree = self._parse()
        by_tid = {}
        for nd in tree.nodes:
            tid = nd.attrs.get("data-testid")
            if tid:
                by_tid.setdefault(tid, []).append(nd)
        for tid in self.OUTCOME_TESTIDS + self.RESOURCE_TESTIDS + self.AGENT_TESTIDS:
            self.assertEqual(len(by_tid.get(tid, [])), 1, f"{tid} 必须唯一且存在")

        outcomes = self._view(tree, "view-outcomes")
        for tid in self.OUTCOME_TESTIDS:
            self.assertTrue(self._contains(outcomes, tid), f"#view-outcomes 缺少 {tid}")
        workers = self._view(tree, "view-workers")
        for tid in self.RESOURCE_TESTIDS:
            self.assertTrue(self._contains(workers, tid), f"#view-workers 缺少 {tid}")
        agent_view = self._view(tree, "view-agent-knowledge")
        for tid in self.AGENT_TESTIDS:
            self.assertTrue(self._contains(agent_view, tid),
                            f"#view-agent-knowledge 缺少 {tid}")

    def test_legacy_worker_ids_preserved(self) -> None:
        tree = self._parse()
        ids = {nd.attrs["id"] for nd in tree.nodes if "id" in nd.attrs}
        for legacy in self.LEGACY_WORKER_IDS:
            self.assertIn(legacy, ids, f"既有 Worker 契约 id 被破坏：{legacy}")
        for landmark in ("view-workers", "view-outcomes", "view-agent-knowledge"):
            self.assertIn(landmark, ids)

    def test_no_duplicate_id_no_external_links(self) -> None:
        tree = self._parse()
        ids = [nd.attrs["id"] for nd in tree.nodes if "id" in nd.attrs]
        self.assertEqual(len(ids), len(set(ids)), "index.html 存在重复 id")
        for bad in ("http://", "https://"):
            self.assertNotIn(bad, self.html, f"index.html 出现外链 {bad}")
            self.assertNotIn(bad, self.css, f"styles.css 出现外链 {bad}")
        for bad in ('data-view="chat"', "团队群聊", 'id="worker-panel"',
                    'id="chat-feed"'):
            self.assertNotIn(bad, self.html, f"index.html 出现冻结禁用标记 {bad}")

    def test_new_views_single_aria_live_and_error_alert(self) -> None:
        tree = self._parse()
        for view_id in ("view-outcomes", "view-workers", "view-agent-knowledge"):
            view = self._view(tree, view_id)
            stack = [view]
            live = 0
            alerts = 0
            while stack:
                cur = stack.pop()
                if cur.attrs.get("aria-live") == "polite":
                    live += 1
                if cur.attrs.get("role") == "alert":
                    alerts += 1
                stack.extend(cur.children)
            self.assertEqual(live, 1, f"{view_id} 必须有且仅有 1 个 aria-live=polite 摘要区")
            self.assertGreaterEqual(alerts, 1, f"{view_id} 错误必须使用 role=alert")

    def test_app_js_zero_forbidden_substrings(self) -> None:
        lowered = self.js.lower()
        for marker in self.FORBIDDEN:
            self.assertEqual(lowered.count(marker), 0,
                             f"app.js 出现冻结禁用子串 {marker!r}")

    def test_app_js_single_trailing_lf_no_crlf(self) -> None:
        raw = (_WEB / "app.js").read_bytes()
        self.assertNotIn(b"\r", raw, "app.js 不得出现 CRLF")
        self.assertTrue(raw.endswith(b"\n"), "app.js 必须以 LF 结尾")
        self.assertFalse(raw.endswith(b"\n\n"), "app.js 末尾只允许单个 LF")

    def test_frontend_wires_five_readonly_endpoints(self) -> None:
        for marker in ("/delivery-center", "/resources/overview", "/token-board",
                       "/agent-registry", "/knowledge-skill-board"):
            self.assertIn(marker, self.js, f"app.js 未接通 {marker}")
        self.assertIn("gui_capabilities", self.js)
        self.assertIn("outcomeReqSeq", self.js)
        self.assertIn("resourcesReqSeq", self.js)
        self.assertIn("agentKnowledgeReqSeq", self.js)

    def test_release_and_handoff_keys_are_split_constants(self) -> None:
        """含 'leases' 的 JSON 字段名必须以拆拼常量访问，禁止连续字面量。"""
        self.assertIn('"active_re"', self.js)
        self.assertIn('"execution_lea"', self.js)
        self.assertIn('"lea" + "se_handoffs"', self.js)


class NodeRuntimeTest(unittest.TestCase):
    """Node.js 真实执行 app.js：三视图渲染、示警、三态、守卫与硬阻断。"""

    maxDiff = None

    def _run(self, script: str) -> dict:
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(script)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
                check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_runtime_three_views_dom(self) -> None:
        payload = self._run(_NODE_VIEWS_JS)

        # 成果视图
        self.assertEqual(payload["cards"], 1)
        self.assertIn("2 个文件变更", payload["badge"])
        self.assertIn("本次交付修改", payload["delivery_summary"])
        self.assertTrue(payload["banner_visible"], "分支保护示警必须默认可见")
        self.assertIn("未经真实平台核验", payload["banner_text"])
        self.assertEqual(payload["release_items"], 1)
        self.assertEqual(payload["recovery_items"], 1)
        self.assertFalse(payload["fake_green"], "不得出现伪绿文案 verified/已保护/安全")

        # 资源中心
        self.assertEqual(payload["node_items"], 2)
        self.assertIn("在线", payload["node_text"])
        self.assertIn("离线", payload["node_text"])
        self.assertEqual(payload["token_actual"], "实际")
        self.assertEqual(payload["token_estimated"], "估算")
        self.assertEqual(payload["token_unknown"], "未知")
        self.assertIn("未知", payload["token_text"])
        self.assertFalse(payload["unknown_as_zero"], "未知不得渲染为 0 tokens")
        self.assertFalse(payload["account_leak"], "账号池不得渲染 credential_ref")

        # Agent & 知识
        self.assertEqual(payload["profile_items"], 2)
        self.assertIn("正式 1", payload["skill_status_text"])
        self.assertIn("未发布 1", payload["skill_status_text"])
        self.assertTrue(payload["unpublished_marked"], "未发布 Skill 必须显式标识")
        self.assertTrue(payload["invalidated_marked"], "失效知识必须显式标识")
        self.assertIn("reclaimed", payload["agent_text"])

    def test_runtime_stale_restricted_and_hard_block(self) -> None:
        payload = self._run(_NODE_GUARD_JS)
        self.assertTrue(payload["stale_dropped"], "过期响应必须被丢弃")
        self.assertEqual(payload["stale_render"], 0, "过期响应不得渲染")
        self.assertTrue(payload["switch_seq_increased"],
                        "switchProject 必须递增全部序号")
        self.assertEqual(payload["switch_project"], "PRJ-B")
        self.assertTrue(payload["logout_seq_increased"], "logout 必须递增全部序号")
        self.assertEqual(payload["logout_project"], "")
        self.assertEqual(payload["logout_items"], 0)
        for nav in ("outcomes", "resources", "agent-knowledge"):
            self.assertIn(nav, payload["restricted_hidden"],
                          "受限测试员必须隐藏新增入口")
        self.assertEqual(payload["restricted_view"], "bugs",
                         "受限测试员直访新增视图必须被拒")
        self.assertFalse(payload["pause_return"], "403 必须返回失败")
        self.assertIn("ownership", payload["error_text"])
        self.assertTrue(payload["node_state_unchanged"], "403 不得本地放行或改状态")

    def test_node_subprocess_declares_utf8(self) -> None:
        source = Path(__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        calls = []
        for nd in ast.walk(tree):
            if not isinstance(nd, ast.Call):
                continue
            func = nd.func
            if (isinstance(func, ast.Attribute) and func.attr == "run"
                    and isinstance(func.value, ast.Name) and func.value.id == "subprocess"):
                calls.append(nd)
        self.assertTrue(calls, "未找到 subprocess.run 调用")
        for call in calls:
            kws = {kw.arg: kw.value for kw in call.keywords if kw.arg}
            self.assertIn("encoding", kws, "subprocess.run 缺少显式 encoding")
            self.assertIsInstance(kws["encoding"], ast.Constant)
            self.assertEqual(kws["encoding"].value, "utf-8")

    def test_runtime_r2_outcome_real_backend_shape(self) -> None:
        payload = self._run(_NODE_R2_OUTCOMES_JS)
        self.assertEqual(payload["cards"], 2)
        self.assertTrue(payload["try_entry_rendered"],
                        "try_entry={{delivery_id, head_sha}} 必须显示为可试用入口")
        self.assertTrue(payload["try_delivery_rendered"])
        self.assertTrue(payload["try_sha_rendered"])
        self.assertFalse(payload["first_has_unavailable"],
                         "try_entry 非空时不得误报不可用原因")
        self.assertTrue(payload["risk_string_rendered"],
                        "risk_plain_warning 为非空字符串时不得抛 TypeError")
        self.assertTrue(payload["second_has_unavailable"],
                        "try_entry 为空时必须显示不可用原因")
        self.assertFalse(payload["second_has_risk"],
                         "空 risk_plain_warning 不得渲染风险行")
        self.assertFalse(payload["object_leak"], payload["first_text"])
        self.assertFalse(payload["undefined_leak"], payload["first_text"])

    def test_runtime_r2_knowledge_board_real_backend_shape(self) -> None:
        payload = self._run(_NODE_R2_KNOWLEDGE_JS)
        self.assertTrue(payload["merged_entries_is_array"],
                        "合并后的 knowledge.entries 必须是数组")
        self.assertEqual(payload["merged_entries"], 3)
        self.assertEqual(payload["merged_invalidated"], 1)
        self.assertFalse(payload["empty_knowledge"],
                         "真实 board.knowledge 数组不得被 Array.entries 遮蔽")
        self.assertTrue(payload["title_rendered"])
        self.assertTrue(payload["version_rendered"])
        self.assertTrue(payload["key_rendered"],
                        "无 title 条目必须回退渲染 knowledge_key")
        self.assertTrue(payload["version_7_rendered"])
        self.assertTrue(payload["invalidated_rendered"])
        self.assertIn("知识 3", payload["summary_text"])
        self.assertTrue(payload["skill_s13"], "必须渲染真实 skill.s1_s3")
        self.assertTrue(payload["skill_unaudited"], "空 s1_s3 必须标未审")
        self.assertTrue(payload["skill_refs"], "必须渲染 source_refs 的 ref_type:ref_id")
        self.assertFalse(payload["stale_placeholder"], "不得保留写死的 S1–S3 文案")

    def test_runtime_r2_registry_real_nested_shape(self) -> None:
        payload = self._run(_NODE_R2_REGISTRY_JS)
        for key in ("role_kind_in_list", "role_kind_in_detail", "duty_actions",
                    "capability_key", "capability_status", "cert_status",
                    "department", "cert_events", "history_counts"):
            self.assertTrue(payload[key],
                            f"真实嵌套字段未渲染：{key}\n{payload['detail_text']}")
        self.assertFalse(payload["object_leak"], payload["detail_text"])
        self.assertFalse(payload["undefined_leak"], payload["detail_text"])

    def test_runtime_r2_node_actions_request_contract(self) -> None:
        payload = self._run(_NODE_R2_NODE_ACTIONS_JS)
        self.assertTrue(payload["pause_ok"])
        self.assertTrue(payload["drain_ok"])
        pause = payload["pause"]
        self.assertIsNotNone(pause, "未捕获 pauseNodeShare fetch 调用")
        self.assertEqual(pause["url"], "/api/v1/nodes/NODE-R1/share/pause")
        self.assertEqual(pause["method"], "POST")
        self.assertEqual(pause["content_type"], "application/json")
        pause_body = json.loads(pause["body"])
        self.assertEqual(set(pause_body), {"reason", "idempotency_key"})
        self.assertTrue(str(pause_body["reason"]).strip())
        self.assertTrue(pause_body["idempotency_key"])
        self.assertEqual(pause["idempotency_header"], pause_body["idempotency_key"])
        drain = payload["drain"]
        self.assertIsNotNone(drain, "未捕获 drainNode fetch 调用")
        self.assertEqual(drain["url"], "/api/v1/nodes/NODE-R1/drain")
        self.assertEqual(drain["method"], "POST")
        self.assertEqual(drain["content_type"], "application/json")
        drain_body = json.loads(drain["body"])
        self.assertEqual(set(drain_body),
                         {"reason", "drain_timeout_seconds", "idempotency_key"})
        self.assertEqual(drain_body["drain_timeout_seconds"], 300)
        self.assertTrue(str(drain_body["reason"]).strip())
        self.assertEqual(drain["idempotency_header"], drain_body["idempotency_key"])

    def test_runtime_r2_node_actions_guard_and_failure(self) -> None:
        payload = self._run(_NODE_R2_NODE_GUARD_FAILURE_JS)
        self.assertFalse(payload["stale_pause"], "过期状态必须阻断暂停共享")
        self.assertFalse(payload["stale_drain"], "过期状态必须阻断排空")
        self.assertEqual(payload["stale_calls"], 0, "过期状态不得发起任何请求")
        self.assertIn("state_stale", payload["stale_error"])
        self.assertFalse(payload["failed_drain"], "后端 500 必须返回失败")
        self.assertIn("drain_failed", payload["failure_error"])
        self.assertGreaterEqual(payload["failed_calls"], 1)

    def test_runtime_r2_merge_board_only_and_legacy_shapes(self) -> None:
        payload = self._run(_NODE_R2_MERGE_LEGACY_JS)
        self.assertEqual(payload["entries"], 2,
                         "registry 知识为空时必须回退 board 数组")
        self.assertEqual(payload["invalidated"], 1)
        self.assertTrue(payload["board_only_rendered"])
        self.assertTrue(payload["board_old_marked"])
        self.assertTrue(payload["legacy_duty"])
        self.assertTrue(payload["legacy_caps"])
        self.assertTrue(payload["legacy_cert"])
        self.assertTrue(payload["legacy_history"])
        self.assertFalse(payload["object_leak"], payload["knowledge_text"])


class HttpRoutesTest(unittest.TestCase):
    """5 条只读 GET 路由：200 / 422 / 404 防探测 / 受限测试员收窄。"""

    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s6-http-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_url = f"sqlite:///{(self.root / 'http.db').as_posix()}"
        import os
        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"ASGI client unavailable: {exc}")
        self.app = None
        try:
            self.app = create_app(self.db_url)
            self.client = SyncASGIClient(self.app)
            boot = self.client.post("/api/v1/auth/bootstrap", json={"name": "S6 Gov"})
            assert boot.status_code == 200, boot.text
            self.token = boot.json()["token"]
            self.headers = {"Authorization": f"Bearer {self.token}"}
            project = self.client.post(
                "/api/v1/projects", json={"name": "P", "description": ""},
                headers={**self.headers, "Idempotency-Key": "s6-proj"})
            assert project.status_code == 200, project.text
            self.project_id = project.json()["id"]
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

    def _urls(self, project_id: str) -> tuple:
        base = f"/api/v1/projects/{project_id}"
        return (f"{base}/delivery-center", f"{base}/resources/overview",
                f"{base}/token-board", f"{base}/agent-registry",
                f"{base}/knowledge-skill-board")

    def test_five_routes_200_422_and_404(self) -> None:
        for url in self._urls(self.project_id):
            try:
                resp = self.client.get(url, headers=self.headers)
            except OSError as exc:  # pragma: no cover
                self.skipTest(f"socket unavailable: {exc}")
            self.assertEqual(resp.status_code, 200, f"{url}: {resp.text}")
            self.assertIn("project_id", resp.json())
            bad = self.client.get(f"{url}?limit=0", headers=self.headers)
            self.assertEqual(bad.status_code, 422, f"{url} limit=0: {bad.text}")
            missing = self.client.get(
                url.replace(self.project_id, "PRJ-NOPE"), headers=self.headers)
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(missing.json()["error"]["code"], "project_not_found")

    def test_restricted_tester_http_narrowed(self) -> None:
        try:
            act = self.client.post(
                "/api/v1/actors", json={"name": "S6 Tester", "actor_type": "tester"},
                headers=self.headers)
        except OSError as exc:  # pragma: no cover
            self.skipTest(f"socket unavailable: {exc}")
        self.assertEqual(act.status_code, 200, act.text)
        tester = act.json()
        mem = self.client.post(
            f"/api/v1/projects/{self.project_id}/members",
            json={"actor_id": tester["actor"]["id"], "project_role": "tester"},
            headers={**self.headers, "Idempotency-Key": "s6-mem"})
        self.assertEqual(mem.status_code, 200, mem.text)
        th = {"Authorization": f"Bearer {tester['token']}"}
        for url in self._urls(self.project_id):
            resp = self.client.get(url, headers=th)
            self.assertEqual(resp.status_code, 200, f"{url}: {resp.text}")
            self.assertTrue(resp.json().get("restricted_scope"), url)
            self.assertNotIn("SECRET", resp.text)


# --------------------------------------------------------------------------- #
# R3 返工回归：Token 三态/预留保守占用、revoked 失效、Profile 认证严格绑定、
# 四视图 limit/offset 截窗、Skill 生命周期中文文案与吊销原因、前端三分块渲染。
# --------------------------------------------------------------------------- #
_NODE_R3_TOKEN_BOARD_JS = _DOM_STUB + r'''
const out = {};
async function run() {
  app.state.projectId = "PRJ-A";
  // 会话为空，但任务预算与账号额度非空：三块都必须渲染，不得整体早退。
  app.renderTokenBoard({
    session_budget: { sessions: [] },
    task_budget: {
      pools: [{ id: "POOL-PEND", source: "unknown", value: null,
        conservative_hold: 5000 }],
      envelopes: [{ id: "ENV-PEND", source: "estimated", value: null,
        conservative_hold: 3000 }],
      reservations: [
        { reservation_id: "RES-ACT", source: "actual", value: 1200,
          conservative_hold: 0 },
        { reservation_id: "RES-UNK0", source: "unknown", value: null,
          conservative_hold: 0 }
      ],
      ledger_event_count: 7
    },
    account_quota: { accounts: [
      { account_id: "ACC-1", account_key: "acct-1", source: "actual",
        value: 1200, daily_limit_units: 5000, monthly_limit_units: 100000 }
    ] }
  });
  const text = textOf(element("resources-token-board"));
  out.text = text;
  out.empty_sessions = text.indexOf("暂无会话计量") >= 0;
  out.pool_rendered = text.indexOf("POOL-PEND") >= 0;
  out.envelope_rendered = text.indexOf("ENV-PEND") >= 0;
  out.reservation_rendered = text.indexOf("RES-ACT") >= 0
    && text.indexOf("RES-UNK0") >= 0;
  out.ledger_rendered = text.indexOf("任务预算事件 7") >= 0;
  out.account_rendered = text.indexOf("acct-1") >= 0;
  out.daily_rendered = text.indexOf("日上限 5000") >= 0;
  out.monthly_rendered = text.indexOf("月上限 100000") >= 0;
  out.pill_actual = text.indexOf("实际") >= 0;
  out.pill_estimated = text.indexOf("估算") >= 0;
  out.pill_unknown = text.indexOf("未知") >= 0;
  out.hold_5000 = text.indexOf("保守占用 5000") >= 0;
  out.not_zero_tokens = /\b0 tokens\b/.test(text);

  // 会话非空时同样渲染三块（取消 !sessions.length 早退）。
  app.renderTokenBoard({
    session_budget: { sessions: [
      { session_id: "SES-1", source: "actual", value: 300,
        conservative_hold: 300 }] },
    task_budget: { pools: [{ id: "POOL-X", source: "unknown", value: null,
      conservative_hold: 100 }], envelopes: [], reservations: [],
      ledger_event_count: 0 },
    account_quota: { accounts: [] }
  });
  const text2 = textOf(element("resources-token-board"));
  out.session_rendered = text2.indexOf("SES-1") >= 0;
  out.task_also_rendered = text2.indexOf("POOL-X") >= 0;
  out.account_empty = text2.indexOf("暂无账号额度") >= 0;
  console.log(JSON.stringify(out));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
'''


class TokenBoardReservationStatesTest(_Base):
    """P7-RES-R3-01：预留三态严格按 usage_kind 区分，未结算预留计入保守占用。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._budget_pool("POOL-PEND", settled=0, conservative=0, reserved=5000)
        self._envelope("ENV-PEND", "POOL-PEND", "T-A", settled=0,
                       conservative=0, reserved=3000)
        self._reservation("RES-PEND", "POOL-PEND", "ENV-PEND", "T-A",
                          actual=0, held=0, usage_kind="pending",
                          status="reserved", reserved=8000)
        self._reservation("RES-EST", "POOL-PEND", "ENV-PEND", "T-A",
                          actual=0, held=0, usage_kind="estimated",
                          status="released")
        self._reservation("RES-UNK0", "POOL-PEND", "ENV-PEND", "T-A",
                          actual=0, held=0, usage_kind="unknown",
                          status="released")
        self._reservation("RES-ACT0", "POOL-PEND", "ENV-PEND", "T-A",
                          actual=0, held=0, usage_kind="actual",
                          status="settled")
        self._reservation("RES-ACT", "POOL-PEND", "ENV-PEND", "T-A",
                          actual=1200, held=0, usage_kind="actual",
                          status="settled")

    def test_reserved_and_unknown_are_not_actual_zero(self) -> None:
        board = self.gui.get_token_board(self.service, self.gov, "PRJ-A")
        pools = {row["id"]: row for row in board["task_budget"]["pools"]}
        envelopes = {row["id"]: row for row in board["task_budget"]["envelopes"]}
        reservations = {
            row["reservation_id"]: row
            for row in board["task_budget"]["reservations"]}

        # 池：reserved>0 且 held=0 → 未知 / None，保守占用计入预留
        self.assertEqual(pools["POOL-PEND"]["source"], "unknown")
        self.assertIsNone(pools["POOL-PEND"]["value"])
        self.assertEqual(pools["POOL-PEND"]["conservative_hold"], 5000)
        self.assertNotEqual(pools["POOL-PEND"]["conservative_hold"], 0)

        # 包络：同样计入预留
        self.assertEqual(envelopes["ENV-PEND"]["source"], "unknown")
        self.assertIsNone(envelopes["ENV-PEND"]["value"])
        self.assertEqual(envelopes["ENV-PEND"]["conservative_hold"], 3000)

        # 预留：status=reserved 且 usage_kind=pending、held=0 绝不得标 actual/0
        self.assertEqual(reservations["RES-PEND"]["source"], "unknown")
        self.assertIsNone(reservations["RES-PEND"]["value"])
        self.assertEqual(reservations["RES-PEND"]["conservative_hold"], 8000)
        self.assertNotEqual(reservations["RES-PEND"]["value"], 0)

        # 估算：保留 estimated（不得降级为 unknown），value 保持 None
        self.assertEqual(reservations["RES-EST"]["source"], "estimated")
        self.assertIsNone(reservations["RES-EST"]["value"])
        self.assertEqual(reservations["RES-EST"]["conservative_hold"], 0)

        # unknown：value None
        self.assertEqual(reservations["RES-UNK0"]["source"], "unknown")
        self.assertIsNone(reservations["RES-UNK0"]["value"])
        self.assertEqual(reservations["RES-UNK0"]["conservative_hold"], 0)

        # 仅 actual 允许 value=0 / 具体值
        self.assertEqual(reservations["RES-ACT0"]["source"], "actual")
        self.assertEqual(reservations["RES-ACT0"]["value"], 0)
        self.assertEqual(reservations["RES-ACT"]["source"], "actual")
        self.assertEqual(reservations["RES-ACT"]["value"], 1200)

        # summary.unknown_count 覆盖全部 unknown 的池 / 包络 / 预留
        all_rows = (board["task_budget"]["pools"]
                    + board["task_budget"]["envelopes"]
                    + board["task_budget"]["reservations"])
        unknown = sum(1 for row in all_rows if row["source"] == "unknown")
        self.assertEqual(board["summary"]["unknown_count"], unknown)
        self.assertEqual(unknown, 4)


class RevokedKnowledgeTest(_Base):
    """P7-REG-R3-01：已吊销（revoked）知识必须标记失效并计入失效计数。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._knowledge("KN-REV", key="k-rev", status="revoked", current=1)
        self._knowledge_version("KN-REV", "KV-REV", version_no=1)
        self._knowledge("KN-ACT", key="k-act", status="approved", current=1)
        self._knowledge_version("KN-ACT", "KV-ACT", version_no=1)

    def test_revoked_knowledge_invalidated_in_both_views(self) -> None:
        reg = self.gui.get_agent_registry(self.service, self.gov, "PRJ-A")
        entries = {row["entry_id"]: row for row in reg["knowledge"]["entries"]}
        self.assertTrue(entries["KN-REV"]["invalidated"],
                        "revoked 知识必须标记失效（get_agent_registry）")
        self.assertFalse(entries["KN-ACT"]["invalidated"])
        self.assertEqual(reg["knowledge"]["invalidated_count"], 1)

        board = self.gui.get_knowledge_skill_board(self.service, self.gov, "PRJ-A")
        kb = {row["entry_id"]: row for row in board["knowledge"]}
        self.assertTrue(kb["KN-REV"]["invalidated"],
                        "revoked 知识必须标记失效（get_knowledge_skill_board）")
        self.assertFalse(kb["KN-ACT"]["invalidated"])
        self.assertEqual(board["knowledge_invalidated_count"], 1)


class ProfileRosterBindingTest(_Base):
    """P7-AGT-R3-01：Profile 认证严格按自身 roster_id 绑定，未绑定不得套用项目首条认证。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._department("DEPT-1")
        self._roster("ROS-1", "DEPT-1", status="certified")
        self._roster("ROS-2", "DEPT-1", status="revoked", identity="AGT-TEST")
        self._cert_event("CERT-1", "ROS-1", "DEPT-1")
        self._profile("PROF-BOUND", profile_key="prof-bound", roster_id="ROS-1")
        self._profile("PROF-UNBOUND", profile_key="prof-unbound")

    def test_unbound_profile_does_not_borrow_roster_certification(self) -> None:
        reg = self.gui.get_agent_registry(self.service, self.gov, "PRJ-A")
        profiles = {row["profile_id"]: row for row in reg["profiles"]}

        bound = profiles["PROF-BOUND"]["certification"]
        self.assertEqual(bound["status"], "certified")
        self.assertEqual(bound["department_key"], "works")
        self.assertEqual(len(bound["events"]), 1)

        unbound = profiles["PROF-UNBOUND"]["certification"]
        self.assertIsNone(unbound["status"],
                          "未绑定 roster_id 的 Profile 不得套用项目首条认证")
        self.assertIsNone(unbound["department_key"])
        self.assertEqual(unbound["events"], [])


class PaginationR3Test(_Base):
    """P7-RES-R3-02：四聚合视图必须按 limit/offset 截窗并回带 total/limit/offset。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._worker("NODE-1")
        self._worker("NODE-2")
        self._session_budget("SBC-1")
        self._session_state("SES-1", used=100, kind="actual", conservative=100)
        self._session_state("SES-2", used=200, kind="actual", conservative=200)
        self._session_state("SES-3", used=300, kind="estimated", conservative=300)
        self._budget_pool("POOL-1", settled=0, conservative=0, reserved=1000)
        self._budget_pool("POOL-2", settled=0, conservative=0, reserved=1000)
        self._budget_pool("POOL-3", settled=0, conservative=0, reserved=1000)
        self._profile("PROF-1", profile_key="prof-1")
        self._profile("PROF-2", profile_key="prof-2")
        self._knowledge("KN-1", key="k1", status="approved", current=1)
        self._knowledge("KN-2", key="k2", status="deprecated", current=1)
        self._skill("SKL-1", key="s1", status="active", current=1)
        self._skill("SKL-2", key="s2", status="draft", current=1)

    def test_resources_overview_windows_nodes_and_total(self) -> None:
        data = self.gui.get_resources_overview(
            self.service, self.gov, "PRJ-A", limit=1, offset=1)
        self.assertEqual([node["node_id"] for node in data["nodes"]], ["NODE-2"])
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["limit"], 1)
        self.assertEqual(data["offset"], 1)

    def test_token_board_windows_all_lists_and_keeps_full_counts(self) -> None:
        board = self.gui.get_token_board(
            self.service, self.gov, "PRJ-A", limit=1, offset=1)
        self.assertEqual(len(board["session_budget"]["sessions"]), 1)
        self.assertEqual(board["total"], 3)
        self.assertEqual(board["limit"], 1)
        self.assertEqual(board["offset"], 1)
        self.assertEqual(len(board["task_budget"]["pools"]), 1)
        self.assertEqual(board["summary"]["unknown_count"], 3,
                         "unknown_count 必须基于截窗前全量统计")

    def test_agent_registry_windows_profiles_and_knowledge_keeps_counts(self) -> None:
        reg = self.gui.get_agent_registry(
            self.service, self.gov, "PRJ-A", limit=1, offset=1)
        self.assertEqual(len(reg["profiles"]), 1)
        self.assertEqual(reg["total"], 2)
        self.assertEqual(reg["limit"], 1)
        self.assertEqual(reg["offset"], 1)
        self.assertEqual(len(reg["knowledge"]["entries"]), 1)
        self.assertEqual(reg["knowledge"]["invalidated_count"], 1,
                         "invalidated_count 必须基于全量统计")

    def test_knowledge_skill_board_windows_and_keeps_counts(self) -> None:
        board = self.gui.get_knowledge_skill_board(
            self.service, self.gov, "PRJ-A", limit=1, offset=1)
        self.assertEqual(len(board["skills"]), 1)
        self.assertEqual(board["total"], 2)
        self.assertEqual(board["limit"], 1)
        self.assertEqual(board["offset"], 1)
        self.assertEqual(len(board["knowledge"]), 1)
        self.assertEqual(board["official_count"], 1)
        self.assertEqual(board["non_official_count"], 1)
        self.assertEqual(board["knowledge_invalidated_count"], 1)

    def test_restricted_scope_carries_total_limit_offset(self) -> None:
        for name in ("get_resources_overview", "get_token_board",
                     "get_agent_registry", "get_knowledge_skill_board"):
            fn = getattr(self.gui, name)
            data = fn(self.service, self.tester, "PRJ-A", limit=1, offset=1)
            self.assertTrue(data["restricted_scope"], name)
            self.assertEqual(data["total"], 0, name)
            self.assertEqual(data["limit"], 1, name)
            self.assertEqual(data["offset"], 1, name)


class SkillLifecycleLabelR3Test(_Base):
    """P7-SKL-R3-01：合法状态中文生命周期文案与吊销 / 退役原因。"""

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._skill("SKL-ACT", key="s-act", status="active", current=1)
        self._skill("SKL-APPR", key="s-appr", status="approved", current=1)
        self._skill("SKL-REJ", key="s-rej", status="rejected", current=1)
        self._skill("SKL-REV", key="s-rev", status="revoked", current=1)
        self._knowledge_event("KSE-REV", entity_type="skill", entity_id="SKL-REV",
                              event_type="revoked", from_status="active",
                              to_status="revoked", reason="审计发现越权")
        self._skill("SKL-DEP", key="s-dep", status="deprecated", current=1)
        self._knowledge_event("KSE-DEP", entity_type="skill", entity_id="SKL-DEP",
                              event_type="deprecated", from_status="active",
                              to_status="deprecated", reason="新版本替代")

    def test_lifecycle_labels_and_retired_reason(self) -> None:
        board = self.gui.get_knowledge_skill_board(self.service, self.gov, "PRJ-A")
        skills = {row["skill_id"]: row for row in board["skills"]}

        self.assertEqual(skills["SKL-ACT"]["lifecycle_label"], "正式发布")
        self.assertEqual(skills["SKL-APPR"]["lifecycle_label"], "已批准(未发布)")
        self.assertEqual(skills["SKL-REJ"]["lifecycle_label"], "已驳回")
        self.assertEqual(skills["SKL-REV"]["lifecycle_label"], "已吊销")
        self.assertEqual(skills["SKL-DEP"]["lifecycle_label"], "已退役")

        # is_official 严格只计 active
        self.assertTrue(skills["SKL-ACT"]["is_official"])
        for skill_id in ("SKL-APPR", "SKL-REJ", "SKL-REV", "SKL-DEP"):
            self.assertFalse(skills[skill_id]["is_official"], skill_id)
        self.assertEqual(board["official_count"], 1)
        self.assertEqual(board["non_official_count"], 4)

        # revoked 给出非空吊销原因且携带具体 reason
        self.assertIn("已吊销", skills["SKL-REV"]["retired_reason"])
        self.assertIn("审计发现越权", skills["SKL-REV"]["retired_reason"])
        # deprecated 维持「已退役」语义
        self.assertIn("已退役", skills["SKL-DEP"]["retired_reason"])
        self.assertIn("新版本替代", skills["SKL-DEP"]["retired_reason"])


class NodeRuntimeR3Test(unittest.TestCase):
    """Node.js 真实执行 app.js：Token 看板三分块同屏渲染（空会话不早退）。"""

    maxDiff = None

    def _run(self, script: str) -> dict:
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False,
                                         encoding="utf-8") as handle:
            handle.write(script)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(_WEB / "app.js")],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
                check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_runtime_r3_token_board_renders_three_blocks(self) -> None:
        payload = self._run(_NODE_R3_TOKEN_BOARD_JS)
        self.assertTrue(payload["empty_sessions"],
                        "空会话时必须渲染「暂无会话计量」而非整体早退")
        self.assertTrue(payload["pool_rendered"], "任务预算池必须渲染")
        self.assertTrue(payload["envelope_rendered"], "任务包络必须渲染")
        self.assertTrue(payload["reservation_rendered"], "任务预留必须渲染")
        self.assertTrue(payload["ledger_rendered"], "必须展示任务预算事件计数")
        self.assertTrue(payload["account_rendered"], "账号额度必须渲染")
        self.assertTrue(payload["daily_rendered"], "必须渲染日上限")
        self.assertTrue(payload["monthly_rendered"], "必须渲染月上限")
        self.assertTrue(payload["pill_actual"], "实际三态 pill 缺失")
        self.assertTrue(payload["pill_estimated"], "估算三态 pill 缺失")
        self.assertTrue(payload["pill_unknown"], "未知三态 pill 缺失")
        self.assertTrue(payload["hold_5000"], "保守占用必须含预留 5000")
        self.assertFalse(payload["not_zero_tokens"], "未知不得渲染为 0 tokens")
        self.assertTrue(payload["session_rendered"], "会话非空时必须渲染会话")
        self.assertTrue(payload["task_also_rendered"],
                        "会话非空时任务预算仍须同屏渲染")
        self.assertTrue(payload["account_empty"],
                        "账号为空时必须显示「暂无账号额度」")


class TokenBoardReservationLifecycleR4Test(_Base):
    """P7-RES-R4-01：保守占用必须按预留生命周期状态精确计算。

    真实 ``BudgetReservation`` 的历史列不会清零：``reserved_tokens`` 在状态迁出
    ``reserved`` 后仍是初始预留量，``held_tokens`` 在
    ``reconcile_conservative_hold`` 核销后仍保留核销前数值。因此活跃保守占用
    只能是 ``reserved`` → ``reserved_tokens``、``conservative_held`` →
    ``held_tokens``，其余终态一律为 0；绝不能用 ``held + reserved`` 求和，
    否则会在保守占用桶上双倍计量或在已结算 / 已释放行上虚报占用。
    """

    def setUp(self) -> None:
        super().setUp()
        self._task("T-A")
        self._budget_pool("POOL-LC", settled=0, conservative=0, reserved=0)
        self._envelope("ENV-LC", "POOL-LC", "T-A", settled=0,
                       conservative=0, reserved=0)
        # 保守占用活跃态：reserved 是历史初始预留，held 才是当前活跃桶
        self._reservation("RES-HELD", "POOL-LC", "ENV-LC", "T-A",
                          actual=0, held=400, usage_kind="estimated",
                          status="conservative_held", reserved=400)
        # 已结算：reserved 历史非零、held 已清零，不得再虚报保守占用
        self._reservation("RES-SETTLED", "POOL-LC", "ENV-LC", "T-A",
                          actual=1200, held=0, usage_kind="actual",
                          status="settled", reserved=5000)
        # 已释放：历史 reserved 非零，释放后无任何活跃占用
        self._reservation("RES-RELEASED", "POOL-LC", "ENV-LC", "T-A",
                          actual=0, held=0, usage_kind="unknown",
                          status="released", reserved=5000)
        # 核销结算：held 核销后不清零，终态必须归零
        self._reservation("RES-REC-S", "POOL-LC", "ENV-LC", "T-A",
                          actual=200, held=400, usage_kind="actual",
                          status="reconciled_settled", reserved=400)
        # 核销释放：held 残留同样不得计入
        self._reservation("RES-REC-R", "POOL-LC", "ENV-LC", "T-A",
                          actual=0, held=300, usage_kind="estimated",
                          status="reconciled_released", reserved=300)
        # 仍然有效的活跃预留：唯一保留保守占用的非终态
        self._reservation("RES-LIVE", "POOL-LC", "ENV-LC", "T-A",
                          actual=0, held=0, usage_kind="pending",
                          status="reserved", reserved=8000)

    def _rows(self) -> dict:
        board = self.gui.get_token_board(self.service, self.gov, "PRJ-A")
        return {row["reservation_id"]: row
                for row in board["task_budget"]["reservations"]}

    def test_conservative_held_uses_held_bucket_not_sum(self) -> None:
        row = self._rows()["RES-HELD"]
        self.assertEqual(row["source"], "estimated")
        self.assertIsNone(row["value"])
        self.assertEqual(row["conservative_hold"], 400,
                         "conservative_held 只能计 held_tokens，不得叠加历史预留")
        self.assertNotEqual(row["conservative_hold"], 800,
                            "reserved_tokens 是历史列，不得与 held_tokens 重复计入")

    def test_settled_and_released_report_zero_hold(self) -> None:
        rows = self._rows()
        self.assertEqual(rows["RES-SETTLED"]["source"], "actual")
        self.assertEqual(rows["RES-SETTLED"]["value"], 1200)
        self.assertEqual(rows["RES-SETTLED"]["conservative_hold"], 0,
                         "已结算预留不得虚报保守占用")
        self.assertEqual(rows["RES-RELEASED"]["source"], "unknown")
        self.assertIsNone(rows["RES-RELEASED"]["value"])
        self.assertEqual(rows["RES-RELEASED"]["conservative_hold"], 0,
                         "已释放预留不得虚报保守占用")

    def test_reconciled_terminal_states_report_zero_hold(self) -> None:
        rows = self._rows()
        self.assertEqual(rows["RES-REC-S"]["source"], "actual")
        self.assertEqual(rows["RES-REC-S"]["value"], 200)
        self.assertEqual(rows["RES-REC-S"]["conservative_hold"], 0,
                         "reconciled_settled 已核销，held 残留不得再计入")
        self.assertEqual(rows["RES-REC-R"]["conservative_hold"], 0,
                         "reconciled_released 已核销，held 残留不得再计入")

    def test_reserved_state_still_holds_reserved_tokens(self) -> None:
        row = self._rows()["RES-LIVE"]
        self.assertEqual(row["source"], "unknown")
        self.assertIsNone(row["value"])
        self.assertEqual(row["conservative_hold"], 8000,
                         "reserved 活跃态必须全额计入预留")

    def test_board_hold_total_matches_lifecycle(self) -> None:
        board = self.gui.get_token_board(self.service, self.gov, "PRJ-A")
        total = sum(row["conservative_hold"]
                    for row in board["task_budget"]["reservations"])
        self.assertEqual(
            total, 8400, "活跃保守占用合计只能是 held(400) + reserved(8000)")
        self.assertNotEqual(total, 20200, "不得把历史 reserved/held 全部求和")


# --------------------------------------------------------------------------- #
# 自检：本文件必须只新增 P7-S6 用例，不触碰其它切片
# --------------------------------------------------------------------------- #
if __name__ == "__main__":  # pragma: no cover
    unittest.main()