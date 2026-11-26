import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier

import pytest
from sqlalchemy import update

import control_plane.org_governance as org_governance
from control_plane.db import Database
from control_plane.models import OrgDepartment
from tests.stage1 import test_ledger as h
from tests.stage6_org_governance import helpers as g


def _codes(items):
    return [item["code"] for item in items]


def test_org01_department_create_read_and_validation(client):
    team = g.team(client)
    created = g.create_department(client, team, "org1")
    assert created.status_code == 200, created.text
    department = created.json()["department"]
    assert department["department_key"] == "personnel"
    assert department["version"] == 1
    assert department["allowed_tiers"] == ["D1", "D2"]
    listed = client.get(
        f"/api/v1/projects/{team['project']['id']}/org/departments",
        headers=g.auth(team["tester_token"]),
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    duplicate = g.create_department(client, team, "org1b")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "department_exists"
    invalid = g.post(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments",
        {
            "department_key": "made_up",
            "display_name": "Bad",
            "max_active_agents": 1,
            "allowed_tiers": ["D1"],
        },
        "org1c-dept",
    )
    assert invalid.status_code == 422


def test_org02_department_update_cas(client):
    team = g.team(client)
    department = g.create_department(client, team, "org2").json()["department"]
    updated = g.patch(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments/{department['department_id']}",
        {"max_active_agents": 3, "expected_version": 1},
        "org2-update",
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["department"]["version"] == 2
    stale = g.patch(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments/{department['department_id']}",
        {"max_active_agents": 4, "expected_version": 1},
        "org2-stale",
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_version"


def test_org03_roster_pending_and_identity_instance_separation(client):
    team = g.team(client)
    department = g.create_department(client, team, "org3").json()["department"]
    created = g.register_roster(
        client, team, "org3", department_id=department["department_id"]
    )
    assert created.status_code == 200, created.text
    roster = created.json()["roster"]
    assert roster["certification_status"] == "pending"
    assert roster["agent_identity_id"] == team["agent"]["id"]
    assert roster["instance_id"] is None
    duplicate = g.register_roster(
        client, team, "org3b", department_id=department["department_id"]
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "roster_exists"


def test_org04_certify_writes_events_and_advances_department_version(client):
    team = g.team(client)
    department = g.create_department(client, team, "org4").json()["department"]
    roster = g.register_roster(
        client, team, "org4", department_id=department["department_id"]
    ).json()["roster"]
    certified = g.certify(client, team, roster["roster_id"], "org4")
    assert certified.status_code == 200, certified.text
    assert certified.json()["roster"]["certification_status"] == "certified"
    assert certified.json()["roster"]["certified_by"] == team["governor"]["id"]
    events = client.get(
        f"/api/v1/projects/{team['project']['id']}/org/rosters/{roster['roster_id']}/certification-events",
        headers=g.auth(team["governor_token"]),
    )
    assert events.status_code == 200
    items = events.json()["items"]
    assert len(items) == 1
    assert items[0]["from_status"] == "pending"
    assert items[0]["to_status"] == "certified"
    departments = client.get(
        f"/api/v1/projects/{team['project']['id']}/org/departments",
        headers=g.auth(team["governor_token"]),
    ).json()["items"]
    assert departments[0]["version"] == 2


def test_org05_certification_state_machine_and_revoked_terminal(client):
    team = g.team(client)
    department = g.create_department(client, team, "org5").json()["department"]
    roster = g.register_roster(
        client, team, "org5", department_id=department["department_id"]
    ).json()["roster"]
    certified = g.certify(client, team, roster["roster_id"], "org5a")
    assert certified.status_code == 200
    suspended = g.certify(client, team, roster["roster_id"], "org5b", outcome="suspend")
    assert suspended.status_code == 200
    assert suspended.json()["roster"]["certification_status"] == "suspended"
    recertified = g.certify(client, team, roster["roster_id"], "org5c")
    assert recertified.status_code == 200
    revoked = g.certify(
        client,
        team,
        roster["roster_id"],
        "org5d",
        outcome="revoke",
        reason="governance revoked the position",
    )
    assert revoked.status_code == 200
    assert revoked.json()["roster"]["certification_status"] == "revoked"
    again = g.certify(client, team, roster["roster_id"], "org5e")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "roster_revoked"
    second = g.register_roster(
        client,
        team,
        "org5-second",
        department_id=department["department_id"],
        agent_identity_id=g.extra_agent(client, team, "org5-extra")[1]["id"],
    ).json()["roster"]
    invalid = g.certify(client, team, second["roster_id"], "org5f", outcome="suspend")
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "certification_transition_invalid"


def test_org06_account_billing_modes_and_credential_handle(client):
    team = g.team(client)
    subscription = g.create_account(client, team, "org6", billing_mode="subscription")
    assert subscription.status_code == 200, subscription.text
    assert subscription.json()["account"]["billing_mode"] == "subscription"
    assert subscription.json()["account"]["credential_ref"] == "vault://team/account-a"
    api = g.create_account(
        client,
        team,
        "org6b",
        account_key="acct-b",
        billing_mode="api",
        credential_ref="vault://team/account-b",
    )
    assert api.status_code == 200
    assert api.json()["account"]["billing_mode"] == "api"
    invalid = g.create_account(
        client,
        team,
        "org6c",
        account_key="acct-c",
        credential_ref="plain-handle",
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "credential_ref_invalid"
    secret_value = "AKIA" + "A" * 16
    rejected = g.create_account(
        client,
        team,
        "org6d",
        account_key="acct-d",
        credential_ref=secret_value,
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "credential_material_detected"
    assert secret_value not in rejected.text


def test_org07_account_approval_is_governor_only(client):
    team = g.team(client)
    account = g.create_account(client, team, "org7").json()["account"]
    approved = g.decide_account(client, team, account["entry_id"], "org7")
    assert approved.status_code == 200, approved.text
    assert approved.json()["account"]["status"] == "approved"
    again = g.decide_account(client, team, account["entry_id"], "org7b")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "account_not_pending"
    forbidden = g.post(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/accounts/{account['entry_id']}/decide",
        {"outcome": "revoke", "reason": "developer cannot decide this"},
        "org7c",
    )
    assert forbidden.status_code == 403


def test_org08_quota_policy_prefers_department_level(client):
    team = g.team(client)
    department = g.create_department(client, team, "org8").json()["department"]
    default = g.create_policy(client, team, "org8-default", daily_limit_units=1000)
    assert default.status_code == 200, default.text
    scoped = g.create_policy(
        client,
        team,
        "org8-scoped",
        department_key="personnel",
        daily_limit_units=10,
    )
    assert scoped.status_code == 200, scoped.text
    policy_id = scoped.json()["policy"]["policy_id"]
    used = g.record_usage(
        client,
        team,
        "org8-usage",
        policy_id=policy_id,
        units=10,
        department_key="personnel",
    )
    assert used.status_code == 200, used.text
    result = g.evaluate(
        client,
        team,
        {
            "department_key": department["department_key"],
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["daily_used_units"] == 10
    assert "quota_hard_limit_exceeded" in _codes(body["reasons"])


def test_org09_quota_usage_append_only_and_positive_units(client, db_url):
    team, _department, _roster_id, _entry_id, policy_id = g.setup_governed(client, "org9")
    recorded = g.record_usage(
        client,
        team,
        "org9-usage",
        policy_id=policy_id,
        units=3,
        department_key="personnel",
    )
    assert recorded.status_code == 200, recorded.text
    with pytest.raises(sqlite3.IntegrityError):
        g.execute(db_url, "UPDATE quota_usage_ledger SET units = 9")
    with pytest.raises(sqlite3.IntegrityError):
        g.execute(db_url, "DELETE FROM quota_usage_ledger")
    invalid = g.record_usage(
        client,
        team,
        "org9-negative",
        policy_id=policy_id,
        units=-1,
        department_key="personnel",
    )
    assert invalid.status_code == 422


def test_org10_evaluate_allows_fully_configured_project(client):
    team, _department, roster_id, entry_id, _policy_id = g.setup_governed(client, "org10")
    result = g.evaluate(
        client,
        team,
        {
            "department_key": "personnel",
            "agent_roster_id": roster_id,
            "account_entry_id": entry_id,
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["allowed"] is True
    assert body["reasons"] == []


def test_org11_evaluate_soft_limit_is_warning(client):
    team, _department, roster_id, entry_id, policy_id = g.setup_governed(
        client, "org11", daily_limit_units=100, warn_ratio_pct=80
    )
    recorded = g.record_usage(
        client,
        team,
        "org11-usage",
        policy_id=policy_id,
        units=79,
        department_key="personnel",
    )
    assert recorded.status_code == 200, recorded.text
    result = g.evaluate(
        client,
        team,
        {
            "department_key": "personnel",
            "agent_roster_id": roster_id,
            "account_entry_id": entry_id,
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    body = result.json()
    assert body["allowed"] is True
    assert "quota_soft_limit_exceeded" in _codes(body["warnings"])
    assert "quota_soft_limit_exceeded" not in _codes(body["reasons"])


def test_org12_evaluate_hard_limit_blocks(client):
    team, _department, roster_id, entry_id, policy_id = g.setup_governed(
        client, "org12", daily_limit_units=100
    )
    recorded = g.record_usage(
        client,
        team,
        "org12-usage",
        policy_id=policy_id,
        units=100,
        department_key="personnel",
    )
    assert recorded.status_code == 200, recorded.text
    result = g.evaluate(
        client,
        team,
        {
            "department_key": "personnel",
            "agent_roster_id": roster_id,
            "account_entry_id": entry_id,
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    body = result.json()
    assert body["allowed"] is False
    assert "quota_hard_limit_exceeded" in _codes(body["reasons"])


def test_org13_unconfigured_project_has_zero_new_denials(client):
    team = g.team(client)
    result = g.evaluate(
        client, team, {"model_tier": "D1", "estimated_units": 1}
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["allowed"] is True
    assert set(_codes(body["warnings"])) == {
        "department_governance_missing",
        "account_governance_missing",
        "quota_policy_missing",
    }
    assert body["reasons"] == []


def test_org14_evaluate_is_read_only(client, db_url):
    team, _department, roster_id, entry_id, _policy_id = g.setup_governed(client, "org14")
    before = g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0]
    result = g.evaluate(
        client,
        team,
        {
            "department_key": "personnel",
            "agent_roster_id": roster_id,
            "account_entry_id": entry_id,
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    assert result.status_code == 200, result.text
    after = g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0]
    assert before == after
    audited = g.query(
        db_url,
        "SELECT COUNT(*) FROM audit_events WHERE action = 'governance.evaluated'",
    )[0][0]
    assert audited >= 1


def test_org14b_concurrent_evaluations_do_not_reserve_quota(client, db_url):
    team, _department, roster_id, entry_id, _policy_id = g.setup_governed(
        client, "org14b", daily_limit_units=1, monthly_limit_units=1
    )
    barrier = Barrier(2)
    before_usage = g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0]
    before_audit = g.query(
        db_url, "SELECT COUNT(*) FROM audit_events WHERE action = 'governance.evaluated'"
    )[0][0]

    def evaluate_once():
        barrier.wait(timeout=10)
        return g.evaluate(
            client,
            team,
            {
                "department_key": "personnel",
                "agent_roster_id": roster_id,
                "account_entry_id": entry_id,
                "model_tier": "D1",
                "estimated_units": 1,
            },
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [pool.submit(evaluate_once) for _ in range(2)]
        results = [future.result(timeout=30) for future in responses]

    for result in results:
        assert result.status_code == 200, result.text
        assert result.json()["allowed"] is True
        assert result.json()["daily_used_units"] == 0
        assert result.json()["daily_remaining_units"] == 1
        assert result.json()["monthly_used_units"] == 0
        assert result.json()["monthly_remaining_units"] == 1
    assert g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0] == before_usage
    after_audit = g.query(
        db_url, "SELECT COUNT(*) FROM audit_events WHERE action = 'governance.evaluated'"
    )[0][0]
    assert after_audit == before_audit + 2


def test_org14c_usage_rejects_invalid_calendar_and_future_dates(client, db_url):
    team, _department, _roster_id, _entry_id, policy_id = g.setup_governed(
        client, "org14c"
    )
    before = g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0]
    future = (date.fromisoformat(g.today()) + timedelta(days=1)).isoformat()
    for index, usage_date in enumerate(("2026-02-30", future)):
        result = g.record_usage(
            client,
            team,
            f"org14c-invalid-{index}",
            policy_id=policy_id,
            units=1,
            department_key="personnel",
            usage_date=usage_date,
        )
        assert result.status_code == 422, result.text
        assert result.json()["error"]["code"] == "validation_error"
    assert g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0] == before


def test_org14d_usage_rejects_cross_project_roster_and_account(client, db_url):
    team, _department, _roster_id, _entry_id, policy_id = g.setup_governed(
        client, "org14d"
    )
    other_team = dict(team)
    other_team["project"] = team["other_project"]
    other_department = g.create_department(
        client, other_team, "org14d-other-dept", department_key="revenue"
    ).json()["department"]
    other_roster = g.register_roster(
        client,
        other_team,
        "org14d-other-roster",
        department_id=other_department["department_id"],
    ).json()["roster"]
    other_account = g.create_account(
        client,
        other_team,
        "org14d-other-account",
        account_key="acct-org14d-other",
        token=team["governor_token"],
    ).json()["account"]
    before = g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0]

    roster_result = g.record_usage(
        client,
        team,
        "org14d-cross-roster",
        policy_id=policy_id,
        units=1,
        department_key="personnel",
        agent_roster_id=other_roster["roster_id"],
    )
    assert roster_result.status_code == 404, roster_result.text
    assert roster_result.json()["error"]["code"] == "not_found"
    account_result = g.record_usage(
        client,
        team,
        "org14d-cross-account",
        policy_id=policy_id,
        units=1,
        department_key="personnel",
        account_entry_id=other_account["entry_id"],
    )
    assert account_result.status_code == 404, account_result.text
    assert account_result.json()["error"]["code"] == "not_found"
    assert g.query(db_url, "SELECT COUNT(*) FROM quota_usage_ledger")[0][0] == before


def test_org15_lowered_cap_is_warning_only(client):
    team, department, roster_id, entry_id, _policy_id = g.setup_governed(
        client, "org15", max_active_agents=1
    )
    lowered = g.patch(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments/{department['department_id']}",
        {"max_active_agents": 0, "expected_version": 2},
        "org15-lower",
    )
    assert lowered.status_code == 200, lowered.text
    result = g.evaluate(
        client,
        team,
        {
            "department_key": "personnel",
            "agent_roster_id": roster_id,
            "account_entry_id": entry_id,
            "model_tier": "D1",
            "estimated_units": 1,
        },
    )
    body = result.json()
    assert body["allowed"] is True
    assert "department_cap_exceeded" in _codes(body["warnings"])
    assert "department_cap_exceeded" not in _codes(body["reasons"])


def test_neg_org01_path_level_cross_project_is_404(client):
    team = g.team(client)
    other_id = team["other_project"]["id"]
    forbidden = client.get(
        f"/api/v1/projects/{other_id}/org/departments",
        headers=g.auth(team["developer_token"]),
    )
    assert forbidden.status_code == 404
    assert forbidden.json()["error"]["code"] == "not_found"
    allowed = client.get(
        f"/api/v1/projects/{other_id}/org/departments",
        headers=g.auth(team["governor_token"]),
    )
    assert allowed.status_code == 200


def test_neg_org01b_body_cross_project_ids_are_missing_reasons(client):
    team = g.team(client)
    other_team = dict(team)
    other_team["project"] = team["other_project"]
    other_department = g.create_department(
        client, other_team, "neg01b-other-dept", department_key="revenue"
    ).json()["department"]
    other_roster = g.register_roster(
        client,
        other_team,
        "neg01b-other-roster",
        department_id=other_department["department_id"],
    ).json()["roster"]
    other_account = g.create_account(
        client,
        other_team,
        "neg01b-other-account",
        account_key="acct-other",
        token=team["governor_token"],
    ).json()["account"]
    roster_result = g.evaluate(
        client,
        team,
        {"agent_roster_id": other_roster["roster_id"], "model_tier": "D1", "estimated_units": 1},
        token=team["developer_token"],
    )
    assert roster_result.status_code == 200, roster_result.text
    roster_body = roster_result.json()
    assert roster_body["allowed"] is False
    assert "agent_roster_missing" in _codes(roster_body["reasons"])
    account_result = g.evaluate(
        client,
        team,
        {"account_entry_id": other_account["entry_id"], "model_tier": "D1", "estimated_units": 1},
        token=team["developer_token"],
    )
    assert account_result.status_code == 200, account_result.text
    account_body = account_result.json()
    assert account_body["allowed"] is False
    assert "account_entry_missing" in _codes(account_body["reasons"])


def test_neg_org02_developer_cannot_manage_departments(client):
    team = g.team(client)
    denied = g.create_department(
        client, team, "neg02", token=team["developer_token"]
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"


def test_neg_org03_forbidden_is_checked_before_idempotency_replay(client):
    team = g.team(client)
    first = g.create_department(client, team, "neg03")
    assert first.status_code == 200
    replay = g.create_department(
        client, team, "neg03", token=team["developer_token"]
    )
    assert replay.status_code == 403
    assert replay.json()["error"]["code"] == "forbidden"


def test_neg_org04_idempotency_key_required_and_conflict(client):
    team = g.team(client)
    missing = g.post(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments",
        {
            "department_key": "personnel",
            "display_name": "Personnel",
            "max_active_agents": 1,
            "allowed_tiers": ["D1"],
        },
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "idempotency_key_required"
    first = g.create_department(client, team, "neg04")
    assert first.status_code == 200
    conflict = g.create_department(
        client, team, "neg04", department_key="revenue"
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


def test_neg_org05_cap_exceeded_fails_without_partial_write(client, db_url):
    team = g.team(client)
    department = g.create_department(
        client, team, "neg05", max_active_agents=1
    ).json()["department"]
    first = g.register_roster(
        client, team, "neg05-first", department_id=department["department_id"]
    ).json()["roster"]
    assert g.certify(client, team, first["roster_id"], "neg05-a").status_code == 200
    _token, actor = g.extra_agent(client, team, "neg05-extra")
    second = g.register_roster(
        client,
        team,
        "neg05-second",
        department_id=department["department_id"],
        agent_identity_id=actor["id"],
    ).json()["roster"]
    rejected = g.certify(client, team, second["roster_id"], "neg05-b")
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "department_cap_exceeded"
    status = g.query(
        db_url, "SELECT certification_status FROM org_agent_rosters WHERE id = ?", (second["roster_id"],)
    )[0][0]
    assert status == "pending"


def test_neg_org06_revoked_is_terminal(client):
    team, _department, roster_id, _entry_id, _policy_id = g.setup_governed(client, "neg06")
    revoked = g.certify(
        client,
        team,
        roster_id,
        "neg06-revoke",
        outcome="revoke",
        reason="position revoked by governance",
    )
    assert revoked.status_code == 200
    again = g.certify(client, team, roster_id, "neg06-again")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "roster_revoked"


def test_neg_org06b_revoke_requires_reason(client, db_url):
    team, _department, roster_id, _entry_id, _policy_id = g.setup_governed(
        client, "neg06b"
    )
    before_events = g.query(
        db_url, "SELECT COUNT(*) FROM org_certification_events"
    )[0][0]
    for index, reason in enumerate(("", "short", "   short   ")):
        rejected = g.certify(
            client,
            team,
            roster_id,
            f"neg06b-{index}",
            outcome="revoke",
            reason=reason,
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "validation_error"
    after_events = g.query(
        db_url, "SELECT COUNT(*) FROM org_certification_events"
    )[0][0]
    assert after_events == before_events
    status = g.query(
        db_url,
        "SELECT certification_status FROM org_agent_rosters WHERE id = ?",
        (roster_id,),
    )[0][0]
    assert status == "certified"


def test_neg_org07_plaintext_credentials_are_rejected(client, db_url):
    team = g.team(client)
    invalid_handle = g.create_account(
        client, team, "neg07", account_key="acct-neg07", credential_ref="plain-handle"
    )
    assert invalid_handle.status_code == 422
    assert invalid_handle.json()["error"]["code"] == "credential_ref_invalid"
    secret_value = "AKIA" + "A" * 16
    rejected = g.create_account(
        client, team, "neg07b", account_key="acct-neg07b", credential_ref=secret_value
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "credential_material_detected"
    assert secret_value not in rejected.text

    pending = g.create_account(
        client, team, "neg07c", account_key="acct-neg07c"
    ).json()["account"]
    secrets = (
        "AKIA" + "A" * 16,
        "ghp_" + "A" * 24,
        "github_pat_" + "A" * 30,
    )
    for index, value in enumerate(secrets):
        rejected_decision = g.decide_account(
            client,
            team,
            pending["entry_id"],
            f"neg07-reject-{index}",
            outcome="reject",
            reason=value,
        )
        assert rejected_decision.status_code == 422
        assert (
            rejected_decision.json()["error"]["code"]
            == "credential_material_detected"
        )
        assert value not in rejected_decision.text
    status = g.query(
        db_url,
        "SELECT status FROM account_pool_entries WHERE id = ?",
        (pending["entry_id"],),
    )[0][0]
    assert status == "pending"

    approved = g.create_account(
        client, team, "neg07d", account_key="acct-neg07d"
    ).json()["account"]
    assert (
        g.decide_account(client, team, approved["entry_id"], "neg07-approve").status_code
        == 200
    )
    revoked = g.decide_account(
        client,
        team,
        approved["entry_id"],
        "neg07-revoke",
        outcome="revoke",
        reason=secrets[0],
    )
    assert revoked.status_code == 422
    assert revoked.json()["error"]["code"] == "credential_material_detected"
    assert secrets[0] not in revoked.text
    status = g.query(
        db_url,
        "SELECT status FROM account_pool_entries WHERE id = ?",
        (approved["entry_id"],),
    )[0][0]
    assert status == "approved"


def test_neg_org08_tier_mismatch_blocks(client):
    team, _department, roster_id, entry_id, _policy_id = g.setup_governed(
        client, "neg08", department_tiers=("D1",)
    )
    result = g.evaluate(
        client,
        team,
        {
            "department_key": "personnel",
            "agent_roster_id": roster_id,
            "account_entry_id": entry_id,
            "model_tier": "D2",
            "estimated_units": 1,
        },
    )
    body = result.json()
    assert body["allowed"] is False
    assert "tier_not_allowed" in _codes(body["reasons"])


def test_neg_org09_append_only_tables_reject_update_and_delete(client, db_url):
    team, _department, roster_id, _entry_id, _policy_id = g.setup_governed(client, "neg09")
    assert g.certify(
        client, team, roster_id, "neg09-suspend", outcome="suspend"
    ).status_code == 200
    assert g.query(db_url, "SELECT COUNT(*) FROM org_certification_events")[0][0] >= 1
    with pytest.raises(sqlite3.IntegrityError):
        g.execute(db_url, "UPDATE org_certification_events SET reason = 'x'")
    with pytest.raises(sqlite3.IntegrityError):
        g.execute(db_url, "DELETE FROM org_certification_events")


def test_neg_org10_cas_conflicts_and_no_over_cap(client, db_url):
    team = g.team(client)
    department = g.create_department(
        client, team, "neg10", max_active_agents=2
    ).json()["department"]
    first = g.patch(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments/{department['department_id']}",
        {"max_active_agents": 1, "expected_version": 1},
        "neg10-update",
    )
    assert first.status_code == 200
    stale = g.patch(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/org/departments/{department['department_id']}",
        {"max_active_agents": 2, "expected_version": 1},
        "neg10-stale",
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_version"
    database = Database(db_url)
    try:
        with database.session() as session:
            row = session.get(OrgDepartment, department["department_id"])
            session.expunge(row)
            snapshot = row.version
    finally:
        database.dispose()
    assert snapshot == 2
    roster_one = g.register_roster(
        client, team, "neg10-one", department_id=department["department_id"]
    ).json()["roster"]
    assert g.certify(client, team, roster_one["roster_id"], "neg10-a").status_code == 200
    _token, actor = g.extra_agent(client, team, "neg10-extra")
    roster_two = g.register_roster(
        client,
        team,
        "neg10-two",
        department_id=department["department_id"],
        agent_identity_id=actor["id"],
    ).json()["roster"]
    rejected = g.certify(client, team, roster_two["roster_id"], "neg10-b")
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "department_cap_exceeded"
    certified = g.query(
        db_url,
        "SELECT COUNT(*) FROM org_agent_rosters WHERE department_id = ? AND certification_status = 'certified'",
        (department["department_id"],),
    )[0][0]
    assert certified == 1


def test_neg_org10b_certify_hits_department_row_cas(client, db_url, monkeypatch):
    team = g.team(client)
    department = g.create_department(
        client, team, "neg10b", max_active_agents=1
    ).json()["department"]
    roster_a = g.register_roster(
        client, team, "neg10b-a", department_id=department["department_id"]
    ).json()["roster"]
    _token, actor = g.extra_agent(client, team, "neg10b-extra")
    roster_b = g.register_roster(
        client,
        team,
        "neg10b-b",
        department_id=department["department_id"],
        agent_identity_id=actor["id"],
    ).json()["roster"]
    original = org_governance._certified_count
    calls = {"count": 0}

    def interleaved(session, project_id, department_id, exclude_id):
        result = original(session, project_id, department_id, exclude_id)
        calls["count"] += 1
        if calls["count"] == 1:
            session.execute(
                update(OrgDepartment)
                .where(OrgDepartment.id == department_id)
                .values(version=OrgDepartment.version + 1)
                .execution_options(synchronize_session=False)
            )
        return result

    monkeypatch.setattr(org_governance, "_certified_count", interleaved)
    losing = g.certify(client, team, roster_b["roster_id"], "neg10b-lose")
    assert losing.status_code == 409
    assert losing.json()["error"]["code"] == "stale_version"
    monkeypatch.setattr(org_governance, "_certified_count", original)
    winning = g.certify(client, team, roster_a["roster_id"], "neg10b-win")
    assert winning.status_code == 200
    certified = g.query(
        db_url,
        "SELECT COUNT(*) FROM org_agent_rosters WHERE department_id = ? AND certification_status = 'certified'",
        (department["department_id"],),
    )[0][0]
    assert certified == 1
    failed_events = g.query(
        db_url,
        "SELECT COUNT(*) FROM org_certification_events WHERE roster_id = ?",
        (roster_b["roster_id"],),
    )[0][0]
    assert failed_events == 0
    failed_status = g.query(
        db_url,
        "SELECT certification_status FROM org_agent_rosters WHERE id = ?",
        (roster_b["roster_id"],),
    )[0][0]
    assert failed_status == "pending"
    department_version = g.query(
        db_url,
        "SELECT version FROM org_departments WHERE id = ?",
        (department["department_id"],),
    )[0][0]
    assert department_version == 2


def test_reg_org01_existing_task_flow_still_works(client):
    team = g.team(client)
    created = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="reg-org-task",
        title="regression task",
    )
    assert created["task"]["lifecycle_status"] == "draft"