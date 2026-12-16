# Overview and principles
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [../docs/DECISIONS.md](../docs/DECISIONS.md)

## 1. What is being built
An autonomous SRE investigation platform. A small multi-tenant application runs on ECS Fargate and emits real metrics, logs and traces to CloudWatch. When an alarm fires, or an operator asks, a team of LangGraph agents hosted on Amazon Bedrock AgentCore reads that telemetry through a governed tool layer, forms and tests hypotheses, and produces a root-cause finding with evidence and a proposed fix. Agents never change the workload (D5).

Three tenants, three identity patterns (D23): `tenant-a` Cognito native, `tenant-b` Okta OIDC, `tenant-c` Microsoft Entra SAML. One Cognito pool is the front door (D2). Each tenant sees only its own investigations, telemetry and memory.

## 2. Constraints
| Constraint | Source | Design consequence |
|---|---|---|
| USD 1,500 total, 14 days | D9, D11 | Tokens and evaluation dominate cost. Per-investigation, per-tenant and global caps are enforced in code. Infrastructure is pausable |
| LangGraph on AgentCore Runtime | D1 | One framework; typed state; checkpointer |
| AWS services only, no marketplace apps | D20 | CloudWatch, X-Ray, Cognito, Gateway, Cedar, Guardrails, WAF. Okta and Entra are tenant-owned IdPs |
| No synthetic telemetry | steering | Faults are injected into the real app; ground truth is recorded at injection time |
| Existing RAG use cases untouched | D10 | No shared VPC, guardrail or memory with them |
| Work done in chat, scripted deploys | D18, D7 | Gates are scripts with exit codes |

## 3. Principles taken from the modules
Applied as principles only (D19). Each row names the design document that implements it.
| Principle | Module | Implemented in |
|---|---|---|
| Separate reasoning, orchestration and tools; the model never touches a tool directly | 2 | [agent-system.md](agent-system.md), [tools-and-gateway.md](tools-and-gateway.md) |
| Evaluate trajectories, not only answers; grade with rules first, a judge second, humans for calibration | 3 | [evaluation-and-quality.md](evaluation-and-quality.md) |
| Centralized supervisor, fan-out for hypotheses, deterministic skills for fixed tools, four planes | 4 | [system-architecture.md](system-architecture.md) |
| Measured reliability target; four-layer prompt contract; corpus rules; agent cards with out-of-scope errors | 5 | [agent-system.md](agent-system.md), [data-and-retrieval.md](data-and-retrieval.md) |
| Idempotency, semantic versions with aliases, dependency declarations, circuit breakers, concurrency limits, queue and dead-letter queue, push progress, audit trail | 6 | [orchestration-and-workflows.md](orchestration-and-workflows.md), [deployment-lifecycle.md](deployment-lifecycle.md) |
| Memory tiers, history window, shared-memory rules, consolidation, tagging, retention, right to delete | 7 | [memory-system.md](memory-system.md), [multi-tenancy.md](multi-tenancy.md) |
| IAM-layer tenant isolation, delegation chain, two locks, credential rules, trust but verify, injection defense layers | 8 | [identity-and-access.md](identity-and-access.md), [multi-tenancy.md](multi-tenancy.md) |
| Lethal trifecta, taint tracking, tool risk tiers, pinned manifest, release manifest digest, detections, containment ladder, egress control | 12 | [tools-and-gateway.md](tools-and-gateway.md), [observability-and-telemetry.md](observability-and-telemetry.md), [../security/02-security-architecture-and-configuration.md](../security/02-security-architecture-and-configuration.md) |

Modules 9, 10, 11, 13 and 14 have not been supplied. Their topics (lineage, exposure and integration, MLOps lifecycle) are designed here from first principles and flagged in each document; they are revisited when the modules arrive.

## 4. Cross-cutting rules (apply to every document)
1. **Tenant from verified identity only.** Never from a payload field, a prompt, or a model output.
2. **Defense in depth, no single lock.** Gateway scope, Cedar policy, interceptor, tool code and IAM each deny independently.
3. **Untrusted content is data.** Logs, runbooks, memory and tool results can carry injected instructions. Agents have no way to send data out and no way to change the workload.
4. **Fail closed.** Missing claim, unknown tenant, unparsable policy, or guardrail error means deny.
5. **Bounded everything.** Steps, tokens, tool calls, time, result size, concurrency and spend each have a cap.
6. **One execution id** joins logs, traces, audit and scores.
7. **Everything versioned and pinned.** Prompts, tool manifest, guardrail version, Cedar set and model ids are in one release manifest whose digest appears on every investigation span.
8. **Pausable and cheap when idle.** No always-on component without a recorded reason.

## 5. Pillar summary for the whole system
| Pillar | Main design stance | Where detailed |
|---|---|---|
| Security | Identity-derived tenancy, five independent locks, no write access, taint tracking, guardrails, containment ladder | `../security/` |
| Reliability | Queue and dead-letter queue, idempotent steps, checkpoints, circuit breakers, terminal states, bounded retries | [orchestration-and-workflows.md](orchestration-and-workflows.md) |
| Operational Excellence | Release manifest, scripted gates, three-layer observability joined by execution id, runbooks, game day | [deployment-lifecycle.md](deployment-lifecycle.md), [observability-and-telemetry.md](observability-and-telemetry.md) |
| Performance Efficiency | Small model for extraction, large for reasoning, parallel fan-out, capped results, caching of tokens | [agent-system.md](agent-system.md) |
| Cost Optimization | Caps, 10 percent online sampling, scale-to-zero, pause script, global profiles | [cost-and-capacity.md](cost-and-capacity.md) |
| Sustainability | Scale to zero, ARM64, bounded retention, no always-on search cluster | [network-and-infrastructure.md](network-and-infrastructure.md) |

## Decisions and open items
Decisions D1 to D26 in [../docs/DECISIONS.md](../docs/DECISIONS.md). Open: D17 (S9), D24 (S10), D25 (S11), D26 (user confirmed WAF yes; to be recorded when the design is finalized).
