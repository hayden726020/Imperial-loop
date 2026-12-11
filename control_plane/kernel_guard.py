"""ADR-08 §7 核心强制内核守卫：``MandatoryKernelGuard`` 与 ``KernelUnavailableError``。

启动期与关键门禁前核验八项不可绕过安全不变量：数据库完整性、外键、迁移校验和、
八项核心组件非空且自检通过、5 类外部适配器注册表合规冻结，并不存在任何关闭
鉴权/预算/门禁/审计的 bypass 标志。任一不满足即 Fail-Closed。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Mapping

from sqlalchemy import text


class KernelUnavailableError(RuntimeError):
    """核心强制内核组件缺失、未就绪或完整性异常。

    ``code`` 覆盖 §7.2 确定性错误码：
    - ``mandatory_service_unavailable``（启动阻断 / HTTP 503）
    - ``security_invariant_bypass_forbidden``（启动阻断 / HTTP 403）
    - ``nested_split_transaction_detected``（500 回滚阻断，由事务守卫抛出）
    """

    def __init__(self, code: str, component: str, message: str):
        super().__init__(message)
        self.code = code
        self.component = component
        self.message = message


DEFAULT_REQUIRED_COMPONENTS = (
    "database_integrity",
    "auth_identity",
    "rbac_mandate",
    "budget_engine",
    "lease_fencing",
    "scheduler",
    "merge_gate",
    "audit_logger",
    "watchdog",
)

DEFERRED_STAGE_COMPONENTS = frozenset({"event_engine", "memory_engine"})

BYPASS_ENV_NAMES = frozenset(
    {
        "IMPERIAL_DISABLE_AUTH",
        "IMPERIAL_SKIP_MANDATE",
        "IMPERIAL_BYPASS_MANDATE",
        "IMPERIAL_DISABLE_BUDGET",
        "IMPERIAL_DISABLE_FENCING",
        "IMPERIAL_SKIP_MERGE_GATE",
        "IMPERIAL_DISABLE_AUDIT",
        "IMPERIAL_DISABLE_RBAC",
    }
)

BYPASS_FLAG_KEYS = frozenset(
    {
        "disable_auth",
        "skip_mandate",
        "bypass_mandate",
        "disable_budget",
        "disable_fencing",
        "skip_merge_gate",
        "disable_audit",
        "disable_rbac",
    }
)

COMPONENT_TABLES = {
    "auth_identity": "agent_identities",
    "rbac_mandate": "task_mandates",
    "budget_engine": "budget_pools",
    "lease_fencing": "execution_leases",
    "scheduler": "worker_pool_queue",
    "merge_gate": "merge_records",
    "audit_logger": "audit_events",
    "watchdog": "watchdog_findings",
}

_TRUTHY = frozenset({"1", "true", "yes", "on", "enabled"})


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in _TRUTHY
    return bool(value)


class _SchemaComponent:
    """以核心表 schema 存在性自检的轻量内核组件句柄。"""

    def __init__(self, database, name: str, table: str):
        self.database = database
        self.name = name
        self.table = table

    def health_check(self) -> dict:
        with self.database.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name = :table"
                ),
                {"table": self.table},
            ).fetchone()
        return {"ready": row is not None, "component": self.name, "table": self.table}


def build_default_kernel_components(database) -> dict[str, _SchemaComponent]:
    return {
        name: _SchemaComponent(database, name, table)
        for name, table in COMPONENT_TABLES.items()
    }


class MandatoryKernelGuard:
    def __init__(
        self,
        database,
        *,
        components: Mapping[str, Any] | None = None,
        adapters: Any = None,
        security_flags: Mapping[str, Any] | None = None,
        migrations_dir: Path | None = None,
    ):
        self.database = database
        self.components = dict(components) if components else {}
        self.adapters = adapters
        self.security_flags = dict(security_flags) if security_flags else {}
        self.migrations_dir = migrations_dir

    def verify_ready(
        self, required_components=DEFAULT_REQUIRED_COMPONENTS
    ) -> dict:
        self._check_bypass_flags()
        self._check_database_integrity()
        ready: dict[str, str] = {}
        for name in required_components:
            if name == "database_integrity":
                ready[name] = "ok"
                continue
            if name in DEFERRED_STAGE_COMPONENTS:
                raise KernelUnavailableError(
                    "mandatory_service_unavailable",
                    name,
                    f"kernel component '{name}' is not mounted in this phase; "
                    "refusing a NoOp placeholder",
                )
            component = self.components.get(name)
            if component is None:
                raise KernelUnavailableError(
                    "mandatory_service_unavailable",
                    name,
                    f"mandatory kernel component '{name}' is missing or failed to initialize",
                )
            self._self_check(name, component)
            ready[name] = "ok"
        if self.adapters is not None:
            from .adapters.boundaries import (
                StartupIntegrityError,
                validate_adapter_registry,
            )

            try:
                validate_adapter_registry(self.adapters)
            except StartupIntegrityError as exc:
                raise KernelUnavailableError(
                    "mandatory_service_unavailable",
                    "adapter_registry",
                    f"adapter registry is not a frozen compliant registry: {exc}",
                ) from exc
        return {
            "ready": True,
            "components": ready,
            "schema_version": self._schema_version(),
        }

    def _check_bypass_flags(self) -> None:
        for name in sorted(BYPASS_ENV_NAMES):
            if _truthy(os.environ.get(name)):
                raise KernelUnavailableError(
                    "security_invariant_bypass_forbidden",
                    name,
                    f"security bypass flag '{name}' is set; fail-closed",
                )
        for key, value in self.security_flags.items():
            if (
                str(key).strip().lower() in BYPASS_FLAG_KEYS
                and _truthy(value)
            ):
                raise KernelUnavailableError(
                    "security_invariant_bypass_forbidden",
                    str(key),
                    f"security bypass flag '{key}' is enabled; fail-closed",
                )

    def _migrations_root(self) -> Path:
        return self.migrations_dir or (
            Path(__file__).resolve().parents[1] / "migrations"
        )

    def _check_database_integrity(self) -> None:
        with self.database.engine.connect() as connection:
            integrity = [
                row[0]
                for row in connection.execute(text("PRAGMA integrity_check"))
            ]
            foreign_keys = connection.execute(text("PRAGMA foreign_keys")).scalar()
            applied = connection.execute(
                text("SELECT version, checksum FROM schema_migrations")
            ).fetchall()
        if integrity != ["ok"]:
            raise KernelUnavailableError(
                "mandatory_service_unavailable",
                "database_integrity",
                f"PRAGMA integrity_check failed: {integrity}",
            )
        if int(foreign_keys) != 1:
            raise KernelUnavailableError(
                "mandatory_service_unavailable",
                "database_integrity",
                "PRAGMA foreign_keys is not enabled (must be 1)",
            )
        disk = {
            path.stem: path
            for path in sorted(self._migrations_root().glob("*.sql"))
        }
        for version, stored in applied:
            path = disk.get(version)
            if path is None:
                raise KernelUnavailableError(
                    "mandatory_service_unavailable",
                    "database_integrity",
                    f"applied migration '{version}' has no on-disk file",
                )
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != stored:
                raise KernelUnavailableError(
                    "mandatory_service_unavailable",
                    "database_integrity",
                    f"applied migration '{version}' checksum mismatch",
                )

    def _schema_version(self) -> str | None:
        with self.database.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT version FROM schema_migrations "
                    "ORDER BY version DESC LIMIT 1"
                )
            ).fetchone()
        return row[0] if row else None

    def _self_check(self, name: str, component: Any) -> None:
        for attribute in ("verify_ready", "health_check", "self_check"):
            checker = getattr(component, attribute, None)
            if callable(checker):
                try:
                    result = checker()
                except KernelUnavailableError:
                    raise
                except Exception as exc:
                    raise KernelUnavailableError(
                        "mandatory_service_unavailable",
                        name,
                        f"kernel component '{name}' self-check raised: {exc}",
                    ) from exc
                if result is False or result is None:
                    raise KernelUnavailableError(
                        "mandatory_service_unavailable",
                        name,
                        f"kernel component '{name}' self-check failed",
                    )
                if isinstance(result, dict) and result.get("ready") is False:
                    raise KernelUnavailableError(
                        "mandatory_service_unavailable",
                        name,
                        f"kernel component '{name}' self-check reported not ready",
                    )
                return


__all__ = [
    "DEFAULT_REQUIRED_COMPONENTS",
    "DEFERRED_STAGE_COMPONENTS",
    "KernelUnavailableError",
    "MandatoryKernelGuard",
    "build_default_kernel_components",
]
