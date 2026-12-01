# SRE Multi-Agent Platform v2: Vision and End Goal

Status: **draft for confirmation**. Design decisions are made module by module; open
questions are listed at the end. v1 (synthetic data, P0-P8) remains in this folder as the
baseline (frozen in `../sre/`).

## End goal

Build a production-grade, multi-tenant, agentic SRE platform on Amazon Bedrock AgentCore
that **autonomously investigates real incidents in real running workloads** and does so with
tenant-level isolation, tenant-specific enterprise login, full auditability, and a bounded
cost footprint.

Concretely, v2 is successful when:

1. A small multi-tenant app runs on AWS and produces **real** metrics, logs and traces in
   CloudWatch, with a way to inject real faults (bad deploy, dependency latency, resource
   exhaustion, error spikes) per tenant.
2. The SRE agent system **pulls that telemetry itself** (CloudWatch Metrics, Logs Insights,
   X-Ray / Application Signals traces, deployment and config change events) and produces an
   **RCA with evidence** for an alarm or a human question, without hand-fed data.
3. The agent system can take **bounded autonomous operations** (for example: open a ticket,
   propose or run a pre-approved remediation) under policy, with human approval where the
   blast radius requires it.
4. **Tenant isolation holds end to end**: identity, data access, memory, tool access,
   telemetry visibility and cost attribution are scoped per tenant.
5. Three tenants sign in through **three different identity patterns** to the same
   platform, with one consistent authorization model behind them.
6. The design follows the 14 AWS module best practices, and the generic lessons are captured
   in `AI-PLATFORM/` so any future use case can reuse them.

## Components

### A. Demo workload ("the app under watch")
- Minimal containerized multi-tenant web app (2-3 small services: for example web/API plus a
  worker and a datastore), on **ECS Fargate**. Smallest thing that yields realistic
  telemetry and realistic failure modes.
- Tenant-aware: every request, log line, metric dimension and trace carries a tenant id.
- Instrumented with OpenTelemetry / CloudWatch Application Signals, plus structured logs and
  custom metrics.
- Has its own tenant-wise login (same Cognito front door as the agent UI).

### B. Agentic SRE platform (AgentCore)
- **Framework: LangGraph**, hosted on AgentCore Runtime.
- Reuses v1 pieces where they fit (copied from `../sre/`): Supervisor + specialist agents (investigator, telemetry,
  change, remediation) over A2A, Gateway tools, Memory, Observability, Evaluations.
- Telemetry tools switch from synthetic scenarios to **live CloudWatch / X-Ray / change
  event queries**, scoped per tenant.
- Architecture is re-derived from the 14 modules; v1 shape is a starting point, not a
  constraint.

### C. Identity and access
- **Amazon Cognito** is the front door for the app UI and the agent UI.
- Tenant 1: Cognito-native users.
- Tenant 2: **Okta via OIDC (OAuth 2.0)** federated into Cognito.
- Tenant 3: **SAML 2.0** IdP federated into Cognito.
- Tenant identity is derived from the verified identity and mapped to AgentCore Identity /
  Gateway authorization. No trust in caller-supplied tenant fields.

### D. Edge
- One shared **ALB** (host or path routing) for the app UI and the agent UI, with
  Cognito/OIDC authentication at the edge where it fits. WAF decision to be made against
  budget.

### E. Cost posture
- Total budget **USD 1,500**. Serverless-first, scale to zero when idle, tear down
  between sessions. Cost estimates are produced per module before provisioning and must be
  validated against current AWS pricing.

## What carries over from v1
- Agent code, A2A wiring, Gateway/tool patterns, memory design, evals harness, GUI, IaC
  and the 10-layer security review (its findings become v2 requirements: de-wildcarded A2A
  IAM, per-agent identity and scopes, Guardrails, content-on-spans policy, network
  isolation, BFF auth, secret rotation and CMKs).

## What is dropped
- Synthetic tenants, scenarios and scripted ground truth as the data source.

## Decisions made
- v2 is a new folder (`sre-v2/`); v1 in `../sre/` is frozen.
- Cognito topology: **one user pool, three IdPs** (native, Okta OIDC, SAML).
- Tenant 3 SAML IdP: **Microsoft Entra**, user will provide it; treated as a real IdP.
- Agent framework: **LangGraph**. v1 agents are already LangGraph and deployed/validated, so v2 reuses them heavily and hardens them.

## Open questions (to settle as modules progress)
1. Network: AgentCore VPC mode and the cost of interface endpoints / NAT versus public mode
   with strong identity gating.
2. Autonomy level for remediation and approval flow.
3. Bedrock model choice per agent (cost).
4. Which v1 agents/tools need structural change (not just data-source swap) to meet the module best practices? (assess per module.)
5. Entra tenant details and timing (needed when we build the identity module).

## Update: decisions from the planning session
The working plan is `DESIGN-PLAN.md` in this folder. It supersedes the open questions above:
- Network: dedicated new VPC (not the RAG hub's), new ALB, HTTPS on a user-registered domain.
- Tenancy: pooled single app; telemetry isolation enforced in the tool layer (residual risk documented).
- Autonomy: RCA plus proposal only; no write permissions on the workload; no external ticketing.
- Trigger: CloudWatch alarm plus on-demand investigation in the UI.
- Deploys: scripted, no CI/CD for now. Evaluation: AgentCore Evaluations plus own online/offline evals.
- Entra SAML is tenant 3 and will be supplied by the user.
