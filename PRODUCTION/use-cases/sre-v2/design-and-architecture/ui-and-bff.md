# UI and BFF
Status: Draft v1.1 (Day 10 build in progress) | Date: 2026-12-12 | Depends on: [identity-and-access.md](identity-and-access.md); [orchestration-and-workflows.md](orchestration-and-workflows.md); D5, D28, D40

## 1. Purpose
The agent UI lets a tenant user list investigations, start an on-demand one, watch progress, read the hypothesis board with evidence and the proposal, and ask follow-up questions. A platform view (operator only) shows cost, evaluation scores and tenant status.

## 2. Architecture
| Part | Design |
|---|---|
| Browser app | Static single-page app served by the BFF container, no third-party scripts, no CDN. Strict Content Security Policy |
| BFF | Python FastAPI on ECS Fargate behind the UI CloudFront distribution (D28). The only caller of AgentCore and the DynamoDB tables for the UI. Holds no long-lived credentials; uses its task role |
| Session | Cognito login by OIDC authorization code with PKCE performed in the BFF (D28). BFF creates a server-side session; cookie is HttpOnly, Secure, SameSite=Lax, 30-minute idle, 8-hour maximum |
| Authorization | Role claim and tenant claim from the verified token held in the server-side session; tenant never taken from path, query, header or body (a body that names one is rejected). Tenant data is reached only through the tenant-tagged role `sre2-<env>-ui-tenant-data` (D40), so IAM also binds every read and write to the session's tenant. Another tenant's object id answers 404, the same as a missing one |
| Progress | Server-sent events. The BFF polls the tenant's investigations partition every 3 seconds while a browser is connected and emits ids, status, phase and terminal reason only (D40). A comment heartbeat keeps the CloudFront and ALB connections open; the stream closes after 5 minutes and the browser reconnects and receives a fresh snapshot |
| Chat | The BFF stores the user message, returns 202, and asks the supervisor (user token as bearer) in a background thread; the supervisor writes the answer to the chat table and the page polls the transcript. A failed call leaves a fixed notice (D40) |
| Supervisor call | HTTPS to the runtime invocation endpoint with the user's access token as bearer; the runtime authorizer verifies it again. The BFF task role has no invoke permission (D40). Request shape: `ui/app/supervisor_client.py` |

## 3. API (BFF)
| Method and path | Role | Purpose |
|---|---|---|
| GET `/api/investigations` | viewer+ | List for the caller's tenant, paged |
| GET `/api/investigations/{id}` | viewer+ | Record with hypotheses, evidence references, proposal |
| POST `/api/investigations` | operator+ | Start on demand; requires `Idempotency-Key`; body: question, optional service hint |
| POST `/api/investigations/{id}/chat` | operator+ | Follow-up message |
| POST `/api/investigations/{id}/cancel` | operator (own) or admin | Request cancellation |
| GET `/api/investigations/{id}/chat` | viewer+ | Follow-up transcript |
| GET `/api/events` | viewer+ | Event stream for the tenant |
| GET `/api/session` | any signed-in user | Role, capabilities, CSRF token, tenant display name and services |
| GET `/auth/login`, GET `/auth/callback`, POST `/auth/logout` | public, public, session | OIDC with PKCE, session creation, sign-out with refresh-token revocation |
| GET `/api/usage` | admin | Tenant spend and quota |
| GET `/platform/*` | platform-operator, IP restricted | Tenants, cost, scores, kill switches. **Not built on Day 10** (needs the MFA-protected `platform` group; D40) |
Input validation by schema; body size limit 16 KB (WAF at the edge and the BFF); rate limit per user and tenant (in memory, per task, behind the WAF per-IP rule); no endpoint accepts a tenant id. Start requires an `Idempotency-Key` (16 to 64 characters of letters, digits, hyphen and underscore); a repeated key returns the first result.

## 4. Rendering safety (exfiltration channel)
Model output is untrusted. Rendered Markdown can exfiltrate data by auto-loading an image or link whose URL carries secrets.
- Output is rendered as **plain text with a safe subset of Markdown**: no raw HTML, no images, no automatic link loading. Links are shown as text and open only on click through an interstitial that shows the full destination.
- Model output never produces a link (D40, stricter than the interstitial first designed). The BFF replaces external URLs, markdown links and images with `[link removed]`, strips HTML tags and invisible or direction-changing characters, and counts what it removed (the count is shown to the user and logged). Evidence and hypothesis ids (E1, H1) become links inside the page only.
- CSP: `default-src 'self'`; no inline script; `img-src 'self'`; `connect-src 'self'`; `frame-ancestors 'none'`.
- Other headers: HSTS, `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, Permissions-Policy minimal.
- Proposals are displayed as data with the fixed banner "proposal only, not executed, requires human approval"; there is no execute button (D5).

## 5. Web application security
| Concern | Control |
|---|---|
| CSRF | SameSite=Lax cookie named with the `__Host-` prefix, plus a per-session CSRF token header on every POST, checked before the body is parsed; `Origin` and `Sec-Fetch-Site` must be same-origin when present; JSON content type only |
| Login CSRF | State and PKCE verifier are stored server-side, single use, and bound to the browser by a short-lived cookie; a callback from another browser is refused |
| XSS | Output encoding; no dynamic HTML; CSP |
| Clickjacking | `frame-ancestors 'none'` |
| Session fixation | New session id after login; invalidate on logout; logout also calls Cognito global sign-out option |
| Open redirect | Redirect targets restricted to an allow-list |
| SSRF | BFF has no endpoint that fetches user-supplied URLs |
| Error pages | Generic text with request id; no stack traces |
| Dependencies | Pinned versions; vulnerability scan before release |
| Logging | Request id, tenant, user hash, route, status; no bodies |

## 6. Accessibility and usability
Keyboard navigable; labels; contrast. State is visible: queued, running with phase, terminal state with reason. Abstentions are shown as a first-class result with the reasons and what evidence was missing, not as errors.

## 7. Tenant branding and login
A single login page lists tenants' sign-in options by home realm discovery from the email domain (tenant-b to Okta, tenant-c to Entra, others to native). The mapping is read from the registry; unknown domains see native login only. No tenant list is shown.

## 8. Performance
Static assets cached with content hashes; API responses small (references, not raw logs); evidence detail loaded on demand through the BFF with tenant checks; p95 under 300 ms for non-agent calls (placeholder).

## 9. As built (Day 10)
| Item | Where |
|---|---|
| BFF and SPA | `ui/app/` (FastAPI) and `ui/static/` (plain JavaScript, no framework, no third-party code) |
| Image | `ui/Dockerfile`; the build runs the tests; `scripts/build-ui.sh`, `scripts/release-ui.sh` |
| Infrastructure | `infra/ui-registry.yaml` (repository) and `infra/ui.yaml` (task, service, target group, ALB rule, roles, alarm) |
| Tests | `ui/tests/`: login and token checks, CSRF, role matrix, tenant isolation, rendering safety, sessions, streams, contract conformance of records |
| Refresh | The access token (60 minutes) is refreshed from the refresh token when under 2 minutes remain; a changed tenant or subject ends the session, a changed role takes effect |
| Pending | Okta and Entra sign-in and home realm discovery (details not supplied; nothing is mocked), `/platform/*`, the live browser gate (needs the Day 8 supervisor), SSE through CloudFront (S12 remainder) |

## Pillars
| Pillar | Stance |
|---|---|
| Security | Server-side session, role and tenant checks, safe rendering, CSP, no client-supplied tenant |
| Reliability | Stateless BFF tasks; idempotent starts; stream reconnect with last event id |
| Operational Excellence | Request ids, structured logs, health endpoint |
| Performance Efficiency | Small payloads; SSE; cached assets |
| Cost Optimization | One small Fargate task, scale to zero when paused |
| Sustainability | Static assets, no CDN, minimal compute |

## Decisions and open items
D2, D5, D16. Open: home realm discovery behavior for federated users.
