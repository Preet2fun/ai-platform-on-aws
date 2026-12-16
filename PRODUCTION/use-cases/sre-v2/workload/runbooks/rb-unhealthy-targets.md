---
runbook_id: RB-W-06
version: 1
title: Storefront targets unhealthy at the load balancer
services: storefront
tags: unhealthy, health check, target group, load balancer, 503, replacement
tenant_scope: shared
owner: platform-sre
reviewed_at: 2026-12-08
updated_at: 2026-12-08
---
# Storefront targets unhealthy at the load balancer

## Symptoms
The load balancer reports unhealthy storefront targets. ECS keeps replacing tasks that fail the load balancer health check. Application error rates inside the service stay flat; short bursts of load balancer errors appear while tasks are replaced.

## Triage
1. Check target health and its reason. A health check returning 404 means the check path does not exist in the application.
2. Check recent infrastructure changes to the target group (health check path, port, matcher).
3. Check whether the application itself is healthy: its own request logs and metrics should be normal.
4. Check service events for repeated task replacement after failed health checks.

## Likely causes and evidence
- Health check misconfiguration: target group change recorded, health check returns 404, application healthy.
- Application not starting: tasks stopping with errors, application logs show startup failures.

## Proposed actions (require human approval)
- Restore the previous health check settings of the target group.
