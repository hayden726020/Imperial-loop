import threading
from pathlib import Path

from tests.stage1 import test_ledger as h
from tests.stage3_worker_pool_queue import helpers as s3

ROOT = Path(__file__).resolve().parents[2]


def test_mig01_eight_migrations_and_schema_version(client):
    health = client.get("/health").json()
    stems = sorted(path.stem for path in (ROOT / "migrations").glob("*.sql"))
    assert stems == [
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


def test_queue01_pool_view_visibility_and_capacity(client, db_url):
    team = s3.team(client)
    view = client.get(
        f"/api/v1/projects/{team['project']['id']}/worker-pool",
        headers=h.auth(team["tester_token"]),
    )
    assert view.status_code == 200
    assert view.json()["items"] == []

    daemon = s3.make_daemon(client, team, "v1")
    task = s3.ready_task(client, team, "v1")
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"], claim
    view = client.get(
        f"/api/v1/projects/{team['project']['id']}/worker-pool",
        headers=h.auth(team["tester_token"]),
    ).json()
    assert len(view["items"]) == 1
    item = view["items"][0]
    assert item["worker_id"] == daemon.worker_id
    assert item["active_leases"] == 1
    assert item["slots_remaining"] == 0
    assert item["eligible"] is False
    assert item["unavailable_reason"] == "slot_exhausted"
    assert item["instances"][0]["instance_id"] == daemon.instance_id


def test_queue02_offline_enqueue_and_cold_worker_claim(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "q2")
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM worker_instances",
    ) == 0

    queued = s3.enqueue(client, team, task, "q2")
    assert queued.status_code == 200, queued.text
    entry = queued.json()["entry"]
    assert entry["status"] == "queued"
    assert entry["priority"] == task["priority"]

    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    assert refreshed["lifecycle_status"] == "ready"
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE task_id=?",
        (task["id"],),
    ) == 0

    daemon = s3.make_daemon(client, team, "q2")
    polled = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert polled["ok"], polled
    assert polled["lease"]["fencing_token"] == 1
    assert polled["entry"]["entry_id"] == entry["entry_id"]
    assert s3.sql_one(
        db_url, "SELECT status FROM worker_pool_queue WHERE id=?", (entry["entry_id"],)
    ) == "claimed"


def test_queue03_priority_and_fifo(client, db_url):
    team = s3.team(client)
    low = s3.make_queueable(client, team, "q3-low")
    high = s3.make_queueable(client, team, "q3-high")
    assert s3.enqueue(client, team, low, "q3-low", priority="P2").status_code == 200
    assert s3.enqueue(client, team, high, "q3-high", priority="P0").status_code == 200

    daemon = s3.make_daemon(client, team, "q3")
    first = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert first["ok"], first
    assert first["lease"]["task_id"] == high["id"]


def test_queue04_reclaim_requeues_and_handoff(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "q4")
    queued = s3.enqueue(client, team, task, "q4")
    assert queued.status_code == 200
    original_entry = queued.json()["entry"]

    daemon_a = s3.make_daemon(client, team, "q4a")
    first = daemon_a.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert first["ok"], first
    current = s3.get_task(client, team["developer_token"], task["id"])
    running = s3.transition(
        client, team, current, "start_execution", "ready", "q4", actor="worker_token"
    )
    assert running["lifecycle_status"] == "running"

    s3.make_stale(db_url, daemon_a.instance_id)
    s3.service_of(client).sweep_state()
    requeued = client.get(
        f"/api/v1/projects/{team['project']['id']}/worker-queue",
        headers=h.auth(team["tester_token"]),
    ).json()["items"]
    assert len(requeued) == 1
    assert requeued[0]["requeue_count"] == 1
    assert requeued[0]["last_requeue_reason"] == "worker_offline"
    assert requeued[0]["enqueued_at"] == original_entry["enqueued_at"]

    daemon_b = s3.make_daemon(client, team, "q4b")
    second = daemon_b.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert second["ok"], second
    assert second["lease"]["fencing_token"] == 2
    assert daemon_b.execute(lambda abort: None)["ok"]
    assert daemon_b.finish_success({})["ok"]
    handoffs = daemon_b.client.list_lease_handoffs(task["id"])["items"]
    assert len(handoffs) == 1
    assert handoffs[0]["from_fencing_token"] == 1
    assert handoffs[0]["to_fencing_token"] == 2


def test_queue04_ready_claim_reclaim_requeues_without_execution(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "q4-ready")
    queued = s3.enqueue(client, team, task, "q4-ready")
    assert queued.status_code == 200
    original_entry = queued.json()["entry"]

    daemon_a = s3.make_daemon(client, team, "q4-ready-a")
    first = daemon_a.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert first["ok"], first
    current = s3.get_task(client, team["developer_token"], task["id"])
    assert current["lifecycle_status"] == "ready"

    s3.make_stale(db_url, daemon_a.instance_id)
    s3.service_of(client).sweep_state()
    requeued = client.get(
        f"/api/v1/projects/{team['project']['id']}/worker-queue",
        headers=h.auth(team["tester_token"]),
    ).json()["items"]
    assert len(requeued) == 1
    assert requeued[0]["requeue_count"] == 1
    assert requeued[0]["last_requeue_reason"] == "worker_offline"
    assert requeued[0]["enqueued_at"] == original_entry["enqueued_at"]

    daemon_b = s3.make_daemon(client, team, "q4-ready-b")
    second = daemon_b.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert second["ok"], second
    assert second["lease"]["fencing_token"] == 2


def test_queue05_two_daemons_concurrent_claim(client, db_url):
    team = s3.team(client)
    first_task = s3.make_queueable(client, team, "q5-a")
    second_task = s3.make_queueable(client, team, "q5-b")
    assert s3.enqueue(client, team, first_task, "q5-a").status_code == 200
    assert s3.enqueue(client, team, second_task, "q5-b").status_code == 200
    daemon_a = s3.make_daemon(client, team, "q5a")
    daemon_b = s3.make_daemon(client, team, "q5b")
    results = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def run(daemon):
        barrier.wait()
        outcome = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
        with lock:
            results.append(outcome)

    threads = [
        threading.Thread(target=run, args=(daemon_a,)),
        threading.Thread(target=run, args=(daemon_b,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert sum(1 for item in results if item.get("ok")) == 2, results
    task_ids = {item["lease"]["task_id"] for item in results}
    assert len(task_ids) == 2
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE status='active'",
    ) == 2


def test_queue06_block_cancels_entry_and_not_dispatched(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "q6")
    queued = s3.enqueue(client, team, task, "q6")
    assert queued.status_code == 200
    entry_id = queued.json()["entry"]["entry_id"]

    blocked = s3.transition(client, team, task, "block", "ready", "q6")
    assert blocked["lifecycle_status"] == "blocked"
    assert s3.sql_one(
        db_url, "SELECT status FROM worker_pool_queue WHERE id=?", (entry_id,)
    ) == "cancelled"
    assert s3.sql_one(
        db_url, "SELECT cancel_reason FROM worker_pool_queue WHERE id=?", (entry_id,)
    ) == "task_transition:block"

    daemon = s3.make_daemon(client, team, "q6")
    empty = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert empty["ok"] is False and empty["code"] == "empty"


def test_queue07_duplicate_and_idempotency(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "q7")
    first = s3.enqueue(client, team, task, "q7")
    assert first.status_code == 200
    replay = s3.enqueue(client, team, task, "q7")
    assert replay.status_code == 200
    assert replay.json()["entry"]["entry_id"] == first.json()["entry"]["entry_id"]

    conflict = s3.enqueue(client, team, task, "q7", priority="P0")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    duplicate = s3.post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/worker-queue",
        {"expected_revision_no": task["current_revision_no"]},
        "q7-other",
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_queue_entry"


def test_neg_q1_cross_project_and_roles(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "nq1")
    outsider_token, _ = h.create_actor(client, team["governor_token"], "Outsider", "tester")
    denied_view = client.get(
        f"/api/v1/projects/{team['project']['id']}/worker-pool",
        headers=h.auth(outsider_token),
    )
    assert denied_view.status_code == 403
    denied_enqueue = s3.enqueue(client, {"developer_token": outsider_token}, task, "nq1")
    assert denied_enqueue.status_code == 403

    worker_no_key = s3.post(
        client,
        team["worker_token"],
        f"/api/v1/tasks/{task['id']}/worker-queue",
        {"expected_revision_no": task["current_revision_no"]},
    )
    assert worker_no_key.status_code == 403
    assert worker_no_key.json()["error"]["code"] == "forbidden"


def test_neg_q2_developer_claim_forbidden(client):
    team = s3.team(client)
    daemon = s3.make_daemon(client, team, "nq2")
    denied = s3.claim_next(
        client, team["developer_token"], daemon.instance_id, team["project"]["id"], "nq2"
    )
    assert denied.status_code == 403


def test_neg_q3_not_ready_and_priority(client):
    team = s3.team(client)
    task = s3.ready_task(client, team, "nq3")
    not_ready = s3.enqueue(client, team, task, "nq3")
    assert not_ready.status_code == 409
    assert not_ready.json()["error"]["code"] == "dispatch_not_ready"

    queueable = s3.make_queueable(client, team, "nq3b")
    bad_priority = s3.enqueue(client, team, queueable, "nq3b", priority="P9")
    assert bad_priority.status_code == 422
    assert bad_priority.json()["error"]["code"] == "invalid_queue_priority"


def test_neg_q5_paused_worker_claim_rejected(client):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "nq5")
    assert s3.enqueue(client, team, task, "nq5").status_code == 200
    daemon = s3.make_daemon(client, team, "nq5")
    daemon.client.pause(daemon.instance_id, idempotency_key="nq5-pause")
    outcome = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert outcome["ok"] is False
    assert outcome["code"] == "worker_paused"
    assert daemon.abort_event.is_set() is False


def test_neg_q6_empty_queue(client):
    team = s3.team(client)
    daemon = s3.make_daemon(client, team, "nq6")
    outcome = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert outcome["ok"] is False
    assert outcome["code"] == "empty"
    assert daemon.abort_event.is_set() is False


def test_daemon_poll_once_sets_active_lease_and_aborts_on_loss(client, db_url):
    team = s3.team(client)
    task = s3.make_queueable(client, team, "poll")
    assert s3.enqueue(client, team, task, "poll").status_code == 200
    daemon = s3.make_daemon(client, team, "poll")
    outcome = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert outcome["ok"]
    assert daemon.active_lease is not None
    assert daemon.active_lease["lease_id"] == outcome["lease"]["lease_id"]
    assert daemon.execute(lambda abort: None)["ok"]
    assert daemon.finish_success({})["ok"]
    assert daemon.active_lease is None


def test_reg_existing_acquire_contract_still_works(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "reg")
    daemon = s3.make_daemon(client, team, "reg")
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"]
    assert claim["lease"]["fencing_token"] == 1
    assert claim["attempt"]["fencing_token"] == 1
    assert daemon.execute(lambda abort: None)["ok"]
    assert daemon.finish_success({})["ok"]
    health = client.get("/health").json()
    assert health["migrations"] == 23