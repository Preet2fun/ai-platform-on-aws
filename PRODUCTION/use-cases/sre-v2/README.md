# SRE v2: production-grade multi-tenant agentic SRE platform on AgentCore

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](DESIGN-PLAN.md) (approved baseline, now v0.2); [VISION.md](VISION.md)

## Purpose

SRE v2 investigates real incidents in a real, small multi-tenant workload on AWS. A CloudWatch alarm or an operator question starts an autonomous investigation by LangGraph agents hosted on Amazon Bedrock AgentCore. The agents pull telemetry through a policy-controlled Gateway, produce a root-cause analysis with evidence (or an explicit abstention), and propose a fix. Nothing is executed automatically. Three tenants sign in through three identity patterns (Cognito native, Okta OIDC, Microsoft Entra SAML) and are isolated end to end. The total budget is USD 1,500.

v1 (`../sre/`) is frozen. v2 reuses its code where it fits ([docs/08-v1-reuse-map.md](docs/08-v1-reuse-map.md)).

## Status

| Item | State |
|---|---|
| Task 1: design doc set, scaffold, v1 snapshot, cost model | Done, for review (see [docs/TASK-1-REPORT.md](docs/TASK-1-REPORT.md)) |
| Task 2: spikes S1 to S8 | Next. Procedures are in [docs/adr/](docs/adr/README.md) |
| Everything else | Not started. No AWS resource has been created by v2 |

## Folder map

| Path | What it holds | Filled by |
|---|---|---|
| [DESIGN-PLAN.md](DESIGN-PLAN.md) | The approved plan, task list, change log | Edited first for any change |
| [VISION.md](VISION.md) | Goal and scope | |
| [docs/](docs/adr/README.md) | Design documents (below), ADRs, cost model script, task reports | Task 1 |
| [contracts/](contracts/README.md) | JSON Schemas and validated examples | Task 1, extended in Tasks 6 and 7 |
| [_from-v1/](_from-v1/README.md) | Read-only snapshot of reusable v1 source | Task 1 |
| [infra/](infra/README.md) | CloudFormation stacks | Task 3 onward |
| [workload/](workload/README.md) | The pooled demo app | Task 4 |
| [tools/](tools/README.md) | Gateway tool backends, interceptor, pre-token Lambda, Cedar policies | Tasks 5 and 6 |
| [agents/](agents/README.md) | Five LangGraph agents | Task 7 |
| [ui/](ui/README.md) | Agent UI and BFF | Task 9 |
| [evals/](evals/README.md) | Evaluation system | Task 10 |
| [scripts/](scripts/README.md) | Operator scripts (planned) | Task 3 onward |

## How to read the docs

1. [DESIGN-PLAN.md](DESIGN-PLAN.md): decisions, requirements, task order.
2. [docs/01-architecture.md](docs/01-architecture.md): components, trust boundaries, sequences, graphs, data, network, IAM, best-practice mapping.
3. [docs/02-threat-model.md](docs/02-threat-model.md): STRIDE, tenant isolation, risk register, v1 finding map, test catalog.
4. [docs/03-evaluation-plan.md](docs/03-evaluation-plan.md): datasets, evaluators, judge, gates.
5. [docs/04-cost-model.md](docs/04-cost-model.md): verified and unverified prices, the budget view. Read this before approving any infrastructure.
6. [docs/05-contracts.md](docs/05-contracts.md): tool, A2A and record schemas.
7. [docs/06-runbooks-outline.md](docs/06-runbooks-outline.md) and [docs/07-fault-catalog.md](docs/07-fault-catalog.md): operations and injectable faults.
8. [docs/08-v1-reuse-map.md](docs/08-v1-reuse-map.md): what v1 code carries over.
9. [docs/adr/README.md](docs/adr/README.md): decisions D1 to D10 and spikes S1 to S8.

Every document starts with a status header: status, date, and what it depends on. Facts about AWS carry a source URL; anything not verified is marked `UNVERIFIED`. Evaluation thresholds are `PLACEHOLDER` until calibrated from a baseline.

## How to change the plan

1. Edit [DESIGN-PLAN.md](DESIGN-PLAN.md) first.
2. Add a row to its Change Log (section 16) with version, date, what changed and why.
3. Update the affected documents in `docs/`, and the cost model if cost changes.
4. Then build. A document that disagrees with the plan is wrong until the plan is changed.

## Rules that apply here

- `AI-PLATFORM/` must not mention this use case. Generic lessons from v2 go there only when the user asks.
- The existing RAG use cases and v1 are read-only.
- No dummy or synthetic telemetry in v2.
- Ask before deploying, deleting, or changing IAM, network or identity in the AWS account. Raise every cost decision first.
- No secrets, secret ARNs or account ids in documents; use placeholders like `<account-id>`.
