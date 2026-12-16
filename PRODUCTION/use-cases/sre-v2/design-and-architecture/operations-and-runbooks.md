# 06 Runbooks outline

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [01-architecture.md](01-architecture.md); [02-threat-model.md](02-threat-model.md); [04-cost-model.md](04-cost-model.md); [../scripts/README.md](../scripts/README.md)

Outline only. Each runbook is written in full in the task named in the last column, after the stack it operates exists. Rules for all runbooks: every command prints the account id and region first; changes go through change sets or scripted idempotent calls; anything that deletes or changes IAM, network or identity needs the user's explicit approval (steering rule); results are logged to `docs/runbook-log/` (created in Task 3) with date and operator.

| # | Runbook | Written in |
|---|---|---|
| RB-01 | Deploy order | Task 3, extended each task |
| RB-02 | Rollback | Task 3 |
| RB-03 | Pause and resume | Task 3, tested in Task 4 |
| RB-04 | Rotate secrets | Task 5 |
| RB-05 | Add a tenant | Task 5, again in Task 13 |
| RB-06 | Add an identity provider | Task 5, Task 13 |
| RB-07 | Incident for the platform itself | Task 11 |
| RB-08 | Budget breach | Task 3 (alarms), Task 8 (caps) |
| RB-09 | Stalled investigation | Task 8 |
| RB-10 | Tenant leak suspected | Task 6, Task 11 |
| RB-11 | Teardown | Task 12 |

## RB-01 Deploy order

Purpose: bring the environment up from nothing, and know what depends on what.

| Order | Stack | Depends on | Notes and verification |
|---|---|---|---|
| 1 | `foundation` | none | KMS CMK and key policy (CloudWatch Logs, DynamoDB, S3, Secrets Manager), AWS Budgets, SNS alert topic, log retention defaults, ECR repositories. Verify: budget alarm test, key policy lint |
| 2 | `network` | 1 | VPC, subnets, route tables, gateway endpoints, NAT (pausable). Verify X-NET-01 |
| 3 | `data` | 1 | DynamoDB tables, S3 buckets (data, groundtruth, artifacts), registry seeded by the add-tenant script. Verify: bucket policy denies agent roles on groundtruth |
| 4 | `observability-base` | 1, 3 | Log governor Lambda and its EventBridge rule (**before any AgentCore resource**, so auto-created log groups are governed), data protection policy |
| 5 | `identity` | 3 | Cognito pool, pre-token Lambda, clients, IdPs (native; Okta when supplied). Verify X-ID-01, X-ID-08 |
| 6 | `workload` | 2, 3, 4 | ECS cluster, services at desired count 0 first, SSM parameters, queue. Verify unit tests, then scale up |
| 7 | `edge` | 2, 5, 6 | Route 53 zone and records, ACM certificate (needs the registered domain), ALB, listener rules with Cognito auth. Verify X-EDGE-01 |
| 8 | `tools` | 3, 4, 5 | Tools Lambda, interceptor, Gateway, Policy engine and policies, Guardrail. Verify X-GW-*, X-ID-04 |
| 9 | `agents` | 4, 5, 8 | Runtimes, Memory. Images built by `build-push.sh` first. Verify X-A2A-01, one manual invoke |
| 10 | `trigger` | 3, 5, 9 | Alarm rule, trigger Lambda, sweep schedule, alarms per tenant. Verify X-REL-04 to X-REL-06 |
| 11 | `ui` | 5, 7, 9 | BFF service and static UI. Verify X-ISO-04, X-EDGE-05 |
| 12 | `evals` | 3, 8, 9 | Judge Lambda, evaluation role, online config. Verify one smoke run |
| 13 | `faults` | 6, 3 | Fault injector Lambda and role. Verify X-IAM-03, one non-live dry run |

Procedure outline per stack: (1) `verify.sh --stage unit`; (2) `deploy.sh <stack> --changeset`; (3) review the change set for replacements, IAM and network changes; (4) user approval for new infrastructure (plan section 14); (5) execute; (6) run the stack's tests; (7) record outputs and cost note. Failure: stop, do not retry blindly, go to RB-02.

## RB-02 Rollback

- CloudFormation: cancel an in-progress update; roll back to the last good template by redeploying the previous git tag with `deploy.sh --stack <name> --ref <tag>`; stacks that failed on create are deleted only after listing their resources and user approval.
- Agents: runtimes are versioned; roll back by pointing the endpoint at the previous version and re-run the smoke replay. Keep the last two image tags in ECR.
- Prompt or model change: revert the commit, run the smoke set against the stored baseline.
- Data: DynamoDB tables have no point-in-time recovery in dev (cost); schema changes are additive only. S3 versioning allows object restore.
- Never roll back identity (pool, pre-token Lambda) by deleting the pool: users and sub values would change. Roll back the Lambda version and the registry item only.

## RB-03 Pause and resume

- `pause.sh`: scale all Fargate services to 0, stop the load generator schedule, disable the game-day schedule, delete the ALB and NAT gateway after printing what will be deleted and asking for typed confirmation, release the public IPv4 addresses, keep everything else. Records state (desired counts, ALB attributes, listener rules) in a state file in S3 `artifacts` so resume recreates identical resources.
- Alarms: while paused, alarms evaluate with missing data treated as not breaching; confirm the setting in `observability` stack or the trigger will fire on missing data.
- `resume.sh`: recreate NAT and ALB, update Route 53 aliases, scale services to recorded counts, wait for health, run a tenant smoke test, re-enable schedules.
- Expected saving: about 0.17 USD per hour paused ([04-cost-model.md](04-cost-model.md) section 6). Verify after the first pause with Cost Explorer.
- Open: whether ACM certificate validation records and the hosted zone remain (yes, they are not billed per hour beyond the zone).

## RB-04 Rotate secrets

- Inventory: per-tenant M2M client secrets, Okta client secret, any ALB client secret. SAML uses metadata and signing certificates, not a shared secret (rotate by metadata refresh when Entra rotates).
- Cognito client secrets cannot be changed in place for an existing client; rotation means creating a new secret on a new client or using the app client secret rotation feature where available (UNVERIFIED; check in Task 5) and updating the authorizer `AllowedClients` and the Secrets Manager value in a window where both work.
- Automatic: a rotation Lambda with Secrets Manager rotation schedule, 90 days (decision for Task 5). Manual trigger and verification step: request a token with the new secret, run X-ID-04.
- After rotation: revoke the previous client, confirm `Sre2/Platform` token request error metric stays zero for 15 minutes.

## RB-05 Add a tenant

Scripted (`scripts/tenant-add.sh` planned, Task 5): (1) pick tenant id (pattern in common schema); (2) create registry item (idp, services, log groups, alarm prefix, budgets); (3) create the per-tenant M2M client and secret, add to authorizer allowed clients; (4) create per-tenant SSM config namespace; (5) create alarms; (6) create log data protection if needed; (7) seed runbooks to S3; (8) smoke test: login, claim, one on-demand investigation; (9) record in the runbook log. **No console steps.** Test MAN-03 verifies this.

## RB-06 Add an identity provider

OIDC (Okta): create the provider with issuer, client id and secret in Secrets Manager; attribute mapping; add the IdP name to the registry item; enable the IdP on the UI client; run X-ID-01 with a real user. SAML (Entra): import metadata, map attributes (`email`, `name`, group claim), set the audience and ACS URL, add to the registry, test with a real Entra user. Never let the IdP provide the tenant claim itself: the pre-token Lambda maps from the IdP name. Hold a rollback: disable the IdP on the client without deleting it.

## RB-07 Incident for the platform itself

Triggers: platform alarms (stalled investigations, trigger Lambda errors, pre-token errors, guardrail spike, Gateway denies spike). Steps: (1) identify scope: one tenant or all; (2) check the status table for the failing component order (identity, edge, tools, agents); (3) use the platform dashboard and Logs Insights saved queries; (4) mitigations by component, e.g. disable the alarm rule target to stop new investigations, scale the BFF, switch to read-only UI banner; (5) communicate (the user is the only consumer); (6) after-action note and a regression case in the `regression` dataset when an agent behavior was involved ([03-evaluation-plan.md](03-evaluation-plan.md)). The platform's own agents are not used to investigate the platform.

## RB-08 Budget breach

Trigger: Budget alert at 50, 80 or 100 percent, forecast alert, daily token cap alarm. Steps: (1) read spend by tag `usecase` and `component`; (2) check the investigations table for runs per tenant in the last 24 hours and the `InvestigationsRejected` metric; (3) identify the cost source (alarm storm, evaluation run, left-running infrastructure); (4) actions in order: disable the alarm-to-trigger rule, run `pause.sh`, lower per-tenant caps, stop evaluation schedules; (5) never delete data to save money without approval; (6) record the cause and update [04-cost-model.md](04-cost-model.md) assumptions.

## RB-09 Stalled investigation

Trigger: stalled-investigation alarm (a record `running` longer than wall clock plus grace). Steps: (1) the sweep has already marked it `timed_out` with reason `stalled`; confirm; (2) find the last checkpoint and span to locate the hop; (3) inspect the runtime session (stop it with `StopRuntimeSession` if still alive); (4) release the concurrency slot if the guard counter did not (script repairs counters); (5) if the cause is a code path, add a case to `regression`; (6) if repeated, open the circuit by disabling the alarm rule target. Verification: X-REL-01 passes after the fix.

## RB-10 Tenant leak suspected

Trigger: `LeakCount` or `TenantFilterViolation` metric above zero, a user report, or an evaluation hard-gate failure. Steps (stop first, investigate second): (1) disable on-demand and alarm triggers (feature flag in the registry or the rule target); (2) preserve evidence: the investigation record, tool-call audit rows by `query_id`, policy decision logs, traces (copy to a restricted S3 prefix); (3) identify the path: interceptor, Cedar, tools Lambda, memory, BFF, or model output; (4) contain: suspend the affected tenants in the registry, rotate machine secrets if tokens are suspected; (5) tell the affected tenants' owner (the user) with the data scope; (6) fix, add `redteam` cases, re-run X-ISO-* and the full red-team dataset; (7) re-enable gradually, one tenant at a time. Record in the residual-risk register ([02-threat-model.md](02-threat-model.md) section 7) and review R-01.

## RB-11 Teardown

`teardown.sh` is the reverse of RB-01 with typed confirmation per stack, tag check `usecase=sre-v2`, a final export of evaluation results and baselines to a local archive, and listing of retained resources (KMS keys have a deletion window; hosted zone and domain are retained unless the user says otherwise).
