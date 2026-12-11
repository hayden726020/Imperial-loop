"""P6-S2（P6-GIT）严格 TDD：真实 CI/分支保护证据与可信 Merge Gate。

覆盖 §6.3 `P6-GIT-POS-01/02`、`P6-GIT-NEG-01/02/03` 与 §4.2 的 5 条路由
注册、RBAC、幂等/唯一冲突、M1/M2/M3 判定、只读门禁与隔离 worktree 校验。

本文件含 5 条 HTTP 路由端到端用例，仅在禁止 loopback socketpair（WinError
10051）的沙箱自动 skip；其余业务断言通过服务层直调同一入口。
本地证据桩只证明控制面账本，不冒充真实远端 Phase 6 退出验收。
"""

from __future__ import annotations

import contextlib
import sqlite3
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError as SqlAlchemyIntegrityError

from control_plane import cabinet, schemas
from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"
BASE = "a" * 40
HEAD = "b" * 40
HEAD_ALT = "c" * 40
SHA_OK = "a" * 64
SHA_2 = "b" * 64
SHA_3 = "c" * 64
STALE_HEAD = "e" * 40
ACR = "ACR-01234567-89ab-cdef-0123-456789abcdef"


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-git-", ignore_cleanup_errors=True
    ) as directory:
        url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        database = Database(url)
        database.migrate(migrations_dir=MIGRATIONS)
        service = LedgerService(database, offline_seconds=15, lease_ttl_seconds=60)
        try:
            yield database, service, url
        finally:
            database.dispose()


def _db_path(db_url):
    return Path(db_url.removeprefix("sqlite:///"))


def _count(db_url, table):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _ctx(actor):
    return ActorContext(actor["id"], actor["actor_type"], actor["name"])


def setup_team(service):
    governor, governor_token = service.bootstrap_actor("Governor")
    governor_ctx = _ctx(governor)

    def create(name, actor_type):
        result = service.create_actor(governor_ctx, name=name, actor_type=actor_type)
        return result["actor"], result["token"]

    developer, developer_token = create("Developer", "developer")
    tester, tester_token = create("Tester", "tester")
    agent, agent_token = create("Agent", "agent_service")
    worker, worker_token = create("Worker", "worker_service")
    project = service.create_project(
        governor_ctx, name="P0 Project", description="", idempotency_key="project"
    )["project"]
    for actor in (developer, tester, agent, worker):
        service.add_member(
            governor_ctx,
            project["id"],
            actor_id=actor["id"],
            project_role=actor["actor_type"],
            idempotency_key=f"member-{actor['id']}",
        )
    return {
        "governor": governor_ctx,
        "governor_row": governor,
        "governor_token": governor_token,
        "developer": _ctx(developer),
        "developer_row": developer,
        "developer_token": developer_token,
        "tester": _ctx(tester),
        "tester_token": tester_token,
        "agent": _ctx(agent),
        "agent_token": agent_token,
        "worker": _ctx(worker),
        "worker_row": worker,
        "worker_token": worker_token,
        "project": project,
    }


def ready_task(service, team, key, token_ctx=None, target_merge_risk=None):
    token_ctx = token_ctx or team["developer"]
    task = service.create_task(
        token_ctx,
        project_id=team["project"]["id"],
        title=key,
        goal="Persist and transition",
        priority="P1",
        difficulty="D2",
        acceptance_criteria=["state survives"],
        constraints=[],
        target_merge_risk=target_merge_risk,
        idempotency_key=f"{key}-task",
    )["task"]
    return service.transition_task(
        token_ctx,
        task["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-ready",
    )["task"]


def succeeded_attempt(service, team, key, token_ctx=None, target_merge_risk=None):
    token_ctx = token_ctx or team["developer"]
    task = ready_task(service, team, key, token_ctx, target_merge_risk)
    worker = service.create_worker(
        team["worker"],
        name=f"w-{key}",
        capabilities=["git"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 10240,
            "slots": 1,
        },
        owner_actor_id=team["worker"].actor_id,
        idempotency_key=f"{key}-worker",
    )["worker"]
    instance = service.register_worker_instance(
        team["worker"],
        worker["id"],
        boot_id=f"boot-{key}",
        capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192},
        idempotency_key=f"{key}-instance",
    )["instance"]
    service.heartbeat_instance(
        team["worker"],
        instance["instance_id"],
        status="online",
        metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
        idempotency_key=f"{key}-beat",
    )
    lease = service.acquire_lease(
        team["worker"],
        task["id"],
        worker_id=worker["id"],
        worker_instance_id=instance["instance_id"],
        revision_id=task["current_revision_id"],
        ttl_seconds=300,
        idempotency_key=f"{key}-lease",
    )
    task = service.transition_task(
        team["worker"],
        task["id"],
        transition="start_execution",
        expected_lifecycle_status="ready",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-start",
    )["task"]
    task = service.transition_task(
        team["worker"],
        task["id"],
        transition="execution_succeeded",
        expected_lifecycle_status="running",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-exec",
    )["task"]
    return task, lease["attempt"]["id"]


def prepare_testing_task(
    service, team, key, token_ctx=None, target_merge_risk=None
):
    task, attempt_id = succeeded_attempt(
        service, team, key, token_ctx, target_merge_risk
    )
    task = service.transition_task(
        team["tester"],
        task["id"],
        transition="start_test",
        expected_lifecycle_status="awaiting_test",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-test",
    )["task"]
    return task, attempt_id


def delivery_payload(task, attempt_id, **overrides):
    body = {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": BASE,
        "head_sha": HEAD,
        "branch_name": "feat/phase6-git",
        "worktree_ref": ".runtime/worktrees/p6-s2",
        "changed_files": ["control_plane/cabinet.py"],
        "diff_summary": "add trusted git evidence",
    }
    body.update(overrides)
    return body


def review_payload(task, attempt_id, **overrides):
    body = {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": BASE,
        "head_sha": HEAD,
        "branch_name": "feat/phase6-git",
        "verdict": "passed",
        "commands": [
            {
                "command": "python -m pytest tests -q",
                "working_dir": ".",
                "exit_code": 0,
                "output_summary": "25 tests passed in 18.63s",
                "env_summary": "Python 3.14 / SQLite / temp workspace",
                "started_at": "2026-12-11T00:00:00+00:00",
                "finished_at": "2026-12-11T00:01:00+00:00",
            }
        ],
        "failure_reason": "",
    }
    body.update(overrides)
    return body


def mergeable(service, team, key, submitter=None, target_merge_risk=None):
    task, attempt_id = prepare_testing_task(
        service, team, key, target_merge_risk=target_merge_risk
    )
    delivery = service.create_delivery(
        submitter or team["developer"],
        task["id"],
        payload=delivery_payload(task, attempt_id),
        idempotency_key=f"{key}-delivery",
    )["delivery"]
    reviewed = service.submit_acceptance_review(
        team["tester"],
        task["id"],
        payload=review_payload(task, attempt_id),
        idempotency_key=f"{key}-review",
    )
    return reviewed["task"], delivery, reviewed["review"]["review_id"]


def merge_payload(task, delivery, review_ref, **overrides):
    body = {
        "expected_revision_no": delivery["revision_no"],
        "delivery_id": delivery["delivery_id"],
        "merge_level": "M1",
        "target_branch": "main",
        "expected_base_sha": delivery["base_sha"],
        "head_sha": delivery["head_sha"],
        "merge_sha": HEAD_ALT,
        "xingbu_review_ref": review_ref,
        "xingbu_verdict": "passed",
        "ci_check_summary": "phase6 checks passed",
    }
    body.update(overrides)
    return body


def ci_payload(delivery, **overrides):
    body = {
        "head_sha": delivery["head_sha"],
        "provider": "github_actions",
        "run_id": "run-1001",
        "check_name": "unit",
        "conclusion": "success",
        "exit_code": 0,
        "pr_number": 7,
        "evidence_url": "https://ci.example.invalid/run/1001",
        "evidence_sha256": SHA_OK,
    }
    body.update(overrides)
    return body


def record_ci(service, actor, delivery, key, **overrides):
    return service.record_remote_ci_evidence(
        actor,
        delivery["delivery_id"],
        payload=ci_payload(delivery, **overrides),
        idempotency_key=key,
    )


def bp_payload(**overrides):
    body = {
        "provider": "github",
        "repo_ref": "acme/harness",
        "branch": "main",
        "protected": True,
        "required_checks": ["unit", "acceptance"],
        "ruleset_ref": "ruleset-1",
        "http_status": 200,
        "verdict": "protected",
        "evidence_ref": "https://api.example.invalid/protection",
        "evidence_sha256": SHA_2,
    }
    body.update(overrides)
    return body


def record_bp(service, actor, project_id, key, **overrides):
    return service.record_branch_protection_evidence(
        actor, project_id, payload=bp_payload(**overrides), idempotency_key=key
    )


def trusted_gate(service, actor, task, delivery, **overrides):
    params = {
        "expected_revision_no": task["current_revision_no"],
        "base_sha": delivery["base_sha"],
        "head_sha": delivery["head_sha"],
        "require_remote_ci": True,
        "require_branch_protection": True,
    }
    params.update(overrides)
    return service.check_trusted_merge_gate(actor, task["id"], **params)


def module_rule(service, actor, project_id, key, **overrides):
    payload = {
        "module_key": "core",
        "path_prefixes": ["control_plane/"],
        "required_ci_checks": ["unit-m2"],
        "required_review_layers": ["security"],
        "min_merge_tier": "M2",
    }
    payload.update(overrides)
    return service.create_module_rule(
        actor, project_id, payload=payload, idempotency_key=key
    )


def record_ci_check(service, actor, delivery, key, check_name):
    return service.record_ci_check(
        actor,
        delivery["delivery_id"],
        payload={
            "head_sha": delivery["head_sha"],
            "check_name": check_name,
            "status": "passed",
            "exit_code": 0,
            "evidence_sha256": SHA_3,
            "run_ref": f"run-{check_name}",
        },
        idempotency_key=key,
    )


def submit_layer(service, actor, review_id, key, layer="security", head_sha=HEAD):
    return service.submit_layer_review(
        actor,
        review_id,
        payload={
            "layer": layer,
            "verdict": "passed",
            "head_sha": head_sha,
            "evidence_sha256": SHA_OK,
        },
        idempotency_key=key,
    )


def create_m3_approval(service, actor, task, delivery, key, approval_ref):
    return service.create_m3_approval(
        actor,
        task["id"],
        payload={
            "expected_revision_no": task["current_revision_no"],
            "delivery_id": delivery["delivery_id"],
            "head_sha": delivery["head_sha"],
            "approval_ref": approval_ref,
        },
        idempotency_key=key,
    )


def _codes(result):
    return {item["code"] for item in result["reasons"]}


def test_p6_git_pos_01_trusted_merge_m1_and_m2(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, review_id = mergeable(service, team, "trusted-m1")

    denied = trusted_gate(service, team["tester"], task, delivery)
    assert denied["allowed"] is False
    assert {"remote_ci_evidence_required", "branch_protection_unverified"} <= _codes(
        denied
    )

    recorded = record_ci(service, team["developer"], delivery, "ci-m1")
    assert recorded["evidence"]["conclusion"] == "success"
    assert record_bp(service, team["governor"], team["project"]["id"], "bp-m1")

    allowed = trusted_gate(service, team["tester"], task, delivery)
    assert allowed["allowed"] is True
    assert allowed["code"] == "trusted_merge_gate_allowed"

    merged = service.create_merge(
        team["agent"],
        task["id"],
        payload=merge_payload(task, delivery, review_id),
        idempotency_key="merge-trusted-m1",
        require_remote_evidence=True,
    )
    assert merged["merge"]["merge_level"] == "M1"
    assert merged["merge"]["expected_base_sha"] == delivery["base_sha"]
    assert merged["merge"]["head_sha"] == delivery["head_sha"]
    assert _count(db_url, "merge_records") == 1

    module_rule(service, team["developer"], team["project"]["id"], "rule-m2")
    m2_task, m2_delivery, m2_review = mergeable(service, team, "trusted-m2")
    record_ci(service, team["developer"], m2_delivery, "ci-m2")
    record_bp(service, team["governor"], team["project"]["id"], "bp-m2")
    record_ci_check(service, team["developer"], m2_delivery, "check-m2", "unit-m2")
    submit_layer(service, team["governor"], m2_review, "layer-m2")
    m2_gate = trusted_gate(service, team["tester"], m2_task, m2_delivery)
    assert m2_gate["allowed"] is True
    m2_merged = service.create_merge(
        team["agent"],
        m2_task["id"],
        payload=merge_payload(m2_task, m2_delivery, m2_review),
        idempotency_key="merge-trusted-m2",
        require_remote_evidence=True,
    )
    assert m2_merged["merge"]["merge_level"] == "M2"


def test_p6_git_pos_02_m3_bound_approval(env):
    _database, service, db_url = env
    team = setup_team(service)
    module_rule(
        service,
        team["developer"],
        team["project"]["id"],
        "rule-m3",
        required_ci_checks=["unit-m3"],
        required_review_layers=[],
        min_merge_tier="M3",
    )
    task, delivery, review_id = mergeable(service, team, "trusted-m3")
    record_ci(service, team["developer"], delivery, "ci-m3")
    record_bp(service, team["governor"], team["project"]["id"], "bp-m3")
    record_ci_check(service, team["developer"], delivery, "check-m3", "unit-m3")

    by_developer = trusted_gate(service, team["developer"], task, delivery)
    assert by_developer["allowed"] is False
    assert "m3_requires_governor" in _codes(by_developer)

    approval = create_m3_approval(
        service,
        team["governor"],
        task,
        delivery,
        "m3-approval",
        "OWNER-M3-APPROVAL-1",
    )
    approval_ref = approval["approval"]["approval_ref"]
    assert approval_ref == "OWNER-M3-APPROVAL-1"
    assert _count(db_url, "merge_approvals") == 1

    by_governor = trusted_gate(service, team["governor"], task, delivery)
    assert by_governor["allowed"] is True
    assert by_governor["m3_approval_ref"] == approval_ref

    merged = service.create_merge(
        team["governor"],
        task["id"],
        payload=merge_payload(
            task,
            delivery,
            review_id,
            merge_level="M3",
            m3_approval_ref=approval_ref,
        ),
        idempotency_key="merge-trusted-m3",
        require_remote_evidence=True,
    )
    assert merged["merge"]["merge_level"] == "M3"
    assert merged["merge"]["m3_approval_ref"] == approval_ref
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        row = connection.execute(
            "SELECT task_id, delivery_id, head_sha, revision_no FROM merge_approvals"
        ).fetchone()
    assert row == (
        task["id"],
        delivery["delivery_id"],
        delivery["head_sha"],
        task["current_revision_no"],
    )


def test_p6_git_neg_01_self_acceptance_and_sha_mismatch(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, attempt = prepare_testing_task(
        service, team, "self-accept", team["governor"]
    )
    service.create_delivery(
        team["governor"],
        task["id"],
        payload=delivery_payload(task, attempt),
        idempotency_key="self-accept-delivery",
    )
    with pytest.raises(DomainError) as raised:
        service.submit_acceptance_review(
            team["governor"],
            task["id"],
            payload=review_payload(task, attempt),
            idempotency_key="self-accept-review",
        )
    assert raised.value.code == "self_acceptance_forbidden"
    assert raised.value.status_code == 403
    assert _count(db_url, "acceptance_reviews") == 0

    ok_task, ok_delivery, _review = mergeable(service, team, "sha-gate")
    wrong_base = trusted_gate(service, team["tester"], ok_task, ok_delivery, base_sha="d" * 40)
    assert "base_sha_mismatch" in _codes(wrong_base)
    wrong_head = trusted_gate(service, team["tester"], ok_task, ok_delivery, head_sha="f" * 40)
    assert "head_sha_mismatch" in _codes(wrong_head)

    sha_task, sha_attempt = prepare_testing_task(service, team, "acceptance-sha")
    sha_delivery = service.create_delivery(
        team["developer"],
        sha_task["id"],
        payload=delivery_payload(sha_task, sha_attempt),
        idempotency_key="acceptance-sha-delivery",
    )["delivery"]
    reviewed = service.submit_acceptance_review(
        team["tester"],
        sha_task["id"],
        payload=review_payload(sha_task, sha_attempt, head_sha=HEAD_ALT),
        idempotency_key="acceptance-sha-review",
    )
    sha_gate = trusted_gate(
        service, team["tester"], reviewed["task"], sha_delivery
    )
    assert "acceptance_sha_mismatch" in _codes(sha_gate)
    assert _count(db_url, "merge_records") == 0


def test_p6_git_neg_02_forged_ci_and_branch_protection(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, _review = mergeable(service, team, "forged")

    record_ci(
        service, team["developer"], delivery, "ci-local", provider="local_deterministic"
    )
    forged = trusted_gate(service, team["tester"], task, delivery)
    assert "ci_evidence_forged" in _codes(forged)

    record_bp(service, team["governor"], team["project"]["id"], "bp-protected")
    only_local = trusted_gate(service, team["tester"], task, delivery)
    assert only_local["allowed"] is False
    assert "ci_evidence_forged" in _codes(only_local)

    relaxed = trusted_gate(
        service, team["tester"], task, delivery, require_remote_ci=False
    )
    assert relaxed["allowed"] is True

    with pytest.raises(DomainError) as head_mismatch:
        record_ci(service, team["developer"], delivery, "ci-head", head_sha="d" * 40)
    assert head_mismatch.value.code == "ci_evidence_head_mismatch"
    assert head_mismatch.value.status_code == 409
    assert _count(db_url, "remote_ci_evidence") == 1

    first = record_ci(service, team["developer"], delivery, "ci-dup-1", run_id="run-dup")
    with pytest.raises(DomainError) as duplicate:
        record_ci(service, team["developer"], delivery, "ci-dup-2", run_id="run-dup")
    assert duplicate.value.code == "ci_evidence_conflict"
    assert duplicate.value.status_code == 409
    assert _count(db_url, "remote_ci_evidence") == 2

    replay = record_ci(service, team["developer"], delivery, "ci-dup-1", run_id="run-dup")
    assert replay["evidence"]["evidence_id"] == first["evidence"]["evidence_id"]
    with pytest.raises(DomainError) as conflict:
        record_ci(
            service,
            team["developer"],
            delivery,
            "ci-dup-1",
            run_id="run-dup",
            check_name="other",
        )
    assert conflict.value.code == "idempotency_conflict"

    record_bp(
        service,
        team["governor"],
        team["project"]["id"],
        "bp-unprotected-new",
        protected=False,
        verdict="unprotected",
    )
    record_ci(
        service, team["developer"], delivery, "ci-success-real", run_id="run-real-2"
    )
    unprotected = trusted_gate(service, team["tester"], task, delivery)
    assert "branch_protection_unprotected" in _codes(unprotected)
    assert _count(db_url, "merge_records") == 0


def test_p6_git_neg_03_m3_approval_missing_and_stale(env):
    _database, service, db_url = env
    team = setup_team(service)
    module_rule(
        service,
        team["developer"],
        team["project"]["id"],
        "rule-m3-neg",
        required_ci_checks=["unit-m3"],
        required_review_layers=[],
        min_merge_tier="M3",
    )
    task, delivery, _review = mergeable(service, team, "m3-neg")
    record_ci(service, team["developer"], delivery, "ci-m3-neg")
    record_bp(service, team["governor"], team["project"]["id"], "bp-m3-neg")
    record_ci_check(service, team["developer"], delivery, "check-m3-neg", "unit-m3")

    missing = trusted_gate(service, team["governor"], task, delivery)
    assert missing["allowed"] is False
    assert "m3_approval_missing" in _codes(missing)
    suspended = trusted_gate(service, team["governor"], task, delivery)
    assert suspended["allowed"] is False
    assert "m3_approval_missing" in _codes(suspended)

    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        connection.execute(
            "INSERT INTO merge_approvals "
            "(id, project_id, task_id, delivery_id, head_sha, revision_no, "
            " approved_by, approval_ref, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                "M3A-STALE-1",
                team["project"]["id"],
                task["id"],
                delivery["delivery_id"],
                STALE_HEAD,
                task["current_revision_no"],
                team["governor_row"]["id"],
                "STALE-APPROVAL",
                "2026-12-11T00:00:00+00:00",
            ),
        )
        connection.commit()
    stale = trusted_gate(service, team["governor"], task, delivery)
    assert stale["allowed"] is False
    assert "m3_approval_stale" in _codes(stale)
    assert _count(db_url, "merge_records") == 0


def test_routes_authorization_and_readonly(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, _review = mergeable(service, team, "routes")

    from control_plane.api import router

    paths = {route.path for route in router.routes}
    assert "/api/v1/git-deliveries/{delivery_id}/remote-ci-evidence" in paths
    assert "/api/v1/projects/{project_id}/branch-protection-evidence" in paths
    assert "/api/v1/tasks/{task_id}/trusted-merge-gate-check" in paths

    with pytest.raises(DomainError) as worker_record:
        record_ci(service, team["worker"], delivery, "ci-worker")
    assert worker_record.value.status_code == 403
    with pytest.raises(DomainError) as worker_gate:
        trusted_gate(service, team["worker"], task, delivery)
    assert worker_gate.value.status_code == 403
    with pytest.raises(DomainError) as developer_bp:
        record_bp(service, team["developer"], team["project"]["id"], "bp-dev")
    assert developer_bp.value.status_code == 403

    outsider = service.create_actor(
        team["governor"], name="Outsider", actor_type="developer"
    )["actor"]
    with pytest.raises(DomainError) as cross:
        record_ci(service, _ctx(outsider), delivery, "ci-outside")
    assert cross.value.code == "not_found"
    assert cross.value.status_code == 404

    with pytest.raises(DomainError) as no_key:
        record_ci(service, team["developer"], delivery, None)
    assert no_key.value.code == "idempotency_key_required"
    assert no_key.value.status_code == 422

    with pytest.raises(DomainError) as bad_status:
        record_bp(
            service,
            team["governor"],
            team["project"]["id"],
            "bp-418",
            http_status=418,
            verdict="blocked",
        )
    assert bad_status.value.code == "validation_error"
    assert bad_status.value.status_code == 422
    assert _count(db_url, "branch_protection_evidence") == 0

    before = _count(db_url, "audit_events")
    trusted_gate(service, team["tester"], task, delivery)
    assert _count(db_url, "audit_events") == before

    listed = service.list_remote_ci_evidence(
        team["worker"], delivery["delivery_id"], limit=50, offset=0
    )
    assert listed["items"] == []
    assert (
        service.list_branch_protection_evidence(
            team["worker"], team["project"]["id"], branch="main", limit=50, offset=0
        )["items"]
        == []
    )

    from control_plane.git_trust import validate_worktree_ref

    with pytest.raises(DomainError) as absolute:
        validate_worktree_ref("C:/Users/example/not-an-isolated-worktree")
    assert absolute.value.code == "invalid_worktree_ref"
    assert absolute.value.status_code == 422
    with pytest.raises(DomainError) as escape:
        validate_worktree_ref("../outside/worktree")
    assert escape.value.code == "invalid_worktree_ref"


def test_gate_cross_project_returns_404_without_audit(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, _review = mergeable(service, team, "gate-cross")

    outsider = service.create_actor(
        team["governor"], name="Gate Outsider", actor_type="developer"
    )["actor"]
    before = _count(db_url, "audit_events")
    with pytest.raises(DomainError) as cross:
        trusted_gate(service, _ctx(outsider), task, delivery)
    assert cross.value.code == "not_found"
    assert cross.value.status_code == 404
    assert _count(db_url, "audit_events") == before


def test_ci_idempotency_conflict_precedes_business_checks(env):
    _database, service, db_url = env
    team = setup_team(service)
    _task, delivery, _review = mergeable(service, team, "ci-order")

    first = record_ci(service, team["developer"], delivery, "ci-order", run_id="run-order")
    replay = record_ci(service, team["developer"], delivery, "ci-order", run_id="run-order")
    assert replay["evidence"]["evidence_id"] == first["evidence"]["evidence_id"]

    with pytest.raises(DomainError) as conflict:
        record_ci(
            service,
            team["developer"],
            delivery,
            "ci-order",
            head_sha="d" * 40,
            run_id="run-order",
        )
    assert conflict.value.code == "idempotency_conflict"
    assert conflict.value.status_code == 409
    assert _count(db_url, "remote_ci_evidence") == 1


def test_payload_rejects_extra_keys_and_non_mapping(env):
    _database, service, _db_url = env
    team = setup_team(service)
    _task, delivery, _review = mergeable(service, team, "payload")

    with pytest.raises(DomainError) as ci_extra:
        service.record_remote_ci_evidence(
            team["developer"],
            delivery["delivery_id"],
            payload={**ci_payload(delivery), "unexpected": "x"},
            idempotency_key="ci-extra",
        )
    assert ci_extra.value.code == "validation_error"
    assert ci_extra.value.status_code == 422

    with pytest.raises(DomainError) as ci_non_mapping:
        service.record_remote_ci_evidence(
            team["developer"],
            delivery["delivery_id"],
            payload=[],
            idempotency_key="ci-list",
        )
    assert ci_non_mapping.value.code == "validation_error"
    assert ci_non_mapping.value.status_code == 422

    with pytest.raises(DomainError) as bp_extra:
        service.record_branch_protection_evidence(
            team["governor"],
            team["project"]["id"],
            payload={**bp_payload(), "unexpected": "x"},
            idempotency_key="bp-extra",
        )
    assert bp_extra.value.code == "validation_error"
    assert bp_extra.value.status_code == 422


def test_gate_self_acceptance_covers_delivery_submitter(env):
    _database, service, db_url = env
    team = setup_team(service)
    reviewer = service.create_actor(
        team["governor"], name="Independent Reviewer", actor_type="developer"
    )["actor"]
    service.add_member(
        team["governor"],
        team["project"]["id"],
        actor_id=reviewer["id"],
        project_role="developer",
        idempotency_key="member-independent-reviewer",
    )
    task, delivery, review_id = mergeable(
        service, team, "self-delivery", submitter=_ctx(reviewer)
    )
    record_ci(service, team["developer"], delivery, "ci-self-delivery")
    record_bp(service, team["governor"], team["project"]["id"], "bp-self-delivery")

    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        connection.execute(
            "INSERT INTO acceptance_reviews ("
            " id, project_id, task_id, revision_id, revision_no, attempt_id,"
            " base_sha, head_sha, branch_name, reviewer_actor_id,"
            " developer_actor_id, verdict, commands_json, failure_reason,"
            " rework_round, max_rework_rounds, evidence_sha256,"
            " idempotency_key, created_at)"
            " SELECT 'ACR-SELF-DELIVERY', project_id, task_id, revision_id,"
            " revision_no, attempt_id, base_sha, head_sha, branch_name, ?,"
            " developer_actor_id, verdict, commands_json, failure_reason,"
            " rework_round, max_rework_rounds, evidence_sha256,"
            " 'self-delivery-review', '2099-12-31T23:59:59+00:00'"
            " FROM acceptance_reviews WHERE id = ?",
            (reviewer["id"], review_id),
        )
        connection.commit()

    gate = trusted_gate(service, team["tester"], task, delivery)
    assert gate["allowed"] is False
    assert "self_acceptance_forbidden" in _codes(gate)


def test_task_level_m3_requires_governor_approval(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, _review = mergeable(
        service, team, "task-m3", target_merge_risk="M3"
    )
    record_ci(service, team["developer"], delivery, "ci-task-m3")
    record_bp(service, team["governor"], team["project"]["id"], "bp-task-m3")

    by_developer = trusted_gate(service, team["developer"], task, delivery)
    assert by_developer["allowed"] is False
    assert "m3_requires_governor" in _codes(by_developer)

    by_governor = trusted_gate(service, team["governor"], task, delivery)
    assert by_governor["allowed"] is False
    assert "m3_approval_missing" in _codes(by_governor)
    assert _count(db_url, "merge_records") == 0

    approval = create_m3_approval(
        service,
        team["governor"],
        task,
        delivery,
        "task-m3-approval",
        "OWNER-TASK-M3",
    )
    assert approval["approval"]["approval_ref"] == "OWNER-TASK-M3"
    allowed = trusted_gate(service, team["governor"], task, delivery)
    assert allowed["allowed"] is True


def test_branch_protection_branch_filter_and_unverified_block(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, review_id = mergeable(service, team, "bp-branch")
    record_ci(service, team["developer"], delivery, "ci-bp-branch")
    record_bp(
        service,
        team["governor"],
        team["project"]["id"],
        "bp-dev-protected",
        branch="dev",
    )

    gate = trusted_gate(service, team["tester"], task, delivery)
    assert gate["allowed"] is False
    assert "branch_protection_unverified" in _codes(gate)

    with pytest.raises(DomainError) as merge_denied:
        service.create_merge(
            team["agent"],
            task["id"],
            payload=merge_payload(task, delivery, review_id),
            idempotency_key="merge-bp-branch",
            require_remote_evidence=True,
        )
    assert merge_denied.value.code == "branch_protection_unverified"
    assert merge_denied.value.status_code == 409
    assert _count(db_url, "merge_records") == 0

    record_bp(
        service,
        team["governor"],
        team["project"]["id"],
        "bp-main-unprotected",
        branch="main",
        protected=False,
        verdict="unprotected",
    )
    unprotected = trusted_gate(service, team["tester"], task, delivery)
    assert "branch_protection_unprotected" in _codes(unprotected)


def test_branch_protection_verdicts_recorded(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, _review = mergeable(service, team, "bp-verdicts")
    record_ci(service, team["developer"], delivery, "ci-bp-verdicts")

    cases = [
        (401, "unverifiable", False),
        (403, "unverifiable", False),
        (404, "unverifiable", False),
        (429, "blocked", False),
        (503, "blocked", False),
        (None, "blocked", False),
    ]
    for index, (status, verdict, protected) in enumerate(cases):
        record_bp(
            service,
            team["governor"],
            team["project"]["id"],
            f"bp-verdict-{index}",
            http_status=status,
            verdict=verdict,
            protected=protected,
        )
    listed = service.list_branch_protection_evidence(
        team["governor"], team["project"]["id"], branch="main", limit=50, offset=0
    )["items"]
    assert {item["verdict"] for item in listed} == {"unverifiable", "blocked"}
    assert _count(db_url, "branch_protection_evidence") == 6

    blocked = trusted_gate(service, team["tester"], task, delivery)
    assert blocked["allowed"] is False
    assert "branch_protection_unverified" in _codes(blocked)


def test_list_evidence_branch_filter_pagination_and_cross_project(env):
    _database, service, db_url = env
    team = setup_team(service)
    _task, delivery, _review = mergeable(service, team, "list-evidence")
    record_ci(service, team["developer"], delivery, "ci-list-1", run_id="run-list-1")
    record_ci(service, team["developer"], delivery, "ci-list-2", run_id="run-list-2")
    page = service.list_remote_ci_evidence(
        team["developer"], delivery["delivery_id"], limit=1, offset=1
    )
    assert len(page["items"]) == 1
    assert page["limit"] == 1 and page["offset"] == 1

    record_bp(
        service, team["governor"], team["project"]["id"], "bp-list-main", branch="main"
    )
    record_bp(
        service, team["governor"], team["project"]["id"], "bp-list-dev", branch="dev"
    )
    main_items = service.list_branch_protection_evidence(
        team["developer"], team["project"]["id"], branch="main", limit=50, offset=0
    )["items"]
    dev_items = service.list_branch_protection_evidence(
        team["developer"], team["project"]["id"], branch="dev", limit=50, offset=0
    )["items"]
    assert [item["branch"] for item in main_items] == ["main"]
    assert [item["branch"] for item in dev_items] == ["dev"]
    assert _count(db_url, "branch_protection_evidence") == 2

    outsider = service.create_actor(
        team["governor"], name="List Outsider", actor_type="developer"
    )["actor"]
    with pytest.raises(DomainError) as cross_ci:
        service.list_remote_ci_evidence(
            _ctx(outsider), delivery["delivery_id"], limit=50, offset=0
        )
    assert cross_ci.value.status_code == 404
    with pytest.raises(DomainError) as cross_bp:
        service.list_branch_protection_evidence(
            _ctx(outsider), team["project"]["id"], branch="main", limit=50, offset=0
        )
    assert cross_bp.value.status_code == 404


def test_create_merge_remote_evidence_toggle_and_idempotency_payload(env):
    _database, service, db_url = env
    team = setup_team(service)

    task, delivery, review_id = mergeable(service, team, "toggle-true")
    record_ci(service, team["developer"], delivery, "ci-toggle-true")
    record_bp(service, team["governor"], team["project"]["id"], "bp-toggle-true")
    merged_true = service.create_merge(
        team["agent"],
        task["id"],
        payload=merge_payload(task, delivery, review_id),
        idempotency_key="merge-toggle-true",
        require_remote_evidence=True,
    )
    assert merged_true["merge"]["merge_level"] == "M1"

    task2, delivery2, review2 = mergeable(service, team, "toggle-false")
    merged_false = service.create_merge(
        team["agent"],
        task2["id"],
        payload=merge_payload(task2, delivery2, review2),
        idempotency_key="merge-toggle-false",
        require_remote_evidence=False,
    )
    assert merged_false["merge"]["merge_level"] == "M1"

    record_ci(service, team["developer"], delivery2, "ci-toggle-false")
    with pytest.raises(DomainError) as conflict:
        service.create_merge(
            team["agent"],
            task2["id"],
            payload=merge_payload(task2, delivery2, review2),
            idempotency_key="merge-toggle-false",
            require_remote_evidence=True,
        )
    assert conflict.value.code == "idempotency_conflict"
    assert conflict.value.status_code == 409
    assert _count(db_url, "merge_records") == 2


def test_create_merge_concurrent_recovery_keeps_remote_evidence_payload(
    env, monkeypatch
):
    _database, service, db_url = env
    team = setup_team(service)

    task, delivery, review_id = mergeable(service, team, "recovery-true")
    record_ci(service, team["developer"], delivery, "recovery-ci-true")
    record_bp(service, team["governor"], team["project"]["id"], "recovery-bp-true")
    payload = merge_payload(task, delivery, review_id)
    first = service.create_merge(
        team["agent"],
        task["id"],
        payload=payload,
        idempotency_key="merge-recovery-true",
        require_remote_evidence=True,
    )

    task2, delivery2, review2 = mergeable(service, team, "recovery-false")
    payload2 = merge_payload(task2, delivery2, review2)
    first_false = service.create_merge(
        team["agent"],
        task2["id"],
        payload=payload2,
        idempotency_key="merge-recovery-false",
        require_remote_evidence=False,
    )

    def racing_idempotent(session, scope, key, request_payload, action):
        raise SqlAlchemyIntegrityError(
            "INSERT INTO idempotency_keys",
            {},
            sqlite3.IntegrityError(cabinet.IDEMPOTENCY_UNIQUE),
        )

    monkeypatch.setattr(service, "_idempotent", racing_idempotent)

    replayed = service.create_merge(
        team["agent"],
        task["id"],
        payload=payload,
        idempotency_key="merge-recovery-true",
        require_remote_evidence=True,
    )
    assert replayed["merge"]["merge_id"] == first["merge"]["merge_id"]

    replayed_false = service.create_merge(
        team["agent"],
        task2["id"],
        payload=payload2,
        idempotency_key="merge-recovery-false",
        require_remote_evidence=False,
    )
    assert replayed_false["merge"]["merge_id"] == first_false["merge"]["merge_id"]
    assert _count(db_url, "merge_records") == 2


def test_trusted_evidence_schemas_require_lowercase_hex_sha():
    schemas.TrustedMergeGateRequest(
        expected_revision_no=1, base_sha=BASE, head_sha=HEAD
    )
    for bad in ("A" * 40, "g" * 40):
        for field_name in ("base_sha", "head_sha"):
            with pytest.raises(ValidationError):
                schemas.TrustedMergeGateRequest(
                    expected_revision_no=1,
                    **{"base_sha": BASE, "head_sha": HEAD, field_name: bad},
                )

    ci_body = {
        "head_sha": BASE,
        "provider": "github_actions",
        "run_id": "run-2001",
        "check_name": "unit",
        "conclusion": "success",
        "evidence_url": "https://ci.example.invalid/run/2001",
        "evidence_sha256": SHA_OK,
    }
    schemas.RemoteCiEvidenceCreate(**ci_body)
    for bad in ("A" * 40, "g" * 40):
        with pytest.raises(ValidationError):
            schemas.RemoteCiEvidenceCreate(**{**ci_body, "head_sha": bad})
    for bad in ("A" * 64, "g" * 64):
        with pytest.raises(ValidationError):
            schemas.RemoteCiEvidenceCreate(**{**ci_body, "evidence_sha256": bad})

    bp_body = {
        "provider": "github",
        "repo_ref": "acme/harness",
        "branch": "main",
        "protected": True,
        "verdict": "protected",
        "evidence_ref": "https://api.example.invalid/protection",
        "evidence_sha256": SHA_2,
    }
    schemas.BranchProtectionEvidenceCreate(**bp_body)
    for bad in ("A" * 64, "g" * 64):
        with pytest.raises(ValidationError):
            schemas.BranchProtectionEvidenceCreate(
                **{**bp_body, "evidence_sha256": bad}
            )


def test_xingbu_check_merge_gate_still_audits(env):
    _database, service, db_url = env
    team = setup_team(service)
    task, delivery, _review = mergeable(service, team, "xingbu-audit")

    before = _count(db_url, "audit_events")
    result = service.check_merge_gate(
        team["tester"],
        task["id"],
        expected_revision_no=task["current_revision_no"],
        base_sha=delivery["base_sha"],
        head_sha=delivery["head_sha"],
    )
    assert result["allowed"] is True
    assert _count(db_url, "audit_events") == before + 1

    trusted = trusted_gate(service, team["tester"], task, delivery)
    assert trusted["allowed"] is False
    assert _count(db_url, "audit_events") == before + 1


def test_validate_worktree_ref_rejects_non_isolated_paths():
    from control_plane.git_trust import validate_worktree_ref

    for value in (".", "./", "~", "~/"):
        with pytest.raises(DomainError) as rejected:
            validate_worktree_ref(value)
        assert rejected.value.code == "invalid_worktree_ref"
        assert rejected.value.status_code == 422

    with pytest.raises(DomainError) as main_root:
        validate_worktree_ref(".")
    assert main_root.value.code == "invalid_worktree_ref"

    with pytest.raises(DomainError) as plain_dir:
        validate_worktree_ref("control_plane")
    assert plain_dir.value.code == "invalid_worktree_ref"

    with pytest.raises(DomainError) as plan_rel:
        validate_worktree_ref(".runtime/worktrees/../../Plan")
    assert plan_rel.value.code == "invalid_worktree_ref"

    with tempfile.TemporaryDirectory(
        prefix="p6-wt-", ignore_cleanup_errors=True
    ) as directory:
        absolute = (Path(directory) / "not-isolated").resolve()
        absolute.mkdir()
        with pytest.raises(DomainError) as absolute_rejected:
            validate_worktree_ref(str(absolute))
        assert absolute_rejected.value.code == "invalid_worktree_ref"

    assert (
        validate_worktree_ref(".runtime/worktrees/p6-s2")
        == ".runtime/worktrees/p6-s2"
    )


def test_http_routes_end_to_end(monkeypatch):
    from control_plane.api import create_app
    from tests.stage1.asgi_client import SyncASGIClient

    monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-git-http-", ignore_cleanup_errors=True
    ) as directory:
        url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(url)
        try:
            service = app.state.service
            team = setup_team(service)
            task, delivery, _review = mergeable(service, team, "http")
            client = SyncASGIClient(app)
            headers = {
                "Authorization": f"Bearer {team['governor_token']}",
                "Idempotency-Key": "http-bp",
            }
            try:
                response = client.post(
                    f"/api/v1/projects/{team['project']['id']}"
                    "/branch-protection-evidence",
                    json=bp_payload(),
                    headers=headers,
                )
            except (OSError, RuntimeError) as exc:
                message = str(exc).lower()
                if (
                    "10051" in message
                    or "loopback" in message
                    or "restricted" in message
                ):
                    pytest.skip(f"ASGI loopback unavailable in sandbox: {exc}")
                raise
            assert response.status_code == 200, response.text
            assert response.json()["evidence"]["verdict"] == "protected"

            listed = client.get(
                f"/api/v1/projects/{team['project']['id']}"
                "/branch-protection-evidence?branch=main",
                headers={"Authorization": f"Bearer {team['governor_token']}"},
            )
            assert listed.status_code == 200, listed.text
            assert len(listed.json()["items"]) == 1

            ci_response = client.post(
                f"/api/v1/git-deliveries/{delivery['delivery_id']}"
                "/remote-ci-evidence",
                json=ci_payload(delivery),
                headers={
                    "Authorization": f"Bearer {team['governor_token']}",
                    "Idempotency-Key": "http-ci",
                },
            )
            assert ci_response.status_code == 200, ci_response.text
            assert ci_response.json()["evidence"]["conclusion"] == "success"

            ci_list = client.get(
                f"/api/v1/git-deliveries/{delivery['delivery_id']}"
                "/remote-ci-evidence",
                headers={"Authorization": f"Bearer {team['governor_token']}"},
            )
            assert ci_list.status_code == 200, ci_list.text
            assert len(ci_list.json()["items"]) == 1

            gate = client.post(
                f"/api/v1/tasks/{task['id']}/trusted-merge-gate-check",
                json={
                    "expected_revision_no": task["current_revision_no"],
                    "base_sha": delivery["base_sha"],
                    "head_sha": delivery["head_sha"],
                    "require_remote_ci": True,
                    "require_branch_protection": True,
                },
                headers={"Authorization": f"Bearer {team['governor_token']}"},
            )
            assert gate.status_code == 200, gate.text
            assert gate.json()["allowed"] is True
        finally:
            app.state.database.dispose()