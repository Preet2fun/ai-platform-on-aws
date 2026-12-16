# ADR-0010: Existing RAG use cases and the standards folder are read-only

Status: Accepted (baseline v0.1, decision D10) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
`rca`, `cloud-security-knowledge-hub`, `security` and `AI-PLATFORM/rag/` are existing assets with their own stacks.

## Decision
v2 reads them, never edits them. Any shared need is met by copying into `sre-v2/`. v2 does not import from or deploy into their stacks, VPC, Guardrail or memory.

## Consequences
Duplication of a few patterns is accepted to protect existing systems. Also keeps `AI-PLATFORM/` independent of `PRODUCTION/` as required by the repository rules.

## Alternatives considered
- Share the RAG hub's Guardrail: rejected, plan 5.7 requires a new one.

## References
- DESIGN-PLAN section 1 D10
- https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-security-best-practices.html
