"""Goal tree and trajectory scores: partial credit for the phases of a run, not only its final answer.

The goal tree (.optimizer/goal_tree.json) splits a correct run of the target agent into 2-3 ordered phases
(for example: find the evidence -> compute or reason -> answer), each with a weight. The trajectory-scorer
agent reads a train run's trace and scores each phase from 0 to 1, comparing the parent and the candidate on
the same case. The final answer still decides promotion; these scores show where a candidate improved
(or regressed) even when the final answer did not move yet.

    python .optimizer/scripts/goal_tree.py check
        validate .optimizer/goal_tree.json (shape, weights, observable goals)
    python .optimizer/scripts/goal_tree.py record <scores.json> --case Q12 --candidates c000,c004
        validate one scorer output and append it to .optimizer/results/<cid>/trajectory.jsonl
    python .optimizer/scripts/goal_tree.py summary --candidate c004
        per-phase averages of the candidate and its parent on the cases both were scored on,
        stored in the candidate's ledger record (eval.trajectory)
    python .optimizer/scripts/goal_tree.py pending --candidates c004,c005
        train target cases that still need a trajectory score (used by the ledger gate)

Adapted from NVIDIA-NeMo/labs-agent-experimenter scripts/goal_tree.py and references/goal-tree.md,
references/trajectory-scoring.md (Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0,
see .optimizer/licenses/). Simplified: one tree per agent, absolute 0-1 scores per run.
"""
import argparse
import json
import sys

from common import CANDIDATES_DIR, OPT, RESULTS_DIR, load_config, now, read_jsonl, read_yaml, append_jsonl, write_yaml

TREE_FILE = OPT / "goal_tree.json"
MIN_PHASES, MAX_PHASES = 2, 3


def load_tree() -> dict:
    if not TREE_FILE.exists():
        sys.exit(f"No goal tree yet: {TREE_FILE.relative_to(OPT.parent)} (the goal-tree agent writes it in round 1).")
    try:
        return json.loads(TREE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        sys.exit(f"goal_tree.json is not valid JSON: {exc}")


def check_tree(tree: dict) -> list:
    """Problems with the tree, empty if it is fine. Returns the phases (leaves) when valid."""
    problems = []
    if not isinstance(tree.get("goal"), str) or not tree["goal"].strip():
        problems.append("the root needs a non-empty 'goal'")
    phases = tree.get("phases")
    if not isinstance(phases, list) or not MIN_PHASES <= len(phases) <= MAX_PHASES:
        problems.append(f"'phases' must be a list of {MIN_PHASES} to {MAX_PHASES} ordered phases")
        return problems
    ids = []
    for i, ph in enumerate(phases):
        where = f"phases[{i}]"
        if not isinstance(ph, dict):
            problems.append(f"{where} must be an object"); continue
        if not isinstance(ph.get("id"), str) or not ph["id"].replace("-", "").replace("_", "").isalnum():
            problems.append(f"{where}.id must be a short slug like 'find-evidence'")
        if not isinstance(ph.get("goal"), str) or len(ph["goal"].split()) < 6:
            problems.append(f"{where}.goal must be one observable sentence (what the trace shows when the phase is done)")
        weight = ph.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0 < weight <= 1:
            problems.append(f"{where}.weight must be a number in (0, 1]")
        ids.append(ph.get("id"))
        text = (ph.get("goal") or "").lower()
        if any(bad in text for bad in ("matches the expected", "ground truth", "expected facts", "intended to")):
            problems.append(f"{where}.goal must be judged from the trace, not from the expected answer or intentions")
    if len(set(ids)) != len(ids):
        problems.append("phase ids must be unique")
    total = sum(ph.get("weight", 0) for ph in phases if isinstance(ph, dict) and isinstance(ph.get("weight"), (int, float)))
    if abs(total - 1.0) > 0.01:
        problems.append(f"phase weights must sum to 1.0 (now {total:.2f})")
    return problems


def per_case(cid: str) -> dict:
    """case id -> latest trajectory row of this candidate."""
    rows = {}
    for row in read_jsonl(RESULTS_DIR / cid / "trajectory.jsonl"):
        rows[row["id"]] = row
    return rows


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = parser.add_subparsers(dest="cmd", required=True)
sub.add_parser("check")
p = sub.add_parser("record"); p.add_argument("file"); p.add_argument("--case", required=True); p.add_argument("--candidates", required=True)
p = sub.add_parser("summary"); p.add_argument("--candidate", required=True)
p = sub.add_parser("pending"); p.add_argument("--candidates", required=True)
args = parser.parse_args()

if args.cmd == "check":
    tree = load_tree()
    problems = check_tree(tree)
    if problems:
        sys.exit("goal tree rejected:\n- " + "\n- ".join(problems))
    print(f"goal tree ok: {tree['goal']}")
    for ph in tree["phases"]:
        print(f"  {ph['id']:<20} {ph['weight']:.2f}  {ph['goal']}")

elif args.cmd == "record":
    tree = load_tree()
    if check_tree(tree):
        sys.exit("Fix the goal tree first: python .optimizer/scripts/goal_tree.py check")
    phases = {ph["id"]: ph["weight"] for ph in tree["phases"]}
    try:
        scores = json.loads(open(args.file, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"cannot read {args.file}: {exc}")
    wanted = args.candidates.split(",")
    problems = []
    if sorted(scores) != sorted(wanted):
        problems.append(f"expected exactly these candidates: {wanted}, got {sorted(scores)}")
    for cid in wanted:
        for phase in phases:
            entry = (scores.get(cid) or {}).get(phase)
            if not isinstance(entry, dict):
                problems.append(f"{cid}: missing phase '{phase}'"); continue
            s = entry.get("score")
            if isinstance(s, bool) or not isinstance(s, (int, float)) or not 0 <= s <= 1:
                problems.append(f"{cid}.{phase}.score must be a number in [0, 1]")
            if not isinstance(entry.get("reason"), str) or len(entry["reason"].split()) < 5:
                problems.append(f"{cid}.{phase}.reason must cite trace evidence (step numbers, values, tool calls)")
    if problems:
        sys.exit("scores rejected:\n- " + "\n- ".join(problems))
    for cid in wanted:
        total = round(sum(phases[ph] * scores[cid][ph]["score"] for ph in phases), 3)
        append_jsonl(RESULTS_DIR / cid / "trajectory.jsonl", [{
            "id": args.case, "candidate": cid, "phases": scores[cid], "total": total,
            "scored_with": [c for c in wanted if c != cid], "at": now()}])
        print(f"{cid} {args.case}: trajectory {total:.2f}  " + "  ".join(f"{ph} {scores[cid][ph]['score']:.2f}" for ph in phases))

elif args.cmd == "summary":
    tree = load_tree()
    cand = read_yaml(CANDIDATES_DIR / f"{args.candidate}.yaml")
    if not cand:
        sys.exit(f"Unknown candidate {args.candidate}")
    mine, theirs = per_case(args.candidate), per_case(cand["parent"])
    shared = sorted(set(mine) & set(theirs))
    if not shared:
        sys.exit(f"No case scored for both {args.candidate} and its parent {cand['parent']} yet.")
    avg = lambda rows, ph: round(sum(rows[c]["phases"][ph]["score"] for c in shared) / len(shared), 2)  # noqa: E731
    report = {"cases": shared, "compared_with": cand["parent"], "phases": {}, "at": now()}
    for ph in tree["phases"]:
        a, b = avg(mine, ph["id"]), avg(theirs, ph["id"])
        report["phases"][ph["id"]] = {"candidate": a, "parent": b, "delta": round(a - b, 2)}
    report["total"] = {"candidate": round(sum(mine[c]["total"] for c in shared) / len(shared), 2),
                       "parent": round(sum(theirs[c]["total"] for c in shared) / len(shared), 2)}
    report["total"]["delta"] = round(report["total"]["candidate"] - report["total"]["parent"], 2)
    cand.setdefault("eval", {})["trajectory"] = report
    cand["updated_at"] = now()
    write_yaml(CANDIDATES_DIR / f"{args.candidate}.yaml", cand)
    print(json.dumps(report, indent=1))

elif args.cmd == "pending":
    cfg = load_config()
    limit = cfg.get("trajectory", {}).get("max_cases_per_candidate", 4)
    missing = []
    for cid in args.candidates.split(","):
        cand = read_yaml(CANDIDATES_DIR / f"{cid}.yaml") or {}
        train = (cand.get("eval") or {}).get("train") or {}
        if not train.get("eligible"):
            continue  # only candidates that passed the train filter are scored
        done = per_case(cid)
        for case in cand.get("target_case_ids", [])[:limit]:
            if case not in done:
                missing.append(f"{cid}:{case}")
    print("\n".join(missing))
    sys.exit(1 if missing else 0)
