---
runbook_id: RB-W-04
version: 1
title: Orders queue backlog and worker problems
services: worker
tags: queue, backlog, sqs, age, worker, memory, oom, restart
tenant_scope: shared
owner: platform-sre
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Orders queue backlog and worker problems

## Symptoms
The age of the oldest message in the orders queue grows, orders wait longer before processing, and the storefront itself stays healthy.

## Triage
1. Check whether the worker is running at all: task count, recent scaling changes and service events.
2. If tasks are running, check worker memory and recent stopped tasks. A stop with exit code 137 and an out-of-memory reason, after memory climbed steadily, indicates a leak or an undersized task.
3. Check processing duration. Long processing per order with low CPU points at a slow downstream call or an added delay.
4. Compare the producer side: if storefront checkout volume is normal, the backlog comes from the consumer, not from extra load.

## Likely causes and evidence
- Worker scaled to zero or not running: task count 0, scaling change recorded, queue age rising linearly.
- Memory leak: memory climbing linearly, out-of-memory stops, tasks replaced, backlog during restarts.
- Slow processing: processing time per order high, no change in volume.

## Proposed actions (require human approval)
- Restore the worker desired count if it was reduced.
- For memory growth, roll back the last worker change or raise the memory limit temporarily, and open a defect.
