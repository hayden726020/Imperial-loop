"""Helpers for stage 6 organization governance tests (never named test*)."""

import contextlib
import sqlite3
from datetime import datetime, timezone

from tests.stage1 import test_ledger as h
from tests.stage4_multimodule_ci import helpers as s4

ROOT = s4.ROOT
DEPARTMENT_KEYS = (
    "cabinet",
    "grand_council",
    "personnel",
    "revenue",
    "war",
    "works",
    "justice",
    "foreign",
    "rites",
)


def team(client):
    return s4.team(client)


def auth(token):
    return h.auth(token)


def post(client, token, path, body, key=None):
    return s4.post(client, token, path, body, key)


def patch(client, token, path, body, key=None):
    return s4.patch(client, token, path, body, key)


def db_path(db_url):
    return db_url.removeprefix("sqlite:///")


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def query(db_url, sql, params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return connection.execute(sql, params).fetchall()


def execute(db_url, sql, params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        connection.execute(sql, params)
        connection.commit()


def create_department(
    client,
    team_row,
    key,
    *,
    department_key="personnel",
    max_active_agents=2,
    allowed_tiers=("D1", "D2"),
    token=None,
):
    return post(
        client,
        token or team_row["governor_token"],
        f"/api/v1/projects/{team_row['project']['id']}/org/departments",
        {
            "department_key": department_key,
            "display_name": f"Department {department_key}",
            "max_active_agents": max_active_agents,
            "allowed_tiers": list(allowed_tiers),
        },
        f"{key}-dept",
    )


def extra_agent(client, team_row, key):
    token, actor = h.create_actor(
        client, team_row["governor_token"], f"Agent-{key}", "agent_service"
    )
    return token, actor


def register_roster(
    client,
    team_row,
    key,
    *,
    department_id,
    agent_identity_id=None,
    position_key="clerk",
    capability_tier="T1",
    instance_id=None,
    token=None,
):
    return post(
        client,
        token or team_row["governor_token"],
        f"/api/v1/projects/{team_row['project']['id']}/org/rosters",
        {
            "department_id": department_id,
            "agent_identity_id": agent_identity_id or team_row["agent"]["id"],
            "position_key": position_key,
            "capability_tier": capability_tier,
            "instance_id": instance_id,
        },
        f"{key}-roster",
    )


def certify(client, team_row, roster_id, key, *, outcome="certify", reason="", token=None):
    return post(
        client,
        token or team_row["governor_token"],
        f"/api/v1/projects/{team_row['project']['id']}/org/rosters/{roster_id}/certify",
        {"outcome": outcome, "reason": reason},
        f"{key}-cert",
    )


def create_account(
    client,
    team_row,
    key,
    *,
    account_key="acct-a",
    provider="vendor-a",
    billing_mode="subscription",
    credential_ref="vault://team/account-a",
    allowed_tiers=("D1", "D2"),
    token=None,
):
    return post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/projects/{team_row['project']['id']}/accounts",
        {
            "account_key": account_key,
            "provider": provider,
            "billing_mode": billing_mode,
            "credential_ref": credential_ref,
            "allowed_tiers": list(allowed_tiers),
        },
        f"{key}-account",
    )


def decide_account(client, team_row, entry_id, key, *, outcome="approve", reason=""):
    return post(
        client,
        team_row["governor_token"],
        f"/api/v1/projects/{team_row['project']['id']}/accounts/{entry_id}/decide",
        {"outcome": outcome, "reason": reason},
        f"{key}-decide",
    )


def create_policy(
    client,
    team_row,
    key,
    *,
    department_key=None,
    daily_limit_units=100,
    monthly_limit_units=1000,
    warn_ratio_pct=80,
    allowed_tiers=("D1", "D2"),
):
    return post(
        client,
        team_row["governor_token"],
        f"/api/v1/projects/{team_row['project']['id']}/quotas",
        {
            "department_key": department_key,
            "daily_limit_units": daily_limit_units,
            "monthly_limit_units": monthly_limit_units,
            "warn_ratio_pct": warn_ratio_pct,
            "allowed_tiers": list(allowed_tiers),
        },
        f"{key}-policy",
    )


def record_usage(
    client,
    team_row,
    key,
    *,
    policy_id,
    units,
    department_key=None,
    model_tier="D1",
    usage_date=None,
    agent_roster_id=None,
    account_entry_id=None,
    token=None,
):
    return post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/projects/{team_row['project']['id']}/governance/quota-usage",
        {
            "department_key": department_key,
            "policy_id": policy_id,
            "agent_roster_id": agent_roster_id,
            "account_entry_id": account_entry_id,
            "model_tier": model_tier,
            "units": units,
            "usage_date": usage_date or today(),
        },
        f"{key}-usage",
    )


def evaluate(client, team_row, body, token=None):
    return post(
        client,
        token or team_row["tester_token"],
        f"/api/v1/projects/{team_row['project']['id']}/governance/evaluate-dispatch",
        body,
    )


def setup_governed(
    client,
    key,
    *,
    max_active_agents=2,
    daily_limit_units=100,
    monthly_limit_units=1000,
    warn_ratio_pct=80,
    department_tiers=("D1", "D2"),
    account_tiers=("D1", "D2"),
    policy_tiers=("D1", "D2"),
    department_key="personnel",
):
    team_row = team(client)
    department = create_department(
        client,
        team_row,
        f"{key}-dept",
        department_key=department_key,
        max_active_agents=max_active_agents,
        allowed_tiers=department_tiers,
    ).json()["department"]
    roster = register_roster(
        client, team_row, f"{key}-roster", department_id=department["department_id"]
    ).json()["roster"]
    certified = certify(client, team_row, roster["roster_id"], f"{key}-cert")
    assert certified.status_code == 200, certified.text
    account = create_account(
        client,
        team_row,
        f"{key}-account",
        account_key=f"acct-{key}",
        allowed_tiers=account_tiers,
    ).json()["account"]
    approved = decide_account(client, team_row, account["entry_id"], f"{key}-approve")
    assert approved.status_code == 200, approved.text
    policy = create_policy(
        client,
        team_row,
        f"{key}-policy",
        department_key=department_key,
        daily_limit_units=daily_limit_units,
        monthly_limit_units=monthly_limit_units,
        warn_ratio_pct=warn_ratio_pct,
        allowed_tiers=policy_tiers,
    ).json()["policy"]
    return team_row, department, roster["roster_id"], account["entry_id"], policy["policy_id"]