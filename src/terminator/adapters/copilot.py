"""GitHub Copilot CLI: agents in .github/agents, the stop hook in .github/hooks/optimizer.json (a file of its own)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from terminator.adapters.base import Adapter

TOKEN_VARS = ("COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")


def signed_in(_exe: str) -> Optional[bool]:
    """Copilot CLI has no read-only status command, so look without asking it: a token in the environment, or a
    signed-in user in its config. No evidence reads as None ("not checked"), never as False."""
    if any(os.environ.get(v) for v in TOKEN_VARS):
        return True
    config = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot") / "config.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return True if data.get("logged_in_users") or data.get("last_logged_in_user") else None


def operator_command(exe: str, prompt: str, help_text: str) -> list[str]:
    """`-i`: start interactive with this first prompt; pushes stay denied."""
    return [exe, "-i", prompt, *(["--deny-tool", "shell(git push)"] if "--deny-tool" in help_text else [])]


COPILOT = Adapter(
    name="copilot",
    label="GitHub Copilot CLI",
    executable_env="COPILOT",
    executable="copilot",
    payload_dir="copilot",
    agents_dir=".github/agents",
    hook_path=".github/hooks/optimizer.json",
    default_models=("", ""),  # Copilot model ids vary by account: init asks, doctor flags the placeholders
    install_hint="npm install -g @github/copilot   (then run `copilot` once and /login)",
    signed_in_probe=signed_in,
    operator_command=operator_command,
)
