"""Negative coverage for RW-01: merge transitions must reuse the formal merge record."""

import contextlib
import sqlite3
from pathlib import Path

from tests.stage1 import test_ledger as h
from tests.stage2_cabinet import test_git_merge_cabinet as cab
from tests.stage4_multimodule_ci import helpers as s4


def transition_post(client, token, task, name, key):
    return h.post_auth(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/transitions",
        {
            "transition": name,
            "expected_lifecycle_status": task["lifecycle_status"],
            "expected_version": task["version"],
            "payload": {},
        },
        key,
    )


def formal_record(client, team, key):
    task, delivery, review_id = cab.mergeable(client, team, key)
    response = cab.post_merge(
        client,
        team["agent_token"],
        task,
        delivery,
        f"{key}-record",
        review_ref=review_id,
    )
    assert response.status_code == 200, response.text
    return task, delivery, review_id, response.json()["merge"]


def sql_exec(db_url, statement, params=()):
    path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(path)) as connection:
        connection.execute(statement, params)
        connection.commit()


def tamper_merge_hash(db_url, merge_id):
    path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(path)) as connection:
        guards = connection.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type='trigger' AND tbl_name='merge_records'"
        ).fetchall()
        for name, _ in guards:
            connection.execute(f'DROP TRIGGER "{name}"')
        connection.execute(
            "UPDATE merge_records SET merge_sha256=? WHERE id=?",
            ("0" * 64, merge_id),
        )
        for _, statement in guards:
            connection.execute(statement)
        connection.commit()


def test_gate01_begin_merge_and_merge_require_formal_record(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id = cab.mergeable(client, team, "gate1")

    begin = transition_post(
        client, team["developer_token"], task, "begin_merge", "gate1-begin_merge"
    )
    assert begin.status_code == 409, begin.text
    assert begin.json()["error"]["code"] == "merge_record_required"

    stored = client.get(
        f"/api/v1/tasks/{task['id']}", headers=h.auth(team["developer_token"])
    ).json()
    assert stored["lifecycle_status"] == "test_passed"
    assert stored["merge_status"] != "merged"

    sql_exec(
        db_url, "UPDATE tasks SET lifecycle_status='merge_pending' WHERE id=?", (task["id"],)
    )
    merged = transition_post(
        client, team["developer_token"], task, "merge", "gate1-merge"
    )
    assert merged.status_code == 409, merged.text
    assert merged.json()["error"]["code"] == "merge_record_required"


def test_gate02_create_merge_requires_delivery_record(client):
    team = h.setup_team(client)
    task, attempt_id = cab.prepare_testing_task(client, team, "gate2")
    reviewed = cab.post_review(
        client, team["tester_token"], task, attempt_id, "gate2-review"
    )
    assert reviewed.status_code == 200, reviewed.text
    task = reviewed.json()["task"]
    review_id = reviewed.json()["review"]["review_id"]

    missing_delivery = {
        "revision_no": task["current_revision_no"],
        "delivery_id": "GDL-00000000-0000-0000-0000-000000000000",
        "base_sha": cab.BASE,
        "head_sha": cab.HEAD,
    }
    denied = cab.post_merge(
        client, team["agent_token"], task, missing_delivery, "gate2-merge"
    )
    assert denied.status_code == 404, denied.text
    assert denied.json()["error"]["code"] == "not_found"

    begin = transition_post(
        client, team["developer_token"], task, "begin_merge", "gate2-begin"
    )
    assert begin.status_code == 409
    assert begin.json()["error"]["code"] == "merge_record_required"


def test_gate03_create_merge_requires_xingbu_acceptance(client):
    team = h.setup_team(client)
    task, attempt_id = cab.prepare_testing_task(client, team, "gate3")
    delivery = cab.post_delivery(
        client, team["developer_token"], task, attempt_id, "gate3-delivery"
    ).json()["delivery"]

    denied = cab.post_merge(
        client, team["agent_token"], task, delivery, "gate3-merge"
    )
    assert denied.status_code == 404, denied.text
    assert denied.json()["error"]["code"] == "not_found"

    gate = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        {
            "expected_revision_no": task["current_revision_no"],
            "base_sha": cab.BASE,
            "head_sha": cab.HEAD,
        },
        "gate3-gate",
    )
    assert gate.status_code == 200, gate.text
    assert gate.json()["allowed"] is False
    assert "missing_xingbu_acceptance" in [
        item["code"] for item in gate.json()["reasons"]
    ]

    failed_review = cab.post_review(
        client,
        team["tester_token"],
        task,
        attempt_id,
        "gate3-review",
        verdict="failed",
        failure_reason="stage1 probe failed",
        command_list=cab.commands(exit_code=1),
    )
    assert failed_review.status_code == 200, failed_review.text
    task = failed_review.json()["task"]
    review_id = failed_review.json()["review"]["review_id"]
    denied_failed = cab.post_merge(
        client, team["agent_token"], task, delivery, "gate3-merge-failed", review_ref=review_id
    )
    assert denied_failed.status_code == 409, denied_failed.text
    assert denied_failed.json()["error"]["code"] == "xingbu_not_passed"


def test_gate04_module_ci_missing_blocks_merge_basis(client):
    team = s4.team(client)
    assert s4.create_rule(client, team, "gate4", tier="M2").status_code == 200
    task, delivery, attempt = s4.testing_task(client, team, "gate4")
    reviewed = s4.review(client, team, task, attempt, "gate4")
    assert reviewed.status_code == 200, reviewed.text
    task = reviewed.json()["task"]
    review_id = reviewed.json()["review"]["review_id"]
    layered = s4.layer(
        client, team["governor_token"], review_id, "security", "gate4-sec"
    )
    assert layered.status_code == 200, layered.text

    blocked = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "gate4"
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "module_ci_missing"

    begin = transition_post(
        client, team["developer_token"], task, "begin_merge", "gate4-begin"
    )
    assert begin.status_code == 409
    assert begin.json()["error"]["code"] == "merge_record_required"

    recorded = s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "gate4-unit"
    )
    assert recorded.status_code == 200, recorded.text
    merged = s4.merge(
        client, team["agent_token"], task, delivery, review_id, "gate4b"
    )
    assert merged.status_code == 200, merged.text
    task = h.transition(
        client, team["developer_token"], task, "begin_merge", "test_passed", "gate4-final-begin"
    )
    task = h.transition(
        client, team["developer_token"], task, "merge", "merge_pending", "gate4-final-merge"
    )
    assert task["merge_status"] == "merged"


def test_gate05_m3_requires_approval_before_merge(client):
    team = s4.team(client)
    assert s4.create_rule(client, team, "gate5", tier="M3").status_code == 200
    task, delivery, attempt = s4.testing_task(client, team, "gate5")
    reviewed = s4.review(client, team, task, attempt, "gate5")
    assert reviewed.status_code == 200, reviewed.text
    task = reviewed.json()["task"]
    review_id = reviewed.json()["review"]["review_id"]
    assert s4.record_ci(
        client, team["developer_token"], delivery["delivery_id"], "gate5-unit"
    ).status_code == 200
    assert s4.layer(
        client, team["governor_token"], review_id, "security", "gate5-sec"
    ).status_code == 200

    blocked = s4.merge(
        client, team["governor_token"], task, delivery, review_id, "gate5", level="M1"
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "m3_approval_missing"

    denied = transition_post(
        client, team["governor_token"], task, "begin_merge", "gate5-merge"
    )
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "merge_record_required"

    approved = s4.m3_approval(
        client, team["governor_token"], task, delivery, "gate5-approval"
    )
    assert approved.status_code == 200, approved.text
    merged = s4.merge(
        client,
        team["governor_token"],
        task,
        delivery,
        review_id,
        "gate5-final",
        level="M1",
    )
    assert merged.status_code == 200, merged.text
    record_id = merged.json()["merge"]["merge_id"]
    task = h.transition(
        client, team["governor_token"], task, "begin_merge", "test_passed", "gate5-begin"
    )
    task = h.transition(
        client, team["governor_token"], task, "merge", "merge_pending", "gate5-done"
    )
    assert task["merge_status"] == "merged"

    events = client.get(
        f"/api/v1/tasks/{task['id']}/events", headers=h.auth(team["governor_token"])
    ).json()
    begin_events = [
        item for item in events if item["payload"].get("transition") == "begin_merge"
    ]
    assert begin_events
    assert begin_events[-1]["payload"]["merge_record_id"] == record_id


def test_gate06_tampered_record_rejected(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id, record = formal_record(client, team, "gate6")
    tamper_merge_hash(db_url, record["merge_id"])
    denied = transition_post(
        client, team["developer_token"], task, "begin_merge", "gate6-begin"
    )
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["code"] == "merge_evidence_tampered"
    stored = client.get(
        f"/api/v1/tasks/{task['id']}", headers=h.auth(team["developer_token"])
    ).json()
    assert stored["merge_status"] != "merged"


def test_gate07_record_for_other_revision_rejected(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id, record = formal_record(client, team, "gate7")
    sql_exec(
        db_url,
        "UPDATE tasks SET current_revision_no=? WHERE id=?",
        (task["current_revision_no"] + 1, task["id"]),
    )
    denied = transition_post(
        client, team["developer_token"], task, "begin_merge", "gate7-begin"
    )
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["code"] == "merge_record_required"


def test_gate08_non_developer_cannot_use_merge_transitions(client):
    team = h.setup_team(client)
    task, delivery, review_id, record = formal_record(client, team, "gate8")
    for index, token in enumerate(
        (team["tester_token"], team["agent_token"], team["worker_token"])
    ):
        for name in ("begin_merge", "merge"):
            denied = transition_post(
                client, token, task, name, f"gate8-{name}-{index}"
            )
            assert denied.status_code == 403, denied.text
    stored = client.get(
        f"/api/v1/tasks/{task['id']}", headers=h.auth(team["developer_token"])
    ).json()
    assert stored["lifecycle_status"] == "test_passed"
    assert stored["merge_status"] != "merged"


def test_gate09_formal_flow_still_passes(client):
    team = h.setup_team(client)
    task, delivery, review_id = cab.mergeable(client, team, "gate9")
    merged = cab.post_merge(
        client, team["agent_token"], task, delivery, "gate9-record", review_ref=review_id
    )
    assert merged.status_code == 200, merged.text
    task = h.transition(
        client, team["developer_token"], task, "begin_merge", "test_passed", "gate9-begin"
    )
    task = h.transition(
        client, team["developer_token"], task, "merge", "merge_pending", "gate9-done"
    )
    task = h.transition(
        client, team["developer_token"], task, "begin_build", "merged", "gate9-build"
    )
    assert task["merge_status"] == "merged"
    assert task["lifecycle_status"] == "build_pending"
