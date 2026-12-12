# Project state

## Decisions

| ID | Decision | Rationale | Status | Date |
| --- | --- | --- | --- | --- |
| AD-001 | terminator is one Python package with one shared core and one adapter per agent CLI (`claude`, `copilot`); nothing outside an adapter branches on the CLI name | issue #1: "One small adapter per CLI ... Everything else is shared code" and "the adapter design should make them possible later" | active | 2026-12-12 |
| AD-002 | terminator writes only inside the target repo and its private folder; it never writes to the CLIs' home folders (`~/.claude`, `~/.copilot`) or their sign-in | issue #1: "It never changes the CLIs' sign-in or global settings" | active | 2026-12-12 |
| AD-003 | No shell scripts on the run path: every launcher, hook and helper is Python, started through the installed `terminator` command | issue #1: the target Windows user "has PowerShell only: no Git Bash, no WSL" | active | 2026-12-12 |
| AD-004 | The five UI defects in issue #1 are fixed, departing from screens 04, 05, 07, 08, 11 and 13 as they are drawn | issue #1, "UI defects found while capturing (to fix in this issue)": wrong CLI in the model fix, `1 changed files`, FINISHED badge on DONE, bar wrapping at 110 columns, doctor banner before init | active | 2026-12-12 |
| AD-005 | The harness files shipped to repos live in `src/terminator/payload/`, stored without leading dots (`optimizer/`, `claude/`, `github/`, `dot-gitignore`) and mapped back at `init`; agent models are `STRONG_MODEL_ID` / `CHEAP_MODEL_ID` placeholders in both CLIs' agents, filled from the adapter's defaults or the user's choice. `legacy/` is a frozen snapshot, not edited | packaging tools skip dot-files; one placeholder scheme keeps the two CLIs' agents the same file but for their folder | active | 2026-12-12 |
| AD-006 | The harness scripts run in the user's project Python (`runtime.python` in `.optimizer/config.yaml`, detected at init); the installed tool itself depends only on `rich`, `questionary`, `pyyaml`. CLI-specific code that the scripts need lives in the pinned `.optimizer/scripts/runtimes.py`, the session-side half of the adapters, and reads `cli` from `config.yaml` instead of guessing from folders | user, mid-build: "Your project's Python"; the scripts cannot import the tool's package from the project's interpreter | active | 2026-12-12 |
