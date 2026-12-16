# ADR-0018: Spike S8: `AgentCoreMemorySaver` versus `DynamoDBSaver` with the microVM session lifecycle

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
Checkpoint durability decides crash recovery and stalled-run behavior (closes v1 P5-REL). microVM sessions have an idle timeout and a maximum duration.

Basis: LangGraph checkpointers for AWS: `AgentCoreMemorySaver`, `DynamoDBSaver` (S3 offload, TTL). https://pypi.org/project/langgraph-checkpoint-aws/ . Session behavior: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-sessions.html

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S8`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. Build a 4-node LangGraph with typed state, one node that sleeps 20 seconds, and a conditional edge. Deploy it twice to a throwaway Runtime, once with each checkpointer, thread id equal to `{tenant}:{investigation}`.
2. Run 10 times per checkpointer. In each run call `StopRuntimeSession` during the sleeping node, then invoke again with the same thread id on a new session. Record whether execution resumes from the last completed node and whether the state is identical.
3. Let a session idle past the idle timeout, then resume. Record behavior.
4. Write a state larger than 64 KB. Record behavior (event size limits; S3 offload for `DynamoDBSaver`).
5. Measure per-node checkpoint write latency (p50, p95) and cost per run from the price list (events billed 12 KB minimum to 64 KB maximum).
6. Check tenant isolation: attempt to read another thread id's checkpoint with the role used by the agent. Document how scoping is enforced (IAM leading keys for DynamoDB, actor ID for Memory).

## Success criteria
- Resume is correct in 10 of 10 runs for the chosen saver.
- Per-node overhead under a PLACEHOLDER of 100 ms p95.
- Large state handled without data loss.
- A least-privilege role can reach only its own tenant's checkpoints, or the residual risk is registered.

## Fallback if the spike fails
`DynamoDBSaver` with S3 offload, TTL 7 days, role scoped by `dynamodb:LeadingKeys` to the tenant prefix.

## Expected cost
Under 2 USD.

## Evidence to record
Resume matrix, latency table, isolation test notes.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
