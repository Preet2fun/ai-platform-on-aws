# ADR-0005: Agents perform RCA plus proposal only, no write permissions

Status: Accepted (baseline v0.1, decision D5) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
The vision includes bounded autonomous operations, but the user decided on RCA plus proposal for this phase and no external ticket system.

## Decision
No agent role has any write or mutating action on the workload. The proposal agent has no tools at all. Proposals are stored in the investigations table and shown in the agent UI. Remediation execution is out of scope and would need its own ADR, approval flow and a separate role.

## Consequences
Blast radius of a compromised or confused agent is limited to wrong advice and cost. Evaluation can score proposals offline without side effects. The v1 remediation agent is renamed and reduced (see [08-v1-reuse-map.md](../08-v1-reuse-map.md)).

## Alternatives considered
- Pre-approved automated remediation: deferred; needs approval workflow and write roles.
- Ticketing integration: removed (closes v1 F9-B).

## References
- DESIGN-PLAN section 1 D5, 5.4
- https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html
