<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/levers/prompts.md.
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: examples rewritten for LangChain 1.x / LangGraph. -->

> Fix how one existing LLM-backed step judges its inputs when its facts and graph are already correct. Covers: `edit_method`, `make_method_abstract`.

# Lever: Prompts

## Why pull this lever?

Pull this lever when the needed behavior cannot be encoded as code and an LLM-backed step
needs better reasoning: it has the right facts but reaches the wrong conclusion. If code can
do the work, use `topology` or `tools` instead.

In LangChain/LangGraph the "method prompt" is the system prompt of a `create_agent` agent, the
prompt of an LLM node in a `StateGraph`, or a `@dynamic_prompt` middleware. Change the one
that belongs to the failing step, not a global prompt.

## Choose the subtype

| Situation | Change type |
| --- | --- |
| An existing LLM-backed step has the wrong judgment, inputs, output contract, or step-local instructions | `edit_method` |
| Concrete heuristics fail because the operation genuinely requires contextual judgment | `make_method_abstract` |

## Approach: edit one step's judgment contract

Name the exact logical error visible in traces. Require the missing intermediate judgment
explicitly and return a typed result that downstream code can consume. Change the step's
inputs and update its callers when necessary, so it actually receives the evidence the
repaired judgment needs. Do not add generic instructions such as "reason carefully", and do
not invent a new graph node under this subtype.

### Positive example: repair a contextual judgment

Root cause: the agent treats "the latest value" in the user's question as the latest row it
retrieved, even when the rows are sorted by insertion time and not by the event date.

```python
from pydantic import BaseModel

class LatestValueJudgment(BaseModel):
    ordering_column: str          # the column that defines "latest" for this question
    evidence: list[str]           # rows or schema facts that support the choice
    value: str

JUDGE_LATEST = """Decide which column defines "latest" for the user's question before
reading any value. Insertion order is not event order. Return the ordering column and the
evidence for it, then the value."""

judge = model.with_structured_output(LatestValueJudgment)   # `model` = the agent's existing model

def pick_latest(state: State) -> dict:
    result = judge.invoke([("system", JUDGE_LATEST), ("user", state["question_with_rows"])])
    return {"latest": result}
```

Use this when traces show the step has the needed facts but repeatedly makes the same wrong
inference.

### Negative example: prompting for deterministic preparation

```python
SYSTEM_PROMPT = """Before answering, always read docs/data_dictionary.md and list the
available tables."""
agent = create_agent(model, tools=[run_sql], system_prompt=SYSTEM_PROMPT)
```

Reading a known file and listing tables are code. If every question needs them, run them on
a program-controlled path (a graph node before the agent, or a `before_agent` middleware)
and pass the result in: that is `topology`, not `prompts`.

## Approach: convert brittle code into judgment

Use `make_method_abstract` only when a concrete heuristic fails on ambiguous input. Replace
it with an LLM-backed step at the same call site and give it a typed result. Keep parsing,
exact filtering, calculation, validation and formatting as code.

Example: a title cannot always be derived by taking the first line. If traces show that
picking it requires understanding the text, replace the heuristic with a structured-output
call (`model.with_structured_output(Title)`) at the same place in the graph, with a specific
output contract ("a concise title that captures the central subject; do not copy the first
line unless it already works as a title").

## Do not pull it when

- A reasoning node must be added, removed, split or merged → `topology`.
- Earlier conclusions are unavailable or a separate context is required → `topology`.
- The missing behavior is codable and should be enforced → `topology`.
- The agent needs an optional callable capability → `tools`.
- The missing rule is reusable across steps or questions → `context`.

## Evidence of success

The corrected intermediate judgment is visible in traces, downstream steps receive a stable
typed result, the same logical error disappears on varied held-out inputs, and the change does
not add latency without measurable accuracy gain.
