"""Local multi-module Git/Worktree execution adapter (ST4-S2).

Read-only inspection, read-only merge cleanliness checks, controlled ``--no-ff``
merge, and bounded local module checks.  No network, no global git config, no
push/reset/clean, and never operates on the host repository.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
REF_RE = re.compile(r"^(?!-)[A-Za-z0-9._/-]{1,200}$")
RUN_REF_RE = re.compile(r"^[A-Za-z0-9._:/#-]{1,200}$")
MAX_OUTPUT_BYTES = 64 * 1024
DEFAULT_GIT_TIMEOUT = 60
MAX_MESSAGE_LENGTH = 200
_SECRET_PATTERNS = (
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bgh[opsur]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE (?:KEY|KEY BLOCK)-----", re.IGNORECASE),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}"),
)
_TRIVIAL_CONFLICT_LINE = re.compile(
    r"^\s+(?:base|our|their)\s+\d{6}\s+[0-9a-f]+\s+(.+)$"
)


class GitAdapterError(Exception):
    """Structured adapter failure; ``code`` is stable for assertions."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _host_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _common_dir(path: Path) -> Path | None:
    """Resolve ``git rev-parse --git-common-dir`` to an absolute directory.

    Linked worktrees of the same repository share one common ``.git`` directory,
    so comparing this value is the only reliable way to reject the host main
    worktree and every sibling linked worktree.
    """

    completed = _run(path, ["rev-parse", "--git-common-dir"])
    if completed.returncode != 0:
        return None
    raw = _text(completed).strip()
    if not raw:
        return None
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = path / candidate
    try:
        return candidate.resolve()
    except OSError:
        return None


def _forbidden_roots() -> tuple[Path, ...]:
    roots = [_host_root()]
    try:
        current = Path.cwd().resolve()
    except OSError:
        current = None
    if current is not None and current not in roots:
        roots.append(current)
    return tuple(roots)


def _forbidden_common_dirs() -> set[str]:
    dirs: set[str] = set()
    for root in _forbidden_roots():
        if not root.exists() or not root.is_dir():
            continue
        common = _common_dir(root)
        if common is not None:
            dirs.add(os.path.normcase(str(common)))
    return dirs


def _run(repo: Path, args: list[str], *, timeout: int = DEFAULT_GIT_TIMEOUT):
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(repo),
            shell=False,
            capture_output=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise GitAdapterError("git_unavailable", "git executable is missing") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitAdapterError("timeout", "git command timed out") from exc


def _text(completed) -> str:
    return (completed.stdout or b"").decode("utf-8", "replace")


def _error_text(completed) -> str:
    return (completed.stderr or b"").decode("utf-8", "replace").strip()


def _run_ok(repo: Path, args: list[str], *, timeout: int = DEFAULT_GIT_TIMEOUT) -> str:
    completed = _run(repo, args, timeout=timeout)
    if completed.returncode != 0:
        raise GitAdapterError(
            "check_failed",
            f"git {' '.join(args)} failed",
            {"stderr": _error_text(completed)},
        )
    return _text(completed)


def _validate_repo(repo_path) -> Path:
    path = Path(repo_path)
    if not path.is_absolute():
        raise GitAdapterError("invalid_repo_path", "repo_path must be absolute")
    if not path.exists() or not path.is_dir():
        raise GitAdapterError("invalid_repo_path", "repo_path must be an existing directory")
    resolved = path.resolve()
    completed = _run(resolved, ["rev-parse", "--show-toplevel"])
    if completed.returncode != 0:
        raise GitAdapterError("invalid_repo_path", "repo_path is not a git repository")
    top = Path(_text(completed).strip())
    try:
        top = top.resolve()
    except OSError as exc:
        raise GitAdapterError("invalid_repo_path", "repo top-level cannot be resolved") from exc
    if os.path.normcase(str(top)) != os.path.normcase(str(resolved)):
        raise GitAdapterError("invalid_repo_path", "repo_path is not the git top-level")
    for root in _forbidden_roots():
        if _is_within(resolved, root):
            raise GitAdapterError(
                "forbidden_repo", "adapter must not operate on the host repository"
            )
    target_common = _common_dir(resolved)
    if target_common is not None and os.path.normcase(
        str(target_common)
    ) in _forbidden_common_dirs():
        raise GitAdapterError(
            "forbidden_repo",
            "adapter must not operate on a repository sharing the host git-common-dir",
        )
    return resolved


def _validate_ref(value, field: str = "ref") -> str:
    if not isinstance(value, str):
        raise GitAdapterError("invalid_ref", f"{field} must be a string")
    if (
        not REF_RE.fullmatch(value)
        or value.startswith("/")
        or value.endswith("/")
        or "//" in value
        or ".." in value
    ):
        raise GitAdapterError("invalid_ref", f"{field} is invalid")
    return value


def _validate_branch(value, repo: Path | None = None) -> str:
    branch = _validate_ref(value, "branch")
    cwd = repo if repo is not None else Path(tempfile.gettempdir())
    completed = _run(cwd, ["check-ref-format", "--branch", branch])
    if completed.returncode != 0:
        raise GitAdapterError("invalid_branch", "branch fails check-ref-format")
    return branch


def _resolve_commit(repo: Path, ref: str) -> str:
    out = _run_ok(repo, ["rev-parse", "--verify", f"{ref}^{{commit}}"])
    sha = out.strip()
    if not SHA40_RE.fullmatch(sha):
        raise GitAdapterError("check_failed", "git rev-parse did not return a 40-hex sha")
    return sha


def _status(repo: Path) -> str:
    return _run_ok(repo, ["status", "--porcelain", "--"])


def _normalize_path(value: str) -> str:
    path = value.strip().replace("\\", "/")
    if (
        not path
        or path.startswith("/")
        or re.match(r"^[A-Za-z]:", path)
        or ".." in path.split("/")
        or any(part in {"", "."} for part in path.split("/"))
        or any(part.lower() == "plan" for part in path.split("/"))
    ):
        raise GitAdapterError("invalid_changed_file", "diff contains an unsafe path")
    return path


def _host_status() -> str:
    root = _host_root()
    completed = _run(root, ["status", "--porcelain", "--"])
    if completed.returncode != 0:
        return ""
    return _text(completed)


def inspect_delivery_diff(repo_path, base_ref, head_ref) -> dict:
    repo = _validate_repo(repo_path)
    _validate_ref(base_ref, "base_ref")
    _validate_ref(head_ref, "head_ref")
    base_sha = _resolve_commit(repo, base_ref)
    head_sha = _resolve_commit(repo, head_ref)
    if base_sha == head_sha:
        raise GitAdapterError("empty_diff", "base and head are the same commit")
    diff = _run(repo, ["diff", "--name-only", "-z", base_sha, head_sha, "--"])
    if diff.returncode != 0:
        raise GitAdapterError(
            "check_failed", "git diff failed", {"stderr": _error_text(diff)}
        )
    raw_paths = [
        item.decode("utf-8", "replace") for item in (diff.stdout or b"").split(b"\0")
    ]
    changed_files = sorted(
        {_normalize_path(item) for item in raw_paths if item.strip()}
    )
    if not changed_files:
        raise GitAdapterError("empty_diff", "diff has no changed files")
    shortstat = _run_ok(
        repo, ["diff", "--shortstat", base_sha, head_sha, "--"]
    ).strip()
    summary = f"{len(changed_files)} files changed; {shortstat or 'no line changes'}"
    digest = hashlib.sha256(
        (
            f"{base_sha}\n{head_sha}\n"
            + "\n".join(changed_files)
            + f"\n{shortstat}"
        ).encode("utf-8")
    ).hexdigest()
    return {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "changed_files": changed_files,
        "diff_summary": summary,
        "diff_sha256": digest,
    }


def _merge_tree_supported(repo: Path) -> bool:
    completed = _run(repo, ["merge-tree", "-h"])
    text = (_text(completed) + _error_text(completed)).lower()
    return "--write-tree" in text


def _parse_trivial_conflicts(text: str) -> list[str]:
    paths: set[str] = set()
    for line in text.splitlines():
        match = _TRIVIAL_CONFLICT_LINE.match(line)
        if match:
            paths.add(_normalize_path(match.group(1)))
    return sorted(paths)


def check_merge_clean(repo_path, target_branch, head_ref) -> dict:
    repo = _validate_repo(repo_path)
    _validate_branch(target_branch, repo)
    _validate_ref(head_ref, "head_ref")
    target_sha = _resolve_commit(repo, target_branch)
    head_sha = _resolve_commit(repo, head_ref)
    base = _run(repo, ["merge-base", target_sha, head_sha])
    if base.returncode != 0 or not _text(base).strip():
        raise GitAdapterError("unrelated_histories", "commits have no common ancestor")
    merge_base = _text(base).strip()
    before = _status(repo)
    if _merge_tree_supported(repo):
        completed = _run(
            repo,
            [
                "merge-tree",
                "--write-tree",
                "--name-only",
                "--no-messages",
                target_sha,
                head_sha,
            ],
        )
        lines = [line.strip() for line in _text(completed).splitlines() if line.strip()]
        if completed.returncode == 0:
            if len(lines) != 1 or not SHA40_RE.fullmatch(lines[0]):
                raise GitAdapterError(
                    "check_failed", "merge-tree clean output has an unexpected shape"
                )
            clean = True
            conflict_files: list[str] = []
        elif completed.returncode == 1:
            if not lines or not SHA40_RE.fullmatch(lines[0]):
                raise GitAdapterError(
                    "check_failed", "merge-tree conflict output is missing its tree oid"
                )
            conflict_files = [
                _normalize_path(line)
                for line in lines[1:]
                if line and not SHA40_RE.fullmatch(line)
            ]
            if not conflict_files:
                raise GitAdapterError(
                    "check_failed", "merge-tree reported a conflict without paths"
                )
            clean = False
        else:
            raise GitAdapterError(
                "check_failed",
                "merge-tree failed",
                {"stderr": _error_text(completed)},
            )
        method = "merge-tree-write-tree"
    else:
        completed = _run(
            repo, ["merge-tree", "--trivial-merge", merge_base, target_sha, head_sha]
        )
        text = _text(completed) + _error_text(completed)
        conflict_files = _parse_trivial_conflicts(text)
        if conflict_files or "changed in both" in text or "CONFLICT" in text:
            if not conflict_files:
                raise GitAdapterError(
                    "check_failed", "trivial merge reported a conflict without paths"
                )
            clean = False
        else:
            clean = True
            conflict_files = []
        method = "merge-tree-trivial"
    after = _status(repo)
    if after != before:
        raise GitAdapterError("worktree_mutated", "read-only merge check changed the worktree")
    return {
        "clean": clean,
        "conflict_files": conflict_files,
        "target_sha": target_sha,
        "head_sha": head_sha,
        "method": method,
    }


def _validate_message(value) -> str:
    if not isinstance(value, str):
        raise GitAdapterError("invalid_message", "message must be a string")
    text = value.strip()
    if not 1 <= len(text) <= MAX_MESSAGE_LENGTH or any(
        ord(char) < 32 for char in text
    ):
        raise GitAdapterError("invalid_message", "message is invalid")
    return text


def execute_controlled_merge(
    repo_path,
    target_branch,
    head_ref,
    *,
    expected_base_sha,
    message,
) -> dict:
    repo = _validate_repo(repo_path)
    _validate_branch(target_branch, repo)
    _validate_ref(head_ref, "head_ref")
    message = _validate_message(message)
    if not isinstance(expected_base_sha, str) or not SHA40_RE.fullmatch(
        expected_base_sha
    ):
        raise GitAdapterError("base_sha_drift", "expected_base_sha is invalid")
    current = _run(repo, ["symbolic-ref", "--short", "HEAD"])
    if current.returncode != 0 or _text(current).strip() != target_branch:
        raise GitAdapterError(
            "not_on_target_branch", "target branch is not checked out"
        )
    target_head = _resolve_commit(repo, "HEAD")
    if target_head != expected_base_sha:
        raise GitAdapterError("base_sha_drift", "target branch has moved")
    if _status(repo):
        raise GitAdapterError("dirty_worktree", "worktree must be clean")
    name = _run(repo, ["config", "--local", "--get", "user.name"])
    email = _run(repo, ["config", "--local", "--get", "user.email"])
    if name.returncode != 0 or email.returncode != 0:
        raise GitAdapterError("identity_missing", "local git identity is required")
    cleanliness = check_merge_clean(repo, target_branch, head_ref)
    if not cleanliness["clean"]:
        raise GitAdapterError(
            "merge_conflict",
            "merge would conflict",
            {"conflict_files": cleanliness["conflict_files"]},
        )
    head_sha = _resolve_commit(repo, head_ref)
    completed = _run(
        repo, ["merge", "--no-ff", "--no-edit", "-m", message, head_sha], timeout=120
    )
    if completed.returncode != 0:
        merge_head = _run(repo, ["rev-parse", "--verify", "MERGE_HEAD"])
        if merge_head.returncode == 0:
            abort = _run(repo, ["merge", "--abort"])
            if abort.returncode != 0 or _status(repo):
                raise GitAdapterError(
                    "merge_restore_failed", "merge abort left a dirty worktree"
                )
        raise GitAdapterError(
            "merge_failed" if merge_head.returncode != 0 else "merge_conflict",
            "git merge failed",
            {"stderr": _error_text(completed)},
        )
    merge_sha = _resolve_commit(repo, "HEAD")
    if merge_sha in {expected_base_sha, head_sha}:
        raise GitAdapterError("merge_failed", "merge did not create a merge commit")
    return {
        "merge_sha": merge_sha,
        "target_branch": target_branch,
        "base_sha": expected_base_sha,
        "head_sha": head_sha,
    }


def _validate_argv(argv) -> list[str]:
    if not isinstance(argv, list) or not argv:
        raise GitAdapterError("invalid_argv", "argv must be a non-empty list")
    for item in argv:
        if not isinstance(item, str) or not item or "\0" in item:
            raise GitAdapterError("invalid_argv", "argv items must be non-empty strings")
    return list(argv)


def _redact(value: str) -> str:
    redacted = value
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub("<redacted>", redacted)
    return redacted


def run_local_module_check(repo_path, argv, *, timeout_seconds) -> dict:
    repo = _validate_repo(repo_path)
    arguments = _validate_argv(argv)
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, int)
        or not 1 <= timeout_seconds <= 600
    ):
        raise GitAdapterError("invalid_timeout", "timeout_seconds must be 1..600")
    started = time.monotonic()
    timed_out = False
    try:
        completed = subprocess.run(
            arguments,
            cwd=str(repo),
            shell=False,
            capture_output=True,
            timeout=timeout_seconds,
        )
        exit_code = completed.returncode
        raw_output = (completed.stdout or b"") + (completed.stderr or b"")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = -1
        raw_output = (exc.stdout or b"") + (exc.stderr or b"")
    except FileNotFoundError as exc:
        raise GitAdapterError("check_failed", "local check executable is missing") from exc
    truncated = len(raw_output) > MAX_OUTPUT_BYTES
    clipped = raw_output[:MAX_OUTPUT_BYTES]
    output = _redact(clipped.decode("utf-8", "replace"))
    digest = hashlib.sha256(
        (
            f"{exit_code}\n{int(timed_out)}\n{int(truncated)}\n{output}"
        ).encode("utf-8")
    ).hexdigest()
    return {
        "exit_code": exit_code,
        "timed_out": timed_out,
        "truncated": truncated,
        "output_summary": output,
        "evidence_sha256": digest,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }


def ci_check_payload(result: dict, *, check_name, head_sha, run_ref) -> dict:
    """Map ``run_local_module_check`` output onto a CI registration payload."""

    if not isinstance(check_name, str) or not 1 <= len(check_name) <= 64:
        raise GitAdapterError("invalid_argv", "check_name is invalid")
    if not isinstance(head_sha, str) or not SHA40_RE.fullmatch(head_sha):
        raise GitAdapterError("invalid_ref", "head_sha is invalid")
    if not isinstance(run_ref, str) or not RUN_REF_RE.fullmatch(run_ref):
        raise GitAdapterError("invalid_argv", "run_ref is invalid")
    exit_code = result.get("exit_code")
    if result.get("timed_out") or exit_code == -1:
        mapped_exit = 124
        status = "failed"
    elif exit_code == 0:
        mapped_exit = 0
        status = "passed"
    elif isinstance(exit_code, int) and 1 <= exit_code <= 255:
        mapped_exit = exit_code
        status = "failed"
    else:
        raise GitAdapterError("invalid_exit_code", "exit_code cannot be mapped")
    return {
        "head_sha": head_sha,
        "check_name": check_name,
        "status": status,
        "exit_code": mapped_exit,
        "evidence_sha256": result["evidence_sha256"],
        "run_ref": run_ref,
    }