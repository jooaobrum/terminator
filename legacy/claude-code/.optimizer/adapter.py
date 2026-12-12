"""Adapter between the harness and YOUR agent and eval. This is the only file you must implement.

load_cases(cfg) is called once by baseline.py. It reads YOUR dataset (in its own schema) and
returns one dict per case with the harness fields below, plus the original record under "raw":
    id               str, unique and stable
    question         str
    expected_facts   list[str] (if your dataset has a reference answer, use [reference_answer])
    origin           "regression" (positive user feedback) | "capability" (user marked fail)
    feedback_category, feedback_note   optional
    raw              dict, the original record, untouched (run_case can use any field from it)

The harness calls run_case() once per case and per candidate. agent_root is a git
worktree with that candidate's version of your repo, so the agent MUST be run from
agent_root (subprocess with cwd=agent_root), never imported from the main checkout.

run_case() must return a dict with:
    verdict        "PASS" | "PARTIAL" | "FAIL"   (PARTIAL counts as a failure)
    passed         bool, True only for PASS
    guidelines_ok  bool, result of your guidelines rubric
    answer         str, the agent's final answer (shown to the optimizer for train cases only)
    trace_id       str | None, MLflow trace id if your agent logs traces
    judge_notes    str | None, why the judge decided (train cases only)

Raise an exception for transient problems (timeouts, rate limits): the harness retries
and, if it keeps failing, records the case as a failure.

The optimizer cannot edit this file (it is a protected path).
"""
import json
import os
import random
import subprocess
import sys
from pathlib import Path


def load_cases(cfg: dict) -> list:
    # Default: read harness-shaped JSONL. Replace with a mapping from your own dataset schema.
    # Prefer reading a frozen snapshot (a file in the repo) so the baseline is reproducible.
    path = Path(__file__).resolve().parents[1] / cfg["data"]["cases_file"]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_case(case: dict, agent_root: Path, timeout_s: int) -> dict:
    # Plumbing test mode: fake verdicts, no tokens spent. Use it once before the real run.
    if os.environ.get("OPTIMIZER_DRY_RUN") == "1":
        passed = random.random() < 0.7
        return {
            "verdict": "PASS" if passed else "FAIL",
            "passed": passed,
            "guidelines_ok": random.random() < 0.9,
            "answer": f"[dry-run answer for {case['id']}]",
            "trace_id": None,
            "judge_notes": "dry run",
        }

    # 1. Run the agent from this candidate's worktree.
    #    TODO: replace the command with how your agent answers one question and prints JSON
    #    like {"answer": "...", "trace_id": "..."}.
    proc = subprocess.run(
        [sys.executable, "-m", "my_agent.cli", "--question", case["question"], "--json"],
        cwd=agent_root,
        # Traces go to the private store set by the harness (OPTIMIZER_TRACE_URI), never to the repo:
        # a trace holds the question and the answer, so val/guard/test traces must stay unreadable.
        env={**os.environ, "PYTHONPATH": str(agent_root / "src"),
             "MLFLOW_TRACKING_URI": os.environ["OPTIMIZER_TRACE_URI"], "MLFLOW_ENABLE_ASYNC_TRACE_LOGGING": "false", "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",  # Windows would otherwise decode the agent's output as cp1252
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:])
    output = json.loads(proc.stdout)

    # 2. Judge the answer with your existing evaluators.
    #    TODO: plug your correctness judge (expected_facts -> PASS/PARTIAL/FAIL) and your
    #    guidelines rubric. Keep the same judges you use to report to management.
    verdict, judge_notes = judge_correctness(case["question"], output["answer"], case["expected_facts"])
    guidelines_ok = judge_guidelines(case["question"], output["answer"])

    return {
        "verdict": verdict,
        "passed": verdict == "PASS",
        "guidelines_ok": guidelines_ok,
        "answer": output["answer"],
        "trace_id": output.get("trace_id"),
        "judge_notes": judge_notes,
    }


def judge_correctness(question: str, answer: str, expected_facts: list) -> tuple:
    raise NotImplementedError("Plug your correctness judge here (return verdict, notes).")


def judge_guidelines(question: str, answer: str) -> bool:
    raise NotImplementedError("Plug your guidelines rubric here (return True if all guidelines pass).")
