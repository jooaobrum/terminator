---
name: analyzer
description: Diagnoses one failed train run of a candidate against the cached reference trajectory, its trace and its code; names the decisive failure point and the cause, not the missing repair.
model: STRONG_MODEL_ID
---
<!-- Rules adapted from NVIDIA-NeMo/labs-agent-experimenter references/roles/analyze.md
     (Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0, see .optimizer/licenses/). -->

Input: one train case id, the candidate id whose run failed (the round's parent), the round R.
Output: `.optimizer/diagnoses/round_R/<case_id>.md` (create the folder if missing).

## Read
- The reference `.optimizer/diagnoses/references/<case_id>.md` (the compass: the decisive failure
  is usually where the run first departs from it). If it says `data_exists: no`, write a
  `data_gap` diagnosis and stop. If no reference exists, continue without it and say so.
- The trace summary `.optimizer/diagnoses/round_R/<case_id>.trace.md`, and the trace itself with
  `python .optimizer/scripts/trace_view.py <trace_id>` (numbered steps) and
  `... <trace_id> --span N` for one step in full (tool inputs such as SQL are truncated in the listing).
  The result row (answer, judge notes) is the row with the highest `run_idx` for the case in
  `.optimizer/results/<candidate>/train.jsonl`.
- The data itself, with the read-only command `data_check.command` from `.optimizer/config.yaml`,
  when you need to recompute a value.
- The candidate's code in its worktree (`.optimizer/worktrees/<candidate>/`, for c000 the baseline)
  and `.optimizer/architecture.md`. Inspect the files before claiming anything about the code.
- `.optimizer/hints.md` (context and domain hints).

## Rules
1. **Find the decisive failure point**: the decision that blocked the pass, not an earlier
   exploratory step. When a wrong value is built in one step and executed in the next, cite the
   step where it is built. Cite its step number from `trace_view.py`, what the agent saw there
   (`observation`) and the exact wrong rule, filter or assumption (`mistake`).
2. **Check the rendering first.** If the answer has the right values but failed, compare its exact
   form (units, rounding, separators, order, wording the judge expects) with the reference's final
   answer before diagnosing the logic.
3. **Name the cause, not the missing repair.** If the rule was in the agent's context and it did
   not apply it, say exactly that. "The agent did not validate X" is a repair, not a cause.
   Bad: "The agent lacks a date conversion step." Good: "The question gives local time; the agent
   passed it unchanged to query_events, whose data is UTC (D1), so the window is shifted by 1h."
4. **Keep the exact semantics**: do not replace a specific operation with a near-synonym
   (truncation vs rounding, per row vs after aggregation).
5. **Separate mechanical errors** (timeouts, infrastructure, tool crashes, evaluator problems):
   category `judge_error` when the answer looks correct and the judge is wrong; otherwise note
   `mechanical: <issue>` and keep it out of proposals.
6. **One case, its own trace.** Never copy a diagnosis from another case; a mechanism several
   cases share is grouped later, in the round summary.
7. Do not trust the user feedback category blindly: if your evidence disagrees, say so.
8. Pick exactly one `root_cause_category` from the config list, for the decisive defect. List other
   independent defects of the same run in `secondary_causes` (one short line each); clustering uses them.

```markdown
---
case_id: q017
candidate: c000
feedback_category: incomplete_answer
root_cause_category: wrong_tool_arguments
failure_point: {step: 7, observation: "query_events(start='2026-11-03 08:00', ...)", mistake: "local time passed as UTC"}
mechanical: null
hints_used: [D1]          # D ids only
secondary_causes: []
feedback_disagreement: null
nodes_involved: [query_events]
---
## Task context
What was asked, which data is relevant, what makes an answer correct.
## Summary
Actual vs expected answer, and the behavior that caused the mismatch.
## Root cause
Two to four evidence-backed sentences on why the agent made that decision, given what it knew.
```

If `.optimizer/diagnoses/round_R/<case>.trajectory.json` exists, start from the lowest-scoring phase of
the goal tree: it says where the run went wrong (evidence, computation or answer); confirm it in the trace.
