import time


def _failed(response, code):
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code


def test_invalid_worker_limits_rejected_over_http(env):
    before = env.api.get("/api/v1/workers", token=env.governor_token).json()
    response = env.api.post(
        "/api/v1/workers",
        token=env.governor_token,
        body={
            "name": "bad-limits",
            "capabilities": [],
            "resource_limits": {"memory_mb": -5},
        },
        key="http-bad-worker",
    )
    _failed(response, "invalid_resource_limit")
    after = env.api.get("/api/v1/workers", token=env.governor_token).json()
    assert len(after) == len(before)
    audit = env.api.get("/api/v1/audit?limit=100", token=env.governor_token)
    assert audit.status_code == 200, audit.text
    assert any(
        item["action"] == "worker.resource_limit.rejected" for item in audit.json()
    )


def test_cpu_only_worker_limits_are_rejected(env):
    response = env.api.post(
        "/api/v1/workers",
        token=env.governor_token,
        body={
            "name": "cpu-only",
            "capabilities": [],
            "resource_limits": {"cpu_percent": 80},
        },
        key="http-cpu-only",
    )
    _failed(response, "invalid_resource_limit")


def test_memory_only_worker_gets_finite_cpu_default_and_inherits(env):
    created = env.api.post(
        "/api/v1/workers",
        token=env.governor_token,
        body={
            "name": "memory-only",
            "owner_actor_id": env.service_id,
            "capabilities": [],
            "resource_limits": {"memory_mb": 100},
        },
        key="http-memory-only",
    )
    assert created.status_code == 200, created.text
    worker = created.json()
    assert worker["resource_limits"]["memory_mb"] == 100
    assert worker["resource_limits"]["cpu_percent"] == 100
    instance = env.api.post(
        f"/api/v1/workers/{worker['id']}/instances",
        token=env.service_token,
        body={
            "worker_id": worker["id"],
            "boot_id": "inherit-boot",
            "capabilities": [],
            "resource_limits": {},
        },
        key="http-inherit-instance",
    )
    assert instance.status_code == 200, instance.text
    row = instance.json()
    assert row["resource_limits"]["memory_mb"] == 100
    assert row["resource_limits"]["cpu_percent"] == 100
    beat = env.api.post(
        f"/api/v1/worker-instances/{row['instance_id']}/heartbeats",
        token=env.service_token,
        body={
            "status": "online",
            "metrics": {"host_memory_used_mb": 99999, "host_cpu_percent": 1},
        },
        key="http-inherit-over",
    )
    assert beat.status_code == 200, beat.text
    assert beat.json()["instance"]["status"] == "resource_exceeded"


def test_invalid_instance_limits_rejected_without_half_write(env):
    response = env.api.post(
        f"/api/v1/workers/{env.worker_id}/instances",
        token=env.service_token,
        body={
            "worker_id": env.worker_id,
            "boot_id": "bad-boot",
            "capabilities": [],
            "resource_limits": {"memory_mb": -1},
        },
        key="http-bad-instance",
    )
    _failed(response, "invalid_resource_limit")
    instances = env.api.get(
        f"/api/v1/workers/{env.worker_id}/instances", token=env.service_token
    )
    assert instances.status_code == 200
    assert instances.json() == []
    audit = env.api.get("/api/v1/audit?limit=100", token=env.governor_token)
    assert any(
        item["action"] == "worker.instance.resource_limit.rejected"
        for item in audit.json()
    )


def test_lease_expiry_while_instance_stays_online(env):
    instance = env.register_instance()
    bundle = env.acquire(ttl=2, key="http-short-lease")
    for index in range(3):
        time.sleep(0.7)
        beat = env.api.post(
            f"/api/v1/worker-instances/{instance['instance_id']}/heartbeats",
            token=env.service_token,
            body={
                "status": "online",
                "metrics": {"host_memory_used_mb": 1, "host_cpu_percent": 1, "disk_used_mb": 100},
            },
            key=f"http-expiry-beat-{index}",
        )
        assert beat.status_code == 200, beat.text
    renew = env.api.post(
        f"/api/v1/leases/{bundle['lease']['lease_id']}/renew",
        token=env.service_token,
        body={"epoch": bundle["lease"]["epoch"], "ttl_seconds": 30},
        key="http-direct-renew-expiry",
    )
    assert renew.status_code == 409, renew.text
    assert renew.json()["error"]["code"] == "lease_expired"
    stored_instance = env.api.get(
        f"/api/v1/worker-instances/{instance['instance_id']}", token=env.service_token
    )
    assert stored_instance.status_code == 200
    assert stored_instance.json()["status"] == "online"
    stored_lease = env.api.get(
        f"/api/v1/leases/{bundle['lease']['lease_id']}", token=env.service_token
    )
    assert stored_lease.status_code == 200
    assert stored_lease.json()["status"] == "expired"
    audit = env.api.get("/api/v1/audit?limit=200", token=env.governor_token)
    actions = {item["action"] for item in audit.json()}
    assert "lease.expired" in actions
    assert "lease.renew.rejected" in actions


def test_offline_revokes_lease_before_ttl(env):
    instance = env.register_instance()
    bundle = env.acquire(ttl=60, key="http-long-lease")
    time.sleep(1.2)
    renew = env.api.post(
        f"/api/v1/leases/{bundle['lease']['lease_id']}/renew",
        token=env.service_token,
        body={"epoch": bundle["lease"]["epoch"], "ttl_seconds": 30},
        key="http-offline-renew",
    )
    assert renew.status_code == 409, renew.text
    assert renew.json()["error"]["code"] == "lease_revoked"
    stored_instance = env.api.get(
        f"/api/v1/worker-instances/{instance['instance_id']}", token=env.service_token
    )
    assert stored_instance.status_code == 200
    assert stored_instance.json()["status"] == "offline"
    stored_lease = env.api.get(
        f"/api/v1/leases/{bundle['lease']['lease_id']}", token=env.service_token
    )
    assert stored_lease.status_code == 200
    assert stored_lease.json()["status"] == "revoked"
    audit = env.api.get("/api/v1/audit?limit=200", token=env.governor_token)
    actions = {item["action"] for item in audit.json()}
    assert "worker.instance.offline" in actions
    assert "lease.revoked" in actions
    assert "lease.renew.rejected" in actions


def test_superseded_instance_resume_rejected_over_http(env):
    old = env.register_instance(boot_id="http-old-boot", key="http-old-reg")
    env.acquire(key="http-old-lease")
    new = env.register_instance(boot_id="http-new-boot", key="http-new-reg")
    assert new["instance_id"] != old["instance_id"]
    resume = env.api.post(
        f"/api/v1/worker-instances/{old['instance_id']}/resume",
        token=env.service_token,
        key="http-old-resume",
    )
    assert resume.status_code == 409, resume.text
    assert resume.json()["error"]["code"] == "instance_superseded"
    instances = env.api.get(
        f"/api/v1/workers/{env.worker_id}/instances", token=env.service_token
    )
    assert [row["status"] for row in instances.json() if row["status"] == "online"] == [
        "online"
    ]
