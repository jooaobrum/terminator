# terminator: agent optimizer harness (v1, GitHub Copilot CLI, Windows PowerShell or bash)

A harness that improves an existing agent by changing its harness (prompt, context, skills,
AGENTS.md, tools and tool descriptions, configuration, workflow nodes) while the model stays
fixed. Goal: more correctness PASS without worse guidelines. Inspired by NVIDIA's
NeMo Agent Experimenter, scaled down to run on GitHub Copilot CLI.

How it works, in one paragraph: a baseline run labels every case and freezes a private test set.
Then `terminator run` runs up to 5 rounds. Each round has two short Copilot sessions: **propose**
(diagnose the failing train cases against a reference trajectory and record up to 5 hypotheses) and
**build** (implement each approved hypothesis in its own git worktree, filter on its train targets,
evaluate survivors on val, check the best one on a guard sample, promote at most one). You approve
the hypotheses between the two sessions. Every decision is written to a ledger, and lessons are
extracted from the ledger so the next rounds and runs do not repeat dead ends.

Parts come from NVIDIA's open-source Agent Experimenter (Apache-2.0, see
`.optimizer/licenses/THIRD_PARTY_NOTICES.md`): the **lever cards** that decide which kind of change
fits a failure (prompt, tool, workflow step, context, limit), the rules for reference solutions,
diagnosis, proposals and builds, the **architecture document** format, a check that "code" changes
really add code, and the LangChain / LangGraph framework skill for the builder. Before recording a
candidate, the builder must run **review passes** on its target cases (up to 2 repairs).

## Quick start

GitHub Copilot CLI, signed in (run `copilot` once). Works in **Windows PowerShell** (5.1 or 7) with no bash,
and in bash on Linux / macOS. One command does everything: `terminator`. Without arguments it shows a home
screen with the checks (Python packages, git, Copilot CLI, agents and their models, private folder, adapter,
cases, architecture, hints, baseline) and the next command to run. On the first run it offers to install the
Python packages it needs (pyyaml, mlflow, rich, questionary); on Windows it first runs your `setPip` / `setUv`
if you have them, and uses the uv project environment when the repo has a `pyproject.toml`.

```powershell
.\terminator.cmd install            # once (Windows): adds `terminator` to your PowerShell profile
terminator                          # home screen: what is missing and what to run next
terminator doctor                   # every check, with the fix for each problem
terminator setup                    # Copilot wires your eval, dataset and judges into the adapter
terminator architecture             # Copilot writes .optimizer/architecture.md
terminator smoke                    # checks your Copilot CLI (about 6 short sessions)
terminator pilot                    # 2-3 cases, one round, throwaway clone   (--ids, --force, --auto)
terminator baseline                 # labels, splits, frozen test set (commit first)
terminator run                      # the loop (--auto to auto-approve)
terminator watch                    # live view, in a second terminal
terminator status | logs | final    # decisions, newest session log, final test check
```
Set the models first: replace `STRONG_MODEL_ID` / `CHEAP_MODEL_ID` in `.github/agents/*.md` (ids: `/model` in `copilot`).

---

## 1. Requirements

| Requirement | Why | Check |
|---|---|---|
| GitHub Copilot CLI with `-p`, `--agent`, `model:` in agent profiles and `agentStop` hooks. Checked against 1.0.125; on that version the loop also uses `--trust-folder`, `--no-ask-user`, `--deny-tool` and `--usage-output-file` (it skips any option your version does not list in `copilot --help`) | runs each phase as a fresh session, one model per role | `terminator smoke` |
| Windows PowerShell 5.1 / PowerShell 7, or bash on Linux / macOS | the `terminator` launchers (everything else is Python) | `terminator doctor` |
| Git 2.20+ | one worktree per candidate | `git --version` |
| Python 3.10+ | scripts | `python --version` |
| `mlflow` (full package, not `mlflow-skinny`: the SQLite store needs it), `pyyaml`, `rich` (live view) | local MLflow store, ledger files, live view | `python -c "import mlflow, yaml, rich"` |
| A way to run your agent on one question from the command line, from any checkout | each candidate runs from its own worktree | see step 4 |
| Your existing judges (correctness from `expected_facts`, guidelines rubric) callable from Python | the adapter scores each run | see step 4 |
| Read-only credentials for the data check | diagnosis verifies the data exists, and must never write | see step 3 |
| About 100 cases with `expected_facts` | baseline, splits, promotion | see step 5 |

Cost order of magnitude (about 100 cases, 5 rounds, 5 hypotheses): about 200 agent runs for the
baseline, about 65 per round, about 60 for the final check. Around 600 agent runs in total, plus
the Copilot sessions (2 per round, more if relaunched).

---

## 2. What is in the folder

```
terminator.ps1, terminator.cmd      the command on Windows (the .cmd also works when PowerShell blocks scripts)
terminator                          the command on Linux / macOS (bash)
.github/agents/optimizer.md         orchestrator, strong model
.github/agents/rationalizer.md      reference solution per case (cached across rounds), strong model
.github/agents/analyzer.md          diagnosis of one failed run against the reference, strong model
.github/agents/builder.md           implements one candidate, review passes, build record, strong model
.github/agents/researcher.md        research rounds only: how others solve the failure family (web), strong model
.github/agents/trace-summarizer.md  summarizes failed runs, cheap model
.github/hooks/optimizer.json        agentStop hook -> .optimizer/ledger/stops.log (only for loop sessions)
.optimizer/scripts/cli.py           what `terminator` runs: home screen, doctor, setup, pilot, baseline, run, watch, final
.optimizer/scripts/agent_loop.py    the loop: one copilot -p session per phase, resumable
.optimizer/config.yaml              all settings
.optimizer/adapter.py               YOU implement run_case(): run your agent + judge it
.optimizer/hints.md                 YOUR context, docs to read, domain hints and ideas
.optimizer/architecture.md          the agent as a graph + types + prompts (written at setup)
.optimizer/levers/                  which kind of change fits which failure (index + one card per lever)
.optimizer/framework-skills/        LangChain / LangGraph / Deep Agents guidance for the builder
.optimizer/licenses/                Apache-2.0 license, NOTICE and list of adapted files
.optimizer/data/                    cases.jsonl (you), train.jsonl (generated)
.optimizer/procedures/              round-propose, round-build, setup-adapt-existing-eval, setup-architecture,
                                    architecture-format, synthetic cases
.optimizer/scripts/baseline.py      one-time: 2 runs per case, labels, splits, freeze (you run it)
.optimizer/scripts/eval.py          evaluate candidates on train / val / guard; --review for the builder
.optimizer/scripts/compare.py       case-by-case comparison with the parent, eligibility
.optimizer/scripts/ledger.py        the only writer of the ledger; enforces the rules
.optimizer/scripts/final_eval.py    final test + full guard (you run it, needs a terminal)
.optimizer/scripts/pilot.py         pilot setup and checks
.optimizer/scripts/trace_view.py    numbered steps of an MLflow trace (diagnoses cite step numbers)
.optimizer/scripts/codecheck.py     rejects tool / workflow changes that only add prompt text; leak and rule counts
.optimizer/scripts/watch.py         live view
.optimizer/scripts/goal_tree.py     goal tree checks, phase scores, candidate vs parent per phase
.optimizer/ledger/                  state.yaml, candidates/, builds/ (build records), patches/, stops.log, sessions/
.optimizer/diagnoses/               references/ (cached), round_<R>/ (traces, diagnoses, summary, answers to your ideas)
.optimizer/research/                research briefs (round_<R>.md): patterns, sources, queries sent
.optimizer/lessons/                 lessons.md (agent), harness-lessons.md (process)
```

Generated outside the repo, in `paths.private_dir` (default `../optimizer-private`): test, val and
guard cases with their hashes, baseline labels, full val/guard/test results, the agent's traces
(`traces.db`), and the hash of the protected files. The optimizer never sees this folder.

---

## 3. Install and configure

1. Copy the **contents** of this folder into the root of your agent's repository (merge with an
   existing `.github/` folder). The harness folders are hidden (their names start with a dot):
   copy from a terminal, see `INSTALL.txt`.
2. Install the Python packages: `terminator` offers to install them on its first run (or: `python -m pip install pyyaml mlflow rich questionary`).
3. Edit `.optimizer/config.yaml`:
   - `target.editable_paths`: what the optimizer may change (code, AGENTS.md, skills, config).
   - `target.review_paths`: changes there are flagged for your review before merge.
   - `paths.private_dir`: keep it outside the repo.
   - `paths.global_lessons_dir`: optional team lessons folder (read-only for the agent).
   - `data_check.command`: a **read-only** command that queries your data, for example your
     agent's own warehouse function exposed as a CLI. Use read-only credentials.
   - `eval.max_workers`: lower it if your model endpoint times out under load.
4. Set the models in `.github/agents/*.md`: replace `STRONG_MODEL_ID` (optimizer, rationalizer,
   analyzer, builder, researcher) and `CHEAP_MODEL_ID` (trace-summarizer). List the ids with `/model`
   in interactive `copilot`. `terminator run` refuses to start while a placeholder is left. Then run
   `terminator smoke`: it checks the options, the models, the hook, the deny rules, the read boundary and
   the Python Copilot's shell uses, on your machine.

## 4. Implement the adapter

**If you already have an eval, a dataset and judges (recommended path)**, let your coding agent wire
them in. Open `copilot` (or run `terminator setup`, which opens it with the right request) at the repo root and paste:

> Follow .optimizer/procedures/setup-adapt-existing-eval.md for this repository. Our eval is in
> <path or "find it">, the dataset is <path/table or "find it">. Stop after step 1 and show me the
> discovery and the field mapping before writing code.

It keeps your eval, dataset schema and judges as they are, writes `load_cases()` and `run_case()`
in the adapter, points your agent's traces to the private store, checks parity with your existing eval
results on about 6 cases, and writes `.optimizer/setup_report.md`. Review that report before going on.
Steps 5 and 6 below are then already done; continue at step 7.

**Otherwise, by hand:**

Open `.optimizer/adapter.py`, keep the default `load_cases()` (it reads `.optimizer/data/cases.jsonl`) and fill the two TODOs in `run_case()`:
- the command that runs your agent on one question **from `agent_root`** and prints JSON
  `{"answer": ..., "trace_id": ...}`; its MLflow traces must go to `OPTIMIZER_TRACE_URI` (the template
  already does it), never to the repo;
- your correctness judge (PASS / PARTIAL / FAIL from `expected_facts`) and your guidelines rubric.

Test it on one case before going further:
```bash
python -c "import sys, json, pathlib; sys.path.insert(0, '.optimizer'); import adapter; \
case = json.loads(open('.optimizer/data/cases.jsonl').readline()); \
print(adapter.run_case(case, pathlib.Path('.'), 300))"
```

## 5. Prepare the cases

Write `.optimizer/data/cases.jsonl`, one JSON object per line (see `cases.example.jsonl`):

| field | required | meaning |
|---|---|---|
| `id` | yes | unique id |
| `question` | yes | what the user asked |
| `expected_facts` | yes | list of facts a correct answer must contain |
| `origin` | yes | `regression` (positive user feedback) or `capability` (user marked fail) |
| `feedback_category`, `feedback_note` | no | the user's feedback; used as a hint, never as truth |

## 6. Give context, hints and ideas

Edit `.optimizer/hints.md`. It is yours: the optimizer reads it every round and never edits it.
- **Context**: what the agent is for, users, what a good answer is, known quirks, what was tried.
- **Docs to read**: paths in the repo the proposer and the rationalizer must read.
- **Domain hints** (`- D1: ...`): facts that help diagnosis; diagnoses cite them when they explain a failure.
- **Ideas** (`- H1: ...`): things you want tested. Every round the optimizer must answer each open
  idea in `.optimizer/diagnoses/round_<R>/hints_response.md` (proposed as a candidate, or why not);
  the round cannot reach your review otherwise. A proposed idea goes through the same train / val /
  guard filters as any other. Close an idea with `- H2 [closed]: ...`.

During review you can add new ideas (they go to hints.md for the next rounds), and the note you
type when approving is an instruction the builder must follow and report on.
`python .optimizer/scripts/ledger.py hints` shows each idea and what happened to it.

## 6b. Write the architecture document

Open `copilot` (or run `terminator setup`, which opens it with the right request) and ask: "Follow .optimizer/procedures/setup-architecture.md. The docs are in
<your docs folder>." (Skip this if you used the setup procedure of step 4: it already did it.) Review
`.optimizer/architecture.md`: every tool, node, middleware and subagent, solid arrows only where code
always calls the next step, dashed arrows where the model decides, and the full prompts and tool
descriptions. The proposer reasons on it, so mistakes here become bad proposals.

## 7. Dry run the plumbing (no tokens spent on your agent)

Do this once, in a throwaway clone, to check the scripts, git worktrees and MLflow on your machine:
```bash
git clone <your repo> ../opt-dry && cd ../opt-dry
# in .optimizer/config.yaml set paths.private_dir: "../opt-dry-private"
git add -A && git commit -m "harness"
OPTIMIZER_DRY_RUN=1 python .optimizer/scripts/baseline.py        # PowerShell: $env:OPTIMIZER_DRY_RUN=1 first
python .optimizer/scripts/ledger.py status
```
`OPTIMIZER_DRY_RUN=1` makes the adapter return random verdicts. Delete the clone and its private
folder afterwards.

## 8. Pilot with 2-3 cases (real agent, real eval, real Copilot)

Before spending the full baseline, run the whole chain once on a few cases:
```
terminator pilot --ids <fail1>,<fail2>,<pass1>     # best: 2 cases that fail today + 1 that passes
terminator pilot                                   # or let it pick 2 capability + 1 regression
```
It clones your repo next to it (`<repo>-optimizer-pilot`, with your current, even uncommitted,
adapter, config and agents), runs the baseline on those cases, runs one Copilot round (you review
the proposals), then writes `.optimizer/pilot_report.md` in the clone with PASS / WARN / FAIL for:
adapter and judges, verdict format, trace ids, traces kept private, MLflow, sessions and ledger steps,
models, subagents, diagnoses, proposals, builder commits, train / val / guard evaluations, decision,
lessons, the stop hook and protected files. Your repository is not touched.

If no pilot case fails in both baseline runs, the agent round is skipped: rerun with failing ids
and `--force`. Fix every FAIL before the real run; a WARN is information (for example no trace ids
means diagnosis relies on answers only). Delete the two pilot folders when done.

## 9. Commit, then run the baseline

The baseline is the current commit, so commit the harness, the adapter and the architecture document first.
```bash
git add -A && git commit -m "Add optimizer harness"
python .optimizer/scripts/baseline.py
```
It runs every case twice, labels them (`stable-pass`, `stable-fail`, `flaky`), freezes about 30
test cases, splits the rest by role (stable-pass -> guard, stable-fail -> train/val, flaky ->
tracked only), and sets the promotion threshold. Read its warnings:
- **fewer than ~20 failing cases in train**: add reviewed synthetic cases
  (`.optimizer/procedures/generate-synthetic-cases.md`, follow it to the end);
- **small val**: only large gains will be detectable. Collecting more failing cases is the main lever.

## 10. Run the loop

```
terminator run
```
For each round:
1. a Copilot session diagnoses and proposes, then stops;
2. **you choose in the terminal**: tick the proposals to approve (arrow keys, Space, Enter), pick a reason for each one you reject, add notes or ideas if you want;
3. a second Copilot session builds, filters, evaluates and promotes at most one candidate.

If a session ends before its phase is finished, the script relaunches it (up to
`loop.max_session_relaunches`), and the agent resumes from the last step in the ledger.
You can stop with Ctrl+C at any time and rerun the script: it resumes from the ledger.

The loop stops at `loop.max_rounds`, after 2 rounds in a row without promotion, or when a round
finds nothing in scope to propose (see section 13). `terminator run --auto` auto-approves proposals; use it only
after a supervised run.

**Live view.** In a second terminal: `terminator watch` (`--logo` / `-Logo` picks skull, visor, heavy or flex).
It shows the round and phase, the step in progress, the latest agent and script, the best candidate so far,
the candidates of the round (train hits, val gain against the gain required, rule units, score, status),
and the tail of the current session. Read-only; refreshes every 2 seconds.

What to look at while it runs:
```bash
python .optimizer/scripts/ledger.py status          # candidates and decisions
cat .optimizer/ledger/stops.log                     # where each session stopped (stop hook)
ls .optimizer/ledger/sessions/                      # readable log of each session; *.usage.json = credits per session (Copilot CLI versions with --usage-output-file)
ls .optimizer/diagnoses/round_1/                    # diagnoses and per-round summary
mlflow ui --backend-store-uri sqlite:///.optimizer/mlflow.db        # eval runs and pass rates
mlflow ui --backend-store-uri sqlite:///<private_dir>/traces.db     # agent traces (you only)
```
The agent's traces go to the private dir: a trace holds the question and the answer, so the
optimizer sees only train and review traces, through `trace_view.py`.
`stops.log` plus the relaunch counters in `state.yaml` answer the question "does this model stop
early?": compare runs with different orchestrator models.

## 11. Final check and merge

```bash
python .optimizer/scripts/final_eval.py --candidate <best>     # best is printed at the end
```
It runs the best candidate once on the full guard set and the frozen test set and compares with the
baseline. If `generalizes` is false, do not merge. If true:
```bash
git diff <baseline_commit> opt/<best>          # baseline_commit is in .optimizer/ledger/state.yaml
git merge opt/<best>
```
Candidates with `touches_review_paths: true` changed code or workflow: review those diffs with care.
Then commit `.optimizer/ledger/` and `.optimizer/lessons/` on your main branch.

## 12. Lessons between runs

- `.optimizer/lessons/lessons.md`: written by the optimizer, with evidence, read before every proposal.
- `.optimizer/lessons/harness-lessons.md`: lessons about the process. Use it to improve the
  procedures and agent profiles before the next run.
- Global lessons: copy the entries with `scope: general` that you trust into the team folder set in
  `paths.global_lessons_dir`. Promotion to global is always manual.

## 13. Rules, consolidation and research

The optimizer may change code, but rules cost:
- **Leak check**: `ledger.py built` rejects a candidate whose added text copies a train question or
  expected fact (anything with a digit or 3+ words). That is memorizing, not a rule.
- **Complexity cost**: `built` counts the rules a candidate adds (branches, keyword-list entries, regex
  alternatives) and `compare.py` raises the val gain it needs by 1 case every `complexity.branches_per_case`
  rules. The round promotes the best *score* (gain minus complexity), and records **coverage** (share of
  the remaining train failures fixed) and **transfer** (val gain / train gain; low = fitted to train).
- **Consolidation round**: when promoted rules pile up (`consolidation.rule_debt_budget`) or two promoted
  candidates changed the same file, the next round must propose a `consolidate` candidate that replaces
  those rules by one mechanism. It is promoted with zero gain if it loses nothing and removes rules.
  It runs even when the "rounds without promotion" stop rule would end the loop, and it never
  triggers a research round by itself.
- **Research round**: when the last round promoted nothing, or its promotion covered less than
  `research.min_coverage` of the remaining failures, the next round starts with the `researcher`: it
  searches the web (vendor docs, papers, repositories, forums) for how others solve that family of
  failures and writes `.optimizer/research/round_<R>.md` (patterns, sources, every query sent). That round
  must propose a `structural` candidate implementing one pattern, with a larger complexity allowance.
  Queries never contain case text or internal names; check the "Queries" section of each brief.
  Only research rounds get web access (`--allow-all-urls`), at most `research.max_per_run` per run.
- **Empty round**: a round may end with no proposal only after a second try while the best candidate
  still fails in-scope train cases (NVIDIA's "unresolved" rule: change the mechanism instead of
  stopping). An empty round then leads to a research round if the run has one left, otherwise the
  loop stops.

- **Goal tree and phase scores** (`trajectory.enabled`): in round 1 the `goal-tree` agent writes
  `.optimizer/goal_tree.json`, the 2-3 ordered phases of a correct run (for example: get the right data,
  compute, answer in the required form), from the reference solutions, never from the agent's code.
  The `trajectory-scorer` agent then scores each failed train run phase by phase (0 to 1, citing trace
  steps): the parent's runs during diagnosis (the analyzer starts from the weakest phase), and every
  candidate that passes the train filter against its parent on the same cases (`goal_tree.py summary`).
  The live view shows the change per candidate (`phases` column), the best vs the baseline per phase, and
  "phases still improving" when answers are flat. Phase scores explain and guide; they never promote.

The val gain needed to promote is fixed: `promotion.min_net_gain` (default +3), raised by the noise
estimate and the complexity cost. It does not drop when the baseline has no flaky cases.

`python .optimizer/scripts/ledger.py mode <round>` tells which mode a round runs in, and why.

## 14. Changing protected files

The optimizer cannot change `.optimizer/scripts/`, `adapter.py`, `config.yaml`, `data/`, `levers/`,
`procedures/`, `framework-skills/`, `.github/agents/`, `.github/hooks/` and the `terminator` launchers: `ledger.py built` rejects candidates that
touch them, `terminator run` stops if their hashes change, and the agent sessions run with deny rules on them.
When **you** change one of them:
```bash
python .optimizer/scripts/ledger.py rehash
```

---

## Known limits of v1

- **The evaluation boundary is not airtight.** It relies on the private folder being outside the
  repo, the CLI's file tools refusing paths outside the working directory (smoke test), deny rules on
  protected files and the private folder (they cover the CLI's file tools, not shell commands),
  `final_eval.py` and `rehash` requiring a terminal, and hash checks. An agent with shell access could
  still write a script that reads the private folder. Run it on a machine where that folder holds
  nothing else, and read the session logs.
- **Small val.** With few failing cases, only large gains pass the threshold. That is honest, not a bug.
- **A new run after a merge** needs a new baseline: archive `.optimizer/ledger/`, point
  `paths.private_dir` to a new folder, then run `baseline.py` again. The test set is re-drawn.
- **Phase scores are judged by a model** from train traces only (val and test stay held out), so read them as a
  diagnosis aid, not a metric to report.
