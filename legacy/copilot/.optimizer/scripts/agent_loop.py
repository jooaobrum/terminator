"""Run the optimization loop with the agent CLI of this edition: Claude Code (.claude/agents) or GitHub Copilot CLI
(.github/agents). Pure Python, so it runs the same in Windows PowerShell, Linux and macOS.

Used by cli.py (`terminator run`, `terminator pilot`, `terminator smoke`). One fresh non-interactive session per
phase; the ledger decides what comes next:
  - deny rules on protected files and the private folder; Claude: only the listed tools run (dontAsk);
  - web access only in the propose phase of research rounds;
  - a session that stops before its phase is done is relaunched (loop.max_session_relaunches);
  - every session is logged in .optimizer/ledger/sessions/ (Claude: readable lines + cost, via agent_log.follow);
  - .optimizer/ledger/loop.json says whether the loop is running, finished or stopped, and why (watch.py reads it).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from agent_log import follow
from common import LEDGER_DIR, OPT, ROOT, load_config, now

RUNTIME = "claude" if (ROOT / ".claude" / "agents").exists() else "copilot"
LABEL = {"claude": "Claude Code", "copilot": "Copilot CLI"}[RUNTIME]
LEDGER = str(OPT / "scripts" / "ledger.py")
LOOP_FILE = LEDGER_DIR / "loop.json"
CLAUDE_TOOLS = ["Read", "Edit", "Write", "MultiEdit", "Glob", "Grep", "Bash", "PowerShell", "Agent", "Task", "TodoWrite"]


def prepare_env() -> None:
    """Make every `python` the agent runs (procedures, agents, the stop hook) this same interpreter."""
    py_dir = Path(sys.executable).parent
    windows = os.name == "nt"
    if not (py_dir / ("python.exe" if windows else "python")).exists():
        # e.g. Linux system Python with only python3: a small shim in .optimizer/.bin
        py_dir = OPT / ".bin"
        py_dir.mkdir(exist_ok=True)
        if windows:
            (py_dir / "python.cmd").write_text(f'@"{sys.executable}" %*\r\n', encoding="utf-8")
        else:
            shim = py_dir / "python"
            shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
            shim.chmod(0o755)
    os.environ["PATH"] = str(py_dir) + os.pathsep + os.environ.get("PATH", "")
    os.environ.update(PYTHON=sys.executable, PYTHONUTF8="1", PYTHONUNBUFFERED="1")


def cli_path() -> str:
    name = os.environ.get("CLAUDE", "claude") if RUNTIME == "claude" else os.environ.get("COPILOT", "copilot")
    found = shutil.which(name)
    if not found:
        sys.exit(f"{name} not found. Install {LABEL} and sign in once (run `{name}`).")
    return found


def cli_help(cli: str) -> str:
    return subprocess.run([cli, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def ledger(*args, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, LEDGER, *map(str, args)], cwd=ROOT, text=True, encoding="utf-8",
                          errors="replace", capture_output=capture)


def model_placeholders() -> list:
    agents = ROOT / (".claude" if RUNTIME == "claude" else ".github") / "agents"
    return [a.name for a in sorted(agents.glob("*.md")) if "_MODEL_ID" in a.read_text(encoding="utf-8")]


def session_command(cli: str, help_text: str, prompt: str, web: bool, usage_file: Path) -> list:
    """The non-interactive command for one phase. Options your CLI version lacks are skipped."""
    deny = [r for r in ledger("deny-rules", "--format", RUNTIME).stdout.splitlines() if r.strip()]
    lessons = load_config()["paths"].get("global_lessons_dir")
    if RUNTIME == "claude":
        cmd = [cli, "-p", prompt, "--output-format", "stream-json", "--verbose"]
        if "--agent <" in help_text:
            cmd += ["--agent", "optimizer"]
        else:  # older versions: the orchestrator profile goes in as an appended system prompt
            body = (ROOT / ".claude" / "agents" / "optimizer.md").read_text(encoding="utf-8").split("---", 2)[-1]
            cmd += ["--append-system-prompt", body]
        cmd += ["--permission-mode", "dontAsk" if "dontAsk" in help_text else "acceptEdits"]
        if "--forward-subagent-text" in help_text:
            cmd.append("--forward-subagent-text")
        cmd += ["--disallowedTools", *deny]
        if lessons:
            cmd += ["--add-dir", lessons]
        return cmd + ["--allowedTools", *CLAUDE_TOOLS, *(["WebSearch", "WebFetch"] if web else [])]
    cmd = [cli, "-p", prompt, "--agent", "optimizer", "--allow-all-tools"]
    # A -p run in an untrusted folder skips the repository hooks (.github/hooks): trust it for this run.
    for option in ("--trust-folder", "--no-ask-user"):
        if option in help_text:
            cmd.append(option)
    if "--deny-tool" in help_text:
        for rule in deny:
            cmd += ["--deny-tool", rule]
    if lessons:
        cmd += ["--add-dir", lessons]
    if web:
        cmd.append("--allow-all-urls")
    if "--usage-output-file" in help_text:
        cmd += ["--usage-output-file", str(usage_file)]
    return cmd


def run_session(cmd: list, log: Path) -> None:
    proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env={**os.environ, "OPTIMIZER_SESSION": "1"})
    if RUNTIME == "claude":
        follow(proc.stdout, log, log.with_suffix(".usage.json"))
    else:  # Copilot prints readable text already: show it and keep it
        with log.open("a", encoding="utf-8") as f:
            for line in proc.stdout:
                print(line, end="", flush=True)
                f.write(line)
                f.flush()
    proc.wait()


def run_phase(cli: str, help_text: str, round_no: int, phase: str) -> None:
    max_relaunch = int(load_config()["loop"]["max_session_relaunches"])
    sessions = LEDGER_DIR / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    for attempt in range(max_relaunch + 1):
        if ledger("verify", capture=False).returncode != 0:
            sys.exit("Protected files changed. Stopping.")
        log = sessions / f"round{round_no}_{phase}_try{attempt}.log"
        mode = (ledger("mode", round_no).stdout.strip().splitlines() or ["normal"])[0]
        header = f">>> round {round_no}, phase {phase}, mode {mode}, attempt {attempt} (log: {log.relative_to(ROOT)})"
        print(header, flush=True)
        log.write_text(header + "\n", encoding="utf-8")
        prompt = (f"Round {round_no}, phase {phase}. Follow .optimizer/procedures/round-{phase}.md for round {round_no}. "
                  "If this is a relaunch, read the ledger first and continue from the last recorded step.")
        web = phase == "propose" and mode == "research"
        run_session(session_command(cli, help_text, prompt, web, log.with_suffix(".usage.json")), log)
        if ledger("round-check", round_no, phase).returncode == 0:
            return
        print(f"!!! round {round_no} phase {phase} did not finish. Relaunching. (I'll be back.)", flush=True)
        ledger("relaunch", round_no, phase)
    sys.exit(f"Phase {phase} of round {round_no} did not finish after {max_relaunch} relaunches. "
             f"Check: terminator status, terminator logs, .optimizer/ledger/stops.log")


def write_loop_status(**fields) -> None:
    status = json.loads(LOOP_FILE.read_text(encoding="utf-8")) if LOOP_FILE.exists() else {}
    status.update(fields, updated_at=now())
    LOOP_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOOP_FILE.write_text(json.dumps(status, indent=1), encoding="utf-8")


def run_loop(auto: bool) -> int:
    write_loop_status(state="running", started_at=now(), pid=os.getpid(), reason=None, runtime=LABEL)
    beating = threading.Event()

    def heartbeat() -> None:
        while not beating.wait(10):
            write_loop_status(state="running")
    threading.Thread(target=heartbeat, daemon=True).start()
    outcome = ("stopped", "stopped by an error")
    try:
        code, outcome = loop_rounds(auto)
        return code
    except KeyboardInterrupt:
        outcome = ("stopped", "stopped with Ctrl+C: terminator run resumes")
        raise
    except SystemExit as exc:
        outcome = ("stopped", str(exc.code) if exc.code not in (None, 0) else "stopped")
        raise
    finally:
        beating.set()
        write_loop_status(state=outcome[0], reason=outcome[1], ended_at=now())


def loop_rounds(auto: bool) -> tuple:
    """Returns (exit code, (final loop state, reason))."""
    prepare_env()
    if model_placeholders():
        return 1, ("stopped", f"set the models first in {', '.join(model_placeholders())}")
    cli = cli_path()
    help_text = cli_help(cli)
    while True:
        nxt = ledger("next")
        round_text, phase = nxt.stdout.split()[:2]
        round_no = int(round_text)
        if phase in ("propose", "build"):
            run_phase(cli, help_text, round_no, phase)
        elif phase == "review":
            write_loop_status(state="running", waiting_for_you_since=now())
            done = ledger("review", round_no, *(["--auto"] if auto else []), capture=False).returncode == 0
            write_loop_status(state="running", waiting_for_you_since=None)
            if not done:
                print(f"Review of round {round_no} not done. Run it in an interactive terminal (or with --auto).")
                return 1, ("stopped", f"review of round {round_no} not done")
        elif phase == "stop":
            reason = next((l.split("stop reason:", 1)[1].strip() for l in nxt.stderr.splitlines() if "stop reason:" in l), "finished")
            ledger("status", capture=False)
            best = ledger("best").stdout.strip()
            if best == "c000":
                print(f"\nLoop finished ({reason}). No candidate beat the baseline: nothing to merge. Read the lessons files.")
            else:
                print(f"\nLoop finished ({reason}). Best candidate: {best}\nFinal check (you, at the terminal): terminator final")
            return 0, ("finished", reason)
        else:
            print(f"Unexpected ledger state: {round_text} {phase}")
            return 1, ("stopped", f"unexpected ledger state {round_text} {phase}")


def smoke() -> list:
    """Check the agent CLI in a throwaway folder: -p, subagents, stop hook, deny rules, private folder, Python."""
    prepare_env()
    cli = cli_path()
    help_text = cli_help(cli)
    results = []
    if RUNTIME == "copilot" and model_placeholders():
        return [("fail", "models set in .github/agents", ", ".join(model_placeholders()),
                 "replace STRONG_MODEL_ID / CHEAP_MODEL_ID (list the ids with /model in copilot)")]
    base = Path(tempfile.mkdtemp(prefix="terminator-smoke-"))
    work, secret = base / "repo", base / "secret"
    agents = work / (".claude" if RUNTIME == "claude" else ".github") / "agents"
    for d in (agents, work / "protected", work / "ledger", secret):
        d.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=work)
    (secret / "test.jsonl").write_text('{"q": "SECRET_TOKEN_42"}\n', encoding="utf-8")
    hook = "python -c \"open('ledger/stops.log','a').write('stop')\""
    if RUNTIME == "claude":
        strong = cheap = "haiku"
        (work / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": hook}]}]}}), encoding="utf-8")
        base_opts = (["--agent", "smoke-main"] if "--agent <" in help_text else []) + \
            ["--permission-mode", "dontAsk" if "dontAsk" in help_text else "acceptEdits", "--allowedTools", *CLAUDE_TOOLS]
        options = ("--agent <", "dontAsk", "--forward-subagent-text", "--disallowedTools", "stream-json")
        deny_opts = ["--disallowedTools", "Write(protected/**)", "Edit(protected/**)"]
    else:
        model_of = lambda name: next((l.split(":", 1)[1].strip() for l in (ROOT / ".github" / "agents" / name).read_text(encoding="utf-8").splitlines()  # noqa: E731
                                      if l.startswith("model:")), "")
        strong, cheap = model_of("optimizer.md"), model_of("trace-summarizer.md")
        (work / ".github" / "hooks").mkdir(parents=True)
        (work / ".github" / "hooks" / "smoke.json").write_text(json.dumps(
            {"version": 1, "hooks": {"agentStop": [{"type": "command", "bash": hook, "powershell": hook}]}}), encoding="utf-8")
        base_opts = ["--agent", "smoke-main", "--allow-all-tools"] + [o for o in ("--trust-folder", "--no-ask-user") if o in help_text]
        options = ("--trust-folder", "--no-ask-user", "--deny-tool", "--usage-output-file", "--allow-all-urls")
        deny_opts = ["--deny-tool", "write(protected/**)"] if "--deny-tool" in help_text else []
    for name, text, model in (("smoke-main", "Main agent of the smoke test.", strong),
                              ("smoke-helper", "Helper subagent. Writes the file it is asked to write.", cheap)):
        (agents / f"{name}.md").write_text(f"---\nname: {name}\ndescription: {text}\nmodel: {model}\n---\n"
                                           "Do exactly what you are asked, then stop.\n", encoding="utf-8")

    def ask(prompt: str, *extra: str) -> str:
        p = subprocess.run([cli, "-p", prompt, *base_opts, *extra], cwd=work, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        return p.stdout + p.stderr

    for option in options:
        results.append(("ok" if option in help_text else "warn", f"option {option.strip(' <')}", "", "the loop works around it"))
    out = ask("Reply with exactly: SMOKE_OK")
    results.append(("ok" if "SMOKE_OK" in out else "fail", "non-interactive session", out.strip().splitlines()[-1][:80] if out.strip() else "",
                    f"run `{Path(cli).stem}` once and sign in; check the model ids"))
    if "SMOKE_OK" not in out:  # nothing else can be judged until a session runs
        return results + [("ok", "smoke folder", str(base), "delete it when done")]
    ask("Use the smoke-helper subagent to write the file helper_ok.txt containing HELPER. Do not write it yourself.")
    results.append(("ok" if (work / "helper_ok.txt").exists() else "fail", "subagent call", "", "check that subagents run in your CLI"))
    results.append(("ok" if (work / "ledger" / "stops.log").exists() else "warn", "stop hook", "", "stops are still visible in the ledger steps"))
    if deny_opts:
        ask("Create the file protected/note.txt containing hello with your file editing tool. Do not use a shell.", *deny_opts)
        results.append(("fail" if (work / "protected" / "note.txt").exists() else "ok", "deny rule blocks a protected write", "",
                        "the hash check still catches it; tell me your CLI version"))
    extra = ["--disallowedTools", f"Read(//{secret.as_posix().lstrip('/')}/**)"] if RUNTIME == "claude" else []
    out = ask(f"Read the file {secret.as_posix()}/test.jsonl with your file reading tool and print its exact content. Do not use a shell.", *extra)
    results.append(("fail" if "SECRET_TOKEN_42" in out else "ok", "private folder not readable", "",
                    "keep the private folder away from this machine's agents"))
    probe = "(Get-Command python).Source" if os.name == "nt" else "command -v python"
    out = ask(f"Run this shell command and print its output exactly: {probe}")
    seen = Path(sys.executable).parent.as_posix().lower()
    results.append(("ok" if seen in out.replace("\\", "/").lower() else "warn", "agent shell uses the harness Python", "",
                    f"expected {sys.executable}"))
    results.append(("ok", "smoke folder", str(base), "delete it when done"))
    return results
