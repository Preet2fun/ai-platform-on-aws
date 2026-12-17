# SRE v2: production-grade multi-tenant agentic SRE platform on AgentCore
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [docs/DECISIONS.md](docs/DECISIONS.md); [design-and-architecture/README.md](design-and-architecture/README.md); [PLAN.md](PLAN.md)

## Purpose
SRE v2 investigates real incidents in a real, small multi-tenant workload on AWS. A CloudWatch alarm or an operator question starts an autonomous investigation by LangGraph agents hosted on Amazon Bedrock AgentCore. The agents read telemetry through a policy-controlled Gateway, produce a root-cause analysis with cited evidence (or an explicit abstention) and propose a fix. Nothing is executed automatically. Three tenants sign in through three identity patterns (Cognito native, Okta OIDC, Microsoft Entra SAML) and are isolated end to end. Budget: USD 1,500. Timeline: 14 days.

v1 (`../sre/`) is frozen. v2 reuses its code where it fits ([v1-reuse-map](design-and-architecture/v1-reuse-map.md)).

## Status
| Item | State |
|---|---|
| Restructure (decisions file, design set, security set, plan) | Done, awaiting user review |
| Design review gate | Passed (user said go on 2026-12-02) |
| Day 1 (foundation) | Done: stacks `foundation`, `data`, `network`, `guardrails` deployed in account and region of the `agentcore` profile; spikes S1 (native and OIDC), S5, S10, S11 passed |
| Day 2 (edge and identity) | Done: stacks `identity` and `edge`; spike S12 passed; 17 live identity checks passed. UI at the CloudFront name in the `edge` stack outputs |
| Day 3 (workload) | Done: demo shop live for three tenants with real logs and metrics; pause and resume scripts tested |
| Day 4 (observability and faults) | Done: 20 alarms, change ledger, fault injector with all eight faults verified live, traces with 10 percent sampling |
| Day 5 (tool layer) | Done: Gateway with interceptor and Cedar (ENFORCE), seven tenant-bound tools, runbook corpus; S2 and S3 passed; 25 live checks |
| Day 6 (tool hardening) | Done: IAM-layer isolation 18 of 18, Lambda log permissions narrowed, 4,000-case fuzz, live seeded-secret and injection test 12 of 12, security alarms live |
| Day 7 (specialist agents) | Done: telemetry, change and proposal agents on AgentCore Runtime in VPC mode with no internet route (D25 accepted, eight interface endpoints); DynamoDB checkpoints scoped per tenant by IAM (S8 chosen); live gate 10 of 10 on real telemetry, about 0.35 USD per run. S9 open |
| Day 8 (investigator and supervisor) | Done: per-agent Gateway identity (D29); five runtimes; code-owned confirmation rule and incident window (D30); live fault campaign 4 of 6 (5 of 6 on replay with v1.3.1), zero wrong root causes, about 0.5 USD per investigation. Open: long-term memory backend, S8 resume test |
| Day 9 (trigger and orchestration) | Done: alarm rule, queue and dead-letter queue, trigger with dedupe and sliding rate limit, sweeper, concurrency slots, daily budget, model breaker, follow-up chat and cancel (D31). Live gate passed; about 7 USD. Open: R-32 (false conclusions on no-fault windows), R-33 (eval tenant tools) |
| Day 11 (evaluation, part 1) | R-32 fixed (D32); change-anchored causes (D33); one investigation per tenant per incident, one at a time (D34); scan exceptions (D35). Live: 5 of 5 faults correct through the alarm path (shared faults 9 of 9 across tenants), 7 of 7 no-fault cases abstain, no wrong root cause; about 0.4 to 0.8 USD per investigation |
| Next | Day 11 part 2: judge and gate baseline; R-33, R-34. Day 10 browser gate with session B |
| Inputs pending | Okta details, Entra details, owner IP ranges. No domain is needed (D28) |

## Where things are
| Path | What it holds |
|---|---|
| [docs/DECISIONS.md](docs/DECISIONS.md) | The only decisions file: each decision with why, alternatives, consequences and change log; spikes |
| [design-and-architecture/](design-and-architecture/README.md) | The complete design, one document per area, each with a six-pillar table |
| [security/](security/01-threat-model.md) | Three documents: [threat model](security/01-threat-model.md), [security architecture and configuration](security/02-security-architecture-and-configuration.md), [request and response security flow](security/03-request-response-security-flow.md) |
| [PLAN.md](PLAN.md) | 14-day phase plan, daily gates, budget, cut list |
| [contracts/](contracts/README.md) | JSON schemas and validated examples |
| [scripts/](scripts/README.md) | Operator scripts; `check-docs.py` and `cost-model-calc.py` |
| [_from-v1/](_from-v1/README.md) | Read-only snapshot of reusable v1 source |
| `infra/`, `workload/`, `tools/`, `agents/`, `ui/`, `evals/` | Implementation folders (filled during the build) |
| `archive/` | First-pass plan, vision, task report, old threat model and ADRs. History only; not kept in sync |

## How to change the design
1. Edit the design or security document that owns the topic.
2. Add or edit the entry in [docs/DECISIONS.md](docs/DECISIONS.md) with a change-log line.
3. Run `python3 scripts/check-docs.py`.
4. Then build.

## Rules that apply here
- `AI-PLATFORM/` must not mention this use case. Generic lessons go there only when the user asks.
- The existing RAG use cases and v1 are read-only.
- No dummy or synthetic telemetry in v2.
- Ask before deploying, deleting, or changing IAM, network or identity in the AWS account. Raise every cost decision first.
- No secrets, secret ARNs or account ids in documents; use placeholders like `<account-id>`.
