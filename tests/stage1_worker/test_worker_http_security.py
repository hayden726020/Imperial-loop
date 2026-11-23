def _actor(env, name, actor_type, role):
    response = env.api.post(
        "/api/v1/actors",
        token=env.governor_token,
        body={"name": name, "actor_type": actor_type},
        key=f"actor-{name}",
    )
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    actor_id = response.json()["actor"]["id"]
    member = env.api.post(
        f"/api/v1/projects/{env.project_id}/members",
        token=env.governor_token,
        body={"actor_id": actor_id, "project_role": role},
        key=f"member-{name}",
    )
    assert member.status_code == 200, member.text
    return token, actor_id


def test_agent_cannot_use_worker_lease(env):
    env.register_instance()
    bundle = env.acquire()
    agent_token, _ = _actor(env, "http-agent", "agent_service", "agent_service")
    stolen = env.api.post(
        f"/api/v1/attempts/{bundle['attempt']['id']}/transitions",
        token=agent_token,
        body={"expected_status": "pending", "status": "running", "evidence": {}},
        key="http-stolen",
        headers={
            "X-Lease-Id": bundle["lease"]["lease_id"],
            "X-Lease-Epoch": str(bundle["lease"]["epoch"]),
        },
    )
    assert stolen.status_code == 403, stolen.text
    assert stolen.json()["error"]["code"] == "forbidden"


def test_worker_level_heartbeat_is_closed_over_http(env):
    env.register_instance()
    response = env.api.post(
        f"/api/v1/workers/{env.worker_id}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {}},
        key="legacy-heartbeat",
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "worker_heartbeat_deprecated"


def test_missing_metrics_marks_instance_exceeded(env):
    instance = env.register_instance()
    beat = env.api.post(
        f"/api/v1/worker-instances/{instance['instance_id']}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {}},
        key="missing-metrics",
    )
    assert beat.status_code == 200, beat.text
    assert beat.json()["instance"]["status"] == "resource_exceeded"


def test_task_execution_requires_lease_and_owner(env):
    env.register_instance()
    agent_token, _ = _actor(env, "exec-agent", "agent_service", "agent_service")
    developer_token, _ = _actor(env, "exec-developer", "developer", "developer")
    current = env.api.get(f"/api/v1/tasks/{env.task_id}", token=env.governor_token)
    assert current.status_code == 200, current.text
    version = current.json()["version"]

    direct = env.api.post(
        f"/api/v1/tasks/{env.task_id}/transitions",
        token=agent_token,
        body={
            "transition": "start_execution",
            "expected_lifecycle_status": "ready",
            "expected_version": version,
            "payload": {},
        },
        key="http-direct-run",
    )
    assert direct.status_code == 409, direct.text
    assert direct.json()["error"]["code"] == "lease_required"

    env.acquire()
    stolen = env.api.post(
        f"/api/v1/tasks/{env.task_id}/transitions",
        token=agent_token,
        body={
            "transition": "start_execution",
            "expected_lifecycle_status": "ready",
            "expected_version": version,
            "payload": {},
        },
        key="http-agent-run",
    )
    assert stolen.status_code == 403, stolen.text

    denied = env.api.post(
        f"/api/v1/tasks/{env.task_id}/transitions",
        token=developer_token,
        body={
            "transition": "start_execution",
            "expected_lifecycle_status": "ready",
            "expected_version": version,
            "payload": {},
        },
        key="http-developer-run",
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "forbidden"

    started = env.api.post(
        f"/api/v1/tasks/{env.task_id}/transitions",
        token=env.service_token,
        body={
            "transition": "start_execution",
            "expected_lifecycle_status": "ready",
            "expected_version": version,
            "payload": {},
        },
        key="http-worker-run",
    )
    assert started.status_code == 200, started.text
    assert started.json()["task"]["execution_status"] == "running"


def test_worker_list_is_project_scoped(env):
    env.register_instance()
    bundle = env.acquire()
    developer_token, _ = _actor(env, "list-developer", "developer", "developer")
    visible = env.api.get(
        f"/api/v1/workers?project_id={env.project_id}", token=developer_token
    )
    assert visible.status_code == 200, visible.text
    assert [row["id"] for row in visible.json()] == [env.worker_id]

    other = env.api.post(
        "/api/v1/projects",
        token=env.governor_token,
        body={"name": "Other", "description": ""},
        key="http-other-project",
    )
    assert other.status_code == 200, other.text
    other_id = other.json()["id"]
    empty = env.api.get(f"/api/v1/workers?project_id={other_id}", token=developer_token)
    assert empty.status_code == 403, empty.text
    assert env.api.get(f"/api/v1/leases/{bundle['lease']['lease_id']}", token=developer_token).status_code == 200


def test_new_boot_offlines_old_and_blocks_old_heartbeat(env):
    old = env.register_instance(boot_id="http-boot-a", key="http-boot-a")
    bundle = env.acquire(key="http-new-boot-lease")
    new = env.register_instance(boot_id="http-boot-b", key="http-boot-b")
    assert new["instance_id"] != old["instance_id"]

    old_check = env.api.get(
        f"/api/v1/worker-instances/{old['instance_id']}", token=env.service_token
    )
    assert old_check.status_code == 200, old_check.text
    assert old_check.json()["status"] == "offline"
    lease = env.api.get(f"/api/v1/leases/{bundle['lease']['lease_id']}", token=env.service_token)
    assert lease.status_code == 200, lease.text
    assert lease.json()["status"] == "revoked"
    assert lease.json()["revoked_reason"] == "new_boot"

    revive = env.api.post(
        f"/api/v1/worker-instances/{old['instance_id']}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {"memory_mb": 128}},
        key="http-old-revive",
    )
    assert revive.status_code == 409, revive.text
    assert revive.json()["error"]["code"] == "worker_offline"