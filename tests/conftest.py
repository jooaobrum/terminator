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


@pytest.fixture
def run(capsys):
    """Run the CLI in-process; returns (exit code, stdout)."""

    def _run(*argv: str) -> tuple[int, str]:
        code = main(list(argv))
        return code, capsys.readouterr().out

    return _run


@pytest.fixture(params=["claude", "copilot"])
def cli(request) -> str:
    """Criterion 17: every init/remove test runs for both CLIs."""
    return request.param


AGENTS_DIR = {"claude": ".claude/agents", "copilot": ".github/agents"}
HOOK = {"claude": ".claude/settings.json", "copilot": ".github/hooks/optimizer.json"}
