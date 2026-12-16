# ADR-0013: Spike S3: AgentCore Policy availability and GA status in us-east-1, and Cedar attribute access to claims

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
Policy is the deterministic authorization layer (tenant equals claim, read-only allow-list, maximum window). Availability, resource model and Cedar attribute names are unverified.

Basis: AgentCore Policy evaluates Cedar policies at the Gateway on identity and tool inputs and writes CloudWatch audit logs. https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html . Authorization request price 0.000025 (VERIFIED).

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S3`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. Check the control-plane API in us-east-1 for policy engine operations (`aws bedrock-agentcore-control help | grep -i policy`) and the CloudFormation resource types (`aws cloudformation list-types --visibility PUBLIC --filters TypeNamePrefix=AWS::BedrockAgentCore`). Record GA or preview status from the docs page.
2. Create a policy engine, attach to the S2 Gateway in log-only mode first, then enforce mode.
3. Author Cedar policies: (1) permit only the seven read-only tools; (2) permit only when `principal` claim `tenant_id` equals the tool input `tenant_id`; (3) forbid when the requested window exceeds the maximum.
4. Run a six-case matrix: allowed call; tenant mismatch; tool not in the list; window too large; missing claim; wrong client. Record decisions and the audit log lines.
5. Test interaction with the S2 interceptor: if the interceptor already overwrote the argument, the mismatch case must be tested without the interceptor to prove the policy works independently.
6. Measure added latency over 50 calls.

## Success criteria
- Policy is available in us-east-1 with a documented status; resource types are creatable by CloudFormation or API.
- All five deny cases are denied and each decision appears in the audit log.
- Cedar can reference the claim and the tool input by documented attribute names.
- Added latency p95 below a PLACEHOLDER of 100 ms.

## Fallback if the spike fails
Interceptor-only enforcement plus contract tests and cross-tenant red-team evaluations. Record the lost defense-in-depth in the threat model residual register.

## Expected cost
Under 1 USD at 0.000025 per authorization.

## Evidence to record
Policy text (Cedar), decision table, audit sample.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
