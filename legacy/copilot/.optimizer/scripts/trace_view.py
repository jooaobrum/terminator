"""List the steps of one MLflow trace with stable numbers, or show one step in full.

    python .optimizer/scripts/trace_view.py <trace_id>            # numbered steps, one line each
    python .optimizer/scripts/trace_view.py <trace_id> --span 7   # step 7 in full (inputs, outputs, attributes)

Steps are spans ordered by start time; the number printed is what diagnoses cite as `failure_point.step`.
Idea adapted from NVIDIA-NeMo/labs-agent-experimenter scripts/trace_spans.py (Apache-2.0, see
.optimizer/licenses/); rewritten for MLflow traces.
"""
import argparse
import json
import sys

from common import RESULTS_DIR, load_config, read_jsonl, trace_store_uri

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("trace_id")
parser.add_argument("--span", type=int, help="show this step in full")
parser.add_argument("--max-chars", type=int, default=8000, help="cap for --span output fields")
args = parser.parse_args()

import mlflow  # noqa: E402

# Only traces of train runs and build review passes are viewable: val, guard and test stay held out.
allowed = {r.get("trace_id") for f in list(RESULTS_DIR.glob("*/train.jsonl")) + list(RESULTS_DIR.glob("*/review_pass*.jsonl"))
           for r in read_jsonl(f)}
if args.trace_id not in allowed:
    sys.exit(f"{args.trace_id} is not the trace of a train or review run: only those can be viewed.")
mlflow.set_tracking_uri(trace_store_uri(load_config()))
try:
    trace = mlflow.MlflowClient().get_trace(args.trace_id)
except Exception as exc:  # noqa: BLE001
    sys.exit(f"Cannot load trace {args.trace_id}: {exc}")

spans = sorted(trace.data.spans, key=lambda s: s.start_time_ns)
depth = {}
for s in spans:
    depth[s.span_id] = depth.get(s.parent_id, -1) + 1 if s.parent_id else 0


def short(value, n=160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3] + "..."


if args.span is None:
    t0 = spans[0].start_time_ns if spans else 0
    print(f"trace {args.trace_id}: {len(spans)} steps (inputs/outputs truncated; full step: --span N)")
    for i, s in enumerate(spans):
        ms = (s.end_time_ns - s.start_time_ns) / 1e6 if s.end_time_ns else 0
        status = str(s.status.status_code).rsplit(".", 1)[-1]
        flag = "" if status in ("OK", "UNSET") else f" [{status}]"
        print(f"{i:>3} {'  ' * depth[s.span_id]}{s.span_type or 'SPAN'} {s.name}{flag} "
              f"(+{(s.start_time_ns - t0) / 1e9:.1f}s, {ms:.0f}ms) in={short(s.inputs, 120)} out={short(s.outputs, 160)}")
else:
    if not 0 <= args.span < len(spans):
        sys.exit(f"--span must be between 0 and {len(spans) - 1}")
    s = spans[args.span]

    def full(value) -> str:
        text = json.dumps(value, ensure_ascii=False, indent=1, default=str)
        return text if len(text) <= args.max_chars else text[: args.max_chars] + f"\n... ({len(text)} chars, truncated)"

    print(f"step {args.span}: {s.span_type} {s.name} status={s.status.status_code} {s.status.description or ''}")
    print("--- inputs\n" + full(s.inputs))
    print("--- outputs\n" + full(s.outputs))
    attrs = {k: v for k, v in (s.attributes or {}).items() if not k.startswith("mlflow.")}
    if attrs:
        print("--- attributes\n" + full(attrs))
