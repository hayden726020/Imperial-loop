"""Phase 7 P7-S4 TDD 验收：任务中台（六维状态/我的优先/权威角标）与任务图/任务边。

覆盖冻结契约 §5.2 用例编号：
- ``P7-TASK-POS-01`` 我的任务优先排序（本人发起/负责/参与置前，组内 updated_at DESC, id ASC）
- ``P7-TASK-POS-02`` 任务图父子/并行/返工/依赖来自真实账本（节点+边+revisions）
- ``P7-TASK-NEG-01`` 任务边成环 ``task_link_cycle`` 422，零落库
- ``P7-TASK-NEG-02`` 深度上限 8 ``task_link_depth_exceeded`` 422，零落库（末尾追加 + 中间串联）
- ``P7-TASK-NEG-03`` 三视图版本不一致：前端统一一致性检查切 ``state-stale``、以服务端为准

另含：项目隔离 404、受限测试员 404、防探测统一 404、Mandate 覆盖、幂等回放/冲突、
六维状态独立、未验收不标已交付、Schema 校验、静态前端契约 8 个 testid 与禁用词红线。

全部临时库 ``tempfile`` 隔离、零仓库写入；HTTP 路由类单独分列（沙箱拒绝 loopback 时如实标注）。
"""
from __future__ import annotations

import importlib
import json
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

_TS = "2026-12-14T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_WEB = Path(__file__).resolve().parents[1] / "control_plane" / "web"
_SIX_DIM = (
    "lifecycle_status", "execution_status", "test_status",
    "merge_status", "build_status", "release_status", "acceptance_status",
)


def _exec(db_path: Path, sql: str, params: tuple = ()) -> None:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _count(db_path: Path, sql: str, params: tuple = ()) -> int:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else 0
    finally:
        conn.close()


def _task(db_path: Path, tid: str, *, project: str = "PRJ-A", creator: str = "AGT-DEV",
          initiator: str | None = None, owner: str | None = None,
          lifecycle: str = "draft", execution: str = "pending", test: str = "pending",
          merge: str = "not_applicable", build: str = "not_applicable",
          release: str = "not_applicable", acceptance: str = "pending",
          priority: str = "P2", band: str = "normal", revision_no: int = 1,
          revision_id: str | None = None, cancellation: str = "none",
          created_at: str = _TS, updated_at: str = _TS) -> None:
    _exec(
        db_path,
        "INSERT INTO tasks (id, project_id, title, goal, priority, difficulty, "
        "lifecycle_status, execution_status, test_status, merge_status, build_status, "
        "release_status, acceptance_status, created_by, owner_actor_id, cancellation_state, "
        "priority_band, target_merge_risk, target_release_risk, initiator_id, current_owner_id, "
        "origin_type, owner_version, current_revision_id, current_revision_no, version, "
        "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, project, f"标题-{tid}", f"目标-{tid}", priority, "D2",
         lifecycle, execution, test, merge, build, release, acceptance,
         creator, owner or creator, cancellation, band, "M1", "R0",
         initiator or creator, owner or creator, "human", 1,
         revision_id or f"REV-{tid}-{revision_no}", revision_no, 1, created_at, updated_at),
    )


def _revision(db_path: Path, rid: str, tid: str, no: int, *, creator: str = "AGT-DEV",
              created_at: str = _TS) -> None:
    _exec(
        db_path,
        "INSERT INTO task_revisions (id, task_id, revision_no, title, goal, constraints_json, "
        "acceptance_json, created_by, created_at, content_hash) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (rid, tid, no, f"rev-{no}", "goal", json.dumps([]), json.dumps([]),
         creator, created_at, ("c" * 64)),
    )


def _link(db_path: Path, lid: str, parent: str, child: str, kind: str,
          *, project: str = "PRJ-A", creator: str = "AGT-DEV") -> None:
    _exec(
        db_path,
        "INSERT INTO task_links (link_id, project_id, parent_task_id, child_task_id, "
        "link_kind, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
        (lid, project, parent, child, kind, creator, _TS),
    )


def _seed(db_path: Path) -> None:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES
              ('AGT-GOV','Gov','human','supreme_governor','active','supreme_governor',NULL,'{_TS}','{_TS}',1),
              ('AGT-DEV','Dev','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
              ('AGT-TEST','Test','human','tester','active','tester',NULL,'{_TS}','{_TS}',1),
              ('AGT-WRK','Wrk','agent','worker_service','active','worker_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-AGT','Ag','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-OTHER','Out','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
              ('AGT-RT','RT','human','developer','active','developer',NULL,'{_TS}','{_TS}',1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A','A','','active','{_TS}','{_TS}',1),
              ('PRJ-B','B','','active','{_TS}','{_TS}',1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A','AGT-DEV','developer','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-TEST','tester','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-WRK','worker_service','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-AGT','agent_service','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-RT','tester','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-OTHER','developer','AGT-GOV','{_TS}');
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind, agent_identity_id, roster_id,
               allowed_actions_json, allowed_tools_json, allowed_executors_json,
               allowed_path_prefixes_json, max_concurrent_instances, status,
               created_by, created_at, updated_at, version)
            VALUES
              ('PROF-DEV','PRJ-A','dev','开发','coder','AGT-DEV',NULL,'[]','[]','[]','[]',1,'active','AGT-GOV','{_TS}','{_TS}',1),
              ('PROF-AGT','PRJ-A','agent_router','路由','router','AGT-AGT',NULL,'[]','[]','[]','[]',1,'active','AGT-GOV','{_TS}','{_TS}',1);
            """
        )
        conn.commit()
    finally:
        conn.close()


class _Base(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s4-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "task.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self._seed_tasks()
        self.service = LedgerService(self.database)
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.agent = ActorContext("AGT-AGT", AGENT, "Ag")
        self.other = ActorContext("AGT-OTHER", DEVELOPER, "Out")
        self.rt = ActorContext("AGT-RT", DEVELOPER, "RT")
        self.gui = importlib.import_module("control_plane.gui_views")
        self.tg = importlib.import_module("control_plane.task_graph")
        self.schemas = importlib.import_module("control_plane.schemas")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    # ---- 任务数据种子 ----
    def _seed_tasks(self) -> None:
        db = self.db_path
        # 任务中台：我的任务 / 他人任务 / 权威角标
        _task(db, "TASK-MINE1", creator="AGT-DEV", initiator="AGT-DEV", owner="AGT-DEV",
              lifecycle="running", priority="P1", band="urgent",
              updated_at="2026-12-14T03:00:00+00:00")
        _revision(db, "REV-TASK-MINE1-1", "TASK-MINE1", 1)
        _task(db, "TASK-MINE2", creator="AGT-AGT", initiator="AGT-AGT", owner="AGT-DEV",
              lifecycle="merged", merge="merged", priority="P2", band="normal",
              updated_at="2026-12-14T02:00:00+00:00")
        _task(db, "TASK-OTHER", creator="AGT-GOV", initiator="AGT-GOV", owner="AGT-AGT",
              lifecycle="draft", priority="P3", band="background",
              updated_at="2026-12-14T05:00:00+00:00")
        _task(db, "TASK-DELIVERED", creator="AGT-DEV", owner="AGT-DEV",
              lifecycle="merged", merge="merged", acceptance="passed",
              updated_at="2026-12-14T04:00:00+00:00")
        _task(db, "TASK-UNACCEPT", creator="AGT-DEV", owner="AGT-DEV",
              lifecycle="awaiting_acceptance", acceptance="pending",
              updated_at="2026-12-14T01:00:00+00:00")
        # 权威角标：已验收且已合并（TASK-DELIVERED）
        _exec(db, "INSERT INTO acceptance_reviews (id, project_id, task_id, revision_id, "
              "revision_no, attempt_id, base_sha, head_sha, branch_name, reviewer_actor_id, "
              "developer_actor_id, verdict, commands_json, failure_reason, rework_round, "
              "max_rework_rounds, evidence_sha256, idempotency_key, created_at) VALUES "
              "('AR-1','PRJ-A','TASK-DELIVERED','REV-TASK-DELIVERED-1',1,'ATT-1',?,?,?,"
              "'AGT-GOV','AGT-DEV','passed','[]','',0,3,?,'ar-1',?)",
              ("a" * 40, "b" * 40, "feat/x", "e" * 64, _TS))
        _exec(db, "INSERT INTO git_deliveries (id, project_id, task_id, revision_id, "
              "revision_no, attempt_id, base_sha, head_sha, branch_name, worktree_ref, "
              "changed_files_json, diff_summary, submitted_by, delivery_sha256, "
              "idempotency_key, created_at) VALUES "
              "('GD-1','PRJ-A','TASK-DELIVERED','REV-TASK-DELIVERED-1',1,'ATT-1',?,?,?,?,"
              "'[]','diff','AGT-DEV',?,'gd-1',?)",
              ("a" * 40, "b" * 40, "feat/x", "wt", "d" * 64, _TS))
        _exec(db, "INSERT INTO merge_records (id, project_id, task_id, revision_id, revision_no, "
              "delivery_id, merge_level, target_branch, expected_base_sha, head_sha, merge_sha, "
              "xingbu_review_ref, xingbu_verdict, ci_check_summary, merged_by, merge_sha256, "
              "idempotency_key, created_at) VALUES "
              "('MR-1','PRJ-A','TASK-DELIVERED','REV-TASK-DELIVERED-1',1,'GD-1','M1','main',"
              "?,?,?,'XV-1','passed','ci', 'AGT-GOV',?,'mr-1',?)",
              ("a" * 40, "b" * 40, "c" * 40, "f" * 64, _TS))
        # 未验收提交（仅 GitDelivery，未通过验收）
        _exec(db, "INSERT INTO git_deliveries (id, project_id, task_id, revision_id, "
              "revision_no, attempt_id, base_sha, head_sha, branch_name, worktree_ref, "
              "changed_files_json, diff_summary, submitted_by, delivery_sha256, "
              "idempotency_key, created_at) VALUES "
              "('GD-2','PRJ-A','TASK-UNACCEPT','REV-TASK-UNACCEPT-1',1,'ATT-2',?,?,?,?,"
              "'[]','diff','AGT-DEV',?,'gd-2',?)",
              ("a" * 40, "b" * 40, "feat/y", "wt", "d" * 64, _TS))

        # 任务图：根 + 子/依赖/返工，历史 Revision 不覆盖当前
        _task(db, "TASK-ROOT", creator="AGT-DEV", owner="AGT-DEV", lifecycle="running",
              revision_no=2, revision_id="REV-TASK-ROOT-2")
        _revision(db, "REV-TASK-ROOT-1", "TASK-ROOT", 1)
        _revision(db, "REV-TASK-ROOT-2", "TASK-ROOT", 2)
        _task(db, "TASK-CHILD1", creator="AGT-DEV", lifecycle="ready")
        _task(db, "TASK-CHILD2", creator="AGT-DEV", lifecycle="running")
        _task(db, "TASK-GRAND", creator="AGT-DEV", lifecycle="ready")
        _link(db, "TL-ROOT-C1", "TASK-ROOT", "TASK-CHILD1", "subtask")
        _link(db, "TL-ROOT-C2", "TASK-ROOT", "TASK-CHILD2", "dependency")
        _link(db, "TL-C2-G", "TASK-CHILD2", "TASK-GRAND", "rework")
        # 关联 attempt / instance / delegation / handoff，供任务图节点与边
        _exec(db, "INSERT INTO agent_instances (id, project_id, profile_id, node_id, "
              "daemon_instance_id, bound_task_id, lifecycle_status, created_by, created_at, "
              "updated_at, version) VALUES "
              "('AI-DEV','PRJ-A','PROF-DEV','W-DEV','WI-DEV','TASK-ROOT','running','AGT-DEV',?,?,1)",
              (_TS, _TS))
        _exec(db, "INSERT INTO execution_attempts (id, task_id, revision_id, worker_id, agent_id, "
              "agent_instance_id, status, attempt_no, fencing_token, evidence_json, "
              "idempotency_key, created_at) VALUES "
              "('EA-ROOT','TASK-ROOT','REV-TASK-ROOT-2','W-DEV','AGT-DEV','AI-DEV','succeeded',"
              "1,5,'{}','ea-root',?)", (_TS,))
        _exec(db, "INSERT INTO delegation_records (delegation_id, project_id, task_id, revision_id, "
              "parent_instance_id, child_instance_id, parent_mandate_id, child_mandate_id, depth, "
              "status, decision_sha256, idempotency_key, created_by, created_at, version) VALUES "
              "('DLG-1','PRJ-A','TASK-ROOT','REV-TASK-ROOT-2','AI-DEV','AI-DEV','M-P','M-C',1,"
              "'granted',?, 'dlg-1','AGT-DEV',?,1)", ("9" * 64, _TS))
        _exec(db, "INSERT INTO lease_handoffs (id, project_id, task_id, revision_id, "
              "from_attempt_id, from_fencing_token, to_lease_id, to_attempt_id, to_fencing_token, "
              "handoff_reason, handed_off_at, created_by) VALUES "
              "('LH-1','PRJ-A','TASK-ROOT','REV-TASK-ROOT-2','EA-ROOT',5,'L-2','EA-ROOT2',6,"
              "'lease_expired',?, 'AGT-DEV')", (_TS,))
        # 引用图：event_references + memory_references（含 personal_private 工件）
        _exec(db, "INSERT INTO event_references (ref_id, project_id, source_event_id, "
              "source_object_type, source_object_id, target_object_type, target_object_id, "
              "relation, created_at) VALUES "
              "('ER-1','PRJ-A',NULL,'task','TASK-ROOT','event','EVT-LINKED','evidence',?),"
              "('ER-2','PRJ-A',NULL,'task','TASK-ROOT','task','TASK-CHILD1','task',?)",
              (_TS, _TS))
        _exec(db, "INSERT INTO memory_artifacts (artifact_id, project_id, artifact_kind, "
              "storage_mode, storage_ref, storage_sha256, raw_preserved, byte_size, "
              "measurement_kind, visibility_scope, retention_class, credential_scan, "
              "idempotency_key, created_by, created_at, version) VALUES "
              "('ART-PRIV','PRJ-A','raw','inline','inline:priv',?,1,5,'unknown',"
              "'personal_private','project','clean','art-priv','AGT-DEV',?,1),"
              "('ART-PUB','PRJ-A','raw','inline','inline:pub',?,1,5,'unknown',"
              "'project_internal','project','clean','art-pub','AGT-GOV',?,1),"
              "('ART-DECOY','PRJ-A','raw','inline','inline:dec',?,1,5,'unknown',"
              "'project_internal','project','clean','art-dec','AGT-GOV',?,1)",
              ("a" * 64, _TS, "a" * 64, _TS, "a" * 64, _TS))
        _exec(db, "INSERT INTO memory_references (mem_ref_id, project_id, source_artifact_id, "
              "target_object_type, target_object_id, relation, created_at) VALUES "
              "('MR-1','PRJ-A','ART-PRIV','task','TASK-ROOT','derived_from',?),"
              "('MR-PUB','PRJ-A','ART-PUB','task','TASK-CHILD1','derived_from',?),"
              "('MR-DECOY','PRJ-A','ART-DECOY','task','TASK-OTHER','derived_from',?)",
              (_TS, _TS, _TS))
        _exec(db, "INSERT INTO event_references (ref_id, project_id, source_event_id, "
              "source_object_type, source_object_id, target_object_type, target_object_id, "
              "relation, created_at) VALUES "
              "('ER-DECOY','PRJ-A',NULL,'task','TASK-MINE1','event','EVT-OUT','task',?)",
              (_TS,))
        # 门禁事件（验收 / 合并）：绑定子图内任务 TASK-CHILD1，供 gate 节点/门禁边投影
        _exec(db, "INSERT INTO acceptance_reviews (id, project_id, task_id, revision_id, "
              "revision_no, attempt_id, base_sha, head_sha, branch_name, reviewer_actor_id, "
              "developer_actor_id, verdict, commands_json, failure_reason, rework_round, "
              "max_rework_rounds, evidence_sha256, idempotency_key, created_at) VALUES "
              "('AR-GATE','PRJ-A','TASK-CHILD1','REV-TASK-CHILD1-1',1,'ATT-G1',?,?,?"
              ",'AGT-GOV','AGT-DEV','passed','[]','',0,3,?,'ar-gate',?)",
              ("a" * 40, "b" * 40, "feat/g", "e" * 64, _TS))
        _exec(db, "INSERT INTO merge_records (id, project_id, task_id, revision_id, revision_no, "
              "delivery_id, merge_level, target_branch, expected_base_sha, head_sha, merge_sha, "
              "xingbu_review_ref, xingbu_verdict, ci_check_summary, merged_by, merge_sha256, "
              "idempotency_key, created_at) VALUES "
              "('MR-GATE','PRJ-A','TASK-CHILD1','REV-TASK-CHILD1-1',1,'GD-GATE','M1','main',"
              "?,?,?,'XV-G','passed','ci','AGT-GOV',?,'mr-gate',?)",
              ("a" * 40, "b" * 40, "c" * 40, "f" * 64, _TS))
        # 同 actor 第二个 active Profile，供 Mandate 多 Profile 匹配
        _exec(db, "INSERT INTO agent_profiles (id, project_id, profile_key, display_name, "
              "role_kind, agent_identity_id, roster_id, allowed_actions_json, allowed_tools_json, "
              "allowed_executors_json, allowed_path_prefixes_json, max_concurrent_instances, "
              "status, created_by, created_at, updated_at, version) VALUES "
              "('PROF-AGT-B','PRJ-A','agent_router_b','路由B','router','AGT-AGT',NULL,"
              "'[]','[]','[]','[]',1,'active','AGT-GOV',?,?,1)", (_TS, _TS))
        # 旧 Revision 验收通过、当前 Revision 尚未验收的任务（当前 r2 未验收）
        _task(db, "TASK-OLDREV", creator="AGT-DEV", owner="AGT-DEV",
              lifecycle="merged", merge="merged", acceptance="passed",
              revision_no=2, revision_id="REV-TASK-OLDREV-2",
              updated_at="2026-12-14T00:30:00+00:00")
        _revision(db, "REV-TASK-OLDREV-1", "TASK-OLDREV", 1)
        _revision(db, "REV-TASK-OLDREV-2", "TASK-OLDREV", 2)
        _exec(db, "INSERT INTO acceptance_reviews (id, project_id, task_id, revision_id, "
              "revision_no, attempt_id, base_sha, head_sha, branch_name, reviewer_actor_id, "
              "developer_actor_id, verdict, commands_json, failure_reason, rework_round, "
              "max_rework_rounds, evidence_sha256, idempotency_key, created_at) VALUES "
              "('AR-OLD','PRJ-A','TASK-OLDREV','REV-TASK-OLDREV-1',1,'ATT-O',?,?,?"
              ",'AGT-GOV','AGT-DEV','passed','[]','',0,3,?,'ar-old',?)",
              ("a" * 40, "b" * 40, "feat/o", "e" * 64, _TS))
        _exec(db, "INSERT INTO merge_records (id, project_id, task_id, revision_id, revision_no, "
              "delivery_id, merge_level, target_branch, expected_base_sha, head_sha, merge_sha, "
              "xingbu_review_ref, xingbu_verdict, ci_check_summary, merged_by, merge_sha256, "
              "idempotency_key, created_at) VALUES "
              "('MR-OLD','PRJ-A','TASK-OLDREV','REV-TASK-OLDREV-1',1,'GD-OLD','M1','main',"
              "?,?,?,'XV-O','passed','ci','AGT-GOV',?,'mr-old',?)",
              ("a" * 40, "b" * 40, "c" * 40, "f" * 64, _TS))
        # 第二个 attempt（handoff 目标），避免 handoff 边产生悬空端点
        _exec(db, "INSERT INTO execution_attempts (id, task_id, revision_id, worker_id, agent_id, "
              "agent_instance_id, status, attempt_no, fencing_token, evidence_json, "
              "idempotency_key, created_at) VALUES "
              "('EA-ROOT2','TASK-ROOT','REV-TASK-ROOT-2','W-DEV','AGT-DEV','AI-DEV','succeeded',"
              "2,6,'{}','ea-root2',?)", (_TS,))
        # 深度链任务 DEP0..DEP8 与中间串联 MID-P0..P4 / MID-C0..C4
        for i in range(9):
            _task(db, f"DEP{i}", creator="AGT-DEV", lifecycle="ready")
        for i in range(5):
            _task(db, f"MIDP{i}", creator="AGT-DEV", lifecycle="ready")
            _task(db, f"MIDC{i}", creator="AGT-DEV", lifecycle="ready")
        _task(db, "TASK-LINK-TARGET", creator="AGT-DEV", lifecycle="ready")
        _task(db, "TASK-CROSS", project="PRJ-B", creator="AGT-OTHER", lifecycle="ready")

    # ---- 便捷调用 ----
    def _board(self, actor=None, project="PRJ-A", **kw):
        return self.gui.get_task_board(self.service, actor or self.dev, project, **kw)

    def _link_create(self, actor, task_id, child, kind="subtask", *, key="lk-1"):
        return self.tg.create_task_link(
            self.service, actor, task_id,
            payload={"child_task_id": child, "link_kind": kind},
            idempotency_key=key)


class TaskBoardTest(_Base):
    def test_pos01_my_tasks_first_then_updated_desc_id_asc(self) -> None:
        board = self._board(self.dev)
        ids = [t["task_id"] for t in board["tasks"]]
        # 我的任务（MINE1/MINE2/DELIVERED/UNACCEPT 均与 dev 相关）置前，OTHER 非我任务在后
        self.assertIn("TASK-MINE1", ids)
        self.assertIn("TASK-MINE2", ids)
        self.assertIn("TASK-OTHER", ids)
        first_other = ids.index("TASK-OTHER")
        for mine in ("TASK-MINE1", "TASK-MINE2"):
            self.assertLess(ids.index(mine), first_other)
        # 组内 updated_at DESC：MINE1(03:00) 先于 MINE2(02:00)
        self.assertLess(ids.index("TASK-MINE1"), ids.index("TASK-MINE2"))
        # is_mine 标志
        by_id = {t["task_id"]: t for t in board["tasks"]}
        self.assertTrue(by_id["TASK-MINE1"]["is_mine"])
        self.assertFalse(by_id["TASK-OTHER"]["is_mine"])

    def test_six_dim_status_independent(self) -> None:
        board = self._board(self.dev)
        task = {t["task_id"]: t for t in board["tasks"]}["TASK-MINE2"]
        for field in _SIX_DIM:
            self.assertIn(field, task)
        self.assertEqual(task["lifecycle_status"], "merged")
        self.assertEqual(task["merge_status"], "merged")
        self.assertEqual(task["execution_status"], "pending")
        self.assertEqual(task["cancellation_state"], "none")
        # 关键元字段
        for field in ("task_id", "project_id", "title", "priority", "priority_band",
                      "difficulty", "current_revision_no", "current_revision_id",
                      "version", "created_at", "updated_at", "revisions",
                      "acceptance_passed", "is_delivered", "has_unaccepted_delivery"):
            self.assertIn(field, task)

    def test_authoritative_badges_no_false_delivered(self) -> None:
        board = self._board(self.dev)
        by_id = {t["task_id"]: t for t in board["tasks"]}
        delivered = by_id["TASK-DELIVERED"]
        self.assertTrue(delivered["acceptance_passed"])
        self.assertTrue(delivered["is_delivered"])
        self.assertFalse(delivered["has_unaccepted_delivery"])
        unaccept = by_id["TASK-UNACCEPT"]
        self.assertFalse(unaccept["acceptance_passed"])
        self.assertFalse(unaccept["is_delivered"])  # 未验收绝不标已交付
        self.assertTrue(unaccept["has_unaccepted_delivery"])

    def test_revisions_history_does_not_override_current(self) -> None:
        board = self._board(self.dev)
        root = {t["task_id"]: t for t in board["tasks"]}["TASK-ROOT"]
        self.assertEqual(root["current_revision_no"], 2)
        nos = sorted(r["revision_no"] for r in root["revisions"])
        self.assertEqual(nos, [1, 2])  # 旧 Revision 可查

    def test_restricted_tester_narrowed_empty(self) -> None:
        board = self._board(self.tester)  # 全局 TESTER + PRJ-A role tester
        self.assertTrue(board.get("restricted_scope"))
        self.assertEqual(board["tasks"], [])
        self.assertEqual(board["total"], 0)
        self.assertEqual(board["my_task_count"], 0)
        self.assertEqual(board["project_id"], "PRJ-A")

    def test_project_isolation_404(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self._board(self.other, project="PRJ-A")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(DomainError) as ctx2:
            self._board(self.dev, project="PRJ-ZZZ")
        self.assertEqual(ctx2.exception.code, "project_not_found")

    def test_filters_member_profile_priority_status_time(self) -> None:
        # member_id
        by_member = self._board(self.dev, member_id="AGT-DEV")
        ids = {t["task_id"] for t in by_member["tasks"]}
        self.assertIn("TASK-MINE1", ids)
        self.assertNotIn("TASK-OTHER", ids)
        # priority（匹配 priority 或 priority_band）
        by_pri = self._board(self.dev, priority="P1")
        self.assertIn("TASK-MINE1", {t["task_id"] for t in by_pri["tasks"]})
        by_band = self._board(self.dev, priority="background")
        self.assertIn("TASK-OTHER", {t["task_id"] for t in by_band["tasks"]})
        # status
        by_status = self._board(self.dev, status="running")
        for t in by_status["tasks"]:
            self.assertEqual(t["lifecycle_status"], "running")
        # time 范围
        by_time = self._board(self.dev, time_from="2026-12-14T02:30:00+00:00",
                              time_to="2026-12-14T03:30:00+00:00")
        tids = {t["task_id"] for t in by_time["tasks"]}
        self.assertIn("TASK-MINE1", tids)
        self.assertNotIn("TASK-OTHER", tids)
        # profile_id（经 agent_instances/agent_profiles 关联 AGT-DEV 参与者）
        by_profile = self._board(self.dev, profile_id="PROF-DEV")
        self.assertIn("TASK-MINE1", {t["task_id"] for t in by_profile["tasks"]})
        # 分页
        page = self._board(self.dev, limit=1, offset=0)
        self.assertEqual(len(page["tasks"]), 1)
        self.assertGreater(page["total"], 1)
        beyond = self._board(self.dev, limit=1, offset=9999)
        self.assertEqual(beyond["tasks"], [])

    def test_filter_validation_422(self) -> None:
        for kwargs in ({"limit": 0}, {"limit": 201}, {"offset": -1},
                       {"time_from": "not-a-date"},
                       {"time_from": "2026-12-14T05:00:00+00:00",
                        "time_to": "2026-12-14T01:00:00+00:00"}):
            with self.assertRaises(DomainError) as ctx:
                self._board(self.dev, **kwargs)
            self.assertEqual(ctx.exception.status_code, 422, kwargs)
            self.assertEqual(ctx.exception.code, "validation_error", kwargs)

    def test_time_z_suffix_and_naive_aware(self) -> None:
        # Z 后缀（UTC）：不得因 tz 解析抛 TypeError/500
        z = self._board(self.dev, time_from="2026-12-14T02:30:00Z",
                        time_to="2026-12-14T03:30:00Z")
        z_ids = {t["task_id"] for t in z["tasks"]}
        self.assertIn("TASK-MINE1", z_ids)
        self.assertNotIn("TASK-OTHER", z_ids)
        # naive（无时区）与 aware（+00:00）存储混用：统一按 UTC 归一化，不得崩溃
        naive = self._board(self.dev, time_from="2026-12-14T02:30:00",
                            time_to="2026-12-14T03:30:00")
        n_ids = {t["task_id"] for t in naive["tasks"]}
        self.assertIn("TASK-MINE1", n_ids)
        self.assertNotIn("TASK-OTHER", n_ids)

    def test_param_type_validation_422(self) -> None:
        # 服务层双重校验：非 None 时必须为 str 且不超长，否则 422
        for kwargs in ({"member_id": 123}, {"profile_id": ["x"]},
                       {"priority": "P" * 33}, {"status": "s" * 65}):
            with self.assertRaises(DomainError) as ctx:
                self._board(self.dev, **kwargs)
            self.assertEqual(ctx.exception.code, "validation_error", kwargs)
            self.assertEqual(ctx.exception.status_code, 422, kwargs)

    def test_old_revision_acceptance_not_marking_current_delivered(self) -> None:
        board = self._board(self.dev)
        row = {t["task_id"]: t for t in board["tasks"]}.get("TASK-OLDREV")
        self.assertIsNotNone(row)
        # 旧 Revision 的验收通过记录绝不把未验收的新 Revision 标成已交付
        self.assertFalse(row["acceptance_passed"])
        self.assertFalse(row["is_delivered"])


class TaskGraphTest(_Base):
    def test_pos02_graph_nodes_edges_from_ledger(self) -> None:
        graph = self.tg.get_task_graph(self.service, self.dev, "TASK-ROOT")
        self.assertEqual(graph["root_task_id"], "TASK-ROOT")
        self.assertEqual(graph["project_id"], "PRJ-A")
        self.assertEqual(graph["max_depth"], 4)
        key = graph["root_consistency_key"]
        self.assertEqual(key["task_id"], "TASK-ROOT")
        self.assertEqual(key["current_revision_no"], 2)
        self.assertEqual(key["lifecycle_status"], "running")
        node_ids = {n["node_id"] for n in graph["nodes"]}
        for tid in ("TASK-ROOT", "TASK-CHILD1", "TASK-CHILD2", "TASK-GRAND"):
            self.assertIn(f"task:{tid}", node_ids)
        kinds = {(e["source"], e["target"], e.get("link_kind")) for e in graph["edges"]
                 if e.get("link_kind")}
        self.assertIn(("task:TASK-ROOT", "task:TASK-CHILD1", "subtask"), kinds)
        self.assertIn(("task:TASK-ROOT", "task:TASK-CHILD2", "dependency"), kinds)
        self.assertIn(("task:TASK-CHILD2", "task:TASK-GRAND", "rework"), kinds)
        # 关联真实账本节点（attempt）
        node_types = {n["node_type"] for n in graph["nodes"]}
        self.assertIn("attempt", node_types)
        edge_kinds = {e["edge_kind"] for e in graph["edges"]}
        self.assertIn("delegation", edge_kinds)
        self.assertIn("handoff", edge_kinds)
        # revisions 根任务历史
        self.assertEqual(sorted(r["revision_no"] for r in graph["revisions"]), [1, 2])
        # references 非空
        self.assertIsInstance(graph["references"], list)
        self.assertGreater(len(graph["references"]), 0)
        self.assertIn("truncated", graph)

    def test_include_references_false_empty(self) -> None:
        graph = self.tg.get_task_graph(self.service, self.dev, "TASK-ROOT",
                                       include_references=False)
        self.assertEqual(graph["references"], [])

    def test_max_depth_truncates(self) -> None:
        graph = self.tg.get_task_graph(self.service, self.dev, "TASK-ROOT", max_depth=1)
        node_ids = {n["node_id"] for n in graph["nodes"]}
        self.assertIn("task:TASK-CHILD1", node_ids)
        self.assertNotIn("task:TASK-GRAND", node_ids)  # 深度 2 被截断
        self.assertTrue(graph["truncated"])

    def test_worker_reference_visibility_filter(self) -> None:
        dev_graph = self.tg.get_task_graph(self.service, self.dev, "TASK-ROOT")
        worker_graph = self.tg.get_task_graph(self.service, self.worker, "TASK-ROOT")
        agent_graph = self.tg.get_task_graph(self.service, self.agent, "TASK-ROOT")
        worker_refs = {r["ref_id"]: r for r in worker_graph["references"]}
        # WORKER 可见 ER-1 / ER-2（event refs，target 为 EVT-LINKED / TASK-CHILD1）
        self.assertIn("ER-1", worker_refs)
        self.assertIn("ER-2", worker_refs)
        self.assertEqual(worker_refs["ER-1"]["target_object_id"], "EVT-LINKED")
        self.assertEqual(worker_refs["ER-2"]["target_object_id"], "TASK-CHILD1")
        # project_internal 的 MR-PUB 对 WORKER 可见
        self.assertIn("MR-PUB", worker_refs)
        # personal_private 的 MR-1（ART-PRIV）对 WORKER 隐藏
        self.assertNotIn("MR-1", worker_refs)
        # 非 owner 普通成员（AGENT，非 owner 且非 SUPREME）亦不可见 personal_private
        agent_refs = {r["ref_id"] for r in agent_graph["references"]}
        self.assertNotIn("MR-1", agent_refs)
        self.assertIn("MR-PUB", agent_refs)
        # owner（dev，ART-PRIV.created_by == AGT-DEV）可见 personal_private
        dev_refs = {r["ref_id"] for r in dev_graph["references"]}
        self.assertIn("MR-1", dev_refs)
        # 子图过滤：项目内无关任务的引用不得被全量捞出
        for graph in (worker_graph, dev_graph, agent_graph):
            ids = {r["ref_id"] for r in graph["references"]}
            self.assertNotIn("ER-DECOY", ids)
            self.assertNotIn("MR-DECOY", ids)

    def test_graph_agent_instance_and_gate_nodes_no_dangling(self) -> None:
        graph = self.tg.get_task_graph(self.service, self.dev, "TASK-ROOT")
        nodes = {n["node_id"]: n for n in graph["nodes"]}
        # delegation/attempt/bound_task 关联的真实 AgentInstance 必须成为节点
        self.assertIn("instance:AI-DEV", nodes)
        inst = nodes["instance:AI-DEV"]
        self.assertEqual(inst["node_type"], "agent_instance")
        self.assertEqual(inst["instance_id"], "AI-DEV")
        self.assertEqual(inst["profile_id"], "PROF-DEV")
        self.assertIn("lifecycle_status", inst)
        # 门禁事件（验收 / 合并）投影为 gate 节点
        gate_nodes = [n for n in graph["nodes"] if n["node_type"] == "gate"]
        self.assertTrue(gate_nodes)
        self.assertIn("TASK-CHILD1", {n["task_id"] for n in gate_nodes})
        self.assertTrue([e for e in graph["edges"] if e["edge_kind"] == "gate"])
        # 无悬空边：所有边端点均指向已存在的节点
        for edge in graph["edges"]:
            self.assertIn(edge["source"], nodes, edge)
            self.assertIn(edge["target"], nodes, edge)
        # 不存在任何指向缺失 instance 的悬空边
        for edge in graph["edges"]:
            for endpoint in (edge["source"], edge["target"]):
                if endpoint.startswith("instance:"):
                    self.assertIn(endpoint, nodes, edge)

    def test_probe_uniform_404(self) -> None:
        cases = [
            (self.tester, "TASK-ROOT"),   # 全局 TESTER
            (self.rt, "TASK-ROOT"),       # 项目角色 tester
            (self.dev, "TASK-MISSING"),   # 任务不存在
            (self.other, "TASK-ROOT"),    # 非成员
        ]
        messages = set()
        for actor, tid in cases:
            with self.assertRaises(DomainError) as ctx:
                self.tg.get_task_graph(self.service, actor, tid)
            self.assertEqual(ctx.exception.code, "task_link_task_not_found", (actor, tid))
            self.assertEqual(ctx.exception.status_code, 404)
            messages.add(ctx.exception.message)
        self.assertEqual(messages, {"task not found"})  # 文案严格一致，无存在性探测差异

    def test_query_validation_422(self) -> None:
        for bad in ({"max_depth": 0}, {"max_depth": 9}, {"max_depth": True},
                    {"include_references": "yes"}):
            with self.assertRaises(DomainError) as ctx:
                self.tg.get_task_graph(self.service, self.dev, "TASK-ROOT", **bad)
            self.assertEqual(ctx.exception.status_code, 422, bad)
            self.assertEqual(ctx.exception.code, "validation_error", bad)


class TaskLinkTest(_Base):
    def test_create_success_and_audit(self) -> None:
        res = self._link_create(self.dev, "TASK-ROOT", "TASK-LINK-TARGET", "subtask", key="lk-ok")
        self.assertFalse(res["deduped"])
        link = res["link"]
        self.assertTrue(link["link_id"].startswith("TLNK-"))
        self.assertEqual(link["parent_task_id"], "TASK-ROOT")
        self.assertEqual(link["child_task_id"], "TASK-LINK-TARGET")
        self.assertEqual(link["link_kind"], "subtask")
        self.assertEqual(_count(self.db_path,
            "SELECT COUNT(*) FROM task_links WHERE link_id=?", (link["link_id"],)), 1)
        self.assertEqual(_count(self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='task.link.created' "
            "AND object_id=?", (link["link_id"],)), 1)

    def test_worker_and_tester_forbidden_403(self) -> None:
        for actor in (self.worker, self.tester):
            with self.assertRaises(DomainError) as ctx:
                self._link_create(actor, "TASK-ROOT", "TASK-LINK-TARGET", key="lk-forbid")
            self.assertEqual(ctx.exception.code, "forbidden")
            self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(_count(self.db_path,
            "SELECT COUNT(*) FROM task_links WHERE parent_task_id='TASK-ROOT' "
            "AND child_task_id='TASK-LINK-TARGET'"), 0)

    def test_validation_422(self) -> None:
        cases = [
            {"payload": {"child_task_id": "TASK-LINK-TARGET", "link_kind": "subtask"}, "key": "  "},
            {"payload": {"child_task_id": "   ", "link_kind": "subtask"}, "key": "k1"},
            {"payload": {"child_task_id": "TASK-LINK-TARGET", "link_kind": "bogus"}, "key": "k2"},
            {"payload": {"child_task_id": "TASK-LINK-TARGET", "link_kind": "subtask",
                         "extra": 1}, "key": "k3"},
        ]
        for case in cases:
            with self.assertRaises(DomainError) as ctx:
                self.tg.create_task_link(self.service, self.dev, "TASK-ROOT",
                                         payload=case["payload"], idempotency_key=case["key"])
            self.assertEqual(ctx.exception.code, "validation_error", case)
            self.assertEqual(ctx.exception.status_code, 422, case)

    def test_task_not_found_404(self) -> None:
        # 父不存在
        with self.assertRaises(DomainError) as c1:
            self._link_create(self.dev, "TASK-MISSING", "TASK-LINK-TARGET", key="nf1")
        self.assertEqual(c1.exception.code, "task_link_task_not_found")
        # 子不存在
        with self.assertRaises(DomainError) as c2:
            self._link_create(self.dev, "TASK-ROOT", "TASK-MISSING", key="nf2")
        self.assertEqual(c2.exception.code, "task_link_task_not_found")
        # 跨项目
        with self.assertRaises(DomainError) as c3:
            self._link_create(self.dev, "TASK-ROOT", "TASK-CROSS", key="nf3")
        self.assertEqual(c3.exception.code, "task_link_task_not_found")
        self.assertEqual(c3.exception.message, "task not found")

    def test_restricted_tester_404_with_audit_no_task_id(self) -> None:
        before = _count(self.db_path,
                        "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        with self.assertRaises(DomainError) as ctx:
            self._link_create(self.rt, "TASK-ROOT", "TASK-LINK-TARGET", key="rt1")
        self.assertEqual(ctx.exception.code, "task_link_task_not_found")
        self.assertEqual(ctx.exception.message, "task not found")
        after = _count(self.db_path,
                       "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertEqual(after, before + 1)
        row = self.db_path
        import sqlite3
        conn = sqlite3.connect(str(row))
        conn.row_factory = sqlite3.Row
        try:
            rec = conn.execute(
                "SELECT project_id, payload_json FROM audit_events "
                "WHERE action='auth.forbidden' ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        self.assertIsNone(rec["project_id"])  # 拒绝审计 project_id IS NULL
        payload = json.loads(rec["payload_json"])
        self.assertEqual(payload.get("reason"), "restricted tester scope")
        serialized = json.dumps(payload)
        self.assertNotIn("TASK-ROOT", serialized)  # 不含任务 ID

    def test_idempotent_replay_and_conflict(self) -> None:
        first = self._link_create(self.dev, "TASK-ROOT", "TASK-LINK-TARGET", "subtask", key="idem-1")
        self.assertFalse(first["deduped"])
        replay = self._link_create(self.dev, "TASK-ROOT", "TASK-LINK-TARGET", "subtask", key="idem-1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["link"]["link_id"], first["link"]["link_id"])
        with self.assertRaises(DomainError) as ctx:
            self._link_create(self.dev, "TASK-ROOT", "TASK-CHILD1", "subtask", key="idem-1")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_duplicate_edge_409(self) -> None:
        self._link_create(self.dev, "TASK-ROOT", "TASK-LINK-TARGET", "subtask", key="dup-1")
        with self.assertRaises(DomainError) as ctx:
            self._link_create(self.dev, "TASK-ROOT", "TASK-LINK-TARGET", "subtask", key="dup-2")
        self.assertEqual(ctx.exception.code, "task_link_exists")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_cycle_422_zero_write(self) -> None:
        # 自环
        with self.assertRaises(DomainError) as c1:
            self._link_create(self.dev, "TASK-ROOT", "TASK-ROOT", key="cyc-self")
        self.assertEqual(c1.exception.code, "task_link_cycle")
        self.assertEqual(c1.exception.status_code, 422)
        # 可达环：TASK-ROOT->TASK-CHILD1->TASK-CHILD2 已存在，追加 TASK-CHILD2->TASK-ROOT 成环
        with self.assertRaises(DomainError) as c2:
            self._link_create(self.dev, "TASK-CHILD2", "TASK-ROOT", key="cyc-reach")
        self.assertEqual(c2.exception.code, "task_link_cycle")
        self.assertEqual(_count(self.db_path,
            "SELECT COUNT(*) FROM task_links WHERE parent_task_id='TASK-CHILD2' "
            "AND child_task_id='TASK-ROOT'"), 0)

    def test_depth_exceeded_append_and_splice(self) -> None:
        # 末尾追加：DEP0->...->DEP8 共 8 边合法，再加 DEP8->DEP9 超 8
        for i in range(8):
            self._link_create(self.dev, f"DEP{i}", f"DEP{i + 1}", key=f"dep-{i}")
        _task(self.db_path, "DEP9", creator="AGT-DEV", lifecycle="ready")
        with self.assertRaises(DomainError) as c1:
            self._link_create(self.dev, "DEP8", "DEP9", key="dep-over")
        self.assertEqual(c1.exception.code, "task_link_depth_exceeded")
        self.assertEqual(c1.exception.status_code, 422)
        self.assertEqual(_count(self.db_path,
            "SELECT COUNT(*) FROM task_links WHERE parent_task_id='DEP8' "
            "AND child_task_id='DEP9'"), 0)
        # 中间串联：MIDP0->..->MIDP4（4 边 / anc=4）+ MIDC0->..->MIDC4（desc=4），拼接 4+1+4=9 超限
        for i in range(4):
            self._link_create(self.dev, f"MIDP{i}", f"MIDP{i + 1}", key=f"mp-{i}")
            self._link_create(self.dev, f"MIDC{i}", f"MIDC{i + 1}", key=f"mc-{i}")
        with self.assertRaises(DomainError) as c2:
            self._link_create(self.dev, "MIDP4", "MIDC0", key="splice-over")
        self.assertEqual(c2.exception.code, "task_link_depth_exceeded")

    def test_agent_mandate_required_then_success(self) -> None:
        # 无有效 Mandate → 403 mandate_required
        with self.assertRaises(DomainError) as ctx:
            self._link_create(self.agent, "TASK-MINE1", "TASK-LINK-TARGET", key="ag-nomand")
        self.assertEqual(ctx.exception.code, "mandate_required")
        self.assertEqual(ctx.exception.status_code, 403)
        # 落地有效 Mandate（allowed_actions 含 task.link.write，target_profile 匹配）
        _exec(self.db_path,
            "INSERT INTO task_mandates (id, project_id, task_id, revision_id, parent_mandate_id, "
            "root_mandate_id, granted_by_actor_id, human_grantor_id, target_profile_id, "
            "allowed_actions_json, allowed_tools_json, allowed_executors_json, "
            "allowed_path_prefixes_json, max_merge_risk, max_release_risk, budget_envelope_json, "
            "status, mandate_version, created_at, updated_at) VALUES "
            "('TM-1','PRJ-A','TASK-MINE1','REV-TASK-MINE1-1',NULL,'TM-1','AGT-DEV','AGT-DEV',"
            "'PROF-AGT',?,'[]','[]','[]','M1','R0','{}','active',1,?,?)",
            (json.dumps(["task.link.write"]), _TS, _TS))
        res = self._link_create(self.agent, "TASK-MINE1", "TASK-LINK-TARGET", key="ag-ok")
        self.assertFalse(res["deduped"])
        self.assertTrue(res["link"]["link_id"].startswith("TLNK-"))

    def test_agent_mandate_supreme_grantor_and_multi_profile(self) -> None:
        # grantor 为 SUPREME(AGT-GOV，PRJ-A 无 ProjectMembership)，target 指向同 actor 的第二个 Profile。
        # 正确实现应：免除 SUPREME 的 membership 校验，并收集全部 active Profile 匹配 target。
        _exec(self.db_path,
            "INSERT INTO task_mandates (id, project_id, task_id, revision_id, parent_mandate_id, "
            "root_mandate_id, granted_by_actor_id, human_grantor_id, target_profile_id, "
            "allowed_actions_json, allowed_tools_json, allowed_executors_json, "
            "allowed_path_prefixes_json, max_merge_risk, max_release_risk, budget_envelope_json, "
            "status, mandate_version, created_at, updated_at) VALUES "
            "('TM-SUP','PRJ-A','TASK-MINE1','REV-TASK-MINE1-1',NULL,'TM-SUP','AGT-GOV','AGT-GOV',"
            "'PROF-AGT-B',?,'[]','[]','[]','M1','R0','{}','active',1,?,?)",
            (json.dumps(["task.link.write"]), _TS, _TS))
        res = self._link_create(self.agent, "TASK-MINE1", "TASK-LINK-TARGET", key="ag-sup")
        self.assertFalse(res["deduped"])
        self.assertTrue(res["link"]["link_id"].startswith("TLNK-"))

    def test_agent_mandate_demoted_grantor_denied(self) -> None:
        # 签发人 AGT-DEV 被降级为 tester 后，其 Mandate 不应继续生效
        _exec(self.db_path, "UPDATE project_memberships SET project_role='tester' "
              "WHERE project_id='PRJ-A' AND actor_id='AGT-DEV'")
        _exec(self.db_path,
            "INSERT INTO task_mandates (id, project_id, task_id, revision_id, parent_mandate_id, "
            "root_mandate_id, granted_by_actor_id, human_grantor_id, target_profile_id, "
            "allowed_actions_json, allowed_tools_json, allowed_executors_json, "
            "allowed_path_prefixes_json, max_merge_risk, max_release_risk, budget_envelope_json, "
            "status, mandate_version, created_at, updated_at) VALUES "
            "('TM-DEMOTE','PRJ-A','TASK-MINE1','REV-TASK-MINE1-1',NULL,'TM-DEMOTE','AGT-DEV',"
            "'AGT-DEV','PROF-AGT',?,'[]','[]','[]','M1','R0','{}','active',1,?,?)",
            (json.dumps(["task.link.write"]), _TS, _TS))
        with self.assertRaises(DomainError) as ctx:
            self._link_create(self.agent, "TASK-MINE1", "TASK-LINK-TARGET", key="ag-demote")
        self.assertEqual(ctx.exception.code, "mandate_revoked")
        self.assertEqual(ctx.exception.status_code, 403)


class SchemaAndRolesTest(_Base):
    def test_schemas_defined_and_strict(self) -> None:
        s = self.schemas
        # TaskLinkCreate 校验
        good = s.TaskLinkCreate(child_task_id="TASK-X", link_kind="rework",
                                idempotency_key="k")
        self.assertEqual(good.link_kind, "rework")
        with self.assertRaises(Exception):
            s.TaskLinkCreate(child_task_id="x", link_kind="bad", idempotency_key="k")
        with self.assertRaises(Exception):
            s.TaskLinkCreate(child_task_id="x", link_kind="subtask", idempotency_key="k",
                             extra=1)  # extra=forbid
        # TaskGraphQuery 严格类型
        q = s.TaskGraphQuery()
        self.assertEqual(q.max_depth, 4)
        self.assertTrue(q.include_references)
        with self.assertRaises(Exception):
            s.TaskGraphQuery(max_depth=0)
        with self.assertRaises(Exception):
            s.TaskGraphQuery(max_depth=9)
        with self.assertRaises(Exception):
            s.TaskGraphQuery(include_references="yes")
        # TaskBoardQuery 默认与边界
        b = s.TaskBoardQuery()
        self.assertEqual(b.limit, 50)
        self.assertEqual(b.offset, 0)
        with self.assertRaises(Exception):
            s.TaskBoardQuery(limit=0)
        with self.assertRaises(Exception):
            s.TaskBoardQuery(limit=201)

    def test_action_roles_registered(self) -> None:
        from control_plane.service import ACTION_ROLES
        self.assertEqual(ACTION_ROLES["task.link.write"], {SUPREME, DEVELOPER, AGENT})
        self.assertEqual(ACTION_ROLES["task.graph.read"],
                         {SUPREME, DEVELOPER, TESTER, AGENT, WORKER})
        self.assertEqual(ACTION_ROLES["gui.task_board.read"],
                         {SUPREME, DEVELOPER, TESTER, AGENT, WORKER})


class StaticFrontendTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.html = (_WEB / "index.html").read_text(encoding="utf-8")
        self.css = (_WEB / "styles.css").read_text(encoding="utf-8")
        self.js = (_WEB / "app.js").read_text(encoding="utf-8")

    def test_task_board_graph_testids_present(self) -> None:
        for testid in ["task-board", "task-card", "task-filter", "task-graph",
                       "task-graph-node", "task-graph-edge", "task-intervention",
                       "task-pending-confirm"]:
            self.assertIn(f'data-testid="{testid}"', self.html, testid)

    def test_v02_contract_zero_regression(self) -> None:
        for marker in ['data-view="console"', 'data-view="workbench"', 'data-view="workers"',
                       'data-testid="nav-tasks"', 'data-testid="state-stale"',
                       'id="main-content"', 'class="skip-link"',
                       'data-testid="workbench-session-sidebar"',
                       'data-testid="team-channel-list"', 'V0.2']:
            self.assertIn(marker, self.html, marker)

    def test_banned_words_and_no_external_links(self) -> None:
        for banned in ['data-view="chat"', "团队群聊", 'id="worker-panel"', 'id="chat-feed"']:
            self.assertNotIn(banned, self.html, banned)
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        lowered = self.js.lower()
        for banned in ["innerhtml", "mock", "loadchat", "chat-feed", "leases",
                       '"0".repeat(64)']:
            self.assertNotIn(banned, lowered, banned)

    def test_endpoints_and_cross_view_consistency_js(self) -> None:
        # 三个后端端点对接
        self.assertIn("/task-board", self.js)
        self.assertIn("/graph", self.js)
        self.assertIn("/links", self.js)
        # 三视图一致性与 data 属性
        self.assertIn("data-task-id", self.js)
        self.assertIn("data-revision-no", self.js)
        self.assertIn("data-status", self.js)
        self.assertIn("state-stale", self.js)
        self.assertIn("待同步", self.js)
        self.assertIn("current_revision_no", self.js)
        self.assertIn("lifecycle_status", self.js)
        # 取消三态与干预确认
        self.assertIn("task-pending-confirm", self.js)
        self.assertIn("cancellation_state", self.js)
        self.assertTrue(self.js.endswith("\n"))
        self.assertFalse(self.js.endswith("\n\n"))

    def test_css_task_board_graph_and_breakpoints(self) -> None:
        for marker in ["task-board", "task-graph", "task-pending-confirm"]:
            self.assertIn(marker, self.css, marker)
        for bp in ["1180px", "900px", "560px"]:
            self.assertIn(bp, self.css, bp)
        self.assertIn("prefers-color-scheme", self.css)

    def test_frontend_event_binding_and_stale_gate(self) -> None:
        js = self.js
        low = js.lower()
        # 事件绑定：筛选表单提交 + 进入 console 自动加载 + 点击任务卡加载任务图
        self.assertIn("task-filter-form", js)
        self.assertIn("loadTaskBoard", js)
        self.assertIn("loadTaskGraph", js)
        # 旧结果拒渲染门闩 + lease 有效性检查
        self.assertIn("acceptTaskResult", js)
        self.assertIn("lease_valid", low)
        # 三态取消独立文案（不合并）
        self.assertIn("已受理", js)
        self.assertIn("正在停止", js)
        self.assertIn("执行已终止", js)
        # 失败保留可重试态
        self.assertIn("state-retryable", low)
        # 禁用词红线
        for banned in ("innerhtml", "mock", "loadchat", "chat-feed", "leases",
                       '"0".repeat(64)'):
            self.assertNotIn(banned, low, banned)
        self.assertTrue(js.endswith("\n"))
        self.assertFalse(js.endswith("\n\n"))
        # index.html：#task-pending-confirm 仅 role="status"，不重复 aria-live="polite"
        start = self.html.index('id="task-pending-confirm"')
        end = self.html.index("</span>", start)
        segment = self.html[start:end]
        self.assertIn('role="status"', segment)
        self.assertNotIn('aria-live="polite"', segment)

    def test_r4_p1_2_state_badges_outside_switchable_views(self) -> None:
        """P1-2：六态徽章必须位于所有可切换 .view 容器之外，任务中台当前屏可见。"""
        from html.parser import HTMLParser

        class Elem:
            def __init__(self, tag, attrs, parent):
                self.tag = tag
                self.attrs = dict(attrs)
                self.parent = parent
                self.children = []
                self.text = ""
                self.order = 0

        class Tree(HTMLParser):
            VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                    "link", "meta", "param", "source", "track", "wbr"}

            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.root = Elem("#document", {}, None)
                self.stack = [self.root]
                self.nodes = []
                self.counter = 0

            def handle_starttag(self, tag, attrs):
                node = Elem(tag, attrs, self.stack[-1])
                self.counter += 1
                node.order = self.counter
                self.stack[-1].children.append(node)
                self.nodes.append(node)
                if tag not in self.VOID:
                    self.stack.append(node)

            def handle_startendtag(self, tag, attrs):
                self.handle_starttag(tag, attrs)
                if tag not in self.VOID:
                    self.stack.pop()

            def handle_endtag(self, tag):
                for index in range(len(self.stack) - 1, 0, -1):
                    if self.stack[index].tag == tag:
                        del self.stack[index:]
                        return

            def handle_data(self, data):
                self.stack[-1].text += data

        tree = Tree()
        tree.feed(self.html)
        by_testid = {}
        for node in tree.nodes:
            tid = node.attrs.get("data-testid")
            if tid:
                by_testid.setdefault(tid, []).append(node)

        labels = {"state-loading": ("加载中", "status"),
                  "state-empty": ("暂无数据", "status"),
                  "state-partial": ("部分可用", "status"),
                  "state-forbidden": ("无权限", "alert"),
                  "state-stale": ("待同步", "alert"),
                  "state-retryable": ("可重试", "alert")}
        for tid, (text, role) in labels.items():
            self.assertEqual(len(by_testid.get(tid, [])), 1, f"{tid} 必须唯一且存在")
            node = by_testid[tid][0]
            self.assertEqual(node.attrs.get("role"), role, tid)
            self.assertEqual(node.text.strip(), text, tid)
            self.assertIn(tid, (node.attrs.get("class") or "").split(), tid)
            self.assertIn("hidden", node.attrs, f"{tid} 初始应隐藏")

        ids = [node.attrs["id"] for node in tree.nodes if "id" in node.attrs]
        self.assertEqual(len(ids), len(set(ids)), "index.html 存在重复 id")
        self.assertEqual(len(by_testid), len(set(by_testid)), "HTML data-testid 统计异常")

        def ancestors(node):
            chain = []
            cursor = node.parent
            while cursor is not None:
                chain.append(cursor)
                cursor = cursor.parent
            return chain

        view_nodes = [node for node in tree.nodes
                      if "view" in (node.attrs.get("class") or "").split()]
        self.assertTrue(view_nodes, "缺少可切换 .view 容器")
        console_id = [node for node in view_nodes
                      if node.attrs.get("id") == "view-console"]
        self.assertEqual(len(console_id), 1, "缺少 #view-console 任务中台容器")

        skeleton = by_testid["state-stale"][0].parent
        self.assertEqual(skeleton.attrs.get("class"), "state-skeleton")
        self.assertEqual(by_testid["state-retryable"][0].parent, skeleton,
                         "六态徽章必须同处一个 state-skeleton 容器")
        self.assertEqual(skeleton.parent.tag, "section",
                         "六态徽章容器必须直接挂在 <section class=\"views\"> 下")
        self.assertIn("views", (skeleton.parent.attrs.get("class") or "").split())
        workbench = [node for node in tree.nodes
                     if node.attrs.get("id") == "view-workbench"]
        self.assertEqual(len(workbench), 1)
        self.assertLess(skeleton.order, workbench[0].order,
                        "六态徽章必须位于 #view-workbench 之前")

        for tid in ("state-stale", "state-retryable"):
            for ancestor in ancestors(by_testid[tid][0]):
                self.assertNotIn("view", (ancestor.attrs.get("class") or "").split(),
                                 f"{tid} 祖先落在可切换视图容器内")
                self.assertNotIn("hidden", ancestor.attrs, f"{tid} 祖先带 hidden 属性")

        # 复刻 switchView("console")：仅保留当前视图可见，徽章祖先不得被隐藏
        for view in view_nodes:
            classes = (view.attrs.get("class") or "").split()
            if view.attrs.get("id") != "view-console":
                classes.append("hidden")
            view.attrs["class"] = " ".join(classes)
        for tid in ("state-stale", "state-retryable"):
            for ancestor in ancestors(by_testid[tid][0]):
                self.assertNotIn("hidden",
                                 (ancestor.attrs.get("class") or "").split(),
                                 f"{tid} 在任务中台当前屏被祖先 .hidden 隐藏")


class HttpRoutesTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s4-http-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_url = f"sqlite:///{(self.root / 'http.db').as_posix()}"
        import os

        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"ASGI client unavailable: {exc}")
        self.app = create_app(self.db_url)
        self.client = SyncASGIClient(self.app)
        boot = self.client.post("/api/v1/auth/bootstrap", json={"name": "Http Gov"})
        assert boot.status_code == 200, boot.text
        self.token = boot.json()["token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}
        project = self.client.post(
            "/api/v1/projects", json={"name": "Http Project", "description": ""},
            headers={**self.headers, "Idempotency-Key": "http-project"})
        assert project.status_code == 200, project.text
        self.project_id = project.json()["id"]

    def tearDown(self) -> None:
        try:
            self.app.state.database.dispose()
        finally:
            self._tmp.cleanup()

    def _create_http_task(self, title: str) -> str:
        resp = self.client.post(
            "/api/v1/tasks",
            json={"project_id": self.project_id, "title": title, "goal": "g"},
            headers={**self.headers, "Idempotency-Key": f"http-task-{title}"})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["task"]["id"]

    def test_http_task_routes(self) -> None:
        base = f"/api/v1/projects/{self.project_id}"
        board = self.client.get(f"{base}/task-board", headers=self.headers)
        self.assertEqual(board.status_code, 200, board.text)
        self.assertIn("tasks", board.json())
        # 非法查询参数 → 422
        bad = self.client.get(f"{base}/task-board?limit=0", headers=self.headers)
        self.assertEqual(bad.status_code, 422, bad.text)
        # 任务图：缺失任务统一 404
        graph = self.client.get("/api/v1/tasks/TASK-NOPE/graph", headers=self.headers)
        self.assertEqual(graph.status_code, 404, graph.text)
        self.assertEqual(graph.json()["error"]["code"], "task_link_task_not_found")
        # 非法 graph 查询 → 422
        badg = self.client.get("/api/v1/tasks/TASK-NOPE/graph?max_depth=99", headers=self.headers)
        self.assertEqual(badg.status_code, 422, badg.text)
        # 建链：父任务缺失 → 404
        link = self.client.post(
            "/api/v1/tasks/TASK-NOPE/links",
            json={"child_task_id": "TASK-X", "link_kind": "subtask"},
            headers={**self.headers, "Idempotency-Key": "http-lk"})
        self.assertEqual(link.status_code, 404, link.text)
        # 建链：仅通过 Idempotency-Key Header 传幂等键（Body 省略）→ 200
        parent = self._create_http_task("Parent")
        child = self._create_http_task("Child")
        ok = self.client.post(
            f"/api/v1/tasks/{parent}/links",
            json={"child_task_id": child, "link_kind": "subtask"},
            headers={**self.headers, "Idempotency-Key": "only-header"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertIn("link", ok.json())
        # 建链：Header 与 Body 幂等键冲突 → 422
        parent2 = self._create_http_task("Parent2")
        child2 = self._create_http_task("Child2")
        conflict = self.client.post(
            f"/api/v1/tasks/{parent2}/links",
            json={"child_task_id": child2, "link_kind": "subtask",
                  "idempotency_key": "body-key"},
            headers={**self.headers, "Idempotency-Key": "header-key"})
        self.assertEqual(conflict.status_code, 422, conflict.text)
        self.assertEqual(conflict.json()["error"]["code"], "validation_error")


def _js_function(js: str, header: str) -> str:
    start = js.index(header)
    end = js.index("\n}\n", start)
    return js[start:end + 3]


_R3_RUNTIME_JS = r'''
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

function classListOf(el) {
  return {
    add(...names) {
      names.forEach((name) => { if (!el._classes.includes(name)) el._classes.push(name); });
    },
    remove(...names) {
      el._classes = el._classes.filter((name) => !names.includes(name));
    },
    contains(name) { return el._classes.includes(name); },
    toggle(name, force) {
      const has = el._classes.includes(name);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(name);
      if (!want && has) el._classes = el._classes.filter((item) => item !== name);
      return want;
    }
  };
}

class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.id = "";
    this.children = [];
    this.parentNode = null;
    this._classes = [];
    this.className = "";
    this.textContent = "";
    this.attributes = {};
    this.dataset = {};
    this.hidden = false;
    this.disabled = false;
    this.listeners = {};
    this.value = "";
    this.classList = classListOf(this);
  }
  appendChild(child) {
    this.children.push(child);
    child.parentNode = this;
    return child;
  }
  removeChild(child) {
    this.children = this.children.filter((item) => item !== child);
    child.parentNode = null;
    return child;
  }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(name, value) {
    const text = String(value);
    this.attributes[name] = text;
    if (name === "data-testid") this.testid = text;
    if (name.startsWith("data-")) {
      const camel = name.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = text;
    }
    if (name === "disabled") this.disabled = true;
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name)
      ? this.attributes[name] : null;
  }
  addEventListener(type, handler) {
    (this.listeners[type] = this.listeners[type] || []).push(handler);
  }
  dispatch(type, event) {
    (this.listeners[type] || []).forEach((handler) => handler(event));
  }
  focus() {}
  querySelectorAll(selector) {
    const out = [];
    const walk = (root) => {
      (root.children || []).forEach((child) => {
        if (matches(child, selector)) out.push(child);
        walk(child);
      });
    };
    walk(this);
    return out;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

function matches(el, selector) {
  if (!selector) return false;
  if (selector.startsWith("#")) return el.id === selector.slice(1);
  const parsed = selector.match(/^(?:([a-zA-Z]+))?\[([a-z-]+)(?:="([^"]*)")?\]$/);
  if (!parsed) return false;
  if (parsed[1] && el.tagName !== parsed[1].toUpperCase()) return false;
  const attr = parsed[2];
  if (!Object.prototype.hasOwnProperty.call(el.attributes, attr)) return false;
  if (parsed[3] !== undefined && el.attributes[attr] !== parsed[3]) return false;
  return true;
}

const registry = {};
function element(id) {
  if (!registry[id]) {
    const created = new El("div");
    created.id = id;
    registry[id] = created;
  }
  return registry[id];
}
const testids = {};
function testidElement(name) {
  if (!testids[name]) {
    const created = new El("span");
    created.setAttribute("data-testid", name);
    testids[name] = created;
  }
  return testids[name];
}

const sessionStore = new Map();
const localStore = new Map();
const documentStub = {
  getElementById: element,
  createElement: (tag) => new El(tag),
  addEventListener() {},
  documentElement: new El("html"),
  body: new El("body"),
  activeElement: null,
  querySelector(selector) {
    const parsed = selector.match(/^\[data-testid="([^"]+)"\]$/);
    return parsed ? testidElement(parsed[1]) : null;
  },
  querySelectorAll() { return []; }
};

const runtime = { fetch: null };
const windowStub = {
  crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  prompt: () => "MANDATE-1",
  confirm: () => true,
  setTimeout,
  clearTimeout
};

const sandbox = {
  document: documentStub,
  window: windowStub,
  sessionStorage: {
    getItem: (key) => (sessionStore.has(key) ? sessionStore.get(key) : null),
    setItem: (key, value) => sessionStore.set(key, String(value)),
    removeItem: (key) => sessionStore.delete(key)
  },
  localStorage: {
    getItem: (key) => (localStore.has(key) ? localStore.get(key) : null),
    setItem: (key, value) => localStore.set(key, String(value)),
    removeItem: (key) => localStore.delete(key)
  },
  fetch: (url, options) => runtime.fetch(url, options),
  URLSearchParams,
  console,
  setTimeout,
  clearTimeout,
  Math,
  Date,
  JSON,
  Map,
  Set,
  Promise,
  Uint8Array,
  Uint32Array,
  DataView
};
sandbox.globalThis = sandbox;

const wrapped = src + "\n;globalThis.__app = { state, acceptTaskResult, applyTaskResult, "
  + "assertCrossViewConsistency, taskSnapshotFrom, markTaskStale, clearTaskStale, "
  + "syncInterventionAvailability, activeInterventionTarget, submitTaskIntervention, "
  + "submitTaskLink, loadTaskBoard, loadTaskGraph, selectTask, renderTaskCard, taskCard, "
  + "renderTaskList, renderWorkbench, performTransition, patchTask, createTask, "
  + "reconcileTaskFromServer };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });

const app = sandbox.__app || globalThis.__app;
const staleEl = documentStub.querySelector('[data-testid="state-stale"]');
const retryEl = documentStub.querySelector('[data-testid="state-retryable"]');
const button = element("task-intervention");
const summary = element("task-board-summary");
const confirm = element("task-pending-confirm");

function resetViews() {
  ["workbench-list", "task-list", "task-board-list", "task-graph-nodes"].forEach((id) => {
    element(id).children = [];
  });
  element("task-graph-panel").children = [];
  element("task-graph-panel").attributes = {};
  app.state.activeGraph = null;
  app.state.taskSnapshots = {};
  app.state.staleTaskIds = {};
}

function card(taskId, revision, status) {
  const created = new El("button");
  created.setAttribute("data-task-id", taskId);
  created.setAttribute("data-revision-no", String(revision));
  created.setAttribute("data-status", status);
  return created;
}

function graphNode(taskId, revision, status) {
  const created = new El("li");
  created.setAttribute("data-testid", "task-graph-node");
  created.setAttribute("data-task-id", taskId);
  created.setAttribute("data-revision-no", String(revision));
  created.setAttribute("data-status", status);
  return created;
}

const out = {};

async function run() {
  // A. 旧结果门闩
  resetViews();
  out.a_first = app.applyTaskResult("TASK-1", {
    current_revision_no: 2, lifecycle_status: "running",
    attempt_id: "ATT-2", lease_valid: true
  });
  out.a_snapshot_revision = app.state.taskSnapshots["TASK-1"].revision_no;
  out.a_old_attempt = app.applyTaskResult("TASK-1", {
    current_revision_no: 2, lifecycle_status: "running",
    attempt_id: "ATT-1", lease_valid: true
  });
  out.a_stale_visible = app.state.isStale === true && staleEl.hidden === false
    && button.disabled === true;
  out.a_summary = summary.textContent;
  out.a_snapshot_attempt = app.state.taskSnapshots["TASK-1"].attempt_id;
  out.a_low_revision = app.applyTaskResult("TASK-1", {
    current_revision_no: 1, lifecycle_status: "running",
    attempt_id: "ATT-2", lease_valid: true
  });
  out.a_invalid_validity = app.applyTaskResult("TASK-1", {
    current_revision_no: 2, lifecycle_status: "running",
    attempt_id: "ATT-2", lease_valid: false
  });
  out.a_accept_result_false = app.acceptTaskResult(
    { revision_no: 5, attempt_id: "ATT-5" },
    { revision_no: 4, attempt_id: "ATT-5", lease_valid: true }
  ) === false;
  out.a_new_revision = app.applyTaskResult("TASK-1", {
    current_revision_no: 3, lifecycle_status: "running",
    attempt_id: "ATT-3", lease_valid: true
  });
  out.a_recovered = app.state.isStale === false && staleEl.hidden === true
    && button.disabled === false;

  // B. 跨视图一致性
  resetViews();
  element("workbench-list").appendChild(card("TASK-2", 1, "running"));
  element("task-list").appendChild(card("TASK-2", 1, "running"));
  element("task-board-list").appendChild(card("TASK-2", 2, "running"));
  element("task-graph-panel").appendChild(graphNode("TASK-2", 2, "running"));
  element("task-graph-panel").setAttribute("data-root-consistency-key", "TASK-2|2|running");
  out.b_conflict = app.assertCrossViewConsistency([
    { task_id: "TASK-2", current_revision_no: 2, lifecycle_status: "running" }
  ]);
  out.b_conflict_visible = app.state.isStale === true && staleEl.hidden === false
    && button.disabled === true;
  out.b_conflict_summary = summary.textContent;
  ["workbench-list", "task-list"].forEach((id) => {
    element(id).children = [card("TASK-2", 2, "running")];
  });
  out.b_consistent = app.assertCrossViewConsistency([
    { task_id: "TASK-2", current_revision_no: 2, lifecycle_status: "running" }
  ]);
  out.b_recovered = app.state.isStale === false && staleEl.hidden === true
    && button.disabled === false;
  element("task-graph-panel").setAttribute("data-root-consistency-key", "TASK-2|3|running");
  out.b_root_key_conflict = app.assertCrossViewConsistency([
    { task_id: "TASK-2", current_revision_no: 2, lifecycle_status: "running" }
  ]);
  element("task-graph-panel").setAttribute("data-root-consistency-key", "TASK-2|2|running");
  app.assertCrossViewConsistency([
    { task_id: "TASK-2", current_revision_no: 2, lifecycle_status: "running" }
  ]);

  // C. 干预：失败保留幂等槽与可重试态，2xx 清槽并刷新权威状态
  resetViews();
  app.state.isStale = false;
  app.state.staleReason = "";
  app.state.projectId = "";
  app.state.activeGraph = null;
  app.state.current = {
    id: "TASK-9", current_revision_no: 1, lifecycle_status: "running",
    cancellation_state: "none", version: 4, owner_version: 2,
    revision: { acceptance_criteria: [], constraints: [] }
  };
  sessionStore.clear();
  const calls = [];
  let failFirst = true;
  const fullTask = {
    id: "TASK-9", project_id: "PRJ", title: "T", goal: "G", priority: "P2",
    priority_band: "normal", difficulty: "D2", created_by: "AGT", created_at: "T",
    current_revision_no: 2, current_revision_id: "REV-2", version: 5,
    lifecycle_status: "paused", execution_status: "paused", test_status: "pending",
    merge_status: "not_applicable", build_status: "not_applicable",
    release_status: "not_applicable", acceptance_status: "pending",
    cancellation_state: "none", owner_version: 2, owner_actor_id: "AGT",
    revision: { acceptance_criteria: [], constraints: [] }
  };
  runtime.fetch = async (url, options) => {
    const text = String(url);
    calls.push({ url: text, key: options && options.headers && options.headers["Idempotency-Key"],
      body: options && options.body });
    if (text.includes("/pause")) {
      if (failFirst) {
        failFirst = false;
        throw new Error("boom");
      }
      return { ok: true, json: async () => ({ task: fullTask }) };
    }
    if (text.includes("/task-board")) {
      return { ok: true, json: async () => ({ tasks: [] }) };
    }
    if (text.includes("/graph")) {
      return { ok: true, json: async () => ({
        root_task_id: "TASK-9",
        nodes: [{ node_type: "task", task_id: "TASK-9", label: "T",
          current_revision_no: 2, lifecycle_status: "paused" }],
        edges: [], root_consistency_key: {
          task_id: "TASK-9", current_revision_no: 2, lifecycle_status: "paused" }
      }) };
    }
    if (text.includes("/revisions")) return { ok: true, json: async () => [] };
    if (text.includes("/events")) return { ok: true, json: async () => [] };
    if (text.includes("/delivery-summary")) return { ok: true, json: async () => null };
    if (text.includes("/agent-activity")) return { ok: true, json: async () => ({ items: [] }) };
    return { ok: true, json: async () => fullTask };
  };
  const slotKey = "imperial-req-pending-intervention-TASK-9-pause";
  out.c_fail_return = await app.submitTaskIntervention("pause", app.state.current);
  out.c_fail_retry_visible = retryEl.hidden === false;
  out.c_fail_confirm_text = confirm.textContent;
  out.c_fail_slot_kept = sessionStore.has(slotKey);
  out.c_fail_button_enabled = button.disabled === false;
  out.c_fail_key = calls[0] && calls[0].key;
  out.c_fail_path = calls[0] && calls[0].url;
  out.c_fail_body_expected_version = calls[0] && JSON.parse(calls[0].body).expected_version;
  const okReturn = await app.submitTaskIntervention("pause", app.state.current);
  out.c_ok_return = okReturn;
  out.c_ok_slot_cleared = !sessionStore.has(slotKey);
  out.c_ok_confirm_hidden = confirm.classList.contains("hidden");
  out.c_ok_same_key = calls[1] && calls[1].key === out.c_fail_key;
  out.c_ok_snapshot_revision = app.state.taskSnapshots["TASK-9"].revision_no;
  out.c_ok_current_revision = app.state.current.current_revision_no;
  out.c_ok_stale_clear = app.state.isStale === false;

  // D. 取消态与 stale 态阻断，未选中阻断
  resetViews();
  app.state.projectId = "";
  app.state.current = {
    id: "TASK-C", current_revision_no: 1, lifecycle_status: "cancelling",
    cancellation_state: "cancel_requested", version: 1, owner_version: 1
  };
  app.syncInterventionAvailability();
  out.d_cancel_disabled = button.disabled === true;
  const callsBlocked = [];
  runtime.fetch = async (url) => {
    callsBlocked.push(String(url));
    return { ok: true, json: async () => ({}) };
  };
  out.d_cancel_submit = await app.submitTaskIntervention("pause", app.state.current);
  out.d_no_post = !callsBlocked.some((url) => url.includes("/pause"));
  app.state.current = { id: "TASK-D", version: 1, cancellation_state: "none" };
  app.state.isStale = true;
  out.d_stale_submit = await app.submitTaskIntervention("pause", app.state.current);
  app.state.isStale = false;
  app.state.staleReason = "";
  app.state.current = null;
  app.state.activeGraph = null;
  out.d_no_target = await app.submitTaskIntervention("pause", null);

  // E. 建链入口独立绑定与幂等槽保留
  resetViews();
  app.state.projectId = "";
  app.state.current = {
    id: "TASK-P", current_revision_no: 1, lifecycle_status: "running",
    cancellation_state: "none", version: 1, owner_version: 1
  };
  const linkCalls = [];
  let linkFail = true;
  runtime.fetch = async (url, options) => {
    const text = String(url);
    linkCalls.push({ url: text, key: options && options.headers && options.headers["Idempotency-Key"] });
    if (text.includes("/links")) {
      if (linkFail) {
        linkFail = false;
        throw new Error("link boom");
      }
      return { ok: true, json: async () => ({ link: {} }) };
    }
    if (text.includes("/graph")) {
      return { ok: true, json: async () => ({
        root_task_id: "TASK-P", nodes: [], edges: [],
        root_consistency_key: { task_id: "TASK-P", current_revision_no: 1, lifecycle_status: "running" }
      }) };
    }
    return { ok: true, json: async () => ({}) };
  };
  const linkSlot = "imperial-req-pending-task-link-TASK-P";
  out.e_fail_return = await app.submitTaskLink("TASK-P", "TASK-C", "subtask");
  out.e_fail_retry_visible = retryEl.hidden === false;
  out.e_fail_slot_kept = sessionStore.has(linkSlot);
  out.e_ok_return = await app.submitTaskLink("TASK-P", "TASK-C", "subtask");
  out.e_ok_slot_cleared = !sessionStore.has(linkSlot);
  out.e_path = linkCalls[0] && linkCalls[0].url;
  out.e_same_key = linkCalls[0] && linkCalls[1] && linkCalls[0].key === linkCalls[1].key;

  // F. 任务图写齐三属性并记录 root_consistency_key
  resetViews();
  app.state.projectId = "";
  runtime.fetch = async () => ({ ok: true, json: async () => ({
    root_task_id: "TASK-G",
    nodes: [{ node_type: "task", task_id: "TASK-G", label: "G",
      current_revision_no: 2, lifecycle_status: "running" }],
    edges: [],
    root_consistency_key: { task_id: "TASK-G", current_revision_no: 2, lifecycle_status: "running" }
  }) });
  await app.loadTaskGraph("TASK-G");
  const graphNodes = element("task-graph-nodes").querySelectorAll("[data-task-id]");
  out.f_node_present = graphNodes.length === 1;
  out.f_node_revision = graphNodes[0] && graphNodes[0].getAttribute("data-revision-no");
  out.f_node_status = graphNodes[0] && graphNodes[0].getAttribute("data-status");
  out.f_root_key = element("task-graph-panel").getAttribute("data-root-consistency-key");
  out.f_active_graph = app.state.activeGraph
    && app.state.activeGraph.root_consistency_key.task_id === "TASK-G";

  // G. 同批 [T1 旧结果, T2 正常结果]：T2 不得抹除 T1 触发的 state-stale
  resetViews();
  app.state.isStale = false;
  app.state.staleReason = "";
  app.state.projectId = "PRJ";
  app.state.staleTaskIds = {};
  app.applyTaskResult("TASK-G1", {
    current_revision_no: 2, lifecycle_status: "running",
    attempt_id: "ATT-2", lease_valid: true
  });
  app.applyTaskResult("TASK-G2", {
    current_revision_no: 2, lifecycle_status: "running",
    attempt_id: "ATT-2", lease_valid: true
  });
  runtime.fetch = async () => ({ ok: true, json: async () => ({ tasks: [
    { task_id: "TASK-G1", title: "旧", current_revision_no: 1,
      lifecycle_status: "running", attempt_id: "ATT-1" },
    { task_id: "TASK-G2", title: "新", current_revision_no: 2,
      lifecycle_status: "running", attempt_id: "ATT-2" }
  ] }) });
  await app.loadTaskBoard();
  out.g_still_stale = app.state.isStale === true;
  out.g_reason = app.state.staleReason;
  out.g_t1_marked = app.state.staleTaskIds["TASK-G1"] === true;
  out.g_t2_clean = !app.state.staleTaskIds["TASK-G2"];
  out.g_card_ids = element("task-board-list").querySelectorAll("[data-task-id]")
    .map((item) => item.getAttribute("data-task-id"));
  out.g_stale_visible = staleEl.hidden === false;
  app.applyTaskResult("TASK-G1", {
    current_revision_no: 3, lifecycle_status: "running",
    attempt_id: "ATT-3", lease_valid: true
  });
  out.g_recovered = app.state.isStale === false && app.state.staleReason === ""
    && Object.keys(app.state.staleTaskIds).length === 0;

  // H. 根节点被拒：不得覆写 activeGraph / data-root-consistency-key
  resetViews();
  app.state.isStale = false;
  app.state.staleReason = "";
  app.state.taskSnapshots = {};
  let hGraphCalls = 0;
  runtime.fetch = async () => {
    hGraphCalls += 1;
    const revision = hGraphCalls === 1 ? 2 : 1;
    return { ok: true, json: async () => ({
      root_task_id: "TASK-H",
      nodes: [{ node_type: "task", task_id: "TASK-H", label: "H",
        current_revision_no: revision, lifecycle_status: "running" }],
      edges: [],
      root_consistency_key: { task_id: "TASK-H",
        current_revision_no: revision, lifecycle_status: "running" }
    }) };
  };
  await app.loadTaskGraph("TASK-H");
  out.h_first_key = element("task-graph-panel").getAttribute("data-root-consistency-key");
  await app.loadTaskGraph("TASK-H");
  out.h_root_key_kept = element("task-graph-panel").getAttribute("data-root-consistency-key");
  out.h_active_graph_revision = app.state.activeGraph
    && app.state.activeGraph.root_consistency_key.current_revision_no;
  out.h_graph_nodes = element("task-graph-nodes").querySelectorAll("[data-task-id]").length;
  out.h_stale = app.state.isStale === true && app.state.staleReason === "stale-result";

  // I. 干预 2xx 后工作台/旧列表/任务中台/任务图四视图对齐，不入 state-stale
  resetViews();
  sessionStore.clear();
  app.state.projectId = "PRJ";
  app.state.isStale = false;
  app.state.staleReason = "";
  app.state.staleTaskIds = {};
  app.state.taskSnapshots = {};
  app.state.actor = { id: "AGT", name: "A", actor_type: "worker_service" };
  app.state.workbenchFilter = "all";
  const iOld = { id: "TASK-9", project_id: "PRJ", title: "T", goal: "G",
    priority: "P2", priority_band: "normal", difficulty: "D2",
    created_by: "AGT", owner_actor_id: "AGT", created_at: "T",
    current_revision_no: 1, current_revision_id: "REV-1", version: 4,
    lifecycle_status: "running", execution_status: "running",
    test_status: "pending", merge_status: "not_applicable",
    build_status: "not_applicable", release_status: "not_applicable",
    acceptance_status: "pending", cancellation_state: "none",
    owner_version: 2, revision: { acceptance_criteria: [], constraints: [] } };
  app.state.allTasks = [Object.assign({}, iOld)];
  app.state.tasks = [Object.assign({}, iOld)];
  app.state.current = Object.assign({}, iOld);
  element("workbench-list").children = [];
  element("task-list").children = [];
  element("workbench-list").appendChild(card("TASK-9", 1, "running"));
  element("task-list").appendChild(card("TASK-9", 1, "running"));
  const iFresh = { id: "TASK-9", project_id: "PRJ", title: "T", goal: "G",
    priority: "P2", priority_band: "normal", difficulty: "D2",
    created_by: "AGT", owner_actor_id: "AGT", created_at: "T",
    current_revision_no: 2, current_revision_id: "REV-2", version: 5,
    lifecycle_status: "paused", execution_status: "paused",
    test_status: "pending", merge_status: "not_applicable",
    build_status: "not_applicable", release_status: "not_applicable",
    acceptance_status: "pending", cancellation_state: "none",
    owner_version: 2, revision: { acceptance_criteria: [], constraints: [] } };
  const iCalls = [];
  runtime.fetch = async (url) => {
    const text = String(url);
    iCalls.push(text);
    if (text.includes("/graph")) {
      return { ok: true, json: async () => ({
        root_task_id: "TASK-9",
        nodes: [{ node_type: "task", task_id: "TASK-9", label: "T",
          current_revision_no: 2, lifecycle_status: "paused" }],
        edges: [],
        root_consistency_key: { task_id: "TASK-9",
          current_revision_no: 2, lifecycle_status: "paused" }
      }) };
    }
    if (text.includes("/task-board")) {
      return { ok: true, json: async () => ({ tasks: [
        { task_id: "TASK-9", title: "T", current_revision_no: 2,
          lifecycle_status: "paused", cancellation_state: "none",
          priority: "P2", difficulty: "D2" }
      ] }) };
    }
    if (text.includes("/pause")) {
      return { ok: true, json: async () => ({ task: iFresh }) };
    }
    if (text.includes("/revisions")) return { ok: true, json: async () => [] };
    if (text.includes("/events")) return { ok: true, json: async () => [] };
    if (text.includes("/delivery-summary")) return { ok: true, json: async () => null };
    if (text.includes("/agent-activity")) {
      return { ok: true, json: async () => ({ items: [] }) };
    }
    return { ok: true, json: async () => iFresh };
  };
  out.i_return = await app.submitTaskIntervention("pause", app.state.current);
  out.i_stale = app.state.isStale;
  out.i_reason = app.state.staleReason;
  out.i_all_tasks_revision = app.state.allTasks[0]
    && app.state.allTasks[0].current_revision_no;
  const viewRev = (id) => element(id).querySelectorAll("[data-task-id]")
    .map((item) => item.getAttribute("data-revision-no") + "|"
      + item.getAttribute("data-status"));
  out.i_workbench = viewRev("workbench-list");
  out.i_task_list = viewRev("task-list");
  out.i_board = viewRev("task-board-list");
  out.i_graph = viewRev("task-graph-nodes");
  out.i_root_key = element("task-graph-panel").getAttribute("data-root-consistency-key");
  out.i_posted = iCalls.filter((item) => item.includes("/pause")).length;

  // J. state-stale 禁写门闩：submitTaskLink 零 POST 且建链按钮 disabled
  resetViews();
  sessionStore.clear();
  app.state.isStale = true;
  app.state.staleReason = "cross-view";
  const jForm = element("task-link-form");
  jForm.children = [];
  const jSubmit = new El("button");
  jSubmit.setAttribute("type", "submit");
  jForm.appendChild(jSubmit);
  app.syncInterventionAvailability();
  out.j_link_disabled = jSubmit.disabled === true;
  const jCalls = [];
  runtime.fetch = async (url) => {
    jCalls.push(String(url));
    return { ok: true, json: async () => ({ link: {} }) };
  };
  out.j_return = await app.submitTaskLink("TASK-P", "TASK-C", "subtask");
  out.j_no_post = jCalls.length === 0;
  out.j_error = element("error-banner").textContent;
  app.state.isStale = false;
  app.state.staleReason = "";
  app.syncInterventionAvailability();
  out.j_link_enabled = jSubmit.disabled === false;

  // K. selectTask 接受权威快照后写回 state 并重画两处列表；旧看板卡冲突保持 state-stale
  resetViews();
  app.state.isStale = false;
  app.state.staleReason = "";
  app.state.staleTaskIds = {};
  app.state.taskSnapshots = {};
  app.state.projectId = "PRJ";
  app.state.actor = { id: "AGT-DEV", name: "A", actor_type: "developer" };
  app.state.workbenchFilter = "all";
  app.state.quickFilter = "all";
  app.state.advancedLifecycle = "";
  app.state.search = "";
  const kOld = { id: "TASK-1", project_id: "PRJ", title: "T1", goal: "G",
    priority: "P2", priority_band: "normal", difficulty: "D2",
    created_by: "AGT-DEV", owner_actor_id: "AGT-DEV", created_at: "T",
    current_revision_no: 1, current_revision_id: "REV-1", version: 3,
    lifecycle_status: "running", execution_status: "running",
    test_status: "pending", merge_status: "not_applicable",
    build_status: "not_applicable", release_status: "not_applicable",
    acceptance_status: "pending", cancellation_state: "none",
    owner_version: 1, revision: { acceptance_criteria: [], constraints: [] } };
  const kFresh = Object.assign({}, kOld, { current_revision_no: 3,
    current_revision_id: "REV-3", version: 5, lifecycle_status: "paused",
    execution_status: "paused" });
  app.state.allTasks = [Object.assign({}, kOld)];
  app.state.tasks = [Object.assign({}, kOld)];
  app.state.current = null;
  ["workbench-list", "task-list", "task-board-list"].forEach((id) => {
    element(id).children = [];
  });
  element("workbench-list").appendChild(card("TASK-1", 1, "running"));
  element("task-list").appendChild(card("TASK-1", 1, "running"));
  element("task-board-list").appendChild(card("TASK-1", 1, "running"));
  const kLinkForm = element("task-link-form");
  kLinkForm.children = [];
  const kLinkSubmit = new El("button");
  kLinkSubmit.setAttribute("type", "submit");
  kLinkForm.appendChild(kLinkSubmit);
  const kFocus = new El("button");
  documentStub.activeElement = kFocus;
  runtime.fetch = async (url) => {
    const text = String(url);
    if (text.includes("/task-board")) {
      return { ok: true, json: async () => ({ tasks: [Object.assign({}, kFresh, {
        task_id: "TASK-1", attempt_id: "" })] }) };
    }
    if (text.includes("/revisions")) return { ok: true, json: async () => [] };
    if (text.includes("/events")) return { ok: true, json: async () => [] };
    if (text.includes("/delivery-summary")) return { ok: true, json: async () => null };
    return { ok: true, json: async () => kFresh };
  };
  await app.selectTask("TASK-1");
  out.k_focus_kept = app.state.lastFocusBeforeInspector === kFocus;
  const kView = (id) => element(id).querySelectorAll("[data-task-id]")
    .map((item) => item.getAttribute("data-revision-no") + "|"
      + item.getAttribute("data-status"));
  out.k_workbench = kView("workbench-list");
  out.k_task_list = kView("task-list");
  out.k_board_kept = kView("task-board-list");
  out.k_all_tasks = app.state.allTasks[0]
    ? app.state.allTasks[0].current_revision_no + "|"
      + app.state.allTasks[0].lifecycle_status : null;
  out.k_tasks = app.state.tasks[0]
    ? app.state.tasks[0].current_revision_no + "|"
      + app.state.tasks[0].lifecycle_status : null;
  out.k_title_kept = app.state.allTasks[0] && app.state.allTasks[0].title;
  out.k_stale = app.state.isStale === true;
  out.k_reason = app.state.staleReason;
  out.k_stale_visible = staleEl.hidden === false;
  out.k_summary = summary.textContent;
  out.k_intervention_disabled = button.disabled === true;
  out.k_link_disabled = kLinkSubmit.disabled === true;
  await app.loadTaskBoard();
  out.k_board_after = kView("task-board-list");
  out.k_recovered = app.state.isStale === false && app.state.staleReason === ""
    && staleEl.hidden === true && button.disabled === false
    && kLinkSubmit.disabled === false;

  // L. state-stale 时 performTransition / patchTask / createTask 统一零写请求
  resetViews();
  app.state.isStale = true;
  app.state.staleReason = "cross-view";
  app.state.projectId = "PRJ";
  app.state.staleTaskIds = {};
  app.state.current = { id: "TASK-L", current_revision_no: 1,
    lifecycle_status: "running", cancellation_state: "none", version: 1,
    owner_version: 1, revision: { acceptance_criteria: [], constraints: [] } };
  element("task-title").value = "L 标题";
  element("task-goal").value = "L 目标";
  let lConfirm = 0;
  windowStub.confirm = () => { lConfirm += 1; return true; };
  const lCalls = [];
  runtime.fetch = async (url, options) => {
    lCalls.push({ url: String(url),
      method: (options && options.method) || "GET" });
    return { ok: true, json: async () => ({ task: app.state.current }) };
  };
  out.l_transition = await app.performTransition("cancel");
  out.l_patch = await app.patchTask({ preventDefault() {} });
  out.l_create = await app.createTask({ preventDefault() {} });
  out.l_writes = lCalls.filter((entry) => entry.method === "POST"
    || entry.method === "PATCH").length;
  out.l_confirm_calls = lConfirm;
  out.l_error = element("error-banner").textContent;

  // M. 非 stale 时三类写入口正常发请求（门闩不得过度拦截）
  const mFresh = (id, rev, status, version) => ({
    id: id, project_id: "PRJ", title: "M-" + id, goal: "G",
    priority: "P2", priority_band: "normal", difficulty: "D2",
    created_by: "AGT-DEV", owner_actor_id: "AGT-DEV", created_at: "T",
    current_revision_no: rev, current_revision_id: "REV-" + rev,
    version: version, lifecycle_status: status, execution_status: status,
    test_status: "pending", merge_status: "not_applicable",
    build_status: "not_applicable", release_status: "not_applicable",
    acceptance_status: "pending", cancellation_state: "none",
    owner_version: 1, revision: { acceptance_criteria: [], constraints: [] } });
  const mStub = (calls, taskOf) => async (url, options) => {
    const text = String(url);
    const method = (options && options.method) || "GET";
    calls.push({ url: text, method: method, body: options && options.body });
    if (text.includes("/task-board")) return { ok: true, json: async () => ({ tasks: [] }) };
    if (text.includes("/agent-activity")) return { ok: true, json: async () => ({ items: [] }) };
    if (text.includes("/revisions")) return { ok: true, json: async () => [] };
    if (text.includes("/events")) return { ok: true, json: async () => [] };
    if (text.includes("/delivery-summary")) return { ok: true, json: async () => null };
    if (method === "GET" && text.indexOf("/api/v1/tasks?") === 0) {
      return { ok: true, json: async () => [taskOf()] };
    }
    if (method === "POST" && text.endsWith("/transitions")) {
      return { ok: true, json: async () => ({ task: taskOf() }) };
    }
    if (method === "POST" && text === "/api/v1/tasks") {
      return { ok: true, json: async () => ({ task: taskOf() }) };
    }
    return { ok: true, json: async () => taskOf() };
  };
  const mReset = () => {
    resetViews();
    sessionStore.clear();
    app.state.isStale = false;
    app.state.staleReason = "";
    app.state.staleTaskIds = {};
    app.state.taskSnapshots = {};
    app.state.projectId = "PRJ";
    app.state.actor = { id: "AGT-DEV", name: "A", actor_type: "developer" };
    app.state.workbenchFilter = "all";
    app.state.quickFilter = "all";
    app.state.advancedLifecycle = "";
    app.state.search = "";
    ["workbench-list", "task-list"].forEach((id) => { element(id).children = []; });
  };

  // M1 状态流转
  mReset();
  app.state.current = mFresh("TASK-M", 1, "running", 4);
  app.state.allTasks = [Object.assign({}, app.state.current)];
  app.state.tasks = [Object.assign({}, app.state.current)];
  const m1Task = mFresh("TASK-M", 2, "blocked", 5);
  const m1Calls = [];
  runtime.fetch = mStub(m1Calls, () => m1Task);
  await app.performTransition("block");
  const m1Writes = m1Calls.filter((entry) => entry.method === "POST");
  out.m1_posts = m1Writes.length;
  out.m1_path = m1Writes[0] && m1Writes[0].url;
  out.m1_expected_version = m1Writes[0] && JSON.parse(m1Writes[0].body).expected_version;
  out.m1_current = app.state.current && app.state.current.current_revision_no;

  // M2 修订任务
  mReset();
  app.state.current = mFresh("TASK-M2", 2, "running", 5);
  app.state.allTasks = [Object.assign({}, app.state.current)];
  app.state.tasks = [Object.assign({}, app.state.current)];
  element("patch-title").value = "改标题";
  const m2Task = mFresh("TASK-M2", 3, "running", 6);
  const m2Calls = [];
  runtime.fetch = mStub(m2Calls, () => m2Task);
  await app.patchTask({ preventDefault() {} });
  const m2Writes = m2Calls.filter((entry) => entry.method === "PATCH");
  out.m2_patches = m2Writes.length;
  out.m2_expected_revision = m2Writes[0]
    && JSON.parse(m2Writes[0].body).expected_revision_no;

  // M3 创建任务
  mReset();
  app.state.current = null;
  app.state.allTasks = [];
  app.state.tasks = [];
  element("task-title").value = "新任务";
  element("task-goal").value = "目标";
  element("task-priority").value = "P2";
  element("task-difficulty").value = "D2";
  element("task-acceptance").value = "验收";
  element("task-constraints").value = "";
  const m3Task = mFresh("TASK-N", 1, "draft", 1);
  const m3Calls = [];
  runtime.fetch = mStub(m3Calls, () => m3Task);
  await app.createTask({ preventDefault() {} });
  const m3Writes = m3Calls.filter((entry) => entry.method === "POST"
    && entry.url === "/api/v1/tasks");
  out.m3_posts = m3Writes.length;
  out.m3_title = m3Writes[0] && JSON.parse(m3Writes[0].body).title;
  out.m3_created_current = app.state.current && app.state.current.id;

  console.log(JSON.stringify(out));
}

run().catch((error) => {
  console.error(error && error.stack ? error.stack : String(error));
  process.exit(1);
});
'''


class R3P1FrontendContractTest(unittest.TestCase):
    """R3：P1-1 三视图一致性 + 旧结果门闩、P1-2 干预/建链接入运行路径。"""

    maxDiff = None

    def setUp(self) -> None:
        self.html = (_WEB / "index.html").read_text(encoding="utf-8")
        self.js = (_WEB / "app.js").read_text(encoding="utf-8")

    def test_p1_1_view_attributes_and_gate_wired(self) -> None:
        card = _js_function(self.js, "function taskCard(")
        for attr in ('"data-task-id"', '"data-revision-no"', '"data-status"'):
            self.assertIn(attr, card, "taskCard 未写齐三视图属性")
        render_card = _js_function(self.js, "function renderTaskCard(")
        for attr in ('"data-task-id"', '"data-revision-no"', '"data-status"'):
            self.assertIn(attr, render_card)
        graph = _js_function(self.js, "async function loadTaskGraph(")
        for attr in ('"data-task-id"', '"data-revision-no"', '"data-status"'):
            self.assertIn(attr, graph, "loadTaskGraph 任务节点未写齐三视图属性")
        self.assertIn("root_consistency_key", graph)
        self.assertIn("data-root-consistency-key", self.js)
        cross = _js_function(self.js, "function assertCrossViewConsistency(")
        for marker in ("workbench-list", "task-list", "task-board-list",
                       "task-graph-panel", "root_consistency_key", "markTaskStale"):
            self.assertIn(marker, cross, f"跨视图一致性未覆盖 {marker}")
        self.assertIn("state.isStale = true", self.js)
        gate = _js_function(self.js, "function applyTaskResult(")
        self.assertIn("acceptTaskResult", gate, "applyTaskResult 未走旧结果门闩")
        for header in ("async function loadTaskBoard(", "async function loadTaskGraph(",
                       "async function selectTask("):
            body = _js_function(self.js, header)
            self.assertTrue("applyTaskResult" in body or "acceptTaskResult" in body,
                            f"{header} 未接入旧结果门闩")
        self.assertIn("acceptTaskResult(", self.js)
        self.assertGreaterEqual(self.js.count("acceptTaskResult("), 2)

    def test_p1_2_intervention_and_link_binding(self) -> None:
        for marker in ('id="task-intervention-action"', 'id="task-link-form"',
                       'id="task-link-child"', 'id="task-link-kind"'):
            self.assertIn(marker, self.html, marker)
        self.assertIn("submitTaskIntervention", self.js)
        self.assertIn("task-intervention-action", self.js)
        for route in ("/pause", "/resume", "/cancel", "/ownership"):
            self.assertIn(route, self.js, route)
        self.assertIn("pending-intervention-", self.js)
        self.assertIn("state-retryable", self.js)
        self.assertIn("/links", self.js)
        self.assertIn("task-link-form", self.js)
        bind = _js_function(self.js, "function bind(")
        self.assertIn("task-intervention", bind, "bind 未绑定干预入口")
        self.assertIn("task-link-form", bind, "bind 未绑定建链表单")
        start = self.html.index('id="task-pending-confirm"')
        end = self.html.index("</span>", start)
        segment = self.html[start:end]
        self.assertIn('role="status"', segment)
        self.assertNotIn('aria-live="polite"', segment)

    def test_r4_p1_1_select_task_writes_back_authoritative_snapshot(self) -> None:
        """P1-1：selectTask 接受快照后必须写回 state 并重画两处列表。"""
        body = _js_function(self.js, "async function selectTask(")
        self.assertIn("applyTaskResult(task.id, task)", body)
        self.assertIn("Object.assign({}, row, task)", body,
                      "selectTask 未用 Object.assign 保留旧字段合并快照")
        self.assertIn("state.allTasks = (state.allTasks || []).map(mergeRow)", body)
        self.assertIn("state.tasks = (state.tasks || []).map(mergeRow)", body)
        self.assertIn('if ($("task-list")) renderTaskList();', body,
                      "selectTask 未按存在性重画任务列表")
        self.assertIn('if ($("workbench-list")) renderWorkbench();', body,
                      "selectTask 未按存在性重画工作台")
        self.assertIn("assertCrossViewConsistency([{", body)
        for marker in ("task_id: task.id",
                       "current_revision_no: task.current_revision_no",
                       "lifecycle_status: task.lifecycle_status"):
            self.assertIn(marker, body, f"selectTask 未把 {marker} 纳入一致性比对")

    def test_r4_p1_1_cross_view_includes_snapshot_and_current(self) -> None:
        """P1-1：跨视图一致性必须比对权威快照与当前详情，而非仅比 DOM。"""
        body = _js_function(self.js, "function assertCrossViewConsistency(")
        self.assertIn("state.taskSnapshots", body, "未比对 state.taskSnapshots")
        self.assertIn("state.current", body, "未比对 state.current")
        self.assertIn("recordViewSignature", body)
        for source in ('"task-snapshot"', '"task-detail"'):
            self.assertIn(source, body, f"缺少 {source} 比对来源")

    def test_r4_p2_stale_blocks_task_mutations(self) -> None:
        """P2：state.isStale 时三类写入口统一拦截并返回 false。"""
        for header in ("async function performTransition(",
                       "async function patchTask(",
                       "async function createTask("):
            body = _js_function(self.js, header)
            self.assertIn("state.isStale || state.staleReason", body, header)
            self.assertIn('code: "state_stale"', body, header)
            self.assertIn("三视图版本不一致，请以服务端为准", body, header)
            self.assertIn("return false", body, header)
        gate = _js_function(self.js, "async function performTransition(")
        self.assertLess(gate.index("state.isStale || state.staleReason"),
                        gate.index("window.confirm"),
                        "写操作门闩必须先于 window.confirm")

    def test_r4_p1_3_node_subprocess_declares_utf8(self) -> None:
        """P1-3：Node 子进程捕获必须显式 encoding="utf-8"，不依赖 PYTHONUTF8。"""
        import ast

        source = Path(__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        calls = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (isinstance(func, ast.Attribute) and func.attr == "run"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess"):
                calls.append(node)
        self.assertTrue(calls, "未找到 Node 子进程 subprocess 调用")
        for call in calls:
            keywords = {kw.arg: kw.value for kw in call.keywords if kw.arg}
            self.assertIn("encoding", keywords,
                          "subprocess.run 缺少显式 encoding，默认代码页下会解码失败")
            value = keywords["encoding"]
            self.assertIsInstance(value, ast.Constant)
            self.assertEqual(value.value, "utf-8",
                             "subprocess.run 显式编码必须为 utf-8")


class R3P1RuntimeWiringTest(unittest.TestCase):
    """Node + 桩 DOM 真实执行 app.js 核心函数，验证运行路径而非仅静态文本。"""

    maxDiff = None

    def setUp(self) -> None:
        self.js_path = _WEB / "app.js"

    def test_runtime_gates_intervention_and_link(self) -> None:
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False, encoding="utf-8") as handle:
            handle.write(_R3_RUNTIME_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(self.js_path)],
                capture_output=True, text=True, encoding="utf-8",
                timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])

        self.assertTrue(payload["a_first"])
        self.assertEqual(payload["a_snapshot_revision"], 2)
        self.assertFalse(payload["a_old_attempt"])
        self.assertTrue(payload["a_stale_visible"])
        self.assertIn("待同步", payload["a_summary"])
        self.assertEqual(payload["a_snapshot_attempt"], "ATT-2")
        self.assertFalse(payload["a_low_revision"])
        self.assertFalse(payload["a_invalid_validity"])
        self.assertTrue(payload["a_accept_result_false"])
        self.assertTrue(payload["a_new_revision"])
        self.assertTrue(payload["a_recovered"])

        self.assertFalse(payload["b_conflict"])
        self.assertTrue(payload["b_conflict_visible"])
        self.assertIn("待同步", payload["b_conflict_summary"])
        self.assertTrue(payload["b_consistent"])
        self.assertTrue(payload["b_recovered"])
        self.assertFalse(payload["b_root_key_conflict"])

        self.assertFalse(payload["c_fail_return"])
        self.assertTrue(payload["c_fail_retry_visible"])
        self.assertIn("可重试", payload["c_fail_confirm_text"])
        self.assertTrue(payload["c_fail_slot_kept"])
        self.assertTrue(payload["c_fail_button_enabled"])
        self.assertIn("/api/v1/tasks/TASK-9/pause", payload["c_fail_path"])
        self.assertEqual(payload["c_fail_body_expected_version"], 4)
        self.assertTrue(payload["c_ok_return"])
        self.assertTrue(payload["c_ok_slot_cleared"])
        self.assertTrue(payload["c_ok_confirm_hidden"])
        self.assertTrue(payload["c_ok_same_key"])
        self.assertEqual(payload["c_ok_snapshot_revision"], 2)
        self.assertEqual(payload["c_ok_current_revision"], 2)
        self.assertTrue(payload["c_ok_stale_clear"])

        self.assertTrue(payload["d_cancel_disabled"])
        self.assertFalse(payload["d_cancel_submit"])
        self.assertTrue(payload["d_no_post"])
        self.assertFalse(payload["d_stale_submit"])
        self.assertFalse(payload["d_no_target"])

        self.assertFalse(payload["e_fail_return"])
        self.assertTrue(payload["e_fail_retry_visible"])
        self.assertTrue(payload["e_fail_slot_kept"])
        self.assertTrue(payload["e_ok_return"])
        self.assertTrue(payload["e_ok_slot_cleared"])
        self.assertIn("/api/v1/tasks/TASK-P/links", payload["e_path"])
        self.assertTrue(payload["e_same_key"])

        self.assertTrue(payload["f_node_present"])
        self.assertEqual(payload["f_node_revision"], "2")
        self.assertEqual(payload["f_node_status"], "running")
        self.assertEqual(payload["f_root_key"], "TASK-G|2|running")
        self.assertTrue(payload["f_active_graph"])

        # G: 同批 T2 正常结果不得抹除 T1 触发的 state-stale
        self.assertTrue(payload["g_still_stale"], "T2 正常结果抹除了 T1 的 state-stale")
        self.assertEqual(payload["g_reason"], "stale-result")
        self.assertTrue(payload["g_t1_marked"])
        self.assertTrue(payload["g_t2_clean"])
        self.assertEqual(payload["g_card_ids"], ["TASK-G2"])
        self.assertTrue(payload["g_stale_visible"])
        self.assertTrue(payload["g_recovered"])

        # H: 根节点被拒不得覆写 activeGraph / data-root-consistency-key
        self.assertEqual(payload["h_first_key"], "TASK-H|2|running")
        self.assertEqual(payload["h_root_key_kept"], "TASK-H|2|running",
                         "旧图响应覆写了权威 data-root-consistency-key")
        self.assertEqual(payload["h_active_graph_revision"], 2,
                         "旧图响应覆写了权威 activeGraph")
        self.assertEqual(payload["h_graph_nodes"], 0)
        self.assertTrue(payload["h_stale"])

        # I: 干预 2xx 后四视图同步对齐，不进 state-stale
        self.assertTrue(payload["i_return"])
        self.assertFalse(payload["i_stale"])
        self.assertEqual(payload["i_reason"], "")
        self.assertEqual(payload["i_all_tasks_revision"], 2)
        self.assertEqual(payload["i_workbench"], ["2|paused"])
        self.assertEqual(payload["i_task_list"], ["2|paused"])
        self.assertEqual(payload["i_board"], ["2|paused"])
        self.assertEqual(payload["i_graph"], ["2|paused"])
        self.assertEqual(payload["i_root_key"], "TASK-9|2|paused")
        self.assertEqual(payload["i_posted"], 1)

        # J: state-stale 时建链零 POST 且按钮禁用
        self.assertTrue(payload["j_link_disabled"])
        self.assertFalse(payload["j_return"])
        self.assertTrue(payload["j_no_post"])
        self.assertIn("[state_stale]", payload["j_error"])
        self.assertTrue(payload["j_link_enabled"])

    def _run_runtime_harness(self) -> dict:
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False, encoding="utf-8") as handle:
            handle.write(_R3_RUNTIME_JS)
            script_path = Path(handle.name)
        try:
            proc = subprocess.run(
                [node, str(script_path), str(self.js_path)],
                capture_output=True, text=True, encoding="utf-8",
                timeout=120, check=False)
        finally:
            script_path.unlink(missing_ok=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_r4_select_task_syncs_snapshot_and_blocks_stale_writes(self) -> None:
        """R4：selectTask 权威快照写回 + 跨视图冲突保持 stale；stale 下零写请求。"""
        payload = self._run_runtime_harness()

        # P2：state-stale 下三类写入口零写请求、不弹 window.confirm
        self.assertEqual(payload["l_writes"], 0)
        self.assertEqual(payload["l_confirm_calls"], 0)
        self.assertIs(payload.get("l_transition"), False)
        self.assertIs(payload.get("l_patch"), False)
        self.assertIs(payload.get("l_create"), False)
        self.assertIn("[state_stale]", payload["l_error"])
        self.assertIn("三视图版本不一致", payload["l_error"])

        # P1-1：接受 r3/paused 后工作台与任务列表同步，旧字段（title）保留
        self.assertEqual(payload["k_workbench"], ["3|paused"])
        self.assertEqual(payload["k_task_list"], ["3|paused"])
        self.assertEqual(payload["k_all_tasks"], "3|paused")
        self.assertEqual(payload["k_tasks"], "3|paused")
        self.assertEqual(payload["k_title_kept"], "T1")
        self.assertTrue(payload["k_focus_kept"], "selectTask 未记录焦点来源以支持返回")
        # 旧看板卡仍为 r1/running：必须检出冲突，严禁 clearTaskStale 静默清除
        self.assertEqual(payload["k_board_kept"], ["1|running"])
        self.assertTrue(payload["k_stale"])
        self.assertEqual(payload["k_reason"], "cross-view")
        self.assertTrue(payload["k_stale_visible"])
        self.assertIn("待同步", payload["k_summary"])
        self.assertTrue(payload["k_intervention_disabled"])
        self.assertTrue(payload["k_link_disabled"])
        # 看板刷新到 r3/paused 后一致恢复
        self.assertEqual(payload["k_board_after"], ["3|paused"])
        self.assertTrue(payload["k_recovered"])

        # M：非 stale 时三类写入口必须正常发出一次写请求（门闩不得过度拦截）
        self.assertEqual(payload["m1_posts"], 1)
        self.assertIn("/api/v1/tasks/TASK-M/transitions", payload["m1_path"])
        self.assertEqual(payload["m1_expected_version"], 4)
        self.assertEqual(payload["m1_current"], 2)
        self.assertEqual(payload["m2_patches"], 1)
        self.assertEqual(payload["m2_expected_revision"], 2)
        self.assertEqual(payload["m3_posts"], 1)
        self.assertEqual(payload["m3_title"], "新任务")
        self.assertEqual(payload["m3_created_current"], "TASK-N")


if __name__ == "__main__":
    unittest.main()
