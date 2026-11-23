import contextlib
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError as SQLAlchemyIntegrityError

from control_plane import admission
from tests.stage1 import test_ledger as h

ROOT = Path(__file__).resolve().parents[2]
SECRET = "sk-" + "A" * 24
DOC_SHA = "c" * 64


def channel_body(
    name,
    *,
    tier="D1",
    quota="available",
    remaining=10,
    approved=True,
    status="active",
    license_mode="free_local",
    channel_type="cli",
    provider="local-cli",
):
    return {
        "name": name,
        "channel_type": channel_type,
        "provider": provider,
        "model_tier": tier,
        "license_mode": license_mode,
        "quota_status": quota,
        "remaining_units": remaining,
        "owner_approved": approved,
        "status": status,
    }


def create_channel(client, team, key, project_id=None, **kwargs):
    response = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{project_id or team['project']['id']}/channels",
        channel_body(key, **kwargs),
        f"channel-{key}",
    )
    assert response.status_code == 200, response.text
    return response.json()["channel"]


def create_task(client, token, project_id, key):
    return h.create_task(client, token, project_id, key=f"{key}-task", title=key)["task"]


def ready_task(client, team, key, project_id=None):
    task = create_task(
        client, team["developer_token"], project_id or team["project"]["id"], key
    )
    return h.transition(client, team["developer_token"], task, "ready", "draft", f"{key}-ready")


def decide(client, token, task, key, expected_revision_no=1):
    return h.post_auth(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/admission-decisions",
        {"expected_revision_no": expected_revision_no},
        f"admission-{key}",
    )


def sub_prd_body(task, **overrides):
    body = {
        "expected_revision_no": task["current_revision_no"],
        "core_ids": ["CORE-006", "CORE-014"],
        "goal": "实现合法渠道准入与兵部调度门禁",
        "non_goals": ["不接真实模型", "不执行付费调用"],
        "inherited_constraints": ["不新增角色", "不改 001-003"],
        "acceptance_criteria": ["无 Worker 时门禁拒绝"],
        "doc_path": "docs/plans/stage2-s3-admission-dispatch-sub-prd.md",
        "doc_sha256": DOC_SHA,
    }
    body.update(overrides)
    return body


def register_sub_prd(client, team, task, key, token=None, **overrides):
    return h.post_auth(
        client,
        token or team["developer_token"],
        f"/api/v1/tasks/{task['id']}/sub-prd-admissions",
        sub_prd_body(task, **overrides),
        f"subprd-{key}",
    )


def seed_worker_history(client, team, key="seed"):
    task = create_task(client, team["developer_token"], team["project"]["id"], key)
    task = h.transition(client, team["developer_token"], task, "ready", "draft", f"{key}-ready")
    lease = h.execution_lease(client, team, task, team["project"]["id"], key)
    task = h.transition(client, team["worker_token"], task, "start_execution", "ready", f"{key}-start")
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", f"{key}-exec"
    )
    return lease["lease"]["worker_id"], lease["lease"]["worker_instance_id"]


def gate(client, token, task, worker_id=None, expected=1):
    body = {"expected_revision_no": expected}
    if worker_id is not None:
        body["worker_id"] = worker_id
    return client.post(
        f"/api/v1/tasks/{task['id']}/dispatch-gate-check",
        json=body,
        headers=h.auth(token),
    )


def test_a02_channel_crud_sorting_update_and_stale_revision(client):
    team = h.setup_team(client)
    channel_d2 = create_channel(client, team, "d2", tier="D2")
    channel_d1 = create_channel(client, team, "d1", tier="D1")
    listed = client.get(
        f"/api/v1/projects/{team['project']['id']}/channels",
        headers=h.auth(team["developer_token"]),
    )
    assert listed.status_code == 200
    assert {item["channel_id"] for item in listed.json()["items"]} == {
        channel_d1["channel_id"],
        channel_d2["channel_id"],
    }
    direct = client.get(
        f"/api/v1/channels/{channel_d1['channel_id']}",
        headers=h.auth(team["tester_token"]),
    )
    assert direct.status_code == 200

    task = ready_task(client, team, "admission-sort")
    admitted = decide(client, team["developer_token"], task, "sort")
    assert admitted.status_code == 200, admitted.text
    decision = admitted.json()["decision"]
    assert decision["decision"] == "admitted"
    assert decision["selected_channel_id"] == channel_d1["channel_id"]
    assert decision["candidate_channel_ids"][0] == channel_d1["channel_id"]

    stale = decide(client, team["developer_token"], task, "stale", expected_revision_no=2)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_revision"

    updated = client.patch(
        f"/api/v1/channels/{channel_d1['channel_id']}",
        json={"expected_version": 1, "quota_status": "exhausted", "remaining_units": 0},
        headers={**h.auth(team["developer_token"]), "Idempotency-Key": "channel-update-1"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["channel"]["version"] == 2
    conflict = client.patch(
        f"/api/v1/channels/{channel_d1['channel_id']}",
        json={"expected_version": 1, "quota_status": "available", "remaining_units": 5},
        headers={**h.auth(team["developer_token"]), "Idempotency-Key": "channel-update-2"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "version_conflict"

    next_decision = decide(client, team["developer_token"], task, "after-update")
    assert next_decision.status_code == 200
    assert next_decision.json()["decision"]["selected_channel_id"] == channel_d2["channel_id"]


def test_a02_waiting_reasons_independent_and_no_active_tier(client):
    team = h.setup_team(client)
    create_channel(client, team, "unapproved", approved=False)
    create_channel(client, team, "exhausted", quota="exhausted", remaining=0)
    create_channel(client, team, "unknown-quota", quota="unknown", remaining=None)
    create_channel(client, team, "unknown-license", license_mode="unknown")
    task = ready_task(client, team, "waiting")
    response = decide(client, team["developer_token"], task, "waiting")
    assert response.status_code == 200
    decision = response.json()["decision"]
    assert decision["decision"] == "waiting_quota"
    assert decision["reason_code"] == "channel_unapproved"
    assert {"channel_unapproved", "quota_exhausted", "quota_unknown", "license_unknown"} <= set(
        decision["reason_codes"]
    )

    empty_project = h.create_project(client, team["governor_token"], "S3 Empty")
    h.add_member(
        client,
        team["governor_token"],
        empty_project["id"],
        team["developer"]["id"],
        "developer",
    )
    empty_task = ready_task(client, team, "empty-project", project_id=empty_project["id"])
    no_active = decide(client, team["developer_token"], empty_task, "no-active")
    assert no_active.status_code == 200
    assert no_active.json()["decision"]["reason_code"] == "no_active_channel"

    create_channel(client, team, "d3-only", project_id=empty_project["id"], tier="D3")
    tier_task = ready_task(client, team, "tier-only", project_id=empty_project["id"])
    tier = decide(client, team["developer_token"], tier_task, "tier-only")
    assert tier.status_code == 200
    assert "tier_mismatch" in tier.json()["decision"]["reason_codes"]


def test_a04_subprd_validation_list_detail_and_immutability(client, db_url):
    team = h.setup_team(client)
    task = ready_task(client, team, "subprd")
    invalid_core = register_sub_prd(client, team, task, "bad-core", core_ids=["CORE-999"])
    assert invalid_core.status_code == 422
    assert invalid_core.json()["error"]["code"] == "invalid_core_id"
    invalid_path = register_sub_prd(client, team, task, "bad-path", doc_path="/abs/path.md")
    assert invalid_path.status_code == 422
    assert invalid_path.json()["error"]["code"] == "invalid_doc_path"
    invalid_hash = register_sub_prd(client, team, task, "bad-hash", doc_sha256="C" * 64)
    assert invalid_hash.status_code == 422
    assert invalid_hash.json()["error"]["code"] == "invalid_doc_sha256"
    vague = register_sub_prd(client, team, task, "vague", goal="ok")
    assert vague.status_code == 422
    assert vague.json()["error"]["code"] == "evidence_insufficient"
    secret = register_sub_prd(client, team, task, "secret", goal=SECRET + " goal long")
    assert secret.status_code == 422
    assert secret.json()["error"]["code"] == "secret_detected"

    valid = register_sub_prd(client, team, task, "good")
    assert valid.status_code == 200, valid.text
    admission_id = valid.json()["admission"]["admission_id"]
    listed = client.get(
        f"/api/v1/tasks/{task['id']}/sub-prd-admissions",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.status_code == 200 and len(listed.json()["items"]) == 1
    detail = client.get(
        f"/api/v1/sub-prd-admissions/{admission_id}",
        headers=h.auth(team["tester_token"]),
    )
    assert detail.status_code == 200

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE sub_prd_admissions SET goal='changed' WHERE id=?", (admission_id,)
            )
            connection.commit()
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM sub_prd_admissions WHERE id=?", (admission_id,))
            connection.commit()


def test_a03_gate_allowed_stale_and_task_state(client):
    team = h.setup_team(client)
    worker_id, _ = seed_worker_history(client, team)
    task = ready_task(client, team, "gate")
    create_channel(client, team, "gate-channel")
    assert decide(client, team["developer_token"], task, "gate").status_code == 200
    assert register_sub_prd(client, team, task, "gate").status_code == 200

    allowed = gate(client, team["tester_token"], task, worker_id=worker_id)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["allowed"] is True
    current = client.get(f"/api/v1/tasks/{task['id']}", headers=h.auth(team["tester_token"]))
    assert current.json()["lifecycle_status"] == "ready"

    stale = gate(client, team["tester_token"], task, expected=2)
    assert stale.status_code == 200
    codes = {item["code"] for item in stale.json()["reasons"]}
    assert "stale_revision" in codes
    assert "missing_admission" not in codes
    assert "missing_sub_prd" not in codes


def test_a03_worker_visibility_instance_pause_and_resource(client, db_url):
    team = h.setup_team(client)
    task = ready_task(client, team, "worker")
    create_channel(client, team, "worker-channel")
    assert decide(client, team["developer_token"], task, "worker").status_code == 200
    assert register_sub_prd(client, team, task, "worker").status_code == 200
    invisible = gate(client, team["tester_token"], task, worker_id="WRK-does-not-exist")
    assert invisible.status_code == 200
    assert invisible.json()["reasons"][0]["code"] == "worker_unavailable"

    no_history = gate(client, team["tester_token"], task)
    assert no_history.status_code == 200
    assert "worker_unavailable" in {item["code"] for item in no_history.json()["reasons"]}

    worker_id, instance_id = seed_worker_history(client, team, "pause")
    paused = client.post(
        f"/api/v1/worker-instances/{instance_id}/pause",
        headers={**h.auth(team["worker_token"]), "Idempotency-Key": "pause-instance"},
    )
    assert paused.status_code == 200, paused.text
    paused_gate = gate(client, team["tester_token"], task, worker_id=worker_id)
    assert paused_gate.status_code == 200
    assert paused_gate.json()["reasons"][0]["code"] == "worker_paused"

    resumed = client.post(
        f"/api/v1/worker-instances/{instance_id}/resume",
        headers={**h.auth(team["worker_token"]), "Idempotency-Key": "resume-instance"},
    )
    assert resumed.status_code == 200, resumed.text

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute(
            "UPDATE workers SET resource_limits_json=? WHERE id=?",
            ('{"cpu_percent": 80}', worker_id),
        )
        connection.commit()
    resource_gate = gate(client, team["tester_token"], task, worker_id=worker_id)
    assert resource_gate.status_code == 200
    assert resource_gate.json()["reasons"][0]["code"] == "worker_resource_limit_exceeded"


def test_roles_cross_project_and_object_404(client):
    team = h.setup_team(client)
    channel = create_channel(client, team, "role-channel")
    task = ready_task(client, team, "roles")
    assert decide(client, team["developer_token"], task, "roles").status_code == 200
    assert register_sub_prd(client, team, task, "roles").status_code == 200

    for token in (team["tester_token"], team["worker_token"], team["agent_token"]):
        response = h.post_auth(
            client,
            token,
            f"/api/v1/projects/{team['project']['id']}/channels",
            channel_body(f"forbidden-{token[:4]}"),
            f"forbidden-{token[:4]}",
        )
        assert response.status_code == 403
    assert decide(client, team["tester_token"], task, "tester-decide").status_code == 403
    assert register_sub_prd(
        client, team, task, "tester-subprd", token=team["tester_token"]
    ).status_code == 403

    outsider_token, _ = h.create_actor(
        client, team["governor_token"], "Outsider", "tester"
    )
    assert (
        client.get(
            f"/api/v1/projects/{team['project']['id']}/channels",
            headers=h.auth(outsider_token),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/channels/{channel['channel_id']}",
            headers=h.auth(outsider_token),
        ).status_code
        == 404
    )
    assert decide(client, outsider_token, task, "outsider").status_code == 403
    assert (
        client.get(
            f"/api/v1/tasks/{task['id']}/admission-decisions",
            headers=h.auth(outsider_token),
        ).status_code
        == 403
    )
    assert gate(client, outsider_token, task).status_code == 403

    admissions = client.get(
        f"/api/v1/tasks/{task['id']}/admission-decisions",
        headers=h.auth(team["governor_token"]),
    ).json()
    decision_id = admissions["items"][0]["decision_id"]
    sub_prds = client.get(
        f"/api/v1/tasks/{task['id']}/sub-prd-admissions",
        headers=h.auth(team["governor_token"]),
    ).json()
    sub_id = sub_prds["items"][0]["admission_id"]
    assert client.get(
        f"/api/v1/admission-decisions/{decision_id}", headers=h.auth(outsider_token)
    ).status_code == 404
    assert client.get(
        f"/api/v1/sub-prd-admissions/{sub_id}", headers=h.auth(outsider_token)
    ).status_code == 404


def test_secret_quota_and_idempotency_recovery(client):
    team = h.setup_team(client)
    secret_channel = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        channel_body("secret-provider", provider=SECRET + " local"),
        "secret-channel",
    )
    assert secret_channel.status_code == 422
    assert secret_channel.json()["error"]["code"] == "secret_detected"
    listed = client.get(
        f"/api/v1/projects/{team['project']['id']}/channels",
        headers=h.auth(team["developer_token"]),
    )
    assert listed.json()["items"] == []

    bad_quota = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        channel_body("bad-quota", quota="available", remaining=0),
        "bad-quota",
    )
    assert bad_quota.status_code == 422
    assert bad_quota.json()["error"]["code"] == "validation_error"

    body = channel_body("idem-channel")
    first = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        body,
        "idem-channel",
    )
    assert first.status_code == 200
    replay = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        body,
        "idem-channel",
    )
    assert replay.status_code == 200
    assert replay.json()["channel"]["channel_id"] == first.json()["channel"]["channel_id"]
    conflict = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        channel_body("other-channel"),
        "idem-channel",
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    task = ready_task(client, team, "idem-admission")
    admission_first = decide(client, team["developer_token"], task, "idem")
    admission_replay = decide(client, team["developer_token"], task, "idem")
    assert admission_first.status_code == 200
    assert admission_replay.status_code == 200
    assert (
        admission_first.json()["decision"]["decision_id"]
        == admission_replay.json()["decision"]["decision_id"]
    )

    service = client.app.state.service
    actor = service.authenticate(team["developer_token"])
    scope = f"channel.create:{team['project']['id']}:{team['developer']['id']}"
    missing = SQLAlchemyIntegrityError(
        "stmt", {}, sqlite3.IntegrityError(admission.IDEMPOTENCY_UNIQUE)
    )
    with pytest.raises(SQLAlchemyIntegrityError):
        admission._recover_idempotency(
            service,
            actor,
            team["project"]["id"],
            "channel.create",
            scope,
            "missing-key",
            {"project_id": team["project"]["id"], "actor_id": actor.actor_id, "payload": {}},
            missing,
        )
    unrelated = SQLAlchemyIntegrityError(
        "stmt", {}, sqlite3.IntegrityError("UNIQUE constraint failed: tasks.id")
    )
    with pytest.raises(SQLAlchemyIntegrityError):
        admission._recover_idempotency(
            service,
            actor,
            team["project"]["id"],
            "channel.create",
            scope,
            "unrelated",
            {},
            unrelated,
        )


def test_gate_active_lease_and_dynamic_migration(client):
    team = h.setup_team(client)
    worker_id, _ = seed_worker_history(client, team, "lease")
    task = ready_task(client, team, "active-lease")
    create_channel(client, team, "lease-channel")
    assert decide(client, team["developer_token"], task, "lease").status_code == 200
    assert register_sub_prd(client, team, task, "lease").status_code == 200
    lease = h.execution_lease(client, team, task, team["project"]["id"], "lease2")
    active = gate(client, team["tester_token"], task, worker_id=lease["lease"]["worker_id"])
    assert active.status_code == 200
    assert "active_lease_conflict" in {item["code"] for item in active.json()["reasons"]}

    health = client.get("/health").json()
    migration_files = sorted((ROOT / "migrations").glob("*.sql"))
    assert health["migrations"] == len(migration_files)
    assert health["schema_version"] == migration_files[-1].stem


def test_worker_resource_exceeded_not_paused_and_healthy_pool(client):
    team = h.setup_team(client)
    task = ready_task(client, team, "overlimit")
    create_channel(client, team, "overlimit-channel")
    assert decide(client, team["developer_token"], task, "overlimit").status_code == 200
    assert register_sub_prd(client, team, task, "overlimit").status_code == 200

    worker1, instance1 = seed_worker_history(client, team, "overlimit-1")
    heartbeat = h.post_auth(
        client,
        team["worker_token"],
        f"/api/v1/worker-instances/{instance1}/heartbeats",
        {
            "status": "online",
            "metrics": {"cpu_percent": 100, "memory_mb": 100, "disk_used_mb": 100},
        },
        "overlimit-beat",
    )
    assert heartbeat.status_code == 200, heartbeat.text
    instance = client.get(
        f"/api/v1/worker-instances/{instance1}", headers=h.auth(team["worker_token"])
    )
    assert instance.json()["status"] == "resource_exceeded"
    worker_state = client.get(
        f"/api/v1/workers/{worker1}", headers=h.auth(team["worker_token"])
    )
    assert worker_state.json()["status"] == "paused"

    rejected = gate(client, team["tester_token"], task, worker_id=worker1)
    assert rejected.status_code == 200
    codes = {item["code"] for item in rejected.json()["reasons"]}
    assert "worker_resource_limit_exceeded" in codes
    assert "worker_paused" not in codes

    seed_worker_history(client, team, "overlimit-2")
    pooled = gate(client, team["tester_token"], task)
    assert pooled.status_code == 200
    pooled_codes = {item["code"] for item in pooled.json()["reasons"]}
    assert not pooled_codes & {
        "worker_unavailable",
        "worker_paused",
        "worker_resource_limit_exceeded",
    }


def test_quota_exhausted_requires_explicit_zero_units(client):
    team = h.setup_team(client)
    bad_create = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        channel_body("exhausted-null", quota="exhausted", remaining=None),
        "exhausted-null",
    )
    assert bad_create.status_code == 422
    assert bad_create.json()["error"]["code"] == "validation_error"

    good_create = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        channel_body("exhausted-zero", quota="exhausted", remaining=0),
        "exhausted-zero",
    )
    assert good_create.status_code == 200, good_create.text

    channel = create_channel(client, team, "quota-update")
    bad_update = client.patch(
        f"/api/v1/channels/{channel['channel_id']}",
        json={"expected_version": 1, "quota_status": "exhausted", "remaining_units": None},
        headers={**h.auth(team["developer_token"]), "Idempotency-Key": "quota-null-update"},
    )
    assert bad_update.status_code == 422
    assert bad_update.json()["error"]["code"] == "validation_error"

    good_update = client.patch(
        f"/api/v1/channels/{channel['channel_id']}",
        json={"expected_version": 1, "quota_status": "exhausted", "remaining_units": 0},
        headers={**h.auth(team["developer_token"]), "Idempotency-Key": "quota-zero-update"},
    )
    assert good_update.status_code == 200, good_update.text
    assert good_update.json()["channel"]["version"] == 2