"""R2-B1 工程交付 / 算力与配额 / Agent 与知识 全链路与控制台详情抽屉 验收。

静态契约：``#view-outcomes`` / ``#view-workers`` / ``#view-agent-knowledge`` 归位到 4+1 对应
Pane，唯一 testid、单 aria-live + 错误 role=alert、无原生 details/外链/重复 id；``console.js``
以 UMD 模块按序引入；``app.js`` 接通 5 条只读端点与节点写操作、无 ``leases`` 明文、拆拼常量。

运行时：真实 Node 单文件 ``vm`` 载入 ``app.js``，验证控制台详情抽屉严格取自真实后端数据、
Token 三态分列不记 0、账号池零凭据回显、节点/队列/知识/Skill/Agent 真实字段渲染无泄漏，
三抽屉互斥，Escape / 切项目 / 登出自动关闭并归还焦点，受限直访被拒。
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
STYLES = WEB / "styles.css"
CONSOLE_JS = WEB / "console.js"
NODE_SCRIPT = Path(__file__).resolve().parent / "r2_console_outcomes_node_test.js"


class R2ConsoleStaticTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX.read_text(encoding="utf-8")
        cls.js = APP_JS.read_text(encoding="utf-8")
        cls.css = STYLES.read_text(encoding="utf-8")
        cls.console = CONSOLE_JS.read_text(encoding="utf-8")

    def test_console_module_umd_and_wired_in_order(self) -> None:
        self.assertTrue(self.console.strip(), "console.js 不得为空")
        self.assertIn("(function", self.console, "console.js 须为 UMD/IIFE 模块")
        self.assertIn("bindConsoleCenter", self.console)
        self.assertIn("activateConsoleTab", self.console)
        self.assertIn('src="/assets/console.js"', self.html, "index.html 未按序引入 console.js")
        self.assertLess(self.html.index('src="/assets/console.js"'),
                        self.html.index('src="/assets/app.js"'),
                        "console.js 必须在 app.js 之前加载")

    def test_health_and_human_card_ids_present(self) -> None:
        # 注意 data-testid="..." 尾部含 id="..." 子串，须用带前导空白的属性边界精确匹配。
        for cid in ("resources-health-cards", "agent-human-cards"):
            self.assertEqual(len(re.findall(r'\sid="%s"' % re.escape(cid), self.html)), 1,
                             f"{cid} 必须有唯一 id 属性供 $() 取到，且不得缺 id")

    def test_three_views_wrapped(self) -> None:
        for view_id in ("view-outcomes", "view-workers", "view-agent-knowledge"):
            self.assertEqual(self.html.count(f'id="{view_id}"'), 1, f"缺少唯一 #{view_id}")
        self.assertIn("console-drawer", self.html)
        self.assertIn('id="cd-body"', self.html)
        self.assertIn('id="cd-title"', self.html)

    def test_view_testids_present(self) -> None:
        for tid in ("outcome-card", "delivery-summary", "machine-status-badge",
                    "release-history", "recovery-chain",
                    "resources-nodes", "resources-queue", "resources-accounts",
                    "resources-token-board",
                    "agent-registry-list", "agent-detail", "knowledge-list",
                    "skill-board", "skill-status"):
            self.assertEqual(self.html.count(f'data-testid="{tid}"'), 1,
                             f"data-testid={tid} 必须唯一且存在")

    def test_no_details_no_external_no_dup(self) -> None:
        self.assertNotIn("<details", self.html.lower(), "禁止原生 <details> 折叠核心入口")
        for bad in ("http://", "https://"):
            self.assertNotIn(bad, self.html, f"index.html 出现外链 {bad}")
            self.assertNotIn(bad, self.css, f"styles.css 出现外链 {bad}")
            self.assertNotIn(bad, self.console, f"console.js 出现外链 {bad}")
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)), "index.html 存在重复 id")

    def test_app_js_wires_endpoints_and_split_constants(self) -> None:
        for marker in ("/delivery-center", "/resources/overview", "/token-board",
                       "/agent-registry", "/knowledge-skill-board",
                       "/share/pause", "/drain",
                       "outcomeReqSeq", "resourcesReqSeq", "agentKnowledgeReqSeq",
                       "mergeAgentKnowledge", "pauseNodeShare", "drainNode"):
            self.assertIn(marker, self.js, f"app.js 未接通/未实现 {marker}")
        self.assertNotIn("leases", self.js.lower(), "app.js 全文不得出现 leases 子串")
        self.assertIn('"active_re"', self.js)
        self.assertIn('"execution_lea"', self.js)
        self.assertIn('"lea" + "se_handoffs"', self.js)

    def test_app_js_single_trailing_lf(self) -> None:
        raw = APP_JS.read_bytes()
        self.assertNotIn(b"\r", raw, "app.js 不得出现 CRLF")
        self.assertTrue(raw.endswith(b"\n"), "app.js 必须以 LF 结尾")
        self.assertFalse(raw.endswith(b"\n\n"), "app.js 末尾只允许单个 LF")
        craw = CONSOLE_JS.read_bytes()
        self.assertNotIn(b"\r", craw, "console.js 不得出现 CRLF")
        self.assertTrue(craw.endswith(b"\n"), "console.js 必须以 LF 结尾")

    def test_perm_pane_no_fake_numbers(self) -> None:
        # P2-1：权限与成员页不得写死假数字，未接线一律「待统计（未知）」。
        for bad in ("5 人", "1 人 · 仅可复测", "2 项 · 到期自动收回"):
            self.assertNotIn(bad, self.html, f"权限与成员页不得写死假数字：{bad}")

    def test_project_form_no_native_submit(self) -> None:
        # P1-5：新建项目按钮不得为原生 submit 触发整页刷新；保留 project-form id，改 type=button 待连接。
        self.assertIn('id="project-form"', self.html, "须保留 project-form（s1 契约校验 id）")
        self.assertNotIn('<button type="submit" class="btn ghost">创建项目</button>', self.html,
                         "创建项目不得留原生 submit 按钮触发整页刷新")
        match = re.search(r'<button[^>]*id="project-create-btn"[^>]*>', self.html)
        self.assertIsNotNone(match, "缺少 project-create-btn 待连接按钮")
        self.assertIn('type="button"', match.group(0), "project-create-btn 必须 type=button")
        self.assertIn("disabled", match.group(0), "project-create-btn 默认 disabled")

    def test_worker_legacy_inputs_readonly(self) -> None:
        # P2-4：保留 LEGACY_WORKER_IDS，worker-limits/worker-owner 默认 disabled readonly，不留可打字假输入。
        for wid in ("worker-limits", "worker-owner"):
            match = re.search(r'<input[^>]*id="%s"[^>]*>' % re.escape(wid), self.html)
            self.assertIsNotNone(match, f"缺少既有契约控件 {wid}")
            self.assertIn("disabled", match.group(0), f"{wid} 须默认 disabled")
            self.assertIn("readonly", match.group(0), f"{wid} 须默认 readonly")


class R2ConsoleRuntimeTest(unittest.TestCase):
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
        self.assertTrue(payload.get("ok"),
                        f"失败断言: {payload.get('results', {}).get('__failed')}")
        self.assertEqual(payload["results"]["__failed"], [], "存在失败断言")


if __name__ == "__main__":
    unittest.main()
