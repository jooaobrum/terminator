"""Stand-in for the Claude Code CLI: the read-only queries terminator makes, and scripted sessions (agent.py)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("2.1.346 (Claude Code)")
elif args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True}))
elif args[:1] == ["--help"]:
    print("Usage: claude [options] --agent <agent> --permission-mode dontAsk --disallowedTools --output-format stream-json"
          " --forward-subagent-text --add-dir")
elif args[:1] == ["-p"] or (args and not args[0].startswith("-")):
    import agent

    sys.exit(agent.session("claude", args[1] if args[0] == "-p" else args[0]))
else:
    print(f"claude stand-in: unsupported {args}", file=sys.stderr)
    sys.exit(2)
