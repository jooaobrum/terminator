"""S1: install, `init --yes --cli claude`, `remove` (plan criteria 4-15)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import AGENTS_DIR, HOOK, git, porcelain
from terminator.core.install import BLOCK_END, BLOCK_START

AGENTS = {"optimizer", "rationalizer", "analyzer", "builder", "researcher", "trace-summarizer", "goal-tree",
          "trajectory-scorer"}
STOP = "python .optimizer/scripts/ledger.py stop-event --loop-only"


@pytest.fixture(autouse=True)
def clis_installed(standins):
    """`init --yes` checks the chosen CLI is installed (criterion 20): both stand-ins are on PATH here."""
    return standins


README = Path(__file__).parent.parent / "README.md"


def documented(cli: str) -> list[str]:
    """The `git status --porcelain` lines the README documents for `init` with this CLI."""
    text = README.read_text(encoding="utf-8")
    block = text.split(f"<!-- init-files:{cli} -->", 1)[1].split("```", 2)[1]
    return [line for line in block.splitlines() if line.strip()]


def lock(repo: Path) -> dict:
    return json.loads((repo / ".optimizer/terminator.lock").read_text(encoding="utf-8"))


def test_init_writes_the_harness_and_lists_only_documented_paths(repo, home, run, cli):  # criteria 4, 5
    code, out = run("init", "--yes", "--cli", cli)
    assert code == 0
    assert {p.stem for p in (repo / AGENTS_DIR[cli]).glob("*.md")} == AGENTS
    for path in ("config.yaml", "procedures", "adapter.py", "hints.md", "levers", "licenses", "scripts/ledger.py"):
        assert (repo / ".optimizer" / path).exists(), path
    hook = json.loads((repo / HOOK[cli]).read_text(encoding="utf-8"))
    if cli == "claude":
        assert hook["hooks"]["Stop"][0]["hooks"][0]["command"] == STOP
    else:  # criterion 16: the door 6 agentStop hook, in both shells
        entry = hook["hooks"]["agentStop"][0]
        assert entry["bash"] == STOP and entry["powershell"] == STOP
    assert lock(repo)["cli"] == cli and lock(repo)["schema"] == 1
    tops = {line[3:].split("/")[0] for line in porcelain(repo)}
    assert tops == {".gitignore", ".optimizer", AGENTS_DIR[cli].split("/")[0]}
    # criterion 5: exactly the README's documented list
    assert git(repo, "status", "--porcelain").splitlines() == documented(cli)
    assert "nothing changed outside this repo and that folder" in out
    assert "terminator setup" in out and "terminator watch" in out


def test_agent_models_can_be_chosen(repo, run, cli):
    assert run("init", "--yes", "--cli", cli, "--strong-model", "opus-x", "--cheap-model", "haiku-y")[0] == 0
    builder = (repo / AGENTS_DIR[cli] / "builder.md").read_text(encoding="utf-8")
    summarizer = (repo / AGENTS_DIR[cli] / "trace-summarizer.md").read_text(encoding="utf-8")
    assert "model: opus-x" in builder and "model: haiku-y" in summarizer
    assert "_MODEL_ID" not in builder + summarizer


@pytest.mark.parametrize("which, strong, cheap", [("claude", "opus", "haiku"), ("copilot", "STRONG_MODEL_ID", "CHEAP_MODEL_ID")])
def test_agent_models_default_per_cli(repo, run, which, strong, cheap):
    run("init", "--yes", "--cli", which)
    assert f"model: {strong}" in (repo / AGENTS_DIR[which] / "builder.md").read_text(encoding="utf-8")
    assert f"model: {cheap}" in (repo / AGENTS_DIR[which] / "trace-summarizer.md").read_text(encoding="utf-8")


def test_cases_option_sets_the_config(repo, run, cli):
    assert run("init", "--yes", "--cli", cli, "--cases", "evals/cases.jsonl")[0] == 0
    assert 'cases_file: "evals/cases.jsonl"' in (repo / ".optimizer/config.yaml").read_text(encoding="utf-8")


def test_gitignore_gets_a_marked_block_and_remove_restores_the_bytes(repo, run, cli):  # criterion 6
    run("init", "--yes", "--cli", cli)
    text = (repo / ".gitignore").read_text(encoding="utf-8")
    assert text.startswith("node_modules\n" + BLOCK_START)
    assert ".optimizer/worktrees/\n.optimizer/.bin/\n" + BLOCK_END in text
    run("remove", "--yes")
    assert (repo / ".gitignore").read_bytes() == b"node_modules"


def test_gitignore_created_by_init_is_deleted_by_remove(repo, run, cli):  # criterion 6, second example
    (repo / ".gitignore").unlink()
    git(repo, "commit", "-qam", "no gitignore")
    run("init", "--yes", "--cli", cli)
    assert (repo / ".gitignore").exists()
    run("remove", "--yes")
    assert not (repo / ".gitignore").exists()
    assert porcelain(repo) == []


def test_existing_claude_settings_keep_every_key(repo, run):  # criterion 6a
    cli = "claude"
    original = b'{"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}'
    (repo / ".claude").mkdir()
    (repo / ".claude/settings.json").write_bytes(original)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "settings")
    run("init", "--yes", "--cli", cli)
    doc = json.loads((repo / ".claude/settings.json").read_text(encoding="utf-8"))
    assert doc["permissions"] == {"allow": ["Bash(ls)"]}
    commands = [h["command"] for g in doc["hooks"]["Stop"] for h in g["hooks"]]
    assert commands == ["mine", STOP]
    run("remove", "--yes")
    assert (repo / ".claude/settings.json").read_bytes() == original


def test_existing_agent_file_is_a_conflict_and_nothing_is_written(repo, run, cli):  # criterion 7
    (repo / AGENTS_DIR[cli]).mkdir(parents=True)
    (repo / AGENTS_DIR[cli] / "builder.md").write_text("mine\n", encoding="utf-8")
    code, out = run("init", "--yes", "--cli", cli)
    assert code == 2
    assert f"{AGENTS_DIR[cli]}/builder.md" in out
    assert not (repo / ".optimizer").exists()
    assert (repo / ".gitignore").read_bytes() == b"node_modules"


def test_force_replaces_existing_files(repo, run, cli):  # criterion 7, --force
    (repo / AGENTS_DIR[cli]).mkdir(parents=True)
    (repo / AGENTS_DIR[cli] / "builder.md").write_text("mine\n", encoding="utf-8")
    assert run("init", "--yes", "--cli", cli, "--force")[0] == 0
    assert (repo / AGENTS_DIR[cli] / "builder.md").read_text(encoding="utf-8") != "mine\n"


@pytest.mark.parametrize("value", ["../data", "data"])
def test_relative_terminator_home_is_refused(repo, run, monkeypatch, value, cli):  # criterion 8
    monkeypatch.setenv("TERMINATOR_HOME", value)
    code, out = run("init", "--yes", "--cli", cli)
    assert code == 2 and "absolute path outside the repo" in out
    assert not (repo / ".optimizer").exists()


def test_terminator_home_inside_the_repo_is_refused_on_every_command(repo, run, monkeypatch, cli):  # criterion 8
    monkeypatch.setenv("TERMINATOR_HOME", str(repo / "data"))
    assert run("init", "--yes", "--cli", cli)[0] == 2
    assert not (repo / "data").exists() and not (repo / ".optimizer").exists()
    monkeypatch.delenv("TERMINATOR_HOME")
    monkeypatch.setenv("TERMINATOR_HOME", str(repo.parent / "outside"))
    assert run("init", "--yes", "--cli", cli)[0] == 0
    monkeypatch.setenv("TERMINATOR_HOME", str(repo / "data"))  # set after init
    assert run("remove", "--yes")[0] == 2
    assert run("version")[0] == 2
    assert (repo / ".optimizer").exists()


def test_legacy_files_without_lock_need_adopt_and_stay_the_users(repo, run, cli):  # criteria 9, 13a
    (repo / ".optimizer").mkdir()
    (repo / ".optimizer/hints.md").write_text("my edited hints\n", encoding="utf-8")
    code, out = run("init", "--yes", "--cli", cli)
    assert code == 2 and ".optimizer/hints.md" in out
    assert run("init", "--yes", "--cli", cli, "--adopt")[0] == 0
    assert (repo / ".optimizer/hints.md").read_text(encoding="utf-8") == "my edited hints\n"
    entry = next(e for e in lock(repo)["files"] if e["path"] == ".optimizer/hints.md")
    assert entry["mode"] == "adopted"
    code, out = run("remove", "--yes")
    assert code == 0 and "kept (yours)" in out
    assert (repo / ".optimizer/hints.md").read_text(encoding="utf-8") == "my edited hints\n"


def test_init_creates_private_folder_origin_and_repo_id(repo, home, run, cli):  # criterion 10
    run("init", "--yes", "--cli", cli)
    repo_id = (repo / ".optimizer/.bin/repo-id").read_text(encoding="utf-8").strip()
    assert repo_id.startswith("shop-agent-") and len(repo_id) == len("shop-agent-") + 4
    origin = json.loads((home / repo_id / "origin.json").read_text(encoding="utf-8"))
    assert Path(origin["repo_root"]) == repo.resolve()
    assert ".optimizer/.bin/" not in "".join(porcelain(repo))  # git-ignored


def test_missing_repo_id_never_mints_one_and_relink_restores_it(repo, home, run, cli):  # criterion 10a
    run("init", "--yes", "--cli", cli)
    old = (repo / ".optimizer/.bin/repo-id").read_text(encoding="utf-8").strip()
    (repo / ".optimizer/.bin/repo-id").unlink()  # as after `git clean -fdx`
    code, out = run("remove", "--yes")
    assert code == 3 and old in out and f"terminator init --relink {old}" in out
    assert not (repo / ".optimizer/.bin/repo-id").exists()
    assert [p.name for p in home.iterdir()] == [old]
    assert run("init", "--relink", old)[0] == 0
    assert (repo / ".optimizer/.bin/repo-id").read_text(encoding="utf-8").strip() == old


def test_init_outside_a_git_repo_exits_3(tmp_path, monkeypatch, home, run, cli):  # criterion 11
    monkeypatch.chdir(tmp_path)
    code, out = run("init", "--yes", "--cli", cli)
    assert code == 3 and "not a git repository" in out and "git init" in out
    assert not (tmp_path / ".optimizer").exists()


def test_remove_brings_git_status_back(repo, run, cli):  # criterion 12
    before = porcelain(repo)
    run("init", "--yes", "--cli", cli)
    assert run("remove", "--yes")[0] == 0
    assert porcelain(repo) == before
    assert not (repo / ".optimizer").exists() and not (repo / AGENTS_DIR[cli].split("/")[0]).exists()


def test_remove_keeps_an_edited_file(repo, run, cli):  # criterion 13
    run("init", "--yes", "--cli", cli)
    (repo / ".optimizer/hints.md").write_text("edited\n", encoding="utf-8")
    code, out = run("remove", "--yes")
    assert code == 0 and "kept (edited)" in out and ".optimizer/hints.md" in out
    assert (repo / ".optimizer/hints.md").read_text(encoding="utf-8") == "edited\n"
    assert not (repo / ".optimizer/config.yaml").exists()


def test_remove_on_an_edited_merged_file_takes_out_only_its_part(repo, run, cli):  # criterion 14
    run("init", "--yes", "--cli", cli)
    with (repo / ".gitignore").open("a", encoding="utf-8") as f:
        f.write("dist/\n")
    run("remove", "--yes")
    text = (repo / ".gitignore").read_text(encoding="utf-8")
    assert BLOCK_START not in text and ".optimizer/" not in text
    assert "node_modules" in text and "dist/" in text


def test_remove_yes_keeps_the_private_folder_and_purge_deletes_it(repo, home, run, cli):  # criterion 15
    run("init", "--yes", "--cli", cli)
    repo_id = (repo / ".optimizer/.bin/repo-id").read_text(encoding="utf-8").strip()
    code, out = run("remove", "--yes")
    assert code == 0 and (home / repo_id).is_dir() and "private folder kept" in out
    run("init", "--yes", "--cli", cli)
    new_id = (repo / ".optimizer/.bin/repo-id").read_text(encoding="utf-8").strip()
    assert run("remove", "--purge-private")[0] == 0
    assert not (home / new_id).exists()


def test_remove_without_tty_or_yes_asks_for_flags(repo, run, cli):  # criterion 15 / 21
    run("init", "--yes", "--cli", cli)
    code, out = run("remove")
    assert code == 2 and "--yes" in out
    assert (repo / ".optimizer").exists()


def test_remove_screen_counts_the_files_from_the_lock(repo, run, cli):  # screen 16
    run("init", "--yes", "--cli", cli)
    n = len(lock(repo)["files"])
    code, out = run("remove", "--yes")
    assert f"removes the {n} files terminator init created (from .optimizer/terminator.lock)" in out
    assert "keeps: your edits listed above, your agent code, your git history" in out
    assert "removed · git status shows only your own changes" in out


def test_remove_count_leaves_out_the_files_it_keeps(repo, run, cli):  # screen 16, review note
    run("init", "--yes", "--cli", cli)
    n = len(lock(repo)["files"])
    hints = repo / ".optimizer/hints.md"
    hints.write_text(hints.read_text(encoding="utf-8") + "\nmine\n", encoding="utf-8")
    code, out = run("remove", "--yes")
    assert code == 0, out
    assert f"removes the {n - 1} files terminator init created" in out and ".optimizer/hints.md" in out


def test_init_twice_points_to_upgrade(repo, run, cli):
    run("init", "--yes", "--cli", cli)
    code, out = run("init", "--yes", "--cli", cli)
    assert code == 2 and "terminator upgrade" in out


def test_init_without_cli_and_no_tty_asks_for_flags(repo, run):  # criterion 21
    code, out = run("init")
    assert code == 2 and "no TTY - pass --yes and the options" in out
