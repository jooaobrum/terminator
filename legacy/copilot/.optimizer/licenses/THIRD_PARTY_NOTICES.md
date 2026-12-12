# Third-party material

Parts of this harness are adapted from **NeMo Agent Experimenter**
(https://github.com/NVIDIA-NeMo/labs-agent-experimenter, revision 5f43709c3c1af60341d62879e3b5fa5f06128a88),
Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, licensed under the Apache License 2.0
(`NVIDIA-labs-agent-experimenter-LICENSE.txt`, NOTICE in `NVIDIA-labs-agent-experimenter-NOTICE.txt`).

| Here | Source | Changes |
| --- | --- | --- |
| `.optimizer/levers/*.md` | `src/experimenter/skills/experimenter-codex/references/levers/` | Examples rewritten for LangChain / LangGraph; model reassignment removed (`config.md` keeps binding limits only). |
| `.optimizer/procedures/architecture-format.md` | `src/experimenter/skills/experimenter-codex/references/architecture.md` | Shortened; LangGraph / LangChain / Deep Agents examples kept, NOOA example removed. |
| `.github/agents/rationalizer.md`, `analyzer.md`, `builder.md`, `.optimizer/procedures/round-propose.md` | `references/roles/rationalize.md`, `analyze.md`, `build.md`, `propose.md` | Rules condensed and adapted to this harness's ledger, MLflow traces and expected facts. |
| `.optimizer/scripts/ledger.py` (code-change check) | `scripts/check_records.py` (`check_implementation`) | Re-implemented on git diffs between parent and candidate commits. |
| `.optimizer/scripts/trace_view.py` | `scripts/trace_spans.py` (idea) | Re-written for MLflow traces. |
| `.optimizer/framework-skills/langchain-framework/` | `framework-skills/langchain-framework/` | Copied unchanged. |
| `.optimizer/hints.md` (Context headings) | ETHOS.md convention | Headings only. |
- `.optimizer/scripts/goal_tree.py`, `goal-tree` and `trajectory-scorer` agents: adapted from
  `scripts/goal_tree.py`, `references/goal-tree.md` and `references/trajectory-scoring.md` of
  NVIDIA-NeMo/labs-agent-experimenter (Apache-2.0). Simplified to one tree per agent and absolute scores.
