<!-- Adapted from NVIDIA-NeMo/labs-agent-experimenter, src/experimenter/skills/experimenter-codex/references/levers/models_and_configs.md.
     Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. Licensed under Apache-2.0 (see .optimizer/licenses/).
     Modified: model reassignment removed (the target model stays fixed in this harness); only binding limits remain. -->

> Change a demonstrated runtime limit after ruling out design defects. Covers: `edit_config`.

# Lever: Config

## Why pull this lever?

Pull this lever only when traces show a runtime limit cutting off useful work: a recursion or
iteration limit (`recursion_limit`, `ModelCallLimitMiddleware`), a timeout, a retrieval `k` or
size limit, or a retry policy. Rule out prompts, context, tools and topology first.
Changing the model of the agent is out of scope in this harness.

## Approach: adjust a binding limit

Change the smallest relevant limit and cite the trace or error that shows it binding. Do not
raise a limit for a wrong answer, repeated retries of the same failing call, or the same
failure. Change the configuration the runtime actually reads.

### Negative example: use capacity to mask a design defect

```yaml
recursion_limit: 100
timeout_seconds: 1800
retriever_k: 50
```

This is the wrong response when traces show a missing conversion, an unavailable tool, a wrong
judgment or a broken edge. Route the failure to the lever that owns the defect.

## Do not pull it when

A missing operation, wrong judgment, absent reusable rule, broken capability or bad graph
boundary explains the failure.

## Evidence of success

The affected cases complete, previously correct behavior stays stable, and the added cost or
latency is justified by a measured gain.
