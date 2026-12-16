# agents/: The five LangGraph agents and shared library (supervisor, investigator, telemetry, change, proposal)

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN (archived)](../archive/DESIGN-PLAN.md) section 13

**Purpose.** The five LangGraph agents and shared library (supervisor, investigator, telemetry, change, proposal).

**Filled by.** Task 7 (agents v2). Checkpointer choice from spike S8 (Task 2).

**Will contain.** `common/` (context, llm tiers, a2a, memory, tracing, tools client), one folder per agent, one Dockerfile. Graph designs: [../docs/01-architecture.md](../design-and-architecture/system-architecture.md) section 5; contracts: [../contracts/](../contracts/). Reused code starts from `../_from-v1/agents/` per [../docs/08-v1-reuse-map.md](../design-and-architecture/v1-reuse-map.md).

Tests: unit and replay tests; contract tests against `contracts/`.

Status of this folder: scaffold only, no implementation.
