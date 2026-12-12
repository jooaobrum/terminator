"""Turn Claude Code's stream-json output into a readable session log, live.

    claude -p "..." --output-format stream-json --verbose | python .optimizer/scripts/agent_log.py \
        --log .optimizer/ledger/sessions/round1_propose_try0.log --usage .optimizer/ledger/sessions/round1_propose_try0.usage.json

Each line says which agent acted ([optimizer], [builder], ...) and what it did: a shell command with the
first lines of its output, a file it read or edited, a subagent it called, or its text. The last line
gives turns, duration and cost; the same numbers go to the --usage file (watch.py sums the costs).
Lines that are not JSON are copied as they are.
"""
import argparse
import json
import sys

def describe_tool(name: str, data: dict) -> str:
    if name == "Bash":
        return "$ " + " ".join(str(data.get("command", "")).split())[:300]
    if name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        return f"{name.lower()} {data.get('file_path') or data.get('notebook_path', '')}"
    if name in ("Glob", "Grep"):
        return f"{name.lower()} {data.get('pattern', '')} {data.get('path', '')}".rstrip()
    if name in ("WebSearch", "WebFetch"):
        return f"{name.lower()} {data.get('query') or data.get('url', '')}"
    return f"{name} {json.dumps(data, ensure_ascii=False)[:200]}"


def follow(lines, log_path, usage_path, result_lines: int = 12) -> None:
    """Read Claude Code stream-json lines, print a readable line for each event and append it to log_path."""
    subagent_of = {}  # tool_use_id of an Agent/Task call -> subagent name
    log = open(log_path, "a", encoding="utf-8")

    def emit(text: str) -> None:
        print(text, flush=True)
        log.write(text + "\n")
        log.flush()

    def who(event: dict) -> str:
        return subagent_of.get(event.get("parent_tool_use_id"), "optimizer")

    for raw in lines:
        raw = raw.rstrip("\n")
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            event = None
        if not isinstance(event, dict):  # plain text, or a bare number / list a command printed on stderr
            if raw.strip():
                emit(raw)
            continue
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            emit(f">>> session {event.get('session_id', '')[:8]} model {event.get('model', '?')}")
        elif kind == "assistant":
            for block in event.get("message", {}).get("content", []):
                if block.get("type") == "text" and block.get("text", "").strip():
                    first = block["text"].strip().splitlines()
                    emit(f"[{who(event)}] {first[0][:300]}" + (" …" if len(first) > 1 else ""))
                elif block.get("type") == "tool_use":
                    data = block.get("input", {})
                    if block.get("name") in ("Agent", "Task"):
                        sub = data.get("subagent_type", "subagent")
                        subagent_of[block.get("id")] = sub
                        emit(f"[{who(event)}] -> {sub}: {data.get('description', '')}")
                    else:
                        emit(f"[{who(event)}] {describe_tool(block.get('name', ''), data)}")
        elif kind == "user":
            for block in event.get("message", {}).get("content", []) if isinstance(event.get("message", {}).get("content"), list) else []:
                if block.get("type") != "tool_result":
                    continue
                if block.get("tool_use_id") in subagent_of:
                    emit(f"[{subagent_of[block['tool_use_id']]}] done")
                    continue
                content = block.get("content")
                text = content if isinstance(content, str) else "\n".join(
                    c.get("text", "") for c in (content or []) if isinstance(c, dict))
                lines = [l for l in text.splitlines() if l.strip()]
                for line in lines[: result_lines]:
                    emit("    " + line[:200])
                if len(lines) > result_lines:
                    emit(f"    … {len(lines) - result_lines} more lines")
                if block.get("is_error") and not lines:
                    emit("    (error)")
        elif kind == "result" and event.get("parent_tool_use_id"):  # a helper agent finished, not the session
            emit(f"[{who(event)}] finished ({event.get('num_turns', '?')} turns, {round((event.get('duration_ms') or 0) / 1000)} s)")
        elif kind == "result":
            usage = {"cost_usd": event.get("total_cost_usd"), "turns": event.get("num_turns"),
                     "duration_s": round((event.get("duration_ms") or 0) / 1000), "result": event.get("subtype"),
                     "usage": event.get("usage")}
            with open(usage_path, "w", encoding="utf-8") as f:
                json.dump(usage, f, indent=1)
            cost = f"${usage['cost_usd']:.2f}" if isinstance(usage["cost_usd"], (int, float)) else "cost n/a"
            emit(f"<<< {usage['result']}: {usage['turns']} turns, {usage['duration_s']} s, {cost}")
    log.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", required=True)
    parser.add_argument("--usage", required=True)
    parser.add_argument("--result-lines", type=int, default=12, help="lines of each command's output to keep")
    args = parser.parse_args()
    follow(sys.stdin, args.log, args.usage, args.result_lines)
