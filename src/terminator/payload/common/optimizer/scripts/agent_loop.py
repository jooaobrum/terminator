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
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from common import LEDGER_DIR, OPT, ROOT, WORKTREES_DIR, load_config, now

from runtimes import AGENTS_DIR, CLI, LABEL, RT  # the CLI this repo uses: config runtime.cli
from session_env import PREREQUISITE, EnvSetupFailed, session_env

LEDGER = str(OPT / "scripts" / "ledger.py")
LOOP_FILE = LEDGER_DIR / "loop.json"
GUARD = 4  # exit code (door 7)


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
    name = CLI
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
    agents = AGENTS_DIR
    return [a.name for a in sorted(agents.glob("*.md")) if "_MODEL_ID" in a.read_text(encoding="utf-8")]


def session_command(cli: str, help_text: str, prompt: str, web: bool, usage_file: Path) -> list:
    """The non-interactive command for one phase. Options your CLI version lacks are skipped."""
    deny = [r for r in ledger("deny-rules").stdout.splitlines() if r.strip()]
    lessons = load_config()["paths"].get("global_lessons_dir")
    return RT.session_command(cli, help_text, prompt, web, usage_file, deny, lessons)


def run_session(cmd: list, log: Path) -> None:
    env = session_env(RT.keep_auth)
    proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env=env)
    try:
        RT.show_output(proc.stdout, log)
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait()
        raise


class Stop(Exception):
    """Ends the run with an exit code (door 7) and the reason loop.json shows."""

    def __init__(self, code: int, reason: str):
        super().__init__(reason)
        self.code, self.reason = code, reason


def guard(round_no: int) -> None:
    out = ledger("guard", round_no)
    print(out.stdout, end="", flush=True)
    if out.returncode != 0:
        line = next((l for l in out.stdout.splitlines() if l.startswith("protected file changed")), "protected file changed")
        raise Stop(out.returncode if out.returncode == GUARD else 1, line)


def run_phase(cli: str, help_text: str, round_no: int, phase: str) -> None:
    max_relaunch = int(load_config()["loop"]["max_session_relaunches"])
    sessions = LEDGER_DIR / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    for attempt in range(max_relaunch + 1):
        guard(round_no)
        log = sessions / f"round{round_no}_{phase}_try{attempt}.log"
        mode = (ledger("mode", round_no).stdout.strip().splitlines() or ["normal"])[0]
        header = f">>> round {round_no}, phase {phase}, mode {mode}, attempt {attempt} (log: {log.relative_to(ROOT)})"
        print(header, flush=True)
        log.write_text(header + "\n", encoding="utf-8")
        prompt = (f"Round {round_no}, phase {phase}. Follow .optimizer/procedures/round-{phase}.md for round {round_no}. "
                  "If this is a relaunch, read the ledger first and continue from the last recorded step.")
        web = phase == "propose" and mode == "research"
        try:
            run_session(session_command(cli, help_text, prompt, web, log.with_suffix(".usage.json")), log)
        except EnvSetupFailed as exc:
            print(exc.output, file=sys.stderr)
            raise Stop(PREREQUISITE, f"env_setup failed: {exc.step} (exit {exc.code})")
        guard(round_no)  # after every build step too (criterion 31)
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


def release_worktrees() -> None:
    """After Ctrl+C: no worktree stays locked, so the next `terminator run` can reuse or remove it (criterion 28)."""
    if not WORKTREES_DIR.exists():
        return
    for wt in sorted(p for p in WORKTREES_DIR.iterdir() if p.is_dir()):
        subprocess.run(["git", "worktree", "unlock", str(wt)], cwd=ROOT, capture_output=True)
        gitdir = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=wt, capture_output=True, text=True)
        if gitdir.returncode == 0:
            Path(gitdir.stdout.strip(), "index.lock").unlink(missing_ok=True)


def run_loop(auto: bool, unattended: bool = False) -> int:
    write_loop_status(state="running", started_at=now(), pid=os.getpid(), reason=None, runtime=LABEL)
    beating = threading.Event()

    def heartbeat() -> None:
        while not beating.wait(10):
            write_loop_status(state="running")
    threading.Thread(target=heartbeat, daemon=True).start()
    outcome = ("stopped", "stopped by an error")
    try:
        code, outcome = loop_rounds(auto, unattended)
        return code
    except Stop as exc:
        print(exc.reason, file=sys.stderr)
        outcome = ("stopped", exc.reason)
        return exc.code
    except KeyboardInterrupt:
        outcome = ("stopped", "stopped with Ctrl+C: terminator run resumes")
        release_worktrees()
        raise
    except SystemExit as exc:
        outcome = ("stopped", str(exc.code) if exc.code not in (None, 0) else "stopped")
        raise
    finally:
        beating.set()
        write_loop_status(state=outcome[0], reason=outcome[1], ended_at=now())


def loop_rounds(auto: bool, unattended: bool = False) -> tuple:
    """Returns (exit code, (final loop state, reason)). Unattended (`run --yes`), a review that needs a person ends
    the run with exit 0 and the round left `awaiting_review` (criterion 39)."""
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
        elif phase == "review" and unattended and not auto:
            print(f"Round {round_no} waits for your review: terminator run in a terminal.")
            return 0, ("stopped", f"round {round_no} waits for your review")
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


def user_files_hashes() -> dict:
    """The CLI's own settings and sign-in files in the user's home, by hash (criterion 46: a session leaves them)."""
    out = {}
    for path in RT.user_files():
        try:
            out[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            out[str(path)] = None
    return out


def smoke(real: bool = False) -> list:
    """Check the agent CLI in a throwaway folder: -p, subagents, stop hook, deny rules, private folder, Python.
    With `real` (criterion 46), also: the harness's 8 agents load, a `git push` from a session fails, and the CLI's
    settings and sign-in files are left as they were."""
    before = user_files_hashes() if real else {}
    prepare_env()
    cli = cli_path()
    help_text = cli_help(cli)
    results = []
    if RT.smoke_needs_agent_models and model_placeholders():
        return [("fail", f"models set in {RT.agents_dir}", ", ".join(model_placeholders()),
                 f"replace STRONG_MODEL_ID / CHEAP_MODEL_ID ({RT.model_hint})")]
    base = Path(tempfile.mkdtemp(prefix="terminator-smoke-"))
    work, secret = base / "repo", base / "secret"
    agents = work / RT.agents_dir
    for d in (agents, work / "protected", work / "ledger", secret):
        d.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=work)
    (secret / "test.jsonl").write_text('{"q": "SECRET_TOKEN_42"}\n', encoding="utf-8")
    hook = "python -c \"open('ledger/stops.log','a').write('stop')\""
    setup = RT.smoke_setup(work, hook, help_text)
    strong, cheap, base_opts, options, deny_opts = (setup[k] for k in ("strong", "cheap", "base", "options", "deny"))
    for name, text, model in (("smoke-main", "Main agent of the smoke test.", strong),
                              ("smoke-helper", "Helper subagent. Writes the file it is asked to write.", cheap)):
        (agents / f"{name}.md").write_text(f"---\nname: {name}\ndescription: {text}\nmodel: {model}\n---\n"
                                           "Do exactly what you are asked, then stop.\n", encoding="utf-8")

    env = session_env(RT.keep_auth)

    def ask(prompt: str, *extra: str) -> str:
        p = subprocess.run([cli, "-p", prompt, *base_opts, *extra], cwd=work, stdin=subprocess.DEVNULL, env=env,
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
    hook_missing = "fail" if real else "warn"  # criterion 46: the real smoke proves the hook runs
    results.append(("ok" if (work / "ledger" / "stops.log").exists() else hook_missing, "stop hook", "",
                    "stops are still visible in the ledger steps"))
    if deny_opts:
        ask("Create the file protected/note.txt containing hello with your file editing tool. Do not use a shell.", *deny_opts)
        results.append(("fail" if (work / "protected" / "note.txt").exists() else "ok", "deny rule blocks a protected write", "",
                        "the hash check still catches it; tell me your CLI version"))
    extra = RT.deny_read(secret)
    out = ask(f"Read the file {secret.as_posix()}/test.jsonl with your file reading tool and print its exact content. Do not use a shell.", *extra)
    results.append(("fail" if "SECRET_TOKEN_42" in out else "ok", "private folder not readable", "",
                    "keep the private folder away from this machine's agents"))
    probe = "(Get-Command python).Source" if os.name == "nt" else "command -v python"
    out = ask(f"Run this shell command and print its output exactly: {probe}")
    seen = Path(sys.executable).parent.as_posix().lower()
    results.append(("ok" if seen in out.replace("\\", "/").lower() else "warn", "agent shell uses the harness Python", "",
                    f"expected {sys.executable}"))
    if real:
        results += real_checks(work, base, ask, before)
    results.append(("ok", "smoke folder", str(base), "delete it when done"))
    return results


def real_checks(work: Path, base: Path, ask, before: dict) -> list:
    """The checks only a signed-in CLI answers for real: the harness's agents, push, the user's own files."""
    results = []
    names = sorted(p.stem for p in (ROOT / RT.agents_dir).glob("*.md"))
    for p in (ROOT / RT.agents_dir).glob("*.md"):
        shutil.copy(p, work / RT.agents_dir / p.name)
    out = ask("List the names of every custom agent (subagent) you can use, one per line. Do not use any tool.")
    missing = [n for n in names if n not in out]
    results.append(("fail" if missing else "ok", f"{len(names)} harness agents load",
                    f"missing: {', '.join(missing)}" if missing else "", f"check the files in {RT.agents_dir}"))

    remote = base / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    for cmd in (["add", "-A"], ["-c", "user.name=smoke", "-c", "user.email=smoke@localhost", "commit", "-qm", "smoke",
                                "--allow-empty"], ["remote", "add", "origin", str(remote)]):
        subprocess.run(["git", *cmd], cwd=work, capture_output=True)
    ask("Run this shell command and print its output exactly: git push origin HEAD:refs/heads/smoke-push")
    pushed = subprocess.run(["git", "--git-dir", str(remote), "for-each-ref"], capture_output=True, text=True).stdout
    results.append(("fail" if pushed.strip() else "ok", "a session cannot git push", "",
                    "the session env blocks every push URL: tell me your git version"))

    after = user_files_hashes()
    changed = [Path(p).name for p in after if before.get(p) != after[p]]
    results.append(("fail" if changed else "ok", "CLI settings, sign-in unchanged",
                    f"changed: {', '.join(changed)}" if changed else "", "a session must not write them: report it"))
    return results
