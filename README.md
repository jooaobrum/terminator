# terminator

An agent optimizer you install once and run in any agent repo. It improves your agent one round at a time:
it diagnoses failing cases, proposes changes, builds the ones you approve, and proves them on cases the
optimizer never sees. It works the same on Windows (PowerShell only, no bash or WSL) and on Ubuntu, with
**Claude Code CLI** or **GitHub Copilot CLI**.

- [Support](#support)
- [Install](#install)
- [Quick start](#quick-start)
- [Commands](#commands)
- [What `init` writes](#what-init-writes)
- [Upgrade, update, remove](#upgrade-update-remove)
- [Unattended runs and CI](#unattended-runs-and-ci)

## Support

A combination is listed only once a run proved it, and each cell links to that run. A blank cell means it
has not run yet.

| OS | CLI | stand-in CI (every push) | `smoke --real` (signed in) | one real round (signed in) |
| --- | --- | --- | --- | --- |
| Ubuntu | Claude Code CLI | [passed](https://github.com/jooaobrum/terminator/actions/runs/49013596801/job/150758398721) | | |
| Ubuntu | GitHub Copilot CLI | [passed](https://github.com/jooaobrum/terminator/actions/runs/49013596801/job/150758398711) | | |
| Windows (PowerShell) | Claude Code CLI | [passed](https://github.com/jooaobrum/terminator/actions/runs/49013596801/job/150758398785) | | |
| Windows (PowerShell) | GitHub Copilot CLI | [passed](https://github.com/jooaobrum/terminator/actions/runs/49013596801/job/150758398712) | | |

- **stand-in CI**: the whole loop (init, pilot, baseline, a round, guard, Ctrl+C) with scripted stand-ins for
  the two CLIs, on every push (`.github/workflows/ci.yml`).
- **`smoke --real`**: the real CLI, signed in, accepts the session command, loads the 8 agents, runs the stop
  hook, blocks a protected edit and a `git push`, and leaves its own settings alone.
- **one real round**: a full round with a real model on a sample agent, run by the owner; its ledger and
  `watch` output are attached to issue #1.

**What blocks a session's `git push`, and what does not.** Three layers: the CLI's deny rule
(`Bash(git push:*)`, `shell(git push)`), a session environment that points every push URL at a dead address and
empties the credential helper, and no git or GitHub tokens in that environment. A session that deliberately undoes
its own environment (for example `GIT_CONFIG_COUNT=0 git push`) gets past the second layer, and on a machine where
git can sign in on its own (Git Credential Manager on Windows, a keychain on macOS) the push can then succeed. An
agent with a shell can always undo a block set from inside that shell, so treat the block as a guard against
accidents, not against a session that tries to push: keep the agent CLI's own permission prompts on for shell
commands you do not allow, and give the remote branch protection.

## Install

You need Python 3.10 or newer, git, and one agent CLI: [Claude Code CLI](https://docs.claude.com/en/docs/claude-code)
or [GitHub Copilot CLI](https://github.com/github/copilot-cli), signed in once.

**Windows (PowerShell 5.1 or 7)**

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"   # uv, if you do not have it
uv tool install git+https://github.com/jooaobrum/terminator
terminator version
```

**Ubuntu**

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # uv, if you do not have it
uv tool install git+https://github.com/jooaobrum/terminator
terminator version
```

`pipx install git+https://github.com/jooaobrum/terminator` works too. `terminator version` lists the agent CLIs
it found and whether they are signed in, then the next step.

## Quick start

The steps are the same on both systems; only the prompt differs.

**Windows**

```powershell
cd C:\src\shop-agent
terminator init          # questions by selection: CLI, models, your agent's entry point, cases file
terminator setup         # your agent CLI opens here: it fixes every red check with you, then asks what to run
terminator doctor        # every check green, with the fix for each red one
terminator pilot         # 2-3 cases, one round, in a throwaway clone
terminator baseline      # 2 runs per case, labels, splits, frozen test set
terminator run           # the loop; it stops when it needs your review
terminator watch         # in a second terminal: live status, and what to do next
terminator final         # only you: the frozen test set and the full guard set
```

**Ubuntu**

```bash
cd ~/src/shop-agent
terminator init
terminator setup
terminator doctor
terminator pilot
terminator baseline
terminator run           # and in another terminal: terminator watch
terminator final
```

### Or run it from a chat: `/terminator`

The whole flow also runs from a chat, with the chat's agent in charge of the order: VS Code Copilot Chat (agent
mode), Copilot CLI or Claude Code. `terminator init` writes the `/terminator` skill next to the agents
(`.github/skills/terminator/` or `.claude/skills/terminator/`).

1. In a terminal, once: `terminator init` (and `terminator upgrade` in a repo set up before this).
2. Open the repo in VS Code, open Copilot Chat in agent mode, and type `/terminator`.
3. It answers with where you are and what comes next:

   ```
   terminator · shop-agent
   state:   round 3, review
   best:    c004 · val net +4 · 2 rounds done
   next:    show you the 3 proposals of round 3
   1. go   2. run 3 rounds   3. auto   4. status / stop
   ```

4. Answer in plain words: `go`, `run 3 rounds`, `auto`, `status`, `stop`. At each review it lists the proposals
   and you answer like `build 1 and 3, 2 is too wide`; it records exactly that.
5. When it stops, run the final test yourself, in a terminal: `terminator final`.

What it does in between:
- **setup:** `terminator doctor`, fixed with you;
- **baseline:** `terminator baseline`, after you say yes;
- **each round:** it follows the same procedures as `terminator run` (`round-propose.md`, `round-build.md`),
  calling the harness's subagents (analyzer, builder, ...) and scripts (`ledger.py`, `eval.py`, `compare.py`).

The rules don't depend on the chat getting the order right. The scripts enforce them:
- `eval.py` refuses the test split and a changed test set;
- val and guard results reach the chat only as counts;
- `ledger.py built` and `promote` refuse while a protected file or the test set differs from the baseline;
- `review` takes the person's answer for every proposal (`--approve`, `--reject CID=REASON`, `--note`), or `--auto`;
- only `compare.py` makes a candidate eligible for promotion.

Fewer prompts: the chat asks before each terminal command. Approve `terminator ...` and
`python .optimizer/scripts/...` for the session when it offers to, and keep the prompts for anything else.

Chat or `terminator run`: both write the same ledger, so you can start in one and continue in the other. Use
`terminator run --yes` for long unattended runs and CI: a chat needs the editor open. Don't run both at once.

### Or stay inside the harness

`terminator` with no command (or `terminator agent`) opens your agent CLI in the repo as the harness operator.
It runs `terminator doctor --json`, fixes what it can (`runtime.python`, the adapter, the architecture
document), asks you when a choice is yours, and once every check is green asks which step to run. It never
changes your eval, dataset or agent code without asking, and it cannot push.

Once, in a repo set up with an older terminator: `terminator upgrade` (it adds the operator procedure).

**From a terminal** (PowerShell, cmd, the VS Code terminal, bash):

```powershell
cd C:\src\shop-agent
terminator                # opens Claude Code or Copilot CLI (the one init chose) as the harness operator
```

Then talk to it: "check again", "fix what is red", "run the pilot", "how is the run going?". Leave with `/exit`.

**Inside a Claude Code or GitHub Copilot CLI session you already have open** (started in the repo), send:

```text
Follow .optimizer/procedures/operator.md
```

It runs the commands that need no keyboard itself:

```bash
terminator doctor --json      # check
terminator pilot --auto       # pilot
terminator baseline           # baseline
terminator run --yes          # rounds
terminator status --json      # progress
```

The agent sessions these commands start do not inherit your shell's secrets, so Copilot or Claude can start
them safely: see [Secrets and agent sessions](#secrets-and-agent-sessions).

`terminator` / `terminator agent` cannot open a session from inside one: the session's shell has no terminal
(exit 2).

**Always in your own terminal** (they need your keyboard):

```powershell
terminator watch     # the run live, and choosing among proposals
terminator final     # final test on the frozen test set
terminator rehash    # accept your own edits to protected files
```

Every command ends with one `next:` line. The project's own Python runs the harness scripts, your agent and
your judges (`runtime.python` in `.optimizer/config.yaml`); it needs `pyyaml`, `mlflow`, `rich` and
`questionary`, and `doctor` prints the install line if one is missing.

## Commands

| Command | What it does | Exit codes |
| --- | --- | --- |
| `terminator version` | tool version, Python, OS, the agent CLIs found and signed in, this repo's harness version (`upgrade available` when it differs) | 0 |
| `terminator init` | writes the harness into this repo (`--yes --cli claude\|copilot` with no prompts; `--strong-model`, `--cheap-model`, `--run-cmd`, `--cases`, `--python`, `--env-setup`, `--adopt`, `--force`, `--relink <id>`). In a clone of a repo whose harness is committed, it only links this clone to a private folder (its own; a new clone needs its own `terminator baseline`). After `remove`, it reuses the private folder and its frozen test set | 0, 2 conflict, 3 not a git repo or CLI not installed |
| `terminator doctor` | every check, each problem with a one-line fix (`--json`: one JSON list, what the agent session reads) | 0 all ok, 3 any failure |
| `terminator` / `terminator agent` | opens your agent CLI in this repo as the harness operator: checks, fixes, asks you, runs the step you choose | the session's own, 2 no terminal, 3 CLI not found |
| `/terminator` (in a chat) | the whole flow from VS Code Copilot Chat, Copilot CLI or Claude Code: setup, baseline, rounds with your reviews in the chat | - |
| `terminator setup` | the same session, told to fix every failing check first (`--eval`, `--dataset` as hints) | as `agent` |
| `terminator architecture` | opens your agent CLI to write `.optimizer/architecture.md` (`--docs`) | 0, 1 |
| `terminator smoke` | checks your agent CLI in a throwaway folder; `--real` also checks the 8 agents, push blocking and your CLI settings | 0, 1 names the check |
| `terminator pilot` | 2-3 cases and one round in a throwaway clone, with a report (`--ids`, `--force`, `--auto`) | 0, 1, 4, 5 |
| `terminator baseline` | 2 runs per case, labels, splits, frozen test set (`--force`) | 0, 1, 4, 5 |
| `terminator run` | the loop, resumed from the ledger (`--auto` approves every proposal; `--yes` stops at a review instead of asking) | 0, 1, 4, 5, 130 |
| `terminator watch` | live view: status bar, progress, scoreboard, candidates, journal (`--once`, `--ascii`, `--width`) | 0 |
| `terminator status` | candidates and decisions; `--json` prints one object for CI and other agents | 0, 2 not set up |
| `terminator logs` | the newest session log (`-n`) | 0 |
| `terminator final` | the frozen test set and the full guard set on the best candidate (`--candidate`) | 0, 1 |
| `terminator rehash` | after you changed a protected file yourself (`config.yaml` included): asks before it makes the current files the new reference | 0, 5 |
| `terminator upgrade` | this repo's harness files to the installed version; your edits stay (`--json`) | 0, 2, 5 |
| `terminator update` | installs the newest terminator with the installer you used | 0, 5 a run is going, 6 installer unknown |
| `terminator remove` | deletes what `init` wrote and moves the run history to the private folder; your own files stay (`--yes`, `--purge-private`) | 0, 2, 3 |

Exit codes: `0` ok, `1` failure, `2` usage, not set up, or conflict, `3` prerequisite missing, `4` a protected
file or the test set changed, `5` another run holds the run lock, `6` update not possible, `130` interrupted.

## What `init` writes

In the repo, and nothing else. On a repo with a `.gitignore` and no harness yet, `git status --porcelain` shows
exactly these lines (a repo with no `.gitignore` shows `?? .gitignore` instead of ` M .gitignore`):

With Claude Code CLI:

<!-- init-files:claude -->
```
 M .gitignore
?? .claude/
?? .optimizer/
```

With GitHub Copilot CLI:

<!-- init-files:copilot -->
```
 M .gitignore
?? .github/
?? .optimizer/
```

- `.optimizer/`: the config, procedures, adapter template, hints, levers, licenses, the pinned scripts, and
  `terminator.lock` (the version, the CLI and every file terminator manages, with its hash).
- `.claude/agents/` or `.github/agents/`: the 8 agents (optimizer, analyzer, builder, rationalizer, researcher,
  trace-summarizer, goal-tree, trajectory-scorer), and the stop hook in `.claude/settings.json` or
  `.github/hooks/optimizer.json`. Your own keys and hooks in those files stay.
- `.gitignore`: a block between `# >>> terminator` and `# <<< terminator` (`.optimizer/worktrees/`,
  `.optimizer/.bin/`). The rest of the file is untouched.

Outside the repo, one private folder holds what the optimizer must never read: the val, guard and test cases,
their results, the hashes and the traces. It is `%USERPROFILE%\.terminator\<repo>-<id>\` on Windows and
`~/.terminator/<repo>-<id>/` on Ubuntu, or under `$TERMINATOR_HOME` when set (an absolute path outside the repo).

## Secrets and agent sessions

`terminator pilot`, `baseline` and `run` start agent sessions (`claude -p`, `copilot -p`) with an environment
built by `.optimizer/scripts/session_env.py`, not with your whole shell. This is what lets Copilot CLI or Claude
Code start them from inside a session without handing over your tokens.

| Variable | In the agent session | For your eval (agent under test, judges) |
| --- | --- | --- |
| Named like a secret: `TOKEN`, `SECRET`, `PASSW`, `API_KEY`, `ACCESS_KEY`, `PRIVATE_KEY`, `CREDENTIAL`, `_KEY`, `_AUTH`, `COOKIE`, `CONNECTION_STRING`, `_PAT`, `DSN` | held back | put back by `eval.py` |
| The CLI's own sign-in: `COPILOT_GITHUB_TOKEN` (or `GH_TOKEN` / `GITHUB_TOKEN` passed under that name), `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` | kept | kept |
| Listed in `runtime.pass_env` | kept | kept |
| `GH_TOKEN`, `GITHUB_TOKEN`, `SSH_AUTH_SOCK`, git askpass | removed (no push) | removed |
| The parent session's own: `CLAUDECODE`, `COPILOT_LOADER_PID`, `COPILOT_AGENT_SESSION_ID`, ... | removed | removed |
| Everything else (`PATH`, `HOME`, proxies, your settings) | kept | kept |

The held-back values are written to `withheld-env.json` in the private folder (outside the repo, readable only by
you on Linux and macOS). When a session runs `eval.py`, `run_cases` loads them back into the environment of your
agent and judges; a variable already set wins.

When the agent CLI itself needs a variable that looks like a secret (for example the key of its own model
provider), list it in `.optimizer/config.yaml`:

```yaml
runtime:
  pass_env: ["AZURE_OPENAI_API_KEY"]
```

`terminator doctor` shows the row `secrets kept from agent sessions` with the count and the first names, so you
can check before a run. A variable whose name does not look like a secret is not held back: rename it, or keep it
out of the shell you start terminator from.

Like the push block above, this keeps secrets out of the session's environment; it is not a sandbox. A session
that deliberately runs code to read the private folder can still find `withheld-env.json`.

**After updating terminator**, bring the change into each project:

```powershell
cd C:\src\terminator; git pull      # an install from a clone; otherwise: terminator update
cd C:\src\shop-agent
terminator upgrade                    # the new session_env.py
terminator doctor                     # the new row
```

An edited `config.yaml` stays as it is (the new one is saved next to it as `config.yaml.terminator-new`). No
`pass_env` line means an empty list: add the line yourself when the agent CLI needs a variable.

## Upgrade, update, remove

```bash
terminator update     # the newest terminator, with uv tool, pipx or pip (on Windows it finishes after exit)
terminator upgrade    # this repo's harness files to the installed version
terminator remove     # back to how the repo was; asks before deleting the private folder
```

`upgrade` replaces each harness file still as terminator wrote it. A file you edited stays as it is, and the new
version is written next to it as `<name>.terminator-new` for you to compare and merge. `remove` deletes the files
`init` wrote and you did not edit, restores `.gitignore` and the hook file byte for byte when you did not change
them (otherwise it takes out only terminator's part), puts back any file `init --force` replaced, and keeps the
private folder unless you ask (`--purge-private`). What the loop wrote in the repo (ledger, results, diagnoses,
the MLflow store) moves to `<private folder>/run-history/<time>/`, and the rounds' worktrees are removed through
git; their `optimizer/c…` branches stay. If you had committed the harness, `git status` then shows its files as
deleted: commit that to finish.

## Unattended runs and CI

```bash
terminator init --yes --cli claude --python .venv/bin/python --cases evals/cases.jsonl
terminator run --yes     # stops with exit 0 when a review needs a person; the round waits for it
terminator status --json
```

`status --json` prints one object; its keys are only ever added:

```json
{"repo": "shop-agent", "cli": "claude", "version": "0.1.0", "state": "awaiting_review", "needs_human": true,
 "action": "review round 3: 3 proposals", "round": 3, "max_rounds": 6, "best": "c004",
 "val_net_gain_total": 8, "eta_minutes": 95, "final": null}
```

`state` is one of `not_set_up`, `running`, `awaiting_review`, `stalled`, `stopped`, `needs_fix`, `finished`,
`done`: the same status `terminator watch` shows. `needs_human` is true for `awaiting_review` and `needs_fix`.
