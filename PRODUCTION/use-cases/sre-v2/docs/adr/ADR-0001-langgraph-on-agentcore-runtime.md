# ADR-0001: LangGraph on AgentCore Runtime, CloudFormation for IaC

Status: Accepted (baseline v0.1, decision D1) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
v1 agents are already LangGraph and were deployed and validated on synthetic data. Module 2 describes the framework choice as the choice of how the five blocks (LLM, tools, memory, state, orchestrator) are wired, and LangGraph provides typed state and checkpointers.

## Decision
Keep LangGraph as the orchestration framework. Host each agent as an AgentCore Runtime (platform V2, microVM per session). Define infrastructure in CloudFormation, one stack per concern, consistent with v1 `infra/*.yaml`. v1 code is copied into `_from-v1/` and adapted; v1 stays frozen.

## Consequences
Reuse cuts the build effort (see [08-v1-reuse-map.md](../08-v1-reuse-map.md)). Module examples that use other frameworks are read for concepts only. CloudFormation resource coverage for newer AgentCore resources (Policy, Evaluations) must be checked in Task 3; where a resource has no CloudFormation type, a scripted API call with an idempotency check is the fallback and is recorded in the stack README.

## Alternatives considered
- Strands Agents: used in module examples; rejected because v1 is LangGraph and the user fixed LangGraph.
- Terraform or CDK: rejected to stay consistent with v1 IaC and avoid a second toolchain.

## References
- DESIGN-PLAN section 1 D1, 5.4
- https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-sessions.html
