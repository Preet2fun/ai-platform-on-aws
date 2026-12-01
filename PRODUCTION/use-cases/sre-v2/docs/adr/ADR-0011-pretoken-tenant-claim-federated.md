# ADR-0011: Spike S1: Pre token generation v2 adds `tenant_id` to the access token for federated (OIDC and SAML) users

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
Core of the identity design. If the claim does not reach the access token of federated users, Runtime and Gateway authorizers cannot require it.

Basis: Cognito pre token generation, event version V2 (user sign-in) and V3 (machine-to-machine), needs Essentials or Plus. https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S1`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. Create a throwaway user pool, plan Essentials, tag `spike=S1`.
2. Create a Lambda (Python, 20 lines) set as pre token generation trigger with `LambdaVersion` V2_0. It reads the identity provider name from `event.request.userAttributes.identities` (federated) or the admin-only `custom:tenant_id` (native) and returns `response.claimsAndScopeOverrideDetails.accessTokenGeneration.claimsToAddOrOverride = {tenant_id: <value>}`. No mapping means raise an error (fail closed).
3. Create three app clients: one UI client (authorization code, secret), restricted to the IdPs under test. Native user: create 2 users via `admin-create-user`; set `custom:tenant_id` as admin; ensure the app client has no write permission on that attribute.
4. Federated user: configure an OIDC IdP. Use the Okta developer org when available. If Okta is not ready, a second throwaway Cognito user pool configured as an OIDC provider is an AWS-only stand-in for the OIDC code path. SAML is verified for the same event shape in Task 13 with Entra; note the limitation in the result.
5. Sign in through the hosted UI for each user. Decode the access token (header and payload only) and record the `tenant_id`, `iss`, `client_id`, `sub` claims.
6. Try `UpdateUserAttributes` with the user's own access token to change `custom:tenant_id`. Expect failure.
7. Use the refresh token to get a new access token. Record whether the claim persists.
8. Delete the pool, Lambda and stand-in pool; record cost from Cost Explorer after 24 hours.

## Success criteria
- Native and OIDC access tokens both contain `tenant_id` with the correct value (2 of 2 users per IdP).
- A user cannot change the attribute that drives `tenant_id`.
- Claim survives token refresh.
- Lambda error path produces no token (fail closed).

## Fallback if the spike fails
Derive tenant from `client_id`: one UI app client per tenant, each limited to one IdP (`SupportedIdentityProviders`), and a server-side client-to-tenant map as v1 does. Costs: three ALB listener rules or hosts, three app clients; authorizers use `AllowedClients` instead of `CustomClaims`.

## Expected cost
Under 1 USD. Lambda and Cognito free tiers apply; tokens are not billed per request for user sign-in.

## Evidence to record
Cognito pre-token Lambda trace; decoded token samples (with `sub` redacted) stored in the result section below.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
