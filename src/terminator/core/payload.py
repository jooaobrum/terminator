"""The harness files a repo gets: the shared `.optimizer/` plus the chosen CLI's agents and hook.

They are stored without leading dots (`optimizer/`, `dot-gitignore`) so packaging tools never skip them.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import PurePosixPath

from terminator.adapters import Adapter

STRONG, CHEAP = "STRONG_MODEL_ID", "CHEAP_MODEL_ID"


@dataclass(frozen=True)
class PayloadFile:
    path: str  # repo-relative, "/"-separated
    data: bytes


def _repo_path(rel: PurePosixPath) -> str:
    parts = list(rel.parts)
    parts[0] = "." + parts[0]  # optimizer -> .optimizer, claude -> .claude, github -> .github
    parts = ["." + p[len("dot-"):] if p.startswith("dot-") else p for p in parts]
    return "/".join(parts)


def _walk(folder) -> list[tuple[PurePosixPath, bytes]]:
    out = []

    def visit(node, rel: PurePosixPath) -> None:
        for child in sorted(node.iterdir(), key=lambda c: c.name):
            if child.name == "__pycache__":
                continue
            if child.is_dir():
                visit(child, rel / child.name)
            else:
                out.append((rel / child.name, child.read_bytes()))

    visit(folder, PurePosixPath())
    return out


def files(adapter: Adapter, strong_model: str = "", cheap_model: str = "") -> list[PayloadFile]:
    """Owned files for this CLI. Merged JSON files (e.g. .claude/settings.json) are not in this list."""
    root = resources.files("terminator") / "payload"
    merged = {m.path for m in adapter.merged_json}
    strong = strong_model or adapter.default_models[0]
    cheap = cheap_model or adapter.default_models[1]
    out = []
    for folder in ("common", adapter.payload_dir):
        for rel, data in _walk(root / folder):
            path = _repo_path(rel)
            if path in merged:
                continue
            if path.startswith(adapter.agents_dir + "/"):
                if strong:
                    data = data.replace(STRONG.encode(), strong.encode())
                if cheap:
                    data = data.replace(CHEAP.encode(), cheap.encode())
            out.append(PayloadFile(path, data))
    return out
