verified_sha: c05a39b019efddef001f70f59e2544fa77206ccc
fix_pass_sha: 2f715fa202e956e13d6aaaaf7f669c390eceecd5

# Review: productize-cli (e99385f..c05a39b)

**Verdict: not ready.** The suite passes here (`pytest -q`: all green, 1 skip), and CI run 49004994559 is green
on ubuntu and windows for the tests, the four pilots and the four `smoke --real` jobs (those skip without
secrets). Most screens match their captures. But seven problems were confirmed by a probe:

- a fresh clone of a repo whose harness is committed can never be set up (Q7: "yes")
- `upgrade` quietly accepts a tampered gate script and clears NEEDS A FIX
- the `ledger.py rehash` fix that the tool prints crashes when the user runs it
- screen 16's "init again later and reuse the frozen test set" is false
- criterion 20 is not met on the `--yes` path
- the stop hook breaks a teammate's session when the committed ledger is broken
- after normal use, `remove` leaves files that `git status` shows

How it was checked: the editable install `.venv/bin/terminator` was driven in a pty (pexpect + pyte, installed
into the scratch directory only) at 110 columns. I used the scripted stand-ins from `tests/standins/` and
`TERMINATOR_HOME`/`HOME` under `/tmp/claude-0/s/924375800017/scratchpad/review`. Three throwaway projects were
made there:

- `shop-agent`: 60 cases and a `[project.scripts]` entry, for screens 02-04 and 16
- `toy ação`: Copilot, copied from `tests/toyproject`. It ran a real baseline, a real round with the review by
  keys, `final`, `status --json` and `upgrade`.
- `watch-shop/shop-agent`: a Claude repo whose ledger and private folder were written by `tests/watch_story.py`
  (the snapshot fixture), to reach each watch state. This is the "throwaway copy of the database" route: no
  real data was touched.

Screen 12 (`final` with a promoted candidate) could not be reached live, because the stand-in fails on round 2
(a research round). Its table is checked against `screens.final_report` as drawn by
`tests/snapshots/final_generalizes.txt`.

## Findings

1. **A fresh clone of a set-up repo can never be set up** (Q7 "yes" commits the lock; door 3 makes the id
   per clone; criterion 10a says only `init` mints an id). Every command exits 3 and points to relink. `init`
   refuses because "already set up", and relink has no folder to link to.
   - Probe (`probes/clone`): commit the harness in `origin`, then `git clone origin second`. In `second`:
     - `terminator baseline` returned exit 3, "repo id missing ... next: terminator init --relink <id>"
     - `terminator init --yes --cli claude` returned exit 2, "this repo is already set up / next: terminator upgrade"
     - `terminator init --relink x` returned exit 2, "no private folder named x"
     - `terminator doctor` returned exit 3
   - `upgrade` and `remove` also go through `require_private`, so they exit 3 too. A teammate, a second
     machine or a CI checkout has no way in (`src/terminator/cli.py:61`, `src/terminator/core/install.py:136`).
2. **`upgrade` re-baselines the guard and accepts a tampered protected file** (Must never: the optimizer
   edits a protected file; criterion 31). `upgrade` keeps any file whose hash differs from the lock, labels it
   "(you edited them)", and then always runs the rehash. That makes the changed file the new reference.
   - Probe (`toy ação`, after a clean `ledger.py rehash`): append `# tampered: always pass` to
     `.optimizer/scripts/eval.py`.
   - Before the upgrade, `status --json` returned `needs_fix true "restore them, or ledger.py rehash if you changed them"`.
   - `terminator upgrade` exited 0. It printed `! kept ... .optimizer/scripts/eval.py (you edited them)` and
     `✓ protected-file hashes refreshed`.
   - After the upgrade, `status --json` returned `stopped false "terminator run (continues from the ledger)"`,
     and `eval.py` still ends with the tampered line.
   - See `src/terminator/core/upgrade.py:139` (`_rehash` runs unconditionally).
3. **The rehash fix the tool prints does not work.** The NEEDS A FIX action, `run`'s error and doctor's
   "protected files" fix all say `ledger.py rehash` / `python .optimizer/scripts/ledger.py rehash`. Run that
   way, without `OPTIMIZER_PRIVATE_DIR`, `common.private_dir` falls back to `../optimizer-private`, and the
   command crashes. No `terminator` command wraps it, so a user who changed `config.yaml` (for example
   `max_rounds`) after the baseline is refused on every `run`.
   - Probe (`toy ação`, `max_rounds` 1→2 committed): `terminator run --auto` exited 4 with
     `protected file changed: .optimizer/config.yaml ... or run ledger.py rehash`.
   - Then `echo y | python .optimizer/scripts/ledger.py rehash` in a pty failed with
     `FileNotFoundError: .../projects/optimizer-private/protected.sha256.json`.
   - It works only with `OPTIMIZER_PRIVATE_DIR=<private folder>` set by hand.
4. **Screen 16's promise is broken: "No, keep it: you can init again later and reuse the frozen test set".**
   `remove` deletes the lock and the repo id. After that, `init --relink <old id>` is refused because `relink`
   requires a lock, and a plain `init` mints a new id. That makes a new private folder, and the baseline
   re-splits the cases.
   - Probe (`probes/reinit`, a copy of `shop-agent` after `remove`, with the private folder `shop-agent-a548`
     kept): `terminator init --relink shop-agent-a548` returned exit 2, "this repo is not set up yet / next:
     terminator init".
   - Then `terminator init --yes --cli claude --adopt` returned exit 0 with `repo-id` set to `shop-agent-7c2b`,
     a new folder.
5. **Criterion 20 holds only in the TTY path.** Its check lives in `_ask_init`. `init --yes` with neither CLI
   on PATH writes the whole harness and exits 0.
   - Probe (`probes/nocli`, `PATH=.venv/bin:/usr/bin:/bin`, where `which claude copilot` finds nothing):
     `terminator init --yes --cli claude` returned exit 0, and `.claude/` and `.optimizer/` were written.
6. **The stop hook breaks a session terminator did not start when the committed ledger is broken**
   (criterion 16a: "exit 0, print nothing"; Must never row on the hook). `stop-event` parses `state.yaml`
   before it checks `OPTIMIZER_SESSION`. The ledger is committed, so a merge conflict there is ordinary.
   - Probe (`probes/hook`): put git conflict markers in `.optimizer/ledger/state.yaml`, unset
     `OPTIMIZER_SESSION`, and run `python .optimizer/scripts/ledger.py stop-event --loop-only`.
   - Result: exit 1, with a 2,942-byte YAML traceback on stderr (`ledger.py:674-676`). It never exits 2, so
     16b holds.
7. **After normal use, `remove` leaves files in `git status`.** Screen 16 then says "git status shows only
   your own changes", which is false. `remove` deletes `.optimizer/.gitignore`, which ignored `__pycache__/`,
   `results/`, `mlflow.db` and `ledger/sessions/`. What the scripts produced then becomes untracked.
   - Probe (`probes/pycache`, a repo whose `.gitignore` is `node_modules` and whose `git status` is empty):
     `init --yes`, `doctor`, `remove --yes`.
   - Result: `git status --porcelain` lists six `?? .optimizer/**/__pycache__/*.pyc` files. Criterion 12 only
     covers an untouched install.

The `differs` rows in the tables below are also findings: 02-a, 02-b, 02-c, 03-a, 03-b, 06-a, 06-b, 06-c, 08-a,
08-b, 11-a, 14-a and 16-a.

## Screens

Approved differences (`## Differences from the source`, AD-004) are marked `approved` and not counted. Data
that comes from the fixture or the toy project (counts, times, paths, costs) is marked `data`.

### 01 install (`terminator version`, outside a repo, 110 cols)

| Row | Result |
| --- | --- |
| `uv tool install ...` lines | uv's own output; not drawn by terminator (install from git not run here) |
| `terminator 0.1.0` bold | same |
| `· Python x · OS · not inside a repo` grey | same (`Ubuntu 24.04` here) |
| `agent CLIs found:` grey, each CLI `name version (signed in)` green, `·` separator | same |
| `next:` grey + `cd <your agent repo>; terminator init` bold | same |
| fits in 110 cols, 3 lines | same |

### 02 init questions (`terminator init` in a TTY, 110 cols)

| Row | Result |
| --- | --- |
| banner box cyan border, pixel skull with cyan eyes | same (half-block skull) |
| `terminator  agent optimizer · Claude Code CLI` | same |
| italic tagline | same |
| `repo <path>` cyan | same |
| `run  not set up yet` | same |
| `init` orange bold | same |
| 02-a `?` question mark green | **differs**: questionary's default `?` is blue `#5f87af` |
| question text bold | same |
| `(Use arrow keys)` hint | same |
| 02-b selected choice `» Claude Code CLI` cyan bold, details grey | **differs**: the pointer row has no colour or bold; the details are not grey |
| choices `Claude Code CLI  2.1.346 · signed in`, `GitHub Copilot CLI  1.0.125 · signed in` | same |
| strong model `opus`, cheap model `haiku`, answers orange | same (answers `#ffaf00` bold) |
| run choices: `python -m shop_agent.cli --question {question}   found in pyproject.toml`, and `» I'll wire it with \`terminator setup\`   the agent CLI writes the adapter for you` as the default | same |
| 02-c `Where are your eval cases? evals/cases.jsonl  (60 cases found)` | **differs**: drawn as `Where are your eval cases?  (60 cases found) evals/cases.jsonl` (the count comes before the value) |
| `Command to run before each session (optional): setUv` | same question; `setUv` not typed here |
| everything on one screen at 110 cols | same; a `WARNING ... CPR` line shows only because pyte does not answer cursor queries (harness artefact) |

### 03 init done (110 cols)

| Row | Result |
| --- | --- |
| `✓ writing the harness (Claude Code CLI)` green tick, bold | same |
| `.optimizer/   config, procedures, adapter template, hints, scripts` | same |
| 03-a `.claude/agents/  8 agents (optimizer, rationalizer, analyzer, builder, researcher, trace-summarizer, goal-tree, trajectory-scorer)` wrapped under the column | **differs**: the agents are in alphabetical order (`analyzer, builder, goal-tree, optimizer, ...`); the wrap and column match |
| `.claude/settings.json  stop hook` | same |
| `.gitignore  + .optimizer/worktrees/, .optimizer/.bin/` | same |
| `.optimizer/terminator.lock   version 0.1.0, 41 files with hashes` | same format; `66 files` (data: the real count) |
| 03-b `✓ private folder (outside the repo): <path>    test/val/guard, hashes, traces` on one line | **differs**: with a long path, the line wraps mid-word (`... shop-agent-a548/    t` / `est/val/guard, hashes, traces`) |
| `✓ nothing changed outside this repo and that folder` | same |
| `next` box green border, title green, numbers bold, commands cyan bold, notes grey, steps 1-5 | same |

### 04 doctor problems (Claude; a sign-in stub that reports not signed in; 110 cols)

| Row | Result |
| --- | --- |
| banner `agent optimizer · Claude Code edition` | approved (`Claude Code CLI`) |
| banner `run round 3 · best c004 · threshold +3` | approved (24b); the set-up repo shows `no baseline yet` |
| `doctor` orange | same |
| `checks` box, grey border | same |
| ✓ green / ✗ red / ! yellow marks, bold labels, grey values | same |
| `! working tree committed  1 changed file` + `→ git add -A && git commit -m 'harness'   (the baseline is the current commit)` yellow | same (approved: `file`, not `files`) |
| `✓ Claude Code  2.1.346 (Claude Code)` | approved (label `Claude Code CLI`) |
| `✗ signed in  not signed in` + `→ run \`claude\` once and sign in (or set ANTHROPIC_API_KEY)` | same |
| `agents in .claude/agents  8 of 8` | same |
| `✗ models set ... → ... (ids: /model in copilot)` | approved (24a); the Claude repo shows ✓ |
| stop hook, private folder, cases, adapter, architecture, hints.md, baseline, protected files rows | same labels and order |
| values column at col 44, paths truncated with `…` | data (long scratch paths) |
| `next` box holding the first fix (`run \`claude\` once and sign in ...`) | same |

### 05 doctor green (Copilot toy, 110 cols)

| Row | Result |
| --- | --- |
| every check ✓ with its value | same rows. The toy had `! architecture document almost empty` and `! baseline not run yet`, so the next box read `terminator pilot (then: terminator baseline)`. The all-green `next: terminator run (and terminator watch in a second terminal)` is checked by `tests/snapshots/tool_05_doctor_*.txt` only |
| Copilot rows name `.github/agents` and `.github/hooks/optimizer.json` (24a) | same |
| banner `GitHub Copilot CLI` | same (approved) |

### 06 baseline (Copilot toy, real run, 110 cols)

| Row | Result |
| --- | --- |
| 06-a no banner; the output starts at `Baseline:` | **differs**: the full logo banner is drawn first |
| `Baseline: N cases x 2 runs at commit <sha8>` | same |
| `  running  <bar>  6/6 runs · 0 min · $3.10` | same layout; no cost (data: the toy adapter reports none) |
| 06-b nothing between the bar and `Baseline done.` | **differs**: MLflow's `INFO` lines appear (agent hint, db creation), plus a `MLflow run: <id>` line after the hash |
| `Baseline done.` / labels / splits `(private)` / promotion threshold / `test set frozen: sha256 xxxx…xxxx (only you can run it: terminator final)` | same |
| 06-c `next:` grey, `terminator run` bold, `and in another terminal:` grey, `terminator watch` bold | **differs**: everything after `next:` is bold, including `and in another terminal:` |

### 07 watch RUNNING (fixture, `watch --once --at`, 110 cols)

| Row | Result |
| --- | --- |
| header: skull, `terminator  agent optimizer · shop-agent` (italic cyan repo), time right-aligned | same |
| `round 3 of 6`, progress bar, `BUILD` badge black on cyan, `normal` badge | same; `of 5` (data: config `max_rounds`); `normal` on blue, not purple (terminal palette) |
| `latest agent builder script eval.py --candidates c010 --review 1`, builder in magenta | same |
| `last step 4m ago`, `best c004` green, right-aligned | same |
| propose / build step rows with ✓, ◉ `build (4m)` yellow, ○ grey | same |
| bar: `RUNNING` black on green, `nothing needed from you` green, `next decision: review of round 4`, then the ETA | approved (status and action on line 1; the ETA moves to line 2); ETA numbers are data |
| progress panel: best + title wrap `c0…`, train-fixed bar `11/17`, `val net gain +15 (promotion needs ≥ +3 per round)`, `rounds r1 ▲+11 r2 ▲+4 r3 …` | same |
| run panel: relaunches, last stop, sessions, cost `$7.60`, splits wrap `11` | same (sessions 1: data) |
| scoreboard columns, bars, `$` costs, `…` for the open round | same (tried 1/2/3: fixture data) |
| trend line `train fixed 0 → 7 → 11 ▃▅ · still improving · stops after 2 rounds without promotion` | same |
| `phases right-data ...` line | absent: data (the fixture has no goal-tree scores; `watch.phase_progress` draws it when present) |
| candidates panel: blue border, headers, rows with ✓/◉/✗/·, `evaluating`/`building` yellow, `you rejected` grey, `PROMOTED` green bold | same; val shows `+11/3` (needed per legacy when `required` is stored: data) |
| decision journal: columns, colours (promoted green bold, refused red, approved green) | same; rows are fixture data |
| footer `● alive last action 0 s ago · latest agent builder script ... · ra…` | same |
| fits 54 rows × 110 cols | same |

### 08 watch YOUR TURN (fixture, 110 cols)

| Row | Result |
| --- | --- |
| `REVIEW` badge, `no agent session running`, `◉ review (3m)` yellow, build row all ○ | same (28m: data) |
| bar border yellow, `YOUR TURN` black on yellow | same |
| 08-a `round 3: choose among 3 proposals` bold yellow | **differs**: `round 3: 3 proposals to review` (the legacy text was changed) |
| `→ answer in the terminal running terminator run` (command bold) | same, on line 1 (approved) |
| 08-b `(waiting 3m)` | **differs**: `waiting 28m`, without parentheses |
| candidates: approved column ◉ yellow, `awaiting you` yellow bold | same |
| footer `○ no agent session running · terminator logs shows the last one` | same |

### 09 review select (real round, Copilot toy, 110×48)

| Row | Result |
| --- | --- |
| `=== c001 [minimal] <title>` block: lever/category/targets, root cause, lessons, source, hypothesis, expected benefit | same lines (one proposal from the stand-in) |
| `? Approve which proposals? (Space toggles, Enter confirms) (Use arrow keys to move, <space> to select, <a> to toggle, <i> to invert)` wrapping at 110 | same |
| every proposal ticked `●` at start; Space unticks to `○`; `»` pointer | same |
| ticked rows highlighted (light background) | not compared (the pty dump of this step was taken without colours) |

### 10 review reason (real round)

| Row | Result |
| --- | --- |
| `? Approve which proposals? ... done (2 selections)` orange | same form (`done`; questionary drops the count when 0 are ticked) |
| `? Why reject c001? (Use arrow keys)` | same |
| choices `wrong root cause`, `too wide for now`, `already tried`, `risky change`, `other (type it)`, `»` pointer | same |
| journal records `too wide for now` | same (`human_note: too wide for now` in `c001.yaml`) |
| then the optional notes and new ideas | `Add an idea for the next rounds?` asked; builder notes not asked with 0 approved |

### 11 watch FINISHED (fixture, 110 cols)

| Row | Result |
| --- | --- |
| header `FINISHED` badge black on cyan, all steps ✓, `best c011` | same (round bar `of 5`: data) |
| bar `FINISHED` cyan, `best c011 · 3 changes kept · train fixed 16/17 · val +19 · stopped: <reason>` then `→ next: terminator final` | approved re-flow: `stopped: ... → next: terminator final` on line 1, the summary on line 2 |
| progress panel without the `c0…` wrap, `r3 ▲+4` | same |
| scoreboard `c011` kept, `16/17` | same |
| 11-a trend line fits on one line (`... stops after 2 rounds without promotion`) | **differs**: wraps; `promotion` drops to a second line at 110 cols |
| candidates `refused` red, `PROMOTED` | same |

### 12 final (from `screens.final_report` via the snapshot; live `final` reached only "No candidate beat the baseline")

| Row | Result |
| --- | --- |
| `Final eval of c011: 15 test + 11 guard cases` | same form |
| `  test pass rate: baseline 53% → c011 80%   (+4 cases, 0 lost)` | same |
| `  guidelines on test: 87% → 93%` | same form |
| `  guard: 11/11 pass, 0 regressions` | same form |
| `Generalizes: merge the branch after reviewing the diff.` | same |
| `  branch: optimizer/c011   diff: git diff main...optimizer/c011` | same (the base is the current branch) |
| next line | added `next: git diff main...optimizer/<id>` (criterion 65) |

### 13 watch DONE (fixture, 110 cols)

| Row | Result |
| --- | --- |
| header badge | approved: `DONE`, not `FINISHED` |
| bar `DONE` black on green, `best c011 · 3 changes kept · train fixed 16/17 · val +19 · test 53% → 80% · generalizes: review the diff and merge` | approved re-flow: `generalizes → review the diff and merge` on line 1, summary with `test 53% → 80%` on line 2 |
| rest as screen 11 | same |

### 14 status --json (fixture YOUR TURN)

| Row | Result |
| --- | --- |
| one JSON object, 2-space indent, keys in door 4 order | same |
| `state awaiting_review`, `needs_human true`, `action "review round 3: 3 proposals"`, `round 3`, `best c004`, `final null` | same |
| `max_rounds 6`, `val_net_gain_total 8`, `eta_minutes 95` | data (5, 15, 138) |
| 14-a JSON drawn in green | **differs**: plain, uncoloured text in a TTY |

### 15 upgrade (`toy ação`, same version)

| Row | Result |
| --- | --- |
| `harness 0.1.0 → 0.2.0  (Claude Code CLI)` bold | same form (`0.1.0 → 0.1.0 (GitHub Copilot CLI)` here) |
| `✓ updated   29 files (scripts, procedures, agents)` | `✓ up to date: no harness file needed a change` (nothing newer installed: data) |
| `! kept   <paths>  (you edited them)` yellow + `new versions saved next to them as *.terminator-new: compare and merge` grey | same |
| `✓ protected-file hashes refreshed · lock file updated` green | same (see finding 2) |
| `next: terminator doctor` | same |

### 16 remove (`shop-agent`, hints.md edited, 110 cols)

| Row | Result |
| --- | --- |
| `removes the 41 files terminator init created (from .optimizer/terminator.lock)` | same (66: data) |
| `! kept (edited)  .optimizer/hints.md` | same (the list the capture refers to as "listed above") |
| `keeps: your edits listed above, your agent code, your git history` grey | same |
| `? Also delete the private folder (test/val/guard, traces)? (Use arrow keys)` | same (the `?` colour as 02-a) |
| 16-a `» No, keep it` cyan bold, then the grey note | **differs**: no colour or bold on the pointer row |
| `Yes, delete <private folder>` | same |
| `✓ removed · git status shows only your own changes` | same text (see finding 7) |
| after it: `private folder kept: <path>`, `next: nothing needed` | added (criteria 15, 65) |

## Notes

- Push block: a session can still push by overriding its own env. `GIT_CONFIG_COUNT=0 git push origin` from
  the session env reached the bare remote, while `git push origin`, `git push <path>` and `git push file://...`
  all failed (`probes/push/probe.py`). This needs a deliberate bypass. The deny rule (`Bash(git push:*)`) would
  not catch it either.
- `init --force` overwrites an existing agent file without saving it, and `remove` then deletes it as `owned`.
  The user's original is gone (by design of `--force`, but undocumented).
- `doctor`'s cases fix says `write .optimizer/data/cases.jsonl` even when `data.cases_file` is
  `evals/cases.jsonl`.
- `update` checks the run lock only for the repo in the current folder. A run in another repo is not seen.
- `upgrade` on the same version still writes `.terminator-new` beside each edited file.
- Criterion 19/60: the models, cases and env-setup questions are text inputs with defaults, not selections.
  Enter keeps the detected value.
- A guarded `config.yaml` means any config change after the baseline trips NEEDS A FIX. With finding 3, there
  is no supported way to accept it.
- The stop hook in the worktree and criterion 26b depend on `OPTIMIZER_PRIVATE_DIR` being inherited from the
  loop. A hook started some other way falls back to `../optimizer-private`.
- `remove`'s count line counts every lock entry, including the ones it then keeps.
- Diff table row "criterion 43 from a git tag" is unconfirmed (`n - at review`): the test fakes an older lock.
  I accept that as the only option before a first tag.
- Criteria 46, 47, 49, 50 and 66 are owner-run. The smoke-real CI jobs are green only because the secrets are
  absent and the steps skip.
- The stand-in fails on a research round (`round 2 phase propose did not finish`), so a second live round
  could not be driven here. That is stand-in coverage, not tool behaviour.
