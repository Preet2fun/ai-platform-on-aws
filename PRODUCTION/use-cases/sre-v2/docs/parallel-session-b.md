# Parallel session B: Day 10 UI and BFF
Status: Active brief (v1.0) | Date: 2026-12-11 | Depends on: [../PLAN.md](../PLAN.md); [DECISIONS.md](DECISIONS.md); [../design-and-architecture/ui-and-bff.md](../design-and-architecture/ui-and-bff.md)

Paste the prompt below into a new Kiro chat session. Session A, the main one, builds Day 8 (investigator and supervisor) and Day 9 (trigger and orchestration) at the same time.

## Prompt for session B

Work directly in this chat; do not use workflows (DECISIONS D18). Build **Day 10 of `PRODUCTION/use-cases/sre-v2/PLAN.md` (UI and BFF)** for SRE v2. Another session is building Days 8 and 9 in the same folder at the same time.

**Read first:**
- `PRODUCTION/use-cases/sre-v2/README.md`
- `PLAN.md`, the Day 10 row
- `design-and-architecture/ui-and-bff.md`
- `design-and-architecture/identity-and-access.md`
- `security/`
- `contracts/`
- `docs/DECISIONS.md`, especially D2, D16, D23, D26, D27 and D28

**Context:**
- AWS profile `agentcore` (the SRE v2 account in the steering file), us-east-1.
- Deployed stacks: `sre2-dev-foundation`, `-data`, `-network`, `-guardrails`, `-identity`, `-edge`, `-registry`, `-workload`, `-observability`, `-faults`, `-tools` and `-agents`.
- User pool `us-east-1_qG0nXbXaA`; the UI client has no secret.
- UI CloudFront `dhun11wzmiz4s.cloudfront.net`, internal ALB behind a CloudFront VPC origin.
- D28: the BFF performs OIDC with PKCE itself; ALB authenticate-cognito is not used.
- Deploy with `scripts/deploy.sh <stack> --yes` (change sets) and build images with `scripts/build-push.sh` (one image per service; test stage plus scan gate).

**Scope:**
1. Build the BFF (OIDC with PKCE, server-side session, CSRF), the SPA, SSE progress, safe rendering and the role matrix (tenant-admin, operator, viewer).
2. Use tenant-a (Cognito native) first.
3. Okta (tenant-b) and Entra SAML (tenant-c) wait for details from the user. Do not mock them.
4. The BFF calls the investigation API defined in `contracts/`. Days 8 and 9 deliver that API. Until it exists, test the BFF against the contract in unit tests only. No dummy data in the live system.
5. Gate: browser-to-answer for tenant-a once session A's API is live; render and CSRF tests and role tests pass.

**Ownership rules, to avoid clashing with session A:**
- **You own:** `ui/`, any new `infra/ui*.yaml` or `infra/gen_ui.py`, new stacks named `sre2-dev-ui*`, and new `scripts/*ui*` files.
- **Do not edit:** `agents/`, `tools/`, `infra/gen_agents.py`, `infra/gen_tools.py`, `infra/agents.yaml`, `infra/tools.yaml`, and the `sre2-dev-agents` and `sre2-dev-tools` stacks.
- **Changes to shared stacks** (`identity` and `edge`: callback URLs, new routes): tell the user first and deploy one change at a time.
- **`docs/DECISIONS.md`:** add only new D numbers from **D40 upward** (session A uses D30 to D39), plus your own change-log rows. Edit `ui-and-bff.md` freely.
- **Before deploys:** run `python3 scripts/check-docs.py`. Ask the user before deleting anything or changing IAM, network or identity in a way not described in the design.

**Budget:** USD 1,500 overall; SRE v2 spend so far is about 3 to 6 USD a day. Flag any new always-on cost before creating it.
