"""S7: `version`, `upgrade` and `update` (plan criteria 41-45, 42a, 43a)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from terminator import __version__
from terminator.core import lock as lockmod
from terminator.core import update
from terminator.core.lock import ADOPTED, Entry, sha256
from terminator.core.repo import require_private

PY = sys.executable
OLD = "0.0.1"
PROCEDURE = ".optimizer/procedures/round-propose.md"  # unedited: replaced
GONE = ".optimizer/scripts/old_helper.py"  # shipped by the old version only: deleted while unedited


def init(run, cli: str) -> None:
    models = ["--strong-model", "gpt-5", "--cheap-model", "gpt-5-mini"] if cli == "copilot" else []
    code, out = run("init", "--yes", "--cli", cli, "--python", PY, *models)
    assert code == 0, out


def make_old(repo: Path, cli: str) -> dict:
    """Turn the set-up repo into one set up by an older version: its lock, an older procedure, a file the new
    version dropped, an agent file the new version changed, and a file the new version adds."""
    lock = lockmod.read(repo)
    by_path = {e.path: e for e in lock.files}
    agents = ".claude/agents" if cli == "claude" else ".github/agents"
    agent = f"{agents}/builder.md"
    changes = {PROCEDURE: b"old procedure\n", GONE: b"print('old')\n"}
    old_agent = (repo / agent).read_text(encoding="utf-8").replace("\n---\n", "\n---\nOLD LINE\n", 1)
    changes[agent] = old_agent.encode("utf-8")
    for path, data in changes.items():
        (repo / path).write_bytes(data)
        if path in by_path:
            by_path[path].sha256 = sha256(data)
        else:
            lock.files.append(Entry(path, "owned", sha256(data)))
    added = ".optimizer/procedures/setup-architecture.md"  # pretend the old version did not ship it
    (repo / added).unlink()
    lock.files = [e for e in lock.files if e.path != added]
    lock.version = OLD
    lock.write(repo)
    return {"agent": agent, "added": added}


@pytest.mark.parametrize("cli_name", ["claude", "copilot"])
def test_upgrade_replaces_unedited_files_and_keeps_edits(repo, standins, run, cli_name):  # criteria 41, 42
    init(run, cli_name)
    old = make_old(repo, cli_name)
    hints = repo / ".optimizer/hints.md"
    hints.write_text(hints.read_text(encoding="utf-8") + "\n- H1: my own idea\n", encoding="utf-8")  # an edit
    lock = lockmod.read(repo)  # the old version shipped another hints.md: this version has news for it
    next(e for e in lock.files if e.path == ".optimizer/hints.md").sha256 = sha256(b"old hints\n")
    lock.write(repo)
    private = require_private(repo).path
    from test_review_findings import record_baseline

    record_baseline(repo)  # a baseline was recorded, on the old version's files

    code, out = run("upgrade")
    assert code == 0, out
    assert f"harness {OLD} → {__version__}" in out
    assert "kept" in out and ".optimizer/hints.md" in out and "(you edited them)" in out
    assert "protected-file hashes refreshed · lock file updated" in out
    assert out.rstrip().splitlines()[-1] == "next: terminator doctor"

    assert b"old procedure" not in (repo / PROCEDURE).read_bytes()  # replaced
    assert not (repo / GONE).exists()  # dropped by the new version
    assert (repo / old["added"]).exists()  # new in this version
    agent = (repo / old["agent"]).read_text(encoding="utf-8")
    assert "OLD LINE" not in agent and "MODEL_ID" not in agent  # replaced, with the models init set
    if cli_name == "copilot":
        assert "gpt-5" in agent
    assert "my own idea" in hints.read_text(encoding="utf-8")  # kept
    assert (repo / ".optimizer/hints.md.terminator-new").exists()

    lock = lockmod.read(repo)
    assert lock.version == __version__
    entries = {e.path: e for e in lock.files}
    assert entries[PROCEDURE].sha256 == sha256((repo / PROCEDURE).read_bytes())
    assert GONE not in entries and old["added"] in entries
    hashes = json.loads((private / "protected.sha256.json").read_text(encoding="utf-8"))
    assert ".optimizer/scripts/eval.py" in hashes

    code, out = run("upgrade")  # twice: nothing left to do
    assert code == 0 and "up to date" in out


def test_upgrade_keeps_adopted_files(repo, standins, run):  # criterion 42a
    init(run, "claude")
    lock = lockmod.read(repo)
    hints = repo / ".optimizer/hints.md"
    hints.write_text("mine\n", encoding="utf-8")
    for e in lock.files:
        if e.path == ".optimizer/hints.md":
            e.mode, e.sha256 = ADOPTED, sha256(b"mine\n")
    lock.write(repo)
    code, out = run("upgrade")  # the same version: nothing new to show beside it
    assert code == 0, out
    assert hints.read_text(encoding="utf-8") == "mine\n"
    assert not (repo / ".optimizer/hints.md.terminator-new").exists()
    lock = lockmod.read(repo)
    lock.version = OLD
    lock.write(repo)
    code, out = run("upgrade")  # from an older version: the new one is written beside it
    assert code == 0, out
    assert hints.read_text(encoding="utf-8") == "mine\n"
    assert (repo / ".optimizer/hints.md.terminator-new").exists()


def test_upgrade_as_json(repo, standins, run):
    init(run, "claude")
    make_old(repo, "claude")
    code, out = run("upgrade", "--json")
    obj = json.loads(out)
    assert code == 0 and obj["from"] == OLD and obj["to"] == __version__ and PROCEDURE in obj["updated"]


def test_version_says_upgrade_available(repo, standins, run):  # criterion 44
    init(run, "claude")
    code, out = run("version")
    assert "upgrade available" not in out
    make_old(repo, "claude")
    code, out = run("version")
    assert code == 0 and f"harness {OLD}" in out and "upgrade available" in out
    assert out.rstrip().splitlines()[-1] == "next: terminator upgrade"


def test_run_on_an_older_harness_says_upgrade_available_once(repo, standins, run):  # criterion 43a
    init(run, "claude")
    make_old(repo, "claude")
    code, out = run("run")
    assert out.count("upgrade available") == 1
    assert "No baseline yet" in out  # it ran, on the repo's pinned scripts


def test_a_newer_lock_schema_stops_every_command(repo, standins, run):  # criterion 43a
    init(run, "claude")
    path = repo / ".optimizer/terminator.lock"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["schema"], data["version"] = 99, "9.0.0"
    path.write_text(json.dumps(data), encoding="utf-8")
    for argv in (["status"], ["run"], ["upgrade"], ["version"], ["remove", "--yes"]):
        code, out = run(*argv)
        assert code == 2 and "this repo needs terminator >= 9.0.0" in out, (argv, out)


# --- update (criterion 45) ----------------------------------------------------------------------------------

def fake_tool(bin_dir: Path, name: str, log: Path) -> None:
    from conftest import make_exe

    script = bin_dir.parent / f"{name}_fake.py"
    script.write_text(f"import sys\nopen({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n",
                      encoding="utf-8")
    make_exe(bin_dir, name, script)


@pytest.mark.parametrize("marker, name", [("uv-receipt.toml", "uv"), ("pipx_metadata.json", "pipx")])
def test_detects_the_installer_from_the_install_location(tmp_path, monkeypatch, marker, name):
    prefix = tmp_path / "env"
    prefix.mkdir()
    (prefix / marker).write_text("", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    fake_tool(bin_dir, name, tmp_path / "calls.log")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    installer = update.detect(prefix)
    assert installer.name == ("uv tool" if name == "uv" else "pipx")
    assert installer.command[-1] == update.SOURCE


def test_pip_when_no_tool_installed_it(tmp_path, monkeypatch):
    monkeypatch.setattr(update.importlib.util, "find_spec", lambda name: object())  # pip is there
    installer = update.detect(tmp_path)
    assert installer.name == "pip" and installer.command[:3] == (sys.executable, "-m", "pip")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows starts it detached: the CI job checks that")
def test_update_runs_the_installer_from_the_source(repo, standins, run, tmp_path, monkeypatch):
    prefix = tmp_path / "env"
    prefix.mkdir()
    (prefix / "uv-receipt.toml").write_text("", encoding="utf-8")
    calls = tmp_path / "calls.log"
    fake_tool(tmp_path / "bin", "uv", calls)
    monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("TERMINATOR_SOURCE", "git+file:///somewhere/terminator@v9")
    monkeypatch.setattr(sys, "prefix", str(prefix))
    code, out = run("update")
    assert code == 0, out
    assert calls.read_text(encoding="utf-8").split() == ["tool", "install", "--force", "--reinstall",
                                                         "git+file:///somewhere/terminator@v9"]
    assert out.rstrip().splitlines()[-1] == "next: terminator version"


def test_update_without_a_known_installer_exits_6(repo, run, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(update.importlib.util, "find_spec", lambda name: None)
    code, out = run("update")
    assert code == 6 and "uv tool install --force" in out


def test_update_while_a_run_holds_the_lock_exits_5(repo, standins, run):
    init(run, "claude")
    private = require_private(repo).path
    (private / "run.lock").write_text(json.dumps({"pid": os.getpid(), "command": "run"}), encoding="utf-8")
    code, out = run("update")
    assert code == 5 and str(os.getpid()) in out
