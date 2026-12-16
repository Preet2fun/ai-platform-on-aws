# infra/: Infrastructure as code (CloudFormation)

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN (archived)](../archive/DESIGN-PLAN.md) section 13

**Purpose.** Infrastructure as code (CloudFormation).

**Filled by.** Task 3 (foundation, network, data, observability-base), then each task adds its stack: identity (5), workload and edge (4), tools (6), agents (7), trigger (8), ui (9), evals (10).

**Will contain.** One template per stack, named `NN-<stack>.yaml`, with parameters in `params/<env>/<stack>.json` that contain no account ids (placeholders resolved by `deploy.sh`). Stack list and deploy order: [../docs/06-runbooks-outline.md](../design-and-architecture/operations-and-runbooks.md) RB-01. Starting points are in `../_from-v1/infra/`; see [../docs/08-v1-reuse-map.md](../design-and-architecture/v1-reuse-map.md) section 5.

Tests: `cfn-lint`, change-set review, IAM validation (X-IAM-01), tag audit.

Status of this folder: scaffold only, no implementation.
