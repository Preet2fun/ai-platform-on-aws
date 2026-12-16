# ADR-0015: Spike S5: Cognito machine-to-machine token pricing and `tenant_id` claim under the V3 trigger

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
The alarm path obtains a per-tenant machine token. Price per request is known (0.00225, VERIFIED) but tier boundaries are not (U6 in the cost model), and the V3 trigger behavior must be proven.

Basis: Pre token generation V3 adds claims for machine-to-machine; separate pricing. https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S5`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. In the S1 pool, create three client-credentials app clients with a custom resource server scope `sre2/investigate`.
2. Attach a V3 trigger that sets `tenant_id` from a mapping of client id to tenant stored in the registry (DynamoDB or Lambda environment for the spike).
3. Request 100 tokens (one per call, no caching) and decode three of them; confirm the claim.
4. After 24 to 48 hours, read Cost Explorer filtered by service Amazon Cognito and usage type containing `M2MTokenRequests`; compare to 100 times 0.00225.
5. Record the tier boundary text from the pricing page in a browser (JavaScript rendered).
6. Test token caching in a stub trigger: one token per 55 minutes per tenant.

## Success criteria
- Claim `tenant_id` present in all three tenants' machine tokens.
- Billed amount within 10 percent of the price list unit price.
- Tier boundaries documented; monthly projected token cost under 5 USD with caching.

## Fallback if the spike fails
Scope-based tenant identity: one client per tenant with a tenant-specific scope (for example `tenant-a/investigate`) and no trigger; the authorizer requires the scope and the interceptor derives tenant from it.

## Expected cost
About 0.23 for 100 tokens plus Lambda free tier.

## Evidence to record
Cost Explorer screenshot values (text), decoded claims.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
