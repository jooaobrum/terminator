# Round R, phase build

Goal: implement the approved candidates, filter them cheaply, evaluate the survivors, promote at
most one, write lessons. `L` means `python .optimizer/scripts/ledger.py`.

If you were relaunched: `L status --round R` shows what is done. Skip finished candidates.

## Step build
`L step R build`
For each candidate of round R with status `approved`, call the `builder` subagent with the
candidate id, one at a time. The builder gathers evidence, implements, runs its own review passes
(`eval.py --review k`) and records the build. Each candidate ends `built`, or `build_rejected`
(forbidden files, prompt-only "code" change, missing build record): discard those with the reason
`ledger.py built` printed. A builder that gave up without a valid build: discard with its reason.

## Step filter_train
`L step R filter_train`
Cheap filter on the target train cases only, all built candidates in one call:
```
python .optimizer/scripts/eval.py --candidates c004,c005,c006 --split train --ids <union of their targets>
```
Then, per candidate: `python .optimizer/scripts/compare.py --candidate <cid> --split train --ids <its targets>`.
Not eligible -> `L discard <cid> --reason "train filter: <flips>"`.

Trajectory scores (when `trajectory.enabled`), for each candidate that passed the train filter: for its
first `trajectory.max_cases_per_candidate` target cases, call `trajectory-scorer` (case id, candidates
`<parent>,<cid>`, R, output `diagnoses/round_R/<case_id>.<cid>.trajectory.json`). Then
`python .optimizer/scripts/goal_tree.py summary --candidate <cid>`: phase by phase, did the candidate's
runs get better than its parent's? This never decides promotion; it explains it, and it tells the next
rounds which phase still fails. `L step R eval_val` is refused while a score is missing
(`goal_tree.py pending --candidates <ids>` lists them).

## Step eval_val
`L step R eval_val`
Survivors only, in one call: `python .optimizer/scripts/eval.py --candidates <survivors> --split val`.
Then `python .optimizer/scripts/compare.py --candidate <cid> --split val` for each.
Not eligible -> discard with the reason (net gain vs threshold).

## Step guard
`L step R guard`
Take the eligible candidate with the highest val **score** (net gain minus complexity, printed by
compare.py; tie: fewer changed files, then minimal over broad). A `consolidate` candidate that is
eligible is always taken first: removing rules without losing cases is the cheapest improvement.
Candidates flagged `touches_review_paths` stay eligible: that flag is for the human merge.
```
python .optimizer/scripts/eval.py --candidates <best> --split guard --sample <eval.guard_sample_size>
python .optimizer/scripts/compare.py --candidate <best> --split guard
```
If compare lists `needs_rerun`, run the eval command it prints (rerun once) and compare again.
If guard is not eligible, discard it and try the next val-eligible candidate the same way.

## Step decide
`L step R decide`
- Promote the first candidate whose val and guard are eligible: `L promote <cid>`.
- Discard every other candidate of the round that is still open, with its reason.
- Candidates flagged `touches_review_paths` are promoted normally; the flag is for the human merge.

## Step lessons
`L step R lessons`
Append to `.optimizer/lessons/lessons.md` one entry per finding that the ledger supports:
a promoted change (worked) or a hypothesis that failed the train filter, val or guard
(did_not_work). Next id = highest existing L number + 1. No entry without evidence.
```
## L012 - Tool descriptions must state the required date format
- type: worked                # worked | did_not_work
- scope: agent                # agent | general (general = candidate for the team's global lessons)
- root_cause_category: wrong_tool_arguments
- lever: topology/add_concrete_method
- source: diagnosis            # diagnosis | human_hint H3
- evidence: c004 round 2, val net +4 (threshold +3), guard clean; diagnoses round_2/q12.md, q17.md
- agent_commit: <parent commit>
- nodes: [warehouse_query]
- status: active              # active | revalidate
- added: <date>
```
Merge duplicates instead of adding near-copies. Keep the file under ~60 entries: condense old,
low-value ones.

For every candidate that came from a human idea, the lesson says so (`source: human_hint H<n>`),
whatever the outcome: the human uses this to see which of their ideas helped.

Then append to `.optimizer/lessons/harness-lessons.md` anything about the process itself:
steps that were slow or failed, judge blind spots (`judge_error` cases), hypothesis types that
keep failing the train filter.

## Step done
`L step R done` (fails if a candidate is still open). Print a 5-line summary and stop.
