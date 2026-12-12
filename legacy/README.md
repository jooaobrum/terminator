# legacy

The two editions of terminator as they were before the productization (issue #1). Each folder is a complete package and is copied as-is into an agent repo, hidden folders included.

| Folder | Agent CLI | Agents and hooks | Install guide |
|---|---|---|---|
| `claude-code/` | Claude Code CLI | `.claude/agents/`, `.claude/settings.json` (Stop hook) | `claude-code/INSTALL.txt` |
| `copilot/` | GitHub Copilot CLI | `.github/agents/`, `.github/hooks/optimizer.json` (agentStop hook) | `copilot/INSTALL.txt` |

Both editions share the same `.optimizer/` folder (scripts, procedures, config) and the same launchers: `terminator` (bash), `terminator.ps1` and `terminator.cmd` (Windows PowerShell). The full guide is `README.md` in each folder.

Status at the time of the snapshot:
- Full pilot passes with stand-in CLIs for both editions on Linux (34 checks).
- The real Claude Code CLI 2.1.346 and Copilot CLI 1.0.125 accepted the session commands. They have not yet been tested with a signed-in account.
- Not yet tested on Windows/PowerShell.

The installable `terminator` CLI that replaces these editions is specified in issue #1.
