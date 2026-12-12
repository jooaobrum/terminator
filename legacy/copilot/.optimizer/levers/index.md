<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/levers/index.md.
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: the model-swap lever is removed (the target model stays fixed in this harness); only binding limits remain, as `config`. -->

> Choose one primary lever from the nearest evidence-backed root cause, then read its card.

# Lever index

A **judgment** is something the LLM decides; a **rule** is something ordinary Python code can do.

| Lever | Primary discriminator | Card |
| --- | --- | --- |
| `topology` | The workflow needs a fixed step, a distinct reasoning stage, a typed handoff, or an isolated context. | `topology.md` |
| `tools` | Code can perform the behavior, but the LLM must choose when to call it. | `tools.md` |
| `context` | Unconditional knowledge, system prompt, memory, or a conditional skill is missing or wrong. | `context.md` |
| `prompts` | Code cannot encode the behavior; one LLM-backed step has the facts but reasons poorly. | `prompts.md` |
| `config` | A demonstrated runtime limit (iterations, timeout, size, retries) cuts off useful work. | `config.md` |

## Routing tree

Start from the trace evidence (the diagnosis' failure point), not from a fix you like.

```text
Is the missing behavior a rule, calculation, validation, parsing step or procedure?
├─ Yes → Can it be encoded as reliable code?
│        ├─ Yes → Must it run at a fixed point in the workflow?
│        │        ├─ Yes → topology
│        │        └─ No, the LLM chooses when → tools
│        └─ No → continue below
└─ No → continue below
Does the workflow need a distinct reasoning stage, typed handoff, graph change,
fixed sequence, or isolated agent context?
├─ Yes → topology
└─ No → Is unconditional knowledge, memory, a system prompt, or a conditional skill missing or wrong?
         ├─ Yes → context
         └─ No → Does one LLM-backed step have the facts but reason poorly?
                  ├─ Yes → prompts
                  └─ No → Do traces prove a runtime limit cut off useful work?
                           ├─ Yes → config
                           └─ No → recheck the root cause; do not propose a change yet
```

Treat documented formulas, required fields, ordering rules, date or unit conversions and
output checks as code. A new LLM-backed node is still `topology` when it adds a reasoning
phase or a typed handoff. Use `prompts` only when the existing step and workflow are already
correct and that step needs better reasoning.

## Boundary rules

- Prefer code when the behavior is fully specified.
- Code that Python always calls needs a real caller in the graph (a node, an edge, a
  middleware hook). If the LLM decides relevance, it is a tool.
- A formula, parser, validator, aggregation or transformation is code even if it came from
  documentation. Writing it into a prompt or a skill is the wrong lever.
- An executable definition kept in a config file and run by code (a SQL expression, a formula in YAML)
  is code: type it `topology/edit_concrete_method`. The code check accepts a change limited to such
  files (.yaml, .yml, .json, .toml, .sql). `context` is for text the model reads.
- Use `config` only after ruling out the other levers. Never raise a limit to mask a wrong answer.
- Fix a broken tool under `tools`, a broken Python call or graph edge under `topology`.
- If no branch fits cleanly, do not propose a change.

## Change type → lever (pass both to `ledger.py propose --lever L --change-type T`)

| Change type | Lever | Executable code required? |
| --- | --- | --- |
| `edit_method`, `make_method_abstract` | `prompts` | no |
| `add_tool`, `edit_tool`, `remove_tool` | `tools` | yes for add/edit |
| `edit_context`, `add_skill`, `edit_skill`, `remove_skill` | `context` | no |
| `add_concrete_method`, `edit_concrete_method`, `remove_concrete_method`, `make_method_concrete`, `add_method`, `remove_method`, `split_method`, `merge_method`, `add_subagent`, `remove_subagent` | `topology` | yes for add/edit/make_concrete |
| `edit_config` | `config` | no |

"Executable code required" is enforced by `ledger.py built`: a candidate of those types whose
changed Python functions only build or return text is rejected. Implement the rule as code, or
re-type the change as `context` / `prompts` in a new proposal.
