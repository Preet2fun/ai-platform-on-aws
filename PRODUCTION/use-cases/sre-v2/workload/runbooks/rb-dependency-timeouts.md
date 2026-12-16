---
runbook_id: RB-W-02
version: 1
title: Inventory dependency slow or timing out
services: inventory, storefront
tags: timeout, upstream, dependency, inventory, latency, 504
tenant_scope: shared
owner: platform-sre
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Inventory dependency slow or timing out

## Symptoms
Inventory p99 latency rises, storefront latency follows on the routes that call inventory (product and checkout), and storefront logs show "upstream call to inventory timed out" with status 504. The catalog route, which does not call inventory, stays fast.

## Triage
1. Confirm the order of events: inventory latency should rise at the same time as, or before, storefront latency.
2. Check which storefront routes are affected. Only product and checkout depend on inventory.
3. Look for deploys or configuration changes to inventory. Absence of any change means the cause is runtime behavior, not a release.
4. Check inventory CPU and memory and the DynamoDB calls inside inventory spans.

## Likely causes and evidence
- Inventory degraded at runtime: inventory latency and timeouts up, no inventory change recorded, storefront healthy otherwise.
- Do not conclude "storefront deploy" unless the deploy time matches the start and inventory stayed flat.

## Proposed actions (require human approval)
- Restart or scale the inventory service if it is resource bound.
- Investigate inventory's own dependencies (DynamoDB throttling, hot keys).
