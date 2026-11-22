from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / ".runtime" / "tmp"
CI_EVIDENCE = ROOT / ".runtime" / "w12-ci"

FAILURE_REASONS = {
    "central_exited_before_health",
    "central_health_timeout",
    "worker_exited_before_registration",
    "worker_registration_timeout",
}


def _isolated_env(extra: dict) -> dict:
    inherited = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("IMPERIAL_")
    }
    return {**inherited, **extra}


def _redact(text: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    text = re.sub(r"(?i)Bearer\s+\S+", "Bearer <redacted>", text)
    text = re.sub(r"(?i)(IMPERIAL_[A-Z0-9_]*TOKEN\s*=\s*)\S+", r"\1<redacted>", text)
    text = re.sub(r"(?i)(IMPERIAL_[A-Z0-9_]+\s*=\s*)\S+", r"\1<redacted>", text)
    text = re.sub(r"[A-Za-z]:\\[^\s\"'<>|]+", "<redacted:path>", text)
    text = re.sub(r"(?<![A-Za-z0-9])/(?:home|Users|root)/[^\s\"'<>|]+", "<redacted:path>", text)
    return text


def _bounded_log_tail(path: Path, secrets: tuple[str, ...], limit: int = 80) -> str:
    if not path.exists():
        return "<missing>"
    text = path.read_text(encoding="utf-8", errors="replace")
    tail = "\n".join(text.splitlines()[-limit:])
    return _redact(tail, *secrets)[:8192]


def _process_state(process) -> str:
    if process is None:
        return "not_started"
    code = process.poll()
    return "not_exited" if code is None else str(code)


def _failure_message(reason: str, central, daemon) -> str:
    message = (
        f"reason={reason}; central_returncode={_process_state(central)}; "
        f"worker_returncode={_process_state(daemon)}"
    )
    return message if len(message) <= 160 else message[:157] + "..."


def _fail_fixture(reason: str, run_dir: Path, central, daemon, tokens: tuple[str, ...]):
    if reason not in FAILURE_REASONS:
        raise ValueError(f"unknown fixture failure reason: {reason}")
    CI_EVIDENCE.mkdir(parents=True, exist_ok=True)
    central_exit = central.poll() if central is not None else None
    daemon_exit = daemon.poll() if daemon is not None else None
    central_tail = _bounded_log_tail(run_dir / "central.log", tokens)
    daemon_tail = _bounded_log_tail(run_dir / "daemon.log", tokens)
    try:
        run_dir_label = run_dir.relative_to(ROOT).as_posix()
    except ValueError:
        run_dir_label = "<redacted:path>"
    env_presence = {
        key: key in os.environ
        for key in ("SYSTEMROOT", "PATH", "TEMP", "TMP")
    }
    report = [
        f"reason={reason}",
        f"run_dir={run_dir_label}",
        f"central_exited={central_exit is not None}",
        f"central_returncode={central_exit}",
        f"worker_exited={daemon_exit is not None}",
        f"worker_returncode={daemon_exit}",
        f"os_env_present={env_presence}",
        "central_log_tail:",
        central_tail,
        "worker_log_tail:",
        daemon_tail,
    ]
    evidence = CI_EVIDENCE / f"dom-failure-{time.time_ns()}.log"
    evidence.write_text(_redact("\n".join(report), *tokens), encoding="utf-8")
    pytest.fail(_failure_message(reason, central, daemon))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start(args, env, log_path):
    log = open(log_path, "ab")
    process = subprocess.Popen(args, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    log.close()
    return process


def _stop(process):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


@pytest.fixture
def live_gui():
    if sync_playwright is None:
        pytest.fail("DOM acceptance blocked: Playwright is not installed")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="imperial-gui-dom-", dir=RUNTIME) as directory:
        run_dir = Path(directory)
        db_path = run_dir / "ledger.db"
        port = _free_port()
        bootstrap_token = "gui-" + str(int(time.time() * 1000))
        base_url = f"http://127.0.0.1:{port}"
        env = _isolated_env({
            "IMPERIAL_DB_URL": f"sqlite:///{db_path.as_posix()}",
            "IMPERIAL_HOST": "127.0.0.1",
            "IMPERIAL_PORT": str(port),
            "IMPERIAL_BOOTSTRAP_TOKEN": bootstrap_token,
            "IMPERIAL_WORKER_OFFLINE_SECONDS": "5",
            "IMPERIAL_LEASE_TTL_SECONDS": "600",
            "PYTHONPATH": str(ROOT),
            "IMPERIAL_LOG_LEVEL": "WARNING",
        })
        central = _start([sys.executable, "-m", "control_plane"], env, run_dir / "central.log")
        daemon = None
        try:
            deadline = time.time() + 20
            healthy = False
            with httpx.Client(base_url=base_url, timeout=5) as client:
                while time.time() < deadline:
                    if central.poll() is not None:
                        break
                    try:
                        if client.get("/health").status_code == 200:
                            healthy = True
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.2)
                if not healthy:
                    reason = (
                        "central_exited_before_health"
                        if central.poll() is not None
                        else "central_health_timeout"
                    )
                    _fail_fixture(
                        reason, run_dir, central, daemon, (bootstrap_token,)
                    )
                headers = {"Authorization": f"Bearer {bootstrap_token}"}
                service = client.post(
                    "/api/v1/actors",
                    json={"name": "dom-service", "actor_type": "worker_service"},
                    headers={**headers, "Idempotency-Key": "dom-service"},
                )
                service.raise_for_status()
                service_token = service.json()["token"]
                service_id = service.json()["actor"]["id"]
                project = client.post(
                    "/api/v1/projects",
                    json={"name": "DOM Project", "description": ""},
                    headers={**headers, "Idempotency-Key": "dom-project"},
                )
                project.raise_for_status()
                project_id = project.json()["id"]
                client.post(
                    f"/api/v1/projects/{project_id}/members",
                    json={"actor_id": service_id, "project_role": "worker_service"},
                    headers={**headers, "Idempotency-Key": "dom-member"},
                ).raise_for_status()
                worker = client.post(
                    "/api/v1/workers",
                    json={
                        "name": "dom-worker",
                        "capabilities": ["python"],
                        "resource_limits": {"memory_mb": 65536, "cpu_percent": 100, "disk_mb": 1048576, "slots": 1},
                        "owner_actor_id": service_id,
                    },
                    headers={**headers, "Idempotency-Key": "dom-worker"},
                )
                worker.raise_for_status()
                worker_id = worker.json()["id"]
            daemon_env = {
                **env,
                "IMPERIAL_API_URL": base_url,
                "IMPERIAL_WORKER_TOKEN": service_token,
                "IMPERIAL_WORKER_ID": worker_id,
                "IMPERIAL_WORKER_NAME": "dom-daemon",
                "IMPERIAL_WORKER_CAPABILITIES": "python",
                "IMPERIAL_LIMIT_MEMORY_MB": "65536",
                "IMPERIAL_LIMIT_CPU_PERCENT": "100",
                "IMPERIAL_HEARTBEAT_SECONDS": "1",
            }
            daemon = _start([sys.executable, "-m", "control_plane.worker"], daemon_env, run_dir / "daemon.log")
            deadline = time.time() + 20
            instance_id = None
            with httpx.Client(base_url=base_url, timeout=5) as client:
                while time.time() < deadline:
                    if daemon.poll() is not None:
                        break
                    rows = client.get(
                        f"/api/v1/workers/{worker_id}/instances",
                        headers={"Authorization": f"Bearer {service_token}"},
                    )
                    if rows.status_code == 200 and rows.json():
                        instance_id = rows.json()[0]["instance_id"]
                        break
                    time.sleep(0.3)
            if instance_id is None:
                reason = (
                    "worker_exited_before_registration"
                    if daemon.poll() is not None
                    else "worker_registration_timeout"
                )
                _fail_fixture(
                    reason, run_dir, central, daemon, (bootstrap_token, service_token)
                )
            yield {
                "base_url": base_url,
                "governor_token": bootstrap_token,
                "service_token": service_token,
                "project_id": project_id,
                "worker_id": worker_id,
                "instance_id": instance_id,
                "run_dir": run_dir,
                "daemon": daemon,
            }
        finally:
            _stop(daemon)
            _stop(central)


def _login(page, base_url, token):
    page.goto(base_url, wait_until="networkidle")
    page.fill("#token-input", token)
    page.click("#login-form button[type=submit]")
    identity = page.evaluate(
        """async (token) => {
            const response = await fetch('/api/v1/auth/me', {
                headers: { Authorization: `Bearer ${token}` }
            });
            if (!response.ok) return { status: response.status };
            const body = await response.json();
            return { status: response.status, name: body.name, actor_type: body.actor_type };
        }""",
        token,
    )
    assert identity.get("status") == 200, identity
    name = identity.get("name")
    actor_type = identity.get("actor_type")
    assert isinstance(name, str) and name, identity
    assert actor_type == "supreme_governor", identity
    expected_session = f"{name} · {actor_type}"
    page.wait_for_function(
        "([text]) => document.querySelector('#session-state').textContent.trim() === text",
        arg=[expected_session],
    )
    page.wait_for_function(
        "() => { const el = document.querySelector('#project-select'); "
        "return Boolean(el) && el.options.length > 0 && el.value !== ''; }"
    )
    return identity


def _wait_text(page, selector, text, timeout=15000):
    page.wait_for_function(
        "([sel, text]) => { const el = document.querySelector(sel); return el && el.textContent.includes(text); }",
        arg=[selector, text],
        timeout=timeout,
    )


@pytest.mark.parametrize("width", [1440, 390])
def test_real_dom_login_navigation_task_and_worker(live_gui, width):
    run_dir = live_gui["run_dir"]
    playwright = sync_playwright().start()
    try:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
    except Exception:
        playwright.stop()
        pytest.fail("no msedge/chromium available for Playwright in this environment")
    page = browser.new_page(viewport={"width": width, "height": 900})
    try:
        _login(page, live_gui["base_url"], live_gui["governor_token"])
        assert page.locator('.nav-tab[data-view="workbench"]').count() == 1
        assert page.locator('.nav-tab[data-view="console"]').count() == 1
        assert page.locator('.nav-tab[data-view="workers"]').count() == 1

        page.click('.nav-tab[data-view="console"]')
        page.fill("#task-title", "DOM task")
        page.fill("#task-goal", "created through real browser")
        page.click('#task-form button[type=submit]')
        _wait_text(page, "#task-list", "DOM task")
        page.wait_for_function(
            "() => document.querySelector('#detail-title').textContent.trim() === 'DOM task'"
        )
        page.wait_for_function(
            "() => document.querySelector('#patch-title').value === 'DOM task'"
        )
        page.wait_for_function(
            "() => document.querySelector('#detail-revision').textContent.trim() === '1'"
        )
        page.wait_for_function(
            "() => document.querySelector('#detail-version').textContent.trim() === '1'"
        )
        task_card = page.locator("#task-list .task-card").filter(has_text="DOM task")
        assert task_card.count() == 1
        page.fill("#patch-title", "__select_pending__")
        task_card.click()
        page.wait_for_function(
            "() => document.querySelector('#patch-title').value === 'DOM task'"
        )
        page.wait_for_function(
            "() => document.querySelector('#detail-revision').textContent.trim() === '1'"
        )
        assert page.input_value("#patch-goal") == "created through real browser"

        page.fill("#patch-title", "DOM task v2")
        assert page.input_value("#patch-title") == "DOM task v2"
        with page.expect_response(
            lambda response: response.request.method == "PATCH"
            and "/api/v1/tasks/" in response.url
        ) as patch_info:
            page.click('#patch-form button[type=submit]')
        patch_response = patch_info.value
        assert patch_response.status == 200, patch_response.status
        patch_body = json.loads(patch_response.request.post_data or "{}")
        assert patch_body.get("title") == "DOM task v2", patch_body.get("title")
        _wait_text(page, "#detail-title", "DOM task v2")
        page.click('.tab[data-tab="revisions"]')
        _wait_text(page, "#tab-revisions", "Revision 2")

        with httpx.Client(base_url=live_gui["base_url"], timeout=10) as client:
            tasks = client.get(
                "/api/v1/tasks",
                params={"project_id": live_gui["project_id"]},
                headers={"Authorization": f"Bearer {live_gui['governor_token']}"},
            )
            tasks.raise_for_status()
            task = next(item for item in tasks.json() if item["title"] == "DOM task v2")
            pre_reject = client.patch(
                f"/api/v1/tasks/{task['id']}",
                json={
                    "expected_revision_no": task["current_revision_no"],
                    "goal": "pre-reject goal",
                },
                headers={
                    "Authorization": f"Bearer {live_gui['governor_token']}",
                    "Idempotency-Key": "dom-pre-reject",
                },
            )
            pre_reject.raise_for_status()

        page.fill("#patch-title", "DOM task rejected")
        page.click('#patch-form button[type=submit]')
        page.wait_for_selector("#error-banner:not(.hidden)")
        banner = page.locator("#error-banner")
        assert banner.is_visible()
        assert "[revision_conflict]" in banner.text_content()
        assert page.locator("#detail-title").text_content().strip() == "DOM task v2"

        with httpx.Client(base_url=live_gui["base_url"], timeout=10) as client:
            stored = client.get(
                f"/api/v1/tasks/{task['id']}",
                headers={"Authorization": f"Bearer {live_gui['governor_token']}"},
            )
            stored.raise_for_status()
            stored_task = stored.json()
            assert stored_task["title"] == "DOM task v2"
            assert stored_task["current_revision_no"] == task["current_revision_no"] + 1
            revisions = client.get(
                f"/api/v1/tasks/{task['id']}/revisions",
                headers={"Authorization": f"Bearer {live_gui['governor_token']}"},
            )
            revisions.raise_for_status()
            assert all(
                revision["title"] != "DOM task rejected" for revision in revisions.json()
            )

        page.select_option("#quick-filter", "pending_start")
        _wait_text(page, "#task-list", "DOM task v2")
        page.select_option("#quick-filter", "done")
        page.wait_for_selector("#task-empty:not(.hidden)")

        page.screenshot(path=str(run_dir / "desktop.png"), full_page=True)
        page.wait_for_timeout(300)
        overflow = page.evaluate(
            """() => {
                const root = document.documentElement;
                const overflow = root.scrollWidth - root.clientWidth;
                if (overflow <= 1) return { overflow, culprits: [] };
                const viewport = root.clientWidth;
                const culprits = [];
                for (const el of document.querySelectorAll('body *')) {
                    const rect = el.getBoundingClientRect();
                    if (rect.right <= viewport + 1) continue;
                    const style = getComputedStyle(el);
                    if (style.position === 'fixed' || style.visibility === 'hidden') continue;
                    culprits.push({
                        tag: el.tagName.toLowerCase(),
                        id: el.id || null,
                        classes: Array.from(el.classList).slice(0, 3),
                        right: Math.round(rect.right),
                        width: Math.round(rect.width),
                        overflowRight: Math.round(rect.right - viewport)
                    });
                }
                culprits.sort((a, b) => b.overflowRight - a.overflowRight);
                return { overflow, culprits: culprits.slice(0, 8) };
            }"""
        )
        assert overflow["overflow"] <= 1, overflow
        page.screenshot(path=str(run_dir / "mobile.png"), full_page=True)
        assert (run_dir / "desktop.png").exists()
        assert (run_dir / "mobile.png").exists()

        with httpx.Client(base_url=live_gui["base_url"], timeout=10) as client:
            tasks = client.get(
                "/api/v1/tasks",
                params={"project_id": live_gui["project_id"]},
                headers={"Authorization": f"Bearer {live_gui['governor_token']}"},
            )
            tasks.raise_for_status()
            task = next(item for item in tasks.json() if item["title"] == "DOM task v2")
            ready = client.post(
                f"/api/v1/tasks/{task['id']}/transitions",
                json={
                    "transition": "ready",
                    "expected_lifecycle_status": "draft",
                    "expected_version": task["version"],
                },
                headers={
                    "Authorization": f"Bearer {live_gui['governor_token']}",
                    "Idempotency-Key": "dom-ready",
                },
            )
            ready.raise_for_status()
            lease = client.post(
                f"/api/v1/tasks/{task['id']}/leases",
                json={
                    "worker_id": live_gui["worker_id"],
                    "worker_instance_id": live_gui["instance_id"],
                    "revision_id": task["current_revision_id"],
                    "ttl_seconds": 600,
                },
                headers={
                    "Authorization": f"Bearer {live_gui['service_token']}",
                    "Idempotency-Key": "dom-lease",
                },
            )
            lease.raise_for_status()

        page.click('.nav-tab[data-view="workers"]')
        page.wait_for_selector("#worker-select", state="visible")
        page.wait_for_function(
            "([workerId]) => { const el = document.querySelector('#worker-select'); "
            "return Boolean(el) && el.value === workerId && "
            "Array.from(el.options).some((option) => option.value === workerId); }",
            arg=[live_gui["worker_id"]],
        )
        _wait_text(page, "#worker-instances", live_gui["instance_id"])
        page.get_by_role("button", name="暂停").first.click()
        _wait_text(page, "#worker-instances", "paused")
        page.get_by_role("button", name="恢复").first.click()
        _wait_text(page, "#worker-instances", "online")
        live_gui["daemon"].kill()
        live_gui["daemon"].wait(timeout=10)
        page.wait_for_timeout(6000)
        page.click("#refresh-workers")
        _wait_text(page, "#worker-instances", "offline")

        with httpx.Client(base_url=live_gui["base_url"], timeout=10) as client:
            probe = client.post(
                "/api/v1/tasks",
                json={
                    "project_id": live_gui["project_id"],
                    "title": "DOM offline probe",
                    "goal": "must not execute without an online worker",
                },
                headers={
                    "Authorization": f"Bearer {live_gui['governor_token']}",
                    "Idempotency-Key": "dom-offline-probe-create",
                },
            )
            probe.raise_for_status()
            probe_task = probe.json()["task"]
            probe_ready = client.post(
                f"/api/v1/tasks/{probe_task['id']}/transitions",
                json={
                    "transition": "ready",
                    "expected_lifecycle_status": "draft",
                    "expected_version": probe_task["version"],
                },
                headers={
                    "Authorization": f"Bearer {live_gui['governor_token']}",
                    "Idempotency-Key": "dom-offline-probe-ready",
                },
            )
            probe_ready.raise_for_status()
            ready_task = probe_ready.json()["task"]
            offline_lease = client.post(
                f"/api/v1/tasks/{probe_task['id']}/leases",
                json={
                    "worker_id": live_gui["worker_id"],
                    "worker_instance_id": live_gui["instance_id"],
                    "revision_id": ready_task["current_revision_id"],
                    "ttl_seconds": 600,
                },
                headers={
                    "Authorization": f"Bearer {live_gui['service_token']}",
                    "Idempotency-Key": "dom-offline-probe-lease",
                },
            )
            assert offline_lease.status_code == 409, offline_lease.text
            assert offline_lease.json()["error"]["code"] == "worker_offline", offline_lease.text
            offline_execute = client.post(
                f"/api/v1/tasks/{probe_task['id']}/transitions",
                json={
                    "transition": "start_execution",
                    "expected_lifecycle_status": "ready",
                    "expected_version": ready_task["version"],
                },
                headers={
                    "Authorization": f"Bearer {live_gui['governor_token']}",
                    "Idempotency-Key": "dom-offline-probe-execute",
                },
            )
            assert offline_execute.status_code == 409, offline_execute.text
            assert offline_execute.json()["error"]["code"] == "lease_required", offline_execute.text
            probe_stored = client.get(
                f"/api/v1/tasks/{probe_task['id']}",
                headers={"Authorization": f"Bearer {live_gui['governor_token']}"},
            )
            probe_stored.raise_for_status()
            probe_stored_task = probe_stored.json()
            assert probe_stored_task["lifecycle_status"] == "ready"
            assert probe_stored_task["execution_status"] == "pending"
            assert probe_stored_task["version"] == ready_task["version"]
            assert probe_stored_task["current_revision_no"] == 1
    finally:
        page.close()
        browser.close()
        playwright.stop()
