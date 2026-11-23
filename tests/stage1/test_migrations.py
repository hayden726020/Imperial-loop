import contextlib
import hashlib
import sqlite3
import tempfile
from pathlib import Path

from control_plane.db import Database

ROOT = Path(__file__).resolve().parents[2]


def test_002_backfills_existing_role_to_actor_type():
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-migration-", ignore_cleanup_errors=True
    ) as directory:
        db_path = Path(directory) / "ledger.db"
        with contextlib.closing(sqlite3.connect(db_path)) as connection:
            connection.executescript((ROOT / "migrations" / "001_initial.sql").read_text(encoding="utf-8"))
            connection.execute(
                "CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL, checksum TEXT NOT NULL)"
            )
            checksum = hashlib.sha256(
                (ROOT / "migrations" / "001_initial.sql").read_bytes()
            ).hexdigest()
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at, checksum) VALUES (?, ?, ?)",
                ("001_initial", "2026-11-20T00:00:00+00:00", checksum),
            )
            connection.execute(
                "INSERT INTO agent_identities(id, name, kind, role, status, created_at, updated_at, version) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("AG-legacy", "Legacy Governor", "human", "supreme_governor", "active", "2026-11-20", "2026-11-20", 1),
            )
            connection.commit()

        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate()
        finally:
            database.dispose()

        with contextlib.closing(sqlite3.connect(db_path)) as connection:
            row = connection.execute(
                "SELECT actor_type, token_hash FROM agent_identities WHERE id='AG-legacy'"
            ).fetchone()
            migrations = connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        assert row == ("supreme_governor", None)
        migration_files = sorted((ROOT / "migrations").glob("*.sql"))
        assert migrations == [(path.stem,) for path in migration_files]
        assert [item[0] for item in migrations[:3]] == [
            "001_initial",
            "002_ledger_v01",
            "003_worker_leases_v02",
        ]