"""Where things are: the repo's main checkout, the private folder outside it, and the per-clone repo id."""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from terminator.core.errors import PREREQUISITE, USAGE, TerminatorError

LOCK_PATH = ".optimizer/terminator.lock"
REPO_ID_PATH = ".optimizer/.bin/repo-id"
GITIGNORE_ENTRIES = (".optimizer/worktrees/", ".optimizer/.bin/")


def _git(args: list[str], cwd: Path) -> Optional[str]:
    try:
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def find_root(cwd: Path) -> Optional[Path]:
    """The main checkout's root, also from inside one of its worktrees (break round H2)."""
    common = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd)
    top = _git(["rev-parse", "--show-toplevel"], cwd)
    if common is None or top is None:
        return None
    common_path = Path(common)
    if common_path.name == ".git":
        return common_path.parent.resolve()
    return Path(top).resolve()  # a bare or unusual layout: fall back to this working tree


def require_root(cwd: Path) -> Path:
    root = find_root(cwd)
    if root is None:
        raise TerminatorError("not a git repository", PREREQUISITE, fix="git init")
    return root


def home() -> Path:
    """TERMINATOR_HOME, or ~/.terminator. A relative value is refused: it moves with the current folder (H4)."""
    value = os.environ.get("TERMINATOR_HOME", "")
    if value:
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise TerminatorError("private folder must be an absolute path outside the repo", USAGE,
                                  fix=f"set TERMINATOR_HOME to an absolute path (it is {value!r})")
        return path.resolve()
    return (Path.home() / ".terminator").resolve()


def _inside(path: Path, root: Path) -> bool:
    path, root = path.resolve(), root.resolve()
    return path == root or root in path.parents


def check_outside(folder: Path, root: Path) -> None:
    """The private folder must never be inside the repo or one of its worktrees (must never: data in git)."""
    roots = [root, *_worktrees(root)]
    for r in roots:
        if _inside(folder, r):
            raise TerminatorError("private folder must be an absolute path outside the repo", USAGE,
                                  fix=f"set TERMINATOR_HOME to a folder outside {r}")


def _worktrees(root: Path) -> list[Path]:
    out = _git(["worktree", "list", "--porcelain"], root) or ""
    return [Path(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "repo"


def read_repo_id(root: Path) -> Optional[str]:
    path = root / REPO_ID_PATH
    if not path.exists():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value or None


def new_repo_id(root: Path, base: Path) -> str:
    """`<repo folder name>-<4 hex>` as screen 03 draws it; re-drawn when the folder already exists."""
    while True:
        candidate = f"{slug(root.name)}-{secrets.token_hex(2)}"
        if not (base / candidate).exists():
            return candidate


@dataclass(frozen=True)
class Private:
    """The private folder of one clone: test/val/guard data, hashes, traces, saved originals."""

    path: Path

    @property
    def originals(self) -> Path:
        return self.path / "originals"

    def write_origin(self, root: Path, repo_id: str) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        origin = {"repo_root": str(root), "repo_id": repo_id,
                  "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        (self.path / "origin.json").write_text(json.dumps(origin, indent=2) + "\n", encoding="utf-8")


def private_for(root: Path, repo_id: str) -> Private:
    base = home()
    check_outside(base, root)
    return Private(base / repo_id)


def folders_for_root(root: Path) -> list[str]:
    """Private folders whose origin.json names this repo root: the candidates for `init --relink`."""
    base = home()
    found = []
    if not base.is_dir():
        return found
    for origin in sorted(base.glob("*/origin.json")):
        try:
            data = json.loads(origin.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if Path(data.get("repo_root", "")).resolve() == root.resolve():
            found.append(origin.parent.name)
    return found


def require_private(root: Path) -> Private:
    """Every command but `init` uses this: it never mints an id (break round H3)."""
    repo_id = read_repo_id(root)
    if repo_id is None:
        candidates = folders_for_root(root)
        raise TerminatorError(
            "repo id missing: this clone is not linked to a private folder", PREREQUISITE,
            fix=(f"terminator init --relink {candidates[0]}" if candidates
                 else "terminator init   (a new private folder; or --relink <id> to use one you copied here)"),
            details=[f"private folder for this repo: {c}" for c in candidates],
        )
    return private_for(root, repo_id)
