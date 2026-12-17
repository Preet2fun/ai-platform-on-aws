# Guide and open-source plan
Status: Draft v1.0 (plan, nothing built yet) | Date: 2026-12-16 | Depends on: [DECISIONS.md](DECISIONS.md); [production-run.md](production-run.md); [runbooks-as-built.md](runbooks-as-built.md)
Purpose: produce one single-file HTML guide (seven tabs) for the SRE agent platform, review it page by page against the live system, and prepare the whole repository (`AI-Platform-on-AWS`: standards, proof of concept and production use cases) for open source. The guide is for an architect or SRE lead who knows AWS but is new to agent platforms.
## Decisions made
| Topic | Decision |
|---|---|
| Scope of open source | The whole repository, not only `sre-v2`. Links between `AI-PLATFORM/`, `POC/` and `PRODUCTION/` stay |
| Licence | Apache-2.0 (accepted) |
| Fictional tenants | Bluepeak Apparel (Cognito users, `tenant-a`), Cedarline Foods (Okta, `tenant-b`), Harborview Electronics (Microsoft Entra, `tenant-c`) |
| Diagrams | Mermaid library inlined in the single file; architecture pictures as inline SVG |
| Entra | Details supplied by 18 December; the Entra provider is built at review step 3A |
| Owner of the public repository | The user's GitHub account |
| Product name | Rootline (pending a trademark search outside GitHub) |
| Employer and customer names | Scrubbed everywhere (files and history); the user remains responsible for confirming the right to publish the work |
| `.kiro/` | Published, with account details scrubbed |
| Git history | Kept, so the step-by-step build is visible, but rewritten on a copy after a secret and identifier scan; the private original stays as the backup |
| Benchmarks | Own 8-fault suite, adapted subsets of OpenRCA and AgentDojo, pass^k reliability; method fixed before any run; budget discussed at step 5 |
| Clean-room install test | Deferred; the adoption guide will say it has not been proven in a fresh account until it is run |
## The seven pages
| Page | Content |
|---|---|
| 1 Overview | Why this agent, what it does and does not do (proposal only), who it is for, the three-tenant story, current status |
| 2 High-level architecture | Building blocks, alarm-driven and on-demand request and response flows, trust boundaries (Mermaid and SVG) |
| 3 Low-level design | Foundation and network; identity, claims, Okta and Entra federation; edge and BFF; Gateway, interceptor, Cedar and tools; agents, capabilities and the decision rule; memory; runtime isolation; trigger and orchestration; observability; evaluation harness. Each through the three tenants with a request and response flow |
| 4 Security | Layered defence, authentication and authorization in depth, agentic threats and mitigations (OWASP agentic threats, MITRE ATLAS, our threat model), residual risks |
| 5 Quality and evaluation | Offline and online measures, datasets, gates, release process for a new agent or harness version, industry benchmarks and published numbers |
| 6 AWS architecture | Every stack, resource, role and data store with real names, console paths and cost, generated from the live account |
| 7 Adoption guide | Prerequisites, setup in a new account, tenant and IdP onboarding, operations, upgrade, rollback, teardown, production hardening, known gaps |
## Review steps
Each step: a live briefing on the real system, a draft of that part of the guide, the user's review in the browser, fixes, approval. A part is approved when the user can explain it back.
| Step | Day | Work |
|---|---|---|
| 0 | 17 Dec | Guide skeleton and build script; open-source hygiene list (done) |
| 1 | 17 Dec | Page 1 (draft written, in review) |
| 2 | 18 Dec | Page 2 |
| 3A | 18 Dec | Page 3: foundation, identity, federation (Entra) |
| 3B | 19 Dec | Page 3: edge, BFF, UI |
| 3C | 19 Dec | Page 3: Gateway, interceptor, Cedar, tools |
| 3D | 20 Dec | Page 3: agents, memory, runtime isolation (after the freeze of session A) |
| 3E | 20 Dec | Page 3: trigger, observability, evaluation harness |
| 4 | 21 Dec | Page 4, then the red-team run |
| 5 | 22 to 24 Dec | Page 5, benchmark method and runs |
| 6 | 25 Dec | Page 6 |
| 7 | 26 Dec | Final production run, page 7 draft |
| 8 | 27 to 29 Dec | Open-source packaging: licence, notices, scrub, community files, history decision |
| 9 | 30 to 31 Dec | Pause or teardown decision before the AWS credit ends on 31 December |
## Reminders
- Step 5: discuss the benchmark budget (proposed ceiling 150 USD) and the "adapted, labelled" reporting before running anything.
- By 18 December: Entra tenant details (tenant id, SAML enterprise app, metadata URL, group claim).
- Before step 3D: session A confirms its freeze; then the phase 2 renames from DECISIONS.
- Step 8: ask which public name and email the rewritten commits should carry (default: the GitHub no-reply address); run the history rewrite on a mirror clone, re-scan, compare, then push.
- Before 31 December: check the remaining AWS credit and decide what stays running.
## Open-source preparation list (whole repository)
| Item | Finding | Action |
|---|---|---|
| Licence files | None in the repository | Add `LICENSE` (Apache-2.0), `NOTICE`, `THIRD-PARTY-NOTICES` |
| Employer and customer names | 18 tracked files name the employer or customer organisations (proof of concept pages, one production plan, sre-v2 documents and a template default) | Confirm the right to publish, then replace with neutral names or leave the material out |
| Account and role identifiers | Real account ids and role names in about 25 files across `sre-v2`, `POC/` and a use-case template | Replace with placeholders (`<account-id>`) |
| Personal email and domain names | In `sre-v2` and in the steering files | Replace with placeholders |
| Example key in a test | The documented AWS example access key (the one ending in `EXAMPLE`) is used as a seeded fake secret in one live test | Allow-list it for secret scanners and comment why |
| `.kiro/` | Skill and steering files, one steering file names the account and profile | Decide whether to publish; scrub account details |
| Course material | Notes in `AI-PLATFORM/modules/` follow an AWS learning series | Keep as rephrased notes with source links; check there is no long verbatim text |
| History | Commits carry the author's email | Scan, rewrite a mirror copy (replace text, authors, messages), re-scan, keep the private original as backup |
| Community files | None | `README` overhaul, `CONTRIBUTING`, `SECURITY.md`, `CODE_OF_CONDUCT`, issue templates |
| Trademarks | AWS, Bedrock AgentCore, Okta, Microsoft Entra, Claude named throughout | Descriptive use plus a "not affiliated" notice |
