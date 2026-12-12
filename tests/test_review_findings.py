"""The review's confirmed findings, each kept as the probe that showed it (fix pass of productize-cli)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from conftest import git, porcelain
from terminator.core.repo import read_repo_id, require_private

PY = sys.executable


def init(run, cli: str = "claude") -> None:
    models = ["--strong-model", "gpt-5", "--cheap-model", "gpt-5-mini"] if cli == "copilot" else []
    code, out = run("init", "--yes", "--cli", cli, "--python", PY, *models)
    assert code == 0, out


def pinned(repo: Path, code: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """The repo's pinned scripts, run by hand: no OPTIMIZER_PRIVATE_DIR unless given."""
    full = {k: v for k, v in os.environ.items() if k not in ("OPTIMIZER_PRIVATE_DIR", "OPTIMIZER_SESSION")}
    prelude = "import sys, json; sys.path.insert(0, '.optimizer/scripts')\n"
    return subprocess.run([PY, "-c", prelude + code], cwd=repo, env={**full, **(env or {})}, capture_output=True,
                          text=True, encoding="utf-8")


def record_baseline(repo: Path) -> Path:
    """What `terminator baseline` stores: the protected-file hashes, in the private folder."""
    p = pinned(repo, "from common import load_config, private_dir, sha256_protected\n"
                     "cfg = load_config(); d = private_dir(cfg); d.mkdir(parents=True, exist_ok=True)\n"
                     "(d / 'protected.sha256.json').write_text(json.dumps(sha256_protected(cfg)))")
    assert p.returncode == 0, p.stderr
    return require_private(repo).path / "protected.sha256.json"


def test_a_fresh_clone_of_a_set_up_repo_links_with_init(repo, standins, run, tmp_path):  # finding 1 (Q7, door 3)
    init(run)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "harness")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(repo), str(clone))
    os.chdir(clone)
    code, out = run("baseline")
    assert code == 3 and "terminator init" in out  # no repo id yet: the fix names init
    code, out = run("init")
    assert code == 0, out
    assert "linked this clone to" in out and "next: terminator baseline" in out
    assert read_repo_id(clone) not in (None, read_repo_id(repo))  # its own private folder
    assert porcelain(clone) == []  # the link is ignored by git
    code, out = run("init")
    assert code == 2 and "already set up" in out


def test_upgrade_never_accepts_a_changed_protected_file(repo, standins, run):  # finding 2 (criterion 31)
    init(run)
    hashes = record_baseline(repo)
    before = hashes.read_text(encoding="utf-8")
    eval_py = repo / ".optimizer/scripts/eval.py"
    eval_py.write_text(eval_py.read_text(encoding="utf-8") + "\nTAMPERED = 1\n", encoding="utf-8")
    code, out = run("upgrade")
    assert code == 0, out
    assert "protected-file hashes not refreshed" in out and ".optimizer/scripts/eval.py" in out
    assert hashes.read_text(encoding="utf-8") == before  # NEEDS A FIX stays
    assert "TAMPERED" in eval_py.read_text(encoding="utf-8")


def test_scripts_run_by_hand_find_the_private_folder(repo, standins, run):  # finding 3 (`ledger.py rehash`)
    init(run)
    p = pinned(repo, "from common import load_config, private_dir\nprint(private_dir(load_config()))")
    assert p.returncode == 0, p.stderr
    assert Path(p.stdout.strip()) == require_private(repo).path


def test_init_after_remove_reuses_the_private_folder(repo, standins, run):  # finding 4 (screen 16)
    init(run)
    first = read_repo_id(repo)
    (require_private(repo).path / "test.jsonl").write_text('{"id": 1}\n', encoding="utf-8")  # a frozen test set
    code, out = run("remove", "--yes")
    assert code == 0, out
    code, out = run("init", "--yes", "--cli", "claude", "--python", PY)
    assert code == 0, out
    assert read_repo_id(repo) == first and "reused from your earlier init" in out
    assert (require_private(repo).path / "test.jsonl").exists()


def test_init_yes_needs_the_cli_installed(repo, run, monkeypatch):  # finding 5 (criterion 20)
    monkeypatch.setenv("CLAUDE", "no-such-claude-xyz")
    code, out = run("init", "--yes", "--cli", "claude")
    assert code == 3 and "npm install -g @anthropic-ai/claude-code" in out
    assert not (repo / ".optimizer").exists() and not (repo / ".claude").exists()


def test_stop_hook_ignores_other_sessions_even_with_a_broken_ledger(repo, standins, run):  # finding 6 (16a)
    init(run)
    state = repo / ".optimizer/ledger/state.yaml"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("<<<<<<< HEAD\ncurrent_round: 1\n=======\ncurrent_round: [\n>>>>>>> other\n", encoding="utf-8")
    p = subprocess.run([PY, ".optimizer/scripts/ledger.py", "stop-event", "--loop-only"], cwd=repo,
                       env={k: v for k, v in os.environ.items() if k != "OPTIMIZER_SESSION"},
                       capture_output=True, text=True, encoding="utf-8")
    assert (p.returncode, p.stderr) == (0, "")


def test_remove_after_use_leaves_git_status_clean(repo, standins, run):  # finding 7 (screen 16)
    init(run)
    p = pinned(repo, "import common, ledger, watch")  # what doctor, run and watch do: Python writes __pycache__
    assert p.returncode == 0, p.stderr
    assert list((repo / ".optimizer/scripts").glob("__pycache__/*.pyc"))
    code, out = run("remove", "--yes")
    assert code == 0, out
    assert porcelain(repo) == []
