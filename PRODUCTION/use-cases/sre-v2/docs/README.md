# docs/: design document set

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [../DESIGN-PLAN.md](../DESIGN-PLAN.md)

| Document | Content |
|---|---|
| [01-architecture.md](01-architecture.md) | Components, trust boundaries, sequences, state machines, agent graphs, data model, S3, naming, network, IAM, module mapping |
| [02-threat-model.md](02-threat-model.md) | STRIDE per boundary, tenant isolation, risk register, abuse cases, test catalog, v1 finding map |
| [03-evaluation-plan.md](03-evaluation-plan.md) | Datasets, evaluators, judge, cadence, `verify.sh` gate, AgentCore Evaluations use |
| [04-cost-model.md](04-cost-model.md) | Verified and unverified prices, baseline, per-investigation model, budget view, risks. Arithmetic: [cost-model-calc.py](cost-model-calc.py) |
| [05-contracts.md](05-contracts.md) | Schemas in [../contracts/](../contracts/README.md) |
| [06-runbooks-outline.md](06-runbooks-outline.md) | Runbook outlines |
| [07-fault-catalog.md](07-fault-catalog.md) | Injectable faults |
| [08-v1-reuse-map.md](08-v1-reuse-map.md) | v1 reuse decisions per file |
| [adr/README.md](adr/README.md) | ADR-0001 to ADR-0018 |
| [TASK-1-REPORT.md](TASK-1-REPORT.md) | Factual report for Task 1 |
| [check-docs.py](check-docs.py) | Link, table, Mermaid and identifier checks. Run `python3 docs/check-docs.py` from the sre-v2 folder |
