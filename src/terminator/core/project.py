"""The user's project: which Python runs the harness, the agent and the judges (settled mid-build, AD-006), what
init can detect, and how a pinned script in `.optimizer/scripts/` is started."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 3.10
    tomllib = None

HARNESS_PACKAGES = ("yaml", "mlflow", "rich", "questionary")
INSTALL_FIX = "pip install pyyaml mlflow rich questionary   (or: uv add pyyaml mlflow rich questionary)"
CONFIG = ".optimizer/config.yaml"


def detect_python(root: Path) -> str:
    """The project's interpreter: its .venv, else `uv run python` when it uses uv, else python3 / python."""
    venv = Path(".venv") / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if (root / venv).exists():
        return venv.as_posix()
    if (root / "uv.lock").exists():
        return "uv run python"
    return "python3" if os.name != "nt" and shutil.which("python3") else "python"


def detect_run_command(root: Path) -> Optional[str]:
    """`python -m <module> --question {question}` from the first [project.scripts] entry, as screen 02 shows."""
    path = root / "pyproject.toml"
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    scripts = {}
    if tomllib is not None:
        try:
            scripts = tomllib.loads(text).get("project", {}).get("scripts", {})
        except tomllib.TOMLDecodeError:
            return None
    else:
        section = re.search(r"^\[project\.scripts\]\s*$(.*?)(^\[|\Z)", text, re.M | re.S)
        for m in re.finditer(r'^\s*([\w.-]+)\s*=\s*"([^"]+)"', section.group(1) if section else "", re.M):
            scripts[m.group(1)] = m.group(2)
    for target in scripts.values():
        module = str(target).split(":")[0].strip()
        if module:
            return f"python -m {module} --question {{question}}"
    return None


def detect_cases(root: Path) -> tuple[str, int]:
    """The first `*case*.jsonl` outside .optimizer/ and .git/, with its case count; else the template's default."""
    for path in sorted(root.rglob("*.jsonl")):
        rel = path.relative_to(root)
        if rel.parts[0] in (".git", ".optimizer", ".venv", "node_modules") or "case" not in path.name.lower():
            continue
        lines = [l for l in path.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
        return rel.as_posix(), len(lines)
    return ".optimizer/data/cases.jsonl", 0


def python_argv(setting: str) -> list[str]:
    return shlex.split(setting, posix=os.name != "nt") or ["python"]


def config_value(root: Path, section: str, key: str) -> str:
    """Read one string from config.yaml without needing the project's Python."""
    import yaml

    data = yaml.safe_load((root / CONFIG).read_text(encoding="utf-8")) or {}
    value = (data.get(section) or {}).get(key)
    return "" if value is None else str(value)


@dataclass(frozen=True)
class PythonCheck:
    found: bool
    executable: str = ""
    missing: tuple[str, ...] = ()


def check_python(root: Path, setting: str) -> PythonCheck:
    probe = ("import importlib.util, json, sys; print(json.dumps([sys.executable, "
             f"[m for m in {list(HARNESS_PACKAGES)!r} if importlib.util.find_spec(m) is None]]))")
    try:
        done = subprocess.run([*python_argv(setting), "-c", probe], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL)
        executable, missing = json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return PythonCheck(found=False)
    return PythonCheck(True, executable, tuple(missing))


def script_env(private_dir: Path) -> dict[str, str]:
    env = {**os.environ, "OPTIMIZER_PRIVATE_DIR": str(private_dir), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if not sys.stdout.isatty() and "COLUMNS" not in env:
        env["COLUMNS"] = "110"  # the scripts' screens render at the same width as terminator's own
    return env


STOP_GRACE_S = 30
SCRIPT_OUTPUT_TIMEOUT_S = 600  # doctor --json: the adapter's load_cases runs inside


def script_output(root: Path, private_dir: Path, args: list[str]) -> tuple[int, str]:
    """Run the pinned `.optimizer/scripts/cli.py` and keep its stdout (for `doctor --json`)."""
    setting = config_value(root, "runtime", "python") or "python"
    cmd = [*python_argv(setting), str(Path(".optimizer") / "scripts" / "cli.py"), *args]
    try:
        done = subprocess.run(cmd, cwd=root, env=script_env(private_dir), stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=SCRIPT_OUTPUT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 3, str(exc)
    return done.returncode, done.stdout


def run_script(root: Path, private_dir: Path, args: list[str]) -> int:
    """Start the repo's pinned `.optimizer/scripts/cli.py` with the project's Python, terminal attached."""
    setting = config_value(root, "runtime", "python") or "python"
    cmd = [*python_argv(setting), str(Path(".optimizer") / "scripts" / "cli.py"), *args]
    try:
        proc = subprocess.Popen(cmd, cwd=root, env=script_env(private_dir))
    except OSError as exc:
        print(f"could not start {setting!r}: {exc}", file=sys.stderr)
        return 3
    try:
        return proc.wait()
    except KeyboardInterrupt:
        # The child got the same Ctrl+C: let it record `stopped` and release its worktrees (criterion 28).
        try:
            proc.wait(timeout=STOP_GRACE_S)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            proc.kill()
            proc.wait()
        return 130


SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "worktrees", "__pycache__"}


def private_data_in_repo(root: Path) -> list[str]:
    """Legacy private data left inside the repo (criterion 25): a split folder (hashes.json beside test.jsonl)
    or a traces.db. Reported by doctor, never moved."""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        here = Path(dirpath)
        if "traces.db" in filenames:
            found.append((here / "traces.db").relative_to(root).as_posix())
        if "hashes.json" in filenames and "test.jsonl" in filenames:
            found.append(here.relative_to(root).as_posix() + "/")
    return sorted(found)
