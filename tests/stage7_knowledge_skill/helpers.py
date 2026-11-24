"""Helpers for stage 7 knowledge/Skill tests (never named test*)."""

import contextlib
import hashlib
import sqlite3

from tests.stage1 import test_ledger as h
from tests.stage4_multimodule_ci import helpers as s4

ROOT = s4.ROOT


def team(client):
    return s4.team(client)


def auth(token):
    return h.auth(token)


def post(client, token, path, body, key=None):
    return s4.post(client, token, path, body, key)


def db_path(db_url):
    return db_url.removeprefix("sqlite:///")


def query(db_url, sql, params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return connection.execute(sql, params).fetchall()


def execute(db_url, sql, params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        connection.execute(sql, params)
        connection.commit()


def content_hash(*parts):
    payload = "\n".join(part.strip() for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def project_path(team_row, suffix):
    return f"/api/v1/projects/{team_row['project']['id']}/{suffix}"


def create_entry(
    client,
    team_row,
    key,
    *,
    knowledge_key=None,
    title="Knowledge title",
    summary="Knowledge summary",
    body="Knowledge body",
    category="project_knowledge",
    token=None,
):
    return post(
        client,
        token or team_row["agent_token"],
        project_path(team_row, "knowledge/entries"),
        {
            "knowledge_key": knowledge_key or f"kn-{key}",
            "title": title,
            "summary": summary,
            "body": body,
            "category": category,
        },
        f"{key}-entry",
    )


def submit_entry(client, team_row, entry, key, *, expected=None, token=None):
    return post(
        client,
        token or team_row["agent_token"],
        project_path(team_row, f"knowledge/entries/{entry['entry_id']}/submit"),
        {
            "outcome": "submit",
            "expected_version": expected if expected is not None else entry["version"],
        },
        f"{key}-submit",
    )


def review_entry(
    client,
    team_row,
    entry,
    key,
    outcome,
    *,
    reason="",
    expected=None,
    token=None,
):
    return post(
        client,
        token or team_row["governor_token"],
        project_path(team_row, f"knowledge/entries/{entry['entry_id']}/review"),
        {
            "outcome": outcome,
            "reason": reason,
            "expected_version": expected if expected is not None else entry["version"],
        },
        f"{key}-review-{outcome}",
    )


def add_entry_version(client, team_row, entry, key, *, expected=None, token=None):
    return post(
        client,
        token or team_row["agent_token"],
        project_path(team_row, f"knowledge/entries/{entry['entry_id']}/versions"),
        {
            "title": entry["title"],
            "summary": entry["summary"],
            "body": f"{entry['body']} v2",
            "change_reason": "second version content",
            "expected_version": expected if expected is not None else entry["version"],
        },
        f"{key}-kn-version",
    )


def create_skill(
    client,
    team_row,
    key,
    *,
    skill_key=None,
    name="Skill name",
    summary="Skill summary",
    instruction="Skill instruction",
    risk_level="low",
    token=None,
):
    return post(
        client,
        token or team_row["agent_token"],
        project_path(team_row, "skills"),
        {
            "skill_key": skill_key or f"sk-{key}",
            "name": name,
            "summary": summary,
            "instruction": instruction,
            "risk_level": risk_level,
        },
        f"{key}-skill",
    )


def submit_skill(client, team_row, skill, key, *, expected=None, token=None):
    return post(
        client,
        token or team_row["agent_token"],
        project_path(team_row, f"skills/{skill['skill_id']}/submit"),
        {
            "outcome": "submit",
            "expected_version": expected if expected is not None else skill["version"],
        },
        f"{key}-skill-submit",
    )


def review_skill(
    client,
    team_row,
    skill,
    key,
    outcome,
    *,
    reason="",
    expected=None,
    token=None,
):
    return post(
        client,
        token or team_row["governor_token"],
        project_path(team_row, f"skills/{skill['skill_id']}/review"),
        {
            "outcome": outcome,
            "reason": reason,
            "expected_version": expected if expected is not None else skill["version"],
        },
        f"{key}-skill-review-{outcome}",
    )


def add_skill_version(client, team_row, skill, key, *, expected=None, token=None):
    return post(
        client,
        token or team_row["agent_token"],
        project_path(team_row, f"skills/{skill['skill_id']}/versions"),
        {
            "instruction": f"{skill['name']} instruction v2",
            "risk_level": "medium",
            "change_reason": "second skill version",
            "expected_version": expected if expected is not None else skill["version"],
        },
        f"{key}-skill-version",
    )


def create_ref(
    client,
    team_row,
    key,
    *,
    source_type,
    source_id,
    source_version_no,
    ref_type,
    ref_id,
    reason="",
    token=None,
):
    return post(
        client,
        token or team_row["developer_token"],
        project_path(team_row, "knowledge/references"),
        {
            "source_type": source_type,
            "source_id": source_id,
            "source_version_no": source_version_no,
            "ref_type": ref_type,
            "ref_id": ref_id,
            "reason": reason,
        },
        f"{key}-ref",
    )


def approved_entry(client, team_row, key):
    entry = create_entry(client, team_row, key).json()["entry"]
    submitted = submit_entry(client, team_row, entry, key)
    assert submitted.status_code == 200, submitted.text
    entry = submitted.json()["entry"]
    reviewed = review_entry(client, team_row, entry, key, "approve")
    assert reviewed.status_code == 200, reviewed.text
    return reviewed.json()["entry"]


def active_skill(client, team_row, key):
    skill = create_skill(client, team_row, key).json()["skill"]
    submitted = submit_skill(client, team_row, skill, key)
    assert submitted.status_code == 200, submitted.text
    skill = submitted.json()["skill"]
    approved = review_skill(client, team_row, skill, key, "approve")
    assert approved.status_code == 200, approved.text
    skill = approved.json()["skill"]
    activated = review_skill(client, team_row, skill, key, "activate")
    assert activated.status_code == 200, activated.text
    return activated.json()["skill"]