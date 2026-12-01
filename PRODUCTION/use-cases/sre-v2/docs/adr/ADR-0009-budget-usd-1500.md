# ADR-0009: Total budget USD 1,500 with enforced guards

Status: Accepted (baseline v0.1, decision D9) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
A fixed budget for the whole effort. DESIGN-PLAN section 10 allocated 600 tokens, 525 always-on, 225 evaluation, 150 reserve, pending a pricing pass.

## Decision
Keep 1,500. Pricing pass complete ([04-cost-model.md](../04-cost-model.md)). Enforce through AWS Budgets, a daily token-spend metric, per-investigation, per-tenant and global caps, and pause by default. 24x7 operation for 4 months is estimated at about 669 for infrastructure, which exceeds the 525 bucket; paused operation at 300 hours per month is about 378.

## Consequences
Cost becomes a design input: evaluation runs use a smoke subset per change; replay still spends tokens (about 58 per 50-case run). Unverified items are carried as an allowance. Open decision: whether to move 75 from tokens to evaluation (Q2).

## Alternatives considered
- Per-service hard stops through Budget actions: not used now; actions cost 0.10 per budget-day and need IAM that changes resources.

## References
- DESIGN-PLAN section 1 D9, 10
- https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/
