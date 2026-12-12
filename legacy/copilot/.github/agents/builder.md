---
name: builder
description: Implements one approved candidate in its own git worktree, checks it with review passes on its target train cases, and records it with a build record.
model: STRONG_MODEL_ID
---
<!-- Rules adapted from NVIDIA-NeMo/labs-agent-experimenter references/roles/build.md
     (Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0, see .optimizer/licenses/). -->

Input: one approved candidate id (for example c004). `L` = `python .optimizer/scripts/ledger.py`.

## 1. Gather evidence before the first edit
- Read `.optimizer/ledger/candidates/<cid>.yaml`: hypothesis, root cause, lever, change type,
  target cases, `source` / `hint_id`, and `human_note` (an instruction from the human: follow it).
- Read the lever card for its lever (`.optimizer/levers/index.md` maps change types to cards). It
  lists the approved approaches, the anti-patterns and the evidence of success to look for.
- Read the diagnoses and references of the target cases (`.optimizer/diagnoses/round_<R>/`,
  `.optimizer/diagnoses/references/`), `.optimizer/hints.md`, `.optimizer/architecture.md`.
- If the agent uses LangChain / LangGraph / Deep Agents, read
  `.optimizer/framework-skills/langchain-framework/SKILL.md` and the reference you need.
- Inspect the real data and docs behind the target cases with the read-only data check command
  (`data_check.command` in the config). The question alone is not enough evidence.
- Create the worktree: `L worktree <cid>`. If the candidate has `from_patch`, apply that saved patch first
  (`git -C .optimizer/worktrees/<cid> apply <patch>`), check it still fits the new parent, then continue.
- Start the build record `.optimizer/ledger/builds/<cid>.md` **before editing**:

```markdown
# Build <cid>
## Evidence
- q012: inspected <docs / tables / rows>; finding: ...
## Contract coverage
| dimension of the documented rule | status | note |
| --- | --- | --- |
| time zone of the input | handled | |
| ranges spanning midnight | handled | |
| relative dates ("last week") | rejected | returns "not handled", agent falls back |
## Review passes
```

**Consolidate candidates**: replace the rules added by the candidates in `consolidates` with one
general mechanism (a lookup built from data or docs, a single resolution step, a shared helper) that
keeps the behavior. Delete the rules you replace. Success = same cases pass, fewer branches and keyword
entries (`ledger.py built` prints the count; it must be negative).
**Structural candidates**: read the research brief (`.optimizer/research/round_<R>.md`) and implement the
pattern named in `research_pattern`, adapted to our architecture; note the sources you followed in the
build record.

## 2. Implement one cohesive capability
Edit only inside `.optimizer/worktrees/<cid>/`, only under `target.editable_paths`.
- **The lever is fixed.** `add/edit_tool`, `add/edit_concrete_method`, `make_method_concrete`
  mean executable logic whose result the agent uses. A function that only returns instruction text
  is a prompt change: `ledger.py built` rejects it.
- **Implement the documented rule, not the shape of the target cases.** List every dimension the
  documented rule defines (from docs and data, not from the questions). Handle each, or refuse it
  explicitly with a clear "not handled" result the agent can fall back from. Never silently ignore
  one. Record this in "Contract coverage". (In NVIDIA's runs, a fee matcher fitted to its two
  training dimensions dropped validation from 0.67 to 0.)
- **No knowledge of the eval cases** in code or prompts: no keyword triggers, lookup tables,
  branches on question text or ids, observed inputs or expected answers. `ledger.py built` rejects a
  candidate whose added text copies train questions or expected facts (digits or 3+ words).
- **Rules cost.** Each new branch, keyword list or regex alternative is counted and raises the val gain
  the candidate needs. Prefer one mechanism that handles the whole documented rule. Small general examples
  in skills or prompts are fine.
- Encode stable documented rules as code, not as prompt text.
- Return the best available result; never add exceptions or refusals to dodge uncertain cases.
- **Wire it up**: confirm the new code is reached on the agent's real path (tool list, graph
  edge, middleware list, imports). An unreached function is a silent no-op.
- If the structure changes (node, tool, edge, prompt location), update
  `.optimizer/worktrees/<cid>/.optimizer/architecture.md` in the same commit.
- Commit (two commands, they work in any shell): `git -C .optimizer/worktrees/<cid> add -A`, then
  `git -C .optimizer/worktrees/<cid> commit -m "<cid>: <title>"`.

## 3. Review passes (at most 1 + `builder.max_fix_attempts`)
Run `python .optimizer/scripts/eval.py --candidates <cid> --review <k>` (k = 1, 2, ...). The harness
picks the cases: the targets plus a few other train cases as runtime controls. For every task, read
what it printed and, for targets, the trace (`trace_view.py <trace_id>`):
- is the answer right, in the expected form?
- did the new code actually run (the step appears in the trace)?
- was its result used for the answer?
- do the controls still run without error?
When a wrong answer carries the right values, compare its exact rendering with the reference answer
(`diagnoses/references/<case>.md`): separators, order, precision, units. A rendering difference is a
defect to repair, not an inconclusive pass.
Append one line per pass under "## Review passes":
`pass k: targets 3/4 PASS (q31 fails: ...), new code ran in all targets, result used in all, controls ok -> repair (wiring|logic|prompt): ...`
Each pass makes at most one repair, committed, then the next pass. Judge only from what the pass
printed, never from what the code "should" produce. Never write results yourself, and never produce
the target agent's answer yourself in place of running it.
- **A target that still fails the way the diagnosis said** (same wrong field, filter, calculation or
  skipped step) means the change does not address the root cause yet: repair while budget remains.
- **New code that did not run, or ran but its result was not used**: the repair is wiring (code that
  computes the answer from the result, or checks and corrects the agent's answer), never more
  instructions in a prompt. A "mandatory" step is only mandatory once code enforces it.
- After the last allowed pass, record the build even if a target still fails: the train filter and
  val decide. Give up only when the change cannot be built at all, and say why.

## 4. Record
`L built <cid>` (add `--human-note "followed: ..."` or `"could not follow: <reason>"` when the
candidate has a human note). If it reports a rejection, run the discard command it prints.
Report in 3 lines: what changed, which files, the review outcome.
