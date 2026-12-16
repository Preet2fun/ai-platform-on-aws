# ADR-0006: CloudWatch alarm triggered investigations plus on-demand investigations

Status: Accepted (baseline v0.1, decision D6) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
Investigations must start autonomously from real alarms. Operators also need to ask questions and follow up.

## Decision
Alarm to EventBridge to trigger Lambda, with dedupe, per-tenant rate limit and budget checks before invoking the supervisor with a per-tenant machine token. The agent UI also starts on-demand investigations with the operator's own token. Both paths end in the same supervisor entry point and the same terminal states.

## Consequences
One code path for human and machine identity (JWT with `tenant_id`). Cost guards are mandatory because an alarm storm becomes an LLM bill (risk R1 in [04-cost-model.md](../04-cost-model.md)). Machine token requests have a unit price of 0.00225 (VERIFIED), so the trigger caches tokens.

## Alternatives considered
- Polling for alarms: rejected, adds a always-on component.
- SNS to Lambda: equivalent; EventBridge chosen for filtering and dedupe keys on the event.

## References
- DESIGN-PLAN section 1 D6, 9
- https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Application-Monitoring-Sections.html
