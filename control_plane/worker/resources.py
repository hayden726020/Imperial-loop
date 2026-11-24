from __future__ import annotations

import os
import tempfile

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is an optional runtime dependency
    psutil = None


def _static_slots() -> int | None:
    raw = os.environ.get("IMPERIAL_WORKER_SLOTS")
    if not raw:
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        return None


def host_limits_exceeded(metrics: dict | None, limits: dict | None = None) -> bool:
    """Return True only when a declared host limit is exceeded.

    Missing metrics or missing limits are not treated as violations; the
    control plane remains the authoritative conservative gatekeeper.
    """
    metrics = metrics or {}
    limits = limits or {}
    for key in ("cpu_percent", "memory_mb", "disk_mb"):
        limit = limits.get(key)
        value = metrics.get(key)
        if limit is None or value is None:
            continue
        try:
            if float(value) > float(limit):
                return True
        except (TypeError, ValueError):
            continue
    return False


def collect_metrics(limits: dict | None = None) -> dict:
    """Collect host capacity/usage and daemon process metrics separately.

    Host metrics (used for admission/hard limits):
    - ``host_cpu_percent``: host CPU utilization 0-100.
    - ``host_memory_total_mb`` / ``host_memory_used_mb`` / ``host_memory_available_mb``.
    - ``disk_used_mb`` / ``disk_free_mb`` on the scratch/temp partition.

    Process metrics (observability only, not used as host limits):
    - ``process_memory_mb``: daemon process RSS.
    - ``process_cpu_percent``: daemon process CPU normalized to 0-100.

    Backward-compatible aliases (``cpu_percent``, ``memory_mb``, ``disk_mb``)
    map to host metrics. Missing values are not reported; the control plane
    conservatively rejects missing metrics for declared hard limits.
    """
    metrics: dict = {}
    slots = _static_slots()
    if slots is not None:
        metrics["slots"] = slots
    if psutil is None:
        return metrics
    try:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(tempfile.gettempdir())
        process = psutil.Process()
        cores = max(1, psutil.cpu_count() or 1)
        host_cpu = round(float(psutil.cpu_percent(interval=0.1)), 2)
        metrics.update(
            {
                "host_cpu_percent": host_cpu,
                "host_memory_total_mb": int(memory.total / (1024 * 1024)),
                "host_memory_used_mb": int(memory.used / (1024 * 1024)),
                "host_memory_available_mb": int(memory.available / (1024 * 1024)),
                "disk_used_mb": int(disk.used / (1024 * 1024)),
                "disk_free_mb": int(disk.free / (1024 * 1024)),
                "process_memory_mb": int(process.memory_info().rss / (1024 * 1024)),
                "process_cpu_percent": round(
                    float(process.cpu_percent(interval=None)) / cores, 2
                ),
                "cpu_percent": host_cpu,
                "memory_mb": int(memory.used / (1024 * 1024)),
                "disk_mb": int(disk.used / (1024 * 1024)),
            }
        )
    except (OSError, RuntimeError):
        return {}
    return metrics
