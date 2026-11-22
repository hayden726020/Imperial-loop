from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import re
import subprocess
from pathlib import Path

DOM_FIXTURE = "tests/stage1_gui_v02/test_gui_v02_dom.py"
CSS_TARGET = "control_plane/web/styles.css"
EXPECTED_FILES = 37
EXPECTED_SHARED = EXPECTED_FILES - 2
EXPECTED_LEGACY_CRLF_SHA256 = "925ccbb33dc50bfd5062ed12788d68e529fe09d41b54148c54fb4b978b24d78a"
EXPECTED_LEGACY_LF_SHA256 = "0db3ca1b3411ca69bd17d4b383cd4dd0af7ceac5bb9d22cb15d60c012b118914"
EXPECTED_PREVIOUS_LF_SHA256 = "fe2bcbd8d0f5a97c0f4492658ad418cd722313ca846411c1932d36606382b6e6"
EXPECTED_PREVIOUS3_LF_SHA256 = "a3f7d2356e5fdf5b7333329e33365b1d0376642d7ec552d34df99eb2fa2391f8"
EXPECTED_PREVIOUS4_LF_SHA256 = "fc1453b0c04484565c54dc0acf00c2c24a78ba05f6daf07999dd8556f9a0f312"
EXPECTED_PREVIOUS5_LF_SHA256 = "4bfdadac9ede616aef8dce3b2c2dc4ce68ae3aa337a805df7c2434f08c6efba4"
LEGACY_RELATIVE = "ci/w12/frozen-37.lf.sha256"
PREVIOUS_RELATIVE = "ci/w12/frozen-37.lf.v2.sha256"
PREVIOUS3_RELATIVE = "ci/w12/frozen-37.lf.v3.sha256"
PREVIOUS4_RELATIVE = "ci/w12/frozen-37.lf.v4.sha256"
PREVIOUS5_RELATIVE = "ci/w12/frozen-37.lf.v5.sha256"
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


def known_identity(
    path: Path,
    blob_bytes: bytes | None,
    expected_lf: str,
    label: str,
    violations: list[str],
) -> dict:
    try:
        data = path.read_bytes()
    except OSError as exc:
        violations.append(f"{label}_unreadable:{exc.__class__.__name__}")
        data = b""
    raw = sha256_bytes(data)
    lf = sha256_bytes(lf_normalized(data))
    blob_lf = None
    if blob_bytes is None:
        violations.append(f"{label}_blob_unreadable")
    else:
        blob_lf = sha256_bytes(lf_normalized(blob_bytes))
    blob_match = blob_lf == expected_lf
    worktree_match = lf == expected_lf
    if not blob_match:
        violations.append(f"{label}_blob_lf_mismatch")
    if not worktree_match:
        violations.append(f"{label}_worktree_content_mismatch")
    return {
        "raw": raw,
        "lf": lf,
        "blob_lf": blob_lf,
        "blob_match": blob_match,
        "worktree_match": worktree_match,
        "identity": blob_match and worktree_match,
    }


def verify(
    manifest_path: Path,
    legacy_path: Path,
    root: Path | None = None,
    legacy_blob_bytes: bytes | None = None,
    previous_path: Path | None = None,
    previous_blob_bytes: bytes | None = None,
    previous3_path: Path | None = None,
    previous3_blob_bytes: bytes | None = None,
    previous4_path: Path | None = None,
    previous4_blob_bytes: bytes | None = None,
    previous5_path: Path | None = None,
    previous5_blob_bytes: bytes | None = None,
) -> dict:
    root = Path.cwd() if root is None else Path(root)
    violations: list[str] = []

    manifest_entries = load_entries(manifest_path, violations)
    legacy_entries = load_entries(legacy_path, violations)
    manifest_index = index_entries(manifest_entries, "manifest", violations)
    legacy_index = index_entries(legacy_entries, "legacy", violations)

    previous_index: dict[str, str] = {}
    previous = None
    if previous_path is None:
        violations.append("previous_manifest_missing")
    else:
        previous_entries = load_entries(previous_path, violations)
        previous_index = index_entries(previous_entries, "previous", violations)
        previous = known_identity(
            previous_path, previous_blob_bytes, EXPECTED_PREVIOUS_LF_SHA256, "previous", violations
        )

    previous3_index: dict[str, str] = {}
    previous3 = None
    if previous3_path is None:
        violations.append("previous3_manifest_missing")
    else:
        previous3_entries = load_entries(previous3_path, violations)
        previous3_index = index_entries(previous3_entries, "previous3", violations)
        previous3 = known_identity(
            previous3_path,
            previous3_blob_bytes,
            EXPECTED_PREVIOUS3_LF_SHA256,
            "previous3",
            violations,
        )

    previous4_index: dict[str, str] = {}
    previous4 = None
    if previous4_path is None:
        violations.append("previous4_manifest_missing")
    else:
        previous4_entries = load_entries(previous4_path, violations)
        previous4_index = index_entries(previous4_entries, "previous4", violations)
        previous4 = known_identity(
            previous4_path,
            previous4_blob_bytes,
            EXPECTED_PREVIOUS4_LF_SHA256,
            "previous4",
            violations,
        )

    previous5_index: dict[str, str] = {}
    previous5 = None
    if previous5_path is None:
        violations.append("previous5_manifest_missing")
    else:
        previous5_entries = load_entries(previous5_path, violations)
        previous5_index = index_entries(previous5_entries, "previous5", violations)
        previous5 = known_identity(
            previous5_path,
            previous5_blob_bytes,
            EXPECTED_PREVIOUS5_LF_SHA256,
            "previous5",
            violations,
        )

    try:
        legacy_bytes = legacy_path.read_bytes()
    except OSError as exc:
        violations.append(f"legacy_unreadable:{exc.__class__.__name__}")
        legacy_bytes = b""
    legacy_raw = sha256_bytes(legacy_bytes)
    legacy_lf = sha256_bytes(lf_normalized(legacy_bytes))

    legacy_blob_lf = None
    if legacy_blob_bytes is None:
        violations.append("legacy_blob_unreadable")
    else:
        legacy_blob_lf = sha256_bytes(lf_normalized(legacy_blob_bytes))

    legacy_blob_match = legacy_blob_lf == EXPECTED_LEGACY_LF_SHA256
    legacy_worktree_lf_match = legacy_lf == EXPECTED_LEGACY_LF_SHA256
    legacy_worktree_crlf_match = legacy_raw == EXPECTED_LEGACY_CRLF_SHA256
    legacy_worktree_lf_raw_match = legacy_raw == EXPECTED_LEGACY_LF_SHA256
    legacy_content_equivalent = legacy_blob_lf is not None and legacy_blob_lf == legacy_lf

    if not legacy_blob_match:
        violations.append("legacy_blob_lf_mismatch")
    if not legacy_worktree_lf_match:
        violations.append("legacy_worktree_content_mismatch")
    if not (legacy_worktree_crlf_match or legacy_worktree_lf_raw_match):
        violations.append("legacy_worktree_original_mismatch")
    if not legacy_content_equivalent:
        violations.append("legacy_content_mismatch")

    legacy_identity = (
        legacy_blob_match
        and legacy_worktree_lf_match
        and (legacy_worktree_crlf_match or legacy_worktree_lf_raw_match)
        and legacy_content_equivalent
    )
    if legacy_worktree_crlf_match:
        legacy_source = "worktree-crlf"
    elif legacy_worktree_lf_raw_match:
        legacy_source = "worktree-lf"
    else:
        legacy_source = None

    manifest_paths = set(manifest_index)
    legacy_paths = set(legacy_index)
    previous_paths = set(previous_index)
    previous3_paths = set(previous3_index)
    previous4_paths = set(previous4_index)
    previous5_paths = set(previous5_index)
    legacy_path_sets_equal = manifest_paths == legacy_paths
    previous_path_sets_equal = manifest_paths == previous_paths
    previous3_path_sets_equal = manifest_paths == previous3_paths
    previous4_path_sets_equal = manifest_paths == previous4_paths
    previous5_path_sets_equal = manifest_paths == previous5_paths
    path_sets_equal = (
        legacy_path_sets_equal
        and previous_path_sets_equal
        and previous3_path_sets_equal
        and previous4_path_sets_equal
        and previous5_path_sets_equal
    )
    if not legacy_path_sets_equal:
        violations.append("legacy_path_set_mismatch")
    if not previous_path_sets_equal:
        violations.append("previous_path_set_mismatch")
    if not previous3_path_sets_equal:
        violations.append("previous3_path_set_mismatch")
    if not previous4_path_sets_equal:
        violations.append("previous4_path_set_mismatch")
    if not previous5_path_sets_equal:
        violations.append("previous5_path_set_mismatch")

    if DOM_FIXTURE not in manifest_index:
        violations.append("manifest_missing_dom_fixture")
    if CSS_TARGET not in manifest_index:
        violations.append("manifest_missing_css")
    for label, index in (
        ("legacy", legacy_index),
        ("previous", previous_index),
        ("previous3", previous3_index),
        ("previous4", previous4_index),
        ("previous5", previous5_index),
    ):
        if index and DOM_FIXTURE not in index:
            violations.append(f"{label}_missing_dom_fixture")
        if index and CSS_TARGET not in index:
            violations.append(f"{label}_missing_css")

    def compare_shared(other_index: dict[str, str], label: str) -> int:
        shared = sorted((manifest_paths & set(other_index)) - {DOM_FIXTURE, CSS_TARGET})
        matches = 0
        for path in shared:
            if other_index[path] == manifest_index[path]:
                matches += 1
            else:
                violations.append(f"{label}_shared_hash_mismatch:{path}")
        if len(shared) != EXPECTED_SHARED:
            violations.append(f"{label}_shared_path_count:{len(shared)}")
        return matches

    shared_matches = compare_shared(legacy_index, "legacy")
    previous_shared_matches = compare_shared(previous_index, "previous")
    previous3_shared_matches = compare_shared(previous3_index, "previous3")
    previous4_shared_matches = compare_shared(previous4_index, "previous4")
    previous5_shared_matches = compare_shared(previous5_index, "previous5")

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
    manifest_lf = (
        sha256_bytes(lf_normalized(manifest_path.read_bytes()))
        if manifest_path.exists()
        else None
    )
    result = {
        "status": "ok" if not violations else "failed",
        "files": len(manifest_entries),
        "expected_files": EXPECTED_FILES,
        "expected_shared": EXPECTED_SHARED,
        "legacy_files": len(legacy_entries),
        "previous_files": len(previous_index),
        "previous3_files": len(previous3_index),
        "previous4_files": len(previous4_index),
        "previous5_files": len(previous5_index),
        "legacy_identity_match": legacy_identity,
        "legacy_identity_sha256_raw": legacy_raw,
        "legacy_identity_sha256_lf": legacy_lf,
        "legacy_identity_source": legacy_source,
        "legacy_expected_crlf_sha256": EXPECTED_LEGACY_CRLF_SHA256,
        "legacy_expected_lf_sha256": EXPECTED_LEGACY_LF_SHA256,
        "legacy_worktree_crlf_match": legacy_worktree_crlf_match,
        "legacy_worktree_lf_raw_match": legacy_worktree_lf_raw_match,
        "legacy_worktree_content_match": legacy_worktree_lf_match,
        "legacy_blob_sha256_lf": legacy_blob_lf,
        "legacy_blob_lf_match": legacy_blob_match,
        "legacy_content_equivalent": legacy_content_equivalent,
        "legacy_identity_note": "git-blob-lf canonical; worktree crlf/lf forensic identity preserved",
        "previous_manifest": str(previous_path),
        "previous_manifest_sha256": previous["raw"] if previous else None,
        "previous_manifest_sha256_lf": previous["lf"] if previous else None,
        "previous_identity_sha256_lf": previous["blob_lf"] if previous else None,
        "previous_identity_expected_lf_sha256": EXPECTED_PREVIOUS_LF_SHA256,
        "previous_identity_match": previous["identity"] if previous else False,
        "previous_blob_lf_match": previous["blob_match"] if previous else False,
        "previous_worktree_content_match": previous["worktree_match"] if previous else False,
        "previous_shared_hash_matches": previous_shared_matches,
        "previous_shared_hash_expected": EXPECTED_SHARED,
        "previous_identity_note": "second CI run frozen identity; v2 manifest must remain unchanged",
        "previous3_manifest": str(previous3_path),
        "previous3_manifest_sha256": previous3["raw"] if previous3 else None,
        "previous3_manifest_sha256_lf": previous3["lf"] if previous3 else None,
        "previous3_identity_sha256_lf": previous3["blob_lf"] if previous3 else None,
        "previous3_identity_expected_lf_sha256": EXPECTED_PREVIOUS3_LF_SHA256,
        "previous3_identity_match": previous3["identity"] if previous3 else False,
        "previous3_blob_lf_match": previous3["blob_match"] if previous3 else False,
        "previous3_worktree_content_match": previous3["worktree_match"] if previous3 else False,
        "previous3_shared_hash_matches": previous3_shared_matches,
        "previous3_shared_hash_expected": EXPECTED_SHARED,
        "previous3_identity_note": "third CI run frozen identity; v3 manifest must remain unchanged",
        "previous4_manifest": str(previous4_path),
        "previous4_manifest_sha256": previous4["raw"] if previous4 else None,
        "previous4_manifest_sha256_lf": previous4["lf"] if previous4 else None,
        "previous4_identity_sha256_lf": previous4["blob_lf"] if previous4 else None,
        "previous4_identity_expected_lf_sha256": EXPECTED_PREVIOUS4_LF_SHA256,
        "previous4_identity_match": previous4["identity"] if previous4 else False,
        "previous4_blob_lf_match": previous4["blob_match"] if previous4 else False,
        "previous4_worktree_content_match": previous4["worktree_match"] if previous4 else False,
        "previous4_shared_hash_matches": previous4_shared_matches,
        "previous4_shared_hash_expected": EXPECTED_SHARED,
        "previous4_identity_note": "fourth CI run frozen identity; v4 manifest must remain unchanged",
        "previous5_manifest": str(previous5_path),
        "previous5_manifest_sha256": previous5["raw"] if previous5 else None,
        "previous5_manifest_sha256_lf": previous5["lf"] if previous5 else None,
        "previous5_identity_sha256_lf": previous5["blob_lf"] if previous5 else None,
        "previous5_identity_expected_lf_sha256": EXPECTED_PREVIOUS5_LF_SHA256,
        "previous5_identity_match": previous5["identity"] if previous5 else False,
        "previous5_blob_lf_match": previous5["blob_match"] if previous5 else False,
        "previous5_worktree_content_match": previous5["worktree_match"] if previous5 else False,
        "previous5_shared_hash_matches": previous5_shared_matches,
        "previous5_shared_hash_expected": EXPECTED_SHARED,
        "previous5_identity_note": "fifth CI run frozen identity; v5 manifest must remain unchanged",
        "legacy_path_sets_equal": legacy_path_sets_equal,
        "previous_path_sets_equal": previous_path_sets_equal,
        "previous3_path_sets_equal": previous3_path_sets_equal,
        "previous4_path_sets_equal": previous4_path_sets_equal,
        "previous5_path_sets_equal": previous5_path_sets_equal,
        "path_sets_equal": path_sets_equal,
        "unique_paths": len(manifest_paths),
        "shared_hash_matches": shared_matches,
        "shared_hash_expected": EXPECTED_SHARED,
        "dom_fixture": DOM_FIXTURE,
        "css_target": CSS_TARGET,
        "verified_files": verified_files,
        "normalization": "CRLF->LF",
        "hash": "SHA-256",
        "manifest": str(manifest_path),
        "manifest_sha256": manifest_raw,
        "manifest_sha256_lf": manifest_lf,
        "legacy_manifest": str(legacy_path),
        "legacy_manifest_sha256": legacy_raw,
        "workflow_present": (root / ".github/workflows/w12-full-regression.yml").exists(),
        "violations": violations,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="ci/w12/frozen-37.lf.v6.sha256")
    parser.add_argument("--previous-manifest", default="ci/w12/frozen-37.lf.v2.sha256")
    parser.add_argument("--previous3-manifest", default="ci/w12/frozen-37.lf.v3.sha256")
    parser.add_argument("--previous4-manifest", default="ci/w12/frozen-37.lf.v4.sha256")
    parser.add_argument("--previous5-manifest", default="ci/w12/frozen-37.lf.v5.sha256")
    parser.add_argument("--legacy-manifest", default="ci/w12/frozen-37.lf.sha256")
    args = parser.parse_args()
    root = Path.cwd()
    result = verify(
        Path(args.manifest),
        Path(args.legacy_manifest),
        root,
        read_git_blob(root, LEGACY_RELATIVE),
        Path(args.previous_manifest),
        read_git_blob(root, PREVIOUS_RELATIVE),
        Path(args.previous3_manifest),
        read_git_blob(root, PREVIOUS3_RELATIVE),
        Path(args.previous4_manifest),
        read_git_blob(root, PREVIOUS4_RELATIVE),
        Path(args.previous5_manifest),
        read_git_blob(root, PREVIOUS5_RELATIVE),
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())