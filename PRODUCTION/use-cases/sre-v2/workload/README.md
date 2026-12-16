# workload/: the monitored shop
Status: Draft v1.0 (as built) | Date: 2026-12-16 | Depends on: [../design-and-architecture/workload-and-fault-injection.md](../design-and-architecture/workload-and-fault-injection.md)
A small multi-tenant shop on ECS Fargate that produces the real logs, metrics and traces the agents investigate. No synthetic telemetry.
| Folder | Contents |
|---|---|
| `app/` | `common.py` (tenant resolution, structured logs, tracing, metrics) shared by `storefront.py`, `inventory.py`, `worker.py` and `loadgen.py` |
| `storefront/`, `inventory/`, `worker/`, `loadgen/` | One Dockerfile and requirements per service; each image has a test stage |
| `tests/` | Tests of the shared module |
| `runbooks/` | Knowledge articles (ids `RB-W-nn`) that the agents' runbooks tool reads. They are not the operations runbooks in `docs/` |
Build and deploy with `scripts/release-workload.sh`; pause with `scripts/pause.sh`. Faults are injected by the fault injector (`tools/faults`), never by editing the shop.
