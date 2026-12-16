# ADR-0012: Spike S2: Gateway request interceptor can read the validated JWT claims and overwrite tool arguments

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
The interceptor is the control that closes v1 F6-B. It must see claims the Gateway already validated.

Basis: Gateway supports at most one request and one response interceptor Lambda; request headers are passed only when enabled. https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors.html

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S2`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. Create a Gateway with a `CustomJWT` inbound authorizer pointing at the throwaway pool from S1, `AllowedClients` set to one client.
2. Create an echo tool Lambda target (returns its input) and an interceptor Lambda with request headers passing enabled. The interceptor logs the full event shape (redacting tokens) and returns the request with `arguments.tenant_id` replaced by the claim value.
3. Call the Gateway over MCP (`tools/call`) with a valid token and `arguments.tenant_id = other-tenant`. Expect the echo tool to show the claim value.
4. Call with an expired token, a token for a client not in `AllowedClients`, and a malformed token. Expect rejection and **no interceptor invocation** (check the Lambda log).
5. Record exactly where the claims appear in the interceptor event: a parsed claims object, or only the Authorization header that must be decoded. If only the header, document that decoding without verification is acceptable only because the Gateway has already validated the token, and prove it with the previous step.
6. Measure interceptor added latency over 50 calls (p50, p95).

## Success criteria
- Interceptor receives the tenant claim by a documented, reliable path.
- Tool receives the verified tenant, not the caller-supplied one, in 50 of 50 calls.
- Invalid tokens never reach the interceptor.
- Added latency p95 below a PLACEHOLDER threshold (set at 150 ms, to be calibrated).

## Fallback if the spike fails
Tools Lambda reads claims from a forwarded header and compares to its own argument, rejecting mismatch (fail closed). Cedar policy (S3) still enforces tenant equals claim. Tests cover the Lambda path.

## Expected cost
Under 1 USD. Gateway invocation is 0.000005 each (VERIFIED).

## Evidence to record
Redacted interceptor event sample; latency table.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
