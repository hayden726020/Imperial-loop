"""P0-CHECKS 靶向测试：scripts/verify_baseline_manifest.py。

全部数据使用 tempfile 构造的临时目录，不读写仓库内真实 BASELINE_MANIFEST.json。
通过 subprocess 调用脚本，验证 CLI 退出码与关键输出。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "verify_baseline_manifest.py"
MIGRATION_BASE = "a" * 40
MANDATE_TEXT = "# Imperial Harness V3.1\n\nsign-off line\r\nsecond line\r\n"
ADR_TEXT = "# ADR-08\n\narchitecture delta body\n"
ARCHITECTURE_DELTA_REFS = [
    "ADR-08 §1 ARG-08.1 分级体系收敛",
    "PRD §9 GUI 最终必交能力",
    "Roadmap §02 Phase 2 契约增量",
]
ADR09_TEXT = "# ADR-09\n\nstage gate ownership delta body\n"
ADR09_REFS = [
    "ADR-09 §1 阶段门禁归属调整",
    "PRD §10 最终产品需求与目标验收",
    "Roadmap §04 Phase 6–7 契约增量",
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class VerifyBaselineManifestTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="vbm-test-")
        self.root = Path(self._tmp.name) / "repo"
        (self.root / "Plan").mkdir(parents=True)
        (self.root / "docs" / "governance").mkdir(parents=True)
        (self.root / "docs" / "adr").mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, data: bytes) -> None:
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def valid_payload(self) -> tuple[dict, dict[str, bytes]]:
        files: dict[str, bytes] = {
            "Plan/prd.docx": b"PRD-V22-DOCX-IMAGE",
            "Plan/roadmap.docx": b"ROADMAP-V22-DOCX-IMAGE",
            "docs/governance/mandate.md": MANDATE_TEXT.encode("utf-8"),
            "Plan/mandate_source.txt": MANDATE_TEXT.encode("utf-8"),
            "docs/adr/ADR-08_FINAL.md": ADR_TEXT.encode("utf-8"),
        }
        entries = [
            {
                "kind": "master_prd",
                "version": "2.2",
                "status": "ACTIVE",
                "path": "Plan/prd.docx",
                "sha256": sha256(files["Plan/prd.docx"]),
            },
            {
                "kind": "engineering_roadmap",
                "version": "2.2",
                "status": "ACTIVE",
                "path": "Plan/roadmap.docx",
                "sha256": sha256(files["Plan/roadmap.docx"]),
            },
            {
                "kind": "autonomy_mandate",
                "version": "3.1",
                "status": "ACTIVE",
                "path": "docs/governance/mandate.md",
                "sha256": sha256(files["docs/governance/mandate.md"]),
            },
            {
                "kind": "mandate_source",
                "version": "3.1",
                "status": "ACTIVE",
                "path": "Plan/mandate_source.txt",
                "sha256": sha256(files["Plan/mandate_source.txt"]),
            },
            {
                "kind": "architecture_delta",
                "version": "ADR-08_FINAL",
                "status": "ACTIVE",
                "path": "docs/adr/ADR-08_FINAL.md",
                "sha256": sha256(files["docs/adr/ADR-08_FINAL.md"]),
                "coverage_refs": list(ARCHITECTURE_DELTA_REFS),
            },
        ]
        payload = {
            "schema_version": 1,
            "owner_status": "SIGNED",
            "effective_date": "2026-11-26",
            "migration_base": MIGRATION_BASE,
            "files": entries,
            "frozen_phase_contracts": [],
        }
        return payload, files

    def write_manifest(self, payload: dict, name: str = "manifest.json") -> Path:
        path = self.root / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def add_adr09_delta(self, payload: dict, files: dict[str, bytes]) -> None:
        files["docs/adr/ADR-09_FINAL.md"] = ADR09_TEXT.encode("utf-8")
        payload["files"].append(
            {
                "kind": "architecture_delta",
                "version": "ADR-09_FINAL",
                "status": "ACTIVE",
                "path": "docs/adr/ADR-09_FINAL.md",
                "sha256": sha256(files["docs/adr/ADR-09_FINAL.md"]),
                "coverage_refs": list(ADR09_REFS),
            }
        )

    def run_verify(self, manifest_path: Path) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--root",
                str(self.root),
                "--manifest",
                str(manifest_path),
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=60,
        )

    def assert_exit(self, result: subprocess.CompletedProcess, code: int, needle: str) -> None:
        self.assertEqual(
            result.returncode,
            code,
            f"stdout={result.stdout}\nstderr={result.stderr}",
        )
        self.assertIn(needle, result.stdout)

    def test_valid_manifest_exit_0(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 0, "结果: PASS")

    def test_tampered_file_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        self.write("Plan/prd.docx", files["Plan/prd.docx"] + b"TAMPERED")
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "[FAIL]")

    def test_invalid_status_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["status"] = "BANANA"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "status 属于")

    def test_invalid_schema_version_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["schema_version"] = 99
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "schema_version")

    def test_blank_version_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["version"] = ""
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "version 非空")

    def test_path_escape_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["path"] = "../../outside.docx"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "目录逃逸")

    def test_duplicate_path_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        duplicate = copy.deepcopy(payload["files"][0])
        duplicate["kind"] = "mandate_source"
        duplicate["version"] = "9.9"
        payload["files"].append(duplicate)
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "解析后路径重复")

    def test_duplicate_kind_version_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        duplicate = copy.deepcopy(payload["files"][1])
        duplicate["path"] = "Plan/roadmap2.docx"
        self.write("Plan/roadmap2.docx", files["Plan/roadmap.docx"])
        payload["files"].append(duplicate)
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "(kind, version) 重复")

    def test_two_active_same_kind_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        second = copy.deepcopy(payload["files"][0])
        second["version"] = "1.0"
        second["path"] = "Plan/prd_v1.docx"
        self.write("Plan/prd_v1.docx", files["Plan/prd.docx"])
        payload["files"].append(second)
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "恰好 1 条")

    def test_missing_active_kind_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"] = [
            entry
            for entry in payload["files"]
            if entry["kind"] != "mandate_source"
        ]
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "mandate_source")

    def test_mandate_source_mismatch_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        self.write("Plan/mandate_source.txt", "DIFFERENT TEXT".encode("utf-8"))
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "源授权规范化一致性")

    def test_missing_file_exit_1(self) -> None:
        payload, _ = self.valid_payload()
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "文件不存在")

    def test_unknown_hash_mode_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["hash_mode"] = "crlf_to_lf"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "hash_mode")

    def test_invalid_sha256_format_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["sha256"] = "deadbeef"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "64 位小写十六进制")

    def test_nonsigned_owner_status_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["owner_status"] = "DRAFT"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "owner_status")

    def test_symlink_escape_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        outside = Path(self._tmp.name) / "outside.docx"
        outside.write_bytes(files["Plan/prd.docx"])
        link = self.root / "Plan" / "prd.docx"
        try:
            link.unlink()
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无 symlink 创建特权")
        if not link.is_symlink():
            self.skipTest("当前环境 os.symlink 产物不可用，跳过 symlink 场景")
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "符号链接")

    def test_junction_escape_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        outside = Path(self._tmp.name) / "outside_repo"
        outside.mkdir(parents=True)
        (outside / "prd.docx").write_bytes(files["Plan/prd.docx"])
        payload["files"][0]["path"] = "linked/prd.docx"
        payload["files"][0]["sha256"] = sha256(files["Plan/prd.docx"])
        junction = self.root / "linked"
        try:
            import _winapi

            _winapi.CreateJunction(str(outside), str(junction))
        except (ImportError, OSError, NotImplementedError):
            self.skipTest("当前环境无法创建目录 junction")
        manifest = self.write_manifest(payload)
        result = self.run_verify(manifest)
        self.assertEqual(
            result.returncode, 1, f"stdout={result.stdout}\nstderr={result.stderr}"
        )
        self.assertTrue(
            "符号链接" in result.stdout or "越出仓库根" in result.stdout,
            f"stdout={result.stdout}",
        )

    def test_alias_path_duplicate_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"].append(
            {
                "kind": "discussion_baseline",
                "version": "3.2",
                "status": "ARCHIVED",
                "path": "./Plan/prd.docx",
                "sha256": sha256(files["Plan/prd.docx"]),
            }
        )
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "解析后路径重复")

    def test_nonstring_path_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][3]["path"] = []
        manifest = self.write_manifest(payload)
        result = self.run_verify(manifest)
        self.assertEqual(
            result.returncode, 1, f"stdout={result.stdout}\nstderr={result.stderr}"
        )
        self.assertIn("字段类型必须为字符串", result.stdout)
        self.assertIn("无法核对", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_nonstring_kind_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["kind"] = ["master_prd"]
        manifest = self.write_manifest(payload)
        result = self.run_verify(manifest)
        self.assertEqual(
            result.returncode, 1, f"stdout={result.stdout}\nstderr={result.stderr}"
        )
        self.assertIn("字段类型必须为字符串", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_missing_manifest_exit_2(self) -> None:
        result = self.run_verify(self.root / "no_such_manifest.json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("manifest 不存在", result.stdout)

    def test_missing_architecture_delta_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"] = [
            entry
            for entry in payload["files"]
            if entry["kind"] != "architecture_delta"
        ]
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "architecture_delta")

    def test_nonactive_architecture_delta_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["status"] = "ARCHIVED"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "architecture_delta")

    def test_tampered_architecture_delta_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        self.write(
            "docs/adr/ADR-08_FINAL.md",
            files["docs/adr/ADR-08_FINAL.md"] + b"TAMPERED",
        )
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "[FAIL]")

    def test_missing_coverage_refs_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        del payload["files"][-1]["coverage_refs"]
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "coverage_refs")

    def test_empty_coverage_refs_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["coverage_refs"] = []
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "coverage_refs")

    def test_nonstring_coverage_refs_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["coverage_refs"] = ["ADR-08 §1", 7]
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "coverage_refs")

    def test_coverage_refs_missing_adr_ref_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["coverage_refs"] = [
            "PRD §9 GUI 最终必交能力",
            "Roadmap §02 Phase 2 契约增量",
        ]
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "ADR-08")

    def test_adr_prefix_requires_section_marker(self) -> None:
        for ref in ("ADR-08", "ADR-080 §1", "ADR-08_FINAL", "ADR-08 prose"):
            with self.subTest(ref=ref):
                payload, files = self.valid_payload()
                for rel, data in files.items():
                    self.write(rel, data)
                payload["files"][-1]["coverage_refs"] = [ref, "PRD §9"]
                result = self.run_verify(self.write_manifest(payload))
                self.assert_exit(result, 1, "coverage_refs")
                self.assertIn(repr(ref), result.stdout)

    def test_coverage_refs_missing_baseline_ref_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["coverage_refs"] = [
            "ADR-08 §1 ARG-08.1 分级体系收敛",
        ]
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "基线权威文件")

    def test_two_active_architecture_delta_exit_0(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        self.add_adr09_delta(payload, files)
        for rel, data in files.items():
            self.write(rel, data)
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 0, "结果: PASS")

    def test_adr09_prefix_requires_section_marker(self) -> None:
        for ref in ("ADR-09", "ADR-09bad §1", "ADR-09_FINAL", "ADR-09 prose"):
            with self.subTest(ref=ref):
                payload, files = self.valid_payload()
                for rel, data in files.items():
                    self.write(rel, data)
                self.add_adr09_delta(payload, files)
                payload["files"][-1]["coverage_refs"] = [ref, "PRD §9"]
                result = self.run_verify(self.write_manifest(payload))
                self.assert_exit(result, 1, "coverage_refs")
                self.assertIn(repr(ref), result.stdout)

    def test_duplicate_adr09_kind_version_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        self.add_adr09_delta(payload, files)
        duplicate = copy.deepcopy(payload["files"][-1])
        duplicate["path"] = "docs/adr/ADR-09_FINAL_copy.md"
        files["docs/adr/ADR-09_FINAL_copy.md"] = files["docs/adr/ADR-09_FINAL.md"]
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"].append(duplicate)
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "(kind, version) 重复")

    def test_adr09_only_cross_ref_rejected(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        self.add_adr09_delta(payload, files)
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["coverage_refs"] = [
            "ADR-08 §1 ARG-08.1 分级体系收敛",
            "PRD §10 最终产品需求与目标验收",
            "Roadmap §04 Phase 6–7 契约增量",
        ]
        result = self.run_verify(self.write_manifest(payload))
        self.assert_exit(result, 1, "自身版本 'ADR-09_FINAL' 对应的 'ADR-09 §' 条款")

    def test_adr08_only_cross_ref_rejected(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["coverage_refs"] = [
            "ADR-09 §1 阶段门禁归属调整",
            "PRD §10 最终产品需求与目标验收",
            "Roadmap §04 Phase 6–7 契约增量",
        ]
        result = self.run_verify(self.write_manifest(payload))
        self.assert_exit(result, 1, "自身版本 'ADR-08_FINAL' 对应的 'ADR-08 §' 条款")

    def test_unknown_delta_version_rejected(self) -> None:
        for version in ("ADR-10_FINAL", "ADR-99_FINAL"):
            with self.subTest(version=version):
                payload, files = self.valid_payload()
                files[f"docs/adr/{version}.md"] = ADR_TEXT.encode("utf-8")
                payload["files"].append(
                    {
                        "kind": "architecture_delta",
                        "version": version,
                        "status": "ACTIVE",
                        "path": f"docs/adr/{version}.md",
                        "sha256": sha256(files[f"docs/adr/{version}.md"]),
                        "coverage_refs": list(ARCHITECTURE_DELTA_REFS),
                    }
                )
                for rel, data in files.items():
                    self.write(rel, data)
                result = self.run_verify(self.write_manifest(payload))
                self.assert_exit(
                    result, 1, f"未知 architecture_delta 版本 {version!r}"
                )

    def test_entry_effective_date_valid_exit_0(self) -> None:
        payload, files = self.valid_payload()
        self.add_adr09_delta(payload, files)
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][-1]["effective_date"] = "2026-11-27"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 0, "结果: PASS")

    def test_entry_effective_date_invalid_format_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["effective_date"] = "2026/11/26"
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "effective_date")

    def test_entry_effective_date_nonstring_exit_1(self) -> None:
        payload, files = self.valid_payload()
        for rel, data in files.items():
            self.write(rel, data)
        payload["files"][0]["effective_date"] = 20261126
        manifest = self.write_manifest(payload)
        self.assert_exit(self.run_verify(manifest), 1, "effective_date")


if __name__ == "__main__":
    unittest.main()
