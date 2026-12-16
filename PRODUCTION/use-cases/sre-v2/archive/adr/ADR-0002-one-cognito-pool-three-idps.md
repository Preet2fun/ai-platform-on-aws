# ADR-0002: One Cognito user pool with three identity providers

Status: Accepted (baseline v0.1, decision D2) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
Three tenants must sign in through three patterns: Cognito-native, Okta OIDC, Microsoft Entra SAML. One authorization model must sit behind all three. Tenant must come from verified identity, never from caller input.

## Decision
Use one Cognito user pool (Essentials plan) with the native directory and two federated IdPs. A pre token generation Lambda (event version V2 for users, V3 for machine-to-machine) sets a `tenant_id` claim from a platform-owned mapping of IdP to tenant. Spike S1 verifies the claim reaches the access token for federated users. Entra SAML is a real planned IdP configured in Task 13; Task 5 builds the code path with native and Okta.

## Consequences
One issuer and one JWKS for all authorizers, simple Runtime and Gateway configuration. The pre-token trigger requires the Essentials or Plus plan (cited in DESIGN-PLAN section 3). Federated MAU cost is 0.015 per MAU above 50 free (VERIFIED in [04-cost-model.md](../04-cost-model.md)). A defect in the pre-token Lambda affects all tenants, so it fails closed (no mapping, no token) and has its own tests and alarm.

## Alternatives considered
- One pool per tenant: stronger blast-radius isolation but three of everything (domains, triggers, authorizers) and ALB would need per-tenant rules; rejected for cost and operational load; remains a hardening option.
- Tenant from `client_id` map (v1 approach): kept only as the S1 fallback.

## References
- DESIGN-PLAN section 1 D2, 5.3
- https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html
