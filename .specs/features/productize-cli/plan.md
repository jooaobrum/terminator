# Productize terminator: one CLI for Windows and Ubuntu, Claude Code or Copilot

**Approved**: 2026-12-12 - user: "Ok approve. Use the tlc spec lean"
**Settled mid-build:** 2026-12-12, asked which Python runs the agent and judges once terminator lives in its own tool environment - user chose: "Your project's Python" (everything runs in your project's Python, as today; the harness packages pyyaml, mlflow, rich, questionary are installed into the project by the user). So: `terminator` runs `.optimizer/scripts/*` with the project's interpreter (detected at `init`, kept in `config.yaml`), `doctor` checks those packages there with the one-line install fix (screen 04's first row), and the tool itself needs only `rich`, `questionary`, `pyyaml` (door 5 amended, AD-006)
**Review:** sent at fbcad59
**Fix pass:** done - all 7 findings and 12 differing screen rows fixed, each finding kept as a test in tests/test_review_findings.py: a fresh clone links with `terminator init`; `upgrade` never accepts a changed protected file; the pinned scripts find the private folder from the repo id when run by hand; `init` after `remove` reuses the private folder; `init --yes` checks the CLI is installed; the stop hook ignores other sessions before reading the ledger; `remove` deletes the harness's `__pycache__`; screen 02/16 questions in the captured colours with the case count after the path; agents in round order; a long private path puts its note on the next line; no banner, MLflow lines or run id on screen 06 and a grey `and in another terminal:`; `choose among N proposals` and `(waiting 3m)`; the trend line fits 110 columns; `status --json` green in a terminal
**Break the plan:** round 1 - critical: 1, high: 10 - C1 adopted files were treated as pristine: new `adopted` lock mode, so they are never replaced or deleted (crit 9, 13a). H1 the committed hook fires in every teammate's session, and exit 2 keeps Claude running: the hook is now scoped to terminator's sessions and always exits 0 (crit 4, 16, 16a, Q8). H2 worktrees lack the repo id and the uncommitted harness files: the repo id is resolved through the git common dir, and harness files are copied into each worktree (crit 26a, 26b). H3 a lost repo id silently started a new private folder: now exit 3 with relink, and only `init` mints an id (crit 10a). H4 the private-folder check ran only in init/run, and relative paths were accepted: now absolute only and checked on every command (crit 8). H5 the push block relied on unverified deny matching: credentials are now stripped from the session env, plus a per-session push block, and the main checkout's scripts are hashed (crit 37, 31). H6 `remove` could not restore `.gitignore` or merged JSON byte for byte: `.gitignore` gets a marked block, and original bytes are saved (crit 14). H7 the global tool overrode the per-repo pin: there is now a schema window, and update is refused mid-run (crit 43, 43a). H8 a Windows self-update replaces in-use files: it is now detached until after exit (crit 45). H9 the CLIs write their own home bookkeeping: the guarantee is narrowed to settings and sign-in, checked by hash in the real smoke run (crit 36, 46, Q9). H10 an Ubuntu `.bashrc` returns early in a non-interactive shell: env_setup now runs `bash -i` (crit 30)

## Problem

Today terminator ships as two zips, a Copilot edition and a Claude Code edition. Each has its own
bash, `.ps1` and `.cmd` launchers, and you install it by copying hidden dot-folders by hand. The
people who pay are AI engineers who want to try the harness on their agent repo:

- Installing is easy to get wrong. Evidence from the issue: "One user unzipped only the `.sh` file
  because the rest sat in hidden dot-folders."
- A Windows user with PowerShell only (no Git Bash, no WSL) cannot run the bash parts.
- A new version means copying files again by hand, which can overwrite the user's edited config,
  hints and adapter.
- There is no clean way to remove it.
- The two editions differ only in how they call the CLI, but there are two codebases to ship and the
  user has to pick a zip.

Evidence the issue gives: a full pilot with stand-in CLIs passes 34 checks on Linux for both
editions. The real `claude` 2.1.346 and `copilot` 1.0.125 accepted the session commands and then
stopped at sign-in. Nothing has run on Windows yet, and no real signed-in round has run on either CLI.

**When this ships:** a user installs terminator with one command and runs `terminator init` in any
agent repo. From then on they get the same commands, prompts, `watch` screen and ledger on Windows
(PowerShell only) and Ubuntu, with Claude Code or Copilot. They can update the tool, upgrade the
repo's harness files and remove it, without touching files by hand.

## Must never

| Must never | Mechanism | Criterion |
| --- | --- | --- |
| The optimizer edits a protected file (frozen test set, evals, the harness's own gate scripts) | the adapter writes deny rules for every protected path into the session command and agent files (defence in depth only: Copilot path rules do not apply to shell commands). The real guard is `core.guard`: after every build step it re-hashes the protected set and every lock-listed file, in both the worktree and the main checkout, and rejects the candidate when a hash changes | 31, 32 |
| The frozen test set changes or its hash drifts | test/val/guard data lives only in the private folder; `core.guard` checks the recorded hash before each baseline and round and stops with exit 4 on a mismatch | 33 |
| Val, guard or test data, or `traces.db`, enters the repo or git | `core.repo` resolves the private folder on every command (hook included), refuses a relative `TERMINATOR_HOME`, and exits 2 when the folder is inside the repo root or inside any worktree; the `.gitignore` block covers every runtime path under `.optimizer/` | 8, 34 |
| A research query carries case text | the existing leak check moves into `core.leak` unchanged; every outbound research query goes through it, and a match blocks the query | 35 |
| `remove` deletes or changes a file the user wrote or edited | `remove` deletes only `owned` lock entries whose current hash still matches; an edited file is kept and reported; `adopted` files (legacy files taken over by `--adopt`) are never deleted; a `merged` file is restored from its saved pre-init bytes, or loses only terminator's marked block | 12, 13, 13a, 14 |
| `upgrade` overwrites a user's edit without saying so | `upgrade` compares each file's current hash with the lock hash; a mismatch, and every `adopted` file, is kept and listed, and the new version is written beside it as `<name>.terminator-new` | 41, 42, 42a |
| terminator changes the CLIs' sign-in or global settings | AD-002: all of terminator's writes go through `core.fs.write`, which refuses any path outside the repo root and the private folder; the adapters pass no flag that logs in, logs out or writes config. The CLIs' own session bookkeeping (for example `~/.claude.json` project entries) is theirs (Q9) | 36, 46 |
| Two runs in one repo corrupt the ledger or the worktrees | `run`, `baseline` and `pilot` take an exclusive lock file in the private folder; a second copy exits 5 and names the PID holding it; a lock whose PID is dead is taken over | 27 |
| A round pushes, or commits on the user's branch | rounds work only in git worktrees under `.optimizer/worktrees/` on `optimizer/*` branches (screen 12: `optimizer/c011`); terminator's code never runs `git push`; each session's env removes git and GitHub credentials (`GH_TOKEN`, `GITHUB_TOKEN`, `SSH_AUTH_SOCK`, `GIT_ASKPASS`; `GIT_TERMINAL_PROMPT=0`) and adds a per-session git config through `GIT_CONFIG_COUNT` that empties `credential.helper` and sets `remote.<each>.pushurl` to an invalid URL; the deny-`git push` rules are a third layer | 37 |
| `init` overwrites a user's existing settings, hook or agent file | `init` refuses to overwrite an existing agent or hook file with the same path unless `--force`, lists the conflicts and exits 2; the only files it edits in place are `.gitignore` (a marked block) and `.claude/settings.json` (one hook entry tagged `terminator`), and it saves their original bytes first | 6, 6a, 7 |
| terminator's hook blocks, slows or breaks a session terminator did not start (a teammate's own Claude or Copilot session, or a session after a pull) | the hook keeps the legacy command `python .optimizer/scripts/ledger.py stop-event --loop-only`, which acts only when the session env carries `OPTIMIZER_SESSION=1` (set only by `core.loop`, `legacy/.../agent_loop.py:108`) and otherwise writes nothing (`ledger.py:620`); it never exits 2 and never returns a block decision. In a session terminator did not start, a missing `python` is a non-blocking hook error, never a block. The hook stays in `.claude/settings.json` as screen 03 draws it (Q8) | 16a, 16b |
| A lost or missing repo id silently starts a new private folder, so the frozen test set is re-split | only `init` mints a repo id; every other command exits 3 when the lock exists and the id does not, and lists the private folders whose recorded repo root matches, with `terminator init --relink <id>` | 10a |

## External behavior

| Behavior relied on | Verified by | Evidence |
| --- | --- | --- |
| `claude` accepts `-p`, `--output-format stream-json`, `--agent`, `--permission-mode`, `--allowed-tools`, `--disallowed-tools`, `--add-dir`, `--model`, `--settings` (Linux) | sandbox | 2026-12-12: `claude --version` → `2.1.346 (Claude Code)`; `claude --help` lists every flag. Not signed in |
| `copilot` accepts `-p`, `--agent`, `--allow-all-tools`, `--allow-tool`, `--deny-tool`, `--trust-folder`, `--no-ask-user`, `--add-dir`, `--model`, `--log-dir`, `--output-format json` (JSONL) (Linux) | sandbox | 2026-12-12: `npm i @github/copilot` → `GitHub Copilot CLI 1.0.125`; `copilot --help` lists every flag. Not signed in |
| `claude` loads agents from `.claude/agents/*.md` and runs a Stop hook from `.claude/settings.json` | assumed | the issue says the real CLI "loaded all agents" on Linux. The Stop hook firing needs a signed-in session. Q2 answered: stand-ins first, then the owner's `smoke --real` (criterion 46), which gates the support table |
| A Claude Stop hook that exits 2 stops the session from finishing, and `stop_hook_active` marks a repeat | doc | the break round read it in the 2.1.346 binary's strings ("show stderr to model and prevent task completion"). That is why the hook never exits 2 outside terminator's sessions |
| Copilot also loads hooks from `.claude/settings.json`, and from `.github/hooks/*.json` in the repo | doc | `copilot help hooks` (1.0.125), read in the break round, 2026-12-12 |
| Copilot path rules (`write(<path>)`) do not apply to shell commands | doc | `copilot help permissions` (1.0.125): "A rule with a path does not apply to shell commands". So `core.guard` is the mechanism, not the deny rules |
| A real `claude -p` writes its own bookkeeping under HOME (`~/.claude.json`, `~/.claude/projects/<slug>/`, backups, caches) | sandbox | 2026-12-12, break round, with HOME set to a sandbox |
| A git worktree does not contain git-ignored files from the main checkout | sandbox | 2026-12-12, break round: `git worktree add`, then `.optimizer/.repo-id` is absent |
| Ubuntu's default `~/.bashrc` returns early in a non-interactive shell, so profile functions need `bash -i` | sandbox | `/etc/skel/.bashrc`: `case $- in *i*) ;; *) return;; esac` |
| Windows refuses to replace a running `.exe` or the Python in a running venv | assumed | not run here (no Windows). The plan detaches the update (criterion 45), and the Windows CI job in criterion 45 proves it |
| `copilot` loads agents from `.github/agents/*` and runs an `agentStop` hook from `.github/hooks/*.json`, with the command in a `powershell` field on Windows and a `bash` field on Linux | assumed | the format is the one `legacy/copilot/.github/hooks/optimizer.json` uses; `copilot help hooks` (1.0.125) lists the repo hooks folder. Firing needs a signed-in session: Q2 answered, so criterion 46 checks it |
| Claude Code on native Windows runs without Git Bash, and its hook commands run under PowerShell or cmd | assumed | not checked here. Q3 answered: if Claude Code needs Git for Windows, the README and support table say so for that combination (criterion 48) |
| Both CLIs' `--deny-tool` / `--disallowed-tools` rules block an edit to a protected path inside a non-interactive session | assumed | needs a signed-in session. Q2 answered: `core.guard` is the mechanism that holds without it, and criterion 46 checks the rules |
| `uv tool install git+https://github.com/jooaobrum/terminator` puts a native `terminator.exe` on PATH on Windows (PS 5.1 and 7) and `terminator` on Ubuntu | doc | uv documents `uv tool install` with git sources and the `~/.local/bin` / `%USERPROFILE%\.local\bin` shim dir. The Windows run is proven by the CI job in criterion 3 |
| GitHub Actions `windows-latest` gives PowerShell 5.1 (`powershell`) and 7 (`pwsh`) | doc | the runner images README lists both |
| The legacy harness code is available to port | test | on `main`, merged into this branch: `legacy/claude-code/` and `legacy/copilot/` (133 files). `diff -rq` of the two `.optimizer/` folders is empty: the editions differ only in `.claude/` vs `.github/` and the README. The legacy pilot is `scripts/pilot.py`, and `agent_loop.py` already has a real-CLI smoke (line 209) |

## Shape

This ports the two existing editions into one package and reuses their shared harness scripts
(`legacy/claude-code/.optimizer/scripts/`, identical in both editions) with the small changes listed under
Changes underneath: they are copied into each repo's `.optimizer/`, so the method does not change. Every rule
that changes an outcome runs in `terminator.core` and `terminator.adapters`, which pytest covers
directly: file planning, hash and merge decisions, which files `remove` and `upgrade` touch, the
status computation, guard checks, the leak check and the doctor checks. The CLI layer only parses
flags and renders.

1. the user runs `terminator <command>` -> `terminator.cli` (new): parses flags, picks an output mode (TTY selection prompts, or `--yes`/`--json`), hands on a `Command`
2. `terminator.core.repo` (new): finds the main checkout through `git rev-parse --git-common-dir` (so it gives the same answer inside a round's worktree), reads `.optimizer/terminator.lock` (door 2), resolves the private folder (door 3), and checks that the folder is outside the repo, on every command
3. `terminator.adapters` (new; one module each for `claude` and `copilot`): builds the session command, the agent files, the hook file, the sign-in check and the event parser. This is the only place the CLI name is branched on (AD-001)
4. `terminator.core.install` (new) for `init`/`upgrade`/`remove` (and `terminator.ui` (new) renders every screen in `captures/`, with an ASCII fallback): plans the file changes against the lock and the hashes, then applies them through `terminator.core.fs` (new), which refuses any path outside the repo and the private folder
5. `terminator.core.loop` (new) for `setup`/`baseline`/`run`/`final`/`pilot`: creates each round's worktree and copies the lock-listed harness files into it, starts the repo's pinned `.optimizer/scripts/*` with the project's Python (`runtime.python` in `config.yaml`, settled mid-build), spawns sessions through the adapter with the session env (`OPTIMIZER_SESSION=1`, credentials stripped, `env_setup` applied), and runs `core.guard` and `core.leak`
6. out: files in the repo; ledger, `loop.json`, traces and data in the private folder; `watch`/`status` read `loop.json` and the ledger; `status --json` prints the door 4 object; the stop hook appends to the ledger through the repo's pinned `ledger.py stop-event`

```mermaid
flowchart LR
    U[user or CI] -->|1. terminator cmd| CLI["terminator.cli (new)"]
    CLI -->|2| REPO["terminator.core.repo (new)"]
    REPO -->|"lock (door 2)"| CLI
    CLI -->|3| AD["terminator.adapters (new)"]
    CLI -->|4. init/upgrade/remove| INST["terminator.core.install (new)"]
    INST --> FS["terminator.core.fs (new)"]
    FS --> FILES[("repo files + lock (door 2)")]
    CLI -->|5. setup/baseline/run| LOOP["terminator.core.loop (new)"]
    LOOP --> AD
    AD -->|"session cmd (door 6)"| AGENT["claude or copilot CLI (exists)"]
    AGENT -->|"hook: python .optimizer/scripts/ledger.py stop-event (door 6)"| LOOP
    LOOP --> PRIV[("~/.terminator/&lt;repo-id&gt;/ (door 3)")]
    CLI -->|"6. watch / status --json (door 4)"| PRIV
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | "edition" goes away: the CLI choice is one field, `cli`, in the lock and in `config.yaml`. Today the scripts guess it from which folder exists: `RUNTIME = "claude" if (ROOT / ".claude" / "agents").exists() else "copilot"` (`agent_loop.py:24`, `watch.py:36`), so a repo with both folders is misread. Every `RUNTIME` branch moves into the adapters |
| stored data | repos set up with a legacy zip have no lock file: `init` reports each existing harness file as a conflict and needs `--adopt`, which records them as `adopted` (user-owned: never replaced, never deleted) (criterion 9). Legacy private data inside the repo is not moved: `doctor` reports it (criterion 25). The private folder stores `origin.json` (the repo root path and repo id) so that `--relink` can find it |
| readers | the ledger (`.optimizer/ledger/`) stays in the repo, as the legacy harness has it: the agents read it, and it holds no val, guard or test case. Val/guard/test cases, their full results, `hashes.json`, `protected.sha256.json`, `traces.db` and the run lock live in the private folder, which `watch`, `status`, `final` and `logs` read through `OPTIMIZER_PRIVATE_DIR`. The agents and hooks keep calling `python .optimizer/scripts/...` (door 6) |
| shared code | `RUNTIME` (`grep -rn RUNTIME legacy/claude-code/.optimizer/scripts`): `agent_loop.py:24,50,67,75,109,214,219,225,266`, `cli.py:40,44,87,103,112,231`, `watch.py:36` - the tool side moves into `terminator.adapters`; the session side (session command, output, sign-in, smoke set-up, deny-rule format) into one class per CLI in the payload's `scripts/runtimes.py`, which runs in the project's Python (AD-006). Criterion 18's test covers both |
| shared code | `core.guard` is `ledger.py guard <round>`, run by the loop before and after every session: it hashes the configured protected paths plus every lock-listed file, except the ones the loop or the user is meant to write (`.optimizer/lessons/`, `.optimizer/hints.md`, `.optimizer/architecture.md`). A baseline recorded before this (no lock entry in `protected.sha256.json`) is compared on the protected paths only. `core.leak` is `scripts/leak.py` behind `ledger.py research-query`, which the researcher agent calls before each query |
| shared code | `pilot.py` puts the throwaway clone and its own private folder under `<private folder>/pilot/` instead of next to the repo, and `terminator pilot` gives the clone's scripts that folder in `OPTIMIZER_PRIVATE_DIR` (they would otherwise inherit the real one and re-split the frozen test set) |
| shared code | `agent_log.follow` treated any line that parses as JSON as a stream event, so a bare number a command printed (merged stderr) crashed it and killed the session through the closed pipe; non-object JSON is now text |
| shared code | the session env removes `GH_TOKEN` and `GITHUB_TOKEN`, which Copilot CLI also signs in with: Copilot's runtime passes the token on as `COPILOT_GITHUB_TOKEN`, which neither git nor `gh` reads |
| shared code | `common.private_dir(cfg)` reads `paths.private_dir: "../optimizer-private"` from the committed config. It changes to read `OPTIMIZER_PRIVATE_DIR`, which `terminator` sets from door 3, falling back to the config only when unset. Callers (`grep -rn "private_dir(" scripts`): `baseline.py`, `cli.py`, `common.py` (×3), `compare.py`, `eval.py` (×2), `final_eval.py`, `ledger.py` (×3), `pilot.py`, `watch.py` - each runs under `terminator`, which always sets it (criterion 8) |
| shared code | `ledger.py:446` names candidate branches `opt/<cid>`; screen 12 and the issue's step 11 say `optimizer/<cid>`. New candidates get `optimizer/<cid>`; a ledger entry keeps the branch it recorded, so an in-flight `opt/c007` still resolves |
| shared code | the plain-text screens the scripts print (06 baseline, 12 final) move into `scripts/screens.py` so snapshot tests can draw them; `ledger.py`'s commands move under `main()` so the review can be driven by keys from a test (criterion 64). The marks' ASCII forms live in `common.ASCII`: `terminator` sets `TERMINATOR_ASCII=1` for the scripts it starts when its own console needed ASCII (criterion 62) |
| shared code | `status --json` is `watch.status_object()`: it runs the same `decide_status` as the bar and maps its 7 statuses to door 4's states. A repo set up but with no baseline reports `not_set_up` with `action: terminator baseline`; before `init`, `terminator` prints the same keys itself with exit 2. `run --yes` ends the run with exit 0 at a review that needs a person, leaving the round `awaiting_review` (criterion 39) |
| shared code | `terminator.core.upgrade` decides each lock-listed file by its hash and re-applies what `init` customized, read back from the repo: the model names in each agent file and the `config.yaml` values. An `adapter.py` that `init` wrote a run command into is kept with `.terminator-new` beside it. The protected-file hashes are recomputed by the new scripts in the project's Python. `terminator.core.update` reads the installer from the tool's environment (`uv-receipt.toml`, `pipx_metadata.json`, else pip) and takes the source from `TERMINATOR_SOURCE` when set (CI points it at a local tag) |
| shared code | `smoke --real` adds three checks to the legacy smoke: the repo's 8 agents are copied in and the CLI must name them, a session's `git push` to a local bare remote must leave it empty, and the CLI's own files (`~/.claude/settings.json` and `.credentials.json`, `~/.copilot/config.json`) must keep their hashes; a missing stop hook is a failure there, not a warning |
| shared code | the harness files a repo gets now live in `src/terminator/payload/` (`common/optimizer/` → `.optimizer/`, `claude/claude/` → `.claude/`, `copilot/github/` → `.github/`, `dot-gitignore` → `.gitignore`), copied from `legacy/`; the Claude agents carry the same `STRONG_MODEL_ID` / `CHEAP_MODEL_ID` placeholders as Copilot's, filled at `init` (AD-005). `legacy/` stays a frozen snapshot |
| shared code | the legacy `cli.py` commands (`home`, `doctor`, `setup`, `architecture`, `smoke`, `pilot`, `baseline`, `run`, `watch`, `status`, `logs`, `final`) move into `terminator.cli`; `architecture` is kept. The launchers `terminator`, `terminator.ps1` and `terminator.cmd` are dropped (Q5) |
| shared code | `agent_loop.prepare_env` already writes a `python` shim into `.optimizer/.bin/` and puts it on the session PATH, so agents, procedures and the hook call `python .optimizer/scripts/...` with the tool's own interpreter. Kept as is |

```mermaid
erDiagram
    Repo ||--|| Lock : "has"
    Lock ||--o{ ManagedFile : "lists"
    Repo ||--|| PrivateFolder : "owns"
    PrivateFolder ||--o{ Round : "records in ledger"
    PrivateFolder ||--|| LoopState : "loop.json"
    PrivateFolder ||--o{ Split : "test / val / guard"
```

New: Lock, ManagedFile and PrivateFolder outside the repo. Round, LoopState and Split exist today
and move to the private folder. One-way constraints: `repo_id` unique per clone (door 3); the lock's
`schema` field (door 2).

```mermaid
stateDiagram-v2
    [*] --> not_set_up
    not_set_up --> stopped : init + baseline
    stopped --> running : terminator run (resumes from the ledger)
    running --> awaiting_review : proposals ready (YOUR TURN)
    awaiting_review --> running : user confirms the selection
    running --> stalled : heartbeat fresh, no agent activity 5 min
    stalled --> running : agent activity
    running --> stopped : heartbeat older than 40 s / Ctrl+C / error
    stalled --> stopped : Ctrl+C
    running --> needs_fix : protected file hash changed
    needs_fix --> stopped : files restored or rehashed
    running --> finished : max rounds or no more progress
    finished --> done : terminator final
    done --> [*]
```

## Surface

This is a command-line tool, so the surface is commands and exit codes, not HTTP routes. Exit
codes are door 7, and `status --json` is door 4. The template's HTTP status table does not apply,
so the commands are listed here:

- `terminator init` - in: `--yes`, `--cli claude|copilot`, `--strong-model`, `--cheap-model` (the two models screen 02 asks for; `--model` split in two), `--run-cmd` (S3), `--cases`, `--env-setup` (S4), `--adopt`, `--force`, `--relink <id>` - out: the files written and the lock, then a summary - exit `0`; `2` usage or conflict; `3` prerequisite missing, including running outside a git repo
- `terminator remove` - in: `--yes`, `--purge-private` - out: the files deleted, and the list kept because they were edited - exit `0`; `2` no lock; `3` not a git repo
- `terminator update` - out: the new tool version (on Windows: `update started, finishing after exit - see <log>`) - exit `0`; `5` a run holds the run lock; `6` installer not recognised (it prints the command to run)
- `terminator upgrade` - in: `--yes`, `--json` - out: the files refreshed, and the list kept because they were edited - exit `0`; `2` no lock
- `terminator version` - in: `--json` - out: the tool version, Python, OS, `not inside a repo` or the repo's harness version and CLI, each agent CLI found with its version and sign-in, and `next:` (screen 01) - exit `0`
- `terminator status` - in: `--json` - out: the door 4 object (screen 14) - exit `0`; `2` no lock
- `terminator doctor` - in: `--json` - out: one line per check, either ok or the problem with a one-line fix - exit `0` all ok; `3` any failure
- `terminator setup|baseline|run|watch|final|logs|smoke|pilot` - in: today's flags, plus `--yes` on prompts - out: today's output - exit `0`; `1` failure; `2` no lock, or the lock's schema is newer than this tool supports; `3` repo id missing; `4` guard tripped; `5` another run holds the lock; `130` interrupted
- `terminator init --relink <repo_id>` - re-attaches a clone to an existing private folder - exit `0`; `2` no such folder

Who may call: anyone who can run the command, with write access to the repo for commands that write.

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| 1. Package and command name, distribution | `pyproject.toml`: `name = "terminator"`, `[project.scripts] terminator = "terminator.cli:main"`, `requires-python = ">=3.10"`; install with `uv tool install git+https://github.com/jooaobrum/terminator` | a PyInstaller binary: the harness already needs Python to run the agent's evals, and a binary doubles the release work per OS (issue decision 3) |
| 2. Lock file | `.optimizer/terminator.lock`, JSON: `{"schema": 1, "version": "0.1.0", "cli": "claude", "files": [{"path": ".claude/agents/builder.md", "sha256": "...", "mode": "owned"}, {"path": ".optimizer/hints.md", "sha256": "...", "mode": "adopted"}, {"path": ".gitignore", "mode": "merged", "block": "# >>> terminator", "original": "<private>/originals/.gitignore"}, {"path": ".claude/settings.json", "mode": "merged", "entry": "hooks.Stop[terminator]", "original": "<private>/originals/settings.json"}]}`, with paths always `/`-separated. A tool reads lock `schema` N and N-1, and refuses a newer one with exit 2 | TOML or YAML: they need a parser dependency on 3.10, and JSON lets `--json` consumers read it as is |
| 3. Private folder and repo id | `$TERMINATOR_HOME` or `~/.terminator` (`%USERPROFILE%\.terminator` on Windows), then `/<repo_id>/`, where `repo_id` is `<repo folder name>-<4 hex>` as screen 03 draws (`shop-agent-3f9a`), re-drawn on a clash with another repo's `origin.json`. It is kept per clone in `.optimizer/.bin/repo-id`, which the `.gitignore` block already covers (`.optimizer/worktrees/`, `.optimizer/.bin/`), and read through the git common dir from any worktree. `TERMINATOR_HOME` must be absolute | an id hashed from the remote URL: two clones of one repo on the same machine would share data and race the ledger. An id in the committed lock does the same for every clone |
| 4. `status --json` contract | as screen 14: `{"repo": "shop-agent", "cli": "claude", "version": "0.1.0", "state": "awaiting_review", "needs_human": true, "action": "review round 3: 3 proposals", "round": 3, "max_rounds": 6, "best": "c004", "val_net_gain_total": 8, "eta_minutes": 95, "final": null}`. `state` is one of `not_set_up`, `running`, `awaiting_review`, `stalled`, `stopped`, `needs_fix`, `finished`, `done` (one per watch bar, plus before `init`). Keys are only ever added | the free-form `status` text: CI and other agents would scrape it, and it changes with the screen |
| 5. Runtime dependencies | the tool: `rich`, `questionary`, `pyyaml`. The harness scripts run in the project's Python (settled mid-build), which needs `pyyaml`, `mlflow`, `rich`, `questionary`, as the legacy launcher checked; `doctor` names the install line. Prompts fall back to numbered choices when stdin is not a TTY | the legacy set installed with the tool and the scripts run by the tool's Python: the user's agent and judges could not import their own packages there (asked mid-build; the user chose the project's Python) |
| 6. Hook and agent command strings | unchanged from legacy: `python .optimizer/scripts/ledger.py stop-event --loop-only` in `.claude/settings.json` and in both the `bash` and `powershell` fields of `.github/hooks/optimizer.json`, and `python .optimizer/scripts/<x>.py` in agents and procedures. `python` resolves to the tool's interpreter through the `.optimizer/.bin` shim on the session PATH. This keeps the scripts pinned per repo (issue decision 2) | `terminator hook stop`: it would run the globally installed version's code against a repo pinned to another version (break round H7), and it fails in every session where `terminator` is not on PATH |
| 7. Exit codes | `0` ok, `1` failure, `2` usage / no lock / conflict, `3` prerequisite missing, `4` guard tripped, `5` run lock held, `6` update not possible, `130` interrupted | a single non-zero code: CI could not tell "needs setup" from "guard tripped" |

- Nothing else in this change is hard to reverse

## Criteria

### S1: install and `init` on Claude, then `remove`, on both OSes in CI (P1)

A user installs from git, runs `terminator init --yes --cli claude` in a sample repo and runs
`terminator remove`. `git status` matches the documented list each time, on ubuntu-latest and
windows-latest.

**Acceptance Criteria**

1. WHEN the user runs the door 1 install command with `uv tool install` and then `terminator version` outside a repo THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/01_install.png`: version, Python, OS, `not inside a repo`, each agent CLI found with its version and sign-in, and `next: cd <your agent repo>; terminator init`, and exit 0
2. WHERE the platform is Windows THEN `terminator version` SHALL exit 0 from `powershell` (5.1) and from `pwsh` (7) without changing the execution policy
3. The CI workflow SHALL run S1's tests on `ubuntu-latest` and `windows-latest` on every push
4. WHEN the user runs `terminator init --yes --cli claude --run-cmd "<cmd>" --cases <file>` in a git repo THEN the system SHALL write `.optimizer/` (config, procedures, adapter template, hints, levers, licenses, scripts), `.claude/agents/` (8 agents), the Stop hook in `.claude/settings.json`, the `.gitignore` block (`.optimizer/worktrees/`, `.optimizer/.bin/`) and `.optimizer/terminator.lock`, and exit 0
5. WHEN `init` finishes THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/03_init_done.png` (each file written, the private folder, `nothing changed outside this repo and that folder`, and the `next` box with steps 1-5), and `git status --porcelain` SHALL list exactly the paths in the README's documented list, and nothing else
6. WHEN `init` adds its `.gitignore` entries THEN it SHALL put them between `# >>> terminator` and `# <<< terminator` lines, keep every other byte of the file, and save the original bytes in the private folder
   - existing `.gitignore` with no trailing newline → original bytes restored exactly by `remove`; no `.gitignore` → created, and deleted by `remove`
6a. IF `.claude/settings.json` already exists THEN `init` SHALL keep every key the user had, add only one Stop hook entry tagged `terminator`, and save the original bytes
   - existing `{"permissions": {...}, "hooks": {"Stop": [user's]}}` → both Stop hooks present; `remove` → original bytes back
7. IF an agent file with the same path already exists and `--force` is not given THEN `init` SHALL write nothing, list each conflicting path, and exit 2
8. WHEN any command starts a script THEN it SHALL set `OPTIMIZER_PRIVATE_DIR` to the door 3 folder; IF `TERMINATOR_HOME` is relative, or resolves inside the repo root or a worktree, THEN every command (the hook included) SHALL write nothing and exit 2 with `private folder must be an absolute path outside the repo`
   - `TERMINATOR_HOME=../data` → exit 2 (relative); `TERMINATOR_HOME=<repo>/data` set after `init`, then `setup` → exit 2; `TERMINATOR_HOME=/srv/t` → accepted
9. IF legacy harness files exist and there is no lock THEN `init` SHALL list them and exit 2, and WHEN `--adopt` is given THEN it SHALL record them in the lock as `adopted` and not overwrite them
10. WHEN `init` runs THEN it SHALL create the private folder `<home>/<repo_id>/` with `origin.json`, and `.optimizer/.bin/repo-id` holding the door 3 id
10a. IF the lock exists and `.optimizer/.bin/repo-id` does not THEN every command except `init --relink` SHALL exit 3, mint no id, and list each private folder whose `origin.json` names this repo root, with `terminator init --relink <id>`
    - after `git clean -fdx` → `baseline` exits 3 and lists the old folder; `init --relink <old id>` → `baseline` uses the old recorded test hash
11. IF `init` runs outside a git repo THEN it SHALL write nothing and exit 3 with `not a git repository - run: git init`
12. WHEN the user runs `terminator remove --yes` on an untouched install THEN `git status --porcelain` SHALL equal its output from before `init`
13. IF a lock-listed file was edited after `init` THEN `remove` SHALL keep it, list it under `kept (edited)`, and delete the rest
13a. WHEN `remove` meets an `adopted` file THEN it SHALL keep it and list it under `kept (yours)`
14. WHEN `remove` handles a `merged` file THEN it SHALL restore the saved original bytes if the rest of the file is unchanged since `init`, and otherwise delete only terminator's marked block; and it SHALL delete a file `init` created when nothing else is left in it
15. WHEN the user runs `terminator remove` THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/16_remove.png`: the count of files from the lock, what it keeps, and the private-folder question by selection with `No, keep it` as the default; WITH `--yes` alone it SHALL keep the private folder and print its path, and `--purge-private` deletes it

### S2: the same on Copilot (P1)

The Copilot adapter writes its own files, and `init`/`remove` pass the S1 tests for `--cli copilot` on both OSes.

**Acceptance Criteria**

16. WHEN the user runs `terminator init --yes --cli copilot ...` THEN the system SHALL write `.optimizer/`, `.github/agents/` (8 agents), `.github/hooks/optimizer.json` with the door 6 `agentStop` hook, the `.gitignore` block and the lock
16a. IF the stop-event hook runs in a session without `OPTIMIZER_SESSION=1` (a teammate's own session, or Copilot loading `.claude/settings.json`) THEN it SHALL exit 0, print nothing, and write nothing
    - no `OPTIMIZER_SESSION` → `stops.log` unchanged, exit 0; `OPTIMIZER_SESSION=1` → one line appended, exit 0
16b. The stop-event hook SHALL NOT exit 2 or print a block decision on any path, including no lock, no repo id and a broken ledger (a test feeds each and asserts the exit code is never 2)
17. WHERE the CLI is `copilot` the system SHALL meet criteria 5–15, tested by the same parametrised tests
18. The package SHALL NOT, outside `terminator/adapters/`, compare against the strings `"claude"` or `"copilot"` (a test greps the package for it)

### S3: guided `init` and `doctor` (P1)

A user with no flags is asked by selection, and every missing prerequisite explains itself.

**Acceptance Criteria**

19. WHEN the user runs `terminator init` in a TTY THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/02_init_questions.png`: the banner with `run  not set up yet`, then by selection the CLI (each found, with version and sign-in), the strong model (optimizer, builder, analyzer), the cheap model (trace summaries, scoring), how to run one case (the entry point found in `pyproject.toml`, or `I'll wire it with \`terminator setup\``), the eval cases (with the count found) and the optional command to run before each session; each detected value is the default
20. IF neither `claude` nor `copilot` is on PATH THEN `init` SHALL exit 3 and print the install command for each
21. IF stdin is not a TTY and `--yes` is not given THEN `init` SHALL exit 2 with `no TTY - pass --yes and the options`
22. WHEN the user runs `terminator doctor` on a repo with problems THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/04_doctor_problems.png`, with the fixes for the problems named on its `checks` lines, each failure with its one-line fix, and the `next` box holding the single most important fix, and exit 3 if any check failed. WHEN every check passes THEN it SHALL show the screen in `.specs/features/productize-cli/captures/05_doctor_green.png` with `next: terminator run (and terminator watch in a second terminal)`. The checks are those in screen 04 (Python packages, git repository, working tree committed, the CLI, signed in, agents 8 of 8, models set in the agent files, stop hook, private folder outside the repo, cases, adapter wired, architecture document, hints.md, baseline, protected files unchanged), plus: CLI not installed, CLI not signed in, not a git repo, cases file missing, hook missing or not the door 6 command, repo id missing, `TERMINATOR_HOME` relative or inside the repo, lock schema newer than the tool
23. WHEN `doctor` runs on Windows and on Ubuntu with the same broken repo THEN it SHALL print the same problem lines (the fixes may name OS-specific commands)
24. The sign-in check SHALL use only read-only CLI calls and SHALL NOT write to the CLI's home folder (criterion 36's test covers it)
24a. IF the CLI is Copilot THEN the doctor screen SHALL name `.github/agents` and `.github/hooks/optimizer.json` in its checks, and the model-placeholder fix SHALL name the selected CLI's own model command (issue UI defect 1: `ids: /model in copilot` shown on Claude)
24b. WHILE the repo is not set up the doctor banner SHALL show `not set up yet` and the CLI in use instead of `run round N` (issue UI defect 5); every banner SHALL say `<CLI name> CLI`, never `edition`
25. IF the repo holds legacy private data (test/val/guard files or `traces.db` under the repo) THEN `doctor` SHALL report each path and the fix `move it to <private folder> and delete it from the repo`

### S4: the loop on the shared core, piloted with stand-in CLIs on both OSes (P1)

`setup`, `baseline`, `run`, `watch`, `final`, `logs`, `smoke` and `pilot` run through `core.loop` and the adapters, and the full pilot passes on the CI matrix with Python stand-ins.

**Acceptance Criteria**

26a. WHEN `core.loop` creates a round's worktree THEN it SHALL copy every lock-listed harness file from the main checkout into it before the session starts, so a session works the same whether the harness files are committed or not
26b. WHEN a command or the hook runs inside a round's worktree THEN it SHALL resolve the same repo id and private folder as the main checkout
26c. WHEN the user runs `terminator baseline` THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/06_baseline.png`: cases × runs at a commit, a progress bar with runs, minutes and cost, then labels, splits, the promotion threshold, the frozen test hash and `next: terminator run   and in another terminal:  terminator watch`
26. The pilot with Python stand-ins for `claude` and `copilot` SHALL pass every check the legacy pilot had (34 or more, from `legacy/claude-code/.optimizer/scripts/pilot.py`), on `ubuntu-latest` and `windows-latest`, for each CLI: four CI jobs on every push
27. IF a second `run`, `baseline` or `pilot` starts while one holds the run lock THEN it SHALL exit 5 and print the holding PID; IF the holding PID is dead THEN it SHALL take the lock over
28. WHEN the user presses Ctrl+C during `run` THEN the system SHALL set `loop.json` state to `stopped`, leave no worktree locked, and exit 130; WHEN `run` starts again THEN it SHALL resume from the ledger without repeating a recorded round
29. WHILE proposals wait for review the system SHALL show the screen in `.specs/features/productize-cli/captures/08_watch_your_turn.png`, with the yellow `YOUR TURN` bar naming the round, the proposal count and `answer in the terminal running terminator run`; the review is S5
30. WHERE `env_setup` is set THEN the system SHALL run it before each session in the user's shell with the user's profile loaded (`powershell -NoLogo -Command` on Windows, or `pwsh` when that is the shell found; `bash -i -c` on Linux), capture the environment it produces, and start the session with that environment; IF it exits non-zero THEN the session SHALL NOT start and the run SHALL stop with exit 3 naming the step
    - `setUv` defined in the PowerShell `$PROFILE` → the session sees `UV_INDEX_URL`; `setUv` defined in Ubuntu's stock `~/.bashrc` → the session sees `UV_INDEX_URL`; an undefined function → exit 3
31. IF a build step changes the hash of a protected file, or of a lock-listed file in the main checkout or the worktree, THEN `core.guard` SHALL reject the candidate with reason `protected file changed: <path>`, and the ledger SHALL record the rejection
32. The adapter's session command SHALL deny edits to every protected path on both CLIs (a unit test asserts the flags; the real-CLI check in S7 asserts the block)
33. IF the test set's hash differs from the one recorded at `setup` THEN `baseline` and `run` SHALL exit 4 with `test set changed`
34. WHEN any `setup`, `baseline`, `run` or `pilot` finishes THEN `git status --porcelain --ignored` SHALL list no val, guard or test data and no `traces.db` inside the repo (pilot check)
    - "val, guard or test data": a file the harness wrote that holds a held-out case's question; the user's own dataset (`data.cases_file`) is theirs and stays where they keep it
35. IF a research query contains any 8-word run of case text THEN `core.leak` SHALL block the query and log `leak blocked` (a test feeds it a query built from a case)
36. WHEN `init`, `setup`, `baseline`, `run` and `remove` run THEN terminator's own code SHALL NOT create or change anything in the user's home outside the private folder. A test SHALL run them with stand-ins and `HOME`/`USERPROFILE` pointing at a sandbox, and assert this
37. The system SHALL NOT run `git push` on any code path, and each session SHALL start with the credential-stripped env and the per-session git config from `## Must never`
    - a stand-in session that runs `git push`, `git -C . push` and `python -c "subprocess.run(['git','push'])"` against a local bare remote → all three fail and the remote is unchanged
38. The system SHALL work with paths that contain spaces and with non-ASCII case text: the pilot SHALL run in a folder named `my agent ação` on both OSes, and output SHALL be UTF-8 on PS 5.1

### S5: watch, review and final screens, the same on both OSes (P1)

The user always knows where the run is and decides by selection, on Windows and Ubuntu alike.

**Acceptance Criteria**

51. WHILE the loop is alive and needs nothing the system SHALL show the screen in `.specs/features/productize-cli/captures/07_watch_running.png`: the header (round of max, phase badge, mode, latest agent and script, propose and build steps), the green `RUNNING` bar with `nothing needed from you`, the next decision and time left, then the progress, run, scoreboard, candidates and decision journal panels, and the heartbeat footer
52. The `watch` bar SHALL show exactly one of the 7 statuses with its action, as the issue's table gives them: RUNNING (green), YOUR TURN (yellow), STALLED? (red), STOPPED (red), NEEDS A FIX (red), FINISHED (cyan), DONE (green)
53. IF the loop's heartbeat is older than 40 s THEN `watch` SHALL show STOPPED with `terminator run (continues from the ledger)`, never RUNNING
    - heartbeat 39 s old → RUNNING; 41 s → STOPPED
54. WHILE the heartbeat is fresh and no agent activity has been seen for 5 min, `watch` SHALL show STALLED? with `terminator logs; Ctrl+C, then terminator run resumes`
    - 4 min 59 s idle → RUNNING; 5 min 1 s → STALLED?
55. IF a protected file's hash changed THEN `watch` SHALL show NEEDS A FIX with `restore them, or ledger.py rehash if you changed them`
56. WHEN the loop stops on max rounds or no progress THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/11_watch_finished.png`: the cyan `FINISHED` bar with best, changes kept, train fixed, val gain, why it stopped, and `next: terminator final`
57. WHEN the user runs `terminator final` THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/12_final.png` (test and guard counts, test pass rate before → after, guidelines, guard, the verdict, the `optimizer/<best>` branch and its diff command), and THEN `watch` SHALL show the screen in `.specs/features/productize-cli/captures/13_watch_done.png` with the header badge `DONE`, not `FINISHED` (issue UI defect 3)
58. WHEN proposals wait for review THEN the `run` terminal SHALL show the screen in `.specs/features/productize-cli/captures/09_review_select.png`: each proposal with lever, category, targets, root cause, lessons, source, hypothesis and expected benefit, then `Approve which proposals?` with every proposal ticked; Space toggles, `a` toggles all, `i` inverts, Enter confirms
    - Enter alone → every proposal approved, one keypress
59. WHEN the user leaves a proposal unticked and confirms THEN the system SHALL show the screen in `.specs/features/productize-cli/captures/10_review_reason.png` with `Why reject <id>?` by selection (`wrong root cause`, `too wide for now`, `already tried`, `risky change`, `other (type it)`), then the optional notes for the builder and new ideas; the journal records the reason as `"too wide for now"`
60. The system SHALL use the arrow keys and Enter, with no typed ids, for every decision: review, `init` choices and `remove` confirmations
61. The status bar SHALL keep its status and action on the first line at 110 columns (issue UI defect 4), and counts SHALL agree in number (`1 changed file`, `2 changed files`, issue UI defect 2)
62. WHERE the console cannot encode the logo, box drawing or ✓/✗/◉ marks THEN the system SHALL render ASCII marks (`v`, `x`, `*`, `+-|`) instead of garbled characters; Windows Terminal and the classic PowerShell console with UTF-8 SHALL show the Unicode marks
63. The system SHALL have one rendering snapshot test per screen in `captures/` and per watch status, run in CI on Ubuntu and Windows, for both CLIs; snapshots SHALL differ between the four combinations only in paths, the CLI name and the shell prompt
64. The review SHALL be tested driven by keys in a pseudo-terminal (Space, Enter, arrows) on Ubuntu and Windows, as on screens 09-10
65. WHEN each command ends THEN it SHALL print one `next:` step, a command or `nothing needed`, as the screens show

### S6: unattended runs and `status --json` (P2)

CI or another agent can drive the harness with no prompts.

**Acceptance Criteria**

39. WHEN `terminator init --yes ...` and `terminator run --yes` run with stdin closed THEN neither SHALL prompt, and a decision that needs a person SHALL leave the state `awaiting_review` and exit 0
40. WHEN the user runs `terminator status --json` THEN the system SHALL print the screen in `.specs/features/productize-cli/captures/14_status_json.png`: exactly one JSON object with the door 4 keys, where `state` names the same status `watch` shows, `needs_human` is `true` only for `awaiting_review` and `needs_fix`, and `action` is the text of that status's action

### S7: `version`, `upgrade` and `update` (P2)

A user moves to a new version and keeps their edits.

**Acceptance Criteria**

41. WHEN the user runs `terminator upgrade` THEN every lock-listed file whose hash still matches SHALL be replaced with the installed version, the lock's `version` and hashes and the protected-file hashes SHALL be updated, and the system SHALL show the screen in `.specs/features/productize-cli/captures/15_upgrade.png` (`harness <old> → <new>`, updated count, kept list with `(you edited them)`, `next: terminator doctor`)
42. IF a lock-listed file was edited THEN `upgrade` SHALL keep it, write the new version beside it as `<name>.terminator-new`, and list it under `kept (edited)`
    - edited `hints.md` → kept, `hints.md.terminator-new` written; untouched `proposer.md` → replaced
42a. WHEN `upgrade` meets an `adopted` file THEN it SHALL keep it and write `<name>.terminator-new` beside it
43. WHEN a repo set up with version N is upgraded to N+1 THEN `terminator pilot` SHALL pass (a test installs N from a git tag, inits, then upgrades)
43a. WHILE the tool is N+1 and the repo's lock is N with a supported schema, `terminator run` SHALL run and print `upgrade available` once; IF the lock's schema is newer than the tool supports THEN every command SHALL exit 2 with `this repo needs terminator >= <version>`
44. WHEN the user runs `terminator version` in a repo THEN it SHALL print the tool version, the repo's harness version from the lock and the CLI, and SHALL print `upgrade available` when they differ
45. WHEN the user runs `terminator update` THEN it SHALL detect `uv tool`, `pipx` or `pip` from the install location and run that tool's upgrade from the git URL; WHERE the platform is Windows it SHALL start the upgrade as a detached process that waits for this process to exit, and log the result to `<home>/update.log`; IF a run holds the run lock THEN it SHALL exit 5; IF no installer is recognised THEN it SHALL exit 6 and print the command to run
    - the Windows CI job runs `terminator update` from a local tag N to N+1, then `terminator version` → N+1

### S8: real CLIs, README and support table (P2)

What is claimed is what ran.

**Acceptance Criteria**

46. WHEN the owner runs `terminator smoke --real` (built from the legacy smoke in `agent_loop.py:209`) THEN the system SHALL, on a signed-in machine, check that the CLI accepts the session command, loads the 8 agents, runs the stop hook, blocks an edit to a protected file, fails a `git push` from the session, and leaves the hashes of the CLI's settings and sign-in files unchanged, and SHALL exit 1 naming the check that failed
47. WHERE CI secrets for a CLI are present THEN an optional CI job SHALL run `smoke --real` for that CLI on both OSes
48. The README SHALL have a quick start per OS, the commands reference, how to remove it, the documented file list (criterion 5), and a support table whose rows are only the combinations with a passing run (stand-in CI, real smoke, real signed-in round), each linked to its run
49. The owner SHALL run one full real round per combination (4 in total) on a sample agent and attach the ledger and `watch` output to issue #1. This is owner-run and gates the README's "supported" column, not the merge
50. The owner SHALL do a timed walkthrough from a fresh machine to a recorded baseline, following only the README, on Windows and Ubuntu, with ≤ 15 minutes as the target. This is owner-run and recorded on issue #1
66. WHEN the work is delivered THEN the images in `docs/ui/` SHALL be replaced with captures from real runs on Windows and Ubuntu; captures needing a signed-in CLI are owner-run, as in criterion 49
67. WHEN `terminator` runs with no command in a set-up repo from a terminal, or as `terminator agent` / `terminator setup` THEN it SHALL open the repo's agent CLI interactively in the repo root with the shipped `.optimizer/procedures/operator.md` as its first instruction (check with `terminator doctor --json`, fix, ask the person, and when nothing fails ask which step to run), with `git push` denied where the CLI version offers it, and SHALL return the session's exit code (owner request after delivery: "stay inside the harness")
68. WHEN `terminator doctor --json` runs THEN it SHALL print one JSON list of `{status, item, detail, fix}`: the tool's own rows, then the pinned doctor's rows when the project's Python can run it; exit 0 when nothing fails, else 3
69. WHEN a loop command is started from inside an interactive Claude Code session THEN its agent sessions SHALL start without the variables that mark a nested session

## Out of scope

| Excluded | Why |
| --- | --- |
| macOS support | issue: "it may work, but it is not tested or claimed" |
| Other agent CLIs (Codex, Gemini, ...) | issue; AD-001 keeps the door open |
| A PyPI release, public branding, and the name check | issue decision 1: a check before any public release, not this build |
| Changes to the harness method (gates, scoring, review rules) | issue; the scripts are ported unchanged |
| Moving legacy in-repo private data automatically | it moves user data. `doctor` reports it instead (criterion 25) |
| Keeping the bash/`.ps1`/`.cmd` launchers | Q5: "ok" to drop them |
| Running real signed-in rounds from this cloud session | no account here; criteria 49–50 are the owner's |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Where the legacy code comes from | `legacy/claude-code/` and `legacy/copilot/` on `main` | Q1: "yes its there" | y |
| How the real hook/deny behavior is verified before go-live | as much as possible with stand-ins in CI on both OSes, then the owner runs `smoke --real` (criterion 46) on Windows and Ubuntu, and the plan is amended if it disagrees | Q2: "test as much as possible in a simulated env first, but yes run a smoke" | y |
| Claude Code on Windows with no Git Bash | support it if Claude Code runs natively; if it needs Git for Windows, the README says so and the support table marks Claude-on-Windows "needs Git for Windows" | Q3: "ok" | y |
| Where Claude's Stop hook lives | in `.claude/settings.json` as screen 03 draws it, gated by `OPTIMIZER_SESSION=1` (the legacy gate); the alternative was per-session `--settings`, a departure from screens 03-05 | Q8: "ok" | y |
| Sample data at hand-over | the snapshot tests carry a `shop-agent` fixture (60 cases, 3 rounds) that reproduces every captured state; it is test data, not shipped in the package | user: "Accept others" (Q10) | y |
| What "never changes the CLIs' global settings" covers | terminator's own writes, plus the CLI's settings and sign-in files (checked by hash in `smoke --real`); the CLIs' own session bookkeeping (`~/.claude.json` project entries, caches) is accepted | user: "Accept others" (Q9) | y |
| Legacy launchers | dropped | Q5: "ok" | y |
| Private folder location on Windows | `%USERPROFILE%\.terminator`, overridable by `TERMINATOR_HOME` | user: "Accept others" | y |
| Harness files in git | `.optimizer/` (minus runtime paths), the agents, hooks and the lock are committed; `.optimizer/.bin/` (repo id, python shim) and `.optimizer/worktrees/` are git-ignored | Q7: "yes" | y |

**Open questions:** QV - the five `assumed` rows in `## External behavior` (agent and hook loading on both CLIs, deny rules, Claude Code on Windows without Git Bash, replacing a running `.exe` on Windows) - `blocks go-live`, not the build: per Q2 they are tested with stand-ins and Windows CI first, then by the owner's `smoke --real` (criterion 46); the support table claims nothing until they pass (criterion 48).

## Answers

- Q1 legacy code: "yes its there" - External behavior (legacy row), Changes underneath (shared code rows), criteria 18, 26, 46
- Q2 real hook and deny verification: "test as much as possible in a simulated env first, but yes run a smoke" - criteria 26, 32, 46, 47; Assumptions
- Q3 Claude Code on Windows without Git Bash: "ok" - criterion 48; Assumptions
- Q4 merging an existing `.claude/settings.json`: "Accept others" - criteria 6a, 14
- Q5 drop the legacy launchers: "ok" - Changes underneath; Assumptions
- Q6 what must never happen: "idk" - `## Must never` keeps the 12 rows proposed, each with its mechanism and criterion; no row added or dropped
- Q7 commit the harness files and the lock: "yes" - criterion 5; Assumptions
- Q8 keep the gated hook in `.claude/settings.json`: "ok" - criteria 4, 16a, 16b; door 6; Assumptions
- Q9 scope of "never changes the CLIs' global settings": "Accept others" - criteria 36, 46; Assumptions
- Q10 `shop-agent` fixture for the snapshot tests: "Accept others" - criterion 63; Assumptions

## Differences from the source

| Source shows | Product shows | Confirmed |
| --- | --- | --- |
| doctor fix `ids: /model in copilot` on Claude (screen 04) | the selected CLI's own model command | y - AD-004 |
| `1 changed files` (screen 04) | `1 changed file` | y - AD-004 |
| header badge `FINISHED` on DONE (screen 13) | `DONE` | y - AD-004 |
| criterion 43: a test installs version N from a git tag | no release before 0.1.0 exists, so the test makes the repo look set up by an older version (lock version, older and dropped files) and upgrades it; once a tag exists, it can install it. After review: the Windows CI step sets up a repo with the installed N, updates the tool to N+1 from a git tag, and upgrades that repo (the changed procedure is replaced, `version` shows harness N+1); the pilot after an upgrade still runs on the made-to-look-older repo | n - at review |
| status bar wrapping its action onto line 2 at 110 columns (screens 07, 08, 11, 13) | status and action on the first line | y - AD-004 |
| doctor banner `run round 3 ... doctor` and `Claude Code edition` (screens 04, 05) | `not set up yet` before init, and `<CLI> CLI` | y - AD-004 |
| the pilot clone next to the repo (`<repo>-optimizer-pilot`, `<repo>-optimizer-pilot-private`) | under the private folder (`<private>/pilot/`) | n - S4, follows door 3 |

## Sources

- GitHub issue #1, "Productize terminator: one CLI for Windows + Ubuntu, Claude Code or Copilot, installed with one command" - binding - settles scope, commands, files `init` writes, decisions 1–4, business criteria 1–16, the 7 watch statuses, the UI defects and the acceptance tests (re-read 2026-12-12, updated 11:38 UTC)
- branch `docs/issue-1-ui-flow` at `bdeb298`, `docs/ui/`, copied 2026-12-12 - binding - the journey screen by screen:
- ![01 install](captures/01_install.png) - binding - install and `version` (mockup)
- ![02 init questions](captures/02_init_questions.png) - binding - `init` by selection (mockup)
- ![03 init done](captures/03_init_done.png) - binding - what `init` wrote, and next steps (mockup)
- ![04 doctor problems](captures/04_doctor_problems.png) - binding - doctor with problems (real)
- ![05 doctor green](captures/05_doctor_green.png) - binding - doctor all green (real)
- ![06 baseline](captures/06_baseline.png) - binding - baseline output (mockup of real output)
- ![07 watch running](captures/07_watch_running.png) - binding - RUNNING (real)
- ![08 watch your turn](captures/08_watch_your_turn.png) - binding - YOUR TURN (real)
- ![09 review select](captures/09_review_select.png) - binding - review by selection (real)
- ![10 review reason](captures/10_review_reason.png) - binding - reject reason by selection (real)
- ![11 watch finished](captures/11_watch_finished.png) - binding - FINISHED (real)
- ![12 final](captures/12_final.png) - binding - `final` output (mockup of real output)
- ![13 watch done](captures/13_watch_done.png) - binding - DONE (real)
- ![14 status json](captures/14_status_json.png) - binding - `status --json` (mockup)
- ![15 upgrade](captures/15_upgrade.png) - binding - `upgrade` (mockup)
- ![16 remove](captures/16_remove.png) - binding - `remove` (mockup)
- NVIDIA NeMo Agent Experimenter, LangWatch Better Agents CLI, Rush - non-binding - user: "the original inspiration for the loop" (issue, References) - inform guided `init`, a single home folder, adapters, `--json`
