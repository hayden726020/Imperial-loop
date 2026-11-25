import subprocess

from control_plane import git_adapter as adapter
from tests.stage4_multimodule_ci import helpers as s4
from tests.stage4_multimodule_e2e import helpers as e2e


def _git_run(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def _start_conflicting_merge(worktree):
    completed = _git_run(worktree, "merge", "main")
    assert completed.returncode != 0, (
        "expected a real merge conflict",
        completed.stdout,
        completed.stderr,
    )
    return completed


def _resolve_conflict(worktree, relative, resolved_content):
    path = worktree / relative
    path.write_text(resolved_content, encoding="utf-8")
    e2e.git(worktree, "add", "--", relative)
    e2e.git(worktree, "commit", "-q", "-m", "resolve main conflict")
    return e2e.git(worktree, "rev-parse", "HEAD")


def _error_reasons(response):
    details = response.json()["error"].get("details") or {}
    return [item["code"] for item in details.get("reasons", [])]


def test_e2e_4a_docs_fast_path(client, db_url, git_repo):
    team = s4.team(client)
    created = s4.create_rule(
        client,
        team,
        "4a",
        module_key="docs",
        prefixes=("docs/",),
        checks=("docs",),
        layers=(),
        tier="M1",
    )
    assert created.status_code == 200, created.text
    task, attempt = e2e.prepare_task(client, team, "4a")
    head = e2e.commit(git_repo["worktree"], "docs/guide.md", "v2 docs\n", "docs v2")
    diff = adapter.inspect_delivery_diff(git_repo["repo"], git_repo["base_sha"], head)
    delivery = e2e.deliver(client, team, task, attempt, diff, "4a")
    snapshot = s4.snapshot(db_url, delivery["delivery_id"])
    assert snapshot["matched_modules"] == ["docs"]
    assert snapshot["min_merge_tier"] == "M1"
    _result, payload = e2e.local_payload(
        git_repo["worktree"],
        "print('docs ok')",
        check_name="docs",
        head_sha=head,
        key="4a",
    )
    e2e.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "4a-docs", payload
    )
    reviewed = e2e.review(client, team, task, attempt, diff, "4a")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    task = reviewed.json()["task"]
    gate = e2e.gate_with_base(
        client, team["developer_token"], task, base=diff["base_sha"], head=head
    )
    assert gate.status_code == 200
    assert gate.json()["allowed"] is True, gate.text
    merged_git = adapter.execute_controlled_merge(
        git_repo["repo"],
        "main",
        head,
        expected_base_sha=diff["base_sha"],
        message="Merge docs fast path",
    )
    merged = e2e.merge(
        client,
        team["agent_token"],
        task,
        delivery,
        review_id,
        "4a",
        level="M1",
        base=diff["base_sha"],
        head=head,
        merge_sha=merged_git["merge_sha"],
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M1"
    task = e2e.transition(
        client, team["developer_token"], task, "begin_merge", "test_passed", "4a-begin"
    )
    task = e2e.transition(
        client, team["developer_token"], task, "merge", "merge_pending", "4a-merge"
    )
    reported = e2e.report(client, team["agent_token"], task, "4a")
    assert reported.status_code == 200, reported.text
    assert (git_repo["repo"] / "docs/guide.md").read_text(encoding="utf-8") == "v2 docs\n"
    assert e2e.git(git_repo["repo"], "rev-parse", "HEAD") == merged_git["merge_sha"]


def test_e2e_4b_rework_loop(client, db_url, git_repo):
    team = s4.team(client)
    created = s4.create_rule(
        client,
        team,
        "4b",
        module_key="services-api",
        prefixes=("services/api/",),
        checks=("unit",),
        layers=("security",),
        tier="M2",
    )
    assert created.status_code == 200, created.text
    task, attempt = e2e.prepare_task(client, team, "4b")
    head1 = e2e.commit(
        git_repo["worktree"], "services/api/app.py", "VALUE = 2\n", "api v2"
    )
    diff1 = adapter.inspect_delivery_diff(git_repo["repo"], git_repo["base_sha"], head1)
    delivery1 = e2e.deliver(client, team, task, attempt, diff1, "4b")
    assert s4.snapshot(db_url, delivery1["delivery_id"])["min_merge_tier"] == "M2"
    before_review = e2e.gate_with_base(
        client, team["developer_token"], task, base=diff1["base_sha"], head=head1
    )
    codes = s4.reason_codes(before_review)
    assert "task_blocked" in codes
    assert "missing_xingbu_acceptance" in codes
    reviewed = e2e.review(client, team, task, attempt, diff1, "4b")
    assert reviewed.status_code == 200, reviewed.text
    review1 = reviewed.json()["review"]["review_id"]
    task = reviewed.json()["task"]
    gate1 = e2e.gate_with_base(
        client, team["developer_token"], task, base=diff1["base_sha"], head=head1
    )
    codes = s4.reason_codes(gate1)
    assert "module_ci_missing" in codes
    assert "review_layer_missing" in codes
    blocked = e2e.merge(
        client,
        team["agent_token"],
        task,
        delivery1,
        review1,
        "4b-blocked",
        level="M1",
        base=diff1["base_sha"],
        head=head1,
        merge_sha="9" * 40,
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "module_ci_missing"
    assert "review_layer_missing" in _error_reasons(blocked)
    _unit, unit_payload = e2e.local_payload(
        git_repo["worktree"],
        "print('unit ok')",
        check_name="unit",
        head_sha=head1,
        key="4b",
    )
    e2e.record_ci(
        client, team["developer_token"], delivery1["delivery_id"], "4b-unit", unit_payload
    )
    failed_layer = e2e.layer(
        client,
        team["governor_token"],
        review1,
        "security",
        "4b-sec",
        head=head1,
        verdict="failed",
        failure_reason="security review found issue on v2",
    )
    assert failed_layer.status_code == 200, failed_layer.text
    task2, attempt2 = e2e.rework(client, team, task, "4b")
    head2 = e2e.commit(
        git_repo["worktree"], "services/api/app.py", "VALUE = 3\n", "api v3"
    )
    diff2 = adapter.inspect_delivery_diff(git_repo["repo"], git_repo["base_sha"], head2)
    delivery2 = e2e.deliver(client, team, task2, attempt2, diff2, "4b2")
    stale_gate = e2e.gate_with_base(
        client, team["developer_token"], task2, base=diff2["base_sha"], head=head2
    )
    assert "sha_mismatch" in s4.reason_codes(stale_gate)
    old_ci = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/git-deliveries/{delivery1['delivery_id']}/ci-checks",
        {
            "head_sha": head2,
            "check_name": "unit",
            "status": "passed",
            "exit_code": 0,
            "evidence_sha256": s4.EVID,
            "run_ref": "local/old-delivery/new-head",
        },
        "4b-old-ci",
    )
    assert old_ci.status_code == 409
    assert old_ci.json()["error"]["code"] == "head_sha_mismatch"
    old_review = e2e.merge(
        client,
        team["agent_token"],
        task2,
        delivery2,
        review1,
        "4b-old-review",
        level="M1",
        base=diff2["base_sha"],
        head=head2,
        merge_sha="9" * 40,
    )
    assert old_review.status_code == 409
    assert old_review.json()["error"]["code"] == "acceptance_sha_mismatch"
    task2 = e2e.transition(
        client, team["tester_token"], task2, "start_test", "awaiting_test", "4b2-test"
    )
    reviewed2 = e2e.review(client, team, task2, attempt2, diff2, "4b2")
    assert reviewed2.status_code == 200, reviewed2.text
    review2 = reviewed2.json()["review"]["review_id"]
    task2 = reviewed2.json()["task"]
    pre_ci_gate = e2e.gate_with_base(
        client, team["developer_token"], task2, base=diff2["base_sha"], head=head2
    )
    pre_ci_codes = s4.reason_codes(pre_ci_gate)
    assert pre_ci_gate.json()["allowed"] is False
    assert "module_ci_missing" in pre_ci_codes
    assert "review_layer_missing" in pre_ci_codes
    passed_layer = e2e.layer(
        client,
        team["governor_token"],
        review2,
        "security",
        "4b2-sec",
        head=head2,
    )
    assert passed_layer.status_code == 200, passed_layer.text
    _unit2, unit_payload2 = e2e.local_payload(
        git_repo["worktree"],
        "print('unit ok again')",
        check_name="unit",
        head_sha=head2,
        key="4b2",
    )
    e2e.record_ci(
        client, team["developer_token"], delivery2["delivery_id"], "4b2-unit", unit_payload2
    )
    gate2 = e2e.gate_with_base(
        client, team["developer_token"], task2, base=diff2["base_sha"], head=head2
    )
    assert gate2.json()["allowed"] is True, gate2.text
    merged_git = adapter.execute_controlled_merge(
        git_repo["repo"],
        "main",
        head2,
        expected_base_sha=diff2["base_sha"],
        message="Merge M2 rework head",
    )
    merged = e2e.merge(
        client,
        team["agent_token"],
        task2,
        delivery2,
        review2,
        "4b2",
        level="M1",
        base=diff2["base_sha"],
        head=head2,
        merge_sha=merged_git["merge_sha"],
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["requested_merge_level"] == "M1"
    assert merged.json()["effective_merge_level"] == "M2"
    assert merged.json()["merge"]["merge_level"] == "M2"
    assert (
        git_repo["repo"] / "services/api/app.py"
    ).read_text(encoding="utf-8") == "VALUE = 3\n"
    row = s4.merge_row(db_url, task2["id"])
    assert row["merge_level"] == "M2"


def test_e2e_4c_m3_conflict_and_stale_approval(client, db_url, git_repo):
    team = s4.team(client)
    created = s4.create_rule(
        client,
        team,
        "4c-docs",
        module_key="docs",
        prefixes=("docs/",),
        checks=("docs",),
        layers=(),
        tier="M1",
    )
    assert created.status_code == 200, created.text
    migrations = s4.create_rule(
        client,
        team,
        "4c-migrations",
        module_key="migrations",
        prefixes=("migrations/",),
        checks=("unit",),
        layers=("security", "architecture"),
        tier="M3",
    )
    assert migrations.status_code == 200, migrations.text
    migration_rule_id = migrations.json()["rule"]["rule_id"]
    task, attempt = e2e.prepare_task(client, team, "4c")
    head1 = e2e.commit(
        git_repo["worktree"], "docs/guide.md", "v3 docs\n", "docs v3"
    )
    head1 = e2e.commit(
        git_repo["worktree"],
        "migrations/001_init.sql",
        "feature final\n",
        "feature migrations",
    )
    diff1 = adapter.inspect_delivery_diff(git_repo["repo"], git_repo["base_sha"], head1)
    delivery1 = e2e.deliver(client, team, task, attempt, diff1, "4c")
    snap1 = s4.snapshot(db_url, delivery1["delivery_id"])
    assert snap1["min_merge_tier"] == "M3"
    assert set(snap1["matched_modules"]) == {"docs", "migrations"}
    deleted = s4.delete(
        client,
        team["developer_token"],
        f"/api/v1/module-rules/{migration_rule_id}",
        "4c-delete",
    )
    assert deleted.status_code == 200, deleted.text
    frozen = s4.snapshot(db_url, delivery1["delivery_id"])
    assert frozen["min_merge_tier"] == "M3"
    assert frozen["matched_modules"] == snap1["matched_modules"]
    reviewed = e2e.review(client, team, task, attempt, diff1, "4c")
    assert reviewed.status_code == 200, reviewed.text
    review1 = reviewed.json()["review"]["review_id"]
    task = reviewed.json()["task"]
    for name, script, key in (
        ("unit", "print('unit ok')", "4c-unit"),
        ("docs", "print('docs ok')", "4c-docs"),
    ):
        _result, payload = e2e.local_payload(
            git_repo["worktree"],
            script,
            check_name=name,
            head_sha=head1,
            key=key,
        )
        e2e.record_ci(
            client, team["developer_token"], delivery1["delivery_id"], key, payload
        )
    security = e2e.layer(
        client,
        team["governor_token"],
        review1,
        "security",
        "4c-sec",
        head=head1,
    )
    assert security.status_code == 200, security.text
    architect = s4.extra_tester(client, team, "4c-arch")
    architecture = e2e.layer(
        client,
        architect["token"],
        review1,
        "architecture",
        "4c-arch",
        head=head1,
    )
    assert architecture.status_code == 200, architecture.text
    bypass = e2e.merge(
        client,
        team["agent_token"],
        task,
        delivery1,
        review1,
        "4c-agent",
        level="M1",
        base=diff1["base_sha"],
        head=head1,
        merge_sha="9" * 40,
    )
    assert bypass.status_code == 403
    assert bypass.json()["error"]["code"] == "m3_requires_governor"
    missing = e2e.merge(
        client,
        team["governor_token"],
        task,
        delivery1,
        review1,
        "4c-missing",
        level="M1",
        base=diff1["base_sha"],
        head=head1,
        merge_sha="9" * 40,
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "m3_approval_missing"
    old_approval = e2e.m3_approval(
        client, team["governor_token"], task, delivery1, "4c-old", head=head1
    )
    assert old_approval.status_code == 200, old_approval.text
    restored = s4.create_rule(
        client,
        team,
        "4c-restore",
        module_key="migrations",
        prefixes=("migrations/",),
        checks=("unit",),
        layers=("security", "architecture"),
        tier="M3",
    )
    assert restored.status_code == 200, restored.text
    base2 = e2e.commit(
        git_repo["repo"], "migrations/001_init.sql", "main conflict\n", "main conflict"
    )
    _start_conflicting_merge(git_repo["worktree"])
    conflicted = adapter.check_merge_clean(
        git_repo["repo"], "main", git_repo["branch"]
    )
    assert conflicted["clean"] is False
    assert "migrations/001_init.sql" in conflicted["conflict_files"]
    assert all(
        not adapter.SHA40_RE.fullmatch(item) for item in conflicted["conflict_files"]
    )
    head2 = _resolve_conflict(
        git_repo["worktree"], "migrations/001_init.sql", "resolved final\n"
    )
    resolved = adapter.check_merge_clean(git_repo["repo"], "main", head2)
    assert resolved["clean"] is True
    assert resolved["conflict_files"] == []
    task2, attempt2 = e2e.rework(client, team, task, "4c")
    diff2 = adapter.inspect_delivery_diff(git_repo["repo"], base2, head2)
    delivery2 = e2e.deliver(client, team, task2, attempt2, diff2, "4c2")
    snap2 = s4.snapshot(db_url, delivery2["delivery_id"])
    assert snap2["min_merge_tier"] == "M3"
    assert set(snap2["matched_modules"]) == {"docs", "migrations"}
    for name, script, key in (
        ("unit", "print('unit ok resolved')", "4c2-unit"),
        ("docs", "print('docs ok resolved')", "4c2-docs"),
    ):
        _result, payload = e2e.local_payload(
            git_repo["worktree"],
            script,
            check_name=name,
            head_sha=head2,
            key=key,
        )
        e2e.record_ci(
            client, team["developer_token"], delivery2["delivery_id"], key, payload
        )
    task2 = e2e.transition(
        client, team["tester_token"], task2, "start_test", "awaiting_test", "4c2-test"
    )
    reviewed2 = e2e.review(client, team, task2, attempt2, diff2, "4c2")
    assert reviewed2.status_code == 200, reviewed2.text
    review2 = reviewed2.json()["review"]["review_id"]
    task2 = reviewed2.json()["task"]
    for layer_name, token, key in (
        ("security", team["governor_token"], "4c2-sec"),
        ("architecture", architect["token"], "4c2-arch"),
    ):
        layered = e2e.layer(
            client, token, review2, layer_name, key, head=head2
        )
        assert layered.status_code == 200, layered.text
    stale = e2e.merge(
        client,
        team["governor_token"],
        task2,
        delivery2,
        review2,
        "4c-stale",
        level="M1",
        base=diff2["base_sha"],
        head=head2,
        merge_sha="9" * 40,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "m3_approval_stale"
    new_approval = e2e.m3_approval(
        client, team["governor_token"], task2, delivery2, "4c-new", head=head2
    )
    assert new_approval.status_code == 200, new_approval.text
    clean = adapter.check_merge_clean(git_repo["repo"], "main", head2)
    assert clean["clean"] is True
    merged_git = adapter.execute_controlled_merge(
        git_repo["repo"],
        "main",
        head2,
        expected_base_sha=base2,
        message="Merge M3 resolved head",
    )
    merged = e2e.merge(
        client,
        team["governor_token"],
        task2,
        delivery2,
        review2,
        "4c2",
        level="M1",
        base=diff2["base_sha"],
        head=head2,
        merge_sha=merged_git["merge_sha"],
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M3"
    assert merged.json()["effective_merge_level"] == "M3"
    assert (
        git_repo["repo"] / "migrations/001_init.sql"
    ).read_text(encoding="utf-8") == "resolved final\n"
    row = s4.merge_row(db_url, task2["id"])
    assert row["merge_level"] == "M3"
    assert row["m3_approval_ref"] == "owner-4c-new"