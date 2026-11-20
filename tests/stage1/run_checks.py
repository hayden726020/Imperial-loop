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
    ("P1-A", test_ledger.test_p1_a_project_agent_task_are_readable),
    ("P1-B", test_ledger.test_p1_b_stable_task_id_and_idempotent_create),
    ("P1-C", test_ledger.test_p1_c_revision_optimistic_version_protection),
    ("P1-D", test_restart.test_p1_d_restart_keeps_task_and_events),
    ("P1-E", test_ledger.test_p1_e_worker_heartbeat_is_idempotent),
    ("P1-F", test_ledger.test_p1_f_execution_attempt_and_status_preconditions),
    ("P1-G", test_ledger.test_p1_g_execution_test_merge_release_are_distinct),
    ("P1-H", test_ledger.test_p1_h_idempotency_and_state_conflicts),
    ("P1-I", test_ledger.test_p1_i_read_contract_for_future_gui),
    ("P1-J", test_ledger.test_p1_j_migration_replay_and_health),
]


def run_one(name: str, function) -> None:
    parameters = inspect.signature(function).parameters
    with tempfile.TemporaryDirectory(prefix="imperial-stage1-") as directory:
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