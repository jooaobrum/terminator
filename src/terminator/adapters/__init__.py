"""One adapter per agent CLI. This package is the only place that branches on the CLI's name (AD-001)."""

from __future__ import annotations

from terminator.adapters.base import Adapter, CliInfo
from terminator.adapters.claude import CLAUDE
from terminator.adapters.copilot import COPILOT

ADAPTERS: dict[str, Adapter] = {a.name: a for a in (CLAUDE, COPILOT)}


def get(name: str) -> Adapter:
    try:
        return ADAPTERS[name]
    except KeyError:
        raise ValueError(f"unknown agent CLI {name!r}: choose one of {', '.join(ADAPTERS)}") from None


__all__ = ["ADAPTERS", "Adapter", "CliInfo", "get"]
