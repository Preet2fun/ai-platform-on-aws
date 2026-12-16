# ADR-0007: Scripted deploys, no CI/CD pipeline for now

Status: Accepted (baseline v0.1, decision D7) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
The user chose no CI/CD for now. Quality gates still have to run reliably and repeatably.

## Decision
`scripts/deploy.sh`, `verify.sh`, `pause.sh`, `resume.sh`, `teardown.sh`, `build-push.sh` (planned, see [scripts/README.md](../../scripts/README.md)). Gates are plain scripts with non-zero exit codes so a pipeline can call them later without change. `deploy.sh` always creates a CloudFormation change set and requires explicit confirmation to execute it.

## Consequences
No pipeline cost or maintenance. Risk: gates depend on the operator running them; mitigated by deploy.sh refusing to run when the last successful verify.sh result is older than the last commit of the component (design intent, built in Task 3 and Task 10).

## Alternatives considered
- CodePipeline or GitHub Actions: deferred by the user.

## References
- DESIGN-PLAN section 1 D7
- https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/using-cfn-updating-stacks-changesets.html
