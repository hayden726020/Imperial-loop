"""P6-S3（P6-DELIVERY）严格 TDD：Bug 目标版本绑定复测闭环与 R0–R3 发布回滚。

覆盖 §6.3 `P6-DELIV-POS-01/02`、`P6-DELIV-NEG-01/02/03` 与 §4.3：
- `bind_bug_target_release` / `list_bug_target_releases` 的服务端 `fix_round` 推导、
  `expected_version` 与 `bug_cases.version` CAS、同轮同环境唯一冲突、并发幂等恢复；
- `submit_retest` / `close_case` 双口径（已绑定目标版本 / 未绑定 Stage 5 兼容）；
- 跨项目 404、RBAC、Schema `extra="forbid"` 与 40 位小写 hex `pattern`；
- R0–R3 构建/审批/部署/回滚与未验证/未签名/撤销/回滚同构建等负向拒绝；
- 2 条新 HTTP 路由（`POST/GET /api/v1/bug-cases/{case_id}/target-release(s)`）。

本文件含 1 条 HTTP 路由端到端用例，仅在禁止 loopback socketpair（WinError
10051）的沙箱自动 skip；其余业务断言通过服务层直调同一入口。本地证据桩只
证明控制面账本，不冒充真实生产部署或真实远端验收。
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

BASE = "1" * 40
HEAD = "2" * 40
OTHER = "3" * 40
# 绑定/复测/结案要求 delivery.head_sha == verified_head_sha 且 verified_head_sha
# == merge.merge_sha，故本地确定性夹具将 merge_sha 与 delivery head 取同一值。
MERGE = HEAD
EVID = "5" * 64
ARTIFACT_A = "a" * 64
ARTIFACT_B = "b" * 64
ARTIFACT_C = "c" * 64


@pytest.fixture
def env():
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-deliv-", ignore_cleanup_errors=True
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


def _sql(db_url, statement, params=()):
    with contextlib.closing(sqlite3.connect(_db_path(db_url))) as connection:
        connection.execute(statement, params)
        connection.commit()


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
        "tester_row": tester,
        "tester_token": tester_token,
        "agent": _ctx(agent),
        "agent_row": agent,
        "agent_token": agent_token,
        "worker": _ctx(worker),
        "worker_row": worker,
        "worker_token": worker_token,
        "project": project,
    }


def report_payload(**overrides):
    body = {
        "module_key": "services-api",
        "symptom": "Login fails on staging build",
        "error_signature": "",
        "target_env": "staging",
        "dedup_key": "",
    }
    body.update(overrides)
    return body


def delivery_payload(task, attempt_id, **overrides):
    body = {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": BASE,
        "head_sha": HEAD,
        "branch_name": "feat/phase6-delivery",
        "worktree_ref": ".runtime/worktrees/p6-s3",
        "changed_files": ["control_plane/bugs.py"],
        "diff_summary": "bug target release binding",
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
        "branch_name": "feat/phase6-delivery",
        "verdict": "passed",
        "commands": [
            {
                "command": "python -m pytest tests -q",
                "working_dir": ".",
                "exit_code": 0,
                "output_summary": "phase6 delivery tests passed",
                "env_summary": "Python / SQLite / temp workspace",
                "started_at": "2026-12-11T00:00:00+00:00",
                "finished_at": "2026-12-11T00:01:00+00:00",
            }
        ],
        "failure_reason": "",
    }
    body.update(overrides)
    return body


def merge_payload(task, delivery, review_ref, **overrides):
    body = {
        "expected_revision_no": delivery["revision_no"],
        "delivery_id": delivery["delivery_id"],
        "merge_level": "M1",
        "target_branch": "main",
        "expected_base_sha": delivery["base_sha"],
        "head_sha": delivery["head_sha"],
        "merge_sha": MERGE,
        "xingbu_review_ref": review_ref,
        "xingbu_verdict": "passed",
        "ci_check_summary": "phase6 delivery checks passed",
    }
    body.update(overrides)
    return body


def bind_payload(
    expected_version,
    fix_task_id,
    delivery_id,
    *,
    version_tag="v1.0.0",
    verified_head_sha=HEAD,
    target_env="staging",
    release_build_id=None,
):
    body = {
        "expected_version": expected_version,
        "fix_task_id": fix_task_id,
        "delivery_id": delivery_id,
        "version_tag": version_tag,
        "verified_head_sha": verified_head_sha,
        "target_env": target_env,
    }
    if release_build_id is not None:
        body["release_build_id"] = release_build_id
    return body


def retest_payload(
    fix_task_id,
    delivery_id=None,
    *,
    verified_head_sha=MERGE,
    target_env="staging",
    verdict="passed",
    failure="",
    evidence_sha=EVID,
):
    body = {
        "fix_task_id": fix_task_id,
        "verified_head_sha": verified_head_sha,
        "target_env": target_env,
        "verdict": verdict,
        "evidence_ref": "evidence/p6-deliv",
        "evidence_sha256": evidence_sha,
        "failure_reason": failure,
    }
    if delivery_id is not None:
        body["delivery_id"] = delivery_id
    return body


def _drive_to_merged(service, team, fix_task):
    """将 022 之外既有链路的 fix task 驱动到 lifecycle_status='merged'。

    全程复用既有 service 入口（ready→执行→测试→交付→验收→合并→收口），
    保证 execution_attempts / git_deliveries / merge_records 外键与状态一致。
    """
    developer = team["developer"]
    worker = team["worker"]
    tester = team["tester"]
    agent = team["agent"]
    task = fix_task
    key = task["id"]

    task = service.transition_task(
        developer,
        task["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-ready",
    )["task"]
    worker_row = service.create_worker(
        worker,
        name=f"w-{key}",
        capabilities=["git"],
        resource_limits={
            "cpu_percent": 80,
            "memory_mb": 8192,
            "disk_mb": 10240,
            "slots": 1,
        },
        owner_actor_id=worker.actor_id,
        idempotency_key=f"{key}-worker",
    )["worker"]
    instance = service.register_worker_instance(
        worker,
        worker_row["id"],
        boot_id=f"boot-{key}",
        capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192},
        idempotency_key=f"{key}-instance",
    )["instance"]
    service.heartbeat_instance(
        worker,
        instance["instance_id"],
        status="online",
        metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
        idempotency_key=f"{key}-beat",
    )
    lease = service.acquire_lease(
        worker,
        task["id"],
        worker_id=worker_row["id"],
        worker_instance_id=instance["instance_id"],
        revision_id=task["current_revision_id"],
        ttl_seconds=300,
        idempotency_key=f"{key}-lease",
    )
    attempt_id = lease["attempt"]["id"]
    task = service.transition_task(
        worker,
        task["id"],
        transition="start_execution",
        expected_lifecycle_status="ready",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-start",
    )["task"]
    task = service.transition_task(
        worker,
        task["id"],
        transition="execution_succeeded",
        expected_lifecycle_status="running",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-exec",
    )["task"]
    task = service.transition_task(
        tester,
        task["id"],
        transition="start_test",
        expected_lifecycle_status="awaiting_test",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-test",
    )["task"]
    delivery = service.create_delivery(
        developer,
        task["id"],
        payload=delivery_payload(task, attempt_id),
        idempotency_key=f"{key}-delivery",
    )["delivery"]
    reviewed = service.submit_acceptance_review(
        tester,
        task["id"],
        payload=review_payload(task, attempt_id),
        idempotency_key=f"{key}-review",
    )
    task = reviewed["task"]
    review_id = reviewed["review"]["review_id"]
    service.create_merge(
        agent,
        task["id"],
        payload=merge_payload(task, delivery, review_id),
        idempotency_key=f"{key}-merge",
    )
    task = service.transition_task(
        developer,
        task["id"],
        transition="begin_merge",
        expected_lifecycle_status="test_passed",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-begin-merge",
    )["task"]
    task = service.transition_task(
        developer,
        task["id"],
        transition="merge",
        expected_lifecycle_status="merge_pending",
        expected_version=task["version"],
        payload={},
        idempotency_key=f"{key}-merged",
    )["task"]
    assert task["lifecycle_status"] == "merged"
    return task, delivery, review_id


def _case_with_merged_fix_task(service, team, key, dispatch_actor=None):
    """一份 Bug 报告 → 派单 → 合并好的 fix task，返回 (case, task, delivery)。"""
    case = service.create_bug_report(
        team["tester"],
        team["project"]["id"],
        payload=report_payload(symptom=f"regression for {key}"),
        idempotency_key=f"{key}-report",
    )["case"]
    dispatched = service.dispatch_fix_task(
        dispatch_actor or team["agent"],
        case["case_id"],
        payload={"expected_version": case["version"], "target_env": "staging"},
        idempotency_key=f"{key}-dispatch",
    )
    task, delivery, _review = _drive_to_merged(service, team, dispatched["fix_task"])
    fresh = service.get_bug_case(team["tester"], case["case_id"])["case"]
    return fresh, task, delivery


def _current_version(service, team, case_id):
    return service.get_bug_case(team["tester"], case_id)["case"]["version"]


# ---------------------------------------------------------------------------
# POS-01：去重 → 单次派单 → 目标版本绑定 → 目标版本复测 passed → 关闭
# ---------------------------------------------------------------------------


def test_p6_deliv_pos_01_dedup_bind_retest_close(env):
    _database, service, db_url = env
    team = setup_team(service)

    first = service.create_bug_report(
        team["tester"],
        team["project"]["id"],
        payload=report_payload(),
        idempotency_key="pos1-report-1",
    )["case"]
    case_id = first["case_id"]
    for index in (2, 3):
        third = service.create_bug_report(
            team["tester"],
            team["project"]["id"],
            payload=report_payload(),
            idempotency_key=f"pos1-report-{index}",
        )["case"]
    assert third["report_count"] == 3
    assert _count(db_url, "bug_cases") == 1

    dispatched = service.dispatch_fix_task(
        team["agent"],
        case_id,
        payload={"expected_version": third["version"], "target_env": "staging"},
        idempotency_key="pos1-dispatch",
    )
    fix_task = dispatched["fix_task"]
    with pytest.raises(DomainError) as duplicate:
        service.dispatch_fix_task(
            team["agent"],
            case_id,
            payload={
                "expected_version": dispatched["case"]["version"],
                "target_env": "staging",
            },
            idempotency_key="pos1-dispatch-2",
        )
    assert duplicate.value.code == "duplicate_fix_task"
    assert _count(db_url, "tasks") == 1

    task, delivery, _review = _drive_to_merged(service, team, fix_task)

    version = _current_version(service, team, case_id)
    bound = service.bind_bug_target_release(
        team["tester"],
        case_id,
        payload=bind_payload(version, task["id"], delivery["delivery_id"]),
        idempotency_key="pos1-bind",
    )
    assert bound["target_release"]["fix_round"] == 1
    assert bound["target_release"]["verified_head_sha"] == HEAD
    assert bound["target_release"]["delivery_id"] == delivery["delivery_id"]
    assert _count(db_url, "bug_target_releases") == 1

    retested = service.submit_bug_retest(
        team["tester"],
        case_id,
        payload=retest_payload(task["id"], delivery_id=delivery["delivery_id"]),
        idempotency_key="pos1-retest",
    )
    assert retested["retest"]["verdict"] == "passed"
    assert retested["retest"]["verified_head_sha"] == HEAD

    close_version = _current_version(service, team, case_id)
    closed = service.close_bug_case(
        team["tester"],
        case_id,
        payload={
            "expected_version": close_version,
            "fix_task_id": task["id"],
            "retest_id": retested["retest"]["retest_id"],
            "target_env": "staging",
        },
        idempotency_key="pos1-close",
    )
    assert closed["case"]["status"] == "closed"

    listed = service.list_bug_target_releases(team["tester"], case_id, limit=10, offset=0)
    assert len(listed["items"]) == 1
    assert listed["items"][0]["fix_round"] == 1


# ---------------------------------------------------------------------------
# POS-02：R0/R1/R2 构建部署 + 回滚；R3 最高管理员审批部署
# ---------------------------------------------------------------------------


def _make_build(service, actor, project_id, key, version_tag, artifact, *, sig="verified"):
    return service.create_release_build(
        actor,
        project_id,
        payload={
            "version_tag": version_tag,
            "git_commit_sha": HEAD,
            "artifact_uri": f"https://art.example.invalid/{version_tag}",
            "artifact_sha256": artifact,
            "signature_ref": f"sig:{version_tag}",
            "signature_status": sig,
            "platform_compat": {
                "web": {"status": "not_applicable"},
                "desktop": {"status": "not_applicable"},
                "mobile": {"status": "not_applicable"},
            },
        },
        idempotency_key=key,
    )["build"]


def _verify_build(service, actor, build_id, key):
    return service.verify_release_build(
        actor, build_id, payload={"outcome": "verified"}, idempotency_key=key
    )["build"]


def test_p6_deliv_pos_02_release_r0_r3_rollback(env):
    _database, service, _db_url = env
    team = setup_team(service)
    project_id = team["project"]["id"]

    build_a = _make_build(service, team["agent"], project_id, "pos2-build-a", "v1.0.0", ARTIFACT_A)
    _verify_build(service, team["agent"], build_a["build_id"], "pos2-verify-a")
    deploy_a = service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": build_a["build_id"],
            "target_env": "dev",
            "release_level": "R0",
            "deployment_ref": "pos2-deploy-a",
        },
        idempotency_key="pos2-deploy-a",
    )
    assert deploy_a["active_release"]["active_build_id"] == build_a["build_id"]

    build_b = _make_build(service, team["agent"], project_id, "pos2-build-b", "v1.0.1", ARTIFACT_B)
    _verify_build(service, team["agent"], build_b["build_id"], "pos2-verify-b")
    deploy_b = service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": build_b["build_id"],
            "target_env": "dev",
            "release_level": "R0",
            "deployment_ref": "pos2-deploy-b",
        },
        idempotency_key="pos2-deploy-b",
    )
    assert deploy_b["active_release"]["active_build_id"] == build_b["build_id"]

    rolled = service.rollback_release(
        team["agent"],
        project_id,
        payload={
            "target_build_id": build_a["build_id"],
            "target_env": "dev",
            "rollback_reason": "staging regression detected",
            "rollback_ref": "pos2-rollback",
        },
        idempotency_key="pos2-rollback",
    )
    assert rolled["active_release"]["active_build_id"] == build_a["build_id"]

    active = service.get_active_release(team["tester"], project_id, target_env="dev")
    assert active["active_release"]["active_build_id"] == build_a["build_id"]

    build_r3 = _make_build(
        service, team["agent"], project_id, "pos2-build-r3", "v2.0.0", ARTIFACT_C
    )
    _verify_build(service, team["agent"], build_r3["build_id"], "pos2-verify-r3")
    approval = service.create_release_approval(
        team["governor"],
        project_id,
        payload={
            "build_id": build_r3["build_id"],
            "artifact_sha256": ARTIFACT_C,
            "target_env": "production",
            "approval_ref": "OWNER-R3-POS2",
        },
        idempotency_key="pos2-approval-r3",
    )
    assert approval["approval"]["release_level"] == "R3"
    deployed_r3 = service.deploy_release(
        team["governor"],
        project_id,
        payload={
            "build_id": build_r3["build_id"],
            "target_env": "production",
            "release_level": "R3",
            "deployment_ref": "pos2-deploy-r3",
        },
        idempotency_key="pos2-deploy-r3",
    )
    assert deployed_r3["active_release"]["active_build_id"] == build_r3["build_id"]

    # R1(staging) 多环境独立 active release：部署两个 build 后回滚到首个
    build_s1 = _make_build(
        service, team["agent"], project_id, "pos2-build-s1", "v1.1.0", ARTIFACT_A
    )
    _verify_build(service, team["agent"], build_s1["build_id"], "pos2-verify-s1")
    deploy_s1 = service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": build_s1["build_id"],
            "target_env": "staging",
            "release_level": "R1",
            "deployment_ref": "pos2-deploy-s1",
        },
        idempotency_key="pos2-deploy-s1",
    )
    assert deploy_s1["active_release"]["active_build_id"] == build_s1["build_id"]
    build_s2 = _make_build(
        service, team["agent"], project_id, "pos2-build-s2", "v1.1.1", ARTIFACT_B
    )
    _verify_build(service, team["agent"], build_s2["build_id"], "pos2-verify-s2")
    service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": build_s2["build_id"],
            "target_env": "staging",
            "release_level": "R1",
            "deployment_ref": "pos2-deploy-s2",
        },
        idempotency_key="pos2-deploy-s2",
    )
    rolled_s = service.rollback_release(
        team["agent"],
        project_id,
        payload={
            "target_build_id": build_s1["build_id"],
            "target_env": "staging",
            "rollback_reason": "staging regression detected",
            "rollback_ref": "pos2-rollback-s",
        },
        idempotency_key="pos2-rollback-s",
    )
    assert rolled_s["active_release"]["active_build_id"] == build_s1["build_id"]

    # R2(preprod) 多环境独立 active release：部署两个 build 后回滚到首个
    build_p1 = _make_build(
        service, team["agent"], project_id, "pos2-build-p1", "v1.2.0", ARTIFACT_C
    )
    _verify_build(service, team["agent"], build_p1["build_id"], "pos2-verify-p1")
    service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": build_p1["build_id"],
            "target_env": "preprod",
            "release_level": "R2",
            "deployment_ref": "pos2-deploy-p1",
        },
        idempotency_key="pos2-deploy-p1",
    )
    build_p2 = _make_build(
        service, team["agent"], project_id, "pos2-build-p2", "v1.2.1", ARTIFACT_A
    )
    _verify_build(service, team["agent"], build_p2["build_id"], "pos2-verify-p2")
    service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": build_p2["build_id"],
            "target_env": "preprod",
            "release_level": "R2",
            "deployment_ref": "pos2-deploy-p2",
        },
        idempotency_key="pos2-deploy-p2",
    )
    rolled_p = service.rollback_release(
        team["agent"],
        project_id,
        payload={
            "target_build_id": build_p1["build_id"],
            "target_env": "preprod",
            "rollback_reason": "preprod soak regression",
            "rollback_ref": "pos2-rollback-p",
        },
        idempotency_key="pos2-rollback-p",
    )
    assert rolled_p["active_release"]["active_build_id"] == build_p1["build_id"]


# ---------------------------------------------------------------------------
# NEG-01：目标版本不符 / 修复任务未合并 / 复测缺失
# ---------------------------------------------------------------------------


def test_p6_deliv_neg_01_mismatch_not_merged_retest_required(env):
    _database, service, db_url = env
    team = setup_team(service)

    # 修复任务未合并：draft 状态的 fix task 直接绑定
    draft_case = service.create_bug_report(
        team["tester"],
        team["project"]["id"],
        payload=report_payload(symptom="draft case symptom"),
        idempotency_key="neg1-report-draft",
    )["case"]
    draft_dispatch = service.dispatch_fix_task(
        team["agent"],
        draft_case["case_id"],
        payload={"expected_version": draft_case["version"], "target_env": "staging"},
        idempotency_key="neg1-dispatch-draft",
    )
    with pytest.raises(DomainError) as not_merged:
        service.bind_bug_target_release(
            team["tester"],
            draft_case["case_id"],
            payload=bind_payload(
                _current_version(service, team, draft_case["case_id"]),
                draft_dispatch["fix_task"]["id"],
                "GITDELIV-doesnotexist",
            ),
            idempotency_key="neg1-bind-not-merged",
        )
    assert not_merged.value.code == "fix_task_not_merged"
    assert not_merged.value.status_code == 409
    assert _count(db_url, "bug_target_releases") == 0

    # 目标版本不符：release_build 的 version_tag 与绑定不一致
    case, task, delivery = _case_with_merged_fix_task(service, team, "neg1-main")
    project_id = team["project"]["id"]
    wrong_build = _make_build(
        service, team["agent"], project_id, "neg1-build", "v9.9.9", ARTIFACT_A
    )
    with pytest.raises(DomainError) as mismatch:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
                version_tag="v1.0.0",
                release_build_id=wrong_build["build_id"],
            ),
            idempotency_key="neg1-bind-mismatch",
        )
    assert mismatch.value.code == "target_release_mismatch"
    assert mismatch.value.status_code == 409
    assert _count(db_url, "bug_target_releases") == 0

    # 正常绑定后可复测；关闭时引用不存在的 retest 记录 → retest_required
    bound = service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
        ),
        idempotency_key="neg1-bind-ok",
    )
    assert bound["target_release"]["fix_round"] == 1
    service.submit_bug_retest(
        team["tester"],
        case["case_id"],
        payload=retest_payload(task["id"], delivery_id=delivery["delivery_id"]),
        idempotency_key="neg1-retest",
    )
    with pytest.raises(DomainError) as retest_required:
        service.close_bug_case(
            team["tester"],
            case["case_id"],
            payload={
                "expected_version": _current_version(service, team, case["case_id"]),
                "fix_task_id": task["id"],
                "retest_id": "BUGRETEST-doesnotexist",
                "target_env": "staging",
            },
            idempotency_key="neg1-close-missing-retest",
        )
    assert retest_required.value.code == "retest_required"
    assert retest_required.value.status_code == 409


# ---------------------------------------------------------------------------
# NEG-02：开发/报告人自复测、自结案被拒绝（403）
# ---------------------------------------------------------------------------


def test_p6_deliv_neg_02_self_retest_and_self_close_forbidden(env):
    _database, service, _db_url = env
    team = setup_team(service)
    # 以最高管理员派单，使其成为 fix task 创建者/所有者；随后以其自复测/自结案
    # 命中独立性别名（不改写 append-only 的 git_deliveries）。
    case, task, delivery = _case_with_merged_fix_task(
        service, team, "neg2", dispatch_actor=team["governor"]
    )

    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
        ),
        idempotency_key="neg2-bind",
    )
    # 独立测试员先完成一次 passed 复测
    passed = service.submit_bug_retest(
        team["tester"],
        case["case_id"],
        payload=retest_payload(task["id"], delivery_id=delivery["delivery_id"]),
        idempotency_key="neg2-retest-pass",
    )
    retest_id = passed["retest"]["retest_id"]

    # 派单者（fix task 创建者/所有者）自复测 → self_retest_forbidden
    with pytest.raises(DomainError) as self_retest:
        service.submit_bug_retest(
            team["governor"],
            case["case_id"],
            payload=retest_payload(task["id"], delivery_id=delivery["delivery_id"]),
            idempotency_key="neg2-self-retest",
        )
    assert self_retest.value.code == "self_retest_forbidden"
    assert self_retest.value.status_code == 403

    # 派单者自结案 → self_close_forbidden
    with pytest.raises(DomainError) as self_close:
        service.close_bug_case(
            team["governor"],
            case["case_id"],
            payload={
                "expected_version": _current_version(service, team, case["case_id"]),
                "fix_task_id": task["id"],
                "retest_id": retest_id,
                "target_env": "staging",
            },
            idempotency_key="neg2-self-close",
        )
    assert self_close.value.code == "self_close_forbidden"
    assert self_close.value.status_code == 403


# ---------------------------------------------------------------------------
# NEG-03：未验证/未签名/撤销构建、R3 无审批、回滚到当前 build
# ---------------------------------------------------------------------------


def test_p6_deliv_neg_03_release_rejections(env):
    _database, service, db_url = env
    team = setup_team(service)
    project_id = team["project"]["id"]

    not_verified = _make_build(
        service, team["agent"], project_id, "neg3-build-nv", "v0.0.1", ARTIFACT_A
    )
    with pytest.raises(DomainError) as nv:
        service.deploy_release(
            team["agent"],
            project_id,
            payload={
                "build_id": not_verified["build_id"],
                "target_env": "dev",
                "release_level": "R0",
                "deployment_ref": "neg3-nv",
            },
            idempotency_key="neg3-deploy-nv",
        )
    assert nv.value.code == "release_build_not_verified"
    assert nv.value.status_code == 409

    revoked = _make_build(
        service, team["agent"], project_id, "neg3-build-rv", "v0.0.2", ARTIFACT_B
    )
    _verify_build(service, team["agent"], revoked["build_id"], "neg3-verify-rv")
    service.revoke_release_build(
        team["governor"],
        revoked["build_id"],
        payload={"reason": "compromised artifact detected"},
        idempotency_key="neg3-revoke",
    )
    with pytest.raises(DomainError) as rv:
        service.deploy_release(
            team["agent"],
            project_id,
            payload={
                "build_id": revoked["build_id"],
                "target_env": "dev",
                "release_level": "R0",
                "deployment_ref": "neg3-rv",
            },
            idempotency_key="neg3-deploy-rv",
        )
    assert rv.value.code == "release_build_revoked"
    assert rv.value.status_code == 409

    unsigned = _make_build(
        service, team["agent"], project_id, "neg3-build-us", "v0.0.3", ARTIFACT_C
    )
    _verify_build(service, team["agent"], unsigned["build_id"], "neg3-verify-us")
    _sql(
        db_url,
        "UPDATE release_builds SET signature_status = 'unverified' WHERE id = ?",
        (unsigned["build_id"],),
    )
    with pytest.raises(DomainError) as us:
        service.deploy_release(
            team["agent"],
            project_id,
            payload={
                "build_id": unsigned["build_id"],
                "target_env": "dev",
                "release_level": "R0",
                "deployment_ref": "neg3-us",
            },
            idempotency_key="neg3-deploy-us",
        )
    assert us.value.code == "signature_not_verified"
    assert us.value.status_code == 409

    prod_build = _make_build(
        service, team["agent"], project_id, "neg3-build-prod", "v3.0.0", ARTIFACT_A
    )
    _verify_build(service, team["agent"], prod_build["build_id"], "neg3-verify-prod")
    with pytest.raises(DomainError) as r3_missing:
        service.deploy_release(
            team["governor"],
            project_id,
            payload={
                "build_id": prod_build["build_id"],
                "target_env": "production",
                "release_level": "R3",
                "deployment_ref": "neg3-prod",
            },
            idempotency_key="neg3-deploy-prod",
        )
    assert r3_missing.value.code == "r3_approval_missing"
    assert r3_missing.value.status_code == 409

    same = _make_build(
        service, team["agent"], project_id, "neg3-build-same", "v4.0.0", ARTIFACT_B
    )
    _verify_build(service, team["agent"], same["build_id"], "neg3-verify-same")
    service.deploy_release(
        team["agent"],
        project_id,
        payload={
            "build_id": same["build_id"],
            "target_env": "dev",
            "release_level": "R0",
            "deployment_ref": "neg3-deploy-same",
        },
        idempotency_key="neg3-deploy-same",
    )
    with pytest.raises(DomainError) as same_build:
        service.rollback_release(
            team["agent"],
            project_id,
            payload={
                "target_build_id": same["build_id"],
                "target_env": "dev",
                "rollback_reason": "cannot rollback to itself",
                "rollback_ref": "neg3-rollback-same",
            },
            idempotency_key="neg3-rollback-same",
        )
    assert same_build.value.code == "rollback_same_build"
    assert same_build.value.status_code == 409

    # R3 部署：非最高管理员（agent）即便有审批也需 governor → r3_requires_governor(403)
    r3_gov_build = _make_build(
        service, team["agent"], project_id, "neg3-build-r3gov", "v6.0.0", ARTIFACT_A
    )
    _verify_build(service, team["agent"], r3_gov_build["build_id"], "neg3-verify-r3gov")
    with pytest.raises(DomainError) as r3_gov:
        service.deploy_release(
            team["agent"],
            project_id,
            payload={
                "build_id": r3_gov_build["build_id"],
                "target_env": "production",
                "release_level": "R3",
                "deployment_ref": "neg3-r3gov",
            },
            idempotency_key="neg3-deploy-r3gov",
        )
    assert r3_gov.value.code == "r3_requires_governor"
    assert r3_gov.value.status_code == 403

    # R3 审批过期：存在他 build 的 R3 approval，当前 build 无精确绑定 → r3_approval_stale(409)
    stale_build = _make_build(
        service, team["agent"], project_id, "neg3-build-stale", "v7.0.0", ARTIFACT_B
    )
    _verify_build(service, team["agent"], stale_build["build_id"], "neg3-verify-stale")
    service.create_release_approval(
        team["governor"],
        project_id,
        payload={
            "build_id": stale_build["build_id"],
            "artifact_sha256": ARTIFACT_B,
            "target_env": "production",
            "approval_ref": "NEG3-STALE",
        },
        idempotency_key="neg3-approval-stale",
    )
    other_build = _make_build(
        service, team["agent"], project_id, "neg3-build-other", "v7.0.1", ARTIFACT_C
    )
    _verify_build(service, team["agent"], other_build["build_id"], "neg3-verify-other")
    with pytest.raises(DomainError) as stale_appr:
        service.deploy_release(
            team["governor"],
            project_id,
            payload={
                "build_id": other_build["build_id"],
                "target_env": "production",
                "release_level": "R3",
                "deployment_ref": "neg3-stale-appr",
            },
            idempotency_key="neg3-deploy-stale-appr",
        )
    assert stale_appr.value.code == "r3_approval_stale"
    assert stale_appr.value.status_code == 409

    # R3 回滚：production 存在 R3 active deployment 时，非 governor 回滚 → r3_requires_governor(403)
    r3_active = _make_build(
        service, team["agent"], project_id, "neg3-build-r3act", "v7.1.0", ARTIFACT_A
    )
    _verify_build(service, team["agent"], r3_active["build_id"], "neg3-verify-r3act")
    service.create_release_approval(
        team["governor"],
        project_id,
        payload={
            "build_id": r3_active["build_id"],
            "artifact_sha256": ARTIFACT_A,
            "target_env": "production",
            "approval_ref": "NEG3-R3ACT",
        },
        idempotency_key="neg3-approval-r3act",
    )
    service.deploy_release(
        team["governor"],
        project_id,
        payload={
            "build_id": r3_active["build_id"],
            "target_env": "production",
            "release_level": "R3",
            "deployment_ref": "neg3-deploy-r3act",
        },
        idempotency_key="neg3-deploy-r3act",
    )
    with pytest.raises(DomainError) as r3_rollback:
        service.rollback_release(
            team["agent"],
            project_id,
            payload={
                "target_build_id": other_build["build_id"],
                "target_env": "production",
                "rollback_reason": "non-governor attempted rollback",
                "rollback_ref": "neg3-r3-rollback",
            },
            idempotency_key="neg3-r3-rollback",
        )
    assert r3_rollback.value.code == "r3_requires_governor"
    assert r3_rollback.value.status_code == 403

    # 无 active release 的环境回滚 → active_release_missing(409)
    with pytest.raises(DomainError) as no_active:
        service.rollback_release(
            team["agent"],
            project_id,
            payload={
                "target_build_id": same["build_id"],
                "target_env": "staging",
                "rollback_reason": "no active release on staging",
                "rollback_ref": "neg3-no-active",
            },
            idempotency_key="neg3-no-active",
        )
    assert no_active.value.code == "active_release_missing"
    assert no_active.value.status_code == 409


# ---------------------------------------------------------------------------
# 并发幂等恢复：同键同载荷在 IntegrityError(IDEMPOTENCY_UNIQUE) 下回放原结果
# ---------------------------------------------------------------------------


def test_bind_target_release_concurrent_recovery(env, monkeypatch):
    _database, service, db_url = env
    team = setup_team(service)
    case, task, delivery = _case_with_merged_fix_task(service, team, "recover")

    payload = bind_payload(
        _current_version(service, team, case["case_id"]),
        task["id"],
        delivery["delivery_id"],
    )
    first = service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=payload,
        idempotency_key="recover-bind",
    )
    assert first["target_release"]["fix_round"] == 1

    def racing_idempotent(session, scope, key, request_payload, action):
        raise SqlAlchemyIntegrityError(
            "INSERT INTO idempotency_keys",
            {},
            sqlite3.IntegrityError(cabinet.IDEMPOTENCY_UNIQUE),
        )

    monkeypatch.setattr(service, "_idempotent", racing_idempotent)
    replayed = service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=payload,
        idempotency_key="recover-bind",
    )
    assert replayed["target_release"]["id"] == first["target_release"]["id"]
    assert _count(db_url, "bug_target_releases") == 1


# ---------------------------------------------------------------------------
# CAS stale_version：expected_version 不匹配当前 bug_cases.version → 409 零写入
# ---------------------------------------------------------------------------


def test_bind_target_release_stale_version(env):
    _database, service, db_url = env
    team = setup_team(service)
    case, task, delivery = _case_with_merged_fix_task(service, team, "stale")

    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
        ),
        idempotency_key="stale-bind",
    )
    assert _count(db_url, "bug_target_releases") == 1

    with pytest.raises(DomainError) as stale:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=bind_payload(
                case["version"],  # 旧的 expected_version
                task["id"],
                delivery["delivery_id"],
                target_env="preprod",
            ),
            idempotency_key="stale-bind-2",
        )
    assert stale.value.code == "stale_version"
    assert stale.value.status_code == 409
    assert _count(db_url, "bug_target_releases") == 1


# ---------------------------------------------------------------------------
# 同轮同环境唯一冲突：不同幂等键命中 (case, fix_round, target_env) → 409
# ---------------------------------------------------------------------------


def test_bind_target_release_conflict_same_round_env(env):
    _database, service, db_url = env
    team = setup_team(service)
    case, task, delivery = _case_with_merged_fix_task(service, team, "conflict")

    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
        ),
        idempotency_key="conflict-bind-1",
    )
    with pytest.raises(DomainError) as conflict:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
            ),
            idempotency_key="conflict-bind-2",
        )
    assert conflict.value.code == "target_release_conflict"
    assert conflict.value.status_code == 409
    assert _count(db_url, "bug_target_releases") == 1


# ---------------------------------------------------------------------------
# 双口径兼容：未绑定且不传 delivery_id 走 Stage 5；已绑定缺 delivery_id 返 422
# ---------------------------------------------------------------------------


def test_retest_dual_path_compatibility(env):
    _database, service, _db_url = env
    team = setup_team(service)

    # 口径 2：未绑定且不传 delivery_id，保持 Stage 5 既有行为
    case_loose, task_loose, _delivery_loose = _case_with_merged_fix_task(
        service, team, "dual-loose"
    )
    loose = service.submit_bug_retest(
        team["tester"],
        case_loose["case_id"],
        payload=retest_payload(task_loose["id"]),
        idempotency_key="dual-loose-retest",
    )
    assert loose["retest"]["verdict"] == "passed"
    assert loose["retest"]["delivery_id"] is None

    # 口径 1：已绑定目标版本但未传 delivery_id → retest_delivery_required(422)
    case_bound, task_bound, delivery_bound = _case_with_merged_fix_task(
        service, team, "dual-bound"
    )
    service.bind_bug_target_release(
        team["tester"],
        case_bound["case_id"],
        payload=bind_payload(
            _current_version(service, team, case_bound["case_id"]),
            task_bound["id"],
            delivery_bound["delivery_id"],
        ),
        idempotency_key="dual-bound-bind",
    )
    with pytest.raises(DomainError) as required:
        service.submit_bug_retest(
            team["tester"],
            case_bound["case_id"],
            payload=retest_payload(task_bound["id"]),
            idempotency_key="dual-bound-retest",
        )
    assert required.value.code == "retest_delivery_required"
    assert required.value.status_code == 422


# ---------------------------------------------------------------------------
# Schema：pattern 小写 hex 与 extra="forbid"
# ---------------------------------------------------------------------------


def test_bug_target_release_schema_validation():
    valid = {
        "expected_version": 1,
        "fix_task_id": "TASK-1",
        "delivery_id": "GITDELIV-1",
        "version_tag": "v1.0.0",
        "verified_head_sha": HEAD,
        "target_env": "staging",
    }
    schemas.BugTargetReleaseCreate(**valid)
    schemas.BugTargetReleaseCreate(**{**valid, "release_build_id": "RELB-1"})

    for bad in ("A" * 40, "g" * 40, "2" * 39, "2" * 41):
        with pytest.raises(ValidationError):
            schemas.BugTargetReleaseCreate(**{**valid, "verified_head_sha": bad})

    with pytest.raises(ValidationError):
        schemas.BugTargetReleaseCreate(**{**valid, "fix_round": 1})
    with pytest.raises(ValidationError):
        schemas.BugTargetReleaseCreate(**{**valid, "unexpected": "x"})
    with pytest.raises(ValidationError):
        schemas.BugTargetReleaseCreate(**{**valid, "expected_version": 0})


# ---------------------------------------------------------------------------
# 跨项目 404 与 RBAC
# ---------------------------------------------------------------------------


def test_bind_cross_project_404_and_rbac(env):
    _database, service, _db_url = env
    team = setup_team(service)
    governor = team["governor"]

    other_project = service.create_project(
        governor, name="Other Project", description="", idempotency_key="other-project"
    )["project"]
    outsider = service.create_actor(
        governor, name="Outsider Tester", actor_type="tester"
    )["actor"]
    service.add_member(
        governor,
        other_project["id"],
        actor_id=outsider["id"],
        project_role="tester",
        idempotency_key="outsider-member",
    )
    outsider_ctx = _ctx(outsider)

    case, task, delivery = _case_with_merged_fix_task(service, team, "rbac")

    # 非本项目成员（仅属于 other_project）→ 跨项目 404
    with pytest.raises(DomainError) as cross:
        service.list_bug_target_releases(outsider_ctx, case["case_id"], limit=10, offset=0)
    assert cross.value.code == "not_found"
    assert cross.value.status_code == 404

    with pytest.raises(DomainError) as cross_bind:
        service.bind_bug_target_release(
            outsider_ctx,
            case["case_id"],
            payload=bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
            ),
            idempotency_key="rbac-cross-bind",
        )
    assert cross_bind.value.code == "not_found"
    assert cross_bind.value.status_code == 404

    # WORKER 无 bug.target.bind 角色 → 403 预检
    with pytest.raises(DomainError) as worker_bind:
        service.bind_bug_target_release(
            team["worker"],
            case["case_id"],
            payload=bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
            ),
            idempotency_key="rbac-worker-bind",
        )
    assert worker_bind.value.code == "forbidden"
    assert worker_bind.value.status_code == 403

    # WORKER 具备 bug.target.read → 可读（空列表）
    listing = service.list_bug_target_releases(team["worker"], case["case_id"], limit=10, offset=0)
    assert listing["items"] == []


# ---------------------------------------------------------------------------
# HTTP 路由：POST/GET /api/v1/bug-cases/{case_id}/target-release(s)
# ---------------------------------------------------------------------------


def test_http_routes_end_to_end(monkeypatch):
    from control_plane.api import create_app
    from tests.stage1.asgi_client import SyncASGIClient

    monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
    with tempfile.TemporaryDirectory(
        prefix="imperial-phase6-deliv-http-", ignore_cleanup_errors=True
    ) as directory:
        url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(url)
        try:
            service = app.state.service
            team = setup_team(service)
            case, task, delivery = _case_with_merged_fix_task(service, team, "http")
            client = SyncASGIClient(app)
            headers = {
                "Authorization": f"Bearer {team['tester_token']}",
                "Idempotency-Key": "http-bind",
            }
            body = bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
            )
            try:
                response = client.post(
                    f"/api/v1/bug-cases/{case['case_id']}/target-release",
                    json=body,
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
            assert response.json()["target_release"]["fix_round"] == 1

            listed = client.get(
                f"/api/v1/bug-cases/{case['case_id']}/target-releases",
                headers={"Authorization": f"Bearer {team['tester_token']}"},
            )
            assert listed.status_code == 200, listed.text
            assert len(listed.json()["items"]) == 1
        finally:
            app.state.database.dispose()


# ---------------------------------------------------------------------------
# 测试专用 SQL 注入：构造同 task 影子 delivery 与同轮 failed 复测（append-only
# 表只允许 INSERT，不允许 UPDATE/DELETE）
# ---------------------------------------------------------------------------


def _insert_shadow_delivery(db_url, source_delivery_id, shadow_id):
    _sql(
        db_url,
        "INSERT INTO git_deliveries (id, project_id, task_id, revision_id, revision_no, "
        "attempt_id, base_sha, head_sha, branch_name, worktree_ref, changed_files_json, "
        "diff_summary, submitted_by, delivery_sha256, idempotency_key, created_at) "
        "SELECT ?, project_id, task_id, revision_id, revision_no, attempt_id, base_sha, "
        "head_sha, 'feat/shadow-delivery', worktree_ref, changed_files_json, diff_summary, "
        "submitted_by, delivery_sha256, ?, created_at FROM git_deliveries WHERE id = ?",
        (shadow_id, f"{shadow_id}-key", source_delivery_id),
    )


def _insert_failed_retest(db_url, source_retest_id, retest_id, tester_actor_id, evidence_sha):
    _sql(
        db_url,
        "INSERT INTO bug_retest_records (id, project_id, bug_case_id, fix_task_id, "
        "retest_round, delivery_id, verified_head_sha, target_env, verdict, evidence_ref, "
        "evidence_sha256, tester_actor_id, failure_reason, idempotency_key, created_at) "
        "SELECT ?, project_id, bug_case_id, fix_task_id, retest_round, delivery_id, "
        "verified_head_sha, target_env, 'failed', 'evidence/failed-fake', ?, ?, "
        "'synthetic unresolved failure', ?, created_at FROM bug_retest_records WHERE id = ?",
        (retest_id, evidence_sha, tester_actor_id, f"{retest_id}-key", source_retest_id),
    )


# ---------------------------------------------------------------------------
# 服务层 payload 规范化：fix_round / 未知键 / 超长串 / 非 dict 一律 422 零写入
# ---------------------------------------------------------------------------


def test_bind_payload_normalization_rejects(env):
    _database, service, db_url = env
    team = setup_team(service)
    case, task, delivery = _case_with_merged_fix_task(service, team, "norm")
    version = _current_version(service, team, case["case_id"])
    base = bind_payload(version, task["id"], delivery["delivery_id"])

    with pytest.raises(DomainError) as bad_round:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload={**base, "fix_round": 1},
            idempotency_key="norm-fix-round",
        )
    assert bad_round.value.code == "validation_error"
    assert bad_round.value.status_code == 422

    with pytest.raises(DomainError) as bad_key:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload={**base, "unexpected_key": "x"},
            idempotency_key="norm-unknown-key",
        )
    assert bad_key.value.code == "validation_error"
    assert bad_key.value.status_code == 422

    with pytest.raises(DomainError) as long_tag:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=bind_payload(
                version, task["id"], delivery["delivery_id"], version_tag="v" * 201
            ),
            idempotency_key="norm-long-tag",
        )
    assert long_tag.value.code == "validation_error"
    assert long_tag.value.status_code == 422

    with pytest.raises(DomainError) as not_dict:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=["not", "a", "dict"],
            idempotency_key="norm-not-dict",
        )
    assert not_dict.value.code == "validation_error"
    assert not_dict.value.status_code == 422

    assert _count(db_url, "bug_target_releases") == 0


# ---------------------------------------------------------------------------
# 非活跃 BugCase 绑定拒绝：已 closed 的 case 绑定 → bug_case_not_active 409 零写入
# ---------------------------------------------------------------------------


def test_bind_rejects_inactive_case(env):
    _database, service, db_url = env
    team = setup_team(service)
    case, task, delivery = _case_with_merged_fix_task(service, team, "inactive")
    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
        ),
        idempotency_key="inactive-bind",
    )
    retested = service.submit_bug_retest(
        team["tester"],
        case["case_id"],
        payload=retest_payload(task["id"], delivery_id=delivery["delivery_id"]),
        idempotency_key="inactive-retest",
    )
    closed = service.close_bug_case(
        team["tester"],
        case["case_id"],
        payload={
            "expected_version": _current_version(service, team, case["case_id"]),
            "fix_task_id": task["id"],
            "retest_id": retested["retest"]["retest_id"],
            "target_env": "staging",
        },
        idempotency_key="inactive-close",
    )
    assert closed["case"]["status"] == "closed"
    closed_version = closed["case"]["version"]
    before = _count(db_url, "bug_target_releases")

    with pytest.raises(DomainError) as not_active:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=bind_payload(
                closed_version,
                task["id"],
                delivery["delivery_id"],
                target_env="preprod",
            ),
            idempotency_key="inactive-bind-closed",
        )
    assert not_active.value.code == "bug_case_not_active"
    assert not_active.value.status_code == 409
    assert _count(db_url, "bug_target_releases") == before
    assert _current_version(service, team, case["case_id"]) == closed_version


# ---------------------------------------------------------------------------
# 多环境绑定精确匹配结案 + 未绑前无 delivery_id 复测在绑定后结案 409
# ---------------------------------------------------------------------------


def test_bind_multi_env_precise_close_and_missing_delivery(env):
    _database, service, db_url = env
    team = setup_team(service)

    # 场景1：同轮先绑 preprod 再绑 staging，按 retest.target_env 精确匹配结案
    case, task, delivery = _case_with_merged_fix_task(service, team, "multienv")
    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
            target_env="preprod",
        ),
        idempotency_key="multienv-bind-preprod",
    )
    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            delivery["delivery_id"],
            target_env="staging",
        ),
        idempotency_key="multienv-bind-staging",
    )
    assert _count(db_url, "bug_target_releases") == 2
    retested = service.submit_bug_retest(
        team["tester"],
        case["case_id"],
        payload=retest_payload(
            task["id"], delivery_id=delivery["delivery_id"], target_env="staging"
        ),
        idempotency_key="multienv-retest",
    )
    closed = service.close_bug_case(
        team["tester"],
        case["case_id"],
        payload={
            "expected_version": _current_version(service, team, case["case_id"]),
            "fix_task_id": task["id"],
            "retest_id": retested["retest"]["retest_id"],
            "target_env": "staging",
        },
        idempotency_key="multienv-close",
    )
    assert closed["case"]["status"] == "closed"

    # 场景2：未绑前提交无 delivery_id 的 passed 复测，绑定后结案 → target_release_mismatch
    case2, task2, delivery2 = _case_with_merged_fix_task(service, team, "latebind")
    passed2 = service.submit_bug_retest(
        team["tester"],
        case2["case_id"],
        payload=retest_payload(task2["id"]),
        idempotency_key="latebind-retest",
    )
    assert passed2["retest"]["delivery_id"] is None
    service.bind_bug_target_release(
        team["tester"],
        case2["case_id"],
        payload=bind_payload(
            _current_version(service, team, case2["case_id"]),
            task2["id"],
            delivery2["delivery_id"],
        ),
        idempotency_key="latebind-bind",
    )
    with pytest.raises(DomainError) as mismatch:
        service.close_bug_case(
            team["tester"],
            case2["case_id"],
            payload={
                "expected_version": _current_version(service, team, case2["case_id"]),
                "fix_task_id": task2["id"],
                "retest_id": passed2["retest"]["retest_id"],
                "target_env": "staging",
            },
            idempotency_key="latebind-close",
        )
    assert mismatch.value.code == "target_release_mismatch"
    assert mismatch.value.status_code == 409


# ---------------------------------------------------------------------------
# 合法 release_build_id 正向绑定 + 幂等回放/异载 409 + 项目角色 403 无锁冲突 +
# list 只读零审计
# ---------------------------------------------------------------------------


def test_bind_release_build_idempotency_readonly_audit(env):
    _database, service, db_url = env
    team = setup_team(service)
    project_id = team["project"]["id"]
    case, task, delivery = _case_with_merged_fix_task(service, team, "relbuild")
    build = _make_build(
        service, team["agent"], project_id, "rb-build", "v2.5.0", ARTIFACT_A
    )
    payload = bind_payload(
        _current_version(service, team, case["case_id"]),
        task["id"],
        delivery["delivery_id"],
        version_tag="v2.5.0",
        release_build_id=build["build_id"],
    )
    first = service.bind_bug_target_release(
        team["tester"], case["case_id"], payload=payload, idempotency_key="rb-bind"
    )
    assert first["target_release"]["release_build_id"] == build["build_id"]
    replay = service.bind_bug_target_release(
        team["tester"], case["case_id"], payload=payload, idempotency_key="rb-bind"
    )
    assert replay["target_release"]["id"] == first["target_release"]["id"]
    assert _count(db_url, "bug_target_releases") == 1

    with pytest.raises(DomainError) as conflict:
        service.bind_bug_target_release(
            team["tester"],
            case["case_id"],
            payload=bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
                version_tag="v2.5.0",
                target_env="preprod",
            ),
            idempotency_key="rb-bind",
        )
    assert conflict.value.code == "idempotency_conflict"
    assert conflict.value.status_code == 409

    mixed = service.create_actor(
        team["governor"], name="Mixed Role Tester", actor_type="tester"
    )["actor"]
    service.add_member(
        team["governor"],
        project_id,
        actor_id=mixed["id"],
        project_role="developer",
        idempotency_key="rb-mixed-member",
    )
    with pytest.raises(DomainError) as denied:
        service.bind_bug_target_release(
            _ctx(mixed),
            case["case_id"],
            payload=bind_payload(
                _current_version(service, team, case["case_id"]),
                task["id"],
                delivery["delivery_id"],
                target_env="preprod",
            ),
            idempotency_key="rb-mixed-bind",
        )
    assert denied.value.code == "forbidden"
    assert denied.value.status_code == 403

    audit_before = _count(db_url, "audit_events")
    listing = service.list_bug_target_releases(
        team["tester"], case["case_id"], limit=10, offset=0
    )
    audit_after = _count(db_url, "audit_events")
    assert audit_after == audit_before
    assert len(listing["items"]) == 1


# ---------------------------------------------------------------------------
# 绑定口径 retest delivery 不匹配 409 + 同轮 failed 未解决结案 409 + reopen 后
# fix_round=2 重新绑定
# ---------------------------------------------------------------------------


def test_retest_bound_delivery_and_close_failed_reopen(env):
    _database, service, db_url = env
    team = setup_team(service)

    # 子项1：绑定到影子 delivery，retest 传原 delivery（同 task 同 head）→ target_release_mismatch
    case, task, delivery = _case_with_merged_fix_task(service, team, "bounddeliv")
    shadow_id = "DLV-shadow-retest"
    _insert_shadow_delivery(db_url, delivery["delivery_id"], shadow_id)
    service.bind_bug_target_release(
        team["tester"],
        case["case_id"],
        payload=bind_payload(
            _current_version(service, team, case["case_id"]),
            task["id"],
            shadow_id,
        ),
        idempotency_key="bounddeliv-bind",
    )
    with pytest.raises(DomainError) as mismatch:
        service.submit_bug_retest(
            team["tester"],
            case["case_id"],
            payload=retest_payload(task["id"], delivery_id=delivery["delivery_id"]),
            idempotency_key="bounddeliv-retest",
        )
    assert mismatch.value.code == "target_release_mismatch"
    assert mismatch.value.status_code == 409

    # 子项2：同轮存在 failed 复测 → 结案 retest_failed_unresolved 409
    case2, task2, delivery2 = _case_with_merged_fix_task(service, team, "failedround")
    service.bind_bug_target_release(
        team["tester"],
        case2["case_id"],
        payload=bind_payload(
            _current_version(service, team, case2["case_id"]),
            task2["id"],
            delivery2["delivery_id"],
        ),
        idempotency_key="failedround-bind",
    )
    passed2 = service.submit_bug_retest(
        team["tester"],
        case2["case_id"],
        payload=retest_payload(task2["id"], delivery_id=delivery2["delivery_id"]),
        idempotency_key="failedround-retest",
    )
    _insert_failed_retest(
        db_url,
        passed2["retest"]["retest_id"],
        "BUGRETEST-failedfake",
        team["governor_row"]["id"],
        EVID,
    )
    with pytest.raises(DomainError) as unresolved:
        service.close_bug_case(
            team["tester"],
            case2["case_id"],
            payload={
                "expected_version": _current_version(service, team, case2["case_id"]),
                "fix_task_id": task2["id"],
                "retest_id": passed2["retest"]["retest_id"],
                "target_env": "staging",
            },
            idempotency_key="failedround-close",
        )
    assert unresolved.value.code == "retest_failed_unresolved"
    assert unresolved.value.status_code == 409

    # 子项3：关闭 → reopen → 重新派单 fix_round=2 → 重新绑定
    case3, task3, delivery3 = _case_with_merged_fix_task(service, team, "reopen2")
    service.bind_bug_target_release(
        team["tester"],
        case3["case_id"],
        payload=bind_payload(
            _current_version(service, team, case3["case_id"]),
            task3["id"],
            delivery3["delivery_id"],
        ),
        idempotency_key="reopen2-bind1",
    )
    retest3 = service.submit_bug_retest(
        team["tester"],
        case3["case_id"],
        payload=retest_payload(task3["id"], delivery_id=delivery3["delivery_id"]),
        idempotency_key="reopen2-retest1",
    )
    service.close_bug_case(
        team["tester"],
        case3["case_id"],
        payload={
            "expected_version": _current_version(service, team, case3["case_id"]),
            "fix_task_id": task3["id"],
            "retest_id": retest3["retest"]["retest_id"],
            "target_env": "staging",
        },
        idempotency_key="reopen2-close1",
    )
    reopened = service.reopen_bug_case(
        team["tester"],
        case3["case_id"],
        payload={
            "expected_version": _current_version(service, team, case3["case_id"]),
            "reason": "regression reappeared on staging",
        },
        idempotency_key="reopen2-reopen",
    )
    assert reopened["case"]["status"] == "reopened"
    dispatched2 = service.dispatch_fix_task(
        team["agent"],
        case3["case_id"],
        payload={
            "expected_version": _current_version(service, team, case3["case_id"]),
            "target_env": "staging",
        },
        idempotency_key="reopen2-dispatch2",
    )
    assert dispatched2["case"]["fix_round"] == 2
    task4_merged, delivery4, _review4 = _drive_to_merged(
        service, team, dispatched2["fix_task"]
    )
    bound2 = service.bind_bug_target_release(
        team["tester"],
        case3["case_id"],
        payload=bind_payload(
            _current_version(service, team, case3["case_id"]),
            task4_merged["id"],
            delivery4["delivery_id"],
        ),
        idempotency_key="reopen2-bind2",
    )
    assert bound2["target_release"]["fix_round"] == 2
