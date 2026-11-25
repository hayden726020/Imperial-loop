from __future__ import annotations

import logging
import os
import signal
import threading
import uuid
from datetime import datetime, timezone

from .client import LOSS_CODES, WorkerClient, WorkerClientError
from .resources import collect_metrics, host_limits_exceeded

LOGGER = logging.getLogger("imperial.worker")

STICKY_OFFLINE_CODES = {"worker_offline"}
STICKY_PAUSE_CODES = {"worker_paused", "resource_exceeded"}

STATUS_CODES = {
    "paused": "worker_paused",
    "resource_exceeded": "resource_exceeded",
    "offline": "worker_offline",
    "revoked": "lease_revoked",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkerDaemon:
    """Single-instance Worker daemon.

    Lifecycle: create (optional) -> register instance -> heartbeat loop ->
    graceful offline. All state is local; the control plane remains the source
    of truth for leases and instances.

    Lock protocol: ``_claim_lock`` is not re-entrant. Only public entry points
    (``claim``/``beat``/``finish_success``/``abandon``/``notify_loss``/
    ``reset_abort``/``can_claim``) acquire it. ``_abort_locked`` assumes the
    caller already holds the lock, never re-acquires it and never invokes user
    callbacks. Executors, ``on_abort`` and long I/O always run outside the lock.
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
        on_abort=None,
        metrics_provider=None,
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
        self.abort_event = threading.Event()
        self.active_lease: dict | None = None
        self.last_abort: dict | None = None
        self.abort_count = 0
        self.on_abort = on_abort
        self.metrics_provider = metrics_provider or collect_metrics
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._offline = threading.Event()
        self._resource_blocked = False
        self._claim_lock = threading.Lock()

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
        self._offline.clear()
        return instance

    def _notify_abort(self, event: dict) -> None:
        if self.on_abort is None:
            return
        try:
            self.on_abort(event)
        except Exception:  # user callbacks must never break the heartbeat
            LOGGER.exception("on_abort callback failed")

    def _abort_locked(self, code: str) -> dict:
        lease = self.active_lease
        event = {
            "code": code,
            "lease_id": lease["lease_id"] if lease else None,
            "fencing_token": lease["fencing_token"] if lease else None,
            "at": _now(),
        }
        self.abort_event.set()
        self.last_abort = event
        self.abort_count += 1
        self.active_lease = None
        return event

    def _can_claim_locked(self) -> bool:
        return (
            not self._stop.is_set()
            and not self._paused.is_set()
            and not self._offline.is_set()
            and self.active_lease is None
            and not self._resource_blocked
        )

    def can_claim(self) -> bool:
        with self._claim_lock:
            return self._can_claim_locked()

    def _notify_loss(self, code: str) -> dict | None:
        event = None
        with self._claim_lock:
            if code in LOSS_CODES:
                event = self._abort_locked(code)
        if event is not None:
            self._notify_abort(event)
        return event

    def notify_loss(self, code: str) -> dict | None:
        return self._notify_loss(code)

    def reset_abort(self) -> bool:
        with self._claim_lock:
            if self.active_lease is not None:
                return False
            self.abort_event.clear()
            return True

    def claim(
        self,
        task_id: str,
        *,
        revision_id: str,
        ttl_seconds: int | None = None,
        idempotency_key: str | None = None,
        worker_id: str | None = None,
        instance_id: str | None = None,
    ) -> dict:
        target_worker = worker_id or self.worker_id
        target_instance = instance_id or self.instance_id
        if not target_worker or not target_instance:
            return {"ok": False, "code": "not_ready"}
        key = idempotency_key or f"worker.lease.acquire:{task_id}:{uuid.uuid4().hex}"
        event = None
        with self._claim_lock:
            if not self._can_claim_locked():
                return {"ok": False, "code": "not_ready"}
            self.abort_event.clear()
            try:
                bundle = self.client.acquire_lease(
                    task_id,
                    worker_id=target_worker,
                    instance_id=target_instance,
                    revision_id=revision_id,
                    ttl_seconds=ttl_seconds,
                    idempotency_key=key,
                )
            except WorkerClientError as exc:
                if exc.code in {"lease_conflict", "resource_slot_exceeded"}:
                    return {"ok": False, "code": exc.code}
                event = self._abort_locked(exc.code)
                result = {"ok": False, "code": exc.code}
            else:
                lease = bundle["lease"]
                attempt = bundle["attempt"]
                self.active_lease = {
                    "task_id": task_id,
                    "revision_id": lease["revision_id"],
                    "lease_id": lease["lease_id"],
                    "attempt_id": attempt["id"],
                    "epoch": lease["epoch"],
                    "fencing_token": lease["fencing_token"],
                }
                result = {"ok": True, "lease": lease, "attempt": attempt}
        if event is not None:
            self._notify_abort(event)
        return result

    def execute(self, executor, *, evidence: dict | None = None) -> dict:
        with self._claim_lock:
            lease = dict(self.active_lease) if self.active_lease else None
        if lease is None:
            return {"ok": False, "code": "not_ready"}
        try:
            self.client.transition_attempt(
                lease["attempt_id"],
                lease_id=lease["lease_id"],
                lease_epoch=lease["epoch"],
                expected_status="pending",
                status="running",
                evidence=evidence or {},
                idempotency_key=f"worker.attempt.running:{lease['attempt_id']}",
                fencing_token=lease["fencing_token"],
            )
        except WorkerClientError as exc:
            if exc.is_lease_loss:
                self._notify_loss(exc.code)
            return {"ok": False, "code": exc.code}
        result = executor(self.abort_event)
        if self.abort_event.is_set():
            return {"ok": False, "code": "aborted"}
        return {"ok": True, "result": result}

    def finish_success(self, evidence: dict | None = None) -> dict:
        with self._claim_lock:
            lease = dict(self.active_lease) if self.active_lease else None
            aborted = self.abort_event.is_set()
        if aborted:
            return {"ok": False, "code": "aborted"}
        if lease is None:
            return {"ok": False, "code": "not_ready"}
        try:
            self.client.transition_attempt(
                lease["attempt_id"],
                lease_id=lease["lease_id"],
                lease_epoch=lease["epoch"],
                expected_status="running",
                status="succeeded",
                evidence=evidence or {},
                idempotency_key=f"worker.attempt.succeeded:{lease['attempt_id']}",
                fencing_token=lease["fencing_token"],
            )
        except WorkerClientError as exc:
            if exc.is_lease_loss:
                self._notify_loss(exc.code)
            return {"ok": False, "code": exc.code}
        with self._claim_lock:
            if (
                self.active_lease is not None
                and self.active_lease["lease_id"] == lease["lease_id"]
            ):
                self.active_lease = None
        return {"ok": True}

    def poll_once(
        self,
        *,
        project_id: str,
        ttl_seconds: int | None = None,
        max_candidates: int | None = None,
    ) -> dict:
        event = None
        result = None
        with self._claim_lock:
            if not self._can_claim_locked() or not self.instance_id:
                return {"ok": False, "code": "not_ready"}
            try:
                response = self.client.claim_next_queued_task(
                    self.instance_id,
                    project_id=project_id,
                    ttl_seconds=ttl_seconds,
                    max_candidates=max_candidates,
                    idempotency_key=(
                        f"worker.pool.claim:{project_id}:{self.instance_id}:{uuid.uuid4().hex}"
                    ),
                )
            except WorkerClientError as exc:
                if exc.code in {"lease_conflict", "resource_slot_exceeded"}:
                    result = {"ok": False, "code": exc.code}
                elif exc.code in LOSS_CODES:
                    event = self._abort_locked(exc.code)
                    result = {"ok": False, "code": exc.code}
                else:
                    result = {"ok": False, "code": exc.code}
            else:
                claimed = (response or {}).get("claimed")
                if not claimed:
                    result = {"ok": False, "code": "empty"}
                else:
                    lease = claimed["lease"]
                    attempt = claimed["attempt"]
                    self.active_lease = {
                        "task_id": lease["task_id"],
                        "revision_id": lease["revision_id"],
                        "lease_id": lease["lease_id"],
                        "attempt_id": attempt["id"],
                        "epoch": lease["epoch"],
                        "fencing_token": lease["fencing_token"],
                    }
                    result = {
                        "ok": True,
                        "lease": lease,
                        "attempt": attempt,
                        "entry": claimed.get("entry"),
                    }
        if event is not None:
            self._notify_abort(event)
        return result

    def abandon(self, *, idempotency_key: str | None = None) -> dict:
        with self._claim_lock:
            lease = dict(self.active_lease) if self.active_lease else None
            self.active_lease = None
        if lease is None:
            return {"ok": False, "code": "not_ready"}
        try:
            self.client.release_lease(
                lease["lease_id"],
                epoch=lease["epoch"],
                fencing_token=lease["fencing_token"],
                idempotency_key=(
                    idempotency_key or f"worker.lease.release:{lease['lease_id']}"
                ),
            )
        except WorkerClientError as exc:
            if exc.is_lease_loss:
                self._notify_loss(exc.code)
            return {"ok": False, "code": exc.code}
        return {"ok": True}

    def beat(self) -> dict:
        if not self.instance_id:
            raise RuntimeError("worker instance is not registered")
        metrics = self.metrics_provider(self.resource_limits)
        self._resource_blocked = host_limits_exceeded(metrics, self.resource_limits)
        try:
            response = self.client.heartbeat(
                self.instance_id,
                status="online",
                metrics=metrics,
                idempotency_key=f"worker.heartbeat:{self.instance_id}:{uuid.uuid4().hex}",
            )
        except WorkerClientError as exc:
            event = None
            if exc.code in STICKY_PAUSE_CODES:
                with self._claim_lock:
                    self._paused.set()
                    if self.active_lease is not None:
                        event = self._abort_locked(exc.code)
            elif exc.code in STICKY_OFFLINE_CODES:
                with self._claim_lock:
                    self._offline.set()
                    if self.active_lease is not None:
                        event = self._abort_locked(exc.code)
            elif exc.code in LOSS_CODES:
                event = self._notify_loss(exc.code)
            if event is not None:
                self._notify_abort(event)
            raise
        status = response.get("instance", {}).get("status", "online")
        self.status = status
        if status in STATUS_CODES:
            with self._claim_lock:
                if status in {"paused", "resource_exceeded"}:
                    self._paused.set()
                if status == "offline":
                    self._offline.set()
                event = (
                    self._abort_locked(STATUS_CODES[status])
                    if self.active_lease is not None
                    else None
                )
            if event is not None:
                self._notify_abort(event)
        elif not self._resource_blocked:
            self._paused.clear()
            self._offline.clear()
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
                try:
                    self.beat()
                except WorkerClientError:
                    pass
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
                    self._offline.set()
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
        LOGGER.info(
            "worker online: worker_id=%s instance_id=%s",
            daemon.worker_id,
            daemon.instance_id,
        )
        daemon.run()
    finally:
        daemon.stop()


def os_log_level() -> int:
    return getattr(
        logging, os.environ.get("IMPERIAL_LOG_LEVEL", "INFO").upper(), logging.INFO
    )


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