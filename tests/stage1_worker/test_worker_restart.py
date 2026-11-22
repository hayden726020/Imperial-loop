import pytest

from control_plane.worker import WorkerClient, WorkerClientError


def test_daemon_registers_heartbeats_and_offlines_gracefully(env):
    daemon = env.worker_daemon(boot_id="daemon-boot-a")
    instance = daemon.start()
    assert instance["status"] == "online"
    assert daemon.instance_id == instance["instance_id"]

    response = daemon.beat()
    assert response["instance"]["status"] == "online"

    daemon.stop()
    assert daemon.status == "offline"
    check = env.api.get(
        f"/api/v1/worker-instances/{instance['instance_id']}", token=env.service_token
    )
    assert check.status_code == 200, check.text
    assert check.json()["status"] == "offline"


def test_daemon_restart_creates_a_new_instance_for_same_worker(env):
    first = env.worker_daemon(boot_id="daemon-boot-a")
    first.start()
    first.stop()

    second = env.worker_daemon(boot_id="daemon-boot-b")
    second.start()
    second.stop()

    listing = env.api.get(
        f"/api/v1/workers/{env.worker_id}/instances", token=env.service_token
    )
    assert listing.status_code == 200, listing.text
    boot_ids = {row["boot_id"] for row in listing.json()}
    assert {"daemon-boot-a", "daemon-boot-b"} <= boot_ids


def test_client_refuses_non_loopback_endpoint():
    with pytest.raises(ValueError):
        WorkerClient("http://example.com:8765", "token")


def test_client_error_carries_domain_code(env):
    client = WorkerClient(env.base_url, env.service_token)
    with pytest.raises(WorkerClientError) as excinfo:
        client.offline("INS-does-not-exist", idempotency_key="offline-missing")
    assert excinfo.value.status_code == 404
    assert excinfo.value.code == "not_found"