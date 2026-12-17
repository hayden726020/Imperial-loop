"""R1 View-Model 适配层契约测试（先红后绿）。

用 Node 真实执行 control_plane/web/view_model.js 的确定性翻译函数，
覆盖契约 §2.1/§2.2/§2.3/§2.4 红线：仅 accepted 算已完成、5 步进度、
六维中文标签、代号中文化、Token 实际/估算/待统计、琥珀挂起、受限隔离、旧命名黑名单。
Node 缺失时显式 fail（不 skip），如实暴露环境依赖。
"""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_HARNESS = _HERE / "view_model_node_test.js"
_ROOT = _HERE.parent.parent


class ViewModelContractTest(unittest.TestCase):
    def test_view_model_node_contract(self) -> None:
        node = shutil.which("node")
        if not node:
            self.fail("Node 不可用：View-Model 契约测试需要 node 运行时")
        proc = subprocess.run(
            [node, str(_HARNESS)],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        print("\n--- view_model node stdout ---\n" + (proc.stdout or ""))
        if proc.returncode != 0:
            print("--- view_model node stderr ---\n" + (proc.stderr or ""))
        self.assertEqual(proc.returncode, 0, "view_model.js 契约测试未通过")
        self.assertIn("VIEW_MODEL_TEST ALL_PASS", proc.stdout or "")


if __name__ == "__main__":
    unittest.main()
