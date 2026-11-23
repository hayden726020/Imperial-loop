def _transition(env, attempt_id, lease_id, epoch, expected, target, key):
    return env.api.post(
        f"/api/v1/attempts/{attempt_id}/transitions",
        token=env.service_token,
        body={"expected_status": expected, "status": target, "evidence": {}},
        key=key,
        headers={"X-Lease-Id": lease_id, "X-Lease-Epoch": str(epoch)},
    )


def test_lease_acquire_creates_attempt_and_blocks_second_lease(env):
    env.register_instance()
    payload = env.acquire()
    assert payload["lease"]["status"] == "active"
    assert payload["lease"]["epoch"] == 1
    assert payload["lease"]["attempt_id"] == payload["attempt"]["id"]
    assert payload["attempt"]["status"] == "pending"

    conflict = env.api.post(
        f"/api/v1/tasks/{env.task_id}/leases",
        token=env.service_token,
        body={
            "worker_id": env.worker_id,
            "worker_instance_id": env.instance_id,
            "revision_id": env.revision_id,
            "ttl_seconds": 5,
        },
        key="lease-2",
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "lease_conflict"


def test_legacy_attempt_creation_is_rejected(env):
    env.register_instance()
    response = env.api.post(
        f"/api/v1/tasks/{env.task_id}/attempts",
        token=env.service_token,
        body={
            "revision_id": env.revision_id,
            "worker_id": env.worker_id,
        },
        key="legacy-attempt",
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "lease_required"


def test_attempt_transition_requires_matching_lease_header(env):
    env.register_instance()
    payload = env.acquire()
    attempt_id = payload["attempt"]["id"]
    lease_id = payload["lease"]["lease_id"]

    missing = env.api.post(
        f"/api/v1/attempts/{attempt_id}/transitions",
        token=env.service_token,
        body={"expected_status": "pending", "status": "running", "evidence": {}},
        key="transition-no-lease",
    )
    assert missing.status_code == 409, missing.text
    assert missing.json()["error"]["code"] == "lease_required"

    wrong = _transition(env, attempt_id, lease_id, 99, "pending", "running", "transition-stale")
    assert wrong.status_code == 409, wrong.text
    assert wrong.json()["error"]["code"] == "stale_epoch"

    started = _transition(env, attempt_id, lease_id, 1, "pending", "running", "transition-run")
    assert started.status_code == 200, started.text
    assert started.json()["attempt"]["status"] == "running"

    finished = _transition(env, attempt_id, lease_id, 1, "running", "succeeded", "transition-done")
    assert finished.status_code == 200, finished.text
    assert finished.json()["attempt"]["status"] == "succeeded"

    lease = env.api.get(f"/api/v1/leases/{lease_id}", token=env.service_token)
    assert lease.status_code == 200, lease.text
    assert lease.json()["status"] == "released"


def test_renew_and_release_lease(env):
    env.register_instance()
    payload = env.acquire(ttl=5)
    lease_id = payload["lease"]["lease_id"]
    original_expiry = payload["lease"]["expires_at"]

    stale = env.api.post(
        f"/api/v1/leases/{lease_id}/renew",
        token=env.service_token,
        body={"epoch": 2, "ttl_seconds": 5},
        key="renew-stale",
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "stale_epoch"

    renewed = env.api.post(
        f"/api/v1/leases/{lease_id}/renew",
        token=env.service_token,
        body={"epoch": 1, "ttl_seconds": 30},
        key="renew-1",
    )
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["expires_at"] >= original_expiry

    released = env.api.post(
        f"/api/v1/leases/{lease_id}/release",
        token=env.service_token,
        body={"epoch": 1},
        key="release-1",
    )
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "released"


def test_revoked_lease_cannot_transition(env):
    developer = env.api.post(
        "/api/v1/actors",
        token=env.governor_token,
        body={"name": "dev-reviewer", "actor_type": "developer"},
        key="actor-dev",
    )
    assert developer.status_code == 200, developer.text
    developer_token = developer.json()["token"]
    developer_id = developer.json()["actor"]["id"]
    membership = env.api.post(
        f"/api/v1/projects/{env.project_id}/members",
        token=env.governor_token,
        body={"actor_id": developer_id, "project_role": "project_lead"},
        key="member-dev",
    )
    assert membership.status_code == 200, membership.text

    env.register_instance()
    payload = env.acquire()
    lease_id = payload["lease"]["lease_id"]
    attempt_id = payload["attempt"]["id"]

    revoked = env.api.post(
        f"/api/v1/leases/{lease_id}/revoke",
        token=developer_token,
        body={"reason": "manual intervention"},
        key="revoke-1",
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"

    blocked = _transition(env, attempt_id, lease_id, 1, "pending", "running", "transition-revoked")
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "lease_revoked"


def test_revision_update_supersedes_active_lease(env):
    env.register_instance()
    payload = env.acquire()
    lease_id = payload["lease"]["lease_id"]

    patched = env.api.request(
        "PATCH",
        f"/api/v1/tasks/{env.task_id}",
        token=env.governor_token,
        body={"expected_revision_no": 1, "title": "Lease task v2"},
        key="patch-revision",
    )
    assert patched.status_code == 200, patched.text

    lease = env.api.get(f"/api/v1/leases/{lease_id}", token=env.service_token)
    assert lease.status_code == 200, lease.text
    assert lease.json()["status"] == "revoked"
    assert lease.json()["revoked_reason"] == "revision_superseded"