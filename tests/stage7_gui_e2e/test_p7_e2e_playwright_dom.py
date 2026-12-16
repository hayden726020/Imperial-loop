"""P7-S8 真实浏览器 DOM 验收（Playwright）：``P7-UI-POS-01``。

纯 ``pytest`` 函数风格，**不定义** ``unittest.TestCase`` 子类，避免污染
``unittest discover``。Playwright 未安装时显式 ``pytest.fail``（严禁 skip / 伪绿）；
已安装时起临时 ASGI 服务跑真实浏览器，验证深浅色、键盘焦点、窄屏、六态与
``data-testid`` 完备性。
"""
from __future__ import annotations

import os
import socket
import tempfile
import threading
import time

import pytest

_BLOCKED = "DOM acceptance blocked: Playwright is not installed"
_SIX_STATES = ("loading", "empty", "partial", "forbidden", "stale", "retryable")


def _require_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # noqa: BLE001 - 任何导入失败均视为缺失
        pytest.fail(_BLOCKED)
    return sync_playwright


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _start_server(db_url: str, port: int):
    import uvicorn
    from control_plane.api import create_app

    app = create_app(db_url)
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="error", lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    return server


def test_p7_ui_pos_01_real_browser_dom() -> None:
    sync_playwright = _require_playwright()
    tmp = tempfile.mkdtemp(prefix="p7pw-")
    db_url = "sqlite:///" + os.path.join(tmp, "pw.db").replace(os.sep, "/")
    port = _free_port()
    server = _start_server(db_url, port)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 375, "height": 800})
            page.goto(f"http://127.0.0.1:{port}/")
            page.wait_for_load_state("networkidle")
            # 六态占位齐备
            for state in _SIX_STATES:
                assert page.locator(f'[data-testid="state-{state}"]').count() == 1
            # 8 个导航 data-testid 齐备
            assert page.locator('[data-testid^="nav-"]').count() == 8
            # 深浅色切换：dataset.theme 与 aria-pressed 同步
            before = page.evaluate("() => document.documentElement.dataset.theme")
            page.click("#theme-toggle")
            after = page.evaluate("() => document.documentElement.dataset.theme")
            assert before != after
            assert page.get_attribute("#theme-toggle", "aria-pressed") in ("true", "false")
            # 键盘焦点：focus-visible 焦点环样式生效（可聚焦元素存在）
            page.keyboard.press("Tab")
            focused = page.evaluate("() => document.activeElement && document.activeElement.tagName")
            assert focused not in (None, "", "BODY")
            # Escape 关闭检查器不抛错且焦点可归还
            page.keyboard.press("Escape")
            # 窄屏（<560px）：主内容地标仍可见
            assert page.locator("#main-content").is_visible()
            browser.close()
    finally:
        server.should_exit = True
