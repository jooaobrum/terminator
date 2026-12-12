<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/levers/topology.md.
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: examples rewritten for LangChain 1.x / LangGraph / Deep Agents. -->

> Change developer-controlled execution, graph topology, or context boundaries. Covers concrete steps, LLM-backed nodes and subagents.

# Lever: Topology

## Why pull this lever?

Pull this lever when Python can encode the sequence of actions and determine when they must
run. Use it for program-controlled calls (graph nodes, edges, middleware hooks), model-visible
notices, history handling, graph changes and subagent boundaries.

## Choose the subtype

### Enforced deterministic execution

| Situation | Change type |
| --- | --- |
| A codable operation is missing at a point where Python can decide it applies | `add_concrete_method` |
| Concrete logic, signature, wiring, error handling, output path or schema is wrong | `edit_concrete_method` |
| A concrete helper is unused or superseded | `remove_concrete_method` |
| An LLM step performs fully specifiable mechanical work | `make_method_concrete` |

### LLM-backed graph topology in the same context

| Situation | Change type |
| --- | --- |
| A distinct reasoning phase with a typed handoff is missing | `add_method` |
| A reasoning node contributes no unique judgment or transformation | `remove_method` |
| One step mixes phases and loses intermediate conclusions | `split_method` |
| Adjacent steps merely paraphrase each other | `merge_method` |

### Isolated context

| Situation | Change type |
| --- | --- |
| Work needs a separate history, instructions, tools, model or state | `add_subagent` |
| A subagent provides no useful isolation and only adds overhead | `remove_subagent` |

## Approach: enforce a deterministic edge

When Python knows the operation applies, call it from the workflow and pass its typed result to
the LLM step. A helper is not wired until a real caller invokes it: name that caller (the node,
edge or middleware) or add it. If the LLM must interpret an open-ended request to decide
relevance, the helper is a `tool`, not topology.

### Positive example: guarantee a mandatory conversion step (LangGraph)

```python
from langgraph.graph import StateGraph, START, END

def normalize_dates(state: State) -> dict:
    # Deterministic: the documented rule "warehouse dates are UTC" applied to every question.
    rng = parse_date_expressions(state["question"], tz=state["user_tz"])   # returns None if no date
    return {"utc_range": rng}

graph = StateGraph(State)
graph.add_node("normalize_dates", normalize_dates)
graph.add_node("agent", agent_node)            # the existing agent reads state["utc_range"]
graph.add_edge(START, "normalize_dates")
graph.add_edge("normalize_dates", "agent")
graph.add_edge("agent", END)
```

With a `create_agent` agent, the same guarantee can come from a `before_agent` middleware that
writes the result into state. Recoverable failures return a fallback (for example `None` plus a
note the model can read), never an exception that ends the run.

### Negative example: invent brittle routing for a model-chosen operation

```python
def route(state: State) -> str:
    q = state["question"].lower()
    return "inspect_schema" if any(w in q for w in ("table", "join", "column")) else "agent"
```

A keyword guard cannot reliably decide whether schema inspection is relevant; that requires
interpreting the request. Expose inspection as a `tool` instead.

### Positive example: warn before the next tool decision

If traces show the agent calling tools until it times out, add a clock check at the tool
boundary so the warning is in the history before the next decision. A tool the agent may choose
to call gives no such guarantee.

```python
from time import monotonic
from langchain.agents.middleware import wrap_tool_call

@wrap_tool_call
def time_warning(request, handler):
    result = handler(request)                      # a ToolMessage
    remaining = DEADLINE - monotonic()
    if remaining < 60:
        result.content = f"{result.content}\n\n[Only {max(0, remaining):.0f}s left: answer with the evidence collected.]"
    return result

agent = create_agent(model, tools=tools, middleware=[time_warning])
```

Keep the hard timeout of the runtime; the notice only helps the agent use its remaining time.

## Approach: change the graph

Add a node only for a distinct analytical concern with a typed output. Split at natural phase
boundaries such as evidence gathering versus inference. Merge adjacent nodes when one merely
restates the other. Remove a node only after traces show no unique contribution. Update the
entry point and every typed handoff in the state.

Example: when old tool results crowd out the next decision, compact the history after tool
calls. Prefer the built-in `SummarizationMiddleware` before writing your own; keep the current
tool exchange intact.

## Approach: isolate context with a subagent

Add a subagent because work should not share the main history, not merely because it has
several steps. Give it only its relevant context and pass typed inputs and outputs: a separate
`create_agent` called from a node or wrapped as a tool, or a Deep Agents `subagents=[{"name",
"description", "system_prompt", "tools"}]` entry. Remove it when isolation gives no measured
benefit; keep it if collapsing contexts causes overflow, lost conclusions or inconsistent results.

## Do not pull it when

- The LLM must recognize whether the question needs a capability and choose when to call it
  → `tools`, even if the capability is local and deterministic.
- One existing step judges correct facts incorrectly → `prompts`.
- Selectively relevant reusable knowledge is absent → `context`.
- The graph is sound and only a runtime limit fails → `config`.

## Evidence of success

Traces show the intended node and edge; enforced operations always run when applicable; typed
conclusions survive between phases; subagents have genuinely isolated context; redundant nodes
disappear without unjustified latency.
