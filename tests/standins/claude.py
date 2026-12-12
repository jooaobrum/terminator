"""Stand-in for the Claude Code CLI: answers the read-only queries terminator makes. Extended for sessions in S4."""
import json
import sys

args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("2.1.346 (Claude Code)")
elif args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True}))
elif args[:1] == ["--help"]:
    print("Usage: claude [options] --agent <agent> --permission-mode dontAsk --disallowedTools --output-format stream-json")
else:
    print(f"claude stand-in: unsupported {args}", file=sys.stderr)
    sys.exit(2)
