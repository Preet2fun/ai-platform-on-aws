# evals/: Evaluation system: datasets, replay runner, live campaigns, evaluators, judge, baselines

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../DESIGN-PLAN.md) section 13

**Purpose.** Evaluation system: datasets, replay runner, live campaigns, evaluators, judge, baselines.

**Filled by.** Task 10 (evaluation system); fault injector in Task 8; AgentCore Evaluations configuration in Task 10.

**Will contain.** Runner, evaluators E1 to E20, judge Lambda code, dataset authoring tools. Datasets themselves live in S3, not here (small seed files for tests may live here). Design: [../docs/03-evaluation-plan.md](../docs/03-evaluation-plan.md). Starting point: `../_from-v1/evals/`.

Tests: evaluator unit tests, a deliberately failing gate demonstration.

Status of this folder: scaffold only, no implementation.
