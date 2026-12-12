"""S5: the watch statuses and the screens, the same on both OSes and both CLIs (criteria 51-57, 61-63)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

import watch_story
from conftest import git
from terminator.core.repo import require_private

PY = sys.executable
SNAPSHOTS = Path(__file__).parent / "snapshots"
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"


@pytest.fixture(params=["claude", "copilot"])
def shop(request, tmp_path, monkeypatch, home, standins, run):
    """A set-up repo named shop-agent, as in the captures."""
    repo = tmp_path / "shop-agent"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    monkeypatch.chdir(repo)
    models = ["--strong-model", "gpt-5", "--cheap-model", "gpt-5-mini"] if request.param == "copilot" else []
    code, out = run("init", "--yes", "--cli", request.param, "--python", PY, *models)
    assert code == 0, out
    return repo


def draw(repo: Path, status: str, *extra: str, now=watch_story.NOW, max_rounds: int = 6) -> str:
    private = require_private(repo).path
    watch_story.write(repo, private, status, max_rounds)
    cfg = repo / ".optimizer" / "config.yaml"
    cfg.write_text(re.sub(r"max_rounds: \d+", f"max_rounds: {max_rounds}", cfg.read_text(encoding="utf-8")), encoding="utf-8")
    env = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(private), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([PY, ".optimizer/scripts/watch.py", "--once", "--width", "110", "--at", now.isoformat(), *extra],
                       cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    return p.stdout


def bar_lines(screen: str) -> list[str]:
    """The status bar: the second panel of the screen (its two inner lines)."""
    lines = screen.splitlines()
    top = [i for i, l in enumerate(lines) if l.lstrip().startswith(("╭", "+"))]
    start = top[1]
    end = next(i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith(("╰", "+")))
    return [l.strip("│| ").rstrip() for l in lines[start + 1:end]]


CLI_SPECIFIC = [(".claude/agents", "<agents>"), (".github/agents", "<agents>"), (".claude/settings.json", "<hook>"),
                (".github/hooks/optimizer.json", "<hook>"), ("Claude Code CLI", "<CLI>"), ("GitHub Copilot CLI", "<CLI>")]


def normalize(screen: str) -> str:
    """Criterion 63: the four combinations may differ only in paths, the CLI name and the shell prompt."""
    for a, b in CLI_SPECIFIC:
        screen = screen.replace(a, b)
    # the harness's own file count grows with the payload; keep the column width so the frame stays aligned
    return re.sub(r"and (\d+) more", lambda m: "and " + "N".rjust(len(m.group(1)), "N") + " more", screen)


def check_snapshot(name: str, screen: str) -> None:
    """One snapshot per screen; the clock column and the repo-specific numbers are fixed by the story."""
    screen = normalize(screen)
    path = SNAPSHOTS / f"{name}.txt"
    if UPDATE or not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_text(screen, encoding="utf-8")
    assert screen == path.read_text(encoding="utf-8"), f"snapshot {path.name} changed (UPDATE_SNAPSHOTS=1 to accept)"


@pytest.mark.parametrize("status", watch_story.STATUSES)
def test_each_status_draws_its_bar_and_action_on_line_one(shop, status):  # criteria 52, 61, 63
    screen = draw(shop, status)
    first = bar_lines(screen)[0]
    assert len(first) <= 110
    assert first.lstrip().startswith(status)
    others = [s for s in watch_story.STATUSES if s != status]
    assert not any(re.search(rf"^\s*{re.escape(s)}\s", first) for s in others)
    action = {"RUNNING": "next decision: review of round", "YOUR TURN": "answer in the terminal running terminator run",
              "STALLED?": "terminator logs; Ctrl+C, then terminator run resumes",
              "STOPPED": "terminator run (continues from the ledger)",
              "NEEDS A FIX": "restore them, or terminator rehash if you changed them",
              "FINISHED": "next: terminator final", "DONE": "review the diff and merge"}[status]
    assert action in first, first
    check_snapshot(f"watch_{status.strip('?').replace(' ', '_').lower()}", screen)


def test_running_screen(shop):  # criterion 51
    screen = draw(shop, "RUNNING")
    for text in ("round 3 of 6", "BUILD", "normal", "latest", "builder", "eval.py --candidates c010 --review 1",
                 "nothing needed from you", "next decision: review of round 4", "left", "progress", "run", "scoreboard",
                 "candidates", "decision journal", "alive", "last action 0 s ago"):
        assert text in screen, text


def test_your_turn_names_round_and_count(shop):  # criterion 29
    first = bar_lines(draw(shop, "YOUR TURN"))[0]
    assert "round 3: choose among 3 proposals" in first and "answer in the terminal running terminator run" in first


@pytest.mark.parametrize("age,expected", [(39, "RUNNING"), (41, "STOPPED")])
def test_heartbeat_older_than_40_s_is_stopped(shop, age, expected):  # criterion 53
    draw(shop, "RUNNING")
    loop = shop / ".optimizer/ledger/loop.json"
    import json

    data = json.loads(loop.read_text(encoding="utf-8"))
    data["updated_at"] = (watch_story.NOW - timedelta(seconds=age)).isoformat()
    loop.write_text(json.dumps(data), encoding="utf-8")
    log = shop / ".optimizer/ledger/sessions/round3_build_try0.log"
    stamp = watch_story.NOW.timestamp()
    os.utime(log, (stamp, stamp))
    screen = render_only(shop)
    assert bar_lines(screen)[0].lstrip().startswith(expected)


def render_only(repo: Path, now=watch_story.NOW) -> str:
    env = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(require_private(repo).path), "PYTHONUTF8": "1"}
    return subprocess.run([PY, ".optimizer/scripts/watch.py", "--once", "--width", "110", "--at", now.isoformat()],
                          cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8").stdout


@pytest.mark.parametrize("idle,expected", [(4 * 60 + 59, "RUNNING"), (5 * 60 + 1, "STALLED?")])
def test_five_minutes_without_activity_is_stalled(shop, idle, expected):  # criterion 54
    draw(shop, "RUNNING")
    import yaml

    state_file = shop / ".optimizer/ledger/state.yaml"
    state = yaml.safe_load(state_file.read_text(encoding="utf-8"))
    state["rounds"][3]["steps"][-1]["at"] = (watch_story.NOW - timedelta(seconds=idle)).isoformat()
    state_file.write_text(yaml.safe_dump(state), encoding="utf-8")
    log = shop / ".optimizer/ledger/sessions/round3_build_try0.log"
    stamp = (watch_story.NOW - timedelta(seconds=idle)).timestamp()
    os.utime(log, (stamp, stamp))
    assert bar_lines(render_only(shop))[0].lstrip().startswith(expected)


def test_finished_and_done(shop):  # criteria 56, 57
    finished = draw(shop, "FINISHED", max_rounds=3)
    bar = " ".join(bar_lines(finished))
    for text in ("FINISHED", "stopped: max rounds reached", "next: terminator final", "best c011", "3 changes kept",
                 "train fixed 16/17", "val +19"):
        assert text in bar, text
    assert " FINISHED " in finished.splitlines()[2] or "FINISHED" in finished[:2000]
    done = draw(shop, "DONE", max_rounds=3)
    header = done[: done.index("╰")]
    assert " DONE " in header and "FINISHED" not in header  # issue UI defect 3
    assert "test 53% → 80%" in " ".join(bar_lines(done))


def test_ascii_marks_where_the_console_cannot_encode_them(shop):  # criterion 62
    screen = draw(shop, "RUNNING", "--ascii")
    assert screen.isascii(), sorted({c for c in screen if not c.isascii()})
    assert "RUNNING" in screen and "v select" in screen
    widths = {len(l) for l in draw(shop, "RUNNING").splitlines()}
    assert {len(l) for l in screen.splitlines()} <= widths | {len(l) for l in screen.splitlines() if "T-800" in l}


def test_cp1252_console_falls_back_to_ascii(shop):  # criterion 62: classic console without UTF-8
    private = require_private(shop).path
    watch_story.write(shop, private, "RUNNING")
    env = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(private), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    p = subprocess.run([PY, ".optimizer/scripts/watch.py", "--once", "--width", "110", "--at", watch_story.NOW.isoformat()],
                       cwd=shop, env=env, capture_output=True)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    p.stdout.decode("ascii")  # nothing garbled: plain ASCII
