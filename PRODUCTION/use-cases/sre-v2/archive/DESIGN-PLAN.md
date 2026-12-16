# SRE v2: Design and Implementation Plan

Status: **approved baseline (v0.1), refined in v0.2 after Task 1** (see Change Log, section 16). This is the working reference
during development. Change it deliberately: edit the plan, add a line to the Change Log (section 16), then build.

Related: `VISION.md` (goal and scope), `../../../AI-PLATFORM/modules/` (module notes 1 to 4, the
best-practice basis), `docs/` (the detailed design set from Task 1, index in `README.md`), `../sre/` (v1, frozen baseline), `../sre/security-review/` (v1 findings that v2
must close), `../../../.kiro/steering/sre-v2-revamp-journey.md` (working agreement).

---

## 1. Decisions locked

| # | Decision | Notes |
|---|---|---|
| D1 | v2 lives in `sre-v2/`. v1 `sre/` stays frozen. LangGraph on AgentCore Runtime. CloudFormation for IaC. | v1 agents are already LangGraph; reuse and harden. |
| D2 | One Cognito user pool, three IdPs: native (tenant 1), Okta OIDC (tenant 2), Microsoft Entra SAML (tenant 3). | Entra supplied by the user later. Design for it now; do not mock it. |
| D3 | **Pooled** tenancy: one shared app serves all tenants. | Isolation of telemetry is enforced by our tool layer, not IAM (see 5.2). Hardening option H1 exists. |
| D4 | **New dedicated VPC** (not the RAG hub's), new ALB, HTTPS on a domain the user registers, Route 53 plus ACM. | Extra cost versus reuse is about NAT (about $33/month, unverified). |
| D5 | Agents do **RCA plus proposal only**. No write permissions on the workload. | Proposals shown in the agent UI and stored in memory. No external ticket system. |
| D6 | Investigations are triggered by **CloudWatch alarms**; the UI also allows **on-demand investigation**. | Per-tenant budgets and dedupe are mandatory (section 9). |
| D7 | Scripted deploys, **no CI/CD for now**. Gates are scripts (`verify.sh`). | CI can be added later; the gates are written to be CI-ready. |
| D8 | Evaluation = AgentCore Evaluations **plus our own** online and offline evaluators. No third-party tools. | See section 8. |
| D9 | Budget: **USD 1,500 total**. | See section 10. Raise any cost constraint before provisioning. |
| D10 | Do not modify existing RAG use cases. | `rca`, `cloud-security-knowledge-hub`, `security`, `AI-PLATFORM/rag/`. |
| D11 | **All development completes in about 1 week** (v0.3). | Compressed schedule in section 13. 24x7 infrastructure is acceptable during the week. Tear down or pause at the end. |
| D12 | Move 75 USD from tokens to evaluation (v0.3). | Combined with the 1-week timeline, the full re-split is in section 10. |
| D13 | Use `global.` inference profiles, not `us.` geo profiles (v0.3). | About 10 percent cheaper. Data may be processed outside US regions; acceptable for this demo workload (no customer data). |
| D14 | Judge model: test **both** Opus 4.5 and Nova 2.0 Pro in spike S6 and choose with data (v0.3). | Must differ from every agent model. |
| D15 | Shared service-health metrics with no tenant dimension (for example host CPU) may be visible to every tenant's agent (v0.3). | Accepted residual risk R-14. |
| D16 | `ops.<domain>` is restricted to the user's IP ranges; **no WAF for now** (v0.3). | R-09 stays an accepted risk. |
| D17 | Spike S9 (per-agent identity at the Gateway) is added to Task 2 (v0.3). | Turns residual risk R-06 into a decision. |
| D18 | Work is done directly in the chat session, **not through Kiro workflows** (v0.3). | User preference: workflows were slow. Applies to all later tasks unless the user says otherwise. |

## 2. Requirements and success criteria

1. A small multi-tenant app on ECS Fargate produces **real** metrics, logs and traces in CloudWatch,
   with controlled fault injection per tenant and a recorded ground-truth label per fault.
2. A CloudWatch alarm starts an **autonomous investigation** with no human input. An operator can also
   start or follow up on an investigation in the UI.
3. The agents pull telemetry themselves (metrics, logs, traces, changes, runbooks) and produce an RCA
   with evidence, or an explicit **abstention**, plus a fix **proposal**.
4. **Tenant isolation holds end to end**: identity, tool access, memory, telemetry, cost attribution.
5. Three tenants sign in through three identity patterns to one platform with one authorization model.
6. Continuous automated verification: offline and online evaluations with baselines and gates.
7. v1 security-review findings are closed or consciously accepted (section 12).
8. Total spend within budget; always-on costs can be paused between sessions.

## 3. Verified facts that shape the design

Verified against current AWS documentation while planning. Re-verify before relying on them in
production changes. All AWS docs, no third-party sources.

| Fact | Source |
|---|---|
| AgentCore Runtime platform V2 on microVMs: per-session isolation and **session pinning** (JWT: bound to `sub` plus `iss`). Sessions up to 8 hours. | docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-sessions.html |
| Runtime `CustomJWTAuthorizer` supports `AllowedClients`, `AllowedAudience`, `AllowedScopes`, `CustomClaims`, `AllowedWorkloadConfiguration`. | docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-bedrockagentcore-runtime-customjwtauthorizerconfiguration.html |
| Runtime security best practices include fronting the runtime, least-privilege execution roles, and enforcing session-to-user mapping in the backend. | .../devguide/runtime-security-best-practices.html |
| Cognito pre token generation trigger: event v2 adds claims to ID and access tokens for user logins; v3 adds machine-to-machine; both need the **Essentials or Plus** plan. Machine-to-machine v3 has separate pricing. | docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html |
| Cognito pricing: SAML/OIDC federated users $0.015 per monthly active user above 50 free; Essentials direct users 10,000 free then $0.015. | aws.amazon.com/cognito/pricing/ |
| AgentCore Memory strategies: semantic, user-preference, summary, **episodic with reflection**. Episodes are built from one session; reflections can span actors (privacy consideration). | .../devguide/memory-strategies.html, episodic-memory-strategy.html |
| LangGraph checkpointers for AWS: `AgentCoreMemorySaver`, `DynamoDBSaver` (S3 offload, TTL), Valkey variants. | pypi.org/project/langgraph-checkpoint-aws |
| AgentCore Policy: Cedar policies evaluated at the Gateway on user identity and tool inputs; temporal rules; guardrail signals; CloudWatch audit. | .../devguide/policy.html |
| AgentCore Evaluations: supports LangGraph; built-in and custom evaluators; online, on-demand, batch, dataset (**public preview**), simulation modes. | .../devguide/evaluations.html, dataset-evaluations.html |
| Gateway interceptors: at most one request and one response interceptor Lambda; request headers only passed when enabled. | .../devguide/gateway-interceptors.html |
| Application Signals automatically processes CloudTrail change events for ECS services, ALB, Lambda and AgentCore Runtime. | docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Application-Monitoring-Sections.html |
| AgentCore Runtime VPC mode: ENIs in your subnets; internet needs private subnet plus NAT. | .../devguide/agentcore-vpc.html |
| CloudWatch pricing points used: Logs data protection $0.12/GB scanned; X-Ray $0.000005 per trace (100k free). | aws.amazon.com/cloudwatch/pricing/ |

## 4. Open items to verify in spikes (Task 2)

| # | Item | Why it matters | Fallback |
|---|---|---|---|
| S1 | Pre-token v2 adds `tenant_id` to the **access token for federated (OIDC/SAML) users** | Core of the identity design | Derive tenant from `client_id` per tenant app client |
| S2 | Gateway request interceptor can read the validated JWT claims | Overwrites tool `tenant_id` argument | Tools read claims from a passed header; Cedar policy still enforces |
| S3 | AgentCore Policy availability and GA status in us-east-1; Cedar attribute access for claims | Deterministic tool authorization | Interceptor-only enforcement plus tests |
| S4 | ALB `authenticate-cognito`: token refresh behavior, access token forwarding header | UI login without custom OIDC code | App-level OIDC in the BFF |
| S5 | Cognito machine-to-machine pricing under v3 trigger | Alarm path per-tenant tokens | Scope-based claim per tenant client without trigger |
| S6 | Models enabled in the account: smaller model for extraction, a stronger judge model | Model tiering and judge independence | Same family but a different model; document bias risk |
| S7 | Application Signals plus Transaction Search ingestion cost at our volume | Observability budget | Reduce sampling; logs plus metrics only |
| S8 | `AgentCoreMemorySaver` versus `DynamoDBSaver` behavior with microVM session lifecycle | Checkpoint durability | Use `DynamoDBSaver` |
| S9 (candidate, added in v0.2, no ADR stub yet) | Per-agent identity at the Gateway while keeping the tenant claim (see `docs/01-architecture.md` section 12, A5) | The Gateway sees the forwarded tenant token, not which agent is calling | Accept as residual risk R-06: tools are read-only and tenant-bound |

## 5. Architecture

### 5.1 Overview

```mermaid
flowchart LR
  subgraph Edge
    U[Operator browser] --> ALB[ALB HTTPS + Cognito auth]
  end
  subgraph Workload[Pooled demo app - ECS Fargate]
    APP[storefront api] --> INV[inventory svc]
    APP --> Q[SQS] --> W[orders worker]
    APP --> DDB[(DynamoDB)]
    LG[load generator] --> APP
    FI[fault injector] -.->|controlled faults| APP
  end
  ALB --> APP
  ALB --> BFF[Agent UI + BFF]
  APP -->|logs metrics traces| CW[(CloudWatch)]
  CW -->|alarm| EB[EventBridge] --> TRG[Trigger Lambda]
  TRG -->|tenant JWT| SUP
  BFF -->|user JWT| SUP[Supervisor runtime]
  SUP -->|A2A| INVS[Investigator]
  INVS -->|A2A parallel| TEL[Telemetry agent]
  INVS -->|A2A parallel| CHG[Change agent]
  INVS -->|A2A| PRP[Proposal agent]
  TEL --> GW[AgentCore Gateway + Policy + interceptor]
  CHG --> GW
  GW --> TOOLS[Tools Lambda read-only]
  TOOLS --> CW
  TOOLS --> LEDGER[(Change ledger DynamoDB)]
  SUP --> MEM[(AgentCore Memory)]
  INVS --> MEM
```

Four-plane view (Module 4): control (supervisor), execution (specialists), state (AgentCore Memory,
DynamoDB), capability (Gateway tools).

### 5.2 Workload ("app under watch")

- Three small ARM64 Fargate services: `storefront` (API, behind the ALB), `inventory` (internal
  dependency), `orders-worker` (SQS consumer). Datastore DynamoDB, queue SQS.
- A **load generator** produces baseline per-tenant traffic. It produces traffic only; every telemetry
  signal is real.
- Instrumentation: CloudWatch Application Signals with OTel, structured JSON logs with `tenant_id`,
  custom metrics with a `tenant` dimension, spans with a tenant attribute.
- Per-tenant configuration in SSM parameters so config changes are real change events.
- **Fault injector**: bad deploy (task definition revision), dependency latency, error spike, memory
  pressure, noisy neighbor, bad config. Every injection writes a ground-truth label (injected cause,
  expected hypotheses to reject, start/end time) to an S3 manifest.
- Alarms per tenant (and a composite) feed EventBridge.

### 5.3 Identity and tenant isolation

- **Login**: ALB `authenticate-cognito` (one UI app client) to the Cognito hosted UI with three IdP
  choices. Tenant is **not** chosen by the user.
- **Tenant claim**: a pre-token Lambda sets `tenant_id` from a platform-owned mapping (IdP name to
  tenant; admin-only custom attribute for native users). Never from user-editable attributes.
- **Platform enforcement**: Runtime and Gateway authorizers validate `AllowedClients`, require the
  `tenant_id` claim (`CustomClaims`), and pin sessions to `sub` plus `iss`.
- **Alarm path**: the trigger Lambda obtains a **per-tenant machine token** with the same claim. One
  auth path (JWT with `tenant_id`) serves humans and machines.
- **Each hop re-validates**: no trust in forwarded metadata. A Gateway **request interceptor**
  overwrites any `tenant_id` tool argument with the verified claim (closes v1 F6-B). A **Cedar policy**
  enforces tenant = claim, read-only tool allow-list, and a maximum time window.
- **Telemetry isolation (pooled model)**: the tools Lambda is the only reader. It builds Logs Insights
  and metric queries from fixed, parameterized templates (never LLM-authored queries), always injects the
  tenant filter, caps result size and time window, field-allow-lists output, and logs every query with
  tenant and caller. **Residual risk, accepted and documented**: IAM cannot filter log content, so the
  Lambda role can technically read all tenants' data; mitigation is code, tests (cross-tenant red-team
  evals) and audit. **Hardening option H1**: route logs to per-tenant log groups and use STS session
  tags so IAM enforces log access.
- Memory isolation is code-enforced with the verified tenant in the actor ID (same residual-risk class).

### 5.4 Agents (LangGraph on AgentCore V2 runtimes)

Patterns (Module 4): centralized supervisor; **parallel fan-out** for per-hypothesis evidence; skill
dispatch for deterministic Gateway tools; handoff pipeline intake, investigate, propose, record.

| Agent | Protocol | Role |
|---|---|---|
| Supervisor | HTTP, JWT inbound | Intake, tenant context, budgets, orchestration, final record |
| Investigator | A2A | Hypothesis generation, evidence planning, critic, conclusion or abstention |
| Telemetry | A2A | Tool-using agent: metrics, logs, traces via targeted queries |
| Change | A2A | Tool-using agent: change ledger and deploy/config correlation |
| Proposal | A2A | Structured fix proposal. **No write tools.** |

Required improvements over v1 (Modules 2 to 4):

- Typed Pydantic state; **durable checkpointer** (S8 decides `AgentCoreMemorySaver` or `DynamoDBSaver`).
- **Structured outputs** with JSON-schema validation at every A2A handoff; invalid payload returns a
  structured error to the orchestrator.
- Per-node timeouts, retries with backoff and jitter, recursion limit, step counter, token budget.
- **Exactly one** confirmed hypothesis or an explicit **abstention** ("insufficient evidence").
- Evidence stored **per hypothesis**; parallel fan-out per hypothesis.
- Telemetry, change and proposal agents are real tool-using LangGraph agents (LLM chooses service,
  metric and window inside tool schemas), bounded by a tool-call cap.
- Conflict resolution step: the conservative conclusion wins when specialists disagree.
- Models: Sonnet-class for supervisor and investigator; a smaller model for extraction and
  summarization; a **different, stronger model as judge** (S6).
- Inter-agent invoke permissions are per agent and scoped (no wildcard).

### 5.5 Tool layer (AgentCore Gateway)

Tools (read-only), contract revised from v1 (no `scenario_id`; default relative time window; result
limits and pagination; `source` vocabulary updated):

| Tool | Real backend |
|---|---|
| `metrics` | CloudWatch `GetMetricData` |
| `logs` | CloudWatch Logs Insights (async query) with mandatory tenant filter |
| `traces` | X-Ray / Application Signals transaction search |
| `changes` | Change ledger (DynamoDB) fed by EventBridge and CloudTrail; Application Signals change events |
| `events` | ECS service events, task state-change events, ALB target health |
| `runbooks` | Per-tenant Markdown in S3, retrieved by a Lambda (no always-on vector store) |
| `alarm_context` | CloudWatch alarm state and history plus seed queries |

### 5.6 Memory

One AgentCore Memory with **episodic (with reflection)**, **semantic** and **summary** strategies.
Actor ID follows the standard `{tenantId}:{agentId}:{userId}`. Reflection at the actor or tenant level,
never across tenants. Retrieve before act at intake; write after act at conclusion. Abstentions and
low-confidence conclusions are not stored as facts.

### 5.7 Guardrails and safety

New Bedrock Guardrail for this system (not the RAG hub's). Applied to: user input; **tool output**
(logs are untrusted text, so indirect prompt injection is in scope); final answers. PII and secrets
block. AgentCore Policy (Cedar) on the Gateway as the deterministic control. No instruction-only
security.

### 5.8 Edge and UI

Route 53 hosted zone and ACM certificate for the registered domain. ALB HTTPS with host rules: app UI
and agent UI. Cognito authentication at the ALB. Agent UI: investigation list, live hypothesis board,
proposal view, follow-up chat, on-demand investigation. All views tenant-scoped.

### 5.9 Network

Dedicated VPC: 2 AZs, public subnets (ALB, NAT), private subnets (Fargate), one NAT gateway (single-AZ,
accepted for dev), S3 and DynamoDB gateway endpoints (DynamoDB endpoint added in v0.2). No interface endpoints initially (NAT is cheaper at our
traffic). AgentCore runtimes stay in public network mode, gated by JWT (documented residual; VPC mode is
a later hardening option).

## 6. Data and state

| Store | Purpose |
|---|---|
| AgentCore Memory | Episodic, semantic, summary memory; optional checkpoints |
| DynamoDB: tenant registry | Tenant to IdP, log group, service, budget mapping |
| DynamoDB: investigations | Run state, results, proposals for the UI |
| DynamoDB: chat and checkpoints (added in v0.2) | Follow-up chat transcript; LangGraph checkpoints (library schema, S8) |
| DynamoDB: change ledger | Deploy and config change events. Tenant-scoped config changes are tenant-tagged; service-level changes such as deploys use a shared scope (v0.2) |
| DynamoDB: budget and dedupe | Token and rate counters, alarm dedupe keys |
| S3 (versioned) | Eval datasets, ground-truth manifests, results, runbooks |
| CloudWatch | Logs, metrics, traces, alarms (all with CMK and 30-day retention) |

## 7. Observability and operations

- OTel tracing with tenant, session and investigation IDs on every span; one trace per investigation
  across runtimes (continue the v1 trace-propagation pattern).
- Content on spans controlled by a flag; **Logs data protection** policy masks secrets and PII; CMK
  encryption; 30-day retention on **all** log groups.
- Per-tenant dashboards; security alarms for tenant-spoof/403, policy denials, guardrail
  interventions, budget caps and stalled investigations.
- Reliability: per-hop timeouts, circuit breakers, bounded concurrency. Every investigation ends as
  `concluded`, `abstained` or `timed_out` and is recorded.
- Tag every resource per `AI-PLATFORM/standards` (`component`, `env`, `owner`, `cost-center`,
  `data-classification`) plus `usecase=sre-v2`.

## 8. Evaluation system (continuous, online and offline)

| Layer | What | When |
|---|---|---|
| Unit and contract | Tool contract tests, schema tests, guard and policy tests, **cross-tenant denial tests** | Every change |
| Recorded replay (offline, cheap) | Agents run against **real tool outputs captured from earlier fault runs**. Golden, regression, adversarial, abstention, isolation red-team datasets | Every change (`verify.sh`) |
| Live campaign (offline, costly) | Inject fault, wait for alarm, investigate, score against ground truth, recover | Before release and weekly |
| Online | AgentCore online evaluation on live investigations (built-in and custom), own judge Lambda, alarms on score regressions | Continuous |
| Game-day canary | Scheduled low-cost real fault with known truth to track RCA accuracy over time | Scheduled |

- Evaluators: RCA correctness, hypothesis-rejection quality, evidence grounding, tool-sequence and
  parameter validity, abstention quality, tenant-leak detection, latency percentiles, cost per
  investigation, tool-call count, loop iterations.
- Judge is a **different model** from the agents, requires a rationale, and is calibrated with human
  spot checks (about 10% of outputs; recalibrate when divergence exceeds 15%).
- Evaluation-driven development: baseline first, one change at a time, judge on all four dimensions
  (task completion, reasoning quality, operational metrics, safety and reliability).
- Gates: `verify.sh` runs the replay suite and compares to a recorded baseline; a regression blocks a
  release. Datasets are versioned in S3 and tagged with the agent version. Results go to S3 and
  CloudWatch metrics.
- Dataset evaluation in AgentCore is a public preview: our replay runner works with or without it.

## 9. Trigger pipeline and cost guards

CloudWatch alarm → EventBridge → trigger Lambda → verify tenant → dedupe (alarm key plus window) → rate
limit per tenant → check daily token budget → obtain tenant JWT → invoke supervisor → record run.
Hard controls: per-investigation token cap, per-tenant daily budget, global daily cap, concurrency
limit, maximum investigation wall-clock. On any breach the run ends as `timed_out` or `rejected` with a
reason, and an alarm fires.

## 10. Cost model (USD 1,500)

The Task 1 pricing pass is in `docs/04-cost-model.md` (unit prices VERIFIED or UNVERIFIED with sources, always-on
baseline, per-investigation formulas, evaluation campaign cost, pause savings, risks). Summary: the allocation below is
**feasible only with pause/resume** (24x7 infrastructure for 4 months is about 669 USD against a 525 bucket; at 300 hours per month about
378) and with the smoke subset for per-change evaluation (a 50-case replay still costs about 58 USD because LLM calls remain).
The numbers are unchanged; one optional reallocation (75 USD from tokens to evaluation) is proposed in that document and awaits your decision.
Proposed allocation (confirmed feasible with the conditions above):

| Bucket | Share | Amount |
|---|---|---|
| LLM tokens (agents plus judge) | about 40% | about $600 |
| Always-on infrastructure (NAT, ALB, Fargate, CloudWatch, DynamoDB, etc.) | about 35% | about $525 |
| Evaluation campaigns | about 15% | about $225 |
| Reserve | about 10% | about $150 |

**v0.3 update (1-week timeline, decisions D11 to D13).** The cost model assumed 4 months. With all development
in about 1 week, 24x7 infrastructure costs about 40 USD (167 USD per month times 7/30, from the cost model) instead of
669, so the infrastructure bucket shrinks and the budget is now limited by how many tokens and evaluation runs we can use in a
week. Revised proposed allocation (replaces the table above once you confirm):

| Bucket | Amount | Notes |
|---|---|---|
| Always-on infrastructure plus fixed items (NAT, ALB, Fargate, CloudWatch, domain, zone, Cognito machine tokens) | about 100 USD | About 40 USD for the week plus margin and unverified items |
| LLM tokens (agents plus judge, development and demos) | about 700 USD | Per-investigation hard cap stays 2.25 USD; add a global daily cap |
| Evaluation campaigns (replay, live fault runs, AgentCore evaluators) | about 400 USD | Includes the 75 USD moved from tokens |
| Reserve | about 300 USD | Not to be spent without a decision |

Pause/resume is no longer a cost necessity during the week; keep `pause.sh` and `teardown.sh` for after the week.
Global daily token cap suggestion: 160 USD per day (about 1,100 divided by 7). Both numbers are proposals until you confirm.

- Verified price points: section 3 and the full register in `docs/04-cost-model.md` (read from the AWS Price List API on 2026-11-27).
  Items still **UNVERIFIED** are listed there with how to verify them. Do not provision on estimates.
- Cost levers: `pause.sh` and `resume.sh` (scale Fargate to zero, delete or recreate NAT and ALB),
  alarm dedupe, model tiering, token caps, replay-first evaluation, no OpenSearch Serverless.
- AWS Budget alarms at 50, 80 and 100 percent; daily token-spend metric with an alarm.

## 11. Six-pillar view

| Pillar | Key controls |
|---|---|
| Security | JWT with a platform-validated tenant claim, session pinning, Cedar policy, interceptor-injected tenant, tool-output guardrails, CMK, least-privilege per-agent roles, no write access, secrets never in env or prompts |
| Reliability | Checkpointing, timeouts, retries with backoff, circuit breakers, loop and budget limits, abstention, schema-validated handoffs, terminal states |
| Operational Excellence | IaC, scripted gates, evaluation baselines, runbooks, pause/resume scripts, tracing with IDs, change log for the plan |
| Performance Efficiency | Parallel fan-out, targeted queries, result caps, model tiering, async Logs Insights |
| Cost Optimization | Budgets, token caps, no always-on vector store, pause scripts, deduplicated alarms, replay-first evals |
| Sustainability | Scale-to-zero compute, ARM64, bounded retention, no idle search cluster |

## 12. v1 findings closed by v2

| v1 finding | v2 control |
|---|---|
| F1-A (no tenant claim) | Pre-token Lambda `tenant_id` claim, validated by the authorizers |
| F3-A / F7-A (A2A wildcard) | Per-agent scoped invoke permissions |
| F4-D / F4-E (no per-agent scope, one signer) | F4-E: Cedar policy at the Gateway plus interceptor. F4-D only mitigated (v0.2): the Gateway sees the tenant token, not the calling agent; per-agent IAM invoke scope applies (R-06) |
| F5-A / F5-B (rotation, CMK) | Secrets Manager rotation where secrets exist; CMK |
| F6-A (infra-only data boundary) | Documented residual risk plus red-team evals; H1 option |
| F6-B (tools trust `tenant_id`) | Interceptor overwrite plus policy |
| F7-B / F7-C (IAM wildcards and condition regression) | Scoped log policy resources; namespace conditions retained and tested |
| F8-A / F8-B (retention, CMK) | 30 days on all log groups; CMK |
| F8-C (content on spans) | Flag plus data protection plus CMK |
| F8-D (no security alerting) | Security alarms (section 7) |
| F9-A (public network) | Dedicated VPC for the workload; AgentCore VPC mode deferred (documented) |
| F9-B (open ticket stub) | Removed |
| F9-C / P5-BFF (BFF without auth) | ALB Cognito authentication |
| P5-GUARD (no Guardrails) | New Guardrail on input, tool output and final answers |
| P5-REL (batch stall) | Per-hop timeouts, budgets, terminal states, circuit breakers |

Full mapping of all 39 v1 finding ids (the 21 above plus 18 not listed here, including F9-D WAF and P5-VPC) to a v2 control and a test: `docs/02-threat-model.md` section 8.

## 13. Implementation tasks

Each task ends in a demonstrable increment with tests. Status markers: `[ ]` todo, `[~]` in progress,
`[x]` done. Pause for review after Task 2 before any deployment.

- [x] **Task 1: Design doc set, scaffold, cost model.** Done 2026-11-27, for review. Docs: `docs/01-architecture.md`,
  `docs/02-threat-model.md`, `docs/03-evaluation-plan.md`, `docs/04-cost-model.md`, `docs/05-contracts.md` with `contracts/`,
  `docs/06-runbooks-outline.md`, `docs/07-fault-catalog.md`, `docs/08-v1-reuse-map.md`, `docs/adr/` (ADR-0001 to 0018), the v1
  snapshot in `_from-v1/`, folder scaffold, `scripts/README.md`, and the report `docs/TASK-1-REPORT.md`.
  Tests run: internal link check, contract examples validation, v1 untouched check (results in the report).
  Demo: reviewable baseline.
- [ ] **Task 2: Spikes S1 to S9.** Small throwaway tests, results recorded as ADRs. (S9 added in v0.3.)
  Order: S6, S1, S5, S2 and S3 together, S9, S4, S8, S7. Demo: go/no-go table.
- [ ] **Task 3: Foundations IaC.** Dedicated VPC, KMS CMK, ECR, budgets and alarms, log retention
  defaults; Route 53 and ACM once the domain is registered. Tests: `cfn-lint`, change-set review.
  Demo: stacks deployed, budget alarm tested.
- [ ] **Task 4: Workload.** Three services, load generator, ALB HTTPS, instrumentation. Tests: unit
  tests, per-tenant telemetry smoke test. Demo: per-tenant metrics, logs and traces in CloudWatch.
- [ ] **Task 5: Identity.** Cognito pool, native and Okta IdPs, pre-token Lambda, ALB auth. Tests: claim
  assertions per tenant. Demo: two tenants log in with the correct claim.
- [ ] **Task 6: Tool layer.** Gateway, tools Lambda over CloudWatch, change ledger, runbooks,
  interceptor, Cedar policy. Tests: contract tests, cross-tenant denial tests. Demo: real data per
  tenant, cross-tenant blocked.
- [ ] **Task 7: Agents v2.** Contracts, supervisor, investigator, specialists, proposal agent,
  checkpointing, budgets, guardrails, memory. Tests: unit and replay tests. Demo: manual invoke returns a
  structured RCA or abstention.
- [ ] **Task 8: Alarm pipeline and fault injector.** Alarm, EventBridge, trigger, dedupe, rate limit,
  budget cap. Demo: inject a fault and get an autonomous RCA.
- [ ] **Task 9: Agent UI.** Investigation list, hypothesis board, proposals, follow-up chat, on-demand
  investigation, all tenant-scoped. Demo: operator drives an investigation per tenant.
- [ ] **Task 10: Evaluation system.** Datasets, replay and live campaigns, AgentCore evaluations,
  custom evaluators, `verify.sh` gates, game-day canary. Demo: baseline report and a gate failing on
  purpose.
- [ ] **Task 11: Observability and security operations.** Dashboards, security alarms, data
  protection, audit queries.
- [ ] **Task 12: Hardening and review.** Re-run the security review against v2, cost review,
  pause/resume scripts, final docs.
- [ ] **Task 13 (when Entra is ready): SAML federation for tenant 3.**

### 13.1 One-week schedule (v0.3, decision D11)

The scope above is large for one week. This is a target order, not a promise; the first slip goes to the cut list.

| Day | Work | User inputs needed that day |
|---|---|---|
| 1 | Task 2 spikes (S6, S1, S5, S2 and S3, S9, S4 as time allows), Task 3 foundations | **Domain registered and name shared** (needed for S4 and ACM), IP ranges for `ops.<domain>` |
| 2 | Task 3 finish, Task 4 workload, start Task 5 identity | **Okta developer org** details |
| 3 | Task 5 finish, Task 6 tool layer | None |
| 4 | Task 7 agents v2, Task 8 alarm pipeline and fault injector | None |
| 5 | Task 9 agent UI, Task 10 evaluation system (baseline) | None |
| 6 | Task 10 live campaign, Task 11, Task 12 hardening and re-review | None |
| 7 | Buffer, Task 13 (Entra SAML) if the tenant is ready, teardown or pause, final docs | **Entra tenant** |

Cut list if time runs out (in order): Task 13 Entra build (keep the documented design), per-tenant dashboards,
AgentCore dataset-evaluation preview use, game-day canary scheduling, UI polish, hardening option H1.
Never cut: tenant isolation tests, the evaluation gate, budget and token caps, terminal states for investigations.

## 14. Inputs and approvals needed

| Item | Owner | When |
|---|---|---|
| Register the domain; share the name (v0.3: **needed on day 1**, for spike S4 and ACM; any `.com` in Route 53 is fine) | User | Day 1, before S4 and Task 3 DNS and ACM |
| Okta developer org details | User | Task 5 |
| Entra tenant (SAML) | User | Task 13 |
| Approve each new-infrastructure stack before deploy | User | Per task |
| Confirm models enabled for judge and extraction | Agent (spike S6) | Task 2 |

New infrastructure (needs approval before each deployment): VPC, NAT gateway, ALB, ECS cluster and
Fargate services, ECR repositories, Route 53 hosted zone and certificate, Cognito pool and domain,
Lambdas (pre-token, tools, interceptor, trigger, judge), DynamoDB tables, SQS, EventBridge rules, KMS
key, S3 buckets, CloudWatch dashboards and alarms, five AgentCore agent runtimes (supervisor, investigator, telemetry, change, proposal; the judge is a Lambda), memory, Gateway, Policy
engine, evaluation configs, a Bedrock Guardrail, AWS Budgets. **Reused**: Bedrock model access,
CloudTrail, v1 code (copied, not shared stacks).

## 15. Risks

| Risk | Mitigation |
|---|---|
| Pooled tenancy: code-enforced telemetry isolation | Parameterized queries, interceptor, Cedar, red-team evals, audit logs, option H1 |
| LLM spend exceeds plan | Token caps, per-tenant and global budgets, replay-first evals, alarms |
| Spike results invalidate a control (S1 to S3) | Documented fallbacks in section 4 |
| AgentCore features in preview (dataset evaluation) | Own replay runner |
| Logs as untrusted input (indirect prompt injection) | Guardrail on tool output, schema-bound agent outputs |
| Always-on infrastructure cost | `pause.sh`, single NAT, minimal Fargate sizes |
| Domain and IdP dependencies on the user | Sequence tasks so tenants 1 and 2 do not wait for Entra |

## 16. Change log

| Date | Version | Change | By |
|---|---|---|---|
| 2026-09 | 0.1 | Initial approved baseline from planning session | Agent and user |
| 2026-11-27 | 0.2 | Task 1 refinements (details in `docs/01-architecture.md` section 12, `docs/04-cost-model.md`, `docs/02-threat-model.md`). (1) Header text said the Change Log is section 14; it is section 16. (2) Section 14 said six runtimes; section 5.4 lists five agents; fixed to five, judge is a Lambda. (3) Section 6: added chat and checkpoints tables; change ledger gets a shared scope for service-level changes (the app is pooled, a deploy is not tenant data). (4) Section 5.9: added a DynamoDB gateway endpoint (no hourly charge, to confirm in Task 3). (5) Section 12: F4-D downgraded from closed to mitigated (Gateway cannot see the calling agent with a forwarded tenant token); added pointer to the full 39-id mapping; plan listed 21 of 39 v1 ids, including none of F9-D (WAF, now an accepted risk R-09) and P5-VPC. (6) Section 10: pricing pass done; allocation unchanged, feasible only with pause/resume and a smoke subset for per-change evaluation; optional 75 USD move from tokens to evaluation proposed, awaiting decision. Findings that affect the plan: replay evaluation still pays LLM tokens (about 58 USD per 50 cases), the `us.` geo inference profile costs 10 percent more than global, AgentCore Runtime v2 costs more per unit than classic, built-in AgentCore evaluators cost 2.40 per million input tokens. (7) Section 4: added candidate spike S9 (per-agent identity at the Gateway). (8) Added a log governor Lambda (AgentCore auto-created log groups need retention and CMK). (9) Task 1 marked done. | Agent |
| 2026-11-27 | 0.3 | User answers to Task 1 questions Q1 to Q8. (1) D11: all development in about 1 week (was assumed 4 months); section 10 reallocated (infrastructure about 100, tokens about 700, evaluation about 400, reserve about 300 USD, proposed); pause/resume no longer a cost necessity during the week; section 13.1 one-week schedule and cut list added; domain needed on day 1. (2) D12: 75 USD moved from tokens to evaluation (folded into the new split). (3) D13: global inference profiles. (4) D14: test both Opus 4.5 and Nova 2.0 Pro as judge in S6. (5) D15: shared service-health metrics visible to every tenant's agent accepted (R-14). (6) D16: `ops.<domain>` restricted to user IP ranges, no WAF now (R-09 stays accepted). (7) D17: S9 added to Task 2. (8) D18: work done directly in the chat session, not via Kiro workflows. | Agent and user |
| 2026-11-27 | 0.4 | Spike S6 run (ADR-0016, Accepted partial). (1) Sonnet 4.5 is denied in this account (Legacy); agent model is now **Sonnet 4.6** (`global.anthropic.claude-sonnet-4-6`, same price). Small model **Haiku 4.5**. (2) Nova 2.0 Pro has no inference profile here; D14 judge candidates become Opus 4.6 (primary) and Nova 2 Lite or Nova Pro v1 (cross-family second judge); calibration deferred to Task 10 (no human-labelled data exists yet). (3) Sonnet 5, Opus 5 and Haiku 5.5 families are not available to this account. (4) Side finding, outside this project: v1 SRE and the RAG Knowledge Hub use the Sonnet 4.5 profile and would fail with the same access error. | Agent |

## 17. Pending: module lessons not yet applied to this plan

Working rule (from the user): finish Modules 5 to 8 first, then fold their lessons into this plan in one
pass, then continue the build. **The agent must remind the user of this pass right after Module 8 notes are
written.** Modules 1 to 4 are already reflected in sections 5 to 12. Add one Change Log row when the pass is done.
Module notes are in `AI-PLATFORM/modules/`. Apply design principles only; keep the AWS services and no-third-party
decisions already made (steering file, "How module content is applied").

| Module | Candidate changes to this plan | Status |
|---|---|---|
| 5 Domain-specific agents | (a) Record a **measured reliability target** for RCA accuracy (this is a safety-and-liability-adjacent domain, so propose a target class and set it on the golden dataset); (b) write the **four-layer prompt contract** (role and authority, knowledge context, behavioral constraints, communication norms) for each of the five agents as versioned artifacts in Task 7; (c) corpus rules for the runbook store (relevance, accuracy, freshness with updated-at, coverage gaps from low-confidence retrievals; chunking by document type); (d) each agent publishes task schema, output schema and structured out-of-scope errors in its agent card; (e) per-agent evaluation sets plus a full-journey set | Not applied |
| 6 Agent orchestration | (a) **Idempotency keys** (execution id plus step number) on tool calls and any state-changing step; (b) **semantic versioning with aliases** for the five agents and the Gateway tool schemas, with "breaking" defined by the evaluation suite; (c) a **dependency declaration file** per agent (tool targets with version ranges, state stores, downstream agents) and a compatibility matrix for the Gateway tools Lambda; (d) **circuit breakers** per dependency with state in a DynamoDB table; (e) concurrency limits at workflow, agent, tool and model levels plus a queue and dead-letter queue between the alarm bus and the trigger; (f) a **runbook table tied to each alarm** (failed-run rate, p95 duration, quality sustained below threshold, dead-letter depth, model error rate, tool error rate); (g) three-layer observability joined by the execution id; (h) push-based progress events for investigations; (i) audit trail fields (initiator, agent versions, inputs and outputs, timestamps, errors); (j) confirm AgentCore versions, aliases and canary routing capability before designing around them | Not applied |
| 7 Agent memory systems | Notes written (`module-07-agent-memory-systems.html`). Candidate changes: (a) a **memory tier map** for the design: in-context (model), session (graph checkpointer, S8 picks the store), shared cross-agent (the DynamoDB investigations table), long-term (AgentCore Memory episodic, semantic and summary), governance; (b) a **history window strategy** for the on-demand chat (hybrid summary plus last-k, token budget); (c) **shared memory rules**: single-table design keyed by investigation id, conditional writes, schema version on every record, strongly consistent reads for coordination state, **per-agent IAM leading-key scoping** on the investigations table; (d) **consolidation**: choose between AgentCore built-in episodic extraction and a self-managed strategy, structured records only, PII redaction (Guardrails) before any long-term write, because logs can carry user data; (e) **tag every memory record** with tenant id, data classification and retention class; (f) **retention tiers** (TTL on session and checkpoint records, bounded investigation history, per-tenant expiry for long-term records); (g) a **right-to-delete path** per tenant across investigations, checkpoints and memory records, tested; (h) decide whether runbook retrieval needs hybrid (keyword plus vector) search, since logs and runbooks are identifier-heavy (error codes, version strings), without adding an always-on search cluster; (i) decide whether a service dependency graph is needed (for three services a small dependency record likely suffices; a graph database would add cost); (j) lineage: runbook chunks carry source, version and ingestion time and answers cite them | Not applied |
| 8 Agent identity and access management | Notes written (`module-08-agent-identity-access-management.html`). Candidate changes: (a) **tenant isolation at the IAM layer wherever a store allows it**: the DynamoDB tables (investigations, change ledger, budgets, checkpoints) get leading-key conditions driven by a per-tenant STS session tag, so the tool layer and agents use **tenant-scoped credentials** minted from the verified tenant claim; CloudWatch Logs, metrics and traces stay code-enforced (hardening option H1, per-tenant log groups, extends the same pattern). New spike candidate **S10**: STS session-tag tenant-scoped credentials for DynamoDB (and logs under H1); (b) **delegation chain in the audit trail**: pass the investigation id, tenant and originating user as STS session tags or role session name so CloudTrail shows who started each action; confirm trail integrity validation; decide whether Object Lock on the audit bucket is worth the cost; (c) **permission boundaries** that deny all IAM administration on every agent, tool, trigger and fault-injector role, per-environment role names, and an Access Analyzer policy-generation pass in Task 12; (d) **token lifetime versus investigation duration**: user tokens are about 1 hour, investigations may run longer; define re-authorization checkpoints, the machine-token path for alarm-triggered runs, and what a revoked token does (terminate the investigation); (e) the **two-locks rule** at the Gateway: IAM invoke permission plus a specific OAuth scope per tool (resource-server scopes) alongside the Cedar policy; fold into spike S9 the option of a **per-agent machine token** (client credentials, M2M price VERIFIED at 0.00225 per request) so the Gateway can tell which agent called while a separate tenant claim is carried; (f) **credential rules**: the tools Lambda uses its IAM role only (no stored secrets); per-tenant machine-client secrets for the trigger live in Secrets Manager with CMK and scheduled four-step rotation; nothing in env vars, prompts or memory; (g) **agent-to-agent**: keep per-agent scoped invoke permissions; take agent-card or target URLs from a privileged configuration table; each specialist **trusts but verifies** (delegated scope, parameter bounds, consistency with the investigation state); mTLS is not needed inside one account; (h) **injection defense mapped to four layers** for logs as untrusted input: nothing to steal, no generic HTTP tool and a fixed tool set, Guardrails on tool output, and alarms on guardrail interventions that **auto-suspend** the investigation (new kill-switch control); (i) **red-team cases** for injected content and credential exfiltration in the evaluation suite | Not applied |
| 12 Security and observability | Notes written (`module-12-security-and-observability.html`). The most design-relevant module so far. Candidate changes: (a) **lethal-trifecta check** for SRE v2: private data (telemetry) and untrusted content (logs, runbooks, memory) are present; the external-communication leg must be removed or controlled, so there is **no generic HTTP or notification tool**, recipients (if any) are mapped keys, and the **agent UI must not auto-load external links or images** from model output (rendered Markdown is an exfiltration channel); (b) **taint tracking**: a session that read logs, runbooks or memory is tainted; any state-changing step (proposal save, memory write, any future action) in a tainted session needs a signed approval token; since agents are read-only (D5) this protects mainly **memory writes and proposal records**; add a before-call and after-call hook in the LangGraph tool node; (c) **tool risk tiers** in `contracts/` and the tool manifest (read internal, read untrusted content, write reversible); (d) a **pinned, hashed tool manifest** (tool names, descriptions, schemas) fingerprinted at build time, deployment fails on drift, and the same manifest **generates the Cedar permit rules**; (e) **guardrail on tool results**: add an after-call or Gateway response interceptor check (the prompt-attack filter does not cover tool output), plus checks before memory writes and on retrieved runbook chunks; enforce a guardrail by IAM condition on the model-invoke permission and **pin a numbered guardrail version** in the release manifest; (f) **release manifest and digest**: one manifest per release (model ids, prompts, guardrail version, Cedar policy set, tool manifest) whose digest is a span attribute on every investigation; (g) **security span attributes**: manifest digest, principal hash, session tainted, tool risk tier, guardrail action and policy, policy decision, approval id; (h) **telemetry content policy**: full content only in the account, data protection policy masking at ingestion with unmask permission limited to a security-response role, nothing leaves the account (no collector needed); model invocation logging to a CMK-encrypted S3 bucket with retention; tool audit log and guardrail events kept longer than the 30-day operational logs; (i) **detections** (tainted write, first-time tool denied, URL in arguments, reasoning-step spike, guardrail block bursts, unseen tool sequence, imperative text in memory, tool description changed) as CloudWatch metric filters and alarms, plus an online-evaluation **security sensor** that alerts and never approves; (j) **containment ladder** runbook for the five agents: Cedar forbid, detach Gateway target, revoke tokens and disable the app client, edge rate limit, runtime endpoint rollback, stricter guardrail version, offline; plus the emergency-policy seven-day expiry check and a game day; (k) **egress and network (decision needed)**: the module recommends runtime VPC mode, a network firewall allow-list, a DNS firewall and endpoint policies. Our plan keeps AgentCore runtimes public (F9-A deferred) and no WAF (D16). A managed network firewall is a large always-on cost relative to this budget. Options to cost and decide: runtime VPC mode with security-group egress plus DNS firewall plus endpoint policies, versus accepting public mode with the documented residual risk; new spike **S11**: test for DNS resolution and outbound reachability from the runtime (the module reports a sandbox mode that resolved arbitrary DNS), before choosing; (l) **audit**: enable CloudTrail data events for the AgentCore runtime and gateway resources, log integrity validation, a query for invocations by principal; AWS Config rules for drift (runtime VPC mode if chosen, guardrail version pinned, policy engine in enforce mode on the gateway); release pipeline checks as policy-as-code in `verify.sh`; (m) **supply chain**: Inspector scanning of the tools Lambda and container images as a release gate (cost to check), code signing for the tools Lambda (decide; preventive SCP condition is organization-level, so likely detective only), and pinned tool definitions; (n) **evaluation**: add the module's seven threats as adversarial and red-team categories (including injected logs, poisoned memory records, a changed tool description, an unmapped recipient) | Not applied |
| 9, 10, 11 | Modules not yet provided (data pipelines and lineage; agent exposure and integration; MLOps and development lifecycle). Module 12 already covers part of the security-gate side of 11 | Not written |
| 13, 14 | Not yet provided | Not written |

Other pending items (not module-driven): Task 2 spikes S1, S5, S2 and S3, S9, S4, S8, S7 are waiting for the user's
approval of the throwaway-resource batch and for the registered domain name (needed on day 1, see section 13.1).
