"""The /terminator skill: the flow runs from a chat (VS Code Copilot Chat, Copilot CLI, Claude Code). The order is
the agent's; the rules stay in the scripts it calls, so they hold without `terminator run` around them."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from terminator.cli import build_parser
from terminator.core.repo import require_private
from test_watch import draw, shop  # noqa: F401  (shop is a fixture)

PY = sys.executable
PAYLOAD = Path(__file__).parent.parent / "src/terminator/payload"
SKILL = {"claude": ".claude/skills/terminator/SKILL.md", "copilot": ".github/skills/terminator/SKILL.md"}


def script(repo: Path, *args: str) -> subprocess.CompletedProcess:
    """A harness script as the chat's terminal runs it: no TTY, no `terminator` around it."""
    env = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(require_private(repo).path), "PYTHONUTF8": "1"}
    return subprocess.run([PY, *args], cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8")


def candidate(repo: Path, cid: str) -> dict:
    return yaml.safe_load((repo / f".optimizer/ledger/candidates/{cid}.yaml").read_text(encoding="utf-8"))


# --- the skill ---------------------------------------------------------------------------------------------------

def test_init_writes_the_skill_and_remove_takes_it_away(repo, standins, run, cli):
    code, out = run("init", "--yes", "--cli", cli, "--python", PY)
    assert code == 0, out
    skill = repo / SKILL[cli]
    head = yaml.safe_load(skill.read_text(encoding="utf-8").split("---")[1])
    assert head["name"] == skill.parent.name == "terminator"  # a name that differs from the folder never loads
    assert head["disable-model-invocation"] is True  # only when the person types /terminator
    assert "orchestrate.md" in skill.read_text(encoding="utf-8")
    lock = json.loads((repo / ".optimizer/terminator.lock").read_text(encoding="utf-8"))
    assert SKILL[cli] in json.dumps(lock)
    assert "or from a chat" in " ".join(out.split())
    code, out = run("remove", "--yes")
    assert code == 0 and not skill.exists()


def test_orchestrate_names_only_real_commands():
    text = (PAYLOAD / "common/optimizer/procedures/orchestrate.md").read_text(encoding="utf-8")
    commands = set(build_parser()._subparsers._group_actions[0].choices)
    for cmd in set(re.findall(r"`terminator (\w+)", text)):
        assert cmd in commands, cmd
    ledger = (PAYLOAD / "common/optimizer/scripts/ledger.py").read_text(encoding="utf-8")
    for sub in set(re.findall(r"`L (\w[\w-]*)", text)):
        assert f'add_parser("{sub}"' in ledger, sub
    for procedure in re.findall(r"\.optimizer/procedures/([\w-]+\.md)", text):
        assert (PAYLOAD / "common/optimizer/procedures" / procedure).exists(), procedure


# --- the review, answered in the chat ----------------------------------------------------------------------------

def test_review_records_the_persons_answer_without_a_terminal(shop):
    draw(shop, "YOUR TURN")  # round 3: c010, c011, c012 proposed
    p = script(shop, ".optimizer/scripts/ledger.py", "review", "3", "--approve", "c010,c011",
               "--reject", "c012=too wide for now", "--note", "c011=keep the tool name")
    assert p.returncode == 0, p.stderr
    assert "2 approved -> build phase" in p.stdout
    assert candidate(shop, "c010")["status"] == "approved" and candidate(shop, "c010")["approved_by"] == "you"
    assert candidate(shop, "c011")["human_note"] == "keep the tool name"
    assert candidate(shop, "c012")["status"] == "rejected" and candidate(shop, "c012")["human_note"] == "too wide for now"
    state = yaml.safe_load((shop / ".optimizer/ledger/state.yaml").read_text(encoding="utf-8"))
    assert state["rounds"][3]["status"] == "building"


@pytest.mark.parametrize("args, says", [
    (["--approve", "c010,c011"], "Ask the person about ['c012']"),  # every proposal gets an answer
    (["--approve", "c010,c011,c099", "--reject", "c012=no"], "Not proposals of this round: ['c099']"),
    (["--approve", "c010,c011,c012", "--reject", "c012=no"], "Both approved and rejected: ['c012']"),
    (["--approve", "c010,c011", "--reject", "c012"], "--reject takes CID=TEXT"),
])
def test_a_partial_or_wrong_answer_changes_nothing(shop, args, says):
    draw(shop, "YOUR TURN")
    p = script(shop, ".optimizer/scripts/ledger.py", "review", "3", *args)
    assert p.returncode != 0 and says in p.stderr, p.stderr
    assert {candidate(shop, c)["status"] for c in ("c010", "c011", "c012")} == {"proposed"}


def test_review_without_an_answer_still_needs_a_person(shop):
    draw(shop, "YOUR TURN")
    p = script(shop, ".optimizer/scripts/ledger.py", "review", "3")
    assert p.returncode != 0 and "--approve" in p.stderr


# --- the rules hold inside the scripts ---------------------------------------------------------------------------

def record_protected_hashes(repo: Path) -> None:
    code = ("import sys, json; sys.path.insert(0, '.optimizer/scripts')\n"
            "from common import load_config, private_dir, sha256_protected\n"
            "cfg = load_config(); (private_dir(cfg) / 'protected.sha256.json').write_text(json.dumps(sha256_protected(cfg)))")
    p = script(repo, "-c", code)
    assert p.returncode == 0, p.stderr


@pytest.mark.parametrize("command", [["promote", "c011"], ["built", "c010"]])
def test_promote_and_built_refuse_a_changed_protected_file(shop, command):
    draw(shop, "YOUR TURN")
    record_protected_hashes(shop)
    before = script(shop, ".optimizer/scripts/ledger.py", *command)
    assert before.returncode not in (0, 4)  # untouched: it gets past the guard, then stops on its own checks
    target = shop / ".optimizer/scripts/compare.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n# edited from a chat\n", encoding="utf-8")
    p = script(shop, ".optimizer/scripts/ledger.py", *command)
    assert p.returncode == 4 and "protected file changed: .optimizer/scripts/compare.py" in p.stderr, p.stderr
    rejected = candidate(shop, command[1])  # recorded as the loop's guard records it
    assert rejected["status"] == "rejected" and rejected["rejected_by"] == "guard"
    assert "compare.py" in (shop / ".optimizer/ledger/guard.log").read_text(encoding="utf-8")


def test_eval_refuses_a_changed_test_set(shop):
    draw(shop, "YOUR TURN")
    private = require_private(shop).path
    (private / "test.jsonl").write_text('{"id": "T1"}\n', encoding="utf-8")
    (private / "hashes.json").write_text(json.dumps({"test.jsonl": "0" * 64}), encoding="utf-8")
    p = script(shop, ".optimizer/scripts/eval.py", "--candidates", "c004", "--split", "train")
    assert p.returncode == 4 and "test set changed" in p.stderr, p.stderr
