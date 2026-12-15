"""Small shared helpers: config, JSONL files, hashing, paths and the case runner.

Every script in this folder imports from here, so the rules (where files live,
how a case is run and retried) are written once.
"""
import hashlib
import json
import os
import math
import random
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import yaml

if os.name == "nt" and "core.longpaths" not in os.environ.get("GIT_CONFIG_PARAMETERS", ""):
    # A round's worktree lives inside the repo (.optimizer/worktrees/<cid>/), which pushes the harness's deeper
    # files past Windows' 260-character limit: every git these scripts start (sessions included) takes long paths.
    os.environ["GIT_CONFIG_PARAMETERS"] = " ".join(
        filter(None, [os.environ.get("GIT_CONFIG_PARAMETERS", ""), "'core.longpaths=true'"]))

ROOT = Path(__file__).resolve().parents[2]          # repository root
OPT = ROOT / ".optimizer"
LEDGER_DIR = OPT / "ledger"
CANDIDATES_DIR = LEDGER_DIR / "candidates"
STATE_FILE = LEDGER_DIR / "state.yaml"
RESULTS_DIR = OPT / "results"
WORKTREES_DIR = OPT / "worktrees"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config() -> dict:
    return yaml.safe_load((OPT / "config.yaml").read_text(encoding="utf-8"))


def private_dir(cfg: dict) -> Path:
    """Set by `terminator` for every command (OPTIMIZER_PRIVATE_DIR). Run by hand (`ledger.py rehash`, the stop hook
    of a session terminator did not start), the clone's repo id names it: $TERMINATOR_HOME or ~/.terminator, then
    the id. The config value is the legacy fallback."""
    env = os.environ.get("OPTIMIZER_PRIVATE_DIR")
    if env:
        return Path(env).resolve()
    repo_id = OPT / ".bin" / "repo-id"
    if repo_id.exists() and repo_id.read_text(encoding="utf-8").strip():
        base = os.environ.get("TERMINATOR_HOME") or str(Path.home() / ".terminator")
        return (Path(base).expanduser() / repo_id.read_text(encoding="utf-8").strip()).resolve()
    return (ROOT / cfg["paths"]["private_dir"]).resolve()


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def append_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


LOCK_FILE = OPT / "terminator.lock"
# Harness files the loop or the human is meant to write: listed in the lock, but not guarded.
WRITTEN_BY_THE_LOOP = (".optimizer/lessons/", ".optimizer/hints.md", ".optimizer/architecture.md")
TEST_SET_CHANGED = 4  # exit code (door 7): a guard stopped the run


def lock_listed() -> list:
    """The repo-relative paths `terminator init` wrote (.optimizer/terminator.lock), the lock itself included."""
    try:
        files = json.loads(LOCK_FILE.read_text(encoding="utf-8")).get("files", [])
    except (OSError, ValueError):
        return []
    paths = {f["path"] for f in files if isinstance(f, dict) and f.get("path")} | {".optimizer/terminator.lock"}
    return sorted(p for p in paths if not any(p == w.rstrip("/") or p.startswith(w) for w in WRITTEN_BY_THE_LOOP))


def guarded_paths(cfg: dict) -> list:
    """Every path the guard watches: the configured protected paths and every lock-listed file (criterion 31)."""
    return list(dict.fromkeys(list(cfg["protected_paths"]) + lock_listed()))


def deny_paths(cfg: dict, root: Path = ROOT) -> list:
    """guarded_paths for the sessions' deny rules, short enough for a command line (cmd.exe stops at 8191
    characters): lock-listed files collapse into their highest folder that holds only lock-listed files and
    nothing the loop writes. A folder that also holds the user's files keeps one rule per file."""
    listed = set(lock_listed())

    def all_ours(folder: str) -> bool:
        if any(w.startswith(folder) or folder.startswith(w) for w in WRITTEN_BY_THE_LOOP):
            return False
        files = [f for f in (root / folder).rglob("*") if f.is_file() and "__pycache__" not in f.parts]
        return bool(files) and all(f.relative_to(root).as_posix() in listed for f in files)

    out = []
    for p in guarded_paths(cfg):
        parts = p.rstrip("/").split("/")
        folder = next((f for f in ("/".join(parts[:k]) + "/" for k in range(1, len(parts))) if all_ours(f)), None)
        out.append(folder or p)
    return list(dict.fromkeys(out))


def sha256_protected(cfg: dict, root: Path = ROOT) -> dict:
    """Hash every guarded file (relative path -> sha256)."""
    hashes = {}
    for entry in guarded_paths(cfg):
        target = root / entry
        files = sorted(p for p in target.rglob("*") if p.is_file()) if target.is_dir() else [target]
        for f in files:
            if f.exists() and "__pycache__" not in f.parts:
                hashes[str(f.relative_to(root)).replace("\\", "/")] = sha256_file(f)
    return hashes


def guarded_changes(cfg: dict, stored: dict, root: Path = ROOT) -> list:
    """Guarded paths whose hash differs from the stored ones. A baseline recorded before lock-listed files were
    guarded (no lock entry stored) is compared on the configured protected paths only."""
    current = sha256_protected(cfg, root)
    if ".optimizer/terminator.lock" not in stored:
        prefixes = [p.rstrip("/") for p in cfg["protected_paths"]]
        current = {k: v for k, v in current.items() if any(k == p or k.startswith(p + "/") for p in prefixes)}
    return sorted(k for k in set(stored) | set(current) if stored.get(k) != current.get(k))


def git(*args, cwd: Path = ROOT) -> str:
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout.strip()


def load_split(cfg: dict, split: str) -> list:
    """Load a split and check its hash. train lives in the repo; val/guard/test are private."""
    if split == "train":
        return read_jsonl(OPT / "data" / "train.jsonl")
    pdir = private_dir(cfg)
    path = pdir / f"{split}.jsonl"
    hashes = json.loads((pdir / "hashes.json").read_text(encoding="utf-8"))
    if sha256_file(path) != hashes[f"{split}.jsonl"]:
        print(f"{split} set changed: {path} no longer matches the hash recorded at baseline. Stop.", file=sys.stderr)
        sys.exit(TEST_SET_CHANGED)
    return read_jsonl(path)


def test_set_changed(cfg: dict) -> bool:
    """True when a frozen test set exists and its bytes differ from the hash recorded at baseline (criterion 33)."""
    pdir = private_dir(cfg)
    try:
        recorded = json.loads((pdir / "hashes.json").read_text(encoding="utf-8")).get("test.jsonl")
    except (OSError, ValueError):
        return False
    path = pdir / "test.jsonl"
    return bool(recorded) and (not path.exists() or sha256_file(path) != recorded)


def trace_store_uri(cfg: dict) -> str:
    """Where the target agent writes its traces: inside the private dir, because a trace holds the question
    and the answer. Only trace_view.py reads it, and only for train and review runs."""
    return f"sqlite:///{(private_dir(cfg) / 'traces.db').as_posix()}"


# Criterion 62: the ASCII form of every mark, for a console that cannot encode them (terminator sets
# TERMINATOR_ASCII=1 for the scripts it starts when its own console needed it).
ASCII = str.maketrans({"✓": "v", "✗": "x", "◉": "*", "○": "o", "·": ".", "█": "#", "░": "-", "→": ">", "▲": "^",
                       "▼": "v", "■": "=", "●": "*", "…": ".", "≥": ">", "≤": "<", "–": "-", "▁": ".", "▂": ".",
                       "▃": ":", "▄": ":", "▅": "=", "▆": "=", "▇": "#", "▀": " ", "╭": "+", "╮": "+", "╰": "+",
                       "╯": "+", "─": "-", "│": "|", "━": "-", "┌": "+", "┐": "+", "└": "+", "┘": "+", "├": "+",
                       "┤": "+", "┬": "+", "┴": "+", "┼": "+"})


def ascii_wanted() -> bool:
    return os.environ.get("TERMINATOR_ASCII") == "1"


def plain(text: str) -> str:
    """Text for print(): the marks turned into ASCII when the console needs it."""
    return text.translate(ASCII) if ascii_wanted() else text


def progress_line(done: int, total: int, started: float, width: int = 32) -> str:
    """Screen 06: `running ████░░ 120/120 runs · 14 min`."""
    filled = round(width * done / total) if total else width
    minutes = int((time.time() - started) // 60)
    return plain(f"  running  {'█' * filled}{'░' * (width - filled)}  {done}/{total} runs \u00b7 {minutes} min")


def restore_withheld_env(cfg: dict) -> None:
    """In an agent session the secrets of your shell were held back (session_env.py): your agent and judges get
    them again here, without the session ever holding them. Variables already set win."""
    if os.environ.get("OPTIMIZER_SESSION") != "1":
        return
    path = private_dir(cfg) / "withheld-env.json"
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for name, value in values.items():
        os.environ.setdefault(name, value)


def run_cases(cfg: dict, jobs: list, progress: bool = False) -> list:
    """Run (candidate_id, agent_root, case, run_idx) jobs in parallel through adapter.run_case.

    With `progress`, one progress line replaces the line per run (redrawn in place on a terminal).
    Exceptions are retried with exponential backoff. A case that still errors is counted
    as a failure (passed=False) with the error recorded, never dropped.
    """
    restore_withheld_env(cfg)
    sys.path.insert(0, str(OPT))
    import adapter  # the user's adapter, protected from the optimizer

    ecfg = cfg["eval"]
    os.environ["OPTIMIZER_TRACE_URI"] = trace_store_uri(cfg)  # the adapter points the agent's tracing here

    def run_one(cid, agent_root, case, run_idx):
        started = time.time()
        error = None
        for attempt in range(ecfg["retries"] + 1):
            try:
                out = adapter.run_case(case, Path(agent_root), ecfg["timeout_s"])
                break
            except Exception as exc:  # noqa: BLE001 - any failure is recorded, not hidden
                error = f"{type(exc).__name__}: {exc}"
                if attempt < ecfg["retries"]:
                    time.sleep(ecfg["backoff_s"] * (2 ** attempt))
        else:
            out = {"verdict": "ERROR", "passed": False, "guidelines_ok": False}
        return {
            "candidate": cid,
            "id": case["id"],
            "run_idx": run_idx,
            "verdict": out.get("verdict"),
            "passed": bool(out.get("passed")),
            "guidelines_ok": bool(out.get("guidelines_ok")),
            "answer": out.get("answer"),
            "trace_id": out.get("trace_id"),
            "judge_notes": out.get("judge_notes"),
            "error": error if out.get("verdict") == "ERROR" else None,
            "latency_s": round(time.time() - started, 1),
            "at": now(),
        }

    results, started = [], time.time()
    with ThreadPoolExecutor(max_workers=ecfg["max_workers"]) as pool:
        futures = [pool.submit(run_one, *job) for job in jobs]
        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            if progress:
                if sys.stdout.isatty():
                    print("\r" + progress_line(len(results), len(jobs), started), end="", flush=True)
                continue
            mark = "PASS" if r["passed"] else ("ERROR" if r["error"] else "fail")
            print(f"  {r['candidate']} {r['id']} run{r['run_idx']}: {mark}", flush=True)
    if progress:
        print(("\r" if sys.stdout.isatty() else "") + progress_line(len(results), len(jobs), started), flush=True)
    return results


def log_mlflow(cfg: dict, run_name: str, params: dict, rows: list, artifact_rows: list | None = None):
    """Log one evaluation to the local MLflow store. Returns the run id (or None if MLflow fails)."""
    try:
        import logging

        os.environ.setdefault("MLFLOW_LOGGING_LEVEL", "WARNING")  # read when mlflow configures its loggers
        import mlflow

        for name in ("mlflow", "alembic"):  # their INFO lines (store creation, hints) are not part of any screen;
            logging.getLogger(name).setLevel(logging.WARNING)  # after the import, which sets its own level

        mlflow.set_tracking_uri(cfg["paths"]["mlflow_tracking_uri"])
        mlflow.set_experiment(cfg["paths"]["mlflow_experiment"])
        with mlflow.start_run(run_name=run_name) as run:
            mlflow.log_params(params)
            n = len(rows)
            if n:
                mlflow.log_metric("pass_rate", sum(r["passed"] for r in rows) / n)
                mlflow.log_metric("guidelines_rate", sum(r["guidelines_ok"] for r in rows) / n)
                mlflow.log_metric("errors", sum(1 for r in rows if r["error"]))
                mlflow.log_metric("n", n)
            if artifact_rows is not None:
                mlflow.log_text("".join(json.dumps(r) + "\n" for r in artifact_rows), "results.jsonl")
            return run.info.run_id
    except Exception as exc:  # noqa: BLE001 - MLflow problems must not stop the loop
        print(f"  (MLflow logging skipped: {exc})")
        return None


def redact(row: dict) -> dict:
    """What the optimizer may see for val/guard: pass/fail only, no answer, no judge notes."""
    return {k: row[k] for k in ("candidate", "id", "run_idx", "passed", "guidelines_ok", "error", "at")}


def stratified_sample(rows: list, key, size: int, seed: int) -> list:
    """Pick `size` rows keeping the proportion of each group given by key(row)."""
    rng = random.Random(seed)
    groups = {}
    for r in rows:
        groups.setdefault(key(r), []).append(r)
    picked = []
    total = len(rows)
    for _, members in sorted(groups.items()):
        rng.shuffle(members)
        picked += members[: math.floor(len(members) * size / total)]
    leftovers = [r for r in rows if r not in picked]
    rng.shuffle(leftovers)
    picked += leftovers[: size - len(picked)]
    return picked
