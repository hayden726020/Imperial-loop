"""ADR-08 §6 五类外部边界可替换接口契约 TDD 验收测试。

覆盖 P1-ADR08-BND-POS-01（两组独立 5 类合规实现静态装配 + AST 架构合规扫描）、
P1-ADR08-BND-NEG-01（不合规适配器启动阻断 + 运行期热改拒绝）、
P1-ADR08-BND-NEG-02（未鉴权工具绕过拒绝 + 未激活/篡改 Skill 拒绝，审计落盘）。

全部临时库用 tempfile.TemporaryDirectory 隔离，零仓库写入。
"""
from __future__ import annotations

import ast
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import MappingProxyType

from control_plane.adapters.boundaries import (
    AdapterRegistry,
    AuthorizedToolCall,
    CancelTerminationReceipt,
    ExecutorAdapterProtocol,
    ExecutorCapabilityDescriptor,
    GitCiAdapterProtocol,
    GuardedToolMcpGateway,
    LedgerSkillProvider,
    LocalDeterministicExecutorAdapter,
    LocalGitCiAdapter,
    ModelClientProtocol,
    ModelCompletionReceipt,
    SkillProviderProtocol,
    SkillSafetyReport,
    StartupIntegrityError,
    ToolCallResult,
    ToolMcpGatewayProtocol,
    ToolSpec,
    TurnHandle,
    UsageReceipt,
    VerifiedSkillBundle,
    build_adapter_registry,
    build_default_adapter_registry,
)
from control_plane.api import create_app
from control_plane.db import Database
from control_plane.knowledge import _content_hash
from control_plane.service import (
    DomainError,
    LedgerService,
    sign_execution_token,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_TS = "2026-12-03T00:00:00+00:00"


# ----------------------------------------------------------------------
# 组 B：契约测试替身实现（与默认实现完全独立的第二组 5 类合规实现）
# ----------------------------------------------------------------------
class _StubExecutor:
    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        return ExecutorCapabilityDescriptor(
            executor_kind="stub",
            bound_enforcement_mode="deterministic_local",
            supports_cancel=True,
            supports_usage_actual=False,
            supports_usage_estimated=True,
        )

    def start_turn(self, req) -> TurnHandle:
        return TurnHandle(turn_id="TURN-stub", executor_kind="stub", project_id=req.project_id)

    def cancel_turn(self, handle) -> CancelTerminationReceipt:
        return CancelTerminationReceipt(turn_id=handle.turn_id, terminated=True)

    def collect_usage(self, handle) -> UsageReceipt:
        return UsageReceipt(turn_id=handle.turn_id, usage_kind="unknown")


class _StubToolGateway:
    def list_tools(self, scope: str) -> list[ToolSpec]:
        return [ToolSpec(name="stub", description="stub tool")]

    def invoke_tool(self, call: AuthorizedToolCall) -> ToolCallResult:
        return ToolCallResult(tool_name=call.tool_name, ok=True, output={})


class _StubSkillProvider:
    def resolve_verified_skill(self, project_id, skill_key, version_no) -> VerifiedSkillBundle:
        return VerifiedSkillBundle(
            project_id=project_id,
            skill_key=skill_key,
            version_no=version_no or 1,
            instruction="stub",
            content_sha256="0" * 64,
            risk_level="low",
        )

    def validate_skill_safety(self, candidate) -> SkillSafetyReport:
        return SkillSafetyReport(safe=True)


class _StubGitCi:
    def inspect_delivery_diff(self, repo_path, base_ref, head_ref) -> dict:
        return {}

    def check_merge_clean(self, repo_path, target_branch, head_ref) -> dict:
        return {"clean": True, "conflict_files": []}

    def execute_controlled_merge(self, repo_path, target_branch, head_ref, *, expected_base_sha, message) -> dict:
        return {}

    def run_or_fetch_ci_checks(self, repo_path, argv, *, timeout_seconds) -> list[dict]:
        return []

    def inspect_branch_protection(self, repo_path, branch) -> dict:
        return {"supported": False, "verified": False}


class _StubModelClient:
    def complete(self, req) -> ModelCompletionReceipt:
        return ModelCompletionReceipt(
            reservation_id=req.reservation_id, usage_kind="unknown", output=""
        )

    def health_check(self) -> dict:
        return {"status": "ok"}


class _MissingCancelExecutor:
    """故意缺失 cancel_turn：不满足 ExecutorAdapterProtocol。"""

    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        return ExecutorCapabilityDescriptor(
            executor_kind="broken",
            bound_enforcement_mode="unenforceable",
            supports_cancel=False,
            supports_usage_actual=False,
            supports_usage_estimated=False,
        )

    def start_turn(self, req) -> TurnHandle:
        return TurnHandle(turn_id="T", executor_kind="broken", project_id=req.project_id)

    def collect_usage(self, handle) -> UsageReceipt:
        return UsageReceipt(turn_id=handle.turn_id, usage_kind="unknown")


class _WrongSignatureExecutor:
    """同名 cancel_turn 但缺必需位置参数：应被签名校验阻断。"""

    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        return ExecutorCapabilityDescriptor(
            executor_kind="wrong_signature",
            bound_enforcement_mode="deterministic_local",
            supports_cancel=True,
            supports_usage_actual=False,
            supports_usage_estimated=True,
        )

    def start_turn(self, req) -> TurnHandle:
        return TurnHandle(
            turn_id="T-WRONG", executor_kind="wrong_signature", project_id=req.project_id
        )

    def cancel_turn(self) -> CancelTerminationReceipt:
        return CancelTerminationReceipt(turn_id="T-WRONG", terminated=True)

    def collect_usage(self, handle) -> UsageReceipt:
        return UsageReceipt(turn_id=handle.turn_id, usage_kind="unknown")


def _scan_architecture(root: Path) -> dict:
    protocols: set[tuple[str, str]] = set()
    abc_violations: list[tuple[str, str]] = []
    plugin_violations: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    name = ast.unparse(base)
                    if name == "Protocol" or name.endswith(".Protocol"):
                        protocols.add((rel, node.name))
                    if name == "ABC" or name.endswith(".ABC"):
                        abc_violations.append((rel, node.name))
            if isinstance(node, ast.Attribute) and node.attr == "entry_points":
                plugin_violations.append((rel, node.attr))
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
            ):
                plugin_violations.append((rel, "import_module"))
    return {
        "protocols": protocols,
        "abc": abc_violations,
        "plugins": plugin_violations,
    }


class Phase1Adr08BoundariesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-adr08-bnd-", ignore_cleanup_errors=True
        )
        self.base = Path(self._tmp.name)
        self._seq = 0

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_db(self, name: str) -> tuple[Database, Path]:
        db_path = self.base / f"{name}.db"
        db = Database(f"sqlite:///{db_path.as_posix()}")
        db.migrate()
        return db, db_path

    def _seed_skills(self, db_path: Path, skills: list[tuple]) -> None:
        """skills: [(skill_id, skill_key, status, instruction, content_sha256|None)]。"""
        statements = [
            "INSERT INTO agent_identities (id, name, kind, role, created_at, updated_at) "
            f"VALUES ('AGT-owner', 'Owner', 'human', 'owner', '{_TS}', '{_TS}');",
            "INSERT INTO projects (id, name, description, status, created_at, updated_at, version) "
            f"VALUES ('PRJ-bnd', 'Boundary Project', 'adr08', 'active', '{_TS}', '{_TS}', 1);",
        ]
        for skill_id, skill_key, status, instruction, content_sha in skills:
            summary = f"{skill_key} summary"
            name = f"{skill_key} name"
            digest = content_sha if content_sha is not None else _content_hash(instruction)
            statements.append(
                "INSERT INTO skills (id, project_id, skill_key, name, summary, status, "
                "current_version_no, created_by, created_at, updated_at, version) "
                f"VALUES ('{skill_id}', 'PRJ-bnd', '{skill_key}', '{name}', '{summary}', "
                f"'{status}', 1, 'AGT-owner', '{_TS}', '{_TS}', 1);"
            )
            statements.append(
                "INSERT INTO skill_versions (id, project_id, skill_id, version_no, instruction, "
                "risk_level, content_sha256, change_reason, created_by, created_at) "
                f"VALUES ('{skill_id}-V1', 'PRJ-bnd', '{skill_id}', 1, '{instruction}', 'low', "
                f"'{digest}', 'initial version', 'AGT-owner', '{_TS}');"
            )
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA busy_timeout=15000")
        try:
            conn.executescript("\n".join(statements))
            conn.commit()
        finally:
            conn.close()

    def _raw_registry(self, **overrides) -> AdapterRegistry:
        raw = object.__new__(AdapterRegistry)
        values = {
            "executors": MappingProxyType({"stub": _StubExecutor()}),
            "tool_mcp": _StubToolGateway(),
            "skills": _StubSkillProvider(),
            "git_ci": _StubGitCi(),
            "model_clients": MappingProxyType({"stub": _StubModelClient()}),
        }
        values.update(overrides)
        for name, value in values.items():
            object.__setattr__(raw, name, value)
        object.__setattr__(raw, "_frozen", True)
        return raw

    def _assert_startup_blocked(self, registry) -> None:
        self._seq += 1
        db_path = self.base / f"blocked-{self._seq}.db"
        with self.assertRaises(StartupIntegrityError) as ctx:
            create_app(f"sqlite:///{db_path.as_posix()}", adapters=registry)
        self.assertEqual(ctx.exception.code, "invalid_adapter_contract")
        self.assertTrue(db_path.exists())
        db_path.unlink()
        for suffix in ("-wal", "-shm"):
            sidecar = db_path.with_name(db_path.name + suffix)
            if sidecar.exists():
                sidecar.unlink()

    def test_p1_adr08_bnd_pos_01_static_assembly_and_architecture_scan(self) -> None:
        db, _db_path = self._make_db("pos")
        try:
            service = LedgerService(db)
            default_reg = build_default_adapter_registry(service)
            self.assertIsInstance(default_reg, AdapterRegistry)
            self.assertIsInstance(default_reg.tool_mcp, ToolMcpGatewayProtocol)
            self.assertIsInstance(default_reg.skills, SkillProviderProtocol)
            self.assertIsInstance(default_reg.git_ci, GitCiAdapterProtocol)
            self.assertTrue(default_reg.executors)
            for executor in default_reg.executors.values():
                self.assertIsInstance(executor, ExecutorAdapterProtocol)
            self.assertTrue(default_reg.model_clients)
            for client in default_reg.model_clients.values():
                self.assertIsInstance(client, ModelClientProtocol)

            stub_reg = build_adapter_registry(
                executors={"stub": _StubExecutor()},
                tool_mcp=_StubToolGateway(),
                skills=_StubSkillProvider(),
                git_ci=_StubGitCi(),
                model_clients={"stub": _StubModelClient()},
            )
            self.assertIsInstance(stub_reg, AdapterRegistry)

            app_default = create_app(
                f"sqlite:///{(self.base / 'app-default.db').as_posix()}"
            )
            try:
                self.assertIsInstance(app_default.state.adapters, AdapterRegistry)
            finally:
                app_default.state.database.dispose()

            app_stub = create_app(
                f"sqlite:///{(self.base / 'app-stub.db').as_posix()}",
                adapters=stub_reg,
            )
            try:
                self.assertIs(app_stub.state.adapters, stub_reg)
            finally:
                app_stub.state.database.dispose()

            scan = _scan_architecture(_REPO_ROOT / "control_plane")
            self.assertEqual(
                scan["protocols"],
                {
                    ("adapters/base.py", "HostAdapter"),
                    ("adapters/boundaries.py", "ExecutorAdapterProtocol"),
                    ("adapters/boundaries.py", "ToolMcpGatewayProtocol"),
                    ("adapters/boundaries.py", "SkillProviderProtocol"),
                    ("adapters/boundaries.py", "GitCiAdapterProtocol"),
                    ("adapters/boundaries.py", "ModelClientProtocol"),
                },
            )
            self.assertEqual(scan["abc"], [])
            self.assertEqual(scan["plugins"], [])
        finally:
            db.dispose()

    def test_p1_adr08_bnd_neg_01_invalid_contract_and_runtime_mutation(self) -> None:
        with self.assertRaises(StartupIntegrityError) as ctx:
            build_adapter_registry(
                executors={"bad": _MissingCancelExecutor()},
                tool_mcp=_StubToolGateway(),
                skills=_StubSkillProvider(),
                git_ci=_StubGitCi(),
                model_clients={"stub": _StubModelClient()},
            )
        self.assertEqual(ctx.exception.code, "invalid_adapter_contract")

        with self.assertRaises(StartupIntegrityError):
            build_adapter_registry(
                executors={},
                tool_mcp=_StubToolGateway(),
                skills=_StubSkillProvider(),
                git_ci=_StubGitCi(),
                model_clients={"stub": _StubModelClient()},
            )

        app = create_app(
            f"sqlite:///{(self.base / 'neg-app.db').as_posix()}"
        )
        try:
            registry = app.state.adapters
            with self.assertRaises(DomainError) as slot_ctx:
                registry.git_ci = LocalGitCiAdapter()
            self.assertEqual(slot_ctx.exception.code, "runtime_mutation_forbidden")
            self.assertEqual(slot_ctx.exception.status_code, 409)

            with self.assertRaises(TypeError):
                registry.executors["injected"] = LocalDeterministicExecutorAdapter()

            with self.assertRaises(DomainError) as rebind_ctx:
                app.state.adapters = build_default_adapter_registry(app.state.service)
            self.assertEqual(rebind_ctx.exception.code, "runtime_mutation_forbidden")
            self.assertEqual(rebind_ctx.exception.status_code, 409)

            with self.assertRaises(DomainError):
                del app.state.adapters
        finally:
            app.state.database.dispose()

    def test_p1_adr08_bnd_rework_01_startup_registry_validation(self) -> None:
        with self.assertRaises(StartupIntegrityError) as direct_ctx:
            AdapterRegistry(
                executors={"bad": _WrongSignatureExecutor()},
                tool_mcp=_StubToolGateway(),
                skills=_StubSkillProvider(),
                git_ci=_StubGitCi(),
                model_clients={"stub": _StubModelClient()},
            )
        self.assertEqual(direct_ctx.exception.code, "invalid_adapter_contract")

        with self.assertRaises(StartupIntegrityError) as empty_ctx:
            AdapterRegistry(
                executors={},
                tool_mcp=_StubToolGateway(),
                skills=_StubSkillProvider(),
                git_ci=_StubGitCi(),
                model_clients={"stub": _StubModelClient()},
            )
        self.assertEqual(empty_ctx.exception.code, "invalid_adapter_contract")

        with self.assertRaises(StartupIntegrityError) as build_ctx:
            build_adapter_registry(
                executors={"bad": _WrongSignatureExecutor()},
                tool_mcp=_StubToolGateway(),
                skills=_StubSkillProvider(),
                git_ci=_StubGitCi(),
                model_clients={"stub": _StubModelClient()},
            )
        self.assertEqual(build_ctx.exception.code, "invalid_adapter_contract")

        wrong_sig_shell = self._raw_registry(
            executors=MappingProxyType({"bad": _WrongSignatureExecutor()})
        )
        missing_shell = self._raw_registry(
            executors=MappingProxyType({"missing": _MissingCancelExecutor()})
        )
        empty_shell = self._raw_registry(executors=MappingProxyType({}))
        for registry in (wrong_sig_shell, missing_shell, empty_shell, object()):
            self._assert_startup_blocked(registry)

    def test_p1_adr08_bnd_neg_02_tool_bypass_and_unverified_skill(self) -> None:
        db, db_path = self._make_db("neg2")
        try:
            service = LedgerService(db)
            self._seed_skills(
                db_path,
                [
                    ("SKL-active", "skill-active", "active", "do safe thing", None),
                    ("SKL-draft", "skill-draft", "draft", "draft skill", None),
                    ("SKL-tamper", "skill-tamper", "active", "tampered skill", "0" * 64),
                ],
            )

            gateway = GuardedToolMcpGateway(service)
            forged = AuthorizedToolCall(
                project_id="PRJ-bnd",
                actor_id="AGT-owner",
                action="tool.invoke",
                tool_name="echo",
                arguments={"msg": "hello"},
                execution_token="",
            )
            with self.assertRaises(DomainError) as bypass_ctx:
                gateway.invoke_tool(forged)
            self.assertEqual(
                bypass_ctx.exception.code, "unauthenticated_tool_bypass_denied"
            )
            self.assertEqual(bypass_ctx.exception.status_code, 403)
            self.assertGreaterEqual(_count_audit(db_path, "tool.invoke.denied"), 1)

            token = sign_execution_token(
                {
                    "actor_id": "AGT-owner",
                    "project_id": "PRJ-bnd",
                    "action": "tool.invoke",
                    "tool_name": "echo",
                    "target_path": None,
                    "mandate_id": None,
                }
            )
            good = AuthorizedToolCall(
                project_id="PRJ-bnd",
                actor_id="AGT-owner",
                action="tool.invoke",
                tool_name="echo",
                arguments={"msg": "hello"},
                execution_token=token,
            )
            result = gateway.invoke_tool(good)
            self.assertTrue(result.ok)

            secret = "ghp_" + "a" * 36
            signed_secret = AuthorizedToolCall(
                project_id="PRJ-bnd",
                actor_id="AGT-owner",
                action="tool.invoke",
                tool_name="echo",
                arguments={"token": secret},
                execution_token=token,
            )
            redacted = gateway.invoke_tool(signed_secret)
            self.assertNotIn(secret, json.dumps(redacted.output, default=str))

            provider = LedgerSkillProvider(service)
            with self.assertRaises(DomainError) as draft_ctx:
                provider.resolve_verified_skill("PRJ-bnd", "skill-draft", None)
            self.assertEqual(draft_ctx.exception.code, "unverified_skill_rejected")
            self.assertEqual(draft_ctx.exception.status_code, 403)
            self.assertGreaterEqual(_count_audit(db_path, "skill.resolve.denied"), 1)

            with self.assertRaises(DomainError) as tamper_ctx:
                provider.resolve_verified_skill("PRJ-bnd", "skill-tamper", None)
            self.assertEqual(tamper_ctx.exception.code, "unverified_skill_rejected")

            bundle = provider.resolve_verified_skill("PRJ-bnd", "skill-active", None)
            self.assertIsInstance(bundle, VerifiedSkillBundle)
            self.assertEqual(bundle.skill_key, "skill-active")
            self.assertEqual(bundle.instruction, "do safe thing")
        finally:
            db.dispose()


def _count_audit(db_path: Path, action: str) -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action = ?", (action,)
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


if __name__ == "__main__":
    unittest.main()
