from __future__ import annotations

from typing import Any, Protocol


class HostAdapter(Protocol):
    def status(self) -> dict[str, Any]:
        ...

    def emit(self, event: dict[str, Any]) -> None:
        ...


class LocalOnlyAdapter:
    def status(self) -> dict[str, Any]:
        return {
            "host": "local",
            "connected": False,
            "reason": "no stable external DSH extension interface verified",
        }

    def emit(self, event: dict[str, Any]) -> None:
        return None