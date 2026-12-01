# ADR-0008: AgentCore Evaluations plus our own evaluators and runner

Status: Accepted (baseline v0.1, decision D8) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
The user wants automated online and offline evaluation for continuous verification. AgentCore Evaluations supports LangGraph and has online, on-demand, batch and dataset modes, with dataset evaluation in public preview. Module 3 requires a different-model judge, human calibration and gates.

## Decision
Use AgentCore Evaluations (built-in and custom evaluators) for online monitoring of live sessions and for batch where it fits. Run our own replay runner, rule-based evaluators, judge Lambda and `verify.sh` gate so the gate does not depend on a preview feature. No third-party tools. Detailed in [03-evaluation-plan.md](../03-evaluation-plan.md).

## Consequences
Built-in evaluators are priced at 2.40 per million input tokens and 12.00 per million output tokens (VERIFIED), about 0.23 per fully sampled investigation, so online sampling defaults to 10 percent. Two evaluation systems must be kept consistent; both emit the same score schema.

## Alternatives considered
- AgentCore only: rejected because dataset evaluation is preview and gates need determinism.
- Own only: rejected because the user wants AgentCore Evaluations used.

## References
- DESIGN-PLAN section 1 D8, 8
- https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/evaluations.html
