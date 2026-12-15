from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from terminator.cli import main


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def porcelain(repo: Path) -> list[str]:
    return sorted(git(repo, "status", "--porcelain", "--untracked-files=all").splitlines())


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "terminator-home"
    monkeypatch.setenv("TERMINATOR_HOME", str(path))
    return path


@pytest.fixture
def repo(tmp_path, monkeypatch, home) -> Path:
    """A committed git repo with a .gitignore that has no trailing newline (the hard case for remove)."""
    path = tmp_path / "shop agent"  # a space in the path, on purpose
    path.mkdir()
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    (path / ".gitignore").write_bytes(b"node_modules")
    (path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init")
    monkeypatch.chdir(path)
    return path


def flat(text: str) -> str:
    """Screen text without box drawing and line wrapping, for asserting on sentences."""
    import re

    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", text).split())


@pytest.fixture
def run(capfd):
    """Run the CLI in-process; returns (exit code, stdout), child processes' output included."""

    def _run(*argv: str) -> tuple[int, str]:
        code = main(list(argv))
        return code, capfd.readouterr().out

    return _run


@pytest.fixture(params=["claude", "copilot"])
def cli(request) -> str:
    """Criterion 17: every init/remove test runs for both CLIs."""
    return request.param


AGENTS_DIR = {"claude": ".claude/agents", "copilot": ".github/agents"}
HOOK = {"claude": ".claude/settings.json", "copilot": ".github/hooks/optimizer.json"}


STANDINS = Path(__file__).parent / "standins"


def make_exe(bin_dir: Path, name: str, script: Path) -> Path:
    """A command `name` on PATH that runs `script` with this Python: a .cmd on Windows, a shebang script elsewhere."""
    import os
    import sys

    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        exe = bin_dir / f"{name}.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    return exe


@pytest.fixture
def standins(tmp_path, monkeypatch) -> Path:
    """`claude` and `copilot` stand-ins first on PATH (git and Python stay reachable)."""
    import os

    bin_dir = tmp_path / "standin-bin"
    for name in ("claude", "copilot"):
        make_exe(bin_dir, name, STANDINS / f"{name}.py")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("CLAUDE", raising=False)
    monkeypatch.delenv("COPILOT", raising=False)
    monkeypatch.setenv("MLFLOW_DISABLE_AGENT_HINT", "1")
    return bin_dir


@pytest.fixture
def no_secrets(monkeypatch):
    """No secret-looking variable from this machine (the payload's own rule): screens and counts are the same
    on every machine."""
    import os
    import sys

    scripts = Path(__file__).parent.parent / "src/terminator/payload/common/optimizer/scripts"
    sys.path.insert(0, str(scripts))
    try:
        from session_env import is_secret
    finally:
        sys.path.remove(str(scripts))
        for module in ("session_env", "common"):  # other tests import the pinned scripts from a repo of their own
            sys.modules.pop(module, None)
    for name in [n for n in os.environ if is_secret(n)]:
        monkeypatch.delenv(name)
