"""S3: guided init and doctor (plan criteria 19-25)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from conftest import flat, git, make_exe
from terminator import cli as climod
from terminator.core.errors import TerminatorError
from terminator.core.install import run_command_code
from terminator.core.project import detect_cases, detect_python, detect_run_command

PY = sys.executable  # has the harness packages (dev extra), as a set-up project would


def init(run, cli: str = "claude", *extra: str) -> None:
    code, out = run("init", "--yes", "--cli", cli, "--python", PY, *extra)
    assert code == 0, out


# --- doctor before the project's Python takes over -------------------------------------------------------------

def test_doctor_outside_git(tmp_path, monkeypatch, home, run):  # criterion 22
    monkeypatch.chdir(tmp_path)
    code, out = run("doctor")
    assert code == 3 and "not a git repository" in out and "git init" in out


def test_doctor_before_init_says_not_set_up_and_names_the_cli(repo, standins, run):  # criterion 24b
    code, out = run("doctor")
    assert code == 3
    assert "not set up yet" in out and "terminator init" in out
    assert "agent optimizer · Claude Code CLI" in out
    assert "run  round" not in out and "edition" not in out


def test_doctor_names_missing_harness_packages_with_the_install_line(repo, standins, run, tmp_path):  # 22
    fake = tmp_path / "fakepy.py"
    fake.write_text('import json; print(json.dumps(["/x/bin/python", ["mlflow", "questionary"]]))\n', encoding="utf-8")
    make_exe(tmp_path / "fakebin", "fakepython", fake)
    init(run)
    config = repo / ".optimizer/config.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace(json.dumps(PY), json.dumps(str(
        next((tmp_path / "fakebin").iterdir())))), encoding="utf-8")
    code, out = run("doctor")
    assert code == 3
    assert "Python packages" in out and "missing mlflow, questionary" in out
    assert "pip install pyyaml mlflow rich questionary" in out


def test_doctor_names_a_python_that_does_not_start(repo, standins, run):  # criterion 22
    run("init", "--yes", "--cli", "claude", "--python", "no-such-python-xyz")
    code, out = run("doctor")
    assert code == 3 and "'no-such-python-xyz' does not start" in out and "runtime.python" in out


def test_doctor_reports_a_missing_repo_id_with_relink(repo, standins, run):  # criteria 10a, 22
    init(run)
    repo_id = (repo / ".optimizer/.bin/repo-id").read_text(encoding="utf-8").strip()
    (repo / ".optimizer/.bin/repo-id").unlink()
    code, out = run("doctor")
    assert code == 3 and "repo id missing" in out and f"terminator init --relink {repo_id}" in out


def test_doctor_reports_private_data_left_in_the_repo(repo, standins, run):  # criterion 25
    init(run)
    legacy = repo / "optimizer-private"
    legacy.mkdir()
    (legacy / "hashes.json").write_text("{}", encoding="utf-8")
    (legacy / "test.jsonl").write_text("{}\n", encoding="utf-8")
    (repo / "traces.db").write_bytes(b"")
    code, out = run("doctor")
    assert code == 3
    assert "private data inside the repo" in out
    assert "optimizer-private/" in out and "traces.db" in out
    assert "and delete it from the repo" in flat(out)
    assert (legacy / "test.jsonl").exists()  # reported, never moved


# --- doctor in the project's Python (the repo's pinned scripts) ---------------------------------------------

def test_pinned_doctor_runs_with_cli_specific_fixes_for_claude(repo, standins, run):  # 22, 24a, 24b
    init(run)
    agent = repo / ".claude/agents/builder.md"
    agent.write_text(agent.read_text(encoding="utf-8").replace("model: opus", "model: STRONG_MODEL_ID"), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "harness")
    (repo / "app.py").write_text("print('changed')\n", encoding="utf-8")
    code, out = run("doctor")
    out = flat(out)
    assert code == 3
    assert "agent optimizer · Claude Code CLI" in out and "edition" not in out
    assert "no baseline yet" in out
    assert "agents in .claude/agents" in out and "8 of 8" in out
    assert "stop hook (.claude/settings.json)" in out
    assert "(ids: /model in claude)" in out and "/model in copilot" not in out
    assert "1 changed file" in out and "1 changed files" not in out
    assert "signed in" in out


def test_pinned_doctor_names_copilot_files_and_model_command(repo, standins, run):  # criterion 24a
    init(run, "copilot")
    code, out = run("doctor")
    out = flat(out)
    assert code == 3
    assert "agent optimizer · GitHub Copilot CLI" in out
    assert "agents in .github/agents" in out
    assert "stop hook (.github/hooks/optimizer.json)" in out
    assert "(ids: /model in copilot)" in out  # copilot keeps the placeholders until models are chosen


# --- guided init ----------------------------------------------------------------------------------------------

def drive(keys: str):
    """The real questions (questionary on prompt_toolkit), answered by keys; returns what they drew, colours gone."""
    import contextlib
    import io
    import re

    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.data_structures import Size
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output.vt100 import Vt100_Output

    class Drawn(io.StringIO):
        encoding = "utf-8"

    drawn = Drawn()

    class Screen:
        def text(self) -> str:
            return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\r", "", drawn.getvalue())

        def colours(self) -> str:
            return drawn.getvalue()

    @contextlib.contextmanager
    def session():
        with create_pipe_input() as inp:
            inp.send_text(keys)
            out = Vt100_Output(drawn, lambda: Size(rows=40, columns=110), term="xterm-256color")
            with create_app_session(input=inp, output=out):
                yield Screen()

    return session()


def test_guided_init_asks_screen_02_questions_and_keeps_the_defaults(repo, standins, run, monkeypatch):  # 19
    (repo / "pyproject.toml").write_text('[project]\nname = "shop-agent"\n[project.scripts]\nshop = "shop_agent.cli:main"\n',
                                         encoding="utf-8")
    (repo / "evals").mkdir()
    (repo / "evals/cases.jsonl").write_text('{"id": 1}\n{"id": 2}\n\n{"id": 3}\n', encoding="utf-8")
    monkeypatch.setattr(climod, "_interactive", lambda: True)
    with drive("\r" * 6) as screen:  # Enter keeps every default
        code, out = run("init", "--python", PY)
    assert code == 0, out
    drawn = screen.text()
    for question in ("Which agent CLI runs the optimizer?", "Strong model (optimizer, builder, analyzer):",
                     "Cheap model (trace summaries, scoring):", "How do I run one case of your agent?",
                     "Where are your eval cases? evals/cases.jsonl  (3 cases found)",
                     "Command to run before each session (optional):"):
        assert question in drawn, question
    assert "Claude Code CLI  " in drawn and "signed in" in drawn
    colours = screen.colours()
    assert "\x1b[0;1;32m?" in colours or "\x1b[0;32;1m?" in colours or "32;1m?" in colours or "1;32m?" in colours
    assert "not set up yet" in out
    config = (repo / ".optimizer/config.yaml").read_text(encoding="utf-8")
    assert 'cli: "claude"' in config and 'cases_file: "evals/cases.jsonl"' in config
    assert "model: opus" in (repo / ".claude/agents/builder.md").read_text(encoding="utf-8")


def test_guided_init_with_no_cli_installed_lists_install_commands(repo, run, monkeypatch, home):  # criterion 20
    monkeypatch.setenv("CLAUDE", "no-such-claude-xyz")
    monkeypatch.setenv("COPILOT", "no-such-copilot-xyz")
    monkeypatch.setattr(climod, "_interactive", lambda: True)
    code, out = run("init")
    assert code == 3
    assert "npm install -g @anthropic-ai/claude-code" in out and "npm install -g @github/copilot" in out
    assert not (repo / ".optimizer").exists()


def test_yes_without_cli_is_a_usage_error(repo, run):
    code, out = run("init", "--yes")
    assert code == 2 and "--yes needs --cli" in out


# --- what init detects and writes -------------------------------------------------------------------------------

def test_init_writes_the_runtime_section(repo, standins, run):
    run("init", "--yes", "--cli", "copilot", "--python", "uv run python", "--env-setup", "setUv")
    config = (repo / ".optimizer/config.yaml").read_text(encoding="utf-8")
    assert 'cli: "copilot"' in config and 'python: "uv run python"' in config and 'env_setup: "setUv"' in config


def test_run_command_goes_into_the_adapter(repo, standins, run):
    run("init", "--yes", "--cli", "claude", "--run-cmd", "python -m shop_agent.cli --question {question}")
    adapter = (repo / ".optimizer/adapter.py").read_text(encoding="utf-8")
    assert '[sys.executable, "-m", "shop_agent.cli", "--question", case["question"]]' in adapter
    assert "my_agent.cli" not in adapter


def test_run_command_without_question_is_refused():
    with pytest.raises(TerminatorError):
        run_command_code("python -m shop_agent.cli")
    assert run_command_code('node agent.js --q {question} --name "a b"') == \
        '["node", "agent.js", "--q", case["question"], "--name", "a b"]'


def test_detect_run_command_from_pyproject(tmp_path):
    assert detect_run_command(tmp_path) is None
    (tmp_path / "pyproject.toml").write_text('[project.scripts]\nshop = "shop_agent.cli:main"\n', encoding="utf-8")
    assert detect_run_command(tmp_path) == "python -m shop_agent.cli --question {question}"


def test_detect_cases_skips_the_harness_and_counts_non_empty_lines(tmp_path):
    assert detect_cases(tmp_path) == (".optimizer/data/cases.jsonl", 0)
    (tmp_path / ".optimizer/data").mkdir(parents=True)
    (tmp_path / ".optimizer/data/cases.example.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "evals").mkdir()
    (tmp_path / "evals/my_cases.jsonl").write_text("{}\n\n{}\n", encoding="utf-8")
    assert detect_cases(tmp_path) == ("evals/my_cases.jsonl", 2)


def test_detect_python_prefers_the_project_venv(tmp_path, monkeypatch):
    import os

    assert detect_python(tmp_path) in ("python", "python3")
    (tmp_path / "uv.lock").write_text("", encoding="utf-8")
    assert detect_python(tmp_path) == "uv run python"
    venv = tmp_path / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    venv.parent.mkdir(parents=True)
    venv.write_text("", encoding="utf-8")
    assert detect_python(tmp_path) == Path(venv.relative_to(tmp_path)).as_posix()
