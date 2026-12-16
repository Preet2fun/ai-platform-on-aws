# ui/: Agent UI and backend-for-frontend (BFF)
Status: Draft v1.0 (Day 10 build) | Date: 2026-12-12 | Depends on: [ui-and-bff.md](../design-and-architecture/ui-and-bff.md); [identity-and-access.md](../design-and-architecture/identity-and-access.md); D28, D40 in [../docs/DECISIONS.md](../docs/DECISIONS.md)
**Purpose.** The only web entry point for tenant users: sign-in with OIDC and PKCE performed by the BFF, a server-side session, CSRF protection, the role matrix, progress by server-sent events, and safe rendering of agent output.
## Layout
| Path | Holds |
|---|---|
| `app/main.py` | FastAPI routes, middleware (headers, request id, body limit, logging), CSRF, rate limits |
| `app/oidc.py` | PKCE, authorize URL, token verification against the pool JWKS, token endpoint calls |
| `app/sessions.py` | Server-side sessions, single-use login state, idempotency claims |
| `app/store.py` | Tenant-scoped DynamoDB access through the tenant-tagged role (D24, D40) |
| `app/supervisor.py` | Port to the supervisor runtime; the request shape is documented in its docstring |
| `app/sanitize.py` | Removal of links, images, HTML and hidden characters from agent output; field allow-list |
| `app/authz.py` | Role matrix |
| `static/` | The single-page app (no inline script or style, no third-party code) |
| `tests/` | Unit tests; they run in the image build (`--target test`) |
## Run the tests locally
```
python3.12 -m venv /tmp/sre2-ui-venv && /tmp/sre2-ui-venv/bin/pip install -r ui/requirements.txt jsonschema==4.23.0
cd ui && PYTHONPATH=. /tmp/sre2-ui-venv/bin/python -m unittest discover -s tests -t .
```
## Live attack checks
`scripts/attack_ui_live.py` runs 46 unauthenticated checks against the deployed UI (login flow, forged callbacks, fixation, headers, CORS, traversal, body limits). With `--session-cookie`, `--csrf` and `--role` from a browser sign-in it adds the CSRF, role, tenant-tamper and (with `--destroy`) logout-replay checks. It never starts an investigation.

## Release
`scripts/release-ui.sh` deploys the `ui-registry` stack, builds and scans the image, then deploys the `ui` stack. Pass `--param SupervisorRuntimeArn=<ARN from the agents stack>` to turn the investigation API on; `--param SupervisorTasks=start_investigation,answer_followup,cancel_investigation` when Day 8 ships chat and cancel. Until the ARN is set, start answers 503 and list and read work on real (empty) data.
## Not built yet
Okta and Entra sign-in (waiting for the tenant details), home realm discovery, `/platform/*`, reading records stored in S3.
