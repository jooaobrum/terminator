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

WIDTH = None if sys.stdout.isatty() or os.environ.get("COLUMNS") else 110  # 110 columns when not a terminal

# Criterion 62: a console that cannot encode the marks, the box drawing or the logo gets ASCII instead.
ASCII = str.maketrans({"✓": "v", "✗": "x", "◉": "*", "○": "o", "·": ".", "→": ">", "…": ".", "–": "-", "━": "-",
                       "╭": "+", "╮": "+", "╰": "+", "╯": "+", "─": "-", "│": "|", "┌": "+", "┐": "+", "└": "+",
                       "┘": "+", "├": "+", "┤": "+", "┬": "+", "┴": "+", "┼": "+", "▀": " ", "▄": " ", "█": "#"})
SAMPLE = "✓✗◉·→╭─╮│╰╯▀▄"


def can_encode(encoding: Optional[str]) -> bool:
    try:
        SAMPLE.encode(encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


class AsciiStream:
    """Writes to the real stream with every mark it cannot encode turned into ASCII."""

    def __init__(self, stream) -> None:
        self.stream = stream
        self.encoding = getattr(stream, "encoding", None) or "ascii"

    def write(self, text: str) -> int:
        text = text.translate(ASCII).encode(self.encoding, "replace").decode(self.encoding)
        return self.stream.write(text)

    def flush(self) -> None:
        self.stream.flush()

    def isatty(self) -> bool:
        return self.stream.isatty()

    def fileno(self) -> int:
        return self.stream.fileno()


ascii_only = os.environ.get("TERMINATOR_ASCII") == "1" or not can_encode(getattr(sys.stdout, "encoding", None))
# legacy_windows=False: Windows 10+ consoles take ANSI, and a redirected one would otherwise draw square boxes
console = Console(highlight=False, width=WIDTH, file=AsciiStream(sys.stdout) if ascii_only else None,
                  legacy_windows=False)
if ascii_only:
    os.environ["TERMINATOR_ASCII"] = "1"  # the pinned scripts it starts draw ASCII too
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
        if harness != __version__:
            head.append("  ·  upgrade available", style="bold yellow")
    console.print(head, soft_wrap=True)

    found = [c for c in clis if c.found]
    line = Text("agent CLIs found: ", style="grey70")
    if not found:
        line.append("none", style="red")
    for i, info in enumerate(found):
        if i:
            line.append("  ·  ", style="grey70")
        line.append_text(cli_line(info))
    console.print(line, soft_wrap=True)

    if repo is None:
        step = "cd <your agent repo>; terminator init"
    elif harness is None:
        step = "terminator init"
    elif harness != __version__:
        step = "terminator upgrade"
    else:
        step = "terminator doctor"
    console.print(Text.assemble(("next: ", "grey70"), (step, "bold")))


# --- screen 03: init done ----------------------------------------------------------------------------------

AGENT_ORDER = ["optimizer", "rationalizer", "analyzer", "builder", "researcher", "trace-summarizer", "goal-tree",
               "trajectory-scorer"]  # screen 03: the order a round meets them, not the alphabet


def init_done(result) -> None:
    from terminator.core.repo import GITIGNORE_ENTRIES, LOCK_PATH

    a = result.adapter
    names = [Path(p).name.split(".")[0] for p in result.written if p.startswith(a.agents_dir + "/")]
    agents = sorted(names, key=lambda n: (AGENT_ORDER.index(n) if n in AGENT_ORDER else len(AGENT_ORDER), n))
    rows = [
        (".optimizer/", "config, procedures, adapter template, hints, scripts"),
        (a.agents_dir + "/", f"{plural(len(agents), 'agent')} ({', '.join(agents)})"),
        (a.hook_path, "stop hook"),
        *[(p.rsplit("/", 1)[0] + "/", "the terminator skill: the same steps, run from a chat")
          for p in result.written if p.endswith("/skills/terminator/SKILL.md")],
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
    line = Text.assemble((f"{OK} ", "green"), ("private folder (outside the repo): ", "bold"),
                         (show_path(result.private.path), "cyan"))
    note = Text("test/val/guard, hashes, traces" + (" · reused from your earlier init" if result.reused else ""),
                style="grey70")
    if line.cell_len + 4 + note.cell_len <= console.width:
        console.print(Text.assemble(line, "    ", note), soft_wrap=True)
    else:  # a long path: the note on its own line, never cut mid-word
        console.print(line, soft_wrap=True)
        console.print(Text.assemble("  ", note))
    console.print(Text.assemble((f"{OK} ", "green"), ("nothing changed outside this repo and that folder", "bold")))
    console.print()
    steps = [
        ("terminator setup", "your agent CLI opens here: it fixes every red check, then asks what to run"),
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
    console.print(Text.assemble(("or from a chat: ", "grey70"), ("/terminator", "bold cyan"),
                                (" in VS Code Copilot Chat, Copilot CLI or Claude Code runs the same steps with you",
                                 "grey70")))


# --- screen 16: remove ------------------------------------------------------------------------------------

def remove_preview(total: int, preview) -> None:
    from terminator.core.repo import LOCK_PATH

    console.print(f"removes the {plural(total, 'file')} terminator init created (from {LOCK_PATH})")
    for label, paths in (("kept (edited)", preview.kept_edited), ("kept (yours)", preview.kept_yours)):
        if paths:
            console.print(Text.assemble((f"{WARN} {label}  ", "yellow"), ", ".join(paths)))
    if preview.stripped:
        console.print(Text(f"  only terminator's part is taken out of: {', '.join(preview.stripped)}", style="grey70"))
    if preview.run_history:
        n = sum(1 for p in preview.run_history if not p.endswith("/"))
        console.print(Text(f"moves the run history ({plural(n, 'file')}: ledger, results, ...) to the private folder"
                           + ("; removes the rounds' worktrees (their branches stay)"
                              if ".optimizer/worktrees/" in preview.run_history else ""), style="grey70"))
    console.print(Text("keeps: your edits listed above, your agent code, your git history", style="grey70"))


def linked(private: Path, existed: bool) -> None:
    """`init` in a clone of a set-up repo: the harness is committed, only the per-clone link was missing."""
    console.print(Text.assemble((f"{OK} ", "green"), ("linked this clone to ", "bold"), (show_path(private), "cyan")),
                  soft_wrap=True)
    if existed:
        console.print(next_line("terminator run"))
    else:
        console.print(Text("  a new private folder: this clone needs its own baseline (the frozen test set stays "
                           "where it was made)", style="grey70"))
        console.print(next_line("terminator baseline"))


def next_line(step: str) -> Text:
    return Text.assemble(("next: ", "grey70"), (step, "bold"))


def upgrade_available(harness: str) -> None:
    console.print(Text.assemble(("upgrade available: ", "yellow"), (f"harness {harness} → {__version__}", "bold"),
                                ("  (terminator upgrade)", "grey70")))


def _kinds(paths: list[str]) -> str:
    kinds = []
    for word, test in (("scripts", "/scripts/"), ("procedures", "/procedures/"), ("agents", "/agents/")):
        if any(test in p for p in paths):
            kinds.append(word)
    if any(not any(t in p for t in ("/scripts/", "/procedures/", "/agents/")) for p in paths):
        kinds.append("other")
    return f" ({', '.join(kinds)})" if kinds else ""


def upgrade_done(result) -> None:
    """Screen 15: what was replaced, what was kept because you edited it, and the next step."""
    console.print(Text(f"harness {result.old_version} → {result.new_version}  ({result.adapter.label})", style="bold"))
    changed = result.updated + result.added
    n = len(changed)
    if n:
        console.print(Text.assemble((f"  {OK} updated   ", "green"), (f"{n} file{'s' * (n != 1)}{_kinds(changed)}", "")))
    else:
        console.print(Text(f"  {OK} up to date: no harness file needed a change", style="green"))
    if result.removed:
        console.print(Text(f"  {OK} removed   {', '.join(result.removed)}  (no longer part of the harness)",
                           style="green"))
    if result.kept:
        console.print(Text.assemble((f"  {WARN} kept      ", "dark_orange"),
                                    (", ".join(result.kept), ""), ("  (you edited them)", "")), soft_wrap=True)
        console.print(Text("              new versions saved next to them as *.terminator-new: compare and merge",
                           style="grey62"))
    if result.rehash_error:
        console.print(Text(f"  {BAD} protected-file hashes not refreshed: {result.rehash_error}", style="red"))
    done = "protected-file hashes refreshed · lock file updated" if result.rehashed else "lock file updated"
    console.print(Text(f"  {OK} {done}", style="green"))
    console.print(next_line("terminator doctor"))


def remove_done(result) -> None:
    if result.private and not result.private_deleted:
        console.print(Text.assemble(("private folder kept: ", "grey70"), (show_path(result.private), "cyan")), soft_wrap=True)
    elif result.private_deleted:
        console.print(Text.assemble(("private folder deleted: ", "grey70"), (show_path(result.private), "cyan")), soft_wrap=True)
    if result.history_dir is not None and not result.private_deleted:
        console.print(Text.assemble(("run history moved to: ", "grey70"), (show_path(result.history_dir), "cyan")),
                      soft_wrap=True)
    console.print(Text.assemble((f"{OK} ", "green"), ("removed · git status shows only your own changes", "bold")))
    console.print(Text.assemble(("next: ", "grey70"), ("nothing needed", "bold")))


# --- errors -----------------------------------------------------------------------------------------------

def error(exc: TerminatorError) -> None:
    console.print(Text.assemble((f"{BAD} ", "red"), (exc.message, "bold")))
    for line in exc.details:
        console.print(Text(f"  {line}", style="grey70"))
    if exc.fix:
        console.print(Text.assemble(("next: ", "grey70"), (exc.fix, "bold yellow")))


# --- banner (screens 02, 04, 05) -----------------------------------------------------------------------------

LOGO_COLORS = {"W": "#f8fafc", "g": "#cbd5e1", "x": "#334155", "k": "#0b0f17", "c": "#22d3ee"}
SKULL = [
    ".....xxxxxx.....",
    "...xxWWWWWWxx...",
    "..xWWWWWWWWWgx..",
    ".xWWWWWWWWWWWgx.",
    ".xWWWWWWWWWWWgx.",
    "xWWWWWWWWWWWWWgx",
    "xWWkkkkWWkkkkWgx",
    "xWkkkkkWWkkkkkgx",
    "xWkkckkWWkkckkgx",
    "xWWkkkkWWkkkkWgx",
    ".xWWWWWkkWWWWgx.",
    "..xxWWWkkWWWgx..",
    "...xWWWWWWWgx...",
    "...xWkWkWkWkx...",
    "...xWkWkWkWkx...",
    "....xxxxxxxx....",
]


def logo() -> Text:
    """The same pixel skull as the watch screen (two pixel rows per text line)."""
    if ascii_only:
        return Text("[ T-800 ]", style="bold cyan")
    out = Text(no_wrap=True)
    for top, bottom in zip(SKULL[0::2], SKULL[1::2]):
        for a, b in zip(top, bottom):
            ca, cb = LOGO_COLORS.get(a), LOGO_COLORS.get(b)
            if ca and cb:
                out.append("▀", style=f"{ca} on {cb}")
            elif ca or cb:
                out.append("▀" if ca else "▄", style=ca or cb)
            else:
                out.append(" ")
        out.append("\n")
    out.rstrip()
    return out


def banner(label: str, repo: Optional[Path], run: str, command: str) -> Panel:
    info = Table.grid(padding=(0, 1))
    info.add_column(style="grey62")
    info.add_column()
    info.add_row("", Text.assemble(("terminator", "bold white"), (f"  agent optimizer · {label}", "grey62")))
    info.add_row("", Text("improves your agent one round at a time: diagnose, propose, build, prove", style="italic grey70"))
    info.add_row("repo", Text(str(repo) if repo else "not inside a repo", style="cyan", no_wrap=True, overflow="ellipsis"))
    info.add_row("run", Text(run))
    info.add_row("", Text(command, style="bold dark_orange"))
    grid = Table.grid(padding=(0, 3))
    grid.add_column()
    grid.add_column()
    grid.add_row(logo(), info)
    return Panel(grid, border_style="cyan")


def agent_opening(label: str, repo: Path, harness: str) -> None:
    console.print(banner(label, repo, f"harness {harness}", "agent"))
    console.print(Text(f"opening {label} as the harness operator: it checks, fixes what it can, asks you, and runs "
                       "the step you choose · leave it with /exit", style="grey70"))


# --- doctor before the project's Python can take over (screen 04 layout) ------------------------------------

MARKS = {"ok": ("✓", "bold green"), "warn": ("!", "bold yellow"), "fail": ("✗", "bold red")}


def doctor(label: str, repo: Optional[Path], run: str, rows: list[tuple[str, str, str, str]], next_step: str) -> None:
    from rich.console import Group

    console.print(banner(label, repo, run, "doctor"))
    lines = []
    for status, item, detail, fix in rows:
        mark, style = MARKS[status]
        line = Text.assemble((mark, style), " ", (f"{item:<40}", "bold"), (detail, "grey70"))
        line.no_wrap, line.overflow = True, "ellipsis"
        lines.append(line)
        if status != "ok" and fix:
            lines.append(Text(f"   → {fix}", style="yellow" if status == "warn" else "bold yellow"))
    console.print(Panel(Group(*lines), title="checks", title_align="left", border_style="grey50"))
    console.print(Panel(Text(next_step, style="bold green"), title="next", title_align="left", border_style="green"))
