"""One `run`, `baseline` or `pilot` at a time per repo: an exclusive lock file in the private folder (door 7, exit 5)."""
from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .errors import RUN_LOCK, TerminatorError

NAME = "run.lock"


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def holder(private_dir: Path) -> dict | None:
    try:
        return json.loads((private_dir / NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _create(path: Path, command: str) -> bool:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "command": command}, f)
    return True


@contextmanager
def hold(private_dir: Path, command: str) -> Iterator[None]:
    """Take the lock or exit 5 naming the PID holding it; a lock whose PID is dead is taken over."""
    path = private_dir / NAME
    private_dir.mkdir(parents=True, exist_ok=True)
    if not _create(path, command):
        current = holder(private_dir) or {}
        pid = int(current.get("pid") or 0)
        if pid_alive(pid) and pid != os.getpid():
            raise TerminatorError(f"terminator {current.get('command', 'run')} is already running here (PID {pid})",
                                  RUN_LOCK, fix="terminator watch   (or stop that one first)")
        path.unlink(missing_ok=True)  # the holder died: take it over
        if not _create(path, command):
            raise TerminatorError("another terminator took the run lock just now", RUN_LOCK, fix="terminator watch")
    try:
        yield
    finally:
        if (holder(private_dir) or {}).get("pid") == os.getpid():
            path.unlink(missing_ok=True)


def live_holders(base: Path) -> list[tuple[Path, dict]]:
    """Every private folder under `base` whose run lock a live process holds: `update` waits for all of them,
    since every repo's loop runs on the installed tool."""
    found = []
    for path in sorted(base.glob(f"*/{NAME}")) if base.is_dir() else []:
        held = holder(path.parent)
        if held and pid_alive(int(held.get("pid") or 0)):
            found.append((path.parent, held))
    return found
