# Setup: adapt the harness to the existing eval, dataset and agent

You are a coding agent setting up this harness in a repository that ALREADY has a working agent,
a working eval (scorers / judges, possibly MLflow) and an eval dataset with its own schema.
Your job is to wrap what exists, not to rebuild it. The human approves the result.

## Rules
1. Do not modify the existing eval code, the existing dataset or the agent. Read and import them only.
2. Edit only: `.optimizer/adapter.py`, `.optimizer/config.yaml`, `.optimizer/architecture.md`,
   `.optimizer/setup_report.md`, and new helper files you create directly under `.optimizer/`
   (add every helper you create to `protected_paths` in the config).
   Do not edit `.optimizer/scripts/`, `.optimizer/procedures/`, the agent files (`.github/` or `.claude/`) or the run scripts.
   If the contract below cannot be met without changing them, stop and explain why in the report.
3. Do not run `terminator baseline`, `terminator run`, `terminator final`, `terminator rehash` or the scripts
   behind them (`baseline.py`, `final_eval.py`, `ledger.py rehash`).
   Never open anything outside this repository (the private folder of the harness lives there).
4. When something is ambiguous (which dataset, which judge, how to map a field), ask the human.
   Write every assumption you make in the report.

## Step 1 - Discover (then pause for confirmation)
Find and write down in `.optimizer/setup_report.md` (section "Discovery", with file paths):
- the eval entry point and how it is run today;
- the dataset: where it lives (file, table, MLflow dataset), its schema, how many rows;
- how the eval runs the agent on one question (the predict function or command);
- the scorers / judges, their verdict scale (e.g. PASS / PARTIAL / FAIL), the guidelines rubric,
  and the non-blocking metrics (e.g. citation recall);
- where traces go (MLflow experiment, trace ids);
- where user feedback lives (positive feedback vs marked fail, categories, notes).
Show the human a short summary and the proposed field mapping (step 2), and wait for a "go".

## Step 2 - Map the dataset to harness cases
Fill this table in the report, one row per harness field:

| harness field | source field(s) in the existing dataset | transformation |
|---|---|---|
| id | ... | must be unique and stable across runs |
| question | ... | |
| expected_facts | ... | list of strings; if there is only a reference answer, use [reference_answer] |
| origin | ... | `regression` = positive user feedback, `capability` = user marked fail |
| feedback_category / feedback_note | ... | optional |
| raw | whole record | untouched, so run_case can pass it to the existing eval |

If no field says regression vs capability, ask the human. Do not guess.

## Step 3 - Implement `load_cases(cfg)` in `.optimizer/adapter.py`
- Export a frozen snapshot of the dataset into `.optimizer/data/cases.jsonl` (harness fields + raw),
  with a small helper `.optimizer/export_cases.py` the human can rerun, and make `load_cases` read
  that snapshot. A snapshot keeps the baseline reproducible even if the source dataset changes.
- Deterministic order, unique ids. Rows that cannot be mapped are excluded and listed in the report
  with the reason. Never drop rows silently.

## Step 4 - Implement `run_case(case, agent_root, timeout_s)`
- The agent must run from `agent_root` (a git worktree of a candidate), not from the main checkout.
  Run it in a subprocess with `cwd=agent_root` and the import path pointing into `agent_root`
  (for example `PYTHONPATH=<agent_root>/src`). A helper script for that subprocess lives in the
  MAIN repository's `.optimizer/` (call it by absolute path) and goes into `protected_paths`.
- Reuse the existing eval for one case: same predict function, same scorers, same judge models,
  prompts and thresholds. Do not write new judges.
- Split the imports on purpose: the AGENT comes from `agent_root` (the candidate), the SCORERS and
  judges come from the MAIN repository. A candidate must never be able to change how it is graded.
- Map the outputs: `verdict` (PASS / PARTIAL / FAIL), `passed` (PASS only), `guidelines_ok`
  (every guideline of the rubric passes), `answer`, `trace_id`, and `judge_notes` with the judge
  rationale plus the non-blocking metrics (for example `citation_recall=0.67`).
- **Traces go to the private store.** Point the agent's MLflow tracing at `os.environ["OPTIMIZER_TRACE_URI"]`
  (set by the harness before every run; the template passes it as `MLFLOW_TRACKING_URI`) and return the
  trace id. Never log the agent's traces to the repo's `.optimizer/mlflow.db` or to a workspace experiment
  the optimizer can read: a trace holds the question and the answer, so val, guard and test would leak.
  `trace_view.py` shows the optimizer only train and review traces from that store.
- Raise an exception on transient errors (timeouts, rate limits). The harness retries and records
  persistent errors as failures.
- Keep the `OPTIMIZER_DRY_RUN` block at the top of `run_case` unchanged.

## Step 5 - Parity check (the adapter must agree with the existing eval)
Pick about 6 cases (both origins, both PASS and FAIL in the latest existing eval run).
Run `run_case` on them with `agent_root` = repository root, and compare with the existing eval's
results for the same agent version. Put a table in the report: case id, existing verdict, adapter
verdict, existing guidelines, adapter guidelines, explanation of any difference.
A difference caused by the mapping is a bug: fix it. A difference caused by LLM non-determinism is
expected: rerun that case once and report both runs.

## Step 6 - Configure
In `.optimizer/config.yaml`:
- `target.editable_paths`: where the prompt, skills, AGENTS.md, tools, tool descriptions,
  configuration and workflow nodes live. `target.review_paths`: the code / workflow part of those.
- Add the existing eval code and dataset folders to `protected_paths`, and make sure they are NOT
  under `editable_paths`.
- `data_check.command`: a READ-ONLY command over the same data the agent uses (reuse the agent's
  own data access, read-only credentials). If none exists, propose a small helper and ask the human.
  A helper accepts one read-only query (`SELECT` or `WITH ... SELECT`), refuses anything else, prints a
  usage line on `--help`, and takes the query as its single argument.
- `eval.max_workers` and `eval.timeout_s`: match the limits the existing eval already uses.
- `paths.mlflow_tracking_uri`: keep the local SQLite store unless the human says otherwise.

## Step 7 - Architecture document
Follow `.optimizer/procedures/setup-architecture.md`. Doc/code mismatches go to the report, never into
architecture.md.

## Step 8 - Report and stop
Finish `.optimizer/setup_report.md` with: files created or changed, the mapping table, the parity
table, excluded rows, assumptions, open questions, and the human's next steps:
set the model ids in the agent files (`.github/agents/*.md` or `.claude/agents/*.md`) if `terminator doctor` asks,
review this report, commit, then run `terminator doctor`, `terminator pilot` and `terminator baseline` themselves.
Then stop.
