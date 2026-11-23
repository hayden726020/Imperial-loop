from __future__ import annotations

import logging
import os
import signal
import threading
import time
import uuid

from .client import WorkerClient, WorkerClientError
from .resources import collect_metrics

LOGGER = logging.getLogger("imperial.worker")

STICKY_OFFLINE_CODES = {"worker_offline"}
STICKY_PAUSE_CODES = {"worker_paused", "resource_exceeded"}


class WorkerDaemon:
    """Single-instance Worker daemon.

    Lifecycle: create (optional) -> register instance -> heartbeat loop ->
    graceful offline. All state is local; the control plane remains the source
    of truth for leases and instances.
    """

    def __init__(
        self,
        client: WorkerClient,
        *,
        worker_id: str | None = None,
        worker_name: str = "worker",
        capabilities: list[str] | None = None,
        resource_limits: dict | None = None,
        heartbeat_interval: float = 5.0,
        offline_seconds: float = 15.0,
    ):
        self.client = client
        self.worker_id = worker_id
        self.worker_name = worker_name
        self.capabilities = capabilities or []
        self.resource_limits = resource_limits or {}
        self.heartbeat_interval = max(1.0, float(heartbeat_interval))
        self.offline_seconds = float(offline_seconds)
        self.boot_id = uuid.uuid4().hex
        self.instance_id: str | None = None
        self.status = "starting"
        self._stop = threading.Event()
        self._paused = threading.Event()

    def start(self) -> dict:
        if not self.worker_id:
            created = self.client.create_worker(
                name=self.worker_name,
                capabilities=self.capabilities,
                resource_limits=self.resource_limits,
                idempotency_key=f"worker.create:{self.boot_id}",
            )
            self.worker_id = created["id"]
        instance = self.client.register_instance(
            self.worker_id,
            boot_id=self.boot_id,
            capabilities=self.capabilities,
            resource_limits=self.resource_limits,
            idempotency_key=f"worker.instance.create:{self.boot_id}",
        )
        self.instance_id = instance["instance_id"]
        self.status = "online"
        return instance

    def beat(self) -> dict:
        if not self.instance_id:
            raise RuntimeError("worker instance is not registered")
        metrics = collect_metrics(self.resource_limits)
        response = self.client.heartbeat(
            self.instance_id,
            status="online",
            metrics=metrics,
            idempotency_key=f"worker.heartbeat:{self.instance_id}:{uuid.uuid4().hex}",
        )
        self.status = response.get("instance", {}).get("status", "online")
        return response

    def run(self, *, max_iterations: int | None = None) -> None:
        if self.instance_id is None:
            self.start()
        iterations = 0
        backoff = self.heartbeat_interval
        while not self._stop.is_set():
            if max_iterations is not None and iterations >= max_iterations:
                break
            iterations += 1
            if self._paused.is_set():
                self._stop.wait(self.heartbeat_interval)
                continue
            try:
                self.beat()
                backoff = self.heartbeat_interval
            except WorkerClientError as exc:
                if exc.code in STICKY_PAUSE_CODES:
                    LOGGER.warning("worker instance paused: %s", exc.code)
                    self._paused.set()
                elif exc.code in STICKY_OFFLINE_CODES:
                    LOGGER.warning("worker instance offline; re-registering")
                    self.instance_id = None
                    try:
                        self.start()
                    except WorkerClientError:
                        pass
                else:
                    LOGGER.warning("heartbeat failed: %s", exc.code)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            self._stop.wait(self.heartbeat_interval)

    def stop(self) -> None:
        self._stop.set()
        if self.instance_id:
            try:
                self.client.offline(
                    self.instance_id,
                    idempotency_key=f"worker.instance.offline:{self.instance_id}",
                )
                self.status = "offline"
            except WorkerClientError as exc:
                LOGGER.warning("graceful offline failed: %s", exc.code)


def install_signal_handlers(daemon: WorkerDaemon) -> None:
    def _handle(_signum, _frame):
        daemon.stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle)
        except (ValueError, OSError):
            continue


def main() -> None:
    logging.basicConfig(
        level=os_log_level(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    endpoint = os.environ.get("IMPERIAL_API_URL", "http://127.0.0.1:8765")
    token = os.environ.get("IMPERIAL_WORKER_TOKEN", "")
    daemon = WorkerDaemon(
        WorkerClient(endpoint, token),
        worker_id=os.environ.get("IMPERIAL_WORKER_ID") or None,
        worker_name=os.environ.get("IMPERIAL_WORKER_NAME", "worker"),
        capabilities=_split(os.environ.get("IMPERIAL_WORKER_CAPABILITIES", "")),
        resource_limits=_limits(),
        heartbeat_interval=float(os.environ.get("IMPERIAL_HEARTBEAT_SECONDS", "5")),
        offline_seconds=float(os.environ.get("IMPERIAL_WORKER_OFFLINE_SECONDS", "15")),
    )
    try:
        install_signal_handlers(daemon)
        daemon.start()
        LOGGER.info("worker online: worker_id=%s instance_id=%s", daemon.worker_id, daemon.instance_id)
        daemon.run()
    finally:
        daemon.stop()


def os_log_level() -> int:
    return getattr(logging, os.environ.get("IMPERIAL_LOG_LEVEL", "INFO").upper(), logging.INFO)


def _split(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def _limits() -> dict:
    limits: dict = {}
    mapping = {
        "IMPERIAL_LIMIT_CPU_PERCENT": ("cpu_percent", float),
        "IMPERIAL_LIMIT_MEMORY_MB": ("memory_mb", int),
        "IMPERIAL_LIMIT_DISK_MB": ("disk_mb", int),
        "IMPERIAL_LIMIT_SLOTS": ("slots", int),
    }
    for env, (key, caster) in mapping.items():
        raw = os.environ.get(env)
        if raw:
            try:
                limits[key] = caster(raw)
            except ValueError:
                continue
    return limits