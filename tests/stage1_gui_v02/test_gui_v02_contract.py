from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "control_plane" / "web"


class IdCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: list[str] = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id" and value:
                self.ids.append(value)


def test_gui_v02_static_contract():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    assert "V0.2" in html
    for marker in [
        'id="view-workbench"',
        'id="view-console"',
        'id="view-workers"',
        'id="worker-instances"',
        'id="quick-filter"',
        'id="lifecycle-filter"',
        'id="task-search"',
        'id="theme-toggle"',
    ]:
        assert marker in html, marker
    assert 'data-view="workbench"' in html
    assert 'data-view="console"' in html
    assert 'data-view="workers"' in html
    assert 'data-view="chat"' not in html
    assert "团队群聊" not in html
    assert 'id="worker-panel"' not in html
    assert 'id="chat-feed"' not in html
    assert 'id="worker-create-advanced" class="advanced hidden"' in html
    assert '<details class="advanced">' in html
    assert 'id="task-form"' in html
    task_form = html.split('id="task-form"', 1)[1].split("</form>", 1)[0]
    assert "task-title" in task_form and "task-goal" in task_form
    assert "task-priority" in task_form and "task-acceptance" in task_form
    assert "advanced" in task_form

    collector = IdCollector()
    collector.feed(html)
    duplicates = {item for item in collector.ids if collector.ids.count(item) > 1}
    assert duplicates == set()

    for token in ["--gold: #C4A052", "--graphite: #202428", "--porcelain: #F7F7F5", "8px"]:
        assert token in styles, token
    assert 'html[data-theme="dark"]' in styles
    assert "@media (max-width: 900px)" in styles
    assert "prefers-reduced-motion" in styles

    assert "fetch(" in script
    assert "innerHTML" not in script
    assert "handleShortcut" in script
    assert "event.altKey" in script
    assert 'event.key === "/"' in script
    assert "localStorage" in script
    assert 'done: ["accepted"]' in script
    assert "mock" not in script.lower()
    assert "worker-instances" in script
    assert "TRANSITION_ACTORS" in script
    assert 'start_execution: ["worker_service"]' in script
    assert 'execution_succeeded: ["worker_service"]' in script
    assert 'execution_failed: ["worker_service"]' in script
    assert "project_id" in script
    assert "loadChat" not in script
    assert "chat-feed" not in script
    assert "leases" not in script