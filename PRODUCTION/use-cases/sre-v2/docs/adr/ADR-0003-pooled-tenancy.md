# ADR-0003: Pooled tenancy with code-enforced telemetry isolation

Status: Accepted (baseline v0.1, decision D3) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
One shared demo app serves all tenants. CloudWatch IAM cannot filter log content by field, so the identity that reads telemetry can technically read every tenant's rows.

## Decision
Pooled model. The tools Lambda is the only reader of telemetry. It builds queries from fixed parameterized templates, always injects the tenant filter from the verified claim, caps result size and time window, field-allow-lists output and logs every query with tenant and caller. A Gateway request interceptor overwrites any tenant argument and a Cedar policy enforces tenant equals claim. Residual risk is accepted and registered (R-01 in [02-threat-model.md](../02-threat-model.md)). Hardening option H1: per-tenant log groups and STS session tags so IAM enforces log access.

## Consequences
Lowest cost and simplest workload. The isolation guarantee is as strong as our code and tests, so cross-tenant red-team evaluations are a release gate. Memory isolation has the same risk class. Moving to H1 later requires per-tenant log groups; the tools Lambda abstraction is designed so that change is local.

## Alternatives considered
- Silo per tenant (three app stacks): rejected on cost.
- Per-tenant log groups from day one (H1): not rejected, deferred; adds log group and IAM session tag work but gives platform-enforced isolation.

## References
- DESIGN-PLAN section 1 D3, 5.3
- https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-security-best-practices.html
