"""The environment every agent session starts with (criteria 30 and 37).

- `env_setup` (config `runtime.env_setup`): run before each session in the user's shell with their profile
  loaded (`bash -i -c` on Linux and macOS; `powershell -NoLogo -Command`, or `pwsh` when only that is found,
  on Windows), and the environment it leaves is the session's. A non-zero exit stops the run (exit 3).
- Git and GitHub credentials are removed and a per-session git config (GIT_CONFIG_COUNT) empties
  credential.helper and points every push at an invalid URL: no session can push (Must never).
"""
import json
import os
import shutil
import subprocess
import sys

from common import ROOT, load_config

PREREQUISITE = 3  # exit code (door 7)
MARK = "@@terminator-env@@"
STRIPPED = ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS", "GH_ENTERPRISE_TOKEN",
            "GITHUB_ENTERPRISE_TOKEN")
BLOCKED_PUSH = "invalid-push://terminator-blocks-push/"
# Set by an interactive Claude Code session: a run started from `terminator agent` must not look nested to the CLI.
NESTED = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")


class EnvSetupFailed(Exception):
    def __init__(self, step: str, code: int, output: str):
        super().__init__(f"env_setup failed (exit {code}): {step}")
        self.step, self.code, self.output = step, code, output


def shell_command(step: str) -> list:
    """The user's shell, profile loaded, running `step` and then printing the environment it produced."""
    dump = f'"{sys.executable}" -c "import json,os;print(\'{MARK}\'+json.dumps(dict(os.environ)))"'
    if os.name == "nt":
        shell = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
        script = (f"$ErrorActionPreference = 'Stop'; {step}; if (-not $?) {{ exit 1 }}; "
                  f"if ($LASTEXITCODE) {{ exit $LASTEXITCODE }}; & {dump}")
        return [shell, "-NoLogo", "-Command", script]
    return [shutil.which("bash") or "bash", "-i", "-c", f"{step} && {dump}"]


def run_env_setup(step: str, base: dict) -> dict:
    proc = subprocess.run(shell_command(step), cwd=ROOT, env=base, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith(MARK)), "")
    if proc.returncode != 0 or not line:
        raise EnvSetupFailed(step, proc.returncode or 1, (proc.stderr or proc.stdout).strip()[-400:])
    return json.loads(line[len(MARK):])


def git_config(env: dict) -> dict:
    """Append the per-session git config to any GIT_CONFIG_COUNT entries already set."""
    remotes = subprocess.run(["git", "remote"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    entries = [("credential.helper", ""), (f"url.{BLOCKED_PUSH}.pushInsteadOf", "")]
    entries += [(f"remote.{r}.pushurl", BLOCKED_PUSH + r) for r in remotes]
    start = int(env.get("GIT_CONFIG_COUNT") or 0)
    out = {}
    for i, (key, value) in enumerate(entries, start):
        out[f"GIT_CONFIG_KEY_{i}"], out[f"GIT_CONFIG_VALUE_{i}"] = key, value
    out["GIT_CONFIG_COUNT"] = str(start + len(entries))
    return out


def session_env(keep_auth=None) -> dict:
    """The env for one session. `keep_auth(original, env)` lets the CLI's runtime keep its own sign-in."""
    original = dict(os.environ)
    env = dict(original)
    step = ((load_config().get("runtime") or {}).get("env_setup") or "").strip()
    if step:
        env = run_env_setup(step, env)
    for name in STRIPPED + NESTED:
        env.pop(name, None)
    if keep_auth:
        keep_auth(original, env)
    env.update(git_config(env), GIT_TERMINAL_PROMPT="0", OPTIMIZER_SESSION="1", PYTHONUTF8="1")
    return env
