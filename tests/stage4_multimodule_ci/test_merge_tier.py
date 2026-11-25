from tests.stage4_multimodule_ci import helpers as s4

def prepared(client, team, key, *, tier="M2", layers=("security",), checks=("unit",)):
    created = s4.create_rule(
        client, team, key, layers=layers, checks=checks, tier=tier
    )
    assert created.status_code == 200, created.text
    task, delivery, attempt = s4.testing_task(client, team, key)
    reviewed = s4.review(client, team, task, attempt, key)
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    for name in checks:
        recorded = s4.record_ci(
            client,
            team["developer_token"],
            delivery["delivery_id"],
            f"{key}-{name}",
            name=name,
        )
        assert recorded.status_code == 200, recorded.text
    tokens = {"security": team["governor_token"]}
    if "architecture" in layers:
        tokens["architecture"] = s4.extra_tester(
            client, team, f"{key}-a"
        )["token"]
    if "regression" in layers:
        tokens["regression"] = s4.extra_tester(
            client, team, f"{key}-r"
        )["token"]
    for name in layers:
        layered = s4.layer(
            client, tokens[name], review_id, name, f"{key}-{name}"
        )
        assert layered.status_code == 200, layered.text
    return task, delivery, review_id


def test_tier01_requested_m1_auto_escalates_to_snapshot_tier(client, db_url):
    team = s4.team(client)
    task, delivery, review_id = prepared(client, team, "tier1", tier="M2")
    merged = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "tier1", level="M1"
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["requested_merge_level"] == "M1"
    assert merged.json()["effective_merge_level"] == "M2"
    row = s4.merge_row(db_url, task["id"])
    assert row["merge_level"] == "M2"
    payloads = s4.audit_payloads(db_url, "merge.recorded", row["id"])
    assert payloads[-1]["requested_merge_level"] == "M1"
    assert payloads[-1]["effective_merge_level"] == "M2"


def test_tier02_m3_requires_approval(client):
    team = s4.team(client)
    task, delivery, review_id = prepared(client, team, "tier2", tier="M3")
    gate = s4.gate(client, team["governor_token"], task)
    assert "m3_approval_missing" in s4.reason_codes(gate)
    blocked = s4.merge(
        client, team["governor_token"], task, delivery, review_id, "tier2a", level="M1"
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "m3_approval_missing"
    approved = s4.m3_approval(client, team["governor_token"], task, delivery, "tier2")
    assert approved.status_code == 200, approved.text
    merged = s4.merge(
        client, team["governor_token"], task, delivery, review_id, "tier2", level="M1"
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M3"


def test_tier03_stale_approval_after_new_head(client, db_url):
    team = s4.team(client)
    task, delivery, review_id = prepared(client, team, "tier3", tier="M3")
    approved = s4.m3_approval(
        client, team["governor_token"], task, delivery, "tier3a"
    )
    assert approved.status_code == 200, approved.text
    second = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": delivery["attempt_id"],
            "base_sha": s4.BASE,
            "head_sha": s4.HEAD2,
            "branch_name": "feat/tier3-reworks",
            "worktree_ref": ".runtime/worktrees/tier3-2",
            "changed_files": ["control_plane/service.py"],
            "diff_summary": "stage4 tier3 rework delivery evidence",
        },
        "tier3-delivery-2",
    )
    assert second.status_code == 200, second.text
    delivery2 = second.json()["delivery"]
    recorded = s4.record_ci(
        client,
        team["developer_token"],
        delivery2["delivery_id"],
        "tier3b",
        head=s4.HEAD2,
    )
    assert recorded.status_code == 200, recorded.text
    cloned_review = "ACR-11111111-1111-1111-1111-111111111111"
    cloned_layer = "LYR-11111111-1111-1111-1111-111111111111"
    s4.clone_review(
        db_url,
        review_id,
        cloned_review,
        cloned_layer,
        s4.HEAD2,
        team["governor"]["id"],
    )
    stale = s4.merge(
        client,
        team["governor_token"],
        task,
        delivery2,
        cloned_review,
        "tier3",
        level="M1",
        head=s4.HEAD2,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "m3_approval_stale"


def test_tier04_effective_m3_blocks_agent_and_fills_approval_ref(client, db_url):
    team = s4.team(client)
    task, delivery, review_id = prepared(client, team, "tier4", tier="M3")
    bypass = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "tier4a", level="M1"
    )
    assert bypass.status_code == 403
    assert bypass.json()["error"]["code"] == "m3_requires_governor"
    carried = s4.merge(
        client,
        team["governor_token"],
        task,
        delivery,
        review_id,
        "tier4b",
        level="M1",
        m3_approval_ref="manual-ref",
    )
    assert carried.status_code == 422
    missing = s4.merge(
        client, team["governor_token"], task, delivery, review_id, "tier4c", level="M1"
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "m3_approval_missing"
    approved = s4.m3_approval(client, team["governor_token"], task, delivery, "tier4")
    assert approved.status_code == 200, approved.text
    merged = s4.merge(
        client, team["governor_token"], task, delivery, review_id, "tier4", level="M1"
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M3"
    row = s4.merge_row(db_url, task["id"])
    assert row["merge_level"] == "M3"
    assert row["m3_approval_ref"] == "owner-tier4"


def test_merge01_gate_and_merge_share_layer_codes(client):
    team = s4.team(client)
    created = s4.create_rule(
        client, team, "merge1", layers=("security",), checks=("unit",), tier="M1"
    )
    assert created.status_code == 200, created.text
    task, delivery, attempt = s4.testing_task(client, team, "merge1")
    reviewed = s4.review(client, team, task, attempt, "merge1")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    gate = s4.gate(client, team["developer_token"], task)
    codes = s4.reason_codes(gate)
    assert "module_ci_missing" in codes
    assert "review_layer_missing" in codes
    blocked = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "merge1a"
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "module_ci_missing"
    recorded = s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "merge1b"
    )
    assert recorded.status_code == 200, recorded.text
    blocked_layer = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "merge1"
    )
    assert blocked_layer.status_code == 409
    assert blocked_layer.json()["error"]["code"] == "review_layer_missing"


def test_reg01_unregistered_project_full_chain_unchanged(client, db_url):
    team = s4.team(client)
    task, delivery, attempt = s4.testing_task(client, team, "reg1")
    reviewed = s4.review(client, team, task, attempt, "reg1")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    layers = client.get(
        f"/api/v1/acceptance-reviews/{review_id}/layers",
        headers=s4.h.auth(team["tester_token"]),
    )
    assert [item["layer"] for item in layers.json()["items"]] == ["functional"]
    gate = s4.gate(client, team["developer_token"], task)
    assert gate.status_code == 200
    assert gate.json()["allowed"] is True
    assert s4.reason_codes(gate) == []
    merged = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "reg1"
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M1"
    assert merged.json()["requested_merge_level"] == "M1"
    assert merged.json()["effective_merge_level"] == "M1"


def test_reg02_no_new_module_rejections_for_unregistered_project(client):
    team = s4.team(client)
    task, delivery, attempt = s4.testing_task(client, team, "reg2")
    reviewed = s4.review(client, team, task, attempt, "reg2")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    gate = s4.gate(client, team["developer_token"], task)
    assert not any(code.startswith("module_") for code in s4.reason_codes(gate))
    merged = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "reg2"
    )
    assert merged.status_code == 200, merged.text


def test_neg01_roles_and_project_isolation(client):
    team = s4.team(client)
    created = s4.create_rule(client, team, "neg1", layers=("security",), tier="M1")
    assert created.status_code == 200, created.text
    task, _delivery, attempt = s4.testing_task(client, team, "neg1")
    reviewed = s4.review(client, team, task, attempt, "neg1")
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    developer_layer = s4.layer(
        client, team["developer_token"], review_id, "security", "neg1-l"
    )
    assert developer_layer.status_code == 403
    developer_m3 = s4.m3_approval(
        client, team["developer_token"], task, _delivery, "neg1"
    )
    assert developer_m3.status_code == 403
    cross_project = client.get(
        f"/api/v1/projects/{team['other_project']['id']}/module-rules",
        headers=s4.h.auth(team["developer_token"]),
    )
    assert cross_project.status_code == 403


def test_neg02_idempotency_and_authorization_order(client):
    team = s4.team(client)
    first = s4.create_rule(client, team, "neg2")
    assert first.status_code == 200, first.text
    replay = s4.create_rule(client, team, "neg2")
    assert replay.status_code == 200
    assert replay.json()["rule"]["rule_id"] == first.json()["rule"]["rule_id"]
    conflict = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/module-rules",
        {
            "module_key": "other-module",
            "path_prefixes": ["docs/"],
            "required_ci_checks": ["docs"],
            "required_review_layers": [],
            "min_merge_tier": "M1",
        },
        "rule-neg2",
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    missing_key = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/module-rules",
        {
            "module_key": "no-key",
            "path_prefixes": ["docs/"],
            "required_ci_checks": ["docs"],
            "required_review_layers": [],
            "min_merge_tier": "M1",
        },
        None,
    )
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"
    forbidden_first = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['other_project']['id']}/module-rules",
        {
            "module_key": "cross",
            "path_prefixes": ["docs/"],
            "required_ci_checks": ["docs"],
            "required_review_layers": [],
            "min_merge_tier": "M1",
        },
        None,
    )
    assert forbidden_first.status_code == 403