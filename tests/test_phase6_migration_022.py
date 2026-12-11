"""TR-P6-MIGRATION-ASSERTIONS-001：022 单份纯追加迁移 TDD 验收。

覆盖 P6-MIG-POS-01..02 / P6-MIG-NEG-01..02：全新库迁移、021→022 升级与
幂等重跑、6 张旁表列/10 个具名索引/12 个不可变与单向触发器、
PRAGMA foreign_keys=1/journal_mode=wal/integrity_check/foreign_key_check、
001–021 原始字节零变化、022 零 ALTER/DROP 既有对象与 ORM 往返。
全部临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from control_plane import models
from control_plane.db import Database

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MIGRATIONS = _REPO_ROOT / "migrations"
_TS = "2026-12-11T00:00:00+00:00"
_NEW_VERSION = "022_phase6_governance_delivery"
_LEGACY_LAST = "021_phase5_autonomy_selfhealing"
_MIGRATION_SHA256 = {
    "001_initial.sql": "46229244dbea461058cd7f16679b8c26b4106fc428938660332dad6ce1399d1e",
    "002_ledger_v01.sql": "1d29d99031d92e51020226a869c7752681cb014cbb0ff1bc91f80146b1776994",
    "003_worker_leases_v02.sql": "e4c25c95379bb88db8fc35c57178c7b3ab14c1526c37305d9f0d8221f1b02eea",
    "004_xingbu_acceptance.sql": "9d64cdc6f25fc536c19a4ceed6a2b159433999ddd470e70179e971498cf3c68a",
    "005_admission_dispatch.sql": "573985e197376bb69198fee6953046005f6e50041132d53f66648f706a710b38",
    "006_git_merge_cabinet.sql": "0bfb6b35b50df59a5098987566fc7794baa7b4b38578cf08efbc6eb9fb832c11",
    "007_worker_fencing_handoff.sql": "67373ca853d3808d1a6657455c42eb0c3b894b4316a5aec1724ae1568d9839b2",
    "008_worker_pool_queue.sql": "724cba39fd0719e0829b5a33a1e96896547c668b019dd6fe27495e44ca00bea4",
    "009_multimodule_ci_merge_tier.sql": "2c1e520b0b144c3da4c9b50708a17f69bef4a6cc68f894e2b6ded7d8ef620eb0",
    "010_bug_lifecycle_ledger.sql": "fc9c6b0a64b3ea60baa49def634f7ee6f5b87db6e6df028bceae16f39f056857",
    "011_release_rollback_ledger.sql": "edd4541a2b8f9b3c020240cc969d01f34628fd8a4086d4aeca9e155842cfb9cb",
    "012_org_governance_ledger.sql": "c23b9380eda6b687f26af9bd2493e52d9c67f39a128cbdb5c8c60425fb0e29bc",
    "013_knowledge_skill_ledger.sql": "192c9814275a5875978c792b3a90f1187a787485a2c7f9417a836f27dc7413a1",
    "014_phase1_d3d4_core_contracts.sql": "0c3f91cc315c9a14fc371dfa225954c49d17035c1dd4ea3025628e28b51aa2b4",
    "015_phase1_rbac_mandates.sql": "bad7ee90e1fbe5ed05d920e9efbfc181c40a327612f16322d512d1bc131bd5ba",
    "016_phase1_budget_engine.sql": "ff7d7b31e1f270ff26e0cebb2f2e0689a786b6c29fde91413c80567a709f4d99",
    "017_phase1_lifecycle_and_adr08.sql": "367fa9aa064b0f004ba1a61ad4a6982996723c8e8a1116dc595b8e44c26da80c",
    "018_phase2_runtime_router_gui.sql": "a40712c7994775839fdb5c29ea695ba3c64ea97d635e5f3b4212971dbdf63299",
    "019_phase3_event_communication.sql": "aa859821120a9b0a9dae59461386e2394b5ce13aff21d63645f94146d5f47292",
    "020_phase4_memory_context.sql": "cd4f8c2e5c74e9adc15ab9370667baa539cb25063429fe7ade42e15136ac6bd7",
    "021_phase5_autonomy_selfhealing.sql": "d04620d9832958faee9aba1448adff5c14f42286317d0bb3fc5d78fe53fa80d5",
}
_TABLES = {
    "remote_ci_evidence": (
        "id", "project_id", "task_id", "delivery_id", "head_sha", "provider",
        "run_id", "check_name", "conclusion", "exit_code", "pr_number",
        "evidence_url", "evidence_sha256", "recorded_by", "created_at",
    ),
    "branch_protection_evidence": (
        "id", "project_id", "provider", "repo_ref", "branch", "protected",
        "required_checks_json", "ruleset_ref", "http_status", "verdict",
        "reason_code", "evidence_ref", "evidence_sha256", "recorded_by",
        "verified_at",
    ),
    "skill_security_reviews": (
        "id", "project_id", "skill_id", "skill_version_no", "review_level",
        "verdict", "findings_json", "evidence_ref", "evidence_sha256",
        "reviewer_actor_id", "created_at",
    ),
    "tool_registry_entries": (
        "id", "project_id", "tool_key", "display_name", "tool_kind", "provider",
        "risk_level", "credential_ref", "scopes_json", "status", "status_reason",
        "decided_by", "decided_at", "created_by", "created_at", "updated_at",
        "version",
    ),
    "tool_authorization_grants": (
        "id", "project_id", "tool_registry_id", "task_id", "mandate_id",
        "agent_instance_id", "session_id", "action", "scope_json", "status",
        "granted_by", "granted_at", "expires_at", "revoked_by", "revoked_at",
        "revoke_reason", "version",
    ),
    "bug_target_releases": (
        "id", "project_id", "bug_case_id", "fix_task_id", "fix_round",
        "delivery_id", "release_build_id", "version_tag", "verified_head_sha",
        "target_env", "bound_by", "bound_at",
    ),
}
_INDEXES = (
    "idx_remote_ci_evidence_delivery",
    "idx_remote_ci_evidence_task",
    "idx_branch_protection_evidence_project",
    "idx_skill_security_reviews_skill",
    "idx_tool_registry_entries_project",
    "uq_active_tool_grant",
    "idx_tool_authorization_grants_task",
    "idx_tool_authorization_grants_mandate",
    "idx_bug_target_releases_case",
    "idx_bug_target_releases_delivery",
)
_TRIGGERS = (
    "trg_remote_ci_evidence_no_update",
    "trg_remote_ci_evidence_no_delete",
    "trg_branch_protection_evidence_no_update",
    "trg_branch_protection_evidence_no_delete",
    "trg_skill_security_reviews_no_update",
    "trg_skill_security_reviews_no_delete",
    "trg_tool_registry_entries_immutable",
    "trg_tool_registry_entries_no_delete",
    "trg_tool_authorization_grants_immutable",
    "trg_tool_authorization_grants_no_delete",
    "trg_bug_target_releases_no_update",
    "trg_bug_target_releases_no_delete",
)


def _columns(db_path: Path, table: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1]: row for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def _indexes(db_path: Path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[1] for row in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'index'")}
    finally:
        conn.close()


def _triggers(db_path: Path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[1] for row in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")}
    finally:
        conn.close()


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _fk_actions(db_path: Path, table: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[6] for row in conn.execute(
            f"PRAGMA foreign_key_list({table})")}
    finally:
        conn.close()


def _copy(dest: Path, stems: list[str]) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for stem in stems:
        (dest / f"{stem}.sql").write_bytes((_MIGRATIONS / f"{stem}.sql").read_bytes())
    return dest


def _seed_legacy(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, created_at, updated_at)
            VALUES ('AGT-L', 'Legacy', 'human', 'developer', '{_TS}', '{_TS}');
            INSERT INTO agent_identities
              (id, name, kind, role, created_at, updated_at)
            VALUES ('AGT-X', 'Other', 'human', 'reviewer', '{_TS}', '{_TS}');
            INSERT INTO projects
              (id, name, description, status, created_at, updated_at, version)
            VALUES ('PRJ-L', 'Legacy', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               created_at, updated_at)
            VALUES ('TSK-L', 'PRJ-L', 'L', 'L', 'normal', 'easy',
                    '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES ('REV-L', 'TSK-L', 1, 'L', 'L', 'AGT-L', '{_TS}', '{"c" * 64}');
            UPDATE tasks SET current_revision_id = 'REV-L' WHERE id = 'TSK-L';
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               created_by, created_at, updated_at)
            VALUES ('PRF-L', 'PRJ-L', 'legacy-profile', 'Legacy', 'coder',
                    'AGT-L', '{_TS}', '{_TS}');
            INSERT INTO workers (id, name, status, registered_at)
            VALUES ('WRK-L', 'LegacyWorker', 'online', '{_TS}');
            INSERT INTO worker_instances (instance_id, worker_id, boot_id, started_at)
            VALUES ('WRI-L', 'WRK-L', 'boot-l', '{_TS}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, root_mandate_id,
               granted_by_actor_id, human_grantor_id, target_profile_id,
               allowed_actions_json, budget_envelope_json, status,
               created_at, updated_at)
            VALUES ('MND-L', 'PRJ-L', 'TSK-L', 'REV-L', 'MND-L', 'AGT-L',
                    'AGT-L', 'PRF-L', '["read"]', '{{}}', 'active',
                    '{_TS}', '{_TS}');
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               created_by, created_at, updated_at)
            VALUES ('AGI-L', 'PRJ-L', 'PRF-L', 'WRK-L', 'WRI-L', 'AGT-L',
                    '{_TS}', '{_TS}');
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, seq_no,
               executor_kind, opened_at)
            VALUES ('SES-L', 'PRJ-L', 'AGI-L', 'PRF-L', 1, 'local', '{_TS}');
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, attempt_no,
               idempotency_key, created_at)
            VALUES ('ATT-L', 'TSK-L', 'REV-L', 'WRK-L', 'AGT-L', 1,
                    'k-att-l', '{_TS}');
            INSERT INTO git_deliveries
              (id, project_id, task_id, revision_id, revision_no, attempt_id,
               base_sha, head_sha, branch_name, worktree_ref, changed_files_json,
               diff_summary, submitted_by, delivery_sha256, idempotency_key,
               created_at)
            VALUES ('DLV-L', 'PRJ-L', 'TSK-L', 'REV-L', 1, 'ATT-L',
                    '{"a" * 40}', '{"b" * 40}', 'feat/legacy', 'wt:legacy', '[]',
                    'legacy delivery', 'AGT-L', '{"c" * 64}', 'k-dlv-l', '{_TS}');
            INSERT INTO bug_cases
              (id, project_id, fingerprint_sha256, module_key, title, status,
               fix_round, created_at, updated_at, version)
            VALUES ('BUG-L', 'PRJ-L', '{"d" * 64}', 'module-x', 'Legacy bug',
                    'fixing', 1, '{_TS}', '{_TS}', 1);
            INSERT INTO skills
              (id, project_id, skill_key, name, summary, status,
               current_version_no, created_by, created_at, updated_at, version)
            VALUES ('SKL-L', 'PRJ-L', 'skill-x', 'Skill X', '', 'active', 1,
                    'AGT-L', '{_TS}', '{_TS}', 1);
            INSERT INTO skill_versions
              (id, project_id, skill_id, version_no, instruction, risk_level,
               content_sha256, change_reason, created_by, created_at)
            VALUES ('SKV-L', 'PRJ-L', 'SKL-L', 1, 'do x', 'low', '{"e" * 64}',
                    'initial version', 'AGT-L', '{_TS}');
            INSERT INTO release_builds
              (id, project_id, version_tag, git_commit_sha, artifact_uri,
               artifact_sha256, signature_ref, signature_status,
               platform_compat_json, status, created_by, created_at, updated_at)
            VALUES ('REL-L', 'PRJ-L', 'v1.0.0', '{"b" * 40}', 'mem://artifact',
                    '{"f" * 64}', 'sig:rel-l', 'verified', '{{}}', 'created',
                    'AGT-L', '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase6Migration022Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p6-mig022-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_p6_mig_pos_01_fresh_database_reaches_022(self) -> None:
        db_path = self.root / "fresh.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 22, "schema_version": _NEW_VERSION},
            )
            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT checksum FROM schema_migrations WHERE version = ?",
                    (_NEW_VERSION,),
                ),
                hashlib.sha256(
                    (_MIGRATIONS / f"{_NEW_VERSION}.sql").read_bytes()
                ).hexdigest(),
            )
            for table, columns in _TABLES.items():
                present = _columns(db_path, table)
                for column in columns:
                    self.assertIn(column, present, f"{table}.{column}")
            indexes = _indexes(db_path)
            for index in _INDEXES:
                self.assertIn(index, indexes)
            triggers = _triggers(db_path)
            for trigger in _TRIGGERS:
                self.assertIn(trigger, triggers)
            for table in _TABLES:
                actions = _fk_actions(db_path, table)
                self.assertTrue(actions, f"{table} must declare foreign keys")
                for fk_id, action in actions.items():
                    self.assertEqual(action, "RESTRICT", f"{table} fk {fk_id}")
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
            with database.engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA foreign_keys").scalar(), 1)
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA journal_mode").scalar(), "wal")
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            database.dispose()

    def test_p6_mig_pos_02_upgrade_021_to_022_and_idempotent(self) -> None:
        db_path = self.root / "up.db"
        legacy_stems = [
            p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))
            if p.stem <= _LEGACY_LAST
        ]
        legacy_dir = _copy(self.root / "legacy-migrations", legacy_stems)
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=legacy_dir)
            self.assertEqual(database.schema_state()["migrations"], 21)
            _seed_legacy(db_path)
            before = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in (
                    "agent_identities", "projects", "tasks", "task_revisions",
                    "agent_profiles", "workers", "worker_instances",
                    "task_mandates", "agent_instances", "agent_sessions",
                    "execution_attempts", "git_deliveries", "bug_cases",
                    "skills", "skill_versions", "release_builds",
                )
            }
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 22, "schema_version": _NEW_VERSION},
            )
            after = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in before
            }
            self.assertEqual(before, after)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                _insert_valid_rows(conn)
                conn.commit()
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                conn.close()
            counts = {table: 1 for table in _TABLES}
            database.migrate(migrations_dir=_MIGRATIONS)
            for table, expected in counts.items():
                self.assertEqual(
                    _scalar(db_path, f"SELECT COUNT(*) FROM {table}"), expected)
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
        finally:
            database.dispose()

    def test_p6_mig_neg_01_legacy_bytes_and_pure_append(self) -> None:
        for name, digest in _MIGRATION_SHA256.items():
            self.assertEqual(
                hashlib.sha256((_MIGRATIONS / name).read_bytes()).hexdigest(),
                digest, name,
            )
        text = (_MIGRATIONS / f"{_NEW_VERSION}.sql").read_text(encoding="utf-8")
        lowered = text.lower()
        self.assertNotIn("alter table", lowered)
        self.assertIsNone(re.search(r"\bdrop\s+(table|index|trigger)\b", lowered))
        self.assertEqual(len(list(_MIGRATIONS.glob("*.sql"))), 22)

    def test_p6_mig_neg_02_constraints_and_triggers(self) -> None:
        db_path = self.root / "neg.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                _insert_valid_rows(conn)
                conn.commit()
                _assert_remote_ci_rules(self, conn)
                _assert_branch_rules(self, conn)
                _assert_skill_rules(self, conn)
                _assert_tool_rules(self, conn)
                _assert_grant_rules(self, conn)
                _assert_bug_target_rules(self, conn)
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_orm_roundtrip(self) -> None:
        db_path = self.root / "orm.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            with Session(engine) as session:
                session.add(models.RemoteCiEvidence(
                    id="RCI-O", project_id="PRJ-L", task_id="TSK-L",
                    delivery_id="DLV-L", head_sha="b" * 40,
                    provider="github_actions", run_id="run-o", check_name="ci",
                    conclusion="success", exit_code=0, pr_number=1,
                    evidence_url="https://example.test/o",
                    evidence_sha256="a" * 64, recorded_by="AGT-L",
                    created_at=_TS))
                session.add(models.BranchProtectionEvidence(
                    id="BPE-O", project_id="PRJ-L", provider="github",
                    repo_ref="org/repo", branch="main", protected=1,
                    required_checks_json="[]", ruleset_ref=None, http_status=200,
                    verdict="protected", reason_code="", evidence_ref="https://x",
                    evidence_sha256="b" * 64, recorded_by="AGT-L",
                    verified_at=_TS))
                session.add(models.SkillSecurityReview(
                    id="SSR-O", project_id="PRJ-L", skill_id="SKL-L",
                    skill_version_no=1, review_level="S1", verdict="passed",
                    findings_json="[]", evidence_ref="mem://sr",
                    evidence_sha256="c" * 64, reviewer_actor_id="AGT-L",
                    created_at=_TS))
                session.add(models.ToolRegistryEntry(
                    id="TRE-O", project_id="PRJ-L", tool_key="tool-o",
                    display_name="Tool O", tool_kind="tool", provider="local",
                    risk_level="low", credential_ref="vault://o",
                    scopes_json="[]", status="pending", status_reason=None,
                    decided_by=None, decided_at=None, created_by="AGT-L",
                    created_at=_TS, updated_at=_TS, version=1))
                session.commit()
            with Session(engine) as session:
                session.add(models.ToolAuthorizationGrant(
                    id="TAG-O", project_id="PRJ-L", tool_registry_id="TRE-O",
                    task_id="TSK-L", mandate_id="MND-L",
                    agent_instance_id="AGI-L", session_id="SES-L",
                    action="tool.invoke", scope_json="{}", status="active",
                    granted_by="AGT-L", granted_at=_TS, expires_at=None,
                    revoked_by=None, revoked_at=None, revoke_reason=None,
                    version=1))
                session.add(models.BugTargetRelease(
                    id="BTR-O", project_id="PRJ-L", bug_case_id="BUG-L",
                    fix_task_id="TSK-L", fix_round=1, delivery_id="DLV-L",
                    release_build_id="REL-L", version_tag="v1.0.0",
                    verified_head_sha="b" * 40, target_env="staging",
                    bound_by="AGT-L", bound_at=_TS))
                session.commit()
            with Session(engine) as session:
                self.assertEqual(
                    session.get(models.RemoteCiEvidence, "RCI-O").exit_code, 0)
                self.assertEqual(
                    session.get(models.BranchProtectionEvidence, "BPE-O").verdict,
                    "protected")
                self.assertEqual(
                    session.get(models.SkillSecurityReview, "SSR-O").review_level,
                    "S1")
                self.assertEqual(
                    session.get(models.ToolRegistryEntry, "TRE-O").status,
                    "pending")
                self.assertEqual(
                    session.get(models.ToolAuthorizationGrant, "TAG-O").action,
                    "tool.invoke")
                self.assertEqual(
                    session.get(models.BugTargetRelease, "BTR-O").target_env,
                    "staging")
        finally:
            engine.dispose()
            database.dispose()


def _insert_valid_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO remote_ci_evidence (id, project_id, task_id, delivery_id,"
        " head_sha, provider, run_id, check_name, conclusion, exit_code,"
        " pr_number, evidence_url, evidence_sha256, recorded_by, created_at)"
        " VALUES ('RCI-1','PRJ-L','TSK-L','DLV-L',?,'github_actions','run-1',"
        "'ci','success',0,1,'https://example.test/1',?,'AGT-L',?)",
        ("b" * 40, "a" * 64, _TS))
    conn.execute(
        "INSERT INTO branch_protection_evidence (id, project_id, provider,"
        " repo_ref, branch, protected, required_checks_json, http_status,"
        " verdict, reason_code, evidence_ref, evidence_sha256, recorded_by,"
        " verified_at) VALUES ('BPE-1','PRJ-L','github','org/repo','main',1,"
        "'[]',200,'protected','','https://example.test/bp',?,'AGT-L',?)",
        ("b" * 64, _TS))
    conn.execute(
        "INSERT INTO skill_security_reviews (id, project_id, skill_id,"
        " skill_version_no, review_level, verdict, findings_json, evidence_ref,"
        " evidence_sha256, reviewer_actor_id, created_at)"
        " VALUES ('SSR-1','PRJ-L','SKL-L',1,'S1','passed','[]','mem://sr1',?,"
        "'AGT-L',?)", ("c" * 64, _TS))
    conn.execute(
        "INSERT INTO tool_registry_entries (id, project_id, tool_key,"
        " display_name, tool_kind, provider, risk_level, credential_ref,"
        " scopes_json, status, status_reason, decided_by, decided_at, created_by,"
        " created_at, updated_at, version) VALUES ('TRE-1','PRJ-L','tool-1',"
        "'Tool 1','tool','local','low','vault://1','[]','pending',NULL,NULL,"
        "NULL,'AGT-L',?,?,1)", (_TS, _TS))
    conn.execute(
        "INSERT INTO tool_authorization_grants (id, project_id,"
        " tool_registry_id, task_id, mandate_id, agent_instance_id, session_id,"
        " action, scope_json, status, granted_by, granted_at, version)"
        " VALUES ('TAG-1','PRJ-L','TRE-1','TSK-L','MND-L','AGI-L','SES-L',"
        "'tool.invoke','{}','active','AGT-L',?,1)", (_TS,))
    conn.execute(
        "INSERT INTO bug_target_releases (id, project_id, bug_case_id,"
        " fix_task_id, fix_round, delivery_id, release_build_id, version_tag,"
        " verified_head_sha, target_env, bound_by, bound_at)"
        " VALUES ('BTR-1','PRJ-L','BUG-L','TSK-L',1,'DLV-L','REL-L','v1.0.0',?,"
        "'staging','AGT-L',?)", ("b" * 40, _TS))


def _expect_integrity_error(test: unittest.TestCase, conn: sqlite3.Connection,
                            sql: str, params: tuple = ()) -> None:
    with test.assertRaises(sqlite3.IntegrityError, msg=sql):
        conn.execute(sql, params)
    conn.rollback()


def _assert_remote_ci_rules(test: unittest.TestCase,
                            conn: sqlite3.Connection) -> None:
    _expect_integrity_error(
        test, conn,
        "INSERT INTO remote_ci_evidence (id, project_id, task_id, delivery_id,"
        " head_sha, provider, run_id, check_name, conclusion, exit_code,"
        " pr_number, evidence_url, evidence_sha256, recorded_by, created_at)"
        " VALUES ('RCI-N0','PRJ-L','TSK-L','DLV-NOPE',?,'github_actions',"
        "'run-n0','ci','success',0,1,'https://e',?,'AGT-L',?)",
        ("b" * 40, "a" * 64, _TS))
    _expect_integrity_error(
        test, conn,
        "INSERT INTO remote_ci_evidence (id, project_id, task_id, delivery_id,"
        " head_sha, provider, run_id, check_name, conclusion, exit_code,"
        " pr_number, evidence_url, evidence_sha256, recorded_by, created_at)"
        " VALUES ('RCI-N1','PRJ-L','TSK-L','DLV-L',?,'github_actions','run-n1',"
        "'ci','success',NULL,1,'https://e',?,'AGT-L',?)",
        ("b" * 40, "a" * 64, _TS))
    _expect_integrity_error(
        test, conn,
        "INSERT INTO remote_ci_evidence (id, project_id, task_id, delivery_id,"
        " head_sha, provider, run_id, check_name, conclusion, exit_code,"
        " pr_number, evidence_url, evidence_sha256, recorded_by, created_at)"
        " VALUES ('RCI-N2','PRJ-L','TSK-L','DLV-L',?,'github_actions','run-n2',"
        "'ci','failure',0,1,'https://e',?,'AGT-L',?)",
        ("b" * 40, "a" * 64, _TS))
    _expect_integrity_error(
        test, conn,
        "INSERT INTO remote_ci_evidence (id, project_id, task_id, delivery_id,"
        " head_sha, provider, run_id, check_name, conclusion, exit_code,"
        " pr_number, evidence_url, evidence_sha256, recorded_by, created_at)"
        " VALUES ('RCI-N3','PRJ-L','TSK-L','DLV-L',?,'github_actions','run-1',"
        "'ci','success',0,1,'https://e',?,'AGT-L',?)",
        ("b" * 40, "a" * 64, _TS))
    _expect_integrity_error(
        test, conn,
        "UPDATE remote_ci_evidence SET conclusion='failure' WHERE id='RCI-1'")
    _expect_integrity_error(
        test, conn, "DELETE FROM remote_ci_evidence WHERE id='RCI-1'")
    conn.execute(
        "INSERT INTO remote_ci_evidence (id, project_id, task_id, delivery_id,"
        " head_sha, provider, run_id, check_name, conclusion, exit_code,"
        " pr_number, evidence_url, evidence_sha256, recorded_by, created_at)"
        " VALUES ('RCI-P2','PRJ-L','TSK-L','DLV-L',?,'gitlab_ci','run-p2',"
        "'ci','failure',7,2,'https://e',?,'AGT-L',?)",
        ("b" * 40, "a" * 64, _TS))
    conn.commit()


def _assert_branch_rules(test: unittest.TestCase,
                         conn: sqlite3.Connection) -> None:
    base = (
        "INSERT INTO branch_protection_evidence (id, project_id, provider,"
        " repo_ref, branch, protected, required_checks_json, http_status,"
        " verdict, reason_code, evidence_ref, evidence_sha256, recorded_by,"
        " verified_at) VALUES (?, 'PRJ-L', 'github', 'org/repo', 'main', ?,"
        " '[]', ?, ?, '', 'https://e', ?, 'AGT-L', ?)")
    digest = "b" * 64
    _expect_integrity_error(
        test, conn,
        "INSERT INTO branch_protection_evidence (id, project_id, provider,"
        " repo_ref, branch, protected, required_checks_json, http_status,"
        " verdict, reason_code, evidence_ref, evidence_sha256, recorded_by,"
        " verified_at) VALUES ('BPE-N0','PRJ-L','github','org/repo','main',1,"
        " '[]',200,'protected','','https://e',?,'AGT-NOPE',?)",
        (digest, _TS))
    _expect_integrity_error(
        test, conn, base,
        ("BPE-N1", 1, None, "protected", digest, _TS))
    _expect_integrity_error(
        test, conn, base,
        ("BPE-N2", 1, 403, "unverifiable", digest, _TS))
    _expect_integrity_error(
        test, conn, base,
        ("BPE-N3", 1, 201, "protected", digest, _TS))
    _expect_integrity_error(
        test, conn, base,
        ("BPE-N4", 1, None, "blocked", digest, _TS))
    for row in (
        ("BPE-P2", 0, 200, "unprotected"),
        ("BPE-P3", 0, 403, "unverifiable"),
        ("BPE-P4", 0, None, "blocked"),
        ("BPE-P5", 0, 429, "blocked"),
    ):
        conn.execute(base, (*row, digest, _TS))
    conn.commit()
    _expect_integrity_error(
        test, conn,
        "UPDATE branch_protection_evidence SET verdict='protected'"
        " WHERE id='BPE-1'")
    _expect_integrity_error(
        test, conn, "DELETE FROM branch_protection_evidence WHERE id='BPE-1'")


def _assert_skill_rules(test: unittest.TestCase,
                        conn: sqlite3.Connection) -> None:
    base = (
        "INSERT INTO skill_security_reviews (id, project_id, skill_id,"
        " skill_version_no, review_level, verdict, findings_json, evidence_ref,"
        " evidence_sha256, reviewer_actor_id, created_at)"
        " VALUES (?, 'PRJ-L', 'SKL-L', ?, ?, ?, ?, 'mem://sr', ?, ?, ?)")
    digest = "c" * 64
    _expect_integrity_error(
        test, conn, base,
        ("SSR-N1", 1, "S1", "passed", "[]", digest, "AGT-X", _TS))
    _expect_integrity_error(
        test, conn, base,
        ("SSR-N2", 1, "S2", "failed", "[]", digest, "AGT-L", _TS))
    _expect_integrity_error(
        test, conn, base,
        ("SSR-N3", 99, "S1", "passed", "[]", digest, "AGT-L", _TS))
    conn.execute(base, ("SSR-P2", 1, "S2", "passed", "[]", digest, "AGT-L", _TS))
    conn.execute(base, ("SSR-P3", 1, "S3", "passed", "[]", digest, "AGT-L", _TS))
    conn.commit()
    _expect_integrity_error(
        test, conn,
        "UPDATE skill_security_reviews SET verdict='failed' WHERE id='SSR-1'")
    _expect_integrity_error(
        test, conn, "DELETE FROM skill_security_reviews WHERE id='SSR-1'")


def _assert_tool_rules(test: unittest.TestCase,
                       conn: sqlite3.Connection) -> None:
    _expect_integrity_error(
        test, conn,
        "INSERT INTO tool_registry_entries (id, project_id, tool_key,"
        " display_name, tool_kind, provider, risk_level, credential_ref,"
        " scopes_json, status, created_by, created_at, updated_at, version)"
        " VALUES ('TRE-N0','PRJ-L','tool-0','Tool 0','tool','local','low',"
        "'vault://0','[]','pending','AGT-NOPE',?,?,1)", (_TS, _TS))
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_registry_entries SET scopes_json='[\"admin\"]'"
        " WHERE id='TRE-1'")
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_registry_entries SET risk_level='high' WHERE id='TRE-1'")
    _expect_integrity_error(
        test, conn,
        "INSERT INTO tool_registry_entries (id, project_id, tool_key,"
        " display_name, tool_kind, provider, risk_level, credential_ref,"
        " scopes_json, status, created_by, created_at, updated_at, version)"
        " VALUES ('TRE-N1','PRJ-L','tool-1','Tool Dup','tool','local','low',"
        "'vault://n','[]','pending','AGT-L',?,?,1)", (_TS, _TS))
    conn.execute(
        "UPDATE tool_registry_entries SET status='approved', decided_by='AGT-L',"
        " decided_at=?, version=2 WHERE id='TRE-1'", (_TS,))
    conn.commit()
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_registry_entries SET decided_by=NULL WHERE id='TRE-1'")
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_registry_entries SET status='pending' WHERE id='TRE-1'")
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_registry_entries SET status='revoked', status_reason=''"
        " WHERE id='TRE-1'")
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_registry_entries SET status='revoked', status_reason='short'"
        " WHERE id='TRE-1'")
    conn.execute(
        "UPDATE tool_registry_entries SET status='revoked',"
        " status_reason='security risk detected', version=3 WHERE id='TRE-1'")
    conn.commit()
    _expect_integrity_error(
        test, conn, "DELETE FROM tool_registry_entries WHERE id='TRE-1'")
    conn.execute(
        "INSERT INTO tool_registry_entries (id, project_id, tool_key,"
        " display_name, tool_kind, provider, risk_level, credential_ref,"
        " scopes_json, status, created_by, created_at, updated_at, version)"
        " VALUES ('TRE-2','PRJ-L','tool-2','Tool 2','mcp','local','medium',"
        "'vault://2','[]','pending','AGT-L',?,?,1)", (_TS, _TS))
    conn.execute(
        "UPDATE tool_registry_entries SET status='disabled', version=2"
        " WHERE id='TRE-2'")
    conn.commit()


def _assert_grant_rules(test: unittest.TestCase,
                        conn: sqlite3.Connection) -> None:
    base = (
        "INSERT INTO tool_authorization_grants (id, project_id,"
        " tool_registry_id, task_id, mandate_id, agent_instance_id, session_id,"
        " action, scope_json, status, granted_by, granted_at,"
        " revoked_by, revoked_at, revoke_reason, version)"
        " VALUES (?, 'PRJ-L', 'TRE-2', 'TSK-L', 'MND-L', 'AGI-L', 'SES-L',"
        " 'tool.invoke', '{}', ?, 'AGT-L', ?, ?, ?, ?, 1)")
    _expect_integrity_error(
        test, conn,
        "INSERT INTO tool_authorization_grants (id, project_id,"
        " tool_registry_id, task_id, mandate_id, action, status, granted_by,"
        " granted_at, version) VALUES ('TAG-N0','PRJ-L','TRE-NOPE','TSK-L',"
        " 'MND-L','tool.invoke','active','AGT-L',?,1)", (_TS,))
    _expect_integrity_error(
        test, conn, base,
        ("TAG-N1", "revoked", _TS, None, None, None))
    _expect_integrity_error(
        test, conn, base,
        ("TAG-N2", "revoked", _TS, "AGT-L", _TS, "short"))
    _expect_integrity_error(
        test, conn, base,
        ("TAG-N3", "active", _TS, "AGT-L", _TS, "revoked but active"))
    _expect_integrity_error(
        test, conn,
        "INSERT INTO tool_authorization_grants (id, project_id,"
        " tool_registry_id, task_id, mandate_id, agent_instance_id, session_id,"
        " action, scope_json, status, granted_by, granted_at, version)"
        " VALUES ('TAG-N4','PRJ-L','TRE-1','TSK-L','MND-L','AGI-L','SES-L',"
        " 'tool.invoke','{}','active','AGT-L',?,1)", (_TS,))
    conn.execute(
        "UPDATE tool_authorization_grants SET status='expired', version=2"
        " WHERE id='TAG-1'")
    conn.commit()
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_authorization_grants SET status='active' WHERE id='TAG-1'")
    _expect_integrity_error(
        test, conn,
        "UPDATE tool_authorization_grants SET action='tool.admin'"
        " WHERE id='TAG-1'")
    _expect_integrity_error(
        test, conn, "DELETE FROM tool_authorization_grants WHERE id='TAG-1'")
    conn.execute(base, ("TAG-P2", "revoked", _TS, "AGT-L", _TS,
                        "owner revoked grant"))
    conn.commit()


def _assert_bug_target_rules(test: unittest.TestCase,
                             conn: sqlite3.Connection) -> None:
    base = (
        "INSERT INTO bug_target_releases (id, project_id, bug_case_id,"
        " fix_task_id, fix_round, delivery_id, release_build_id, version_tag,"
        " verified_head_sha, target_env, bound_by, bound_at)"
        " VALUES (?, 'PRJ-L', 'BUG-L', 'TSK-L', ?, 'DLV-L', NULL, 'v1.0.0', ?,"
        " ?, 'AGT-L', ?)")
    _expect_integrity_error(
        test, conn,
        "INSERT INTO bug_target_releases (id, project_id, bug_case_id,"
        " fix_task_id, fix_round, delivery_id, version_tag, verified_head_sha,"
        " target_env, bound_by, bound_at) VALUES ('BTR-N0','PRJ-L','BUG-NOPE',"
        " 'TSK-L',1,'DLV-L','v1.0.0',?,'qa','AGT-L',?)",
        ("b" * 40, _TS))
    _expect_integrity_error(
        test, conn, base, ("BTR-N1", 1, "b" * 40, "staging", _TS))
    _expect_integrity_error(
        test, conn, base, ("BTR-N2", 0, "b" * 40, "prod", _TS))
    _expect_integrity_error(
        test, conn, base, ("BTR-N3", 2, "Z" * 40, "prod", _TS))
    conn.execute(base, ("BTR-P2", 2, "b" * 40, "prod", _TS))
    conn.commit()
    _expect_integrity_error(
        test, conn,
        "UPDATE bug_target_releases SET target_env='staging' WHERE id='BTR-1'")
    _expect_integrity_error(
        test, conn, "DELETE FROM bug_target_releases WHERE id='BTR-1'")


if __name__ == "__main__":
    unittest.main()
