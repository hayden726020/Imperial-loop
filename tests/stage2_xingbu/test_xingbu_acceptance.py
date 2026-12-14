import contextlib
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError as SQLAlchemyIntegrityError

from control_plane import xingbu
from tests.stage1 import test_ledger as h

BASE_SHA = "a" * 40
HEAD_PASS = "b" * 40
HEAD_REWORK = "c" * 40
HEAD_THIRD = "d" * 40
HEAD_FOURTH = "e" * 40


def commands(exit_code=0, output="25 tests passed in 18.63s"):
    return [
        {
            "command": "python -m pytest tests/stage1 -q",
            "working_dir": ".",
            "exit_code": exit_code,
            "output_summary": output,
            "env_summary": "Python 3.14 / SQLite / temp workspace",
            "started_at": "2026-11-23T00:00:00+00:00",
            "finished_at": "2026-11-23T00:01:00+00:00",
        }
    ]


def review_body(
    task,
    attempt_id,
    *,
    verdict="passed",
    base_sha=BASE_SHA,
    head_sha=HEAD_PASS,
    command_list=None,
    failure_reason="",
    branch_name="feat/stage2-s2-xingbu-acceptance",
):
    return {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "branch_name": branch_name,
        "verdict": verdict,
        "commands": command_list if command_list is not None else commands(),
        "failure_reason": failure_reason,
    }


def post_review(client, token, task, attempt_id, key, **kwargs):
    return client.post(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        json=review_body(task, attempt_id, **kwargs),
        headers={**h.auth(token), "Idempotency-Key": key},
    )


def prepare(client, team, key="base", creator_token=None):
    token = creator_token or team["developer_token"]
    task = h.create_task(
        client, token, team["project"]["id"], key=f"{key}-task", title=f"S2 {key}"
    )["task"]
    task = h.transition(client, team["developer_token"], task, "ready", "draft", f"{key}-ready")
    lease = h.execution_lease(client, team, task, team["project"]["id"], key)
    task = h.transition(client, team["worker_token"], task, "start_execution", "ready", f"{key}-start")
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", f"{key}-exec"
    )
    task = h.transition(client, team["tester_token"], task, "start_test", "awaiting_test", f"{key}-test")
    return task, lease["attempt"]["id"]


def rework(client, team, task, key):
    task = h.transition(client, team["developer_token"], task, "reopen", "test_failed", f"{key}-reopen")
    lease = h.execution_lease(client, team, task, team["project"]["id"], key)
    task = h.transition(client, team["worker_token"], task, "start_execution", "ready", f"{key}-start")
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", f"{key}-exec"
    )
    task = h.transition(client, team["tester_token"], task, "start_test", "awaiting_test", f"{key}-test")
    return task, lease["attempt"]["id"]


def test_a06_pass_list_detail_gate_and_immutable_trigger(client, db_url):
    team = h.setup_team(client)
    task, attempt_id = prepare(client, team)
    response = post_review(client, team["tester_token"], task, attempt_id, "review-pass")
    assert response.status_code == 200, response.text
    body = response.json()
    review = body["review"]
    assert body["task"]["lifecycle_status"] == "test_passed"
    assert body["task"]["test_status"] == "passed"
    assert review["verdict"] == "passed"
    assert len(review["evidence_sha256"]) == 64
    assert review["reviewer_actor_id"] == team["tester"]["id"]
    assert review["developer_actor_id"] == team["developer"]["id"]

    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["governor_token"]),
    )
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["items"]) == 1
    detail = client.get(
        f"/api/v1/acceptance-reviews/{review['review_id']}",
        headers=h.auth(team["governor_token"]),
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["review"]["review_id"] == review["review_id"]

    gate = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 1, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
        headers=h.auth(team["developer_token"]),
    )
    assert gate.status_code == 200, gate.text
    assert gate.json()["allowed"] is True
    assert gate.json()["reasons"] == []

    replay = post_review(client, team["tester_token"], task, attempt_id, "review-pass")
    assert replay.status_code == 200
    assert replay.json()["review"]["review_id"] == review["review_id"]

    assert client.get("/health").json()["migrations"] == 23
    migration_files = sorted((Path(__file__).resolve().parents[2] / "migrations").glob("*.sql"))
    assert [path.stem for path in migration_files] == [
        "001_initial",
        "002_ledger_v01",
        "003_worker_leases_v02",
        "004_xingbu_acceptance",
        "005_admission_dispatch",
        "006_git_merge_cabinet",
        "007_worker_fencing_handoff",
        "008_worker_pool_queue",
        "009_multimodule_ci_merge_tier",
        "010_bug_lifecycle_ledger",
        "011_release_rollback_ledger",
        "012_org_governance_ledger",
        "013_knowledge_skill_ledger",
        "014_phase1_d3d4_core_contracts",
        "015_phase1_rbac_mandates",
        "016_phase1_budget_engine",
        "017_phase1_lifecycle_and_adr08",
        "018_phase2_runtime_router_gui",
        "019_phase3_event_communication",
        "020_phase4_memory_context",
        "021_phase5_autonomy_selfhealing",
        "022_phase6_governance_delivery",
        "023_phase7_gui_observability",
    ]
    assert client.get("/health").json()["schema_version"] == "023_phase7_gui_observability"

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE acceptance_reviews SET verdict='failed' WHERE id=?",
                (review["review_id"],),
            )
            connection.commit()
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "DELETE FROM acceptance_reviews WHERE id=?", (review["review_id"],)
            )
            connection.commit()


def test_failure_feedback_and_rework_pass(client):
    team = h.setup_team(client)
    task, attempt1 = prepare(client, team)
    failed = post_review(
        client,
        team["tester_token"],
        task,
        attempt1,
        "review-fail",
        verdict="failed",
        head_sha=HEAD_PASS,
        command_list=commands(exit_code=1, output="1 failed, 24 passed"),
        failure_reason="ledger assertion failed",
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["task"]["lifecycle_status"] == "test_failed"
    assert failed.json()["task"]["test_status"] == "failed"
    assert failed.json()["review"]["rework_round"] == 1
    task = failed.json()["task"]

    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["failure_reason"] == "ledger assertion failed"

    task, attempt2 = rework(client, team, task, "rework-pass")
    assert attempt2 != attempt1
    passed = post_review(
        client,
        team["tester_token"],
        task,
        attempt2,
        "review-pass-rework",
        head_sha=HEAD_REWORK,
    )
    assert passed.status_code == 200, passed.text
    assert passed.json()["task"]["lifecycle_status"] == "test_passed"
    assert passed.json()["review"]["rework_round"] == 1
    gate = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 1, "base_sha": BASE_SHA, "head_sha": HEAD_REWORK},
        headers=h.auth(team["developer_token"]),
    )
    assert gate.status_code == 200
    assert gate.json()["allowed"] is True


def test_rework_budget_and_fourth_submission_seals_blocked(client):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    for index, head in enumerate((HEAD_PASS, HEAD_REWORK, HEAD_THIRD), start=1):
        key = f"budget-{index}"
        if index > 1:
            task, attempt = rework(client, team, task, f"budget-rework-{index}")
        failed = post_review(
            client,
            team["tester_token"],
            task,
            attempt,
            key,
            verdict="failed",
            head_sha=head,
            command_list=commands(exit_code=1, output=f"failure round {index}"),
            failure_reason=f"failure round {index}",
        )
        assert failed.status_code == 200, failed.text
        task = failed.json()["task"]
        if index < 3:
            assert failed.json()["task"]["lifecycle_status"] == "test_failed"
        else:
            assert failed.json()["task"]["lifecycle_status"] == "blocked"
            assert failed.json()["rework"]["exhausted"] is True

    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["tester_token"]),
    )
    assert len(listed.json()["items"]) == 3
    events = client.get(
        f"/api/v1/tasks/{task['id']}/events",
        headers=h.auth(team["tester_token"]),
    )
    assert any(item["event_type"] == "rework.budget_exhausted" for item in events.json())

    task = h.transition(client, team["developer_token"], task, "reopen", "blocked", "budget-reopen")
    lease = h.execution_lease(client, team, task, team["project"]["id"], "budget-fourth")
    task = h.transition(client, team["worker_token"], task, "start_execution", "ready", "budget-fourth-start")
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", "budget-fourth-exec"
    )
    task = h.transition(
        client, team["tester_token"], task, "start_test", "awaiting_test", "budget-fourth-test"
    )
    fourth = post_review(
        client,
        team["tester_token"],
        task,
        lease["attempt"]["id"],
        "budget-fourth",
        head_sha=HEAD_FOURTH,
    )
    assert fourth.status_code == 409
    assert fourth.json()["error"]["code"] == "rework_budget_exhausted"
    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["tester_token"]),
    )
    assert len(listed.json()["items"]) == 3
    current = client.get(f"/api/v1/tasks/{task['id']}", headers=h.auth(team["tester_token"]))
    assert current.json()["lifecycle_status"] == "blocked"


def test_roles_cross_project_and_review_detail_boundaries(client):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    for token in (
        team["developer_token"],
        team["worker_token"],
        team["agent_token"],
    ):
        response = post_review(client, token, task, attempt, f"role-{token[:4]}")
        assert response.status_code == 403, response.text

    lead_token, lead = h.create_actor(
        client, team["governor_token"], "ProjectLead", "developer"
    )
    h.add_member(client, team["governor_token"], team["project"]["id"], lead["id"], "project_lead")
    assert post_review(client, lead_token, task, attempt, "role-lead").status_code == 403

    outsider_token, _ = h.create_actor(
        client, team["governor_token"], "OutsiderTester", "tester"
    )
    assert (
        client.get(
            f"/api/v1/tasks/{task['id']}/acceptance-reviews",
            headers=h.auth(outsider_token),
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/tasks/{task['id']}/merge-gate-check",
            json={"expected_revision_no": 1, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
            headers=h.auth(outsider_token),
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/tasks/{uuid4()}/acceptance-reviews",
            headers=h.auth(team["tester_token"]),
        ).status_code
        == 404
    )

    passed = post_review(client, team["tester_token"], task, attempt, "boundary-pass")
    assert passed.status_code == 200
    review_id = passed.json()["review"]["review_id"]
    assert (
        client.get(
            f"/api/v1/acceptance-reviews/{review_id}",
            headers=h.auth(outsider_token),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/acceptance-reviews/{uuid4()}",
            headers=h.auth(team["tester_token"]),
        ).status_code
        == 404
    )


def test_self_acceptance_rejected_and_audited(client):
    team = h.setup_team(client)
    task, attempt = prepare(
        client, team, key="self", creator_token=team["governor_token"]
    )
    response = post_review(
        client, team["governor_token"], task, attempt, "self-review"
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "self_acceptance_forbidden"
    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["governor_token"]),
    )
    assert listed.json()["items"] == []
    audit = client.get(
        "/api/v1/audit",
        params={"project_id": team["project"]["id"], "object_type": "task", "object_id": task["id"]},
        headers=h.auth(team["governor_token"]),
    )
    assert any(item["action"] == "acceptance.self_review_rejected" for item in audit.json())


def test_secret_oral_summary_and_sha_rejections(client):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    secret = "sk-" + "A" * 24
    secret_response = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "secret",
        command_list=commands(output=f"result: {secret}"),
    )
    assert secret_response.status_code == 422
    assert secret_response.json()["error"]["code"] == "secret_detected"
    audit = client.get(
        "/api/v1/audit",
        params={"project_id": team["project"]["id"], "object_type": "task", "object_id": task["id"]},
        headers=h.auth(team["governor_token"]),
    )
    assert any(item["action"] == "acceptance.secret_rejected" for item in audit.json())
    assert all(secret not in str(item.get("payload", {})) for item in audit.json())

    vague_command = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "vague-command",
        command_list=commands(output="通过"),
    )
    assert vague_command.status_code == 422
    assert vague_command.json()["error"]["code"] == "evidence_insufficient"

    vague_output = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "vague-output",
        command_list=commands(output="ok"),
    )
    assert vague_output.status_code == 422
    assert vague_output.json()["error"]["code"] == "evidence_insufficient"

    short_sha = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "short-sha",
        base_sha="a" * 39,
    )
    assert short_sha.status_code == 422
    assert short_sha.json()["error"]["code"] == "invalid_sha"

    upper_sha = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "upper-sha",
        head_sha="B" * 40,
    )
    assert upper_sha.status_code == 422
    assert upper_sha.json()["error"]["code"] == "invalid_sha"

    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.json()["items"] == []


def test_idempotency_duplicate_and_unrelated_integrity(client, db_url):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    first = post_review(client, team["tester_token"], task, attempt, "idem")
    assert first.status_code == 200, first.text
    review_id = first.json()["review"]["review_id"]
    replay = post_review(client, team["tester_token"], task, attempt, "idem")
    assert replay.status_code == 200
    assert replay.json()["review"]["review_id"] == review_id
    conflict = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "idem",
        head_sha=HEAD_REWORK,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute(
            "UPDATE tasks SET lifecycle_status='testing', test_status='running' WHERE id=?",
            (task["id"],),
        )
        connection.commit()

    duplicate = post_review(
        client, team["tester_token"], task, attempt, "idem-other-key"
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_acceptance_review"

    service = client.app.state.service
    actor = service.authenticate(team["tester_token"])
    scope = f"acceptance.review:{team['project']['id']}:{actor.actor_id}:{task['id']}"
    request_payload = {
        "task_id": task["id"],
        "actor_id": actor.actor_id,
        "payload": review_body(task, attempt),
    }
    unrelated = SQLAlchemyIntegrityError(
        "stmt", {}, sqlite3.IntegrityError("UNIQUE constraint failed: tasks.id")
    )
    with pytest.raises(SQLAlchemyIntegrityError):
        xingbu._recover_integrity(
            service, actor, task["id"], scope, "other-key", request_payload, unrelated
        )

    missing_idempotency = SQLAlchemyIntegrityError(
        "stmt", {}, sqlite3.IntegrityError(xingbu.IDEMPOTENCY_UNIQUE)
    )
    with pytest.raises(SQLAlchemyIntegrityError):
        xingbu._recover_integrity(
            service, actor, task["id"], scope, "missing-key", request_payload, missing_idempotency
        )


def test_gate_denials_collect_reasons(client):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    no_review = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 1, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
        headers=h.auth(team["developer_token"]),
    )
    assert no_review.status_code == 200
    codes = {item["code"] for item in no_review.json()["reasons"]}
    assert {"task_blocked", "missing_xingbu_acceptance"} <= codes

    failed = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "gate-fail",
        verdict="failed",
        command_list=commands(exit_code=1, output="1 failed, 24 passed"),
        failure_reason="gate failure",
    )
    assert failed.status_code == 200
    task = failed.json()["task"]
    denied = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 1, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
        headers=h.auth(team["developer_token"]),
    )
    assert denied.status_code == 200
    codes = {item["code"] for item in denied.json()["reasons"]}
    assert {"task_blocked", "latest_review_not_passed"} <= codes

    task, attempt = rework(client, team, task, "gate-rework")
    passed = post_review(
        client, team["tester_token"], task, attempt, "gate-pass", head_sha=HEAD_REWORK
    )
    assert passed.status_code == 200
    mismatch = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 1, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
        headers=h.auth(team["developer_token"]),
    )
    assert mismatch.status_code == 200
    assert mismatch.json()["allowed"] is False
    assert "sha_mismatch" in {item["code"] for item in mismatch.json()["reasons"]}


def test_gate_stale_revision_still_evaluates_current_review(client):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    failed = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "stale-fail",
        verdict="failed",
        command_list=commands(exit_code=1, output="1 failed, 24 passed"),
        failure_reason="stale failure",
    )
    assert failed.status_code == 200
    task = failed.json()["task"]
    stale_failed = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 2, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
        headers=h.auth(team["developer_token"]),
    )
    assert stale_failed.status_code == 200
    failed_codes = {item["code"] for item in stale_failed.json()["reasons"]}
    assert {"stale_revision", "task_blocked", "latest_review_not_passed"} <= failed_codes
    assert "missing_xingbu_acceptance" not in failed_codes

    task, attempt = rework(client, team, task, "stale-rework")
    passed = post_review(
        client, team["tester_token"], task, attempt, "stale-pass", head_sha=HEAD_REWORK
    )
    assert passed.status_code == 200
    task = passed.json()["task"]
    stale_passed = client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={"expected_revision_no": 2, "base_sha": BASE_SHA, "head_sha": HEAD_PASS},
        headers=h.auth(team["developer_token"]),
    )
    assert stale_passed.status_code == 200
    passed_codes = {item["code"] for item in stale_passed.json()["reasons"]}
    assert {"stale_revision", "sha_mismatch"} <= passed_codes
    assert "missing_xingbu_acceptance" not in passed_codes


def test_self_acceptance_precedes_budget_seal(client):
    team = h.setup_team(client)
    task, attempt = prepare(
        client, team, key="self-budget", creator_token=team["governor_token"]
    )
    for index, head in enumerate((HEAD_PASS, HEAD_REWORK, HEAD_THIRD), start=1):
        if index > 1:
            task, attempt = rework(client, team, task, f"self-budget-rework-{index}")
        failed = post_review(
            client,
            team["tester_token"],
            task,
            attempt,
            f"self-budget-fail-{index}",
            verdict="failed",
            head_sha=head,
            command_list=commands(exit_code=1, output=f"self budget failure {index}"),
            failure_reason=f"self budget failure {index}",
        )
        assert failed.status_code == 200
        task = failed.json()["task"]
    assert task["lifecycle_status"] == "blocked"

    service = client.app.state.service
    governor = service.authenticate(team["governor_token"])
    before_events = service.list_task_events(governor, task["id"])
    before_budget = sum(
        item["event_type"] == "rework.budget_exhausted" for item in before_events
    )

    task = h.transition(
        client, team["developer_token"], task, "reopen", "blocked", "self-budget-reopen"
    )
    lease = h.execution_lease(client, team, task, team["project"]["id"], "self-budget-fourth")
    task = h.transition(
        client, team["worker_token"], task, "start_execution", "ready", "self-budget-fourth-start"
    )
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", "self-budget-fourth-exec"
    )
    task = h.transition(
        client, team["tester_token"], task, "start_test", "awaiting_test", "self-budget-fourth-test"
    )
    self_review = post_review(
        client,
        team["governor_token"],
        task,
        lease["attempt"]["id"],
        "self-budget-fourth",
        head_sha=HEAD_FOURTH,
    )
    assert self_review.status_code == 403
    assert self_review.json()["error"]["code"] == "self_acceptance_forbidden"

    current = client.get(f"/api/v1/tasks/{task['id']}", headers=h.auth(team["tester_token"]))
    assert current.json()["lifecycle_status"] == "testing"
    after_events = service.list_task_events(governor, task["id"])
    after_budget = sum(
        item["event_type"] == "rework.budget_exhausted" for item in after_events
    )
    assert after_budget == before_budget
    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["tester_token"]),
    )
    assert len(listed.json()["items"]) == 3


def test_branch_leading_slash_rejected(client):
    team = h.setup_team(client)
    task, attempt = prepare(client, team)
    response = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "branch-leading-slash",
        branch_name="/feat/s2",
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.json()["items"] == []