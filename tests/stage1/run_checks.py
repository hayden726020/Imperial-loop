import inspect
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from control_plane.api import create_app
from tests.stage1 import test_ledger, test_restart
from tests.stage1.asgi_client import SyncASGIClient

TESTS = [
    ("TEST-01", test_ledger.test_test_01_task_creation_and_sqlite_persistence),
    ("TEST-02", test_ledger.test_test_02_task_version_increment_and_history),
    ("TEST-03", test_ledger.test_test_03_stale_and_concurrent_revision_protection),
    ("TEST-04", test_ledger.test_test_04_idempotency),
    ("TEST-05", test_ledger.test_test_05_authentication_rbac_and_project_isolation),
    ("TEST-06", test_ledger.test_test_06_six_state_lifecycle_and_illegal_transitions),
    ("TEST-07", test_restart.test_test_07_restart_persists_task_revision_event_audit),
    ("TEST-08", test_ledger.test_test_08_event_and_audit_consistency),
    ("TEST-09", test_ledger.test_test_09_errors_and_not_found),
]


def run_one(name: str, function) -> None:
    parameters = inspect.signature(function).parameters
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(db_url)
        try:
            client = SyncASGIClient(app)
            if "db_url" in parameters:
                function(client, db_url)
            else:
                function(client)
        finally:
            app.state.database.dispose()
    print(f"PASS {name} {function.__name__}")


def main() -> int:
    failures = 0
    for name, function in TESTS:
        try:
            run_one(name, function)
        except Exception:
            failures += 1
            print(f"FAIL {name} {function.__name__}")
            traceback.print_exc()
    print(f"RESULT {'PASS' if failures == 0 else 'FAIL'} ({len(TESTS) - failures}/{len(TESTS)})")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())