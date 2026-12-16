"""P7-S8 真实 E2E：``P7-UI-POS-01``（GUI-003 Imperial Minimal）、``P7-E2E-H``
（五角色授权场景 / 受限测试员全栈隔离 / 真实 ASGI 路由）、``P7-REG-CORE``
（契约 §5.2 全部 50 条冻结用例编号回归追踪）。

覆盖冻结契约 §1.4 / §4.2–4.3 与 §5.2：

- ``P7-UI-POS-01``：静态断言 ``index.html``（品牌、``V0.2``、无 ``团队群聊``、零外链、
  零重复 ``id``/``data-testid``、``<main id="main-content">``/``skip-link``、8 导航、
  六态）与 ``styles.css``（Imperial Minimal 冻结令牌、断点、低动态、``:focus-visible``、
  ``8px``）；真实 Node 运行 ``app.js`` 验证深浅色切换写 ``localStorage["imperial-theme"]``、
  更新 ``aria-pressed`` 与 ``Escape`` 关检查器归还焦点。
- ``P7-E2E-H``：服务层五角色授权矩阵、受限测试员 ``TESTER`` 全栈隔离（频道/发言一律 404、
  ``router_inbox`` 零入队、``global_search`` 仅 bug、诊断导出 403、任务创建/修改 403），
  以及真实 ``asgi_client()`` 的 ``GET`` 路由（沙箱拒绝 socket 时 ``skipTest``）。
- ``P7-REG-CORE``：解析契约 §5.2，断言恰提取 50 个 ``P7-*`` 编号且每个编号均被真实存在的
  测试文件覆盖，并核验 Phase 1–7 回归套件文件齐备。

真实 SQLite ``001``→``023``、真实服务链路、真实 Node；``tempfile`` 隔离。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from control_plane.service import DomainError, SUPREME, DEVELOPER, TESTER, AGENT, WORKER
from tests.stage7_gui_e2e._e2e_helpers import (
    E2EBase,
    ROOT,
    INDEX_HTML,
    STYLES_CSS,
    SIX_STATES,
    count_rows,
)

# Imperial Minimal 冻结令牌（浅色）与深色御金/石墨黑/深底/雾灰次级文本
_LIGHT_TOKENS = ("#C4A052", "#202428", "#F7F7F5", "#E7E8E6")
_DARK_TOKENS = ("#D6B36A", "#171A1D", "#8D918F")
_NAV_TESTIDS = (
    "nav-workbench", "nav-tasks", "nav-resources", "nav-team",
    "nav-bugs", "nav-outcomes", "nav-agent-knowledge", "nav-governance",
)
_REGRESSION_FILES = (
    "tests/test_phase1_migration_017.py",
    "tests/test_phase2_migration_018.py",
    "tests/test_phase3_migration_019.py",
    "tests/test_phase4_migration_020.py",
    "tests/test_phase5_migration_021.py",
    "tests/test_phase6_migration_022.py",
    "tests/test_phase7_migration_023.py",
    "tests/test_phase7_s2_workbench.py",
    "tests/test_phase7_s3_team_chat.py",
    "tests/test_phase7_s4_task_board_graph.py",
    "tests/test_phase7_s5_bug_center_tester.py",
    "tests/test_phase7_s6_outcomes_resources_registry_skill.py",
    "tests/test_phase7_s7_governance_todo_search_diagnostics.py",
    "tests/stage7_gui_e2e/test_p7_e2e_gui_a_personal_dev.py",
    "tests/stage7_gui_e2e/test_p7_e2e_gui_b_group_bug_loop.py",
    "tests/stage7_gui_e2e/test_p7_e2e_gui_c_offline_cancel_stale.py",
    "tests/stage7_gui_e2e/test_p7_e2e_h_experience_and_ui.py",
)


# --------------------------------------------------------------------------- #
# styles.css 静态解析：深色令牌、级联顺序与 WCAG 2.x 相对亮度/对比度
# --------------------------------------------------------------------------- #
def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _find_block_body(text: str, open_index: int) -> tuple[str, int]:
    """自 ``open_index`` 指向的 ``{`` 起返回 (块内文本, 匹配的 ``}`` 索引)。"""
    depth = 0
    i = open_index
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_index + 1:i], i
        i += 1
    raise AssertionError("未闭合的 CSS 代码块")


def _parse_declarations(body: str) -> dict[str, str]:
    decls: dict[str, str] = {}
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        prop, value = chunk.split(":", 1)
        prop = prop.strip().lower()
        value = value.strip()
        if prop:
            decls[prop] = value
    return decls


def _css_rules(css: str) -> list[dict]:
    """把样式表解析为规则列表：``{selector, decls, media, pos}``。"""
    css = _strip_css_comments(css)
    rules: list[dict] = []

    def walk(text: str, base: int, media: str | None) -> None:
        i = 0
        n = len(text)
        while i < n:
            ob = text.find("{", i)
            if ob == -1:
                break
            prelude = " ".join(text[i:ob].split())
            body, close = _find_block_body(text, ob)
            if prelude.startswith("@media") or prelude.startswith("@supports"):
                walk(body, base + ob + 1, prelude)
            else:
                rules.append({
                    "selector": prelude,
                    "decls": _parse_declarations(body),
                    "media": media,
                    "pos": base + ob,
                })
            i = close + 1

    walk(css, 0, None)
    return rules


def _rule(rules: list[dict], selector: str, media: str | None = None) -> dict:
    for rule in rules:
        if rule["selector"] == selector and rule["media"] == media:
            return rule
    raise AssertionError(f"缺少 CSS 规则: {selector!r} (media={media!r})")


def _resolve_var(value: str, tokens: dict[str, str]) -> str:
    """把 ``var(--x)`` 解析到令牌表中的字面值（深色作用域用）。"""
    value = value.strip()
    match = re.fullmatch(r"var\(\s*(--[\w-]+)\s*(?:,\s*(.+))?\)", value, flags=re.S)
    if not match:
        return value.lower()
    name = match.group(1)
    fallback = match.group(2)
    if name in tokens:
        return _resolve_var(tokens[name], tokens)
    if fallback is not None:
        return _resolve_var(fallback, tokens)
    return value.lower()


def _merge_tokens(*layers: dict[str, str]) -> dict[str, str]:
    merged: dict[str, str] = {}
    for layer in layers:
        merged.update(layer)
    return merged


def _srgb_to_linear(channel: float) -> float:
    return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    red = int(value[0:2], 16) / 255.0
    green = int(value[2:4], 16) / 255.0
    blue = int(value[4:6], 16) / 255.0
    return (
        0.2126 * _srgb_to_linear(red)
        + 0.7152 * _srgb_to_linear(green)
        + 0.0722 * _srgb_to_linear(blue)
    )


def _contrast_ratio(foreground: str, background: str) -> float:
    first = _relative_luminance(foreground)
    second = _relative_luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


_NODE_HARNESS = r"""
const fs = require('fs'); const vm = require('vm');
const appPath = process.argv[2];
function makeEl() {
  var self = {}; var attrs = {}; var cls = new Set();
  self.dataset = {}; self.style = {}; self.children = [];
  self.textContent = ''; self.value = ''; self.disabled = false; self.hidden = true;
  self.tabIndex = 0; self._focused = false;
  self.classList = {
    add: function (c) { cls.add(c); }, remove: function (c) { cls.delete(c); },
    contains: function (c) { return cls.has(c); },
    toggle: function (c, f) { if (f === undefined) { cls.has(c) ? cls.delete(c) : cls.add(c); }
      else if (f) { cls.add(c); } else { cls.delete(c); } },
  };
  self.setAttribute = function (k, v) { attrs[k] = String(v); };
  self.removeAttribute = function (k) { delete attrs[k]; };
  self.getAttribute = function (k) { return (k in attrs ? attrs[k] : null); };
  self.appendChild = function () {}; self.removeChild = function () {};
  self.addEventListener = function () {};
  self.focus = function () { self._focused = true; };
  self.querySelector = function () { return makeEl(); };
  self.querySelectorAll = function () { return []; };
  return self;
}
const els = {};
const getEl = function (id) { if (!els[id]) { els[id] = makeEl(); } return els[id]; };
function storage() { var m = {}; return {
  getItem: function (k) { return (k in m ? m[k] : null); },
  setItem: function (k, v) { m[k] = String(v); }, removeItem: function (k) { delete m[k]; } }; }
var localStorage = storage(); var sessionStorage = storage();
var document = {
  getElementById: getEl, querySelector: function () { return null; },
  querySelectorAll: function () { return []; }, createElement: function () { return makeEl(); },
  documentElement: { dataset: {} }, body: makeEl(), activeElement: makeEl(),
  addEventListener: function () {},
};
getEl('detail-root').classList.remove('hidden');
getEl('detail-root').hidden = false;
getEl('governance-confirm-dialog').hidden = true;
var sandbox = {
  console: console, JSON: JSON, Object: Object, Array: Array, Map: Map, Set: Set,
  String: String, Number: Number, Boolean: Boolean, Math: Math, Date: Date,
  Promise: Promise, Error: Error, document: document, localStorage: localStorage,
  sessionStorage: sessionStorage,
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getSelection = function () { return null; };
sandbox.confirm = function () { return true; }; sandbox.prompt = function () { return null; };
sandbox.navigator = {};
vm.createContext(sandbox);
var src = fs.readFileSync(appPath, 'utf8');
src += "\n;var __OUT__ = (function(){ var out = {}; out.initialTheme = state.theme;"
  + "toggleTheme(); var t1 = document.getElementById('theme-toggle');"
  + "out.first = { theme: state.theme, ls: localStorage.getItem('imperial-theme'),"
  + " aria: t1.getAttribute('aria-pressed'), ds: document.documentElement.dataset.theme,"
  + " text: t1.textContent };"
  + "toggleTheme();"
  + "out.second = { theme: state.theme, ls: localStorage.getItem('imperial-theme'),"
  + " aria: t1.getAttribute('aria-pressed'), ds: document.documentElement.dataset.theme };"
  + "var focusEl = document.getElementById('task-title');"
  + "state.lastFocusBeforeInspector = focusEl;"
  + "var root = document.getElementById('detail-root');"
  + "out.hiddenBefore = root.classList.contains('hidden');"
  + "var prevented = false;"
  + "handleShortcut({ key: 'Escape', target: { tagName: 'BODY' }, altKey: false,"
  + " preventDefault: function(){ prevented = true; } });"
  + "out.hiddenAfter = root.classList.contains('hidden');"
  + "out.focusReturned = !!focusEl._focused; out.prevented = prevented; return out; })();";
try {
  vm.runInContext(src, sandbox, { filename: 'app.js' });
  process.stdout.write(JSON.stringify({ ok: true, out: sandbox.__OUT__ }));
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
"""


class P7UIStaticContractTest(unittest.TestCase):
    """P7-UI-POS-01：``index.html``/``styles.css`` 冻结静态契约。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.css = STYLES_CSS.read_text(encoding="utf-8")

    def test_p7_ui_pos_01_brand_is_imperial_harness(self) -> None:
        """GUI-003：品牌名须为冻结品牌 ``Imperial Harness``。"""
        self.assertIn("Imperial Harness", self.html,
                      "index.html 品牌名必须为冻结品牌 'Imperial Harness'")

    def test_p7_ui_pos_01_brand_keeps_v02_without_team_groupchat(self) -> None:
        """保留 ``V0.2`` 版本标识，且不出现被禁的 ``团队群聊`` 文案。"""
        self.assertIn("V0.2", self.html, "须保留 V0.2 版本标识")
        self.assertNotIn("团队群聊", self.html, "不得出现被禁的 '团队群聊' 文案")

    def test_p7_ui_pos_01_markup_structure_and_unique_ids(self) -> None:
        """零外链、零重复 id/data-testid、主内容地标、skip-link、8 导航、六态齐备。"""
        self.assertEqual(self.html.count("http://") + self.html.count("https://"), 0,
                         "index.html 不得含任何 http(s) 外链")
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        dup_ids = sorted({i for i in ids if ids.count(i) > 1})
        self.assertEqual(dup_ids, [], f"重复 id: {dup_ids}")
        testids = re.findall(r'data-testid="([^"]+)"', self.html)
        dup_tid = sorted({t for t in testids if testids.count(t) > 1})
        self.assertEqual(dup_tid, [], f"重复 data-testid: {dup_tid}")
        self.assertRegex(self.html, r'<main[^>]*id="main-content"', "须存在 <main id=\"main-content\">")
        self.assertIn('class="skip-link"', self.html)
        self.assertIn('href="#main-content"', self.html)
        for nav in _NAV_TESTIDS:
            self.assertIn(f'data-testid="{nav}"', self.html, f"缺少导航按钮 {nav}")
        self.assertEqual(sum(1 for n in _NAV_TESTIDS if f'data-testid="{n}"' in self.html), 8)
        for state in SIX_STATES:
            self.assertIn(f'data-testid="state-{state}"', self.html, f"缺少状态 {state}")

    def test_p7_ui_pos_01_light_tokens_and_responsive(self) -> None:
        """浅色冻结令牌、断点、低动态、焦点环与 8px 度量齐备。"""
        for token in _LIGHT_TOKENS:
            self.assertIn(token, self.css, f"缺少 Imperial Minimal 令牌 {token}")
        for bp in ("1180px", "900px", "560px"):
            self.assertIn(f"@media (max-width: {bp})", self.css, f"缺少断点 {bp}")
        self.assertIn("prefers-reduced-motion", self.css, "缺少低动态偏好")
        self.assertIn(":focus-visible", self.css, "缺少 :focus-visible 焦点环")
        self.assertIn("8px", self.css, "缺少 8px 基础度量")

    def test_p7_ui_pos_01_dark_tokens_frozen(self) -> None:
        """深色御金/深底/雾灰次级文本冻结令牌须齐备（严格契约）。"""
        for token in _DARK_TOKENS:
            with self.subTest(token=token):
                self.assertIn(token, self.css, f"缺少深色冻结令牌 {token}")

    def test_p7_ui_pos_01_dark_tokens_cascade_order(self) -> None:
        """P1-1：系统深色媒体块冻结令牌，且显式深色块后置以赢得级联。

        - 全文件零残留旧错误令牌 ``#17191B`` / ``#9CA39D``；
        - ``@media (prefers-color-scheme: dark)`` 中的
          ``html:not([data-theme="light"])`` 与显式 ``html[data-theme="dark"]``
          均声明冻结深色令牌（``--gold``/``--porcelain``/``--muted``）；
        - 显式 ``html[data-theme="dark"]`` 规则块排在系统深色媒体块之后，
          同特异度下后置者胜出，避免系统深色偏好覆盖冻结值。
        """
        css = self.css
        self.assertNotIn("#17191B", css, "styles.css 残留旧深色底令牌 #17191B")
        self.assertNotIn("#9CA39D", css, "styles.css 残留旧深色次级文本令牌 #9CA39D")

        rules = _css_rules(css)
        system_dark = _rule(
            rules, 'html:not([data-theme="light"])',
            "@media (prefers-color-scheme: dark)")
        explicit_dark = _rule(rules, 'html[data-theme="dark"]', None)

        for token, expected in (
            ("--gold", "#d6b36a"),
            ("--porcelain", "#171a1d"),
            ("--muted", "#8d918f"),
        ):
            with self.subTest(token=token):
                self.assertEqual(
                    system_dark["decls"].get(token, "").lower(), expected,
                    f"系统深色媒体块须冻结 {token}: {expected}")
                self.assertEqual(
                    explicit_dark["decls"].get(token, "").lower(), expected,
                    f"显式深色块须冻结 {token}: {expected}")

        root_pos = css.find(":root")
        media_pos = css.find("@media (prefers-color-scheme: dark)")
        explicit_pos = css.find('html[data-theme="dark"]')
        self.assertNotEqual(media_pos, -1, "缺少 prefers-color-scheme: dark 媒体块")
        self.assertNotEqual(explicit_pos, -1, "缺少 html[data-theme=\"dark\"] 规则块")
        self.assertLess(root_pos, media_pos, "系统深色媒体块须置于 :root 之后")
        self.assertLess(
            media_pos, explicit_pos,
            "显式 html[data-theme=\"dark\"] 必须排在系统深色媒体块之后以赢得级联")

    def test_p7_ui_pos_01_dark_gold_foreground_contrast(self) -> None:
        """P1-2：深色下御金底三处前景为 ``#202428``，关键对比度均 ≥ 4.5:1。

        在显式深色与系统深色两种作用下，``.brand-mark``/``.skip-link``/
        ``button.primary`` 的生效前景须解析为 ``#202428``、底色解析为御金
        ``#D6B36A``；并用 WCAG 相对亮度公式校验对比度下限。
        """
        rules = _css_rules(self.css)
        root = _rule(rules, ":root", None)["decls"]
        explicit_dark = _rule(rules, 'html[data-theme="dark"]', None)["decls"]
        system_dark = _rule(
            rules, 'html:not([data-theme="light"])',
            "@media (prefers-color-scheme: dark)")["decls"]

        dark_scopes = {
            "显式深色": _merge_tokens(root, explicit_dark),
            "系统深色": _merge_tokens(root, system_dark),
        }
        for scope_name, tokens in dark_scopes.items():
            for selector in (".brand-mark", ".skip-link", "button.primary"):
                decls = _rule(rules, selector, None)["decls"]
                foreground = _resolve_var(decls.get("color", ""), tokens)
                background = _resolve_var(decls.get("background", ""), tokens)
                with self.subTest(scope=scope_name, selector=selector):
                    self.assertEqual(
                        foreground, "#202428",
                        f"{scope_name} {selector} 生效前景须为 #202428")
                    self.assertEqual(
                        background, "#d6b36a",
                        f"{scope_name} {selector} 底色须为御金 #D6B36A")

        self.assertGreaterEqual(
            _contrast_ratio("#202428", "#D6B36A"), 4.5,
            "御金底 #D6B36A 上 #202428 前景对比度须 ≥ 4.5:1")
        self.assertGreaterEqual(
            _contrast_ratio("#8D918F", "#171A1D"), 4.5,
            "深底 #171A1D 上次级文本 #8D918F 对比度须 ≥ 4.5:1")
        self.assertGreaterEqual(
            _contrast_ratio("#8D918F", "#212427"), 4.5,
            "深面 #212427 上次级文本 #8D918F 对比度须 ≥ 4.5:1")


class P7UIExperienceTest(E2EBase):
    """P7-UI-POS-01：真实 Node 运行 ``app.js`` 验证主题与键盘焦点。"""

    def test_p7_ui_pos_01_node_theme_toggle_and_escape_focus(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "theme"})
        self.assertEqual(out["initialTheme"], "light", "默认主题应为浅色")
        first, second = out["first"], out["second"]
        self.assertEqual(first["theme"], "dark")
        self.assertEqual(first["ls"], "dark", "切换后须写入 localStorage['imperial-theme']=dark")
        self.assertEqual(first["aria"], "true", "深色下 aria-pressed 须为 true")
        self.assertEqual(first["ds"], "dark", "documentElement.dataset.theme 须为 dark")
        self.assertEqual(first["text"], "浅色", "深色下切换按钮文案应为浅色")
        self.assertEqual(second["theme"], "light")
        self.assertEqual(second["ls"], "light", "再次切换须写回 light")
        self.assertEqual(second["aria"], "false", "浅色下 aria-pressed 须为 false")
        self.assertEqual(second["ds"], "light")
        self.assertFalse(out["hiddenBefore"], "检查器打开前 detail-root 不应隐藏")
        self.assertTrue(out["hiddenAfter"], "Escape 须关闭检查器")
        self.assertTrue(out["focusReturned"], "关闭检查器须把焦点归还打开前元素")
        self.assertTrue(out["prevented"], "Escape 命中时须 preventDefault")


class P7E2EExperienceAndAuthorizationTest(E2EBase):
    """P7-E2E-H：五角色授权矩阵与受限测试员全栈隔离。"""

    def test_p7_e2e_h_five_role_authorization_matrix(self) -> None:
        allowed = {SUPREME, DEVELOPER}
        actors = {"SUPREME": self.gov, "DEVELOPER": self.dev, "TESTER": self.tester,
                  "AGENT": self.agent, "WORKER": self.worker}
        for role, actor in actors.items():
            with self.subTest(role=role):
                if role in ("SUPREME", "DEVELOPER"):
                    task = self.service.create_task(
                        actor, project_id="PRJ-A", title=f"m-{role}", goal="g",
                        priority="P2", difficulty="D2", acceptance_criteria=["a"],
                        constraints=[], idempotency_key=f"matrix-{role}")["task"]
                    self.assertTrue(task["id"], f"{role} 应可创建任务")
                else:
                    with self.assertRaises(DomainError) as ctx:
                        self.service.create_task(
                            actor, project_id="PRJ-A", title=f"m-{role}", goal="g",
                            priority="P2", difficulty="D2", acceptance_criteria=["a"],
                            constraints=[], idempotency_key=f"matrix-{role}")
                    self.assertEqual(ctx.exception.status_code, 403,
                                     f"{role} 越权创建任务须 403")
        self.assertIn(SUPREME, allowed)
        self.assertNotIn(WORKER, allowed)

    def test_p7_e2e_h_restricted_tester_full_stack_isolation(self) -> None:
        channel = self.team_chat.create_team_channel(
            self.service, self.dev, "PRJ-A",
            payload={"channel_key": "prj-a-exp", "display_name": "体验群"},
            idempotency_key="h-channel")["channel"]
        cid = channel["channel_id"]
        inbox_before = count_rows(self.db_path, "SELECT COUNT(*) FROM router_inbox")

        for name, call in (
            ("频道列表", lambda: self.team_chat.list_team_channels(self.service, self.tester, "PRJ-A")),
            ("频道详情", lambda: self.team_chat.get_team_channel(self.service, self.tester, cid)),
            ("人类发言", lambda: self.team_chat.post_channel_message_human(
                self.service, self.tester, cid, payload={"body": "越权"}, idempotency_key="h-human")),
            ("内阁发言", lambda: self.team_chat.post_cabinet_message(
                self.service, self.tester, cid, payload={"body": "越权"}, idempotency_key="h-cab")),
        ):
            with self.subTest(case=name):
                with self.assertRaises(DomainError) as ctx:
                    call()
                self.assertEqual(ctx.exception.status_code, 404, f"{name} 须 404 隔离")
                self.assertEqual(ctx.exception.code, "restricted_scope_forbidden")
        self.assertEqual(count_rows(self.db_path, "SELECT COUNT(*) FROM router_inbox"),
                         inbox_before, "越权发言必须零入队 router_inbox")

        found = self.diagnostics.global_search(
            self.service, self.tester, "PRJ-A", q="登录", kinds=["task", "bug"])
        self.assertTrue(found["restricted_scope"], "受限测试员搜索须标记受限范围")
        self.assertEqual(found["effective_kinds"], ["bug"], "受限测试员仅可搜 Bug")

        with self.assertRaises(DomainError) as exported:
            self.diagnostics.export_redacted_diagnostics(self.service, self.tester, "PRJ-A")
        self.assertEqual(exported.exception.status_code, 403)
        self.assertEqual(exported.exception.code, "diagnostics_export_forbidden")

        dev_task = self.service.create_task(
            self.dev, project_id="PRJ-A", title="d", goal="g", priority="P2",
            difficulty="D2", acceptance_criteria=["a"], constraints=[],
            idempotency_key="h-dev-task")["task"]
        with self.assertRaises(DomainError) as patched:
            self.service.patch_task(
                self.tester, dev_task["id"],
                expected_revision_no=dev_task["current_revision_no"], title="x",
                goal=None, priority=None, difficulty=None, acceptance_criteria=None,
                constraints=None, idempotency_key="h-patch")
        self.assertIn(patched.exception.status_code, (403, 404), "受限测试员改任务须 403/404")


class P7E2EHttpRoutesTest(E2EBase):
    """P7-E2E-H：真实 ASGI 路由与受限访问（沙箱拒绝 socket 时 ``skipTest``）。"""

    def test_p7_e2e_h_http_health_index_assets_and_restricted(self) -> None:
        client, _app = self.asgi_client()
        try:
            health = client.get("/api/v1/health")
            if health.status_code == 404:  # 生产规范：健康检查挂载于应用根 /health
                health = client.get("/health")
        except OSError as exc:  # pragma: no cover - 沙箱 socket 受限
            self.skipTest(f"ASGI socket unavailable: {exc}")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(str(health.json().get("schema_version", "")).startswith("023_"),
                        "health.schema_version 须以 023_ 开头")
        index = client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("text/html", index.headers.get("content-type", ""))
        self.assertIn("Imperial", index.text)
        asset = client.get("/assets/app.js")
        self.assertEqual(asset.status_code, 200)
        self.assertTrue(asset.text.strip(), "app.js 资产不得为空")
        denied = client.get("/api/v1/projects/PRJ-A/team-channels")
        self.assertIn(denied.status_code, (401, 403, 404), "受限/未授权访问须被拒绝")


class P7RegressionCoreTrackingTest(unittest.TestCase):
    """P7-REG-CORE：契约 §5.2 全部 50 条冻结编号回归追踪。"""

    def _contract_ids(self):
        text = (ROOT / "docs" / "contracts" /
                "phase7-gui-system-acceptance-contracts.md").read_text(encoding="utf-8")
        section = text.split("### 5.2", 1)[1].split("### 5.3", 1)[0]
        return re.findall(r"`(P7-[A-Z0-9-]+)`", section)

    def test_p7_reg_core_all_50_cases_mapped_to_existing_files(self) -> None:
        ids = self._contract_ids()
        self.assertEqual(len(ids), 50, f"§5.2 应恰含 50 条冻结用例，实际 {len(ids)}")
        self.assertEqual(len(set(ids)), 50, "冻结用例编号不得重复")
        files_by_id: dict[str, set[str]] = {}
        for path in (ROOT / "tests").rglob("*.py"):
            body = path.read_text(encoding="utf-8", errors="replace")
            for cid in set(re.findall(r"P7-[A-Z0-9-]+", body)):
                files_by_id.setdefault(cid, set()).add(str(path))
        for cid in ids:
            with self.subTest(case=cid):
                self.assertIn(cid, files_by_id, f"冻结用例 {cid} 未被任何测试文件覆盖")
                for ref in files_by_id[cid]:
                    self.assertTrue(Path(ref).is_file(), f"{cid} 映射文件不存在: {ref}")

    def test_p7_reg_core_phase1_to_7_suite_files_present(self) -> None:
        for rel in _REGRESSION_FILES:
            with self.subTest(file=rel):
                self.assertTrue((ROOT / rel).is_file(), f"Phase 1–7 回归套件缺文件: {rel}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
