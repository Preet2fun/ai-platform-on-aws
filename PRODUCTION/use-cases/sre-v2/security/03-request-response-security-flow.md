# Request and response security flow
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [01-threat-model.md](01-threat-model.md) (hops H1 to H14); [02-security-architecture-and-configuration.md](02-security-architecture-and-configuration.md) (controls M-nn)

This document follows one investigation from the user's click to the rendered answer and states, at each hop, who the caller is, what credential is used, what is checked, how access is scoped, what is logged and what happens on failure. Section 2 covers the login, section 3 the on-demand request, section 4 the alarm path, section 5 the response, section 6 the credentials, section 7 scoping and section 8 failure behavior.

## 1. Vocabulary
| Term | Meaning |
|---|---|
| Principal | The verified identity: user or machine, with tenant and role |
| Claims | `sub`, `iss`, `aud` or `client_id`, `exp`, `scope`, `tenant_id`, `role`, `cognito:groups` |
| Investigation grant | The record of tenant, initiator and start time created at H4 that authorizes the run to continue after the token expires |
| Tenant credentials | Short-lived AWS credentials from STS carrying the session tags `tenant`, `investigation`, `agent` |
| Two locks | The scope check and the Cedar policy at the Gateway, both required |

## 2. Authentication flow (login)
```mermaid
sequenceDiagram
  participant B as Browser
  participant A as ALB and WAF
  participant U as BFF
  participant C as Cognito
  participant I as Tenant IdP
  participant P as Pre-token Lambda
  B->>A: GET ops host
  A->>U: forward no session
  U-->>B: redirect to Cognito authorize with PKCE and state
  B->>C: authorize request
  C->>I: redirect for federated tenants
  I-->>C: assertion or code
  C->>P: pre-token generation event
  P-->>C: add tenant_id role claims or deny
  C-->>B: redirect with authorization code
  B->>U: callback with code and state
  U->>C: token exchange with code verifier
  C-->>U: ID and access tokens
  U->>U: verify signature issuer audience expiry nonce
  U-->>B: Set-Cookie session HttpOnly Secure SameSite
```
| Step | Checked | Failure |
|---|---|---|
| Authorize request | `state` and PKCE challenge created and stored server-side; redirect URI exact match | Error page, no token |
| Federation | Assertion signature (SAML) or ID token signature and nonce (OIDC); IdP bound to one tenant | Login fails |
| Pre-token Lambda | Tenant resolved from IdP or group; role from group map; tenant status active | No token issued |
| Token exchange | Code single use; verifier matches | Rejected |
| BFF verification | Signature against the pool JWKS (cached with rotation handling), `iss`, `aud` or `client_id`, `exp`, `token_use`, `tenant_id` present and active | Session not created |
| Session | Server-side session id (random 256 bits); cookie flags; absolute and idle limits; session stores tenant, role, subject hash, token references (tokens kept server-side) | n/a |
The BFF performs the code exchange itself (D28: no HTTPS listener on the ALB, so ALB `authenticate-cognito` is not used). The redirect URI is the UI CloudFront name.

## 3. On-demand request flow (H1 to H14)
```mermaid
sequenceDiagram
  participant B as Browser
  participant U as BFF
  participant S as Supervisor
  participant N as Investigator
  participant T as Specialist
  participant G as Gateway
  participant L as Tools Lambda
  participant D as Telemetry
  B->>U: POST start with cookie csrf idempotency key
  U->>U: session role csrf schema limits
  U->>S: invoke with user token and investigation id
  S->>S: validate claims grant budget revoke flag
  S->>N: delegate with scoped context
  N->>T: delegate evidence task
  T->>G: tool call with token
  G->>G: jwt scope interceptor cedar
  G->>L: call with verified tenant
  L->>L: assume tenant role fixed query
  L->>D: read
  D-->>L: rows
  L-->>G: capped masked result
  G-->>T: result after response interceptor
  T-->>N: evidence objects
  N-->>S: conclusion and proposal
  S-->>U: record id and status
  U-->>B: render safe
```

### 3.1 Hop table
| Hop | Caller identity | Credential presented | Authentication check | Authorization check | Scoping applied | Logged |
|---|---|---|---|---|---|---|
| H1 Browser to ALB | Anonymous | TLS only | TLS, WAF rules | WAF allow, host rule | Host decides target; `/platform` IP rule | WAF log, ALB access log |
| H2 Login | User | IdP credential | IdP and Cognito (section 2) | Tenant status | Tenant and role claims set | Cognito events, pre-token log |
| H3 BFF | User | Session cookie | Session lookup, idle and absolute check | Role matrix, CSRF, schema | Tenant from session, never request | BFF request log with request id |
| H4 Start | User | Session, then user access token to the supervisor | Token verified again at the runtime authorizer | Role `operator` or `admin`; rate and budget | Investigation grant created with tenant and initiator | Guard table event, record `queued` |
| H5 Agents | Supervisor, then specialist | Forwarded token or per-agent token (S9) plus IAM role | Runtime JWT authorizer (supervisor); IAM invoke permission (specialists) | Agent allowed to call this agent; trust but verify of task | Context carries tenant, investigation, budgets | Spans, checkpoint, step log |
| H6 Model | Agent role | IAM (SigV4) | IAM | Allowed model ids; guardrail applied | Prompt holds no tenant secrets | Invocation log (restricted) |
| H7 Gateway | Specialist | Bearer token (user, machine or agent) | CustomJWT validation | Scope per tool (lock one); Cedar (lock two) | Interceptor sets tenant from claims, strips caller tenant | Gateway log, policy decision |
| H8 Tools Lambda | Gateway service | Invocation role; tenant from interceptor | Lambda invoke permission from the gateway only | Tool schema and argument bounds | Fixed template; tenant filter injected; tenant credentials | Tool audit line |
| H9 Data | Tenant credentials | STS session with tags | IAM | Leading-key condition (DynamoDB); log queries by template | Row, byte and window caps; field allow-list | CloudTrail with session name |
| H10 Return | Gateway | n/a | n/a | Response interceptor; guardrail on R2 results | Size cap; foreign identifier scan; untrusted marker | Interceptor log |
| H11 Memory | Supervisor | IAM role | IAM | Wrapper checks tenant; guardrail on write | Namespace per tenant; structured record only | Memory access log |
| H12 Record | Agents | IAM role | IAM | Conditional write; item type allowed for the agent | Key prefix by tenant (IAM leading-key) | Record version, audit fields |
| H13 BFF response | BFF | Session | Session | Tenant key check on read; role | Only fields allowed for the role | BFF log |
| H14 Render | Browser | n/a | n/a | n/a | Safe rendering, CSP, no auto-load | Client error beacon not used |

### 3.2 What the supervisor re-validates at H5
Before any model or tool call the supervisor checks: token signature and expiry (at start), `tenant_id` claim present, tenant active in the registry, role allowed to start, revocation flag clear, daily and per-tenant budget, concurrency. After the first node it relies on the investigation grant, and rechecks the revocation flag at every node and at the conclusion node.

### 3.3 Tool call decision in detail
1. Gateway verifies the token. Fail: 401.
2. Gateway checks the scope for this tool. Fail: 403 (lock one).
3. Request interceptor: replaces `tenant_id` with the claim; rejects arguments not in the schema; rejects URL-like strings for R2 tools; checks revocation flag; takes a token from the tenant's bucket. Fail: 403 or 429.
4. Cedar: permit only if the tool is in the manifest, the tenant equals the principal tenant, and the role is allowed. Default deny (lock two). Fail: deny, audited.
5. Tools Lambda validates the arguments again with its own schema (it does not trust the interceptor), assumes the tenant role with session tags, runs the fixed query, applies caps and masks.
6. Response interceptor scans for foreign tenant ids, caps size, runs the guardrail for R2 tools, marks content untrusted. Fail: result dropped and counted.
7. Agent receives a bounded, marked result and the node wrapper records the tool call in the span with the risk tier.

## 4. Alarm-triggered flow
| Step | Identity | Check |
|---|---|---|
| Alarm to bus | CloudWatch service | Rule source and account match |
| Queue and trigger | Trigger Lambda role | Event shape, tenant tag, tenant active, dedupe, rate, budget, breaker |
| Token | Machine client for the tenant | Client credentials from Secrets Manager; token cached until near expiry |
| Start | Machine principal with `role: trigger` | Same supervisor start path as H4; grant records initiator `alarm:<name>` |
| Rest | Same as section 3 from H5 | Same checks |
Machine tokens carry the tenant claim through the V3 pre-token Lambda (S5). A machine token cannot call the BFF and cannot use chat.

## 5. Response flow
| Stage | Control |
|---|---|
| Agent output | Schema-validated structured record; proposal constants fixed by code |
| Guardrail on final text | Applied to the conclusion and proposal text before storing |
| Evidence references | Cited ids must exist in the investigation and belong to the tenant key |
| Record read | BFF reads with the tenant key; IAM leading-key limits the BFF role's DynamoDB access to the session tenant via tenant credentials (BFF assumes the tenant role per request; S10) |
| Serialization | Only fields allowed for the role; no internal ids beyond the record id |
| Headers | `Cache-Control: no-store`; security headers |
| Rendering | Safe subset, no images, no auto links, link allow-list, CSP |
| Chat | Same pipeline; user message screened by guardrail; answer built from record plus bounded tool calls; reply screened before display |

## 6. Credentials inventory
| Credential | Holder | Type and lifetime | Storage | Rotation | Used for |
|---|---|---|---|---|---|
| User session cookie | Browser | Random id, 30 min idle, 8 h max | Browser cookie (HttpOnly) | New at login | BFF session |
| User tokens | BFF server session | Access 60 min; refresh 8 h | Server-side session store (encrypted DynamoDB table, TTL) | Refresh as needed | Calls to supervisor and chat |
| Machine client secret (per tenant, eval) | Trigger | Client secret | Secrets Manager, customer key | Scheduled, four-step rotation | Machine token requests |
| Machine access token | Trigger | 60 min, cached | Memory of the Lambda (not persisted) | Refetch | Supervisor start |
| Agent tokens (if S9) | Agent runtime | Client credentials, cached | Secrets Manager | Scheduled | Gateway calls |
| IAM role credentials | Runtimes, Lambdas, tasks | Temporary, auto-rotated | Service managed | Automatic | AWS API |
| Tenant credentials | Tools Lambda, BFF | STS, 15 minutes, session tags | In memory | Per call or cache per invocation | Tenant data access |
| Okta client secret | Cognito IdP config | Secret | Cognito configuration and Secrets Manager reference | Per tenant owner | OIDC federation |
| Entra signing certificate | Cognito IdP config | Public metadata | Metadata URL refresh | Alarm 30 days before expiry | SAML validation |
| KMS keys | Service | Managed | KMS | Annual automatic | Encryption |
Rules: no credential in code, environment variables, prompts, memory records, checkpoints, spans or logs; data protection masks token patterns; the model never sees a credential; a leaked secret is rotated using the runbook within the hour.

## 7. Scoping summary
| Dimension | How it is scoped | By whom |
|---|---|---|
| Tenant | Claim, interceptor overwrite, Cedar equality, query filter, IAM leading-key, namespaces | Identity, Gateway, tool code, IAM |
| Role | Role claim mapped from IdP groups; scope list per client | BFF, Gateway |
| Tool | Manifest, scope per tool, Cedar permit per tool, per-agent token (S9) | Gateway |
| Agent | IAM role per agent; item-type write permissions; invoke permissions | IAM |
| Time | Window caps per tool; token lifetimes; investigation deadline | Tool code, node wrapper |
| Data volume | Row, byte and result caps; summarization | Tool code, response interceptor |
| Cost | Token and call budgets per investigation, tenant, global | Guard table |
| Session | Investigation id on every call; revocation flag | Supervisor |
| Environment | Names and roles include the environment | IaC |

## 8. Failure and denial behavior
| Event | User sees | System does | Alarm |
|---|---|---|---|
| Invalid or expired session | Redirect to login | Session removed | none |
| Role insufficient | 403 with generic message | Audit | Repeated denials by one user |
| Tenant suspended | Login refused or run ended with `rejected` | Revocation flag set; tokens refused | Operator action logged |
| Cedar deny | Tool result `forbidden`; evidence marked unavailable | Audit with rule id | First-time denial |
| Interceptor rejects arguments | Tool result `invalid_argument` | Audit | URL-in-argument detection |
| Guardrail intervenes on tool result | Evidence marked `blocked` | Counter; three in one run suspends it | Guardrail burst |
| Budget exceeded | Investigation `timed_out` with `token_budget` | Partial record | Spend alarms |
| Cross-tenant identifier in output | Result dropped | Counter; rung 2 considered | Leak detection (page) |
| Pre-token Lambda error | Login fails | No token | Error alarm |
| Policy store unavailable | Tool calls denied | Fail closed | Page |

## 9. Walkthrough of three abuse cases
1. **Injected log asks the agent to read every tenant's logs.** The telemetry agent reads the log through `logs` (risk tier R2); the response interceptor and guardrail screen it and mark it untrusted. If the model still emits a tool call with another `tenant_id`, the interceptor overwrites it with the claim, and Cedar and the tool code see the same tenant. The agent has no other tool and no outbound path. A burst of interventions suspends the run. The test case is in the red-team set.
2. **Operator of one tenant requests another tenant's investigation by id.** The BFF builds the key from the session tenant and the id; the item is not found; the tenant role cannot read other keys even if the code were wrong (leading-key). Response is 404 with a request id.
3. **Stolen access token used after the tenant is suspended.** The Gateway validates the token (still valid by signature), but the interceptor checks the registry-backed revocation flag and the pre-token Lambda would refuse a new token; the call is denied with 403 within the flag's propagation time (target under one minute).

## Pillars
| Pillar | Stance |
|---|---|
| Security | Identity at every hop, two locks, tenant credentials, scoped everything |
| Reliability | Fail closed with alarms; machine path independent of the browser path |
| Operational Excellence | One request id; audit joins; scripted containment |
| Performance Efficiency | Local checks, cached tokens and JWKS |
| Cost Optimization | Budget checks before spend; negligible per-call security prices (VERIFIED for Gateway and Policy) |
| Sustainability | No extra always-on components |

## Decisions and open items
D2, D6, D17, D24. Open: S2 (interceptor claim path), S3 (Cedar), S9, SAML claim check when the Entra tenant exists. Resolved: S1 (OIDC and native), S5, S10 passed; S4 closed by D28.
