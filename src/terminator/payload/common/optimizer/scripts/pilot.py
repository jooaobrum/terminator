"""Pilot: try the whole harness on 2-3 cases in a throwaway clone before the real run.

    python .optimizer/scripts/pilot.py setup [--n 3] [--ids q1,q2,q3] [--force]   (from your repo)
    python .optimizer/scripts/pilot.py check                                     (from the pilot clone)

Usually you just run ./run_pilot.sh, which calls both and runs the baseline and one round between them.

setup  clones the repo next to it (<repo>-optimizer-pilot), copies your current harness files
       (adapter, config, agents, hooks, even if not committed yet), keeps only a few cases and sets
       pilot settings: no test set, 1 round, 2 hypotheses max, threshold +1.
       Pick cases where at least 2 fail today (pass --ids), otherwise there is nothing to improve.
check  reads what the pilot produced and writes .optimizer/pilot_report.md with PASS / WARN / FAIL
       for every part of the harness: adapter, baseline, splits, MLflow, agent sessions, models,
       subagents, diagnoses, proposals, worktrees, evals, decision, lessons, hook, protection.
"""
import argparse
import math
import os
import stat
import random
import shutil
import subprocess
import sys

from runtimes import RT
from common import CANDIDATES_DIR, LEDGER_DIR, OPT, RESULTS_DIR, ROOT, STATE_FILE, load_config, private_dir, read_jsonl, read_yaml, write_yaml

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = parser.add_subparsers(dest="cmd", required=True)
p = sub.add_parser("setup")
p.add_argument("--n", type=int, default=3)
p.add_argument("--ids", default="", help="case ids to use (best: cases that fail today, plus one that passes)")
p.add_argument("--force", action="store_true", help="delete a previous pilot clone first")
sub.add_parser("check")
args = parser.parse_args()


def pilot_dirs(cfg: dict) -> tuple:
    """The throwaway clone and its own private folder, both inside this repo's private folder (outside the repo)."""
    base = private_dir(cfg) / "pilot"
    return base / ROOT.name, base / "private"


if args.cmd == "setup":
    cfg = load_config()
    dest, dest_private = pilot_dirs(cfg)
    if dest.exists() or dest_private.exists():
        if not args.force:
            sys.exit(f"{dest} already exists. Rerun with --force to replace it.")
        for old in (dest, dest_private):
            if old.exists():
                shutil.rmtree(old, onerror=lambda f, p, e: (os.chmod(p, stat.S_IWRITE), f(p)))
    dest.parent.mkdir(parents=True, exist_ok=True)

    # Cases: given ids, or 2/3 capability (likely failing) + 1/3 regression.
    sys.path.insert(0, str(OPT))
    import adapter

    cases = adapter.load_cases(cfg)
    if args.ids:
        ids = args.ids.split(",")
    else:
        rng = random.Random(cfg["data"]["seed"])
        cap = [c["id"] for c in cases if c["origin"] == "capability"]
        reg = [c["id"] for c in cases if c["origin"] == "regression"]
        n_cap = min(len(cap), math.ceil(args.n * 2 / 3))
        ids = rng.sample(cap, n_cap) + rng.sample(reg, min(len(reg), args.n - n_cap))

    subprocess.run(["git", "clone", "--quiet", str(ROOT), str(dest)], check=True)
    # Copy the harness as it is in your working tree (setup may not be committed yet).
    runtime = shutil.ignore_patterns("worktrees", "results", "ledger", "diagnoses", "mlflow.db", "mlruns", "__pycache__",
                                     "pilot_report.md", ".bin", "goal_tree.json", "research")
    shutil.copytree(OPT, dest / ".optimizer", ignore=runtime, dirs_exist_ok=True)
    for extra in (RT.agents_dir, RT.hook_path, ".gitignore"):
        src = ROOT / extra
        if src.is_dir():
            shutil.copytree(src, dest / extra, dirs_exist_ok=True)
        elif src.exists():
            (dest / extra).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest / extra)

    pcfg = read_yaml(dest / ".optimizer" / "config.yaml")
    pcfg["paths"]["private_dir"] = f"../{dest_private.name}"
    pcfg["data"].update(only_ids=ids, test_size=0, train_fraction_of_failures=0.5)
    pcfg["loop"].update(max_rounds=1, max_hypotheses_per_round=2, max_session_relaunches=1)
    pcfg["eval"]["guard_sample_size"] = 1
    pcfg["promotion"].update(min_net_gain=1, override_threshold=1)
    write_yaml(dest / ".optimizer" / "config.yaml", pcfg)

    git_id = ["-c", "user.name=optimizer-pilot", "-c", "user.email=pilot@localhost"]
    subprocess.run(["git", "add", "-A"], cwd=dest, check=True)
    subprocess.run(["git", *git_id, "commit", "--quiet", "--allow-empty", "-m", "pilot harness snapshot"], cwd=dest, check=True)
    print(f"Pilot cases: {', '.join(ids)}", file=sys.stderr)
    print(f"Pilot clone: {dest}", file=sys.stderr)
    print(dest)  # last lines: the clone and its private folder, read by `terminator pilot`
    print(dest_private)


elif args.cmd == "check":
    cfg = load_config()
    checks = []  # (status, item, detail)

    def add(ok, item, detail="", warn=False):
        checks.append(("PASS" if ok else ("WARN" if warn else "FAIL"), item, detail))

    state = read_yaml(STATE_FILE)
    add(bool(state), "baseline ran (ledger state exists)")
    if state:
        sizes = state["split_sizes"]
        add(sizes["train"] >= 1, "train has at least 1 failing case", str(sizes),
            warn=False)
        add(sizes["val"] >= 1, "val has at least 1 failing case", "" if sizes["val"] else "pick more failing cases with --ids", warn=True)
        add(sizes["guard"] >= 1, "guard has at least 1 passing case", "" if sizes["guard"] else "include one case that passes today", warn=True)

        base = read_jsonl(private_dir(cfg) / "baseline_results.jsonl")
        errors = [r for r in base if r["error"]]
        add(bool(base) and not errors, "adapter.run_case ran on every baseline case without errors",
            f"{len(errors)} errors: {errors[0]['error'][:200] if errors else ''}")
        add(all(r["verdict"] in ("PASS", "PARTIAL", "FAIL") for r in base if not r["error"]),
            "verdicts are PASS / PARTIAL / FAIL", str(sorted({r['verdict'] for r in base})))
        add(any(r.get("trace_id") for r in base), "trace ids returned", "no trace_id: diagnosis will rely on answers only", warn=True)
        add(any(r.get("judge_notes") for r in base), "judge notes returned", "", warn=True)

    try:
        import mlflow

        mlflow.set_tracking_uri(cfg["paths"]["mlflow_tracking_uri"])
        n_runs = len(mlflow.search_runs(experiment_names=[cfg["paths"]["mlflow_experiment"]]))
        add(n_runs > 0, "MLflow runs logged locally", f"{n_runs} runs")
    except Exception as exc:  # noqa: BLE001
        add(False, "MLflow runs logged locally", str(exc)[:200])

    import sqlite3
    repo_db = ROOT / ".optimizer" / "mlflow.db"
    leaked = 0
    if repo_db.exists():
        con = sqlite3.connect(repo_db)
        if con.execute("select name from sqlite_master where name='trace_info'").fetchone():
            leaked = con.execute("select count(*) from trace_info").fetchone()[0]
        con.close()
    add(leaked == 0, "agent traces kept out of the repo's MLflow store (they go to the private dir)",
        f"{leaked} traces in .optimizer/mlflow.db: point the adapter at OPTIMIZER_TRACE_URI" if leaked else "")
    rnd = (state or {}).get("rounds", {}).get(1, {})
    steps = [s["step"] for s in rnd.get("steps", [])]
    if steps:
        add(True, "propose session recorded ledger steps", " > ".join(steps))
    else:  # say what the session did instead: the end of its log
        logs = sorted((LEDGER_DIR / "sessions").glob("round1_propose*.log")) if (LEDGER_DIR / "sessions").exists() else []
        tail = logs[-1].read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:] if logs else []
        add(False, "propose session recorded ledger steps",
            ("session log ends: " + " / ".join(l.strip()[:160] for l in tail)) if tail else "no session log")
    add(rnd.get("status") == "done", "round 1 finished", f"status {rnd.get('status')}, relaunches {rnd.get('relaunches')}")
    if cfg.get("trajectory", {}).get("enabled"):
        tree = subprocess.run([sys.executable, str(OPT / "scripts" / "goal_tree.py"), "check"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        add(tree.returncode == 0, "goal tree written and valid", (tree.stdout or tree.stderr).strip().splitlines()[0][:100] if (tree.stdout or tree.stderr) else "")
        scored = sorted(p.parent.name for p in RESULTS_DIR.glob("*/trajectory.jsonl"))
        add(bool(scored), "trajectory scores recorded", ", ".join(scored) or "none: check the trajectory-scorer calls", warn=True)
    agent_files = sorted((ROOT / RT.agents_dir).glob("*.md"))
    placeholders = [a.name for a in agent_files if "_MODEL_ID" in a.read_text(encoding="utf-8")]
    add(not placeholders, "models set in the agent files (no STRONG_MODEL_ID / CHEAP_MODEL_ID left)", ", ".join(placeholders))
    add((LEDGER_DIR / "stops.log").exists(), "stop hook wrote stops.log", "hook not firing: early stops are still visible in state.yaml steps", warn=True)
    logs = sorted((LEDGER_DIR / "sessions").glob("*.log"))
    add(bool(logs), "session logs saved", ", ".join(p.name for p in logs))
    if logs:
        text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in logs)
        called = [a for a in ("trace-summarizer", "rationalizer", "analyzer", "builder") if a in text]
        add(bool(called), "subagents were called (names appear in logs)",
            ", ".join(called) if called else "check the logs: the orchestrator may be doing everything itself", warn=True)

    diag = sorted((OPT / "diagnoses" / "round_1").glob("*.md")) if (OPT / "diagnoses").exists() else []
    cats = set(cfg["root_cause_categories"])
    diag_files = [d for d in diag if not d.name.endswith(".trace.md") and d.name not in ("summary.md", "hints_response.md")]
    valid = [d for d in diag_files if any(f"root_cause_category: {c}" in d.read_text(encoding="utf-8") for c in cats)]
    add(bool(diag_files) and len(valid) == len(diag_files), "diagnoses written with a valid root-cause category",
        f"{len(valid)}/{len(diag_files)} valid")

    arch = OPT / "architecture.md"
    arch_text = arch.read_text(encoding="utf-8") if arch.exists() else ""
    add(all(k in arch_text for k in ("flowchart", "## Types", "## Prompts")), "architecture.md has the flowchart, Types and Prompts",
        "" if arch_text else "missing: follow .optimizer/procedures/setup-architecture.md")
    refs = sorted((OPT / "diagnoses" / "references").glob("*.md")) if (OPT / "diagnoses" / "references").exists() else []
    add(bool(refs), "reference trajectories cached (rationalizer)", ", ".join(r.stem for r in refs))

    cands = [read_yaml(p) for p in sorted(CANDIDATES_DIR.glob("c*.yaml")) if p.stem != "c000"]
    add(bool(cands), "at least one proposal recorded", ", ".join(f"{c['id']}:{c['status']}" for c in cands))
    add(bool(cands) and all(c["status"] in ("promoted", "discarded", "rejected") for c in cands), "every candidate closed (promoted / discarded / rejected)")
    built = [c for c in cands if c.get("commit")]
    add(bool(built), "builder committed at least one candidate in its worktree",
        "; ".join(f"{c['id']}: {', '.join(c.get('changed_files', []))}" for c in built))
    add(bool(cands) and all(c.get("lever") and c.get("change_type") and c.get("root_cause") for c in cands),
        "proposals carry lever, change type and root cause", "; ".join(f"{c['id']}: {c.get('lever')}/{c.get('change_type')}" for c in cands))
    records = [c["id"] for c in built if (LEDGER_DIR / "builds" / f"{c['id']}.md").exists()]
    add(bool(built) and len(records) == len(built), "build records written (evidence, contract coverage, review passes)", ", ".join(records))
    reviewed = [f"{c['id']}:{c.get('review_passes')}" for c in built if c.get("review_passes")]
    add(bool(built) and len(reviewed) == len(built), "builder ran review passes before recording", ", ".join(reviewed))
    measured = [f"{c['id']}:{c['complexity_added']['units']}u" for c in built if c.get("complexity_added")]
    add(bool(built) and len(measured) == len(built), "complexity and leak check ran on built candidates", ", ".join(measured))
    evaluated = [c["id"] for c in built if (RESULTS_DIR / c["id"] / "train.jsonl").exists()]
    add(bool(evaluated), "train filter evaluated the built candidates", ", ".join(evaluated))
    compared = [c["id"] for c in cands if c.get("eval")]
    add(bool(compared), "compare.py recorded decisions", ", ".join(f"{c['id']}:{list(c['eval'])}" for c in cands if c.get("eval")))
    hints_text = (OPT / "hints.md").read_text(encoding="utf-8") if (OPT / "hints.md").exists() else ""
    import re
    open_ideas = re.findall(r"^- (H\d+):", re.sub(r"<!--.*?-->", "", hints_text, flags=re.S), flags=re.M)
    if open_ideas:
        resp = OPT / "diagnoses" / "round_1" / "hints_response.md"
        add(resp.exists(), "your ideas were answered (hints_response.md)", ", ".join(open_ideas))
        from_hints = [c["id"] for c in cands if c.get("source") == "human_hint"]
        add(True, "proposals from your ideas", ", ".join(from_hints) or "none: read hints_response.md for why")
    else:
        add(False, "your ideas", "hints.md has no ideas: add context, domain hints and ideas before the real run", warn=True)
    noted = [c for c in cands if c.get("human_note")]
    if noted:
        add(all(c.get("human_note_response") for c in noted if c.get("commit")), "builder reported how it followed your notes",
            "; ".join(f"{c['id']}: {c.get('human_note_response')}" for c in noted))
    lessons = (OPT / "lessons" / "lessons.md").read_text(encoding="utf-8")
    add("## L" in lessons, "lessons extracted", "", warn=True)

    # Criterion 34: no val, guard or test case and no traces.db anywhere in the repo, ignored files included.
    held_out = [c["question"] for split in ("val", "guard", "test") for c in read_jsonl(private_dir(cfg) / f"{split}.jsonl")]
    listed = subprocess.run(["git", "status", "--porcelain", "--ignored", "--untracked-files=all"], cwd=ROOT,
                            capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.splitlines()
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    found = []
    source = cfg["data"]["cases_file"]  # your own dataset: in the repo by design (the frozen splits are not)
    for name in sorted(({l[3:].strip('"') for l in listed} | set(tracked)) - {source}):
        path = ROOT / name
        if path.name == "traces.db" or path.name in ("val.jsonl", "guard.jsonl", "test.jsonl") and "results" not in path.parts:
            found.append(name)
        elif path.is_file() and path.stat().st_size < 5_000_000 and held_out:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(q in text for q in held_out):
                found.append(name)
    add(not found, "no val, guard or test data and no traces.db in the repo (git status --ignored)", ", ".join(found[:5]))

    verify = subprocess.run([sys.executable, str(OPT / "scripts" / "ledger.py"), "verify"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    add(verify.returncode == 0, "protected files untouched", verify.stdout.strip())

    fails = sum(s == "FAIL" for s, _, _ in checks)
    warns = sum(s == "WARN" for s, _, _ in checks)
    lines = ["# Pilot report", "", f"{len(checks)} checks: {fails} FAIL, {warns} WARN", "",
             "| status | check | detail |", "|---|---|---|"]
    lines += [f"| {s} | {i} | {d.replace('|', '/')} |" for s, i, d in checks]
    lines += ["", "Ready for the real run." if not fails else "Fix the FAIL lines, then rerun ./run_pilot.sh --force."]
    report = "\n".join(lines) + "\n"
    (OPT / "pilot_report.md").write_text(report, encoding="utf-8")
    print(report)
    sys.exit(1 if fails else 0)
