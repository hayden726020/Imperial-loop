from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
USERNAME = HOME.name
HOSTNAME = socket.gethostname()

STATUS_TAGS = [
    "[实测]",
    "[文档依据·未实测]",
    "[需开发]",
    "[暂不可行]",
    "[待验证]",
]
ALLOWED_TAGS = set(STATUS_TAGS)

PLAN_DOCX_SHA256 = {
    "朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx": (
        "4370f8c4c908906349ef523155b767b5dcf905113df9ff32c29e119d465918ed"
    ),
    "朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx": (
        "1c016a2d2a3b949da37d5670b9a303a52256bbea34d12356c955870a5b469e6b"
    ),
}

REQUIRED_DIRS = [
    "Plan",
    "docs/reports",
    "docs/plans",
    "docs/standards",
    "docs/templates",
    "scripts",
    "tests",
    "evidence/stage0",
    ".github",
]

REQUIRED_FILES = [
    "README.md",
    "AGENTS.md",
    ".gitignore",
    ".gitattributes",
    "docs/reports/stage0-repository-baseline.md",
    "docs/reports/stage0-dsbot-dsh-feasibility.md",
    "docs/reports/stage0-local-environment.md",
    "docs/reports/stage0-open-issues-risks.md",
    "docs/reports/stage0-review-followup.md",
    "docs/reports/stage0-remote-integration.md",
    "docs/plans/stage2-mvp-test-acceptance-plan.md",
    "docs/standards/git-collaboration.md",
    "docs/templates/sub-prd-template.md",
    ".github/pull_request_template.md",
    "scripts/verify_stage0.py",
    "tests/test_stage0_artifacts.py",
    "evidence/stage0/README.md",
]

DELIVERABLES = [
    "docs/reports/stage0-repository-baseline.md",
    "docs/reports/stage0-dsbot-dsh-feasibility.md",
    "docs/reports/stage0-local-environment.md",
    "docs/plans/stage2-mvp-test-acceptance-plan.md",
    "docs/reports/stage0-open-issues-risks.md",
]

DOC_RULES = {
    "docs/reports/stage0-repository-baseline.md": [
        "[实测]",
        "b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3",
        "origin/main",
        "README.md",
        "Plan",
        "孤立",
    ],
    "docs/reports/stage0-dsbot-dsh-feasibility.md": [
        "0.3.8",
        "primary-runtime/runtime.json",
        "[实测]",
        "[需开发]",
    ],
    "docs/reports/stage0-local-environment.md": [
        "0.169.0-alpha.11.1",
        "2.1.143",
        "exec",
        "--print",
        "许可矩阵",
        "[实测]",
    ],
    "docs/reports/stage0-open-issues-risks.md": STATUS_TAGS
    + ["R-01", "历史", "敏感", "不可推送"],
    "docs/plans/stage2-mvp-test-acceptance-plan.md": [
        "MVP-A",
        "MVP-B",
        "MVP-C",
        "NEG-12",
        "A-08",
        "B-03",
        "B-04",
        "完整回归",
        "无权限",
        "额度不足",
        "Worker 离线",
        "证据链",
        "不得",
    ],
    "docs/reports/stage0-review-followup.md": [
        "[实测]",
        "历史",
        "脱敏",
        "孤立",
        "不可推送",
    ],
    "docs/reports/stage0-remote-integration.md": [
        "[实测]",
        "b345cafca3cc1e8ec4bc7d94a273b79d8a4998e3",
        "README",
        "Plan",
        "推送",
    ],
    "docs/templates/sub-prd-template.md": [
        "CORE ID",
        "TaskRevision",
        "非目标",
        "验收",
        "证据",
    ],
    "docs/standards/git-collaboration.md": [
        "origin/main",
        "孤立",
        "fetch",
        "禁止",
        "PR",
    ],
    ".github/pull_request_template.md": [
        "无写副作用",
        "敏感",
        "验证",
        "未验证",
    ],
    "README.md": [
        "stage0-repository-baseline.md",
        "stage0-dsbot-dsh-feasibility.md",
        "stage0-local-environment.md",
        "stage2-mvp-test-acceptance-plan.md",
        "stage0-open-issues-risks.md",
        "stage0-review-followup.md",
        "stage0-remote-integration.md",
    ],
}

SCAN_DIRS = [".github", "docs", "scripts", "tests", "evidence", "control_plane/web"]
ROOT_TEXT_NAMES = {".gitignore", ".gitattributes", ".editorconfig"}
TEXT_SUFFIXES = {
    ".md",
    ".py",
    ".json",
    ".txt",
    ".yml",
    ".yaml",
    ".toml",
    ".ps1",
    ".cmd",
    ".cfg",
    ".ini",
    ".conf",
    ".js",
    ".css",
    ".html",
}
EVIDENCE_TAG_RE = re.compile(r"\[(实测|文档依据|需开发|暂不可行|待验证)[^\]]*\]")
NONSTANDARD_LITERALS = ["[安全约束]"]
IP_RE = re.compile(
    r"\b(?:10|100|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"
)
USER_PATH_RE = re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+", re.IGNORECASE)
NIX_HOME_RE = re.compile(r"/home/[A-Za-z0-9._-]+")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
PRIVATE_KEY_HEADER_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE (?:KEY|KEY BLOCK)-----", re.IGNORECASE
)
PRIVATE_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE (?:KEY|KEY BLOCK)-----.*?"
    r"-----END [A-Z0-9 ]*PRIVATE (?:KEY|KEY BLOCK)-----",
    re.IGNORECASE | re.DOTALL,
)
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{20,}")
SECRET_PATTERNS = [
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("github_token", re.compile(r"\bgh[opsur]_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("private_key", PRIVATE_KEY_HEADER_RE),
    ("bearer", BEARER_RE),
]

TOOL_SPECS = [
    ("git", ["git", "--version"]),
    ("node", ["node", "--version"]),
    ("npm", ["npm", "--version"]),
    ("python", [sys.executable, "--version"]),
    ("java", ["java", "-version"]),
    ("ssh", ["ssh", "-V"]),
    ("gh", None),
    ("docker", None),
    ("codex", None),
    ("claude", None),
    ("opencode", None),
    ("dsh", None),
]


def ssh_aliases() -> list[str]:
    config = HOME / ".ssh" / "config"
    aliases: set[str] = set()
    if not config.is_file():
        return []
    try:
        lines = config.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        match = re.match(r"\s*Host\s+(.+)", line, flags=re.IGNORECASE)
        if not match:
            continue
        for token in match.group(1).split():
            if token in {"*", "?"} or token.startswith("!"):
                continue
            aliases.add(token)
    return sorted(aliases, key=len, reverse=True)


SSH_ALIASES = ssh_aliases()


def redact(value: object) -> str:
    text = str(value)
    text = PRIVATE_KEY_BLOCK_RE.sub("<redacted-private-key>", text)
    text = PRIVATE_KEY_HEADER_RE.sub("<redacted-private-key>", text)
    text = BEARER_RE.sub("Bearer <redacted-token>", text)
    for name, pattern in SECRET_PATTERNS:
        if name in {"private_key", "bearer"}:
            continue
        text = pattern.sub("<redacted-token>", text)
    replacements: list[tuple[str, str]] = []
    if str(HOME):
        replacements.append((str(HOME), "<redacted-home>"))
    if USERNAME:
        replacements.append((USERNAME, "<redacted-user>"))
    if HOSTNAME:
        replacements.append((HOSTNAME, "<redacted-host>"))
    for alias in SSH_ALIASES:
        replacements.append((alias, "<redacted-ssh-alias>"))
    for source, marker in replacements:
        if source:
            text = re.sub(re.escape(source), marker, text, flags=re.IGNORECASE)
    text = USER_PATH_RE.sub("<redacted-user-path>", text)
    text = NIX_HOME_RE.sub("<redacted-user-path>", text)
    text = IP_RE.sub("<redacted-ip>", text)
    return text


def sensitive_hit(text: str) -> bool:
    for _, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            return True
    candidates: list[str] = []
    if str(HOME):
        candidates.append(str(HOME))
    if len(USERNAME) >= 4:
        candidates.append(USERNAME)
    candidates.extend(SSH_ALIASES)
    for candidate in candidates:
        if not candidate:
            continue
        pattern = re.compile(
            r"(?<![A-Za-z0-9])" + re.escape(candidate) + r"(?![A-Za-z0-9])",
            re.IGNORECASE,
        )
        if pattern.search(text):
            return True
    if IP_RE.search(text) or USER_PATH_RE.search(text) or NIX_HOME_RE.search(text):
        return True
    return False


def text_files_for_scan(root: Path = ROOT) -> list[Path]:
    files: set[Path] = set()
    for item in root.iterdir():
        if not item.is_file():
            continue
        name = item.name.lower()
        if name.startswith(".env"):
            continue
        if name in ROOT_TEXT_NAMES or item.suffix.lower() in TEXT_SUFFIXES:
            files.add(item)
    plan_readme = root / "Plan" / "README.txt"
    if plan_readme.is_file():
        files.add(plan_readme)
    for relative in SCAN_DIRS:
        path = root / relative
        if not path.is_dir():
            continue
        for item in path.rglob("*"):
            if item.is_file() and item.suffix.lower() in TEXT_SUFFIXES:
                if ".git" in item.parts or "__pycache__" in item.parts:
                    continue
                files.add(item)
    return sorted(files)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def check_required_files() -> dict:
    missing = [name for name in REQUIRED_FILES if not (ROOT / name).is_file()]
    return {
        "name": "required_files",
        "ok": not missing,
        "detail": "全部必需文件存在" if not missing else "缺失: " + ", ".join(missing),
    }


def check_required_dirs() -> dict:
    missing = [name for name in REQUIRED_DIRS if not (ROOT / name).is_dir()]
    return {
        "name": "required_directories",
        "ok": not missing,
        "detail": "全部必需目录存在" if not missing else "缺失: " + ", ".join(missing),
    }


def check_plan_assets(root: Path = ROOT) -> dict:
    problems: list[str] = []
    for name, expected in PLAN_DOCX_SHA256.items():
        path = root / "Plan" / name
        if not path.is_file():
            problems.append(f"缺少 {name}")
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            problems.append(f"{name} SHA-256 不匹配")
    return {
        "name": "plan_assets_sha256",
        "ok": not problems,
        "detail": "两份 DOCX 存在且 SHA-256 与批准基线记录一致"
        if not problems
        else "; ".join(problems),
    }


def check_doc_content() -> dict:
    problems: list[str] = []
    checked = 0
    for relative, needles in DOC_RULES.items():
        path = ROOT / relative
        if not path.is_file():
            problems.append(f"{relative} 不存在")
            continue
        text = read_text(path)
        checked += 1
        missing = [needle for needle in needles if needle not in text]
        if missing:
            problems.append(f"{relative} 缺少: {', '.join(missing)}")
    return {
        "name": "document_content",
        "ok": not problems,
        "detail": f"已检查 {checked} 份文档" if not problems else "; ".join(problems),
    }


def check_status_tags() -> dict:
    problems: list[str] = []
    for relative in DELIVERABLES:
        path = ROOT / relative
        if not path.is_file():
            problems.append(f"{relative} 不存在")
            continue
        text = read_text(path)
        if not any(tag in text for tag in STATUS_TAGS):
            problems.append(f"{relative} 未使用证据等级标签")
    risk_path = ROOT / "docs/reports/stage0-open-issues-risks.md"
    if risk_path.is_file():
        risk_text = read_text(risk_path)
        missing = [tag for tag in STATUS_TAGS if tag not in risk_text]
        if missing:
            problems.append("风险清单缺少标签: " + ", ".join(missing))
    review_path = ROOT / "docs/reports/stage0-review-followup.md"
    if review_path.is_file() and not any(tag in read_text(review_path) for tag in STATUS_TAGS):
        problems.append("审查修正记录未使用证据等级标签")
    return {
        "name": "status_tags",
        "ok": not problems,
        "detail": "交付物与风险清单使用标准证据标签"
        if not problems
        else "; ".join(problems),
    }


def check_tag_syntax(root: Path = ROOT) -> dict:
    problems: list[str] = []
    for path in text_files_for_scan(root):
        if path.suffix.lower() != ".md":
            continue
        text = read_text(path)
        for match in EVIDENCE_TAG_RE.finditer(text):
            token = match.group(0)
            if token not in ALLOWED_TAGS:
                problems.append(f"{path.relative_to(root).as_posix()} 使用非标准标签 {token}")
        for literal in NONSTANDARD_LITERALS:
            if literal in text:
                problems.append(f"{path.relative_to(root).as_posix()} 使用非标准标签 {literal}")
    return {
        "name": "tag_syntax",
        "ok": not problems,
        "detail": "未发现非标准证据标签" if not problems else "; ".join(problems[:10]),
    }


def check_mvp_plan() -> dict:
    path = ROOT / "docs/plans/stage2-mvp-test-acceptance-plan.md"
    if not path.is_file():
        return {"name": "mvp_plan_scenarios", "ok": False, "detail": "阶段 2 方案不存在"}
    text = read_text(path)
    required = [
        "MVP-A",
        "MVP-B",
        "MVP-C",
        "NEG-12",
        "A-08",
        "B-03",
        "B-04",
        "完整回归",
        "无权限",
        "额度不足",
        "Worker 离线",
        "证据链",
        "不得",
    ]
    missing = [item for item in required if item not in text]
    return {
        "name": "mvp_plan_scenarios",
        "ok": not missing,
        "detail": "A/B/C、NEG-12、A-08 与返工回归要素齐全"
        if not missing
        else "缺少: " + ", ".join(missing),
    }


def check_relative_links(root: Path = ROOT) -> dict:
    problems: list[str] = []
    files = [root / "README.md", root / "AGENTS.md"]
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        files.extend(sorted(docs_dir.rglob("*.md")))
    github_dir = root / ".github"
    if github_dir.is_dir():
        files.extend(sorted(github_dir.rglob("*.md")))
    for path in files:
        if not path.is_file():
            continue
        in_fence = False
        for line in read_text(path).splitlines():
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in LINK_RE.finditer(line):
                target = match.group(1).strip()
                if not target or target.startswith(("http://", "https://", "#", "mailto:", "data:")):
                    continue
                if target.startswith("<") and target.endswith(">"):
                    target = target[1:-1]
                target = target.split("#")[0].strip()
                if not target:
                    continue
                resolved = (path.parent / target).resolve()
                if not resolved.exists():
                    problems.append(f"{path.relative_to(root).as_posix()} -> {target}")
    return {
        "name": "relative_links",
        "ok": not problems,
        "detail": "本地相对链接均可解析" if not problems else "断链: " + "; ".join(problems[:10]),
    }


def check_secret_scan(root: Path = ROOT) -> dict:
    hits: list[str] = []
    files = text_files_for_scan(root)
    for path in files:
        if sensitive_hit(read_text(path)):
            hits.append(path.relative_to(root).as_posix())
    return {
        "name": "secret_scan",
        "ok": not hits,
        "detail": f"扫描 {len(files)} 份文本，未命中敏感性模式"
        if not hits
        else "疑似命中: " + ", ".join(sorted(set(hits))),
    }


def check_python_version() -> dict:
    ok = sys.version_info >= (3, 11)
    return {
        "name": "python_version",
        "ok": ok,
        "detail": f"{platform.python_version()}（要求 >= 3.11）",
    }


def run_command(command: list[str], timeout: float = 5.0, max_lines: int = 8) -> dict:
    if command and str(command[0]).lower().endswith((".cmd", ".bat")):
        command = ["cmd", "/c", *command]
    try:
        completed = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        lines = [
            line.strip()
            for line in (completed.stdout or completed.stderr or "").strip().splitlines()
            if line.strip()
        ]
        preview = redact(" | ".join(lines[:max_lines])[:800])
        return {"ok": True, "exit_code": completed.returncode, "output": preview}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "ok": False,
            "exit_code": None,
            "output": redact(f"{type(exc).__name__}: {exc}")[:800],
        }


def collect_environment() -> dict:
    result = {
        "platform": redact(platform.platform()),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "tools": {},
    }
    for name, command in TOOL_SPECS:
        executable = shutil.which(name)
        entry: dict = {
            "path": Path(executable).name if executable else None,
        }
        if command is None:
            entry["version"] = "未执行（只检查可执行文件是否存在）"
        elif executable is None:
            entry["version"] = "未找到"
        else:
            entry["version"] = run_command([executable, *command[1:]])
        result["tools"][name] = entry
    return result


def collect_git_state() -> dict:
    if not (ROOT / ".git").exists():
        return {"initialized": False, "detail": "当前目录不是 Git 仓库"}
    branch = run_command(["git", "branch", "--show-current"])
    head = run_command(["git", "log", "-1", "--format=%H %s"])
    status = run_command(["git", "status", "--porcelain"], max_lines=100)
    return {
        "initialized": True,
        "branch": redact(branch.get("output", "")),
        "head": redact(head.get("output", "")),
        "status": redact(status.get("output", "")),
        "commands": {"branch": branch, "head": head, "status": status},
    }


def write_outputs(report: dict, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = output_dir / f"verification-{stamp}.json"
    latest_json = output_dir / "latest.json"
    latest_md = output_dir / "latest.md"
    payload = redact(json.dumps(report, ensure_ascii=False, indent=2))
    json_path.write_text(payload + "\n", encoding="utf-8")
    latest_json.write_text(payload + "\n", encoding="utf-8")

    lines = [
        "# 阶段 0 自检结果",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 结果：**{report['result']}**",
        "",
        "## 检查项",
        "",
        "| 检查 | 结果 | 详情 |",
        "|---|---|---|",
    ]
    for item in report["checks"]:
        state = "PASS" if item["ok"] else "FAIL"
        detail = redact(str(item["detail"])).replace("|", "\\|")
        lines.append(f"| `{item['name']}` | {state} | {detail} |")
    lines.extend(["", "## 环境快照", "", "| 工具 | 可执行文件 | 版本 / 状态 |", "|---|---|---|"])
    for name, entry in report["environment"]["tools"].items():
        version = entry.get("version")
        if isinstance(version, dict):
            version_text = f"exit={version.get('exit_code')} {version.get('output', '')}"
        else:
            version_text = str(version)
        lines.append(
            f"| `{name}` | `{entry.get('path') or '未找到'}` | {redact(version_text).replace('|', '/')} |"
        )
    lines.extend(
        [
            "",
            "## Git 快照",
            "",
            f"```json\n{redact(json.dumps(report['git'], ensure_ascii=False, indent=2))}\n```",
            "",
            "## 说明",
            "",
            "本文件仅在显式指定 `--output-dir` 时生成；默认运行不写任何文件。",
            "环境快照只记录工具是否存在与版本，不执行模型调用，不产生费用。",
            "输出中的本机用户名、用户目录、主机名、SSH 别名与内网地址已脱敏。",
            "",
        ]
    )
    latest_md.write_text("\n".join(lines), encoding="utf-8")
    return json_path, latest_md


def main() -> int:
    parser = argparse.ArgumentParser(description="Imperial-loop 阶段 0 工件与环境自检（默认零写入）")
    parser.add_argument(
        "--output-dir",
        default=None,
        help="显式指定证据输出目录；省略时只打印结果，不写文件",
    )
    parser.add_argument("--quiet", action="store_true", help="只输出最终结果")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    checks = [
        check_required_files(),
        check_required_dirs(),
        check_plan_assets(),
        check_doc_content(),
        check_status_tags(),
        check_tag_syntax(),
        check_mvp_plan(),
        check_relative_links(),
        check_secret_scan(),
        check_python_version(),
    ]

    report = {
        "schema": 2,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "workspace": redact(str(ROOT)),
        "result": "PASS" if all(item["ok"] for item in checks) else "FAIL",
        "checks": checks,
        "environment": collect_environment(),
        "git": collect_git_state(),
    }

    output_paths: tuple[Path, Path] | None = None
    if args.output_dir:
        target = Path(args.output_dir).expanduser()
        if not target.is_absolute():
            target = (ROOT / target).resolve()
        output_paths = write_outputs(report, target)

    if not args.quiet:
        print("阶段 0 自检")
        for item in checks:
            state = "PASS" if item["ok"] else "FAIL"
            print(f"[{state}] {item['name']}: {redact(item['detail'])}")
        print(f"结果: {report['result']}")
        if output_paths:
            for path in output_paths:
                try:
                    shown = path.relative_to(ROOT)
                except ValueError:
                    shown = Path(redact(path))
                print(f"证据: {shown}")

    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())