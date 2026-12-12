<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/architecture.md
     (generated from src/experimenter/experimenter/components/coder.py).
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: shortened; NOOA examples removed; LangChain / LangGraph / Deep Agents notes kept; paths adapted to this harness. -->

# Architecture document format (`.optimizer/architecture.md`)

A factual snapshot of the agent's components, as a Mermaid flowchart plus source-backed types and
prompts. The proposer reasons on it (graph-level changes), the builder updates it, lessons cite its
node ids. It is a mental model of what the agent can do and how components relate, not a code transcript.

## Components

| Concept | What it is | LangChain / LangGraph |
| --- | --- | --- |
| Agent | the LLM loop with its system prompt, model and tools | `create_agent(...)`, `create_deep_agent(...)` |
| Method | deterministic callable (no LLM): a tool, a graph node, a helper the graph calls | `@tool` functions, plain node functions |
| Stochastic method | a callable that calls an LLM | an LLM node, a tool that calls a model, `with_structured_output` steps |
| Subagent | another agent the main one delegates to, with its own context | Deep Agents `subagents=[...]`, an agent wrapped as a tool or node |
| Skills / context | knowledge loaded always (system prompt, AGENTS.md) or on demand (skills) | `system_prompt`, `@dynamic_prompt`, Deep Agents `skills` |
| Middleware | code-enforced hooks around model or tool calls | `before_model`, `wrap_tool_call`, `SummarizationMiddleware`, ... |
| Model config | model id and non-default parameters | `init_chat_model(...)`, `ChatOpenAI(...)` |

## Scope

Include only what the optimizer can change and what runs on the default path the eval exercises:
agents, subagents, nodes, tools (with their model-visible descriptions), middleware, skills, prompts,
default model config. Exclude infrastructure (API server, database plumbing, logging, monitoring),
setup and test code, and non-default or legacy paths. When the entry point branches on a flag or an
env variable, follow only the branch the eval uses. Every claim must be grounded in the current
source; write `description: not provided` rather than inventing one.

## Section 1 - Mermaid flowchart (`flowchart TD`)

| Node type | Mermaid syntax |
| --- | --- |
| Agent | `id{{"Name<br/>model: id<br/>system: <first ~60 chars>...<br/>skills: s1 · s2"}}` (hexagon) |
| Method | `id["name<br/>in: arg: Type<br/>out: Type<br/>description: <~60 chars>..."]` (rectangle) |
| Stochastic method | `id(["name*<br/>in: arg: Type<br/>out: Type<br/>prompt: <~60 chars>..."])` (stadium, name ends with `*`) |
| Subagent | `subgraph Name["Name · model: id · system: <~60 chars>"] ... end` |

| Arrow | Meaning |
| --- | --- |
| `A --> B` | forced: code always calls B after A (`graph.add_edge`, a direct call, a middleware hook) |
| `A -.-> B` | optional: the LLM may call B (a tool in its tool list) |

Rules:
- **Prompt-instructed sequences are dashed.** "Always call X then Y" in a prompt is still the LLM's choice.
- Label every solid arrow with the data passed: `A -->|utc_range: DateRange| B`. Quote labels with
  `[ ] < >`: `A -->|"list[str]"| B`. Dashed arrows are not labeled.
- A code-enforced sequence is a chain `A --> B --> C`, not a fan-out from the caller.
- A conditional edge (`add_conditional_edges`) decided by code is solid, labeled with the condition.
- Use `<br/>` for line breaks in labels. Truncate long strings to ~60 chars; the full text goes to Prompts.

### Example - LangGraph with a deterministic node and a tool-using agent

```mermaid
flowchart TD
    App{{"WarehouseAssistant<br/>model: gpt-x<br/>system: You answer questions about production data..."}}
    normalize["normalize_dates<br/>in: question: str<br/>out: utc_range: DateRange | None"]
    agent(["agent*<br/>in: messages, utc_range<br/>out: answer: str<br/>prompt: You answer questions about production data..."])
    query["query_events<br/>in: start_utc: str, end_utc: str<br/>out: dict<br/>description: Events between two UTC instants..."]
    schema["describe_table<br/>in: table: str<br/>out: dict<br/>description: Columns, types and foreign keys..."]
    App --> normalize
    normalize -->|utc_range: DateRange| agent
    agent -.-> query
    agent -.-> schema
```

## Section 2 - Types

Every non-primitive type in the diagram (state `TypedDict`, Pydantic models, dataclasses):

```markdown
## Types
### DateRange
- start_utc: str
- end_utc: str
```

## Section 3 - Prompts

Verbatim: every system prompt, node prompt, prompt template, dynamic prompt, and a
`### Tool descriptions` subsection with each tool's full model-visible description and argument
descriptions, identified by name and source location (`src/my_agent/tools/warehouse.py:query_events`).

## Writing and updating

- Setup (once): read the docs listed in `.optimizer/hints.md`, then the source from the entry point,
  following imports. For LangGraph, check the real structure from code when possible
  (`graph.get_graph().draw_mermaid()` gives the compiled edges).
- Builder (every candidate that changes structure, prompts or tool descriptions): edit the candidate's
  copy **in place** with the minimal delta that reflects the final code. Keep everything else
  verbatim: same order, syntax and wording. Never regenerate it from scratch.
