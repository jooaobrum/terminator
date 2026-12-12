"""Criterion 66: captures of the real tool, screen by screen, for docs/ui/.

Runs the installed `terminator` in a pseudo-terminal of 110 columns, on the sample agent in tests/toyproject, with
the scripted stand-in CLIs on PATH, and saves what the terminal shows as SVG and PNG. Only the screens that need no
agent session are made here; the loop screens (07-13) need a signed-in CLI and are owner-run.

    uv pip install pyte          # the terminal emulator; playwright with its browser for the PNGs
    python tools/capture_ui.py docs/ui/ubuntu

POSIX only (a pseudo-terminal).
"""

from __future__ import annotations

import io
import os
import platform
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pyte
from rich.console import Console
from rich.text import Text

HERE = Path(__file__).resolve().parents[1]
TOY = HERE / "tests" / "toyproject"
STANDINS = HERE / "tests" / "standins"
COLS = 110
PY = sys.executable

NAMES = {"black": "black", "red": "red", "green": "green", "brown": "yellow", "yellow": "yellow", "blue": "blue",
         "magenta": "magenta", "cyan": "cyan", "white": "white", "brightblack": "bright_black",
         "brightred": "bright_red", "brightgreen": "bright_green", "brightbrown": "bright_yellow",
         "brightyellow": "bright_yellow", "brightblue": "bright_blue", "brightmagenta": "bright_magenta",
         "brightcyan": "bright_cyan", "brightwhite": "bright_white"}


def colour(value: str):
    if value == "default":
        return None
    if value in NAMES:
        return NAMES[value]
    if len(value) == 6 and all(c in "0123456789abcdefABCDEF" for c in value):
        return f"#{value}"
    return None


class Term:
    """One command in a pseudo-terminal; keys sent when a text shows up; the screen kept as pyte draws it."""

    def __init__(self, argv: list[str], cwd: Path, env: dict, rows: int = 200):
        self.screen = pyte.Screen(COLS, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.main, child = pty.openpty()
        import fcntl
        import struct
        import termios

        fcntl.ioctl(child, termios.TIOCSWINSZ, struct.pack("HHHH", 50, COLS, 0, 0))
        self.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=child, stdout=child, stderr=child,
                                     start_new_session=True)
        os.close(child)

    def pump(self, seconds: float = 0.2) -> None:
        end = time.time() + seconds
        while time.time() < end:
            ready, _, _ = select.select([self.main], [], [], 0.05)
            if ready:
                try:
                    data = os.read(self.main, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.stream.feed(data)
                if b"\x1b[6n" in data:  # prompt_toolkit asks where the cursor is
                    os.write(self.main, f"\x1b[{self.screen.cursor.y + 1};{self.screen.cursor.x + 1}R".encode())

    def text(self) -> str:
        return "\n".join(self.screen.display)

    def wait_for(self, needle: str, timeout: float = 120) -> None:
        end = time.time() + timeout
        while needle not in self.text():
            if time.time() > end:
                raise TimeoutError(f"{needle!r} never showed:\n{self.text()}")
            self.pump(0.2)
        self.pump(0.4)

    def send(self, keys: str) -> None:
        os.write(self.main, keys.encode("utf-8"))
        self.pump(0.6)

    def finish(self, timeout: float = 600) -> int:
        end = time.time() + timeout
        while self.proc.poll() is None and time.time() < end:
            self.pump(0.2)
        self.pump(0.5)
        return self.proc.wait(timeout=5)

    def rich(self, prompt: str) -> Text:
        """The screen as rich Text, the command line on top, trailing blank rows gone."""
        rows = []
        for y in range(self.screen.lines):
            line = Text()
            for x in range(COLS):
                ch = self.screen.buffer[y][x]
                style = " ".join(filter(None, ["bold" if ch.bold else "", "italic" if ch.italics else "",
                                               colour(ch.fg) or "", f"on {colour(ch.bg)}" if colour(ch.bg) else ""]))
                line.append(ch.data, style=style or None)
            line.rstrip()
            rows.append(line)
        while rows and not rows[-1].plain.strip():
            rows.pop()
        out = Text.assemble(("$ ", "bold cyan"), (prompt, "bold"), "\n")
        for i, row in enumerate(rows):
            out.append(row)
            if i < len(rows) - 1:
                out.append("\n")
        return out


def save(text: Text, out: Path, name: str, title: str) -> None:
    console = Console(record=True, width=COLS + 2, file=io.StringIO(), force_terminal=True, color_system="truecolor")
    console.print(text, soft_wrap=True)
    svg = out / f"{name}.svg"
    svg.write_text(console.export_svg(title=title), encoding="utf-8")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(device_scale_factor=2)
            page.goto(svg.as_uri())
            page.locator("svg").screenshot(path=str(out / f"{name}.png"))
            browser.close()
    except ImportError:  # the Node build of playwright, where the Python one is not installed
        script = ("const {chromium} = require('playwright');(async () => {const b = await chromium.launch();"
                  "const p = await b.newPage({deviceScaleFactor: 2});await p.goto(process.argv[1]);"
                  "await p.locator('svg').screenshot({path: process.argv[2]});await b.close();})();")
        done = subprocess.run(["node", "-e", script, svg.as_uri(), str(out / f"{name}.png")], capture_output=True,
                              text=True)
        if done.returncode != 0:
            print(f"  {name}: SVG only ({(done.stderr.strip().splitlines() or ['no playwright'])[-1]})")
    print(f"  {name}")


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/ui/ubuntu").resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        release = platform.freedesktop_os_release()
        os_name = f"{release.get('NAME', 'Linux')} {release.get('VERSION_ID', '')}".strip()
    except (AttributeError, OSError):
        os_name = platform.system()
    tmp = Path(tempfile.mkdtemp(prefix="terminator-ui-"))
    home = tmp / "home"
    home.mkdir()
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    for name in ("claude", "copilot"):
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{PY}" "{STANDINS / (name + ".py")}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
    env = {**os.environ, "HOME": str(home), "TERMINATOR_HOME": str(home / ".terminator"), "TERM": "xterm-256color",
           "COLUMNS": str(COLS), "PATH": f"{bin_dir}{os.pathsep}{Path(PY).parent}{os.pathsep}{os.environ['PATH']}",
           "MLFLOW_DISABLE_TELEMETRY": "true", "DO_NOT_TRACK": "true", "MLFLOW_DISABLE_AGENT_HINT": "1"}
    for var in ("CLAUDE", "COPILOT", "STANDIN_MODE", "OPTIMIZER_PRIVATE_DIR"):
        env.pop(var, None)

    def repo(name: str) -> Path:
        path = tmp / name
        shutil.copytree(TOY, path, ignore=shutil.ignore_patterns("adapter.py", "__pycache__"))
        for args in (["init", "-q"], ["config", "user.email", "you@example.com"], ["config", "user.name", "you"],
                     ["add", "-A"], ["commit", "-qm", "my agent"]):
            subprocess.run(["git", *args], cwd=path, check=True)
        return path

    def shot(name: str, cwd: Path, args: list[str], title: str, keys: list[tuple[str, str]] = (),
             stop_before_last: bool = False) -> int:
        term = Term([PY, "-m", "terminator", *args], cwd, env)
        for i, (needle, key) in enumerate(keys):
            term.wait_for(needle)
            if stop_before_last and i == len(keys) - 1:
                save(term.rich(f"terminator {' '.join(args)}"), out, name, f"real · {title} · {os_name}")
                term.send("\x03")
                term.finish()
                return 130
            term.send(key)
        code = term.finish()
        save(term.rich(f"terminator {' '.join(args)}"), out, name, f"real · {title} · {os_name}")
        return code

    enter = "\r"
    print(f"captures in {out}")
    shot("01_version", tmp, ["version"], "terminator version")
    asked = repo("shop-agent-questions")
    shot("02_init_questions", asked, ["init"], "terminator init · questions by selection",
         keys=[("Which agent CLI", enter), ("Strong model", enter), ("Cheap model", enter), ("run one case", enter),
               ("eval cases", enter), ("before each session", "")], stop_before_last=True)
    shop = repo("shop-agent")
    shot("03_init_done", shop, ["init", "--yes", "--cli", "claude", "--python", PY, "--cases", "cases.jsonl"],
         "terminator init --yes")
    shot("04_doctor_problems", shop, ["doctor"], "terminator doctor · problems with fixes")
    shutil.copy(TOY / "adapter.py", shop / ".optimizer" / "adapter.py")
    with (shop / ".optimizer" / "hints.md").open("a", encoding="utf-8") as f:
        f.write("- H1: users also say 'added to' for a sum\n")
    subprocess.run([PY, "-m", "terminator", "architecture"], cwd=shop, env=env, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=shop, check=True)
    subprocess.run(["git", "commit", "-qm", "harness"], cwd=shop, check=True)
    shot("05_doctor_green", shop, ["doctor"], "terminator doctor · after setup")
    shot("06_baseline", shop, ["baseline"], "terminator baseline")
    shot("14_status_json", shop, ["status", "--json"], "terminator status --json")
    shot("15_upgrade", shop, ["upgrade"], "terminator upgrade")
    shot("16_remove", shop, ["remove"], "terminator remove",
         keys=[("Also delete the private folder", ""), ("Also delete the private folder", enter)])
    left = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=shop, capture_output=True,
                          text=True).stdout
    print("  git status after remove:", left.strip() or "clean")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
