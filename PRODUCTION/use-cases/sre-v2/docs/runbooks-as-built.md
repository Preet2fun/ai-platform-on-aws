# Runbooks as built
Status: Draft v1.0 (Day 13 groundwork) | Date: 2026-12-12 | Depends on: [../design-and-architecture/operations-and-runbooks.md](../design-and-architecture/operations-and-runbooks.md); [DECISIONS.md](DECISIONS.md); [../scripts/README.md](../scripts/README.md)
The outline in `operations-and-runbooks.md` names fifteen runbooks. This file records the steps that now exist as working scripts against the deployed stacks. A runbook is marked **walked** only when a person or script ran it end to end; the rest stay outline until their stack exists (Days 9, 12) or the user has walked them.
Common rules: set `AWS_PROFILE=agentcore` (account and region are printed by every script), change infrastructure only through `scripts/deploy.sh` change sets, and ask before deleting anything or changing IAM, network or identity.
| Runbook | State | Where |
|---|---|---|
| RB-01 Deploy order | Built, not replayed from scratch | below |
| RB-02 Rollback | Built from the deployment mechanics, not drilled | below |
| RB-03 Pause and resume | **Walked for the UI** (2026-12-12); the workload scripts were tested on Day 3 | below |
| RB-04 Rotate secrets | Inventory only | below |
| RB-05 Add a tenant | Built from `seed_tenants.py` | below |
| RB-08 Budget breach | Built | below |
| RB-11 Teardown | Script built, dry run walked | below |
| RB-16 UI unavailable or sign-in failing | New, walked in part | below |
| RB-06, RB-07, RB-09, RB-10, RB-12 to RB-15 | Outline only | the outline document |
## RB-01 Deploy order (as built)
| Order | Stack | Command and note |
|---|---|---|
| 1 | `foundation` | `scripts/deploy.sh foundation --yes` (KMS, audit bucket, permission boundary, budget, alarm topic, log governor) |
| 2 | `network` | VPC, subnets, NAT, gateway endpoints, interface endpoints for the runtimes |
| 3 | `data` | Tables and buckets; deletion protection on; the registry is seeded by `scripts/seed_tenants.py` |
| 4 | `guardrails` | Bedrock guardrail, version pinned |
| 5 | `identity` | Needs `PreTokenCodeKey` from `scripts/package_lambda.py`; the UI callback URLs are parameters (`UiCallbackUrls`, `UiLogoutUrls`) |
| 6 | `edge` | Needs `OriginSecret` (Secrets Manager `sre2/<env>/origin-secret`) and, after the first deployment, `VpcOriginServiceSgId` |
| 7 | `registry` and `ui-registry` | ECR repositories, so images can be pushed before the services exist |
| 8 | `workload` | `scripts/release-workload.sh` builds four images and deploys |
| 9 | `observability`, `faults` | Alarms, change ledger, fault injector |
| 10 | `tools`, `agents` | `scripts/deploy-tools.sh`, `scripts/release-agents.sh` |
| 11 | `ui` | `scripts/release-ui.sh` (`--param SupervisorRuntimeArn=<supervisor runtime ARN>` turns the investigation API on) |
Per stack: run the unit tests, run `deploy.sh` (prints the change set; read replacements and IAM lines), execute, run the stack's live check script (`scripts/verify_*_live.py`), record the outcome in the change log of `DECISIONS.md`. Stop on a failed update and use RB-02.
## RB-02 Rollback (as built)
- A failed stack update rolls back by itself (the ECS services also use a deployment circuit breaker with rollback).
- A bad image: images are immutable and tagged by commit plus content hash. Redeploy the previous digest with `scripts/deploy.sh <stack> --yes --param <Name>Image=<previous digest>`; the last ten images stay in ECR.
- A bad template change: check out the previous commit of the template and run `scripts/deploy.sh <stack> --yes`.
- Never delete the Cognito pool to roll back identity: user ids would change.
## RB-03 Pause and resume
| Part | Pause | Resume | Saving |
|---|---|---|---|
| Workload and load generator | `scripts/pause.sh` | `scripts/resume.sh` | Fargate tasks |
| UI | `scripts/pause-ui.sh` | `scripts/resume-ui.sh` (waits for a healthy target, prints the status of `/api/session`) | about 0.24 USD per day (price UNVERIFIED) |
NAT, ALB, CloudFront and the interface endpoints keep running while paused; they are the fixed cost. Walked for the UI on 2026-12-12: pause took about one minute, resume brought the target to healthy and `/api/session` answered 401 (the BFF is up). Note: `/healthz` on the CloudFront name is answered by the ALB itself and returns 200 even when the UI is paused; use `/api/session` as the signal.
## RB-04 Rotate secrets (inventory)
| Secret | Where | Rotation note |
|---|---|---|
| Origin header secret | Secrets Manager `sre2/<env>/origin-secret` | The same value sits in the `edge`, `workload` and `ui` stacks (CloudFront header and ALB rules). Rotating needs all three deployed with the new value; expect a short window where the front door answers 404. Not rehearsed |
| Machine client secrets | Cognito clients (per tenant, eval, per agent) | Held in AgentCore Identity credential providers for the agents; a Cognito client secret cannot be changed in place |
| Workload tenant keys | Secrets Manager `sre2/<env>/workload-tenant-keys` | Rewritten by `scripts/seed_workload_keys.py` |
| UI test users | Secrets Manager `sre2/<env>/ui-test-users` | Created 2026-12-12 for the tenant-a gate; delete the users and the secret when the gate is done |
## RB-05 Add a tenant
Create the registry item (`tenants` table) with `scripts/seed_tenants.py` (idp name, group map, services, budgets), create the machine client in the `identity` stack, add the tenant's alarms in `observability`, add the tenant value to the allow-lists in the tenant-scoped role trust policies (`tools`, `agents`, `ui`: `aws:RequestTag/tenant`), seed workload keys, then run `scripts/verify_identity_live.py`. The trust-policy allow-lists are a hard-coded list of three tenants today; a fourth tenant needs those edits (a gap to close before onboarding anyone).
## RB-08 Budget breach
Read this first: the sre2 budget cannot see our spend. The account is shared with other projects, `usecase` is not an active cost-allocation tag in this linked account (`aws ce list-cost-allocation-tags` is denied), and the budget `sre2-<env>-total` filters on that tag, so it reports 0.0 USD actual. Its 50, 80 and 100 percent alerts therefore cannot fire. Use `scripts/cost_report.py` instead (below), and ask the account owner to activate the tag in the management account, or change the budget to a service or linked-account filter.
1. Run `scripts/cost_report.py`: it prices the deployed resources bottom-up and sums the usage recorded in the investigations table.
2. Stop the cheap-to-restart consumers first: `scripts/pause.sh`, `scripts/pause-ui.sh`, stop evaluation schedules.
3. Check the always-on set (NAT, interface endpoints, ALB, CloudFront, WAF, Fargate) against [cost-and-capacity.md](../design-and-architecture/cost-and-capacity.md).
4. Never delete data to save money without approval. Record the cause in the change log.
### Cost report (2026-12-13)
`scripts/cost_report.py` (read only, two Cost Explorer calls) priced 24 deployed items with the VERIFIED unit prices of `scripts/cost-model-calc.py`:
- Run rate **5.68 USD per day** (4.49 always-on: NAT, ALB, WAF, interface endpoints, KMS, secrets, alarms; 1.19 pausable: five Fargate tasks), about 173 USD per month. This matches the 3 to 6 USD per day you observed.
- Resources to date about **38 USD**, about 2.5 percent of the 1,500 USD budget. The investigations table holds 13 records with no recorded cost, so no model spend is added.
- Not estimated: CloudWatch ingest, NAT and CloudFront transfer, WAF and CloudFront requests, Bedrock tokens outside recorded investigations (tests, spikes, chat), Lambda, DynamoDB, AgentCore usage, Cognito users. Interface endpoint and WAF rates are UNVERIFIED.
- Account gross cost for 2026-12-01 to 2026-12-13 is 427 USD across all projects (credits bring the net to about zero). It cannot be split by project.
- Pausing everything pausable saves about 1.19 USD per day; the fixed set (4.49 per day) keeps running. If idle for weeks, the largest lever is the NAT gateway (1.20 per day) and the eight interface endpoints (about 1.9 per day), which only a teardown or a network stack change removes.

## RB-11 Teardown
`scripts/teardown.sh` prints the plan (dry run by default). `--execute` asks for the stack name before each deletion and refuses stacks without the tag `usecase=sre-v2`. Order: ui, ui-registry, trigger, agents, tools, faults, observability, workload, registry, edge, identity, guardrails, data, network, foundation. Before executing: export `evals/` results and baselines, empty buckets with objects only with the user's approval, and expect `data` to keep tables and buckets that carry a retain policy (deletion protection must be switched off by hand first). Dry run walked 2026-12-12; nothing was deleted.
## RB-16 UI unavailable or sign-in failing
1. `curl -s -o /dev/null -w '%{http_code}' https://<ui-domain>/api/session`: 401 means the BFF answers; 502 or 503 means no healthy target; 403 means the WAF blocked the request.
2. Target health: `aws elbv2 describe-target-health --target-group-arn <UiTargetGroupArn from the ui stack outputs>`. Task logs: log group `/sre2/<env>/ui` (JSON lines: request id, tenant, user hash, route, status; no bodies).
3. Sign-in loop or "Sign-in failed": the Cognito UI client callback URL must equal `https://<ui-domain>/auth/callback` exactly (identity stack parameter `UiCallbackUrls`); a request id on the failure page finds the log line.
4. A suspended or unknown tenant gets no session by design (HTTP 401 after sign-in, failure page at the callback).
5. Roll back an image with RB-02. Pause with `scripts/pause-ui.sh`.
6. Verify afterwards with `scripts/attack_ui_live.py` (44 unauthenticated checks, all passing on 2026-12-12).
## Release checks (Day 14 groundwork)
- `scripts/verify.sh [--stage unit|templates|all] [--keep-going]`: runs every unit suite (UI, evals, pre-token, interceptor, ledger, faults, tool Lambda, workload shared module), the contract examples, the documentation checker and cfn-lint over `infra/*.yaml`. Result on 2026-12-12: 11 suites pass, 1 skipped (`agents/common` needs `langgraph`; its tests run in the agent image build), 0 failures. A suite that cannot import its packages is reported SKIP with the reason.
- `scripts/release_manifest.py`: writes `release/manifest-<time>.json` with the git commit and dirty flag, each stack's status, whether the deployed template text equals `infra/<stack>.yaml`, non-secret parameters, image digests, CloudFormation drift status, and the verify log. Exit 1 on drift, a template that differs from the deployed one, or an image that is not pinned by digest.
- First manifest (2026-12-12): 14 stacks, every template equals its deployed template, every image pinned by digest, three stacks report drift:
  - `foundation`: the alarm topic has **no subscription**. The email subscription from the template is gone (an unconfirmed email subscription is deleted after a short time), so budget and alarm emails are not delivered. Fix: redeploy `foundation` and click the confirmation link in the email.
  - `faults`: the injector log group has 30 days of retention, the template says 90 (the log governor sets 30). Decide which one is right and align the template.
  - `network`: the DNS query log destination differs only by a trailing `:*` (cosmetic; CloudFormation compares the ARN text).
- The working tree was dirty (uncommitted work from several sessions); commit before the release manifest that counts.

## Posture review (2026-12-12)
`scripts/review_posture.py` (read only) found 66 passes, 0 failures and 12 warnings:
- Every sre2 stack carries the `usecase` and `env` tags; every sre2 role carries the permission boundary; Access Analyzer policy validation of all inline role policies returned no error or security warning; the account's unused-access analyzer has 64 active findings, none on sre2 resources.
- All buckets block public access, are encrypted and deny non-TLS; every KMS key rotates; no tagged security group admits the internet; the load balancer is internal; ECR repositories scan on push with immutable tags; every log group has a retention period.
- Warnings: point-in-time recovery is off on the DynamoDB tables (accepted in dev for cost; see RB-02), the three workload tables (`orders`, `stock`, `workload-flags`) have no deletion protection, and the AWS Config recorder is not running, so Config rules are not evaluated (turning it on adds a per-item charge; decide before the Day 13 gate).
