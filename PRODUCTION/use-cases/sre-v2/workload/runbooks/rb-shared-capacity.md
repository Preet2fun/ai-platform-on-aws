---
runbook_id: RB-W-05
version: 1
title: Shared storefront CPU saturation and noisy neighbors
services: storefront
tags: cpu, saturation, noisy neighbor, compute, load, capacity
tenant_scope: shared
owner: platform-sre
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Shared storefront CPU saturation and noisy neighbors

## Symptoms
Storefront CPU near its limit, latency rising on every route for every tenant, no deploy and at first no errors.

## Triage
1. Confirm that latency is up on all routes, including the cheap catalog route; that rules out a single slow code path.
2. Look at your own tenant's request volume by route. If your traffic is normal, another workload on the shared service is the likely source; the platform cannot show you other tenants' traffic.
3. Check for heavy compute requests (the compute route) in your own traffic.
4. Check recent deploys and scaling changes to rule them out.

## Likely causes and evidence
- Noisy neighbor: shared CPU saturated, your own volume normal, no change recorded.
- Organic growth: your own volume and other routes rising together.

## Proposed actions (require human approval)
- Ask the platform team to apply a per-tenant rate limit to the heavy route or to scale the storefront.
