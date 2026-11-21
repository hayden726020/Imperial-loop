import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from control_plane import api
from control_plane.schemas import (
    ActorCreate,
    BootstrapRequest,
    ProjectCreate,
    ProjectMemberCreate,
    TaskCreate,
    TaskPatch,
    TransitionRequest,
)


def run() -> None:
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-api-direct-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = api.create_app(db_url)
        service = app.state.service
        try:
            boot = api.bootstrap(BootstrapRequest(name="Governor"), service)
            governor = service.authenticate(boot["token"])
            developer_token = api.create_actor(
                ActorCreate(name="Developer", actor_type="developer"), governor, service
            )
            developer = service.authenticate(developer_token["token"])
            project = api.create_project(
                ProjectCreate(name="Direct Project"), "direct-p", governor, service
            )
            api.add_member(
                project["id"],
                ProjectMemberCreate(actor_id=developer.actor_id, project_role="developer"),
                "direct-m",
                governor,
                service,
            )
            task_body = api.create_task(
                TaskCreate(
                    project_id=project["id"],
                    title="Direct task",
                    goal="Direct handler",
                    acceptance_criteria=["read"],
                ),
                "direct-t",
                developer,
                service,
            )
            task = task_body["task"]
            patched = api.patch_task(
                task["id"],
                TaskPatch(expected_revision_no=1, title="Direct v2"),
                "direct-patch",
                developer,
                service,
            )
            assert patched["task"]["title"] == "Direct v2"
            ready = api.transition_task(
                task["id"],
                TransitionRequest(
                    transition="ready",
                    expected_lifecycle_status="draft",
                    expected_version=patched["task"]["version"],
                ),
                "direct-ready",
                developer,
                service,
            )
            assert ready["task"]["lifecycle_status"] == "ready"
            listed = api.list_tasks(None, None, 50, 0, developer, service)
            assert listed[0]["id"] == task["id"]
            stored = api.get_task(task["id"], developer, service)
            assert stored["revision"]["revision_no"] == 2
            assert api.list_revisions(task["id"], developer, service)[1]["revision_no"] == 2
            assert api.list_audit(project["id"], None, None, None, 100, governor, service)
        finally:
            app.state.database.dispose()
    print("PASS FastAPI handler contract direct checks")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"FAIL FastAPI handler contract: {type(exc).__name__}: {exc}")
        raise SystemExit(1)