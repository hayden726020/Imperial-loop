"""Stage 2 MVP-A/B/C local end-to-end integration against a temporary Git repo."""

import contextlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests.stage1 import test_ledger as h

ROOT = Path(__file__).resolve().parents[2]
DOC_SHA = "c" * 64
BRANCH = "feat/s5-mvp"
WORKTREE_REF = ".runtime/worktrees/stage2-s5-mvp-e2e"
E2E_COMMAND = "print('s5 e2e ok')"


def git(cwd, *args):
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert completed.returncode == 0, (args, completed.stdout, completed.stderr)
    return completed.stdout.strip()


@pytest.fixture
def git_repo():
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage2-git-", ignore_cleanup_errors=True
    ) as directory:
        root = Path(directory)
        repo = root / "repo"
        worktree = root / "worktree"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "checkout", "-q", "-b", "main")
        git(repo, "config", "--local", "user.name", "S5 E2E")
        git(repo, "config", "--local", "user.email", "s5-e2e@example.invalid")
        git(repo, "config", "--local", "commit.gpgsign", "false")
        (repo / "README.md").write_text("base\n", encoding="utf-8")
        git(repo, "add", "README.md")
        git(repo, "commit", "-q", "-m", "base")
        base_sha = git(repo, "rev-parse", "HEAD")
        git(repo, "worktree", "add", "-q", "-b", BRANCH, str(worktree))
        (worktree / "feature.py").write_text("VALUE = 1\n", encoding="utf-8")
        git(worktree, "add", "feature.py")
        git(worktree, "commit", "-q", "-m", "feature")
        head_sha = git(worktree, "rev-parse", "HEAD")
        yield {
            "repo": repo,
            "worktree": worktree,
            "base_sha": base_sha,
            "head_sha": head_sha,
        }


def advance_worktree(repo, value):
    worktree = repo["worktree"]
    (worktree / "feature.py").write_text(f"VALUE = {value}\n", encoding="utf-8")
    git(worktree, "add", "feature.py")
    git(worktree, "commit", "-q", "-m", f"feature v{value}")
    return git(worktree, "rev-parse", "HEAD")


def merge_worktree(repo):
    git(repo["repo"], "merge", "--no-ff", "-m", "merge feat/s5-mvp", BRANCH)
    return git(repo["repo"], "rev-parse", "HEAD")


def run_probe(worktree):
    completed = subprocess.run(
        [sys.executable, "-c", E2E_COMMAND],
        cwd=worktree,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONHASHSEED": "0"},
        timeout=120,
    )
    return completed.returncode, (completed.stdout + completed.stderr).strip()


def post(client, token, path, body, key):
    return client.post(
        path, json=body, headers={**h.auth(token), "Idempotency-Key": key}
    )


def commands(exit_code, output):
    return [
        {
            "command": f'python -c "{E2E_COMMAND}"',
            "working_dir": ".",
            "exit_code": exit_code,
            "output_summary": output,
            "env_summary": "Python 3.14 / SQLite WAL / temp worktree",
            "started_at": "2026-11-24T00:00:00+00:00",
            "finished_at": "2026-11-24T00:00:01+00:00",
        }
    ]


def intent_task(client, team, key, title="S5 MVP 任务"):
    response = post(
        client,
        team["developer_token"],
        "/api/v1/intents",
        {
            "project_id": team["project"]["id"],
            "intent_text": f"下旨：标题：{title}；目标：完成 {title}；验收：{title} 通过",
        },
        f"intent-{key}",
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["classification"] == "command"
    assert body["dispatch"] is False
    return body["task"], body["revision"]


def create_task(client, team, key, project_id=None):
    return h.create_task(
        client,
        team["developer_token"],
        project_id or team["project"]["id"],
        key=f"{key}-task",
        title=key,
    )["task"]


def ready(client, team, task, key):
    return h.transition(client, team["developer_token"], task, "ready", "draft", f"{key}-ready")


def trans(client, team, task, name, expected, key, actor="developer_token"):
    return h.transition(client, team[actor], task, name, expected, f"{key}-{name}")


def channel_body(name, **overrides):
    body = {
        "name": name,
        "channel_type": "cli",
        "provider": "local-cli",
        "model_tier": "D1",
        "license_mode": "free_local",
        "quota_status": "available",
        "remaining_units": 10,
        "owner_approved": True,
        "status": "active",
    }
    body.update(overrides)
    return body


def create_channel(client, team, key, project_id=None, **overrides):
    response = post(
        client,
        team["developer_token"],
        f"/api/v1/projects/{project_id or team['project']['id']}/channels",
        channel_body(key, **overrides),
        f"channel-{key}",
    )
    assert response.status_code == 200, response.text
    return response.json()["channel"]


def decide(client, team, task, key):
    return post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/admission-decisions",
        {"expected_revision_no": task["current_revision_no"]},
        f"admission-{key}",
    )


def register_sub_prd(client, team, task, key):
    return post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/sub-prd-admissions",
        {
            "expected_revision_no": task["current_revision_no"],
            "core_ids": ["CORE-006", "CORE-014"],
            "goal": "打通阶段 2 全链 MVP",
            "non_goals": ["不接真实模型", "不执行付费调用"],
            "inherited_constraints": ["不新增角色", "不改 001-003"],
            "acceptance_criteria": ["端到端闭环可复现"],
            "doc_path": "docs/plans/stage2-s3-admission-dispatch-sub-prd.md",
            "doc_sha256": DOC_SHA,
        },
        f"subprd-{key}",
    )


def dispatch_gate(client, team, task, worker_id=None):
    body = {"expected_revision_no": task["current_revision_no"]}
    if worker_id is not None:
        body["worker_id"] = worker_id
    return client.post(
        f"/api/v1/tasks/{task['id']}/dispatch-gate-check",
        json=body,
        headers=h.auth(team["tester_token"]),
    )


def merge_gate(client, team, task, base_sha, head_sha):
    return client.post(
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        json={
            "expected_revision_no": task["current_revision_no"],
            "base_sha": base_sha,
            "head_sha": head_sha,
        },
        headers=h.auth(team["tester_token"]),
    )


def spawn_worker(client, team, key):
    worker = post(
        client,
        team["worker_token"],
        "/api/v1/workers",
        {
            "name": f"e2e-worker-{key}",
            "capabilities": ["git"],
            "resource_limits": {
                "cpu_percent": 80,
                "memory_mb": 8192,
                "disk_mb": 10240,
                "slots": 2,
            },
        },
        f"{key}-worker",
    )
    assert worker.status_code == 200, worker.text
    worker_id = worker.json()["id"]
    instance = post(
        client,
        team["worker_token"],
        f"/api/v1/workers/{worker_id}/instances",
        {
            "worker_id": worker_id,
            "boot_id": f"boot-{key}",
            "capabilities": ["git"],
            "resource_limits": {"cpu_percent": 80, "memory_mb": 8192},
        },
        f"{key}-instance",
    )
    assert instance.status_code == 200, instance.text
    instance_id = instance.json()["instance_id"]
    beat = post(
        client,
        team["worker_token"],
        f"/api/v1/worker-instances/{instance_id}/heartbeats",
        {
            "status": "online",
            "metrics": {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100},
        },
        f"{key}-beat",
    )
    assert beat.status_code == 200, beat.text
    return worker_id, instance_id


def acquire(client, team, task, worker_id, instance_id, key):
    return post(
        client,
        team["worker_token"],
        f"/api/v1/tasks/{task['id']}/leases",
        {
            "worker_id": worker_id,
            "worker_instance_id": instance_id,
            "revision_id": task["current_revision_id"],
            "ttl_seconds": 300,
        },
        f"{key}-lease",
    )


def bind_worker_to_project(client, team, worker_id, instance_id, key):
    seed_task = create_task(client, team, f"bind-{key}")
    seed_task = ready(client, team, seed_task, f"bind-{key}")
    seed_lease = acquire(client, team, seed_task, worker_id, instance_id, f"bind-{key}")
    assert seed_lease.status_code == 200, seed_lease.text
    seed_task = trans(
        client, team, seed_task, "start_execution", "ready", f"bind-{key}", actor="worker_token"
    )
    seed_task = trans(
        client,
        team,
        seed_task,
        "execution_succeeded",
        "running",
        f"bind-{key}",
        actor="worker_token",
    )
    assert seed_task["lifecycle_status"] == "awaiting_test"
    return seed_task


def deliver(client, team, task, attempt_id, base_sha, head_sha, key, files=None):
    response = post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "branch_name": BRANCH,
            "worktree_ref": WORKTREE_REF,
            "changed_files": files or ["feature.py"],
            "diff_summary": "stage2 mvp end-to-end change",
        },
        f"{key}-delivery",
    )
    assert response.status_code == 200, response.text
    return response.json()["delivery"]


def review(client, team, task, attempt_id, base_sha, head_sha, key, verdict="passed", failure_reason=""):
    exit_code, output = run_probe(Path("."))
    if verdict == "failed":
        exit_code, output = 1, "1 failed, 24 passed"
    response = post(
        client,
        team["tester_token"],
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "branch_name": BRANCH,
            "verdict": verdict,
            "commands": commands(exit_code, output),
            "failure_reason": failure_reason,
        },
        f"{key}-review",
    )
    return response


def merge_record(client, team, task, delivery, review_id, merge_sha, key):
    return post(
        client,
        team["agent_token"],
        f"/api/v1/tasks/{task['id']}/merge-records",
        {
            "expected_revision_no": task["current_revision_no"],
            "delivery_id": delivery["delivery_id"],
            "merge_level": "M2",
            "target_branch": "main",
            "expected_base_sha": delivery["base_sha"],
            "head_sha": delivery["head_sha"],
            "merge_sha": merge_sha,
            "xingbu_review_ref": review_id,
            "xingbu_verdict": "passed",
            "ci_check_summary": "stage1 checks and e2e command passed",
        },
        f"{key}-merge",
    )


def report(client, team, task, key, report_type="progress"):
    return post(
        client,
        team["agent_token"],
        f"/api/v1/tasks/{task['id']}/cabinet-reports",
        {
            "expected_revision_no": task["current_revision_no"],
            "report_type": report_type,
            "target_channel": "group_chat",
            "summary": "阶段 2 MVP 全链状态同步",
            "related_object_refs": [
                {"object_type": "task", "object_id": task["id"]},
                {"object_type": "revision", "object_id": task["current_revision_id"]},
            ],
        },
        f"{key}-report",
    )


def count_rows(db_url, table, task_id):
    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        return connection.execute(
            f"SELECT COUNT(*) FROM {table} WHERE task_id=?", (task_id,)
        ).fetchone()[0]


def test_mig01_six_migrations_and_schema_version(client):
    health = client.get("/health").json()
    migration_files = sorted((ROOT / "migrations").glob("*.sql"))
    assert [path.stem for path in migration_files] == [
        "001_initial",
        "002_ledger_v01",
        "003_worker_leases_v02",
        "004_xingbu_acceptance",
        "005_admission_dispatch",
        "006_git_merge_cabinet",
        "007_worker_fencing_handoff",
        "008_worker_pool_queue",
        "009_multimodule_ci_merge_tier",
        "010_bug_lifecycle_ledger",
        "011_release_rollback_ledger",
        "012_org_governance_ledger",
        "013_knowledge_skill_ledger",
        "014_phase1_d3d4_core_contracts",
        "015_phase1_rbac_mandates",
        "016_phase1_budget_engine",
        "017_phase1_lifecycle_and_adr08",
        "018_phase2_runtime_router_gui",
        "019_phase3_event_communication",
        "020_phase4_memory_context",
        "021_phase5_autonomy_selfhealing",
        "022_phase6_governance_delivery",
        "023_phase7_gui_observability",
    ]
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"


def test_mvp_a_full_chain(client, db_url, git_repo):
    team = h.setup_team(client)
    task, revision = intent_task(client, team, "mvp-a")
    assert revision["revision_no"] == 1

    task = ready(client, team, task, "a")
    channel = create_channel(client, team, "a-channel")
    decision = decide(client, team, task, "a")
    assert decision.status_code == 200, decision.text
    assert decision.json()["decision"]["decision"] == "admitted"
    assert decision.json()["decision"]["selected_channel_id"] == channel["channel_id"]
    assert register_sub_prd(client, team, task, "a").status_code == 200

    no_worker = dispatch_gate(client, team, task)
    assert no_worker.status_code == 200
    assert {item["code"] for item in no_worker.json()["reasons"]} == {"worker_unavailable"}
    assert count_rows(db_url, "execution_attempts", task["id"]) == 0
    assert count_rows(db_url, "execution_leases", task["id"]) == 0

    worker_id, instance_id = spawn_worker(client, team, "a-worker")
    bind_worker_to_project(client, team, worker_id, instance_id, "a-worker")
    allowed = dispatch_gate(client, team, task, worker_id=worker_id)
    assert allowed.status_code == 200
    assert allowed.json()["allowed"] is True

    lease = acquire(client, team, task, worker_id, instance_id, "a")
    assert lease.status_code == 200, lease.text
    attempt_id = lease.json()["attempt"]["id"]
    task = trans(client, team, task, "start_execution", "ready", "a", actor="worker_token")
    task = trans(client, team, task, "execution_succeeded", "running", "a", actor="worker_token")

    delivery = deliver(
        client, team, task, attempt_id, git_repo["base_sha"], git_repo["head_sha"], "a"
    )
    assert delivery["base_sha"] == git_repo["base_sha"]
    assert delivery["head_sha"] == git_repo["head_sha"]

    task = trans(client, team, task, "start_test", "awaiting_test", "a", actor="tester_token")
    exit_code, output = run_probe(git_repo["worktree"])
    accepted = review(
        client,
        team,
        task,
        attempt_id,
        git_repo["base_sha"],
        git_repo["head_sha"],
        "a",
    )
    assert accepted.status_code == 200, accepted.text
    assert exit_code == 0 and "s5 e2e ok" in output
    review_id = accepted.json()["review"]["review_id"]
    task = accepted.json()["task"]
    assert task["lifecycle_status"] == "test_passed"
    assert task["test_status"] == "passed"

    gate_ok = merge_gate(client, team, task, git_repo["base_sha"], git_repo["head_sha"])
    assert gate_ok.status_code == 200
    assert gate_ok.json()["allowed"] is True

    merge_sha = merge_worktree(git_repo)
    assert merge_sha not in {git_repo["base_sha"], git_repo["head_sha"]}
    merged = merge_record(client, team, task, delivery, review_id, merge_sha, "a")
    assert merged.status_code == 200, merged.text
    record = merged.json()["merge"]
    assert record["merge_level"] == "M2"
    assert record["xingbu_review_ref"] == review_id
    assert record["merge_sha"] == merge_sha
    assert task["lifecycle_status"] == "test_passed"

    task = trans(client, team, task, "begin_merge", "test_passed", "a")
    task = trans(client, team, task, "merge", "merge_pending", "a")
    assert task["merge_status"] == "merged"
    task = trans(client, team, task, "begin_build", "merged", "a")
    task = trans(client, team, task, "build_succeeded", "build_pending", "a")
    task = trans(client, team, task, "begin_release", "built", "a")
    task = trans(client, team, task, "release", "release_pending", "a")
    task = trans(client, team, task, "begin_acceptance", "released", "a", actor="tester_token")
    task = trans(client, team, task, "user_accepted", "awaiting_acceptance", "a", actor="tester_token")

    assert report(client, team, task, "a-merged", "merged").status_code == 200
    assert report(client, team, task, "a-delivered", "delivered").status_code == 200

    for token in (team["developer_token"], team["tester_token"], team["worker_token"]):
        denied = client.post(
            f"/api/v1/tasks/{task['id']}/cabinet-reports",
            json={
                "expected_revision_no": task["current_revision_no"],
                "report_type": "progress",
                "target_channel": "group_chat",
                "summary": "越权回奏尝试",
                "related_object_refs": [
                    {"object_type": "task", "object_id": task["id"]},
                    {"object_type": "revision", "object_id": task["current_revision_id"]},
                ],
            },
            headers=h.auth(token),
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "cabinet_only_reporting"


def test_mvp_b_failure_rework_and_budget(client, db_url, git_repo):
    team = h.setup_team(client)
    task = create_task(client, team, "mvp-b")
    task = ready(client, team, task, "b")
    create_channel(client, team, "b-channel")
    assert decide(client, team, task, "b").json()["decision"]["decision"] == "admitted"
    assert register_sub_prd(client, team, task, "b").status_code == 200
    worker_id, instance_id = spawn_worker(client, team, "b-worker")

    lease = acquire(client, team, task, worker_id, instance_id, "b")
    attempt1 = lease.json()["attempt"]["id"]
    task = trans(client, team, task, "start_execution", "ready", "b", actor="worker_token")
    task = trans(client, team, task, "execution_succeeded", "running", "b", actor="worker_token")
    delivery1 = deliver(
        client, team, task, attempt1, git_repo["base_sha"], git_repo["head_sha"], "b1"
    )
    assert delivery1["delivery_id"]
    assert delivery1["head_sha"] == git_repo["head_sha"]
    task = trans(client, team, task, "start_test", "awaiting_test", "b1", actor="tester_token")
    failed = review(
        client,
        team,
        task,
        attempt1,
        git_repo["base_sha"],
        git_repo["head_sha"],
        "b1",
        verdict="failed",
        failure_reason="stage2 e2e probe failed",
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["task"]["lifecycle_status"] == "test_failed"
    assert failed.json()["review"]["rework_round"] == 1
    failed_review_id = failed.json()["review"]["review_id"]

    listed = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews", headers=h.auth(team["tester_token"])
    )
    assert listed.status_code == 200
    assert listed.json()["items"][0]["failure_reason"] == "stage2 e2e probe failed"

    task = trans(client, team, failed.json()["task"], "reopen", "test_failed", "b-reopen")
    head2 = advance_worktree(git_repo, 2)
    lease2 = acquire(client, team, task, worker_id, instance_id, "b2")
    attempt2 = lease2.json()["attempt"]["id"]
    assert attempt2 != attempt1
    task = trans(client, team, task, "start_execution", "ready", "b2", actor="worker_token")
    task = trans(client, team, task, "execution_succeeded", "running", "b2", actor="worker_token")
    delivery2 = deliver(
        client, team, task, attempt2, git_repo["base_sha"], head2, "b2"
    )
    task = trans(client, team, task, "start_test", "awaiting_test", "b2", actor="tester_token")
    passed = review(client, team, task, attempt2, git_repo["base_sha"], head2, "b2")
    assert passed.status_code == 200, passed.text
    assert passed.json()["review"]["rework_round"] == 1
    review_id = passed.json()["review"]["review_id"]
    task = passed.json()["task"]

    history = client.get(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews", headers=h.auth(team["tester_token"])
    ).json()["items"]
    assert len(history) == 2
    by_id = {item["review_id"]: item for item in history}
    assert set(by_id) == {failed_review_id, review_id}
    assert failed_review_id != review_id
    assert by_id[failed_review_id]["verdict"] == "failed"
    assert by_id[review_id]["verdict"] == "passed"
    assert by_id[review_id]["head_sha"] == head2
    assert by_id[review_id]["attempt_id"] == attempt2

    merge_sha = merge_worktree(git_repo)
    merged = merge_record(client, team, task, delivery2, review_id, merge_sha, "b")
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["xingbu_review_ref"] == review_id

    budget = create_task(client, team, "mvp-b-budget")
    budget = ready(client, team, budget, "bb")
    create_channel(client, team, "bb-channel")
    assert decide(client, team, budget, "bb").json()["decision"]["decision"] == "admitted"
    assert register_sub_prd(client, team, budget, "bb").status_code == 200

    heads = ["1" * 40, "2" * 40, "3" * 40]
    for index, head in enumerate(heads):
        lease = acquire(client, team, budget, worker_id, instance_id, f"bb{index}")
        attempt = lease.json()["attempt"]["id"]
        budget = trans(
            client, team, budget, "start_execution", "ready", f"bb{index}", actor="worker_token"
        )
        budget = trans(
            client, team, budget, "execution_succeeded", "running", f"bb{index}", actor="worker_token"
        )
        budget = trans(
            client, team, budget, "start_test", "awaiting_test", f"bb{index}", actor="tester_token"
        )
        failed_round = review(
            client,
            team,
            budget,
            attempt,
            git_repo["base_sha"],
            head,
            f"bb{index}",
            verdict="failed",
            failure_reason=f"budget failure {index + 1}",
        )
        assert failed_round.status_code == 200, failed_round.text
        budget = failed_round.json()["task"]
        if index < len(heads) - 1:
            budget = trans(client, team, budget, "reopen", "test_failed", f"bb-reopen{index}")
    assert budget["lifecycle_status"] == "blocked"

    budget = trans(client, team, budget, "reopen", "blocked", "bb-reopen-final")
    lease = acquire(client, team, budget, worker_id, instance_id, "bb4")
    attempt = lease.json()["attempt"]["id"]
    budget = trans(client, team, budget, "start_execution", "ready", "bb4", actor="worker_token")
    budget = trans(client, team, budget, "execution_succeeded", "running", "bb4", actor="worker_token")
    budget = trans(client, team, budget, "start_test", "awaiting_test", "bb4", actor="tester_token")
    fourth = review(
        client,
        team,
        budget,
        attempt,
        git_repo["base_sha"],
        "4" * 40,
        "bb4",
        verdict="failed",
        failure_reason="budget failure 4",
    )
    assert fourth.status_code == 409
    assert fourth.json()["error"]["code"] == "rework_budget_exhausted"
    current = client.get(f"/api/v1/tasks/{budget['id']}", headers=h.auth(team["developer_token"]))
    assert current.json()["lifecycle_status"] == "blocked"

    blocked_task = create_task(client, team, "mvp-b-blocked")
    blocked_task = ready(client, team, blocked_task, "bs")
    create_channel(client, team, "bs-channel")
    assert decide(client, team, blocked_task, "bs").json()["decision"]["decision"] == "admitted"
    assert register_sub_prd(client, team, blocked_task, "bs").status_code == 200
    bs_worker, bs_instance = spawn_worker(client, team, "bs-worker")
    bs_lease = acquire(client, team, blocked_task, bs_worker, bs_instance, "bs")
    bs_attempt = bs_lease.json()["attempt"]["id"]
    blocked_task = trans(
        client, team, blocked_task, "start_execution", "ready", "bs", actor="worker_token"
    )
    blocked_task = trans(
        client, team, blocked_task, "execution_succeeded", "running", "bs", actor="worker_token"
    )
    bs_delivery = deliver(
        client, team, blocked_task, bs_attempt, git_repo["base_sha"], git_repo["head_sha"], "bs"
    )
    blocked_task = trans(
        client, team, blocked_task, "start_test", "awaiting_test", "bs", actor="tester_token"
    )
    bs_review = review(
        client, team, blocked_task, bs_attempt, git_repo["base_sha"], git_repo["head_sha"], "bs"
    )
    assert bs_review.status_code == 200, bs_review.text
    blocked_task = trans(
        client,
        team,
        bs_review.json()["task"],
        "block",
        "test_passed",
        "bs-block",
        actor="agent_token",
    )
    assert blocked_task["lifecycle_status"] == "blocked"
    denied = merge_record(
        client,
        team,
        blocked_task,
        bs_delivery,
        bs_review.json()["review"]["review_id"],
        merge_sha,
        "bs-merge",
    )
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "merge_gate_denied"
    codes = {item["code"] for item in denied.json()["error"]["details"]["reasons"]}
    assert "task_blocked" in codes
    assert count_rows(db_url, "merge_records", blocked_task["id"]) == 0
    assert count_rows(db_url, "merge_records", budget["id"]) == 0


def test_mvp_c_blocked_paths_and_recovery(client, db_url):
    team = h.setup_team(client)
    task = create_task(client, team, "mvp-c")
    task = ready(client, team, task, "c")

    unknown_channel = create_channel(client, team, "c-unknown", quota_status="unknown", remaining_units=None)
    waiting = decide(client, team, task, "c-unknown")
    assert waiting.status_code == 200, waiting.text
    assert waiting.json()["decision"]["decision"] == "waiting_quota"
    assert waiting.json()["decision"]["reason_code"] == "quota_unknown"

    exhausted = create_channel(
        client, team, "c-exhausted-create", quota_status="exhausted", remaining_units=0
    )
    assert exhausted["quota_status"] == "exhausted"
    bad_create = post(
        client,
        team["developer_token"],
        f"/api/v1/projects/{team['project']['id']}/channels",
        channel_body("c-exhausted-null", quota_status="exhausted", remaining_units=None),
        "channel-c-exhausted-null",
    )
    assert bad_create.status_code == 422
    assert bad_create.json()["error"]["code"] == "validation_error"

    quota_project = h.create_project(client, team["governor_token"], "S5 Quota Project")
    h.add_member(
        client,
        team["governor_token"],
        quota_project["id"],
        team["developer"]["id"],
        "developer",
    )
    quota_task = create_task(client, team, "c-quota", project_id=quota_project["id"])
    quota_task = ready(client, team, quota_task, "c-quota")
    create_channel(
        client,
        team,
        "c-quota-exhausted",
        project_id=quota_project["id"],
        quota_status="exhausted",
        remaining_units=0,
    )
    exhausted_decision = decide(client, team, quota_task, "c-quota")
    assert exhausted_decision.status_code == 200, exhausted_decision.text
    assert exhausted_decision.json()["decision"]["decision"] == "waiting_quota"
    assert exhausted_decision.json()["decision"]["reason_code"] == "quota_exhausted"

    patched = client.patch(
        f"/api/v1/channels/{unknown_channel['channel_id']}",
        json={
            "expected_version": unknown_channel["version"],
            "quota_status": "available",
            "remaining_units": 10,
        },
        headers={**h.auth(team["developer_token"]), "Idempotency-Key": "channel-c-recover"},
    )
    assert patched.status_code == 200, patched.text
    admitted = decide(client, team, task, "c-recovered")
    assert admitted.status_code == 200, admitted.text
    assert admitted.json()["decision"]["decision"] == "admitted"

    assert register_sub_prd(client, team, task, "c").status_code == 200

    blocked = dispatch_gate(client, team, task)
    assert blocked.status_code == 200
    assert blocked.json()["allowed"] is False
    assert {item["code"] for item in blocked.json()["reasons"]} == {"worker_unavailable"}
    assert count_rows(db_url, "execution_attempts", task["id"]) == 0
    assert count_rows(db_url, "execution_leases", task["id"]) == 0

    over_worker, over_instance = spawn_worker(client, team, "c-over")
    bind_worker_to_project(client, team, over_worker, over_instance, "c-over")
    over_beat = post(
        client,
        team["worker_token"],
        f"/api/v1/worker-instances/{over_instance}/heartbeats",
        {
            "status": "online",
            "metrics": {"cpu_percent": 100, "memory_mb": 100, "disk_used_mb": 100},
        },
        "c-over-beat-exceeded",
    )
    assert over_beat.status_code == 200, over_beat.text
    instance_state = client.get(
        f"/api/v1/worker-instances/{over_instance}", headers=h.auth(team["worker_token"])
    ).json()
    assert instance_state["status"] == "resource_exceeded"
    over_gate = dispatch_gate(client, team, task, worker_id=over_worker)
    assert over_gate.status_code == 200
    over_codes = {item["code"] for item in over_gate.json()["reasons"]}
    assert "worker_resource_limit_exceeded" in over_codes
    assert "worker_paused" not in over_codes

    paused_worker, paused_instance = spawn_worker(client, team, "c-paused")
    bind_worker_to_project(client, team, paused_worker, paused_instance, "c-paused")
    paused = client.post(
        f"/api/v1/worker-instances/{paused_instance}/pause",
        headers={**h.auth(team["worker_token"]), "Idempotency-Key": "c-pause"},
    )
    assert paused.status_code == 200, paused.text
    paused_gate = dispatch_gate(client, team, task, worker_id=paused_worker)
    assert paused_gate.status_code == 200
    assert paused_gate.json()["reasons"][0]["code"] == "worker_paused"
    assert "worker_unavailable" not in {item["code"] for item in paused_gate.json()["reasons"]}

    resumed = client.post(
        f"/api/v1/worker-instances/{paused_instance}/resume",
        headers={**h.auth(team["worker_token"]), "Idempotency-Key": "c-resume"},
    )
    assert resumed.status_code == 200, resumed.text
    healthy = dispatch_gate(client, team, task, worker_id=paused_worker)
    assert healthy.status_code == 200
    assert healthy.json()["allowed"] is True


def test_neg01_neg02_permission_and_cross_project(client):
    team = h.setup_team(client)
    task = create_task(client, team, "neg")
    task = ready(client, team, task, "neg")
    create_channel(client, team, "neg-channel")
    assert decide(client, team, task, "neg").json()["decision"]["decision"] == "admitted"
    worker_id, instance_id = spawn_worker(client, team, "neg-worker")
    lease = acquire(client, team, task, worker_id, instance_id, "neg")
    attempt_id = lease.json()["attempt"]["id"]
    task = trans(client, team, task, "start_execution", "ready", "neg", actor="worker_token")
    task = trans(client, team, task, "execution_succeeded", "running", "neg", actor="worker_token")
    delivery = deliver(
        client, team, task, attempt_id, "a" * 40, "b" * 40, "neg"
    )

    outsider_token, _ = h.create_actor(client, team["governor_token"], "Outsider", "tester")
    assert post(
        client,
        outsider_token,
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
            "branch_name": BRANCH,
            "worktree_ref": WORKTREE_REF,
            "changed_files": ["feature.py"],
            "diff_summary": "越权投递尝试",
        },
        "neg-outsider-delivery",
    ).status_code == 403
    assert client.get(
        f"/api/v1/git-deliveries/{delivery['delivery_id']}", headers=h.auth(outsider_token)
    ).status_code == 404
    assert h.post_auth(
        client,
        outsider_token,
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        {
            "expected_revision_no": task["current_revision_no"],
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
        },
        "neg-outsider-gate",
    ).status_code == 403


def test_neg07_neg08_self_acceptance_and_unverified_merge(client, db_url):
    team = h.setup_team(client)
    self_task = h.create_task(
        client, team["governor_token"], team["project"]["id"], key="neg07-task", title="neg07"
    )["task"]
    self_task = h.transition(
        client, team["developer_token"], self_task, "ready", "draft", "neg07-ready"
    )
    create_channel(client, team, "neg07-channel")
    assert decide(client, team, self_task, "neg07").json()["decision"]["decision"] == "admitted"
    worker_id, instance_id = spawn_worker(client, team, "neg07-worker")
    lease = acquire(client, team, self_task, worker_id, instance_id, "neg07")
    attempt_id = lease.json()["attempt"]["id"]
    self_task = trans(client, team, self_task, "start_execution", "ready", "neg07", actor="worker_token")
    self_task = trans(client, team, self_task, "execution_succeeded", "running", "neg07", actor="worker_token")
    self_task = trans(client, team, self_task, "start_test", "awaiting_test", "neg07", actor="tester_token")
    self_review = post(
        client,
        team["governor_token"],
        f"/api/v1/tasks/{self_task['id']}/acceptance-reviews",
        {
            "revision_id": self_task["current_revision_id"],
            "revision_no": self_task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
            "branch_name": BRANCH,
            "verdict": "passed",
            "commands": commands(0, "25 tests passed"),
            "failure_reason": "",
        },
        "neg07-review",
    )
    assert self_review.status_code == 403
    assert self_review.json()["error"]["code"] == "self_acceptance_forbidden"
    assert count_rows(db_url, "acceptance_reviews", self_task["id"]) == 0

    unverified = h.create_task(
        client, team["developer_token"], team["project"]["id"], key="neg08-task", title="neg08"
    )["task"]
    unverified = h.transition(
        client, team["developer_token"], unverified, "ready", "draft", "neg08-ready"
    )
    lease = acquire(client, team, unverified, worker_id, instance_id, "neg08")
    attempt_id = lease.json()["attempt"]["id"]
    unverified = trans(client, team, unverified, "start_execution", "ready", "neg08", actor="worker_token")
    unverified = trans(
        client, team, unverified, "execution_succeeded", "running", "neg08", actor="worker_token"
    )
    unverified_delivery = deliver(
        client, team, unverified, attempt_id, "a" * 40, "b" * 40, "neg08"
    )
    denied = merge_record(
        client,
        team,
        unverified,
        unverified_delivery,
        "ACR-ffffffff-ffff-ffff-ffff-ffffffffffff",
        "c" * 40,
        "neg08",
    )
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "not_found"
    assert count_rows(db_url, "merge_records", unverified["id"]) == 0

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute(
            "UPDATE tasks SET merge_status='merged' WHERE id=?", (unverified["id"],)
        )
        connection.commit()
    stale_task = client.get(
        f"/api/v1/tasks/{unverified['id']}", headers=h.auth(team["agent_token"])
    ).json()
    forged = report(client, team, stale_task, "neg08-merged", "merged")
    assert forged.status_code == 409
    assert forged.json()["error"]["code"] == "status_mismatch"