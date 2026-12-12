"""`terminator update` (criterion 45): upgrade the tool itself with the installer that installed it."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from terminator.core.errors import UPDATE, TerminatorError

SOURCE = "git+https://github.com/jooaobrum/terminator"


def source() -> str:
    """Where the new version comes from; TERMINATOR_SOURCE points elsewhere (a fork, a local checkout in CI)."""
    return os.environ.get("TERMINATOR_SOURCE") or SOURCE


@dataclass(frozen=True)
class Installer:
    name: str  # "uv tool", "pipx" or "pip"
    command: tuple[str, ...]


def detect(prefix: Optional[Path] = None) -> Optional[Installer]:
    """Which installer put this tool where it is, read from the environment it runs in."""
    prefix = Path(prefix or sys.prefix)
    src = source()
    if (prefix / "uv-receipt.toml").exists():  # uv tool install writes it into the tool's environment
        uv = shutil.which("uv")
        return Installer("uv tool", (uv, "tool", "install", "--force", "--reinstall", src)) if uv else None
    if (prefix / "pipx_metadata.json").exists():  # pipx writes it into each app's venv
        pipx = shutil.which("pipx")
        return Installer("pipx", (pipx, "install", "--force", src)) if pipx else None
    if importlib.util.find_spec("pip") is None:  # no pip in this environment: nothing can upgrade it in place
        return None
    return Installer("pip", (sys.executable, "-m", "pip", "install", "--upgrade", src))


def manual_command() -> str:
    return f"uv tool install --force {source()}   (or: pipx install --force {source()})"


def require(prefix: Optional[Path] = None) -> Installer:
    installer = detect(prefix)
    if installer is None:
        raise TerminatorError("cannot tell how terminator was installed", UPDATE,
                              fix=manual_command())
    return installer


# Windows: the running terminator.exe and its venv's python.exe are locked until this process exits, so the
# upgrade runs in a detached process that waits for this one, then logs the installer's output.
WAITER = r"""
import subprocess, sys, time, ctypes
pid, log, cmd = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
SYNCHRONIZE = 0x00100000
handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
if handle:
    ctypes.windll.kernel32.WaitForSingleObject(handle, 120000)
    ctypes.windll.kernel32.CloseHandle(handle)
time.sleep(2)  # the terminator.exe launcher exits just after its Python
with open(log, "a", encoding="utf-8") as f:
    f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " $ " + " ".join(cmd) + "\n")
    f.flush()
    code = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT)
    f.write(f"exit {code}\n")
"""


def base_python() -> str:
    """A Python outside the tool's environment, which the installer is about to replace."""
    return getattr(sys, "_base_executable", None) or sys.executable


def start_detached(installer: Installer, log: Path) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    subprocess.Popen([base_python(), "-c", WAITER, str(os.getpid()), str(log), *installer.command],
                     creationflags=flags, close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def run_now(installer: Installer) -> int:
    return subprocess.call(list(installer.command))
