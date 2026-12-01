# workload/: The pooled demo app (storefront, inventory, orders-worker, load generator) and its instrumentation

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../DESIGN-PLAN.md) section 13

**Purpose.** The pooled demo app (storefront, inventory, orders-worker, load generator) and its instrumentation.

**Filled by.** Task 4 (workload and ALB HTTPS), fault flags read by services in Task 8.

**Will contain.** Service source, Dockerfiles (ARM64), OpenTelemetry and Application Signals setup, structured logging with `tenant_id`, per-tenant metrics, the load generator. Design: [../docs/01-architecture.md](../docs/01-architecture.md) components C2 to C8; faults: [../docs/07-fault-catalog.md](../docs/07-fault-catalog.md).

Tests: unit tests; per-tenant telemetry smoke test (metrics, logs, traces appear with the right tenant).

Status of this folder: scaffold only, no implementation.
