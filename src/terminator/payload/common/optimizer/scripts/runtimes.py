"""The agent CLI this repo uses, and everything about it the scripts need: the session side of the adapters (AD-006).

Every difference between Claude Code and GitHub Copilot CLI lives in this file, in the two classes below; the
other scripts call `RT` and never compare CLI names (criterion 18).

`terminator init` writes `runtime.cli` in .optimizer/config.yaml. Repos set up before that (no `runtime` section)
fall back to the old guess from which agents folder exists.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from common import ROOT, load_config

STOP_HOOK_COMMAND = "python .optimizer/scripts/ledger.py stop-event --loop-only"
CLAUDE_TOOLS = ["Read", "Edit", "Write", "MultiEdit", "Glob", "Grep", "Bash", "PowerShell", "Agent", "Task", "TodoWrite"]


class Claude:
    name = "claude"
    label = "Claude Code CLI"
    env = "CLAUDE"
    executable = "claude"
    agents_dir = ".claude/agents"
    hook_path = ".claude/settings.json"
    model_hint = "ids: /model in claude"
    sign_in_fix = "run `claude` once and sign in (or set ANTHROPIC_API_KEY)"
    smoke_needs_agent_models = False  # the smoke test uses haiku, whatever the agent files say

    @staticmethod
    def deny_rules(protected: list, secret: str) -> list:
        """--disallowedTools; "//" starts an absolute path."""
        rules = []
        for p in protected:
            pattern = f"{p}**" if p.endswith("/") else p
            rules += [f"Edit({pattern})", f"Write({pattern})"]
        absolute = "//" + secret.lstrip("/")
        return rules + [f"Read({absolute}/**)", f"Edit({absolute}/**)", f"Write({absolute}/**)", "Bash(git push:*)"]

    def session_command(self, cli: str, help_text: str, prompt: str, web: bool, usage_file: Path, deny: list,
                        lessons: str) -> list:
        cmd = [cli, "-p", prompt, "--output-format", "stream-json", "--verbose"]
        if "--agent <" in help_text:
            cmd += ["--agent", "optimizer"]
        else:  # older versions: the orchestrator profile goes in as an appended system prompt
            body = (ROOT / self.agents_dir / "optimizer.md").read_text(encoding="utf-8").split("---", 2)[-1]
            cmd += ["--append-system-prompt", body]
        cmd += ["--permission-mode", "dontAsk" if "dontAsk" in help_text else "acceptEdits"]
        if "--forward-subagent-text" in help_text:
            cmd.append("--forward-subagent-text")
        cmd += ["--disallowedTools", *deny]
        if lessons:
            cmd += ["--add-dir", lessons]
        return cmd + ["--allowedTools", *CLAUDE_TOOLS, *(["WebSearch", "WebFetch"] if web else [])]

    @staticmethod
    def show_output(stdout, log: Path) -> None:
        from agent_log import follow

        follow(stdout, log, log.with_suffix(".usage.json"))

    def interactive_command(self, cli: str, prompt: str) -> list:
        return [cli, prompt]

    @staticmethod
    def signed_in(cli: str):
        try:
            out = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=30, stdin=subprocess.DEVNULL).stdout
            value = json.loads(out).get("loggedIn")
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, AttributeError):
            return None
        return value if isinstance(value, bool) else None

    def smoke_setup(self, work: Path, hook: str, help_text: str) -> dict:
        (work / ".claude" / "settings.json").write_text(
            json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": hook}]}]}}), encoding="utf-8")
        return {
            "strong": "haiku", "cheap": "haiku",
            "base": (["--agent", "smoke-main"] if "--agent <" in help_text else [])
            + ["--permission-mode", "dontAsk" if "dontAsk" in help_text else "acceptEdits", "--allowedTools", *CLAUDE_TOOLS],
            "options": ("--agent <", "dontAsk", "--forward-subagent-text", "--disallowedTools", "stream-json"),
            "deny": ["--disallowedTools", "Write(protected/**)", "Edit(protected/**)"],
        }

    @staticmethod
    def user_files() -> list:
        """Claude Code's own settings and sign-in files in the user's home."""
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        return [home / "settings.json", home / ".credentials.json"]

    @staticmethod
    def keep_auth(original: dict, env: dict) -> None:
        """Claude signs in with its own login, or with one of these: it keeps them (no git or GitHub credential)."""
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
            if original.get(name):
                env[name] = original[name]

    @staticmethod
    def deny_read(secret: Path) -> list:
        return ["--disallowedTools", f"Read(//{secret.as_posix().lstrip('/')}/**)"]


class Copilot:
    name = "copilot"
    label = "GitHub Copilot CLI"
    env = "COPILOT"
    executable = "copilot"
    agents_dir = ".github/agents"
    hook_path = ".github/hooks/optimizer.json"
    model_hint = "ids: /model in copilot"
    sign_in_fix = "run `copilot` once and sign in with /login (or set COPILOT_GITHUB_TOKEN)"
    smoke_needs_agent_models = True

    @staticmethod
    def deny_rules(protected: list, secret: str) -> list:
        """--deny-tool."""
        rules = [f"write({p}**)" if p.endswith("/") else f"write({p})" for p in protected]
        return rules + [f"read({secret}/**)", f"write({secret}/**)", "shell(git push)"]

    def session_command(self, cli: str, help_text: str, prompt: str, web: bool, usage_file: Path, deny: list,
                        lessons: str) -> list:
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

    @staticmethod
    def show_output(stdout, log: Path) -> None:
        """Copilot prints readable text already: show it and keep it."""
        with log.open("a", encoding="utf-8") as f:
            for line in stdout:
                print(line, end="", flush=True)
                f.write(line)
                f.flush()

    def interactive_command(self, cli: str, prompt: str) -> list:
        return [cli, "-i", prompt]

    @staticmethod
    def signed_in(cli: str):
        if any(os.environ.get(v) for v in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")):
            return True
        config = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot") / "config.json"
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return True if data.get("logged_in_users") or data.get("last_logged_in_user") else None

    def smoke_setup(self, work: Path, hook: str, help_text: str) -> dict:
        def model_of(name: str) -> str:
            lines = (ROOT / self.agents_dir / name).read_text(encoding="utf-8").splitlines()
            return next((line.split(":", 1)[1].strip() for line in lines if line.startswith("model:")), "")

        (work / ".github" / "hooks").mkdir(parents=True)
        (work / ".github" / "hooks" / "smoke.json").write_text(json.dumps(
            {"version": 1, "hooks": {"agentStop": [{"type": "command", "bash": hook, "powershell": hook}]}}), encoding="utf-8")
        return {
            "strong": model_of("optimizer.md"), "cheap": model_of("trace-summarizer.md"),
            "base": ["--agent", "smoke-main", "--allow-all-tools"] + [o for o in ("--trust-folder", "--no-ask-user") if o in help_text],
            "options": ("--trust-folder", "--no-ask-user", "--deny-tool", "--usage-output-file", "--allow-all-urls"),
            "deny": ["--deny-tool", "write(protected/**)"] if "--deny-tool" in help_text else [],
        }

    @staticmethod
    def user_files() -> list:
        """Copilot CLI's own settings and sign-in file in the user's home."""
        return [Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot") / "config.json"]

    @staticmethod
    def keep_auth(original: dict, env: dict) -> None:
        """Copilot also signs in with GH_TOKEN / GITHUB_TOKEN, which the session env removes (git and gh read them).
        It gets the token under its own name, which git and gh do not read."""
        token = original.get("COPILOT_GITHUB_TOKEN") or original.get("GH_TOKEN") or original.get("GITHUB_TOKEN")
        if token:
            env["COPILOT_GITHUB_TOKEN"] = token

    @staticmethod
    def deny_read(secret: Path) -> list:
        return []  # Copilot's deny rules cover the private folder in the session command; the smoke reads without


RUNTIMES = {rt.name: rt() for rt in (Claude, Copilot)}


def _runtime() -> str:
    try:
        name = (load_config().get("runtime") or {}).get("cli")
    except OSError:
        name = None
    if name in RUNTIMES:
        return name
    return "claude" if (ROOT / ".claude" / "agents").exists() else "copilot"


RUNTIME = _runtime()
RT = RUNTIMES[RUNTIME]
SPEC = {"label": RT.label, "model_hint": RT.model_hint, "sign_in_fix": RT.sign_in_fix}
LABEL = RT.label
AGENTS_DIR = ROOT / RT.agents_dir
HOOK_PATH = ROOT / RT.hook_path
CLI = os.environ.get(RT.env, RT.executable)


def cli_found() -> str:
    return shutil.which(CLI) or ""


def hook_installed() -> bool:
    """The stop hook is present and is the door 6 command (not only the file)."""
    try:
        return STOP_HOOK_COMMAND in HOOK_PATH.read_text(encoding="utf-8")
    except OSError:
        return False


def signed_in():
    """True / False when the CLI can tell without a session; None when it cannot (read-only either way)."""
    return RT.signed_in(cli_found() or CLI)
