<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/levers/context.md.
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: examples and attachment notes rewritten for LangChain 1.x / Deep Agents and AGENTS.md. -->

> Change the information supplied to the LLM. Covers: `edit_context`, `add_skill`, `edit_skill`, `remove_skill`.

# Lever: Context

## Why pull this lever?

Pull this lever when the information supplied to the LLM is missing, wrong, stale or noisy.
Use `edit_context` for unconditional knowledge: the system prompt, AGENTS.md, memory policy,
and what gets injected into the context. Use skills for conditional knowledge loaded only when
relevant. Context supplies information; `prompts` changes how one step reasons with information
it already has. A documented formula or algorithm is still code.

## Choose the subtype

| Situation | Change type |
| --- | --- |
| Unconditional knowledge, system prompt, AGENTS.md, memory policy, context source or injection path is wrong | `edit_context` |
| A distinct reusable knowledge domain is absent | `add_skill` |
| A skill's guidance, trigger (description), metadata or registration is wrong | `edit_skill` |
| A skill adds noise, conflicts with better guidance, or is a net negative | `remove_skill` |

## Approach: add or correct reusable guidance

Encode generalizable rules with applicability conditions and contrasting examples. Check for
conflicts with existing rules. Never store eval answers, case-specific facts or keyword lists
taken from the eval questions. For `edit_skill`, change the content, the description that
triggers it, or its registration so it is reachable in the situations it governs: correct
guidance that is never loaded is not a working skill.

### Positive example: load a reusable policy only where it applies

```markdown
---
name: metric-definitions
description: Use when the question asks for a rate, a yield or a ratio between two counts.
---
# Metric definitions

| The question asks for | Numerator | Denominator |
| --- | --- | --- |
| "yield" | units that passed final test | units that started |
| "scrap rate" | units scrapped | units started, not units finished |
```

Attach the skill through the framework the agent uses (for example the `skills` of a Deep
Agents agent, or the skills folder your agent loads). It is reachable only if the relevant agent
gets it when the trigger matches. A file that is never loaded does nothing.

Use `edit_context` instead for knowledge every question needs (system prompt, AGENTS.md).
Verify that it reaches every intended call.

### Negative example: encode an executable formula as guidance

```markdown
# Fee policy
To calculate a fee, multiply the subtotal by 0.029, add 0.30, apply the documented exemptions,
and round using the settlement currency's precision.
```

A skill describes this calculation; it does not run it. Implement it as code: `tools` if the
model decides when it applies, otherwise `topology`.

## Do not pull it when

- One step always needs the judgment rule → `prompts`.
- The rule is a formula, parser, validator, aggregation or transformation with typed inputs and
  outputs → `tools` or `topology`, depending on who controls the call.
- The agent needs an executable capability → `tools`.
- Work needs a separate history, model, tools or state → `topology` (subagent).

## Evidence of success

The intended information reaches the correct decision, stale or irrelevant information does
not, and the agent uses it correctly across varied inputs.
