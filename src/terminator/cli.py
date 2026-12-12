"""`terminator` - the one command. Parses flags, asks by selection, and hands on to terminator.core."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from terminator import __version__, ui
from terminator.adapters import ADAPTERS, get
from terminator.core import install
from terminator.core import lock as lockmod
from terminator.core.errors import OK, USAGE, TerminatorError
from terminator.core.repo import find_root, require_private, require_root


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _select(question: str, choices: list[tuple[str, str]], default: str) -> str:
    """Arrow keys and Enter (questionary). Returns the chosen value."""
    import questionary

    answer = questionary.select(
        question, choices=[questionary.Choice(title, value=value) for title, value in choices], default=default,
    ).ask()
    if answer is None:  # Ctrl+C
        raise KeyboardInterrupt
    return answer


def cmd_version(_args) -> int:
    root = find_root(Path.cwd())
    lock = lockmod.read(root) if root else None
    if lock is not None:
        require_private(root)  # a set-up clone without its repo id must relink first (criterion 10a)
    label = ADAPTERS[lock.cli].label if lock and lock.cli in ADAPTERS else (lock.cli if lock else None)
    ui.version([a.info() for a in ADAPTERS.values()], root, lock.version if lock else None, label)
    return OK


def cmd_init(args) -> int:
    root = require_root(Path.cwd())
    if args.relink:
        private = install.relink(root, args.relink)
        ui.console.print(f"linked to {ui.show_path(private.path)}")
        return OK
    cli: Optional[str] = args.cli
    if cli is None:
        if args.yes or not _interactive():
            raise TerminatorError("no TTY - pass --yes and the options", USAGE,
                                  fix="terminator init --yes --cli claude|copilot")
        raise TerminatorError("guided init is not available yet - pass --cli", USAGE,
                              fix="terminator init --yes --cli claude|copilot")
    opts = install.InitOptions(cli=cli, strong_model=args.strong_model or "", cheap_model=args.cheap_model or "",
                               cases=args.cases or "", force=args.force, adopt=args.adopt)
    ui.init_done(install.init(root, get(cli), opts))
    return OK


def cmd_remove(args) -> int:
    root = require_root(Path.cwd())
    preview = install.remove(root, purge_private=False, dry_run=True)
    total = len(lockmod.require(root).files)
    ui.remove_preview(total, preview)
    purge = args.purge_private
    if not purge and not args.yes:
        if not _interactive():
            raise TerminatorError("no TTY - pass --yes (keeps the private folder) or --purge-private", USAGE,
                                  fix="terminator remove --yes")
        if preview.private is not None:
            ui.console.print()
            purge = _select("Also delete the private folder (test/val/guard, traces)?",
                            [("No, keep it  you can init again later and reuse the frozen test set", "keep"),
                             (f"Yes, delete {ui.show_path(preview.private)}", "delete")], "keep") == "delete"
    ui.remove_done(install.remove(root, purge_private=purge))
    return OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="terminator",
                                     description="Improves your agent one round at a time: diagnose, propose, build, prove.")
    parser.add_argument("--version", action="version", version=f"terminator {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="<command>")

    sub.add_parser("version", help="tool version, agent CLIs found, and this repo's harness").set_defaults(func=cmd_version)

    p = sub.add_parser("init", help="write the harness into this repo")
    p.add_argument("--yes", action="store_true", help="no prompts: take the options given and the defaults")
    p.add_argument("--cli", choices=sorted(ADAPTERS), help="the agent CLI that runs the optimizer")
    p.add_argument("--strong-model", help="model for optimizer, builder, analyzer")
    p.add_argument("--cheap-model", help="model for trace summaries and scoring")
    p.add_argument("--cases", help="your eval cases file, repo-relative (default .optimizer/data/cases.jsonl)")
    p.add_argument("--adopt", action="store_true", help="keep harness files already in the repo, as yours")
    p.add_argument("--force", action="store_true", help="replace harness files already in the repo")
    p.add_argument("--relink", metavar="ID", help="link this clone to an existing private folder")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("remove", help="delete what init wrote; your own files stay")
    p.add_argument("--yes", action="store_true", help="no prompts; keeps the private folder")
    p.add_argument("--purge-private", action="store_true", help="also delete the private folder")
    p.set_defaults(func=cmd_remove)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return OK
    try:
        return args.func(args)
    except TerminatorError as exc:
        ui.error(exc)
        return exc.code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
