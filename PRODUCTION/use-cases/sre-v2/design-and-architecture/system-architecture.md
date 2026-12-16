# System architecture

Status: Draft v1.0 (migrated from the first design pass) | Date: 2026-11-27 | Depends on: [overview-and-principles.md](overview-and-principles.md); [multi-tenancy.md](multi-tenancy.md); [identity-and-access.md](identity-and-access.md); AI-PLATFORM module notes 2, 3, 4 (`../../../../AI-PLATFORM/modules/`). Sections 5 and 6 are the reference for graphs and data; where the newer documents differ, they win

This is the detailed technical design that expands DESIGN-PLAN sections 5 and 6. If this file and the plan disagree, the plan wins until the plan is edited and logged (see [../README.md](../README.md)). Deviations found while writing are listed in section 12 and in the plan Change Log (v0.2).

Conventions: `<account-id>`, `<domain>`, `<owner>` are placeholders. AWS facts carry a source URL. Anything not read from an AWS source in this task is marked `UNVERIFIED`. Mermaid labels use plain words only.

## 1. Scope and design stance

- Four planes (Module 4): control (supervisor), execution (investigator and specialists), state (AgentCore Memory, DynamoDB, S3), capability (Gateway and the tools Lambda).
- Patterns used (Module 4): centralized supervisor, parallel fan-out per hypothesis, skill dispatch for deterministic tools, handoff pipeline for intake, investigate, propose, record.
- Three layers (Module 2): reasoning (models), orchestration (LangGraph graphs, checkpointers, budgets), tools (Gateway). The model never touches a tool directly. The graph validates each tool request, executes it, writes a checkpoint and returns the observation.
- Every investigation ends in exactly one terminal state: `concluded`, `abstained`, `timed_out`, `rejected`.
- Tenant identity is established once from the token, re-validated at every hop, and never read from a payload field.

## 2. Component catalog

| # | Component | Technology | Purpose | Scales to zero | Stack (planned) |
|---|---|---|---|---|---|
| C1 | Edge | Route 53, ACM, ALB (2 AZ), `authenticate-cognito` rules | TLS, host routing (`app.<domain>`, `ops.<domain>`), login | No (ALB hourly) | `edge` |
| C2 | Storefront | ECS Fargate ARM64, API behind ALB | Tenant-facing workload; writes DynamoDB, enqueues SQS | Yes (desired 0) | `workload` |
| C3 | Inventory | ECS Fargate ARM64 | Internal dependency of storefront | Yes | `workload` |
| C4 | Orders worker | ECS Fargate ARM64, SQS consumer | Background processing | Yes | `workload` |
| C5 | Load generator | ECS Fargate ARM64 (scheduled or on demand) | Per-tenant baseline traffic. Traffic only; all telemetry is real | Yes | `workload` |
| C6 | Fault injector | Lambda invoked by `verify.sh` or the operator | Controlled faults per [workload-and-fault-injection.md](workload-and-fault-injection.md); writes ground-truth manifests | Yes | `faults` |
| C7 | Workload data | DynamoDB (orders, stock), SQS queue | Workload state | n/a on-demand | `workload` |
| C8 | Per-tenant config | SSM Parameter Store (Standard) | Real config changes appear as change events | n/a | `workload` |
| C9 | Telemetry | CloudWatch Logs, Metrics, Application Signals, X-Ray (Transaction Search), alarms | Real signals; CMK, 30-day retention | n/a | `observability` |
| C10 | Change ledger writer | EventBridge rules (ECS, SSM, CloudTrail management events) to Lambda to DynamoDB | Tenant-tagged change events | Yes | `observability` |
| C11 | Log governor | EventBridge `CreateLogGroup` rule to Lambda: sets retention 30 days and the CMK on every new log group | Closes v1 F8-A/F8-B for AgentCore auto-created log groups | Yes | `observability` |
| C12 | Identity | Cognito user pool (Essentials), 3 IdPs, domain, app clients, pre-token Lambda | Login and machine tokens with `tenant_id` | Yes | `identity` |
| C13 | Trigger | EventBridge rule on alarm state change, trigger Lambda | Verify, dedupe, rate limit, budget check, token, invoke supervisor | Yes | `trigger` |
| C14 | Agent UI and BFF | ECS Fargate (FastAPI plus static UI) behind `ops.<domain>` | Investigation list, hypothesis board, proposals, chat, on-demand start | Yes | `ui` |
| C15 | Supervisor | AgentCore Runtime (HTTP, JWT inbound), LangGraph | Intake, budgets, orchestration, final record | Yes | `agents` |
| C16 | Investigator | AgentCore Runtime (A2A), LangGraph | Hypotheses, evidence planning, critic, conclusion or abstention | Yes | `agents` |
| C17 | Telemetry agent | AgentCore Runtime (A2A), LangGraph tool-using | Metrics, logs, traces via Gateway tools | Yes | `agents` |
| C18 | Change agent | AgentCore Runtime (A2A), LangGraph tool-using | Changes, events, runbooks via Gateway tools | Yes | `agents` |
| C19 | Proposal agent | AgentCore Runtime (A2A), LangGraph, **no tools** | Structured fix proposal | Yes | `agents` |
| C20 | Memory | AgentCore Memory (episodic with reflection, semantic, summary) | Cross-session knowledge; actor id `{tenant}:{agent}:{user}` | n/a | `agents` |
| C21 | Gateway | AgentCore Gateway, CustomJWT inbound, request interceptor, Policy engine | MCP tool front door with Cedar authorization | n/a | `tools` |
| C22 | Interceptor | Lambda (ARM64) | Writes verified tenant into context, strips caller tenant field | Yes | `tools` |
| C23 | Tools Lambda | Lambda (ARM64), one handler for 7 tools | Parameterized CloudWatch, X-Ray, ledger and S3 reads. Only reader of telemetry | Yes | `tools` |
| C24 | Guardrail | Bedrock Guardrail `sre2-dev-guardrail` | Input, tool-output and final-answer screening | n/a | `guardrails` |
| C25 | Judge Lambda | Lambda (ARM64) calling the judge model | Online and offline scoring, writes scores as metrics | Yes | `evals` |
| C26 | Eval runner | Python scripts under `evals/`, run from the operator machine by `verify.sh` | Replay and live campaigns, baselines, gates | Yes | `evals` |
| C27 | Stores | DynamoDB tables, S3 buckets (section 6, 7) | State | n/a | `data` |
| C28 | Security and cost controls | KMS CMK, Budgets, alarms, dashboards, data protection policy | Plan sections 7 and 10 | n/a | `foundation`, `observability` |

Count note: the plan (section 14) says "six AgentCore runtimes" while section 5.4 lists five agents. This design has **five** agent runtimes (C15 to C19). The judge is a Lambda (C25), not a runtime. Logged in the plan Change Log (v0.2).

### 2.1 Overview diagram

```mermaid
flowchart LR
  subgraph Edge
    OP[Operator browser] --> ALB[ALB HTTPS Cognito auth]
    TU[Tenant users] --> ALB
  end
  subgraph Workload
    ALB --> SF[storefront]
    SF --> INV[inventory]
    SF --> Q[SQS] --> WK[orders worker]
    SF --> DDB[(workload DynamoDB)]
    LG[load generator] --> SF
    FI[fault injector] -.-> SF
  end
  SF --> CW[(CloudWatch)]
  INV --> CW
  WK --> CW
  CW --> EB[EventBridge] --> TR[Trigger Lambda]
  ALB --> BFF[Agent UI and BFF]
  BFF --> SUP[Supervisor]
  TR --> SUP
  SUP --> IVS[Investigator]
  IVS --> TEL[Telemetry agent]
  IVS --> CHG[Change agent]
  IVS --> PRP[Proposal agent]
  TEL --> GW[Gateway Policy Interceptor]
  CHG --> GW
  GW --> TL[Tools Lambda]
  TL --> CW
  TL --> LED[(Change ledger)]
  TL --> RB[(Runbooks S3)]
  SUP --> MEM[(AgentCore Memory)]
  IVS --> MEM
```

## 3. Trust boundaries

| ID | Boundary | Who authenticates | What crosses | Detailed analysis |
|---|---|---|---|---|
| TB1 | Browser to ALB | Cognito hosted UI via ALB `authenticate-cognito` | HTTPS requests, session cookie | [01-threat-model.md](../security/01-threat-model.md) section 3.1 |
| TB2 | ALB to BFF (and to storefront) | ALB injects identity headers; target accepts traffic only from the ALB security group | Headers carrying tokens | 3.2 |
| TB3 | BFF to Supervisor runtime | Runtime `CustomJWTAuthorizer` validates the user access token | Access token, investigation request | 3.3 |
| TB4 | Trigger Lambda to Supervisor runtime | Same authorizer, per-tenant machine token | Machine token, alarm context | 3.4 |
| TB5 | Runtime to runtime (A2A) | Each runtime's `CustomJWTAuthorizer` plus IAM `InvokeAgentRuntime` scoped per caller | Forwarded token, A2A envelope | 3.5 |
| TB6 | Agent to Gateway | Gateway `CustomJWT` authorizer, then Policy, then interceptor | Token, MCP `tools/call` | 3.6 |
| TB7 | Gateway to tools Lambda | Gateway service role invokes the Lambda; Lambda resource policy allows only that role | `tool_invocation` event | 3.7 |
| TB8 | Tools Lambda to CloudWatch, X-Ray, DynamoDB, S3 | IAM role of the Lambda | Parameterized queries | 3.8 |
| TB9 | Agent to Memory and checkpoint store | IAM role of the runtime, actor id and thread id carry the tenant | Events, records | 3.9 |
| TB10 | Telemetry content to model context | None: log text is untrusted data | Tool output | 3.10 |
| TB11 | Fault injector to workload | Dedicated role; agents have an explicit deny on it | Config and deploy changes | 3.11 |
| TB12 | Operator tooling to account | Operator IAM role, change sets | CloudFormation, scripts | Runbooks |

```mermaid
flowchart TB
  subgraph Internet
    B[Browser]
  end
  subgraph PublicEdge[Public edge]
    A[ALB]
  end
  subgraph PrivateVPC[Private subnets]
    S[storefront inventory worker]
    U[BFF]
  end
  subgraph AgentCorePlane[AgentCore managed]
    R[Five runtimes]
    G[Gateway Policy]
    M[Memory]
  end
  subgraph AccountServices[Account services]
    L[Lambdas]
    D[(DynamoDB S3)]
    C[(CloudWatch)]
  end
  B -->|TB1| A
  A -->|TB2| S
  A -->|TB2| U
  U -->|TB3| R
  L -->|TB4| R
  R -->|TB5| R
  R -->|TB6| G
  G -->|TB7| L
  L -->|TB8| C
  L -->|TB8| D
  R -->|TB9| M
  R -->|TB9| D
  C -->|TB10| R
```

## 4. Sequence diagrams

### 4.1 Operator login

Sources: the first draft used ALB authentication; D28 replaced it with OIDC in the BFF (see the login flow in [../security/03-request-response-security-flow.md](../security/03-request-response-security-flow.md)). Pre-token behavior by S1 (ADR-0011). Until those pass, header names and refresh behavior are expectations from https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-authenticate-users.html and https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html.

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as ALB
  participant H as Cognito hosted UI
  participant I as IdP native Okta or Entra
  participant P as Pre token Lambda
  participant R as Tenant registry
  participant U as BFF
  B->>A: GET ops domain
  A->>B: redirect to hosted UI
  B->>H: choose sign in method
  H->>I: authenticate user
  I->>H: assertion or credentials ok
  H->>P: pre token event with IdP name
  P->>R: lookup tenant by IdP name
  R->>P: tenant id and role
  alt no mapping
    P->>H: error so no token is issued
  else mapped
    P->>H: add tenant_id and role claims
  end
  H->>B: redirect with code
  B->>A: code
  A->>H: exchange code
  H->>A: tokens
  A->>B: session cookie
  B->>A: request with cookie
  A->>U: forward with identity headers
  U->>U: verify token signature and tenant claim
```

Rules: the user never selects a tenant. The BFF refuses any request whose verified token has no `tenant_id`. Native users get `custom:tenant_id` only by admin action; the UI app client has no write permission on that attribute (tested in S1).

### 4.2 Alarm triggered investigation

```mermaid
sequenceDiagram
  participant CW as CloudWatch alarm
  participant EB as EventBridge
  participant T as Trigger Lambda
  participant G as Guard table
  participant C as Cognito
  participant S as Supervisor
  participant N as Investigator
  participant TA as Telemetry agent
  participant CA as Change agent
  participant PA as Proposal agent
  participant GW as Gateway
  participant IV as Investigations table
  CW->>EB: alarm state change to ALARM
  EB->>T: event
  T->>T: map alarm name to tenant using registry
  T->>G: conditional put dedupe key for window
  alt duplicate
    T->>IV: record rejected duplicate
  else new
    T->>G: increment rate counter and check daily budget
    alt over limit
      T->>IV: record rejected with reason
    else allowed
      T->>C: client credentials token for tenant client cached
      T->>IV: put status queued
      T->>S: invoke with token and alarm context
      S->>S: validate token claims and set budgets
      S->>N: A2A start investigation
      N->>N: generate hypotheses
      par per hypothesis
        N->>TA: A2A gather evidence
        TA->>GW: tool calls
        GW->>TA: results
      and
        N->>CA: A2A collect changes
        CA->>GW: tool calls
        GW->>CA: results
      end
      N->>N: evaluate and critic, loop within limits
      N->>PA: A2A propose fix
      PA->>N: proposal object
      N->>S: conclusion or abstention
      S->>IV: write terminal record and usage
      S->>G: add actual spend to daily budget
    end
  end
```

The trigger Lambda does not wait for the investigation. The supervisor runs asynchronously; the trigger records `queued` and the supervisor moves it to `running` and to a terminal state. A dead-man check (EventBridge schedule every 5 minutes, same trigger Lambda in sweep mode) moves any investigation `running` longer than the wall-clock limit plus a grace period to `timed_out` and raises the stalled-investigation alarm (closes v1 P5-REL).

### 4.3 On-demand investigation and follow-up chat

```mermaid
sequenceDiagram
  participant O as Operator
  participant U as BFF
  participant S as Supervisor
  participant N as Investigator
  participant M as Memory
  participant IV as Investigations table
  participant CH as Chat table
  O->>U: start investigation with question and optional service
  U->>U: verify token and tenant, rate limit per user
  U->>S: invoke with the user access token
  S->>IV: put running
  S->>M: retrieve episodes for tenant actor
  S->>N: A2A start investigation
  N->>S: record or abstention
  S->>IV: write terminal record
  S->>U: stream progress events
  U->>O: hypothesis board updates
  O->>U: follow up question about investigation
  U->>CH: append user message
  U->>S: invoke answer followup with investigation id
  S->>IV: read record for the same tenant only
  S->>N: A2A answer followup with record excerpt
  N->>S: grounded answer or request for new evidence
  S->>CH: append assistant message
  S->>U: answer
```

Follow-up answers are grounded in the stored record. If the question needs new telemetry, the supervisor starts a bounded sub-investigation under the same investigation id with its own budget. A chat turn has the same token and tool caps as an investigation step.

### 4.4 Tool call through the Gateway (interceptor and Cedar)

```mermaid
sequenceDiagram
  participant A as Telemetry agent
  participant GW as Gateway authorizer
  participant PE as Policy engine Cedar
  participant IC as Request interceptor
  participant TL as Tools Lambda
  participant CW as CloudWatch
  participant AU as Audit log
  A->>GW: tools call logs with token and arguments
  GW->>GW: validate signature issuer client and required claims
  alt invalid token
    GW->>A: 401 and no downstream call
  else valid
    GW->>PE: authorize principal claims tool and input
    alt denied
      PE->>AU: decision deny with reason
      PE->>A: policy denied
    else permitted
      PE->>AU: decision permit
      GW->>IC: request with headers enabled
      IC->>IC: set context tenant from claim and strip caller tenant field
      IC->>TL: tool invocation event
      TL->>TL: validate arguments against schema
      TL->>TL: build query from fixed template with tenant filter
      TL->>CW: start query and poll with limits
      CW->>TL: rows
      TL->>TL: allow list fields and cap rows and mark untrusted
      TL->>AU: log query id tenant caller argument hash
      TL->>A: tool response through Gateway
    end
  end
```

Order of checks (token, Policy, interceptor) is the expected order; spikes S2 and S3 confirm it (ADR-0012, ADR-0013). If the interceptor runs before Policy, the Cedar tenant-equals-claim rule is tested on its own in S3. Sources: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors.html and https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html.

## 5. Investigation lifecycle and agent graphs

### 5.1 Investigation lifecycle state machine

```mermaid
stateDiagram-v2
  [*] --> queued: trigger or UI accepts
  [*] --> rejected: duplicate rate limit budget or concurrency
  queued --> running: supervisor starts
  queued --> timed_out: never started within grace
  running --> concluded: one hypothesis confirmed with evidence
  running --> abstained: evidence insufficient or conflicting
  running --> timed_out: wall clock token cap tool cap or stall
  concluded --> [*]
  abstained --> [*]
  timed_out --> [*]
  rejected --> [*]
```

| State | Entered when | `terminal_reason` values | Stored | Alarm or metric |
|---|---|---|---|---|
| `queued` | Record written, supervisor not yet started | none | investigations | Age alarm if over 2 minutes |
| `running` | Supervisor passed validation | none | investigations plus checkpoints | Wall-clock alarm |
| `concluded` | Exactly one hypothesis `confirmed`, conclusion cites evidence | `completed` | record plus memory write | `InvestigationsConcluded` |
| `abstained` | No hypothesis confirmed, or conflict unresolved | `no_evidence`, conflicting evidence (reason in conclusion) | record. Not written to memory as fact | `InvestigationsAbstained` |
| `timed_out` | Any limit reached | `wall_clock`, `token_budget`, `tool_call_cap`, `recursion_limit`, `internal_error`, stalled | partial record with evidence so far | `InvestigationsTimedOut`, alarm |
| `rejected` | Refused before start | `duplicate`, `rate_limited`, `daily_budget`, `concurrency`, `guardrail` | minimal record | `InvestigationsRejected`, alarm on daily budget |

Limits (starting values, PLACEHOLDER to calibrate from baseline): wall clock 600 s, token cap 500,000 input and 50,000 output (about 2.25 USD, see [cost-and-capacity.md](cost-and-capacity.md)), tool-call cap 40, recursion limit 40 per graph, concurrency 2 per tenant and 4 global.

### 5.2 Shared graph rules (all agents)

- **State**: Pydantic models serialised by the checkpointer. Every state has `investigation_id`, `budget` (tokens, tool calls, deadline), `step_count`, `errors`. No tenant field in state that the graph could use for authorization; tenant comes from the request context built from the verified token.
- **Checkpointer**: durable, thread id `{tenant_id}:{investigation_id}:{agent}`. Which saver is used is decided by S8 (default `DynamoDBSaver`).
- **Node wrapper**: every node runs under `timeout`, retry with exponential backoff and jitter (2 retries, base 1 s, cap 8 s) for retryable errors only, decrements budgets and emits a span with tenant, session and investigation id.
- **Structured output**: model calls that feed another node use schema-constrained output (Converse tool-use or JSON schema), validated with Pydantic. Invalid output gets one repair attempt, then a structured error.
- **Guardrail**: applied to model input and output at the Bedrock invocation for every agent, and to tool output before it enters context (ApplyGuardrail).
- **Terminal handling**: any node raising a budget error routes to the agent's `finalize` node, which returns an `a2a_error` or `a2a_abstention` rather than throwing.

### 5.3 Supervisor graph

```mermaid
flowchart TD
  S0[validate request] --> S1[load tenant context and budgets]
  S1 --> S2[retrieve memory episodes]
  S2 --> S3[call investigator]
  S3 --> S4{reply type}
  S4 -->|response| S5[record result]
  S4 -->|abstention| S5
  S4 -->|error| S6{retry allowed}
  S6 -->|yes| S3
  S6 -->|no| S7[finalize timed out]
  S5 --> S8[write memory if concluded]
  S8 --> S9[update spend and return]
  S7 --> S9
```

| Item | Detail |
|---|---|
| Nodes | `validate_request`, `load_context`, `retrieve_memory`, `call_investigator`, `record_result`, `write_memory`, `finalize` |
| State fields | `investigation_id`, `trigger`, `question`, `service_hint`, `episodes`, `investigator_reply`, `status`, `terminal_reason`, `budget`, `usage`, `errors` |
| Edges | Linear to `call_investigator`; conditional on reply type; one retry edge for retryable errors |
| Model | Sonnet-class for intake only when the request is free text; otherwise no LLM call (alarm path is deterministic) |
| Limits | 1 retry of the investigator, overall deadline from budget, recursion limit 20 |
| Conflict rule | Supervisor never overrides the investigator. If the investigator returns `concluded` but the record fails schema checks, status is `timed_out` with `internal_error` |

### 5.4 Investigator graph (hypothesis driven, parallel fan-out)

```mermaid
flowchart TD
  I0[intake and seed] --> I1[generate hypotheses]
  I1 --> I2[plan evidence per hypothesis]
  I2 --> I3[fan out evidence tasks]
  I3 --> I4[collect and validate replies]
  I4 --> I5[critic evaluates]
  I5 --> I6{decision}
  I6 -->|one confirmed| I7[conclude]
  I6 -->|need more and rounds left| I2
  I6 -->|conflict or none| I8[abstain]
  I7 --> I9[call proposal agent]
  I9 --> I10[assemble record]
  I8 --> I10
```

| Item | Detail |
|---|---|
| Nodes | `intake_seed` (call `alarm_context` through the change agent or directly seeds from the request), `generate_hypotheses` (2 to 5, category from the closed set), `plan_evidence`, `fan_out` (A2A calls in parallel with `Send`), `collect`, `critic`, `decide`, `conclude`, `abstain`, `call_proposal`, `assemble` |
| State fields | `hypotheses[]`, `evidence{hypothesis_id: []}`, `round`, `seed_signals`, `critic_notes`, `decision`, `conclusion`, `proposal`, `budget`, `usage` |
| Edges | `decide` routes to `conclude`, back to `plan_evidence`, or to `abstain` |
| Limits | Maximum 5 hypotheses, maximum 3 rounds, maximum 6 concurrent A2A calls, per-call deadline 90 s, overall deadline from budget |
| Decision rules (code, not model) | Confirm only if the critic marks it `confirmed` and at least two evidence items with strength 2 or more from two different tools support it and none refutes it with strength 3. Exactly one hypothesis may be confirmed. Otherwise abstain |
| Conflict resolution | If specialists disagree (evidence supports and refutes with equal strength) the conservative result wins: the hypothesis becomes `inconclusive`, and if it was the only candidate the run abstains with reason `conflicting_evidence` |
| Memory | Retrieved at intake by the supervisor and passed as context excerpts. Write after conclusion only for `concluded` runs with confidence above a PLACEHOLDER 0.7 |
| Models | Sonnet-class for hypotheses, critic and conclusion. Small model for evidence summarisation |

### 5.5 Telemetry agent graph (tool using, bounded)

```mermaid
flowchart TD
  T0[parse task] --> T1[reason choose tool]
  T1 --> T2{tool call}
  T2 -->|yes| T3[validate against schema]
  T3 --> T4[call Gateway tool]
  T4 --> T5[guardrail and summarise output]
  T5 --> T6{budget left and need more}
  T6 -->|yes| T1
  T6 -->|no| T7[produce evidence objects]
  T2 -->|no| T7
  T7 --> T8[validate reply schema]
```

| Item | Detail |
|---|---|
| Tools | `metrics`, `logs`, `traces` (Gateway MCP tools). No other tools |
| State fields | `task`, `messages` (bounded), `tool_calls_used`, `tool_results[]` (summaries plus `query_id`), `evidence[]`, `budget` |
| Limits | 6 tool calls per hypothesis task, recursion limit 16, per-tool timeout 25 s, retry on `timeout` and `rate_limited` once. Argument validation failure counts as a tool call |
| Output | List of `evidence` objects (contracts) or `a2a_abstention` if nothing relevant is found. Never free text |
| Instruction hygiene | System prompt states that tool output is data. Tool results enter the context inside a delimited block with the `untrusted_content` flag, after guardrail screening |

### 5.6 Change agent graph

Same shape as 5.5 with tools `changes`, `events`, `runbooks`, `alarm_context`. Limits: 5 tool calls, recursion limit 14. Output: evidence objects about changes and events, plus runbook excerpts attached as `neutral` evidence with the runbook id. Runbook text is untrusted input like logs.

### 5.7 Proposal agent graph (no tools)

```mermaid
flowchart TD
  P0[validate input] --> P1[draft proposal]
  P1 --> P2[validate proposal schema]
  P2 --> P3{valid}
  P3 -->|yes| P4[check evidence ids exist]
  P3 -->|no and repair left| P1
  P3 -->|no| P5[return error]
  P4 --> P6[return proposal]
```

| Item | Detail |
|---|---|
| Nodes | `validate_input`, `draft`, `validate_schema`, `check_evidence_ids`, `finalize` |
| Limits | 1 model call plus 1 repair, no tools, no memory writes, deadline 60 s |
| Hard rules (code) | `requires_human_approval: true`, `executed: false` (schema constants). Every step carries a risk level and reversibility. Every proposal cites at least one evidence id that exists in the investigation. A proposal for an abstained investigation is not requested |

## 6. Data model

Naming: `sre2-<env>-<purpose>`. All tables on-demand, SSE with the CMK, point-in-time recovery off in dev (cost), deletion protection on. Tenant is the first key component wherever the item is tenant data.

### 6.1 `sre2-<env>-tenants` (tenant registry)

| Item | Detail |
|---|---|
| PK | `tenant_id` (S) |
| Attributes | `display_name`, `idp_name` (Cognito identity provider name or `COGNITO`), `idp_type` (`native`, `oidc`, `saml`), `services` (list), `log_groups` (map service to log group name), `alarm_prefix`, `daily_budget_usd`, `max_concurrent`, `status` (`active`, `suspended`), `created_at` |
| GSI | `gsi-idp`: PK `idp_name`. Used by the pre-token Lambda |
| TTL | None |
| Writers | Admin script only (add tenant runbook). No agent role can write |
| Readers | Pre-token Lambda, trigger Lambda, tools Lambda, supervisor (read own tenant) |

### 6.2 `sre2-<env>-investigations`

| Item | Detail |
|---|---|
| PK, SK | `tenant_id` (S), `investigation_id` (S, `inv-` plus lowercase time-sortable id) |
| Attributes | `status`, `terminal_reason`, `trigger_type`, `alarm_name`, `dedupe_key`, `created_at`, `started_at`, `ended_at`, `record` (map, investigation record, bounded by schema limits so under 300 KB; larger records are stored in S3 and `record_s3_key` is set), `usage`, `versions`, `ttl_epoch` |
| GSI `gsi-status-time` | PK `tenant_id`, SK `status_created` (string `<status>#<created_at>`). Lists running investigations for concurrency and the stalled sweep |
| TTL | `ttl_epoch`, 180 days (PLACEHOLDER) |
| Conditional writes | Status transitions use conditions (`queued` to `running` to terminal; terminal is immutable) |

### 6.3 `sre2-<env>-changes` (change ledger)

| Item | Detail |
|---|---|
| PK, SK | `scope_service` (S: `<tenant_id>#<service>` for tenant-specific config changes, `_shared#<service>` for service-level changes such as a deploy), `ts_change` (S: `<iso time>#<change_id>`) |
| Attributes | `change_type`, `actor_role`, `summary`, `before`, `after`, `source`, `source_event_id`, `ttl_epoch` |
| GSI `gsi-time` | PK `scope` (`<tenant_id>` or `_shared`), SK `ts_change`. Time-range reads |
| TTL | 90 days |
| Why two scopes | The workload is pooled. A deploy changes the shared service for every tenant and is not tenant data. A per-tenant SSM config change is tenant data and must not be visible to other tenants. The tools Lambda reads `<tenant>#<service>` and `_shared#<service>` only |
| Writer | Change ledger writer Lambda (C10). The fault injector does not write to the ledger; its changes appear through the same real events as any other change, so the ledger never marks them |

### 6.4 `sre2-<env>-guard` (budget, dedupe, rate, concurrency)

| Item kind | PK | SK | Attributes | TTL |
|---|---|---|---|---|
| Dedupe | `DEDUPE#<tenant_id>#<alarm_name>` | `win#<window_start>` | `investigation_id` | window plus 1 hour |
| Daily budget | `BUDGET#<tenant_id>` or `BUDGET#_global` | `day#<yyyymmdd>` | `spent_usd`, `tokens_in`, `tokens_out`, `investigations` (atomic ADD) | 35 days |
| Rate | `RATE#<tenant_id>` | `min#<epoch_minute>` | `count` | 2 hours |
| Concurrency | `CONC#<tenant_id>` or `CONC#_global` | `n` | `running` (atomic ADD with condition), `updated_at` | The stalled sweep repairs counters |

No GSI. Dedupe uses a conditional `PutItem` (attribute_not_exists) so concurrent alarm deliveries create exactly one investigation.

### 6.5 `sre2-<env>-chat`

| Item | Detail |
|---|---|
| PK, SK | `tenant_id#investigation_id` (S), `ts#seq` (S) |
| Attributes | `role` (`user`, `assistant`), `content` (up to 4 KB), `usage`, `ttl_epoch` |
| TTL | 90 days |
| Note | Not in plan section 6; added because the UI needs a transcript. See section 12 |

### 6.6 `sre2-<env>-checkpoints`

Schema owned by the chosen LangGraph checkpointer library (S8). Design constraints: thread id `{tenant_id}:{investigation_id}:{agent}`, TTL 7 days, state over 400 KB offloaded to the artifacts bucket under `checkpoints/<tenant_id>/`, role access limited to the table and prefix. Per-tenant IAM scoping is not possible with a shared agent role; see residual risk R-03.

### 6.7 Workload tables (not part of the platform)

`sre2-<env>-orders` (PK `tenant_id`, SK `order_id`) and `sre2-<env>-stock` (PK `tenant_id`, SK `sku`). On-demand, TTL 7 days on orders to keep the footprint small.

## 7. S3 layout

Three buckets, versioning on, SSE-KMS with the CMK, block public access, bucket policy denying non-TLS, lifecycle rules noted. Names include the account id: `sre2-<env>-<account-id>-<purpose>`.

| Bucket | Prefix | Content | Writers | Readers | Lifecycle |
|---|---|---|---|---|---|
| `data` | `runbooks/<tenant_id>/<service>/<name>.md` | Per-tenant runbooks | Admin script | Tools Lambda | Keep, versioned |
| `data` | `investigations-archive/<tenant_id>/<investigation_id>.json` | Oversized records | Supervisor | BFF, supervisor | 180 days |
| `data` | `replay/captures/<fault_id>/<capture_id>.json` | Replay captures ([contracts.md](contracts.md)) | Eval runner | Eval runner | Keep, versioned |
| `data` | `eval/datasets/<dataset>/<version>/` | Golden, regression, adversarial, abstention, red-team sets | Eval authoring | Eval runner, judge | Keep, versioned |
| `data` | `eval/results/<run_id>/` | Per-run results and scores | Eval runner, judge Lambda | Eval runner | 365 days |
| `data` | `eval/baselines/<agent_version>.json` | Recorded baselines | Eval runner (approved) | `verify.sh` | Keep |
| `groundtruth` | `manifests/<run_id>.json` | Ground-truth manifests | Fault injector only | Eval runner only | Keep. **Bucket policy denies every agent, tools, trigger and BFF role** |
| `artifacts` | `lambda/`, `templates/`, `checkpoints/<tenant_id>/` | Deployment artifacts and checkpoint offload | Deploy script, checkpointer | Deploy, checkpointer | 30 days for checkpoints |

Ground truth sits in its own bucket so that no IAM statement for any agent-side role can accidentally cover it, and a bucket policy `Deny` for those roles makes the separation explicit and testable.

## 8. Naming and tagging

Follows [AI-PLATFORM/standards/README.md](../../../../AI-PLATFORM/standards/README.md): names `{env}-{purpose}`, memory `{runtime}-mem` pattern adapted below, gateways `{env}-{purpose}-gateway`, credential providers `{env}-{system}-{type}`, policies `{effect}-{concern}`. Everything gets the prefix `sre2` so v2 resources never collide with v1 (`sre_agentic_dev_*`) or the RAG hub.

| Resource | Name |
|---|---|
| CloudFormation stacks | `sre2-<env>-foundation`, `-network`, `-data`, `-identity`, `-workload`, `-edge`, `-observability`, `-tools`, `-agents`, `-trigger`, `-ui`, `-evals`, `-faults` |
| AgentCore runtimes (underscores, matching what v1 deployed) | `sre2_<env>_supervisor`, `sre2_<env>_investigator`, `sre2_<env>_telemetry`, `sre2_<env>_change`, `sre2_<env>_proposal` (name character rules UNVERIFIED; v1 used the same style) |
| AgentCore Memory | `sre2_<env>_memory` (one shared memory per plan 5.6; the standard's `{runtime}-mem` is for per-runtime memories) |
| Gateway, targets | `sre2-<env>-tools-gateway`, target `sre2-<env>-tools-lambda` |
| Policy engine and policies | `sre2_<env>_policy`; `permit-readonly-tools`, `forbid-cross-tenant`, `forbid-large-window` |
| Guardrail | `sre2-<env>-guardrail` |
| Cognito | pool `sre2-<env>-users`; IdPs `okta-t2`, `entra-t3`; clients `sre2-<env>-ui`, `sre2-<env>-m2m-<tenant_id>`; resource server `sre2` with scope `investigate` |
| Credential providers | `<env>-cognito-m2m` (only if AgentCore Identity is used for outbound tokens) |
| Lambdas | `sre2-<env>-tools`, `-interceptor`, `-pretoken`, `-trigger`, `-judge`, `-ledger-writer`, `-log-governor`, `-fault-injector` |
| DynamoDB | `sre2-<env>-tenants`, `-investigations`, `-changes`, `-guard`, `-chat`, `-checkpoints` |
| Alarms | `sre2-<env>-<tenant_id>-<service>-<signal>` for workload alarms; `sre2-<env>-platform-<signal>` for platform alarms |
| Log groups | AgentCore creates `/aws/bedrock-agentcore/runtimes/<runtime id>-DEFAULT` (name from v1 observation); Lambdas `/aws/lambda/sre2-<env>-*`; workload `/sre2/<env>/<service>` |
| CloudWatch namespace | `Sre2/Platform` (platform metrics), `Sre2/Workload` (workload metrics with `Tenant` dimension) |

Tags on every taggable resource:

| Tag | Value |
|---|---|
| `usecase` | `sre-v2` |
| `component` | AgentCore resources: `runtime`, `gateway`, `memory`, `identity`, `observability`, `evaluations`, `guardrails` (standard values). Resources outside the standard list use `workload`, `network`, `data`, `edge`, `trigger`, `tools`, `security`, `cost` (extension noted in section 12) |
| `env` | `dev` (later `staging`, `prod`) |
| `owner` | `<owner>` |
| `cost-center` | `<cost-center>` |
| `data-classification` | `internal` for platform, `tenant-confidential` for telemetry and investigations, `restricted` for ground truth |
| `spike` | Only on spike resources |

Cost allocation tags `usecase` and `component` must be activated in Billing (user action, needed for the Budget by tag).

## 9. Network layout

Dedicated VPC. CIDR choice: read-only `describe-vpcs` on 2026-11-27 showed existing VPCs in the account using 10.20.0.0/16, 10.40.0.0/16, 10.50.0.0/16 and 172.31.0.0/16 (default). `10.60.0.0/16` is used (no overlap found; re-check in Task 3).

| Subnet | AZ | CIDR | Route table | Contents |
|---|---|---|---|---|
| public-a | us-east-1a | 10.60.0.0/24 | rt-public | ALB node, NAT gateway |
| public-b | us-east-1b | 10.60.1.0/24 | rt-public | ALB node |
| private-a | us-east-1a | 10.60.10.0/24 | rt-private-a | Fargate tasks |
| private-b | us-east-1b | 10.60.11.0/24 | rt-private-b | Fargate tasks (second AZ for resilience if desired) |

Route tables:

| Route table | Routes |
|---|---|
| rt-public | 10.60.0.0/16 local; 0.0.0.0/0 to internet gateway |
| rt-private-a | local; 0.0.0.0/0 to NAT in public-a; S3 prefix list to the S3 gateway endpoint; DynamoDB prefix list to the DynamoDB gateway endpoint |
| rt-private-b | same as rt-private-a (NAT is single-AZ: traffic from private-b crosses AZs, an accepted dev trade-off, inter-AZ charge UNVERIFIED U9) |

Gateway endpoints (S3, DynamoDB) have no hourly charge according to AWS docs (https://docs.aws.amazon.com/vpc/latest/privatelink/gateway-endpoints.html, not re-read in this task: UNVERIFIED). The DynamoDB endpoint is an addition to plan 5.9 that keeps DynamoDB traffic off the 0.045 per GB NAT path. No interface endpoints.

Security groups (all egress restricted except where noted):

| SG | Ingress | Egress |
|---|---|---|
| `sg-alb` | 443 from 0.0.0.0/0 (optionally restricted to operator CIDRs for `ops.<domain>` via listener rule condition; decision Q6) | TCP 8080 to `sg-storefront`, TCP 8000 to `sg-bff` |
| `sg-storefront` | 8080 from `sg-alb` | 8081 to `sg-inventory`; 443 to 0.0.0.0/0 via NAT (AWS APIs) |
| `sg-inventory` | 8081 from `sg-storefront` | 443 via NAT |
| `sg-worker` | none | 443 via NAT |
| `sg-loadgen` | none | 443 to the public ALB DNS name via NAT (the generator hits the real front door) |
| `sg-bff` | 8000 from `sg-alb` | 443 via NAT (AgentCore, Cognito JWKS) |

Lambdas (tools, interceptor, trigger, judge, pre-token) run outside the VPC (they call public AWS service endpoints), which avoids NAT traffic and cold-start ENI cost. AgentCore runtimes use public network mode, gated by JWT (plan 5.9; residual risk R-07). Service-to-service discovery between storefront and inventory: Cloud Map private DNS or ECS Service Connect (cost UNVERIFIED U10) with fallback to an internal ALB target group path.

## 10. IAM role inventory

Rules: one role per runtime and per Lambda; no `*` in `Action`; `Resource` is an ARN or ARN pattern with the stack prefix, except the rows listed in section 10.3 (service limitations), each of which has a compensating condition or control. Conditions use `aws:SourceAccount`, `aws:SourceArn`, `cloudwatch:namespace`, `kms:ViaService` and `dynamodb:LeadingKeys` where the service supports them. Exact ARNs are generated by the stacks; `<…>` denotes a stack output. All action names below are from the IAM service authorization reference as I know it and must be validated with IAM Access Analyzer `validate-policy` in Task 3 (UNVERIFIED in this pass).

### 10.1 Runtime roles (trust: `bedrock-agentcore.amazonaws.com` with `aws:SourceAccount` and `aws:SourceArn` for the runtime)

Common statements (all five runtimes):

| Sid | Actions | Resource | Condition |
|---|---|---|---|
| EcrPull | `ecr:BatchGetImage`, `ecr:GetDownloadUrlForLayer` | The one repository ARN for that agent | none |
| LogsOwnGroup | `logs:CreateLogStream`, `logs:PutLogEvents` | `…:log-group:/aws/bedrock-agentcore/runtimes/<own runtime id>-*:log-stream:*` | none |
| MetricsNamespace | `cloudwatch:PutMetricData` | none supported | `StringEquals cloudwatch:namespace = Sre2/Platform` (restores the v1 F7-C condition) |
| Model | `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream` | Inference profile ARN(s) and the underlying foundation model ARNs for the tier the agent uses (section 10.1 table below) | none |
| Guardrail | `bedrock:ApplyGuardrail` | `…:guardrail/<sre2 guardrail id>` | none |
| KmsUse | `kms:Decrypt`, `kms:GenerateDataKey` | The CMK ARN | `kms:ViaService` limited to dynamodb, s3, logs in us-east-1 |
| WorkloadIdentity | `bedrock-agentcore:GetWorkloadAccessToken`, `bedrock-agentcore:GetWorkloadAccessTokenForJWT` | Own workload identity ARN | none |

Per-agent additions:

| Role | Additional actions | Resource scoping | Conditions and notes |
|---|---|---|---|
| `sre2-<env>-rt-supervisor` | `bedrock-agentcore:InvokeAgentRuntime` | Investigator runtime ARN and its endpoint only (`…:runtime/sre2_<env>_investigator/*`) | Not the other agents (closes F3-A/F7-A) |
| | `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `Query` | `sre2-<env>-investigations` and its `gsi-status-time` index; `sre2-<env>-guard`; `sre2-<env>-chat` | Code adds tenant to every key. LeadingKeys cannot bind a shared role to one tenant (R-03) |
| | `dynamodb:GetItem` | `sre2-<env>-tenants` | |
| | `bedrock-agentcore:CreateEvent`, `ListEvents`, `RetrieveMemoryRecords` | `…:memory/<memory id>` | Actor id prefix is `{tenant}:supervisor:`; ABAC condition key name UNVERIFIED (spike S8 and Task 7) |
| | `s3:PutObject`, `s3:GetObject` | `…-data/investigations-archive/*` | |
| `sre2-<env>-rt-investigator` | `bedrock-agentcore:InvokeAgentRuntime` | Telemetry, change and proposal runtime ARNs only | Not supervisor (no upward calls) |
| | `bedrock-agentcore:CreateEvent`, `ListEvents`, `RetrieveMemoryRecords` | Memory ARN | Actor id prefix `{tenant}:investigator:` |
| | Checkpoint access (`dynamodb:GetItem`, `PutItem`, `Query`, `BatchWriteItem`) | `sre2-<env>-checkpoints`; `s3:GetObject`, `PutObject` on `…-artifacts/checkpoints/*` | Saver decided in S8 |
| `sre2-<env>-rt-telemetry` | Checkpoint access as above | | Calls the Gateway over HTTPS with the forwarded token: no IAM action for that call. Network egress only |
| `sre2-<env>-rt-change` | Checkpoint access as above | | Same |
| `sre2-<env>-rt-proposal` | none beyond common | | No tools, no memory, no checkpoints (stateless, one-shot) |

Model access per tier (values are inference-profile ARNs from stack parameters, so changing a model is a parameter change):

| Role | Models |
|---|---|
| supervisor | Small model only (intake text) |
| investigator, telemetry, change, proposal | Sonnet-class profile and the small model profile |
| judge Lambda (section 10.2) | Judge model only |

Explicit denies attached to all five runtime roles: any action on the `groundtruth` bucket and `sre2-<env>-fault-injector`, `ssm:PutParameter`, `ecs:*` mutating actions, `iam:*`. (Defense in depth, since none are allowed anyway; makes the intent testable.)

### 10.2 Lambda and service roles

| Role | Trust | Actions | Resource scoping | Conditions |
|---|---|---|---|---|
| `sre2-<env>-lambda-tools` | lambda | `logs:StartQuery`, `GetQueryResults`, `StopQuery`, `DescribeQueries` | Log groups of the registered workload services (`/sre2/<env>/*` ARNs listed from stack parameters) | See 10.3 for `GetQueryResults` and `StopQuery` |
| | | `cloudwatch:GetMetricData`, `DescribeAlarms`, `DescribeAlarmHistory` | See 10.3 | `cloudwatch:namespace` is not a condition for reads; code allow-lists metric names and the `Sre2/Workload` namespace |
| | | `xray:GetTraceSummaries`, `BatchGetTraces`, `GetServiceGraph` | See 10.3 | |
| | | `dynamodb:Query` | `sre2-<env>-changes` and its GSI; `sre2-<env>-tenants` (`GetItem`) | |
| | | `s3:GetObject`, `s3:ListBucket` | `…-data/runbooks/*` | `s3:prefix` condition on ListBucket: `runbooks/*` |
| | | `logs:CreateLogStream`, `PutLogEvents` | Own log group | |
| | | `kms:Decrypt`, `kms:GenerateDataKey` | CMK | `kms:ViaService` |
| `sre2-<env>-lambda-interceptor` | lambda | logs write; `dynamodb:GetItem` on tenants (optional validation); `kms:Decrypt` | own group, tenants table, CMK | |
| `sre2-<env>-lambda-pretoken` | lambda | `dynamodb:Query` on `sre2-<env>-tenants/index/gsi-idp`, `GetItem`; logs write; `kms:Decrypt` | those only | Resource policy lets only the Cognito user pool invoke (`lambda:InvokeFunction` from `cognito-idp.amazonaws.com` with `aws:SourceArn` = pool) |
| `sre2-<env>-lambda-trigger` | lambda | `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `Query` | tenants, investigations, guard | |
| | | `secretsmanager:GetSecretValue` | The three per-tenant M2M client secret ARNs | |
| | | `bedrock-agentcore:InvokeAgentRuntime` | Supervisor runtime ARN only | Resource policy: only EventBridge rule ARNs and the sweep schedule invoke it |
| | | `cloudwatch:PutMetricData` | none supported | `cloudwatch:namespace = Sre2/Platform` |
| `sre2-<env>-lambda-ledger-writer` | lambda | `dynamodb:PutItem` | `sre2-<env>-changes` | Only EventBridge invokes |
| `sre2-<env>-lambda-log-governor` | lambda | `logs:PutRetentionPolicy`, `logs:AssociateKmsKey`, `logs:DescribeLogGroups` | Log group ARNs matching `/aws/bedrock-agentcore/*`, `/aws/lambda/sre2-<env>-*`, `/sre2/<env>/*` | CMK key policy lets `logs.<region>.amazonaws.com` use the key for those groups |
| `sre2-<env>-lambda-judge` | lambda | `bedrock:InvokeModel` | Judge model ARN only | Not the agents' models (independence is also an IAM fact) |
| | | `s3:GetObject`; `s3:PutObject` | `…-data/eval/*` | |
| | | `cloudwatch:PutMetricData` | none supported | namespace `Sre2/Eval` |
| `sre2-<env>-lambda-fault-injector` | lambda | `ecs:UpdateService`, `ecs:RegisterTaskDefinition`, `ecs:DescribeServices`, `ecs:DescribeTaskDefinition`, `ecs:RunTask`, `ecs:StopTask` | The workload cluster and services of this stack | `iam:PassRole` limited to the workload task roles with `iam:PassedToService = ecs-tasks.amazonaws.com` |
| | | `ssm:PutParameter`, `ssm:GetParameter` | `/sre2/<env>/tenants/*` | |
| | | `sqs:SetQueueAttributes`, `sqs:GetQueueAttributes` | Workload queue | |
| | | `s3:PutObject` | `…-groundtruth/manifests/*` | Only role with write access to that bucket |
| `sre2-<env>-gateway-service` | `bedrock-agentcore` | `lambda:InvokeFunction` | Tools Lambda and interceptor Lambda ARNs | `aws:SourceArn` = this gateway |
| `sre2-<env>-ecs-exec` | ecs-tasks | ECR pull for workload and BFF repos; logs write to `/sre2/<env>/*`; `secretsmanager:GetSecretValue` for ALB client secret only if used | repo and log group ARNs | |
| `sre2-<env>-task-storefront` | ecs-tasks | `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `Query` on workload tables; `sqs:SendMessage`; `ssm:GetParameter`, `GetParametersByPath` on `/sre2/<env>/tenants/*`; `cloudwatch:PutMetricData` (namespace `Sre2/Workload`); X-Ray put | workload ARNs | |
| `sre2-<env>-task-inventory`, `-worker`, `-loadgen` | ecs-tasks | Same pattern limited to what each needs (worker: `sqs:ReceiveMessage`, `DeleteMessage`, `ChangeMessageVisibility`; loadgen: none beyond logs) | | |
| `sre2-<env>-task-bff` | ecs-tasks | `dynamodb:GetItem`, `Query` on investigations, chat (`PutItem`), tenants; `bedrock-agentcore:InvokeAgentRuntime` on supervisor only; `s3:GetObject` on `investigations-archive/*` | | Code adds the verified tenant to every key |
| Operator or deployer role | IAM user or role of the human | CloudFormation change-set execution, outside the platform | Out of scope here; Task 3 defines it | |

### 10.3 Unavoidable wildcards (documented service limitations)

These need `Resource: "*"` because the service does not support resource-level permissions for the action (Service Authorization Reference, to be confirmed in Task 3 with Access Analyzer; UNVERIFIED here). v1 recorded the same class as F7-E.

| Action | Role | Compensating control |
|---|---|---|
| `ecr:GetAuthorizationToken` | ECS exec role, runtime roles | Token only grants pull on repos allowed by the other statements |
| `xray:PutTraceSegments`, `PutTelemetryRecords` | runtimes, tasks | Write-only |
| `cloudwatch:GetMetricData`, `DescribeAlarms` (and history) | tools Lambda | Code allow-list of namespaces and metric names; alarm name prefix `sre2-<env>-` filter; audit log of every query |
| `xray:GetTraceSummaries`, `BatchGetTraces`, `GetServiceGraph` | tools Lambda | Tenant annotation filter in every query; field allow-list; audit log |
| `cloudwatch:PutMetricData` | all | Namespace condition |
| `logs:GetQueryResults`, `StopQuery` | tools Lambda | Query ids are only those the Lambda started in the same invocation |

## 11. Module 2, 3, 4 best-practice mapping

| # | Module | Practice | Where implemented |
|---|---|---|---|
| 1 | 2 | Five blocks (LLM, tools, memory, state, orchestrator) made explicit | Section 1 and 5; models per tier, Gateway tools, Memory, Pydantic state, LangGraph graphs |
| 2 | 2 | Three layers: reasoning, orchestration, tools; model never touches tools directly | 5.2 node wrapper validates tool requests; Gateway between agent and backends |
| 3 | 2 | Checkpoint after each tool step | 5.2 shared rules, 6.6 checkpoint table, S8 |
| 4 | 2 | LangGraph typed state, conditional edges hold routing | 5.3 to 5.7 state fields and decision nodes |
| 5 | 2 | Memory tiers chosen deliberately | AgentCore Memory strategies (plan 5.6), DynamoDB state, checkpointer, bounded in-context messages |
| 6 | 2 | Context engineering: summarise, retrieve selectively, trim, token alerts | Small model summarises tool outputs; `limit` and field allow-lists; token budget alarms ([cost-and-capacity.md](cost-and-capacity.md)) |
| 7 | 2 | Tools: contract, idempotent, structured errors, least privilege, telemetry | [contracts.md](contracts.md); read-only tools; `tool_error`; per-tool audit `query_id`; IAM section 10 |
| 8 | 2 | Error handling and retry with backoff and jitter | 5.2 node wrapper |
| 9 | 2 | Timeouts | Per node, per hop (`deadline_ms`), per investigation; limits in 5.1 |
| 10 | 2 | Observability of the agent | Spans with tenant, session, investigation ids; dashboards and metrics in Task 11 |
| 11 | 2 | Human approval | Proposals require human approval; nothing executes (ADR-0005) |
| 12 | 2 | Guardrails | Guardrail on input, tool output, final answer (plan 5.7, TB10) |
| 13 | 2 | Cost controls | Caps and budgets ([cost-and-capacity.md](cost-and-capacity.md)) |
| 14 | 3 | Four dimensions: task completion, reasoning quality, operational metrics, safety and reliability | [evaluation-and-quality.md](evaluation-and-quality.md) section 4 evaluator catalog |
| 15 | 3 | Small weighted dataset; every failure becomes a test | Datasets in 03 section 2, failure-to-case rule |
| 16 | 3 | Rules first, LLM judge only on cases that pass | 03 section 5 |
| 17 | 3 | Different-model judge, rationale required, human calibration, divergence trigger | 03 section 5; IAM isolates judge model (10.2) |
| 18 | 3 | Trace inspection: tool sequence, grounding, valid parameters, no unsupported claims | Evaluators E4 to E7 in 03 |
| 19 | 3 | Operational metrics with task type and agent version dimensions | Metrics emitted to `Sre2/Platform` with `AgentVersion` and `FaultCategory` dimensions |
| 20 | 3 | Evaluation-driven development: baseline, one change at a time | 03 section 7 `verify.sh` algorithm |
| 21 | 3 | Confidence-based routing; low confidence goes to fallback, never silent | Investigator decision rules (5.4); abstention first class; confidence in envelopes |
| 22 | 3 | Self-correction only for high-stakes output | Critic node in investigator and one repair in proposal; no generic reflection loops |
| 23 | 4 | Four planes | Section 1 |
| 24 | 4 | Pattern selection: start simple; centralized plus fan-out plus skill dispatch plus handoff | Plan 5.4; the telemetry and change agents call deterministic skills (Gateway tools) |
| 25 | 4 | Right store per kind of context (task state durable, session short-lived, shared knowledge) | DynamoDB for task state, checkpoints for session, Memory and S3 runbooks for knowledge |
| 26 | 4 | MCP for tools and A2A for agents; access control at protocol layer, not in prompts | Gateway MCP with Cedar; A2A runtimes with JWT authorizer |
| 27 | 4 | Compounding error: structured schemas at every boundary, abstention, evaluate the whole workflow | Envelopes in 05; end-to-end evaluation in 03 |
| 28 | 4 | Failure modes: cascading failures, loops, conflicting outputs, corrupted handoffs | Circuit breaker per hop (3 failures open for 60 s), recursion limits, conflict rule in 5.4, schema validation on each reply |
| 29 | 4 | Synthesis step not underbuilt | Critic plus code decision rule plus conservative conflict resolution (5.4) |

## 12. Deviations, refinements and gaps found while designing

These are also listed in the DESIGN-PLAN Change Log, version 0.2.

| # | Finding | Handling |
|---|---|---|
| A1 | Plan section 14 says six runtimes; section 5.4 lists five agents | Design uses five. Judge is a Lambda |
| A2 | Plan section 6 lists four tables; the UI needs a chat transcript and checkpoints need a table | Added `chat` and `checkpoints` (6.5, 6.6) |
| A3 | Pooled app: a deploy is service level, not tenant data | Change ledger has `_shared` and tenant scopes (6.3) |
| A4 | AgentCore auto-creates log groups with retention never expires and no CMK (v1 F8-A, F8-B) | Log governor Lambda (C11) |
| A5 | Plan F4-D closure claims Cedar and interceptor give per-agent scope. With a forwarded tenant JWT the Gateway sees the tenant and client, not the calling agent | Per-agent scope is enforced by IAM on `InvokeAgentRuntime` and by which agents have a Gateway path in code. At the Gateway, all agents holding the token are equal; tools are read-only and tenant-bound, so impact is limited. Registered as R-06. Candidate new spike S9: per-agent token or per-agent Gateway while keeping the tenant claim |
| A6 | Fault injector needs write access to the workload, in tension with "no write access" | It is a separate role, cannot be invoked by agents, has an explicit deny on agent roles, and its changes are written like ordinary changes |
| A7 | Plan 5.9 lists only an S3 gateway endpoint | Added DynamoDB gateway endpoint (no hourly charge UNVERIFIED) |
| A8 | Plan section 12 omitted F9-D (WAF), F7-D, P5-VPC and the F1-B/C/D, F2-x, F5-D, F6-C observations | Mapped in [01-threat-model.md](../security/01-threat-model.md) section 7 |
| A9 | `component` tag values in the standard cover only AgentCore components | Extended with workload, network, data, edge, trigger, tools, security, cost |
| A10 | "Replay is cheap" in plan section 8 | Replay still pays LLM tokens: about 58 USD per 50-case run ([cost-and-capacity.md](cost-and-capacity.md) section 5) |

## 13. Open items for later tasks

| # | Item | Task |
|---|---|---|
| O1 | Exact IAM condition key for memory actor-id ABAC | Task 2 spike S8 or Task 7 |
| O2 | Service discovery mechanism and cost (U10) | Task 3 and 4 |
| O3 | Whether the ALB restricts `ops.<domain>` to operator CIDRs (Q6) | User decision before Task 3 |
| O4 | AgentCore runtime session id and idle timeout settings for A2A hops | Task 7 |
| O5 | Per-task A2A payload schemas | Task 7 ([contracts.md](contracts.md) C2) |
