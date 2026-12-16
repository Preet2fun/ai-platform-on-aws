---
runbook_id: RB-W-01
version: 1
title: Storefront latency high
services: storefront, inventory
tags: latency, p99, slow, checkout, deploy, regression
tenant_scope: shared
owner: platform-sre
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Storefront latency high

## Symptoms
Storefront p99 latency above its alarm threshold for one or more tenants. Requests still succeed, but slowly. The checkout route is usually the most sensitive because it does the most work per request.

## Triage
1. Compare storefront latency by route. A rise limited to one route points at code or configuration on that route; a rise on every route points at shared resources.
2. Compare storefront latency with inventory latency for the same tenant and window. If inventory latency rose first or by a similar amount, the dependency is the likely source; see RB-W-02.
3. Check storefront CPU and memory. Saturated CPU with rising latency on every route points at resource pressure or a noisy neighbor; see RB-W-05.
4. Check recent changes for storefront: deploys, configuration, scaling. A step change that starts a few minutes after a deploy, with flat dependency latency and flat CPU, points at the deployed revision.
5. In sampled traces, compare where the time is spent: inside storefront spans or inside the inventory or database spans.

## Likely causes and evidence
- New revision with added work on a code path: deploy shortly before the step change, time inside storefront spans, dependencies flat.
- Slow dependency: inventory latency up, time inside inventory spans, upstream timeout log lines.
- Resource pressure: CPU near the limit, latency up on all routes for all tenants.

## Proposed actions (require human approval)
- Roll back the storefront service to the previous task definition revision if a deploy correlates.
- If a dependency is slow, follow RB-W-02 instead of changing the storefront.
