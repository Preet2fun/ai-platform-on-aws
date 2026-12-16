# tools/: Gateway tool backends: tools Lambda, request interceptor, Cedar policies, pre-token Lambda

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN (archived)](../archive/DESIGN-PLAN.md) section 13

**Purpose.** Gateway tool backends: tools Lambda, request interceptor, Cedar policies, pre-token Lambda.

**Filled by.** Task 6 (tool layer); pre-token Lambda in Task 5 (identity); change ledger writer and log governor in Task 3 and 6.

**Will contain.** Handlers, fixed query templates, allow-lists, Cedar policy files, tests. Contracts: [../docs/05-contracts.md](../design-and-architecture/contracts.md). Starting point: `../_from-v1/tools/lambda/` (event parsing only).

Tests: contract tests (including every invalid example), cross-tenant denial tests X-GW-*, X-ISO-*.

Status of this folder: scaffold only, no implementation.
