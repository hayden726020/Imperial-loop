import sqlite3

import pytest

from tests.stage1 import test_ledger as h
from tests.stage7_knowledge_skill import helpers as g


def test_kn01_create_entry_draft_and_hash(client, db_url):
    team = g.team(client)
    created = g.create_entry(client, team, "kn01")
    assert created.status_code == 200, created.text
    entry = created.json()["entry"]
    version = created.json()["version"]
    assert entry["status"] == "draft"
    assert entry["current_version_no"] == 1
    assert entry["version"] == 1
    assert version["version_no"] == 1
    assert version["content_sha256"] == g.content_hash(
        entry["title"], entry["summary"], entry["body"]
    )
    rows = g.query(db_url, "SELECT COUNT(*) FROM knowledge_entry_versions")
    assert rows[0][0] == 1


def test_kn02_add_version_returns_to_pending(client, db_url):
    team = g.team(client)
    entry = g.approved_entry(client, team, "kn02")
    updated = g.add_entry_version(client, team, entry, "kn02")
    assert updated.status_code == 200, updated.text
    pending = updated.json()["entry"]
    assert pending["status"] == "pending"
    assert pending["current_version_no"] == 2
    assert pending["version"] == entry["version"] + 1
    again = g.add_entry_version(client, team, pending, "kn02b")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "knowledge_status_invalid"
    rows = g.query(
        db_url,
        "SELECT COUNT(*) FROM knowledge_entry_versions WHERE entry_id = ?",
        (entry["entry_id"],),
    )
    assert rows[0][0] == 2


def test_kn03_knowledge_state_machine_and_events(client, db_url):
    team = g.team(client)
    entry = g.create_entry(client, team, "kn03").json()["entry"]
    submitted = g.submit_entry(client, team, entry, "kn03")
    assert submitted.status_code == 200, submitted.text
    entry = submitted.json()["entry"]
    approved = g.review_entry(client, team, entry, "kn03", "approve")
    assert approved.status_code == 200, approved.text
    entry = approved.json()["entry"]
    assert entry["status"] == "approved"
    deprecated = g.review_entry(client, team, entry, "kn03", "deprecate")
    assert deprecated.status_code == 200, deprecated.text
    assert deprecated.json()["entry"]["status"] == "deprecated"
    events = client.get(
        g.project_path(team, "knowledge/events"),
        params={"entity_type": "knowledge", "entity_id": entry["entry_id"]},
        headers=g.auth(team["tester_token"]),
    )
    assert events.status_code == 200
    assert len(events.json()["items"]) >= 3


def test_kn04_search_excludes_candidates_by_default(client):
    team = g.team(client)
    g.create_entry(client, team, "kn04", title="Unique draft phrase")
    default = client.get(
        g.project_path(team, "knowledge/search"),
        params={"q": "Unique draft phrase"},
        headers=g.auth(team["tester_token"]),
    )
    assert default.status_code == 200
    assert default.json()["items"] == []
    explicit = client.get(
        g.project_path(team, "knowledge/search"),
        params={"q": "Unique draft phrase", "status": "draft"},
        headers=g.auth(team["tester_token"]),
    )
    assert explicit.status_code == 200
    assert len(explicit.json()["items"]) == 1


def test_sk01_create_skill_draft_and_hash(client):
    team = g.team(client)
    created = g.create_skill(client, team, "sk01")
    assert created.status_code == 200, created.text
    skill = created.json()["skill"]
    version = created.json()["version"]
    assert skill["status"] == "draft"
    assert skill["current_version_no"] == 1
    assert version["content_sha256"] == g.content_hash(version["instruction"])


def test_sk02_publish_chain_to_active(client):
    team = g.team(client)
    skill = g.active_skill(client, team, "sk02")
    assert skill["status"] == "active"


def test_sk03_reject_then_resubmit(client):
    team = g.team(client)
    skill = g.create_skill(client, team, "sk03").json()["skill"]
    submitted = g.submit_skill(client, team, skill, "sk03")
    skill = submitted.json()["skill"]
    rejected = g.review_skill(
        client, team, skill, "sk03", "reject", reason="content not ready"
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["skill"]["status"] == "rejected"
    resubmitted = g.submit_skill(client, team, rejected.json()["skill"], "sk03b")
    assert resubmitted.status_code == 200, resubmitted.text
    assert resubmitted.json()["skill"]["status"] == "pending"
    approved = g.review_skill(client, team, resubmitted.json()["skill"], "sk03c", "approve")
    assert approved.status_code == 200
    activated = g.review_skill(client, team, approved.json()["skill"], "sk03d", "activate")
    assert activated.status_code == 200
    assert activated.json()["skill"]["status"] == "active"


def test_sk04_skill_list_excludes_candidates_by_default(client):
    team = g.team(client)
    g.create_skill(client, team, "sk04")
    default = client.get(
        g.project_path(team, "skills"), headers=g.auth(team["tester_token"])
    )
    assert default.status_code == 200
    assert default.json()["items"] == []
    explicit = client.get(
        g.project_path(team, "skills"),
        params={"status": "draft"},
        headers=g.auth(team["tester_token"]),
    )
    assert explicit.status_code == 200
    assert len(explicit.json()["items"]) == 1


def test_sk05_events_route_not_shadowed(client):
    team = g.team(client)
    response = client.get(
        g.project_path(team, "skills/events"), headers=g.auth(team["tester_token"])
    )
    assert response.status_code == 200, response.text
    assert "items" in response.json()


def test_sk06_add_version_from_active_returns_to_pending(client):
    team = g.team(client)
    skill = g.active_skill(client, team, "sk06")
    updated = g.add_skill_version(client, team, skill, "sk06")
    assert updated.status_code == 200, updated.text
    pending = updated.json()["skill"]
    assert pending["status"] == "pending"
    assert pending["current_version_no"] == 2
    listed = client.get(
        g.project_path(team, "skills"), headers=g.auth(team["tester_token"])
    )
    assert listed.json()["items"] == []
    fetched = client.get(
        g.project_path(team, f"skills/{skill['skill_id']}"),
        headers=g.auth(team["tester_token"]),
    )
    assert fetched.status_code == 200
    assert fetched.json()["skill"]["status"] == "pending"


def test_ref01_record_reference_without_writing_business_tables(client, db_url):
    team = g.team(client)
    entry = g.approved_entry(client, team, "ref01")
    task = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="ref01-task",
        title="reference task",
    )["task"]
    before = g.query(db_url, "SELECT COUNT(*) FROM tasks")[0][0]
    created = g.create_ref(
        client,
        team,
        "ref01",
        source_type="knowledge",
        source_id=entry["entry_id"],
        source_version_no=entry["current_version_no"],
        ref_type="task",
        ref_id=task["id"],
        reason="reuse project knowledge",
    )
    assert created.status_code == 200, created.text
    after = g.query(db_url, "SELECT COUNT(*) FROM tasks")[0][0]
    assert before == after
    listed = client.get(
        g.project_path(team, "knowledge/references"),
        headers=g.auth(team["tester_token"]),
    )
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1


def test_ref02_duplicate_reference_rejected(client):
    team = g.team(client)
    entry = g.approved_entry(client, team, "ref02")
    task = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="ref02-task",
        title="reference task",
    )["task"]
    payload = {
        "source_type": "knowledge",
        "source_id": entry["entry_id"],
        "source_version_no": entry["current_version_no"],
        "ref_type": "task",
        "ref_id": task["id"],
    }
    first = g.create_ref(client, team, "ref02", **payload)
    assert first.status_code == 200, first.text
    second = g.create_ref(client, team, "ref02b", **payload)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "reference_exists"


def test_ref03_skill_reference_requires_eligible_version(client, db_url):
    team = g.team(client)
    skill = g.create_skill(client, team, "ref03").json()["skill"]

    submitted = g.submit_skill(client, team, skill, "ref03")
    assert submitted.status_code == 200, submitted.text
    rejected = g.review_skill(
        client,
        team,
        submitted.json()["skill"],
        "ref03",
        "reject",
        reason="content not ready",
    )
    assert rejected.status_code == 200, rejected.text

    added = g.add_skill_version(client, team, rejected.json()["skill"], "ref03-v2")
    assert added.status_code == 200, added.text
    pending = added.json()["skill"]

    security_reviewed = g.post(
        client,
        team["tester_token"],
        g.project_path(team, f"skills/{pending['skill_id']}/security-reviews"),
        {
            "review_level": "S2",
            "verdict": "passed",
            "skill_version_no": 2,
            "findings": [],
            "evidence_ref": "evidence/ref03-s2",
            "evidence_sha256": "5" * 64,
        },
        "ref03-v2-s2",
    )
    assert security_reviewed.status_code == 200, security_reviewed.text

    approved = g.review_skill(
        client, team, pending, "ref03-v2-approve", "approve"
    )
    assert approved.status_code == 200, approved.text
    activated = g.review_skill(
        client, team, approved.json()["skill"], "ref03-v2-activate", "activate"
    )
    assert activated.status_code == 200, activated.text
    active_skill = activated.json()["skill"]

    task = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="ref03-task",
        title="eligible skill reference",
    )["task"]
    before = g.query(db_url, "SELECT COUNT(*) FROM knowledge_skill_refs")[0][0]

    denied = g.create_ref(
        client,
        team,
        "ref03-v1",
        source_type="skill",
        source_id=active_skill["skill_id"],
        source_version_no=1,
        ref_type="task",
        ref_id=task["id"],
    )
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["code"] == "skill_not_active"
    assert g.query(db_url, "SELECT COUNT(*) FROM knowledge_skill_refs")[0][0] == before

    accepted = g.create_ref(
        client,
        team,
        "ref03-v2",
        source_type="skill",
        source_id=active_skill["skill_id"],
        source_version_no=2,
        ref_type="task",
        ref_id=task["id"],
    )
    assert accepted.status_code == 200, accepted.text
    assert (
        g.query(db_url, "SELECT COUNT(*) FROM knowledge_skill_refs")[0][0]
        == before + 1
    )


def test_evt01_append_only_event_ledger(client, db_url):
    team = g.team(client)
    entry = g.approved_entry(client, team, "evt01")
    events = client.get(
        g.project_path(team, "knowledge/events"),
        params={"entity_type": "knowledge", "entity_id": entry["entry_id"]},
        headers=g.auth(team["tester_token"]),
    )
    assert events.status_code == 200
    assert len(events.json()["items"]) >= 2
    with pytest.raises(sqlite3.IntegrityError):
        g.execute(db_url, "UPDATE knowledge_skill_events SET reason = 'x'")


def test_perm01_governor_only_review_and_agent_create(client):
    team = g.team(client)
    denied_create = g.create_entry(
        client, team, "perm01", token=team["developer_token"]
    )
    assert denied_create.status_code == 403
    entry = g.create_entry(client, team, "perm01a").json()["entry"]
    denied_review = g.review_entry(
        client, team, entry, "perm01b", "approve", token=team["developer_token"]
    )
    assert denied_review.status_code == 403


def test_neg_ks01_cross_project_path_is_404(client):
    team = g.team(client)
    other_id = team["other_project"]["id"]
    denied = client.get(
        f"/api/v1/projects/{other_id}/knowledge/entries",
        headers=g.auth(team["developer_token"]),
    )
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "not_found"
    allowed = client.get(
        f"/api/v1/projects/{other_id}/knowledge/entries",
        headers=g.auth(team["governor_token"]),
    )
    assert allowed.status_code == 200


def test_neg_ks02_developer_cannot_write(client):
    team = g.team(client)
    denied = g.create_entry(client, team, "neg2", token=team["developer_token"])
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"


def test_neg_ks03_forbidden_before_idempotency(client):
    team = g.team(client)
    first = g.create_entry(client, team, "neg3")
    assert first.status_code == 200
    replay = g.create_entry(client, team, "neg3", token=team["developer_token"])
    assert replay.status_code == 403


def test_neg_ks04_idempotency_required_and_conflict(client):
    team = g.team(client)
    missing = g.post(
        client,
        team["agent_token"],
        g.project_path(team, "knowledge/entries"),
        {
            "knowledge_key": "neg4",
            "title": "Title",
            "summary": "Summary",
            "body": "Body",
            "category": "project_knowledge",
        },
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "idempotency_key_required"
    first = g.create_entry(client, team, "neg4")
    assert first.status_code == 200
    conflict = g.create_entry(client, team, "neg4", knowledge_key="neg4-other")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


def test_neg_ks05_duplicate_keys(client):
    team = g.team(client)
    first = g.create_entry(client, team, "neg5")
    assert first.status_code == 200
    duplicate = g.create_entry(client, team, "neg5b", knowledge_key="kn-neg5")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "knowledge_key_exists"
    skill = g.create_skill(client, team, "neg5c")
    assert skill.status_code == 200
    duplicate_skill = g.create_skill(client, team, "neg5d", skill_key="sk-neg5c")
    assert duplicate_skill.status_code == 409
    assert duplicate_skill.json()["error"]["code"] == "skill_key_exists"


def test_neg_ks06_invalid_transition_and_revoked_terminal(client):
    team = g.team(client)
    entry = g.create_entry(client, team, "neg6").json()["entry"]
    invalid = g.review_entry(client, team, entry, "neg6", "approve")
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "knowledge_status_invalid"
    revoked = g.review_entry(
        client, team, entry, "neg6b", "revoke", reason="revoked by governance"
    )
    assert revoked.status_code == 200, revoked.text
    again = g.submit_entry(client, team, revoked.json()["entry"], "neg6c")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "knowledge_entry_revoked"


def test_neg_ks07_reference_requires_formal_status(client):
    team = g.team(client)
    entry = g.create_entry(client, team, "neg7").json()["entry"]
    task = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="neg7-task",
        title="task",
    )["task"]
    denied = g.create_ref(
        client,
        team,
        "neg7",
        source_type="knowledge",
        source_id=entry["entry_id"],
        source_version_no=1,
        ref_type="task",
        ref_id=task["id"],
    )
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "knowledge_not_approved"
    skill = g.create_skill(client, team, "neg7b").json()["skill"]
    denied_skill = g.create_ref(
        client,
        team,
        "neg7b",
        source_type="skill",
        source_id=skill["skill_id"],
        source_version_no=1,
        ref_type="task",
        ref_id=task["id"],
    )
    assert denied_skill.status_code == 409
    assert denied_skill.json()["error"]["code"] == "skill_not_active"


def test_neg_ks08_credentials_rejected_without_write(client, db_url):
    team = g.team(client)
    secret_value = "AKIA" + "A" * 16
    rejected_entry = g.create_entry(client, team, "neg8", title=secret_value)
    assert rejected_entry.status_code == 422
    assert rejected_entry.json()["error"]["code"] == "credential_material_detected"
    assert secret_value not in rejected_entry.text
    rejected_skill = g.create_skill(client, team, "neg8b", name=secret_value)
    assert rejected_skill.status_code == 422
    assert rejected_skill.json()["error"]["code"] == "credential_material_detected"
    assert g.query(db_url, "SELECT COUNT(*) FROM knowledge_entries")[0][0] == 0
    assert g.query(db_url, "SELECT COUNT(*) FROM skills")[0][0] == 0


def test_neg_ks09_cas_failure_and_append_only(client, db_url):
    team = g.team(client)
    entry = g.approved_entry(client, team, "neg9")
    stale = g.add_entry_version(client, team, entry, "neg9", expected=1)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_version"
    count = g.query(
        db_url,
        "SELECT COUNT(*) FROM knowledge_entry_versions WHERE entry_id = ?",
        (entry["entry_id"],),
    )[0][0]
    assert count == 1
    with pytest.raises(sqlite3.IntegrityError):
        g.execute(db_url, "UPDATE knowledge_entry_versions SET title = 'x'")


def test_neg_ks10_pending_candidate_not_in_default_search(client):
    team = g.team(client)
    entry = g.create_entry(client, team, "neg10", title="Pending phrase").json()["entry"]
    g.submit_entry(client, team, entry, "neg10")
    default = client.get(
        g.project_path(team, "knowledge/search"),
        params={"q": "Pending phrase"},
        headers=g.auth(team["tester_token"]),
    )
    assert default.json()["items"] == []
    explicit = client.get(
        g.project_path(team, "knowledge/search"),
        params={"q": "Pending phrase", "status": "pending"},
        headers=g.auth(team["tester_token"]),
    )
    assert len(explicit.json()["items"]) == 1


def test_neg_ks11_reference_missing_same_and_cross_project(client):
    team = g.team(client)
    entry = g.approved_entry(client, team, "neg11")
    missing = g.create_ref(
        client,
        team,
        "neg11a",
        source_type="knowledge",
        source_id=entry["entry_id"],
        source_version_no=entry["current_version_no"],
        ref_type="task",
        ref_id="TASK-MISSING",
    )
    assert missing.status_code == 404
    other_task = h.create_task(
        client,
        team["governor_token"],
        team["other_project"]["id"],
        key="neg11-other-task",
        title="other task",
    )["task"]
    cross = g.create_ref(
        client,
        team,
        "neg11b",
        source_type="knowledge",
        source_id=entry["entry_id"],
        source_version_no=entry["current_version_no"],
        ref_type="task",
        ref_id=other_task["id"],
    )
    assert cross.status_code == 404


def test_neg_ks12_short_review_reason_rejected(client, db_url):
    team = g.team(client)
    entry = g.create_entry(client, team, "neg12").json()["entry"]
    submitted = g.submit_entry(client, team, entry, "neg12")
    entry = submitted.json()["entry"]
    before = g.query(db_url, "SELECT COUNT(*) FROM knowledge_skill_events")[0][0]
    rejected = g.review_entry(
        client, team, entry, "neg12", "revoke", reason="short"
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "validation_error"
    after = g.query(db_url, "SELECT COUNT(*) FROM knowledge_skill_events")[0][0]
    assert before == after
    status = g.query(
        db_url,
        "SELECT status FROM knowledge_entries WHERE id = ?",
        (entry["entry_id"],),
    )[0][0]
    assert status == "pending"


def test_neg_ks13_outcome_guard_before_idempotency(client):
    team = g.team(client)
    entry = g.create_entry(client, team, "neg13").json()["entry"]
    path = g.project_path(team, f"knowledge/entries/{entry['entry_id']}/submit")
    blocked = g.post(
        client,
        team["agent_token"],
        path,
        {"outcome": "approve", "expected_version": entry["version"]},
        "neg13-submit",
    )
    assert blocked.status_code == 403
    valid = g.post(
        client,
        team["agent_token"],
        path,
        {"outcome": "submit", "expected_version": entry["version"]},
        "neg13-submit",
    )
    assert valid.status_code == 200, valid.text
    pending = valid.json()["entry"]
    review_path = g.project_path(
        team, f"knowledge/entries/{entry['entry_id']}/review"
    )
    blocked_review = g.post(
        client,
        team["governor_token"],
        review_path,
        {"outcome": "submit", "expected_version": pending["version"]},
        "neg13-review",
    )
    assert blocked_review.status_code == 403
    approved = g.post(
        client,
        team["governor_token"],
        review_path,
        {"outcome": "approve", "expected_version": pending["version"]},
        "neg13-review",
    )
    assert approved.status_code == 200, approved.text


def test_reg_ks01_existing_task_flow_still_works(client):
    team = g.team(client)
    created = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key="reg-ks-task",
        title="regression task",
    )
    assert created["task"]["lifecycle_status"] == "draft"