"""The environment every agent session starts with (criteria 30 and 37).

- `env_setup` (config `runtime.env_setup`): run before each session in the user's shell with their profile
  loaded (`bash -i -c` on Linux and macOS; `powershell -NoLogo -Command`, or `pwsh` when only that is found,
  on Windows), and the environment it leaves is the session's. A non-zero exit stops the run (exit 3).
- Secrets in your shell (names with TOKEN, SECRET, PASSWORD, API_KEY, CREDENTIAL, ...) do not reach the agent CLI:
  only its own sign-in (`keep_auth`) and the names in config `runtime.pass_env`. Your eval still gets them: they
  are saved to the private folder (`withheld-env.json`) and `run_cases` puts them back for your agent and judges.
- The variables of the agent CLI this command was started from (Claude Code, Copilot CLI) are removed: the
  session is a new process, not a child of that one.
- Git and GitHub credentials are removed and a per-session git config (GIT_CONFIG_COUNT) empties
  credential.helper and points every push at an invalid URL: no session can push (Must never).
"""
import json
import os
import re
import shutil
import subprocess
import sys

from common import ROOT, load_config, private_dir

PREREQUISITE = 3  # exit code (door 7)
MARK = "@@terminator-env@@"
STRIPPED = ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS", "GH_ENTERPRISE_TOKEN",
            "GITHUB_ENTERPRISE_TOKEN")
BLOCKED_PUSH = "invalid-push://terminator-blocks-push/"
# Set for its own processes by the agent CLI a command was started from (a run started from inside a Claude Code or
# Copilot CLI session, or from `terminator agent`): the session must not look like that process's child.
NESTED = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "COPILOT_LOADER_PID", "COPILOT_SUPERVISED",
          "COPILOT_RESTART_SUPERVISOR", "COPILOT_RESTART_SUPERVISOR_DIST_DIR", "COPILOT_CLI_RUN_AS_NODE",
          "COPILOT_CONNECTION_TOKEN", "COPILOT_AGENT_SESSION_ID", "COPILOT_RUN_APP", "COPILOT_DETACHED_SESSION",
          "COPILOT_DETACHED_PARENT_SESSION_ID", "COPILOT_DETACHED_PARENT_ENGAGEMENT_ID", "COPILOT_OSC7577_OWNER_PID",
          "COPILOT_CLI_DIST_DIR", "COPILOT_CLI_RESOLVED_DIST_DIR")
SECRET = re.compile(r"TOKEN|SECRET|PASSW|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIAL|_AUTH\b|^AUTH|COOKIE|SESSION_?KEY|"
                    r"CONNECTION_?STRING|_PAT\b|DSN\b|_KEY\b", re.IGNORECASE)
WITHHELD = "withheld-env.json"


def is_secret(name: str) -> bool:
    return bool(SECRET.search(name))


def withhold(env: dict, keep: set) -> dict:
    """Take the secret-looking variables out of `env` (but `keep`); return them."""
    out = {k: v for k, v in env.items() if is_secret(k) and k not in keep}
    for name in out:
        del env[name]
    return out


def save_withheld(values: dict) -> None:
    """For the eval: the session's shell runs eval.py, which puts these back for your agent (common.run_cases)."""
    path = private_dir(load_config()) / WITHHELD
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(values), encoding="utf-8")
    if os.name != "nt":
        tmp.chmod(0o600)
    os.replace(tmp, path)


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
    runtime = load_config().get("runtime") or {}
    step = (runtime.get("env_setup") or "").strip()
    if step:
        env = run_env_setup(step, env)
        original = {**original, **env}  # what env_setup set counts as yours too (a key it exports reaches the eval)
    for name in STRIPPED + NESTED:
        env.pop(name, None)
    withheld = withhold(env, set(runtime.get("pass_env") or []))
    if keep_auth:
        keep_auth(original, env)
    save_withheld({k: v for k, v in withheld.items() if k not in env})
    env.update(git_config(env), GIT_TERMINAL_PROMPT="0", OPTIMIZER_SESSION="1", PYTHONUTF8="1")
    return env
