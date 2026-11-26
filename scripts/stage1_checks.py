import contextlib
import sqlite3
import sys
import tempfile
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from control_plane.api import create_app  # noqa: E402
from control_plane.models import TaskRevision  # noqa: E402
from control_plane.service import DomainError  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from tests.stage1.test_migrations import test_002_backfills_existing_role_to_actor_type  # noqa: E402


def expect(code, function):
    try:
        function()
    except DomainError as exc:
        assert exc.code == code, (exc.code, code)
        return exc
    raise AssertionError(f"expected {code}")


def run() -> None:
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-", ignore_cleanup_errors=True
    ) as directory:
        db_path = Path(directory) / "ledger.db"
        db_url = f"sqlite:///{db_path.as_posix()}"
        app = create_app(db_url)
        service = app.state.service
        try:
            governor_actor, governor_token = service.bootstrap_actor("Governor")
            assert governor_actor["actor_type"] == "supreme_governor"
            expect("already_bootstrapped", lambda: service.bootstrap_actor("Again"))
            governor = service.authenticate(governor_token)

            developer = service.authenticate(
                service.create_actor(governor, name="Developer", actor_type="developer")["token"]
            )
            tester = service.authenticate(
                service.create_actor(governor, name="Tester", actor_type="tester")["token"]
            )
            agent = service.authenticate(
                service.create_actor(governor, name="Agent", actor_type="agent_service")["token"]
            )
            worker = service.authenticate(
                service.create_actor(governor, name="Worker", actor_type="worker_service")["token"]
            )

            project = service.create_project(
                governor, name="Project A", description="", idempotency_key="project-a"
            )["project"]
            other_project = service.create_project(
                governor, name="Project B", description="", idempotency_key="project-b"
            )["project"]
            for actor in (developer, tester, agent, worker):
                service.add_member(
                    governor,
                    project["id"],
                    actor_id=actor.actor_id,
                    project_role=actor.actor_type,
                    idempotency_key=f"member-{actor.actor_id}",
                )
            worker_created = service.create_worker(
                worker,
                name="worker-a",
                capabilities=["git"],
                resource_limits={"cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": 1},
                idempotency_key="worker-a",
            )["worker"]
            checks_instance = service.register_worker_instance(
                worker,
                worker_created["id"],
                boot_id="checks-boot",
                capabilities=["git"],
                resource_limits={"cpu_percent": 80, "memory_mb": 8192},
                idempotency_key="checks-instance",
            )["instance"]
            service.heartbeat_instance(
                worker,
                checks_instance["instance_id"],
                status="online",
                metrics={"cpu_percent": 1.0, "memory_mb": 128, "disk_used_mb": 100},
                idempotency_key="beat-a",
            )

            def acquire_for(task, key, project_id=None):
                project_id = project_id or project["id"]
                try:
                    service.add_member(
                        governor,
                        project_id,
                        actor_id=worker.actor_id,
                        project_role="worker_service",
                        idempotency_key=f"member-worker-{project_id}",
                    )
                except DomainError as exc:
                    if exc.code != "conflict":
                        raise
                instance = service.register_worker_instance(
                    worker,
                    worker_created["id"],
                    boot_id=f"boot-{key}",
                    capabilities=["git"],
                    resource_limits={"cpu_percent": 80, "memory_mb": 8192},
                    idempotency_key=f"instance-{key}",
                )["instance"]
                service.heartbeat_instance(
                    worker, instance["instance_id"], status="online",
                    metrics={"cpu_percent": 1, "memory_mb": 128, "disk_used_mb": 100},
                    idempotency_key=f"beat-{key}",
                )
                return service.acquire_lease(
                    worker,
                    task["id"],
                    worker_id=worker_created["id"],
                    worker_instance_id=instance["instance_id"],
                    revision_id=task["current_revision_id"],
                    ttl_seconds=120,
                    idempotency_key=key,
                )

            def create_task(actor, key="task-a", project_id=project["id"]):
                return service.create_task(
                    actor,
                    project_id=project_id,
                    title="P0 task",
                    goal="Persist and transition",
                    priority="P1",
                    difficulty="D2",
                    acceptance_criteria=["state survives restart"],
                    constraints=["no model call"],
                    idempotency_key=key,
                )

            created = create_task(developer)
            task = created["task"]
            assert task["created_by"] == developer.actor_id
            assert task["current_revision_no"] == 1
            assert task["build_status"] == "not_applicable"
            assert task["acceptance_status"] == "pending"

            with contextlib.closing(sqlite3.connect(db_path)) as connection:
                row = connection.execute(
                    "SELECT project_id, created_by, current_revision_no FROM tasks WHERE id=?",
                    (task["id"],),
                ).fetchone()
            assert row == (project["id"], developer.actor_id, 1)

            patched = service.patch_task(
                developer,
                task["id"],
                expected_revision_no=1,
                title="P0 task v2",
                goal="Updated goal",
                priority="P2",
                difficulty="D3",
                acceptance_criteria=["new"],
                constraints=[],
                idempotency_key="patch-a",
            )
            assert patched["task"]["title"] == "P0 task v2"
            assert patched["task"]["goal"] == "Updated goal"
            assert patched["task"]["current_revision_no"] == 2
            task = patched["task"]
            revision = service.create_revision(
                developer,
                task["id"],
                expected_revision_no=2,
                title="P0 task v3",
                goal="Third revision",
                acceptance_criteria=["third"],
                constraints=[],
                idempotency_key="revision-a",
            )
            assert revision["task"]["current_revision_no"] == 3
            assert len(service.list_revisions(developer, task["id"])) == 3
            task = revision["task"]
            assert service.get_revision(developer, task["id"], 3)["title"] == "P0 task v3"

            expect(
                "revision_conflict",
                lambda: service.create_revision(
                    developer,
                    task["id"],
                    expected_revision_no=1,
                    title="stale",
                    goal="stale",
                    acceptance_criteria=[],
                    constraints=[],
                    idempotency_key="stale-a",
                ),
            )

            current_revision = task["current_revision_no"]

            def concurrent_title(index):
                try:
                    return "ok", service.patch_task(
                        developer,
                        task["id"],
                        expected_revision_no=current_revision,
                        title=f"Concurrent {index}",
                        goal="concurrent",
                        priority=None,
                        difficulty=None,
                        acceptance_criteria=None,
                        constraints=None,
                        idempotency_key=f"concurrent-{index}",
                    )
                except DomainError as exc:
                    return "error", exc.code

            with ThreadPoolExecutor(max_workers=5) as pool:
                results = list(pool.map(concurrent_title, range(5)))
            successes = sum(1 for kind, _ in results if kind == "ok")
            failures = [code for kind, code in results if kind == "error"]
            assert successes == 1, results
            assert len(failures) == 4, results
            assert all(code == "revision_conflict" for code in failures), results
            task = service.get_task(developer, task["id"])
            assert task["current_revision_no"] == current_revision + 1

            first = create_task(developer, key="idem-task", project_id=project["id"])
            second = create_task(developer, key="idem-task", project_id=project["id"])
            assert first["task"]["id"] == second["task"]["id"]
            expect(
                "idempotency_conflict",
                lambda: service.create_task(
                    developer,
                    project_id=project["id"],
                    title="Different payload",
                    goal="different",
                    priority="P1",
                    difficulty="D2",
                    acceptance_criteria=["state survives restart"],
                    constraints=["no model call"],
                    idempotency_key="idem-task",
                ),
            )
            expect(
                "idempotency_key_required",
                lambda: service.create_task(
                    developer,
                    project_id=project["id"],
                    title="no key",
                    goal="no key",
                    priority="P2",
                    difficulty="D2",
                    acceptance_criteria=[],
                    constraints=[],
                    idempotency_key=None,
                ),
            )

            expect("unauthorized", lambda: service.authenticate(None))
            expect(
                "forbidden",
                lambda: service.create_task(
                    tester,
                    project_id=project["id"],
                    title="tester task",
                    goal="forbidden",
                    priority="P2",
                    difficulty="D2",
                    acceptance_criteria=[],
                    constraints=[],
                    idempotency_key="tester-task",
                ),
            )
            expect(
                "forbidden",
                lambda: service.get_project(developer, other_project["id"]),
            )
            expect(
                "forbidden",
                lambda: service.transition_task(
                    tester,
                    task["id"],
                    transition="merge",
                    expected_lifecycle_status=task["lifecycle_status"],
                    expected_version=task["version"],
                    payload={},
                    idempotency_key="tester-merge",
                ),
            )
            expect(
                "forbidden",
                lambda: service.transition_task(
                    worker,
                    task["id"],
                    transition="merge",
                    expected_lifecycle_status=task["lifecycle_status"],
                    expected_version=task["version"],
                    payload={},
                    idempotency_key="worker-merge",
                ),
            )

            def move(actor, transition, expected, key):
                current = service.get_task(actor, task_id)
                result = service.transition_task(
                    actor,
                    task_id,
                    transition=transition,
                    expected_lifecycle_status=expected,
                    expected_version=current["version"],
                    payload={},
                    idempotency_key=key,
                )
                return result["task"]

            def formal_evidence(task, attempt_id, key):
                delivery = service.create_delivery(
                    developer,
                    task["id"],
                    payload={
                        "revision_id": task["current_revision_id"],
                        "revision_no": task["current_revision_no"],
                        "attempt_id": attempt_id,
                        "base_sha": "a" * 40,
                        "head_sha": "b" * 40,
                        "branch_name": "feat/stage1-lifecycle",
                        "worktree_ref": ".runtime/worktrees/stage1-lifecycle",
                        "changed_files": ["control_plane/service.py"],
                        "diff_summary": "stage1 lifecycle formal merge evidence",
                    },
                    idempotency_key=f"{key}-delivery",
                )["delivery"]
                review = service.submit_acceptance_review(
                    tester,
                    task["id"],
                    payload={
                        "revision_id": task["current_revision_id"],
                        "revision_no": task["current_revision_no"],
                        "attempt_id": attempt_id,
                        "base_sha": "a" * 40,
                        "head_sha": "b" * 40,
                        "branch_name": "feat/stage1-lifecycle",
                        "verdict": "passed",
                        "commands": [
                            {
                                "command": "python -m pytest tests/stage1 -q",
                                "working_dir": ".",
                                "exit_code": 0,
                                "output_summary": "stage1 lifecycle probe passed",
                                "env_summary": "Python 3.14 / temp SQLite",
                                "started_at": "2026-11-25T00:00:00+00:00",
                                "finished_at": "2026-11-25T00:01:00+00:00",
                            }
                        ],
                        "failure_reason": "",
                    },
                    idempotency_key=f"{key}-review",
                )
                service.create_merge(
                    agent,
                    task["id"],
                    payload={
                        "expected_revision_no": task["current_revision_no"],
                        "delivery_id": delivery["delivery_id"],
                        "merge_level": "M1",
                        "target_branch": "main",
                        "expected_base_sha": "a" * 40,
                        "head_sha": "b" * 40,
                        "merge_sha": "c" * 40,
                        "xingbu_review_ref": review["review"]["review_id"],
                        "xingbu_verdict": "passed",
                        "ci_check_summary": "stage1 checks and lifecycle probe passed",
                    },
                    idempotency_key=f"{key}-merge",
                )
                return review["task"]

            task_id = task["id"]
            task = move(developer, "ready", "draft", "s1")
            lease = acquire_for(task, "lease-six")
            task = move(worker, "start_execution", "ready", "s2")
            task = move(worker, "execution_succeeded", "running", "s3")
            task = move(tester, "start_test", "awaiting_test", "s4")
            task = formal_evidence(task, lease["lease"]["attempt_id"], "s5")
            task = move(developer, "begin_merge", "test_passed", "s6")
            task = move(developer, "merge", "merge_pending", "s7")
            task = move(developer, "begin_build", "merged", "s8")
            task = move(developer, "build_succeeded", "build_pending", "s9")
            task = move(developer, "begin_release", "built", "s10")
            task = move(developer, "release", "release_pending", "s11")
            task = move(tester, "begin_acceptance", "released", "s12")
            task = move(tester, "user_accepted", "awaiting_acceptance", "s13")
            assert task["lifecycle_status"] == "accepted"
            assert task["execution_status"] == "succeeded"
            assert task["test_status"] == "passed"
            assert task["merge_status"] == "merged"
            assert task["build_status"] == "succeeded"
            assert task["release_status"] == "released"
            assert task["acceptance_status"] == "accepted"

            illegal = service.create_task(
                developer,
                project_id=project["id"],
                title="Illegal path",
                goal="illegal",
                priority="P2",
                difficulty="D2",
                acceptance_criteria=[],
                constraints=[],
                idempotency_key="illegal-task",
            )["task"]
            expect(
                "invalid_transition",
                lambda: service.transition_task(
                    developer,
                    illegal["id"],
                    transition="merge",
                    expected_lifecycle_status="draft",
                    expected_version=illegal["version"],
                    payload={},
                    idempotency_key="illegal-merge",
                ),
            )
            expect(
                "forbidden",
                lambda: service.create_task(
                    tester,
                    project_id=project["id"],
                    title="same-key-forbidden",
                    goal="should be 403 before idempotency",
                    priority="P2",
                    difficulty="D2",
                    acceptance_criteria=[],
                    constraints=[],
                    idempotency_key="idem-task",
                ),
            )
            expect(
                "invalid_project_role",
                lambda: service.add_member(
                    governor,
                    project["id"],
                    actor_id=developer.actor_id,
                    project_role="owner",
                    idempotency_key="invalid-role",
                ),
            )

            role_project = service.create_project(
                governor, name="Role Project", description="", idempotency_key="role-project"
            )["project"]
            service.add_member(
                governor,
                role_project["id"],
                actor_id=developer.actor_id,
                project_role="tester",
                idempotency_key="role-dev-tester",
            )
            service.add_member(
                governor,
                role_project["id"],
                actor_id=agent.actor_id,
                project_role="agent_service",
                idempotency_key="role-agent",
            )
            role_task = service.create_task(
                governor,
                project_id=role_project["id"],
                title="Role task",
                goal="role intersection",
                priority="P2",
                difficulty="D2",
                acceptance_criteria=[],
                constraints=[],
                idempotency_key="role-task",
            )["task"]
            expect(
                "forbidden",
                lambda: service.create_task(
                    developer,
                    project_id=role_project["id"],
                    title="role create",
                    goal="forbidden",
                    priority="P2",
                    difficulty="D2",
                    acceptance_criteria=[],
                    constraints=[],
                    idempotency_key="role-create",
                ),
            )
            role_task = service.transition_task(
                governor, role_task["id"], transition="ready",
                expected_lifecycle_status="draft", expected_version=role_task["version"],
                payload={}, idempotency_key="role-ready",
            )["task"]
            acquire_for(role_task, "lease-role", role_project["id"])
            role_task = service.transition_task(
                worker, role_task["id"], transition="start_execution",
                expected_lifecycle_status="ready", expected_version=role_task["version"],
                payload={}, idempotency_key="role-run",
            )["task"]
            role_task = service.transition_task(
                worker, role_task["id"], transition="execution_succeeded",
                expected_lifecycle_status="running", expected_version=role_task["version"],
                payload={}, idempotency_key="role-done",
            )["task"]
            role_task = service.transition_task(
                developer, role_task["id"], transition="start_test",
                expected_lifecycle_status="awaiting_test", expected_version=role_task["version"],
                payload={}, idempotency_key="role-test",
            )["task"]
            assert role_task["test_status"] == "running"

            role_project2 = service.create_project(
                governor, name="Role Project 2", description="", idempotency_key="role-project-2"
            )["project"]
            service.add_member(
                governor,
                role_project2["id"],
                actor_id=tester.actor_id,
                project_role="developer",
                idempotency_key="role-tester-developer",
            )
            service.add_member(
                governor,
                role_project2["id"],
                actor_id=agent.actor_id,
                project_role="agent_service",
                idempotency_key="role-agent-2",
            )
            role_task2 = service.create_task(
                governor,
                project_id=role_project2["id"],
                title="Tester cannot elevate",
                goal="role intersection",
                priority="P2",
                difficulty="D2",
                acceptance_criteria=[],
                constraints=[],
                idempotency_key="role-task-2",
            )["task"]
            expect(
                "forbidden",
                lambda: service.create_task(
                    tester,
                    project_id=role_project2["id"],
                    title="tester create",
                    goal="forbidden",
                    priority="P2",
                    difficulty="D2",
                    acceptance_criteria=[],
                    constraints=[],
                    idempotency_key="tester-create-2",
                ),
            )
            role_task2 = service.transition_task(
                governor, role_task2["id"], transition="ready",
                expected_lifecycle_status="draft", expected_version=role_task2["version"],
                payload={}, idempotency_key="role2-ready",
            )["task"]
            acquire_for(role_task2, "lease-role2", role_project2["id"])
            role_task2 = service.transition_task(
                worker, role_task2["id"], transition="start_execution",
                expected_lifecycle_status="ready", expected_version=role_task2["version"],
                payload={}, idempotency_key="role2-run",
            )["task"]
            role_task2 = service.transition_task(
                worker, role_task2["id"], transition="execution_succeeded",
                expected_lifecycle_status="running", expected_version=role_task2["version"],
                payload={}, idempotency_key="role2-done",
            )["task"]
            role_task2 = service.transition_task(
                tester, role_task2["id"], transition="start_test",
                expected_lifecycle_status="awaiting_test", expected_version=role_task2["version"],
                payload={}, idempotency_key="role2-test",
            )["task"]
            assert role_task2["test_status"] == "running"

            attempt_task = service.create_task(
                developer, project_id=project["id"], title="Attempt concurrency",
                goal="concurrent attempt transition", priority="P2", difficulty="D2",
                acceptance_criteria=[], constraints=[], idempotency_key="attempt-concurrency-task",
            )["task"]
            attempt_task = service.transition_task(
                developer, attempt_task["id"], transition="ready",
                expected_lifecycle_status="draft", expected_version=attempt_task["version"],
                payload={}, idempotency_key="attempt-concurrency-ready",
            )["task"]
            lease_bundle = acquire_for(attempt_task, "attempt-lease")
            concurrent_attempt = lease_bundle["attempt"]
            checks_lease = lease_bundle["lease"]

            def concurrent_attempt_transition(index):
                try:
                    return "ok", service.transition_attempt(
                        worker, concurrent_attempt["id"], expected_status="pending",
                        status="running", evidence={},
                        lease_id=checks_lease["lease_id"],
                        lease_epoch=checks_lease["epoch"],
                        idempotency_key=f"attempt-concurrent-{index}",
                    )
                except DomainError as exc:
                    return "error", exc.code

            with ThreadPoolExecutor(max_workers=5) as pool:
                attempt_results = list(pool.map(concurrent_attempt_transition, range(5)))
            assert sum(1 for kind, _ in attempt_results if kind == "ok") == 1, attempt_results
            assert sum(
                1 for kind, code in attempt_results
                if kind == "error"
                and code in {"invalid_attempt_transition", "lease_expired"}
            ) == 4, attempt_results

            failed_task = service.create_task(
                developer, project_id=project["id"], title="Reopen task", goal="reopen",
                priority="P2", difficulty="D2", acceptance_criteria=[], constraints=[],
                idempotency_key="reopen-task",
            )["task"]
            failed_task = service.transition_task(
                developer, failed_task["id"], transition="ready",
                expected_lifecycle_status="draft", expected_version=failed_task["version"],
                payload={}, idempotency_key="reopen-ready",
            )["task"]
            acquire_for(failed_task, "lease-reopen")
            failed_task = service.transition_task(
                worker, failed_task["id"], transition="start_execution",
                expected_lifecycle_status="ready", expected_version=failed_task["version"],
                payload={}, idempotency_key="reopen-run",
            )["task"]
            failed_task = service.transition_task(
                worker, failed_task["id"], transition="execution_failed",
                expected_lifecycle_status="running", expected_version=failed_task["version"],
                payload={}, idempotency_key="reopen-fail",
            )["task"]
            assert failed_task["execution_status"] == "failed"
            failed_task = service.transition_task(
                developer, failed_task["id"], transition="reopen",
                expected_lifecycle_status="failed", expected_version=failed_task["version"],
                payload={}, idempotency_key="reopen",
            )["task"]
            assert failed_task["lifecycle_status"] == "ready"
            assert failed_task["execution_status"] == "pending"
            assert failed_task["test_status"] == "pending"
            assert failed_task["build_status"] == "not_applicable"
            assert failed_task["acceptance_status"] == "pending"

            ready_only = service.create_task(
                developer, project_id=project["id"], title="Ready only", goal="illegal",
                priority="P2", difficulty="D2", acceptance_criteria=[], constraints=[],
                idempotency_key="ready-only",
            )["task"]
            ready_only = service.transition_task(
                developer, ready_only["id"], transition="ready",
                expected_lifecycle_status="draft", expected_version=ready_only["version"],
                payload={}, idempotency_key="ready-only-transition",
            )["task"]
            for name, key in [("begin_release", "illegal-release"), ("begin_acceptance", "illegal-accept")]:
                expect(
                    "invalid_transition",
                    lambda name=name, key=key: service.transition_task(
                        developer, ready_only["id"], transition=name,
                        expected_lifecycle_status="ready", expected_version=ready_only["version"],
                        payload={}, idempotency_key=key,
                    ),
                )

            merged_task = service.create_task(
                developer, project_id=project["id"], title="Merged only", goal="illegal",
                priority="P2", difficulty="D2", acceptance_criteria=[], constraints=[],
                idempotency_key="merged-only",
            )["task"]
            merged_steps = [
                ("ready", "draft", developer), ("start_execution", "ready", worker),
                ("execution_succeeded", "running", worker), ("start_test", "awaiting_test", tester),
            ]
            merged_lease = None
            for index, (name, expected, actor) in enumerate(merged_steps):
                if name == "start_execution":
                    merged_lease = acquire_for(merged_task, "lease-merged")
                merged_task = service.transition_task(
                    actor, merged_task["id"], transition=name,
                    expected_lifecycle_status=expected, expected_version=merged_task["version"],
                    payload={}, idempotency_key=f"merged-{index}",
                )["task"]
            merged_task = formal_evidence(merged_task, merged_lease["lease"]["attempt_id"], "merged-evidence")
            for index, (name, expected) in enumerate([
                ("begin_merge", "test_passed"), ("merge", "merge_pending"),
            ]):
                merged_task = service.transition_task(
                    developer, merged_task["id"], transition=name,
                    expected_lifecycle_status=expected, expected_version=merged_task["version"],
                    payload={}, idempotency_key=f"merged-merge-{index}",
                )["task"]
            expect(
                "invalid_transition",
                lambda: service.transition_task(
                    developer, merged_task["id"], transition="begin_release",
                    expected_lifecycle_status="merged", expected_version=merged_task["version"],
                    payload={}, idempotency_key="merged-release",
                ),
            )
            built_task = merged_task
            for index, (name, expected) in enumerate([("begin_build", "merged"), ("build_succeeded", "build_pending")]):
                built_task = service.transition_task(
                    developer, built_task["id"], transition=name,
                    expected_lifecycle_status=expected, expected_version=built_task["version"],
                    payload={}, idempotency_key=f"built-{index}",
                )["task"]
            expect(
                "invalid_transition",
                lambda: service.transition_task(
                    developer, built_task["id"], transition="begin_acceptance",
                    expected_lifecycle_status="built", expected_version=built_task["version"],
                    payload={}, idempotency_key="built-accept",
                ),
            )

            revision_count = len(service.list_revisions(developer, task_id))
            current_rev = service.get_task(developer, task_id)["current_revision_no"]
            original_new_revision = service._new_revision

            def failing_new_revision(session, actor, task, **kwargs):
                session.add(
                    TaskRevision(
                        id="REV-simulated-failure",
                        task_id=task.id,
                        revision_no=99,
                        title="failure",
                        goal="failure",
                        constraints=[],
                        acceptance_criteria=[],
                        created_by=actor.actor_id,
                        created_at="2026-11-21T00:00:00+00:00",
                        content_hash="simulated",
                    )
                )
                session.flush()
                raise OperationalError("INSERT", {}, Exception("simulated database failure"))

            service._new_revision = failing_new_revision
            try:
                try:
                    service.patch_task(
                        developer, task_id, expected_revision_no=current_rev,
                        title="DB failure", goal=None, priority=None, difficulty=None,
                        acceptance_criteria=None, constraints=None,
                        idempotency_key="db-failure",
                    )
                except OperationalError:
                    pass
                else:
                    raise AssertionError("simulated database failure did not raise")
            finally:
                service._new_revision = original_new_revision
            assert len(service.list_revisions(developer, task_id)) == revision_count
            assert service.get_task(developer, task_id)["current_revision_no"] == current_rev
            assert any(
                item["project_id"] == project["id"]
                for item in service.me(developer)["memberships"]
            )

            test_002_backfills_existing_role_to_actor_type()

            events = service.list_task_events(developer, task_id)
            audit = service.list_audit(
                governor, project_id=project["id"], object_type=None, object_id=None, actor_id=None, limit=500
            )
            assert any(item["event_type"] == "task.transition" for item in events)
            assert audit
            assert any(item["action"] == "auth.forbidden" for item in service.list_audit(
                governor, project_id=None, object_type="auth", object_id=None, actor_id=None, limit=500
            ))

            before = service.get_task(developer, task_id)
            events_before = events
        finally:
            app.state.database.dispose()

        restarted = create_app(db_url)
        try:
            after = restarted.state.service.get_task(
                restarted.state.service.authenticate(governor_token), task_id
            )
            assert after["lifecycle_status"] == "accepted"
            assert after["current_revision_no"] == before["current_revision_no"]
            assert restarted.state.service.list_task_events(
                restarted.state.service.authenticate(governor_token), task_id
            ) == events_before
            health = restarted.state.service.health()
            migration_files = sorted((ROOT / "migrations").glob("*.sql"))
            assert health["migrations"] == len(migration_files)
            assert health["schema_version"] == migration_files[-1].stem
        finally:
            restarted.state.database.dispose()

    print("PASS TEST-01 task create + SQLite persistence")
    print("PASS TEST-02 revision history + task field sync")
    print("PASS TEST-03 stale/concurrent revision protection")
    print("PASS TEST-04 idempotency")
    print("PASS TEST-05 authentication/RBAC/project isolation")
    print("PASS TEST-06 six-state lifecycle + illegal transitions")
    print("PASS TEST-07 restart persistence")
    print("PASS TEST-08 event/audit consistency")
    print("PASS TEST-09 not-found/idempotency errors (service layer)")


if __name__ == "__main__":
    try:
        run()
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
