import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_stage0.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import scripts.verify_stage0 as verify
HOME = Path.home()
USERNAME = HOME.name
HOSTNAME = __import__("socket").gethostname()

STATUS_TAGS = [
    "[实测]",
    "[文档依据·未实测]",
    "[需开发]",
    "[暂不可行]",
    "[待验证]",
]
ALLOWED_TAGS = set(STATUS_TAGS)
PLAN_SHA256 = {
    "朝廷式DSBot_Master_PRD_V1.0_已批准基线_五人团队版(1).docx": (
        "4370f8c4c908906349ef523155b767b5dcf905113df9ff32c29e119d465918ed"
    ),
    "朝廷式DSBot_最终讨论方案_完整详细版_V3.2_含GUI设计(1).docx": (
        "1c016a2d2a3b949da37d5670b9a303a52256bbea34d12356c955870a5b469e6b"
    ),
}
DELIVERABLES = [
    ROOT / "docs/reports/stage0-repository-baseline.md",
    ROOT / "docs/reports/stage0-dsbot-dsh-feasibility.md",
    ROOT / "docs/reports/stage0-local-environment.md",
    ROOT / "docs/plans/stage2-mvp-test-acceptance-plan.md",
    ROOT / "docs/reports/stage0-open-issues-risks.md",
]
REQUIRED_FILES = [
    "README.md",
    "AGENTS.md",
    ".gitignore",
    ".gitattributes",
    ".github/pull_request_template.md",
    "docs/reports/stage0-review-followup.md",
    "docs/reports/stage0-remote-integration.md",
    "docs/standards/git-collaboration.md",
    "docs/templates/sub-prd-template.md",
    "scripts/verify_stage0.py",
    "tests/test_stage0_artifacts.py",
    "evidence/stage0/README.md",
]
EVIDENCE_TAG_RE = re.compile(r"\[(实测|文档依据|需开发|暂不可行|待验证)[^\]]*\]")
IP_RE = re.compile(
    r"\b(?:10|100|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"
)
USER_PATH_RE = re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+", re.IGNORECASE)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
TEXT_SUFFIXES = {".md", ".py", ".json", ".txt", ".yml", ".yaml", ".toml"}


def git_status():
    try:
        completed = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        return completed.stdout if completed.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def run_script(*args, timeout=90):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def evidence_snapshot():
    directory = ROOT / "evidence" / "stage0"
    if not directory.is_dir():
        return {}
    snapshot = {}
    for path in sorted(directory.iterdir()):
        if path.is_file():
            snapshot[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def ssh_aliases():
    config = HOME / ".ssh" / "config"
    if not config.is_file():
        return []
    aliases = set()
    for line in config.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.match(r"\s*Host\s+(.+)", line, flags=re.IGNORECASE)
        if not match:
            continue
        for token in match.group(1).split():
            if token not in {"*", "?"} and not token.startswith("!"):
                aliases.add(token)
    return sorted(aliases, key=len, reverse=True)


def text_files_for_scan():
    return verify.text_files_for_scan(ROOT)


def markdown_files():
    files = [ROOT / "README.md", ROOT / "AGENTS.md"]
    files.extend(sorted((ROOT / "docs").rglob("*.md")))
    files.extend(sorted((ROOT / ".github").rglob("*.md")))
    return [path for path in files if path.is_file()]


class Stage0ArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence_before = evidence_snapshot()
        cls.status_before = git_status()
        cls.proc = run_script()
        cls.status_after = git_status()
        cls.evidence_after = evidence_snapshot()

    def test_default_run_exit_code(self):
        self.assertEqual(
            self.proc.returncode,
            0,
            msg=f"默认自检失败\nSTDOUT:\n{self.proc.stdout}\nSTDERR:\n{self.proc.stderr}",
        )

    def test_default_run_does_not_change_worktree(self):
        if self.status_before is None or self.status_after is None:
            self.skipTest("当前目录不是可用的 Git 工作区")
        self.assertEqual(
            self.status_before,
            self.status_after,
            msg="默认自检改变了工作区状态；验证脚本必须默认零写入",
        )

    def test_default_run_does_not_write_evidence(self):
        self.assertEqual(
            self.evidence_before,
            self.evidence_after,
            msg="默认自检写入了 evidence/stage0；应由 --output-dir 显式指定",
        )

    def test_explicit_output_dir_writes_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            before = git_status()
            proc = run_script("--output-dir", directory)
            after = git_status()
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"显式输出失败\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            output = Path(directory)
            self.assertTrue((output / "latest.json").is_file())
            self.assertTrue((output / "latest.md").is_file())
            self.assertTrue(list(output.glob("verification-*.json")))
            report = json.loads((output / "latest.json").read_text(encoding="utf-8"))
            self.assertEqual(report["result"], "PASS")
            self.assertTrue(all(item["ok"] for item in report["checks"]))
            if before is not None and after is not None:
                self.assertEqual(before, after, msg="显式输出到临时目录不应改变仓库状态")

    def test_output_is_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = run_script("--output-dir", directory)
            self.assertEqual(proc.returncode, 0)
            text = (Path(directory) / "latest.json").read_text(encoding="utf-8")
            self.assertNotIn(str(HOME), text)
            if len(USERNAME) >= 4:
                self.assertNotIn(USERNAME, text)
            if len(HOSTNAME) >= 4:
                self.assertNotIn(HOSTNAME, text)
            self.assertIsNone(IP_RE.search(text))
            self.assertIsNone(USER_PATH_RE.search(text))
            for alias in ssh_aliases():
                self.assertNotIn(alias, text)

    def test_required_files_exist(self):
        for relative in REQUIRED_FILES:
            with self.subTest(relative=relative):
                self.assertTrue((ROOT / relative).is_file(), f"{relative} 缺失")

    def test_plan_docx_sha256(self):
        for name, expected in PLAN_SHA256.items():
            path = ROOT / "Plan" / name
            with self.subTest(name=name):
                self.assertTrue(path.is_file())
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected)

    def test_deliverables_use_status_tags(self):
        for path in DELIVERABLES:
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertTrue(any(tag in text for tag in STATUS_TAGS), f"{path.name} 缺少证据标签")

    def test_risk_list_has_all_tags(self):
        text = (ROOT / "docs/reports/stage0-open-issues-risks.md").read_text(encoding="utf-8")
        for tag in STATUS_TAGS:
            self.assertIn(tag, text)

    def test_tag_syntax_is_standard(self):
        for path in markdown_files():
            text = path.read_text(encoding="utf-8")
            for match in EVIDENCE_TAG_RE.finditer(text):
                with self.subTest(path=str(path.relative_to(ROOT)), token=match.group(0)):
                    self.assertIn(match.group(0), ALLOWED_TAGS)
            self.assertNotIn("[安全约束]", text)

    def test_relative_links_resolve(self):
        for path in markdown_files():
            in_fence = False
            for line in path.read_text(encoding="utf-8").splitlines():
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
                    with self.subTest(path=str(path.relative_to(ROOT)), target=target):
                        self.assertTrue((path.parent / target).resolve().exists())

    def test_mvp_plan_has_scenarios_and_extensions(self):
        text = (ROOT / "docs/plans/stage2-mvp-test-acceptance-plan.md").read_text(encoding="utf-8")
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
        ]
        for token in required:
            self.assertIn(token, text)

    def test_sub_prd_template_fields(self):
        text = (ROOT / "docs/templates/sub-prd-template.md").read_text(encoding="utf-8")
        for token in ["CORE ID", "TaskRevision", "非目标", "验收", "证据", "准入检查"]:
            self.assertIn(token, text)

    def test_git_standards_handle_isolated_history(self):
        text = (ROOT / "docs/standards/git-collaboration.md").read_text(encoding="utf-8")
        for token in ["origin/main", "孤立", "fetch", "禁止", "PR"]:
            self.assertIn(token, text)
        self.assertIn("第 7 节", text)
        self.assertNotIn("第 9 节", text)

    def test_wsl_distro_name_redacted(self):
        text = (ROOT / "docs/reports/stage0-local-environment.md").read_text(encoding="utf-8")
        self.assertIn("名称已脱敏", text)
        self.assertIsNone(re.search(r"WSL[^\n]*`[^`]+` 发行版", text))

    def test_review_followup_documents_history_risk(self):
        text = (ROOT / "docs/reports/stage0-review-followup.md").read_text(encoding="utf-8")
        for token in ["历史", "敏感", "不可推送", "脱敏", "孤立"]:
            self.assertIn(token, text)

    def test_no_sensitive_strings_in_text_artifacts(self):
        patterns = []
        if str(HOME):
            patterns.append(re.compile(re.escape(str(HOME)), re.IGNORECASE))
        if len(USERNAME) >= 4:
            patterns.append(
                re.compile(
                    r"(?<![A-Za-z0-9])" + re.escape(USERNAME) + r"(?![A-Za-z0-9])",
                    re.IGNORECASE,
                )
            )
        if len(HOSTNAME) >= 4:
            patterns.append(
                re.compile(
                    r"(?<![A-Za-z0-9])" + re.escape(HOSTNAME) + r"(?![A-Za-z0-9])",
                    re.IGNORECASE,
                )
            )
        patterns.extend(re.compile(re.escape(alias), re.IGNORECASE) for alias in ssh_aliases())
        patterns.extend([IP_RE, USER_PATH_RE])
        patterns.extend(pattern for _, pattern in verify.SECRET_PATTERNS)
        for path in text_files_for_scan():
            text = path.read_text(encoding="utf-8", errors="replace")
            for pattern in patterns:
                with self.subTest(path=str(path.relative_to(ROOT)), pattern=pattern.pattern):
                    self.assertIsNone(pattern.search(text))

    def test_scan_range_includes_required_texts(self):
        scanned = {path.relative_to(ROOT).as_posix() for path in text_files_for_scan()}
        required = [
            "README.md",
            "AGENTS.md",
            ".gitignore",
            ".gitattributes",
            ".github/pull_request_template.md",
            "Plan/README.txt",
            "docs/reports/stage0-review-followup.md",
            "scripts/verify_stage0.py",
            "tests/test_stage0_artifacts.py",
            "evidence/stage0/README.md",
        ]
        for item in required:
            with self.subTest(item=item):
                self.assertIn(item, scanned)
        self.assertNotIn(".env", scanned)

    def test_secret_formats_detected_and_redacted(self):
        samples = [
            ("github_pat", "github" + "_pat_" + "A1" * 20),
            ("github_classic", "gh" + "p_" + "B2" * 18),
            ("aws_access_key", "AK" + "IA" + "C3" * 8),
            ("openai_key", "sk" + "-" + "D4" * 12),
            ("slack_token", "xox" + "b-" + "E5" * 8),
            ("bearer", "Bearer " + "F6" * 15),
            (
                "private_key",
                "-----BEGIN "
                + "RSA PRIVATE KEY"
                + "-----\n"
                + "MIIEexample"
                + "\n-----END "
                + "RSA PRIVATE KEY"
                + "-----",
            ),
        ]
        for name, sample in samples:
            with self.subTest(name=name):
                self.assertTrue(verify.sensitive_hit(sample), f"{name} 未被检测")
                redacted = verify.redact(sample)
                self.assertFalse(verify.sensitive_hit(redacted), f"{name} 脱敏后仍命中")
                self.assertNotIn(sample, redacted, f"{name} 未从输出中移除")
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    docs = root / "docs"
                    docs.mkdir()
                    (docs / "leak.md").write_text(sample, encoding="utf-8")
                    result = verify.check_secret_scan(root)
                    self.assertFalse(result["ok"], f"{name} 未使扫描检查失败")

    def test_broken_link_fixture_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text("[broken](missing.md)\n", encoding="utf-8")
            result = verify.check_relative_links(root)
            self.assertFalse(result["ok"])
            self.assertIn("missing.md", result["detail"])

    def test_invalid_tag_fixture_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docs = root / "docs"
            docs.mkdir()
            (docs / "sample.md").write_text("[实测+推断]\n", encoding="utf-8")
            result = verify.check_tag_syntax(root)
            self.assertFalse(result["ok"])
            self.assertIn("实测+推断", result["detail"])

    def test_tampered_docx_fixture_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = root / "Plan"
            plan.mkdir()
            for name in verify.PLAN_DOCX_SHA256:
                (plan / name).write_bytes(b"tampered")
            result = verify.check_plan_assets(root)
            self.assertFalse(result["ok"])
            self.assertIn("SHA-256", result["detail"])

    def test_secret_fixture_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docs = root / "docs"
            docs.mkdir()
            sample = "prefix " + "gh" + "p_" + "G7" * 18
            (docs / "leak.md").write_text(sample + "\n", encoding="utf-8")
            result = verify.check_secret_scan(root)
            self.assertFalse(result["ok"])
            self.assertIn("docs/leak.md", result["detail"])

    def test_negative_fixtures_do_not_change_worktree(self):
        before = git_status()
        if before is None:
            self.skipTest("当前目录不是可用的 Git 工作区")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text("[broken](missing.md)\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs" / "sample.md").write_text("[实测+推断]\n", encoding="utf-8")
            (root / "Plan").mkdir()
            for name in verify.PLAN_DOCX_SHA256:
                (root / "Plan" / name).write_bytes(b"tampered")
            verify.check_relative_links(root)
            verify.check_tag_syntax(root)
            verify.check_plan_assets(root)
            verify.check_secret_scan(root)
        self.assertEqual(before, git_status())

    def test_python_version_supported(self):
        self.assertGreaterEqual(sys.version_info, (3, 11))


if __name__ == "__main__":
    unittest.main(verbosity=2)