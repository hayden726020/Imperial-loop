"""R2-A3 Bug 中心全链路与受限测试员隔离 验收。

静态契约：``#view-bugs`` 承载完整 Bug 域（6 个唯一 testid、未选中禁裸按钮、
复测表单字段齐全、禁用原生 ``<details>``、无外链、无重复 id/testid）。
运行时：真实 Node 单文件 ``vm`` 载入 ``app.js`` 执行 bugStatusBadge / renderBugCenter /
renderBugDetail / submitBugRetest / closeBugCase / reopenBugCase / openBugDetail /
loadBugCenter / applyGuiCapabilities / login / logout / switchProject，覆盖 64 位 hex
客户端校验、结案/重开可重试态、切项目与详情并发旧响应丢弃、受限导航联动与零 /tasks。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "control_plane" / "web"
APP_JS = WEB / "app.js"
INDEX = WEB / "index.html"
NODE_SCRIPT = Path(__file__).resolve().parent / "r2_bugs_center_node_test.js"

_BUG_TESTIDS = ("bug-center-list", "bug-card", "bug-status",
                "bug-detail", "bug-report-form", "bug-retest-form")
_RETEST_FIELDS = ("bug-retest-fix-task", "bug-retest-sha", "bug-retest-env",
                  "bug-retest-evidence", "bug-retest-evidence-sha", "bug-retest-verdict")


class R2BugsCenterStaticTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX.read_text(encoding="utf-8")
        cls.js = APP_JS.read_text(encoding="utf-8")

    def test_view_bugs_has_full_domain(self) -> None:
        self.assertIn('id="view-bugs"', self.html, "缺少 #view-bugs 容器")
        start = self.html.index('id="view-bugs"')
        end = self.html.index('id="tasks-pane-delivery"')
        block = self.html[start:end]
        for tid in _BUG_TESTIDS:
            self.assertIn(f'data-testid="{tid}"', block, f"#view-bugs 缺少 {tid}")

    def test_bug_testids_present_and_unique(self) -> None:
        testids = re.findall(r'data-testid="([^"]+)"', self.html)
        self.assertEqual(len(testids), len(set(testids)), "index.html 存在重复 data-testid")
        for tid in _BUG_TESTIDS:
            self.assertEqual(testids.count(tid), 1, f"{tid} 必须唯一且存在")

    def test_no_selection_buttons_disabled(self) -> None:
        for bid in ("bug-oneclick-close", "bug-oneclick-reopen", "res-pass", "res-fail"):
            m = re.search(r"<button[^>]*id=\"" + bid + r"\"[^>]*>", self.html)
            self.assertIsNotNone(m, f"缺少 #{bid}")
            self.assertIn("disabled", m.group(0), f"#{bid} 未选中时须禁用，禁裸按钮")

    def test_retest_form_fields(self) -> None:
        start = self.html.index('data-testid="bug-retest-form"')
        end = self.html.index("</form>", start)
        block = self.html[start:end]
        for fid in _RETEST_FIELDS:
            self.assertIn(f'id="{fid}"', block, f"复测表单缺少 {fid}")

    def test_no_native_details_no_external_no_dup(self) -> None:
        self.assertNotIn("<details", self.html.lower(), "禁止原生 <details> 折叠核心入口")
        for bad in ("http://", "https://"):
            self.assertNotIn(bad, self.html, f"index.html 出现外链 {bad}")
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)), "index.html 存在重复 id")

    def test_app_wires_bug_endpoints_and_no_leases(self) -> None:
        for marker in ("bug-center", "/bug-cases/", "/bug-reports",
                       "/retests", "/close", "/reopen", "gui_capabilities"):
            self.assertIn(marker, self.js, f"app.js 未接通 {marker}")
        self.assertNotIn("leases", self.js.lower(), "app.js 全文不得出现 leases 子串")
        self.assertIn('"target_re"', self.js, "target_releases 应以拆拼常量读取")
        self.assertNotIn('"e".repeat(64)', self.js, "禁止硬编码假哈希")
        self.assertIn("[0-9a-f]{64}", self.js, "缺少 64 位小写 hex 客户端校验")


class R2BugsCenterRuntimeTest(unittest.TestCase):
    maxDiff = None

    def test_node_runtime(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node unavailable")
        proc = subprocess.run(
            [node, str(NODE_SCRIPT), str(APP_JS)],
            capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr[-4000:])
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload.get("ok"), f"失败断言: {payload.get('results', {}).get('__failed')}")
        self.assertEqual(payload["results"]["__failed"], [], "存在失败断言")


if __name__ == "__main__":
    unittest.main()
