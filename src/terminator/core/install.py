"""`init`, `remove` and `init --relink`: which files change, decided against the lock and the hashes."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from terminator import __version__
from terminator.adapters import Adapter
from terminator.core import lock as lockmod
from terminator.core import payload
from terminator.core.errors import USAGE, TerminatorError
from terminator.core.fs import Fs
from terminator.core.project import detect_python
from terminator.core.lock import ADOPTED, MERGED, OWNED, Entry, Lock, file_sha, sha256
from terminator.core.repo import (GITIGNORE_ENTRIES, LOCK_PATH, REPO_ID_PATH, Private, check_outside,
                                  folders_for_root, home, new_repo_id, private_for, require_private)

GITIGNORE = ".gitignore"
BLOCK_START, BLOCK_END = "# >>> terminator", "# <<< terminator"


@dataclass
class InitOptions:
    cli: str
    strong_model: str = ""
    cheap_model: str = ""
    cases: str = ""
    python: str = ""  # how to start the project's Python; "" = detect
    env_setup: str = ""
    run_cmd: str = ""  # how to run one case, with {question}; "" = keep the template for `terminator setup`
    force: bool = False
    adopt: bool = False


@dataclass
class InitResult:
    adapter: Adapter
    lock: Lock
    private: Private
    written: list[str] = field(default_factory=list)
    adopted: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    reused: bool = False  # the private folder of an earlier init of this repo: its frozen test set stays


@dataclass
class RemoveResult:
    removed: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)  # merged files put back as they were
    stripped: list[str] = field(default_factory=list)  # merged files edited since init: only our part removed
    kept_edited: list[str] = field(default_factory=list)
    kept_yours: list[str] = field(default_factory=list)
    private: Optional[Path] = None
    private_deleted: bool = False
    run_history: list[str] = field(default_factory=list)  # what the loop wrote in the repo: moved, never lost
    history_dir: Optional[Path] = None


# What the loop writes inside the repo, beside the files init wrote. `remove` moves it to the private folder
# (run-history/<time>/), so git status is clean and no run is lost; a file listed as kept stays where it is.
RUN_OUTPUTS = (".optimizer/worktrees", ".optimizer/results", ".optimizer/mlflow.db", ".optimizer/mlruns",
               ".optimizer/ledger", ".optimizer/data/train.jsonl", ".optimizer/data/flaky_ids.json",
               ".optimizer/goal_tree.json", ".optimizer/research", ".optimizer/diagnoses",
               ".optimizer/pilot_report.md", ".optimizer/lessons", ".optimizer/architecture.md")


# --- .gitignore block ---------------------------------------------------------------------------------

def gitignore_block() -> str:
    return "\n".join([BLOCK_START, *GITIGNORE_ENTRIES, BLOCK_END]) + "\n"


def add_gitignore_block(text: str) -> str:
    if BLOCK_START in text:
        return text
    if text and not text.endswith("\n"):
        text += "\n"
    return text + gitignore_block()


def strip_gitignore_block(text: str) -> str:
    out, inside = [], False
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if bare == BLOCK_START:
            inside = True
        elif inside:
            inside = bare != BLOCK_END
        else:
            out.append(line)
    return "".join(out)


# --- config ---------------------------------------------------------------------------------------------

def _set_config_value(data: bytes, key: str, value: str) -> bytes:
    """Replace `  key: "..."` in config.yaml, keeping every comment and every other line as it is."""
    text = data.decode("utf-8")
    pattern = re.compile(rf'^(\s*{re.escape(key)}:\s*)"[^"]*"', re.M)
    if not pattern.search(text):
        raise TerminatorError(f"config.yaml has no {key} setting", USAGE)
    return pattern.sub(lambda m: f'{m.group(1)}{json.dumps(value)}', text, count=1).encode("utf-8")


TEMPLATE_RUN = '[sys.executable, "-m", "my_agent.cli", "--question", case["question"], "--json"]'


def run_command_code(cmd: str) -> str:
    """`python -m shop_agent.cli --question {question}` -> the argv list adapter.run_case starts."""
    tokens = shlex.split(cmd)
    if not tokens or "{question}" not in tokens:
        raise TerminatorError("the run command must contain {question}", USAGE,
                              fix='e.g. --run-cmd "python -m my_agent.cli --question {question}"')
    parts = []
    for i, token in enumerate(tokens):
        if i == 0 and token in ("python", "python3"):
            parts.append("sys.executable")  # the project's Python that runs the harness (AD-006)
        elif token == "{question}":
            parts.append('case["question"]')
        else:
            parts.append(json.dumps(token))
    return "[" + ", ".join(parts) + "]"


def _customize(f: payload.PayloadFile, adapter: Adapter, opts: InitOptions, root: Path) -> payload.PayloadFile:
    data = f.data
    if f.path == ".optimizer/config.yaml":
        data = _set_config_value(data, "cli", adapter.name)
        data = _set_config_value(data, "python", opts.python or detect_python(root))
        data = _set_config_value(data, "env_setup", opts.env_setup)
        if opts.cases:
            data = _set_config_value(data, "cases_file", opts.cases)
    elif f.path == ".optimizer/adapter.py" and opts.run_cmd:
        text = data.decode("utf-8")
        if TEMPLATE_RUN not in text:
            raise TerminatorError("the adapter template changed: cannot place the run command", USAGE)
        data = text.replace(TEMPLATE_RUN, run_command_code(opts.run_cmd)).encode("utf-8")
    return payload.PayloadFile(f.path, data)


def _original_name(path: str) -> str:
    return path.replace("/", "__")


# --- init -----------------------------------------------------------------------------------------------

def _pick_private(root: Path, repo_id: Optional[str]) -> tuple[str, bool]:
    """The id named, else the private folder an earlier init of this repo left (remove keeps it), else a new one."""
    base = home()
    if repo_id:
        if not (base / repo_id / "origin.json").exists():
            raise TerminatorError(f"no private folder named {repo_id} in {base}", USAGE,
                                  fix="terminator init --relink <id>   (the ids are the folder names there)")
        return repo_id, True
    earlier = folders_for_root(root)
    if earlier:
        newest = max(earlier, key=lambda name: (base / name / "origin.json").stat().st_mtime)
        return newest, True
    return new_repo_id(root, base), False


def init(root: Path, adapter: Adapter, opts: InitOptions, repo_id: Optional[str] = None) -> InitResult:
    if lockmod.read(root) is not None:
        raise TerminatorError("this repo is already set up", USAGE, fix="terminator upgrade")
    base = home()
    check_outside(base, root)  # before anything is written

    files = [_customize(f, adapter, opts, root) for f in payload.files(adapter, opts.strong_model, opts.cheap_model)]
    existing = [f.path for f in files if (root / f.path).exists()]
    if existing and not (opts.force or opts.adopt):
        raise TerminatorError(
            f"{len(existing)} harness files already exist", USAGE,
            fix="terminator init --adopt (keep yours)  or  terminator init --force (replace them)",
            details=existing)
    merged_docs = {}
    for m in adapter.merged_json:
        target = root / m.path
        if target.exists():
            try:
                merged_docs[m.path] = json.loads(target.read_text(encoding="utf-8") or "{}")
            except json.JSONDecodeError as exc:
                raise TerminatorError(f"{m.path} is not valid JSON ({exc.msg})", USAGE,
                                      fix=f"fix {m.path}, then run terminator init again") from None
        else:
            merged_docs[m.path] = None

    repo_id, reused = _pick_private(root, repo_id)
    private = private_for(root, repo_id)
    fs = Fs(root, private.path)
    result = InitResult(adapter=adapter, lock=Lock(version=__version__, cli=adapter.name), private=private,
                        reused=reused)
    entries = result.lock.files

    for f in files:
        target = root / f.path
        if target.exists() and opts.adopt and not opts.force:
            entries.append(Entry(f.path, ADOPTED, sha256(target.read_bytes())))
            result.adopted.append(f.path)
            continue
        original = None
        if target.exists():  # --force: the user's file is saved, and remove puts it back
            result.replaced.append(f.path)
            original = _original_name(f.path)
            fs.write(private.originals / original, target.read_bytes())
        fs.write(target, f.data)
        entries.append(Entry(f.path, OWNED, sha256(f.data), original=original))
        result.written.append(f.path)

    # .gitignore: a marked block; the original bytes are kept so remove can put them back exactly
    target = root / GITIGNORE
    before = target.read_bytes() if target.exists() else None
    after = add_gitignore_block(before.decode("utf-8") if before is not None else "").encode("utf-8")
    entries.append(_merge(fs, private, target, GITIGNORE, before, after, "gitignore block"))

    for m in adapter.merged_json:
        target = root / m.path
        before = target.read_bytes() if target.exists() else None
        doc = m.add(merged_docs[m.path] or {})
        after = (json.dumps(doc, indent=2) + "\n").encode("utf-8")
        entries.append(_merge(fs, private, target, m.path, before, after, m.describe))
        result.written.append(m.path)

    private.write_origin(root, repo_id)
    fs.write(root / REPO_ID_PATH, (repo_id + "\n").encode("utf-8"))
    result.lock.write(root)
    return result


def _merge(fs: Fs, private: Private, target: Path, path: str, before: Optional[bytes], after: bytes,
           part: str) -> Entry:
    original = None
    if before is not None:
        original = _original_name(path)
        fs.write(private.originals / original, before)
    fs.write(target, after)
    return Entry(path, MERGED, sha256(after), original=original, part=part)


def relink(root: Path, repo_id: Optional[str]) -> tuple[Private, bool]:
    """Link this clone of a set-up repo (the lock is committed, the repo id is per clone) to the private folder
    named, else to the one this repo path already has, else to a new one. Returns it, and whether it existed."""
    lockmod.require(root)
    repo_id, existed = _pick_private(root, repo_id)
    private = private_for(root, repo_id)
    fs = Fs(root, private.path)
    fs.write(root / REPO_ID_PATH, (repo_id + "\n").encode("utf-8"))
    private.write_origin(root, repo_id)
    return private, existed


# --- remove ---------------------------------------------------------------------------------------------

def remove(root: Path, purge_private: bool, dry_run: bool = False) -> RemoveResult:
    """With dry_run, only classify: what would be removed, restored or kept."""
    lock = lockmod.require(root)
    result = RemoveResult()
    private = require_private(root)  # never guesses: a clone without its repo id must relink first (10a)
    result.private = private.path
    fs = Fs(root, private.path)

    for e in lock.files:
        target = root / e.path
        current = file_sha(target)
        if e.mode == ADOPTED:
            result.kept_yours.append(e.path)
        elif e.mode == OWNED:
            if current is None:
                continue
            saved = private.originals / e.original if e.original else None
            if current == e.sha256 and saved is not None and saved.exists():  # replaced by --force: put it back
                if not dry_run:
                    fs.write(target, saved.read_bytes())
                result.restored.append(e.path)
            elif current == e.sha256:
                if not dry_run:
                    fs.delete(target)
                    fs.prune_empty_dirs(target, root)
                result.removed.append(e.path)
            else:
                result.kept_edited.append(e.path)
        elif e.mode == MERGED and current is not None:
            if dry_run:
                (result.restored if current == e.sha256 else result.stripped).append(e.path)
            else:
                _unmerge(fs, root, private, e, current == e.sha256, result)

    kept = set(result.kept_edited) | set(result.kept_yours) | {e.path for e in lock.files}  # init's own: above
    outputs = sorted(p.relative_to(root).as_posix() for top in RUN_OUTPUTS if top != ".optimizer/worktrees"
                     for p in ([root / top] if (root / top).is_file() else (root / top).rglob("*"))
                     if p.is_file() and "__pycache__" not in p.parts)
    result.run_history = [p for p in outputs if p not in kept]
    if (root / ".optimizer/worktrees").is_dir() and any((root / ".optimizer/worktrees").iterdir()):
        result.run_history.append(".optimizer/worktrees/")
    if dry_run:
        return result
    _move_run_history(fs, root, private, purge_private, result)
    for path in (REPO_ID_PATH, LOCK_PATH):
        target = root / path
        fs.delete(target)
        fs.prune_empty_dirs(target, root)

    if purge_private:
        Fs(private.path).delete(private.path)
        result.private_deleted = True
    return result


def _move_run_history(fs: Fs, root: Path, private: Private, purge: bool, result: RemoveResult) -> None:
    """The rounds' worktrees go through git (their branches stay); the rest moves to the private folder."""
    import shutil
    import subprocess
    from datetime import datetime, timezone

    worktrees = root / ".optimizer/worktrees"
    if worktrees.is_dir():
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=root, capture_output=True,
                                text=True, encoding="utf-8", errors="replace").stdout
        for line in listed.splitlines():
            path = Path(line[len("worktree "):]) if line.startswith("worktree ") else None
            if path is not None and worktrees.resolve() in path.resolve().parents:
                subprocess.run(["git", "worktree", "remove", "--force", "--force", str(path)], cwd=root,
                               capture_output=True)
        subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True)
        if worktrees.exists():
            fs.delete(worktrees)
    files = [p for p in result.run_history if not p.endswith("/")]
    if not files:
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    result.history_dir = private.path / "run-history" / stamp
    for rel in files:
        source = root / rel
        if purge:
            fs.delete(source)
        else:
            target = result.history_dir / rel
            fs._check(source)
            fs._check(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
        fs.prune_empty_dirs(source, root)


def _unmerge(fs: Fs, root: Path, private: Private, e: Entry, unchanged: bool,
             result: RemoveResult) -> None:
    target = root / e.path
    saved = private.originals / e.original if e.original else None
    if unchanged and (e.original is None or (saved and saved.exists())):
        if e.original is None:
            fs.delete(target)
            fs.prune_empty_dirs(target, root)
        else:
            fs.write(target, saved.read_bytes())
        result.restored.append(e.path)
        return
    # edited since init (or the saved original is gone): take out only terminator's part
    text = target.read_text(encoding="utf-8")
    if e.path == GITIGNORE:
        new_text = strip_gitignore_block(text)
        empty = not new_text.strip()
    else:
        from terminator.adapters import ADAPTERS  # the entry belongs to one adapter's merged_json
        strip = next(m.strip for a in ADAPTERS.values() for m in a.merged_json if m.path == e.path)
        doc = strip(json.loads(text or "{}"))
        new_text = json.dumps(doc, indent=2) + "\n"
        empty = not doc
    if empty and e.original is None:
        fs.delete(target)
        fs.prune_empty_dirs(target, root)
    else:
        fs.write(target, new_text.encode("utf-8"))
    result.stripped.append(e.path)
