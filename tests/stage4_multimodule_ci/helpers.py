"""Shared helpers for stage 4 multimodule CI tests (never named test*)."""

import contextlib
import hashlib
import json
import sqlite3
from pathlib import Path

from tests.stage1 import test_ledger as h

BASE = "1" * 40
HEAD = "2" * 40
HEAD2 = "3" * 40
MERGE = "4" * 40
EVID = "5" * 64
FAIL_EVID = "6" * 64
ROOT = Path(__file__).resolve().parents[2]


def team(client):
    return h.setup_team(client)


def extra_tester(client, team_row, key):
    token, actor = h.create_actor(
        client, team_row["governor_token"], f"Tester-{key}", "tester"
    )
    h.add_member(
        client,
        team_row["governor_token"],
        team_row["project"]["id"],
        actor["id"],
        "tester",
    )
    return {"token": token, "actor": actor}


def post(client, token, path, body, key=None):
    headers = dict(h.auth(token))
    if key:
        headers["Idempotency-Key"] = key
    return client.post(path, json=body, headers=headers)


def patch(client, token, path, body, key=None):
    headers = dict(h.auth(token))
    if key:
        headers["Idempotency-Key"] = key
    return client.patch(path, json=body, headers=headers)


def delete(client, token, path, key=None):
    headers = dict(h.auth(token))
    if key:
        headers["Idempotency-Key"] = key
    return client.request("DELETE", path, headers=headers)


def create_rule(
    client,
    team_row,
    key,
    *,
    module_key="control-plane",
    prefixes=("control_plane/",),
    checks=("unit",),
    layers=("security",),
    tier="M2",
):
    return post(
        client,
        team_row["developer_token"],
        f"/api/v1/projects/{team_row['project']['id']}/module-rules",
        {
            "module_key": module_key,
            "path_prefixes": list(prefixes),
            "required_ci_checks": list(checks),
            "required_review_layers": list(layers),
            "min_merge_tier": tier,
        },
        f"rule-{key}",
    )


def testing_task(
    client,
    team_row,
    key,
    *,
    changed_files=("control_plane/service.py",),
    head=HEAD,
    submitter="developer_token",
):
    task = h.create_task(
        client,
        team_row["developer_token"],
        team_row["project"]["id"],
        key=f"{key}-task",
        title=key,
    )["task"]
    task = h.transition(
        client, team_row["developer_token"], task, "ready", "draft", f"{key}-ready"
    )
    lease = h.execution_lease(
        client, team_row, task, team_row["project"]["id"], key
    )
    task = h.transition(
        client,
        team_row["worker_token"],
        task,
        "start_execution",
        "ready",
        f"{key}-start",
    )
    task = h.transition(
        client,
        team_row["worker_token"],
        task,
        "execution_succeeded",
        "running",
        f"{key}-exec",
    )
    task = h.transition(
        client, team_row["tester_token"], task, "start_test", "awaiting_test", f"{key}-test"
    )
    response = post(
        client,
        team_row[submitter],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": lease["attempt"]["id"],
            "base_sha": BASE,
            "head_sha": head,
            "branch_name": f"feat/{key}",
            "worktree_ref": f".runtime/worktrees/{key}",
            "changed_files": list(changed_files),
            "diff_summary": f"stage4 {key} delivery evidence",
        },
        f"{key}-delivery",
    )
    assert response.status_code == 200, response.text
    return task, response.json()["delivery"], lease["attempt"]["id"]


def command_list():
    return [
        {
            "command": "python -m pytest tests/stage4_multimodule_ci -q",
            "working_dir": ".",
            "exit_code": 0,
            "output_summary": "multimodule CI suite passed cleanly",
            "env_summary": "Python 3.14 / temp SQLite",
            "started_at": "2026-11-24T00:00:00+00:00",
            "finished_at": "2026-11-24T00:01:00+00:00",
        }
    ]


def review(
    client,
    team_row,
    task,
    attempt_id,
    key,
    *,
    head=HEAD,
    token=None,
    verdict="passed",
    failure_reason="",
):
    return post(
        client,
        token or team_row["tester_token"],
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": BASE,
            "head_sha": head,
            "branch_name": "feat/stage4",
            "verdict": verdict,
            "commands": command_list(),
            "failure_reason": failure_reason,
        },
        f"{key}-review",
    )


def record_ci(
    client,
    token,
    delivery_id,
    key,
    *,
    name="unit",
    status="passed",
    exit_code=0,
    head=HEAD,
):
    body = {
        "head_sha": head,
        "check_name": name,
        "status": status,
        "exit_code": None if status == "pending" else exit_code,
        "evidence_sha256": FAIL_EVID if status == "failed" else EVID,
        "run_ref": f"local/{key}",
    }
    return post(
        client,
        token,
        f"/api/v1/git-deliveries/{delivery_id}/ci-checks",
        body,
        f"{key}-ci",
    )


def layer(
    client,
    token,
    review_id,
    layer_name,
    key,
    *,
    head=HEAD,
    verdict="passed",
    failure_reason="",
):
    return post(
        client,
        token,
        f"/api/v1/acceptance-reviews/{review_id}/layers",
        {
            "layer": layer_name,
            "verdict": verdict,
            "head_sha": head,
            "evidence_sha256": FAIL_EVID if verdict == "failed" else EVID,
            "failure_reason": failure_reason,
        },
        f"{key}-layer",
    )


def m3_approval(client, token, task, delivery, key, *, head=HEAD):
    return post(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/m3-approvals",
        {
            "expected_revision_no": task["current_revision_no"],
            "delivery_id": delivery["delivery_id"],
            "head_sha": head,
            "approval_ref": f"owner-{key}",
        },
        f"{key}-m3",
    )


def merge(
    client, token, task, delivery, review_id, key, *, level="M1", head=HEAD, **overrides
):
    body = {
        "expected_revision_no": task["current_revision_no"],
        "delivery_id": delivery["delivery_id"],
        "merge_level": level,
        "target_branch": "main",
        "expected_base_sha": BASE,
        "head_sha": head,
        "merge_sha": MERGE,
        "xingbu_review_ref": review_id,
        "xingbu_verdict": "passed",
        "ci_check_summary": "module CI checks and review layers passed",
    }
    body.update(overrides)
    return post(
        client, token, f"/api/v1/tasks/{task['id']}/merge-records", body, f"{key}-merge"
    )


def gate(client, token, task, *, head=HEAD):
    return post(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        {
            "expected_revision_no": task["current_revision_no"],
            "base_sha": BASE,
            "head_sha": head,
        },
        None,
    )


def reason_codes(response):
    return [item["code"] for item in response.json().get("reasons", [])]


def db_path(db_url):
    return Path(db_url.removeprefix("sqlite:///"))


def count(db_url, table, where="1=1", params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {where}", params
        ).fetchone()[0]


def snapshot(db_url, delivery_id):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM delivery_module_snapshots WHERE delivery_id=?",
            (delivery_id,),
        ).fetchone()
    if row is None:
        return None
    return {
        "matched_modules": json.loads(row["matched_modules_json"]),
        "required_ci_checks": json.loads(row["required_ci_checks_json"]),
        "required_review_layers": json.loads(row["required_review_layers_json"]),
        "min_merge_tier": row["min_merge_tier"],
        "head_sha": row["head_sha"],
    }


def table_names(db_url):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }


def trigger_names(db_url):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }


def migration_checksums(db_url):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT version, checksum FROM schema_migrations"
            )
        }


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def merge_row(db_url, task_id):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(
            "SELECT * FROM merge_records WHERE task_id=?", (task_id,)
        ).fetchone()


def audit_payloads(db_url, action, object_id):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        rows = connection.execute(
            "SELECT payload_json FROM audit_events WHERE action=? AND object_id=? ORDER BY id",
            (action, object_id),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def clone_review(db_url, source_review_id, new_review_id, new_layer_id, head, reviewer_id):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        connection.execute(
            """
            INSERT INTO acceptance_reviews (
                id, project_id, task_id, revision_id, revision_no, attempt_id,
                base_sha, head_sha, branch_name, reviewer_actor_id,
                developer_actor_id, verdict, commands_json, failure_reason,
                rework_round, max_rework_rounds, evidence_sha256,
                idempotency_key, created_at
            )
            SELECT ?, project_id, task_id, revision_id, revision_no, attempt_id,
                   base_sha, ?, branch_name, ?,
                   developer_actor_id, verdict, commands_json, failure_reason,
                   rework_round, max_rework_rounds, evidence_sha256,
                   idempotency_key || '-clone', '2099-01-01T00:00:00+00:00'
            FROM acceptance_reviews WHERE id=?
            """,
            (new_review_id, head, reviewer_id, source_review_id),
        )
        connection.execute(
            """
            INSERT INTO review_layer_results (
                id, project_id, task_id, revision_id, revision_no, review_id,
                layer, verdict, head_sha, reviewer_actor_id, evidence_sha256,
                failure_reason, created_at
            )
            SELECT ? || '-' || layer, project_id, task_id, revision_id, revision_no, ?,
                   layer, verdict, ?, ?, evidence_sha256,
                   failure_reason, '2099-01-01T00:00:00+00:00'
            FROM review_layer_results WHERE review_id=?
            """,
            (new_layer_id, new_review_id, head, reviewer_id, source_review_id),
        )
        connection.commit()