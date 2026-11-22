import time


def test_register_instance_is_idempotent_and_heartbeat_is_visible(env):
    first = env.register_instance(boot_id="boot-a", key="reg-a")
    assert first["worker_id"] == env.worker_id
    assert first["status"] == "online"

    again = env.register_instance(boot_id="boot-a", key="reg-a")
    assert again["instance_id"] == first["instance_id"]

    response = env.api.post(
        f"/api/v1/worker-instances/{first['instance_id']}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {"memory_mb": 256, "cpu_percent": 12.5, "disk_used_mb": 100}},
        key="beat-1",
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["instance"]["status"] == "online"
    assert payload["instance"]["last_metrics"]["memory_mb"] == 256

    listing = env.api.get(
        f"/api/v1/workers/{env.worker_id}/instances", token=env.service_token
    )
    assert listing.status_code == 200, listing.text
    instances = listing.json()
    assert len(instances) == 1
    assert instances[0]["instance_id"] == first["instance_id"]


def test_pause_blocks_heartbeat_and_resume_restores_it(env):
    instance = env.register_instance()

    paused = env.api.post(
        f"/api/v1/worker-instances/{instance['instance_id']}/pause",
        token=env.service_token,
        key="pause-1",
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["instance"]["status"] == "paused"

    blocked = env.api.post(
        f"/api/v1/worker-instances/{instance['instance_id']}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {}},
        key="beat-paused",
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "worker_paused"

    resumed = env.api.post(
        f"/api/v1/worker-instances/{instance['instance_id']}/resume",
        token=env.service_token,
        key="resume-1",
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["instance"]["status"] == "online"

    beat = env.api.post(
        f"/api/v1/worker-instances/{instance['instance_id']}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {}},
        key="beat-resumed",
    )
    assert beat.status_code == 200, beat.text


def test_hard_limit_marks_instance_and_requires_resume(env):
    response = env.api.post(
        "/api/v1/workers",
        token=env.governor_token,
        body={
            "name": "limited-worker",
            "capabilities": [],
            "resource_limits": {"memory_mb": 10},
            "owner_actor_id": env.service_id,
        },
        key="worker-limited",
    )
    assert response.status_code == 200, response.text
    limited_id = response.json()["id"]

    instance = env.api.post(
        f"/api/v1/workers/{limited_id}/instances",
        token=env.service_token,
        body={
            "worker_id": limited_id,
            "boot_id": "boot-limit",
            "capabilities": [],
            "resource_limits": {"memory_mb": 10},
        },
        key="reg-limited",
    )
    assert instance.status_code == 200, instance.text
    instance_id = instance.json()["instance_id"]

    beat = env.api.post(
        f"/api/v1/worker-instances/{instance_id}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {"memory_mb": 4096}},
        key="beat-over-limit",
    )
    assert beat.status_code == 200, beat.text
    assert beat.json()["instance"]["status"] == "resource_exceeded"
    assert beat.json()["worker"]["status"] == "paused"

    blocked = env.api.post(
        f"/api/v1/worker-instances/{instance_id}/heartbeats",
        token=env.service_token,
        body={"status": "online", "metrics": {"memory_mb": 1}},
        key="beat-after-limit",
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["code"] == "resource_exceeded"

    resumed = env.api.post(
        f"/api/v1/worker-instances/{instance_id}/resume",
        token=env.service_token,
        key="resume-limited",
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["instance"]["status"] == "online"


def test_silent_instance_is_swept_to_offline(env):
    instance = env.register_instance()
    time.sleep(1.4)
    listing = env.api.get(
        f"/api/v1/workers/{env.worker_id}/instances", token=env.service_token
    )
    assert listing.status_code == 200, listing.text
    assert listing.json()[0]["status"] == "offline"


def test_new_boot_creates_new_instance_and_old_one_sweeps(env):
    first = env.register_instance(boot_id="boot-a", key="reg-a")
    second = env.register_instance(boot_id="boot-b", key="reg-b")
    assert first["instance_id"] != second["instance_id"]

    time.sleep(1.4)
    listing = env.api.get(
        f"/api/v1/workers/{env.worker_id}/instances", token=env.service_token
    )
    assert listing.status_code == 200, listing.text
    statuses = {row["instance_id"]: row["status"] for row in listing.json()}
    assert statuses[first["instance_id"]] == "offline"
    assert statuses[second["instance_id"]] == "offline"
