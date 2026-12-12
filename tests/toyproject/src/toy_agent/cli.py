"""python -m toy_agent.cli --question "What is 5 plus 7?" --json

Reads the operator words from config/operators.json (relative to the working directory: the candidate's worktree).
When MLFLOW_TRACKING_URI is set it logs one trace per question, as a real agent would.
"""
import argparse
import json
import os
import re
from pathlib import Path

OPS = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b}


def answer(question: str) -> str:
    words = json.loads(Path("config/operators.json").read_text(encoding="utf-8"))
    m = re.search(r"(-?\d+)\s+(.+?)\s+(-?\d+)", question)
    if not m:
        return "I cannot parse that question."
    a, word, b = int(m.group(1)), m.group(2).strip().lower(), int(m.group(3))
    op = words.get(word)
    if op not in OPS:
        return f"I do not know the operation '{word}'."
    return f"The answer is {OPS[op](a, b)}."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--question", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    trace_id = None
    if os.environ.get("MLFLOW_TRACKING_URI"):
        import mlflow

        with mlflow.start_span("toy_agent") as span:
            span.set_inputs({"question": args.question})
            text = answer(args.question)
            span.set_outputs({"answer": text})
        trace_id = span.trace_id
    else:
        text = answer(args.question)
    print(json.dumps({"answer": text, "trace_id": trace_id}) if args.json else text)


if __name__ == "__main__":
    main()
