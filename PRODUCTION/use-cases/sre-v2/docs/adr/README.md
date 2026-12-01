# ADR index

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) sections 1 and 4

Architecture decision records. ADR-0001 to ADR-0010 record the locked decisions D1 to D10. ADR-0011 to ADR-0018 are stubs for spikes S1 to S8, filled in by Task 2.

Format: context, decision, consequences (accepted ADRs); context, exact test procedure, success criteria, fallback, evidence (spike ADRs).

| ADR | Title | Plan item | Status |
|---|---|---|---|
| ADR-0001 | [LangGraph on AgentCore Runtime, CloudFormation for IaC](ADR-0001-langgraph-on-agentcore-runtime.md) | D1 | Accepted |
| ADR-0002 | [One Cognito user pool with three identity providers](ADR-0002-one-cognito-pool-three-idps.md) | D2 | Accepted |
| ADR-0003 | [Pooled tenancy with code-enforced telemetry isolation](ADR-0003-pooled-tenancy.md) | D3 | Accepted |
| ADR-0004 | [New dedicated VPC, ALB, HTTPS on a user-registered domain](ADR-0004-dedicated-vpc.md) | D4 | Accepted |
| ADR-0005 | [Agents perform RCA plus proposal only, no write permissions](ADR-0005-rca-plus-proposal-only.md) | D5 | Accepted |
| ADR-0006 | [CloudWatch alarm triggered investigations plus on-demand investigations](ADR-0006-alarm-triggered-plus-on-demand.md) | D6 | Accepted |
| ADR-0007 | [Scripted deploys, no CI/CD pipeline for now](ADR-0007-scripted-deploys-no-cicd.md) | D7 | Accepted |
| ADR-0008 | [AgentCore Evaluations plus our own evaluators and runner](ADR-0008-evaluation-agentcore-plus-own.md) | D8 | Accepted |
| ADR-0009 | [Total budget USD 1,500 with enforced guards](ADR-0009-budget-usd-1500.md) | D9 | Accepted |
| ADR-0010 | [Existing RAG use cases and the standards folder are read-only](ADR-0010-do-not-modify-rag-use-cases.md) | D10 | Accepted |
| ADR-0011 | [Spike S1: Pre token generation v2 adds `tenant_id` to the access token for federated (OIDC and SAML) users](ADR-0011-pretoken-tenant-claim-federated.md) | S1 | Proposed, pending spike |
| ADR-0012 | [Spike S2: Gateway request interceptor can read the validated JWT claims and overwrite tool arguments](ADR-0012-gateway-interceptor-reads-claims.md) | S2 | Proposed, pending spike |
| ADR-0013 | [Spike S3: AgentCore Policy availability and GA status in us-east-1, and Cedar attribute access to claims](ADR-0013-agentcore-policy-availability-cedar.md) | S3 | Proposed, pending spike |
| ADR-0014 | [Spike S4: ALB `authenticate-cognito`: token refresh behavior and access token forwarding header](ADR-0014-alb-authenticate-cognito-behavior.md) | S4 | Proposed, pending spike |
| ADR-0015 | [Spike S5: Cognito machine-to-machine token pricing and `tenant_id` claim under the V3 trigger](ADR-0015-cognito-m2m-pricing-and-claim.md) | S5 | Proposed, pending spike |
| ADR-0016 | [Spike S6: Models enabled in the account: smaller model for extraction, stronger independent judge](ADR-0016-models-enabled-judge-independence.md) | S6 | Proposed, pending spike |
| ADR-0017 | [Spike S7: Application Signals and Transaction Search ingestion cost at our volume](ADR-0017-appsignals-transaction-search-cost.md) | S7 | Proposed, pending spike |
| ADR-0018 | [Spike S8: `AgentCoreMemorySaver` versus `DynamoDBSaver` with the microVM session lifecycle](ADR-0018-checkpointer-agentcore-vs-dynamodb.md) | S8 | Proposed, pending spike |

Rules: a change to an accepted ADR needs a new ADR that supersedes it and a row in the DESIGN-PLAN Change Log. A spike result that invalidates a plan control is logged the same way (plan section 15 risk row).
