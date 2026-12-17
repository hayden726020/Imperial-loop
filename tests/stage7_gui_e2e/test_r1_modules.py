"""R1-A 模块化内核契约测试（先红后绿）。

用 Node 真实加载 control_plane/web/api_client.js / shell_gate.js / workbench.js /
drawer.js（依赖 view_model.js），覆盖：
- 未登录门禁不进入工作台、不亮假绿标；仅 bootstrapped===false 开 Governor；
- 受限测试员(TESTER) 仅待我复测并隐藏其余入口；
- 仅 accepted 算已完成；成果画布每屏至多 1 主按钮；
- 三抽屉互斥、无选中禁裸露按钮、Escape 归还焦点、两键验收 + ··· 回滚/接手；
- api_client 鉴权头、token 不进 URL/日志、登录成功写 token 失败保留。
Node 缺失显式 fail（不 skip）。
"""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_HARNESS = _HERE / "r1_modules_node_test.js"
_ROOT = _HERE.parent.parent


class R1ModulesContractTest(unittest.TestCase):
    def test_r1_modules_node_contract(self) -> None:
        node = shutil.which("node")
        if not node:
            self.fail("Node 不可用：R1 模块契约测试需要 node 运行时")
        proc = subprocess.run(
            [node, str(_HARNESS)],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        print("\n--- r1 modules node stdout ---\n" + (proc.stdout or ""))
        if proc.returncode != 0:
            print("--- r1 modules node stderr ---\n" + (proc.stderr or ""))
        self.assertEqual(proc.returncode, 0, "R1 模块契约测试未通过")
        self.assertIn("R1_MODULES_TEST ALL_PASS", proc.stdout or "")


if __name__ == "__main__":
    unittest.main()
