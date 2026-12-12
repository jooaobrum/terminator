# Hints for the optimizer

Written by you, read by the optimizer every round. The optimizer never edits this file.
Give as much context as you can: it is the cheapest way to make diagnoses and proposals better.

## Context
<!-- Headings follow the ETHOS.md convention of NVIDIA's Agent Experimenter. Write facts, no secrets. -->
### Goal
<!-- What the agent is for, in one paragraph. -->
### Users and questions
<!-- Who asks, what they typically ask, what a good answer looks like for them. -->
### Scope
<!-- In scope / out of scope. What the agent must refuse or hand off. -->
### Tools and data
<!-- The tools the agent has, the data behind them, known quirks (time zones, units, stale tables). -->
### Evaluation contract
<!-- How an answer is judged: expected facts, PASS / PARTIAL / FAIL, guidelines rubric, what the judge is strict about. -->
### Constraints
<!-- What must not change (APIs, latency budget, cost, models), access limits, compliance. -->
### Already tried
<!-- Changes tried before and what happened. -->

## Docs to read
<!-- Paths inside this repository, one per line, as "- path". The proposer and the rationalizer read them. -->

## Domain hints
<!-- Facts that help diagnosis. One per line, as "- D<number>: <fact>". Example (not a real entry):
     D-example: the warehouse stores UTC, users ask in local time. -->

## Ideas
<!-- Things you want tested. One per line, as "- H<number>: <idea>".
     The optimizer must answer every open idea each round: propose it as a candidate, or explain
     why it does not fit the current failures. Your idea is still tested like any other hypothesis
     (train filter, val, guard): it is kept only if the numbers support it.
     Close an idea with "- H<number> [closed]: ...". Example (not a real entry):
     H-example: add a step that checks every cited number against the retrieved rows. -->
