# Task 1 report: design doc set, scaffold, v1 snapshot, cost model

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [../DESIGN-PLAN.md](../DESIGN-PLAN.md) section 13 (Task 1)

Everything below was run or observed on 2026-11-27. Nothing was committed (as instructed). No AWS resource was created or changed.

## 1. What was run against AWS (all read-only)

| Command | Purpose |
|---|---|
| `aws sts get-caller-identity` (profile `agentcore`) | Confirm credentials work (output not recorded here) |
| `aws pricing describe-services`, `get-attribute-values`, `get-products` (us-east-1 endpoint) | Unit prices |
| `aws ec2 describe-vpcs --region us-east-1` | Choose a non-overlapping CIDR. Existing VPCs use 10.20, 10.40, 10.50 and 172.31 ranges; 10.60.0.0/16 chosen |
| `aws bedrock list-inference-profiles --region us-east-1` | Observed that `global.` and `us.` profile ids exist for Claude Sonnet 4.5, Haiku 4.5 and Opus 4.5. **Listing is not proof that model access is enabled**; S6 tests invocation |

Web fetches: AWS pricing pages for AgentCore (rendered, with worked examples), Cognito, SQS, EventBridge, CloudWatch (prices rendered by JavaScript, so not readable), and the AgentCore Evaluations documentation pages.

## 2. Files created (all under `PRODUCTION/use-cases/sre-v2/`)

Line counts from `wc -l` at the end of the task.

| File | Lines |
|---|---|
| `README.md` | 63 |
| `docs/README.md` | 17 |
| `docs/01-architecture.md` | 748 |
| `docs/02-threat-model.md` | 333 |
| `docs/03-evaluation-plan.md` | 207 |
| `docs/04-cost-model.md` | 338 |
| `docs/05-contracts.md` | 93 |
| `docs/06-runbooks-outline.md` | 92 |
| `docs/07-fault-catalog.md` | 181 |
| `docs/08-v1-reuse-map.md` | 108 |
| `docs/adr/README.md` and `ADR-0001` to `ADR-0018` (19 files) | 30 and 19 to 46 each (about 560 total) |
| `docs/cost-model-calc.py` (reproducible cost arithmetic) | 163 |
| `docs/check-docs.py` (link, table, Mermaid, identifier checks) | 143 |
| `docs/TASK-1-REPORT.md` | this file |
| `contracts/*.schema.json` (7 schemas: common, tool-contract, a2a-envelope, investigation, ground-truth-manifest, replay-capture, eval-case) | 181, 986, 252, 490, 224, 118, 178 |
| `contracts/validate_examples.py` | 72 |
| `contracts/examples/` (26 valid, 8 invalid under `invalid/`, `manifest.json`) | 35 files |
| `_from-v1/` (snapshot: 45 source files plus `README.md`) | 46 files |
| Scaffold READMEs: `infra`, `workload`, `agents`, `tools`, `ui`, `evals`, `contracts` (13 lines each), `scripts` (23), `_from-v1` (26) | |

Edited: `DESIGN-PLAN.md` (Task 1 marked done, section 10 pointer, plan refinements, Change Log row 0.2). `VISION.md` not edited.

Two additions beyond the list in the brief, both small: the evaluation-case schema (needed for "datasets with schema") and `check-docs.py` (the link checker, kept so later tasks can rerun it).

## 3. Cost model headline numbers

Full detail: [04-cost-model.md](04-cost-model.md). Reproduce with `python3 docs/cost-model-calc.py`.

**VERIFIED (unit prices from the AWS Price List API or pricing pages, 2026-11-27, us-east-1):**

| Item | Price |
|---|---|
| NAT gateway | 0.045 per hour plus 0.045 per GB (plan said about 33 per month: 32.85 confirmed) |
| Public IPv4 | 0.005 per hour |
| ALB | 0.0225 per hour plus 0.008 per LCU-hour |
| Fargate ARM64 | 0.03238 per vCPU-hour, 0.00356 per GB-hour |
| AgentCore Runtime v2 | 0.1276 per active vCPU-hour, 0.0169 per GB-hour (classic runtime is cheaper per unit: 0.0895 and 0.00945) |
| AgentCore Gateway, Policy | 0.000005 per invocation; 0.000025 per authorization |
| AgentCore Memory | Long-term 0.75 per 1,000 records, retrieval 0.50 per 1,000, short-term ingest 1.00 per GB |
| AgentCore Evaluations (built-in) | 2.40 per million input tokens, 12.00 per million output tokens; custom 1.50 per 1,000 evaluations |
| Claude Sonnet 4.5 (global) | 3.00 in, 15.00 out per million. Geo (`us.`) profile 3.30 and 16.50 |
| Claude Haiku 4.5 (global) | 1.00 in, 5.00 out |
| Claude Opus 4.5 (global) | 5.00 in, 25.00 out |
| Nova 2.0 Pro (global) | 1.25 in, 10.00 out |
| CloudWatch | Logs ingest 0.50 per GB, storage 0.03, Insights 0.005 per GB scanned, metric 0.30, alarm 0.10, data protection 0.12 per GB |
| Cognito | Federated 0.015 per MAU above 50 free; M2M token request 0.00225, no free tier |
| KMS, Secrets Manager, Route 53 zone, ECR, S3, DynamoDB, Lambda ARM, EventBridge | See register |

**Estimates built from verified prices and stated assumptions (not quotes):**

| Estimate | Value |
|---|---|
| Always-on baseline, 24x7 | 167.35 per month (123.73 pausable plus 43.62 fixed) |
| Same, up 300 hours per month | 94.47 per month; 4 months 377.86 |
| 24x7 for 4 months | 669.40 (above the 525 always-on bucket) |
| Per investigation, agents only: low / typical / high | 0.53 / 0.97 / 1.97 |
| Per investigation with online eval and Opus judge | 0.94 / 1.38 / 2.38 |
| Replay smoke (10 cases), replay full (50 cases), live (40 cases) | 11.54, 57.68, 56.91 |
| Per-investigation hard cap proposed | 2.25 (500k input, 50k output Sonnet tokens) |

**UNVERIFIED (carried as a range, 5 to 20 per month allowance):** SQS price, CloudWatch dashboard price, domain registration, ACM public certificate (expected free), Transaction Search ingestion mapping, Cognito M2M tier boundaries, Guardrails text-unit size, memory strategy model usage, data transfer, service discovery, Budgets beyond action-enabled, prompt caching savings, ALB LCU, sidecar sizing.

How you can verify them: each is listed with a specific check in [04-cost-model.md](04-cost-model.md) section 2.2 (browser view of the pricing page, console price display, Cost Explorer after a spike). The CloudWatch, Cognito, SQS and EventBridge pricing pages cannot be read without JavaScript, so a browser or the AWS Pricing Calculator is the simplest route.

## 4. Deviations from and refinements to the plan

Logged in the plan Change Log, row 0.2. Summary:

1. The plan header and README pointed at "Change Log section 14"; it is section 16. Fixed.
2. Plan section 14 says six runtimes, section 5.4 lists five agents. Design uses five; the judge is a Lambda.
3. Added `chat` and `checkpoints` tables. Change ledger has a shared scope because a deploy is service level in a pooled app.
4. Added a DynamoDB gateway endpoint (no hourly charge, to confirm in Task 3).
5. F4-D (no per-agent scope at the Gateway) is only **mitigated**, not closed: with a forwarded tenant token the Gateway sees the tenant, not the calling agent. Candidate spike S9 recorded in the plan. This is the most important correction.
6. Plan section 12 listed 21 of the 39 v1 finding ids. All 39 are mapped in [02-threat-model.md](02-threat-model.md) section 8. F9-D (no WAF) is an accepted risk (R-09).
7. The v1 phase-10 page and the v1 layer-1 page describe F1-B, F1-C and F1-D differently; both meanings are covered in the map.
8. Added a log governor Lambda because AgentCore auto-created log groups are not covered by the plan's "30 days and CMK on all log groups".
9. Cost findings that change how the plan should be read: replay evaluation still pays LLM tokens (about 58 per 50 cases); the `us.` profile v1 uses costs 10 percent more than global; Runtime v2 costs more per unit than classic; the AgentCore built-in evaluators are the most expensive per token; the plan's allocation holds only with pause/resume.
10. The fault injector needs write access to the workload, which sits next to "no write permissions" (that rule is about agents). Handled with a separate role and explicit denies on agent roles.
11. F-03 (error spike for one tenant) is labelled `bad_config` because the contract enum has no data-corruption category (open item F1 in the fault catalog).
12. Section 5.3 of the plan mentions custom claims on the Runtime authorizer; whether Gateway Policy can reference claims by attribute name is spike S3. Not assumed.

## 5. Account-specific values found in the v1 snapshot (`_from-v1/`)

No access keys, secret values or secret ARNs were found. Values are not repeated here. Each must be parameterized when the file is adapted; the snapshot was not edited.

| File | Kind of value |
|---|---|
| `evals/client.py` | Cognito user pool id, Cognito domain URL, supervisor runtime ARN containing the account id, two tenant app client ids (defaults in code) |
| `evals/trace.py` | Four runtime log group names including the generated runtime id suffix |
| `infra/build-and-push.sh` | Account id (hard-coded variable) |
| `infra/07-observability.yaml` | A log group name with the generated runtime id suffix in a query string |
| `infra/02-runtimes.yaml`, `01-ecr.yaml`, `03-memory.yaml`, `04-identity.yaml`, `05-gateway.yaml`, `08-eval-online.yaml` | v1 project naming defaults (`sre_agentic_dev`, `sre-agentic`), OAuth scope `sre-api/invoke` |
| `agents/*`, `gui/server.py` | Environment variable names for client ids and secret ARNs only (no values) |

## 6. Verification results

| Check | Command | Result |
|---|---|---|
| Internal links, anchors, status headers, table column counts, Mermaid label characters, identifier scan | `python3 docs/check-docs.py` | 40 files, 215 links, all checks passed (section 7) |
| Contract examples | `/tmp/sre2-venv/bin/python contracts/validate_examples.py` (jsonschema 4.26.0 in a temporary virtual environment outside the repository, because the system Python had no `jsonschema`) | **34 examples checked, 0 failures** (26 valid pass, 8 invalid correctly rejected). To rerun: `python3 -m venv /tmp/sre2-venv && /tmp/sre2-venv/bin/pip install jsonschema && /tmp/sre2-venv/bin/python contracts/validate_examples.py` |
| Cost arithmetic | `python3 docs/cost-model-calc.py` | Ran; output reproduced in [04-cost-model.md](04-cost-model.md) |
| `git status` | `git status --short` at repository root | Only `PRODUCTION/use-cases/sre-v2/` is new from this task. The other entries (`AI-PLATFORM/README.md` modified, `AI-PLATFORM/modules/`, `.kiro/steering/sre-v2-revamp-journey.md`, v1 security-review files) were already present before this task and are unchanged by it |
| v1 untouched | `git diff --stat -- PRODUCTION/use-cases/sre` and a `find -newer` comparison against `VISION.md` | The one modified v1 file (`security-review/index.html`) and four untracked review pages predate this task; no v1 file is newer than the start of this task |
| Other protected folders | `find ... -newer` over `AI-PLATFORM`, `POC`, `rca`, `cloud-security-knowledge-hub`, `security` | No file newer than the task start |
| Mermaid | Not rendered. Checked by `check-docs.py` for special characters in labels only; syntax errors beyond that are possible | |

Not done: nothing was rendered in a Mermaid viewer; IAM policies were not validated with Access Analyzer (they are inventories, not templates); no price was checked in the AWS console; no spike was run.

## 7. Link check final result

`python3 docs/check-docs.py` (run from the sre-v2 folder, after the other documents and this report were complete): **40 markdown files, 215 relative links checked, all checks passed** (links and anchors resolve, status headers present, table column counts consistent, no special characters in Mermaid labels, no 12-digit account ids, access key ids or concrete-account ARNs). Earlier runs found and led to fixes for: the checker flagging valid Mermaid cylinder nodes (checker fixed) and a missing report file. `_from-v1/` is excluded from the check by design.

## 8. Open questions for you

| # | Question | Why it matters |
|---|---|---|
| Q1 | How many months of development do you expect, and is 24x7 uptime wanted at any stage? I assumed 4 months and pause by default | Decides whether the 525 always-on bucket holds |
| Q2 | Move 75 USD from tokens to evaluation (tokens 525, evaluation 300)? | Replay evaluation, not normal investigations, is the main token consumer |
| Q3 | Use `global.` inference profiles (10 percent cheaper) or keep `us.` geo profiles (data stays in US regions)? | Data residency versus cost |
| Q4 | Preference for the judge model: Claude Opus 4.5 (0.19 per judged case) or Nova 2.0 Pro (0.05)? Is model access enabled for both? | S6 decides with data, but access must be enabled in the console |
| Q5 | Shared service health metrics (no tenant dimension, for example CPU of the shared service) visible to every tenant's agent: acceptable? | R-14; needed before Task 6 |
| Q6 | Restrict `ops.<domain>` to your IP ranges, and do you want a WAF later (extra always-on cost, price UNVERIFIED)? | R-09, network design |
| Q7 | Domain name and TLD to register, and when the Okta developer org will be available | Needed before Task 3 DNS and ACM, Task 5 |
| Q8 | Add spike S9 (per-agent identity at the Gateway) to Task 2? | Would turn R-06 into a decision |

## 9. Recommended next step

Task 2: run spikes S1 to S8 in this order: S6 (models, no infrastructure, needs only invocation), S1 (pre-token claim), S5 (M2M claim and price), S2 and S3 (Gateway interceptor and Policy, one throwaway Gateway), S4 (ALB, needs a certificate), S8 (checkpointers on a throwaway runtime), S7 (after Task 4 workload exists, or with a single container). Each spike needs your approval before creating anything; the exact procedures, costs (all under about 3 USD each) and fallbacks are in [adr/README.md](adr/README.md). Per the plan, pause for review after Task 2 before any deployment.
