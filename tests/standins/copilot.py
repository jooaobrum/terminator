"""Stand-in for the GitHub Copilot CLI: answers the read-only queries terminator makes. Extended for sessions in S4."""
import sys

args = sys.argv[1:]
if args[:1] == ["--version"]:
    print("GitHub Copilot CLI 1.0.125.")
elif args[:1] == ["--help"]:
    print("Usage: copilot --agent <agent> --allow-all-tools --deny-tool --trust-folder --no-ask-user")
else:
    print(f"copilot stand-in: unsupported {args}", file=sys.stderr)
    sys.exit(2)
