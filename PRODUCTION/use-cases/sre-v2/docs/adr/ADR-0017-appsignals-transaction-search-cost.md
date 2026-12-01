# ADR-0017: Spike S7: Application Signals and Transaction Search ingestion cost at our volume

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
Observability spend is uncertain (UNVERIFIED U5, U15). Sampling and content settings must be chosen from measured bytes.

Basis: Application Signals processes CloudTrail change events for ECS, ALB, Lambda and AgentCore Runtime. https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Application-Monitoring-Sections.html . Price rows VERIFIED: Application Signals 0.35 per GB, CloudWatch Logs 0.50 per GB.

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S7`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. Run after the Task 4 workload exists, or earlier with a single instrumented container and a request loop at 3 requests per second. Use throwaway log groups tagged `spike=S7`.
2. Enable Application Signals on the ECS service; enable Transaction Search with 100 percent span ingestion for 24 hours, then with 20 percent for 24 hours.
3. Read `IncomingBytes` for the log group that stores spans, the Application Signals data volume, and the X-Ray trace count. Convert to GB per month.
4. Compute monthly cost with the verified rates and compare with the 15 USD per month PLACEHOLDER allowance.
5. Record the sidecar CPU and memory consumption to settle U15.

## Success criteria
- Measured monthly projection under the allowance at the chosen sampling.
- Tenant attribute is present on spans and queryable (needed by the tools Lambda).
- Sidecar size settled.

## Fallback if the spike fails
Logs and metrics only, no spans; traces tool then reads X-Ray directly with the tenant annotation, or is dropped from the first release.

## Expected cost
Under 3 USD.

## Evidence to record
Bytes per hour table, projected cost, chosen sampling rule.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
