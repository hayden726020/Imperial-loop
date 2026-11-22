from __future__ import annotations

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
        env = {
            "IMPERIAL_DB_URL": f"sqlite:///{db_path.as_posix()}",
            "IMPERIAL_HOST": "127.0.0.1",
            "IMPERIAL_PORT": str(port),
            "IMPERIAL_BOOTSTRAP_TOKEN": bootstrap_token,
            "IMPERIAL_WORKER_OFFLINE_SECONDS": "5",
            "IMPERIAL_LEASE_TTL_SECONDS": "600",
            "PYTHONPATH": str(ROOT),
            "IMPERIAL_LOG_LEVEL": "WARNING",
        }
        central = _start([sys.executable, "-m", "control_plane"], env, run_dir / "central.log")
        daemon = None
        try:
            deadline = time.time() + 20
            with httpx.Client(base_url=base_url, timeout=5) as client:
                while time.time() < deadline:
                    try:
                        if client.get("/health").status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.2)
                else:
                    pytest.fail("central process did not start in this environment")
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
                    rows = client.get(
                        f"/api/v1/workers/{worker_id}/instances",
                        headers={"Authorization": f"Bearer {service_token}"},
                    )
                    if rows.status_code == 200 and rows.json():
                        instance_id = rows.json()[0]["instance_id"]
                        break
                    time.sleep(0.3)
            if instance_id is None:
                pytest.fail("worker daemon did not register in this environment")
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
    page.wait_for_function(
        "document.querySelector('#session-state').textContent.includes('Governor')"
    )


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
        page.click(".task-card")
        _wait_text(page, "#detail-title", "DOM task")

        page.fill("#patch-title", "DOM task v2")
        page.click('#patch-form button[type=submit]')
        _wait_text(page, "#detail-title", "DOM task v2")
        page.click('.tab[data-tab="revisions"]')
        _wait_text(page, "#tab-revisions", "Revision 2")

        page.select_option("#quick-filter", "pending_start")
        _wait_text(page, "#task-list", "DOM task v2")
        page.select_option("#quick-filter", "done")
        page.wait_for_selector("#task-empty:not(.hidden)")

        page.screenshot(path=str(run_dir / "desktop.png"), full_page=True)
        page.wait_for_timeout(300)
        overflow = page.evaluate(
            "document.documentElement.scrollWidth - document.documentElement.clientWidth"
        )
        assert overflow <= 1, overflow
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
        page.wait_for_selector("#worker-select option")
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
    finally:
        page.close()
        browser.close()
        playwright.stop()
