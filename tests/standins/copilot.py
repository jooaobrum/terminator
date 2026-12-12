"""Stand-in for the GitHub Copilot CLI: the read-only queries terminator makes, and scripted sessions (agent.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("GitHub Copilot CLI 1.0.125.")
elif args[:1] == ["--help"]:
    print("Usage: copilot --agent <agent> --allow-all-tools --deny-tool --trust-folder --no-ask-user"
          " --usage-output-file --allow-all-urls --add-dir")
elif args[:1] in (["-p"], ["-i"]):
    import agent

    sys.exit(agent.session("copilot", args[1]))
else:
    print(f"copilot stand-in: unsupported {args}", file=sys.stderr)
    sys.exit(2)
