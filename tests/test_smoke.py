"""S8: `terminator smoke --real` against the stand-in CLIs (criterion 46). The owner runs it against the real ones."""

from __future__ import annotations

import sys

import pytest

PY = sys.executable


@pytest.fixture
def sandbox_home(tmp_path, monkeypatch):
    home = tmp_path / "user home"
    home.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    monkeypatch.delenv("STANDIN_MODE", raising=False)
    return home


def init(run, cli: str) -> None:
    models = ["--strong-model", "gpt-5", "--cheap-model", "gpt-5-mini"] if cli == "copilot" else []
    code, out = run("init", "--yes", "--cli", cli, "--python", PY, *models)
    assert code == 0, out


@pytest.mark.parametrize("cli", ["claude", "copilot"])
def test_real_smoke_passes_every_check(repo, standins, run, sandbox_home, cli):
    init(run, cli)
    code, out = run("smoke", "--real")
    assert code == 0, out
    for check in ("non-interactive session", "subagent call", "stop hook", "harness agents load",
                  "a session cannot git push", "CLI settings, sign-in unchanged"):
        assert check in out, (check, out)
    assert not [line for line in out.splitlines() if line.lstrip("│ ").startswith("✗")], out


@pytest.mark.parametrize("cli", ["claude", "copilot"])
def test_real_smoke_names_the_check_that_failed(repo, standins, run, sandbox_home, monkeypatch, cli):
    init(run, cli)
    monkeypatch.setenv("STANDIN_MODE", "touch-settings")
    code, out = run("smoke", "--real")
    assert code == 1
    failed = [line for line in out.splitlines() if line.lstrip("│ ").startswith("✗")]
    assert len(failed) == 1 and "CLI settings, sign-in unchanged" in failed[0] and "settings" in failed[0], out
