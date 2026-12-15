"""`terminator` / `terminator agent` / `terminator setup`: the agent CLI opens in the repo as the harness operator,
and `terminator doctor --json` is what it reads."""

from __future__ import annotations

import json
import re

import pytest

import terminator.cli as tcli
from conftest import make_exe
from test_loop import init, session_env_of, set_config

RECORDER = '''
import json, os, sys
if "--help" in sys.argv:
    print("  --disallowedTools <tools...>\\n  --deny-tool <rule>")
    sys.exit(0)
if "--version" in sys.argv or sys.argv[1:3] == ["auth", "status"]:
    print("9.9.9")
    sys.exit(0)
import subprocess
pushes = []
if os.environ.get("PUSH_TO"):  # what the session's own shell would do: a push by remote name, and one by URL
    for cmd in (["git", "push", "origin", "HEAD:refs/heads/a"], ["git", "-C", ".", "push", os.environ["PUSH_TO"], "HEAD:refs/heads/b"]):
        pushes.append(subprocess.run(cmd, capture_output=True).returncode)
with open(os.environ["RECORD_TO"], "w", encoding="utf-8") as f:
    json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "nested": "CLAUDECODE" in os.environ, "pushes": pushes}, f)
sys.exit(7)
'''


@pytest.fixture
def recorder(tmp_path, monkeypatch):
    """After init: the repo's CLI becomes a recorder that keeps its argv, cwd and env, and exits 7."""
    script = tmp_path / "recorder.py"
    script.write_text(RECORDER, encoding="utf-8")
    record = tmp_path / "record.json"
    monkeypatch.setenv("RECORD_TO", str(record))
    monkeypatch.setenv("CLAUDECODE", "1")  # terminator started from inside a Claude Code session

    def use(cli: str):
        exe = make_exe(tmp_path / "rec-bin", cli, script)
        monkeypatch.setenv(cli.upper(), str(exe))
        monkeypatch.setattr(tcli, "_interactive", lambda: True)
        return lambda: json.loads(record.read_text(encoding="utf-8"))

    return use


@pytest.mark.parametrize("command", [(), ("agent",), ("setup", "--eval", "evals/run.py")])
def test_the_agent_cli_opens_here_as_the_operator(repo, standins, run, recorder, cli, command):
    init(run, cli)
    recorded = recorder(cli)
    code, out = run(*command)
    assert code == 7, out  # the session's own exit code comes back
    seen = recorded()
    assert seen["cwd"] == str(repo)
    assert not seen["nested"]  # a Claude Code session refuses to start inside another
    prompt = next(a for a in seen["argv"] if "operator.md" in a)
    assert "terminator doctor --json" in prompt
    if cli == "claude":
        assert seen["argv"][0] == prompt and seen["argv"][1:] == ["--disallowedTools", "Bash(git push:*)"]
    else:
        assert seen["argv"] == ["-i", prompt, "--deny-tool", "shell(git push)"]
    if command[:1] == ("setup",):
        assert "fix every failing check" in prompt and "evals/run.py" in prompt
    assert "harness operator" in " ".join(out.split())
    assert (repo / ".optimizer/procedures/operator.md").exists()


def test_the_operator_session_cannot_push(repo, standins, run, recorder, tmp_path, monkeypatch):
    from conftest import git

    bare = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    git(repo, "remote", "add", "origin", str(bare))
    init(run)
    recorded = recorder("claude")
    monkeypatch.setenv("PUSH_TO", str(bare))
    code, out = run("agent")
    assert code == 7, out
    assert all(c != 0 for c in recorded()["pushes"]) and len(recorded()["pushes"]) == 2
    assert git(bare, "for-each-ref") == ""  # nothing reached the remote


def test_without_a_terminal_bare_terminator_prints_help_and_agent_exits_2(repo, standins, run):
    init(run)
    code, out = run()
    assert code == 0 and "agent" in out and "doctor" in out
    code, out = run("agent")
    assert code == 2


def test_agent_needs_init(repo, standins, run, monkeypatch):
    monkeypatch.setattr(tcli, "_interactive", lambda: True)
    code, out = run("agent")
    assert code == 2 and "terminator init" in out  # as every command that needs init
    code, out = run()  # not set up: bare terminator only shows the commands
    assert code == 0 and "init" in out


def test_doctor_json_names_a_python_that_does_not_start(repo, standins, run):
    init(run)
    set_config(repo, "python", "no-such-python-here")
    code, out = run("doctor", "--json")
    rows = json.loads(out)
    assert code == 3
    bad = [r for r in rows if r["status"] == "fail"]
    assert [r["item"] for r in bad] == ["your project's Python"] and "runtime.python" in bad[0]["fix"]


def test_doctor_json_adds_the_pinned_checks(repo, standins, run):
    init(run)
    code, out = run("doctor", "--json")
    rows = json.loads(out)
    assert all(set(r) == {"status", "item", "detail", "fix"} for r in rows)
    items = [r["item"] for r in rows]
    assert "private folder outside the repo" in items  # the tool's own row
    assert any("adapter" in i for i in items)  # the pinned doctor's rows follow
    pairs = [(r["status"], r["item"]) for r in rows]
    assert len(pairs) == len(set(pairs))  # a check both doctors make is listed once
    assert code == (3 if any(r["status"] == "fail" for r in rows) else 0)


def test_doctor_json_before_init(repo, run):
    code, out = run("doctor", "--json")
    rows = json.loads(out)
    assert code == 3 and rows[-1]["item"] == "harness" and rows[-1]["fix"] == "terminator init"


def test_a_run_started_from_the_operator_session_is_not_nested(repo, standins, run):
    init(run)
    env = session_env_of(repo, {"CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"})
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_ENTRYPOINT" not in env


def test_operator_procedure_names_only_real_commands():
    text = (tcli.Path(tcli.__file__).parent / "payload/common/optimizer/procedures/operator.md").read_text("utf-8")
    parser = tcli.build_parser()
    commands = set(parser._subparsers._group_actions[0].choices)
    for cmd in set(re.findall(r"`terminator (\w+)", text)):
        assert cmd in commands, cmd


def test_an_older_harness_keeps_its_setup_and_bare_terminator_says_upgrade(repo, standins, run, recorder):
    init(run)
    (repo / ".optimizer/procedures/operator.md").unlink()  # a harness written before the operator existed
    recorded = recorder("claude")
    code, out = run()
    assert code == 0 and "terminator upgrade" in out and "<command>" in out  # help, and the way to the session
    code, out = run("setup", "--eval", "evals/run.py")
    assert code == 7, out  # the pinned setup opened the CLI, as it did before
    seen = recorded()
    assert "setup-adapt-existing-eval.md" in seen["argv"][0] and "evals/run.py" in seen["argv"][0]
    assert not seen["nested"]  # the pinned script's session is not nested either
    assert "upgrade available" in " ".join(out.split())
    code, out = run("agent")
    assert code == 3


def set_pass_env(repo, names: list) -> None:
    cfg = repo / ".optimizer/config.yaml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("  pass_env: []", f"  pass_env: {json.dumps(names)}"),
                   encoding="utf-8")


@pytest.mark.parametrize("cli_name", ["claude", "copilot"])
def test_agent_sessions_get_no_secrets_but_the_eval_does(repo, standins, run, cli_name):
    from conftest import git
    from terminator.core.repo import require_private
    from test_loop import pinned

    init(run, cli_name)
    set_pass_env(repo, ["AGENT_NEEDS_TOKEN"])
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "harness")
    shell = {"OPENAI_API_KEY": "sk-eval", "HF_TOKEN": "hf-x", "DB_PASSWORD": "pw", "AGENT_NEEDS_TOKEN": "keep",
             "ANTHROPIC_API_KEY": "claude-sign-in", "COPILOT_GITHUB_TOKEN": "copilot-sign-in",
             "COPILOT_LOADER_PID": "123", "COPILOT_AGENT_SESSION_ID": "s1", "CLAUDECODE": "1", "MY_SETTING": "plain"}
    env = session_env_of(repo, shell)
    for name in ("OPENAI_API_KEY", "HF_TOKEN", "DB_PASSWORD", "COPILOT_LOADER_PID", "COPILOT_AGENT_SESSION_ID",
                 "CLAUDECODE"):
        assert name not in env, name
    assert env["AGENT_NEEDS_TOKEN"] == "keep" and env["MY_SETTING"] == "plain"
    own = {"claude": "ANTHROPIC_API_KEY", "copilot": "COPILOT_GITHUB_TOKEN"}[cli_name]
    assert env[own] == shell[own]  # the CLI keeps its own sign-in
    saved = json.loads((require_private(repo).path / "withheld-env.json").read_text(encoding="utf-8"))
    assert saved["OPENAI_API_KEY"] == "sk-eval" and own not in saved and "AGENT_NEEDS_TOKEN" not in saved
    # In the session's shell, eval.py's run_cases puts them back for the agent and its judges.
    session = {k: v for k, v in env.items() if k != "OPENAI_API_KEY"}
    p = pinned(repo, "import os; from common import load_config, restore_withheld_env\n"
                     "restore_withheld_env(load_config()); print(os.environ.get('OPENAI_API_KEY'))", session)
    assert p.stdout.strip() == "sk-eval", p.stderr


def test_doctor_counts_the_secrets_kept_from_sessions(repo, standins, run, monkeypatch, no_secrets):
    init(run)
    monkeypatch.setenv("OPENAI_API_KEY", "sk")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "claude-sign-in")  # the CLI's own: it stays in the session
    code, out = run("doctor", "--json")
    row = next(r for r in json.loads(out) if r["item"] == "secrets kept from agent sessions")
    assert row["status"] == "ok" and row["detail"].startswith("1 (OPENAI_API_KEY)")
