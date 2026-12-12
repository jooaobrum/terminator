"""S4: the loop commands on the shared core (plan criteria 26-38)."""

from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest

from terminator.core import runlock
from terminator.core.repo import require_private

PY = sys.executable


def init(run, cli: str = "claude") -> None:
    code, out = run("init", "--yes", "--cli", cli, "--python", PY)
    assert code == 0, out


@pytest.mark.parametrize("command", ["run", "baseline", "pilot"])
def test_second_run_exits_5_and_names_the_pid(repo, standins, run, command):  # criterion 27
    init(run)
    private = require_private(repo).path
    other = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
    try:
        (private / runlock.NAME).write_text(json.dumps({"pid": other.pid, "command": "run"}), encoding="utf-8")
        code, out = run(command)
        assert code == 5, out
        assert f"PID {other.pid}" in out and "already running" in out
        assert (private / runlock.NAME).exists()  # the holder keeps it
    finally:
        other.kill()
        other.wait()


def test_dead_holder_is_taken_over(repo, standins, run):  # criterion 27
    init(run)
    private = require_private(repo).path
    dead = subprocess.Popen([PY, "-c", "pass"])
    dead.wait()
    (private / runlock.NAME).write_text(json.dumps({"pid": dead.pid, "command": "run"}), encoding="utf-8")
    code, out = run("run")
    assert code != 5, out
    assert "No baseline yet" in out  # it reached the pinned script
    assert not (private / runlock.NAME).exists()  # and let go of the lock when done


def test_lock_is_released_after_the_command(repo, standins, run):  # criterion 27
    init(run)
    run("baseline")
    assert not (require_private(repo).path / runlock.NAME).exists()


def test_status_and_logs_reach_the_pinned_scripts(repo, standins, run):
    init(run)
    code, out = run("status")
    assert code == 0 and "No run yet" in out
    code, out = run("logs", "-n", "5")
    assert code == 0 and "No session log yet" in out


def test_loop_commands_need_init(repo, standins, run):
    code, out = run("run")
    assert code == 2 and "terminator init" in out


# --- running the pinned scripts' modules in the set-up repo ------------------------------------------------------

def pinned(repo, code: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run Python `code` with the repo's pinned scripts importable, as the loop does."""
    import os

    full = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(require_private(repo).path), **(env or {})}
    prelude = "import sys, json; sys.path.insert(0, '.optimizer/scripts')\n"
    return subprocess.run([PY, "-c", prelude + code], cwd=repo, env=full, capture_output=True, text=True,
                          encoding="utf-8")


def set_config(repo, key: str, value: str) -> None:
    import re

    cfg = repo / ".optimizer/config.yaml"
    text = cfg.read_text(encoding="utf-8")
    cfg.write_text(re.sub(rf'(\n  {key}: )"[^"]*"', lambda m: m.group(1) + json.dumps(value), text, count=1),
                   encoding="utf-8")


def session_env_of(repo, env: dict | None = None) -> dict:
    p = pinned(repo, "from session_env import session_env; from runtimes import RT\n"
                     "print(json.dumps(session_env(RT.keep_auth)))", env)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.skipif(sys.platform == "win32", reason="bash profile: the PowerShell case is the next test")
def test_env_setup_runs_in_bash_with_the_profile(repo, standins, run, tmp_path):  # criterion 30
    init(run)
    sandbox = tmp_path / "user home"
    sandbox.mkdir()
    # Ubuntu's stock ~/.bashrc returns early unless the shell is interactive: only `bash -i` sees setUv.
    (sandbox / ".bashrc").write_text('case $- in\n    *i*) ;;\n      *) return;;\nesac\n'
                                     'setUv() { export UV_INDEX_URL=https://pypi.example/simple; }\n', encoding="utf-8")
    set_config(repo, "env_setup", "setUv")
    env = session_env_of(repo, {"HOME": str(sandbox)})
    assert env["UV_INDEX_URL"] == "https://pypi.example/simple"
    set_config(repo, "env_setup", "noSuchFunction")
    p = pinned(repo, "from session_env import session_env, EnvSetupFailed\n"
                     "try:\n    session_env()\nexcept EnvSetupFailed as e:\n    print('FAILED', e.step); sys.exit(3)",
               {"HOME": str(sandbox)})
    assert p.returncode == 3 and "FAILED noSuchFunction" in p.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell $PROFILE")
def test_env_setup_runs_in_powershell_with_the_profile(repo, standins, run):  # criterion 30
    from pathlib import Path

    init(run)
    profile = Path(subprocess.run(["powershell", "-NoProfile", "-Command", "$PROFILE"], capture_output=True,
                                  text=True).stdout.strip())
    saved = profile.read_bytes() if profile.exists() else None
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text('function setUv { $env:UV_INDEX_URL = "https://pypi.example/simple" }\n', encoding="utf-8")
    try:
        set_config(repo, "env_setup", "setUv")
        assert session_env_of(repo)["UV_INDEX_URL"] == "https://pypi.example/simple"
        set_config(repo, "env_setup", "noSuchFunction")
        p = pinned(repo, "from session_env import session_env, EnvSetupFailed\n"
                         "try:\n    session_env()\nexcept EnvSetupFailed as e:\n    sys.exit(3)")
        assert p.returncode == 3
    finally:
        if saved is None:
            profile.unlink()
        else:
            profile.write_bytes(saved)


def test_sessions_cannot_push(repo, standins, run, tmp_path):  # criterion 37
    init(run)
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=repo, check=True)
    env = session_env_of(repo, {"GH_TOKEN": "gh-secret", "GITHUB_TOKEN": "gh-secret2", "SSH_AUTH_SOCK": "/tmp/agent"})
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "GIT_ASKPASS"):
        assert name not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0" and env["OPTIMIZER_SESSION"] == "1"
    attempts = [["git", "push", "origin", "HEAD:refs/heads/a"],
                ["git", "-C", ".", "push", str(bare), "HEAD:refs/heads/b"],
                [PY, "-c", "import subprocess, sys; sys.exit(subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/c']).returncode)"]]
    for cmd in attempts:
        assert subprocess.run(cmd, cwd=repo, env=env, capture_output=True).returncode != 0, cmd
    refs = subprocess.run(["git", "for-each-ref"], cwd=bare, capture_output=True, text=True).stdout
    assert refs == ""  # the remote is unchanged
    assert subprocess.run(["git", "push", "origin", "HEAD:refs/heads/ok"], cwd=repo, capture_output=True).returncode == 0


def test_copilot_keeps_its_sign_in_under_its_own_name(repo, standins, run):  # criterion 37
    init(run, "copilot")
    env = session_env_of(repo, {"GH_TOKEN": "gh-secret"})
    assert "GH_TOKEN" not in env and env["COPILOT_GITHUB_TOKEN"] == "gh-secret"


@pytest.mark.parametrize("cli_name", ["claude", "copilot"])
def test_session_command_denies_every_protected_path(repo, standins, run, cli_name):  # criterion 32
    init(run, cli_name)
    p = pinned(repo, "from common import load_config, guarded_paths\n"
                     "import agent_loop\n"
                     "from pathlib import Path\n"
                     "help_text = '--agent <name> dontAsk --deny-tool --trust-folder'\n"
                     "cmd = agent_loop.session_command('cli', help_text, 'go', False, Path('u.json'))\n"
                     "print(json.dumps({'cmd': cmd, 'guarded': guarded_paths(load_config())}))")
    assert p.returncode == 0, p.stderr
    data = json.loads(p.stdout)
    cmd = " ".join(data["cmd"])
    rule = r"(?:Edit|Write)\(([^)]*)\)" if cli_name == "claude" else r"write\(([^)]*)\)"
    patterns = re.findall(rule, cmd)
    for path in data["guarded"]:  # each guarded path is denied, by itself or by a folder rule above it
        assert any(path == p or (p.endswith("/**") and path.startswith(p[:-2])) or p == f"{path}**"
                   for p in patterns), path
    # cmd.exe runs the CLI's .cmd launcher on Windows and stops at 8191 characters
    assert len(subprocess.list2cmdline(data["cmd"])) < 6000, len(subprocess.list2cmdline(data["cmd"]))
    assert ".optimizer/scripts/" in data["guarded"] and ".optimizer/terminator.lock" in data["guarded"]
    assert ".claude/settings.json" in data["guarded"] or cli_name == "copilot"
    assert "git push" in cmd


def baseline_hashes(repo) -> None:
    p = pinned(repo, "from common import load_config, private_dir, sha256_protected\n"
                     "cfg = load_config(); d = private_dir(cfg); d.mkdir(parents=True, exist_ok=True)\n"
                     "(d / 'protected.sha256.json').write_text(json.dumps(sha256_protected(cfg)))\n"
                     "(d / 'state.yaml').write_text('')")
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("path", [".optimizer/scripts/eval.py", ".claude/settings.json", ".gitignore"])
def test_guard_stops_on_a_changed_protected_or_lock_listed_file(repo, standins, run, path):  # criterion 31
    init(run)
    baseline_hashes(repo)
    p = pinned(repo, "import subprocess; sys.exit(subprocess.run([sys.executable, '.optimizer/scripts/ledger.py', 'guard', '1']).returncode)")
    assert p.returncode == 0, p.stdout + p.stderr
    with (repo / path).open("a", encoding="utf-8") as f:
        f.write("\n# changed\n")
    p = pinned(repo, "import subprocess; sys.exit(subprocess.run([sys.executable, '.optimizer/scripts/ledger.py', 'guard', '1']).returncode)")
    assert p.returncode == 4
    assert f"protected file changed: {path}" in p.stdout


def test_lessons_and_hints_are_not_guarded(repo, standins, run):  # the loop and the human write these
    init(run)
    baseline_hashes(repo)
    with (repo / ".optimizer/hints.md").open("a", encoding="utf-8") as f:
        f.write("\n- H1: try a calculator\n")
    p = pinned(repo, "import subprocess; sys.exit(subprocess.run([sys.executable, '.optimizer/scripts/ledger.py', 'guard', '1']).returncode)")
    assert p.returncode == 0, p.stdout


def test_changed_test_set_stops_baseline_and_run_with_exit_4(repo, standins, run):  # criterion 33
    init(run)
    private = require_private(repo).path
    (private / "test.jsonl").write_text('{"id": "t1"}\n', encoding="utf-8")
    p = pinned(repo, "from common import sha256_file, private_dir, load_config\n"
                     "d = private_dir(load_config())\n"
                     "(d / 'hashes.json').write_text(json.dumps({'test.jsonl': sha256_file(d / 'test.jsonl')}))")
    assert p.returncode == 0, p.stderr
    (private / "test.jsonl").write_text('{"id": "t1", "edited": true}\n', encoding="utf-8")
    code, out = run("baseline")
    assert code == 4 and "test set changed" in out
    (repo / ".optimizer/ledger").mkdir(exist_ok=True)
    (repo / ".optimizer/ledger/state.yaml").write_text("current_round: 1\nbest: c000\n", encoding="utf-8")
    code, out = run("run")
    assert code == 4 and "test set changed" in out


def test_research_query_with_case_text_is_blocked(repo, standins, run):  # criterion 35
    init(run)
    case = {"id": "q7", "question": "What was the total revenue of the northern warehouse in March for frozen goods?",
            "expected_facts": ["4,210 units"]}
    (repo / ".optimizer/data").mkdir(parents=True, exist_ok=True)
    (repo / ".optimizer/data/train.jsonl").write_text(json.dumps(case) + "\n", encoding="utf-8")
    leaky = "how do agents answer: total revenue of the northern warehouse in March for frozen goods"
    clean = "how do SQL agents resolve time periods and entity scope in natural language questions"
    script = ("import subprocess, sys; p = subprocess.run([sys.executable, '.optimizer/scripts/ledger.py', 'research-query', "
              "'--round', '2', sys.argv[1]], capture_output=True, text=True); print(p.stdout + p.stderr); sys.exit(p.returncode)")
    for query, code, text in ((leaky, 1, "leak blocked"), (clean, 0, "query ok")):
        p = subprocess.run([PY, "-c", script, query], cwd=repo, capture_output=True, text=True, encoding="utf-8",
                           env={**__import__("os").environ, "OPTIMIZER_PRIVATE_DIR": str(require_private(repo).path)})
        assert p.returncode == code and text in p.stdout, p.stdout + p.stderr
    log = (repo / ".optimizer/ledger/leaks.log").read_text(encoding="utf-8")
    assert "leak blocked" in log and "warehouse" not in log
    sent = (repo / ".optimizer/research/round_2.queries.txt").read_text(encoding="utf-8")
    assert clean in sent and "warehouse" not in sent


def test_leak_check_unit():  # criterion 35
    sys.path.insert(0, str(__import__("pathlib").Path(__import__("terminator").__file__).parent
                           / "payload/common/optimizer/scripts"))
    from leak import leaked

    case = {"question": "Quel était le chiffre d'affaires de l'entrepôt nord en mars pour les surgelés ?"}
    assert leaked("Quel était le chiffre d'affaires de l'entrepôt nord en mars", [case])
    assert not leaked("Quel était le chiffre d'affaires de", [case])  # 7 words (d' counts as one): allowed
