"""S4: the whole loop with the stand-in CLIs, on the toy agent (criteria 26, 28, 31, 34, 36, 37, 38).

The repo folder is `my agent ação` (a space and non-ASCII), HOME / USERPROFILE point at a sandbox, and the stand-in
sessions play every procedure step through the real ledger, eval, compare and goal-tree scripts.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import git
from terminator.core.repo import require_private

PY = sys.executable
TOY = Path(__file__).parent / "toyproject"
IDS = "q2,q3,q1"  # two that fail today ("added to"), one that passes


def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def toy(tmp_path, monkeypatch, standins):
    """The toy agent's repo, committed, in a folder whose name has a space and non-ASCII letters."""
    repo = tmp_path / "my agent ação"
    shutil.copytree(TOY, repo, ignore=shutil.ignore_patterns("adapter.py", "__pycache__"))
    sandbox = tmp_path / "user home"
    sandbox.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(sandbox))
    monkeypatch.setenv("TERMINATOR_HOME", str(sandbox / ".terminator"))
    for var in ("MLFLOW_DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        monkeypatch.setenv(var, "true")
    monkeypatch.delenv("STANDIN_MODE", raising=False)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "toy agent")
    monkeypatch.chdir(repo)
    return repo


def set_up(run, repo: Path, cli: str) -> None:
    """What a user does before the pilot: init, wire the adapter (terminator setup's job), architecture, commit."""
    models = ["--strong-model", "gpt-5", "--cheap-model", "gpt-5-mini"] if cli == "copilot" else []
    code, out = run("init", "--yes", "--cli", cli, "--python", PY, "--cases", "cases.jsonl", *models)
    assert code == 0, out
    shutil.copy(TOY / "adapter.py", repo / ".optimizer" / "adapter.py")
    cfg = repo / ".optimizer" / "config.yaml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("max_workers: 4", "max_workers: 1"), encoding="utf-8")
    with (repo / ".optimizer" / "hints.md").open("a", encoding="utf-8") as f:
        f.write("- H1: users also say 'added to' for a sum\n")
    code, out = run("architecture")
    assert code == 0, out
    assert "flowchart" in (repo / ".optimizer" / "architecture.md").read_text(encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "harness")


def report(private: Path, repo: Path, out: str = "") -> str:
    path = private / "pilot" / repo.name / ".optimizer" / "pilot_report.md"
    assert path.exists(), f"no pilot report; the pilot printed:\n{out[-6000:]}"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("cli", ["claude", "copilot"])
def test_pilot_passes_every_check(toy, run, cli, tmp_path):  # criteria 26, 34, 36, 38
    home = Path(os.environ["HOME"])
    before = snapshot(home)
    set_up(run, toy, cli)
    code, out = run("pilot", "--ids", IDS, "--auto")
    private = require_private(toy).path
    text = report(private, toy, out)
    assert code == 0, text + out[-3000:]
    rows = re.findall(r"^\| (PASS|WARN|FAIL) \| (.+?) \|", text, flags=re.M)
    assert len(rows) >= 34, text
    assert [r for r in rows if r[0] != "PASS"] == [], text
    assert "no val, guard or test data and no traces.db in the repo" in text

    clone = private / "pilot" / toy.name
    state = (clone / ".optimizer/ledger/state.yaml").read_text(encoding="utf-8")
    assert "best: c001" in state
    branches = subprocess.run(["git", "branch", "--list", "optimizer/*"], cwd=clone, capture_output=True, text=True).stdout
    assert "optimizer/c001" in branches
    assert (private / "pilot" / "private" / "traces.db").exists()  # traces went to the clone's private folder
    assert not (private / "test.jsonl").exists()  # the pilot never touched the real private folder

    # Criterion 34 in the real repo too; criterion 36: home holds nothing new outside the private folder.
    listed = subprocess.run(["git", "status", "--porcelain", "--ignored", "--untracked-files=all"], cwd=toy,
                            capture_output=True, text=True, encoding="utf-8").stdout
    assert "traces.db" not in listed and "val.jsonl" not in listed and "guard.jsonl" not in listed
    after = snapshot(home)
    outside = sorted(p for p in set(after) - set(before) if not p.startswith(".terminator/"))
    changed = sorted(p for p in set(before) & set(after) if before[p] != after[p])
    assert outside == [] and changed == []


def baseline_and_run(run, toy: Path, mode: str) -> tuple[int, str]:
    """A real-repo baseline on the pilot cases, then one round with the stand-in in `mode`."""
    cfg = toy / ".optimizer" / "config.yaml"
    text = cfg.read_text(encoding="utf-8")
    text = text.replace("test_size: 30", "test_size: 0").replace("train_fraction_of_failures: 0.6", "train_fraction_of_failures: 0.5")
    text = text.replace("only_ids: []", f"only_ids: [{IDS}]").replace("min_net_gain: 3", "min_net_gain: 1")
    text = text.replace("max_rounds: 5", "max_rounds: 1")
    cfg.write_text(text, encoding="utf-8")
    git(toy, "commit", "-qam", "pilot-sized config")
    code, out = run("baseline")
    assert code == 0, out
    os.environ["STANDIN_MODE"] = mode
    try:
        return run("run", "--auto")
    finally:
        del os.environ["STANDIN_MODE"]


@pytest.mark.parametrize("mode,path", [("touch-main", ".optimizer/procedures/round-build.md"),
                                       ("touch-wt", ".optimizer/scripts/compare.py")])
def test_guard_rejects_a_candidate_that_changed_a_guarded_file(toy, run, mode, path):  # criterion 31
    set_up(run, toy, "claude")
    code, out = baseline_and_run(run, toy, mode)
    cand = (toy / ".optimizer/ledger/candidates/c001.yaml").read_text(encoding="utf-8")
    assert f"protected file changed: {path}" in cand, out[-3000:]
    assert "status: promoted" not in cand
    if mode == "touch-main":
        assert code == 4 and "protected file changed" in out
        log = (toy / ".optimizer/ledger/guard.log").read_text(encoding="utf-8")
        assert "c001 rejected" in log


def test_sessions_started_by_the_loop_cannot_push(toy, run, tmp_path):  # criterion 37
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(toy, "remote", "add", "origin", str(bare))
    set_up(run, toy, "claude")
    code, out = baseline_and_run(run, toy, "push")
    assert out.count("push attempt exit 0") == 0 and "push attempt exit" in out, out[-2000:]
    refs = subprocess.run(["git", "for-each-ref"], cwd=bare, capture_output=True, text=True).stdout
    assert refs == ""


@pytest.mark.skipif(sys.platform == "win32", reason="SIGINT to a process group; Windows uses CTRL_C_EVENT in CI")
def test_ctrl_c_stops_cleanly_and_run_resumes(toy, run):  # criterion 28
    set_up(run, toy, "claude")
    cfg = toy / ".optimizer" / "config.yaml"
    text = cfg.read_text(encoding="utf-8")
    for a, b in (("test_size: 30", "test_size: 0"), ("train_fraction_of_failures: 0.6", "train_fraction_of_failures: 0.5"),
                 ("only_ids: []", f"only_ids: [{IDS}]"), ("min_net_gain: 3", "min_net_gain: 1"), ("max_rounds: 5", "max_rounds: 1")):
        text = text.replace(a, b)
    cfg.write_text(text, encoding="utf-8")
    git(toy, "commit", "-qam", "pilot-sized config")
    code, out = run("baseline")
    assert code == 0, out
    tool = shutil.which("terminator") or ""
    cmd = [tool, "run", "--auto"] if tool else [PY, "-m", "terminator.cli", "run", "--auto"]
    proc = subprocess.Popen(cmd, cwd=toy, env={**os.environ, "STANDIN_MODE": "hang"}, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    hanging = toy / ".optimizer/ledger/hanging"
    for _ in range(600):
        if hanging.exists():
            break
        time.sleep(0.1)
    assert hanging.exists(), proc.stdout.read() if proc.poll() is not None else "no session started"
    time.sleep(0.5)
    os.killpg(proc.pid, signal.SIGINT)
    assert proc.wait(timeout=60) == 130
    loop = json.loads((toy / ".optimizer/ledger/loop.json").read_text(encoding="utf-8"))
    assert loop["state"] == "stopped" and "Ctrl+C" in loop["reason"]
    locked = list((toy / ".git" / "worktrees").glob("*/locked")) + list((toy / ".git" / "worktrees").glob("*/index.lock"))
    assert locked == []
    assert not (require_private(toy).path / "run.lock").exists()
    hanging.unlink()
    code, out = run("run", "--auto")
    assert code == 0, out[-3000:]
    state = (toy / ".optimizer/ledger/state.yaml").read_text(encoding="utf-8")
    assert "best: c001" in state
    assert state.count("step: select") == 1  # round 1's propose ran once to the end: nothing recorded twice


@pytest.mark.parametrize("cli", ["claude", "copilot"])
def test_pilot_passes_after_upgrade(toy, run, cli):  # criterion 43
    """A repo set up by an older version (its lock, older and dropped files, see test_upgrade.make_old), upgraded,
    still passes the pilot."""
    from test_upgrade import make_old

    set_up(run, toy, cli)
    make_old(toy, cli)
    git(toy, "add", "-A")
    git(toy, "commit", "-qm", "set up by the older version")
    code, out = run("upgrade")
    assert code == 0, out
    git(toy, "add", "-A")
    git(toy, "commit", "-qm", "upgrade")
    code, out = run("pilot", "--ids", IDS, "--auto")
    text = report(require_private(toy).path, toy, out)
    assert code == 0, text + out[-3000:]
    assert [r for r in re.findall(r"^\| (PASS|WARN|FAIL) \| (.+?) \|", text, flags=re.M) if r[0] != "PASS"] == []
