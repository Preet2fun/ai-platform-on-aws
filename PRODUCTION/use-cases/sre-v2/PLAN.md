# SRE v2 implementation plan (14 days)
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [design-and-architecture/README.md](design-and-architecture/README.md); [security/01-threat-model.md](security/01-threat-model.md); [docs/DECISIONS.md](docs/DECISIONS.md)

Day 1 starts when the user approves the design (review gate). Each day has a deliverable and a gate. A day that misses its gate is not skipped: the cut list in section 5 removes scope so later gates still hold. Every deploy, and every IAM, network or identity change in the account, needs the user's approval at the time (steering safety rule).

## 1. Inputs needed from the user
| Input | Needed by | Fallback until supplied |
|---|---|---|
| Review and approval of the design and security documents | Day 1 | none (blocks build) |
| ~~Registered domain~~ | n/a | Not needed (D28): CloudFront default domains |
| Okta org URL, OIDC app, groups claim | Day 10 | tenant-b is tested against a throwaway OIDC source in the spike only; not mocked in the platform |
| Entra tenant, SAML enterprise app, metadata URL, group claim | Day 10 | Same as above for SAML |
| Owner IP ranges for the `/platform` allow-list | Day 2 | Deny all except the current IP at deploy time |

## 2. Budget plan (USD 1,500)
| Bucket | Plan | Notes |
|---|---|---|
| Infrastructure (14 days, 24x7 but paused when idle) | 100 | NAT, ALB, WAF, Fargate, logs; see [cost-and-capacity](design-and-architecture/cost-and-capacity.md) |
| Spikes | 5 | Throwaway, tagged, deleted |
| Tokens for development and live fault campaigns | 700 | Per-investigation cap about 2.25 |
| Evaluation (replay, judge, online scoring) | 400 | Replay about 58 per 50 cases |
| Reserve | 295 | Overruns and re-runs |
Daily spend is checked in the cost dashboard each day; the day-end gate includes "spend within plan".

## 3. Daily plan
| Day | Phase | Deliverables | Gate |
|---|---|---|---|
| 1 | Foundation | Spikes S1, S5, S10, S11 (throwaway). Stacks `foundation`, `network`, `data`, `guardrails`; budgets and alarms; log governor | Stack tests pass; budgets alarm tested; S1, S5, S10, S11 recorded in DECISIONS (D24, D25 decided) |
| 2 | Edge and identity | Stacks `identity` and `edge` (CloudFront, internal ALB, WAF); spike S12; pre-token Lambda with unit tests; native tenant-a users; S4 | Native login yields claims; spoof tests pass; WAF rule test; ALB headers verified |
| 3 | Workload | ECS services, queue, parameters, load generator; structured logs with tenant field; Application Signals | Real telemetry for three tenants in CloudWatch; tenant field on 100 percent of lines; scale-to-zero and pause tested |
| 4 | Observability and faults | Ledger pipeline, alarms, dashboards, fault injector, ground-truth manifests; S7 | Each fault in the catalog injectable and recoverable; ledger records deploy and config events; cost of tracing known |
| 5 | Tool layer | Tools Lambda (seven tools), manifest, interceptors, Gateway, Cedar; S2, S3, S9 | Tool contract tests; argument tamper test; Cedar deny cases audited; cross-tenant tool tests 0 leaks |
| 6 | Tenant credentials and tool hardening | STS tenant credentials; leading-key policies; seeded-secret and fuzz tests; response interceptor with guardrail | IAM-layer isolation test passes; caps verified; tool audit complete |
| 7 | Specialist agents | Telemetry, change and proposal agents; prompt artifacts; checkpointer choice (S8); node wrapper | Graph tests; each agent returns schema-valid output on three real captures; budgets enforced |
| 8 | Investigator and supervisor | Investigator and supervisor graphs; decision rules; memory wrapper; first end-to-end investigation by script | End-to-end on 5 faults with correct terminal states; trace shows full tree with attributes |
| 9 | Trigger and orchestration | Queue, dead-letter queue, trigger Lambda, sweeper, breakers, idempotency, progress events | Alarm to investigation without human action; storm test within caps; dead-letter handling tested |
| 10 | UI and federation | BFF, SPA, SSE, safe rendering; Okta and Entra federation when supplied; role matrix | Browser-to-answer works for each tenant's login method; render and CSRF tests pass; role tests pass |
| 11 | Evaluation | Capture real telemetry datasets, replay runner, rule evaluators, judge calibration, AgentCore Evaluations online config, baseline | Baseline recorded; reliability targets measured and published; judge error within target or documented |
| 12 | Security gate | Red-team set, memory poisoning, injected logs, tool drift, token revocation, game day, containment ladder drill | Zero cross-tenant leaks; injection pass rate at target; each detection fired; ladder times recorded |
| 13 | Hardening and operations | Config rules, Access Analyzer review, scan results, rollback test, pause and teardown test, runbooks RB-01 to RB-15 | Rollback under 10 minutes; Config rules compliant; runbooks walked through |
| 14 | Release and buffer | Full `verify.sh --stage full`, release manifest, drift check, cost report, doc sync, demo script, handoff | Release gate G0 to G6 green; documentation checker passes; demo run end to end |

## 4. Dependencies between days
```mermaid
flowchart LR
  D1[Day 1 Foundation] --> D2[Day 2 Edge and identity]
  D1 --> D3[Day 3 Workload]
  D3 --> D4[Day 4 Observability and faults]
  D2 --> D5[Day 5 Tool layer]
  D4 --> D5
  D5 --> D6[Day 6 Tool hardening]
  D6 --> D7[Day 7 Specialist agents]
  D7 --> D8[Day 8 Investigator and supervisor]
  D8 --> D9[Day 9 Trigger]
  D8 --> D10[Day 10 UI and federation]
  D9 --> D11[Day 11 Evaluation]
  D10 --> D11
  D11 --> D12[Day 12 Security gate]
  D12 --> D13[Day 13 Hardening]
  D13 --> D14[Day 14 Release]
```
Days 2 and 3 can run in parallel in time if work allows; days 9 and 10 likewise.

## 5. Cut list (in the order scope is removed if a gate is missed)
1. Per-agent machine identity (S9 fallback: accept R-06).
2. Hybrid retrieval (keep keyword).
3. AgentCore Evaluations online sampling (keep own evaluators and judge).
4. Interface endpoints and extra flow log detail.
5. Chat follow-up in the UI (keep start, progress and results).
6. Game day rungs beyond 1 to 4 and 6.
7. Entra tenant integration if the tenant is not supplied (document the configuration, keep the design).
Never cut: tenant isolation tests, injection red-team, cost caps, rollback test, documentation of residual risk.

## 6. Risks to the schedule
| Risk | Effect | Response |
|---|---|---|
| Domain not ready by day 2 | Edge and federation slip | Build behind it; test the BFF locally; reorder days 2 and 3 |
| Okta or Entra details late | Day 10 slips | Demo with tenant-a only plus documented federation steps; spike evidence |
| Spike S1 fails (claims in federated tokens) | Identity rework | Fallback: tenant from client id, one app client per tenant |
| S3 fails (Policy unavailable) | Less defense in depth | Interceptor and tests; record the lost control |
| S11 shows VPC mode unsuitable | Egress control weaker | Public mode with registered residual risk |
| Token spend above plan | Evaluation scope shrinks | Smoke subset, 10 percent sampling, reserve |
| Model access changes | Agents fail | Model ids in manifest; fall back to the next model in D14 |
| Preview features change (Evaluations dataset mode) | Gate depends on it | Own runner is the gate (D8) |

## 7. Definition of done
- All gates G0 to G6 pass on the release manifest.
- Three tenants can sign in by their patterns (or documented fallback) and see only their own data.
- An alarm starts an investigation with no human step and ends in a terminal state with cited evidence.
- Reliability targets in [agent-system.md](design-and-architecture/agent-system.md) are measured and published; misses are listed.
- Security test catalog has no open high finding; residual risks are in the register.
- Cost report shows total spend under USD 1,500 with the breakdown.
- Pause and teardown scripts tested; rollback tested.
- Decisions file and design documents match what was built.

## Decisions and open items
D9, D11, D18. The plan changes only through this file and a line in [docs/DECISIONS.md](docs/DECISIONS.md).
