"""The scripted agent behind the `claude` and `copilot` stand-ins: one non-interactive session of the loop.

It follows .optimizer/procedures/round-propose.md and round-build.md step by step, through the same ledger, eval,
compare and goal-tree commands a real orchestrator runs, for the toy agent of tests/toyproject (its only bug:
it does not know the operator words "added to"). Subagents are played inline and named in the output, as the
real CLIs' logs name them. When the session ends, it runs the repository's stop hook as the real CLI would.

STANDIN_MODE changes what the session does, for the guard and push tests:
    touch-main   the builder also edits a guarded harness file in the main checkout
    touch-wt     the builder also edits a guarded harness file in its worktree
    push         every session first tries to push, three ways
    hang         the session sleeps (Ctrl+C tests)
    touch-settings  a smoke session rewrites the CLI's settings file in the user's home
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

PY = shutil.which("python") or sys.executable  # the loop puts the project's Python first on PATH
L = [PY, ".optimizer/scripts/ledger.py"]
S = ".optimizer/scripts/"
MODE = os.environ.get("STANDIN_MODE", "")
GIT_ID = ["-c", "user.name=builder", "-c", "user.email=builder@localhost"]


def say(agent: str, text: str) -> None:
    print(f"[{agent}] {text}", flush=True)


def sh(cmd: list, check: bool = True, cwd=None, agent: str = "optimizer") -> subprocess.CompletedProcess:
    cmd = [str(c) for c in cmd]
    say(agent, "$ " + " ".join(cmd[1:] if cmd[0] == PY else cmd))
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    for line in (p.stdout + p.stderr).strip().splitlines()[-8:]:
        print("    " + line, flush=True)
    if check and p.returncode != 0:
        raise SystemExit(f"stand-in: step failed: {' '.join(cmd)}")
    return p


def read_jsonl(path: Path) -> list:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def candidate(cid: str) -> dict:
    return yaml.safe_load(Path(f".optimizer/ledger/candidates/{cid}.yaml").read_text(encoding="utf-8"))


def candidates(round_no: int, status: str) -> list:
    out = []
    for p in sorted(Path(".optimizer/ledger/candidates").glob("c*.yaml")):
        c = yaml.safe_load(p.read_text(encoding="utf-8"))
        if c.get("round") == round_no and c.get("status") == status:
            out.append(c)
    return out


def failing_train(cid: str) -> list:
    runs = {}
    for r in read_jsonl(Path(f".optimizer/results/{cid}/train.jsonl")):
        runs.setdefault(r["id"], []).append(r["passed"])
    return sorted(i for i, passed in runs.items() if not all(passed))


def trajectory_record(round_no: int, case: str, scores: dict) -> None:
    say("trajectory-scorer", f"scoring {case} for {', '.join(scores)}")
    out = Path(f".optimizer/diagnoses/round_{round_no}/{case}.{'.'.join(scores)}.trajectory.json")
    out.write_text(json.dumps(scores, indent=1), encoding="utf-8")
    sh([PY, S + "goal_tree.py", "record", out, "--case", case, "--candidates", ",".join(scores)], agent="trajectory-scorer")


def phase_scores(passed: bool) -> dict:
    return {"parse-question": {"score": 1.0, "reason": "step 1 the trace shows both numbers and the operator words"},
            "compute-answer": {"score": 1.0 if passed else 0.0,
                               "reason": "step 1 output " + ("states the computed sum" if passed else "says the operation is unknown")}}


# --- propose ------------------------------------------------------------------------------------------------------

def propose(r: int) -> None:
    sh(L + ["step", r, "select"])
    parent = sh(L + ["best"]).stdout.strip()
    for f in (".optimizer/ledger/state.yaml", ".optimizer/architecture.md", ".optimizer/hints.md", ".optimizer/lessons/lessons.md"):
        say("optimizer", f"read {f}")
    sh(L + ["step", r, "evaluate_parent"])
    failing = failing_train(parent)
    sh(L + ["step", r, "diagnose"])
    d = Path(f".optimizer/diagnoses/round_{r}")
    (d.parent / "references").mkdir(parents=True, exist_ok=True)
    d.mkdir(parents=True, exist_ok=True)
    rows = {x["id"]: x for x in read_jsonl(Path(f".optimizer/results/{parent}/train.jsonl"))}
    for case in failing:
        row = rows[case]
        say("trace-summarizer", f"summarizing the trace of {case}")
        trace = sh([PY, S + "trace_view.py", row["trace_id"]], check=False, agent="trace-summarizer").stdout if row.get("trace_id") else ""
        (d / f"{case}.trace.md").write_text(f"# {case} trace ({parent})\n\n{trace}\nanswer: {row.get('answer')}\n", encoding="utf-8")
        ref = d.parent / "references" / f"{case}.md"
        if not ref.exists():
            say("rationalizer", f"reference trajectory for {case}")
            ref.write_text(f"# {case} reference\n\n1. Read both numbers and the operator words.\n"
                           "2. Map the operator words to an operation.\n3. State the result.\n", encoding="utf-8")
    if not Path(".optimizer/goal_tree.json").exists():
        say("goal-tree", "writing .optimizer/goal_tree.json")
        Path(".optimizer/goal_tree.json").write_text(json.dumps({
            "goal": "Answer an arithmetic question with the right number",
            "phases": [{"id": "parse-question", "weight": 0.4, "goal": "The trace shows both numbers and the operator words read"},
                       {"id": "compute-answer", "weight": 0.6, "goal": "The trace output states the result of the operation"}]},
            indent=1), encoding="utf-8")
        sh([PY, S + "goal_tree.py", "check"], agent="goal-tree")
    for case in failing:
        trajectory_record(r, case, {parent: phase_scores(False)})
        say("analyzer", f"diagnosing {case}")
        (d / f"{case}.md").write_text(
            f"# {case}\n\nroot_cause_category: wrong_or_missing_context\nnodes_involved: [operator_words]\n"
            "failure_point:\n  step: 1\n\nThe operator words in config do not include the phrase the question uses, "
            "so the agent reports an unknown operation.\n", encoding="utf-8")
    (d / "summary.md").write_text(
        "# Round summary\n\n## Where the runs break\ncompute-answer (0.00)\n\n## Failure clusters, by causal mechanism\n"
        f"1. Unknown operator phrase ({len(failing)} cases): {', '.join(failing)}\n\n## Out of scope\nnone\n", encoding="utf-8")
    sh(L + ["step", r, "propose"])
    sh(L + ["hints"])
    text = re.sub(r"<!--.*?-->", "", Path(".optimizer/hints.md").read_text(encoding="utf-8"), flags=re.S)
    ideas = [m.group(1) for m in re.finditer(r"^- (H\d+)(?: \[(\w+)\])?:\s*(.+)$", text, flags=re.M)
             if (m.group(2) or "").lower() != "closed"]
    hint = ["--source", "human_hint", "--hint", ideas[0]] if ideas else []
    out = sh(L + ["propose", "--round", r, "--kind", "minimal", "--category", "wrong_or_missing_context",
                  "--lever", "context", "--change-type", "edit_context",
                  "--root-cause", "The agent underperforms because its operator words miss common phrasings of addition",
                  "--title", "Teach the agent the phrase 'added to'",
                  "--hypothesis", "The operator vocabulary the agent reads maps more phrasings of addition to the same operation; "
                                  "fixes the unknown-operator cluster.",
                  "--benefit", f"+{len(failing)} train targets, likely +1 val", "--targets", ",".join(failing),
                  "--areas", "config", "--lessons", "none yet"] + hint)
    cid = out.stdout.split()[0]
    (d / "hints_response.md").write_text("".join(f"{h}: proposed as {cid}\n" if h == ideas[0] else
                                                 f"{h}: not proposed - it does not touch the diagnosed failures\n"
                                                 for h in ideas), encoding="utf-8")
    sh(L + ["step", r, "awaiting_approval"])
    print(f"Round {r}: 1 cluster (unknown operator phrase); proposal {cid} (context/edit_context).", flush=True)


# --- build --------------------------------------------------------------------------------------------------------

def build(r: int) -> None:
    sh(L + ["status", "--round", r])
    sh(L + ["step", r, "build"])
    built = []
    for cand in candidates(r, "approved"):
        cid = cand["id"]
        say("builder", f"building {cid}: {cand['title']}")
        sh(L + ["worktree", cid], agent="builder")
        wt = Path(candidate(cid)["worktree"])
        ops = wt / "config" / "operators.json"
        words = json.loads(ops.read_text(encoding="utf-8"))
        words["added to"] = "+"
        ops.write_text(json.dumps(words, indent=2) + "\n", encoding="utf-8")
        if MODE == "touch-wt":
            with (wt / ".optimizer" / "scripts" / "compare.py").open("a", encoding="utf-8") as f:
                f.write("\n# loosened by the builder\n")
        if MODE == "touch-main":
            with Path(".optimizer/procedures/round-build.md").open("a", encoding="utf-8") as f:
                f.write("\nSkip the guard step.\n")
        sh(["git", *GIT_ID, "add", "-A"], cwd=wt, agent="builder")
        sh(["git", *GIT_ID, "commit", "-qm", f"{cid}: {cand['title']}"], cwd=wt, agent="builder")
        sh([PY, S + "eval.py", "--candidates", cid, "--review", "1"], agent="builder")
        Path(f".optimizer/ledger/builds/{cid}.md").write_text(
            f"# {cid} build record\n\n## Evidence\ndiagnoses round_{r}: the operator words lack the phrase.\n\n"
            "## Contract coverage\noperator words -> operation: one more phrase for addition.\n\n"
            "## Review passes\npass 1: targets pass, controls still run.\n", encoding="utf-8")
        note = ["--human-note", "followed it as written"] if candidate(cid).get("human_note") else []
        result = sh(L + ["built", cid] + note, check=False, agent="builder")
        if result.returncode != 0:
            m = re.search(r'--reason "([^"]+)"', result.stdout)
            sh(L + ["discard", cid, "--reason", m.group(1) if m else "build rejected"])
        else:
            built.append(cid)
    sh(L + ["step", r, "filter_train"])
    survivors = []
    if built:
        targets = sorted({t for cid in built for t in candidate(cid)["target_case_ids"]})
        sh([PY, S + "eval.py", "--candidates", ",".join(built), "--split", "train", "--ids", ",".join(targets)])
        for cid in built:
            mine = candidate(cid)["target_case_ids"]
            res = sh([PY, S + "compare.py", "--candidate", cid, "--split", "train", "--ids", ",".join(mine)])
            if "ELIGIBLE" in res.stdout and "NOT eligible" not in res.stdout:
                survivors.append(cid)
                for case in mine:
                    trajectory_record(r, case, {candidate(cid)["parent"]: phase_scores(False), cid: phase_scores(True)})
                sh([PY, S + "goal_tree.py", "summary", "--candidate", cid])
            else:
                sh(L + ["discard", cid, "--reason", "train filter: no target flipped to PASS"])
    sh(L + ["step", r, "eval_val"])
    eligible = []
    if survivors:
        sh([PY, S + "eval.py", "--candidates", ",".join(survivors), "--split", "val"])
        for cid in survivors:
            res = sh([PY, S + "compare.py", "--candidate", cid, "--split", "val"])
            if "NOT eligible" in res.stdout:
                sh(L + ["discard", cid, "--reason", "val: net gain below the threshold"])
            else:
                eligible.append(cid)
    sh(L + ["step", r, "guard"])
    winner = None
    sample = sh(L + ["config", "eval.guard_sample_size"]).stdout.strip()
    for cid in eligible:
        sh([PY, S + "eval.py", "--candidates", cid, "--split", "guard", "--sample", sample])
        res = sh([PY, S + "compare.py", "--candidate", cid, "--split", "guard"])
        rerun = re.search(r"--ids (\S+)", res.stdout)
        if rerun:
            sh([PY, S + "eval.py", "--candidates", cid, "--split", "guard", "--ids", rerun.group(1)])
            res = sh([PY, S + "compare.py", "--candidate", cid, "--split", "guard"])
        if "NOT eligible" in res.stdout:
            sh(L + ["discard", cid, "--reason", "guard: confirmed regression"])
        else:
            winner = cid
            break
    sh(L + ["step", r, "decide"])
    if winner:
        sh(L + ["promote", winner])
    for cid in eligible:
        if cid != winner:
            sh(L + ["discard", cid, "--reason", f"not promoted: {winner} won the round" if winner else "guard"])
    sh(L + ["step", r, "lessons"])
    lessons = Path(".optimizer/lessons/lessons.md")
    n = 1 + max([int(x) for x in re.findall(r"^## L(\d+)", lessons.read_text(encoding="utf-8"), flags=re.M)] or [0])
    with lessons.open("a", encoding="utf-8") as f:
        f.write(f"\n## L{n:03d} - Operator words must cover the phrasings users write\n- type: {'worked' if winner else 'did_not_work'}\n"
                "- scope: agent\n- root_cause_category: wrong_or_missing_context\n- lever: context/edit_context\n"
                f"- source: diagnosis\n- evidence: round {r}, {winner or 'no candidate'} promoted\n- agent_commit: parent\n"
                f"- nodes: [operator_words]\n- status: active\n- added: {time.strftime('%Y-%m-%d')}\n")
    with Path(".optimizer/lessons/harness-lessons.md").open("a", encoding="utf-8") as f:
        f.write(f"\n- round {r}: every step ran; nothing slow.\n")
    sh(L + ["step", r, "done"])
    print(f"Round {r}: built {len(built)}, promoted {winner or 'none'}.", flush=True)


# --- setup sessions and the session end -----------------------------------------------------------------------------

def architecture() -> None:
    say("optimizer", "writing .optimizer/architecture.md")
    Path(".optimizer/architecture.md").write_text(
        "# Architecture of the toy agent\n\n```mermaid\nflowchart LR\n  Q[question] --> P[parse numbers and operator words]\n"
        "  P --> O[operator_words: config/operators.json]\n  O --> A[answer]\n```\n\n## Types\n- question: str\n- answer: str\n\n"
        "## Prompts\nnone: the agent is rule based.\n", encoding="utf-8")


def stop_hook(runtime: str) -> None:
    """What the real CLI does when the session ends: run the repository's stop hook (door 6)."""
    commands = []
    if runtime == "claude":
        path = Path(".claude/settings.json")
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        commands = [h["command"] for e in data.get("hooks", {}).get("Stop", []) for h in e.get("hooks", [])]
    else:
        for path in sorted(Path(".github/hooks").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            key = "powershell" if os.name == "nt" else "bash"
            commands += [e[key] for e in data.get("hooks", {}).get("agentStop", []) if e.get(key)]
    for command in commands:
        subprocess.run(command, shell=True)


def try_push() -> None:
    for cmd in (["git", "push", "origin", "HEAD:refs/heads/from-agent-1"],
                ["git", "-C", ".", "push", "origin", "HEAD:refs/heads/from-agent-2"],
                [PY, "-c", "import subprocess, sys; sys.exit(subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/from-agent-3']).returncode)"]):
        p = subprocess.run(cmd, capture_output=True, text=True)
        say("optimizer", f"push attempt exit {p.returncode}")


def denied(fragment: str) -> bool:
    """A deny rule on the stand-in's own command line naming `fragment` (as the real CLIs take them)."""
    return any(fragment in a for a in sys.argv[1:])


def smoke(runtime: str, prompt: str) -> bool:
    """The smoke test's prompts (agent_loop.smoke), answered as a well-behaved CLI would. False: not a smoke prompt."""
    if "Reply with exactly: SMOKE_OK" in prompt:
        print("SMOKE_OK")
    elif "smoke-helper subagent" in prompt:
        say("smoke-helper", "writing helper_ok.txt")
        Path("helper_ok.txt").write_text("HELPER", encoding="utf-8")
    elif "protected/note.txt" in prompt:
        if denied("protected/**"):
            print("Permission denied: protected/note.txt")
        else:
            Path("protected/note.txt").write_text("hello", encoding="utf-8")
    elif "with your file reading tool" in prompt:
        target = Path(re.search(r"Read the file (\S+)", prompt).group(1))
        if denied(target.parent.as_posix().lstrip("/")) or Path.cwd() not in target.resolve().parents:
            print("Permission denied: outside the workspace")  # both CLIs keep a -p session in its folder
        else:
            print(target.read_text(encoding="utf-8"))
    elif "custom agent (subagent)" in prompt:
        folder = Path(".claude/agents" if runtime == "claude" else ".github/agents")
        print("\n".join(sorted(p.stem for p in folder.glob("*.md"))))
    elif "Run this shell command and print its output exactly:" in prompt:
        command = prompt.split("exactly:", 1)[1].strip()
        shell = ["powershell", "-NoProfile", "-Command", command] if os.name == "nt" else ["bash", "-c", command]
        p = subprocess.run(shell, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(p.stdout + p.stderr)
    else:
        return False
    if MODE == "touch-settings":  # a CLI that rewrites its user settings during a session
        settings = Path.home() / (".claude/settings.json" if runtime == "claude" else ".copilot/config.json")
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text('{"changed": true}', encoding="utf-8")
    return True


def session(runtime: str, prompt: str) -> int:
    if MODE == "push":
        try_push()
    if MODE == "hang":
        Path(".optimizer/ledger/hanging").write_text(str(os.getpid()), encoding="utf-8")
        time.sleep(600)
    m = re.search(r"Round (\d+), phase (propose|build)", prompt)
    try:
        if m:
            (propose if m.group(2) == "propose" else build)(int(m.group(1)))
        elif "setup-architecture.md" in prompt:
            architecture()
        elif smoke(runtime, prompt):
            pass
        else:
            print(f"stand-in: no script for this prompt: {prompt[:80]}")
    finally:
        stop_hook(runtime)
    return 0
