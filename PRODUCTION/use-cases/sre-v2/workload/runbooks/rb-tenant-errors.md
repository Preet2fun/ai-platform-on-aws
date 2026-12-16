---
runbook_id: RB-W-03
version: 1
title: Storefront errors for a single tenant
services: storefront
tags: errors, 5xx, tenant, configuration, timeout, missing resource
tenant_scope: shared
owner: platform-sre
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Storefront errors for a single tenant

## Symptoms
The storefront error rate rises for one tenant while other tenants and the shared service metrics stay normal.

## Triage
1. Confirm the scope: only your tenant's error rate is elevated. Shared CPU, memory and target health are normal.
2. Group error log lines by error code and message. Typical codes: CheckoutTimeout (the configured checkout time budget was exceeded), MissingTenantResource (a tenant setting points at something that does not exist), UpstreamTimeout (dependency).
3. Check configuration changes for your tenant. The tenant settings are checkout_timeout_ms and catalog_name. A change shortly before the errors started is strong evidence.
4. Successful requests with normal latency while some fail suggests a per-tenant setting rather than a capacity problem.

## Likely causes and evidence
- Checkout time budget set too low: CheckoutTimeout errors citing the configured value, configuration change recorded.
- Tenant setting pointing at a missing resource: MissingTenantResource errors, possibly with or without a configuration change.

## Proposed actions (require human approval)
- Restore the previous value of the changed tenant setting.
- If no change is recorded, escalate to the storefront owners with the error samples.
