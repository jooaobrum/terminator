"""Live view of the optimizer: where the run is, what the agent CLI is doing, how the candidates score.

    python .optimizer/scripts/watch.py           # full-screen live view, refreshes every 2 s (Ctrl+C to quit)
    python .optimizer/scripts/watch.py --once    # print the view once (for a log or a screenshot)
    python .optimizer/scripts/watch.py --logo heavy   # header logo: skull (default), visor, heavy or flex

Read-only: it reads the ledger, the candidates, the session logs and stops.log, and never writes.
Run it in a second terminal next to run_optimizer. Needs `rich` (uv add rich).
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone

from common import ASCII, ascii_wanted
from common import (
    CANDIDATES_DIR, LEDGER_DIR, OPT, RESULTS_DIR, ROOT, STATE_FILE, load_config, private_dir, read_jsonl, read_yaml,
    guarded_changes,
)

try:
    from rich import box
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
except ImportError:
    sys.exit("watch.py needs rich: uv add rich (or pip install rich)")

PROPOSE_STEPS = ["select", "evaluate_parent", "diagnose", "research", "propose", "awaiting_approval"]
BUILD_STEPS = ["build", "filter_train", "eval_val", "guard", "decide", "lessons", "done"]
STEP_LABELS = {"evaluate_parent": "parent", "awaiting_approval": "review", "filter_train": "train",
               "eval_val": "val", "guard": "guard"}
NAME = "terminator"
MODE_STYLE = {"normal": "bold white on blue", "research": "bold white on magenta", "consolidate": "bold black on yellow"}
STATUS_STYLE = {"proposed": "dim", "approved": "blue", "built": "cyan", "promoted": "bold green",
                "discarded": "red", "rejected": "dim red", "build_rejected": "red"}
ROLES = ("rationalizer", "analyzer", "builder", "researcher", "trace-summarizer", "goal-tree", "trajectory-scorer")
STALL_AFTER_S = 300  # no action for 5 minutes during a phase: flag it
HEARTBEAT_S = 40  # `terminator run` refreshes loop.json every 10 s: older than this, it is not running
WIDTH = 110  # the screens are drawn for this width; the status and its action stay on the bar's first line

_fixed_now = None  # --at: a fixed clock for snapshots and tests


def clock() -> float:
    return _fixed_now if _fixed_now is not None else time.time()


def now_dt() -> datetime:
    return datetime.fromtimestamp(clock(), timezone.utc)


# Criterion 62: where the console cannot encode the marks, each one becomes one ASCII character (columns stay aligned)
BOX = box.ROUNDED
BOX_HEAD = box.SIMPLE_HEAD
ascii_only = False


def can_encode(encoding: str) -> bool:
    try:
        ("✓✗◉○·█░→▲▼■●…≥≤▁▇▀▄" + "╭─╮│╰╯").encode(encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def wants_ascii() -> bool:
    """`terminator` passes TERMINATOR_ASCII=1 when its own console needed ASCII (criterion 62)."""
    return ascii_wanted() or not can_encode(getattr(sys.stdout, "encoding", "") or "")


class AsciiStream:
    """Writes to the real stream with the marks and the box drawing turned into ASCII."""

    def __init__(self, stream) -> None:
        self.stream = stream
        self.encoding = getattr(stream, "encoding", None) or "ascii"

    def write(self, text: str) -> int:
        return self.stream.write(text.translate(ASCII).encode(self.encoding, "replace").decode(self.encoding))

    def flush(self) -> None:
        self.stream.flush()

    def isatty(self) -> bool:
        return self.stream.isatty()

    def fileno(self) -> int:
        return self.stream.fileno()


def use_ascii() -> None:
    global BOX, BOX_HEAD, ascii_only
    BOX, BOX_HEAD, ascii_only = box.ASCII, box.ASCII, True


def panel(body, **kw) -> Panel:
    return Panel(body, box=BOX, **kw)

# Pixel-art logos: one letter per pixel, two pixel rows per text line (drawn with half blocks).
# Letters map to LOGO_COLORS, "." is empty. Pick one with --logo; redraw them here.
LOGO_COLORS = {"W": "#f8fafc", "g": "#cbd5e1", "x": "#334155", "d": "#1f2937", "m": "#6b7280", "s": "#9ca3af", "l": "#e5e7eb", "c": "#22d3ee", "C": "#a5f3fc",
               "o": "#fb923c", "O": "#fed7aa", "y": "#facc15", "k": "#0b0f17", "w": "#f8fafc", "G": "#4ade80"}
LOGOS = {
    # pixel skull with cyan eyes
    "skull": [
        ".....xxxxxx.....",
        "...xxWWWWWWxx...",
        "..xWWWWWWWWWgx..",
        ".xWWWWWWWWWWWgx.",
        ".xWWWWWWWWWWWgx.",
        "xWWWWWWWWWWWWWgx",
        "xWWkkkkWWkkkkWgx",
        "xWkkkkkWWkkkkkgx",
        "xWkkckkWWkkckkgx",
        "xWWkkkkWWkkkkWgx",
        ".xWWWWWkkWWWWgx.",
        "..xxWWWkkWWWgx..",
        "...xWWWWWWWgx...",
        "...xWkWkWkWkx...",
        "...xWkWkWkWkx...",
        "....xxxxxxxx....",
    ],
    # steel head, cyan scan-line visor, rivets, jaw grille
    "visor": [
        ".....dddddddd.....",
        "...ddlllllllsdd...",
        "..dlllssssssssmd..",
        "..dlsylssssylssmd.",
        "..dlsssssssssssmd.",
        ".ddlsssssssssssmdd",
        "dmdkkkkkkkkkkkkdmd",
        "dmdkCccccccccCkdmd",
        ".ddkkkkkkkkkkkkdd.",
        "..dlsssssssssssmd.",
        "..dlsdkdkdkdkdsmd.",
        "..dlsdldldldldsmd.",
        "..dmsdkdkdkdkdsmd.",
        "...dmmssssssmmd...",
        "....dddddddddd....",
    ],
    # heavy-duty head, hazard stripes, orange visor
    "heavy": [
        "....dddddddddd....",
        "..ddssssssssssdd..",
        ".dlllllllllllllsd.",
        ".dlyyddyyddyyddsd.",
        ".dlssssssssssssmd.",
        "dmdkkkkkkkkkkkkdmd",
        "dmdkooOooooooOkdmd",
        "dmdkkkkkkkkkkkkdmd",
        ".dlssssssssssssmd.",
        ".dlsmmmmmmmmmmsmd.",
        ".dlsmlmlmlmlmmsmd.",
        ".dlsmmmmmmmmmmsmd.",
        "..dmsssssssssmmd..",
        "...dddddddddddd...",
    ],
    # small robot flexing: it makes agents stronger
    "flex": [
        ".....y................",
        ".....d........dddd....",
        "..ddddddd....dllssd...",
        "..dllllld....dlsssd...",
        "..dcccccd....dssssd...",
        "..dcwcccd.....dssd....",
        "..dllllld.....dssd....",
        "..ddGGGdd..ddddssd....",
        "...ddddd..dlllssssd...",
        "..dssssdddlsssssssd...",
        ".dslsssssssssssssd....",
        ".dssssssssdddddd......",
        ".dssssssssd...........",
        "..dssssssd............",
        "..dd....dd............",
        "..dd....dd............",
    ],
}
LOGO = LOGOS["skull"]


def logo() -> Text:
    if ascii_only:  # no half blocks on this console
        return Text("[ T-800 ]", style="bold")
    rows = LOGO + ["." * len(LOGO[0])] * (len(LOGO) % 2)
    out = Text(no_wrap=True)
    for top, bottom in zip(rows[0::2], rows[1::2], strict=True):
        for a, b in zip(top, bottom, strict=True):
            ca, cb = LOGO_COLORS.get(a), LOGO_COLORS.get(b)
            if ca and cb:
                out.append("▀", style=f"{ca} on {cb}")
            elif ca or cb:
                out.append("▀" if ca else "▄", style=ca or cb)
            else:
                out.append(" ")
        out.append("\n")
    out.rstrip()
    return out


def ago(iso: str) -> str:
    seconds = int(clock() - datetime.fromisoformat(iso).timestamp())
    if seconds < 60:
        return f"{seconds}s ago"
    return f"{seconds // 60}m ago" if seconds < 3600 else f"{seconds // 3600}h{seconds % 3600 // 60:02d} ago"


def bar(done: int, total: int, width: int = 12, color: str = "green") -> Text:
    filled = round(width * done / total) if total else 0
    return Text("█" * filled, style=color) + Text("░" * (width - filled), style="grey35")


def all_candidates() -> list:
    return sorted((read_yaml(p) for p in CANDIDATES_DIR.glob("c*.yaml")), key=lambda c: c["id"])


def session_logs() -> list:
    folder = LEDGER_DIR / "sessions"
    return sorted(folder.glob("*.log"), key=lambda p: p.stat().st_mtime) if folder.exists() else []


def shown_round(state: dict, max_rounds: int) -> tuple:
    """(round, its ledger entry, header phase): the round the screen is about."""
    r = state["current_round"]
    rnd = state["rounds"].get(r, {})
    phase = {"proposing": "PROPOSE", "awaiting_review": "REVIEW", "building": "BUILD", "done": "DONE"}.get(rnd.get("status"), "PROPOSE")
    if r > max_rounds:  # the loop moved past its last round: show the last one
        r, rnd = max_rounds, state["rounds"].get(max_rounds, {})
    if state.get("final"):
        phase = "DONE"  # the final test ran (issue UI defect 3: not FINISHED)
    elif loop_status().get("state") == "finished" or state["current_round"] > max_rounds:
        phase = "FINISHED"
    if phase in ("DONE", "FINISHED") and not rnd.get("steps") and r > 1:  # the ledger opened a round that never ran
        r -= 1
        rnd = state["rounds"].get(r, {})
    return r, rnd, phase


# Door 4: `status --json` names the same status the watch bar shows. Keys are only ever added.
JSON_STATES = {"RUNNING": "running", "YOUR TURN": "awaiting_review", "STALLED?": "stalled", "STOPPED": "stopped",
               "NEEDS A FIX": "needs_fix", "FINISHED": "finished", "DONE": "done"}


def status_object() -> dict:
    """The door 4 object (screen 14), for CI and other agents."""
    cfg = load_config()
    lock_file = OPT / "terminator.lock"
    lock = json.loads(lock_file.read_text(encoding="utf-8")) if lock_file.exists() else {}
    max_rounds = cfg["loop"]["max_rounds"]
    out = {"repo": ROOT.name, "cli": lock.get("cli"), "version": lock.get("version"), "state": "not_set_up",
           "needs_human": False, "action": "terminator baseline", "round": None, "max_rounds": max_rounds,
           "best": None, "val_net_gain_total": 0, "eta_minutes": None, "final": None}
    state = read_yaml(STATE_FILE)
    if not state:  # set up, but no baseline yet: nothing to watch
        return out
    cands = all_candidates()
    r, rnd, _ = shown_round(state, max_rounds)
    status, headline, action, _ = decide_status(cfg, state, rnd, r, max_rounds, cands, session_logs())
    key = JSON_STATES[status]
    if key == "awaiting_review":  # door 4's literal: what to review, not where to answer
        n = sum(1 for c in cands if c["round"] == r and c["status"] == "proposed")
        action = f"review round {r}: {n} proposal{'s' * (n != 1)}"
    estimate = eta(state, r, max_rounds) if key in ("running", "stalled", "stopped", "awaiting_review") else None
    won = [c for c in cands if c["status"] == "promoted" and c.get("round")]
    out.update(state=key, needs_human=key in ("awaiting_review", "needs_fix"), action=action.removeprefix("next: "),
               round=r, best=state["best"],
               val_net_gain_total=sum(((c.get("eval", {}).get("val") or {}).get("net_gain") or 0) for c in won),
               eta_minutes=round(estimate[0] / 60) if estimate else None, final=state.get("final"))
    return out


def render(width: int = WIDTH):
    cfg = load_config()
    state = read_yaml(STATE_FILE)
    if not state:
        return panel("No run yet: start with terminator baseline, then terminator run.", title="agent optimizer")
    cands = all_candidates()
    max_rounds = cfg["loop"]["max_rounds"]
    r, rnd, phase = shown_round(state, max_rounds)
    steps = [s["step"] for s in rnd.get("steps", [])]
    mode = rnd.get("mode") or "normal"

    # Header: logo | name, round, latest activity, why this mode | clock.
    last_at = rnd["steps"][-1]["at"] if rnd.get("steps") else None
    round_line = Text.assemble(("round ", "grey62"), (f"{r}", "bold cyan"), (f" of {max_rounds}  ", "grey62"),
                               bar(r - (rnd.get("status") != "done"), max_rounds, 18, "cyan"),
                               "  ", (f" {phase} ", "bold black on green" if phase == "DONE" else "bold black on cyan"), " ", (f" {mode} ", MODE_STYLE.get(mode, "bold")))
    right = Text.assemble((datetime.fromtimestamp(clock()).strftime("%H:%M:%S"), "bold"), "\n",
                          (f"last step {ago(last_at)}" if last_at else "", "grey62"), "\n",
                          (f"best {state['best']}", "green"))

    # Stepper of the current round: one line per phase.
    wanted = [s for s in PROPOSE_STEPS if s != "research" or mode == "research"] + BUILD_STEPS[:-1]  # "done" shows as the DONE badge
    reached = [s for s in wanted if s in steps or any(x.startswith(s) for x in steps)]
    current = reached[-1] if reached and rnd.get("status") != "done" else None
    stepper = Table.grid(padding=(0, 1))
    stepper.add_column(style="bold grey62", width=7); stepper.add_column()
    for phase_name, phase_steps in (("propose", PROPOSE_STEPS), ("build", BUILD_STEPS)):
        line = Text(no_wrap=True, overflow="ellipsis")
        for i, s in enumerate(x for x in wanted if x in phase_steps):
            if i:
                line.append("  ")
            label = STEP_LABELS.get(s, s)
            if s == current:
                line.append(f"◉ {label}" + (f" ({ago(last_at).replace(' ago', '')})" if last_at else ""), style="bold yellow")
            elif s in reached:
                line.append(f"✓ {label}", style="green")
            else:
                line.append(f"○ {label}", style="grey50")
        stepper.add_row(phase_name, line)

    # Progress: best candidate, what it fixed, history of promotions.
    best = state["best"]
    sizes = state.get("split_sizes", {})
    runs = {}
    for row in read_jsonl(RESULTS_DIR / best / "train.jsonl"):
        runs.setdefault(row["id"], []).append(row["passed"])
    train_fixed = sum(1 for v in runs.values() if all(v))
    val_total = sum((c.get("eval", {}).get("val", {}) or {}).get("net_gain", 0) for c in cands if c["status"] == "promoted")
    progress = Table.grid(padding=(0, 1))
    progress.add_column(style="grey62"); progress.add_column()
    best_title = next((c["title"] for c in cands if c["id"] == best), "baseline")
    progress.add_row("best", Text(best, style="bold green") + Text("  " + (best_title[:44] + "…" if len(best_title) > 45 else best_title), style="grey70"))
    progress.add_row("train fixed", bar(train_fixed, sizes.get("train", 0)) + Text(f" {train_fixed}/{sizes.get('train', 0)}"))
    progress.add_row("val net gain", Text(f"+{val_total}", style="bold green" if val_total > 0 else "") +
                     Text(f"  (promotion needs ≥ +{state['promotion_threshold']} per round)", style="grey62"))
    history = Text()
    for n in sorted(state["rounds"]):
        rd = state["rounds"][n]
        won = next((c for c in cands if c["id"] == rd.get("promoted")), None)
        gain = (won or {}).get("eval", {}).get("val", {}).get("net_gain") if won else None
        if rd.get("status") != "done":
            history.append(f" r{n} … ", style="yellow")
        elif won:
            history.append(f" r{n} {'▲' if (gain or 0) > 0 else '■'}{gain:+d} " if gain is not None else f" r{n} ■ ", style="green")
        else:
            history.append(f" r{n} · ", style="grey50")
    progress.add_row("rounds", history)
    final = state.get("final")
    if final:
        t = final["test_pass_rate"]
        progress.add_row("final test", Text(f"{t['baseline']:.0%} → {t['candidate']:.0%} ({final['candidate']})", style="bold green"))

    # Health: relaunches, last stop event, sessions.
    health = Table.grid(padding=(0, 1))
    health.add_column(style="grey62"); health.add_column()
    relaunches = sum((rd.get("relaunches") or {}).get(p, 0) for rd in state["rounds"].values() for p in ("propose", "build"))
    health.add_row("relaunches", Text(str(relaunches), style="yellow" if relaunches else "green"))
    stops = (LEDGER_DIR / "stops.log")
    last_stop = stops.read_text(encoding="utf-8").strip().splitlines()[-1] if stops.exists() and stops.stat().st_size else "none yet"
    if last_stop[:4].isdigit() and "T" in last_stop[:20]:  # "2026-12-11T12:38:02 round 2 ..." -> "12:38 round 2 ..."
        stamp, _, rest = last_stop.partition(" ")
        last_stop = stamp.split("T")[1][:5] + " " + rest
    health.add_row("last stop", Text(last_stop[:60]))
    logs = sorted((LEDGER_DIR / "sessions").glob("*.log"), key=lambda p: p.stat().st_mtime) if (LEDGER_DIR / "sessions").exists() else []
    health.add_row("sessions", Text(str(len(logs))))
    costs = [read_yaml(u).get("cost_usd") for u in (LEDGER_DIR / "sessions").glob("*.usage.json")] if logs else []
    if any(isinstance(c, (int, float)) for c in costs):
        health.add_row("cost", Text(f"${sum(c for c in costs if isinstance(c, (int, float))):.2f}", style="bold"))
    health.add_row("splits", Text(" ".join(f"{k} {v}" for k, v in sizes.items() if k != "flaky")))

    logs = session_logs()
    now_line = latest_activity(logs) if rnd.get("status") in ("proposing", "building") else None
    middle = Table.grid(expand=True, padding=(0, 1))
    middle.add_column(ratio=3); middle.add_column(ratio=2)
    middle.add_row(panel(progress, title="progress", title_align="left", border_style="green"),
                   panel(health, title="run", title_align="left", border_style="grey50"))
    title = Text.assemble((NAME, "bold white"), ("  agent optimizer  ·  ", "grey50"), (ROOT.name, "italic cyan"))
    info = [title, round_line, now_line if now_line else Text("no agent session running", style="grey50"),
            Text(f"why {mode}: {rnd['mode_reason']}", style="italic grey62") if rnd.get("mode_reason") else Text(""),
            Text(""), stepper]
    head = Table.grid(expand=True, padding=(0, 2))
    head.add_column(width=max(map(len, LOGO))); head.add_column(ratio=1); head.add_column(justify="right")
    head.add_row(logo(), Group(*info), right)
    return Group(
        panel(head, border_style="cyan"),
        status_bar(cfg, state, rnd, r, max_rounds, cands, logs, width),
        middle,
        scoreboard(state, cands),
        pipeline(state, cands, r, current),
        journal(cands),
        heartbeat(logs, rnd),
    )


def latest_activity(logs: list):
    """Latest agent and harness script, from the newest session log (role names and script paths, not a layout)."""
    if not logs:
        return None
    tail = [l.strip() for l in logs[-1].read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
    role = next((r for l in reversed(tail) for r in ROLES if r in l), "optimizer")
    command = next((l[l.index(".optimizer/scripts/") + len(".optimizer/scripts/"):] for l in reversed(tail)
                    if ".optimizer/scripts/" in l), "")
    line = Text.assemble(("latest  ", "bold grey62"), ("agent ", "grey62"), (role, "bold magenta"),
                         ("   script ", "grey62") if command else "", (command[:80], "grey85"))
    line.no_wrap, line.overflow = True, "ellipsis"
    return line


_verify_cache = {"at": 0.0, "changed": []}


def protected_changes(cfg: dict) -> list:
    """Same check as `ledger.py verify`, at most every 30 s (hashing every refresh would be wasteful)."""
    if time.time() - _verify_cache["at"] > 30:
        saved = private_dir(cfg) / "protected.sha256.json"
        changed = guarded_changes(cfg, json.loads(saved.read_text(encoding="utf-8"))) if saved.exists() else []
        _verify_cache.update(at=time.time(), changed=changed)
    return _verify_cache["changed"]


def duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d}"


def step_time(rd: dict, *names: str):
    for s in rd.get("steps", []):
        if any(s["step"].startswith(n) for n in names):
            return datetime.fromisoformat(s["at"]).timestamp()
    return None


def work_time(rd: dict) -> float:
    """Agent time of one round: propose (select -> awaiting approval) + build (build -> done). Your review time is left out."""
    total = 0.0
    start, end = step_time(rd, "select"), step_time(rd, "awaiting_approval", "no_hypotheses")
    if start:
        total += (end or clock()) - start
    start, end = step_time(rd, "build"), step_time(rd, "done")
    if start:
        total += (end or clock()) - start
    return total


def eta(state: dict, r: int, max_rounds: int):
    """Estimated agent time left, from the rounds already done; None before the first round ends."""
    done = [rd for rd in state["rounds"].values() if rd.get("status") == "done" and step_time(rd, "select")]
    if not done:
        return None
    per_round = sum(work_time(rd) for rd in done) / len(done)
    current = state["rounds"].get(r, {})
    left_now = 0.0 if current.get("status") in (None, "done") else max(per_round - work_time(current), 0)
    rounds_after = max_rounds - r if current.get("status") not in (None, "done") else max_rounds - r + 1
    return left_now + per_round * max(rounds_after, 0), per_round


def loop_status() -> dict:
    """Is `terminator run` alive? It writes .optimizer/ledger/loop.json and refreshes it every 10 s while it runs."""
    f = LEDGER_DIR / "loop.json"
    status = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    if status.get("state") == "running":
        age = clock() - datetime.fromisoformat(status["updated_at"]).timestamp()
        status["alive"] = age < HEARTBEAT_S
        status["seen"] = age
    return status


def final_result(state: dict, cands: list) -> Text:
    best = state["best"]
    if best == "c000":
        return Text("no candidate beat the baseline", style="bold")
    won = [c for c in cands if c["status"] == "promoted" and c.get("round")]
    fixed = sum(len((c.get("eval", {}).get("train") or {}).get("flips_to_pass", [])) for c in won)
    gain = sum(((c.get("eval", {}).get("val") or {}).get("net_gain") or 0) for c in won)
    text = Text.assemble(("best ", "grey70"), (best, "bold green"),
                         (f" · {len(won)} change{'s' * (len(won) != 1)} kept · train fixed {fixed}/{state.get('split_sizes', {}).get('train', 0)}"
                          f" · val {gain:+d}", "bold"))
    final = state.get("final")
    if final:
        t = final["test_pass_rate"]
        text.append(f" · test {t['baseline']:.0%} → {t['candidate']:.0%}", style="bold green" if final.get("generalizes") else "bold red")
    return text


STATUS_STYLES = {  # (badge, border): the 7 statuses of the issue's table (criterion 52)
    "RUNNING": ("bold black on green", "green"), "YOUR TURN": ("bold black on yellow", "yellow"),
    "STALLED?": ("bold white on red", "red"), "STOPPED": ("bold white on red", "red"),
    "NEEDS A FIX": ("bold white on red", "red"), "FINISHED": ("bold black on cyan", "cyan"),
    "DONE": ("bold black on green", "green"),
}


def decide_status(cfg, state, rnd, r, max_rounds, cands, logs) -> tuple:
    """(status, headline, action, details): exactly one status, the one thing to do, and the rest for line 2."""
    loop = loop_status()
    alive = loop.get("alive", False)
    steps = rnd.get("steps", [])
    last_at = steps[-1]["at"] if steps else None
    changed = protected_changes(cfg)
    if changed:
        more = f" and {len(changed) - 1} more" if len(changed) > 1 else ""
        return ("NEEDS A FIX", f"protected file{'s' * (len(changed) > 1)} changed",
                "restore them, or terminator rehash if you changed them", Text(f"{changed[0]}{more}", style="bold red"))
    if rnd.get("status") == "awaiting_review":
        n = sum(1 for c in cands if c["round"] == r and c["status"] == "proposed")
        waiting = f"waiting {ago(last_at).replace(' ago', '')}" if last_at else ""  # drawn as (waiting 3m)
        action = "answer in the terminal running terminator run" if alive else "start terminator run to review them"
        return ("YOUR TURN", f"round {r}: choose among {n} proposal{'s' * (n != 1)}", action,
                Text(f"({waiting})" if waiting else "", style="grey62"))
    if state.get("final"):
        good = state["final"].get("generalizes")
        return ("DONE", "generalizes" if good else "does not generalize",
                "review the diff and merge" if good else "do not merge: record why in the lessons", final_result(state, cands))
    if loop.get("state") == "finished":
        nothing = state["best"] == "c000"
        return ("FINISHED", f"stopped: {loop.get('reason') or 'finished'}",
                "nothing to merge: read the lessons" if nothing else "next: terminator final", final_result(state, cands))
    if not alive:
        why = loop.get("reason") or "not started yet"
        seen = f", last seen {duration(loop['seen'])} ago" if "seen" in loop else ""
        return "STOPPED", f"the loop is not running ({why}{seen})", "terminator run (continues from the ledger)", Text("")
    seen = ([datetime.fromisoformat(last_at).timestamp()] if last_at else []) + [l.stat().st_mtime for l in logs[-1:]]
    idle = clock() - max(seen) if seen else 0
    if rnd.get("status") in ("proposing", "building") and idle > STALL_AFTER_S:
        return ("STALLED?", f"no agent activity for {int(idle // 60)} min", "terminator logs; Ctrl+C, then terminator run resumes",
                Text("the loop is alive: the agent session may be stuck", style="grey62"))
    estimate = eta(state, r, max_rounds)
    left = (f"≤ {duration(estimate[0])} left ({duration(estimate[1])}/round, may stop sooner)"
            if estimate else "time estimate after the first round")
    nxt = f"review of round {r}" if rnd.get("status") in ("proposing", None) else f"review of round {r + 1}"
    return "RUNNING", "nothing needed from you", f"next decision: {nxt}", Text(left, style="grey62")


def status_bar(cfg, state, rnd, r, max_rounds, cands, logs, width: int = WIDTH) -> Panel:
    """Line 1: the status and its action, never wrapped (criterion 61). Line 2: the details."""
    status, headline, action, details = decide_status(cfg, state, rnd, r, max_rounds, cands, logs)
    style, border = STATUS_STYLES[status]
    badge = Text(f"  {status}  ", style=style)
    act = Text.assemble(("  →  ", "grey70"), (action, "bold"))
    room = max(width - 4 - len(badge) - 2 - len(act), 8)  # 4: the panel's borders and padding
    head = Text(headline if len(headline) <= room else headline[: room - 1] + "…", style=f"bold {border}")
    line1 = Text.assemble(badge, "  ", head, act)
    line1.no_wrap, line1.overflow = True, "ellipsis"
    lines = [line1]
    if details.plain:
        details.no_wrap, details.overflow = True, "ellipsis"
        lines.append(Text(" " * (len(badge) + 2)) + details)
    return panel(Group(*lines), border_style=border)


def scoreboard(state, cands) -> Panel:
    """One line per round: what was tried, what was kept, and whether the run still improves."""
    costs = {}
    for u in (LEDGER_DIR / "sessions").glob("round*_*.usage.json") if (LEDGER_DIR / "sessions").exists() else []:
        cost = (read_yaml(u) or {}).get("cost_usd")
        if isinstance(cost, (int, float)):
            n = int(u.name.split("_")[0].removeprefix("round"))
            costs[n] = costs.get(n, 0) + cost
    train_total = state.get("split_sizes", {}).get("train", 0)
    table = Table(box=None, header_style="bold grey70", padding=(0, 2), expand=True)
    for h in ("round", "mode", "tried", "kept", "train fixed", "val gain", "rules", "cost"):
        table.add_column(h)
    fixed, series = 0, [0]
    for n in sorted(state["rounds"]):
        rd = state["rounds"][n]
        tried = [c for c in cands if c["round"] == n]
        won = next((c for c in cands if c["id"] == rd.get("promoted")), None)
        if won:
            fixed += len((won.get("eval", {}).get("train") or {}).get("flips_to_pass", []))
        done = rd.get("status") == "done"
        series.append(fixed) if done else None
        units = (won or {}).get("complexity_added", {}) or {}
        gain = ((won or {}).get("eval", {}).get("val") or {}).get("net_gain")
        table.add_row(str(n), rd.get("mode") or "normal", str(len(tried)),
                      Text(won["id"], style="bold green") if won else Text("…" if not done else "none", style="yellow" if not done else "grey50"),
                      bar(fixed, train_total, 10) + Text(f" {fixed}/{train_total}"),
                      Text(f"{gain:+d}" if gain is not None else ("…" if not done else "–"), style="green" if (gain or 0) > 0 else "grey62"),
                      Text(f"{units['units']:+d}" if "units" in units else "–", style="grey70"),
                      Text(f"${costs[n]:.2f}" if n in costs else "–", style="grey70"))
    done_rounds = [state["rounds"][n] for n in sorted(state["rounds"]) if state["rounds"][n].get("status") == "done"]
    if not done_rounds:
        verdict, style = "first round in progress", "grey62"
    elif done_rounds[-1].get("promoted"):
        verdict, style = "still improving", "green"
    else:
        flat = 0
        for rd in reversed(done_rounds):
            if rd.get("promoted"):
                break
            flat += 1
        verdict, style = f"flat for {flat} round{'s' * (flat != 1)}", "yellow"
    spark = "".join(" ▁▂▃▄▅▆▇█"[min(8, round(8 * v / max(train_total, 1)))] for v in series)
    trend = Text.assemble(("trend  ", "grey62"), (f"train fixed {' → '.join(map(str, series[-6:]))}  ", "green"),
                          (spark[-6:], "green"), ("  ·  ", "grey50"), (verdict, style),  # one line at 110 columns
                          (f"  ·  stops after {load_config()['loop']['stop_after_rounds_without_promotion']} rounds without promotion", "grey50"))
    last = done_rounds[-1] if done_rounds else None
    if last and not last.get("promoted"):
        n_last = max(n for n in state["rounds"] if state["rounds"][n] is last)
        deltas = [((c.get("eval") or {}).get("trajectory") or {}).get("total", {}).get("delta") for c in cands if c["round"] == n_last]
        best_delta = max((d for d in deltas if isinstance(d, (int, float))), default=None)
        if best_delta is not None and best_delta > 0.05:
            trend.append(f"   ·   phases still improving ({best_delta:+.2f}) without a promotion", style="cyan")
    lines = [table, Text(""), trend]
    phases = phase_progress(state["best"])
    if phases:
        lines.append(phases)
    return panel(Group(*lines), title="scoreboard", title_align="left", border_style="green")


def phase_progress(best: str):
    """Goal-tree phases: the best candidate vs the baseline, on the failed train cases scored for both."""
    tree_file = OPT / "goal_tree.json"
    if best == "c000" or not tree_file.exists():
        return None
    try:
        tree = json.loads(tree_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    rows = {cid: {r["id"]: r for r in read_jsonl(RESULTS_DIR / cid / "trajectory.jsonl")} for cid in (best, "c000")}
    shared = sorted(set(rows[best]) & set(rows["c000"]))
    if not shared:
        return None
    line = Text("phases ", style="grey62")
    for ph in tree.get("phases", []):
        a = sum(rows[best][c]["phases"][ph["id"]]["score"] for c in shared) / len(shared)
        b = sum(rows["c000"][c]["phases"][ph["id"]]["score"] for c in shared) / len(shared)
        line.append(f" {ph['id']} ", style="bold")
        line.append(f"{a:.2f} ")
        line.append(("▲" if a - b > 0.02 else "▼" if a - b < -0.02 else "=") + f"{a - b:+.2f}",
                    style="green" if a - b > 0.02 else ("red" if a - b < -0.02 else "grey62"))
        line.append("  ")
    line.append(f"({best} vs baseline, {len(shared)} failed train case{'s' * (len(shared) != 1)})", style="grey50")
    return line


def pipeline(state, cands, r, current) -> Panel:
    """Where each candidate of the current round is, plus the promoted ones of earlier rounds."""
    shown = [c for c in cands if c["round"] == r] or [c for c in cands if c["round"] == max((x["round"] for x in cands), default=r)]
    shown += [c for c in cands if c["status"] == "promoted" and c["round"] and c not in shown]
    table = Table(box=BOX_HEAD, expand=True, header_style="bold grey70", pad_edge=False)
    table.add_column("candidate", ratio=1, no_wrap=True, overflow="ellipsis")
    for h in ("proposed", "approved", "built", "train", "phases", "val", "guard", "result"):
        table.add_column(h, justify="center", no_wrap=True)
    ok, no, wip, dot = Text("✓", style="green"), Text("✗", style="red"), Text("◉", style="bold yellow"), Text("·", style="grey35")
    for c in shown:
        ev, status = c.get("eval", {}), c["status"]
        tr, va, gd = ev.get("train") or {}, ev.get("val") or {}, ev.get("guard") or {}
        approved = no if status == "rejected" else (ok if status != "proposed" else (wip if c["round"] == r else dot))
        built = (no if status == "build_rejected" else ok if c.get("commit") else
                 wip if status == "approved" and current == "build" else dot)
        targets = len(c.get("target_case_ids", []))
        train = Text(f"{len(tr.get('flips_to_pass', []))}/{targets}", style="green" if tr.get("eligible") else "red") if tr else dot
        if va:
            need = f"/{va['required']}" if va.get("required") is not None else ""
            val = Text(f"{va.get('net_gain', 0):+d}{need}", style="green" if va.get("eligible") else "red")
        elif status == "built" and current in ("eval_val", "guard") and tr.get("eligible"):
            val = wip
        else:
            val = dot
        traj = (ev.get("trajectory") or {}).get("total")
        phases = Text(f"{traj['delta']:+.2f}", style="green" if traj["delta"] > 0.02 else ("red" if traj["delta"] < -0.02 else "grey62")) if traj else dot
        guard = (Text("0 regr." if gd.get("eligible") else f"{len(gd.get('confirmed_regressions', []))} regr.",
                      style="green" if gd.get("eligible") else "red") if gd else dot)
        result = {"promoted": Text("PROMOTED", style="bold green"), "rejected": Text("you rejected", style="grey62"),
                  "discarded": Text("refused", style="red"), "build_rejected": Text("build refused", style="red"),
                  "proposed": Text("awaiting you", style="bold yellow"), "approved": Text("building", style="yellow"),
                  "built": Text("evaluating", style="yellow")}.get(status, Text(status))
        name = f"{c['id']} {c.get('title', '')}" + (f"  (r{c['round']})" if c["round"] != r else "")
        table.add_row(Text(name, style="bold" if c["round"] == r else "grey74"), ok, approved, built, train, phases, val, guard, result)
    return panel(table, title=f"candidates · round {r}", title_align="left", border_style="blue")


def journal(cands, limit: int = 6) -> Panel:
    """Every decision, newest first: what, on which candidate, by whom, and why."""
    rows = []
    for c in cands:
        if not c.get("round"):
            continue
        va = (c.get("eval") or {}).get("val") or {}
        at = c.get("updated_at") or c.get("created_at") or ""
        when = f"r{c['round']} {at[11:16]}"
        status = c["status"]
        if status == "promoted":
            why = f"{va.get('net_gain', 0):+d} on val, 0 regressions" if c.get("kind") != "consolidate" else "same results, fewer rules"
            rows.append((at, when, ("promoted", "bold green"), c["id"], "val + guard", why))
        elif status == "rejected":
            rows.append((at, when, ("rejected", "grey62"), c["id"], "you", f"\"{c.get('human_note') or ''}\""))
        elif status in ("discarded", "build_rejected"):
            reason = c.get("decision_reason") or ""
            if va and not va.get("eligible") and va.get("required") is not None:
                reason = f"{va.get('net_gain', 0):+d} on val, needs +{va['required']}" + \
                         (f" ({va.get('complexity_units')} rule units raised the bar)" if (va.get("complexity_units") or 0) > 0 else "")
            by = "val gate" if va and not va.get("eligible") else ("checks" if status == "build_rejected" or "reject" in reason.lower() else "optimizer")
            rows.append((at, when, ("refused", "red"), c["id"], by, reason))
        if c.get("approved_by") or status in ("approved", "built", "promoted") or (status == "discarded" and c.get("commit")):
            created = c.get("created_at") or ""
            rows.append((created, f"r{c['round']} {created[11:16]}", ("approved", "green"), c["id"],
                         "auto" if c.get("approved_by") == "auto" else "you", c.get("human_note") or ""))
    rows.sort(key=lambda row: row[0], reverse=True)
    table = Table(box=BOX_HEAD, expand=True, header_style="bold grey70", pad_edge=False)
    for h, kw in (("when", {}), ("decision", {}), ("on", {}), ("by", {}), ("why", {"ratio": 1, "no_wrap": True, "overflow": "ellipsis"})):
        table.add_column(h, **kw)
    for _, when, (decision, style), cid, by, why in rows[:limit]:
        table.add_row(Text(when, style="grey62"), Text(decision, style=style), cid, by, Text(why, style="grey70"))
    if not rows:
        table.add_row("", Text("no decision yet", style="grey50"), "", "", "")
    return panel(table, title="decision journal (newest first)", title_align="left", border_style="cyan")


def heartbeat(logs, rnd) -> Text:
    """Is the agent alive? Last action time of the session, flagged after STALL_AFTER_S."""
    if not logs or rnd.get("status") not in ("proposing", "building"):
        return Text("○ no agent session running · terminator logs shows the last one", style="grey50")
    idle = max(clock() - logs[-1].stat().st_mtime, 0)
    activity = latest_activity(logs)
    alive = idle < STALL_AFTER_S
    line = Text.assemble(("● alive" if alive else "● quiet", "green" if alive else "red"),
                         (f"  last action {int(idle)} s ago  ·  " if idle < 120 else f"  last action {int(idle // 60)} min ago  ·  ", "grey70"))
    line.append_text(activity or Text(""))
    line.append("   ·   raw log: terminator logs", style="grey50")
    line.no_wrap, line.overflow = True, "ellipsis"
    return line


def show(console: Console, width: int) -> None:
    if not ascii_only:
        console.print(render(width))
        return
    with console.capture() as cap:
        console.print(render(width))
    sys.stdout.write(cap.get().translate(ASCII))
    sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--once", action="store_true", help="print once and exit")
    parser.add_argument("--logo", choices=sorted(LOGOS), default="skull", help="header logo (default: skull)")
    parser.add_argument("--width", type=int, help="draw for this many columns (default: the terminal's, or 110)")
    parser.add_argument("--ascii", action="store_true", help="ASCII marks and boxes (automatic when the console needs it)")
    parser.add_argument("--at", help=argparse.SUPPRESS)  # a fixed clock (ISO time), for snapshots and tests
    args = parser.parse_args()
    LOGO = LOGOS[args.logo]
    if args.at:
        _fixed_now = datetime.fromisoformat(args.at).timestamp()
    if args.ascii or wants_ascii():
        use_ascii()
    # legacy_windows=False: Windows 10+ consoles take ANSI, and a redirected one would otherwise draw square boxes
    console = Console(width=args.width, legacy_windows=False) if args.width else Console(legacy_windows=False)
    if not args.width and not sys.stdout.isatty():
        console = Console(width=WIDTH, legacy_windows=False)
    width = console.width
    if args.once:
        show(console, width)
        sys.exit(0)
    if ascii_only:  # no alternate screen without the box characters: clear and redraw
        try:
            while True:
                console.clear()
                show(console, console.width)
                time.sleep(2)
        except KeyboardInterrupt:
            pass
        sys.exit(0)
    with Live(render(width), console=console, screen=True, refresh_per_second=2) as live:
        try:
            while True:
                time.sleep(2)
                live.update(render(console.width))
        except KeyboardInterrupt:
            pass
