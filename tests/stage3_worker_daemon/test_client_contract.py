import pytest

from control_plane.worker.client import LOSS_CODES, WorkerClient, WorkerClientError
from tests.stage3_worker_daemon import helpers as s3


def test_client01_transport_client_can_create_worker(client):
    team = s3.team(client)
    worker = s3.worker_client(client, team["worker_token"]).create_worker(
        name="client01-worker",
        capabilities=["git"],
        resource_limits=s3.DEFAULT_LIMITS,
        idempotency_key="client01-worker",
    )
    assert worker["id"].startswith("WRK-")


def test_client02_default_transport_requires_loopback():
    with pytest.raises(ValueError):
        WorkerClient("http://example.invalid:1", "token")
    WorkerClient("http://localhost:1", "token")
    with pytest.raises(ValueError):
        WorkerClient("http://localhost:1", "")


def test_client03_acquire_checks_fencing_against_epoch():
    def fake_transport(method, path, body, headers):
        return 200, {
            "lease": {"lease_id": "LSE-X", "epoch": 1, "fencing_token": 2},
            "attempt": {"id": "ATT-X", "lease_epoch": 1, "fencing_token": 1},
        }

    worker = WorkerClient("asgi://control-plane", "t", transport=fake_transport)
    with pytest.raises(WorkerClientError) as excinfo:
        worker.acquire_lease(
            "TSK-X",
            worker_id="WRK-X",
            instance_id="INS-X",
            revision_id="REV-X",
            ttl_seconds=300,
            idempotency_key="client03",
        )
    assert excinfo.value.code == "fencing_mismatch"
    assert excinfo.value.status_code == 0


def test_client04_renew_release_pass_fencing_token():
    captured = []

    def fake_transport(method, path, body, headers):
        captured.append((method, path, dict(body or {})))
        return 200, {"lease": {"lease_id": "LSE-X", "status": "active"}}

    worker = WorkerClient("asgi://control-plane", "t", transport=fake_transport)
    worker.renew_lease(
        "LSE-X", epoch=2, ttl_seconds=300, fencing_token=2, idempotency_key="c04-renew"
    )
    worker.release_lease("LSE-X", epoch=2, fencing_token=2, idempotency_key="c04-release")
    assert captured[0][2] == {"epoch": 2, "ttl_seconds": 300, "fencing_token": 2}
    assert captured[1][2] == {"epoch": 2, "fencing_token": 2}


def test_client05_transition_body_and_headers_are_strict():
    captured = {}

    def fake_transport(method, path, body, headers):
        captured["body"] = dict(body or {})
        captured["headers"] = dict(headers)
        return 200, {"attempt": {"id": "ATT-X"}}

    worker = WorkerClient("asgi://control-plane", "t", transport=fake_transport)
    worker.transition_attempt(
        "ATT-X",
        lease_id="LSE-X",
        lease_epoch=3,
        expected_status="running",
        status="succeeded",
        evidence={"ok": True},
        fencing_token=3,
        idempotency_key="c05",
    )
    assert set(captured["body"]) == {"expected_status", "status", "evidence"}
    assert captured["headers"]["X-Lease-Id"] == "LSE-X"
    assert captured["headers"]["X-Lease-Epoch"] == "3"
    assert captured["headers"]["Idempotency-Key"] == "c05"
    with pytest.raises(WorkerClientError) as excinfo:
        worker.transition_attempt(
            "ATT-X",
            lease_id="LSE-X",
            lease_epoch=3,
            expected_status="running",
            status="succeeded",
            evidence={},
            fencing_token=4,
            idempotency_key="c05-bad",
        )
    assert excinfo.value.code == "fencing_mismatch"


def test_client06_delivery_requires_key_and_worker_is_forbidden(client):
    team = s3.team(client)
    task = s3.ready_task(client, team, "client06")
    daemon = s3.make_daemon(client, team, "client06")
    daemon.start()
    daemon.beat()
    claim = daemon.claim(
        task["id"], revision_id=task["current_revision_id"], ttl_seconds=300
    )
    assert claim["ok"], claim
    assert daemon.execute(lambda abort: "done")["ok"]
    assert daemon.finish_success({})["ok"]
    token = claim["lease"]["fencing_token"]
    attempt_id = claim["attempt"]["id"]

    developer = s3.worker_client(client, team["developer_token"])
    with pytest.raises(WorkerClientError) as missing:
        developer.submit_git_delivery(
            task["id"],
            revision_id=task["current_revision_id"],
            revision_no=task["current_revision_no"],
            attempt_id=attempt_id,
            base_sha=s3.BASE,
            head_sha=s3.HEAD,
            branch_name=s3.BRANCH,
            worktree_ref=s3.WORKTREE_REF,
            changed_files=["control_plane/worker/client.py"],
            diff_summary="missing idempotency key",
            fencing_token=token,
            idempotency_key=None,
        )
    assert missing.value.code == "idempotency_key_required"
    assert missing.value.status_code == 422

    worker = s3.worker_client(client, team["worker_token"])
    with pytest.raises(WorkerClientError) as forbidden:
        worker.submit_git_delivery(
            task["id"],
            revision_id=task["current_revision_id"],
            revision_no=task["current_revision_no"],
            attempt_id=attempt_id,
            base_sha=s3.BASE,
            head_sha=s3.HEAD,
            branch_name=s3.BRANCH,
            worktree_ref=s3.WORKTREE_REF,
            changed_files=["control_plane/worker/client.py"],
            diff_summary="worker must not deliver",
            fencing_token=token,
            idempotency_key="worker-delivery",
        )
    assert forbidden.value.code == "forbidden"
    assert forbidden.value.status_code == 403


def test_client07_read_only_queries_and_loss_codes(client):
    assert LOSS_CODES == {
        "stale_epoch",
        "stale_fencing_token",
        "lease_revoked",
        "lease_expired",
        "attempt_superseded",
        "lease_conflict",
        "resource_slot_exceeded",
    }
    for code in LOSS_CODES:
        assert WorkerClientError(409, code, "x").is_lease_loss is True
    assert WorkerClientError(409, "forbidden", "x").is_lease_loss is False

    team = s3.team(client)
    task = s3.ready_task(client, team, "client07")
    worker = s3.worker_client(client, team["worker_token"])
    state = worker.get_execution_handoff_state(task["id"])
    assert state["task_id"] == task["id"]
    assert state["active_lease_id"] is None
    listed = worker.list_lease_handoffs(task["id"])
    assert listed["items"] == []