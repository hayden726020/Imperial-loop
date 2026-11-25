from tests.stage5_bug_lifecycle import helpers as b


def test_bug01_bug02_report_fingerprint_and_dedupe(client):
    team = b.team(client)
    first = b.report(client, team, "b1")
    assert first.status_code == 200, first.text
    case_id = first.json()["case"]["case_id"]
    assert len(first.json()["case"]["fingerprint_sha256"]) == 64
    second = b.report(
        client, team, "b2", symptom="  LOGIN   FAILS on staging build  "
    )
    assert second.status_code == 200, second.text
    assert second.json()["case"]["case_id"] == case_id
    assert second.json()["case"]["report_count"] == 2
    assert second.json()["report"]["case_id"] == case_id
    base_fp = first.json()["case"]["fingerprint_sha256"]
    module_variant = b.report(client, team, "b1m", module_key="Services-API")
    assert module_variant.status_code == 200, module_variant.text
    assert module_variant.json()["case"]["case_id"] != case_id
    assert module_variant.json()["case"]["fingerprint_sha256"] != base_fp
    dedup_lower = b.report(client, team, "b1d1", dedup_key="ticket")
    dedup_upper = b.report(client, team, "b1d2", dedup_key="Ticket")
    assert dedup_lower.status_code == 200, dedup_lower.text
    assert dedup_upper.status_code == 200, dedup_upper.text
    assert (
        dedup_lower.json()["case"]["case_id"]
        != dedup_upper.json()["case"]["case_id"]
    )
    assert (
        dedup_lower.json()["case"]["fingerprint_sha256"]
        != dedup_upper.json()["case"]["fingerprint_sha256"]
    )
    listed = client.get(
        f"/api/v1/projects/{team['project']['id']}/bug-reports",
        headers=b.h.auth(team["tester_token"]),
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 5


def test_bug04_bug05_dispatch_and_idempotency(client, db_url):
    team = b.team(client)
    case_id = b.report(client, team, "b4").json()["case"]["case_id"]
    first = b.dispatch(client, team, case_id, "b4", expected_version=1)
    assert first.status_code == 200, first.text
    payload = first.json()
    fix_task_id = payload["fix_task"]["id"]
    assert payload["fix_task"]["lifecycle_status"] == "draft"
    assert payload["case"]["status"] == "fixing"
    assert payload["case"]["fix_round"] == 1
    assert payload["link"]["fix_round"] == 1
    assert (
        b.s4.count(
            db_url,
            "task_events",
            "task_id=? AND event_type='task.created'",
            (fix_task_id,),
        )
        == 1
    )
    assert (
        b.s4.count(
            db_url,
            "audit_events",
            "action='bug.fix_task.dispatched' AND object_id=?",
            (case_id,),
        )
        == 1
    )
    replay = b.dispatch(client, team, case_id, "b4", expected_version=1)
    assert replay.status_code == 200
    assert replay.json()["fix_task"]["id"] == fix_task_id
    duplicate = b.dispatch(
        client, team, case_id, "b4b", expected_version=payload["case"]["version"]
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_fix_task"


def test_bug06_bug07_bug08_bug09_full_flow(client, db_url):
    team = b.team(client)
    case_id = b.report(client, team, "b6").json()["case"]["case_id"]
    dispatch1 = b.dispatch(client, team, case_id, "b6a", expected_version=1)
    assert dispatch1.status_code == 200, dispatch1.text
    fix1 = dispatch1.json()["fix_task"]
    merged_task, merge_sha = b.merge_fix_task(client, team, fix1, "b6a")
    assert merged_task["lifecycle_status"] == "merged"
    assert merge_sha
    failed = b.retest(
        client, team, case_id, "b6a", fix_task_id=fix1["id"], verdict="failed"
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["retest"]["retest_round"] == 1
    assert failed.json()["case"]["status"] == "reopened"
    assert failed.json()["case"]["retest_fail_count"] == 1
    version = failed.json()["case"]["version"]
    dispatch2 = b.dispatch(
        client, team, case_id, "b6b", expected_version=version
    )
    assert dispatch2.status_code == 200, dispatch2.text
    fix2 = dispatch2.json()["fix_task"]
    assert dispatch2.json()["case"]["fix_round"] == 2
    b.merge_fix_task(client, team, fix2, "b6b")
    passed = b.retest(
        client, team, case_id, "b6b", fix_task_id=fix2["id"], verdict="passed"
    )
    assert passed.status_code == 200, passed.text
    assert passed.json()["retest"]["retest_round"] == 2
    assert passed.json()["case"]["status"] == "retesting"
    close = b.close_case(
        client,
        team,
        case_id,
        "b6b",
        version=passed.json()["case"]["version"],
        fix_task_id=fix2["id"],
        retest_id=passed.json()["retest"]["retest_id"],
    )
    assert close.status_code == 200, close.text
    assert close.json()["case"]["status"] == "closed"
    reopened = b.reopen_case(
        client,
        team["tester_token"],
        case_id,
        "b6c",
        version=close.json()["case"]["version"],
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["case"]["status"] == "reopened"


def test_bug03_regression_and_active_fingerprint(client, db_url):
    team = b.team(client)
    first = b.report(client, team, "b3", symptom="Cache misses after deploy")
    case2 = first.json()["case"]["case_id"]
    dispatch = b.dispatch(client, team, case2, "b3a", expected_version=1)
    fix = dispatch.json()["fix_task"]
    b.merge_fix_task(client, team, fix, "b3a")
    passed = b.retest(
        client, team, case2, "b3a", fix_task_id=fix["id"], verdict="passed"
    )
    close = b.close_case(
        client,
        team,
        case2,
        "b3a",
        version=passed.json()["case"]["version"],
        fix_task_id=fix["id"],
        retest_id=passed.json()["retest"]["retest_id"],
    )
    assert close.status_code == 200, close.text
    regression = b.report(
        client,
        team,
        "b3b",
        symptom="cache MISSES after deploy ",
    )
    assert regression.status_code == 200, regression.text
    new_case = regression.json()["case"]["case_id"]
    assert new_case != case2
    assert regression.json()["case"]["reopened_from_case_id"] == case2
    blocked = b.reopen_case(
        client,
        team["tester_token"],
        case2,
        "b3c",
        version=close.json()["case"]["version"],
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "active_fingerprint_exists"


def test_neg_bug01_self_retest_rejected(client, db_url):
    team = b.team(client)
    case_id = b.report(client, team, "n1").json()["case"]["case_id"]
    dispatch = b.dispatch(
        client, team, case_id, "n1", expected_version=1, token=team["governor_token"]
    )
    assert dispatch.status_code == 200, dispatch.text
    fix = dispatch.json()["fix_task"]
    b.merge_fix_task(client, team, fix, "n1")
    before = b.s4.count(
        db_url, "bug_retest_records", "bug_case_id=?", (case_id,)
    )
    rejected = b.retest(
        client,
        team,
        case_id,
        "n1",
        fix_task_id=fix["id"],
        token=team["governor_token"],
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "self_retest_forbidden"
    assert (
        b.s4.count(db_url, "bug_retest_records", "bug_case_id=?", (case_id,))
        == before
    )


def test_neg_bug02_not_merged_retest_rejected(client):
    team = b.team(client)
    case_id = b.report(client, team, "n2").json()["case"]["case_id"]
    dispatch = b.dispatch(client, team, case_id, "n2", expected_version=1)
    fix = dispatch.json()["fix_task"]
    rejected = b.retest(
        client, team, case_id, "n2", fix_task_id=fix["id"], verdict="passed"
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "fix_task_not_merged"


def test_neg_bug03_close_wrong_state(client):
    team = b.team(client)
    case_id = b.report(client, team, "n3").json()["case"]["case_id"]
    dispatch = b.dispatch(client, team, case_id, "n3", expected_version=1)
    fix = dispatch.json()["fix_task"]
    rejected = b.close_case(
        client,
        team,
        case_id,
        "n3",
        version=dispatch.json()["case"]["version"],
        fix_task_id=fix["id"],
        retest_id="BUGRETEST-missing",
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "bug_case_not_active"


def test_neg_bug04_roles_and_cross_project(client):
    team = b.team(client)
    case_id = b.report(client, team, "n4").json()["case"]["case_id"]
    developer = b.dispatch(
        client, team, case_id, "n4a", expected_version=1, token=team["developer_token"]
    )
    assert developer.status_code == 403
    tester = b.dispatch(
        client, team, case_id, "n4b", expected_version=1, token=team["tester_token"]
    )
    assert tester.status_code == 403
    other = client.post(
        f"/api/v1/projects/{team['other_project']['id']}/bug-reports",
        json={
            "module_key": "services-api",
            "symptom": "other project bug report",
            "error_signature": "",
            "target_env": "staging",
            "dedup_key": "",
        },
        headers={
            **b.h.auth(team["governor_token"]),
            "Idempotency-Key": "n4-other-report",
        },
    )
    assert other.status_code == 200, other.text
    other_case = other.json()["case"]["case_id"]
    cross = client.get(
        f"/api/v1/bug-cases/{other_case}",
        headers=b.h.auth(team["tester_token"]),
    )
    assert cross.status_code == 404


def test_neg_bug06_idempotency_rules(client):
    team = b.team(client)
    first = b.report(client, team, "n6")
    assert first.status_code == 200, first.text
    replay = b.report(client, team, "n6")
    assert replay.status_code == 200
    assert (
        replay.json()["report"]["report_id"]
        == first.json()["report"]["report_id"]
    )
    conflict = b.s4.post(
        client,
        team["tester_token"],
        f"/api/v1/projects/{team['project']['id']}/bug-reports",
        {
            "module_key": "services-api",
            "symptom": "different payload for same key",
            "error_signature": "",
            "target_env": "staging",
            "dedup_key": "",
        },
        "n6-report",
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    missing = b.s4.post(
        client,
        team["tester_token"],
        f"/api/v1/projects/{team['project']['id']}/bug-reports",
        {
            "module_key": "services-api",
            "symptom": "missing idempotency key report",
            "error_signature": "",
            "target_env": "staging",
            "dedup_key": "",
        },
        None,
    )
    assert missing.status_code == 422
