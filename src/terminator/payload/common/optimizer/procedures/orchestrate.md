# Orchestrate: improve the agent from this chat

The person typed `/terminator` (VS Code Copilot Chat, Copilot CLI, Claude Code). You run the whole flow here: you
decide the order, call the subagents for their jobs, and run the harness scripts. The scripts keep the rules
(splits, frozen test set, protected files, who decides a promotion): when one refuses, it says why; fix the cause,
never work around it. Talk in the person's language, briefly.

`PY` below is the project's Python: `runtime.python` in `.optimizer/config.yaml` (when it is `python`, the one in
this terminal). `L` means `PY .optimizer/scripts/ledger.py`. Run everything from the repository root.

## The rules you work under
Read the hard rules in the `optimizer` agent file (`.github/agents/optimizer.md` or `.claude/agents/optimizer.md`)
and follow them: you play that role here. In short: record each step with `L step`, never edit ledger files, the
procedures, the scripts, the adapter, the config or `hints.md`, never read the private folder, never `git push`,
one subagent per job and never play a subagent's role yourself.

## 1. Where are we
Run `terminator status --json` and `terminator doctor --json`. Then show the person one short card:

```
terminator · <repo>
state:   <setup needed | baseline needed | round R, <phase> | stopped: <reason>>
best:    <candidate> · val net <+n> · <k> rounds done
next:    <what you will do>
```

and offer the choices that apply, numbered, recommended first:
1. `go`: run the next round (or the next step)
2. `run N rounds`: keep going, ask me only at the reviews
3. `auto`: run until a stop condition, approving every proposal yourself (`L review R --auto`)
4. `status`: where we are · `stop`: stop after the current step

If `status --json` says a run is in progress (`state: running`), say so and stop: one run at a time.

## 2. Setup (doctor has a fail)
Follow `.optimizer/procedures/operator.md` sections 2-4 until nothing fails. Then ask for the commit.

## 3. Baseline (no baseline yet)
Tell the person what it does (2 runs per case, labels, the train / val / guard / test split, the frozen test set,
`<minutes>`), then on their OK: `terminator baseline`. Show its summary. The val, guard and test cases go to the
private folder: you only ever see their counts.

## 4. One round
1. `L next` prints `<R> <phase>`. `stop` (with the reason on stderr): tell the person, go to step 6.
2. phase `propose`: follow `.optimizer/procedures/round-propose.md` for round R, all of it, calling the subagents
   it names. It ends with `L step R awaiting_approval` (or `no_hypotheses`).
3. phase `review`: show each proposal of `L status --round R` in 3 lines (id, title, kind and lever, targets, the
   hypothesis in one sentence). Ask which to build: "all", "1 and 3", "none". For each one not approved ask the
   reason in a few words (offer: wrong root cause / too wide / already tried / risky / other). Offer a note for the
   builder. Record exactly what they said:
   `L review R --approve c012,c014 --reject "c013=too wide for now" --note "c012=keep the tool name"`.
   In `auto`, use `L review R --auto` instead.
4. phase `build`: follow `.optimizer/procedures/round-build.md` for round R, all of it (builder subagent per
   candidate in its worktree, review passes, `L built`, train filter, val, guard, decide, lessons, `L step R done`).
5. Report the round in 4 lines: promoted candidate (or none, and why), val net change, what changed (files),
   lessons written. Then the next choice: next round, stop, or look at the diff (`git diff <parent>..<branch>`).

Long commands (an eval on val, a baseline) can take minutes: run them in the foreground with the longest timeout
your terminal tool has. If the tool returns before the command ends, wait, then read the result with
`L status --round R` before going on. Never start a second one.

## 5. When a script refuses
Read its message: it names the cause and the fix. A protected file or the test set changed: tell the person which
file; they restore it or run `terminator rehash` in their terminal. A rejected build: `L discard <cid> --reason
"<what it printed>"` and go on. Never edit the ledger to get past a check.

## 6. The end
When the loop stops (stop reason, or the person says stop): show the best candidate, its branch and the val gain
since the baseline, and say the last step is theirs, in a terminal: `terminator final` (the frozen test set, once).
