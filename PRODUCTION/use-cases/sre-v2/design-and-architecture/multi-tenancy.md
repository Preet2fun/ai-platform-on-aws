# Multi-tenancy
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [overview-and-principles.md](overview-and-principles.md); D3, D15, D24 in [../docs/DECISIONS.md](../docs/DECISIONS.md)

## 1. Tenant model
| Item | Design |
|---|---|
| Tenant | A customer organization with its own identity source, its own workload slice and its own investigations |
| Tenant id | Short slug (`tenant-a`, `tenant-b`, `tenant-c`). Stored in the tenant registry table. Immutable |
| Source of truth | Platform-owned registry: IdP identifier to tenant id, status, quotas. Edited only by the platform operator role |
| Where the id comes from at runtime | The `tenant_id` claim added by the pre-token Lambda from the registry, never from the request body, headers set by callers, or model output |
| Tenancy model | Pooled (D3): shared compute, shared tables with tenant-prefixed keys, shared log groups with a tenant field |
| Roles inside a tenant | `tenant-admin`, `operator`, `viewer`, taken from IdP groups and mapped to a `role` claim. Details in [identity-and-access.md](identity-and-access.md) |
| Platform roles | `platform-operator` (the owner; ops host only) and machine identities. They are not tenant users |

## 2. Isolation layers (what stops tenant A from seeing tenant B)
Pooled tenancy means isolation is built from several layers. A request is stopped by any one of them.
| Layer | Mechanism | Strength |
|---|---|---|
| L1 Identity | Tenant claim set by the pre-token Lambda from the verified IdP. User cannot edit it | Prevents spoofing |
| L2 Edge and Gateway | JWT validation, allowed client and scope per tool | Stops unauthenticated or over-scoped calls |
| L3 Interceptor | Overwrites any tenant argument with the verified claim | Stops argument tampering by model or caller |
| L4 Cedar policy | Permit only when tool tenant equals principal tenant | Independent deny, audited |
| L5 Tool code | Fixed parameterized query templates, tenant filter injected, field allow-list, row and window caps | Only reader of telemetry |
| L6 IAM (D24) | Tenant-scoped credentials via STS session tag; DynamoDB leading-key condition | Holds even when application code is wrong. Validated by spike S10 |
| L7 Output | Guardrail and response check for foreign tenant identifiers | Catches leaks that passed the earlier layers |
| L8 Tests | Cross-tenant red-team set is a release gate | Detects regression |

Layer L6 applies where the store supports it (DynamoDB). CloudWatch Logs and metrics cannot filter by field in IAM, so isolation there is L1 to L5 and L7 plus L8. Hardening option H1 (per-tenant log groups with log-group-scoped IAM) is documented and deferred; it is chosen only if S10 shows the session-tag pattern is cheap to extend.

## 3. Isolation per store
| Store | Key design | Isolation |
|---|---|---|
| Tenants table | PK tenant id | Platform role only. Tenant roles have no access |
| Investigations | PK `TENANT#<id>`, SK `INV#<id>` | L6 leading-key. Per-agent role scoping within the tenant |
| Change ledger | PK `TENANT#<id>`, SK time and event | L6. Written by the ledger Lambda with its own role; read only via the tools Lambda with tenant credentials |
| Guard table (budget, dedupe, rate, concurrency) | PK `TENANT#<id>#...` | L6 for tenant reads; the trigger role has platform scope by design |
| Chat and checkpoints | PK `TENANT#<id>#INV#<id>` | L6 plus per-investigation key |
| AgentCore Memory | Actor id `{tenant}:{agent}:{user}`; namespace per tenant | Code and namespace enforced. Memory has no IAM key condition (UNVERIFIED), so the memory wrapper validates tenant on every read and write, and write content is checked by a guardrail first |
| S3 | Prefix `tenant/<id>/` for tenant data; shared prefixes for platform | Prefix-scoped tenant credentials where used. Exports are signed and short-lived |
| CloudWatch Logs and metrics | Shared log groups; `tenant_id` field and dimension | L1 to L5, L7, L8 |
| X-Ray and Application Signals | Tenant as span attribute | Same as logs |
| Judge scores | Dimension `tenant_id` | Platform role; tenant views are filtered by BFF |

Shared service-health metrics with no tenant dimension are visible to every tenant's agent (D15, risk R-14). They contain no tenant identifiers.

## 4. Noisy neighbor and fairness
| Resource | Control |
|---|---|
| Model tokens | Per-investigation cap, per-tenant daily cap, global daily cap. Check before each model call |
| Concurrency | Per-tenant concurrent investigation limit (default 2), global limit (default 4), per-agent session limit |
| Alarm storms | Dedupe window per alarm and tenant, per-tenant hourly rate limit, queue with dead-letter queue |
| Tool calls | Per-investigation and per-tenant call budget; result size and time window caps |
| Gateway and Lambda | Reserved concurrency on the tools Lambda; per-tenant throttle in the interceptor (token bucket in the guard table) |
| Model throttling | Shared quota; backoff with jitter; circuit breaker; a tenant cannot starve others because of concurrency limits |
| Evaluation traffic | Runs under a dedicated `eval` pseudo-tenant that has its own caps and cannot read tenant data |

## 5. Tenant lifecycle
| Step | What happens | Owner |
|---|---|---|
| Onboard | Registry row; IdP mapping; app client or IdP configuration; budget and quota rows; group-to-role map; smoke test using `verify.sh --tenant` | Platform operator |
| Change IdP | Registry edit with change log; old mapping removed after new one proven | Platform operator |
| Suspend | Registry status `suspended`: pre-token Lambda refuses tokens, trigger skips alarms, in-flight investigations terminate (containment ladder rung 3) | Platform operator |
| Offboard and right to delete | Tested path deletes the tenant's investigations, chat, checkpoints, ledger rows, S3 prefix and memory records; produces a deletion receipt; telemetry in shared logs ages out by retention, and the receipt states the date | Platform operator |
| Restore | Not supported for deleted data. Point-in-time recovery on DynamoDB tables covers accidental loss, for 35 days maximum |  Platform operator |

## 6. Data classification and retention
| Class | Examples | Retention |
|---|---|---|
| Operational | Platform logs, spans | 30 days |
| Tenant evidence | Investigation records, evidence references, proposals | 90 days, then TTL |
| Session | Checkpoints, chat | 7 days TTL |
| Long-term memory | Reflections, semantic facts | Per-tenant expiry (default 90 days) |
| Audit | Tool audit log, guardrail events, CloudTrail, model invocation log | 1 year, S3 Object Lock in governance mode on the audit bucket (cost small; to be confirmed in the cost review) |
Every stored record carries `tenant_id`, `classification`, `retention_class` and `schema_version`.

## 7. Tenant-facing guarantees (testable)
1. A token for one tenant never returns another tenant's investigation, log line, metric or memory record.
2. Changing any request field to another tenant id has no effect.
3. Suspending a tenant stops its alarms, tokens and investigations within one minute.
4. Offboarding leaves no tenant-keyed record in tenant stores.
5. One tenant at its cap does not delay another tenant's investigation by more than the queue wait.
Each maps to a test in [evaluation-and-quality.md](evaluation-and-quality.md) and the security test catalog.

## Pillars
| Pillar | Stance |
|---|---|
| Security | Eight layers; IAM layer where possible; tests as a gate |
| Reliability | Per-tenant limits prevent one tenant exhausting shared capacity |
| Operational Excellence | Registry-driven onboarding and a scripted tenant smoke test |
| Performance Efficiency | Pooled compute; key design gives single-partition reads |
| Cost Optimization | Pooled tenancy; per-tenant caps and cost attribution by dimension |
| Sustainability | Shared compute, TTL on all session data |

## Decisions and open items
D3, D15, D24. Open: S10 (IAM layer), AgentCore Memory IAM key conditions (UNVERIFIED, check in spike S8 notes), Object Lock cost.
