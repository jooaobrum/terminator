"""Every write terminator makes goes through here, and here only lands inside the repo or the private folder (AD-002)."""

from __future__ import annotations

import shutil
from pathlib import Path

from terminator.core.errors import FAILURE, TerminatorError


class Fs:
    def __init__(self, *allowed: Path):
        self.allowed = [p.resolve() for p in allowed]

    def _check(self, path: Path) -> Path:
        resolved = path.resolve()
        if not any(resolved == a or a in resolved.parents for a in self.allowed):
            raise TerminatorError(f"refusing to write outside the repo and the private folder: {path}", FAILURE)
        return resolved

    def write(self, path: Path, data: bytes) -> None:
        self._check(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def delete(self, path: Path) -> None:
        self._check(path)
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()

    def prune_empty_dirs(self, path: Path, stop: Path) -> None:
        """Delete `path`'s now-empty parent folders up to, not including, `stop`."""
        current = path.parent
        stop = stop.resolve()
        while current.resolve() != stop and stop in current.resolve().parents:
            self._check(current)
            cache = current / "__pycache__"  # Python's bytecode of the harness scripts that were just deleted
            if cache.is_dir() and all(p.suffix == ".pyc" for p in cache.iterdir()):
                shutil.rmtree(cache)
            try:
                current.rmdir()
            except OSError:
                return
            current = current.parent
