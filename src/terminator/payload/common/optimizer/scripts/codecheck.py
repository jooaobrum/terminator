"""Check that a code-level change really changes executable logic, not only prompt text.

Adapted from NVIDIA-NeMo/labs-agent-experimenter, scripts/check_records.py (check_implementation),
Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0 (see .optimizer/licenses/).
Modified: compares two git commits of the candidate's worktree instead of two directories.

Why: in NVIDIA's runs, "concrete method" and "tool" changes were sometimes built as functions
that only return instruction text, so every round re-tested the prompt lever and the loop stalled.
A function whose body only stores, returns or concatenates text (or calls such functions) is
"prompt-only". A code-level change must add or change at least one function that is not.
"""
import ast
import subprocess
from pathlib import Path

EXECUTABLE_CONFIG = (".yaml", ".yml", ".json", ".toml", ".sql")
CODE_CHANGE_TYPES = {"add_concrete_method", "edit_concrete_method", "make_method_concrete", "add_tool", "edit_tool"}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout


def _functions_at(cwd: Path, commit: str, paths: list) -> dict:
    """Map 'path:Qualified.name' to the function AST for every function in the given .py files."""
    found = {}
    for path in paths:
        try:
            tree = ast.parse(_git(cwd, "show", f"{commit}:{path}"))
        except (subprocess.CalledProcessError, SyntaxError):
            continue  # file absent at this commit, or not parseable

        def visit(node, prefix, path=path):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found[f"{path}:{prefix}{child.name}"] = child
                    visit(child, f"{prefix}{child.name}.")
                elif isinstance(child, ast.ClassDef):
                    visit(child, f"{prefix}{child.name}.")

        visit(tree, "")
    return found


def _is_text(node) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) or node.value is None or node.value is Ellipsis
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_text(node.left) and _is_text(node.right)
    return isinstance(node, ast.Name)  # a variable holding text built in the same body


def _prompt_only(function, prompt_only_names: set) -> bool:
    body = list(function.body)
    if body and isinstance(body[0], ast.Expr) and _is_text(body[0].value):
        body = body[1:]  # docstring

    def text_call(node) -> bool:
        if isinstance(node, ast.Await):
            node = node.value
        if not isinstance(node, ast.Call):
            return False
        target = node.func
        return (target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")) in prompt_only_names

    for st in body:
        if isinstance(st, ast.Pass):
            continue
        if isinstance(st, ast.Expr) and (_is_text(st.value) or text_call(st.value)):
            continue
        if isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and st.value is not None \
                and (_is_text(st.value) or text_call(st.value)):
            continue
        if isinstance(st, ast.Return) and (st.value is None or _is_text(st.value) or text_call(st.value)):
            continue
        return False
    return True


def check_implementation(worktree: Path, parent_commit: str, commit: str, change_type: str, changed_files: list) -> list:
    """Return a list of problems (empty when the change is acceptable)."""
    if change_type not in CODE_CHANGE_TYPES:
        return []
    py_files = [f for f in changed_files if f.endswith(".py")]
    if change_type == "edit_concrete_method" and any(f.endswith(EXECUTABLE_CONFIG) for f in changed_files):
        return []  # executable definitions kept in config files (SQL, formulas) count as code
    before = _functions_at(worktree, parent_commit, py_files)
    after = _functions_at(worktree, commit, py_files)
    changed = {k: n for k, n in after.items() if k not in before or ast.dump(n) != ast.dump(before[k])}
    if not changed:
        return [f"{change_type} must add or change a Python function; none differs from the parent"]
    # Helpers anywhere in the repository count, as in NVIDIA's check (it scans the whole agent tree).
    all_py = [f for f in _git(worktree, "ls-tree", "-r", "--name-only", commit).splitlines()
              if f.endswith(".py") and not any(part.startswith(".") or part in ("tests", "__pycache__") for part in f.split("/"))]
    every = _functions_at(worktree, commit, all_py)
    prompt_only: set = set()
    while True:  # fixpoint: helpers that only call prompt-only helpers are prompt-only too
        grown = {k.rsplit(":", 1)[-1].rsplit(".", 1)[-1] for k, n in every.items() if _prompt_only(n, prompt_only)}
        if grown == prompt_only:
            break
        prompt_only = grown
    if any(not _prompt_only(n, prompt_only) for n in changed.values()):
        return []
    return [f"{change_type} changed only prompt-text functions ({', '.join(sorted(changed))}): implement the rule "
            "as executable logic, or propose it again as a context/prompts change"]


# --- Leak check and complexity (harness additions, not from NVIDIA) -----------------------------
import re  # noqa: E402

REGEX_CALLS = {"compile", "search", "match", "fullmatch", "findall", "finditer", "sub", "split"}


def _specific(text: str) -> bool:
    """Specific enough to be copied from a case: contains a digit or has 3+ words."""
    return any(ch.isdigit() for ch in text) or len(text.split()) >= 3


def find_leaks(worktree: Path, parent_commit: str, commit: str, changed_files: list, train_cases: list) -> list:
    """Text copied from train cases into the candidate (questions or expected facts) = memorized answers.

    Looks at the lines the candidate adds. In code: string literals; in other files: the whole line.
    A snippet leaks if it is specific (digit or 3+ words) and appears in a train question or fact,
    or if a specific expected fact appears verbatim in the added text.
    """
    corpus = [c["question"].lower() for c in train_cases]
    facts = [f.lower() for c in train_cases for f in c.get("expected_facts", []) if _specific(f) and len(f) >= 4]
    leaks = set()
    for path in changed_files:
        diff = _git(worktree, "diff", "--unified=0", parent_commit, commit, "--", path)
        added_lines, added_text = set(), []
        for line in diff.splitlines():
            hunk = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
            if hunk:
                start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
                added_lines.update(range(start, start + count))
            elif line.startswith("+") and not line.startswith("+++"):
                added_text.append(line[1:])
        snippets = list(added_text)
        if path.endswith(".py"):  # string literals of the added lines, read from the syntax tree
            try:
                tree = ast.parse(_git(worktree, "show", f"{commit}:{path}"))
                snippets = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                            and getattr(n, "lineno", 0) in added_lines]
                snippets += [v for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) and getattr(n, "lineno", 0) in added_lines
                             for v in (part.value for part in n.values if isinstance(part, ast.Constant))]
            except (SyntaxError, subprocess.CalledProcessError):
                pass
        for s in snippets:
            s = s.strip().lower()
            if len(s) >= 6 and _specific(s) and any(s in q for q in corpus):
                leaks.add(s[:80])
        for line in added_text:
            leaks.update(f for f in facts if f in line.lower())
    return sorted(leaks)


def _complexity_of(source: str, path: str) -> dict:
    if not path.endswith(".py"):
        return {"branches": len(re.findall(r"\bwhen\b", source, flags=re.I)), "literals": 0, "alternations": 0}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"branches": 0, "literals": 0, "alternations": 0}
    branches = literals = alternations = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp, ast.match_case)):
            branches += 1
        elif isinstance(node, ast.comprehension):
            branches += len(node.ifs)
        elif isinstance(node, ast.BoolOp):
            branches += len(node.values) - 1
        elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            literals += sum(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts)
        elif isinstance(node, ast.Dict):
            literals += sum(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in node.keys if k is not None)
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") in REGEX_CALLS and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                alternations += first.value.count("|")
    return {"branches": branches, "literals": literals, "alternations": alternations}


def complexity_added(worktree: Path, parent_commit: str, commit: str, changed_files: list) -> dict:
    """Rules the candidate adds: new branches, keyword/literal entries, regex alternatives.

    units = branches + (literals + alternations) // 5. Negative when a candidate removes rules.
    """
    total = {"branches": 0, "literals": 0, "alternations": 0}
    for path in changed_files:
        if not path.endswith((".py",) + EXECUTABLE_CONFIG):
            continue
        sides = []
        for c in (parent_commit, commit):
            try:
                sides.append(_complexity_of(_git(worktree, "show", f"{c}:{path}"), path))
            except subprocess.CalledProcessError:
                sides.append({"branches": 0, "literals": 0, "alternations": 0})
        for k in total:
            total[k] += sides[1][k] - sides[0][k]
    total["units"] = total["branches"] + int((total["literals"] + total["alternations"]) / 5)
    return total
