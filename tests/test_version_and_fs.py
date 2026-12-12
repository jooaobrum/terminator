"""S1: `terminator version` (screen 01, criterion 1) and the write guard (must never: writes outside)."""

from __future__ import annotations

import pytest

from terminator import __version__
from terminator.adapters.claude import add_stop_hook, strip_stop_hook
from terminator.core.errors import TerminatorError
from terminator.core.fs import Fs


def test_version_outside_a_repo(tmp_path, monkeypatch, home, run):
    monkeypatch.chdir(tmp_path)
    code, out = run("version")
    assert code == 0
    assert out.startswith(f"terminator {__version__}  ·  Python ")
    assert "not inside a repo" in out
    assert "agent CLIs found: " in out
    assert "next: cd <your agent repo>; terminator init" in out


def test_version_in_a_set_up_repo_names_harness_and_cli(repo, standins, run):
    run("init", "--yes", "--cli", "claude")
    code, out = run("version")
    assert code == 0 and f"harness {__version__} · Claude Code CLI" in out


def test_version_reports_a_missing_cli(tmp_path, monkeypatch, home, run):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    code, out = run("version")
    assert code == 0 and "agent CLIs found: none" in out


def test_fs_refuses_paths_outside_its_roots(tmp_path):
    fs = Fs(tmp_path / "repo")
    with pytest.raises(TerminatorError):
        fs.write(tmp_path / "elsewhere.txt", b"x")
    with pytest.raises(TerminatorError):
        fs.write(tmp_path / "repo" / ".." / "escape.txt", b"x")
    fs.write(tmp_path / "repo" / "a" / "b.txt", b"x")
    assert (tmp_path / "repo/a/b.txt").read_bytes() == b"x"


def test_stop_hook_merge_is_idempotent_and_strips_only_its_entry():
    mine = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}, "model": "x"}
    once = add_stop_hook(mine)
    assert add_stop_hook(once) == once
    assert strip_stop_hook(once) == mine
    assert strip_stop_hook(add_stop_hook({})) == {}
