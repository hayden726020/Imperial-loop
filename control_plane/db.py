from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from .models import Base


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
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.Session()
        try:
            yield session
        finally:
            session.close()

    def migrate(self) -> None:
        root = Path(__file__).resolve().parents[1] / "migrations"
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


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


__all__ = ["Base", "Database"]