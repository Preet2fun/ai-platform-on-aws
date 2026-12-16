# scripts/: operator scripts (planned, not implemented)

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN (archived)](../archive/DESIGN-PLAN.md) section 13; [../docs/adr/ADR-0007-scripted-deploys-no-cicd.md](../docs/DECISIONS.md)

No script exists yet. This file records intended behavior so the implementing task does not have to rediscover it. All scripts are `bash` with `set -euo pipefail`, a `--dry-run` flag, no secrets on the command line, and exit codes usable by a future pipeline.

**Common safety checks (every script).**
1. Print the AWS account id, region and profile first; stop unless they equal the values in `scripts/env.sh` (not committed, created from `env.example.sh`).
2. Refuse to run when the stack `env` is not the one named on the command line.
3. Anything that creates, replaces or deletes infrastructure, IAM, network or identity needs a typed confirmation and, for new infrastructure, the user's approval recorded in the runbook log.
4. Never print secret values. Log commands and results to `docs/runbook-log/`.
5. Resource selection by name prefix `sre2-<env>-` **and** tag `usecase=sre-v2`; never by wildcard alone.

| Script | Intended behavior | Safety checks specific to it | Built in |
|---|---|---|---|
| `deploy.sh <stack> [--env dev] [--ref <git ref>]` | Package templates and Lambda code to the artifacts bucket, create a CloudFormation change set, print a summary of replacements and IAM or network changes, wait for confirmation, execute, run the stack's post-deploy tests | Always a change set, never direct update; refuses when `verify.sh --stage unit` has not passed on the same commit; refuses to run stack N before its dependencies in [RB-01](../design-and-architecture/operations-and-runbooks.md); shows estimated hourly cost delta for stacks with always-on resources | Task 3 |
| `verify.sh [--stage S] [--accept-baseline] [--bundle "reason"]` (S is unit, smoke, full or live) | Static checks, contract tests, policy tests, evaluation stages and baseline gate exactly as in [evaluation-and-quality.md](../design-and-architecture/evaluation-and-quality.md) section 8 | Evaluation budget check before any model call; hard gates cannot be bypassed; `--accept-baseline` is interactive and logged | Task 3 (unit stage), Task 10 (all stages) |
| `pause.sh [--status]` | Scale Fargate to 0, stop schedules, delete ALB and NAT after saving their configuration to the artifacts bucket, release addresses; `--status` shows what is running and the hourly cost | Typed confirmation; lists every resource to delete; refuses if an investigation is `running`; leaves data stores, KMS, Cognito, alarms untouched | Task 3 (skeleton), Task 4 (tested) |
| `resume.sh` | Recreate NAT and ALB from saved configuration, re-point Route 53, scale services, wait for health, tenant smoke test, re-enable schedules | Refuses if the saved state file is missing; confirms estimated hourly cost; prints new ALB DNS name | Task 3 (skeleton), Task 4 |
| `teardown.sh [--stack <name> or --all]` | Delete stacks in reverse deploy order, after exporting evaluation results and baselines | Typed confirmation per stack; tag and prefix match; lists retained resources (KMS keys with deletion window, hosted zone, domain); never deletes S3 buckets with objects without a second confirmation; never touches v1 or RAG stacks | Task 12 (skeleton in Task 3) |
| `build-push.sh <target> [--tag <git sha>]` (target is an agent name, workload, bff or all) | `docker buildx build --platform linux/arm64`, scan, push to the ECR repository for that component, print the image digest for the stack parameter | Account id from STS (not hard-coded, closes the v1 gap); refuses to push when the working tree is dirty unless `--allow-dirty`; tags by commit; never pushes `latest` | Task 3 (skeleton), Task 4 and 7 |

Planned helper scripts (not requested in Task 1, listed so they are not forgotten): `tenant-add.sh` (Task 5, RB-05), `faults.sh inject|recover-all|status` (Task 8, [fault catalog](../design-and-architecture/workload-and-fault-injection.md)), `capture.sh` (Task 10, replay capture), `env.example.sh` (Task 3).
