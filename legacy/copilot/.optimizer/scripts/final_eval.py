"""Final check, run by a human only: best candidate on the full guard set and the frozen test set.

    python .optimizer/scripts/final_eval.py --candidate c007

Runs the candidate once on every guard case and every test case, compares the test pass
rate with the baseline (2 runs at setup), and writes the verdict to the ledger state.
If the gain does not show on test, do not merge: the improvement did not generalize.
"""
import argparse
import json
import sys

from common import (
    CANDIDATES_DIR, ROOT, STATE_FILE, append_jsonl, load_config, load_split, log_mlflow, now, private_dir,
    read_jsonl, read_yaml, run_cases, write_yaml,
)

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--candidate", required=True)
args = parser.parse_args()

if not sys.stdin.isatty():
    sys.exit("final_eval.py is for a human at the terminal, not for the optimizer.")

cfg = load_config()
pdir = private_dir(cfg)
cand = read_yaml(CANDIDATES_DIR / f"{args.candidate}.yaml")
if cand.get("status") != "promoted":
    sys.exit(f"{args.candidate} is not promoted.")
agent_root = ROOT / cand["worktree"]

test, guard = load_split(cfg, "test"), load_split(cfg, "guard")
jobs = [(args.candidate, agent_root, c, 0) for c in test + guard]
print(f"Final eval of {args.candidate}: {len(test)} test + {len(guard)} guard cases")
results = run_cases(cfg, jobs)
append_jsonl(pdir / "results" / args.candidate / "final.jsonl", results)

test_ids = {c["id"] for c in test}
baseline = [r for r in read_jsonl(pdir / "baseline_results.jsonl") if r["id"] in test_ids]
labels = json.loads((pdir / "labels.json").read_text(encoding="utf-8"))
mine_test = {r["id"]: r for r in results if r["id"] in test_ids}
mine_guard = [r for r in results if r["id"] not in test_ids]

base_rate = sum(r["passed"] for r in baseline) / len(baseline)
base_g = sum(r["guidelines_ok"] for r in baseline) / len(baseline)
new_rate = sum(r["passed"] for r in mine_test.values()) / len(mine_test)
new_g = sum(r["guidelines_ok"] for r in mine_test.values()) / len(mine_test)
to_pass = [i for i, r in mine_test.items() if r["passed"] and labels[i] == "stable-fail"]
to_fail = [i for i, r in mine_test.items() if not r["passed"] and labels[i] == "stable-pass"]
guard_fails = [r["id"] for r in mine_guard if not (r["passed"] and r["guidelines_ok"])]

verdict = {
    "candidate": args.candidate, "at": now(),
    "test_pass_rate": {"baseline": round(base_rate, 3), "candidate": round(new_rate, 3)},
    "test_guidelines_rate": {"baseline": round(base_g, 3), "candidate": round(new_g, 3)},
    "test_flips_to_pass": to_pass, "test_flips_to_fail": to_fail,
    "guard_failures": guard_fails,
    "generalizes": len(to_pass) - len(to_fail) > 0 and new_g >= base_g - 0.05,
}
state = read_yaml(STATE_FILE)
state["final"] = verdict
write_yaml(STATE_FILE, state)
log_mlflow(cfg, f"{args.candidate}-final", {"candidate": args.candidate, "split": "test+guard"}, results)

print(json.dumps(verdict, indent=1))
print("\nGeneralizes: merge the branch after reviewing the diff." if verdict["generalizes"]
      else "\nDoes NOT generalize: do not merge. Record why in lessons/harness-lessons.md.")
if guard_fails:
    print(f"Guard cases failing once: {guard_fails}. Rerun them before merging (single runs are noisy).")
