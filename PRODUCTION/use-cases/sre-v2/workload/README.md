# workload/: The pooled demo app (storefront, inventory, orders-worker, load generator) and its instrumentation

Status: Draft v0.1 | Date: 2026-11-27 | Depends on: [DESIGN-PLAN (archived)](../archive/DESIGN-PLAN.md) section 13

**Purpose.** The pooled demo app (storefront, inventory, orders-worker, load generator) and its instrumentation.

**Filled by.** Task 4 (workload and ALB HTTPS), fault flags read by services in Task 8.

**Will contain.** Service source, Dockerfiles (ARM64), OpenTelemetry and Application Signals setup, structured logging with `tenant_id`, per-tenant metrics, the load generator. Design: [../docs/01-architecture.md](../design-and-architecture/system-architecture.md) components C2 to C8; faults: [../docs/07-fault-catalog.md](../design-and-architecture/workload-and-fault-injection.md).

Tests: unit tests; per-tenant telemetry smoke test (metrics, logs, traces appear with the right tenant).

Status of this folder: scaffold only, no implementation.
