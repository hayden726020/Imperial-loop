from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MARKERS = [
    'id="view-workbench"',
    'id="view-console"',
    'id="view-workers"',
    'id="worker-instances"',
    'id="task-search"',
    'id="theme-toggle"',
]


def static_checks() -> dict:
    web = ROOT / "control_plane" / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    styles = (web / "styles.css").read_text(encoding="utf-8")
    script = (web / "app.js").read_text(encoding="utf-8")
    missing = [marker for marker in MARKERS if marker not in html]
    return {
        "static_markers_ok": not missing,
        "missing": missing,
        "three_main_views": all(
            f'data-view="{name}"' in html for name in ("workbench", "console", "workers")
        ),
        "no_chat_view": 'id="view-chat"' not in html and "团队群聊" not in html,
        "dark_theme": 'html[data-theme="dark"]' in styles,
        "responsive": "@media (max-width: 900px)" in styles,
        "no_inner_html": "innerHTML" not in script,
        "filter_mapping": 'done: ["accepted"]' in script,
        "keyboard": "handleShortcut" in script and 'event.altKey' in script,
        "dynamic_actions": "TRANSITION_ACTORS" in script,
        "scoped_workers": "project_id" in script and "worker-instances" in script,
    }


def playwright_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def main() -> int:
    result = {"status": "ok", "static": static_checks()}
    if not result["static"]["static_markers_ok"]:
        result["status"] = "failed"
    if playwright_available():
        result["browser_dom"] = "available-not-executed-in-this-script"
    else:
        result["browser_dom"] = "[待验证] playwright not installed"
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())