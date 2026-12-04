from __future__ import annotations

import contextvars
import hashlib
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from .models import Base


_CORE_TX_ACTIVE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "imperial_core_tx_active", default=False
)
_CORE_TX_BEGUN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "imperial_core_tx_begun", default=False
)
_CORE_TX_SESSION: contextvars.ContextVar[Session | None] = contextvars.ContextVar(
    "imperial_core_tx_session", default=None
)


class _CoreGuardSession(Session):
    """核心复合事务内的 Session：只允许一次显式 ``begin()``。

    同一 ``core_transaction`` 块内顺序第二次 ``begin()`` 会形成分裂提交，
    这里在进入第二条事务前确定性抛出 ``nested_split_transaction_detected``。
    """

    def begin(self):
        if _CORE_TX_ACTIVE.get():
            if _CORE_TX_BEGUN.get():
                from .service import DomainError

                raise DomainError(
                    "nested_split_transaction_detected",
                    "a second write transaction was begun inside a core composite transaction",
                    500,
                )
            _CORE_TX_BEGUN.set(True)
        return super().begin()


class MigrationFailureError(RuntimeError):
    """迁移/备份恢复失败阻断异常。

    code 覆盖 §5.2.2 确定性错误码：
    - ``migration_failed_dirty_schema``：迁移脚本中途失败或迁移后三项校验未通过；
    - ``backup_checksum_mismatch``：恢复时备份文件实际 SHA-256 与登记值不一致。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Database:
    def __init__(self, url: str):
        self.url = url
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        self.engine = create_engine(url, connect_args=connect_args)
        if url.startswith("sqlite:///"):
            path = Path(url.removeprefix("sqlite:///"))
            if str(path) not in {":memory:", ""}:
                path.parent.mkdir(parents=True, exist_ok=True)
        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _sqlite_pragmas(connection, _record):
                cursor = connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()
        self.Session = sessionmaker(
            bind=self.engine, class_=_CoreGuardSession, expire_on_commit=False
        )

    @contextmanager
    def session(self, *, allow_reentrant: bool = False) -> Iterator[Session]:
        if _CORE_TX_ACTIVE.get() and not allow_reentrant:
            session = _CORE_TX_SESSION.get()
            if session is None:
                raise RuntimeError(
                    "core transaction is active but no bound session is available"
                )
            yield session
            return
        session = self.Session()
        try:
            yield session
        finally:
            session.close()

    @contextmanager
    def audit_session(self) -> Iterator[Session]:
        with self.session(allow_reentrant=True) as session:
            yield session

    @contextmanager
    def core_transaction(self) -> Iterator[None]:
        """单一核心写事务：一个连接、一个 Session、一次显式 begin。

        外层事务在块退出时统一提交；块内任一异常整笔回滚，绝不留先提交的
        半笔状态。块内再次 ``session()`` 复用同一绑定会话；若再显式
        ``begin()`` 则由 ``_CoreGuardSession`` 确定性阻断。
        """
        active_token = _CORE_TX_ACTIVE.set(True)
        begun_token = _CORE_TX_BEGUN.set(False)
        connection = self.engine.connect()
        session = self.Session(bind=connection)
        session_token = _CORE_TX_SESSION.set(session)
        transaction = connection.begin()
        try:
            yield
            transaction.commit()
        except BaseException:
            if transaction.is_active:
                transaction.rollback()
            raise
        finally:
            try:
                session.close()
            finally:
                try:
                    if connection.in_transaction():
                        connection.rollback()
                finally:
                    connection.close()
                    _CORE_TX_SESSION.reset(session_token)
                    _CORE_TX_BEGUN.reset(begun_token)
                    _CORE_TX_ACTIVE.reset(active_token)

    def migrate(self, *, migrations_dir: Path | None = None) -> None:
        root = migrations_dir or Path(__file__).resolve().parents[1] / "migrations"
        files = sorted(root.glob("*.sql"))
        if not files:
            raise RuntimeError("no migrations found")
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version TEXT PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)"
            )
            applied = {
                row[0]: row[1]
                for row in connection.exec_driver_sql(
                    "SELECT version, checksum FROM schema_migrations"
                ).fetchall()
            }
            for path in files:
                version = path.stem
                checksum = hashlib.sha256(path.read_bytes()).hexdigest()
                if version in applied:
                    if applied[version] != checksum:
                        raise RuntimeError(f"migration checksum mismatch: {version}")
                    continue
                script = path.read_text(encoding="utf-8")
                raw = connection.connection.driver_connection
                raw.executescript(script)
                connection.exec_driver_sql(
                    "INSERT INTO schema_migrations(version, applied_at, checksum) "
                    "VALUES (?, ?, ?)",
                    (version, _now(), checksum),
                )

    def schema_state(self) -> dict:
        with self.engine.connect() as connection:
            rows = connection.execute(
                text("SELECT version FROM schema_migrations ORDER BY version")
            ).fetchall()
        return {
            "migrations": len(rows),
            "schema_version": rows[-1][0] if rows else None,
        }

    def dispose(self) -> None:
        self.engine.dispose()

    # ------------------------------------------------------------------
    # §5.2 故障恢复契约：一致性备份 / 完整性核验 / 受控升级 / 快照恢复
    # ------------------------------------------------------------------

    def _sqlite_file_path(self) -> Path | None:
        """返回当前库的文件路径；内存库或非文件 SQLite 返回 None。"""
        if not self.url.startswith("sqlite:///"):
            return None
        path = Path(self.url.removeprefix("sqlite:///"))
        if str(path) in {":memory:", ""}:
            return None
        return path

    @staticmethod
    def _sql_migrations_dir(migrations_dir: Path | None) -> Path:
        return migrations_dir or Path(__file__).resolve().parents[1] / "migrations"

    def create_consistent_backup(self, backup_path: Path) -> dict:
        """使用 sqlite3.Connection.backup() 生成包含未 checkpoint WAL 提交的
        一致性备份；连接全部显式关闭，无锁句柄残留。"""
        source_path = self._sqlite_file_path()
        if source_path is None:
            raise RuntimeError(
                "consistent backup requires a file-backed sqlite database"
            )
        backup_path = Path(backup_path)
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        source = sqlite3.connect(str(source_path))
        try:
            destination = sqlite3.connect(str(backup_path))
            try:
                source.backup(destination)
            finally:
                destination.close()
        finally:
            source.close()
        data = backup_path.read_bytes()
        return {
            "backup_path": str(backup_path),
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data),
        }

    def verify_database_integrity(
        self, *, migrations_dir: Path | None = None
    ) -> dict:
        """执行 PRAGMA integrity_check、PRAGMA foreign_key_check 与
        schema_migrations 校验和比对；任一失败即 ok=False。"""
        root = self._sql_migrations_dir(migrations_dir)
        with self.engine.connect() as connection:
            integrity_rows = [
                row[0]
                for row in connection.execute(text("PRAGMA integrity_check"))
            ]
            fk_rows = connection.execute(
                text("PRAGMA foreign_key_check")
            ).fetchall()
            applied_rows = connection.execute(
                text(
                    "SELECT version, checksum FROM schema_migrations ORDER BY version"
                )
            ).fetchall()
        integrity = (
            "ok"
            if integrity_rows == ["ok"]
            else ("; ".join(integrity_rows) if integrity_rows else "unknown")
        )
        foreign_key_violations = [
            {"table": row[0], "rowid": row[1], "parent": row[2], "fkid": row[3]}
            for row in fk_rows
        ]
        disk_files = {path.stem: path for path in sorted(root.glob("*.sql"))}
        checksum_mismatches: list[dict] = []
        for version, stored in applied_rows:
            path = disk_files.get(version)
            if path is None:
                checksum_mismatches.append(
                    {
                        "version": version,
                        "reason": "file_missing",
                        "stored": stored,
                        "disk": None,
                    }
                )
                continue
            disk = hashlib.sha256(path.read_bytes()).hexdigest()
            if disk != stored:
                checksum_mismatches.append(
                    {
                        "version": version,
                        "reason": "checksum_mismatch",
                        "stored": stored,
                        "disk": disk,
                    }
                )
        schema_version = applied_rows[-1][0] if applied_rows else None
        return {
            "ok": (
                integrity_rows == ["ok"]
                and not foreign_key_violations
                and not checksum_mismatches
            ),
            "integrity": integrity,
            "foreign_key_violations": foreign_key_violations,
            "checksum_mismatches": checksum_mismatches,
            "schema_version": schema_version,
        }

    def migrate_with_backup(
        self, *, backup_dir: Path, migrations_dir: Path | None = None
    ) -> dict:
        """对持久化文件型 SQLite 先 create_consistent_backup，再 migrate 与
        verify_database_integrity；失败阻断启动并保留备份供确定性恢复。

        历史校验和篡改透传 RuntimeError("migration checksum mismatch: ...")；
        脚本中途失败或完整性/外键校验失败抛 MigrationFailureError(
        code="migration_failed_dirty_schema")。严禁谎称自动回滚 DDL。"""
        source_path = self._sqlite_file_path()
        backup_info: dict | None = None
        if source_path is not None:
            backup_dir = Path(backup_dir)
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_info = self.create_consistent_backup(
                backup_dir / f"{source_path.name}.pre-migration.bak"
            )
        try:
            self.migrate(migrations_dir=migrations_dir)
        except MigrationFailureError:
            raise
        except RuntimeError as exc:
            if "migration checksum mismatch" in str(exc):
                raise
            raise MigrationFailureError(
                "migration_failed_dirty_schema",
                f"migration aborted mid-script; schema may be dirty: {exc}",
            ) from exc
        except Exception as exc:
            raise MigrationFailureError(
                "migration_failed_dirty_schema",
                f"migration aborted mid-script; schema may be dirty: {exc}",
            ) from exc
        report = self.verify_database_integrity(migrations_dir=migrations_dir)
        if not report["ok"]:
            raise MigrationFailureError(
                "migration_failed_dirty_schema",
                f"post-migration verification failed: {report}",
            )
        return {
            "backup": backup_info,
            "verification": report,
            "schema_state": self.schema_state(),
        }

    def restore_database_from_backup(
        self,
        *,
        backup_path: Path,
        target_db_path: Path,
        expected_sha256: str | None = None,
        migrations_dir: Path | None = None,
    ) -> dict:
        """校验备份 SHA-256 后通过 sqlite3.Connection.backup() 恢复至目标路径
        （覆盖前安全释放引擎并清理 -wal/-shm 残留），恢复后强制复跑
        verify_database_integrity。"""
        backup_path = Path(backup_path)
        target_db_path = Path(target_db_path)
        actual_sha = hashlib.sha256(backup_path.read_bytes()).hexdigest()
        if expected_sha256 is not None and actual_sha != expected_sha256:
            raise MigrationFailureError(
                "backup_checksum_mismatch",
                "backup sha256 mismatch: "
                f"expected {expected_sha256}, actual {actual_sha}",
            )
        self.engine.dispose()
        target_db_path.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("-wal", "-shm"):
            residual = Path(str(target_db_path) + suffix)
            if residual.exists():
                residual.unlink()
        if target_db_path.exists():
            target_db_path.unlink()
        source = sqlite3.connect(str(backup_path))
        try:
            destination = sqlite3.connect(str(target_db_path))
            try:
                source.backup(destination)
            finally:
                destination.close()
        finally:
            source.close()
        restored = Database(f"sqlite:///{target_db_path.as_posix()}")
        try:
            report = restored.verify_database_integrity(
                migrations_dir=migrations_dir
            )
            if not report["ok"]:
                raise MigrationFailureError(
                    "migration_failed_dirty_schema",
                    f"restored database failed verification: {report}",
                )
        finally:
            restored.dispose()
        return {
            "restored_path": str(target_db_path),
            "backup_path": str(backup_path),
            "backup_sha256": actual_sha,
            "verification": report,
        }


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


__all__ = ["Base", "Database", "MigrationFailureError"]