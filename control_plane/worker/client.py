from __future__ import annotations

import json
from urllib import error, parse, request


class WorkerClientError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message


class WorkerClient:
    """Minimal loopback HTTP client used by the Worker daemon.

    The token is kept in memory only and never included in error messages
    or log output.
    """

    def __init__(self, base_url: str, token: str, *, timeout: float = 10.0):
        parsed = parse.urlparse(base_url)
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("worker client only connects to loopback hosts")
        if not token:
            raise ValueError("worker token is required")
        self.base_url = base_url.rstrip("/")
        self._token = token
        self.timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict | None = None,
        idempotency_key: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict:
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if extra_headers:
            headers.update(extra_headers)
        req = request.Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as response:
                payload = response.read().decode("utf-8")
                return json.loads(payload) if payload else {}
        except error.HTTPError as exc:
            payload = exc.read().decode("utf-8")
            try:
                detail = json.loads(payload)["error"]
            except (ValueError, KeyError, TypeError):
                detail = {"code": "http_error", "message": "request failed"}
            raise WorkerClientError(exc.code, detail.get("code", "http_error"), detail.get("message", "")) from None

    def create_worker(
        self,
        *,
        name: str,
        capabilities: list[str],
        resource_limits: dict,
        idempotency_key: str,
    ) -> dict:
        return self._request(
            "POST",
            "/api/v1/workers",
            body={
                "name": name,
                "capabilities": capabilities,
                "resource_limits": resource_limits,
            },
            idempotency_key=idempotency_key,
        )

    def register_instance(
        self,
        worker_id: str,
        *,
        boot_id: str,
        capabilities: list[str],
        resource_limits: dict,
        idempotency_key: str,
    ) -> dict:
        return self._request(
            "POST",
            f"/api/v1/workers/{worker_id}/instances",
            body={
                "worker_id": worker_id,
                "boot_id": boot_id,
                "capabilities": capabilities,
                "resource_limits": resource_limits,
            },
            idempotency_key=idempotency_key,
        )

    def heartbeat(
        self,
        instance_id: str,
        *,
        status: str,
        metrics: dict,
        idempotency_key: str,
    ) -> dict:
        return self._request(
            "POST",
            f"/api/v1/worker-instances/{instance_id}/heartbeats",
            body={"status": status, "metrics": metrics},
            idempotency_key=idempotency_key,
        )

    def offline(self, instance_id: str, *, idempotency_key: str) -> dict:
        return self._request(
            "POST",
            f"/api/v1/worker-instances/{instance_id}/offline",
            idempotency_key=idempotency_key,
        )

    def pause(self, instance_id: str, *, idempotency_key: str) -> dict:
        return self._request(
            "POST",
            f"/api/v1/worker-instances/{instance_id}/pause",
            idempotency_key=idempotency_key,
        )

    def resume(self, instance_id: str, *, idempotency_key: str) -> dict:
        return self._request(
            "POST",
            f"/api/v1/worker-instances/{instance_id}/resume",
            idempotency_key=idempotency_key,
        )

    def acquire_lease(
        self,
        task_id: str,
        *,
        worker_id: str,
        instance_id: str,
        revision_id: str,
        ttl_seconds: int | None,
        idempotency_key: str,
    ) -> dict:
        return self._request(
            "POST",
            f"/api/v1/tasks/{task_id}/leases",
            body={
                "worker_id": worker_id,
                "worker_instance_id": instance_id,
                "revision_id": revision_id,
                "ttl_seconds": ttl_seconds,
            },
            idempotency_key=idempotency_key,
        )

    def renew_lease(self, lease_id: str, *, epoch: int, ttl_seconds: int | None, idempotency_key: str) -> dict:
        return self._request(
            "POST",
            f"/api/v1/leases/{lease_id}/renew",
            body={"epoch": epoch, "ttl_seconds": ttl_seconds},
            idempotency_key=idempotency_key,
        )

    def release_lease(self, lease_id: str, *, epoch: int, idempotency_key: str) -> dict:
        return self._request(
            "POST",
            f"/api/v1/leases/{lease_id}/release",
            body={"epoch": epoch},
            idempotency_key=idempotency_key,
        )

    def transition_attempt(
        self,
        attempt_id: str,
        *,
        lease_id: str,
        lease_epoch: int,
        expected_status: str,
        status: str,
        evidence: dict,
        idempotency_key: str,
    ) -> dict:
        return self._request(
            "POST",
            f"/api/v1/attempts/{attempt_id}/transitions",
            body={
                "expected_status": expected_status,
                "status": status,
                "evidence": evidence,
            },
            idempotency_key=idempotency_key,
            extra_headers={
                "X-Lease-Id": lease_id,
                "X-Lease-Epoch": str(lease_epoch),
            },
        )