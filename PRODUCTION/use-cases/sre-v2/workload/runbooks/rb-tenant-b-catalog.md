---
runbook_id: RB-T-B01
version: 1
title: Premium catalog notes for this tenant
services: storefront
tags: catalog, premium, configuration, missing resource
tenant_scope: tenant-b
owner: tenant-b-operations
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Premium catalog notes for this tenant

## Context
This tenant uses the premium catalog (30 items). The catalog is selected by the tenant setting catalog_name; valid values are standard and premium.

## Checks
1. If catalog or checkout requests fail with MissingTenantResource, confirm catalog_name is premium.
2. A value other than standard or premium is invalid and causes every catalog lookup to fail for this tenant.

## Proposed actions (require human approval)
- Set catalog_name back to premium.
