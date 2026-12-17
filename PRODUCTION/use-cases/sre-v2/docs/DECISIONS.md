# SRE v2 Decisions

Status: Living document (v1.0) | Date: 2026-11-27 | Depends on: [../design-and-architecture/README.md](../design-and-architecture/README.md)

**One file for every decision.** Each entry says what was decided, why, what else was considered, what it
implies, and carries its own change log. When a decision changes, edit its entry and add a change-log line;
never delete history. New decision: add the next free `D` number (or `S` number for a spike) and a row in the
index. This file replaces the 18 separate ADR files.

## Index

| ID | Decision | Status | Last changed |
|---|---|---|---|
| D1 | LangGraph on AgentCore Runtime; CloudFormation for IaC | Accepted | 2026-11-27 |
| D2 | One Cognito user pool, three IdPs (native, Okta OIDC, Entra SAML) | Accepted | 2026-11-27 |
| D3 | Pooled tenancy with code-enforced telemetry isolation | Accepted (open to IAM-layer hardening, D24) | 2026-11-27 |
| D4 | New dedicated VPC, new ALB, HTTPS on a user-registered domain | Accepted | 2026-11-27 |
| D5 | Agents do RCA plus proposal only; no write permissions | Accepted | 2026-11-27 |
| D6 | Alarm-triggered plus on-demand investigations | Accepted | 2026-11-27 |
| D7 | Scripted deploys; no CI/CD for now | Accepted | 2026-11-27 |
| D8 | AgentCore Evaluations plus our own evaluators and runner | Accepted | 2026-11-27 |
| D9 | Total budget USD 1,500 with enforced guards | Accepted | 2026-11-27 |
| D10 | Existing RAG use cases and the standards folder are read-only | Accepted | 2026-11-27 |
| D11 | Build timeline | Changed: 2 weeks (was 4 months, then 1 week) | 2026-11-27 |
| D12 | Move 75 USD from tokens to evaluation | Accepted (folded into the budget split) | 2026-11-27 |
| D13 | Global inference profiles, not US geo profiles | Accepted | 2026-11-27 |
| D14 | Model set and judge independence | Accepted (partial; judge calibration pending) | 2026-11-27 |
| D15 | Shared service-health metrics visible to every tenant's agent | Accepted (residual risk R-14) | 2026-11-27 |
| D16 | `/platform/*` restricted to the user's IP ranges; WAF | IP restriction deferred by the user (open for now); WAF accepted in D26 | 2026-12-02 |
| D17 | Per-agent identity at the Gateway (spike S9) | Pending spike | 2026-11-27 |
| D18 | Work is done in the chat session, not through workflows | Accepted | 2026-11-27 |
| D19 | Module content is applied as principles and best practices only | Accepted | 2026-11-27 |
| D20 | No third-party marketplace applications | Accepted | 2026-11-27 |
| D21 | Folder structure: one decisions file, design-and-architecture, security | Accepted (done) | 2026-11-27 |
| D22 | Design depth: every component designed to the module best practices, multi-tenant, six pillars | Accepted | 2026-11-27 |
| D23 | Tenant identity federation sources: Okta and Entra are customer-supplied IdPs | Accepted | 2026-11-27 |
| D24 | IAM-layer tenant isolation wherever a store allows it | Accepted for DynamoDB (S10 passed) | 2026-11-27 |
| D25 | Network posture for the agent runtimes | Accepted: VPC mode, no internet route, eight interface endpoints (confirmed Day 7) | 2026-12-11 |
| D26 | Edge protection (WAF) | Accepted | 2026-11-27 |
| D27 | Tenant naming, in-tenant roles, lifespan, review gate, spike approval | Accepted | 2026-11-27 |
| D28 | No registered domain: CloudFront default domains at the edge | Accepted (S12 passed) | 2026-12-03 |
| D29 | Per-agent identity at the Gateway, alongside tenant context | Accepted and built (Day 8): 6 per-agent clients | 2026-12-11 |
| D30 | Investigator and supervisor: graph shape, confirmation rule, incident window | Accepted (Day 8); rule calibrated on live campaigns | 2026-12-12 |
| D31 | Alarm trigger, start guards, follow-up chat and cancel (Day 9) | Accepted | 2026-12-14 |
| D32 | No symptom, no root cause: alarm state check, symptom gate, 2-hour metric baseline (R-32) | Accepted (Day 11) | 2026-12-16 |
| D33 | Change causes need a change record; campaigns score the trigger's own run | Accepted (Day 11) | 2026-12-16 |
| D34 | One investigation per tenant per incident; one investigation at a time; wait instead of refuse (Bedrock quota kept) | Accepted (Day 11) | 2026-12-16 |
| D35 | Expiring scan-gate exceptions for unfixable CRITICAL findings (perl-base) | Accepted (user, option 1) | 2026-12-16 |
| D40 | UI and BFF build choices (Day 10): bearer invoke, tenant-tagged data role, SSE by polling, no external links, async chat | Accepted (BFF-to-supervisor request shape to be confirmed with Day 8) | 2026-12-12 |
| D41 | Rule E3 accepts the conflicting-evidence abstention with two confirmed categories | Accepted | 2026-12-14 |
| S1 to S11 | Spikes | See the Spikes section | 2026-11-27 |

---

## Decisions

### D1. LangGraph on AgentCore Runtime; CloudFormation for IaC
- **Decision.** Keep LangGraph as the orchestration framework. Host each agent as an AgentCore Runtime (platform V2, microVM per session). Define infrastructure in CloudFormation, one stack per concern, consistent with v1. v1 code is copied into `_from-v1/` and adapted; v1 stays frozen.
- **Why.** v1 agents are already LangGraph and were deployed and validated on synthetic data. Module 2 frames the framework as the wiring of five blocks (LLM, tools, memory, state, orchestrator); LangGraph provides typed state and checkpointers.
- **Alternatives.** Strands Agents (module examples; rejected because v1 is LangGraph and the user fixed it). Terraform or CDK (rejected to avoid a second toolchain).
- **Consequences.** Reuse cuts effort. CloudFormation coverage for newer AgentCore resources (Policy, Evaluations) must be checked; where a resource has no CloudFormation type, a scripted API call with an idempotency check is the fallback, recorded in the stack README.
- **Change log.** 2026-11-27 accepted (baseline).

### D2. One Cognito user pool, three identity providers
- **Decision.** One Cognito user pool (Essentials plan) with the native directory and two federated IdPs (Okta OIDC, Microsoft Entra SAML). A pre token generation Lambda (V2 for users, V3 for machine-to-machine) sets a `tenant_id` claim from a platform-owned mapping of IdP to tenant. Entra SAML is configured when the tenant is supplied.
- **Why.** Three tenants sign in through three patterns; one authorization model must sit behind all three; the tenant must come from verified identity, never caller input.
- **Alternatives.** One pool per tenant (stronger blast-radius isolation, three of everything; kept as a hardening option). Tenant from `client_id` map (v1 approach; the S1 fallback).
- **Consequences.** One issuer and JWKS for all authorizers. The trigger needs the Essentials or Plus plan. Federated MAU is 0.015 above 50 free (VERIFIED). A defect in the pre-token Lambda affects all tenants, so it fails closed and has its own tests and alarm.
- **Change log.** 2026-11-27 accepted (baseline). Open: S1 confirms the claim reaches federated access tokens.

### D3. Pooled tenancy with code-enforced telemetry isolation
- **Decision.** One shared app serves all tenants. The tools Lambda is the only telemetry reader: fixed parameterized query templates, tenant filter injected from the verified claim, capped result size and window, field allow-list, every query logged with tenant and caller. A Gateway request interceptor overwrites any tenant argument; a Cedar policy enforces tenant equals claim.
- **Why.** Lowest cost and simplest workload. CloudWatch IAM cannot filter log content by field, so the isolation of log and metric content is our code's job.
- **Alternatives.** Silo per tenant (rejected on cost). Per-tenant log groups from day one (hardening option H1, deferred; see D24).
- **Consequences.** Isolation is as strong as our code and tests, so cross-tenant red-team evaluations are a release gate. Memory isolation has the same risk class. Residual risk registered (R-01).
- **Change log.** 2026-11-27 accepted (baseline). 2026-11-27 Module 8 adds D24 (IAM-layer isolation for the DynamoDB tables).

### D4. New dedicated VPC, new ALB, HTTPS on a registered domain
- **Decision.** New VPC, 2 AZs, public and private subnets, one NAT gateway, S3 and DynamoDB gateway endpoints, a new ALB with ACM certificate and Route 53 records. No interface endpoints initially.
- **Why.** The RAG hub VPC must not be modified (user choice 3a). NAT is cheaper than four interface endpoints at our traffic.
- **Consequences.** Extra always-on cost versus reuse, VERIFIED 2026-11-27: NAT 0.045 per hour, public IPv4 0.005 per hour each, ALB 0.0225 per hour plus LCU. Single-AZ NAT is accepted for dev. All pausable.
- **Change log.** 2026-11-27 accepted. See D25 for the runtime network posture.

### D5. RCA plus proposal only; no write permissions
- **Decision.** No agent role has any write or mutating action on the workload. The proposal agent has no tools. Proposals are stored in the investigations table and shown in the UI. Remediation execution is out of scope and would need its own decision, approval flow and a separate role.
- **Why.** The user chose RCA plus proposal for this phase and no external ticket system; blast radius of a compromised agent stays at wrong advice and cost.
- **Alternatives.** Pre-approved automated remediation (deferred). Ticketing integration (removed; closes v1 F9-B).
- **Change log.** 2026-11-27 accepted.

### D6. Alarm-triggered plus on-demand investigations
- **Decision.** Alarm to EventBridge to trigger Lambda, with dedupe, per-tenant rate limit and budget check before invoking the supervisor with a per-tenant machine token. The UI starts on-demand investigations with the operator's token. Both paths end in the same entry point and terminal states.
- **Why.** Investigations must start autonomously from real alarms; operators also need to ask and follow up.
- **Consequences.** One code path for human and machine identity (JWT with `tenant_id`). Cost guards are mandatory because an alarm storm becomes an LLM bill. Machine token requests cost 0.00225 each (VERIFIED), so tokens are cached.
- **Change log.** 2026-11-27 accepted.

### D7. Scripted deploys; no CI/CD for now
- **Decision.** `scripts/deploy.sh`, `verify.sh`, `pause.sh`, `resume.sh`, `teardown.sh`, `build-push.sh`. Gates are plain scripts with non-zero exit codes so a pipeline can call them later. `deploy.sh` creates a change set and needs explicit confirmation.
- **Why.** The user deferred CI/CD; gates still must be repeatable.
- **Consequences.** Gates depend on the operator running them; mitigated by deploy.sh refusing to run when the last successful verify is older than the component's last change.
- **Change log.** 2026-11-27 accepted.

### D8. AgentCore Evaluations plus our own evaluators and runner
- **Decision.** Use AgentCore Evaluations (built-in and custom) for online monitoring and batch where it fits. Run our own replay runner, rule-based evaluators, judge Lambda and `verify.sh` gate so the gate does not depend on a preview feature. No third-party tools.
- **Why.** The user wants automated online and offline continuous verification, and wants AgentCore Evaluations used. Dataset evaluation is a public preview.
- **Consequences.** Built-in evaluators cost 2.40 per million input and 12.00 per million output tokens (VERIFIED), about 0.23 per fully sampled investigation, so online sampling defaults to 10 percent. Both systems emit one score schema.
- **Change log.** 2026-11-27 accepted.

### D9. Total budget USD 1,500 with enforced guards
- **Decision.** Keep 1,500. Enforce through AWS Budgets, a daily token-spend metric, per-investigation, per-tenant and global caps.
- **Why.** Fixed budget for the whole effort. Tokens are the cost; everything else in the agent path rounds to cents.
- **Consequences.** Cost is a design input: smoke subset per change; replay still spends tokens (about 58 per 50 cases). Proposed split (2-week timeline): infrastructure and fixed about 100, tokens about 700, evaluation about 400, reserve about 300.
- **Change log.** 2026-11-27 accepted; split revised when D11 changed.

### D10. Existing RAG use cases and the standards folder are read-only
- **Decision.** v2 reads `rca`, `cloud-security-knowledge-hub`, `security` and `AI-PLATFORM/rag/`, never edits them, never deploys into their stacks, VPC, guardrail or memory.
- **Why.** Protect existing systems and keep `AI-PLATFORM/` independent of `PRODUCTION/` per repository rules.
- **Change log.** 2026-11-27 accepted. Side finding, not acted on: the hub and v1 default to a model the account can no longer invoke (see D14).

### D11. Build timeline
- **Decision.** All development completes in **2 weeks** (14 days).
- **Why.** User statement. Replaces the earlier 1-week assumption.
- **Consequences.** Infrastructure 24x7 for 14 days is about 80 USD (167 per month times 14/30), so the budget is bound by tokens and evaluation, not infrastructure. The phase plan must hold a daily gate and a cut list.
- **Change log.** 2026-11-27 v0.1 assumed 4 months. 2026-11-27 changed to 1 week. 2026-11-27 changed to 2 weeks.

### D12. Move 75 USD from tokens to evaluation
- **Decision.** Accepted and folded into the budget split in D9.
- **Why.** Replay evaluation, not normal investigations, is the main token consumer.
- **Change log.** 2026-11-27 accepted.

### D13. Global inference profiles
- **Decision.** Use `global.` inference profiles, not `us.` geo profiles.
- **Why.** About 10 percent cheaper. Data may be processed outside US regions, acceptable for this workload (the workload is our own demo app, no customer data).
- **Exception.** A geo-only model (for example Nova Pro v1) may be used for the judge only, if chosen.
- **Change log.** 2026-11-27 accepted.

### D14. Model set and judge independence
- **Decision.** Supervisor and investigator: `global.anthropic.claude-sonnet-4-6`. Extraction and summarisation: `global.anthropic.claude-haiku-4-5-20251001-v1:0`. Provisional primary judge: `global.anthropic.claude-opus-4-6-v1`; provisional cross-family second judge: `global.amazon.nova-2-lite-v1:0` or `us.amazon.nova-pro-v1:0`. Do not use Sonnet 4.5 anywhere new. Do not plan around the Sonnet 5, Opus 5 or Haiku 5.5 families.
- **Why (spike S6, 2026-11-27).** Sonnet 4.5 is denied in this account (marked Legacy, not used in 30 days). Sonnet 4.6, Haiku 4.5, Opus 4.5 and 4.6, Nova 2 Lite and Nova Pro v1 are invocable with tool use. Sonnet 5, Opus 5 and Haiku 5.5 are listed but not available to the account. Nova 2.0 Pro (the earlier judge candidate) has no inference profile here. Prices VERIFIED (global per million tokens): Sonnet 4.6 3.00 / 15.00, Haiku 4.5 1.00 / 5.00, Opus 4.6 and 4.5 5.00 / 25.00, Nova Pro v1 0.80 / 3.20 (geo), Nova 2 Lite 0.30 / 2.50.
- **Pending.** Judge calibration (mean absolute error at most 0.8 on a 1 to 5 scale against labelled outputs) is done in the evaluation phase with objective ground-truth correctness plus about 10 human-scored items.
- **Side finding.** The RAG hub and v1 use the Sonnet 4.5 profile and would fail with the same access error; both are read-only (D10), so this is reported, not fixed.
- **Change log.** 2026-11-27 accepted (partial).

### D15. Shared service-health metrics visible to every tenant's agent
- **Decision.** Metrics with no tenant dimension (for example host CPU) may be visible to every tenant's agent.
- **Why.** User acceptance. Residual risk R-14.
- **Change log.** 2026-11-27 accepted.

### D16. Ops host restricted to the user's IP ranges; WAF
- **Decision.** The `ops` host is restricted to the user's IP ranges. WAF was deferred.
- **Why.** User choice; WAF was not wanted at the time.
- **Open.** Module 12 recommends an edge web application firewall with size and custom-key rate limits. Cost is small relative to the budget (unit prices to be verified). Revisit under D26.
- **Change log.** 2026-11-27 accepted; reopened by Module 12 (D26).
- **Change 2026-12-02.** The user chose to keep `/platform/*` open for now and to ask for strict restriction later. The WAF allow-list is a stack parameter (`PlatformAllowedCidrs`, empty means open). Compensating controls while open: sign-in with MFA enabled for the platform group, the BFF role check on `/platform/*` (platform-operator only), WAF rate limits, and all platform actions audited. Risk T-06 moves from Low to Medium until the list is set. Tightening is one parameter update plus a `deploy.sh edge` run.

### D17. Per-agent identity at the Gateway (spike S9)
- **Question.** With a forwarded tenant token the Gateway sees the tenant, not which agent is calling (v1 finding F4-D). Can each agent present its own machine token (client credentials, 0.00225 per request VERIFIED) while a separate tenant claim is carried, so policy can scope tools per agent?
- **Status.** Pending spike S9.
- **Change log.** 2026-11-27 added to the spike list at the user's request.

### D18. Work is done in the chat session, not through workflows
- **Decision.** All later tasks are done directly in the chat session.
- **Why.** User preference: workflows were slow.
- **Change log.** 2026-11-27 accepted.

### D19. Module content is applied as principles and best practices only
- **Decision.** Adopt each module's design principles and best practices, not its example use cases or example tools. SRE v2 uses only the AWS services and technology chosen here. Module notes in `AI-PLATFORM/modules/` stay generic and omit third-party product names.
- **Why.** The modules use other use cases and tools as examples; our use case differs.
- **Change log.** 2026-11-27 accepted.

### D20. No third-party marketplace applications
- **Decision.** No third-party applications from the marketplace. Okta and Entra are not applications we adopt; they are **customer-supplied identity providers** for two tenants (see D23).
- **Why.** User statement, repeated for the implementation phase.
- **Change log.** 2026-11-27 accepted.

### D21. Folder structure
- **Decision.** `docs/` holds only this decisions file. Design lives in `design-and-architecture/`; security in `security/` with exactly three files: a complete threat model (user request to response), the complete security architecture and configuration, and the complete request and response security flow (authentication, authorization, scoping, credentials). A phase-wise implementation plan sits at the folder root.
- **Why.** User request: simplicity, one place per concern, and designs that implementation follows.
- **Change log.** 2026-11-27 accepted. 2026-11-27 migration done: ADRs and first-pass plan moved to `archive/`; old docs 01 to 08 renamed into `design-and-architecture/`; three security documents written; `PLAN.md` added.

### D22. Design depth and principles
- **Decision.** Every component is designed in depth using the principles and best practices in the module notes, as a multi-tenant system, reviewed through the six Well-Architected pillars, before implementation. Implementation follows the design; design changes are made in the design file and logged here.
- **Why.** User requirement for a truly production-grade system on a 2-week, 1,500 USD budget.
- **Change log.** 2026-11-27 accepted.

### D23. Tenant identity sources
- **Decision.** Tenant 1: Cognito native users. Tenant 2: Okta (OIDC, authorization code with PKCE) federated into Cognito. Tenant 3: Microsoft Entra (SAML 2.0) federated into Cognito. The user supplies Okta and Entra details.
- **Why.** Three real enterprise identity patterns without mocks.
- **Change log.** 2026-11-27 accepted; inputs pending from the user.

### D24. IAM-layer tenant isolation wherever a store allows it
- **Decision (proposed).** For DynamoDB tables (investigations, change ledger, budgets, checkpoints), enforce tenant isolation in IAM using leading-key conditions driven by a per-tenant STS session tag, with the tool layer and agents using tenant-scoped credentials minted from the verified claim. CloudWatch Logs, metrics and traces stay code-enforced (hardening option H1: per-tenant log groups and the same session-tag pattern).
- **Why.** Module 8: tenant isolation is enforced at the IAM layer because prompt injection can bypass application checks but never IAM.
- **Status.** Accepted for DynamoDB after spike S10 passed (2026-11-27). Logs and metrics stay code-enforced (H1 optional).
- **Change log.** 2026-11-27 proposed. 2026-11-27 accepted for DynamoDB after S10.

### D25. Network posture for the agent runtimes
- **Options.** (a) public runtime network mode gated by JWT (v1 posture, finding F9-A); (b) runtime in VPC mode with security-group egress, DNS firewall and endpoint policies; (c) option (b) plus a managed network firewall (large always-on cost; over 14 days a smaller absolute cost).
- **Recommended after S11 (2026-12-02): option (b) in its no-internet form.** Runtime subnets have no route to a NAT or internet gateway. They reach AWS only through an S3 gateway endpoint, a DynamoDB gateway endpoint and interface endpoints (Bedrock runtime, AgentCore data plane and Gateway, STS, CloudWatch Logs, and whatever the first deployment shows is required), with Route 53 Resolver DNS Firewall in allow-list mode. A single-AZ set of interface endpoints is about 0.01 per hour each (UNVERIFIED price), so about 6 endpoints over 14 days is on the order of 20 to 25 USD. The workload tasks keep the NAT. Final choice is confirmed on Day 7 when the first runtime must reach the models and the Gateway; if an endpoint is missing the fallback is a NAT for the runtime subnets plus DNS Firewall, with the residual risk registered.
- **Why open.** Module 12 recommends VPC mode, a firewall allow-list and a DNS firewall, and reports that a managed sandbox mode once resolved arbitrary DNS. Test before deciding (S11) and cost the options.
- **Change log.** 2026-11-27 opened.
- **Confirmed on Day 7 (2026-12-11).** The first deployment failed with "Couldn't reach the container registry or its Amazon S3 layer storage": the runtime pulls its image through the runtime subnets. The as-built set is eight single-AZ interface endpoints: `bedrock-runtime`, `bedrock-agentcore`, `bedrock-agentcore.gateway`, `xray`, `ecr.api`, `ecr.dkr`, `sts` and `logs`, plus the existing S3 and DynamoDB gateway endpoints. DNS Firewall is not deployed yet (Day 12 gate). Cost is about 8 x 0.01 USD per hour, about 58 USD per month (price UNVERIFIED against the pricing page). The NAT fallback was not needed.

### D26. Edge protection
- **Decision (proposed).** Put a web application firewall on the ALB (size limit, custom-key rate limit, managed rule sets). Reconsider D16.
- **Why.** Module 12 edge protection and cost-exhaustion defense; small cost.
- **Status.** Accepted.
- **Change log.** 2026-11-27 opened. 2026-11-27 accepted by the user; designed in `design-and-architecture/network-and-infrastructure.md`; price to verify at deployment.

### D27. Tenant naming, roles, lifespan, review gate and spike approval
- **Decision.** Tenants are `tenant-a` (Cognito native), `tenant-b` (Okta OIDC), `tenant-c` (Entra SAML). In-tenant roles `tenant-admin`, `operator`, `viewer` come from IdP groups. After day 14 the system keeps a demo-grade run-rate, pausable and resumable by script, with a documented HA path. A review gate follows the design and security documents before any build. Spikes S1 to S5 and S7 to S11 are approved as throwaway, tagged, cleaned-up resources (about 5 USD in total); they start at Day 1 of the plan.
- **Why.** User answers to the questions asked before the design.
- **Alternatives.** No in-tenant roles (rejected: least privilege needs at least viewer versus operator). Always-on HA after day 14 (rejected on cost for this phase).
- **Change log.** 2026-11-27 accepted.

### D28. No registered domain: CloudFront default domains at the edge
- **Decision.** No domain is bought. Users reach the UI and the storefront through two CloudFront distributions on their default `*.cloudfront.net` names. WAF is attached to CloudFront. The ALB is internal, behind a CloudFront VPC origin (fallback: public ALB limited to CloudFront and a secret header). The BFF performs OIDC with PKCE against the Cognito prefix domain, so ALB `authenticate-cognito` is not used. Okta and Entra federate through the Cognito prefix domain.
- **Why.** The user has no domain and wants every cost covered by the AWS credit; the credit does not cover domain registration (user's understanding). Some added latency is acceptable to the user. Other systems in the account already use the same pattern.
- **Alternatives.** Buy a domain with a card (about 3 to 15 USD per year; rejected by the user for now). Third-party free domain services (rejected: D20 spirit and reliability).
- **Consequences.** No Route 53, ACM or registered domain. The default certificate has an older minimum TLS version (R-27). The ALB can be internal, saving public IPv4. CloudFront buffering and timeouts must be checked for server-sent events (S12). Adding a domain later is an alias plus a certificate.
- **Change log.** 2026-12-02 accepted. Design updated in `network-and-infrastructure.md`, `security/02`, `security/03`, `ui-and-bff.md`, `identity-and-access.md`, `PLAN.md`.


### D29. Per-agent identity at the Gateway, alongside tenant context
- **Decision.** Each agent calls the Gateway with its own identity as well as the tenant claim. Cedar policies decide on both: which agent may call which tool, and only for its own tenant. Supersedes the interim choice in D17 and S9 (agent name in a header, audit only).
- **Why.** The Well-Architected Agentic AI Lens asks for scoping at each identity layer: agent, service, transaction and user ([AGENTSEC03-BP03](https://docs.aws.amazon.com/wellarchitected/latest/agentic-ai-lens/agentsec03-bp03.html)). SRE v2 already scopes the service layer (one role per agent), the transaction layer (STS session tags) and the user layer (JWT tenant claim). The Gateway could not tell agents apart. The multi-tenant guidance keeps the tenant context on every call ([Prescriptive Guidance](https://docs.aws.amazon.com/prescriptive-guidance/latest/agentic-ai-multitenant/agents-meet-multi-tenancy.html)).
- **Alternatives.** (a) One machine identity per tenant shared by all agents, with risk R-06 accepted (rejected by the user, 2026-12-11).
- **Method (S9, decided 2026-12-11 from the docs).** One Cognito machine client per tool-calling agent per tenant: 6 clients, because the proposal, investigator and supervisor agents call no tools. The pre-token Lambda adds `tenant_id` and `agent` claims from the client registry, and Cedar policies at the Gateway check both. Each client secret is kept in an AgentCore Identity OAuth2 credential provider, and the agent gets its token through its workload identity, so no secret sits in the agent's environment (to be confirmed in the build). Rejected: presenting the runtime's workload access token to the Gateway, because those tokens are opaque and only valid for AgentCore's own services such as credential providers ([workload access token](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/get-workload-access-token.html)). `allowedWorkloadConfiguration` works only in the other direction, letting a Gateway call a runtime ([runtime JWT authorizer](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html)).
- **As built (2026-12-11).**
  - **Identity stack.** Clients `agent-<telemetry|change>-tenant-<a|b|c>` carry only their agent's tool scopes, with 15-minute tokens. Each has an `OAuth2CredentialProvider` named `sre2-dev-<agent>-tenant-<x>`.
  - **Pre-token Lambda.** It resolves the client through the registry field `agent_clients` and adds the claims `role=agent` and `agent`.
  - **Cedar.** Each tool permit also requires `agent` to equal the tool's owner, from `TOOL_AGENT` in `gen_tools.py`.
  - **Gateway authorizer.** It allows only the 6 agent clients; trigger, UI and eval tokens are refused with 403.
  - **Agents.** Each agent calls `GetResourceOauth2Token` (M2M) with its workload access token, for the provider of the verified tenant. It checks that the returned token's `tenant_id` and `agent` match and fails closed otherwise.
  - **Roles.** Each role may read only its own providers and their secrets (`bedrock-agentcore-identity!default/oauth2/sre2-dev-<agent>-tenant-*`). `GetWorkloadAccessTokenForUserId` is denied, as the AgentCore docs recommend.
- **Verified live.** Tools 29 of 29, including the new checks: telemetry is denied `changes`, change is denied `logs`, the trigger token is refused, and each agent lists only its own tools. Tool security 12 of 12, agents 10 of 10, identity 17 of 17, IAM isolation 18 of 18. Unit tests: agents 17, pre-token 23.
- **Change log.** 2026-12-11 accepted by the user. 2026-12-11 built and verified. During the rollout a pre-token regression on the platform-operator path blocked user sign-in for about 15 minutes in dev; it is fixed, with a regression test.
### D40. UI and BFF build choices (Day 10)
- **Decision.**
  1. The BFF calls the supervisor runtime over its HTTPS invocation endpoint with the user's access token as bearer (the runtime's JWT authorizer validates it again at H4). The BFF task role therefore has no `bedrock-agentcore:InvokeAgentRuntime` permission, a smaller grant than `system-architecture.md` section 10.2 listed.
  2. The BFF reads and writes tenant data only through the role `sre2-<env>-ui-tenant-data`, assumed with the session tag `tenant` from the verified claim (same pattern as D24 and S10). LeadingKeys conditions bind the investigations, tenants, chat and own-budget keys to that tenant, so a BFF bug cannot read another tenant's rows. The sessions table is the only table the task role touches directly.
  3. Progress events are produced by the BFF polling the tenant's investigations partition every 3 seconds while a browser is connected (ids, status, phase, terminal reason only). No stream Lambda. A reconnect sends a fresh snapshot. This replaces the DynamoDB-stream publisher in `orchestration-and-workflows.md` section 7 for Day 10; revisit only if the polling cost or latency matters.
  4. Model output never produces a link. External URLs, markdown links and images, HTML tags and invisible characters are removed on the server and counted; the SPA renders text with `textContent` and links only to in-page evidence and hypothesis ids. This is stricter than the interstitial in the first design.
  5. Follow-up chat is asynchronous: the POST stores the user message and returns 202, a background call asks the supervisor, which writes the answer to the chat table, and the page polls the transcript. Reason: the CloudFront origin read timeout is 60 seconds. If the call fails the BFF writes a fixed notice.
  6. Idempotency keys for start are claimed in the sessions table (10 minutes), so a double click returns the first result.
  7. Not in Day 10: the `/platform/*` views (they need the MFA-protected `platform` group), reading records too large for a table item from S3 (the BFF answers 502 `record_stored_externally`), and home realm discovery (waits for the Okta and Entra details).
- **Why.** Least privilege for the only internet-facing compute that holds user tokens; one fewer moving part (no stream Lambda); the strictest reading of Module 12's exfiltration guidance.
- **Interface with the supervisor (settled 2026-12-14).** The BFF sends the supervisor's own A2A envelope (`task` `start_investigation`, investigation id chosen by the BFF, trigger `{type: on_demand, question, service}` in the payload, no tenant field). The supervisor runs the whole investigation inside one call (up to 9 minutes), so the BFF makes the call from a background thread, returns 202 with the id at once, and the page follows the record. The supervisor records only the caller's role, so the BFF remembers who started a run (sessions table, 30 days) for the operator-cancels-own rule. The supervisor accepts only `start_investigation` today; chat and cancel answer 501 and the UI hides them until `SupervisorTasks` lists `answer_followup` and `cancel_investigation`.
- **Required shared change.** The `identity` stack must list the UI callback `https://<ui-cloudfront-name>/auth/callback` and logout `https://<ui-cloudfront-name>/signed-out` (placeholders today). Done only with the user's approval.
- **Cost.** One Fargate task (0.25 vCPU, 0.5 GB, ARM64), about 0.01 USD per hour (UNVERIFIED against the pricing page), about 7 USD a month while running; ECR and logs negligible.
- **Change log.** 2026-12-12 accepted for the Day 10 build.

### D30. Investigator and supervisor: graph shape, confirmation rule, incident window
- **Decision.**
  - **Supervisor** (no model, no tools) checks the role and that the alarm belongs to the caller's tenant (or is shared), checks the revocation flag, creates the record as `running` with a conditional write (a repeat returns the stored record), calls the investigator and writes the terminal state once. It reaches the investigations table only through `sre2-dev-agents-tenant-record`, which only the supervisor role may assume, with LeadingKeys equal to the tagged tenant.
  - **Investigator** LangGraph: `triage -> hypothesize -> gather -> evaluate -> (hypothesize again, at most 2 rounds) -> conclude -> propose`. Specialists are called over A2A with the caller's token; runtime ARNs come from environment variables set by CloudFormation. Fan-out is 2 in parallel.
  - **Code decides the outcome** (`rules.py`). A hypothesis is confirmed with supporting items (strength 2 or more) from two tools, at least one strong item, at least twice as many strong supporting as strong refuting items, and a positive net score. Runbook items never count. "No change recorded" from the ledger or ECS events does not refute categories that need no change (dependency failure, traffic spike, noisy neighbor). One hypothesis per category. Two confirmed categories means `conflicting_evidence` and an abstention.
  - **Incident window.** Alarm investigations carry `incident_start` (alarm state change minus the evaluation period). Specialist windows start 10 minutes before it, so earlier recovered incidents stay out.
- **Why (measured).** Campaign 1 (v1.0.0, 2026-12-12): 1 of 6 correct; every fault abstained. Specialists marked shared symptoms as strong support for every hypothesis and refuted against the question's wording, and four specialist calls hit Bedrock throttling (Sonnet 4.6 global quota is 10 requests per minute in this account). Campaign 2 (v1.1.0: discriminating-evidence prompts, competing hypotheses sent to specialists, fan-out 2, throttle-aware retries): 2 of 6 correct. Replaying its stored evidence showed that one strong refutation vetoed a well-supported bad deploy, and that earlier faults of the same campaign within a 60-minute window became confirmed competing causes. Version 1.2.0 addresses both.
- **Alternatives.** Let the model pick the root cause (rejected: agent-system.md section 5, code decides). A bigger quota: not requested for now (user decision 2026-12-13); fan-out stays at 2. Revisit when production runs show the 10 requests per minute limit slows investigations.
- **Campaigns 3 and 4.** v1.2.0 (margin rule, incident anchoring in prompts): 2 of 6, with three wrong confident conclusions, because specialists widened their query windows into earlier, already-resolved faults. v1.3.0 caps every tool call's window in code at the investigator's window (`tool_agent.cap_window`), treats normal variation as neutral, and spaces faults 10 minutes apart: 4 of 6 live (F-01, F-02, F-06, F-08 correct), no wrong root cause. v1.3.1 records a confirmed `unknown` hypothesis as an abstention; replaying campaign 4's stored evidence gives 5 of 6, with F-07 abstaining (conflicting evidence), the safe failure. About 0.4 to 0.7 USD per investigation, 100 to 220 seconds.
- **Change log.** 2026-12-12 accepted; v1.0.0, v1.1.0, v1.2.0 built and measured. 2026-12-13 v1.3.0 and v1.3.1; Day 8 gate met (every run reached a correct terminal state type; no wrong confident conclusion).
### D41. Rule E3 accepts the conflicting-evidence abstention
- **Decision.** The structure rule E3 (hard gate) requires, for an abstention, zero confirmed hypotheses, except when the abstention reason is `conflicting_evidence`: then at least two confirmed categories must be present. Any other abstention with a confirmed hypothesis still fails.
- **Why.** D30 defines two confirmed categories as a conflicting-evidence abstention and the records keep both hypotheses as `confirmed`. The first run of the rule layer on 18 real records flagged 4 of them as structure failures, which were this designed case, not defects. The rule and the agent rule disagreed; the agent behavior is the settled one.
- **Alternatives.** Ask the investigator to downgrade both to `inconclusive` on a conflict (rejected here: the owner of D30 decides that, and the confirmed status carries information for the reader).
- **Observation for the investigator owner.** The summary of such a record says "No hypothesis met the confirmation rule ... Leading: H1 ... (confirmed)", which reads as a contradiction; for `conflicting_evidence` the text should say that two causes were each supported and could not be separated.
- **Change log.** 2026-12-14 accepted. `evals/` updated, test added, `evaluation-and-quality.md` section 4 updated.

### D31. Alarm trigger, start guards, follow-up chat and cancel (Day 9)
- **Decision.**
  - **Alarm path.** An EventBridge rule (`sre2-dev-alarm-to-trigger`) sends tenant and shared alarms entering ALARM to an SQS queue (visibility 960 s, 3 receives, then a dead-letter queue with an alarm). The trigger Lambda (batch 1, at most 2 concurrent, 900 s timeout) does the following, in order:
    1. Parses the alarm name. A shared alarm becomes one queue message per active tenant (D15).
    2. Checks that the tenant is in the registry and active. Unknown tenants and malformed events are quarantined in the log and never retried.
    3. Applies a per-tenant rate limit of 6 investigations per hour.
    4. Derives the investigation id from the alarm, the tenant and a 15-minute bucket, so a repeat is a duplicate.
    5. Writes the record as `queued`.
    6. Calls the supervisor with the tenant's machine token. `incident_start` is the alarm time minus the 3-minute evaluation period.
  - **Start guards in the supervisor** (`guards.py`, guard table):
    - a model circuit breaker, which opens after 5 failures in one minute and stays open for 2 minutes;
    - the tenant's daily budget from the registry (`daily_budget_usd`); spend is added after every run;
    - concurrency slots: 2 per tenant (registry `max_concurrent`) and 4 in total. Slots are conditional writes that expire after 12 minutes.

    A concurrency or breaker refusal writes no terminal record and leaves a `queued` record for the sweeper. A budget refusal records `rejected / daily_budget`.
  - **Sweeper** (every 2 minutes):
    - re-sends a `queued` record once after 2 minutes;
    - marks a `queued` record older than 12 minutes `rejected / concurrency`;
    - marks a `running` record older than 12 minutes `timed_out / wall_clock` and frees its slots.
  - **Follow-up chat** (`answer_followup`, payload `{message}`): roles viewer, operator, tenant-admin and eval, on finished records only. The supervisor answers from a bounded record digest (about 6,000 characters, marked untrusted) and the last 6 chat turns, with no tools. URLs are removed. The answer is written to the chat table in the BFF's format (`pk = <tenant>#<investigation>`, `role = assistant`).
  - **Cancel** (`cancel_investigation`, empty payload): roles operator and tenant-admin. It moves a `queued` or `running` record to `timed_out / cancelled` (new terminal reason in the contract). The investigator run is not interrupted. Its late result is discarded, because the terminal write requires `running`.
  - **Roles.** The tenant-record role now also reaches the tenant's guard keys, its registry row and its chat partition, each by LeadingKeys. The trigger and sweeper roles are platform roles limited to the named tables, with guard keys `RATE#*` and `CONC#*` only.
- **Why.** These are the design's pipeline, idempotency, concurrency and breaker rules (orchestration-and-workflows.md sections 2 to 6), placed where the verified tenant is known: the supervisor holds the token claims, and the trigger holds only the alarm.
- **Alternatives.**
  - Guards in the trigger only. Rejected: the BFF path would bypass them.
  - Step Functions for the pipeline. Rejected: an extra service for a 2-step flow.
  - A DynamoDB-stream progress publisher. Not needed: D40 polls.
- **Found in the live gate and fixed.**
  - **Sessions ended mid-run.** `/ping` always answered `Healthy`, so AgentCore ended sessions after the 300-second idle timeout even during a long request. `/ping` now reports `HealthyBusy` while a request is in flight, and the supervisor and investigator idle timeout is 900 seconds.
  - **Replies lost on long calls.** Calls between runtimes go through the AgentCore interface endpoint, which drops TCP connections idle for 350 seconds (UNVERIFIED value, consistent with what was observed). The A2A client now sets TCP keepalive (60 seconds idle, 30-second probes).
  - **Rate limit crossed the hour.** The per-clock-hour counter let 8 starts through when a storm crossed an hour boundary. It is now a sliding window: the current hour plus the previous hour weighted by its overlap with the last 60 minutes.
- **Live gate** (`scripts/verify_trigger_live.py`, 2026-12-15):
  - **Alarm path.** F-06 on tenant-a: the alarm alone started the investigation (record written by the trigger, deterministic id, `incident_start` set), which concluded `bad_config` for 0.42 USD. A resent alarm event was a duplicate, leaving exactly one record.
  - **Storm.** 8 events for one tenant: at most 2 ran at once, and all 8 reached a terminal state with no timeouts on v1.4.2. The first run showed 6 started and 2 rate limited; the rerun crossed an hour boundary, which led to the sliding-window fix.
  - **Dead-letter queue.** A malformed internal message reached the queue after 3 receives, and the `platform-trigger-dlq` alarm fired.
  - **Chat.** An eval follow-up was answered from the record, with no URL. The eval role cannot cancel.
  - **Cost.** About 7 USD of model use for the whole gate.
- **Open.**
  - **R-32.** On synthetic storm alarms with no fault, 4 of 8 runs concluded a dependency failure or noisy neighbor from normal inventory latency variation (77 ms against a 5 to 80 ms range). This is a wrong confident answer; fix and measure on Day 11.
  - **R-33.** The `eval` pseudo-tenant has no per-agent Gateway clients (D29), so eval investigations get no tool data; decide on Day 11.
  - **Cancel by an operator** is unit-tested only; session B's browser test covers it live.
- **Change log.** 2026-12-14 accepted and built. 2026-12-15 v1.4.1 (ping), v1.4.2 (keepalive) and the sliding-window rate limit; live gate passed with the open items above.

### D32. No symptom, no root cause (R-32)
- **Decision.** Three layers, all owned by code except the last:
  1. **Alarm check in the trigger.** The trigger describes the alarm before starting. An alarm that does not exist is quarantined, and an alarm no longer in ALARM starts nothing (`not_alarming`). Synthetic or flapping alarms therefore never reach a model.
  2. **Symptom gate.** The trigger reads the alarm's own metric for the last 15 minutes and passes `symptom` (datapoints, breaching count, maximum, threshold) in the trigger. If there are 3 or more datapoints and none breaches, the investigator abstains at once with "no symptom to explain" and calls no model.
  3. **Baseline for metrics.** The telemetry tool calls may look back 120 minutes for metrics only (other tools stay in the incident window), and the telemetry prompt (1.3.0) asks for the 2-hour range before calling a value abnormal.
- **Why (measured).** Day 9 storm: 4 of 8 synthetic alarms with no fault concluded a dependency failure or noisy neighbor from normal inventory latency (77 ms within a 5 to 80 ms range).
- **Verified live (2026-12-16, `scripts/verify_r32_live.py`).**
  - Alarm path: 4 real tenant-a alarms forced into ALARM with normal metrics all abstained through the symptom gate, at 0.00 USD in model cost.
  - On-demand path: 3 questions with no fault active all abstained, at 0.31 to 0.60 USD each.
  - Bug found and fixed: the symptom's float values made the trigger's DynamoDB write fail, so every alarm with a symptom was retried after 16 minutes and then skipped. Now stored as Decimal, with a regression test.
- **Alternatives.** A model-judged "is this abnormal" step (rejected: the model is what over-called). Anomaly detection alarms (rejected for now: extra cost and a model training period).
- **Change log.** 2026-12-16 accepted, built (agents 1.5.0, trigger) and verified.

### D33. Change causes need a change record; trigger concurrency 4; campaigns score the trigger's run
- **Decision.**
  1. **Change-anchored causes.** `bad_deploy` and `unhealthy_targets` are confirmed only with a supporting item from the change ledger or ECS events, and `bad_config` only with one from the change ledger (`rules.CHANGE_ANCHORED`). Logs and traces show the symptom of a bad deploy and a bad setting alike; only the ledger tells them apart.
  2. **Trigger concurrency 4** (superseded the same day by D34: back to 2), one per global investigation slot. The trigger waits for each investigation, so with 2 a shared fault (one alarm per tenant) held both slots and delayed the third tenant's investigation by about 6 minutes.
  3. **Campaigns score the trigger's run.** Since Day 9 the alarm starts the investigation by itself; `e2e_investigations.py` now waits for that record instead of starting a second run. Two runs for one fault doubled the Bedrock load and produced a 545-second run.
- **Why (measured, 2026-12-16).** F-01 produced two runs. The trigger's run was correct (bad_deploy). The script's run concluded bad_config at confidence 0.9, from logs and traces only, with the change ledger showing no config change. Replay with rule 1: that run abstains, the trigger's run stays correct, and campaign 4 is unchanged (5 of 6, no wrong root cause).
- **Change log.** 2026-12-16 accepted; agents 1.5.1 and trigger redeployed.

### D34. One investigation per tenant per incident; one investigation at a time
- **Decision.**
  - **Correlation in the trigger.** An alarm for a tenant that already has an alarm investigation from the last 15 minutes starts nothing. This holds whether that investigation is queued, running or already finished; a rejected one does not count. The alarm is appended to the investigation's `related_alarms` and logged as `correlated`. A shared fault that fires about 3 alarms for each of 3 tenants now starts 3 investigations, not 9.
  - **One investigation at a time** (`guards.GLOBAL_SLOTS = 1`). One investigation with 2 parallel specialists already uses about the whole Sonnet 4.6 quota of 10 requests per minute.
  - **Waiting, not refusing.** When the slot is busy, the trigger re-sends the start with a 60-second SQS delay and the record stays `queued`. The sweeper rejects a queued record only after 30 minutes. The trigger keeps 2 workers, so a waiting alarm does not block the queue.
- **Why (measured 2026-12-16).** F-02 (shared inventory slowdown) with 4 concurrent investigations and 2 specialists each put about 8 model callers on the Sonnet 4.6 quota of 10 requests per minute. Every run throttled; specialists timed out and investigations abstained with `token_budget` or `no_evidence`.
- **Alternatives.** Raise the Bedrock quota (free to request). The user decided on 2026-12-16 to keep the quota for now. Expected effect: a shared incident across 3 tenants takes about 12 to 15 minutes in total, served one tenant after another, instead of failing.
- **Investigator categories (prompt 1.3.0).** A scaling or capacity change is never `bad_config`; a worker scaled to zero is `queue_backlog`. F-07 was filed as `bad_config` in two campaigns.
- **Verified live (2026-12-17, v1.5.3, alarm path only, no investigation started by hand).**
  - **Shared faults.** F-02, F-07 and F-08 were correct for all 3 tenants: 9 of 9, one investigation per tenant per incident (tenant-b attached 4 related alarms), no timeouts, 0.38 to 0.78 USD each.
  - **Single-tenant faults.** F-01 and F-06 were correct on 1.5.1 and 1.5.2.
  - **No fault.** 7 of 7 abstained (D32).
- **Change log.** 2026-12-16 accepted. Version 1.5.2 ran 2 at a time and still throttled, and correlation missed finished runs. Version 1.5.3 runs one at a time, correlates finished runs too, and requeues instead of refusing.

### D35. Expiring scan-gate exceptions
- **Decision.** The scan gate in `scripts/build-push.sh` still refuses every CRITICAL finding, except those listed in `scripts/scan-exceptions.json`. Each entry must match both the CVE id and the package name as ECR reports it (here `perl`), and must carry a reason and an expiry date; an expired entry stops applying. The first entries are CVE-2026-151128 and CVE-2026-151129 in `perl-base` 5.40.1, expiring 2026-12-23.
- **Why.** Debian has published no fixed version for `perl-base`, an essential package of the python:3.12-slim base image. The agents run Python as a non-root user and never run perl or a shell. The user chose this option on 2026-12-16, rather than switching the base image now or waiting.
- **Alternatives.** Move the agent images to Amazon Linux 2023 (planned for Day 13 hardening, which also addresses the 16 HIGH findings). Wait for a Debian fix (timing unknown).
- **Change log.** 2026-12-16 accepted. Risk R-35.
---

## Spikes

Each spike is a small throwaway test that resolves a decision. Create nothing in AWS without the user's approval; tag all spike resources `usecase=sre-v2`, `spike=<id>`, `env=spike`; delete them at the end and record the cleanup. Expected cost per spike is under 3 USD.

| ID | Question | Status | Success criteria | Fallback if it fails |
|---|---|---|---|---|
| S1 | Does pre token generation V2 add `tenant_id` to the access token for federated (OIDC, SAML) users? | Passed 2026-11-27 for native and OIDC; real Okta confirmed 2026-12-14; SAML pending the Entra tenant | Native and OIDC tokens both carry the correct claim (2 of 2 users per IdP); user cannot change the driving attribute; claim survives refresh; Lambda error yields no token | Tenant from `client_id`: one UI app client per tenant limited to one IdP, server-side client-to-tenant map |
| S2 | Can a Gateway request interceptor read the validated JWT claims and overwrite tool arguments? | Passed 2026-12-08 (claims from the validated Authorization header; arguments rewritten; extra platform context passed through) | Claim available by a documented path; tool gets the verified tenant in 50 of 50 calls; invalid tokens never reach it; added p95 latency under 150 ms (placeholder) | Tools Lambda reads claims from a forwarded header and rejects mismatches; Cedar still enforces |
| S3 | Is AgentCore Policy available in us-east-1 (status, resource model), and can Cedar reference the claim and tool input? | Passed 2026-12-08 (CloudFormation types, ENFORCE, claims as principal tags, arguments as context.input) | Resources creatable; all five deny cases denied and audited; documented attribute names; p95 under 100 ms (placeholder) | Interceptor-only enforcement plus contract tests and red-team evaluations; record the lost defense in depth |
| S4 | ALB `authenticate-cognito`: is a Cognito access token forwarded, and how does token refresh behave? | Closed by D28 (not used; BFF does OIDC) | Target receives a usable access token; 60-minute session survives token expiry without custom code (or behavior documented); BFF verifies against JWKS | App-level OIDC (authorization code with PKCE) in the BFF; ALB does TLS and routing only |
| S5 | Cognito machine-to-machine: price tiers and the `tenant_id` claim under the V3 trigger | Passed 2026-11-27 (claim); billing check pending | Claim in all three tenants' tokens; billed within 10 percent of 0.00225 per request; tier boundaries documented; monthly projection under 5 USD with caching | Scope-based tenant identity: one client per tenant with a tenant scope, no trigger |
| S6 | Which models are enabled; who is an independent judge? | Accepted (partial) 2026-11-27, see D14 | At least one Sonnet-class, one small and two judge candidates invocable with tool use; a judge differing from every agent model | Same family, different model; raise human calibration to 20 percent |
| S7 | Application Signals and Transaction Search ingestion cost at our volume | Decided 2026-12-07 (see results) | Monthly projection under the allowance; tenant attribute present and queryable on spans; sidecar size settled | Logs and metrics only (no spans); read traces directly with a tenant annotation |
| S8 | `AgentCoreMemorySaver` or `DynamoDBSaver` with the microVM session lifecycle? | Chosen 2026-12-11: `DynamoDBSaver` (langgraph-checkpoint-aws 1.3.1), 7-day TTL, large state chunked in DynamoDB (`CHUNK_` items, no S3 offload). Verified live: every item key starts with the tenant and the tenant-state role is limited by LeadingKeys to `CHECKPOINT_`, `WRITES_` and `CHUNK_` of its tenant. Still open: the resume test (10 of 10) and per-node overhead, measured with the investigator on Day 8 | Resume correct in 10 of 10 runs; per-node overhead under 100 ms p95 (placeholder); large state handled; role reaches only its tenant's checkpoints or risk registered | `DynamoDBSaver` with S3 offload, 7-day TTL, role scoped by leading-key condition |
| S9 | Per-agent machine tokens at the Gateway while carrying a tenant claim | Passed 2026-12-11: built as D29 (6 per-agent clients, AgentCore Identity credential providers, Cedar checks agent and tenant) | Policy can scope tools per calling agent; tenant claim still enforced; token request cost acceptable | Accept residual risk R-06: tools are read-only and tenant-bound |
| S10 | STS session-tag tenant-scoped credentials for DynamoDB (and logs under H1) | Passed 2026-11-27 (DynamoDB); logs under H1 not tested | A role with leading-key conditions driven by the session tag denies other tenants' keys; minting latency acceptable | Code-enforced isolation with tests (as D3) |
| S12 | Does a CloudFront VPC origin to an internal ALB work for us (HTTP origin, ECS targets, WAF on CloudFront, SSE streaming through CloudFront)? | Passed 2026-12-03 except SSE (tested on Day 10 with the BFF) | Distribution reaches the internal ALB; ALB unreachable from the internet; SSE events arrive without buffering; WAF rule blocks a test request; added latency measured | Public ALB limited to the CloudFront managed prefix list plus secret origin header |
| S11 | DNS and outbound reachability from an AgentCore runtime in public mode and in VPC mode | Passed 2026-12-02 (see results); decides D25 | Document what a runtime can resolve and reach in each mode; confirm DNS firewall effect | Choose the posture on documented behavior and register residual risk |

### Spike results

- **S7 (checked 2026-12-07, read only, no cost).** Transaction Search is already ACTIVE for the account (segment destination CloudWatch Logs) with an indexing rule of 100 percent, set on 2026-10-18 by another project; Application Signals already discovers our ECS services and Lambdas. Pricing page: three free months per account, up to 100 GB of span data and 1 million spans indexed as trace summaries. At about 6 spans per second our full volume would use the 1 million indexed spans in about two days. Decision: do not change the account-wide setting; sample 10 percent of traces in our own OpenTelemetry SDK (about 0.7 million spans over 14 days) and keep the trace id in every log line, so no request-level evidence is lost. Verify span volume one day after enabling.
- **S2 and S3 (run 2026-12-08 against the deployed `sre2-dev-tools` stack, no throwaway resources).** Docs: on a JWT gateway the interceptor gets no decoded claims; with `PassRequestHeaders` it reads the Authorization header, which the authorizer has already validated (the signature is not re-verified in the interceptor). The REQUEST interceptor output is what Cedar and the target see. Live (`scripts/verify_tools_live.py`, 25 of 25): a tenant-a token sending `tenant_id: tenant-b` ran as tenant-a (10 of 10 audit lines); the `request_context` added by the interceptor reached the tool; a token holding only the metrics scope saw only `metrics` in `tools/list` and was denied `logs` by Cedar ("Tool Execution Denied ... policy enforcement"); unknown tool rejected; invalid token 401; revoked tenant refused; URL in the log filter refused; another tenant's alarm `not_found`. Two defects found and fixed: the Gateway sends `"gatewayResponse": null` in the request phase (the docs example omits the key), and the policy validator rejected an unscoped forbid. Latency: interceptor p50 2.1 ms, p95 275 ms with the response guardrail, above the 150 ms placeholder; accepted, the screening is a security control. Not yet exercised: the Cedar tenant-equality rule in isolation (the interceptor always satisfies it); planned for the Day 12 game day with the interceptor in pass-through mode.
- **S12 (run 2026-12-03, stack `sre2-dev-edge`, kept as production infrastructure).** CloudFront VPC origin to the internal ALB works: `/healthz` returns 200 through both distributions, unknown paths 404 from the ALB default action, HTTP redirects to HTTPS, the ALB is not reachable from the internet, WAF blocks a 20 KB body on `/api/` and a known-bad input with 403, security headers (HSTS, frame, content type, referrer) are present. Latency through CloudFront to the ALB fixed response: median 0.82 s, min 0.59 s, max 1.03 s from the operator's location (POP MRS), mostly the long-haul hop to us-east-1. **Finding:** the ALB security group must admit CloudFront's own `CloudFront-VPCOrigins-Service-SG` (created by CloudFront on first deployment); a VPC CIDR rule did not work (31 s timeouts and 504). The template now admits only that group (parameter `VpcOriginServiceSgId`), and the origin secret header is the second lock. Server-sent events through CloudFront are tested on Day 10.
- **S10 (run 2026-11-27, cost under 0.01 USD, resources deleted).** Script `scripts/spikes/s10_session_tag_isolation.py`, 12 of 12 checks passed. A role assumed with session tag `tenant=tenant-a` and a `dynamodb:LeadingKeys` condition using `${aws:PrincipalTag/tenant}` can read its own key and is denied GetItem, Query, mixed BatchGet, Scan and PutItem on the other tenant's key. Assume-role with tag values outside the trust-policy allow-list, with wildcard characters, empty, or with no tag was refused (wildcard values are rejected by STS with a validation error). Second mint took 269 ms. The control that matters is the trust policy: only the tools role may set the tag and only to the allowed tenant values. D24 can be accepted for DynamoDB. Not tested: CloudWatch Logs under H1.
- **S1 and S5 (run 2026-11-27, cost under 0.05 USD, resources deleted).** Script `scripts/spikes/s1_s5_cognito_claims.py`, 11 of 11 checks passed. Pool on the Essentials plan with the pre-token Lambda at version V3_0. (1) Native user in group `tenant-a-operator`: access and ID tokens carry `tenant_id=tenant-a` and `role=operator`; the claim survives a refresh. (2) User with no tenant group: the Lambda raises, Cognito returns `UserLambdaValidationException`, no token (fail closed). (3) OIDC-federated user (a second pool as the IdP, classic hosted UI): access and ID tokens carry `tenant_id=tenant-b` from the IdP-to-tenant map; the claim survives a refresh; username is `SpikeOidc_<sub>`. (4) Machine tokens for three clients carry the right `tenant_id` and `role=trigger`; expiry 3600 s; a scope the client was not granted is refused. Conclusion: the design in D2 holds; the `client_id` fallback is not needed for OIDC. Gaps: SAML is untested until the Entra tenant exists; M2M billing not yet checked against the 0.00225 per request price (check in the cost report); groups from the real Okta group claim need the group-claim mapping tested with the real Okta org.
- **S11 (run 2026-12-02, cost under 0.25 USD, all resources deleted; first attempt 2026-11-27 stopped on the VPC quota, raised from 5 to 7).** Script `scripts/spikes/s11_runtime_network_probe.py`: a stdlib-only probe deployed as a code-zip runtime, once in PUBLIC mode and once in VPC mode, invoked, then deleted. **PUBLIC mode: unrestricted egress.** DNS for public and AWS names resolved, TCP connected to arbitrary hosts and ports (example.com, 1.1.1.1), HTTPS to the internet worked (egress address seen). This confirms risk R-21. **VPC mode:** the runtime cannot start from a code zip in a subnet with no S3 path (initialization timed out at 30 s); adding an S3 gateway endpoint fixed it. With only the S3 endpoint, all outbound TCP and HTTPS to the internet and to AWS service endpoints timed out (egress is closed by default). **DNS still resolved external names** through the VPC resolver, so a DNS path remains unless Route 53 Resolver DNS Firewall is added. Conclusion: VPC mode closes egress; reaching Bedrock, the Gateway, STS, logs and the like then needs either a NAT (opens all of 443 to the internet unless a network firewall filters it) or interface endpoints (no internet route). Not yet tested: that the runtime reaches Bedrock, Gateway and Memory through interface endpoints, and the DNS Firewall effect.
- **S6 (run 2026-11-27, no resources created, under 1 USD).** One Converse call with a required tool call per model, temperature 0, 200 tokens. Sonnet 4.5 (global and geo): denied (Legacy, unused 30 days). Sonnet 4.6: OK, correct arguments. Haiku 4.5: OK. Opus 4.5 and 4.6: OK. Nova 2 Lite: OK. Nova Pro v1: OK (geo profile only). Nova Premier: end of life. Sonnet 5, Sonnet 5.5, Haiku 5.5, Opus 5: not available for this account. Nova 2.0 Pro: no inference profile. Judge calibration not done (no human-labelled outputs exist yet); moved to the evaluation phase.

---

## Global change log

| Date | Change |
|---|---|
| 2026-11-27 | Baseline decisions D1 to D10 accepted; spikes S1 to S8 defined. |
| 2026-11-27 | Task 1 refinements: F4-D mitigated not closed; spike S9 candidate; log governor Lambda; chat and checkpoints tables; DynamoDB gateway endpoint; 39 v1 finding ids mapped. |
| 2026-11-27 | User answers: D11 to D18 recorded (1-week timeline at that point; global profiles; both judges tested; shared metrics accepted; ops restricted to IPs; S9 added; no workflows). |
| 2026-11-27 | S6 run: D14 finalized (Sonnet 4.6, Haiku 4.5, Opus 4.6 judge provisional); Sonnet 4.5 denied. |
| 2026-11-27 | Modules 5 to 8 and 12 written; D19, D20, D24, D25, D26 added from their lessons; S10 and S11 added. |
| 2026-12-17 | Guide step 1: page 1 (overview) drafted from the running system, with a real stored investigation as the worked example. The build now opens every page in headless Chrome and fails when a Mermaid diagram does not render (a first draft of the day-in-the-life diagram had a syntax error that only the browser showed). Images with names or account ids were regenerated from the scrubbed HTML sources (4 images, 6 files); OCR of all 22 tracked images finds no names or accounts. |
| 2026-12-17 | Open-source scrub of the text files of the whole repository (user decision): 65 files, 203 replacements by `scripts/oss_scrub.py` (rules for names, accounts and emails are kept outside the repository). Account ids became `<account-id>`, deployment CloudFront domains and Cognito pool ids became placeholders, employer and customer names were removed, the two customer PDFs in `POC/docs` were renamed (their content still names the authors' company and needs a decision). The v1 parameter files now hold placeholders and need real values to deploy. Scripts that defaulted to the UI domain now read `UI_HOST`. Left for step 8: `.kiro/steering/` (live session rules), images and PDFs, git history. `data` template differs from the deployed one by a scrubbed default (CloudFormation will not deploy a text-only change); `release_manifest.py` records it as a known difference. `oss_scan.py` now reports 0 matches in text files. |
| 2026-12-17 | Guide step 0 built (`docs/guide-plan.md`): single-file guide skeleton with seven tabs, search, per-page contents, print, offline Mermaid pinned by version and checksum (`docs/guide/`, `scripts/build_guide.py`; fails on broken links, outside resources and identifiers), and the open-source scanner (`scripts/oss_scan.py`, private denylist outside the repository). First scan of the whole repository: 0 secrets; account ids, emails, deployment domains and employer or customer names to replace (about 25 files plus 2 tracked customer documents and 12 diagrams to review by eye); history is 22 commits by one author, with 186 files that existed once and were deleted. |
| 2026-12-16 | Repository cleanup, phase 1 (approved by the user). Removed: 72 tracked `.pyc` files and a `.gitignore` added (also ignores `.venv/` and `release/*.json`), two one-off hotfix scripts (`deploy-day4-edge-fix.sh`, `deploy-day6-logscope.sh`), the obsolete `docs/parallel-session-b.md`, two superseded `fault-smoke` campaign files, and the generated `release/*.json`. Renamed in the UI: `store.py` to `tenant_store.py`, `supervisor.py` to `supervisor_client.py`. Scripts now read `AWS_PROFILE` and use a repository `.venv` instead of `/tmp`; `check-docs.py` skips `.venv`; `verify.sh` fails cfn-lint on errors only. Rewritten as-built READMEs: scripts, infra, contracts, workload. Kept on purpose: `_from-v1/` and `archive/` until the Day 14 sign-off, `scripts/spikes/` as evidence. Phase 2 waits for the freeze of the other session: rename `deploy-tools.sh` and `deploy-trigger.sh` to `release-*.sh`, `verify_r32_live.py` to `verify_symptom_gate_live.py`, `e2e_investigations.py` and `fault_campaign.py` to `run_*_campaign.py`, `check-docs.py` and `cost-model-calc.py` to snake_case, `infra/gen_*.py` to `generate_<stack>_template.py`, `tools/` to `lambdas/`, rewrite the tools and agents READMEs, drop the hard-coded account id and email default in `data.yaml` (with its next real change, since a template-only change cannot be deployed). |
| 2026-12-16 | Run preparation: `docs/system-walkthrough.html` refreshed (Day 9 live, agents 1.5.0, latest full campaign 4 of 6, D32); `docs/run-day-checklist.md` added; `scripts/attack_ui_live.py` now also checks that the hosted sign-in page renders and offers Okta (46 of 46), the check that would have caught the missing managed-login branding. Alarm email subscription is still PendingConfirmation (needs the user's click). |
| 2026-12-14 | UI features on after D31: `SupervisorTasks` lists `answer_followup` and `cancel_investigation`; chat is offered only on finished records (the supervisor answers from finished records only; the BFF answers 409 `not_finished` otherwise) and stays operator and tenant-admin in the BFF although the supervisor also allows viewers (the identity design keeps follow-up chat from viewers); TCP keepalive (60 s idle, 30 s interval, 5 probes) on the BFF's supervisor client so the NAT gateway's 350-second idle drop cannot cut a 2 to 9 minute call; 92 UI tests; image 9ef186a3 deployed (scan: no CRITICAL). The browser-to-answer gate moves to the final production run (`docs/production-run.md`). |
| 2026-12-14 | Rule layer run on 18 real investigation records (`scripts/ui_gate_report.py`): 0 hard failures after D41; 11 concluded, 7 abstained; 99 to 210 seconds and an estimated 0.40 to 0.91 USD each (10.45 USD for all 18; upper bound at the Sonnet list price). The healthy on-demand question concluded correctly with an `unknown` hypothesis (no anomaly). `verify_identity_live.py` 17 of 17; UI attack checks 44 of 44; posture 67 pass, 0 fail. |
| 2026-12-14 | UI wired to the real supervisor contract: A2A envelope, investigation id chosen by the BFF, background call (an investigation takes minutes), owner remembered for cancel, features flag; 90 UI tests. |
| 2026-12-14 | **Okta sign-in works for a real user (tenant-b).** In a browser, `admin@example.com` (Okta group `sre-admins`, MFA by passkey) signed in through Cognito and the BFF and reached the UI as tenant-admin of Tenant B. This closes the S1 gap for the real Okta group claim. Two findings on the way: the Okta org authorization server returns the `groups` claim only when the `groups` scope is requested (the provider now asks for `openid email profile groups`), and the group-claim filter in Okta must be Starts with `sre-` or Matches regex `sre-.*`. The first attempt without the scope failed closed in the pre-token Lambda (`no mapped role`), as designed. |
| 2026-12-14 | Fix: the Cognito managed login (version 2) showed "Login pages unavailable" because the UI client had no branding style; added `UiLoginBranding` (Cognito default values) to the `identity` stack (single add, approved by the user). Lesson: the Day 2 identity checks used admin token calls and never loaded the hosted login page; `scripts/verify_identity_live.py` should fetch the sign-in page as well. |
| 2026-12-14 | Okta provider added to the `identity` stack (D23, tenant-b): OIDC provider `Okta` against the org issuer, secret read from Secrets Manager by dynamic reference, `groups` claim mapped to the group attribute, enabled on the UI client. Change set reviewed (one add, one in-place modify) and approved by the user. The real-user sign-in test (S1 gap: group claim format) is pending. |
| 2026-12-13 | Cost report built (`scripts/cost_report.py`, first run in `release/`): run rate 5.68 USD per day, about 38 USD to date (2.5 percent of 1,500; unmetered usage excluded). Finding: the budget `sre2-dev-total` filters on the `usecase` tag, which is not an active cost-allocation tag in this linked account, so it reports 0.0 USD and its alerts cannot fire. Needs the account owner (activate the tag) or a budget with a different filter. |
| 2026-12-12 | Day 14 groundwork built: `scripts/verify.sh` (11 suites pass, 1 skip, 0 fail), `scripts/release_manifest.py` with drift check (first run in `release/`). Findings: the alarm topic has no email subscription (alarm and budget emails are not delivered; redeploy `foundation` and confirm), faults log retention 30 versus template 90 (log governor), cosmetic ARN drift on `network`. |
| 2026-12-12 | Day 13 groundwork built: `docs/runbooks-as-built.md` (RB-01 to RB-05, RB-08, RB-11 and new RB-16), `scripts/review_posture.py` (read-only review: 66 pass, 0 fail, 12 warnings; no Access Analyzer finding on sre2 resources), `scripts/teardown.sh` (dry run walked, nothing deleted), `scripts/pause-ui.sh` and `resume-ui.sh` (walked). Open for the user: AWS Config recorder is off; tenant allow-lists in role trust policies are hard-coded to three tenants. |
| 2026-12-12 | Day 12 groundwork built ahead of the agents: 15 red-team and 6 adversarial authored cases (`evals/datasets/`), and `scripts/attack_ui_live.py` run against the live UI, 44 of 44 unauthenticated checks pass (one expectation widened to accept the WAF's 403 on a 3,000-character path). Authenticated checks wait for a browser sign-in. |
| 2026-12-12 | Day 11 rule layer built ahead of the agents (`evals/`): evaluators E1 to E6, E8 to E12 and caps, replay harness, gate (hard gates, baseline comparison), 8 golden live cases from real campaign reports; 29 tests. E12 refined: answer sentences count as leaks only in prompts and tool results. Judge, calibration and online configuration remain for after Day 8. |
| 2026-12-12 | Day 10 (UI and BFF) built and tested locally: BFF with OIDC and PKCE, server-side sessions, CSRF, role matrix, tenant-tagged data role, SSE, safe rendering, SPA; 88 unit tests run in the image build; `ui-registry` stack deployed and the image pushed (scan: no CRITICAL, 16 HIGH in Debian base packages). D40 added. The `ui` stack, the identity callback change and the browser gate wait for the user's approval and for the Day 8 supervisor. |
| 2026-12-17 | Day 11 part 2: correlation and one-at-a-time slot (D34), change-anchored causes (D33), scan exceptions (D35). Live: all 5 faults correct (shared faults 9 of 9 across tenants), no-fault 7 of 7 abstain, zero wrong root causes. |
| 2026-12-16 | Day 11 part 1: R-32 fixed (D32): alarm state check, symptom gate, 2-hour metric baseline; no-fault cases 7 of 7 abstain live. Trigger float bug found and fixed. |
| 2026-12-15 | Day 9 complete: trigger stack live (alarm rule, queue and dead-letter queue, trigger, sweeper); supervisor 1.4.2 with start guards, follow-up chat and cancel (D31). Fixes: HealthyBusy ping, TCP keepalive on A2A, sliding-window rate limit. Alarm email resubscribed; budget made account-wide. New risks R-32 and R-33. |
| 2026-12-13 | Day 8 complete: campaign 4 (v1.3.0) 4 of 6 live, 5 of 6 with v1.3.1 on replay, zero wrong root causes. Open: long-term memory backend (stub), S8 resume test, F-07 queue_backlog abstains. |
| 2026-12-12 | Day 8 part 2: supervisor and investigator runtimes live (5 runtimes), tenant-record role, D30. Campaigns 1 and 2 scored 1 and 2 of 6; rule and prompts revised to v1.2.0. |
| 2026-12-11 | Day 8 part 1: D29 built and verified (per-agent Gateway identity). S9 passed. Gateway accepts only agent clients. |
| 2026-12-11 | D29 accepted: per-agent identity at the Gateway, method by S9 on Day 8. A second session was opened for Day 10 (UI and BFF) in parallel. |
| 2026-12-11 | Day 7 specialist agents live: `agents` stack (three runtimes in VPC mode, checkpoints table, tenant-state role). D25 accepted with eight interface endpoints after the first deploy could not pull from ECR. Checkpoint policy extended to `CHUNK_` keys (the saver chunks large state). Proposal check narrowed to claims that the remediation ran, so observed facts like "revision 4 was deployed at 10:12" pass (12 unit tests). Live gate 10 of 10 on real telemetry; about 85,000 input and 6,000 output tokens, about 0.35 USD per run. Image HIGH findings now 16 (Day 13). S8 chosen, resume test moved to Day 8. S9 still open. |
| 2026-12-08 | Day 6 complete: IAM-layer isolation 18 of 18 (simulator on deployed roles); all Lambda roles moved from the managed basic-execution policy to own-log-group-only; tools Lambda accepts registry tenants only (fuzz finding); 4,000-case fuzz test; live seeded-secret and injection test 12 of 12; nine platform security and error alarms, detection verified in 80 s. New risk R-31 (whole-result screening lets one poisoned line hide a window of log evidence). |
| 2026-12-08 | Day 5 complete: `tools` stack (Gateway, interceptor, seven tools, policy engine with eight Cedar policies in ENFORCE), tool scopes added to the clients, runbook corpus indexed. S2 and S3 passed; S9 deferred to Day 7. 22 tool tests with contract validation, 15 interceptor tests, 25 live checks. |
| 2026-12-08 | Day 4 complete: traces live (OpenTelemetry with SigV4 export to the X-Ray OTLP endpoint, no sidecar, 10 percent parent-based sampling measured at 11.9 percent, tenant.id on server spans, worker continues the message trace, task roles limited to two X-Ray write actions). |
| 2026-12-08 | Day 4 gate passed for alarms, ledger and faults: live campaign of all eight faults, 18 of 18 expected alarms fired (154 s to 879 s), all recovered, ledger markers exactly where expected, tenant-scoped faults alarmed only their tenant. F-06 default set to 5 ms (50 ms produced no errors); F-02 expected alarms include storefront error rate. Traces (S7 implementation) remain for Day 4 close-out. |
| 2026-12-07 | Day 4 (in progress): one image and ECR repository per service (user decision); `observability` stack (12 tenant and 8 shared alarms tagged for the trigger, change ledger Lambda with CloudTrail and ECS deployment rules, 11 unit tests, live check about 30 s from change to record); `faults` stack (injector with catalog as code, manifests before change, lock, scheduled recovery, kill switch; 17 unit tests). Injector incident during the first campaign (reserved word), contained and fixed, see the workload document. S7 decided: Transaction Search is already active account-wide with 100 percent indexing set by another project; the account setting is left alone, and our spans will be head-sampled at 10 percent in code to stay inside the free indexing allowance. WAF per-IP rate rule exempts the NAT address only. Log governor now fills gaps only (it had overwritten 14-day retention). |
| 2026-12-05 | Day 3: `registry` and `workload` stacks deployed; image built for ARM64 with 14 unit tests in the build, scan without CRITICAL findings (13 HIGH, reviewed at the Day 13 gate); real traffic for three tenants through CloudFront and WAF; 100 percent of request log lines carry a valid tenant; per-tenant percentiles from EMF; pause and resume tested; DNS Firewall allow-list extended to the private service namespace. Traces deferred to Day 4 with S7. |
| 2026-12-03 | Day 2: `identity` stack deployed (pool on Essentials, prefix domain, resource server with 9 scopes, UI client without secret, 3 machine clients plus eval client, groups, pre-token Lambda V3_0 with 19 unit tests); registry seeded; 17 live identity checks passed (machine and user claims, no-group denial, suspended tenant denial and recovery). `edge` stack deployed (CloudFront x2, VPC origin, internal ALB, WAF with logging); S12 passed. D16 IP restriction deferred by the user. |
| 2026-12-02 | Day 1 complete: stacks `foundation`, `data`, `network`, `guardrails` deployed (guardrail version 2 pinned after PII masking was set for input and output); S11 passed, D25 recommendation recorded. |
| 2026-12-02 | Day 1: foundation stack deployed (KMS, audit bucket, boundary, budget, topic, log governor); VPC quota raised 5 to 7 (approved); D28 added (CloudFront, no domain); S12 added; S4 closed. |
| 2026-11-27 | Day 1: spikes S1 (native and OIDC), S5 and S10 passed; S11 blocked by the VPC quota (5 of 5). D24 accepted for DynamoDB. |
| 2026-11-27 | Design set (19 documents), three security documents and `PLAN.md` written; D26 accepted; D27 added; D16 superseded in part. |
| 2026-11-27 | User restructure request: D21 (folders), D22 (design depth), D23 (IdP sources); D11 changed to a 2-week timeline; budget split recomputed. |
