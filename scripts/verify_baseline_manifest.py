"""BASELINE_MANIFEST 权威索引零依赖只读校验器（P0-CHECKS）。

仅使用 Python 标准库；不写任何文件；不发起网络请求。
校验 schema、有效入口唯一性、状态枚举、路径约束与链接逃逸、
原始字节 SHA-256（清单未声明 hash_mode 时逐字节严格比较）、
ACTIVE mandate_source 与 autonomy_mandate 的规范化文本一致性、
以及 ACTIVE architecture_delta 增量架构裁决的覆盖条款 coverage_refs
（条目 version 必须属于已批准 ADR 版本，未知版本直接失败；
coverage_refs 必须至少引用自身版本对应的 ADR 条款前缀，
已批准 ADR 间交叉引用与 PRD/Roadmap/V3.1 基线引用保持合法）。
条目级 effective_date 字段存在时必须为 YYYY-MM-DD 格式字符串。

退出码：0 全部通过；1 存在校验失败；2 manifest 读取失败或用法错误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

SCHEMA_VERSION = 1
OWNER_STATUS = "SIGNED"
ALLOWED_STATUS = ("ACTIVE", "ARCHIVED", "DEPRECATED")
REQUIRED_ACTIVE_KINDS = (
    "master_prd",
    "engineering_roadmap",
    "autonomy_mandate",
    "mandate_source",
    "architecture_delta",
)
COVERAGE_ADR_PREFIXES = ("ADR-08 §", "ADR-09 §")
COVERAGE_BASELINE_PREFIXES = ("PRD §", "Roadmap §", "V3.1 §")
APPROVED_DELTA_VERSION_PREFIX = {
    "ADR-08_FINAL": "ADR-08 §",
    "ADR-09_FINAL": "ADR-09 §",
}
SUPPORTED_HASH_MODES = ("raw",)
ENTRY_KEYS = ("kind", "version", "status", "path", "sha256")
TOP_KEYS = (
    "schema_version",
    "owner_status",
    "effective_date",
    "migration_base",
    "files",
    "frozen_phase_contracts",
)
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DRIVE_RE = re.compile(r"^[A-Za-z]:")

failures: list[str] = []


def fail(message: str) -> None:
    failures.append(message)
    print(f"[FAIL] {message}")


def check(condition: bool, message: str) -> None:
    if condition:
        print(f"[PASS] {message}")
    else:
        fail(message)


def normalize_text(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    text = data.decode("utf-8", errors="replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip(" \t") for line in text.split("\n")]
    return "\n".join(lines).strip()


def load_manifest(path: Path) -> dict:
    if not path.is_file():
        print(f"[FAIL] manifest 不存在: {path}")
        raise SystemExit(2)
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"[FAIL] manifest 不是有效 UTF-8 JSON: {exc}")
        raise SystemExit(2)
    if not isinstance(data, dict):
        print("[FAIL] manifest 顶层必须是 JSON 对象")
        raise SystemExit(2)
    return data


def inside_root(root: Path, full: Path) -> bool:
    root_norm = os.path.normcase(str(root))
    full_norm = os.path.normcase(str(full))
    return full_norm == root_norm or full_norm.startswith(root_norm + os.sep)


def verify_path(root: Path, raw_path: object, label: str) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path.strip():
        fail(f"{label}: path 必须是非空字符串")
        return None
    if (
        Path(raw_path).is_absolute()
        or raw_path.startswith(("/", "\\"))
        or DRIVE_RE.match(raw_path)
    ):
        fail(f"{label}: path 必须是仓库内相对路径: {raw_path!r}")
        return None
    parts = re.split(r"[\\/]+", raw_path)
    if any(part == ".." for part in parts):
        fail(f"{label}: path 禁止包含 .. 目录逃逸: {raw_path!r}")
        return None
    if any(part == ".git" for part in parts):
        fail(f"{label}: path 禁止指向 .git: {raw_path!r}")
        return None
    cursor = root
    for part in parts:
        cursor = cursor / part
        if cursor.is_symlink():
            fail(f"{label}: 路径段为符号链接（禁止链接逃逸）: {raw_path!r}")
            return None
    full = root / raw_path
    if not full.exists() or not full.is_file():
        fail(f"{label}: 文件不存在: {raw_path!r}")
        return None
    if not inside_root(root, full.resolve()):
        fail(f"{label}: 解析后路径越出仓库根: {raw_path!r}")
        return None
    return full


def verify_coverage_refs(entry: dict, label: str) -> None:
    refs = entry.get("coverage_refs")
    if not isinstance(refs, list) or len(refs) == 0:
        fail(f"{label}: coverage_refs 必须为非空列表")
        return
    bad_items = [ref for ref in refs if not isinstance(ref, str) or not ref.strip()]
    if bad_items:
        fail(f"{label}: coverage_refs 条目必须为非空字符串，不合格: {bad_items!r}")
        return
    bad_prefix = [
        ref
        for ref in refs
        if not ref.startswith(COVERAGE_ADR_PREFIXES)
        and not ref.startswith(COVERAGE_BASELINE_PREFIXES)
    ]
    if bad_prefix:
        fail(
            f"{label}: coverage_refs 必须以 {'/'.join(COVERAGE_ADR_PREFIXES)} 或 "
            f"{'/'.join(COVERAGE_BASELINE_PREFIXES)} 条款前缀开头，不合格: {bad_prefix!r}"
        )
        return
    check(
        any(ref.startswith(COVERAGE_ADR_PREFIXES) for ref in refs),
        f"{label}: coverage_refs 至少引用 1 条 {'/'.join(COVERAGE_ADR_PREFIXES)} 内部条款",
    )
    check(
        any(ref.startswith(COVERAGE_BASELINE_PREFIXES) for ref in refs),
        f"{label}: coverage_refs 至少引用 1 条基线权威文件"
        f"（{'/'.join(COVERAGE_BASELINE_PREFIXES)}）",
    )
    version = entry.get("version")
    self_prefix = APPROVED_DELTA_VERSION_PREFIX.get(version)
    if self_prefix is None:
        fail(
            f"{label}: 未知 architecture_delta 版本 {version!r}，"
            "无法绑定自身 ADR 前缀"
            f"（已批准: {sorted(APPROVED_DELTA_VERSION_PREFIX)}）"
        )
    else:
        check(
            any(ref.startswith(self_prefix) for ref in refs),
            f"{label}: coverage_refs 至少引用 1 条自身版本 {version!r} "
            f"对应的 {self_prefix!r} 条款",
        )


def verify(root: Path, manifest_path: Path) -> int:
    data = load_manifest(manifest_path)

    check(
        data.get("schema_version") == SCHEMA_VERSION,
        f"schema_version == {SCHEMA_VERSION}（实际 {data.get('schema_version')!r}）",
    )
    for key in TOP_KEYS:
        check(key in data, f"顶层键存在: {key}")
    check(
        data.get("owner_status") == OWNER_STATUS,
        f"owner_status == {OWNER_STATUS}（实际 {data.get('owner_status')!r}）",
    )
    check(
        isinstance(data.get("effective_date"), str)
        and DATE_RE.match(data.get("effective_date", "")) is not None,
        "effective_date 为 YYYY-MM-DD 格式",
    )
    check(
        isinstance(data.get("migration_base"), str)
        and HEX40.match(data.get("migration_base", "")) is not None,
        "migration_base 为 40 位十六进制 SHA",
    )
    files = data.get("files")
    check(isinstance(files, list) and len(files) > 0, "files 为非空列表")
    check(
        isinstance(data.get("frozen_phase_contracts"), list),
        "frozen_phase_contracts 为列表",
    )
    if not isinstance(files, list):
        print(f"结果: FAIL（{len(failures)} 项失败）")
        return 1

    seen_canonical: dict[str, int] = {}
    seen_kind_version: dict[tuple[str, str], int] = {}
    active_kind_count: dict[str, int] = {}
    resolved_paths: dict[str, Path] = {}

    for index, entry in enumerate(files):
        label = f"files[{index}]"
        if not isinstance(entry, dict):
            fail(f"{label}: 条目必须是 JSON 对象")
            continue
        missing = [key for key in ENTRY_KEYS if key not in entry]
        if missing:
            fail(f"{label}: 缺少必备键 {missing}")
            continue
        kind = entry["kind"]
        version = entry["version"]
        status = entry["status"]
        raw_path = entry["path"]
        sha256_value = entry["sha256"]

        non_string_fields = [
            name
            for name, value in (
                ("kind", kind),
                ("version", version),
                ("status", status),
                ("path", raw_path),
                ("sha256", sha256_value),
            )
            if not isinstance(value, str)
        ]
        if non_string_fields:
            fail(f"{label}: 字段类型必须为字符串，不合格: {non_string_fields}")
            continue

        check(
            bool(kind.strip()),
            f"{label}: kind 非空字符串",
        )
        check(
            bool(version.strip()),
            f"{label}: version 非空字符串",
        )
        check(
            status in ALLOWED_STATUS,
            f"{label}: status 属于 {ALLOWED_STATUS}（实际 {status!r}）",
        )
        check(
            HEX64.match(sha256_value) is not None,
            f"{label}: sha256 为 64 位小写十六进制",
        )
        mode = entry.get("hash_mode", "raw")
        check(
            isinstance(mode, str) and mode in SUPPORTED_HASH_MODES,
            f"{label}: hash_mode 仅支持 raw（实际 {mode!r}），不静默放宽",
        )
        if "effective_date" in entry:
            effective = entry.get("effective_date")
            check(
                isinstance(effective, str) and DATE_RE.match(effective) is not None,
                f"{label}: 条目级 effective_date 存在时必须为 YYYY-MM-DD 格式字符串"
                f"（实际 {effective!r}）",
            )
        if status == "ACTIVE" and kind == "architecture_delta":
            verify_coverage_refs(entry, label)

        full = verify_path(root, raw_path, label)
        if full is None:
            continue

        canonical = os.path.normcase(str(full.resolve()))
        if canonical in seen_canonical:
            prev_index = seen_canonical[canonical]
            fail(
                f"{label}: 解析后路径重复（与 files[{prev_index}] 相同，别名登记禁止）: {raw_path!r}"
            )
        else:
            seen_canonical[canonical] = index
            resolved_paths[raw_path] = full

        kind_version = (kind, version)
        if kind_version in seen_kind_version:
            prev_index = seen_kind_version[kind_version]
            fail(
                f"{label}: (kind, version) 重复"
                f"（与 files[{prev_index}] 相同）: {kind_version!r}"
            )
        else:
            seen_kind_version[kind_version] = index

        if status == "ACTIVE":
            active_kind_count[kind] = active_kind_count.get(kind, 0) + 1

        digest = hashlib.sha256(full.read_bytes()).hexdigest()
        check(
            digest == sha256_value,
            f"{label}: 原始字节 SHA-256 匹配: {raw_path}",
        )

    unknown_active = sorted(
        kind for kind in active_kind_count if kind not in REQUIRED_ACTIVE_KINDS
    )
    if unknown_active:
        fail(f"存在未知 ACTIVE kind: {unknown_active!r}")
    for kind in REQUIRED_ACTIVE_KINDS:
        count = active_kind_count.get(kind, 0)
        if kind == "architecture_delta":
            check(
                count >= 1,
                f"ACTIVE kind {kind!r} 至少 1 条（实际 {count}）"
                "（ADR-09 起允许多条增量并存，(kind, version) 唯一性不变）",
            )
        else:
            check(
                count == 1,
                f"ACTIVE kind {kind!r} 恰好 1 条（实际 {count}）",
            )

    source_entry = next(
        (
            entry
            for entry in files
            if isinstance(entry, dict)
            and entry.get("kind") == "mandate_source"
            and entry.get("status") == "ACTIVE"
        ),
        None,
    )
    mandate_entry = next(
        (
            entry
            for entry in files
            if isinstance(entry, dict)
            and entry.get("kind") == "autonomy_mandate"
            and entry.get("status") == "ACTIVE"
        ),
        None,
    )
    if source_entry is None or mandate_entry is None:
        fail("源授权规范化一致性: 缺少 ACTIVE mandate_source 或 autonomy_mandate")
    else:
        source_path = source_entry.get("path")
        mandate_path = mandate_entry.get("path")
        if (
            not isinstance(source_path, str)
            or not isinstance(mandate_path, str)
            or source_path not in resolved_paths
            or mandate_path not in resolved_paths
        ):
            fail("源授权规范化一致性: 授权路径未通过基础校验，无法核对")
        else:
            source_full = resolved_paths[source_path]
            mandate_full = resolved_paths[mandate_path]
            same = normalize_text(source_full.read_bytes()) == normalize_text(
                mandate_full.read_bytes()
            )
            check(
                same,
                "源授权规范化一致性: mandate_source 与 autonomy_mandate 规范化文本一致",
            )

    print(f"结果: {'PASS' if not failures else 'FAIL'}（{len(failures)} 项失败）")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="BASELINE_MANIFEST 零依赖只读校验器（P0-CHECKS）",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=default_root,
        help="仓库根目录（默认为脚本上级目录）",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="manifest 路径（默认 <root>/docs/governance/BASELINE_MANIFEST.json）",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    manifest_path = (
        args.manifest
        if args.manifest is not None
        else root / "docs" / "governance" / "BASELINE_MANIFEST.json"
    )
    print("BASELINE_MANIFEST 校验器（零依赖、只读、无网络）")
    print(f"root={root}")
    print(f"manifest={manifest_path}")
    return verify(root, manifest_path)


if __name__ == "__main__":
    sys.exit(main())
