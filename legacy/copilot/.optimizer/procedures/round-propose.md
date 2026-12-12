<!-- Proposal rules adapted from NVIDIA-NeMo/labs-agent-experimenter references/roles/propose.md
     (Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, Apache-2.0, see .optimizer/licenses/). -->
# Round R, phase propose

Goal: diagnose the failing train cases of the current best candidate and record up to
`loop.max_hypotheses_per_round` proposals. Then stop and wait for the human review.

All commands run from the repository root. `L` below means `python .optimizer/scripts/ledger.py`.

## Step select
`L step R select`. It prints the round's **mode**, decided by the ledger (`L mode R`):
- `normal`: the steps below.
- `consolidate`: the rules added since the last consolidation are too many, or two promoted candidates
  changed the same file. This round must include a `consolidate` proposal (see Step propose).
- `research`: local fixes stopped paying off (last round promoted nothing, or its promotion covered
  little of the remaining failures). Run Step research before proposing.
Then:
- `L best` gives the parent (current best candidate).
- Read `.optimizer/ledger/state.yaml`, `L status`, `.optimizer/architecture.md`.
- Read `.optimizer/hints.md` (the human's context, docs to read, domain hints and ideas) and every
  file listed under "Docs to read". `L hints` shows which ideas were already tried and how they went.
- Read the lessons: `.optimizer/lessons/lessons.md`, `.optimizer/lessons/harness-lessons.md`,
  and `<global_lessons_dir>/lessons.md` if `paths.global_lessons_dir` is set in the config.
- Lesson validity: for every active lesson whose `nodes` changed since its `agent_commit`
  (compare with `architecture.md` and `git diff --stat <agent_commit> <parent commit>`), change its
  status to `revalidate` in `lessons.md`. Do not delete lessons.

## Step evaluate_parent
`L step R evaluate_parent`
- If the parent has no results for every train case in `.optimizer/results/<parent>/train.jsonl`,
  run `python .optimizer/scripts/eval.py --candidates <parent> --split train`.
- Round 1: the baseline c000 already has train results. Skip the run.

## Step diagnose
`L step R diagnose`
For every train case the parent fails (its latest run), in this order, one subagent per call:
1. `trace-summarizer` (case id, parent id, R) -> `diagnoses/round_R/<case_id>.trace.md`.
2. `rationalizer` (case id) -> `diagnoses/references/<case_id>.md`, only if that file does not exist
   yet (references are cached across rounds).
3. Goal tree, once per run (when `trajectory.enabled` in config): if `.optimizer/goal_tree.json` does not
   exist, call the `goal-tree` subagent after the references of this round exist. It must end with
   `python .optimizer/scripts/goal_tree.py check` printing "goal tree ok".
4. `trajectory-scorer` (case id, candidates: the parent only, R, output
   `diagnoses/round_R/<case_id>.trajectory.json`): phase scores of the parent's failed run. Skip when
   trajectory is disabled.
5. `analyzer` (case id, parent id, R) -> `diagnoses/round_R/<case_id>.md`. It starts from the
   lowest-scoring phase.
Skip a step whose file already exists. Run independent cases in parallel when you can.
If a failing case was diagnosed in an earlier round and none of its `nodes_involved` changed since
(compare the parent with that round's parent), reuse that diagnosis: say so in summary.md instead of
re-running the trace-summarizer and analyzer.

Then write `.optimizer/diagnoses/round_R/summary.md`:
- **Where the runs break**, when trajectory scores exist: the average score of each goal-tree phase over
  the failed cases (`goal_tree.py` prints them when recording), and the weakest phase.
- **Failure clusters, by causal mechanism**: group cases only when ONE targeted change would fix
  every member. A shared domain or a shared symptom is not a shared cause. Differences in what is
  asked, units, filters or output format mean separate clusters unless the traces show they do not
  matter. A one-case cluster is fine. Order clusters by number of cases.
- Out of scope, listed for the human: data gaps, judge errors, mechanical errors, doubtful expected facts.
- User-feedback disagreements.

## Step research (research mode only)
`L step R research`. Call the `researcher` subagent with the round number. It writes
`.optimizer/research/round_R.md`: the problem family stated generically, the queries it sent, 3-5
patterns with sources, rejected patterns, a recommendation. Check that no query contains case text or
internal names. If the recommendation needs something the repository cannot provide, write it to
`summary.md` under "Requests for the human" and propose what is possible without it.

## Step propose
`L step R propose`
1. **Hypotheses from the clusters first.** For each in-scope cluster, write down the cause, the
   cases, the behavior that must change and a possible change, BEFORE reading history.
2. **Audit history.** For each hypothesis, look for earlier attempts: `L status`, `L hints`, the
   candidate files (`.optimizer/ledger/candidates/`, including discarded ones and their patches)
   and the lessons. For a matching attempt: did the failure persist, partly go away, or turn into
   another failure? Do not invent an explanation when the evidence is missing.
3. **Revise.** The same rule can work better as a tool, a graph step, context or a prompt: they
   differ in when they run and whether the agent uses their result. If an earlier tool was never
   called or its result was ignored, an enforced step is a genuinely new attempt.
4. **Choose the lever** with `.optimizer/levers/index.md`, then read that lever's card and pick one
   change type. A documented formula, parser, conversion or validation is code (`tools` or
   `topology`), never `context` or `prompts`. If no branch fits cleanly, do not propose it.
5. **Rank and fill the budget.** Order causes by number of affected cases, then by the easiest
   reliable fix. One proposal per cluster; merge clusters into one proposal only when one stable,
   case-independent contract owns them all (say so in the hypothesis). Fill the budget when the
   evidence supports it; write fewer when there are fewer in-scope causes.
6. Normal mode: at least one `minimal` proposal, the smallest change that fixes the largest cluster.
   A `broad` proposal must say why the minimal fix may not be enough (`--why-broad`).
   **Prefer one mechanism that covers a whole cluster over one rule per case.** Every new branch,
   keyword list or regex alternative raises the val gain the candidate needs (complexity cost), and the
   round promotes the best gain *net of complexity*, not the largest raw gain.
   Consolidate mode: at least one `--kind consolidate --consolidates <promoted ids>` proposal that
   replaces the rules those candidates added by one general mechanism, with the same behavior: targets
   = train cases those rules fix today. It is promoted with zero gain if it loses nothing and the
   rule count goes down.
   Research mode: at least one `--kind structural --research-pattern "P1 - <name>"` proposal that
   implements a pattern of the brief for the whole family (targets = the family's failing train cases).
   Structural candidates get a larger complexity allowance.
7. **Root cause without remedy**: `--root-cause` completes "The agent underperforms because ...",
   with no fix in it. If you cannot state the cause independently of the fix, drop the hypothesis.
8. **Hypothesis at graph level**: describe the change in terms of nodes, tools, context and handoffs
   of `architecture.md`. No file paths or line numbers: the builder finds the implementation.
9. **Reuse saved work.** If an earlier candidate implemented this hypothesis and was discarded only because
   its cases were stacked with another cluster (now fixed), propose it again with `--from-patch <cid>`:
   the builder starts from that saved patch.
10. **Cite lessons** that support or contradict it (`--lessons "L004 supports; L009 contradicts: <why
   it is different now>"`). Repeating an approach a lesson marks `did_not_work` needs that justification.
11. Never target data_gap, judge_error or mechanical cases.
12. **"Nothing left to propose" is almost never true while train failures remain.** Compare the levers
   of earlier attempts (`L status` shows lever/change type): if they were all prompt or context
   changes, the unexplored lever is executable code (a deterministic step, a calculator, a tool whose
   output the agent must use). If a tool was bypassed, the next attempt is an enforced step, not more
   instructions.
13. **Human ideas** (`## Ideas` in hints.md, open ones only): for each open idea, decide.
   - If it plausibly addresses at least one diagnosed in-scope failure, propose it with
     `--source human_hint --hint H<n>`, targets = those failing train cases, and the lever the idea
     implies. Implement it as the human described it; if you adapt it, say how in the hypothesis.
   - If not, explain why with evidence (which failures it would not touch, or what it would break).
   - If an idea was already tried (`L hints`) and failed, propose it again only with a real change.
   Write the answers to `.optimizer/diagnoses/round_R/hints_response.md`, one line per open idea:
   `H<n>: proposed as <cid>` or `H<n>: not proposed - <reason>`. The next step refuses to start if an
   open idea is missing from that file.

Record each proposal:
```
L propose --round R --kind minimal --category wrong_tool_arguments \
  --lever topology --change-type add_concrete_method \
  --root-cause "The agent underperforms because it passes local times to a UTC-only tool (D1), shifting every window" \
  --title "Normalize date expressions to UTC before the agent runs" \
  --hypothesis "A deterministic step before the agent node converts date expressions in the question to a UTC range in state; the agent reads it. Fixes the 4-case date cluster." \
  --benefit "+4 train targets, likely +2-3 val" --targets q12,q17,q31,q44 \
  --areas workflow --lessons "L003 supports"
```

## Step awaiting_approval
`L step R awaiting_approval`
This step fails if there is no proposal, no `minimal` proposal, or an open idea without an answer in
hints_response.md: fix that and retry. If, after diagnosis, there is genuinely nothing in scope to
propose, record `L step R no_hypotheses` instead. While the best candidate still fails in-scope train
cases, the ledger refuses it the first time and lists them: go back to Step propose and change the
mechanism (see rule 12 of Step propose). The second `no_hypotheses` is accepted. The next round is then a research
round if the run has research left, otherwise the run stops.

Then print a 5-line summary (clusters, proposals with their lever) and stop.
