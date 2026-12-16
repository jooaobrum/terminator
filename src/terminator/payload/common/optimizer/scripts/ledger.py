"""The ledger: one YAML file per candidate plus a small state file. Only this script writes them.

Commands used by the optimizer (inside a coding-agent session: Copilot CLI or Claude Code):
    step <round> <step>                       record the step you are about to do
    propose --round R --kind minimal|broad --category C --lever L --change-type T
            --root-cause "The agent underperforms because ..." --title T --hypothesis H
            --benefit B --targets q1,q2 --areas skill,tool_description [--lessons L] [--why-broad W]
            [--source diagnosis|human_hint --hint H3]
    worktree <cid>                            create the candidate's git worktree from its parent
    built <cid> [--human-note "..."]          record the commit. Requires the build record and at least one
                                              review pass; rejects edits outside editable paths and code-level
                                              changes that only add prompt text. If you left an approval note,
                                              the builder must say how it followed it.
    discard <cid> --reason "..."              save the diff as a patch, remove the worktree
    promote <cid>                             only if compare.py marked val and guard eligible
    mode <round>                              normal | consolidate | research, with the reason
    status [--round R]                        table of candidates
    hints                                     your ideas (hints.md) and what happened to each one
    research-query --round R "<query>"        check a research query for case text before you send it

Commands used by run_optimizer.sh / you:
    next                                      prints "<round> <phase>" (propose|review|build|stop)
    review <round> [--auto]                   approve / reject proposals, then add ideas (interactive)
    round-check <round> <phase>               exit 0 if the phase finished
    relaunch <round> <phase>                  count a relaunch
    verify                                    protected files unchanged since baseline
    guard <round>                             reject the round's candidates if a guarded file changed (exit 4)
    rehash                                    accept your own edits to protected files (interactive)
    config <dotted.key>                       print a config value
    stop-event                                called by the agentStop hook
    deny-rules [--format <cli>]               deny rules for the agent sessions, one per line
    best                                      print the current best candidate id
"""
import argparse
import json
import os
import re
import subprocess
import sys

from common import (
    CANDIDATES_DIR, LEDGER_DIR, OPT, RESULTS_DIR, ROOT, STATE_FILE, TEST_SET_CHANGED, WORKTREES_DIR, git, deny_paths, guarded_changes, guarded_paths,
    load_config, now, private_dir, read_jsonl, read_yaml, sha256_protected, test_set_changed, write_yaml,
)

LEVERS = {
    "prompts": ["edit_method", "make_method_abstract"],
    "tools": ["add_tool", "edit_tool", "remove_tool"],
    "context": ["edit_context", "add_skill", "edit_skill", "remove_skill"],
    "topology": ["add_concrete_method", "edit_concrete_method", "remove_concrete_method", "make_method_concrete",
                 "add_method", "remove_method", "split_method", "merge_method", "add_subagent", "remove_subagent"],
    "config": ["edit_config"],
}
PROPOSE_STEPS = ["select", "evaluate_parent", "diagnose", "research", "propose", "awaiting_approval", "no_hypotheses"]
BUILD_STEPS = ["build", "filter_train", "eval_val", "guard", "decide", "lessons", "done"]

cfg = load_config()


def load_state() -> dict:
    state = read_yaml(STATE_FILE)
    if not state:
        sys.exit("No ledger state. Run terminator baseline first.")
    return state


def candidates(round_no=None) -> list:
    out = [read_yaml(p) for p in sorted(CANDIDATES_DIR.glob("c*.yaml"))]
    return [c for c in out if round_no is None or c["round"] == round_no]


def save_candidate(cand: dict) -> None:
    cand["updated_at"] = now()
    write_yaml(CANDIDATES_DIR / f"{cand['id']}.yaml", cand)


def get_candidate(cid: str) -> dict:
    cand = read_yaml(CANDIDATES_DIR / f"{cid}.yaml")
    if not cand:
        sys.exit(f"Unknown candidate {cid}")
    return cand


def round_entry(state: dict, round_no: int) -> dict:
    return state["rounds"].setdefault(round_no, {"status": "proposing", "steps": [], "relaunches": {}, "promoted": None})


def should_stop(state: dict, round_no: int) -> str:
    loop = cfg["loop"]
    done = [r for r in sorted(state["rounds"]) if state["rounds"][r]["status"] == "done"]
    if done and state["rounds"][done[-1]].get("no_proposals"):
        if round_mode(state, round_no)[0] != "research":
            return f"round {done[-1]} produced no hypotheses"
    if round_no > loop["max_rounds"]:
        return f"reached max_rounds ({loop['max_rounds']})"
    k = loop["stop_after_rounds_without_promotion"]
    if len(done) >= k and all(not state["rounds"][r].get("promoted") for r in done[-k:]):
        if round_mode(state, round_no)[0] != "consolidate":  # pay the rule debt before stopping
            return f"{k} rounds in a row without promotion"
    return ""


def under(path: str, prefixes: list) -> bool:
    return any(path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/") for p in prefixes)


HINTS_FILE = OPT / "hints.md"
RESEARCH_DIR = OPT / "research"


def review_by_selection(proposed: list, round_no: int) -> None:
    """Show each proposal, then let the human pick: approve (Space toggles, Enter confirms), reasons, notes, new ideas.
    Uses questionary when installed (arrow keys); otherwise falls back to typed answers."""
    try:
        import questionary
    except ImportError:
        questionary = None
    for c in proposed:
        print(f"\n=== {c['id']} [{c['kind']}] {c['title']}")
        print(f"lever: {c.get('lever')}/{c.get('change_type')} | category: {c['root_cause_category']} | targets: {', '.join(c['target_case_ids'])}")
        print(f"root cause: {c.get('root_cause')}")
        for key, label in (("from_patch", "starts from the saved patch of"), ("consolidates", "replaces the rules of"),
                           ("research_pattern", "pattern from research"), ("why_broad", "why broad"), ("lessons_cited", "lessons")):
            if c.get(key):
                print(f"{label}: {', '.join(c[key]) if isinstance(c[key], list) else c[key]}")
        if c.get("source") == "human_hint":
            print(f"source: your idea {c['hint_id']}")
        print(f"hypothesis: {c['hypothesis']}\nexpected benefit: {c['expected_benefit']}")
    print()
    reasons = ["wrong root cause", "too wide for now", "already tried", "risky change", "other (type it)"]
    if questionary:
        choices = [questionary.Choice(f"{c['id']}  {c['title']}", value=c["id"], checked=True) for c in proposed]
        picked = questionary.checkbox("Approve which proposals? (Space toggles, Enter confirms)", choices=choices).ask()
        picked = set(picked or [])
    else:
        answer = input(f"Approve which? ids separated by commas, Enter = all ({', '.join(c['id'] for c in proposed)}): ").strip()
        picked = {c["id"] for c in proposed} if not answer else {x.strip() for x in answer.split(",")}
    for c in proposed:
        if c["id"] in picked:
            c["status"], c["approved_by"] = "approved", "you"
            continue
        if questionary:
            reason = questionary.select(f"Why reject {c['id']}?", choices=reasons).ask() or "rejected by human"
            if reason.startswith("other"):
                reason = questionary.text("Reason:").ask() or "rejected by human"
        else:
            reason = input(f"why reject {c['id']}? ").strip() or "rejected by human"
        c["status"], c["human_note"] = "rejected", reason
    approved = [c for c in proposed if c["status"] == "approved"]
    if approved:
        if questionary:
            noted = questionary.checkbox("Add a note for the builder on any of them? (Enter = none)",
                                         choices=[questionary.Choice(f"{c['id']}  {c['title']}", value=c["id"]) for c in approved]).ask() or []
        else:
            noted = [x.strip() for x in input("note for the builder on which ids? (Enter = none): ").split(",") if x.strip()]
        for c in approved:
            if c["id"] in noted:
                if questionary:
                    note = questionary.text(f"Note for {c['id']} (the builder must follow it):").ask()
                else:
                    note = input(f"note for {c['id']}: ")
                c["human_note"] = (note or "").strip() or None
    for c in proposed:
        save_candidate(c)
    response = OPT / "diagnoses" / f"round_{round_no}" / "hints_response.md"
    if response.exists():
        print(f"\nHow the optimizer answered your ideas this round: {response.relative_to(ROOT)}")
    while True:
        more = questionary.confirm("Add an idea for the next rounds?", default=False).ask() if questionary else \
            bool(input("\nNew idea for the next rounds (Enter to finish): ").strip() or "")
        if not more:
            break
        idea = (questionary.text("Idea:").ask() if questionary else input("idea: ")).strip()
        if not idea:
            break
        ids = [int(h[1:]) for h in read_ideas()]
        new_id = f"H{max(ids, default=0) + 1}"
        with HINTS_FILE.open("a", encoding="utf-8") as f:
            f.write(f"- {new_id}: {idea} (added in review of round {round_no})\n")
        print(f"added {new_id} to {HINTS_FILE.relative_to(ROOT)}")


def review_from_answer(proposed: list, args) -> None:
    """The person's answer, relayed from a chat: each proposal approved or rejected with a reason, notes optional."""
    def pairs(items: list, what: str) -> dict:
        out = {}
        for item in items:
            cid, sep, text = item.partition("=")
            if not sep or not text.strip():
                sys.exit(f"--{what} takes CID=TEXT, got '{item}'.")
            out[cid.strip()] = text.strip()
        return out

    approved = {x.strip() for x in args.approve.split(",") if x.strip()}
    rejected, notes = pairs(args.reject, "reject"), pairs(args.note, "note")
    ids = {c["id"] for c in proposed}
    unknown = sorted((approved | set(rejected) | set(notes)) - ids)
    if unknown:
        sys.exit(f"Not proposals of this round: {unknown}. Proposed: {sorted(ids)}.")
    both = sorted(approved & set(rejected))
    if both:
        sys.exit(f"Both approved and rejected: {both}.")
    undecided = sorted(ids - approved - set(rejected))
    if undecided:
        sys.exit(f"Ask the person about {undecided} too: every proposal is approved or rejected with a reason.")
    for c in proposed:
        if c["id"] in approved:
            c["status"], c["approved_by"] = "approved", "you"
            c["human_note"] = notes.get(c["id"])
        else:
            c["status"], c["human_note"] = "rejected", rejected[c["id"]]
        save_candidate(c)


def require_guard_clean(cid: str) -> None:
    """Before a candidate counts (built, promoted): the protected files of the main checkout and the frozen test
    set are as the baseline recorded them. The loop checks this between phases; an orchestrator in a chat calls
    the scripts directly, so the scripts check it too, and record it in the ledger as the guard does."""
    stored_file = private_dir(cfg) / "protected.sha256.json"
    changed = guarded_changes(cfg, json.loads(stored_file.read_text(encoding="utf-8"))) if stored_file.exists() else []
    reason = f"protected file changed: {changed[0]}" if changed else \
        "test set changed since the baseline" if test_set_changed(cfg) else ""
    if not reason:
        return
    cand = get_candidate(cid)
    if cand["status"] not in ("promoted", "discarded", "rejected"):
        cand.update(status="rejected", decision_reason=reason, rejected_by="guard")
        save_candidate(cand)
        with (LEDGER_DIR / "guard.log").open("a", encoding="utf-8") as f:
            f.write(f"{now()} round={cand['round']} {cid} rejected: {reason}\n")
    print(f"{cid}: REJECTED by the guard, {reason}\nRestore it, or run terminator rehash if you changed it yourself.",
          file=sys.stderr)
    sys.exit(TEST_SET_CHANGED)


OUT_OF_SCOPE = {"data_gap", "judge_error"}


def unresolved_failures(state: dict) -> list:
    """Train cases the current best still fails, minus those diagnosed out of scope (data gap, judge error).
    Adapted from NVIDIA's `check_records.py unresolved`: zero proposals is not a stop while these remain."""
    runs = {}
    for r in read_jsonl(RESULTS_DIR / state["best"] / "train.jsonl"):
        runs.setdefault(r["id"], []).append(r["passed"])
    failing = sorted(cid for cid, passed in runs.items() if not all(passed))
    out_of_scope = set()
    for cid in failing:
        diagnoses = sorted((OPT / "diagnoses").glob(f"round_*/{cid}.md"), key=lambda p: int(p.parent.name.split("_")[1]))
        if diagnoses:
            m = re.search(r"^root_cause_category:\s*(\S+)", diagnoses[-1].read_text(encoding="utf-8"), flags=re.M)
            if m and m.group(1) in OUT_OF_SCOPE:
                out_of_scope.add(cid)
    return [cid for cid in failing if cid not in out_of_scope]


def research_left(state: dict) -> bool:
    done_research = len(list(RESEARCH_DIR.glob("round_*.md"))) if RESEARCH_DIR.exists() else 0
    return done_research < cfg.get("research", {}).get("max_per_run", 2)


def round_mode(state: dict, round_no: int) -> tuple:
    """Decide the mode of a round from the ledger (frozen once recorded). Returns (mode, reason)."""
    entry = state["rounds"].get(round_no, {})
    if entry.get("mode"):
        return entry["mode"], entry.get("mode_reason", "")
    promoted = [c for c in candidates() if c["status"] == "promoted" and c["round"] > 0]
    last_consolidation = max([c["round"] for c in promoted if c.get("kind") == "consolidate"], default=0)
    since = [c for c in promoted if c["round"] > last_consolidation and c.get("kind") != "consolidate"]
    debt = sum(max((c.get("complexity_added") or {}).get("units", 0), 0) for c in since)
    budget = cfg.get("consolidation", {}).get("rule_debt_budget", 8)
    files = {}
    for c in since:
        for f in c.get("changed_files", []):
            if f != ".optimizer/architecture.md":
                files.setdefault(f, []).append(c["id"])
    shared = {f: ids for f, ids in files.items() if len(ids) >= 2}
    if debt >= budget:
        return "consolidate", f"rule debt {debt} >= budget {budget} ({', '.join(c['id'] for c in since)})"
    if shared:
        f, ids = next(iter(shared.items()))
        return "consolidate", f"{', '.join(ids)} all changed {f}"
    rcfg = cfg.get("research", {})
    prev = state["rounds"].get(round_no - 1)
    if prev and prev.get("status") == "done" and research_left(state):
        if prev.get("no_proposals"):
            if prev.get("mode") != "research" and prev.get("unresolved"):
                return "research", f"round {round_no - 1} found nothing to propose while {len(prev['unresolved'])} train failures remain"
        elif not prev.get("promoted"):
            return "research", f"round {round_no - 1} promoted nothing"
        else:
            winner = get_candidate(prev["promoted"])
            cov = (winner.get("eval", {}).get("train", {}) or {}).get("coverage_of_remaining")
            if winner.get("kind") != "consolidate" and cov is not None and cov < rcfg.get("min_coverage", 0.2):
                return "research", f"round {round_no - 1} promotion covered only {cov:.0%} of the remaining train failures"
    return "normal", ""


def read_ideas() -> dict:
    """Ideas in hints.md: id -> {"text", "open"}. Commented example lines are ignored."""
    if not HINTS_FILE.exists():
        return {}
    text = re.sub(r"<!--.*?-->", "", HINTS_FILE.read_text(encoding="utf-8"), flags=re.S)
    ideas = {}
    for m in re.finditer(r"^- (H\d+)(?: \[(\w+)\])?:\s*(.+)$", text, flags=re.M):
        ideas[m.group(1)] = {"text": m.group(3).strip(), "open": (m.group(2) or "").lower() != "closed"}
    return ideas


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("step"); p.add_argument("round", type=int); p.add_argument("step")
    p = sub.add_parser("propose")
    p.add_argument("--round", type=int, required=True)
    p.add_argument("--parent", default="")
    p.add_argument("--kind", choices=["minimal", "broad", "consolidate", "structural"], required=True)
    p.add_argument("--category", required=True)
    p.add_argument("--lever", required=True, choices=sorted(LEVERS))
    p.add_argument("--change-type", required=True)
    p.add_argument("--root-cause", required=True, help='"The agent underperforms because ..." (cause only, no remedy)')
    p.add_argument("--title", required=True)
    p.add_argument("--hypothesis", required=True)
    p.add_argument("--benefit", required=True)
    p.add_argument("--targets", required=True)
    p.add_argument("--areas", required=True)
    p.add_argument("--lessons", default="")
    p.add_argument("--why-broad", default="")
    p.add_argument("--source", choices=["diagnosis", "human_hint"], default="diagnosis")
    p.add_argument("--hint", default="", help="idea id from hints.md (required with --source human_hint)")
    p.add_argument("--from-patch", default="", help="discarded candidate whose saved patch the builder starts from")
    p.add_argument("--consolidates", default="", help="consolidate: promoted candidates whose rules this replaces")
    p.add_argument("--research-pattern", default="", help="structural: the pattern of the research brief it implements")
    p = sub.add_parser("worktree"); p.add_argument("cid")
    p = sub.add_parser("built"); p.add_argument("cid"); p.add_argument("--human-note", default="")
    p = sub.add_parser("discard"); p.add_argument("cid"); p.add_argument("--reason", required=True)
    p = sub.add_parser("promote"); p.add_argument("cid")
    p = sub.add_parser("status"); p.add_argument("--round", type=int)
    p = sub.add_parser("mode"); p.add_argument("round", type=int)
    sub.add_parser("next")
    p = sub.add_parser("review"); p.add_argument("round", type=int); p.add_argument("--auto", action="store_true")
    # The person's answer given in a chat (the /terminator skill): every proposal approved or rejected, no terminal.
    p.add_argument("--approve", default="", help="ids the person approved, comma-separated")
    p.add_argument("--reject", action="append", default=[], metavar="CID=REASON", help="a rejected id and why (repeat)")
    p.add_argument("--note", action="append", default=[], metavar="CID=NOTE", help="the person's note for the builder")
    p = sub.add_parser("round-check"); p.add_argument("round", type=int); p.add_argument("phase", choices=["propose", "build"])
    p = sub.add_parser("relaunch"); p.add_argument("round", type=int); p.add_argument("phase")
    sub.add_parser("verify")
    sub.add_parser("rehash")
    p = sub.add_parser("config"); p.add_argument("key")
    p = sub.add_parser("stop-event"); p.add_argument("--loop-only", action="store_true", help="log only sessions started by the loop")
    p = sub.add_parser("research-query"); p.add_argument("--round", type=int, required=True); p.add_argument("query")
    p = sub.add_parser("guard"); p.add_argument("round", type=int)
    p = sub.add_parser("deny-rules"); p.add_argument("--format", help="a CLI name (default: this repo's runtime.cli)")
    sub.add_parser("best")
    sub.add_parser("hints")
    args = parser.parse_args()


    if args.cmd == "config":
        value = cfg
        for part in args.key.split("."):
            value = value[part]
        print(value if not isinstance(value, (list, dict)) else json.dumps(value))

    elif args.cmd == "best":
        print(load_state()["best"])

    elif args.cmd == "step":
        if args.step not in PROPOSE_STEPS + BUILD_STEPS:
            sys.exit(f"Unknown step '{args.step}'. Propose phase: {PROPOSE_STEPS}. Build phase: {BUILD_STEPS}.")
        state = load_state()
        entry = round_entry(state, args.round)
        if args.step == "select" and "mode" not in entry:
            entry["mode"], entry["mode_reason"] = round_mode(state, args.round)
            print(f"round {args.round} mode: {entry['mode']}" + (f" ({entry['mode_reason']})" if entry["mode_reason"] else ""))
        mode = entry.get("mode", "normal")
        if cfg.get("trajectory", {}).get("enabled") and args.step in ("propose", "eval_val"):
            # Goal tree before proposing; trajectory scores of every train-filter survivor before val.
            goal_tree = [sys.executable, str(OPT / "scripts" / "goal_tree.py")]
            if args.step == "propose":
                check = subprocess.run(goal_tree + ["check"], capture_output=True, text=True, encoding="utf-8", errors="replace")
                if check.returncode != 0:
                    sys.exit("Goal tree missing or invalid (diagnose step 3: call the goal-tree subagent):\n" + (check.stderr or check.stdout).strip())
            else:
                ids = ",".join(c["id"] for c in candidates(args.round) if c["status"] == "built")
                pending = subprocess.run(goal_tree + ["pending", "--candidates", ids], capture_output=True, text=True,
                                         encoding="utf-8", errors="replace") if ids else None
                if pending and pending.returncode != 0:
                    sys.exit("Trajectory scores missing for (candidate:case): " + ", ".join(pending.stdout.split()) +
                             ". Call trajectory-scorer for each (round-build, step filter_train), then goal_tree.py summary.")
        if args.step == "awaiting_approval":
            proposed = [c for c in candidates(args.round) if c["status"] == "proposed"]
            if not proposed:
                sys.exit("No proposals recorded for this round. Use step no_hypotheses if there are none.")
            if mode == "normal" and not any(c["kind"] == "minimal" for c in proposed):
                sys.exit("Each round needs at least one 'minimal' proposal for the top failure category.")
            if mode == "consolidate" and not any(c["kind"] == "consolidate" for c in proposed):
                sys.exit(f"Consolidation round ({entry.get('mode_reason')}): propose at least one --kind consolidate candidate.")
            if mode == "research":
                brief = RESEARCH_DIR / f"round_{args.round}.md"
                text = brief.read_text(encoding="utf-8") if brief.exists() else ""
                links = set(re.findall(r"https?://\S+", text))
                if len(links) < 3 or "## Queries" not in text:
                    sys.exit(f"Research round: {brief.relative_to(ROOT)} must exist with a '## Queries' section and at least 3 source links.")
                if not any(c["kind"] == "structural" for c in proposed):
                    sys.exit("Research round: propose at least one --kind structural candidate implementing a pattern of the brief.")
            open_ideas = [h for h, v in read_ideas().items() if v["open"]]
            response = OPT / "diagnoses" / f"round_{args.round}" / "hints_response.md"
            answered = response.read_text(encoding="utf-8") if response.exists() else ""
            missing = [h for h in open_ideas if not re.search(rf"\b{h}\b", answered)]
            if missing:
                sys.exit(f"Open ideas not answered in {response.relative_to(ROOT)}: {missing}. "
                         "For each: proposed as <cid>, or why it does not fit the current failures.")
            entry["status"] = "awaiting_review"
        elif args.step == "no_hypotheses":
            unresolved = unresolved_failures(state)
            if unresolved and not entry.get("no_hypotheses_refused"):
                entry["no_hypotheses_refused"] = unresolved
                write_yaml(STATE_FILE, state)
                sys.exit(f"Train failures still unresolved: {', '.join(unresolved)}. Zero proposals is not a stop while "
                         "these remain: change the mechanism (prompt or context text -> executable code, a tool, an enforced "
                         "graph step, or another lever) and propose again. If there is still nothing, record no_hypotheses "
                         "again (accepted the second time).")
            entry.update(status="done", no_proposals=True, unresolved=unresolved)
        elif args.step == "done":
            open_ones = [c["id"] for c in candidates(args.round) if c["status"] in ("approved", "built", "build_rejected")]
            if open_ones:
                sys.exit(f"Candidates still open: {open_ones}. Promote or discard them before 'done'.")
            entry["status"] = "done"
        else:
            entry["status"] = "proposing" if args.step in PROPOSE_STEPS else "building"
        entry["steps"].append({"step": args.step, "at": now()})
        write_yaml(STATE_FILE, state)
        print(f"round {args.round}: step {args.step} recorded (status {entry['status']})")

    elif args.cmd == "propose":
        state = load_state()
        if args.category not in cfg["root_cause_categories"] or args.category == "data_gap":
            sys.exit(f"Category must be one of {cfg['root_cause_categories']} and not data_gap (out of scope).")
        if args.kind == "structural" and (not args.research_pattern or not (RESEARCH_DIR / f"round_{args.round}.md").exists()):
            sys.exit("A structural proposal needs the round's research brief and --research-pattern.")
        if args.kind == "consolidate":
            cons = [c.strip() for c in args.consolidates.split(",") if c.strip()]
            if not cons or any(get_candidate(c)["status"] != "promoted" for c in cons):
                sys.exit("A consolidate proposal needs --consolidates <promoted candidate ids> whose rules it replaces.")
        if args.change_type not in LEVERS[args.lever]:
            sys.exit(f"--change-type for lever '{args.lever}' must be one of {LEVERS[args.lever]} (see .optimizer/levers/index.md).")
        if len(args.root_cause.split()) < 6:
            sys.exit("--root-cause must state the cause in a sentence: 'The agent underperforms because ...'.")
        if args.kind == "broad" and not args.why_broad:
            sys.exit("A broad proposal must say why the minimal fix may not be enough (--why-broad).")
        this_round = candidates(args.round)
        if len(this_round) >= cfg["loop"]["max_hypotheses_per_round"]:
            sys.exit(f"Round {args.round} already has {len(this_round)} proposals (max {cfg['loop']['max_hypotheses_per_round']}).")
        train_ids = {json.loads(line)["id"] for line in (ROOT / ".optimizer/data/train.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()}
        targets = [t.strip() for t in args.targets.split(",") if t.strip()]
        if not targets or set(targets) - train_ids:
            sys.exit(f"Targets must be train case ids. Unknown: {sorted(set(targets) - train_ids)}")
        if args.source == "human_hint":
            idea = read_ideas().get(args.hint)
            if not idea or not idea["open"]:
                sys.exit(f"--hint must be an open idea id from hints.md, got '{args.hint}'.")
        if args.from_patch and not (LEDGER_DIR / "patches" / f"{args.from_patch}.patch").exists():
            sys.exit(f"No saved patch for {args.from_patch} in .optimizer/ledger/patches/.")
        parent = get_candidate(args.parent or state["best"])
        existing = [int(p.stem[1:]) for p in CANDIDATES_DIR.glob("c*.yaml")]
        cid = f"c{max(existing) + 1:03d}"
        save_candidate({
            "id": cid, "parent": parent["id"], "parent_commit": parent["commit"], "round": args.round,
            "status": "proposed", "kind": args.kind, "root_cause_category": args.category, "title": args.title,
            "lever": args.lever, "change_type": args.change_type, "root_cause": args.root_cause,
            "hypothesis": args.hypothesis, "expected_benefit": args.benefit, "why_broad": args.why_broad or None,
            "target_case_ids": targets, "change_areas": [a.strip() for a in args.areas.split(",")],
            "lessons_cited": args.lessons or None, "source": args.source, "hint_id": args.hint or None,
            "from_patch": f".optimizer/ledger/patches/{args.from_patch}.patch" if args.from_patch else None,
            "consolidates": [c.strip() for c in args.consolidates.split(",") if c.strip()] or None,
            "research_pattern": args.research_pattern or None,
            "human_note": None, "created_at": now(),
        })
        print(f"{cid} proposed (parent {parent['id']})")

    elif args.cmd == "review":
        state = load_state()
        entry = round_entry(state, args.round)
        proposed = [c for c in candidates(args.round) if c["status"] == "proposed"]
        chat = bool(args.approve or args.reject or args.note)
        # stdout too: on Windows a stdin of NUL reads as a terminal, and a chat's tool captures stdout
        if not args.auto and not chat and not (sys.stdin.isatty() and sys.stdout.isatty()):
            sys.exit("review needs a human at the terminal, their answer (--approve / --reject), or --auto.")
        if chat:
            review_from_answer(proposed, args)
        elif args.auto:
            for c in proposed:
                c["status"], c["approved_by"] = "approved", "auto"
                save_candidate(c)
        else:
            review_by_selection(proposed, args.round)
        approved = [c for c in candidates(args.round) if c["status"] == "approved"]
        entry["status"] = "building" if approved else "done"
        entry["steps"].append({"step": f"review ({len(approved)} approved)", "at": now()})
        write_yaml(STATE_FILE, state)
        print(f"\nround {args.round}: {len(approved)} approved -> {'build phase' if approved else 'round closed'}")

    elif args.cmd == "worktree":
        cand = get_candidate(args.cid)
        if cand["status"] != "approved":
            sys.exit(f"{args.cid} is '{cand['status']}': only approved candidates get a worktree.")
        path = WORKTREES_DIR / args.cid
        branch = cand.get("branch") or f"optimizer/{args.cid}"  # a recorded branch (an older opt/<cid>) is kept
        if not path.exists():
            git("worktree", "add", "-b", branch, str(path), cand["parent_commit"])
        (LEDGER_DIR / "builds").mkdir(parents=True, exist_ok=True)
        cand.update(worktree=str(path.relative_to(ROOT)).replace("\\", "/"), branch=branch)
        save_candidate(cand)
        print(f"{args.cid}: worktree at {cand['worktree']} (branch {cand['branch']}). Edit and commit there.")

    elif args.cmd == "built":
        require_guard_clean(args.cid)
        cand = get_candidate(args.cid)
        wt = ROOT / cand["worktree"]
        if git("status", "--porcelain", cwd=wt):
            sys.exit(f"{args.cid}: uncommitted changes in {cand['worktree']}. Commit them first.")
        record = LEDGER_DIR / "builds" / f"{args.cid}.md"
        missing = [h for h in ("## Evidence", "## Contract coverage", "## Review passes")
                   if not record.exists() or h not in record.read_text(encoding="utf-8")]
        if missing:
            sys.exit(f"{args.cid}: build record {record.relative_to(ROOT)} must exist with sections {missing} "
                     "(see the builder agent file).")
        passes = sorted((ROOT / ".optimizer" / "results" / args.cid).glob("review_pass*.jsonl"))
        max_passes = cfg.get("builder", {}).get("max_fix_attempts", 2) + 1
        if not passes:
            sys.exit(f"{args.cid}: no review pass. Run: eval.py --candidates {args.cid} --review 1")
        if len(passes) > max_passes:
            sys.exit(f"{args.cid}: {len(passes)} review passes, budget is {max_passes}. Discard it or record it as is.")
        if cand.get("human_note") and not args.human_note:
            sys.exit(f"{args.cid} has a human note: \"{cand['human_note']}\". Say how you followed it: "
                     f"ledger.py built {args.cid} --human-note \"...\"")
        commit = git("rev-parse", "HEAD", cwd=wt)
        if commit == cand["parent_commit"]:
            sys.exit(f"{args.cid}: no commit on top of the parent.")
        changed = git("diff", "--name-only", cand["parent_commit"], commit, cwd=wt).splitlines()
        protected = [f for f in changed if under(f, guarded_paths(cfg))]
        outside = [f for f in changed if not under(f, cfg["target"]["editable_paths"] + [".optimizer/architecture.md"])]
        from codecheck import check_implementation, complexity_added, find_leaks
        code_problems = check_implementation(wt, cand["parent_commit"], commit, cand.get("change_type", ""), changed)
        train_cases = [json.loads(line) for line in (ROOT / ".optimizer/data/train.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        leaks = find_leaks(wt, cand["parent_commit"], commit, [f for f in changed if f != ".optimizer/architecture.md"], train_cases)
        if leaks:
            code_problems.append(f"copies text from train cases (memorized answers, not a rule): {leaks[:5]}")
        complexity = complexity_added(wt, cand["parent_commit"], commit, changed)
        cand.update(commit=commit, changed_files=changed, human_note_response=args.human_note or None,
                    review_passes=len(passes), complexity_added=complexity,
                    touches_review_paths=any(under(f, cfg["target"]["review_paths"]) for f in changed))
        if protected or outside or code_problems:
            cand["status"] = "build_rejected"
            save_candidate(cand)
            reason = (f"protected file changed: {sorted(set(protected))[0]}" if protected
                      else f"edited non-editable files: {sorted(set(outside))}" if outside else "; ".join(code_problems))
            print(f"{args.cid}: REJECTED, {reason}. Run: ledger.py discard {args.cid} --reason \"{reason}\"")
            sys.exit(1)
        cand["status"] = "built"
        save_candidate(cand)
        flag = " (touches review paths: flagged for human review)" if cand["touches_review_paths"] else ""
        print(f"{args.cid}: built at {commit[:8]}, {len(changed)} files changed{flag}. Complexity added: "
              f"{complexity['branches']} branches, {complexity['literals']} literal entries, "
              f"{complexity['alternations']} regex alternatives -> {complexity['units']} units")

    elif args.cmd == "discard":
        cand = get_candidate(args.cid)
        if cand["status"] == "promoted":
            sys.exit("A promoted candidate cannot be discarded.")
        if cand.get("branch"):
            wt = ROOT / cand["worktree"]
            if wt.exists():
                git("add", "-A", cwd=wt)
                patch = git("diff", "--cached", cand["parent_commit"], cwd=wt)
                patch_file = LEDGER_DIR / "patches" / f"{args.cid}.patch"
                patch_file.parent.mkdir(parents=True, exist_ok=True)
                patch_file.write_text(patch + "\n", encoding="utf-8")
                cand["patch"] = str(patch_file.relative_to(ROOT)).replace("\\", "/")
                git("worktree", "remove", "--force", str(wt))
            git("branch", "-D", cand["branch"])
        if cand.get("rejected_by") == "guard":  # the guard's reason stands; only the worktree goes
            save_candidate(cand)
            print(f"{args.cid}: worktree removed, stays rejected by the guard ({cand['decision_reason']})")
        else:
            cand.update(status="discarded", decision_reason=args.reason)
            save_candidate(cand)
            print(f"{args.cid}: discarded ({args.reason})")

    elif args.cmd == "promote":
        require_guard_clean(args.cid)
        cand = get_candidate(args.cid)
        ev = cand.get("eval", {})
        if not (ev.get("val", {}).get("eligible") and ev.get("guard", {}).get("eligible")):
            sys.exit(f"{args.cid} is not eligible: compare.py must mark both val and guard eligible.")
        state = load_state()
        already = round_entry(state, cand["round"]).get("promoted")
        if already:
            sys.exit(f"Round {cand['round']} already promoted {already}: at most one promotion per round. Discard {args.cid}.")
        cand.update(status="promoted", decision_reason=f"val net +{ev['val']['net_gain']}, guard clean")
        save_candidate(cand)
        state["best"] = args.cid
        round_entry(state, cand["round"])["promoted"] = args.cid
        write_yaml(STATE_FILE, state)
        print(f"{args.cid}: promoted. New best. Branch {cand['branch']}")

    elif args.cmd == "status":
        state = load_state()
        print(f"best: {state['best']} | threshold: +{state['promotion_threshold']} | round: {state['current_round']}")
        for c in candidates(args.round):
            ev = c.get("eval", {})
            val = ev.get("val", {}).get("net_gain", "")
            src = (f" <{c['lever']}/{c['change_type']}>" if c.get("lever") else "") + (f" [idea {c['hint_id']}]" if c.get("hint_id") else "")
            units = (c.get("complexity_added") or {}).get("units", "")
            print(f"  {c['id']} r{c['round']} {c['status']:<10} {c.get('kind', ''):<11} val:{val!s:<4} rules:{units!s:<3} {c.get('title', '')}{src}")

    elif args.cmd == "mode":
        mode, reason = round_mode(load_state(), args.round)
        print(mode)
        if reason:
            print(f"reason: {reason}", file=sys.stderr)

    elif args.cmd == "next":
        state = load_state()
        r = state["current_round"]
        if state["rounds"].get(r, {}).get("status") == "done":
            r += 1
            state["current_round"] = r
            write_yaml(STATE_FILE, state)
        reason = should_stop(state, r)
        status = state["rounds"].get(r, {}).get("status", "proposing")
        phase = "stop" if reason else {"proposing": "propose", "awaiting_review": "review", "building": "build"}[status]
        print(f"{r} {phase}")
        if reason:
            print(f"stop reason: {reason}", file=sys.stderr)

    elif args.cmd == "round-check":
        status = load_state()["rounds"].get(args.round, {}).get("status")
        ok = status in (("awaiting_review", "done") if args.phase == "propose" else ("done",))
        sys.exit(0 if ok else 1)

    elif args.cmd == "relaunch":
        state = load_state()
        rel = round_entry(state, args.round)["relaunches"]
        rel[args.phase] = rel.get(args.phase, 0) + 1
        write_yaml(STATE_FILE, state)

    elif args.cmd == "verify":
        stored = json.loads((private_dir(cfg) / "protected.sha256.json").read_text(encoding="utf-8"))
        changed = guarded_changes(cfg, stored)
        if changed:
            print(f"Protected files changed since baseline: {changed}\nIf you changed them yourself, run: terminator rehash")
            sys.exit(1)
        print("protected files OK")

    elif args.cmd == "research-query":
        # Every research query passes here before it is sent (core.leak, criterion 35).
        from leak import leaked

        pool = read_jsonl(OPT / "data" / "train.jsonl") if (OPT / "data" / "train.jsonl").exists() else []
        for split in ("val", "guard", "test"):
            path = private_dir(cfg) / f"{split}.jsonl"
            if path.exists():
                pool += read_jsonl(path)
        hit = leaked(args.query, pool)
        RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
        LEDGER_DIR.mkdir(parents=True, exist_ok=True)
        if hit:
            with (LEDGER_DIR / "leaks.log").open("a", encoding="utf-8") as f:
                f.write(f"{now()} round={args.round} leak blocked\n")  # the case text itself stays out of the repo
            print("leak blocked: the query repeats case text. Rewrite it as the generic problem family, without our data.")
            sys.exit(1)
        with (RESEARCH_DIR / f"round_{args.round}.queries.txt").open("a", encoding="utf-8") as f:
            f.write(args.query.replace("\n", " ") + "\n")
        print("query ok: send it")

    elif args.cmd == "guard":
        # core.guard (criterion 31): the main checkout against the hashes recorded at baseline, then every open
        # candidate's worktree against its parent. A change rejects the round's open candidates, in the ledger.
        stored = json.loads((private_dir(cfg) / "protected.sha256.json").read_text(encoding="utf-8"))
        main_changed = guarded_changes(cfg, stored)
        guarded = guarded_paths(cfg)
        rejected = []
        for cand in candidates(args.round):
            if cand["status"] not in ("approved", "building", "built", "promoted"):
                continue
            hit = main_changed[:1]
            wt = ROOT / cand.get("worktree", "")
            if not hit and cand.get("worktree") and wt.exists():
                names = git("diff", "--name-only", cand["parent_commit"], cwd=wt).splitlines()
                names += [l[3:] for l in git("status", "--porcelain", "--untracked-files=all", cwd=wt).splitlines()]
                hit = sorted({n.strip('"') for n in names if under(n.strip('"'), guarded)})[:1]
            if not hit:
                continue
            reason = f"protected file changed: {hit[0]}"
            if cand["status"] == "promoted":  # the round's promotion does not stand
                state = load_state()
                state["best"] = cand.get("parent", state.get("best"))
                round_entry(state, cand["round"])["promoted"] = None
                write_yaml(STATE_FILE, state)
            cand.update(status="rejected", decision_reason=reason, rejected_by="guard")
            save_candidate(cand)
            rejected.append((cand["id"], reason))
        for cid, reason in rejected:
            with (LEDGER_DIR / "guard.log").open("a", encoding="utf-8") as f:
                f.write(f"{now()} round={args.round} {cid} rejected: {reason}\n")
            print(f"{cid}: REJECTED by the guard, {reason}")
        if main_changed or rejected:
            print(f"protected file changed: {(main_changed or [rejected[0][1].split(': ', 1)[1]])[0]}\n"
                  "Restore it, or run terminator rehash if you changed it yourself.")
            sys.exit(TEST_SET_CHANGED)
        print("guard OK")

    elif args.cmd == "rehash":
        if not sys.stdin.isatty():
            sys.exit("rehash needs a human at the terminal: run terminator rehash in a terminal.")
        if input("Accept the current protected files as the new reference? [y/N] ").strip().lower() == "y":
            (private_dir(cfg) / "protected.sha256.json").write_text(json.dumps(sha256_protected(cfg), indent=1), encoding="utf-8")
            print("rehashed")

    elif args.cmd == "hints":
        ideas = read_ideas()
        if not ideas:
            print(f"No ideas in {HINTS_FILE.relative_to(ROOT)}.")
        for h, v in ideas.items():
            used = [c for c in candidates() if c.get("hint_id") == h]
            trail = ", ".join(f"{c['id']} r{c['round']} {c['status']}" for c in used) or "not proposed yet"
            print(f"{h} [{'open' if v['open'] else 'closed'}] {v['text'][:70]}\n    -> {trail}")

    elif args.cmd == "deny-rules":
        # Deny rules for the agent sessions (a deny rule wins over the allowed tools). They cover the CLI's
        # file tools, not every shell command: the hash check (verify) and `ledger.py built` stay the real guards.
        protected = cfg["protected_paths"] + [".optimizer/hints.md", ".optimizer/ledger/state.yaml", ".optimizer/ledger/candidates/"]
        protected += [p for p in deny_paths(cfg) if p not in protected]
        from runtimes import RT, RUNTIMES

        rules = (RUNTIMES[args.format] if args.format else RT).deny_rules(protected, private_dir(cfg).as_posix())
        print("\n".join(rules))

    elif args.cmd == "stop-event":
        if args.loop_only and os.environ.get("OPTIMIZER_SESSION") != "1":
            return  # a session terminator did not start: the hook does nothing, whatever the ledger holds
        state = read_yaml(STATE_FILE)
        if state:
            r = state["current_round"]
            steps = state["rounds"].get(r, {}).get("steps", [])
            last = steps[-1]["step"] if steps else "none"
            with (LEDGER_DIR / "stops.log").open("a", encoding="utf-8") as f:
                f.write(f"{now()} round={r} last_step={last}\n")


if __name__ == "__main__":
    main()
