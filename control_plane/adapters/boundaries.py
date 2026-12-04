"""ADR-08 §6 五类外部边界可替换接口契约（唯一合法 `Protocol` 集合）。

严格收窄且仅限 5 类外部适配边界：Executor / Tools-MCP / Skills / Git-CI /
LLM-ModelClient。内部 9 大核心模块保持标准 Python 包结构直连协作，本模块
不建设动态插件微内核、热卸载加载器、entry_points 自动发现，也不为内部核心
单实现模块定义伪转发抽象壳（见 §6.1.2 反过度抽象铁律）。

默认实现均为本地确定性、零网络/零付费；受控工具网关与 Skill 提供者复用
既有 ``authorize_execution_point`` 签发令牌与礼部 S1–S3 Skill 台账。
"""
from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping, Protocol, runtime_checkable

from sqlalchemy import select

from .. import git_adapter
from ..knowledge import _content_hash
from ..models import Skill, SkillVersion
from ..service import (
    DomainError,
    LedgerService,
    new_id,
    verify_execution_token,
)


class StartupIntegrityError(RuntimeError):
    """启动阶段适配器契约不完备（§6.2 ``invalid_adapter_contract``）。"""

    def __init__(self, message: str = "invalid adapter contract", details=None):
        super().__init__(message)
        self.code = "invalid_adapter_contract"
        self.message = message
        self.details = details or {}


# ----------------------------------------------------------------------
# 不可变数据载体
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class ExecutorCapabilityDescriptor:
    executor_kind: str
    bound_enforcement_mode: str
    supports_cancel: bool
    supports_usage_actual: bool
    supports_usage_estimated: bool
    notes: str = ""


@dataclass(frozen=True)
class AuthorizedTurnRequest:
    project_id: str
    actor_id: str
    task_id: str
    prompt: str
    execution_token: str = ""


@dataclass(frozen=True)
class TurnHandle:
    turn_id: str
    executor_kind: str
    project_id: str


@dataclass(frozen=True)
class CancelTerminationReceipt:
    turn_id: str
    terminated: bool
    terminated_pids: tuple[int, ...] = ()
    residual_pids: tuple[int, ...] = ()
    external_side_effects: tuple[str, ...] = ()


@dataclass(frozen=True)
class UsageReceipt:
    turn_id: str
    usage_kind: str
    calls: int = 0
    tokens: int = 0
    cost_micros: int = 0


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    read_only: bool = True


@dataclass(frozen=True)
class AuthorizedToolCall:
    project_id: str
    actor_id: str
    action: str
    tool_name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    execution_token: str = ""
    mandate_id: str | None = None
    target_path: str | None = None


@dataclass(frozen=True)
class ToolCallResult:
    tool_name: str
    ok: bool
    output: Any = None
    redacted: bool = False


@dataclass(frozen=True)
class VerifiedSkillBundle:
    project_id: str
    skill_key: str
    version_no: int
    instruction: str
    content_sha256: str
    risk_level: str


@dataclass(frozen=True)
class SkillCandidate:
    project_id: str
    skill_key: str
    instruction: str
    risk_level: str = "unknown"


@dataclass(frozen=True)
class SkillSafetyReport:
    safe: bool
    reasons: tuple[str, ...] = ()
    risk_level: str = "unknown"


@dataclass(frozen=True)
class AuthorizedModelRequest:
    project_id: str
    actor_id: str
    reservation_id: str
    prompt: str
    execution_token: str = ""


@dataclass(frozen=True)
class ModelCompletionReceipt:
    reservation_id: str
    usage_kind: str
    output: str
    calls: int = 1
    tokens: int = 0
    cost_micros: int = 0


# ----------------------------------------------------------------------
# 5 类唯一合法外部 Protocol
# ----------------------------------------------------------------------
@runtime_checkable
class ExecutorAdapterProtocol(Protocol):
    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        ...

    def start_turn(self, req: AuthorizedTurnRequest) -> TurnHandle:
        ...

    def cancel_turn(self, handle: TurnHandle) -> CancelTerminationReceipt:
        ...

    def collect_usage(self, handle: TurnHandle) -> UsageReceipt:
        ...


@runtime_checkable
class ToolMcpGatewayProtocol(Protocol):
    def list_tools(self, scope: str) -> list[ToolSpec]:
        ...

    def invoke_tool(self, call: AuthorizedToolCall) -> ToolCallResult:
        ...


@runtime_checkable
class SkillProviderProtocol(Protocol):
    def resolve_verified_skill(
        self, project_id: str, skill_key: str, version_no: int | None
    ) -> VerifiedSkillBundle:
        ...

    def validate_skill_safety(self, candidate: SkillCandidate) -> SkillSafetyReport:
        ...


@runtime_checkable
class GitCiAdapterProtocol(Protocol):
    def inspect_delivery_diff(self, repo_path, base_ref, head_ref) -> dict:
        ...

    def check_merge_clean(self, repo_path, target_branch, head_ref) -> dict:
        ...

    def execute_controlled_merge(
        self, repo_path, target_branch, head_ref, *, expected_base_sha, message
    ) -> dict:
        ...

    def run_or_fetch_ci_checks(self, repo_path, argv, *, timeout_seconds) -> list[dict]:
        ...

    def inspect_branch_protection(self, repo_path, branch) -> dict:
        ...


@runtime_checkable
class ModelClientProtocol(Protocol):
    def complete(self, req: AuthorizedModelRequest) -> ModelCompletionReceipt:
        ...

    def health_check(self) -> dict:
        ...


# ----------------------------------------------------------------------
# 冻结装配容器
# ----------------------------------------------------------------------
@dataclass
class AdapterRegistry:
    """启动时一次性装配的只读适配器容器。

    未使用 ``frozen=True``：dataclass 冻结会在运行期覆写时抛
    ``FrozenInstanceError``，而契约要求统一抛 ``runtime_mutation_forbidden``。
    因此用 ``__post_init__`` 置位 ``_frozen`` 并自定义 ``__setattr__``/``__delattr__``。
    """

    executors: Mapping[str, ExecutorAdapterProtocol]
    tool_mcp: ToolMcpGatewayProtocol
    skills: SkillProviderProtocol
    git_ci: GitCiAdapterProtocol
    model_clients: Mapping[str, ModelClientProtocol]

    def __post_init__(self) -> None:
        if not isinstance(self.executors, Mapping) or not self.executors:
            raise StartupIntegrityError("executors must be a non-empty mapping")
        if not isinstance(self.model_clients, Mapping) or not self.model_clients:
            raise StartupIntegrityError("model_clients must be a non-empty mapping")
        object.__setattr__(self, "executors", MappingProxyType(dict(self.executors)))
        object.__setattr__(
            self, "model_clients", MappingProxyType(dict(self.model_clients))
        )
        validate_adapter_registry(self)
        object.__setattr__(self, "_frozen", True)

    def __setattr__(self, name: str, value: Any) -> None:
        if getattr(self, "_frozen", False):
            raise DomainError(
                "runtime_mutation_forbidden",
                "adapter registry is immutable after startup",
                409,
            )
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        raise DomainError(
            "runtime_mutation_forbidden",
            "adapter registry is immutable after startup",
            409,
        )


def _protocol_method_names(protocol: type) -> list[str]:
    return [
        name
        for name, value in vars(protocol).items()
        if not name.startswith("_") and callable(value)
    ]


def _accepts_protocol_signature(
    instance: Any, protocol: type, method_name: str
) -> bool:
    """基于 inspect.signature 校验同名方法形参兼容性（兼容 *args/**kwargs）。"""
    impl_method = getattr(instance, method_name, None)
    if impl_method is None or not callable(impl_method):
        return False
    try:
        proto_sig = inspect.signature(getattr(protocol, method_name))
        impl_sig = inspect.signature(impl_method)
    except (TypeError, ValueError):
        return True
    proto_params = list(proto_sig.parameters.values())
    if proto_params and proto_params[0].name in ("self", "cls"):
        proto_params = proto_params[1:]
    impl_params = impl_sig.parameters
    impl_var_positional = any(
        p.kind == inspect.Parameter.VAR_POSITIONAL for p in impl_params.values()
    )
    impl_var_keyword = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in impl_params.values()
    )
    for proto_param in proto_params:
        if proto_param.default is not inspect.Parameter.empty:
            continue
        implementation = impl_params.get(proto_param.name)
        if proto_param.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            if implementation is None:
                if impl_var_positional:
                    continue
                return False
            if implementation.kind == inspect.Parameter.KEYWORD_ONLY:
                return False
            continue
        if proto_param.kind == inspect.Parameter.KEYWORD_ONLY:
            if implementation is not None:
                continue
            if impl_var_keyword:
                continue
            return False
    proto_names = {p.name for p in proto_params}
    proto_var_positional = any(
        p.kind == inspect.Parameter.VAR_POSITIONAL for p in proto_params
    )
    proto_var_keyword = any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in proto_params
    )
    for impl_param in impl_params.values():
        if impl_param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        if impl_param.default is not inspect.Parameter.empty:
            continue
        if impl_param.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            if impl_param.name in proto_names or proto_var_positional:
                continue
            return False
        if impl_param.kind == inspect.Parameter.KEYWORD_ONLY:
            if impl_param.name in proto_names or proto_var_keyword:
                continue
            return False
    return True


def _require_protocol(slot: str, instance: Any, protocol: type, label: str) -> None:
    if not isinstance(instance, protocol):
        raise StartupIntegrityError(
            f"adapter slot '{slot}' does not satisfy {label}"
        )
    for method_name in _protocol_method_names(protocol):
        if not _accepts_protocol_signature(instance, protocol, method_name):
            raise StartupIntegrityError(
                f"adapter slot '{slot}' method '{method_name}' "
                f"has an incompatible signature for {label}"
            )


def validate_adapter_registry(registry: Any) -> AdapterRegistry:
    """统一校验注册表：实例类型、只读非空映射与 5 类槽位协议契约。"""
    if not isinstance(registry, AdapterRegistry):
        raise StartupIntegrityError(
            "adapter registry must be an AdapterRegistry instance"
        )
    executors = getattr(registry, "executors", None)
    model_clients = getattr(registry, "model_clients", None)
    if not isinstance(executors, MappingProxyType) or not executors:
        raise StartupIntegrityError(
            "executors must be a non-empty read-only mapping"
        )
    if not isinstance(model_clients, MappingProxyType) or not model_clients:
        raise StartupIntegrityError(
            "model_clients must be a non-empty read-only mapping"
        )
    for key, value in executors.items():
        if not isinstance(key, str) or not key.strip():
            raise StartupIntegrityError(
                "executor mapping key must be a non-empty string"
            )
        _require_protocol(
            f"executors[{key}]",
            value,
            ExecutorAdapterProtocol,
            "ExecutorAdapterProtocol",
        )
    for key, value in model_clients.items():
        if not isinstance(key, str) or not key.strip():
            raise StartupIntegrityError(
                "model client mapping key must be a non-empty string"
            )
        _require_protocol(
            f"model_clients[{key}]",
            value,
            ModelClientProtocol,
            "ModelClientProtocol",
        )
    _require_protocol(
        "tool_mcp",
        getattr(registry, "tool_mcp", None),
        ToolMcpGatewayProtocol,
        "ToolMcpGatewayProtocol",
    )
    _require_protocol(
        "skills",
        getattr(registry, "skills", None),
        SkillProviderProtocol,
        "SkillProviderProtocol",
    )
    _require_protocol(
        "git_ci",
        getattr(registry, "git_ci", None),
        GitCiAdapterProtocol,
        "GitCiAdapterProtocol",
    )
    return registry


def build_adapter_registry(
    *,
    executors: Mapping[str, ExecutorAdapterProtocol],
    tool_mcp: ToolMcpGatewayProtocol,
    skills: SkillProviderProtocol,
    git_ci: GitCiAdapterProtocol,
    model_clients: Mapping[str, ModelClientProtocol],
) -> AdapterRegistry:
    """静态装配并校验 5 类槽位；任一缺失协议或字典键为空立即启动阻断。"""
    return validate_adapter_registry(
        AdapterRegistry(
            executors=executors,
            tool_mcp=tool_mcp,
            skills=skills,
            git_ci=git_ci,
            model_clients=model_clients,
        )
    )


# ----------------------------------------------------------------------
# 默认本地确定性实现
# ----------------------------------------------------------------------
class LocalDeterministicExecutorAdapter:
    """本地确定性执行器：零网络、零付费、诚实声明计量能力。"""

    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        return ExecutorCapabilityDescriptor(
            executor_kind="local_deterministic",
            bound_enforcement_mode="deterministic_local",
            supports_cancel=True,
            supports_usage_actual=False,
            supports_usage_estimated=True,
            notes="no network, no paid calls, deterministic local turn",
        )

    def start_turn(self, req: AuthorizedTurnRequest) -> TurnHandle:
        return TurnHandle(
            turn_id=new_id("TURN"),
            executor_kind="local_deterministic",
            project_id=req.project_id,
        )

    def cancel_turn(self, handle: TurnHandle) -> CancelTerminationReceipt:
        return CancelTerminationReceipt(turn_id=handle.turn_id, terminated=True)

    def collect_usage(self, handle: TurnHandle) -> UsageReceipt:
        return UsageReceipt(
            turn_id=handle.turn_id, usage_kind="estimated", calls=1, tokens=0, cost_micros=0
        )


class LocalSafeModelClientAdapter:
    """本地安全模型客户端：零网络、零付费，用量恒为 estimated。"""

    def complete(self, req: AuthorizedModelRequest) -> ModelCompletionReceipt:
        return ModelCompletionReceipt(
            reservation_id=req.reservation_id,
            usage_kind="estimated",
            output="",
            calls=1,
            tokens=0,
            cost_micros=0,
        )

    def health_check(self) -> dict:
        return {
            "status": "ok",
            "kind": "local_safe_model_client",
            "network": False,
            "paid_calls": False,
        }


class LocalGitCiAdapter:
    """直接封装既有 ``control_plane/git_adapter.py`` 的本地确定性实现。"""

    def inspect_delivery_diff(self, repo_path, base_ref, head_ref) -> dict:
        return git_adapter.inspect_delivery_diff(repo_path, base_ref, head_ref)

    def check_merge_clean(self, repo_path, target_branch, head_ref) -> dict:
        return git_adapter.check_merge_clean(repo_path, target_branch, head_ref)

    def execute_controlled_merge(
        self, repo_path, target_branch, head_ref, *, expected_base_sha, message
    ) -> dict:
        return git_adapter.execute_controlled_merge(
            repo_path,
            target_branch,
            head_ref,
            expected_base_sha=expected_base_sha,
            message=message,
        )

    def run_or_fetch_ci_checks(self, repo_path, argv, *, timeout_seconds) -> list[dict]:
        return [
            git_adapter.run_local_module_check(
                repo_path, argv, timeout_seconds=timeout_seconds
            )
        ]

    def inspect_branch_protection(self, repo_path, branch) -> dict:
        return {
            "supported": False,
            "verified": False,
            "branch": branch,
            "reason": "local_only_no_remote_branch_protection",
        }


class GuardedToolMcpGateway:
    """受守卫的工具 / MCP 网关。

    ``invoke_tool`` 要求 ``AuthorizedToolCall.execution_token`` 为
    ``authorize_execution_point``（经 ``sign_execution_token``）签发的进程内
    不可伪造令牌；缺失/伪造时写 ``audit_events`` 拒绝审计并抛
    ``unauthenticated_tool_bypass_denied`` 403。输出强制复用
    ``git_adapter._SECRET_PATTERNS`` 脱敏。
    """

    def __init__(self, service: LedgerService | None = None):
        self._service = service

    def list_tools(self, scope: str) -> list[ToolSpec]:
        return [ToolSpec(name="echo", description="deterministic local echo tool")]

    def invoke_tool(self, call: AuthorizedToolCall) -> ToolCallResult:
        if not self._verify(call):
            self._audit_denied(call)
            raise DomainError(
                "unauthenticated_tool_bypass_denied",
                "tool call lacks a valid authorize_execution_point token",
                403,
            )
        output, was_redacted = self._redact(self._execute(call))
        return ToolCallResult(
            tool_name=call.tool_name, ok=True, output=output, redacted=was_redacted
        )

    def _verify(self, call: AuthorizedToolCall) -> bool:
        token = getattr(call, "execution_token", "")
        if not token:
            return False
        payload = {
            "actor_id": getattr(call, "actor_id", None),
            "project_id": getattr(call, "project_id", None),
            "action": getattr(call, "action", None),
            "tool_name": getattr(call, "tool_name", None),
            "target_path": getattr(call, "target_path", None),
            "mandate_id": getattr(call, "mandate_id", None),
        }
        return verify_execution_token(token, payload)

    def _execute(self, call: AuthorizedToolCall) -> Any:
        if call.tool_name == "echo":
            return dict(call.arguments)
        return {"tool": call.tool_name, "status": "ok"}

    def _redact(self, output: Any) -> tuple[str, bool]:
        text = json.dumps(output, ensure_ascii=False, default=str)
        redacted = text
        for pattern in git_adapter._SECRET_PATTERNS:
            redacted = pattern.sub("<redacted>", redacted)
        return redacted, redacted != text

    def _audit_denied(self, call: AuthorizedToolCall) -> None:
        if self._service is None:
            return
        with self._service.database.session() as session, session.begin():
            self._service._audit(
                session,
                actor_type="anonymous",
                actor_id=getattr(call, "actor_id", "unknown") or "unknown",
                action="tool.invoke.denied",
                object_type="tool_call",
                object_id=getattr(call, "tool_name", "unknown") or "unknown",
                project_id=getattr(call, "project_id", None),
                payload={
                    "reason": "unauthenticated_tool_bypass_denied",
                    "tool_name": getattr(call, "tool_name", None),
                },
            )


class LedgerSkillProvider:
    """礼部 S1–S3 Skill 台账提供者。

    仅允许加载库内 ``status == 'active'`` 且 ``content_sha256`` 与
    ``knowledge._content_hash(instruction)`` 一致的 Skill；``draft``/未激活/
    篡改哈希一律写 ``audit_events`` 拒绝审计并抛 ``unverified_skill_rejected`` 403。
    """

    def __init__(self, service: LedgerService | None = None):
        self._service = service

    def resolve_verified_skill(
        self, project_id: str, skill_key: str, version_no: int | None
    ) -> VerifiedSkillBundle:
        if self._service is None:
            raise DomainError("unverified_skill_rejected", "skill provider is not bound", 403)
        with self._service.database.session() as session:
            skill = session.execute(
                select(Skill).where(
                    Skill.project_id == project_id, Skill.skill_key == skill_key
                )
            ).scalar_one_or_none()
            if skill is None:
                raise DomainError("not_found", f"skill not found: {skill_key}", 404)
            target_no = version_no if version_no is not None else skill.current_version_no
            version = session.execute(
                select(SkillVersion).where(
                    SkillVersion.skill_id == skill.id,
                    SkillVersion.version_no == target_no,
                )
            ).scalar_one_or_none()
            if version is None:
                raise DomainError(
                    "not_found", f"skill version not found: {skill_key}@{target_no}", 404
                )
            recomputed = _content_hash(version.instruction)
            reason = None
            if skill.status != "active":
                reason = "skill_status_not_active"
            elif recomputed != version.content_sha256:
                reason = "skill_content_hash_mismatch"
            if reason is not None:
                self._audit_rejection(skill, version, reason)
                raise DomainError(
                    "unverified_skill_rejected",
                    f"skill rejected: {reason}",
                    403,
                )
            return VerifiedSkillBundle(
                project_id=skill.project_id,
                skill_key=skill.skill_key,
                version_no=version.version_no,
                instruction=version.instruction,
                content_sha256=version.content_sha256,
                risk_level=version.risk_level,
            )

    def validate_skill_safety(self, candidate: SkillCandidate) -> SkillSafetyReport:
        reasons: list[str] = []
        instruction = candidate.instruction or ""
        if not instruction.strip():
            reasons.append("empty_instruction")
        if len(instruction) > 20000:
            reasons.append("instruction_too_long")
        for pattern in git_adapter._SECRET_PATTERNS:
            if pattern.search(instruction):
                reasons.append("credential_material_detected")
                break
        if candidate.risk_level not in ("low", "medium", "high", "unknown"):
            reasons.append("invalid_risk_level")
        return SkillSafetyReport(
            safe=not reasons, reasons=tuple(reasons), risk_level=candidate.risk_level
        )

    def _audit_rejection(
        self, skill: Skill, version: SkillVersion, reason: str
    ) -> None:
        if self._service is None:
            return
        with self._service.database.session() as session, session.begin():
            self._service._audit(
                session,
                actor_type="system",
                actor_id="system",
                action="skill.resolve.denied",
                object_type="skill",
                object_id=skill.id,
                project_id=skill.project_id,
                payload={
                    "reason": reason,
                    "skill_key": skill.skill_key,
                    "version_no": version.version_no,
                },
            )


def build_default_adapter_registry(
    service: LedgerService | None = None,
) -> AdapterRegistry:
    """构造默认本地确定性适配器注册表（零网络/零付费）。"""
    return build_adapter_registry(
        executors={"local_deterministic": LocalDeterministicExecutorAdapter()},
        tool_mcp=GuardedToolMcpGateway(service),
        skills=LedgerSkillProvider(service),
        git_ci=LocalGitCiAdapter(),
        model_clients={"local_safe": LocalSafeModelClientAdapter()},
    )
