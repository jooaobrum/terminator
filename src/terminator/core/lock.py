"""`.optimizer/terminator.lock` (plan door 2): the version, the CLI and every file terminator manages."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

from terminator.core.errors import USAGE, TerminatorError
from terminator.core.repo import LOCK_PATH

SCHEMA = 1
SUPPORTED_SCHEMAS = (SCHEMA - 1, SCHEMA)

OWNED = "owned"  # written by terminator; replaced by upgrade and deleted by remove while unedited
ADOPTED = "adopted"  # found in the repo at `init --adopt`: the user's, never replaced or deleted
MERGED = "merged"  # the user's file with terminator's block or entry in it; original bytes saved


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> Optional[str]:
    return sha256(path.read_bytes()) if path.is_file() else None


@dataclass
class Entry:
    path: str
    mode: str
    sha256: Optional[str] = None  # content after terminator wrote it (owned, merged) or found (adopted)
    original: Optional[str] = None  # merged, or owned after --force: the user's bytes under <private>/originals
    part: Optional[str] = None  # merged: what terminator added ("gitignore block", "stop hook")

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class Lock:
    version: str
    cli: str
    files: list[Entry] = field(default_factory=list)
    schema: int = SCHEMA

    def to_json(self) -> dict:
        return {"schema": self.schema, "version": self.version, "cli": self.cli,
                "files": [e.to_json() for e in self.files]}

    def write(self, root: Path) -> None:
        path = root / LOCK_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_json(), indent=2) + "\n", encoding="utf-8")


def read(root: Path) -> Optional[Lock]:
    path = root / LOCK_PATH
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TerminatorError(f"{LOCK_PATH} is not valid JSON ({exc.msg})", USAGE,
                              fix=f"restore it from git: git checkout -- {LOCK_PATH}") from None
    schema = int(data.get("schema", 0))
    if schema not in SUPPORTED_SCHEMAS:
        raise TerminatorError(f"this repo needs terminator >= {data.get('version', '?')}", USAGE,
                              fix="terminator update")
    files = [Entry(**{k: e.get(k) for k in ("path", "mode", "sha256", "original", "part")})
             for e in data.get("files", [])]
    return Lock(version=data["version"], cli=data["cli"], files=files, schema=schema)


def require(root: Path) -> Lock:
    lock = read(root)
    if lock is None:
        raise TerminatorError("this repo is not set up yet", USAGE, fix="terminator init")
    return lock
