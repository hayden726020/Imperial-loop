import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from control_plane.api import create_app


def bootstrap(service):
    project = service.create_project(name="Stage1 Project", description="", idempotency_key="p1")["project"]
    agent = service.create_agent(
        name="内阁", kind="agent", role="cabinet", idempotency_key="a1"
    )["agent"]
    task_body = service.create_task(
        project_id=project["id"],
        title="Control plane baseline",
        goal="Persist the ledger",
        priority="P1",
        difficulty="D2",
        acceptance_criteria=["restart keeps state"],
        constraints=["no model call"],
        created_by=agent["id"],
        idempotency_key="t1",
    )
    return project, agent, task_body["task"]


def transition(service, task, name, expected, key, expected_version=None):
    return service.transition_task(
        task["id"],
        transition=name,
        expected_lifecycle_status=expected,
        expected_version=expected_version or task["version"],
        payload={},
        actor_id=None,
        idempotency_key=key,
    )


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="imperial-stage1-") as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(db_url)
        service = app.state.service
        try:
            project, agent, task = bootstrap(service)
            assert task["id"].startswith("TASK-")
            assert task["lifecycle_status"] == "draft"

            replay = service.create_task(
                project_id=project["id"],
                title="Control plane baseline",
                goal="Persist the ledger",
                priority="P1",
                difficulty="D2",
                acceptance_criteria=["restart keeps state"],
                constraints=["no model call"],
                created_by=agent["id"],
                idempotency_key="t1",
            )["task"]
            assert replay["id"] == task["id"]

            revision = service.create_revision(
                task["id"],
                expected_revision_no=1,
                title="Revision two",
                goal="Add restart evidence",
                acceptance_criteria=["restart"],
                constraints=[],
                created_by=agent["id"],
                idempotency_key="r1",
            )
            assert revision["task"]["current_revision_no"] == 2
            try:
                service.create_revision(
                    task["id"],
                    expected_revision_no=1,
                    title="stale",
                    goal="stale",
                    acceptance_criteria=[],
                    constraints=[],
                    created_by=agent["id"],
                    idempotency_key="r-stale",
                )
            except Exception as exc:
                assert getattr(exc, "code", None) == "revision_conflict"
            else:
                raise AssertionError("stale revision did not fail")

            ready = transition(service, revision["task"], "ready", "draft", "ready-1")
            assert ready["task"]["lifecycle_status"] == "ready"
            task = ready["task"]

            worker = service.create_worker(
                name="worker-a", capabilities=["git"], resource_limits={"cpu": 2}, idempotency_key="w1"
            )["worker"]
            heartbeat = service.heartbeat(
                worker["id"], status="online", metrics={"cpu": 0.1}, idempotency_key="h1"
            )
            heartbeat_replay = service.heartbeat(
                worker["id"], status="online", metrics={"cpu": 0.1}, idempotency_key="h1"
            )
            assert heartbeat["heartbeat"]["id"] == heartbeat_replay["heartbeat"]["id"]
            assert len(service.list_heartbeats(worker["id"])) == 1

            attempt = service.create_attempt(
                task["id"],
                revision_id=task["current_revision_id"],
                worker_id=worker["id"],
                agent_id=agent["id"],
                lease_id="lease-1",
                idempotency_key="att1",
            )["attempt"]
            assert attempt["status"] == "pending"
            running = service.transition_attempt(
                attempt["id"],
                expected_status="pending",
                status="running",
                evidence={},
                actor_id=None,
                idempotency_key="att-run",
            )["attempt"]
            assert running["status"] == "running"
            done = service.transition_attempt(
                attempt["id"],
                expected_status="running",
                status="succeeded",
                evidence={"exit": 0},
                actor_id=None,
                idempotency_key="att-done",
            )["attempt"]
            assert done["status"] == "succeeded"

            task = transition(service, task, "start_execution", "ready", "g1")["task"]
            task = transition(service, task, "execution_succeeded", "running", "g2")["task"]
            task = transition(service, task, "start_test", "awaiting_test", "g3")["task"]
            task = transition(service, task, "test_passed", "testing", "g4")["task"]
            task = transition(service, task, "begin_merge", "test_passed", "g5")["task"]
            task = transition(service, task, "merge", "merge_pending", "g6")["task"]
            assert task["merge_status"] == "merged"
            task = transition(service, task, "begin_release", "merged", "g7")["task"]
            task = transition(service, task, "release", "release_pending", "g8")["task"]
            assert task["release_status"] == "released"
            assert task["execution_status"] == "succeeded"
            assert task["test_status"] == "passed"

            events = service.list_task_events(task["id"])
            assert any(item["event_type"] == "task.transition" for item in events)
            audit = service.list_audit(object_type="task", object_id=task["id"], limit=100)
            assert audit
            health = service.health()
            assert health["migrations"] == 1

            task_id = task["id"]
            events_before = events
        finally:
            app.state.database.dispose()

        restarted = create_app(db_url)
        try:
            restarted_task = restarted.state.service.get_task(task_id)["task"]
            assert restarted_task["lifecycle_status"] == "released"
            assert restarted.state.service.list_task_events(task_id) == events_before
        finally:
            restarted.state.database.dispose()

    print("PASS P1-A/B/C/D/E/F/G/H/I/J service checks")
    print("PASS P1-D restart persistence")


if __name__ == "__main__":
    try:
        run()
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)