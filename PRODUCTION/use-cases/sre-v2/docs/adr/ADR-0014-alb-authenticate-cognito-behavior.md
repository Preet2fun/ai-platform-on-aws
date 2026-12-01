# ADR-0014: Spike S4: ALB `authenticate-cognito`: token refresh behavior and access token forwarding header

Status: Proposed, pending spike (Task 2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 4

Not a decision yet. Task 2 runs this spike, records the result below and changes the status to Accepted, Rejected or Superseded.

## Context
Decides whether UI login needs custom OIDC code in the BFF.

Basis: ALB can authenticate users with Cognito and passes user claims to targets in headers. https://docs.aws.amazon.com/elasticloadbalancing/latest/application/listener-authenticate-users.html (details to be confirmed by this spike).

## Test procedure (exact)
Run in account `<account-id>`, region us-east-1, profile `agentcore`. Ask the user before creating anything (steering rule). Tag every resource `usecase=sre-v2`, `spike=S4`, `owner=<owner>`, `env=spike`. Delete all spike resources at the end and record the cleanup.

1. Deploy a small ALB (HTTPS, ACM certificate on the user's domain; if the domain is not ready, use an HTTPS listener with an imported self-signed certificate for the test only) and a Fargate or Lambda target that echoes request headers. Rule: `authenticate-cognito` then forward.
2. Use the S1 pool and a UI app client with access token validity of 5 minutes and refresh token validity of 1 hour for the test.
3. Log in and capture the headers the target sees: record which of the OIDC identity, access token and claims headers are present.
4. Wait past access token expiry and request again. Record whether ALB silently refreshes (new access token in the header), forces re-login, or forwards an expired token.
5. Present the forwarded access token to a test Runtime or Gateway with the `CustomJWT` authorizer (`AllowedClients` = UI client). Expect acceptance while valid.
6. Test logout and session cookie lifetime (`SessionTimeout`).
7. Delete the ALB after the test (hourly billing).

## Success criteria
- The target receives a Cognito **access token** (not only an ALB-signed claims token) usable by the authorizer.
- A 60 minute session remains authenticated across access-token expiry without custom code, or the behavior is documented.
- The BFF can verify the token signature against the Cognito JWKS.

## Fallback if the spike fails
App-level OIDC in the BFF (authorization code with PKCE, server-side session), ALB does only TLS and routing.

## Expected cost
About 0.10 for a few ALB hours (0.0225 per hour plus public IPv4; VERIFIED).

## Evidence to record
Header sample (tokens redacted), expiry behavior notes.

## Result
Pending. (Template: date run, who, observed values for each criterion, pass or fail, decision, link to evidence.)

## Decision
Pending.

## Consequences
Pending.
