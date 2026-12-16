# Security architecture and configuration
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [01-threat-model.md](01-threat-model.md); [../design-and-architecture/identity-and-access.md](../design-and-architecture/identity-and-access.md); [../design-and-architecture/tools-and-gateway.md](../design-and-architecture/tools-and-gateway.md)

This document is the complete security architecture of the agentic system and the configuration to apply. Items marked `UNVERIFIED` must be checked against current AWS documentation before the stack that uses them is built. Values in angle brackets are placeholders. Policy snippets are illustrative shapes, not final syntax.

## 1. Security principles
1. Identity first: every request carries a verified identity; the tenant is a claim from that identity.
2. Least privilege per component, per tenant where the store allows it.
3. Defense in depth: no control is the only control for a threat.
4. Assume the model can be manipulated: protect by what it can reach, not by what it is told.
5. Fail closed, bounded and observable.
6. Everything that changes behavior is versioned, hashed and in the release manifest.

## 2. Layered architecture
```mermaid
flowchart TD
  L1[Layer 1 Edge with DNS WAF ALB TLS]
  L2[Layer 2 Identity with Cognito IdPs claims]
  L3[Layer 3 Application with BFF session authorization]
  L4[Layer 4 Agent with prompt contract guardrail taint budgets]
  L5[Layer 5 Tool with Gateway scopes interceptor Cedar]
  L6[Layer 6 Data with tools Lambda IAM tenant credentials KMS]
  L7[Layer 7 Network with VPC egress DNS firewall endpoints]
  L8[Layer 8 Detection and response with logs alarms ladder]
  L1 --> L2 --> L3 --> L4 --> L5 --> L6
  L7 --- L4
  L7 --- L6
  L8 --- L1
  L8 --- L6
```

## 3. Control catalog
Each control has an id used in the threat model. Status is Planned until built.
| Id | Control | Layer | Threats addressed |
|---|---|---|---|
| M-01 | HTTPS only at CloudFront (redirect HTTP), HSTS from the BFF, origin reachable only from CloudFront | 1 | T-01, T-02 |
| M-02 | WAF: managed rules, size limit, rate rules, logging | 1 | T-03, T-04, T-20, T-64 |
| M-03 | ALB hardening: internal ALB, drop invalid headers, strict desync mitigation, origin-header and path rules, default 404, access logs | 1 | T-05 |
| M-04 | `/platform/*` IP allow-list plus role check | 1, 3 | T-06 |
| M-05 | Cognito configuration: code flow with PKCE, exact redirect URIs, no implicit flow, MFA for platform group, password policy | 2 | T-07, T-14 |
| M-06 | Pre-token Lambda deriving `tenant_id` and `role`, fail closed | 2 | T-09, T-10, T-12 |
| M-07 | Per-IdP trust: issuer pinned, IdP bound to one tenant, SAML signed assertions, certificate expiry alarm | 2 | T-10, T-11 |
| M-08 | Session management: server-side session, cookie flags, idle and absolute timeouts, CSRF token, logout invalidation | 3 | T-08, T-15 |
| M-09 | Authorization: role matrix in BFF and supervisor, tenant keyed object access, schema without tenant field | 3 | T-16, T-17, T-18 |
| M-10 | Revocation flag checked at every node and on resume | 3, 4 | T-08, T-27 |
| M-11 | Idempotency, dedupe, rate limits, concurrency limits, budgets, breakers | 3, 4 | T-20, T-22, T-24, T-28, T-39, T-64 |
| M-12 | Guardrail (pinned version) on input, output, tool results, memory writes | 4 | T-23, T-31, T-49, T-53, T-57 |
| M-13 | Prompt contract and code-owned decisions | 4 | T-23, T-31, T-52 |
| M-14 | Taint tracking and tool risk tiers | 4, 5 | T-49, T-51, T-53 |
| M-15 | Agent runtime JWT authorizer and per-agent invoke permissions | 4 | T-25, T-26 |
| M-16 | Gateway JWT validation and scope per tool | 5 | T-35 |
| M-17 | Request interceptor: tenant overwrite, argument allow-list, rate bucket, revocation | 5 | T-36, T-39 |
| M-18 | Cedar policy: default deny, tenant equality, generated from the manifest, forbid rules | 5 | T-36, T-38 |
| M-19 | Pinned hashed tool manifest; deploy blocked on drift | 5 | T-37 |
| M-20 | Response interceptor: size cap, foreign tenant scan, guardrail for R2 tools | 5 | T-42, T-49, T-60 |
| M-21 | Tools Lambda: fixed templates, parameter binding, caps, field allow-list | 6 | T-40, T-41, T-43 |
| M-22 | Tenant-scoped credentials by STS session tag; DynamoDB leading-key conditions | 6 | T-16, T-36, T-41, T-44, T-54 |
| M-23 | KMS customer keys per data class; key policies; encryption everywhere | 6 | T-62, T-66 |
| M-24 | VPC mode, security-group egress, DNS firewall, endpoint policies (if D25 chooses B) | 7 | T-48, T-30 |
| M-25 | Memory write screen, namespaces, expiry, access log | 4, 6 | T-53, T-54, T-55 |
| M-26 | Safe rendering, CSP, no auto-load of links or images | 3 | T-58, T-59 |
| M-27 | Data protection policy, log governor, content policy | 8 | T-33, T-42, T-66 |
| M-28 | CloudTrail with integrity validation, data events, audit bucket with Object Lock | 8 | T-13, T-62, T-67 |
| M-29 | Detections and containment ladder | 8 | T-49, T-53, T-65 |
| M-30 | Config rules for drift (guardrail pinned, log retention, no public bucket, policy enforce mode) | 8 | T-34, T-65 |
| M-31 | Supply chain: pinned digests and hashes, scans, no marketplace apps | all | T-63 |
| M-32 | Permission boundaries denying IAM administration on agent, tool, trigger and fault roles | 6 | T-44 |
| M-33 | Break-glass role with approval, alarm and expiry | 8 | T-62 |

## 4. Configuration: identity
| Setting | Value |
|---|---|
| Pool plan | Essentials |
| Sign-in | Native (email) plus federated Okta OIDC and Entra SAML |
| MFA | Required for group `platform`; optional for tenant-a native users (TOTP); tenants b and c rely on their IdP's MFA policy |
| Password policy (native) | Minimum 12 characters, all classes, history 5 |
| App client `app-ui` | Authorization code with PKCE; scopes `openid email profile sre-api/investigate:read` and per-role scopes; callback and logout URIs exact; token validity access 60 min, id 60 min, refresh 8 h; refresh token rotation if supported (UNVERIFIED) |
| App client `machine-<tenant>` | Client credentials; scope `sre-api/investigate:start` only; secret in Secrets Manager (customer key) |
| App client `machine-eval` | Client credentials; scope `investigate:start` and eval claim; separate pseudo-tenant |
| Resource server `sre-api` | Scopes per section 2 of the identity document |
| Pre-token Lambda | V2 for users, V3 for machine tokens; read-only on the tenants table; reserved concurrency; timeout 3 s; no network calls |
| Attribute mapping | Okta: `email`, `sub`, `groups`; Entra: NameID, email, group object ids. Attributes used for authorization are not user-writable |
| Group maps | `tenant-<x>-viewer`, `-operator`, `-admin` mapped to `role`; unmapped groups are ignored |
| Home realm | Email domain in registry selects IdP |
| Threat protection | Cognito advanced security features decided before launch (cost UNVERIFIED) |

## 5. Configuration: edge
| Setting | Value |
|---|---|
| CloudFront | Two distributions on default domains; viewer protocol policy redirect HTTP to HTTPS; allowed methods GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE for `/api/*`; caching disabled for HTML and API; origin request policy forwards `Authorization`-free headers needed by the BFF; response headers policy sets security headers; default certificate, so the minimum TLS version is the CloudFront default (residual risk R-27) |
| Origin | VPC origin to the internal ALB (spike S12), HTTP on port 80 inside AWS; fallback: public ALB limited by the CloudFront managed prefix list plus a secret origin header rotated through Secrets Manager |
| ALB attributes | Internal scheme; `routing.http.drop_invalid_header_fields.enabled=true`; `routing.http.desync_mitigation_mode=strictest`; idle timeout 60 s; access logs to the logs bucket; default action fixed 404 |
| `/platform/*` | WAF rule on the UI distribution: allow only the owner's IP set; others blocked 403; the BFF also checks the platform role |
| WAF rules (scope CLOUDFRONT) | AWSManagedRulesCommonRuleSet, KnownBadInputsRuleSet, AmazonIpReputationList, body size limit 16 KB for `/api/*`, rate-based 600 requests per 5 minutes per IP (starting value), stricter 60 per minute on `/api/investigations` POST; logging with `authorization` and `cookie` redacted |
| Security groups | ALB admits only the CloudFront origin-facing source (VPC origin or prefix list); BFF and storefront admit only the ALB |
| Response headers (BFF) | `Strict-Transport-Security`, `Content-Security-Policy`, `X-Content-Type-Options`, `Referrer-Policy`, `Cache-Control: no-store` for API |

## 6. Configuration: agent layer
| Setting | Value |
|---|---|
| Runtime inbound auth | CustomJWT: discovery URL of the pool, allowed clients (`app-ui` is not allowed directly: the BFF uses a service client or forwards user token per the S4 result), allowed scopes, audience |
| Runtime execution roles | One per agent; trust `bedrock-agentcore.amazonaws.com` with `aws:SourceAccount` and `aws:SourceArn`; permissions: invoke named models, apply the pinned guardrail, call the Gateway, write own item types, write own log group and spans, nothing else |
| Model invoke | Resource limited to the global inference profiles and underlying models in use; condition on the guardrail where supported (UNVERIFIED) |
| Guardrail | Content filters (including prompt attack on input) at high strength; denied topics none by default; sensitive information filters: block or mask keys, tokens, emails per policy; contextual grounding not used; automated reasoning not used; **numbered version pinned** in the release manifest |
| ApplyGuardrail use | On tool results (R2 tools), evidence summaries before write, memory records before write, chat user messages, final answers |
| Budgets | In the request context: tokens, tool calls, deadline; enforced in the node wrapper |
| Release digest | Passed into the runtime environment as a non-secret variable and set as a span attribute |

## 7. Configuration: Gateway, Cedar and tools
| Setting | Value |
|---|---|
| Gateway authorizer | CustomJWT, same pool, allowed clients, required scope per tool |
| Interceptors | One request and one response Lambda, shared library |
| Cedar (illustrative shape, syntax UNVERIFIED until S3) | `permit(principal, action == Action::"call", resource == Tool::"logs") when { principal.tenant_id == context.input.tenant_id && principal.scopes.contains("tool:read-logs") };` and `forbid(principal, action, resource) when { context.input has url };` for R2 tools |
| Policy mode | ENFORCE, not log-only, before the first investigation (Config rule checks) |
| Tool manifest | `tools/manifest.json` hashed; Cedar permits generated from it |
| Tools Lambda role | Read-only CloudWatch Logs, metrics and X-Ray for the platform's workload log groups; `sts:AssumeRole` and `sts:TagSession` on the tenant data role; S3 read on evidence and runbook prefixes; DynamoDB read via the assumed tenant role only |
| Tenant data role | Trust: tools Lambda role; condition requires session tags `tenant`, `investigation`; DynamoDB policy below |

DynamoDB tenant-scoped policy shape (illustrative):
```json
{
  "Effect": "Allow",
  "Action": ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:BatchGetItem"],
  "Resource": ["arn:aws:dynamodb:us-east-1:<account-id>:table/sre2-<env>-changes"],
  "Condition": {
    "ForAllValues:StringLike": {
      "dynamodb:LeadingKeys": ["TENANT#${aws:PrincipalTag/tenant}*"]
    }
  }
}
```
Session tags are set by the caller at `AssumeRole`; the role's trust policy lets only the tools Lambda role set them, and the Lambda sets the tag value only from the verified claim (spike S10 validates this end to end).

## 8. Configuration: data, keys and secrets
| Item | Setting |
|---|---|
| KMS keys | `data` (DynamoDB, S3 evidence), `logs` (CloudWatch Logs), `audit` (audit bucket, CloudTrail), `secrets`; rotation on; key policies grant use to specific roles; admin separate from use |
| DynamoDB | Encryption with customer key, point-in-time recovery on, deletion protection, TTL on session tables, on-demand capacity |
| S3 | Block public access, bucket policy denying non-TLS, versioning, SSE-KMS with bucket keys, access logging to audit bucket, lifecycle; audit bucket Object Lock governance 1 year |
| Secrets Manager | Customer key; rotation Lambda for machine client secrets; resource policy limits to the trigger role and rotation role |
| Parameter Store | Non-secret configuration only |
| Backups | DynamoDB PITR for investigations and registry; no backups for session tables |

## 9. Configuration: network
Per [../design-and-architecture/network-and-infrastructure.md](../design-and-architecture/network-and-infrastructure.md). If D25 chooses VPC mode: runtime subnets without internet gateway routes, security-group egress to AWS endpoints only, DNS Firewall allow-list with alerting, endpoint policies on S3 and DynamoDB limiting to platform resources. VPC flow logs on. Lambdas outside the VPC (public service endpoints) are acceptable because they hold no secrets and have narrow roles; revisit if D25 chooses stricter egress.

## 10. Configuration: logging, audit and detection
| Item | Setting |
|---|---|
| CloudTrail | Multi-region management trail with log file validation; data events for AgentCore runtime and gateway; S3 data events limited to audit and evidence buckets (cost checked); delivered to the audit bucket |
| Log groups | 30-day retention, CMK, data protection policy on workload and agent groups (credentials, tokens, email address, IP address as masked data identifiers); log governor enforces on new groups |
| Model invocation logging | To S3 with CMK, restricted to security-response role |
| Metric filters and alarms | The detections table in [../design-and-architecture/observability-and-telemetry.md](../design-and-architecture/observability-and-telemetry.md) |
| Config rules | Guardrail version pinned; log groups have retention and key; S3 public access blocked; policy engine enforce; runtime network mode; no IAM users with access keys; CloudTrail enabled |
| Access Analyzer | Policy validation and unused access review before the hardening gate |

## 11. Containment ladder (RB-15)
Ordered from least to most disruptive; each rung has a script and a recorded time.
| Rung | Action | Scope |
|---|---|---|
| 1 | Auto-suspend one investigation (revocation flag) | One investigation |
| 2 | Cedar emergency forbid for a tool or a tenant | Tool or tenant |
| 3 | Suspend tenant in registry (tokens refused, alarms skipped) | Tenant |
| 4 | Detach a Gateway target | All tenants for one tool |
| 5 | Disable app clients and revoke refresh tokens | All sessions |
| 6 | WAF block-all or rate to zero for `ops` and `app` | Edge |
| 7 | Roll back runtime endpoints, or scale runtimes to zero and pause the platform | Everything |
Emergency policies carry an expiry check (seven days). A game day exercises rungs 1 to 4 and 6.

## 12. Break-glass and operator access
Platform operator by default sees platform data and aggregate metrics, not tenant evidence. A break-glass role grants read of tenant evidence, requires a reason and ticket id in the session name, fires an alarm to the owner, is time-boxed to 60 minutes and is recorded in the audit bucket.

## 13. Compliance mapping (informational)
No formal target (user default). The controls align with common practice: least privilege, encryption, audit, tenant isolation testing, change control. If a standard is later chosen, this catalog is the starting evidence map.

## 14. Security verification
| Control group | Verification |
|---|---|
| M-05 to M-10 | Identity test suite per IdP (spoof, replay, revoke) |
| M-12 to M-20 | Injection red-team set; argument tamper tests; Cedar policy unit tests; manifest drift test |
| M-21, M-22 | Cross-tenant query set; session-tag IAM test; seeded-secret test |
| M-26 | Render tests with hostile output |
| M-27 to M-30 | Detections game day; Config rule evaluation |
| M-31 | Scan gate G3 |

## Pillars
| Pillar | Stance |
|---|---|
| Security | The whole document |
| Reliability | Fail-closed paths have alarms and runbooks; ladder rungs scripted |
| Operational Excellence | Controls as code, Config rules, game day |
| Performance Efficiency | Checks are local and small; tokens cached |
| Cost Optimization | WAF minimal, no firewall appliance by default, data event scope limited |
| Sustainability | Serverless controls |

## Decisions and open items
D2, D3, D17, D24, D25, D26. Open: S1 to S5, S9 to S11; Cedar syntax and AgentCore Policy availability (S3); guardrail-by-IAM condition support; Cognito advanced security cost; data event cost.
