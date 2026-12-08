"""P2-S3 首种真实 CLI 执行器适配：Codex CLI `codex exec --json`。

本模块只实现 Phase 1 冻结的 ``ExecutorAdapterProtocol``，不新增第二套执行
协议，也不引入动态插件、自动发现或热卸载。默认命令为
``codex exec --json <prompt>``；测试与离线环境可显式注入 ``command_builder``
运行本地确定性子进程。

诚实边界（契约 §3.1）：该通道无 Token 硬上界配置面，计费金额不可观测，
因此能力描述固定为 ``bound_enforcement_mode="unenforceable"``；真实用量仅在
``turn.completed`` 事件完整且可解析时报告 ``actual``，否则一律 ``unknown``，
绝不记 0 伪造精确用量。
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from .boundaries import (
    AuthorizedTurnRequest,
    CancelTerminationReceipt,
    ExecutorCapabilityDescriptor,
    StartupIntegrityError,
    TurnHandle,
    UsageReceipt,
    build_adapter_registry,
    build_default_adapter_registry,
)

_USAGE_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
)


_PROCESS_TREE_TERMINATE_TIMEOUT_MS = 5000


if os.name == "nt":  # pragma: no cover - 仅在原生 Windows 宿主执行
    import ctypes.wintypes as _wintypes

    _TH32CS_SNAPPROCESS = 0x00000002
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _SYNCHRONIZE = 0x00100000
    _STILL_ACTIVE = 259
    _ERROR_ACCESS_DENIED = 5
    _ERROR_INVALID_PARAMETER = 87
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", _wintypes.DWORD),
            ("cntUsage", _wintypes.DWORD),
            ("th32ProcessID", _wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", _wintypes.DWORD),
            ("cntThreads", _wintypes.DWORD),
            ("th32ParentProcessID", _wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", _wintypes.DWORD),
            ("szExeFile", _wintypes.WCHAR * 260),
        ]

    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.CreateToolhelp32Snapshot.restype = _wintypes.HANDLE
    _KERNEL32.CreateToolhelp32Snapshot.argtypes = [
        _wintypes.DWORD,
        _wintypes.DWORD,
    ]
    _KERNEL32.Process32FirstW.restype = _wintypes.BOOL
    _KERNEL32.Process32FirstW.argtypes = [
        _wintypes.HANDLE,
        ctypes.POINTER(_PROCESSENTRY32W),
    ]
    _KERNEL32.Process32NextW.restype = _wintypes.BOOL
    _KERNEL32.Process32NextW.argtypes = [
        _wintypes.HANDLE,
        ctypes.POINTER(_PROCESSENTRY32W),
    ]
    _KERNEL32.OpenProcess.restype = _wintypes.HANDLE
    _KERNEL32.OpenProcess.argtypes = [
        _wintypes.DWORD,
        _wintypes.BOOL,
        _wintypes.DWORD,
    ]
    _KERNEL32.TerminateProcess.restype = _wintypes.BOOL
    _KERNEL32.TerminateProcess.argtypes = [_wintypes.HANDLE, _wintypes.UINT]
    _KERNEL32.WaitForSingleObject.restype = _wintypes.DWORD
    _KERNEL32.WaitForSingleObject.argtypes = [_wintypes.HANDLE, _wintypes.DWORD]
    _KERNEL32.GetExitCodeProcess.restype = _wintypes.BOOL
    _KERNEL32.GetExitCodeProcess.argtypes = [
        _wintypes.HANDLE,
        ctypes.POINTER(_wintypes.DWORD),
    ]
    _KERNEL32.CloseHandle.restype = _wintypes.BOOL
    _KERNEL32.CloseHandle.argtypes = [_wintypes.HANDLE]

    def _valid_handle(handle) -> bool:
        return bool(handle) and handle != _INVALID_HANDLE_VALUE

    def _windows_snapshot() -> list[tuple[int, int]]:
        snapshot = _KERNEL32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not _valid_handle(snapshot):
            return []
        entries: list[tuple[int, int]] = []
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = _KERNEL32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                entries.append(
                    (int(entry.th32ProcessID), int(entry.th32ParentProcessID))
                )
                ok = _KERNEL32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            _KERNEL32.CloseHandle(snapshot)
        return entries

    def _windows_descendants_leaf_first(pid: int) -> list[int]:
        children: dict[int, list[int]] = {}
        for child_pid, parent_pid in _windows_snapshot():
            children.setdefault(parent_pid, []).append(child_pid)
        order: list[int] = []
        visited: set[int] = {pid}
        stack: list[tuple[int, bool]] = [(pid, False)]
        while stack:
            node, expanded = stack.pop()
            if expanded:
                if node != pid:
                    order.append(node)
                continue
            stack.append((node, True))
            for child_pid in children.get(node, []):
                if child_pid in visited:
                    continue
                visited.add(child_pid)
                stack.append((child_pid, False))
        return order

    def _windows_terminate(pid: int) -> None:
        handle = _KERNEL32.OpenProcess(_PROCESS_TERMINATE | _SYNCHRONIZE, False, pid)
        if not _valid_handle(handle):
            return
        try:
            _KERNEL32.TerminateProcess(handle, 1)
            _KERNEL32.WaitForSingleObject(
                handle, _PROCESS_TREE_TERMINATE_TIMEOUT_MS
            )
        finally:
            _KERNEL32.CloseHandle(handle)

    def _windows_is_alive(pid: int) -> bool:
        handle = _KERNEL32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not _valid_handle(handle):
            error = ctypes.get_last_error()
            if error == _ERROR_ACCESS_DENIED:
                return True
            if error == _ERROR_INVALID_PARAMETER:
                return False
            return True
        try:
            exit_code = _wintypes.DWORD()
            if not _KERNEL32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == _STILL_ACTIVE
        finally:
            _KERNEL32.CloseHandle(handle)


def is_pid_alive(pid: int) -> bool:
    """跨平台存活探针：Windows 用 kernel32，POSIX 用信号 0。"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        return _windows_is_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def kill_process_tree(pid: int) -> None:
    """跨平台进程树终止：Windows 叶到根逆序，POSIX 用进程组信号。"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return
    if os.name == "nt":
        for target in _windows_descendants_leaf_first(pid):
            _windows_terminate(target)
        _windows_terminate(pid)
        return
    try:
        os.killpg(os.getpgid(pid), 9)
    except OSError:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


@dataclass
class _TurnState:
    handle: TurnHandle
    process: subprocess.Popen
    events_path: Path
    stderr_path: Path
    reader: threading.Thread
    stderr_reader: threading.Thread
    exit_code: int | None = None
    timed_out: bool = False
    receipt: CancelTerminationReceipt | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def parse_codex_jsonl_usage(
    jsonl_path, *, turn_id: str | None = None
) -> UsageReceipt:
    """按 Phase 1 §③ 口径解析 ``turn.completed`` 的精确计费分量之和。

    仅当存在 ``turn.completed`` 且五个有效计费分量均为非负整数时返回
    ``actual``；无事件、解析失败、字段缺失或类型非法一律返回 ``unknown``。
    """
    path = Path(jsonl_path)
    resolved_turn = turn_id or path.parent.name
    if not path.is_file():
        return UsageReceipt(turn_id=resolved_turn, usage_kind="unknown")
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return UsageReceipt(turn_id=resolved_turn, usage_kind="unknown")
    for raw in lines:
        if not raw.strip():
            continue
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "turn.completed":
            continue
        usage = event.get("usage")
        if not isinstance(usage, dict):
            usage = event
        values: list[int] = []
        for name in _USAGE_FIELDS:
            value = usage.get(name, 0)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                return UsageReceipt(turn_id=resolved_turn, usage_kind="unknown")
            values.append(value)
        if "input_tokens" not in usage or "output_tokens" not in usage:
            return UsageReceipt(turn_id=resolved_turn, usage_kind="unknown")
        return UsageReceipt(
            turn_id=resolved_turn,
            usage_kind="actual",
            calls=1,
            tokens=sum(values),
            cost_micros=0,
        )
    return UsageReceipt(turn_id=resolved_turn, usage_kind="unknown")


class CodexCliExecutorAdapter:
    """Codex CLI 执行器：子进程事件流落盘、超时/取消进程树终止与真实回执。"""

    def __init__(
        self,
        *,
        worktree_dir,
        evidence_dir,
        codex_bin: str = "codex",
        command_builder: Callable[[str, Path], list[str]] | None = None,
        timeout_seconds: float = 60.0,
        env: Mapping[str, str] | None = None,
        kill_tree: Callable[[int], None] | None = None,
        alive_probe: Callable[[int], bool] | None = None,
    ):
        worktree = Path(worktree_dir)
        evidence = Path(evidence_dir)
        if not worktree.is_absolute() or not worktree.is_dir():
            raise StartupIntegrityError(
                "codex worktree_dir must be an absolute existing directory"
            )
        if not evidence.is_absolute():
            raise StartupIntegrityError("codex evidence_dir must be absolute")
        if command_builder is not None and not callable(command_builder):
            raise StartupIntegrityError(
                "codex command_builder must be callable when provided"
            )
        if not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise StartupIntegrityError("codex timeout_seconds must be positive")
        evidence.mkdir(parents=True, exist_ok=True)
        self.worktree_dir = worktree.resolve()
        self.evidence_dir = evidence.resolve()
        self.codex_bin = codex_bin
        self._command_builder = command_builder
        self.timeout_seconds = float(timeout_seconds)
        self._env = dict(env or {})
        self._kill_tree_override = kill_tree
        self._alive_override = alive_probe
        self._turns: dict[str, _TurnState] = {}
        self.started_turns: list[str] = []

    # ------------------------------------------------------------ protocol
    def probe_capabilities(self) -> ExecutorCapabilityDescriptor:
        return ExecutorCapabilityDescriptor(
            executor_kind="codex_cli",
            bound_enforcement_mode="unenforceable",
            supports_cancel=True,
            supports_usage_actual=True,
            supports_usage_estimated=True,
            notes=(
                "codex exec --json; no explicit token hard cap surface; "
                "billing amounts unobservable; actual usage only from turn.completed"
            ),
        )

    def start_turn(self, req: AuthorizedTurnRequest) -> TurnHandle:
        turn_id = f"TURN-{uuid.uuid4().hex.upper()}"
        turn_dir = self.evidence_dir / turn_id
        turn_dir.mkdir(parents=True, exist_ok=True)
        events_path = turn_dir / "events.jsonl"
        stderr_path = turn_dir / "stderr.log"
        argv = (
            self._command_builder(req.prompt, events_path)
            if self._command_builder is not None
            else [self.codex_bin, "exec", "--json", req.prompt]
        )
        if not isinstance(argv, (list, tuple)) or not argv:
            raise StartupIntegrityError(
                "codex command_builder must return a non-empty argv sequence"
            )
        runtime_env = dict(os.environ)
        runtime_env.update(self._env)
        process = subprocess.Popen(
            list(argv),
            cwd=str(self.worktree_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=runtime_env,
            shell=False,
        )
        handle = TurnHandle(
            turn_id=turn_id,
            executor_kind="codex_cli",
            project_id=req.project_id,
        )
        state = _TurnState(
            handle=handle,
            process=process,
            events_path=events_path,
            stderr_path=stderr_path,
            reader=threading.Thread(
                target=self._read_stdout, args=(process, events_path), daemon=True
            ),
            stderr_reader=threading.Thread(
                target=self._read_stderr, args=(process, stderr_path), daemon=True
            ),
        )
        state.reader.start()
        state.stderr_reader.start()
        self._turns[turn_id] = state
        self.started_turns.append(turn_id)
        return handle

    def wait_turn(self, handle: TurnHandle, *, timeout_seconds: float | None = None) -> dict:
        """等待执行结束；超时立即进程树终止并返回独立核验收据。"""
        state = self._state(handle)
        timeout = (
            self.timeout_seconds
            if timeout_seconds is None
            else float(timeout_seconds)
        )
        try:
            state.exit_code = state.process.wait(timeout=timeout)
            self._join(state)
            return {
                "exit_code": state.exit_code,
                "timed_out": False,
                "terminated": True,
                "residual_pids": [],
                "receipt": CancelTerminationReceipt(
                    turn_id=handle.turn_id,
                    terminated=True,
                    terminated_pids=(state.process.pid,),
                ),
            }
        except subprocess.TimeoutExpired:
            state.timed_out = True
            receipt = self.cancel_turn(handle)
            self._join(state)
            return {
                "exit_code": state.process.poll(),
                "timed_out": True,
                "terminated": receipt.terminated,
                "residual_pids": list(receipt.residual_pids),
                "receipt": receipt,
            }

    def cancel_turn(self, handle: TurnHandle) -> CancelTerminationReceipt:
        state = self._state(handle)
        with state.lock:
            if state.receipt is not None and state.receipt.terminated:
                return state.receipt
            main_pid = state.process.pid
            # 先收集已知父子 PID 并尽快杀净：孤儿进程若继承 stdout/stderr 管道，
            # 必须先杀子进程（关闭管道写端）再做 _join，否则 _join 会白卡到超时。
            pids = {main_pid} | self._spawned_pids(state.events_path)
            if state.process.poll() is None:
                self._kill_tree(main_pid)
            for pid in sorted(pids):
                if pid == main_pid:
                    continue
                if self._alive(pid):
                    self._kill_tree(pid)
            try:
                state.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            self._join(state)
            # _join 之后事件流可能又刷出新的子 PID，立即补杀。
            refreshed = self._spawned_pids(state.events_path)
            for pid in sorted(refreshed - pids):
                if self._alive(pid):
                    self._kill_tree(pid)
            pids |= refreshed
            # 独立存活核验：只有确认全部杀净才报 terminated=True，否则可重试。
            alive: list[int] = []
            if state.process.poll() is None:
                alive.append(main_pid)
            for pid in sorted(pids):
                if pid == main_pid:
                    continue
                if self._alive(pid):
                    alive.append(pid)
            residual = tuple(sorted(set(alive)))
            terminated_pids = tuple(sorted(pids - set(alive)))
            receipt = CancelTerminationReceipt(
                turn_id=handle.turn_id,
                terminated=not residual,
                terminated_pids=terminated_pids,
                residual_pids=residual,
                external_side_effects=(),
            )
            state.receipt = receipt if receipt.terminated else None
            return receipt

    def collect_usage(self, handle: TurnHandle) -> UsageReceipt:
        state = self._state(handle)
        return parse_codex_jsonl_usage(
            state.events_path, turn_id=handle.turn_id
        )

    # ------------------------------------------------------------ evidence
    def events_path(self, handle: TurnHandle) -> Path:
        return self._state(handle).events_path

    def evidence_ref(self, handle: TurnHandle) -> str:
        return f"events://{handle.turn_id}/events.jsonl"

    def evidence_sha256(self, handle: TurnHandle) -> str:
        path = self._state(handle).events_path
        if not path.is_file():
            return ""
        return hashlib.sha256(path.read_bytes()).hexdigest()

    # ------------------------------------------------------------ internals
    def _state(self, handle: TurnHandle) -> _TurnState:
        state = self._turns.get(handle.turn_id)
        if state is None:
            raise StartupIntegrityError(
                f"unknown codex turn handle: {handle.turn_id}"
            )
        return state

    @staticmethod
    def _read_stdout(process: subprocess.Popen, events_path: Path) -> None:
        try:
            with events_path.open("w", encoding="utf-8", newline="\n") as fh:
                for line in process.stdout or ():
                    fh.write(line if line.endswith("\n") else line + "\n")
                    fh.flush()
        finally:
            try:
                if process.stdout is not None:
                    process.stdout.close()
            except OSError:
                pass

    @staticmethod
    def _read_stderr(process: subprocess.Popen, stderr_path: Path) -> None:
        try:
            with stderr_path.open("w", encoding="utf-8", newline="\n") as fh:
                for line in process.stderr or ():
                    fh.write(line if line.endswith("\n") else line + "\n")
                    fh.flush()
        finally:
            try:
                if process.stderr is not None:
                    process.stderr.close()
            except OSError:
                pass

    @staticmethod
    def _join(state: _TurnState) -> None:
        state.reader.join(timeout=15)
        state.stderr_reader.join(timeout=15)

    @staticmethod
    def _spawned_pids(events_path: Path) -> set[int]:
        pids: set[int] = set()
        if not events_path.is_file():
            return pids
        try:
            lines = events_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            return pids
        for raw in lines:
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("type") in {"runtime.started", "process.spawned"}:
                pid = event.get("pid")
                if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
                    pids.add(pid)
        return pids

    def _kill_tree(self, pid: int) -> None:
        if self._kill_tree_override is not None:
            self._kill_tree_override(pid)
            return
        kill_process_tree(pid)

    def _alive(self, pid: int) -> bool:
        if self._alive_override is not None:
            return bool(self._alive_override(pid))
        return is_pid_alive(pid)


def build_codex_cli_registry(
    service,
    *,
    worktree_dir,
    evidence_dir,
    codex_bin: str = "codex",
    command_builder: Callable[[str, Path], list[str]] | None = None,
    timeout_seconds: float = 60.0,
    env: Mapping[str, str] | None = None,
    kill_tree: Callable[[int], None] | None = None,
    alive_probe: Callable[[int], bool] | None = None,
) -> "CodexCliExecutorAdapter":
    """静态装配 codex_cli 槽位并通过 MandatoryKernelGuard Fail-Closed。"""
    from ..kernel_guard import (
        MandatoryKernelGuard,
        build_default_kernel_components,
    )

    adapter = CodexCliExecutorAdapter(
        worktree_dir=worktree_dir,
        evidence_dir=evidence_dir,
        codex_bin=codex_bin,
        command_builder=command_builder,
        timeout_seconds=timeout_seconds,
        env=env,
        kill_tree=kill_tree,
        alive_probe=alive_probe,
    )
    default = build_default_adapter_registry(service)
    registry = build_adapter_registry(
        executors={
            "codex_cli": adapter,
            "local_deterministic": default.executors["local_deterministic"],
        },
        tool_mcp=default.tool_mcp,
        skills=default.skills,
        git_ci=default.git_ci,
        model_clients=default.model_clients,
    )
    guard = MandatoryKernelGuard(
        service.database,
        components=build_default_kernel_components(service.database),
        adapters=registry,
    )
    guard.verify_ready()
    service.bind_runtime(adapters=registry, kernel_guard=guard)
    return adapter


__all__ = [
    "CodexCliExecutorAdapter",
    "build_codex_cli_registry",
    "is_pid_alive",
    "kill_process_tree",
    "parse_codex_jsonl_usage",
]
