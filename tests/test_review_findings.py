"""The review's confirmed findings, each kept as the probe that showed it (fix pass of productize-cli)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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


# --- the review's notes ------------------------------------------------------------------------------------

def test_force_keeps_the_users_file_and_remove_puts_it_back(repo, standins, run):
    agent = repo / ".claude/agents/builder.md"
    agent.parent.mkdir(parents=True)
    agent.write_text("my own builder\n", encoding="utf-8")
    code, out = run("init", "--yes", "--cli", "claude", "--python", PY, "--force")
    assert code == 0, out
    assert "my own builder" not in agent.read_text(encoding="utf-8")
    code, out = run("remove", "--yes")
    assert code == 0, out
    assert agent.read_text(encoding="utf-8") == "my own builder\n"


def test_doctor_names_the_configured_cases_file(repo, standins, run):
    code, out = run("init", "--yes", "--cli", "claude", "--python", PY, "--cases", "evals/cases.jsonl")
    assert code == 0, out
    code, out = run("doctor")
    assert code != 0
    assert "evals/cases.jsonl" in out and ".optimizer/data/cases.jsonl" not in out


def test_update_waits_for_a_run_in_another_repo(repo, standins, run, home):
    other = home / "other-repo-1a2b"
    other.mkdir(parents=True)
    (other / "origin.json").write_text(json.dumps({"repo_root": "/work/other-repo"}), encoding="utf-8")
    (other / "run.lock").write_text(json.dumps({"pid": os.getpid(), "command": "run"}), encoding="utf-8")
    code, out = run("update")
    assert code == 5 and "/work/other-repo" in out


def test_models_and_session_command_are_chosen_with_arrow_keys(repo, standins, run, monkeypatch):  # 19, 60
    from terminator import cli as climod
    from test_doctor_init import drive

    monkeypatch.setattr(climod, "_interactive", lambda: True)
    down = "\x1b[B"
    # CLI: Enter · strong: down to sonnet · cheap: Enter (haiku) · run: Enter · cases: typed (none found) · session:
    # down to "a command", then typed
    with drive("\r" + down + "\r" + "\r" + "\r" + "\r" + down + "\r" + "setUv\r") as screen:
        code, out = run("init", "--python", PY)
    assert code == 0, out
    drawn = screen.text()
    assert "Strong model (optimizer, builder, analyzer): sonnet" in drawn
    assert "model: sonnet" in (repo / ".claude/agents/builder.md").read_text(encoding="utf-8")
    assert "setUv" in (repo / ".optimizer/config.yaml").read_text(encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="drives a pseudo-terminal: POSIX only (the rehash code path is shared)")
def test_rehash_accepts_a_config_change_after_the_baseline(repo, standins, run):  # review note: config.yaml
    import pty

    init(run)
    record_baseline(repo)
    config = repo / ".optimizer/config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("max_rounds:", "max_rounds: 7 #", 1),
                      encoding="utf-8")
    verify = pinned(repo, "import subprocess; raise SystemExit(subprocess.call([sys.executable, "
                          "'.optimizer/scripts/ledger.py', 'verify']))")
    assert verify.returncode != 0  # NEEDS A FIX
    main_fd, child_fd = pty.openpty()
    proc = subprocess.Popen([PY, "-m", "terminator", "rehash"], cwd=repo, stdin=child_fd, stdout=child_fd,
                            stderr=child_fd)
    os.close(child_fd)
    seen = b""
    while b"[y/N]" not in seen:
        seen += os.read(main_fd, 1024)
    os.write(main_fd, b"y\n")
    assert proc.wait(timeout=60) == 0
    os.close(main_fd)
    verify = pinned(repo, "import subprocess; raise SystemExit(subprocess.call([sys.executable, "
                          "'.optimizer/scripts/ledger.py', 'verify']))")
    assert verify.returncode == 0, verify.stdout + verify.stderr


def test_remove_after_a_run_moves_the_run_history_and_leaves_git_status_clean(repo, standins, run):  # real capture
    init(run)
    opt = repo / ".optimizer"
    for rel, text in ((".optimizer/ledger/state.yaml", "current_round: 1\n"), (".optimizer/results/c000/val.jsonl", "{}\n"),
                      (".optimizer/mlflow.db", "db"), (".optimizer/data/train.jsonl", "{}\n"),
                      (".optimizer/diagnoses/round_1/c001.md", "why\n")):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "worktree", "add", "-q", "--detach", str(opt / "worktrees" / "c000"), "HEAD")
    code, out = run("remove", "--yes")
    assert code == 0, out
    assert "moves the run history (5 files" in out and "run history moved to" in out
    assert porcelain(repo) == []
    assert len(git(repo, "worktree", "list").splitlines()) == 1  # the round's worktree is gone from git too
    history = next((require_private_after(repo) / "run-history").iterdir())
    assert (history / ".optimizer/ledger/state.yaml").read_text(encoding="utf-8") == "current_round: 1\n"


def require_private_after(repo: Path) -> Path:
    """The private folder once remove has deleted the repo id: the only one under TERMINATOR_HOME."""
    return next(p for p in Path(os.environ["TERMINATOR_HOME"]).iterdir() if (p / "origin.json").exists())


def test_upgrade_before_any_baseline_reports_no_hash_problem(repo, standins, run):  # Windows CI, real tag
    init(run)
    config = repo / ".optimizer/config.yaml"
    text = config.read_text(encoding="utf-8")
    lines = [('  python: "no-such-python"' if line.lstrip().startswith("python:") else line) for line in text.splitlines()]
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")  # a project Python that cannot run the scripts
    code, out = run("upgrade", "--json")
    assert code == 0, out
    assert json.loads(out)["rehash_error"] is None
