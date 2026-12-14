import hashlib

from tests.stage4_multimodule_ci import helpers as s4

ROOT = s4.ROOT

KS_TABLES = (
    "knowledge_entries",
    "knowledge_entry_versions",
    "skills",
    "skill_versions",
    "skill_review_events",
    "knowledge_skill_refs",
    "knowledge_skill_events",
)
KS_TRIGGERS = (
    "trg_knowledge_entry_versions_no_update",
    "trg_knowledge_entry_versions_no_delete",
    "trg_skill_versions_no_update",
    "trg_skill_versions_no_delete",
    "trg_skill_review_events_no_update",
    "trg_skill_review_events_no_delete",
    "trg_knowledge_skill_refs_no_update",
    "trg_knowledge_skill_refs_no_delete",
    "trg_knowledge_skill_events_no_update",
    "trg_knowledge_skill_events_no_delete",
)


def test_mig_ks01_tables_and_triggers(client, db_url):
    health = client.get("/health").json()
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"
    tables = s4.table_names(db_url)
    for name in KS_TABLES:
        assert name in tables
    triggers = s4.trigger_names(db_url)
    for name in KS_TRIGGERS:
        assert name in triggers


def test_mig_ks02_existing_migrations_unchanged(client, db_url):
    client.get("/health")
    checksums = s4.migration_checksums(db_url)
    files = sorted((ROOT / "migrations").glob("*.sql"))[:12]
    assert len(files) == 12
    for path in files:
        assert checksums[path.stem] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "013_knowledge_skill_ledger" in checksums


def test_mig_ks03_assertions_track_013():
    targets = [
        ROOT / "tests/stage2_xingbu/test_xingbu_acceptance.py",
        ROOT / "tests/stage2_cabinet/test_git_merge_cabinet.py",
        ROOT / "tests/stage2_mvp_e2e/test_stage2_mvp_abc.py",
        ROOT / "tests/stage3_worker_daemon/test_daemon_fencing.py",
        ROOT / "tests/stage3_worker_fencing/test_fencing_concurrency.py",
        ROOT / "tests/stage3_worker_pool_queue/test_worker_pool_queue.py",
        ROOT / "tests/stage4_multimodule_ci/test_multimodule_ci.py",
        ROOT / "tests/stage5_bug_lifecycle/test_bug_migrations.py",
        ROOT / "tests/stage5_release_rollback/test_migrations.py",
        ROOT / "tests/stage6_org_governance/test_migrations.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert "009_multimodule_ci_merge_tier" in text, path
        assert "010_bug_lifecycle_ledger" in text, path
        assert "011_release_rollback_ledger" in text, path
        assert "012_org_governance_ledger" in text, path
        assert "013_knowledge_skill_ledger" in text, path
        assert "020_phase4_memory_context" in text, path
        assert "021_phase5_autonomy_selfhealing" in text, path
        assert "022_phase6_governance_delivery" in text, path
        assert "023_phase7_gui_observability" in text, path
        assert "== 23" in text, path