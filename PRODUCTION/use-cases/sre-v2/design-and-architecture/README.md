# Design and architecture
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [../docs/DECISIONS.md](../docs/DECISIONS.md); AI-PLATFORM module notes 1 to 8 and 12 (`../../../../AI-PLATFORM/modules/`)

This folder is the complete design of SRE v2. Implementation follows these documents. A change to the design is made in the relevant document and logged in [../docs/DECISIONS.md](../docs/DECISIONS.md) before code changes. Security documents are in [../security/](../security/01-threat-model.md). The phase plan is [../PLAN.md](../PLAN.md).

Every document ends with a short **Pillars** table (Security, Reliability, Operational Excellence, Performance Efficiency, Cost Optimization, Sustainability) for the component it describes, and a **Decisions and open items** list.

| Order | Document | Designs |
|---|---|---|
| 1 | [overview-and-principles.md](overview-and-principles.md) | Goals, constraints, principles from the modules, module-to-component map, pillar summary |
| 2 | [system-architecture.md](system-architecture.md) | Components, trust boundaries, sequences, lifecycle states, graphs, data model, IAM roles |
| 3 | [multi-tenancy.md](multi-tenancy.md) | Tenant model, isolation layers per store, noisy neighbor, tenant lifecycle, right to delete |
| 4 | [identity-and-access.md](identity-and-access.md) | Cognito, three IdPs, claims, agent identity, delegation, token lifetime, roles |
| 5 | [agent-system.md](agent-system.md) | The five LangGraph agents, state, prompt contract, budgets, versioning |
| 6 | [memory-system.md](memory-system.md) | Memory tiers, checkpointer, chat history window, long-term memory, governance |
| 7 | [tools-and-gateway.md](tools-and-gateway.md) | Gateway, tool manifest, interceptors, Cedar, tool contracts, risk tiers |
| 8 | [orchestration-and-workflows.md](orchestration-and-workflows.md) | Alarm pipeline, queues, idempotency, circuit breakers, concurrency, durability |
| 9 | [data-and-retrieval.md](data-and-retrieval.md) | Runbook corpus, change ledger, retrieval, lineage |
| 10 | [workload-and-fault-injection.md](workload-and-fault-injection.md) | The multi-tenant app and its fault catalog |
| 11 | [network-and-infrastructure.md](network-and-infrastructure.md) | VPC, edge, WAF, egress, runtime network posture, stacks |
| 12 | [observability-and-telemetry.md](observability-and-telemetry.md) | Telemetry of the platform itself, security detections, dashboards, audit |
| 13 | [operations-and-runbooks.md](operations-and-runbooks.md) | Runbook outlines |
| 14 | [evaluation-and-quality.md](evaluation-and-quality.md) | Datasets, evaluators, judge, gates |
| 15 | [ui-and-bff.md](ui-and-bff.md) | Agent UI, BFF, streaming, rendering safety |
| 16 | [deployment-lifecycle.md](deployment-lifecycle.md) | Stacks, release manifest, scripts, environments, rollback |
| 17 | [cost-and-capacity.md](cost-and-capacity.md) | Verified prices, budget, guards. Arithmetic: [../scripts/cost-model-calc.py](../scripts/cost-model-calc.py) |
| 18 | [contracts.md](contracts.md) | JSON schemas in [../contracts/](../contracts/README.md) |
| 19 | [v1-reuse-map.md](v1-reuse-map.md) | What is copied from v1 and what changes |

Documents 2, 10, 13, 14, 17, 18 and 19 came from the first design pass and were migrated here; where they disagree with documents 1, 3 to 9, 11, 12, 15 and 16, the newer document wins and the older one is corrected in the same change.
