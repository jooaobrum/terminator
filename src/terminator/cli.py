"""`terminator` - the one command. Parses flags, asks by selection, and hands on to terminator.core."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Optional

from terminator import __version__, ui
from terminator.adapters import ADAPTERS, get
from terminator.adapters.base import run_quiet
from terminator.core import install
from terminator.core import lock as lockmod
from terminator.core import runlock, update, upgrade
from terminator.core.errors import OK, PREREQUISITE, RUN_LOCK, UPDATE, USAGE, TerminatorError
from terminator.core.project import (INSTALL_FIX, check_python, config_value, detect_cases, detect_run_command,
                                     private_data_in_repo, run_script, script_output)
from terminator.core.repo import find_root, home, read_repo_id, require_private, require_root


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


STYLE = [("qmark", "fg:ansigreen bold"), ("question", "bold"), ("answer", "fg:#ff8700"),  # screen 02's colours
         ("pointer", "fg:ansicyan bold"), ("highlighted", "fg:ansicyan bold"), ("instruction", "fg:#888888"),
         ("detail", "fg:#888888"), ("text", "")]


def _style():
    import questionary

    return questionary.Style(STYLE)


def _choices(items: list[tuple[str, str, str]]):
    """(label, detail, value) rows: the pointed row's label cyan bold, every detail grey, the answer the label."""
    import questionary

    class Row(questionary.Choice):
        control = None

        def __init__(self, label: str, detail: str, value: str):
            super().__init__(label, value=value)
            self.label, self.detail = label, detail

        @property
        def title(self):
            ic = self.control
            if ic is not None and ic.is_answered:
                return [("", self.label)]
            pointed = ic is not None and ic.get_pointed_at() is self
            return [("class:highlighted" if pointed else "class:text", self.label),
                    ("class:detail", f"  {self.detail}" if self.detail else "")]

        @title.setter
        def title(self, _value):  # questionary.Choice sets it in __init__; this row draws its own
            pass

    return [Row(*item) for item in items]


def _ask_select(question: str, items: list[tuple[str, str, str]], default: str) -> str:
    """Arrow keys and Enter (questionary). Returns the chosen value."""
    import questionary
    from questionary.prompts.common import InquirerControl

    rows = _choices(items)
    prompt = questionary.select(question, choices=rows, default=next((r for r in rows if r.value == default), None),
                                style=_style())
    for window in prompt.application.layout.find_all_windows():
        if isinstance(window.content, InquirerControl):
            for r in rows:
                r.control = window.content
    answer = prompt.ask()
    if answer is None:  # Ctrl+C
        raise KeyboardInterrupt
    return answer


def cmd_version(_args) -> int:
    root = find_root(Path.cwd())
    lock = lockmod.read(root) if root else None
    if lock is not None:
        require_private(root)  # a set-up clone without its repo id must relink first (criterion 10a)
    label = ADAPTERS[lock.cli].label if lock and lock.cli in ADAPTERS else (lock.cli if lock else None)
    ui.version([a.info() for a in ADAPTERS.values()], root, lock.version if lock else None, label)
    return OK


def cmd_init(args) -> int:
    root = require_root(Path.cwd())
    set_up = lockmod.read(root) is not None
    if set_up and (args.relink or read_repo_id(root) is None):  # a clone of a repo whose lock is committed (Q7)
        private, existed = install.relink(root, args.relink)
        ui.linked(private.path, existed)
        return OK
    if set_up:
        raise TerminatorError("this repo is already set up", USAGE, fix="terminator upgrade")
    opts = install.InitOptions(cli=args.cli or "", strong_model=args.strong_model or "",
                               cheap_model=args.cheap_model or "", cases=args.cases or "", python=args.python or "",
                               env_setup=args.env_setup or "", run_cmd=args.run_cmd or "", force=args.force,
                               adopt=args.adopt)
    if args.yes:
        if not opts.cli:
            raise TerminatorError("--yes needs --cli", USAGE, fix="terminator init --yes --cli claude|copilot")
        adapter = get(opts.cli)
        if not adapter.info().found:  # criterion 20 on every path, not only the questions
            raise TerminatorError(f"{adapter.label} is not installed", PREREQUISITE, fix=adapter.install_hint)
    elif not _interactive():
        raise TerminatorError("no TTY - pass --yes and the options", USAGE,
                              fix="terminator init --yes --cli claude|copilot")
    else:
        opts = _ask_init(root, opts)
    ui.init_done(install.init(root, get(opts.cli), opts, repo_id=args.relink))
    return OK


def _ask_init(root: Path, opts: install.InitOptions) -> install.InitOptions:
    """Screen 02: every question by selection or with a detected default; Enter keeps it."""
    import questionary

    infos = {name: a.info() for name, a in ADAPTERS.items()}
    found = [n for n, i in infos.items() if i.found]
    if not found:
        raise TerminatorError("no agent CLI found on PATH", PREREQUISITE,
                              details=[f"{a.label}: {a.install_hint}" for a in ADAPTERS.values()],
                              fix="install one, then run terminator init again")
    first = opts.cli if opts.cli in found else found[0]
    ui.console.print(ui.banner(ADAPTERS[first].label, root, "not set up yet", "init"))

    def ask(question):
        answer = question.ask()
        if answer is None:
            raise KeyboardInterrupt
        return answer

    choices = []
    for name, info in infos.items():
        sign = {True: "signed in", False: "not signed in", None: "sign-in not checked"}[info.signed_in]
        choices.append((info.label, f"{info.version} · {sign}", name) if info.found
                       else (info.label, "not installed - show how", name))
    cli = _ask_select("Which agent CLI runs the optimizer?", choices, first)
    if not infos[cli].found:
        raise TerminatorError(f"{ADAPTERS[cli].label} is not installed", PREREQUISITE, fix=ADAPTERS[cli].install_hint)
    adapter = ADAPTERS[cli]
    strong = _ask_model("Strong model (optimizer, builder, analyzer):", adapter,
                        opts.strong_model or adapter.default_models[0])
    cheap = _ask_model("Cheap model (trace summaries, scoring):", adapter,
                       opts.cheap_model or adapter.default_models[1])
    run_cmd = opts.run_cmd
    if not run_cmd:
        detected = detect_run_command(root)
        run_choices = [(detected, " found in pyproject.toml", detected)] if detected else []
        run_choices.append(("I'll wire it with `terminator setup`", " the agent CLI writes the adapter for you", ""))
        run_cmd = _ask_select("How do I run one case of your agent?", run_choices, "")
    cases_path, count = detect_cases(root)
    cases = opts.cases
    if not cases and count:  # screen 02: `evals/cases.jsonl  (60 cases found)`, the count after the path
        cases = _ask_select("Where are your eval cases?",
                            [(f"{cases_path}  ({count} cases found)", "", cases_path),
                             ("another file", "type its path", "")], cases_path)
    if not cases:
        cases = ask(questionary.text("Where are your eval cases?", default=cases_path, style=_style()))
    env_setup = opts.env_setup
    if not env_setup:
        env_setup = _ask_select("Command to run before each session (optional):",
                                [("none", " sessions start in this shell's environment", ""),
                                 ("a command", " type it, e.g. setUv or conda activate shop", "type")], "")
        if env_setup == "type":
            env_setup = ask(questionary.text("Command to run before each session:", style=_style()))
    return install.InitOptions(cli=cli, strong_model=strong.strip(), cheap_model=cheap.strip(), cases=cases.strip(),
                               python=opts.python, env_setup=env_setup.strip(), run_cmd=run_cmd,
                               force=opts.force, adopt=opts.adopt)


def _ask_model(question: str, adapter, default: str) -> str:
    """The CLI's own model names by selection; an id that varies by account (Copilot) is typed, or left for later."""
    import questionary

    known = list(adapter.model_choices)
    if default and default not in known:
        known.insert(0, default)
    rows = [(m, "", m) for m in known]
    rows.append(("another model id", " type it", "\x00type"))
    if not adapter.model_choices:
        rows.append(("set it later", " doctor flags the placeholder until you do", ""))
    answer = _ask_select(question, rows, default if default else "")
    if answer == "\x00type":
        answer = questionary.text(question, style=_style()).ask()
        if answer is None:
            raise KeyboardInterrupt
    return answer


def _doctor_json(rows: list, root: Optional[Path] = None, private: Optional[Path] = None) -> int:
    """`doctor --json`: the tool's rows, then the pinned doctor's rows when the project's Python can run it."""
    rows = list(rows)
    if root is not None and private is not None and all(r[0] == "ok" for r in rows):
        code, out = script_output(root, private, ["doctor", "--json"])
        seen = {(r[0], r[1]) for r in rows}  # both doctors check the repo and the private folder: list each once
        try:
            pinned = [(r["status"], r["item"], r["detail"], r["fix"]) for r in json.loads(out.strip().splitlines()[-1])]
            rows += [r for r in pinned if (r[0], r[1]) not in seen]
        except (ValueError, IndexError, KeyError, TypeError):
            rows.append(("fail", "pinned doctor", f"exit {code}, no JSON (upgrade the harness?)", "terminator upgrade"))
    print(json.dumps([{"status": st, "item": it, "detail": de, "fix": fx} for st, it, de, fx in rows], indent=2))
    return PREREQUISITE if any(r[0] == "fail" for r in rows) else OK


def cmd_doctor(args) -> int:
    """Checks only the tool can make, then hands over to the repo's pinned doctor in the project's Python."""
    as_json = getattr(args, "json", False)
    root = find_root(Path.cwd())
    if root is None:
        if as_json:
            return _doctor_json([("fail", "git repository", "not a git repository",
                                  "git init && git add -A && git commit -m init")])
        ui.doctor("agent CLI", None, "not set up yet",
                  [("fail", "git repository", "not a git repository", "git init && git add -A && git commit -m init")],
                  "git init && git add -A && git commit -m init")
        return PREREQUISITE
    try:
        lock = lockmod.read(root)
    except TerminatorError as exc:
        if as_json:  # criterion 68: 0 or 3, whatever the lock error's own code
            return _doctor_json([("fail", "lock file", exc.message, exc.fix)])
        ui.doctor("agent CLI", root, "not set up yet", [("fail", "lock file", exc.message, exc.fix)], exc.fix)
        return exc.code
    if lock is None:
        rows = [("ok", "git repository", str(root), "")]
        for a in ADAPTERS.values():
            info = a.info()
            rows.append(("ok", a.label, info.version, "") if info.found else ("warn", a.label, "not installed", a.install_hint))
        rows.append(("fail", "harness", "not set up yet", "terminator init"))
        if as_json:
            return _doctor_json(rows)
        found = [a.label for a in ADAPTERS.values() if a.info().found]
        ui.doctor(found[0] if found else "agent CLI", root, "not set up yet", rows, "terminator init")
        return PREREQUISITE
    adapter = ADAPTERS[lock.cli]
    rows = [("ok", "git repository", str(root), "")]
    private = None
    try:
        private = require_private(root)
        rows.append(("ok", "private folder outside the repo", str(private.path), ""))
    except TerminatorError as exc:
        rows.append(("fail", "private folder", exc.message, exc.fix))
    for path in private_data_in_repo(root):
        where = ui.show_path(private.path) if private else "the private folder"
        rows.append(("fail", "private data inside the repo", path, f"move it to {where} and delete it from the repo"))
    setting = config_value(root, "runtime", "python") or "python"
    check = check_python(root, setting)
    if not check.found:
        rows.append(("fail", "your project's Python", f"{setting!r} does not start",
                     "set runtime.python in .optimizer/config.yaml (e.g. .venv/bin/python or uv run python)"))
    elif check.missing:
        rows.append(("fail", "Python packages", f"{check.executable} · missing {', '.join(check.missing)}", INSTALL_FIX))
    if as_json:
        return _doctor_json(rows, root, private.path if private else None)
    if private is not None and all(r[0] == "ok" for r in rows):
        return OK if run_script(root, private.path, ["doctor"]) == 0 else PREREQUISITE
    fails = [r for r in rows if r[0] == "fail"]
    ui.doctor(adapter.label, root, f"harness {lock.version}", rows, fails[0][3].split("   ")[0])
    return PREREQUISITE


OPERATOR = ".optimizer/procedures/operator.md"
# Set by the agent CLI terminator was started from (Claude Code, Copilot CLI) for its own processes: the session
# terminator opens is a new one, not that process's child (the same list as the payload's session_env.NESTED).
NESTED = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "COPILOT_LOADER_PID", "COPILOT_SUPERVISED",
          "COPILOT_RESTART_SUPERVISOR", "COPILOT_RESTART_SUPERVISOR_DIST_DIR", "COPILOT_CLI_RUN_AS_NODE",
          "COPILOT_CONNECTION_TOKEN", "COPILOT_AGENT_SESSION_ID", "COPILOT_RUN_APP", "COPILOT_DETACHED_SESSION",
          "COPILOT_DETACHED_PARENT_SESSION_ID", "COPILOT_DETACHED_PARENT_ENGAGEMENT_ID", "COPILOT_OSC7577_OWNER_PID",
          "COPILOT_CLI_DIST_DIR", "COPILOT_CLI_RESOLVED_DIST_DIR")


def cmd_agent(args) -> int:
    """Open the repo's agent CLI here, interactive, as the harness operator: it checks with `terminator doctor
    --json`, fixes, asks the person, and runs the next step they choose (operator.md)."""
    root = require_root(Path.cwd())
    lock = lockmod.require(root)
    adapter = ADAPTERS[lock.cli]
    if not (root / OPERATOR).exists():
        if getattr(args, "cmd", None) == "setup":  # a harness from before the operator: its own setup, as before
            ui.upgrade_available(lock.version)
            return cmd_loop(args)
        raise TerminatorError(f"this repo's harness ({lock.version}) has no {OPERATOR}", PREREQUISITE,
                              fix="terminator upgrade")
    exe = adapter.executable_path()
    if not exe:
        raise TerminatorError(f"{adapter.label} not found", PREREQUISITE, fix=adapter.install_hint)
    if not _interactive():
        raise TerminatorError("no TTY - the agent session needs a terminal", USAGE, fix="terminator doctor --json")
    prompt = (f"You are the terminator operator for this repository. Read {OPERATOR} and follow it now: "
              "start with `terminator doctor --json`.")
    if getattr(args, "cmd", None) == "setup":
        prompt += " The person wants the setup done: fix every failing check."
    if getattr(args, "eval", None):
        prompt += f" The eval is in {args.eval}."
    if getattr(args, "dataset", None):
        prompt += f" The dataset is {args.dataset}."
    ui.agent_opening(adapter.label, root, lock.version)
    _, help_text = run_quiet([exe, "--help"])
    env = _no_push({k: v for k, v in os.environ.items() if k not in NESTED}, root)
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C belongs to the session, not to us
    try:
        return subprocess.call(adapter.operator_command(exe, prompt, help_text), cwd=root, env=env)
    except OSError as exc:
        raise TerminatorError(f"could not start {exe}: {exc}", PREREQUISITE, fix=adapter.install_hint) from None
    finally:
        signal.signal(signal.SIGINT, previous)


BLOCKED_PUSH = "invalid-push://terminator-blocks-push/"


def _no_push(env: dict, root: Path) -> dict:
    """Every git push from the operator session goes to an invalid URL, also when the CLI has no deny option or a
    command slips past its rule (`git -C . push`); fetches are untouched."""
    done = subprocess.run(["git", "remote"], cwd=root, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    entries = [(f"url.{BLOCKED_PUSH}.pushInsteadOf", "")]
    entries += [(f"remote.{r}.pushurl", BLOCKED_PUSH + r) for r in done.stdout.split()]
    start = int(env.get("GIT_CONFIG_COUNT") or 0)
    for i, (key, value) in enumerate(entries, start):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    env["GIT_CONFIG_COUNT"] = str(start + len(entries))
    return env


LOCKED = {"run", "baseline", "pilot", "rehash"}  # these write the ledger and the worktrees: one at a time (criterion 27)


def _forwarded(args) -> list[str]:
    """The pinned script's own flags, as the user typed them."""
    out = [args.cmd]
    for flag, value in vars(args).items():
        if flag in ("cmd", "func") or value in (None, False):
            continue
        dash = "-" if len(flag) == 1 else "--"
        out += [f"{dash}{flag.replace('_', '-')}"] + ([] if value is True else [str(value)])
    return out


def not_set_up(root: Path) -> dict:
    """Door 4's object for a repo `terminator init` has not set up."""
    return {"repo": root.name, "cli": None, "version": None, "state": "not_set_up", "needs_human": False,
            "action": "terminator init", "round": None, "max_rounds": None, "best": None, "val_net_gain_total": 0,
            "eta_minutes": None, "final": None}


def cmd_loop(args) -> int:
    """setup, architecture, smoke, pilot, baseline, run, watch, status, logs, final: the repo's pinned scripts run
    them in the project's Python, with the private folder from door 3 (AD-006)."""
    root = require_root(Path.cwd())
    if getattr(args, "json", False) and lockmod.read(root) is None:  # door 4 before init: still one JSON object
        print(json.dumps(not_set_up(root), indent=2))
        return USAGE
    lock = lockmod.require(root)
    private = require_private(root)
    setting = config_value(root, "runtime", "python") or "python"
    check = check_python(root, setting)
    if not check.found:
        raise TerminatorError(f"your project's Python ({setting!r}) does not start", PREREQUISITE,
                              fix="set runtime.python in .optimizer/config.yaml (e.g. .venv/bin/python or uv run python)")
    if check.missing:
        raise TerminatorError(f"{check.executable} is missing {', '.join(check.missing)}", PREREQUISITE,
                              fix=INSTALL_FIX)
    if args.cmd == "run" and lock.version != __version__:  # criterion 43a: the run goes on, on the pinned scripts
        ui.upgrade_available(lock.version)
    if args.cmd not in LOCKED:
        return run_script(root, private.path, _forwarded(args))
    with runlock.hold(private.path, args.cmd):
        return run_script(root, private.path, _forwarded(args))


def cmd_upgrade(args) -> int:
    root = require_root(Path.cwd())
    private = require_private(root)
    with runlock.hold(private.path, "upgrade"):  # never under a running loop
        result = upgrade.upgrade(root)
    if args.json:
        print(json.dumps(result.to_json(), indent=2))
    else:
        ui.upgrade_done(result)
    return OK


def cmd_update(args) -> int:
    running = runlock.live_holders(home())  # a run in any repo, not only this one
    if running:
        folder, held = running[0]
        origin = folder / "origin.json"
        repo = json.loads(origin.read_text(encoding="utf-8")).get("repo_root", folder.name) if origin.exists() else folder.name
        raise TerminatorError(f"a run holds the run lock in {repo} (PID {held.get('pid')}, {held.get('command')})",
                              RUN_LOCK, fix="wait for it to end, or stop it first, then terminator update")
    installer = update.require()
    if sys.platform == "win32":
        log = home() / "update.log"
        update.start_detached(installer, log)
        ui.console.print(f"update started with {installer.name}, finishing after exit - see {ui.show_path(log)}", soft_wrap=True)
        ui.console.print(ui.next_line("terminator version"))
        return OK
    ui.console.print(f"updating with {installer.name}: {' '.join(installer.command)}")
    code = update.run_now(installer)
    if code != 0:
        raise TerminatorError(f"{installer.name} failed (exit {code})", UPDATE, fix=update.manual_command())
    ui.console.print(ui.next_line("terminator version"))
    return OK


def cmd_remove(args) -> int:
    root = require_root(Path.cwd())
    preview = install.remove(root, purge_private=False, dry_run=True)
    total = len(preview.removed) + len(preview.restored) + len(preview.stripped)  # what it acts on; kept ones apart
    ui.remove_preview(total, preview)
    purge = args.purge_private
    if not purge and not args.yes:
        if not _interactive():
            raise TerminatorError("no TTY - pass --yes (keeps the private folder) or --purge-private", USAGE,
                                  fix="terminator remove --yes")
        if preview.private is not None:
            ui.console.print()
            purge = _ask_select("Also delete the private folder (test/val/guard, traces)?",
                                [("No, keep it", " you can init again later and reuse the frozen test set", "keep"),
                                 (f"Yes, delete {ui.show_path(preview.private)}", "", "delete")], "keep") == "delete"
    ui.remove_done(install.remove(root, purge_private=purge))
    return OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="terminator",
                                     description="Improves your agent one round at a time: diagnose, propose, build, prove.")
    parser.add_argument("--version", action="version", version=f"terminator {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="<command>")

    sub.add_parser("version", help="tool version, agent CLIs found, and this repo's harness").set_defaults(func=cmd_version)
    sub.add_parser("update", help="install the newest terminator with the installer you used").set_defaults(
        func=cmd_update)
    p = sub.add_parser("upgrade", help="this repo's harness files to the installed version; your edits stay")
    p.add_argument("--yes", action="store_true", help="no prompts (upgrade never overwrites an edit)")
    p.add_argument("--json", action="store_true", help="what changed, as one JSON object")
    p.set_defaults(func=cmd_upgrade)

    p = sub.add_parser("init", help="write the harness into this repo")
    p.add_argument("--yes", action="store_true", help="no prompts: take the options given and the defaults")
    p.add_argument("--cli", choices=sorted(ADAPTERS), help="the agent CLI that runs the optimizer")
    p.add_argument("--strong-model", help="model for optimizer, builder, analyzer")
    p.add_argument("--cheap-model", help="model for trace summaries and scoring")
    p.add_argument("--cases", help="your eval cases file, repo-relative (default .optimizer/data/cases.jsonl)")
    p.add_argument("--python", help="how to start your project's Python (default: detected, e.g. .venv/bin/python)")
    p.add_argument("--run-cmd", help="how to run one case, with {question}: python -m my_agent.cli --question {question}")
    p.add_argument("--env-setup", help="command run before each session, e.g. setUv")
    p.add_argument("--adopt", action="store_true", help="keep harness files already in the repo, as yours")
    p.add_argument("--force", action="store_true", help="replace harness files already in the repo")
    p.add_argument("--relink", metavar="ID", help="use this existing private folder (default: this repo's own, else a new one)")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("doctor", help="check everything, with the fix for each problem")
    p.add_argument("--json", action="store_true", help="the checks as one JSON list (what the agent session reads)")
    p.set_defaults(func=cmd_doctor)

    sub.add_parser("agent", help="open your agent CLI here as the harness operator: it checks, fixes, asks, runs"
                   ).set_defaults(func=cmd_agent)
    p = sub.add_parser("setup", help="the same session, told to fix every failing check first")
    p.add_argument("--eval", help="where your eval code is")
    p.add_argument("--dataset", help="where your dataset is")
    p.set_defaults(func=cmd_agent)
    p = sub.add_parser("architecture", help="the agent CLI writes the architecture document")
    p.add_argument("--docs", help="where your design docs are")
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("smoke", help="check your agent CLI in a throwaway folder")
    p.add_argument("--real", action="store_true",
                   help="also: the 8 agents load, a session cannot push, your CLI settings stay (signed-in CLI)")
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("pilot", help="2-3 cases, one round, in a throwaway clone")
    p.add_argument("--ids", help="case ids: best two that fail today and one that passes")
    p.add_argument("--force", action="store_true", help="replace the previous pilot clone")
    p.add_argument("--auto", action="store_true", help="approve every proposal without asking")
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("baseline", help="2 runs per case, labels, splits, frozen test set")
    p.add_argument("--force", action="store_true", help="baseline with uncommitted changes")
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("run", help="the optimization loop (resumes from the ledger)")
    p.add_argument("--auto", action="store_true", help="approve every proposal without asking")
    p.add_argument("--yes", action="store_true", help="no prompts: a review that needs a person ends the run (exit 0)")
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("watch", help="live view of the run")
    p.add_argument("--once", action="store_true", help="draw once and exit")
    p.add_argument("--ascii", action="store_true", help="ASCII marks and boxes (automatic where the console needs it)")
    p.add_argument("--width", type=int, help="draw for this many columns")
    p.add_argument("--at", help=argparse.SUPPRESS)  # a fixed clock, for snapshots
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("status", help="candidates and decisions")
    p.add_argument("--json", action="store_true", help="one JSON object for CI and other agents (door 4)")
    p.add_argument("--at", help=argparse.SUPPRESS)  # a fixed clock, for tests
    p.set_defaults(func=cmd_loop)
    p = sub.add_parser("logs", help="the newest session log")
    p.add_argument("-n", type=int, help="lines to show (default 40)")
    p.set_defaults(func=cmd_loop)
    sub.add_parser("rehash", help="accept your own edits to protected files (config.yaml included); asks first"
                   ).set_defaults(func=cmd_loop)
    p = sub.add_parser("final", help="final test and full guard check of the best candidate")
    p.add_argument("--candidate", help="another candidate than the best")
    p.set_defaults(func=cmd_loop)

    p = sub.add_parser("remove", help="delete what init wrote; your own files stay")
    p.add_argument("--yes", action="store_true", help="no prompts; keeps the private folder")
    p.add_argument("--purge-private", action="store_true", help="also delete the private folder")
    p.set_defaults(func=cmd_remove)
    return parser


def _operator_here() -> bool:
    """A set-up repo whose harness ships the operator procedure: bare `terminator` opens the session there."""
    root = find_root(Path.cwd())
    try:
        return root is not None and lockmod.read(root) is not None and (root / OPERATOR).exists()
    except TerminatorError:
        return False


def main(argv: Optional[list[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if not getattr(args, "func", None):
            if _interactive() and _operator_here():  # bare `terminator` in a set-up repo: into the harness
                return cmd_agent(args)
            parser.print_help()
            root = find_root(Path.cwd())
            try:
                lock = lockmod.read(root) if root else None
            except TerminatorError:
                lock = None
            if lock is not None and not (root / OPERATOR).exists():  # set up before the operator existed
                ui.console.print(ui.next_line("terminator upgrade") + "   (then `terminator` opens your agent CLI here)")
            return OK
        return args.func(args)
    except TerminatorError as exc:
        ui.error(exc)
        return exc.code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
