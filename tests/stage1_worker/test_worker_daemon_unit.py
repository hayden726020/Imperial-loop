import pytest

from control_plane.worker.client import WorkerClientError
from control_plane.worker.daemon import WorkerDaemon
from control_plane.worker.resources import collect_metrics


class FakeClient:
    def __init__(self):
        self.calls: list[tuple] = []
        self.heartbeat_error: WorkerClientError | None = None

    def create_worker(self, **kwargs):
        self.calls.append(("create_worker", kwargs))
        return {"id": "WRK-1", "name": kwargs.get("name", "w"), "status": "offline"}

    def register_instance(self, worker_id, **kwargs):
        self.calls.append(("register_instance", worker_id, kwargs))
        return {"instance_id": "INS-1", "status": "online", "boot_id": kwargs.get("boot_id")}

    def heartbeat(self, instance_id, **kwargs):
        self.calls.append(("heartbeat", instance_id, kwargs))
        if self.heartbeat_error is not None:
            raise self.heartbeat_error
        return {"instance": {"status": "online"}}

    def offline(self, instance_id, **kwargs):
        self.calls.append(("offline", instance_id, kwargs))
        return {"instance": {"status": "offline"}}


def test_daemon_start_creates_worker_and_instance():
    client = FakeClient()
    daemon = WorkerDaemon(client, worker_name="w", capabilities=["python"], heartbeat_interval=1)
    daemon.boot_id = "boot-1"
    instance = daemon.start()
    assert instance["instance_id"] == "INS-1"
    assert daemon.worker_id == "WRK-1"
    assert [call[0] for call in client.calls] == ["create_worker", "register_instance"]


def test_daemon_beat_and_graceful_stop():
    client = FakeClient()
    daemon = WorkerDaemon(client, worker_id="WRK-1", heartbeat_interval=1)
    daemon.instance_id = "INS-1"
    response = daemon.beat()
    assert response["instance"]["status"] == "online"
    daemon.stop()
    assert client.calls[-1][0] == "offline"
    assert daemon.status == "offline"


def test_daemon_enters_backoff_when_paused():
    client = FakeClient()
    client.heartbeat_error = WorkerClientError(409, "worker_paused", "paused")
    daemon = WorkerDaemon(client, worker_id="WRK-1", heartbeat_interval=1)
    daemon.instance_id = "INS-1"
    daemon.run(max_iterations=1)
    assert daemon._paused.is_set()


def test_collect_metrics_slots_from_env(monkeypatch):
    monkeypatch.setenv("IMPERIAL_WORKER_SLOTS", "2")
    metrics = collect_metrics({"slots": 4})
    assert metrics.get("slots") == 2


def test_collect_metrics_separates_host_and_process_usage():
    metrics = collect_metrics({})
    if not metrics:
        pytest.skip("psutil metrics unavailable")
    for key in (
        "host_cpu_percent",
        "host_memory_total_mb",
        "host_memory_used_mb",
        "host_memory_available_mb",
        "process_memory_mb",
        "process_cpu_percent",
    ):
        assert key in metrics, key
    assert metrics["host_memory_used_mb"] >= metrics["process_memory_mb"]
    assert 0 <= metrics["host_cpu_percent"] <= 100
    assert 0 <= metrics["process_cpu_percent"] <= 100


def test_first_host_cpu_sample_uses_a_measurement_interval(monkeypatch):
    from control_plane.worker import resources
    intervals = []
    def sample(interval=None):
        intervals.append(interval)
        return 27 if interval else 0
    monkeypatch.setattr(resources.psutil, "cpu_percent", sample)
    metrics = resources.collect_metrics()
    assert intervals and intervals[0] is not None and intervals[0] > 0
    assert metrics["host_cpu_percent"] == 27
