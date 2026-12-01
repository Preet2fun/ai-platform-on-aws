# SRE v2 Revamp Journey (module-by-module)

Working agreement for revamping the SRE multi-agent use case using the AWS Marketplace
"AI agent learning series" (14 modules of AWS best practices). Read together with
`repo-structure.md`; that file's rules always win.

## How the journey works
1. The user walks the 14 modules one at a time and brings notes from each.
2. For each module the user asks for two kinds of output:
   - **Common notes** -> `AI-PLATFORM/` (generic, use-case-agnostic, component x 6 pillars,
     sources cited). Follow all four hard rules in `repo-structure.md`. Never mention SRE,
     tenants named in the SRE app, account IDs, or anything from `PRODUCTION/` or `POC/`.
   - **SRE design / build / deploy** -> `PRODUCTION/use-cases/sre-v2/` (new folder),
     referencing `AI-PLATFORM/` notes. Reuse v1 assets from `PRODUCTION/use-cases/sre/` by
     copying what still fits; do not rebuild what already works.
3. Do module notes first (AI-PLATFORM), then apply them to SRE v2 in a separate step.
   Do not mix SRE specifics into AI-PLATFORM notes, even as "examples", unless the user
   explicitly asks.

## Hard constraints
- **Do not modify existing RAG use cases** (`PRODUCTION/use-cases/rca`,
  `PRODUCTION/use-cases/cloud-security-knowledge-hub`, `PRODUCTION/use-cases/security`, and
  `AI-PLATFORM/rag/`). Read-only unless the user explicitly says otherwise.
- **No dummy / synthetic data in SRE v2.** Telemetry comes from a real (minimal) multi-tenant
  app running on AWS and landing in CloudWatch. v1 synthetic data stays on disk as history
  but is not used by v2.
- **v1 stays frozen** in `PRODUCTION/use-cases/sre/` (read-only baseline). Copy v1 assets
  (agents, tools, infra, evals, gui, security-review) into `sre-v2/` only where they still
  fit, and adapt them there.
- **Budget: USD 1,500 total** for the whole effort. Raise cost constraints with the user as
  they appear, before provisioning anything expensive. Prefer serverless/consumption
  pricing (Fargate, Lambda, AgentCore consumption). Flag always-on costs (NAT gateway,
  interface VPC endpoints, ALB hours, OpenSearch, etc.) before using them. Tear down or
  scale to zero when idle.
- **No assumptions about production-grade claims.** If something is unverified, say so, and
  verify against current AWS docs before writing it down.

## Decisions made
- v2 lives in `PRODUCTION/use-cases/sre-v2/`; v1 folder is untouched.
- **v1 agents are already LangGraph and were really deployed and validated** (on synthetic
  data, POC-grade). v2 reuses v1 agent/tool/infra code as much as possible and upgrades it to
  production grade; only the data source (real telemetry) and the hardening change.
- **Agent framework: LangGraph** (fixed). Design every module's application to SRE v2 with
  LangGraph as the orchestration framework, hosted on AgentCore Runtime. Module examples that
  use other frameworks (for example Strands) are read for concepts only.
- **One Cognito user pool with three IdPs** (native, Okta OIDC, SAML). Tenant is derived from
  the verified identity, never from caller-supplied fields.
- Tenant 3 is **SAML via Microsoft Entra**; the user will provide the Entra tenant. Treat it
  as a real, planned IdP in all designs. Do not mock it.

- **The approved working plan is `PRODUCTION/use-cases/sre-v2/DESIGN-PLAN.md`.** Follow it during
  implementation. Changes to the plan are edited in that file and logged in its Change Log
  before building. Task order and status live in its section 13.
- Pooled tenancy, new dedicated VPC, RCA plus proposal only (no write permissions on the workload),
  alarm-triggered plus on-demand investigations, scripted deploys (no CI/CD yet), own evals plus
  AgentCore Evaluations, no third-party tools.

## Module map (user's URL order)
1 Introduction to AI agents - 2 Agent frameworks and building blocks - 3 Agent evaluation
and decision engines - 4 Multi-agent architectures - 5 Domain-specific agent applications -
6 Agent orchestration - 7 Agent memory systems - 8 Agent identity and access management -
9 Data pipelines and lineage - 10 Agent exposure and integration - 11 MLOps and development
lifecycle - 12 Security and observability - 13 and 14 pending from the user.
Module pages at https://aws.amazon.com/marketplace/build-learn/ai-agent-learning-series/<slug>
are readable with web_fetch (full mode).

## Target shape (see PRODUCTION/use-cases/sre-v2/VISION.md)
- Small multi-tenant demo app (containers on ECS Fargate) emitting real metrics, logs,
  traces to CloudWatch.
- Agentic SRE platform on Bedrock AgentCore that reads that telemetry and performs
  autonomous RCA.
- Three tenants, three identity patterns: Cognito-native, Okta OIDC (OAuth 2.0), SAML.
  Cognito is the single front door for both the app UI and the agent UI.
- One shared ALB (host/path routing) fronting the app UI and the agent UI where practical.

## Safety
- Ask before deploying, deleting, or changing IAM/network/identity in the AWS account
  `001961766007` (profile `agentcore`, us-east-1). v1 stacks stay running until the user
  approves a cutover or teardown.
- v1 code in `sre/` is not modified by v2 work. Tagging v1 is optional now that v2 is a
  separate folder.
