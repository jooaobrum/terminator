"""`terminator upgrade` (criteria 41-42a): the installed version's harness files, without overwriting an edit.

Each lock-listed file is decided by its hash: unchanged since terminator wrote it -> replaced; edited, or the
user's own (adopted) -> kept, with the new version written beside it as `<name>.terminator-new`.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from terminator import __version__
from terminator.adapters import Adapter, get
from terminator.core import lock as lockmod
from terminator.core import payload
from terminator.core.fs import Fs
from terminator.core.install import (BLOCK_START, GITIGNORE, TEMPLATE_RUN, _set_config_value, add_gitignore_block,
                                     strip_gitignore_block)
from terminator.core.lock import ADOPTED, MERGED, OWNED, Entry, file_sha, sha256
from terminator.core.project import config_value, python_argv, script_env
from terminator.core.repo import LOCK_PATH, require_private

NEW_SUFFIX = ".terminator-new"
CONFIG = ".optimizer/config.yaml"
CONFIG_KEYS = (("runtime", "cli"), ("runtime", "python"), ("runtime", "env_setup"), ("data", "cases_file"))


@dataclass
class UpgradeResult:
    adapter: Adapter
    old_version: str
    new_version: str
    updated: list[str] = field(default_factory=list)  # replaced with the installed version
    added: list[str] = field(default_factory=list)  # new in this version
    removed: list[str] = field(default_factory=list)  # gone from this version, deleted while unedited
    kept: list[str] = field(default_factory=list)  # edited or the user's: <name>.terminator-new beside them
    rehashed: bool = False  # the protected-file hashes of the baseline were refreshed
    rehash_error: Optional[str] = None

    def to_json(self) -> dict:
        return {"from": self.old_version, "to": self.new_version, "cli": self.adapter.name,
                "updated": self.updated, "added": self.added, "removed": self.removed, "kept": self.kept,
                "protected_hashes_refreshed": self.rehashed, "rehash_error": self.rehash_error}


def _carry_models(template: bytes, current: Optional[bytes]) -> bytes:
    """An agent file: the model names `init` put in place of the placeholders, read back from the current file."""
    text = template.decode("utf-8")
    old = current.decode("utf-8", "replace") if current is not None else ""
    for placeholder in (payload.STRONG, payload.CHEAP):
        for line in [l for l in text.splitlines() if placeholder in l]:
            prefix, suffix = line.split(placeholder, 1)
            match = re.search(rf"^{re.escape(prefix)}([^\r\n]+?){re.escape(suffix)}\r?$", old, re.M) if prefix.strip() else None
            if match:
                text = text.replace(line, f"{prefix}{match.group(1)}{suffix}", 1)
    return text.encode("utf-8")


def _carry_config(template: bytes, root: Path) -> bytes:
    """config.yaml: the values `init` set (cli, python, env_setup, cases file), read back from the current one."""
    if not (root / CONFIG).exists():
        return template
    data = template
    for section, key in CONFIG_KEYS:
        try:
            data = _set_config_value(data, key, config_value(root, section, key))
        except Exception:  # noqa: BLE001 - a key the new template dropped is simply not carried
            continue
    return data


def _new_content(f: payload.PayloadFile, adapter: Adapter, root: Path) -> Optional[bytes]:
    """The installed version of one file, set up the way `init` set this repo up; None when it cannot be."""
    current = (root / f.path).read_bytes() if (root / f.path).is_file() else None
    if f.path.startswith(adapter.agents_dir + "/"):
        data = _carry_models(f.data, current)
        for placeholder, default in zip((payload.STRONG, payload.CHEAP), adapter.default_models):
            if default:  # a placeholder the current file did not fill: init's default, as init does
                data = data.replace(placeholder.encode(), default.encode())
        return data
    if f.path == CONFIG:
        return _carry_config(f.data, root)
    if f.path == ".optimizer/adapter.py" and current is not None and TEMPLATE_RUN.encode() not in current:
        return None  # init wrote your run command into it: yours to merge
    return f.data


def _write_beside(fs: Fs, target: Path, data: bytes) -> None:
    fs.write(target.with_name(target.name + NEW_SUFFIX), data)


def upgrade(root: Path) -> UpgradeResult:
    lock = lockmod.require(root)
    adapter = get(lock.cli)
    private = require_private(root)
    fs = Fs(root, private.path)
    result = UpgradeResult(adapter=adapter, old_version=lock.version, new_version=__version__)
    # placeholders kept as they are, so each agent file can take back its own model names
    incoming = {f.path: f for f in payload.files(adapter, payload.STRONG, payload.CHEAP)}
    entries: list[Entry] = []

    for e in lock.files:
        target = root / e.path
        current = file_sha(target)
        f = incoming.pop(e.path, None)
        if e.mode == MERGED:
            entries.append(_remerge(fs, root, e, adapter))
            continue
        if f is None:  # this version no longer ships the file
            saved = private.originals / e.original if e.original else None
            if e.mode == OWNED and current in (None, e.sha256) and saved is not None and saved.exists():
                fs.write(target, saved.read_bytes())  # it replaced yours with --force: yours comes back
                result.removed.append(e.path)
            elif e.mode == OWNED and current in (None, e.sha256):
                fs.delete(target)
                fs.prune_empty_dirs(target, root)
                result.removed.append(e.path)
            else:
                entries.append(e)
            continue
        data = _new_content(f, adapter, root)
        if e.mode == ADOPTED or current not in (None, e.sha256) or data is None:
            new = data if data is not None else f.data
            shipped_changed = lock.version != __version__ and (e.mode == ADOPTED or sha256(new) != e.sha256)
            if shipped_changed and current != sha256(new):  # only a version that changed the file has news
                _write_beside(fs, target, new)
                result.kept.append(e.path)
            entries.append(e)
            continue
        if current != sha256(data):
            fs.write(target, data)
            result.updated.append(e.path)
        entries.append(Entry(e.path, OWNED, sha256(data), original=e.original))

    for path, f in incoming.items():  # new in this version
        target = root / path
        data = _new_content(f, adapter, root) or f.data
        if target.exists():
            _write_beside(fs, target, data)
            entries.append(Entry(path, ADOPTED, file_sha(target)))
            result.kept.append(path)
        else:
            fs.write(target, data)
            entries.append(Entry(path, OWNED, sha256(data)))
            result.added.append(path)

    lockmod.Lock(version=__version__, cli=lock.cli, files=entries).write(root)
    ours = [LOCK_PATH, *result.updated, *result.added, *result.removed,  # only what this upgrade itself wrote
            *(p + NEW_SUFFIX for p in result.kept)]
    _rehash(root, private.path, result, ours)
    return result


def _remerge(fs: Fs, root: Path, e: Entry, adapter: Adapter) -> Entry:
    """Take out terminator's part of a merged file and put this version's in; the user's part stays."""
    target = root / e.path
    if not target.exists():
        return e
    text = target.read_text(encoding="utf-8")
    if e.path == GITIGNORE:
        new_text = add_gitignore_block(strip_gitignore_block(text) if BLOCK_START in text else text)
    else:
        merged = next((m for m in adapter.merged_json if m.path == e.path), None)
        if merged is None:
            return e
        doc = merged.add(merged.strip(json.loads(text or "{}")))
        new_text = json.dumps(doc, indent=2) + "\n"
    if new_text != text:
        fs.write(target, new_text.encode("utf-8"))
    return Entry(e.path, MERGED, sha256(new_text.encode("utf-8")), original=e.original, part=e.part)


REHASH = """
import json, sys
sys.path.insert(0, '.optimizer/scripts')
from common import guarded_changes, load_config, private_dir, sha256_protected
cfg = load_config()
target = private_dir(cfg) / 'protected.sha256.json'
if target.exists():
    ours = set(json.loads(sys.argv[1]))
    changed = [p for p in guarded_changes(cfg, json.loads(target.read_text(encoding='utf-8'))) if p not in ours]
    if changed:
        print('tampered ' + changed[0])
    else:
        target.write_text(json.dumps(sha256_protected(cfg), indent=1), encoding='utf-8')
        print('rehashed')
"""


def _rehash(root: Path, private_dir: Path, result: UpgradeResult, ours: list[str]) -> None:
    """The baseline's protected-file hashes, recomputed by the new scripts in the project's Python. A guarded file
    the upgrade did not write itself and that differs from the baseline is never accepted: NEEDS A FIX stays."""
    if not (private_dir / "protected.sha256.json").exists():  # no baseline yet: nothing to refresh
        return
    setting = config_value(root, "runtime", "python") or "python"
    try:
        out = subprocess.run([*python_argv(setting), "-c", REHASH, json.dumps(ours)], cwd=root, env=script_env(private_dir),
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        result.rehash_error = str(exc)
        return
    if out.returncode != 0:
        result.rehash_error = (out.stderr.strip().splitlines() or ["the project's Python failed"])[-1]
    result.rehashed = "rehashed" in out.stdout
    tampered = [line[len("tampered "):] for line in out.stdout.splitlines() if line.startswith("tampered ")]
    if tampered:
        result.rehash_error = f"{tampered[0]} differs from the baseline - restore it, then terminator upgrade"
