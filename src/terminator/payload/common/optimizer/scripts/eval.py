"""Evaluate one or more candidates on a split. Used by the optimizer and by you.

    python .optimizer/scripts/eval.py --candidates c003,c004 --split train --ids q12,q17
    python .optimizer/scripts/eval.py --candidates c003 --split val
    python .optimizer/scripts/eval.py --candidates c003 --split guard --sample 10
    python .optimizer/scripts/eval.py --candidates c003 --split guard --ids q40   # rerun one case
    python .optimizer/scripts/eval.py --candidates c003 --review 1                # builder review pass

review N: the builder's check before `ledger.py built`. The set is fixed by the harness, not the
builder: the candidate's target train cases plus `builder.review_controls` other train cases
(runtime health only). Results go to .optimizer/results/<cid>/review_pass<N>.jsonl with answers,
trace ids and judge notes, and never count in compare.py.

train: full results (answer, trace id, judge notes) go to .optimizer/results/<cid>/train.jsonl.
val/guard: full results stay in the private dir; the repo only gets pass/fail per case.
test: refused here. Only final_eval.py (human) touches it.
Every call appends new runs; nothing is overwritten.
"""
import argparse
import sys
from collections import Counter

from common import (
    CANDIDATES_DIR, RESULTS_DIR, ROOT, append_jsonl, load_config, load_split, log_mlflow, private_dir,
    read_jsonl, read_yaml, redact, run_cases, stratified_sample, test_set_changed, TEST_SET_CHANGED,
)

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--candidates", required=True, help="comma-separated candidate ids, e.g. c003,c004")
parser.add_argument("--split", default="train", choices=["train", "val", "guard", "test"])
parser.add_argument("--review", type=int, default=0, help="builder review pass number (train targets + controls)")
parser.add_argument("--ids", default="", help="only these case ids (comma-separated)")
parser.add_argument("--sample", type=int, default=0, help="guard only: fixed stratified sample size")
args = parser.parse_args()

if args.split == "test":
    sys.exit("The test split is frozen. Only a human runs it, with final_eval.py.")

cfg = load_config()
if test_set_changed(cfg):  # also checked here: an orchestrator in a chat runs eval.py without terminator run
    print("test set changed: it no longer matches the hash recorded at baseline. Stop.", file=sys.stderr)
    sys.exit(TEST_SET_CHANGED)
if args.review:
    if args.split != "train" or "," in args.candidates or args.ids or args.sample:
        sys.exit("--review takes one candidate and no --split/--ids/--sample: the harness picks the cases.")
    cid = args.candidates
    cand = read_yaml(CANDIDATES_DIR / f"{cid}.yaml")
    if not cand or not cand.get("worktree") or cand["status"] not in ("approved", "built"):
        sys.exit(f"{cid}: review needs an approved candidate with a worktree (ledger.py worktree {cid}).")
    out = RESULTS_DIR / cid / f"review_pass{args.review}.jsonl"
    if out.exists():
        sys.exit(f"{out.relative_to(ROOT)} exists: use the next pass number.")
    train = load_split(cfg, "train")
    targets = [c for c in train if c["id"] in cand["target_case_ids"]]
    others = sorted((c for c in train if c["id"] not in cand["target_case_ids"]), key=lambda c: c["id"])
    controls = others[: cfg.get("builder", {}).get("review_controls", 2)]
    print(f"Review pass {args.review} of {cid}: targets {[c['id'] for c in targets]}, controls {[c['id'] for c in controls]}")
    rows = run_cases(cfg, [(cid, ROOT / cand["worktree"], c, 0) for c in targets + controls])
    for r in rows:
        r["role"] = "target" if r["id"] in cand["target_case_ids"] else "control"
    append_jsonl(out, rows)
    log_mlflow(cfg, f"{cid}-review{args.review}", {"candidate": cid, "split": "review"}, rows, rows)
    for r in sorted(rows, key=lambda r: (r["role"], r["id"])):
        if r["error"]:
            status = "ERROR " + r["error"][:120]
        elif r["role"] == "control":
            status = "ran ok (controls only check that it runs)"
        else:
            status = "PASS" if r["passed"] else "fail"
        print(f"  [{r['role']}] {r['id']}: {status} | trace {r['trace_id']} | answer: {str(r['answer'])[:160]!r}")
    print(f"\nFull rows: {out.relative_to(ROOT)}. Controls only check that the candidate still runs (no error).")
    sys.exit(0)

cases = load_split(cfg, args.split)
if args.ids:
    wanted = set(args.ids.split(","))
    unknown = wanted - {c["id"] for c in cases}
    if unknown:
        sys.exit(f"Unknown ids for split {args.split}: {sorted(unknown)}")
    cases = [c for c in cases if c["id"] in wanted]
elif args.sample:
    cases = stratified_sample(cases, lambda c: c["origin"], args.sample, cfg["data"]["seed"])

jobs = []
for cid in args.candidates.split(","):
    cand = read_yaml(CANDIDATES_DIR / f"{cid}.yaml")
    if not cand:
        sys.exit(f"Unknown candidate {cid}")
    if cand["status"] not in ("built", "promoted"):
        sys.exit(f"{cid} has status '{cand['status']}': only built or promoted candidates are evaluated.")
    agent_root = ROOT / cand["worktree"]
    previous = read_jsonl(private_dir(cfg) / "results" / cid / f"{args.split}.jsonl") if args.split != "train" \
        else read_jsonl(RESULTS_DIR / cid / "train.jsonl")
    runs_so_far = Counter(r["id"] for r in previous)
    jobs += [(cid, agent_root, case, runs_so_far[case["id"]]) for case in cases]

print(f"Evaluating {args.candidates} on {args.split}: {len(jobs)} runs")
results = run_cases(cfg, jobs)

for cid in args.candidates.split(","):
    rows = [r for r in results if r["candidate"] == cid]
    if args.split == "train":
        append_jsonl(RESULTS_DIR / cid / "train.jsonl", rows)
        run_id = log_mlflow(cfg, f"{cid}-train", {"candidate": cid, "split": "train"}, rows, rows)
    else:
        append_jsonl(private_dir(cfg) / "results" / cid / f"{args.split}.jsonl", rows)
        append_jsonl(RESULTS_DIR / cid / f"{args.split}.jsonl", [redact(r) for r in rows])
        run_id = log_mlflow(cfg, f"{cid}-{args.split}", {"candidate": cid, "split": args.split}, rows)
    n = len(rows)
    print(f"\n{cid} on {args.split}: {sum(r['passed'] for r in rows)}/{n} PASS, "
          f"{sum(r['guidelines_ok'] for r in rows)}/{n} guidelines ok, "
          f"{sum(1 for r in rows if r['error'])} errors, MLflow run {run_id}")
    for r in sorted(rows, key=lambda r: r["id"]):
        print(f"  {r['id']}: {'PASS' if r['passed'] else 'fail'}{' (guidelines fail)' if not r['guidelines_ok'] else ''}")
