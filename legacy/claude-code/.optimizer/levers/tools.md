<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/levers/tools.md.
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: examples rewritten for LangChain 1.x / LangGraph. -->

> Expose or repair a capability that the agent may invoke while reasoning. Covers: `add_tool`, `edit_tool`, `remove_tool`.

# Lever: Tools

## Why pull this lever?

Pull this lever when the behavior can be encoded as code but should not run every time. A tool
gives the LLM a capability and nudges it to use it when relevant. It can query a database,
call a service, read files, or do a local calculation.

A tool both implements an operation and advertises it in the model's action space (its name,
description and argument schema). The LLM still chooses whether, when and with which
arguments to call it.

## Choose the subtype

| Situation | Change type |
| --- | --- |
| The agent lacks a callable capability it may need during reasoning | `add_tool` |
| An existing tool has the wrong signature, description, argument schema, input, output, permission, scope, retry or failure contract | `edit_tool` |
| A tool is unused, redundant, misleading, or its result is consistently ignored | `remove_tool` |

## Approach: add an agent-callable capability

An `add_tool` change adds one cohesive capability. It may span several related tools and
helpers with shared state. Keep it scoped to the diagnosed capability. Give it a narrow typed
boundary, bounded permissions and a useful error result, and register it in the `tools=[...]`
of the agent that must call it. Do not call it unconditionally from Python: that is `topology`.

### Positive example: invite schema exploration when relevant

Evidence: the agent writes wrong joins because it cannot see table relationships. Give it a
bounded, read-only capability to discover schemas and test queries; the choice of what to
inspect and how to join stays with the model.

```python
from langchain.tools import tool

MAX_ROWS = 50

@tool
def list_tables() -> list[str]:
    """List the tables you can query. Call this when you are unsure which table holds a field."""
    return db.list_tables()

@tool
def describe_table(table: str) -> dict:
    """Columns, types and foreign keys of one table. Call before joining tables you have not inspected."""
    if table not in db.list_tables():
        return {"error": f"unknown table '{table}'", "known_tables": db.list_tables()}
    return db.describe_table(table)

@tool
def run_readonly_sql(query: str) -> dict:
    """Run a read-only SELECT and return at most 50 rows. Use it to test a join before answering."""
    if not query.lstrip().lower().startswith("select"):
        return {"error": "only SELECT queries are allowed"}
    rows = db.run_readonly(query, limit=MAX_ROWS + 1)
    return {"rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}

agent = create_agent(model, tools=[*existing_tools, list_tables, describe_table, run_readonly_sql],
                     system_prompt=SYSTEM_PROMPT)
```

Errors come back as results the model can act on, not as exceptions that end the run. Test the
tools on synthetic fixtures (unknown table, non-SELECT query, truncation), and check in a
trace that the agent can actually call them.

A weak repair adds "inspect the schema carefully" to the prompt, or returns unbounded dumps.
Another builds a speculative analysis framework unrelated to the observed failures.

### Negative example: offer a mandatory calculation as an optional tool

```python
@tool
def to_utc_range(local_start: str, local_end: str, tz: str) -> dict:
    """Convert a local date range to UTC. Call this before querying dates."""
    ...
```

If every question with a date must be converted, an optional tool does not guarantee the call:
the model will sometimes skip it. Because the conversion is always needed, run it from the
workflow (a graph node or middleware) and pass the UTC range to the agent: `topology`.

Choose by who decides to call it. If the LLM decides from the request, it is a tool, even for a
local calculation. If Python knows when it must run, it is `topology`. Keyword checks on the
request are not "Python knowing": if deciding requires interpreting the request, it is a tool.

## Approach: repair a tool contract

Use `edit_tool` when the operation is right but the tool is hard to discover or invoke, or its
implementation is wrong. Change its name, docstring (the description the model reads),
argument schema or registration when those keep the model from recognizing and calling it.
Also repair truncated inputs, unusable outputs, excessive permissions and failure handling. A
correct function that is not registered on the agent that needs it, or whose description is
ambiguous, is still a broken tool.

```python
from typing import Annotated
from pydantic import Field

@tool
def query_events(
    start_utc: Annotated[str, Field(description="ISO 8601 UTC, e.g. 2026-11-03T00:00:00Z")],
    end_utc: Annotated[str, Field(description="ISO 8601 UTC, exclusive")],
) -> dict:
    """Events between two UTC instants. Dates in the warehouse are UTC; convert local times first."""
    ...
```

Return the best available result instead of failing on recoverable errors. If Python must
guarantee the call, wire it under `topology` instead.

## Approach: remove a harmful capability

Use `remove_tool` when several traces show no productive calls, ignored results, a duplicate
capability or misleading output. Remove its registration and every prompt reference, so the
model is not offered a dead affordance.

## Do not pull it when

- Python can determine exactly when the operation must run → `topology`.
- The operation is mandatory on every pass → `topology`.
- The tool returns the right result but the step misinterprets it → `prompts`.
- The missing item is non-codable reusable guidance → `context`.

## Evidence of success

Traces show the tool registered on the right agent, called only when relevant, within bounded
permissions, returning a typed usable result, and degrading gracefully when its dependency fails.
