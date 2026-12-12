"""A ledger mirroring the captures' story (shop-agent, 3 rounds), written by hand so every `watch` status renders the
same on every machine from a fixed clock. `write(repo, private, status)` sets the files for one of the 7 statuses."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

NOW = datetime(2026, 12, 11, 11, 37, 2, tzinfo=timezone.utc)
STATUSES = ["RUNNING", "YOUR TURN", "STALLED?", "STOPPED", "NEEDS A FIX", "FINISHED", "DONE"]


def iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def cand(cid, rnd, status, title, **extra) -> dict:
    base = {"id": cid, "round": rnd, "status": status, "title": title, "kind": "minimal", "parent": "c000",
            "lever": "topology", "change_type": "edit_concrete_method", "root_cause_category": "guideline_violation",
            "target_case_ids": extra.pop("targets", ["Q009", "Q013"]), "created_at": iso(extra.pop("created", 80)),
            "updated_at": iso(extra.pop("updated", 70))}
    base.update(extra)
    return base


def steps(names, start_minutes_ago, gap=3) -> list:
    return [{"step": n, "at": iso(start_minutes_ago - i * gap)} for i, n in enumerate(names)]


PROPOSE = ["select", "evaluate_parent", "diagnose", "propose", "awaiting_approval"]
BUILD = ["build", "filter_train", "eval_val", "guard", "decide", "lessons", "done"]


def write(repo: Path, private: Path, status: str, max_rounds: int = 6) -> None:
    led = repo / ".optimizer" / "ledger"
    (led / "candidates").mkdir(parents=True, exist_ok=True)
    (led / "sessions").mkdir(parents=True, exist_ok=True)
    res = repo / ".optimizer" / "results"
    final = status == "DONE"
    finished = status in ("FINISHED", "DONE")
    r3_status = {"YOUR TURN": "awaiting_review"}.get(status, "done" if finished else "building")
    r3_steps = steps(PROPOSE, 40) + [{"step": "review (2 approved)", "at": iso(8)}]
    r3_steps += steps(BUILD, 30, 4) if finished else ([] if status == "YOUR TURN" else [{"step": "build", "at": iso(4)}])
    if status == "YOUR TURN":
        r3_steps = steps(PROPOSE, 40)
    rounds = {
        1: {"mode": "normal", "status": "done", "promoted": "c001", "steps": steps(PROPOSE + ["review (3 approved)"] + BUILD, 200, 6), "relaunches": {}},
        2: {"mode": "normal", "status": "done", "promoted": "c004", "steps": steps(PROPOSE + ["review (3 approved)"] + BUILD, 140, 4), "relaunches": {}},
        3: {"mode": "normal", "status": r3_status, "promoted": "c011" if finished else None, "steps": r3_steps, "relaunches": {}},
    }
    state = {"baseline_commit": "05d13086", "best": "c011" if finished else "c004", "promotion_threshold": 3,
             "split_sizes": {"test": 15, "train": 17, "val": 17, "guard": 11, "flaky": 0},
             "current_round": 4 if finished else 3, "rounds": rounds, "created_at": iso(300)}
    if final:
        state["final"] = {"candidate": "c011", "test_pass_rate": {"baseline": 0.533, "candidate": 0.8}, "generalizes": True}
    (led / "state.yaml").write_text(yaml.safe_dump(state, sort_keys=False), encoding="utf-8")

    ok_eval = lambda flips, val: {"train": {"eligible": True, "flips_to_pass": flips},  # noqa: E731
                                  "val": {"eligible": True, "net_gain": val, "required": 3},
                                  "guard": {"eligible": True, "confirmed_regressions": []}}
    cands = [
        {"id": "c000", "round": 0, "status": "promoted", "title": "baseline", "created_at": iso(300)},
        cand("c001", 1, "promoted", "Convert Paris-local dates to UTC", targets=[f"Q{i:03d}" for i in range(1, 8)],
             eval=ok_eval([f"Q{i:03d}" for i in range(1, 8)], 11), complexity_added={"units": 5}, commit="a1", created=190, updated=150),
        cand("c004", 2, "promoted", "Revenue metric net of refunds (rebuild of c002)", targets=["Q020", "Q021", "Q022", "Q023"],
             eval={**ok_eval(["Q020", "Q021", "Q022", "Q023"], 4), "trajectory": {"total": {"delta": 0.33}}},
             complexity_added={"units": 4}, commit="a4", created=130, updated=125),
        cand("c005", 2, "discarded", "Share answers rendered as percent", decision_reason="val net +2 < +3 (only 2 share cases on val)",
             eval={"val": {"eligible": False, "net_gain": 2, "required": 3}}, commit="a5", created=130, updated=96),
        cand("c010", 3, "discarded" if finished else "built", "Refund share rendered as a percentage", commit="b0",
             eval={"train": {"eligible": True, "flips_to_pass": ["Q009"]}, "trajectory": {"total": {"delta": 0.14}}},
             decision_reason="val net +2 < +3 (only 2 share cases on val)" if finished else None, created=27, updated=7),
        cand("c011", 3, "promoted" if finished else "approved", "Customers metric counts distinct customers",
             targets=["Q037", "Q038", "Q039", "Q042", "Q043"], created=27, updated=20,
             **({"eval": {**ok_eval(["Q037", "Q038", "Q039", "Q042", "Q043"], 4), "trajectory": {"total": {"delta": 0.16}}},
                 "commit": "b1"} if finished else {})),
        cand("c012", 3, "rejected", "One number-formatting step for every metric", human_note="too wide for now",
             created=27, updated=20, kind="broad"),
    ]
    if status == "YOUR TURN":
        for c in cands[4:]:
            c.update(status="proposed", eval={}, commit=None, human_note=None)
    for c in cands:
        (led / "candidates" / f"{c['id']}.yaml").write_text(yaml.safe_dump(c, sort_keys=False), encoding="utf-8")
    best = state["best"]
    fixed = {"c004": 11, "c011": 16}[best]
    rows = [{"id": f"Q{i:03d}", "passed": i < fixed} for i in range(17)]
    (res / best).mkdir(parents=True, exist_ok=True)
    (res / best / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    log = led / "sessions" / "round3_build_try0.log"
    log.write_text("[builder] $ .optimizer/scripts/eval.py --candidates c010 --review 1\n", encoding="utf-8")
    for n, cost in ((1, 3.4), (2, 2.8), (3, 1.4)):
        (led / "sessions" / f"round{n}_build_try0.usage.json").write_text(json.dumps({"cost_usd": cost}), encoding="utf-8")
    idle = {"STALLED?": 5 * 60 + 1}.get(status, 0)
    stamp = (NOW - timedelta(seconds=idle)).timestamp()
    os.utime(log, (stamp, stamp))
    if status == "STALLED?":  # the last recorded step is older too
        rounds[3]["steps"][-1]["at"] = iso(6)
        (led / "state.yaml").write_text(yaml.safe_dump(state, sort_keys=False), encoding="utf-8")

    heartbeat = {"STOPPED": 41}.get(status, 5)
    loop = {"state": "running", "pid": 4242, "reason": None, "updated_at": (NOW - timedelta(seconds=heartbeat)).isoformat()}
    if status == "STOPPED":
        loop["reason"] = "stopped with Ctrl+C: terminator run resumes"
        loop["state"] = "running"  # a run killed without cleanup: only the old heartbeat tells
    if finished:
        loop.update(state="finished", reason="max rounds reached" if max_rounds == 3 else "no promotion in 2 rounds")
    (led / "loop.json").write_text(json.dumps(loop), encoding="utf-8")

    private.mkdir(parents=True, exist_ok=True)
    hashes = private / "protected.sha256.json"
    hashes.unlink(missing_ok=True)
    if status == "NEEDS A FIX":
        hashes.write_text(json.dumps({".optimizer/scripts/eval.py": "0" * 64, ".optimizer/terminator.lock": "0" * 64}),
                          encoding="utf-8")
