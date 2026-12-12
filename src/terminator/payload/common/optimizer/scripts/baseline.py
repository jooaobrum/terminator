"""One-time setup, run by a human: baseline twice, label every case, split, freeze.

    python .optimizer/scripts/baseline.py

What it does:
1. Creates worktree c000 at the current commit (the baseline agent).
2. Runs every case twice and labels it: stable-pass (2/2), stable-fail (0/2), flaky (1/2).
3. Freezes a test set stratified by origin and label, then splits the rest by role:
   stable-pass -> guard (protection), stable-fail -> train / val, flaky -> tracked only.
4. Writes test/val/guard and their hashes to the private dir (outside the repo),
   train to .optimizer/data/train.jsonl, and the promotion threshold to the ledger.
5. Hashes the protected files so run_optimizer.sh can detect tampering.
"""
import argparse
import json
import math
import random
import sys

from common import (
    CANDIDATES_DIR, OPT, RESULTS_DIR, ROOT, STATE_FILE, WORKTREES_DIR, git, load_config, log_mlflow,
    TEST_SET_CHANGED, now, private_dir, redact, sha256_file, sha256_protected, stratified_sample, write_jsonl,
    test_set_changed, write_yaml,
)

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--force", action="store_true", help="overwrite an existing private dir split")
args = parser.parse_args()

cfg = load_config()
pdir = private_dir(cfg)
if test_set_changed(cfg) and not args.force:  # criterion 33
    print(f"test set changed: {pdir / 'test.jsonl'} differs from the hash recorded at baseline.\n"
          "Restore it from your backup; only a new baseline (terminator baseline --force) records a new one.", file=sys.stderr)
    sys.exit(TEST_SET_CHANGED)
if (pdir / "hashes.json").exists() and not args.force:
    sys.exit(f"{pdir} already holds a frozen split. Use --force only if you really want a new baseline.")

# --- 1. Baseline worktree --------------------------------------------------------------
sys.path.insert(0, str(OPT))
import adapter  # noqa: E402 - the user's adapter maps their dataset to harness cases

cases = adapter.load_cases(cfg)
required = {"id", "question", "expected_facts", "origin"}
bad = [c.get("id", "?") for c in cases if not required <= c.keys()]
if bad:
    sys.exit(f"Cases missing fields {sorted(required)}: {bad[:10]}")
bad_origin = sorted({c["origin"] for c in cases} - {"regression", "capability"})
if bad_origin:
    sys.exit(f"origin must be 'regression' or 'capability', got {bad_origin}. Fix the mapping in adapter.load_cases.")
if len({c["id"] for c in cases}) != len(cases):
    sys.exit("Duplicate case ids in cases file.")
only = cfg["data"].get("only_ids") or []
if only:  # pilot mode: keep a handful of cases
    missing = set(only) - {c["id"] for c in cases}
    if missing:
        sys.exit(f"data.only_ids not found in the dataset: {sorted(missing)}")
    cases = [c for c in cases if c["id"] in set(only)]

baseline_commit = git("rev-parse", "HEAD")
c000_root = WORKTREES_DIR / "c000"
if not c000_root.exists():
    git("worktree", "add", "--detach", str(c000_root), baseline_commit)

# --- 2. Two baseline runs on every case -------------------------------------------------
print(f"Baseline: {len(cases)} cases x 2 runs at commit {baseline_commit[:8]}")
from common import run_cases  # imported here so the adapter loads only when needed

jobs = [("c000", c000_root, case, run_idx) for run_idx in (0, 1) for case in cases]
results = run_cases(cfg, jobs)

labels = {}
for case in cases:
    runs = [r for r in results if r["id"] == case["id"]]
    passes = sum(r["passed"] for r in runs)
    labels[case["id"]] = "stable-pass" if passes == 2 else ("stable-fail" if passes == 0 else "flaky")

# --- 3. Split by role -------------------------------------------------------------------
seed = cfg["data"]["seed"]
test = stratified_sample(cases, lambda c: (c["origin"], labels[c["id"]]), cfg["data"]["test_size"], seed)
test_ids = {c["id"] for c in test}
rest = [c for c in cases if c["id"] not in test_ids]

guard = [c for c in rest if labels[c["id"]] == "stable-pass"]
flaky = [c for c in rest if labels[c["id"]] == "flaky"]
failing = [c for c in rest if labels[c["id"]] == "stable-fail"]
random.Random(seed).shuffle(failing)
n_train = math.ceil(len(failing) * cfg["data"]["train_fraction_of_failures"])
train, val = failing[:n_train], failing[n_train:]

# --- 4. Write everything ----------------------------------------------------------------
pdir.mkdir(parents=True, exist_ok=True)
for name, rows in (("test", test), ("val", val), ("guard", guard)):
    write_jsonl(pdir / f"{name}.jsonl", rows)
(pdir / "labels.json").write_text(json.dumps(labels, indent=1), encoding="utf-8")
(pdir / "hashes.json").write_text(json.dumps(
    {f"{n}.jsonl": sha256_file(pdir / f"{n}.jsonl") for n in ("test", "val", "guard")}, indent=1), encoding="utf-8")

split_of = {c["id"]: s for s, rows in (("test", test), ("val", val), ("guard", guard), ("train", train), ("flaky", flaky)) for c in rows}
write_jsonl(pdir / "baseline_results.jsonl", results)          # full, all splits (human only)
for split in ("val", "guard"):
    rows = [r for r in results if split_of[r["id"]] == split]
    write_jsonl(pdir / "results" / "c000" / f"{split}.jsonl", rows)
    write_jsonl(RESULTS_DIR / "c000" / f"{split}.jsonl", [redact(r) for r in rows])
write_jsonl(RESULTS_DIR / "c000" / "train.jsonl", [r for r in results if split_of[r["id"]] == "train"])

write_jsonl(OPT / "data" / "train.jsonl", train)
(OPT / "data" / "flaky_ids.json").write_text(json.dumps(sorted(c["id"] for c in flaky), indent=1), encoding="utf-8")

# Noise: share of flaky cases among all cases, projected on the val size.
flaky_rate = sum(1 for v in labels.values() if v == "flaky") / len(labels)
threshold = max(cfg["promotion"]["min_net_gain"], math.ceil(flaky_rate * len(val)) + 1)
if cfg["promotion"].get("override_threshold"):  # pilot mode only
    threshold = cfg["promotion"]["override_threshold"]

write_yaml(CANDIDATES_DIR / "c000.yaml", {
    "id": "c000", "parent": None, "round": 0, "status": "promoted", "title": "baseline",
    "commit": baseline_commit, "worktree": str(c000_root.relative_to(ROOT)), "created_at": now(),
})
write_yaml(STATE_FILE, {
    "baseline_commit": baseline_commit,
    "best": "c000",
    "promotion_threshold": threshold,
    "flaky_rate": round(flaky_rate, 3),
    "split_sizes": {"test": len(test), "train": len(train), "val": len(val), "guard": len(guard), "flaky": len(flaky)},
    "current_round": 1,
    "rounds": {},
    "created_at": now(),
})

# Protected files hash, stored privately so the optimizer cannot rewrite both copies.
(pdir / "protected.sha256.json").write_text(json.dumps(sha256_protected(cfg), indent=1), encoding="utf-8")

run_id = log_mlflow(cfg, "c000-baseline", {"candidate": "c000", "split": "all", "runs": 2}, results)

# --- 5. Report --------------------------------------------------------------------------
print("\nBaseline done.")
print(f"  labels: {sum(v == 'stable-pass' for v in labels.values())} stable-pass, "
      f"{sum(v == 'stable-fail' for v in labels.values())} stable-fail, {sum(v == 'flaky' for v in labels.values())} flaky")
print(f"  splits: test {len(test)} (private), train {len(train)}, val {len(val)} (private), "
      f"guard {len(guard)} (private), flaky {len(flaky)} (not gating)")
print(f"  promotion threshold: net +{threshold} cases on val (flaky rate {flaky_rate:.0%})")
print(f"  MLflow run: {run_id}")
if not (OPT / "architecture.md").exists():
    print("  WARNING: .optimizer/architecture.md is missing. The proposer reasons on it: "
          "follow .optimizer/procedures/setup-architecture.md before the loop.")
if len(train) < 20:
    print(f"  WARNING: only {len(train)} failing cases in train. Consider adding reviewed synthetic cases "
          "(.optimizer/procedures/generate-synthetic-cases.md).")
if threshold > len(val):
    print(f"  BLOCKER: the threshold (+{threshold}) is larger than val ({len(val)} cases): no candidate can ever be "
          "promoted. Add failing cases (real or reviewed synthetic) and rerun baseline.py --force before the loop.")
elif len(val) < 8:
    print(f"  WARNING: val has {len(val)} cases; only large gains will be detectable.")
