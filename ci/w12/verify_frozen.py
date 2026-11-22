from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import subprocess
from pathlib import Path

DOM_FIXTURE = "tests/stage1_gui_v02/test_gui_v02_dom.py"
EXPECTED_FILES = 37
EXPECTED_LEGACY_CRLF_SHA256 = "925ccbb33dc50bfd5062ed12788d68e529fe09d41b54148c54fb4b978b24d78a"
EXPECTED_LEGACY_LF_SHA256 = "0db3ca1b3411ca69bd17d4b383cd4dd0af7ceac5bb9d22cb15d60c012b118914"
LEGACY_RELATIVE = "ci/w12/frozen-37.lf.sha256"
HASH_LINE = re.compile(r"^(?P<digest>[0-9a-fA-F]{64})  (?P<path>\S.*)$")
DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
UNSAFE_PATH_CHARS = re.compile(r"[\\\x00-\x1f]")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lf_normalized(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def read_git_blob(root: Path, relative: str) -> bytes | None:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), "cat-file", "blob", f"HEAD:{relative}"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout


def path_is_safe(path: str) -> bool:
    if not path or path.startswith("/") or DRIVE_PREFIX.match(path):
        return False
    if UNSAFE_PATH_CHARS.search(path):
        return False
    if path != posixpath.normpath(path):
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def load_entries(manifest: Path, violations: list[str]) -> list[tuple[str, str]]:
    try:
        text = manifest.read_text(encoding="utf-8")
    except OSError as exc:
        violations.append(f"manifest_unreadable:{manifest.name}:{exc.__class__.__name__}")
        return []
    entries: list[tuple[str, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = HASH_LINE.match(line)
        if match is None:
            violations.append(f"bad_line:{manifest.name}:{number}")
            continue
        entries.append((match.group("digest").lower(), match.group("path")))
    if len(entries) != EXPECTED_FILES:
        violations.append(f"file_count:{manifest.name}:{len(entries)}")
    return entries


def index_entries(
    entries: list[tuple[str, str]], label: str, violations: list[str]
) -> dict[str, str]:
    index: dict[str, str] = {}
    for digest, path in entries:
        if not path_is_safe(path):
            violations.append(f"invalid_path:{label}:{path}")
            continue
        if path in index:
            violations.append(f"duplicate_path:{label}:{path}")
            continue
        index[path] = digest
    return index


def verify(
    manifest_path: Path,
    legacy_path: Path,
    root: Path | None = None,
    legacy_blob_bytes: bytes | None = None,
) -> dict:
    root = Path.cwd() if root is None else Path(root)
    violations: list[str] = []

    manifest_entries = load_entries(manifest_path, violations)
    legacy_entries = load_entries(legacy_path, violations)
    manifest_index = index_entries(manifest_entries, "manifest", violations)
    legacy_index = index_entries(legacy_entries, "legacy", violations)

    try:
        worktree_bytes = legacy_path.read_bytes()
    except OSError as exc:
        violations.append(f"legacy_unreadable:{exc.__class__.__name__}")
        worktree_bytes = b""
    worktree_raw = sha256_bytes(worktree_bytes)
    worktree_lf = sha256_bytes(lf_normalized(worktree_bytes))

    if legacy_blob_bytes is None:
        violations.append("legacy_blob_unreadable")
        blob_lf = None
    else:
        blob_lf = sha256_bytes(lf_normalized(legacy_blob_bytes))

    blob_lf_match = blob_lf == EXPECTED_LEGACY_LF_SHA256
    worktree_lf_match = worktree_lf == EXPECTED_LEGACY_LF_SHA256
    worktree_crlf_match = worktree_raw == EXPECTED_LEGACY_CRLF_SHA256
    worktree_lf_raw_match = worktree_raw == EXPECTED_LEGACY_LF_SHA256
    content_equivalent = blob_lf is not None and blob_lf == worktree_lf

    if not blob_lf_match:
        violations.append("legacy_blob_lf_mismatch")
    if not worktree_lf_match:
        violations.append("legacy_worktree_content_mismatch")
    if not (worktree_crlf_match or worktree_lf_raw_match):
        violations.append("legacy_worktree_original_mismatch")
    if not content_equivalent:
        violations.append("legacy_content_mismatch")

    legacy_identity = (
        blob_lf_match
        and worktree_lf_match
        and (worktree_crlf_match or worktree_lf_raw_match)
        and content_equivalent
    )
    if worktree_crlf_match:
        legacy_source = "worktree-crlf"
    elif worktree_lf_raw_match:
        legacy_source = "worktree-lf"
    else:
        legacy_source = None

    manifest_paths = set(manifest_index)
    legacy_paths = set(legacy_index)
    path_sets_equal = manifest_paths == legacy_paths
    if not path_sets_equal:
        violations.append("path_set_mismatch")

    if DOM_FIXTURE not in manifest_index:
        violations.append("manifest_missing_dom_fixture")
    if DOM_FIXTURE not in legacy_index:
        violations.append("legacy_missing_dom_fixture")

    shared_paths = sorted((manifest_paths & legacy_paths) - {DOM_FIXTURE})
    shared_matches = 0
    for path in shared_paths:
        if legacy_index[path] == manifest_index[path]:
            shared_matches += 1
        else:
            violations.append(f"shared_hash_mismatch:{path}")
    if len(shared_paths) != EXPECTED_FILES - 1:
        violations.append(f"shared_path_count:{len(shared_paths)}")

    verified_files = 0
    for path, expected in manifest_index.items():
        target = root / path
        if not target.is_file():
            violations.append(f"missing:{path}")
            continue
        actual = sha256_bytes(lf_normalized(target.read_bytes()))
        if actual != expected:
            violations.append(f"hash_mismatch:{path}")
            continue
        verified_files += 1

    manifest_raw = sha256_bytes(manifest_path.read_bytes()) if manifest_path.exists() else None
    result = {
        "status": "ok" if not violations else "failed",
        "files": len(manifest_entries),
        "expected_files": EXPECTED_FILES,
        "legacy_files": len(legacy_entries),
        "legacy_identity_match": legacy_identity,
        "legacy_identity_sha256_raw": worktree_raw,
        "legacy_identity_sha256_lf": worktree_lf,
        "legacy_identity_source": legacy_source,
        "legacy_expected_crlf_sha256": EXPECTED_LEGACY_CRLF_SHA256,
        "legacy_expected_lf_sha256": EXPECTED_LEGACY_LF_SHA256,
        "legacy_worktree_crlf_match": worktree_crlf_match,
        "legacy_worktree_lf_raw_match": worktree_lf_raw_match,
        "legacy_worktree_content_match": worktree_lf_match,
        "legacy_blob_sha256_lf": blob_lf,
        "legacy_blob_lf_match": blob_lf_match,
        "legacy_content_equivalent": content_equivalent,
        "legacy_identity_note": "git-blob-lf canonical; worktree crlf/lf forensic identity preserved",
        "path_sets_equal": path_sets_equal,
        "unique_paths": len(manifest_paths),
        "shared_hash_matches": shared_matches,
        "shared_hash_expected": EXPECTED_FILES - 1,
        "dom_fixture": DOM_FIXTURE,
        "verified_files": verified_files,
        "normalization": "CRLF->LF",
        "hash": "SHA-256",
        "manifest": str(manifest_path),
        "manifest_sha256": manifest_raw,
        "legacy_manifest": str(legacy_path),
        "legacy_manifest_sha256": worktree_raw,
        "workflow_present": (root / ".github/workflows/w12-full-regression.yml").exists(),
        "violations": violations,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="ci/w12/frozen-37.lf.v2.sha256")
    parser.add_argument("--legacy-manifest", default="ci/w12/frozen-37.lf.sha256")
    args = parser.parse_args()
    root = Path.cwd()
    result = verify(
        Path(args.manifest),
        Path(args.legacy_manifest),
        root,
        read_git_blob(root, LEGACY_RELATIVE),
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())