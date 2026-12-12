"""Adapter of the toy agent (the user's file: written once at setup, protected from the optimizer)."""
import json
import os
import subprocess
import sys
from pathlib import Path


def load_cases(cfg: dict) -> list:
    path = Path(__file__).resolve().parents[1] / cfg["data"]["cases_file"]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_case(case: dict, agent_root: Path, timeout_s: int) -> dict:
    proc = subprocess.run(
        [sys.executable, "-m", "toy_agent.cli", "--question", case["question"], "--json"],
        cwd=agent_root,
        env={**os.environ, "PYTHONPATH": str(agent_root / "src"), "MLFLOW_TRACKING_URI": os.environ["OPTIMIZER_TRACE_URI"],
             "MLFLOW_ENABLE_ASYNC_TRACE_LOGGING": "false", "PYTHONUTF8": "1"},
        capture_output=True, text=True, encoding="utf-8", timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:])
    output = json.loads(proc.stdout.strip().splitlines()[-1])
    missing = [f for f in case["expected_facts"] if f not in output["answer"]]
    verdict = "PASS" if not missing else "FAIL"
    return {
        "verdict": verdict, "passed": verdict == "PASS", "guidelines_ok": output["answer"].endswith("."),
        "answer": output["answer"], "trace_id": output.get("trace_id"),
        "judge_notes": "all expected facts present" if not missing else f"missing facts: {missing}",
    }
