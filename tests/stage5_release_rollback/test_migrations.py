import hashlib

from tests.stage5_release_rollback import helpers as r

ROOT = r.s4.ROOT


def test_mig_rel01_011_tables_and_triggers(client, db_url):
    health = client.get("/health").json()
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"
    tables = r.s4.table_names(db_url)
    for name in (
        "release_builds",
        "release_build_events",
        "release_approvals",
        "release_deployments",
        "release_rollbacks",
        "environment_active_releases",
    ):
        assert name in tables
    triggers = r.s4.trigger_names(db_url)
    for name in (
        "trg_release_build_events_no_update",
        "trg_release_build_events_no_delete",
        "trg_release_approvals_no_update",
        "trg_release_approvals_no_delete",
        "trg_release_deployments_no_update",
        "trg_release_deployments_no_delete",
        "trg_release_rollbacks_no_update",
        "trg_release_rollbacks_no_delete",
    ):
        assert name in triggers


def test_mig_rel02_existing_migrations_unchanged(client, db_url):
    client.get("/health")
    checksums = r.s4.migration_checksums(db_url)
    files = sorted((ROOT / "migrations").glob("*.sql"))[:12]
    assert len(files) == 12
    for path in files:
        assert checksums[path.stem] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "011_release_rollback_ledger" in checksums
    assert "012_org_governance_ledger" in checksums
    assert "013_knowledge_skill_ledger" in checksums


def test_mig_rel03_assertions_track_013_and_keep_009_010_011_012():
    targets = [
        ROOT / "tests/stage2_xingbu/test_xingbu_acceptance.py",
        ROOT / "tests/stage2_cabinet/test_git_merge_cabinet.py",
        ROOT / "tests/stage2_mvp_e2e/test_stage2_mvp_abc.py",
        ROOT / "tests/stage3_worker_daemon/test_daemon_fencing.py",
        ROOT / "tests/stage3_worker_fencing/test_fencing_concurrency.py",
        ROOT / "tests/stage3_worker_pool_queue/test_worker_pool_queue.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        assert "011_release_rollback_ledger" in text, path
        assert "012_org_governance_ledger" in text, path
        assert "013_knowledge_skill_ledger" in text, path
        assert "020_phase4_memory_context" in text, path
        assert "021_phase5_autonomy_selfhealing" in text, path
        assert "022_phase6_governance_delivery" in text, path
        assert "023_phase7_gui_observability" in text, path
        assert "010_bug_lifecycle_ledger" in text, path
        assert "009_multimodule_ci_merge_tier" in text, path
        assert "== 23" in text, path
    stage4 = (
        ROOT / "tests/stage4_multimodule_ci/test_multimodule_ci.py"
    ).read_text(encoding="utf-8")
    assert "011_release_rollback_ledger" in stage4
    assert "012_org_governance_ledger" in stage4
    assert "013_knowledge_skill_ledger" in stage4
    assert "020_phase4_memory_context" in stage4
    assert "021_phase5_autonomy_selfhealing" in stage4
    assert "022_phase6_governance_delivery" in stage4
    assert "023_phase7_gui_observability" in stage4
    assert "010_bug_lifecycle_ledger" in stage4
    assert "009_multimodule_ci_merge_tier" in stage4
    assert "== 23" in stage4


def test_reg_rel01_existing_task_flow_still_works(client):
    team = r.team(client)
    created = r.s4.h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="reg-release-task",
        title="regression release task",
    )
    assert created["task"]["lifecycle_status"] == "draft"