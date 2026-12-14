"""What every agent-CLI adapter provides. The shared core only talks to this."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Optional

# The stop hook is the legacy one, unchanged (plan door 6): it runs the repo's pinned ledger.py, and it only
# acts in sessions the loop started (OPTIMIZER_SESSION=1), so a teammate's own session is untouched.
STOP_HOOK_COMMAND = "python .optimizer/scripts/ledger.py stop-event --loop-only"


@dataclass(frozen=True)
class CliInfo:
    """What `version` and `init` show about one agent CLI on this machine."""

    name: str
    label: str
    found: bool
    version: str = ""
    signed_in: Optional[bool] = None  # None: the CLI cannot be asked without side effects


@dataclass(frozen=True)
class MergedJson:
    """A JSON file the user may already own, where terminator adds exactly one entry."""

    path: str  # repo-relative, "/"-separated
    add: Callable[[dict], dict]  # returns a new document with terminator's entry added (idempotent)
    strip: Callable[[dict], dict]  # returns a new document without terminator's entry
    describe: str  # what the entry is, for the init screen


@dataclass(frozen=True)
class Adapter:
    name: str  # "claude" / "copilot": the value in the lock and on the command line
    label: str  # "Claude Code CLI"
    executable_env: str  # env var that overrides the executable (legacy: CLAUDE / COPILOT)
    executable: str  # default executable name on PATH
    payload_dir: str  # folder under terminator/payload with this CLI's own files
    agents_dir: str  # repo-relative folder of the 8 agents
    hook_path: str  # repo-relative file that holds the stop hook
    default_models: tuple[str, str]  # (strong, cheap); "" keeps the placeholder
    install_hint: str  # one line that installs this CLI
    merged_json: tuple[MergedJson, ...] = field(default_factory=tuple)
    signed_in_probe: Callable[[str], Optional[bool]] = lambda exe: None
    model_choices: tuple[str, ...] = ()  # offered by selection in `init`; ids that vary by account are typed
    # (exe, prompt, help text) -> the interactive session `terminator agent` opens; options the version lacks are skipped
    operator_command: Callable[[str, str, str], list[str]] = lambda exe, prompt, help_text: [exe, prompt]

    def executable_path(self) -> Optional[str]:
        return shutil.which(os.environ.get(self.executable_env, self.executable))

    def info(self) -> CliInfo:
        exe = self.executable_path()
        if not exe:
            return CliInfo(self.name, self.label, found=False)
        return CliInfo(self.name, self.label, found=True, version=_version(exe), signed_in=self.signed_in_probe(exe))


def run_quiet(cmd: list[str], timeout: float = 15) -> tuple[int, str]:
    """Run a read-only CLI query. Never raises: a CLI that hangs or crashes reads as 'unknown'."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL)
        return done.returncode, (done.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _version(exe: str) -> str:
    code, out = run_quiet([exe, "--version"])
    if code != 0 or not out:
        return ""
    # "2.1.346 (Claude Code)" / "GitHub Copilot CLI 1.0.125." -> the first token that looks like a version
    for token in out.splitlines()[0].replace("(", " ").split():
        token = token.rstrip(".")
        if token[:1].isdigit() and "." in token:
            return token
    return out.splitlines()[0]
