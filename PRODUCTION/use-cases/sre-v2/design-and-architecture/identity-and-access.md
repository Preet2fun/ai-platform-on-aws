# Identity and access
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [multi-tenancy.md](multi-tenancy.md); D2, D17, D23, D24 in [../docs/DECISIONS.md](../docs/DECISIONS.md)

## 1. Identity inventory
| Principal | Kind | Authenticated by | Authorized to |
|---|---|---|---|
| Tenant user (admin, operator, viewer) | Human | Cognito (native password, or federated Okta OIDC, or Entra SAML) | Own tenant's investigations through the BFF |
| Platform operator | Human | Cognito native group `platform` with MFA, ops host IP allow-list | Tenant registry, kill switches, evaluation, cost views. No tenant evidence by default |
| Trigger | Machine | Cognito client credentials, one client per tenant | Start an investigation for one tenant |
| Agent runtimes (5) | Workload | IAM execution roles | Invoke models, call Gateway with the forwarded or own token, write own scoped records |
| Gateway | Service | Service role | Invoke the interceptor and tools Lambda |
| Tools Lambda | Workload | IAM role plus tenant-scoped credentials from STS | Read telemetry and ledger |
| Eval runner and judge | Machine | `eval` pseudo-tenant client | Run investigations and score them |
| Fault injector | Workload | IAM role with a permission boundary | Change only workload resources tagged for faults |

## 2. Cognito design
- One user pool, Essentials plan (required for pre-token V2/V3 triggers; VERIFIED in D2).
- Identity providers: native directory, Okta OIDC, Entra SAML. Each federated IdP has an attribute mapping and a **group claim mapping**. Attributes that drive tenant or role are **not writable** by the user; the IdP-supplied group is mapped by the Lambda, not copied blindly.
- App clients: `app-ui` (authorization code with PKCE, no secret in the browser; used by the BFF (OIDC in the BFF, D28)), `machine-<tenant>` (client credentials, secret in Secrets Manager), `machine-eval`.
- Resource server `sre-api` with scopes: `investigate:start`, `investigate:read`, `investigate:chat`, `admin:tenant`, `tool:read-metrics`, `tool:read-logs`, `tool:read-traces`, `tool:read-changes`, `tool:read-runbooks`. Scope per tool is the first lock at the Gateway (two-locks rule).
- Cognito domain: the Cognito prefix domain (D28, no registered domain). A custom domain can be added later without redesign.
- Token lifetimes: access 60 minutes, ID 60 minutes, refresh 8 hours for human sessions; machine tokens 60 minutes and cached.
- Advanced security features are not enabled by default (extra price; UNVERIFIED for this plan); revisit if brute-force alarms fire.

### 2.1 Pre-token Lambda
| Aspect | Design |
|---|---|
| Version | V2 for user access tokens and V3 for machine-to-machine (D2) |
| Input | Trigger source, IdP name, user attributes, groups, client id |
| Logic | Look up the tenant by IdP name (federated) or by user pool group (native); look up role by group map; refuse if tenant suspended or unknown; add claims `tenant_id`, `role`, `tenant_status_version` |
| For machine tokens | Tenant from client id to tenant registry mapping; role fixed `trigger` or `eval` |
| Failure | Fail closed: an error yields no token. Alarm on any invocation error |
| Registry access | Read-only DynamoDB role on the tenants table; no other permission |
| Tests | Unit tests per IdP, spoof attempts (user-edited attribute, extra group), suspended tenant |
| Fallback | If S1 shows federated access tokens lack the claim: derive tenant from `client_id`, one UI app client per tenant limited to one IdP |

### 2.2 Federation setup for each tenant
| Tenant | Pattern | What the owner supplies | Platform configures |
|---|---|---|---|
| tenant-a | Cognito native | Nothing | Users and groups `tenant-a-admin`, `tenant-a-operator`, `tenant-a-viewer` |
| tenant-b | Okta OIDC | Okta org URL, client id and secret for a web app (authorization code with PKCE), a `groups` claim in the ID token | OIDC IdP in Cognito, attribute map, group map |
| tenant-c | Entra SAML | Tenant id, enterprise application with SAML, federation metadata URL, group claim emission (group object ids), signing certificate rotation contact | SAML IdP in Cognito, attribute map, group map, SP metadata given to the Entra admin |
Until Okta and Entra details exist, the design uses placeholders and a **test OIDC and SAML source is not mocked into production**; spike S1 uses a throwaway IdP only for claim validation if the real ones are not yet available.

## 3. Roles inside a tenant
| Capability | viewer | operator | tenant-admin |
|---|---|---|---|
| List and read own tenant investigations | yes | yes | yes |
| Start on-demand investigation | no | yes | yes |
| Follow-up chat | no | yes | yes |
| Cancel an investigation | no | own | any in tenant |
| View tenant spend and quota | no | no | yes |
| Manage user-role mapping | no | no | via IdP only |
Authorization happens in the BFF (role claim), the Gateway (scope), and Cedar (tenant and role in policy). Roles never widen tool access beyond tenant scope.

## 4. Delegation chain and audit
Every action must show who started it. The chain is:
`user or alarm` then `trigger or BFF` then `supervisor` then `specialist` then `Gateway` then `tools Lambda` then `AWS API`.
- The supervisor passes `investigation_id`, `tenant_id`, `initiator` (hashed user id or `alarm:<name>`) and `agent_version` in the request context.
- Tool-layer credentials are minted by STS **AssumeRole with session tags** `tenant`, `investigation`, `agent` and a role session name containing the investigation id, so CloudTrail shows the chain.
- CloudTrail keeps log file integrity validation on; AgentCore data events are enabled (D-pending in the security document).
- Agents trust but verify: each specialist checks that the delegated task is within its declared scope, that parameters are within bounds, and that they match the investigation state it holds.

## 5. Agent identity at the Gateway (D29, S9 passed)
As built on 2026-12-11. The telemetry and change agents each have one Cognito machine client per tenant (6 clients), and each client is allowed only its agent's tool scopes. The client secrets are stored in AgentCore Identity OAuth2 credential providers. At run time the agent exchanges its workload access token for the provider of the verified tenant (`GetResourceOauth2Token`, M2M flow), so no secret enters the agent process. The pre-token Lambda adds `agent` and `role=agent` from the registry's `agent_clients` field. The Gateway authorizer accepts only these 6 clients. Cedar checks scope, `agent` and `tenant_id` on every tool. The supervisor and investigator forward the tenant's caller token only to agent runtimes, never to the Gateway. Details and test results are in [D29](../docs/DECISIONS.md).

## 6. Token lifetime versus investigation duration
| Case | Rule |
|---|---|
| Alarm run | Trigger obtains a machine token for the tenant. Investigation timeout (15 minutes) is below token lifetime. No refresh needed |
| On-demand run | The user token is validated at start; the investigation has its own identity record. If the user token expires mid-run, the run continues under the **investigation grant** (tenant and initiator recorded at start) for at most the run timeout, but any new user-visible action (chat follow-up) needs a fresh token |
| Revocation | If the user is disabled or the tenant suspended, the guard table marks the investigation `revoked`; each node checks the flag before a model or tool call and terminates with state `rejected` |
| Re-authorization checkpoints | Before the conclusion node and before any memory write |

## 7. Credential rules
1. No static AWS keys anywhere. Runtimes, Lambdas and tasks use roles.
2. Machine client secrets live in Secrets Manager with a customer key, rotated on a schedule using the four-step pattern (create, set, test, finish). Never in environment variables, prompts, memory, or logs.
3. The tools Lambda holds no stored secret. It uses its role and STS tenant credentials.
4. Okta client secret and Entra certificate references are stored as secrets, rotated per the tenant owner's calendar and alarmed 30 days before expiry (Entra signing certificates expire; Okta secrets rotate on request).
5. BFF session cookie: HttpOnly, Secure, SameSite=Lax, short lifetime; CSRF token on state-changing calls.
6. Logs mask tokens; data protection policy covers bearer tokens and keys.

## 8. IAM structure
- Permission boundary on every agent, tool, trigger and fault-injector role that denies IAM administration, organization and account changes, and CloudTrail changes.
- Role names include the environment so dev and a later prod cannot be confused.
- Trust policies carry `aws:SourceAccount` and `aws:SourceArn` conditions for service principals (as in [system-architecture.md](system-architecture.md) section 10).
- Model invocation permission carries a guardrail condition so the model cannot be called without the pinned guardrail where supported (UNVERIFIED for every model; verify before relying).
- IAM Access Analyzer policy validation and unused-access findings are reviewed before the hardening gate.
- Unavoidable wildcards are listed with reasons in [system-architecture.md](system-architecture.md) section 10.3.

## 9. Failure modes
| Failure | Behavior |
|---|---|
| IdP down | Federated tenant cannot sign in; other tenants unaffected; alarm-triggered runs still work (machine tokens) |
| Pre-token Lambda error | No tokens for anyone; alarm and page; native fallback is not provided on purpose |
| Entra certificate expiry | Alarm 30 days ahead; runbook for metadata refresh |
| Group removed at the IdP | Takes effect at next sign-in; revocation flag used for immediate cut-off |
| Clock skew on SAML | Tolerance documented; NTP is AWS-managed |

## Pillars
| Pillar | Stance |
|---|---|
| Security | Claims from verified IdP, two locks, tenant-scoped credentials, no static keys, rotation |
| Reliability | One pool is one dependency; alarm and runbook; machine path independent of IdP availability |
| Operational Excellence | Registry-driven onboarding; scripted tenant smoke test |
| Performance Efficiency | Tokens cached; claims added once at issue time |
| Cost Optimization | Federated MAU 0.015 above 50 free (VERIFIED); M2M 0.00225 per request cached |
| Sustainability | No always-on identity components; serverless trigger |

## Decisions and open items
D2, D17, D23, D24. Open: S5 billing check, S9, SAML (S1 gap); Okta and Entra details; Cognito advanced security decision.
