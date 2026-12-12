"""Compare a candidate with its parent, case by case, and record the decision in the ledger.

    python .optimizer/scripts/compare.py --candidate c003 --split train --ids q12,q17
    python .optimizer/scripts/compare.py --candidate c003 --split val
    python .optimizer/scripts/compare.py --candidate c003 --split guard

A case counts as PASS for a candidate only if every run of that case passed.
The parent's status comes from its own results on that split; when the parent was never
run on a case, the baseline label is used (guard = pass, val/train = fail).

Rules (agreed in the design):
  train  eligible if at least 1 target case flips to PASS and none flips to fail.
         Also records coverage = target flips / all train cases the parent fails.
  val    eligible if (flips to PASS - flips to fail) >= required and guideline drops <= gains, where
         required = promotion threshold + complexity units // complexity.branches_per_case
         (structural candidates use complexity.structural_branches_per_case).
         score = net gain - complexity units / branches_per_case: the build step promotes the best score.
         transfer = val net gain / train flips (low transfer = rules fitted to train).
  consolidate candidates: eligible on train and val with no flip to fail, no guideline drop beyond
         gains, and fewer rules than before (complexity units < 0).
  guard  eligible if no case failed twice (confirmed regression) and no case is waiting
         for its confirmation rerun. A case that failed once must be rerun with
         eval.py --ids before deciding.
"""
import argparse
import json
import sys

from common import CANDIDATES_DIR, RESULTS_DIR, load_config, now, private_dir, read_jsonl, read_yaml, write_yaml, STATE_FILE

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--candidate", required=True)
parser.add_argument("--split", required=True, choices=["train", "val", "guard"])
parser.add_argument("--ids", default="", help="train only: the target case ids of the hypothesis")
args = parser.parse_args()

cfg = load_config()
state = read_yaml(STATE_FILE)
cand_file = CANDIDATES_DIR / f"{args.candidate}.yaml"
cand = read_yaml(cand_file)
if not cand:
    sys.exit(f"Unknown candidate {args.candidate}")
parent = cand["parent"]


def results_for(cid: str) -> list:
    if args.split == "train":
        return read_jsonl(RESULTS_DIR / cid / "train.jsonl")
    return read_jsonl(private_dir(cfg) / "results" / cid / f"{args.split}.jsonl")


def per_case(rows: list) -> dict:
    """case id -> {"passed": all runs passed, "guidelines_ok": all runs ok, "fails": n failed runs, "runs": n}"""
    out = {}
    for r in rows:
        s = out.setdefault(r["id"], {"passed": True, "guidelines_ok": True, "fails": 0, "runs": 0})
        s["runs"] += 1
        s["passed"] &= r["passed"]
        s["guidelines_ok"] &= r["guidelines_ok"]
        s["fails"] += 0 if (r["passed"] and r["guidelines_ok"]) else 1
    return out


def per_case_parent_train() -> dict:
    return per_case(read_jsonl(RESULTS_DIR / parent / "train.jsonl"))


mine = per_case(results_for(args.candidate))
if not mine:
    sys.exit(f"{args.candidate} has no {args.split} results. Run eval.py first.")
theirs = per_case(results_for(parent))
default_pass = args.split == "guard"
ids = args.ids.split(",") if args.ids else sorted(mine)

gains, losses, g_gains, g_drops = [], [], [], []
for cid in ids:
    if cid not in mine:
        sys.exit(f"{args.candidate} has no result for {cid}. Run eval.py --ids {cid} first.")
    p = theirs.get(cid, {"passed": default_pass, "guidelines_ok": True})
    m = mine[cid]
    if m["passed"] and not p["passed"]:
        gains.append(cid)
    if p["passed"] and not m["passed"]:
        losses.append(cid)
    if m["guidelines_ok"] and not p["guidelines_ok"]:
        g_gains.append(cid)
    if p["guidelines_ok"] and not m["guidelines_ok"]:
        g_drops.append(cid)

kind = cand.get("kind")
units = (cand.get("complexity_added") or {}).get("units", 0)
ccfg = cfg.get("complexity", {})
branches_per_case = ccfg.get("structural_branches_per_case", 6) if kind == "structural" else ccfg.get("branches_per_case", 3)
report = {"compared_with": parent, "cases": len(ids), "flips_to_pass": gains, "flips_to_fail": losses,
          "guideline_gains": g_gains, "guideline_drops": g_drops, "at": now()}

if args.split == "train":
    parent_failing = sum(1 for v in per_case_parent_train().values() if not v["passed"]) or len(ids)
    report.update(coverage_of_remaining=round(len(gains) / parent_failing, 2), parent_failing=parent_failing)
    report["eligible"] = (not losses) if kind == "consolidate" else (len(gains) >= 1 and not losses)
elif args.split == "val":
    net = len(gains) - len(losses)
    required = state["promotion_threshold"] + max(units, 0) // branches_per_case
    train_gain = len(cand.get("eval", {}).get("train", {}).get("flips_to_pass", []))
    report.update(net_gain=net, threshold=state["promotion_threshold"], complexity_units=units, required=required,
                  score=round(net - max(units, 0) / branches_per_case, 2),
                  transfer=round(net / train_gain, 2) if train_gain else None)
    if kind == "consolidate":
        report["eligible"] = not losses and len(g_drops) <= len(g_gains) and units < 0
    else:
        report["eligible"] = net >= required and len(g_drops) <= len(g_gains)
else:  # guard
    # Only cases the parent passed can regress.
    parent_ok = [c for c in ids if theirs.get(c, {"passed": True, "guidelines_ok": True})["passed"]
                 and theirs.get(c, {"passed": True, "guidelines_ok": True})["guidelines_ok"]]
    confirmed = [c for c in parent_ok if mine[c]["fails"] >= 2]
    pending = [c for c in parent_ok if mine[c]["fails"] == 1 and mine[c]["runs"] == 1]
    report.update(confirmed_regressions=confirmed, needs_rerun=pending)
    report["eligible"] = not confirmed and not pending

cand.setdefault("eval", {})[args.split] = report
cand["updated_at"] = now()
write_yaml(cand_file, cand)

print(json.dumps(report, indent=1))
if args.split == "guard" and report.get("needs_rerun"):
    print(f"\nRerun before deciding: python .optimizer/scripts/eval.py --candidates {args.candidate} "
          f"--split guard --ids {','.join(report['needs_rerun'])}")
print(f"\n{args.candidate} {args.split}: {'ELIGIBLE' if report['eligible'] else 'NOT eligible'}")
