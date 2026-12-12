"""S6: unattended runs and `status --json` (plan criteria 39-40, door 4)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

import watch_story
from terminator.core.repo import require_private
from test_watch import bar_lines, draw, shop  # noqa: F401  (shop is a fixture)

PY = sys.executable
DOOR_4_KEYS = ["repo", "cli", "version", "state", "needs_human", "action", "round", "max_rounds", "best",
               "val_net_gain_total", "eta_minutes", "final"]
STATE_OF = {"RUNNING": "running", "YOUR TURN": "awaiting_review", "STALLED?": "stalled", "STOPPED": "stopped",
            "NEEDS A FIX": "needs_fix", "FINISHED": "finished", "DONE": "done"}


def status_json(run, *extra: str) -> tuple[int, dict]:
    code, out = run("status", "--json", *extra)
    return code, json.loads(out)  # exactly one JSON object: anything else on stdout fails to parse


def test_before_init_it_says_not_set_up(repo, standins, run):
    code, obj = status_json(run)
    assert code == 2
    assert list(obj) == DOOR_4_KEYS and obj["state"] == "not_set_up" and obj["action"] == "terminator init"


def test_before_baseline_it_says_not_set_up(shop, run):
    code, obj = status_json(run)
    assert code == 0
    assert obj["state"] == "not_set_up" and obj["action"] == "terminator baseline" and obj["needs_human"] is False
    assert obj["repo"] == "shop-agent" and obj["cli"] in ("claude", "copilot") and obj["version"]


@pytest.mark.parametrize("status", watch_story.STATUSES)
def test_state_and_action_are_the_ones_watch_shows(shop, run, status):  # criterion 40
    screen = draw(shop, status)
    code, obj = status_json(run, "--at", watch_story.NOW.isoformat())
    assert code == 0 and list(obj) == DOOR_4_KEYS
    assert obj["state"] == STATE_OF[status]
    assert obj["needs_human"] is (status in ("YOUR TURN", "NEEDS A FIX"))
    line1 = bar_lines(screen)[0]
    assert line1.startswith(status)
    if status == "YOUR TURN":  # door 4's literal: "review round 3: 3 proposals"
        assert obj["action"] == f"review round {obj['round']}: 3 proposals", obj
    else:
        assert obj["action"] in line1, (obj["action"], line1)
    assert obj["max_rounds"] == 6 and obj["best"].startswith("c")
    assert isinstance(obj["val_net_gain_total"], int)
    assert (obj["final"] is not None) is (status == "DONE")
    if status == "RUNNING":
        assert isinstance(obj["eta_minutes"], int)


def test_unattended_run_stops_at_the_review_and_exits_0(shop, run):  # criterion 39
    draw(shop, "YOUR TURN")
    env = {**os.environ, "PYTHONUTF8": "1"}
    p = subprocess.run([PY, "-m", "terminator", "run", "--yes"], cwd=shop, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "waits for your review" in p.stdout
    assert "Approve which" not in p.stdout  # nothing prompted
    state = (shop / ".optimizer/ledger/state.yaml").read_text(encoding="utf-8")
    assert "awaiting_review" in state
    code, obj = status_json(run)
    assert obj["state"] == "awaiting_review" and obj["needs_human"] is True
    assert not (require_private(shop).path / "run.lock").exists()


@pytest.mark.parametrize("cli_name", ["claude", "copilot"])
def test_init_with_yes_and_stdin_closed_does_not_prompt(repo, standins, cli_name):  # criterion 39
    models = ["--strong-model", "gpt-5", "--cheap-model", "gpt-5-mini"] if cli_name == "copilot" else []
    p = subprocess.run([PY, "-m", "terminator", "init", "--yes", "--cli", cli_name, "--python", PY, *models],
                       cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONUTF8": "1"}, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "?" not in p.stdout.splitlines()[0]  # no question asked
