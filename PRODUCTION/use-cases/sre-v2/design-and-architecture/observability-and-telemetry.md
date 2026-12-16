# Observability and telemetry of the platform
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [orchestration-and-workflows.md](orchestration-and-workflows.md); [tools-and-gateway.md](tools-and-gateway.md); D8, S7

This is the telemetry of the agent platform itself. Telemetry of the workload (the data the agents analyze) is in [data-and-retrieval.md](data-and-retrieval.md) and [workload-and-fault-injection.md](workload-and-fault-injection.md).

## 1. Three layers joined by the execution id
| Layer | Question | Signals |
|---|---|---|
| Infrastructure | Is it running? | Lambda, Fargate, ALB, queue, DynamoDB metrics and alarms |
| Agent | What did the agent do? | Spans per node, model call, tool call, guardrail action; token usage; step counts |
| Outcome | Was it good? | Online evaluation scores, terminal-state mix, abstain rate, human feedback, cost per investigation |
The **investigation id** is on every log line, span, audit record, metric dimension (where cardinality allows), and score.

## 2. Tracing
- OpenTelemetry through the AgentCore observability integration and CloudWatch Application Signals with Transaction Search (price and volume checked in S7).
- Span tree per investigation: supervisor root, investigator child, specialist children, tool calls as leaf spans. Model calls record model id, input and output tokens, latency, stop reason; **prompt and completion content are not attached to spans** by default.
- Span attributes: `tenant.id`, `investigation.id`, `agent.name`, `agent.version`, `release.digest`, `tool.name`, `tool.risk_tier`, `session.tainted`, `guardrail.action`, `policy.decision`, `principal.hash`, `approval.id` (empty today).
- Sampling: 100 percent of investigations (volume is low); head sampling reconsidered only if S7 shows cost over the allowance.

## 3. Logs and content policy
| Source | Content policy | Retention |
|---|---|---|
| Agent runtime logs | Structured; no prompts or tool payloads; ids and sizes only | 30 days |
| Tool audit log | Request id, tenant, agent, tool, argument hash, rows, decision | 1 year (S3) with 30 days in CloudWatch |
| Model invocation log | Full request and response to a CMK-encrypted S3 bucket, restricted to the security-response role | 90 days (cost checked) |
| Guardrail events | Action, filter, content hash | 1 year |
| Gateway and interceptor logs | Decisions, not payloads | 30 days |
| Workload logs | Structured JSON with tenant field | 30 days |
Full content stays inside the account. A data protection policy masks credentials, tokens and personal data at ingestion; unmask permission belongs only to the security-response role. No third-party collector or export exists.
All log groups get retention and the CMK through the log governor Lambda on creation (closes the v1 findings on AgentCore auto-created groups).

## 4. Metrics (custom namespace `SRE2/<env>`)
| Metric | Dimensions | Use |
|---|---|---|
| `InvestigationsStarted`, `Concluded`, `Abstained`, `TimedOut`, `Rejected` | tenant, trigger | Outcome mix, alarms |
| `InvestigationDurationMs`, `TokensIn`, `TokensOut`, `CostUsd` | tenant, agent | SLO and spend |
| `ToolCalls`, `ToolErrors`, `ToolLatencyMs` | tool | Dependency health |
| `GuardrailInterventions`, `PolicyDenials` | tenant, source | Security detections |
| `EvalScore` | tenant, evaluator | Quality trend |
| `QueueAgeMs`, `DlqDepth` | queue | Pipeline health |
| `BreakerState` | dependency | Dependency health |

## 5. Service level objectives (starting values)
| SLO | Target |
|---|---|
| Investigation reaches a terminal state | 100 percent |
| Time from alarm to `running` | p95 under 60 seconds |
| Investigation duration | p95 under 600 seconds |
| Platform availability (start API successful responses) | 99 percent over 30 days (dev: informational) |
| Online quality score mean | at or above baseline minus tolerance |
Error budgets are tracked in the dashboard; they are informational in dev.

## 6. Security detections (module 12)
Implemented as metric filters, alarms and an online-evaluation security sensor (the sensor alerts and never approves).
| Detection | Signal | Action |
|---|---|---|
| Tainted write attempt without approval | Span attribute and audit | Block and alarm |
| First-time tool denied by policy | Policy denial count | Alarm |
| URL in tool arguments | Interceptor rejection | Alarm |
| Reasoning-step spike | Steps per investigation above 2x median | Alarm; stall check |
| Guardrail block bursts | 3 per investigation | Auto-suspend investigation (RB-15) |
| Unseen tool sequence | Sequence not in the learned set | Alarm for review |
| Imperative text in memory record | Memory write screen | Reject and alarm |
| Tool description or manifest hash changed | Hash mismatch | Alarm; deploy blocked |
| Cross-tenant identifier in output | Response interceptor scan | Drop, alarm, rung 2 of the ladder |
| Token spend anomaly | Daily spend above 70 and 90 percent | Alarm |
| Unauthorized API calls | CloudTrail metric filter | Alarm |
| Pre-token Lambda errors | Lambda error metric | Alarm (no tokens issued) |

## 7. Dashboards
| Dashboard | Content |
|---|---|
| Operations | Outcome mix, durations, queue age, dead-letter depth, breakers, tool and model error rates |
| Quality | Online scores by evaluator and tenant, abstain and wrong-confident rates, baseline comparison |
| Cost | Tokens and USD per day, per tenant, per agent, cumulative against 1,500 |
| Security | Denials, interventions, tainted attempts, detections fired, tenant leaks (must be 0) |
| Tenant view | Own investigations and spend only, through the BFF |

## 8. Audit and forensics
- CloudTrail with log file integrity validation; management events plus data events for the AgentCore runtime and gateway resources (cost to check) and DynamoDB data events for the investigations table only if priced acceptable.
- Query set stored in `ops/queries/`: invocations by principal, denied calls by tenant, who changed the policy, who disabled a guardrail.
- AWS Config rules (detective): guardrail version pinned, policy engine in enforce mode, log groups have retention and CMK, no public buckets, runtime in the chosen network mode.
- Audit bucket: versioning, Object Lock governance mode, access only by the security-response role.

## 9. Game day and detection tests
Before the hardening gate: one injected-log exfiltration attempt, one poisoned memory record, one changed tool description, one cross-tenant probe, one token revocation, and one budget-exhaustion run. Each must trigger its detection and the containment step in RB-15, with times recorded.

## Pillars
| Pillar | Stance |
|---|---|
| Security | Content kept in account, masked, access-limited; detections tied to containment |
| Reliability | Alarms on pipeline, breakers and dead-letter queue; every run ends terminal |
| Operational Excellence | Execution id join, dashboards, runbooks, game day |
| Performance Efficiency | Metrics for latency and tokens; sampling policy if cost requires |
| Cost Optimization | No prompt content in spans; retention limits; S7 check on Transaction Search |
| Sustainability | Bounded retention and sampling |

## Decisions and open items
D8, D25. Open: S7 (Application Signals cost), data event cost, model invocation log retention.

## As built (Day 4)
| Item | As built |
|---|---|
| Workload traces | OpenTelemetry with SigV4 export to `https://xray.us-east-1.amazonaws.com/v1/traces`; spans land in the account's Transaction Search span group `aws/spans` (Transaction Search was already active, set by another project; the account setting is not changed). 10 percent head sampling. Measured: 68 traces for 570 storefront requests (11.9 percent); one checkout trace spans storefront, inventory, DynamoDB, SQS and the worker; about 0.8 spans per second in total |
| Span volume watch | At about 0.8 spans per second, 14 days is about 1 million spans, at the edge of the free indexing allowance shared with other projects in the account. Check on Day 5; lower `TraceSampleRatio` to 0.05 if needed |
| Workload alarms | 20 alarms (12 per tenant, 8 shared), 1-minute periods, tagged `sre2:investigate`, `tenant`, `service`, `signal` |
| Change ledger | EventBridge rules for CloudTrail changes (SSM, ECS, ELB) and ECS deployment state to the ledger Lambda; about 30 s from change to record |
| Fault campaign | All eight faults verified live (see the workload document) |

