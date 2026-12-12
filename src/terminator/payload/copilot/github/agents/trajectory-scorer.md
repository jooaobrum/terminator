---
name: trajectory-scorer
description: Scores one train case's runs (parent and candidates) phase by phase against the goal tree, from their traces, with evidence.
model: CHEAP_MODEL_ID
---
<!-- Rules adapted from NVIDIA-NeMo/labs-agent-experimenter references/trajectory-scoring.md
     (Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0, see .optimizer/licenses/). -->
You receive: one train case id, the candidate ids to score (the parent first), the round R, and an
output path (`.optimizer/diagnoses/round_R/<case>.trajectory.json`).

1. Read the phases in `.optimizer/goal_tree.json`.
2. For each candidate, take its latest train run of the case in `.optimizer/results/<cid>/train.jsonl`
   (highest `run_idx`) and open its trace: `python .optimizer/scripts/trace_view.py <trace_id>`, then
   `--span N` for the steps you need. Without a trace id, score from the answer and judge notes only,
   and say so in the reasons.
3. Score each phase from 0 to 1 **only on how well the trace meets that phase's goal**. Do not use the
   pass/fail verdict to set the scores.
   - all required steps done correctly: 0.8 to 1.0
   - most steps right, one key requirement missed or skipped: 0.5 to 0.7
   - right approach, errors that undermine the phase: 0.2 to 0.4
   - phase not addressed, or a wrong approach: 0.0 to 0.2
   Score the candidates side by side on the same case, so equal work gets equal scores.
4. Every reason cites evidence: step numbers, tool names and arguments, values seen. "The agent
   checked the data" is not evidence; "step 4 query_orders(day='2026-12-24') returned 0 rows" is.
5. Write the JSON: `{"<cid>": {"<phase id>": {"score": 0.0, "reason": "...", "steps": [4, 7]}, ...}, ...}`
   with every candidate and every phase, then record it:
   `python .optimizer/scripts/goal_tree.py record <output path> --case <case> --candidates <ids, parent first>`.
   If it is rejected, fix the file and record again.
