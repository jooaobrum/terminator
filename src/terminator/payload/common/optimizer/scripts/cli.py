"""terminator - one command for the whole harness (Claude Code or GitHub Copilot CLI edition).

    terminator                 home screen: where you are, what is missing, the next command to run
    terminator doctor          check everything the harness needs, with the fix for each problem
    terminator setup           open the agent CLI on the setup procedure (wires your eval, dataset and judges)
    terminator architecture    open the agent CLI on the architecture procedure (writes .optimizer/architecture.md)
    terminator smoke           check your agent CLI (about 6 short sessions)
    terminator pilot           2-3 cases, one round, in a throwaway clone   [--ids q1,q2,q3] [--force] [--auto]
    terminator baseline        2 runs per case, labels, splits, frozen test set
    terminator run             the optimization loop                         [--auto]
    terminator watch           live view (second terminal)                   [--logo skull|visor|heavy|flex]
    terminator status          candidates, decisions, mode of the next round
    terminator logs            the newest session log                         [-n 40]
    terminator final           final test + full guard check (you, at a terminal) [--candidate cXXX]

Started by a launcher at the repository root: terminator.ps1 / terminator.cmd (Windows) or terminator (bash).
Everything else runs in Python, so no bash is needed on Windows.
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from common import LEDGER_DIR, OPT, ROOT, STATE_FILE, load_config, private_dir, read_yaml, test_set_changed

try:
    from rich.console import Console, Group
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
except ImportError:
    sys.exit("terminator needs rich: pip install rich (or uv add rich)")

from watch import LOGOS, NAME, AsciiStream, logo, use_ascii, wants_ascii  # noqa: E402  (same logo as the live view)
import agent_loop  # noqa: E402
from runtimes import AGENTS_DIR, CLI, HOOK_PATH, LABEL, RT, SPEC, hook_installed, signed_in  # noqa: E402

if wants_ascii():  # criterion 62: the same ASCII marks as terminator's own screens
    use_ascii()
    console = Console(file=AsciiStream(sys.stdout), legacy_windows=False)
else:
    console = Console(legacy_windows=False)  # Windows 10+ consoles take ANSI: no square-box fallback
PY = os.environ.get("PYTHON", sys.executable)
OK, WARN, FAIL = "ok", "warn", "fail"
MARK = {OK: Text("✓", style="bold green"), WARN: Text("!", style="bold yellow"), FAIL: Text("✗", style="bold red")}


def sh(args: list, **kw) -> int:
    """Run a command in the repository with the terminal attached; return its exit code."""
    return subprocess.run(args, cwd=ROOT, **kw).returncode


def quiet(args: list) -> tuple:
    try:
        p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def checks() -> list:
    """(status, item, detail, fix) for everything the harness needs, in the order you would fix them."""
    out = []
    add = lambda status, item, detail="", fix="": out.append((status, item, detail, fix))  # noqa: E731

    # Python packages
    missing = [m for m in ("yaml", "mlflow", "rich", "questionary") if not importlib.util.find_spec(m)]
    add(FAIL if missing else OK, "Python packages", f"{PY}" + (f" · missing {', '.join(missing)}" if missing else ""),
        "pip install pyyaml mlflow rich questionary   (or: uv add pyyaml mlflow rich questionary)")

    # Git
    code, top = quiet(["git", "rev-parse", "--show-toplevel"])
    add(OK if code == 0 else FAIL, "git repository", top if code == 0 else "not a git repository", "git init && git add -A && git commit -m init")
    code, dirty = quiet(["git", "status", "--porcelain", "--untracked-files=no"])
    if code == 0:
        add(WARN if dirty else OK, "working tree committed", (f"{len(dirty.splitlines())} changed file" + ("s" if len(dirty.splitlines()) != 1 else "")) if dirty else "clean",
            "git add -A && git commit -m 'harness'   (the baseline is the current commit)")

    # Agent CLI
    found = shutil.which(CLI)
    if not found:
        add(FAIL, LABEL, f"{CLI} not found on PATH", f"install {LABEL}, then run `{CLI}` once to sign in")
    else:
        _, version = quiet([found, "--version"])
        add(OK, LABEL, version.splitlines()[0] if version else found)
        logged = signed_in()
        if logged is True:
            add(OK, "signed in")
        elif logged is False:
            add(FAIL, "signed in", "not signed in", SPEC["sign_in_fix"])
        else:
            add(WARN, "signed in", "could not tell without starting a session", "terminator smoke")
    from session_env import is_secret  # noqa: E402 - doctor only
    try:
        passed = set((load_config().get("runtime") or {}).get("pass_env") or [])
    except Exception:  # config.yaml has its own row below
        passed = set()
    own = {}
    RT.keep_auth(dict(os.environ), own)  # the CLI's own sign-in stays in the session
    held = sorted(n for n in os.environ if is_secret(n) and n not in passed and n not in own)
    add(OK, "secrets kept from agent sessions", (f"{len(held)} ({', '.join(held[:4])}{', ...' if len(held) > 4 else ''})"
        " - your eval still gets them") if held else "none in this shell")

    # Harness files of this edition
    agent_dir = AGENTS_DIR
    agents = sorted(p.stem for p in agent_dir.glob("*.md"))
    need = {"optimizer", "rationalizer", "analyzer", "builder", "researcher", "trace-summarizer", "goal-tree", "trajectory-scorer"}
    add(OK if need <= set(agents) else FAIL, f"agents in {agent_dir.relative_to(ROOT).as_posix()}",
        f"{len(need & set(agents))} of {len(need)}" + (f" · missing {', '.join(sorted(need - set(agents)))}" if need - set(agents) else ""),
        "terminator upgrade   (puts back the agents terminator init wrote)")
    placeholders = agent_loop.model_placeholders()
    add(FAIL if placeholders else OK, "models set in the agent files", ", ".join(placeholders) or "",
        f"replace STRONG_MODEL_ID / CHEAP_MODEL_ID in {agent_dir.relative_to(ROOT).as_posix()} ({SPEC['model_hint']})")
    hook = HOOK_PATH
    add(OK if hook_installed() else WARN, f"stop hook ({hook.relative_to(ROOT).as_posix()})", "" if hook_installed() else "missing or changed",
        "terminator upgrade   (puts the stop hook back)")

    # Config and private folder
    try:
        cfg = load_config()
        secret = private_dir(cfg)
        inside = ROOT.resolve() in secret.resolve().parents or secret.resolve() == ROOT.resolve()
        add(FAIL if inside else OK, "private folder outside the repo", str(secret), "set TERMINATOR_HOME to an absolute folder outside the repo")
    except Exception as exc:  # noqa: BLE001
        add(FAIL, ".optimizer/config.yaml", str(exc)[:120], "copy the package again, or fix the YAML")
        return out

    # Adapter and cases
    sys.path.insert(0, str(OPT))
    cases_file = ((cfg.get("data") or {}).get("cases_file") or ".optimizer/data/cases.jsonl")  # the configured one
    try:
        import adapter
        cases = adapter.load_cases(cfg)
        bad = [c.get("id", "?") for c in cases if not all(k in c for k in ("id", "question", "expected_facts", "origin"))]
        add(FAIL if (not cases or bad) else OK, "cases (adapter.load_cases)",
            f"{len(cases)} cases" + (f" · missing fields in {bad[:3]}" if bad else ""),
            f"write {cases_file} (see .optimizer/data/cases.example.jsonl), or run: terminator setup")
    except FileNotFoundError as exc:
        add(FAIL, "cases (adapter.load_cases)", f"file not found: {Path(exc.filename or '').name}", f"terminator setup   (or write {cases_file})")
    except Exception as exc:  # noqa: BLE001
        add(FAIL, "cases (adapter.load_cases)", f"{type(exc).__name__}: {str(exc)[:100]}", "terminator setup")
    source = (OPT / "adapter.py").read_text(encoding="utf-8")
    template = "NotImplementedError" in source or "my_agent.cli" in source
    add(FAIL if template else OK, "adapter wired (your agent + judges)", "still the template" if template else "",
        "terminator setup   (the agent wires your eval, dataset and judges, then checks parity)")

    # Context the optimizer reads
    arch = OPT / "architecture.md"
    add(OK if arch.exists() and arch.stat().st_size > 500 else WARN, "architecture document",
        "missing" if not arch.exists() else ("" if arch.stat().st_size > 500 else "almost empty"),
        "terminator architecture")
    hints = (OPT / "hints.md").read_text(encoding="utf-8") if (OPT / "hints.md").exists() else ""
    filled = any(l.strip().startswith("- D") or l.strip().startswith("- H") for l in hints.splitlines() if "example" not in l.lower())
    add(OK if filled else WARN, "hints.md (context, domain hints, ideas)", "" if filled else "only the template",
        "edit .optimizer/hints.md: what the agent is for, domain hints D1.., ideas H1..")

    # Run state
    state = read_yaml(STATE_FILE)
    if state:
        sizes = state.get("split_sizes", {})
        add(OK, "baseline", " ".join(f"{k} {v}" for k, v in sizes.items()))
        code, msg = quiet([PY, str(OPT / "scripts" / "ledger.py"), "verify"])
        add(OK if code == 0 else FAIL, "protected files unchanged", "" if code == 0 else msg.splitlines()[-1][:120],
            "if you changed them yourself: terminator rehash")
    else:
        add(WARN, "baseline", "not run yet", "terminator pilot, then terminator baseline")
    return out


def next_step(results: list) -> str:
    fails = [r for r in results if r[0] == FAIL]
    if fails:
        return fails[0][3].split("   ")[0]
    state = read_yaml(STATE_FILE)
    if not state:
        return "terminator pilot   (then: terminator baseline)"
    if state.get("final"):
        return "done: review the merge (README section 11)"
    _, nxt = quiet([PY, str(OPT / "scripts" / "ledger.py"), "next"])
    if " stop" in f" {nxt.splitlines()[0] if nxt else ''}":
        return f"terminator final   (best: {state['best']})"
    return "terminator run   (and terminator watch in a second terminal)"


def banner(subtitle: str = "") -> Panel:
    state = read_yaml(STATE_FILE) or {}
    info = Table.grid(padding=(0, 1))
    info.add_column(style="grey62"); info.add_column()
    info.add_row("", Text(NAME, style="bold white") + Text(f"  agent optimizer · {LABEL}", style="grey62"))
    info.add_row("", Text("improves your agent one round at a time: diagnose, propose, build, prove", style="italic grey70"))
    info.add_row("repo", Text(str(ROOT), style="cyan", no_wrap=True, overflow="ellipsis"))
    if state:
        info.add_row("run", Text(f"round {state.get('current_round')} · best {state.get('best')} · threshold +{state.get('promotion_threshold')}"))
    else:
        info.add_row("run", Text("no baseline yet"))
    if subtitle:
        info.add_row("", Text(subtitle, style="bold yellow"))
    grid = Table.grid(padding=(0, 3))
    grid.add_column(); grid.add_column()
    grid.add_row(logo(), info)
    return Panel(grid, border_style="cyan")


def show_checks(results: list) -> None:
    lines = []
    for status, item, detail, fix in results:
        line = Text.assemble(MARK[status], " ", (f"{item:<40}", "bold"), (detail, "grey70"))
        line.no_wrap, line.overflow = True, "ellipsis"
        lines.append(line)
        if status != OK:
            lines.append(Text(f"   → {fix}", style="yellow" if status == WARN else "bold yellow"))
    console.print(Panel(Group(*lines), title="checks", title_align="left", border_style="grey50"))


def cmd_home(_args) -> int:
    console.print(banner())
    results = checks()
    show_checks(results)
    console.print(Panel(Text(next_step(results), style="bold green"), title="next", title_align="left", border_style="green"))
    console.print(Text("All commands: terminator --help", style="grey50"))
    return 0


def cmd_doctor(args) -> int:
    if getattr(args, "json", False):  # for `terminator setup`: the rows, no screen
        results = checks()
        print(json.dumps([{"status": st, "item": it, "detail": de, "fix": fx} for st, it, de, fx in results]))
        return 1 if any(r[0] == FAIL for r in results) else 0
    console.print(banner("doctor"))
    results = checks()
    show_checks(results)
    console.print(Panel(Text(next_step(results), style="bold green"), title="next", title_align="left", border_style="green"))
    return 1 if any(r[0] == FAIL for r in results) else 0


def open_agent(prompt: str) -> int:
    exe = shutil.which(CLI)  # the full path: on Windows the CLI is often `claude.cmd`, which a bare name misses
    if not exe:
        console.print(f"[red]{CLI} not found.[/] Install {LABEL} and run `{CLI}` once to sign in.")
        return 1
    console.print(Text(f"Opening {LABEL} with:\n  {prompt}\n", style="grey70"))
    # Started from inside a Claude Code session (terminator agent): the CLI refuses a session that looks nested.
    from session_env import NESTED  # noqa: E402
    env = {k: v for k, v in os.environ.items() if k not in NESTED}
    return sh(RT.interactive_command(exe, prompt), env=env)


def cmd_setup(args) -> int:
    console.print(banner(f"setup: {LABEL} wires your eval, dataset and judges into the adapter"))
    where = f"Our eval is in {args.eval or '<find it>'}, the dataset is {args.dataset or '<find it>'}."
    return open_agent("Follow .optimizer/procedures/setup-adapt-existing-eval.md for this repository. " + where +
                       " Stop after step 1 and show me the discovery and the field mapping before writing code.")


def cmd_architecture(args) -> int:
    console.print(banner(f"architecture: {LABEL} writes .optimizer/architecture.md"))
    return open_agent("Follow .optimizer/procedures/setup-architecture.md." + (f" The docs are in {args.docs}." if args.docs else ""))


def cmd_smoke(args) -> int:
    real = getattr(args, "real", False)
    console.print(banner(f"smoke test of your {LABEL} (about {8 if real else 6} short sessions)"))
    results = agent_loop.smoke(real=real)
    show_checks(results)
    return 1 if any(r[0] == FAIL for r in results) else 0


def cmd_pilot(args) -> int:
    console.print(banner("pilot: 2-3 cases, one round, in a throwaway clone"))
    setup = [PY, str(OPT / "scripts" / "pilot.py"), "setup", *(["--ids", args.ids] if args.ids else []), *(["--force"] if args.force else [])]
    p = subprocess.run(setup, cwd=ROOT, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    lines = p.stdout.strip().splitlines()
    if p.returncode != 0 or len(lines) < 2:
        console.print("[red]Pilot setup failed[/] (see above).")
        return 1
    dest, dest_private = Path(lines[-2]), Path(lines[-1])
    env = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(dest_private)}  # the clone's own private folder, never ours

    def in_clone(script: str, *extra: str) -> int:
        # stderr joins stdout: a failing step's reason (sys.exit text) stays next to its heading
        return subprocess.run([PY, str(dest / ".optimizer" / "scripts" / script), *extra], cwd=dest, env=env,
                              stderr=subprocess.STDOUT).returncode

    console.print(Text("\n=== 1/3 baseline (2 runs per case) ===", style="bold cyan"))
    if in_clone("baseline.py") != 0:
        console.print("[red]Baseline failed:[/] fix the adapter, then rerun: terminator pilot --force")
        return 1
    train = (read_yaml(dest / ".optimizer" / "ledger" / "state.yaml") or {}).get("split_sizes", {}).get("train", 0)
    code = 0
    if not train:
        console.print("No pilot case failed in both baseline runs, so there is nothing to improve. "
                      "Rerun with cases that fail today: terminator pilot --force --ids <fail1>,<fail2>,<pass1>")
    else:
        console.print(Text(f"\n=== 2/3 one round with {LABEL} (you review the proposals) ===", style="bold cyan"))
        code = in_clone("cli.py", "run", *(["--auto"] if args.auto else []))
        if code == 130:
            return code
        if code != 0:
            console.print("The round stopped with an error: the checks below show where.")
    console.print(Text("\n=== 3/3 checks ===", style="bold cyan"))
    checked = in_clone("pilot.py", "check")
    console.print(f"\nReport: {dest / '.optimizer' / 'pilot_report.md'}\nThe clone is in your private folder; "
                  "terminator pilot --force replaces it.")
    return checked if checked else code


def cmd_baseline(args) -> int:  # screen 06 has no banner: the output starts at `Baseline:`
    if test_set_changed(load_config()) and not args.force:  # criterion 33
        console.print("[red]test set changed[/]: it no longer matches the hash recorded at baseline. "
                      "Restore it; only terminator baseline --force records a new one.")
        return 4
    _, dirty = quiet(["git", "status", "--porcelain", "--untracked-files=no"])
    if dirty and not args.force:
        console.print("[yellow]Commit first:[/] the baseline is the current commit.  git add -A && git commit -m 'harness'"
                      "  (or terminator baseline --force)")
        return 1
    return sh([PY, str(OPT / "scripts" / "baseline.py"), *(["--force"] if args.force else [])])


def cmd_run(args) -> int:
    if not read_yaml(STATE_FILE):
        console.print("[yellow]No baseline yet.[/] Run: terminator baseline")
        return 1
    if test_set_changed(load_config()):  # criterion 33
        console.print("[red]test set changed[/]: it no longer matches the hash recorded at baseline. "
                      "Restore it; only terminator baseline --force records a new one.")
        return 4
    console.print(banner("optimization loop · terminator watch in a second terminal shows it live"))
    return agent_loop.run_loop(auto=args.auto, unattended=args.yes)


def cmd_watch(args) -> int:
    extra = [*(["--once"] if args.once else []), *(["--ascii"] if args.ascii else []),
             *(["--width", str(args.width)] if args.width else []), *(["--at", args.at] if args.at else [])]
    return sh([PY, str(OPT / "scripts" / "watch.py"), "--logo", args.logo, *extra])


def cmd_status(args) -> int:
    if args.json:  # door 4: exactly one JSON object, nothing else on stdout
        import watch
        if args.at:  # a fixed clock, for tests
            watch._fixed_now = datetime.fromisoformat(args.at).timestamp()
        text = json.dumps(watch.status_object(), indent=2, ensure_ascii=False)
        if sys.stdout.isatty():  # screen 14: green in a terminal; piped, the bytes are plain JSON
            console.print(Text(text, style="green"), soft_wrap=True, highlight=False)
        else:
            print(text)
        return 0
    console.print(banner("status"))
    if not read_yaml(STATE_FILE):
        console.print("No run yet: terminator baseline")
        return 0
    ledger = str(OPT / "scripts" / "ledger.py")
    sh([PY, ledger, "status"])
    state = read_yaml(STATE_FILE)
    return sh([PY, ledger, "mode", str(state["current_round"])])


def cmd_logs(args) -> int:
    logs = sorted((LEDGER_DIR / "sessions").glob("*.log"), key=lambda p: p.stat().st_mtime) if (LEDGER_DIR / "sessions").exists() else []
    if not logs:
        console.print("No session log yet.")
        return 0
    lines = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()
    console.print(Panel("\n".join(lines[-args.n:]), title=logs[-1].name, title_align="left", border_style="magenta"))
    return 0


def cmd_final(args) -> int:
    state = read_yaml(STATE_FILE)
    if not state:
        console.print("No run yet.")
        print_next("terminator baseline")
        return 1
    cid = args.candidate or state["best"]
    if cid == "c000":
        console.print("No candidate beat the baseline: nothing to check. Read .optimizer/lessons/.")
        print_next("nothing needed")
        return 0
    return sh([PY, str(OPT / "scripts" / "final_eval.py"), "--candidate", cid])


def cmd_rehash(_args) -> int:
    """Accept your own edits to protected files (config.yaml included) as the new reference: asks first."""
    return sh([PY, str(OPT / "scripts" / "ledger.py"), "rehash"])


def run_next(code: int) -> str:
    if code == 4:
        return "restore the protected file or the test set (or terminator rehash if you changed it), then terminator run"
    if code != 0:
        return "terminator run (continues from the ledger)"
    loop = LEDGER_DIR / "loop.json"
    status = json.loads(loop.read_text(encoding="utf-8")) if loop.exists() else {}
    state = read_yaml(STATE_FILE) or {}
    if status.get("state") == "finished":
        return "terminator final" if state.get("best", "c000") != "c000" else "nothing needed: read .optimizer/lessons/"
    if (state.get("rounds", {}).get(state.get("current_round"), {}) or {}).get("status") == "awaiting_review":
        return "terminator run in a terminal, to review the proposals"
    return "terminator run (review the proposals)"


NEXT = {  # criterion 65: every command ends with one next step (doctor, final and the home screen print their own)
    "setup": lambda code: "terminator architecture" if code == 0 else "terminator setup (it picks up where it stopped)",
    "architecture": lambda code: "terminator doctor" if code == 0 else "terminator architecture",
    "smoke": lambda code: "terminator pilot" if code == 0 else "fix the lines marked ✗ above, then terminator smoke",
    "pilot": lambda code: "terminator baseline" if code == 0 else "fix the FAIL lines of the report, then terminator pilot --force",
    "baseline": lambda code: ("terminator run   and in another terminal:  terminator watch" if code == 0 else
                              "restore the test set from your backup (or terminator baseline --force)" if code == 4 else
                              "fix the error above, then terminator baseline"),
    "run": run_next,
    "status": lambda code: "terminator watch",
    "logs": lambda code: "terminator watch",
}


def print_next(step: str) -> None:
    """`next:` grey and the command bold; a second command after `and in another terminal:` the same way."""
    first, _, second = step.partition("   and in another terminal:  ")
    parts = [("next: ", "grey70"), (first, "bold")]
    if second:
        parts += [("   and in another terminal:  ", "grey70"), (second, "bold")]
    console.print(Text.assemble(*parts))


def main() -> int:
    parser = argparse.ArgumentParser(prog="terminator", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd")
    p = sub.add_parser("doctor", help="check everything, with fixes"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("setup", help="the agent CLI wires your eval, dataset and judges")
    p.add_argument("--eval", help="where your eval code is"); p.add_argument("--dataset", help="where your dataset is")
    p = sub.add_parser("architecture", help="the agent CLI writes the architecture document"); p.add_argument("--docs")
    p = sub.add_parser("smoke", help="check your agent CLI"); p.add_argument("--real", action="store_true")
    p = sub.add_parser("pilot", help="2-3 cases, one round, throwaway clone")
    p.add_argument("--ids"); p.add_argument("--force", action="store_true"); p.add_argument("--auto", action="store_true")
    p = sub.add_parser("baseline", help="labels, splits, frozen test set"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("run", help="the optimization loop"); p.add_argument("--auto", action="store_true")
    p.add_argument("--yes", action="store_true", help="no prompts: stop at a review, leaving it for a person")
    p = sub.add_parser("watch", help="live view"); p.add_argument("--logo", choices=sorted(LOGOS), default="skull")
    p.add_argument("--once", action="store_true"); p.add_argument("--ascii", action="store_true"); p.add_argument("--width", type=int)
    p.add_argument("--at", help=argparse.SUPPRESS)
    p = sub.add_parser("status", help="candidates and decisions"); p.add_argument("--json", action="store_true")
    p.add_argument("--at", help=argparse.SUPPRESS)
    p = sub.add_parser("logs", help="newest session log"); p.add_argument("-n", type=int, default=40)
    p = sub.add_parser("final", help="final test + guard check"); p.add_argument("--candidate")
    sub.add_parser("rehash", help="accept your own edits to protected files")
    args = parser.parse_args()
    commands = {None: cmd_home, "doctor": cmd_doctor, "setup": cmd_setup, "architecture": cmd_architecture,
                "smoke": cmd_smoke, "pilot": cmd_pilot, "baseline": cmd_baseline, "run": cmd_run, "watch": cmd_watch,
                "status": cmd_status, "logs": cmd_logs, "final": cmd_final,
                "rehash": cmd_rehash}
    try:
        code = commands[args.cmd](args)
    except KeyboardInterrupt:
        code = 130
    if args.cmd in NEXT and not getattr(args, "json", False):
        print_next(NEXT[args.cmd](code))
    return code


if __name__ == "__main__":
    sys.exit(main())
