"""The agent CLI this repo uses, and everything about it the scripts need (session side of the adapters, AD-006).

`terminator init` writes `runtime.cli` in .optimizer/config.yaml. Repos set up before that (no `runtime` section)
fall back to the old guess from which agents folder exists.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from common import ROOT, load_config

SPECS = {
    "claude": {
        "label": "Claude Code CLI",
        "env": "CLAUDE",
        "executable": "claude",
        "agents_dir": ".claude/agents",
        "hook_path": ".claude/settings.json",
        "model_hint": "ids: /model in claude",
        "sign_in_fix": "run `claude` once and sign in (or set ANTHROPIC_API_KEY)",
    },
    "copilot": {
        "label": "GitHub Copilot CLI",
        "env": "COPILOT",
        "executable": "copilot",
        "agents_dir": ".github/agents",
        "hook_path": ".github/hooks/optimizer.json",
        "model_hint": "ids: /model in copilot",
        "sign_in_fix": "run `copilot` once and sign in with /login (or set COPILOT_GITHUB_TOKEN)",
    },
}
STOP_HOOK_COMMAND = "python .optimizer/scripts/ledger.py stop-event --loop-only"


def _runtime() -> str:
    try:
        name = (load_config().get("runtime") or {}).get("cli")
    except OSError:
        name = None
    if name in SPECS:
        return name
    return "claude" if (ROOT / ".claude" / "agents").exists() else "copilot"


RUNTIME = _runtime()
SPEC = SPECS[RUNTIME]
LABEL = SPEC["label"]
AGENTS_DIR = ROOT / SPEC["agents_dir"]
HOOK_PATH = ROOT / SPEC["hook_path"]
CLI = os.environ.get(SPEC["env"], SPEC["executable"])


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
    if RUNTIME == "claude":
        try:
            out = subprocess.run([CLI, "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=30, stdin=subprocess.DEVNULL).stdout
            value = json.loads(out).get("loggedIn")
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, AttributeError):
            return None
        return value if isinstance(value, bool) else None
    if any(os.environ.get(v) for v in ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")):
        return True
    config = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot") / "config.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return True if data.get("logged_in_users") or data.get("last_logged_in_user") else None
