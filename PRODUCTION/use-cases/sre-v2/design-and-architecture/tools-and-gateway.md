# Tools and Gateway
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [identity-and-access.md](identity-and-access.md); [multi-tenancy.md](multi-tenancy.md); [contracts.md](contracts.md); D3, D5, D17

## 1. Tool inventory
Seven tools, one tools Lambda. All are read-only (risk tier R1 or R2).
| Tool | Reads | Risk tier | Scope | Caps |
|---|---|---|---|---|
| `metrics` | CloudWatch metrics (GetMetricData) for the tenant's dimension | R1 read internal | `tool:read-metrics` | 10 metrics per call, window 6 h, 360 points |
| `logs` | CloudWatch Logs Insights over fixed query templates | R2 read untrusted content | `tool:read-logs` | window 1 h per call, 50 rows, 2 KB per row, field allow-list |
| `traces` | X-Ray or Transaction Search summaries by service and tenant attribute | R2 | `tool:read-traces` | 20 traces, 30 spans each |
| `changes` | Change ledger (DynamoDB) | R1 | `tool:read-changes` | 7 days, 50 items |
| `events` | CloudWatch alarm history and service events | R1 | `tool:read-changes` | 7 days, 50 items |
| `runbooks` | Runbook corpus in S3 (keyword plus metadata, see [data-and-retrieval.md](data-and-retrieval.md)) | R2 | `tool:read-runbooks` | 5 chunks, 1 KB each |
| `alarm_context` | The alarm that triggered the run and its recent state | R1 | `tool:read-changes` | one alarm |
Risk tiers: R1 read internal (trusted structure), R2 read content that may carry injected text, R3 write reversible, R4 write irreversible. Tiers R3 and R4 are empty by decision D5. A new tool needs a design change and a tier.

## 2. Request path
```mermaid
flowchart LR
  A[Agent] --> G[Gateway]
  G --> V[JWT validation]
  V --> S[Scope check]
  S --> I[Request interceptor]
  I --> C[Cedar policy]
  C --> T[Tools Lambda]
  T --> R[Response interceptor]
  R --> A
```
| Stage | Check | Failure |
|---|---|---|
| JWT validation | Issuer, audience or allowed client, expiry, signature (CustomJWT authorizer) | 401 |
| Scope | The token has the tool's scope (lock one) | 403 |
| Request interceptor | Reads verified claims; overwrites `tenant_id` argument; rejects unknown arguments; adds `investigation_id`, `agent` (if S9), request id; checks the revocation flag and per-tenant rate bucket | 403 or 429 |
| Cedar policy | Permit if tool is in the manifest and tenant equals principal tenant and role allows; default deny; forbid rules for emergency use (lock two) | Deny, audited |
| Tools Lambda | Re-validates tenant and arguments against schema; assumes tenant-scoped credentials; runs the fixed template; applies caps and field allow-list | Structured error |
| Response interceptor | Size cap; foreign-tenant identifier scan; guardrail on content for R2 tools; tags `untrusted_content` | Result dropped or masked, metric emitted |
The Gateway supports at most one request and one response interceptor (VERIFIED), so each does several checks in one Lambda; they share a library with the tools Lambda so checks are consistent. Whether AgentCore Policy is available and how it names claims is spike S3; the fallback is interceptor-only enforcement plus contract tests and red-team gates, recorded as a lost defense in depth.

## 3. Pinned tool manifest
- `tools/manifest.json` lists each tool: name, description, input and output schema, risk tier, scope, caps, version. It is the single source for the Gateway target definition, the Cedar permit set, the agent tool bindings and the contract tests.
- The build computes a SHA-256 over the canonical manifest and records it in the release manifest. `deploy.sh` fails if the deployed Gateway target differs from the pinned hash. A detection alarms when a tool description changes after deployment.
- Tool descriptions are written by us and treated as security-relevant text (they enter model context).

## 4. Cedar policy design
- Principal attributes: tenant, role, client, agent (if S9). Resource: tool name. Context: arguments and tier.
- Generated rules (from the manifest): one permit per tool allowing principals whose scope list includes the tool scope and whose tenant equals the argument tenant.
- Forbid rules: any tool not in the manifest; any argument containing a URL pattern for R2 tools; any call from a suspended tenant (backed by registry).
- Emergency policy: a pre-written forbid that can be enabled by the platform operator in one script; each emergency rule carries an expiry check so it cannot linger (seven-day check).
- Policy decisions are logged with the decision, matched rule and request id.

## 5. Tools Lambda design
| Aspect | Design |
|---|---|
| Runtime | Python, ARM64, reserved concurrency, memory 512 MB, timeout 25 s |
| Query templates | Fixed Logs Insights strings with parameters bound after validation: service from enum, level from enum, window from bounds, text filter from a restricted character set and length. `tenant_id` is injected, never a parameter the caller can set |
| Dimension use | Metrics queries always include the tenant dimension (except shared service metrics, D15) |
| Credentials | AssumeRole with session tags (tenant, investigation, agent), duration 15 minutes, cached per tenant for the invocation |
| Output | Typed result with `query_id`, `row_count`, `truncated`, field-masked rows. Full result stored in S3 evidence prefix by reference |
| Errors | Closed set: `invalid_argument`, `not_found`, `rate_limited`, `timeout`, `unavailable`, `forbidden`. No raw exception text returned |
| Audit | One structured audit line per call: request id, tenant, agent, tool, argument hash, rows, bytes, duration, decision |
| Idempotency | Reads only; cache key is a hash of tool plus normalized arguments per investigation |
| Cost control | Logs Insights bytes scanned estimated before run; cap per call and per investigation; deny if cap exceeded |

## 6. Prompt-injection defense for tool content (four layers, module 8 and 12)
1. **Nothing to steal**: agents hold no secrets; credentials are per-call and scoped.
2. **Nowhere to send**: no generic HTTP, no notification, no code execution; the UI does not auto-load links or images from model output.
3. **Screen content**: guardrail on R2 tool output at the response interceptor and again on summarized evidence; retrieved runbook chunks screened at ingestion and retrieval.
4. **Detect and contain**: guardrail interventions and policy denials raise alarms; a burst auto-suspends the investigation and increments the tenant's containment counter.

## 7. Tool contracts and compatibility
Schemas in [../contracts/](../contracts/README.md) (`tool-contract.schema.json`). Rules: backward-compatible additions are minor; removed or retyped fields are major; the compatibility matrix in `tools/compat.yaml` lists which tools Lambda versions satisfy which agent versions; `verify.sh` fails on a mismatch.

## 8. Gateway operations
| Item | Design |
|---|---|
| Targets | One Lambda target (the tools Lambda) with the pinned manifest |
| Inbound auth | CustomJWT against the single Cognito issuer; allowed clients listed; scopes required |
| Observability | Gateway logs and traces enabled; CloudTrail data events for the gateway resource |
| Quotas and cost | Per-call price 0.000005 and Cedar 0.000025 per authorization (VERIFIED); negligible next to tokens |
| Breaking changes | New tool version publishes as a new target name; agents switch by alias; old target removed after one release |

## Pillars
| Pillar | Stance |
|---|---|
| Security | Two locks plus interceptor, Cedar, tool code, IAM; pinned manifest; screened content |
| Reliability | Closed error set, retries bounded, circuit breaker on the tools dependency |
| Operational Excellence | One manifest drives everything; audit per call |
| Performance Efficiency | Caps, caching, parallel specialist calls, ARM64 |
| Cost Optimization | Bytes-scanned caps; per-call prices negligible |
| Sustainability | Serverless, scale to zero, small results |

## Decisions and open items
D3, D5, D17. Open: S2 (interceptor claim path), S3 (Policy availability), S9 (per-agent identity), response-interceptor guardrail integration cost, code signing (detective only).

## As built (Day 5, stack `sre2-dev-tools`)
| Item | As built |
|---|---|
| Manifest | `tools/manifest.json`, seven tools, SHA-256 `ba9ce04a6999af98...` (output `ToolManifestSha256`). `infra/gen_tools.py` generates the Gateway tool schema, the Cedar policies and the interceptor scope map from it |
| Gateway | MCP protocol, CUSTOM_JWT against the single Cognito issuer, allowed clients: UI client, three tenant machine clients, eval client. One Lambda handles both REQUEST and RESPONSE interception points with `PassRequestHeaders` |
| Tool schema at the Gateway | Simplified (CloudFormation supports type, properties, required and description only). `tenant_id` appears in every tool schema so Cedar validation can reference it; it is always overwritten by the interceptor. Full argument contracts are enforced by the tools Lambda (`tools/gateway_tools/validate.py`) |
| Order of checks (verified live) | JWT validation (invalid token 401), then the REQUEST interceptor (tenant overwrite, URL refusal, revocation flag, per-tenant rate bucket), then Cedar on the rewritten arguments (missing scope denied with "Tool Execution Denied"), then the tools Lambda, then the RESPONSE interceptor (size cap, foreign tenant redaction, guardrail on logs, traces and runbooks output, `tools/list` filtered by scope) |
| Cedar | Policy engine in ENFORCE mode, validation FAIL_ON_ANY_FINDINGS. One permit per tool: principal is an OAuth user with a `tenant_id` tag, scope tag contains the tool scope, `context.input.tenant_id` equals the token's tenant. One forbid for URL-like text in the logs filter. The validator rejected an unscoped forbid as "overly restrictive" (it also covered IAM principals); forbids are scoped to OAuth principals |
| Tenant isolation | Changes are read with STS credentials tagged `tenant` and a DynamoDB LeadingKeys condition (own tenant and `_shared` keys only). Logs, metrics, spans and alarms use fixed templates with the tenant injected; alarms of other tenants return `not_found` |
| Traces source | Transaction Search span records in the account-shared `aws/spans` group, filtered to `service.namespace = sre2` and the tenant. The tools role can technically query other projects' spans in that group; the fixed templates never do (risk R-29) |
| Runbooks | Seven runbooks (`workload/runbooks/`), 27 sections indexed by `scripts/ingest_runbooks.py` after guardrail screening; one runbook is tenant-b only and is not returned to other tenants |
| Measured | 25 of 25 live checks (`scripts/verify_tools_live.py`). Interceptor p50 2.1 ms, p95 275 ms (the RESPONSE guardrail on untrusted tools); tools Lambda p50 468 ms, p95 2.1 s (Logs Insights); end-to-end calls from the operator machine 1.2 to 5.6 s |

## Hardening (Day 6)
| Check | Method | Result |
|---|---|---|
| IAM-layer isolation | `scripts/verify_iam_isolation.py`: IAM policy simulator on the deployed roles with session-tag and leading-key context | 18 of 18: own tenant and `_shared` keys allowed; other tenant, mixed batch, `tenant-ab` prefix trick, Scan and writes denied; tools role has no direct table access, no workload changes, no fault injector, no ground truth, runbooks only from the data bucket; interceptor limited to `REVOKE#` and `RATE#` keys; permission boundary blocks IAM changes |
| Finding fixed | Same check | Every Lambda role used the managed basic-execution policy, which allows writing to any log group; a compromised tools Lambda could have forged workload log lines (T-45). All six Lambda roles now write only to their own log group |
| Fuzzing | `tools/gateway_tools/test_fuzz.py`: 4,000 seeded random calls with hostile strings, wrong types and extra fields | Only closed-set errors or valid results; every executed query carries exactly the verified tenant and only allowed filter text. Finding fixed: a well-formed but unknown tenant reached a query; the tools Lambda now accepts registry tenants only (`KNOWN_TENANTS`) |
| Seeded secrets and injection | `scripts/verify_tool_security_live.py` through the real Gateway, canary lines in a temporary log stream (deleted) | 12 of 12: AWS key pair never returned (guardrail blocks the result); email and bearer token masked; injected instructions blocked; another tenant's line invisible and its name redacted; caps hold; 8 of 8 allowed calls have a tool audit line; no secret in any audit line; direct Lambda fuzz yields closed-set errors only |
| Detections | Seven platform alarms on `SRE2/Platform SecurityEvents` by signal, plus error alarms for the tools and interceptor Lambdas, to the alarm topic | Tenant override detection fired 80 s after one attempt |
| Trade-off found | Same test | The response guardrail screens a whole tool result, so one injected or secret-bearing line blocks every row in that window (evidence denial, risk R-31). Agents fall back to metrics, traces and changes; per-row screening is the planned fix |
