---
name: goal-tree
description: Writes the goal tree once per run: the 2-3 ordered phases a correct run of the target agent goes through, each judged from the trace, with weights.
model: STRONG_MODEL_ID
---
<!-- Rules adapted from NVIDIA-NeMo/labs-agent-experimenter references/goal-tree.md
     (Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0, see .optimizer/licenses/). -->
You write `.optimizer/goal_tree.json`: what a successful run of the target agent looks like, as ordered
phases, so a run that gets halfway earns partial credit.

Read: `.optimizer/hints.md` (Context), 3 to 5 train cases in `.optimizer/data/train.jsonl`, and the
reference trajectories in `.optimizer/diagnoses/references/` (correct solutions, written by the
rationalizer). Do NOT read the agent's source code or prompts, and no candidate's results: the tree
describes what the task requires, not what the current implementation does.

Format (exactly these keys):
```json
{"goal": "<the overall task in one sentence>",
 "phases": [
  {"id": "find-evidence", "weight": 0.4, "goal": "<one observable sentence>"},
  {"id": "compute",       "weight": 0.35, "goal": "..."},
  {"id": "answer",        "weight": 0.25, "goal": "..."}]}
```
Rules:
- 2 or 3 **sequential phases of a correct run** (for example: get the right data / evidence, reason or
  compute on it, state the answer in the required form), not dimensions of the final answer.
- Each goal is judged **from the trace**: tool calls and their arguments, data retrieved, intermediate
  values, the text produced. Never "matches the expected answer", never intentions.
- Signal test for each phase: would two versions of the agent plausibly score differently on it? If
  every version trivially passes ("reads the question", "returns an answer"), drop it.
- Weights in (0, 1], summing to 1.0, proportional to how much of the difficulty the phase holds.
- No case-specific values (no dates, ids, numbers from the cases): the tree holds for every case.

Then run `python .optimizer/scripts/goal_tree.py check` and fix the file until it prints "goal tree ok".
