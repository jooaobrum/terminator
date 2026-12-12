"""Rendering only: every screen of the journey (captures/ in the plan). No rule lives here."""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from terminator import __version__
from terminator.adapters import CliInfo
from terminator.core.errors import TerminatorError

console = Console(highlight=False, soft_wrap=True, width=None if sys.stdout.isatty() or os.environ.get("COLUMNS") else 110)
OK, BAD, WARN = "✓", "✗", "!"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def os_name() -> str:
    system = platform.system()
    if system == "Windows":
        build = sys.getwindowsversion().build if hasattr(sys, "getwindowsversion") else 0
        return f"Windows {'11' if build >= 22000 else platform.release()}"
    if system == "Linux":
        try:
            info = platform.freedesktop_os_release()
            return f"{info.get('NAME', 'Linux')} {info.get('VERSION_ID', '')}".strip()
        except OSError:
            return "Linux"
    return f"{system} {platform.release()}".strip()


def show_path(path: Path) -> str:
    text = str(path)
    return text + ("\\" if os.name == "nt" else "/")


def cli_line(info: CliInfo) -> Text:
    sign = {True: "signed in", False: "not signed in", None: "sign-in not checked"}[info.signed_in]
    style = "green" if info.signed_in else ("red" if info.signed_in is False else "yellow")
    return Text(f"{info.name} {info.version} ({sign})", style=style)


# --- screen 01: version ------------------------------------------------------------------------------------

def version(clis: list[CliInfo], repo: Optional[Path], harness: Optional[str], cli_label: Optional[str]) -> None:
    head = Text()
    head.append(f"terminator {__version__}", style="bold")
    head.append(f"  ·  Python {platform.python_version()}  ·  {os_name()}  ·  ", style="grey70")
    if repo is None:
        head.append("not inside a repo", style="grey70")
    elif harness is None:
        head.append(f"{repo.name}: not set up yet", style="grey70")
    else:
        head.append(f"{repo.name}: harness {harness} · {cli_label}", style="grey70")
    console.print(head)

    found = [c for c in clis if c.found]
    line = Text("agent CLIs found: ", style="grey70")
    if not found:
        line.append("none", style="red")
    for i, info in enumerate(found):
        if i:
            line.append("  ·  ", style="grey70")
        line.append_text(cli_line(info))
    console.print(line)

    if repo is None:
        step = "cd <your agent repo>; terminator init"
    elif harness is None:
        step = "terminator init"
    else:
        step = "terminator doctor"
    console.print(Text.assemble(("next: ", "grey70"), (step, "bold")))


# --- screen 03: init done ----------------------------------------------------------------------------------

def init_done(result) -> None:
    from terminator.core.repo import GITIGNORE_ENTRIES, LOCK_PATH

    a = result.adapter
    agents = sorted(Path(p).stem for p in result.written if p.startswith(a.agents_dir + "/"))
    rows = [
        (".optimizer/", "config, procedures, adapter template, hints, scripts"),
        (a.agents_dir + "/", f"{plural(len(agents), 'agent')} ({', '.join(agents)})"),
        (a.hook_path, "stop hook"),
        *[(m.path, m.describe) for m in a.merged_json if m.path != a.hook_path],
        (".gitignore", "+ " + ", ".join(GITIGNORE_ENTRIES)),
        (LOCK_PATH, f"version {result.lock.version}, {plural(len(result.lock.files), 'file')} with hashes"),
    ]
    console.print(Text.assemble((f"{OK} ", "green"), (f"writing the harness ({a.label})", "bold")))
    table = Table.grid(padding=(0, 2))
    table.add_column(no_wrap=True)
    table.add_column()
    for path, what in rows:
        table.add_row("  " + path, what)
    console.print(table)
    if result.adopted:
        console.print(Text(f"  kept yours: {', '.join(result.adopted)}", style="yellow"))
    if result.replaced:
        console.print(Text(f"  replaced (--force): {', '.join(result.replaced)}", style="yellow"))
    console.print(Text.assemble((f"{OK} ", "green"), ("private folder (outside the repo): ", "bold"),
                                (show_path(result.private.path), "cyan"), ("    test/val/guard, hashes, traces", "grey70")))
    console.print(Text.assemble((f"{OK} ", "green"), ("nothing changed outside this repo and that folder", "bold")))
    console.print()
    steps = [
        ("terminator setup", "the agent CLI wires your eval, judges and architecture doc"),
        ("terminator doctor", "every check green, with a fix for each red one"),
        ("terminator pilot", "2-3 cases, one round, in a throwaway clone"),
        ("terminator baseline", "labels, splits, frozen test set"),
        ("terminator run", None),
    ]
    grid = Table.grid(padding=(0, 2))
    grid.add_column(no_wrap=True)
    grid.add_column()
    for i, (cmd, what) in enumerate(steps, 1):
        right = Text.assemble(("+ ", "grey70"), ("terminator watch", "bold cyan"), ("  in a second terminal", "grey70")) \
            if what is None else Text(what, style="grey70")
        grid.add_row(Text.assemble((f"{i} ", "bold"), (cmd, "bold cyan")), right)
    console.print(Panel(grid, title="next", title_align="left", border_style="green"))


# --- screen 16: remove ------------------------------------------------------------------------------------

def remove_preview(total: int, preview) -> None:
    from terminator.core.repo import LOCK_PATH

    console.print(f"removes the {plural(total, 'file')} terminator init created (from {LOCK_PATH})")
    for label, paths in (("kept (edited)", preview.kept_edited), ("kept (yours)", preview.kept_yours)):
        if paths:
            console.print(Text.assemble((f"{WARN} {label}  ", "yellow"), ", ".join(paths)))
    if preview.stripped:
        console.print(Text(f"  only terminator's part is taken out of: {', '.join(preview.stripped)}", style="grey70"))
    console.print(Text("keeps: your edits listed above, your agent code, your git history", style="grey70"))


def remove_done(result) -> None:
    if result.private and not result.private_deleted:
        console.print(Text.assemble(("private folder kept: ", "grey70"), (show_path(result.private), "cyan")))
    elif result.private_deleted:
        console.print(Text.assemble(("private folder deleted: ", "grey70"), (show_path(result.private), "cyan")))
    console.print(Text.assemble((f"{OK} ", "green"), ("removed · git status shows only your own changes", "bold")))


# --- errors -----------------------------------------------------------------------------------------------

def error(exc: TerminatorError) -> None:
    console.print(Text.assemble((f"{BAD} ", "red"), (exc.message, "bold")))
    for line in exc.details:
        console.print(Text(f"  {line}", style="grey70"))
    if exc.fix:
        console.print(Text.assemble(("  → ", "yellow"), (exc.fix, "yellow")))
