"""S5: the review by keys, the final screen, the `next:` lines and the ASCII fallback (plan criteria 57-65)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import git
from terminator.core.repo import require_private

PY = sys.executable
SNAPSHOTS = Path(__file__).parent / "snapshots"
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"

# the keys prompt_toolkit reads: Enter, Space, arrow down (VT100), as a terminal sends them on both OSes
ENTER, SPACE, DOWN = "\r", " ", "\x1b[B"


def init(run, cli: str = "claude") -> None:
    code, out = run("init", "--yes", "--cli", cli, "--python", PY)
    assert code == 0, out


def pinned(repo, code: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run Python `code` with the repo's pinned scripts importable, as the loop does."""
    full = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(require_private(repo).path), "PYTHONUTF8": "1", **(env or {})}
    prelude = "import sys, json; sys.path.insert(0, '.optimizer/scripts')\n"
    return subprocess.run([PY, "-c", prelude + code], cwd=repo, env=full, capture_output=True, text=True,
                          encoding="utf-8")


def check_snapshot(name: str, screen: str) -> None:
    path = SNAPSHOTS / f"{name}.txt"
    if UPDATE or not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_text(screen, encoding="utf-8")
    assert screen == path.read_text(encoding="utf-8"), f"snapshot {path.name} changed (UPDATE_SNAPSHOTS=1 to accept)"


# --- review by keys (screens 09-10, criteria 58-60 and 64) ----------------------------------------------------------

PROPOSALS = [
    {"id": f"c00{n}", "kind": "patch", "title": title, "lever": "prompt", "change_type": "rule",
     "root_cause_category": "missing_rule", "target_case_ids": [f"q{n}"], "root_cause": "the prompt says nothing",
     "hypothesis": "a rule fixes it", "expected_benefit": "+1 case", "status": "proposed", "round": 1}
    for n, title in ((1, "state the operator"), (2, "rewrite the whole prompt"))
]

REVIEW = """
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
import ledger
proposed = json.loads(sys.argv[1])
with create_pipe_input() as inp, create_app_session(input=inp, output=DummyOutput()):
    inp.send_text(sys.argv[2])
    ledger.review_by_selection(proposed, 1)
print(json.dumps({c["id"]: [c["status"], c.get("human_note")] for c in proposed}))
"""


def review(repo, keys: str) -> dict:
    code = REVIEW.replace("sys.argv[1]", repr(json.dumps(PROPOSALS))).replace("sys.argv[2]", repr(keys))
    out = pinned(repo, code)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_enter_alone_approves_every_proposal(repo, standins, run):  # criterion 58: every proposal starts ticked
    init(run)
    # Enter confirms the approval, Enter = no builder note, Enter = no new idea
    assert review(repo, ENTER + ENTER + ENTER) == {"c001": ["approved", None], "c002": ["approved", None]}


def test_untick_with_space_then_pick_the_reason_with_arrows(repo, standins, run):  # criteria 59, 60, 64
    init(run)
    # arrow down to c002, Space unticks it, Enter confirms; the reason: arrow down once = "too wide for now", Enter;
    # no builder note (Enter), no new idea (Enter)
    keys = DOWN + SPACE + ENTER + DOWN + ENTER + ENTER + ENTER
    assert review(repo, keys) == {"c001": ["approved", None], "c002": ["rejected", "too wide for now"]}
    stored = (repo / ".optimizer/ledger/candidates/c002.yaml").read_text(encoding="utf-8")
    assert "too wide for now" in stored  # the journal on the watch screen reads it from here


# --- the final screen (screen 12, criterion 57) ---------------------------------------------------------------------

VERDICT = {"candidate": "c007", "test_pass_rate": {"baseline": 0.53, "candidate": 0.80},
           "test_guidelines_rate": {"baseline": 0.71, "candidate": 0.88},
           "test_flips_to_pass": ["t03", "t11", "t12", "t19"], "test_flips_to_fail": [], "guard_failures": [],
           "generalizes": True}


def final_screen(repo, verdict: dict, guard: int = 12) -> str:
    rows = [{"passed": True, "guidelines_ok": True}] * guard
    out = pinned(repo, f"import screens\nprint(screens.final_report({verdict!r}, 15, {rows!r}, 'main', title=True))")
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_final_screen_when_it_generalizes(repo, standins, run):
    init(run)
    screen = final_screen(repo, VERDICT)
    assert "test pass rate: baseline 53% → c007 80%   (+4 cases, 0 lost)" in screen
    assert "guard: 12/12 pass, 0 regressions" in screen
    assert "branch: optimizer/c007" in screen
    assert screen.rstrip().splitlines()[-1] == "next: git diff main...optimizer/c007"
    check_snapshot("final_generalizes", screen)


def test_final_screen_when_it_does_not_generalize(repo, standins, run):
    init(run)
    screen = final_screen(repo, {**VERDICT, "generalizes": False, "guard_failures": ["g04"]}, guard=12)
    assert "Does NOT generalize" in screen and "guard: 12/12 pass, 1 regression" in screen
    assert screen.rstrip().splitlines()[-1] == "next: nothing to merge; read .optimizer/lessons/"
    check_snapshot("final_not_generalizes", screen)


# --- one next step at the end of every command (criterion 65) -------------------------------------------------------

def last_line(out: str) -> str:
    return [line for line in out.splitlines() if line.strip()][-1].strip()


def test_every_command_ends_with_one_next_step(repo, standins, run):
    code, out = run("run")  # an error: not set up yet
    assert code == 2 and last_line(out).startswith("next: ") and "terminator init" in last_line(out)
    init(run)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "harness")
    for argv, expected in ((("status",), "next: terminator watch"), (("logs", "-n", "1"), "next: terminator watch"),
                           (("final",), "next: terminator baseline")):
        code, out = run(*argv)
        assert last_line(out) == expected, (argv, out)
    code, out = run("remove", "--yes")
    assert code == 0 and last_line(out) == "next: nothing needed"


# --- ASCII where the console cannot encode the marks (criterion 62) -------------------------------------------------

@pytest.mark.parametrize("argv", [["version"], ["doctor"]])
def test_tool_falls_back_to_ascii_on_a_cp1252_console(repo, standins, run, argv):
    init(run)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    env.pop("PYTHONUTF8")
    out = subprocess.run([PY, "-m", "terminator", *argv], cwd=repo, env=env, capture_output=True)
    text = out.stdout.decode("cp1252")
    assert text.isascii(), [c for c in text if not c.isascii()][:10]
    assert "next" in text and "?" * 3 not in text  # no character was replaced by "?"


def test_tool_keeps_the_unicode_marks_on_a_utf8_console(repo, standins, run):
    init(run)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    out = subprocess.run([PY, "-m", "terminator", "doctor"], cwd=repo, env=env, capture_output=True)
    assert "✓" in out.stdout.decode("utf-8")


# --- terminator's own screens (01, 03, 04, 05, 16; criterion 63) ----------------------------------------------------

def tool_screen(text: str, repo: Path, home: Path) -> str:
    """The screen with the machine-specific parts named: paths, versions, the OS and the box padding they move."""
    import platform
    import re

    from terminator import __version__

    text = text.replace(str(repo), "<repo>").replace(str(home), "<home>").replace(sys.executable, "<python>")
    text = re.sub(r"<home>[\\/][\w.-]+-[0-9a-f]{4}", "<private>", text)
    # any other absolute path (a temp folder, or one cut short with … to fit its column)
    text = re.sub(r"(?<![\w<>.])(/|[A-Za-z]:[\\/])[^\s│]*( agent\S*)?", "<path>", text).replace("\\", "/")
    text = text.replace(f"Python {platform.python_version()}", "Python <x.y.z>").replace(__version__, "<version>")
    text = re.sub(r"(·  )[^·\n]+?(  ·  <repo>|  ·  shop agent)", r"\1<os>\2", text)
    text = text.replace("repo <repo>", "repo <path>")  # the banner cuts a long repo path short (Windows)
    lines = [re.sub(r" {2,}", "  ", line.replace("<path> │", "<path>  │")).rstrip() for line in text.splitlines()]
    return "\n".join(lines) + "\n"


def test_tool_screens_snapshots(repo, home, standins, run, cli, monkeypatch, no_secrets):
    monkeypatch.setenv("COPILOT_GITHUB_TOKEN", "stand-in")  # Copilot's sign-in reads as "signed in" on every machine
    code, out = run("version")
    assert code == 0
    check_snapshot(f"tool_01_version_{cli}", tool_screen(out, repo, home))
    code, out = run("doctor")
    check_snapshot(f"tool_04_doctor_problems_{cli}", tool_screen(out, repo, home))
    code, out = run("init", "--yes", "--cli", cli, "--python", PY)
    assert code == 0, out
    check_snapshot(f"tool_03_init_done_{cli}", tool_screen(out, repo, home))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "harness")
    code, out = run("doctor")
    check_snapshot(f"tool_05_doctor_{cli}", tool_screen(out, repo, home))
    code, out = run("remove", "--yes")
    assert code == 0, out
    check_snapshot(f"tool_16_remove_{cli}", tool_screen(out, repo, home))


# --- baseline and review screens (06, 09; criterion 63) -------------------------------------------------------------

def test_baseline_screen(repo, standins, run):
    init(run)
    labels = {f"q{n}": "stable-pass" if n <= 31 else "stable-fail" for n in range(1, 61)}
    sizes = {"test": 15, "train": 17, "val": 17, "guard": 11, "flaky": 0}
    out = pinned(repo, "import screens\nprint(screens.baseline_report(%r, %r, 3, 0.0, '1c4e' + '0' * 56 + '9b02', None, []))"
                 % (labels, sizes))
    assert out.returncode == 0, out.stderr
    assert "test set frozen: sha256 1c4e…9b02 (only you can run it: terminator final)" in out.stdout
    check_snapshot("baseline_06", out.stdout)


def test_review_screen_lists_every_proposal_field(repo, standins, run):  # screen 09
    init(run)
    code = REVIEW.replace("sys.argv[1]", repr(json.dumps(PROPOSALS))).replace("sys.argv[2]", repr(ENTER * 3))
    out = pinned(repo, code)
    assert out.returncode == 0, out.stderr
    screen = "\n".join(out.stdout.splitlines()[:-1]) + "\n"
    for field in ("lever:", "category:", "targets:", "root cause:", "hypothesis:", "expected benefit:"):
        assert field in screen
    check_snapshot("review_09", screen)
