"""Claude Code CLI: agents in .claude/agents, the stop hook in .claude/settings.json."""

from __future__ import annotations

import copy
import json
from typing import Optional

from terminator.adapters.base import STOP_HOOK_COMMAND, Adapter, MergedJson, run_quiet

SETTINGS = ".claude/settings.json"


def _is_ours(group: dict) -> bool:
    return any(h.get("command") == STOP_HOOK_COMMAND for h in group.get("hooks", []) if isinstance(h, dict))


def add_stop_hook(doc: dict) -> dict:
    doc = copy.deepcopy(doc)
    stop = doc.setdefault("hooks", {}).setdefault("Stop", [])
    if not any(_is_ours(g) for g in stop if isinstance(g, dict)):
        stop.append({"hooks": [{"type": "command", "command": STOP_HOOK_COMMAND, "timeout": 30}]})
    return doc


def strip_stop_hook(doc: dict) -> dict:
    doc = copy.deepcopy(doc)
    hooks = doc.get("hooks")
    if not isinstance(hooks, dict) or not isinstance(hooks.get("Stop"), list):
        return doc
    hooks["Stop"] = [g for g in hooks["Stop"] if not (isinstance(g, dict) and _is_ours(g))]
    if not hooks["Stop"]:
        del hooks["Stop"]
    if not hooks:
        del doc["hooks"]
    return doc


def signed_in(exe: str) -> Optional[bool]:
    """`claude auth status` prints JSON with loggedIn; it only reads (legacy cli.py used the same check)."""
    code, out = run_quiet([exe, "auth", "status"])
    try:
        value = json.loads(out).get("loggedIn")
    except (json.JSONDecodeError, AttributeError):
        return None
    return value if isinstance(value, bool) else None


def operator_command(exe: str, prompt: str, help_text: str) -> list[str]:
    """Interactive, the person at the keyboard answers the CLI's own permission prompts; pushes stay denied.
    The prompt goes first: --disallowedTools takes every value after it."""
    return [exe, prompt, *(["--disallowedTools", "Bash(git push:*)"] if "--disallowedTools" in help_text else [])]


CLAUDE = Adapter(
    name="claude",
    label="Claude Code CLI",
    executable_env="CLAUDE",
    executable="claude",
    payload_dir="claude",
    agents_dir=".claude/agents",
    hook_path=SETTINGS,
    default_models=("opus", "haiku"),
    install_hint="npm install -g @anthropic-ai/claude-code   (then run `claude` once to sign in)",
    merged_json=(MergedJson(SETTINGS, add_stop_hook, strip_stop_hook, "stop hook"),),
    signed_in_probe=signed_in,
    model_choices=("opus", "sonnet", "haiku"),
    operator_command=operator_command,
)
