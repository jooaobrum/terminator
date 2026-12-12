"""Criterion 18: outside the adapters (terminator/adapters/ and the payload's scripts/runtimes.py), no code compares
against the CLI names."""

from __future__ import annotations

import re
from pathlib import Path

import terminator

PACKAGE = Path(terminator.__file__).parent
COMPARE = re.compile(r"""(==|!=|\bin\b|\bis\b)\s*\(?\s*["'](claude|copilot)["']|["'](claude|copilot)["']\s*(==|!=)""")


def test_no_cli_name_comparisons_outside_the_adapters():
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        rel = path.relative_to(PACKAGE).as_posix()
        if rel.startswith("adapters/") or rel.endswith("scripts/runtimes.py"):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if COMPARE.search(line):
                offenders.append(f"{rel}:{n}: {line.strip()}")
    assert offenders == []
