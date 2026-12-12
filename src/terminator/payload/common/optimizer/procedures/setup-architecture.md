# One-time setup: write the architecture document

Run interactively (`copilot`, `claude` or your IDE agent), then ask:
"Follow .optimizer/procedures/setup-architecture.md".

1. Read `.optimizer/procedures/architecture-format.md` (the format and the rules).
2. Read `.optimizer/hints.md` and the docs it lists, then the target agent's code from its entry
   point, following imports: graph definition, nodes, tools and their descriptions, middleware,
   prompts, skills, AGENTS.md, configuration.
3. If the agent is a LangGraph graph, check the real structure from code, for example
   `python -c "from my_agent.graph import graph; print(graph.get_graph().draw_mermaid())"`
   (adapt the import). The code is the source of truth; the docs only add purpose.
4. Write `.optimizer/architecture.md`: the Mermaid flowchart, then `## Types`, then `## Prompts`
   (verbatim prompts and a `### Tool descriptions` subsection).
5. Do NOT write doc/code mismatches (known bugs) into architecture.md: the rationalizer reads it and must stay
   blind to what the code gets wrong. Put them in `.optimizer/setup_report.md` instead.
6. Stop. The human reviews the file and commits it before the baseline.
