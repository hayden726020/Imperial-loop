import hashlib

from tests.stage1 import test_ledger as h
from tests.stage4_multimodule_ci import helpers as s4

ROOT = s4.ROOT


def test_mig01_nine_migrations_and_core_tables(client, db_url):
    health = client.get("/health").json()
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"
    stems = sorted(path.stem for path in (ROOT / "migrations").glob("*.sql"))
    assert stems[-1] == "023_phase7_gui_observability"
    tables = s4.table_names(db_url)
    for name in (
        "project_module_rules",
        "delivery_module_snapshots",
        "ci_check_results",
        "review_layer_results",
        "merge_approvals",
    ):
        assert name in tables
    triggers = s4.trigger_names(db_url)
    assert "trg_delivery_module_snapshots_no_update" in triggers
    assert "trg_review_layer_results_no_update" in triggers
    assert "trg_merge_approvals_no_update" in triggers


def test_mig02_existing_migrations_keep_checksums(client, db_url):
    client.get("/health")
    checksums = s4.migration_checksums(db_url)
    files = sorted((ROOT / "migrations").glob("*.sql"))[:8]
    assert len(files) == 8
    for path in files:
        assert checksums[path.stem] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "009_multimodule_ci_merge_tier" in checksums


def test_mig03_existing_assertions_track_new_schema():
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
        assert "009_multimodule_ci_merge_tier" in text, path
        assert "== 23" in text, path
        assert "010_bug_lifecycle_ledger" in text, path
        assert "011_release_rollback_ledger" in text, path
        assert "012_org_governance_ledger" in text, path
        assert "013_knowledge_skill_ledger" in text, path
        assert "020_phase4_memory_context" in text, path
        assert "021_phase5_autonomy_selfhealing" in text, path
        assert "022_phase6_governance_delivery" in text, path
        assert "023_phase7_gui_observability" in text, path


def test_mm01_rule_crud_and_project_isolation(client):
    team = s4.team(client)
    created = s4.create_rule(client, team, "mm1")
    assert created.status_code == 200, created.text
    rule = created.json()["rule"]
    assert rule["min_merge_tier"] == "M2"
    listed = client.get(
        f"/api/v1/projects/{team['project']['id']}/module-rules",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    updated = s4.patch(
        client,
        team["developer_token"],
        f"/api/v1/module-rules/{rule['rule_id']}",
        {"expected_version": 1, "min_merge_tier": "M3"},
        "mm1-update",
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["rule"]["min_merge_tier"] == "M3"
    stale = s4.patch(
        client,
        team["developer_token"],
        f"/api/v1/module-rules/{rule['rule_id']}",
        {"expected_version": 1, "min_merge_tier": "M1"},
        "mm1-stale",
    )
    assert stale.status_code == 409
    cross = client.get(
        f"/api/v1/projects/{team['other_project']['id']}/module-rules",
        headers=h.auth(team["developer_token"]),
    )
    assert cross.status_code == 403
    deleted = s4.delete(
        client,
        team["developer_token"],
        f"/api/v1/module-rules/{rule['rule_id']}",
        "mm1-delete",
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] is True
    invalid = s4.create_rule(client, team, "mm1-bad", prefixes=("../secret/",))
    assert invalid.status_code == 422


def test_mm02_path_prefix_segment_boundary(client, db_url):
    team = s4.team(client)
    created = s4.create_rule(
        client,
        team,
        "mm2",
        module_key="src-a",
        prefixes=("src/a/",),
        checks=("unit-a",),
        layers=(),
        tier="M1",
    )
    assert created.status_code == 200, created.text
    _task, delivery, _attempt = s4.testing_task(
        client, team, "mm2a", changed_files=("src/a/x.py",)
    )
    matched = s4.snapshot(db_url, delivery["delivery_id"])
    assert matched["matched_modules"] == ["src-a"]
    assert matched["required_ci_checks"] == ["unit-a"]
    assert matched["min_merge_tier"] == "M1"
    _task2, delivery2, _attempt2 = s4.testing_task(
        client, team, "mm2b", changed_files=("src/ab/y.py",)
    )
    unmatched = s4.snapshot(db_url, delivery2["delivery_id"])
    assert unmatched["matched_modules"] == []
    assert unmatched["required_ci_checks"] == []
    assert unmatched["min_merge_tier"] == "M1"


def test_mm03_unregistered_project_keeps_zero_break(client, db_url):
    team = s4.team(client)
    task, delivery, attempt = s4.testing_task(client, team, "mm3")
    snap = s4.snapshot(db_url, delivery["delivery_id"])
    assert snap["matched_modules"] == []
    assert snap["min_merge_tier"] == "M1"
    reviewed = s4.review(client, team, task, attempt, "mm3")
    assert reviewed.status_code == 200, reviewed.text
    gate = s4.gate(client, team["developer_token"], task)
    assert gate.status_code == 200
    assert gate.json()["allowed"] is True
    assert s4.reason_codes(gate) == []


def test_mm04_snapshot_frozen_against_rule_changes(client, db_url):
    team = s4.team(client)
    created = s4.create_rule(
        client, team, "mm4", prefixes=("control_plane/",), tier="M2"
    )
    rule = created.json()["rule"]
    _task, delivery, _attempt = s4.testing_task(client, team, "mm4a")
    assert s4.snapshot(db_url, delivery["delivery_id"])["min_merge_tier"] == "M2"
    updated = s4.patch(
        client,
        team["developer_token"],
        f"/api/v1/module-rules/{rule['rule_id']}",
        {
            "expected_version": 1,
            "min_merge_tier": "M3",
            "path_prefixes": ["docs/"],
        },
        "mm4-update",
    )
    assert updated.status_code == 200, updated.text
    frozen = s4.snapshot(db_url, delivery["delivery_id"])
    assert frozen["min_merge_tier"] == "M2"
    assert frozen["matched_modules"] == ["control-plane"]
    _task2, delivery2, _attempt2 = s4.testing_task(client, team, "mm4b")
    fresh = s4.snapshot(db_url, delivery2["delivery_id"])
    assert fresh["matched_modules"] == []
    assert fresh["min_merge_tier"] == "M1"


def test_ci01_record_replay_conflict_and_fresh_key(client, db_url):
    team = s4.team(client)
    _task, delivery, _attempt = s4.testing_task(client, team, "ci1")
    delivery_id = delivery["delivery_id"]
    first = s4.record_ci(
        client,
        team["developer_token"],
        delivery_id,
        "ci1",
        status="pending",
    )
    assert first.status_code == 200, first.text
    check_id = first.json()["ci_check"]["ci_check_id"]
    replay = s4.record_ci(
        client,
        team["developer_token"],
        delivery_id,
        "ci1",
        status="pending",
    )
    assert replay.status_code == 200
    assert replay.json()["ci_check"]["ci_check_id"] == check_id
    conflict = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/git-deliveries/{delivery_id}/ci-checks",
        {
            "head_sha": s4.HEAD,
            "check_name": "unit",
            "status": "passed",
            "exit_code": 0,
            "evidence_sha256": s4.EVID,
            "run_ref": "local/different",
        },
        "ci1-ci",
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    terminal = s4.record_ci(
        client,
        team["developer_token"],
        delivery_id,
        "ci1b",
        status="passed",
        exit_code=0,
    )
    assert terminal.status_code == 200, terminal.text
    assert terminal.json()["ci_check"]["status"] == "passed"
    listed = client.get(
        f"/api/v1/git-deliveries/{delivery_id}/ci-checks",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["status"] == "passed"


def test_ci02_head_binding_rejects_wrong_sha(client):
    team = s4.team(client)
    _task, delivery, _attempt = s4.testing_task(client, team, "ci2")
    response = s4.record_ci(
        client,
        team["developer_token"],
        delivery["delivery_id"],
        "ci2",
        head=s4.HEAD2,
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "head_sha_mismatch"


def test_ci03_terminal_state_is_immutable(client):
    team = s4.team(client)
    _task, delivery, _attempt = s4.testing_task(client, team, "ci3")
    passed = s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "ci3", status="passed"
    )
    assert passed.status_code == 200, passed.text
    changed = s4.record_ci(
        client,
        team["developer_token"],
        delivery["delivery_id"],
        "ci3b",
        status="failed",
        exit_code=1,
    )
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "ci_check_final"


def test_ci04_gate_and_merge_share_ci_reason_codes(client):
    team = s4.team(client)
    created = s4.create_rule(
        client, team, "ci4", checks=("unit",), layers=(), tier="M1"
    )
    assert created.status_code == 200, created.text
    task, delivery, attempt = s4.testing_task(client, team, "ci4")
    reviewed = s4.review(client, team, task, attempt, "ci4")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    gate = s4.gate(client, team["developer_token"], task)
    assert gate.status_code == 200
    assert "module_ci_missing" in s4.reason_codes(gate)
    failed_ci = s4.record_ci(
        client,
        team["developer_token"],
        delivery["delivery_id"],
        "ci4b",
        status="failed",
        exit_code=1,
    )
    assert failed_ci.status_code == 200, failed_ci.text
    gate2 = s4.gate(client, team["developer_token"], task)
    assert "module_ci_failed" in s4.reason_codes(gate2)
    merged = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "ci4"
    )
    assert merged.status_code == 409
    assert merged.json()["error"]["code"] == "module_ci_failed"


def test_layer01_functional_derived_and_reserved(client, db_url):
    team = s4.team(client)
    created = s4.create_rule(client, team, "ly1", layers=("security",), tier="M2")
    assert created.status_code == 200, created.text
    task, _delivery, attempt = s4.testing_task(client, team, "ly1")
    reviewed = s4.review(client, team, task, attempt, "ly1")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    layers = client.get(
        f"/api/v1/acceptance-reviews/{review_id}/layers",
        headers=h.auth(team["tester_token"]),
    )
    assert layers.status_code == 200
    assert [item["layer"] for item in layers.json()["items"]] == ["functional"]
    assert layers.json()["items"][0]["verdict"] == "passed"
    reserved = s4.layer(
        client, team["tester_token"], review_id, "functional", "ly1-r"
    )
    assert reserved.status_code == 409
    assert reserved.json()["error"]["code"] == "layer_reserved"


def test_layer01b_self_acceptance_rolls_back_review(client, db_url):
    team = s4.team(client)
    created = s4.create_rule(client, team, "ly1b", layers=("security",), tier="M2")
    assert created.status_code == 200, created.text
    task, _delivery, attempt = s4.testing_task(
        client, team, "ly1b", submitter="governor_token"
    )
    before = s4.count(db_url, "acceptance_reviews", "task_id=?", (task["id"],))
    rejected = s4.review(
        client, team, task, attempt, "ly1b", token=team["governor_token"]
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "self_acceptance_forbidden"
    assert (
        s4.count(db_url, "acceptance_reviews", "task_id=?", (task["id"],)) == before
    )
    assert (
        s4.count(db_url, "review_layer_results", "task_id=?", (task["id"],)) == 0
    )


def test_layer02_failed_layer_not_offset_by_other_passes(client):
    team = s4.team(client)
    created = s4.create_rule(
        client, team, "ly2", layers=("security", "architecture"), tier="M1"
    )
    assert created.status_code == 200, created.text
    task, delivery, attempt = s4.testing_task(client, team, "ly2")
    reviewed = s4.review(client, team, task, attempt, "ly2")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    ci = s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "ly2"
    )
    assert ci.status_code == 200, ci.text
    gate = s4.gate(client, team["developer_token"], task)
    assert "review_layer_missing" in s4.reason_codes(gate)
    failed = s4.layer(
        client,
        team["governor_token"],
        review_id,
        "security",
        "ly2-s",
        verdict="failed",
        failure_reason="security gap found during layered review",
    )
    assert failed.status_code == 200, failed.text
    extra = s4.extra_tester(client, team, "ly2-extra")
    passed = s4.layer(
        client, extra["token"], review_id, "architecture", "ly2-a"
    )
    assert passed.status_code == 200, passed.text
    gate2 = s4.gate(client, team["developer_token"], task)
    assert "review_layer_failed" in s4.reason_codes(gate2)
    merged = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "ly2"
    )
    assert merged.status_code == 409
    assert merged.json()["error"]["code"] == "review_layer_failed"


def test_layer03_reviewer_isolation_and_cross_layer_conflict(client):
    team = s4.team(client)
    created = s4.create_rule(
        client, team, "ly3", layers=("security", "architecture"), tier="M1"
    )
    assert created.status_code == 200, created.text
    task, _delivery, attempt = s4.testing_task(client, team, "ly3")
    reviewed = s4.review(client, team, task, attempt, "ly3")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    first = s4.layer(
        client, team["governor_token"], review_id, "security", "ly3-s"
    )
    assert first.status_code == 200, first.text
    same_actor = s4.layer(
        client, team["governor_token"], review_id, "architecture", "ly3-a"
    )
    assert same_actor.status_code == 403
    assert same_actor.json()["error"]["code"] == "layer_reviewer_conflict"
    developer = s4.layer(
        client, team["developer_token"], review_id, "architecture", "ly3-d"
    )
    assert developer.status_code == 403


def test_layer04_new_head_requires_fresh_layers(client, db_url):
    team = s4.team(client)
    created = s4.create_rule(client, team, "ly4", layers=("security",), tier="M1")
    assert created.status_code == 200, created.text
    task, delivery, attempt = s4.testing_task(client, team, "ly4")
    reviewed = s4.review(client, team, task, attempt, "ly4")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    recorded = s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "ly4"
    )
    assert recorded.status_code == 200, recorded.text
    layered = s4.layer(
        client, team["governor_token"], review_id, "security", "ly4-s"
    )
    assert layered.status_code == 200, layered.text
    second = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt,
            "base_sha": s4.BASE,
            "head_sha": s4.HEAD2,
            "branch_name": "feat/ly4-reworks",
            "worktree_ref": ".runtime/worktrees/ly4-2",
            "changed_files": ["control_plane/service.py"],
            "diff_summary": "stage4 rework head delivery evidence",
        },
        "ly4-delivery-2",
    )
    assert second.status_code == 200, second.text
    gate = s4.gate(client, team["developer_token"], task, head=s4.HEAD2)
    codes = s4.reason_codes(gate)
    assert "sha_mismatch" in codes
    assert s4.count(
        db_url, "review_layer_results", "review_id=?", (review_id,)
    ) == 2
    assert s4.count(
        db_url,
        "review_layer_results",
        "review_id=? AND head_sha=?",
        (review_id, s4.HEAD2),
    ) == 0


def test_layer05_old_review_layers_do_not_satisfy_new_head(client, db_url):
    team = s4.team(client)
    created = s4.create_rule(client, team, "ly5", layers=("security",), tier="M1")
    assert created.status_code == 200, created.text
    task, delivery, attempt = s4.testing_task(client, team, "ly5")
    reviewed = s4.review(client, team, task, attempt, "ly5")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    recorded = s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "ly5"
    )
    assert recorded.status_code == 200, recorded.text
    layered = s4.layer(
        client, team["governor_token"], review_id, "security", "ly5-s"
    )
    assert layered.status_code == 200, layered.text
    second = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt,
            "base_sha": s4.BASE,
            "head_sha": s4.HEAD2,
            "branch_name": "feat/ly5-reworks",
            "worktree_ref": ".runtime/worktrees/ly5-2",
            "changed_files": ["control_plane/service.py"],
            "diff_summary": "stage4 second head delivery evidence",
        },
        "ly5-delivery-2",
    )
    assert second.status_code == 200, second.text
    gate = s4.gate(client, team["developer_token"], task, head=s4.HEAD2)
    assert gate.json()["allowed"] is False
    assert "sha_mismatch" in s4.reason_codes(gate)
    merged = s4.merge(
        client,
        team["agent_token"],
        task,
        second.json()["delivery"],
        review_id,
        "ly5",
        head=s4.HEAD2,
    )
    assert merged.status_code == 409