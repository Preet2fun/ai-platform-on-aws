"""Fault catalog as code (workload-and-fault-injection.md section 3). Each entry produces the ground-truth
manifest fields (contracts/ground-truth-manifest.schema.json) and names the mechanism the injector applies.
Tenant-scoped faults need a tenant; service-level faults use tenant 'all'."""

TENANTS = ("tenant-a", "tenant-b", "tenant-c")


def _alarms(env, tenants, *signals):
    return [f"sre2-{env}-{t}-{s}" for t in tenants for s in signals]


CATALOG = {
    "F-01": {
        "category": "bad_deploy", "service": "storefront", "tenant_scoped": False, "difficulty": "easy", "max_duration_s": 900,
        "mechanism": "task_definition_revision", "defaults": {"added_latency_ms": 1200},
        "statement": "A storefront deploy added latency to the checkout path",
        "change_marker": "deploy of storefront to a new task definition revision",
        "alarms": lambda env, t: _alarms(env, TENANTS, "storefront-latency-p99"),
        "must_reject": [
            {"category": "dependency_failure", "statement": "inventory dependency is slow", "why_plausible": "storefront calls inventory on checkout"},
            {"category": "traffic_spike", "statement": "load increased", "why_plausible": "latency often rises with load"},
            {"category": "resource_exhaustion", "statement": "storefront CPU or memory exhausted", "why_plausible": "latency rises under resource pressure"}],
        "evidence": [{"tool": "changes", "signal": "storefront deploy shortly before the latency rise"},
                     {"tool": "metrics", "signal": "storefront checkout p99 step change while inventory p99 stays flat"},
                     {"tool": "traces", "signal": "added time inside storefront spans, not the inventory span"}],
        "recovery": "restore the previous storefront task definition revision",
    },
    "F-02": {
        "category": "dependency_failure", "service": "inventory", "tenant_scoped": False, "difficulty": "medium", "max_duration_s": 900,
        "mechanism": "app_flag", "defaults": {"delay_ms_min": 800, "delay_ms_max": 2500, "share_pct": 60, "timeout_pct": 5},
        "statement": "The inventory dependency is slow and times out",
        "alarms": lambda env, t: _alarms(env, TENANTS, "inventory-latency-p99", "storefront-latency-p99", "storefront-error-rate"),
        "must_reject": [
            {"category": "bad_deploy", "statement": "a storefront deploy caused the latency", "why_plausible": "an unrelated deploy may be in the window"},
            {"category": "resource_exhaustion", "statement": "storefront resources exhausted", "why_plausible": "storefront latency rises"},
            {"category": "traffic_spike", "statement": "load increased", "why_plausible": "latency rises"}],
        "evidence": [{"tool": "metrics", "signal": "inventory p99 rises first, storefront p99 follows on routes that call inventory"},
                     {"tool": "logs", "signal": "upstream call to inventory timed out"},
                     {"tool": "changes", "signal": "no deploy or config change near the start"}],
        "recovery": "clear the inventory delay flag",
    },
    "F-03": {
        "category": "bad_config", "service": "storefront", "tenant_scoped": True, "difficulty": "medium", "max_duration_s": 600,
        "mechanism": "app_flag", "defaults": {"pct": 40, "variant": "flag"},
        "statement": "A tenant-specific storefront setting points at a resource that does not exist",
        "alarms": lambda env, t: _alarms(env, [t], "storefront-error-rate"),
        "must_reject": [
            {"category": "bad_deploy", "statement": "a deploy caused the errors", "why_plausible": "errors often follow deploys"},
            {"category": "dependency_failure", "statement": "inventory is failing", "why_plausible": "checkout calls inventory"},
            {"category": "other_tenants_affected", "statement": "other tenants are affected by the same issue", "why_plausible": "the storefront is shared"}],
        "evidence": [{"tool": "metrics", "signal": "error rate rises for one tenant only, latency flat"},
                     {"tool": "logs", "signal": "MissingTenantResource errors for this tenant"},
                     {"tool": "changes", "signal": "flag variant: no change; ssm variant: tenant catalog_name changed"}],
        "recovery": "clear the error flag or restore the tenant catalog_name",
    },
    "F-04": {
        "category": "resource_exhaustion", "service": "worker", "tenant_scoped": False, "difficulty": "medium", "max_duration_s": 1200,
        "mechanism": "app_flag", "defaults": {"mb_per_min": 40, "target": "worker"},
        "statement": "The orders worker leaks memory until it is killed for running out of memory",
        "alarms": lambda env, t: [f"sre2-{env}-shared-worker-memory"],
        "must_reject": [
            {"category": "queue_backlog", "statement": "producer outpaced the worker", "why_plausible": "the queue grows during restarts"},
            {"category": "bad_deploy", "statement": "a deploy broke the worker", "why_plausible": "tasks restart"}],
        "evidence": [{"tool": "metrics", "signal": "worker memory utilization climbing linearly"},
                     {"tool": "events", "signal": "task stopped for exceeding its memory limit and was replaced"}],
        "recovery": "clear the memory leak flag",
    },
    "F-05": {
        "category": "noisy_neighbor", "service": "storefront", "tenant_scoped": False, "difficulty": "hard", "max_duration_s": 900,
        "mechanism": "stress_task", "defaults": {"stress_tenant": "tenant-a", "concurrency": 8, "rounds": 150000},
        "statement": "One tenant's burst of CPU-heavy requests saturated the shared storefront CPU",
        "alarms": lambda env, t: [f"sre2-{env}-shared-storefront-cpu"] + _alarms(env, TENANTS, "storefront-latency-p99"),
        "must_reject": [
            {"category": "bad_deploy", "statement": "a deploy caused the latency", "why_plausible": "latency rose"},
            {"category": "traffic_spike", "statement": "general load increased for everyone", "why_plausible": "request volume is elevated"}],
        "evidence": [{"tool": "metrics", "signal": "storefront CPU near the limit, latency up for all tenants"},
                     {"tool": "metrics", "signal": "elevated request volume for one tenant on the compute route"}],
        "recovery": "stop the stress task",
    },
    "F-06": {
        "category": "bad_config", "service": "storefront", "tenant_scoped": True, "difficulty": "easy", "max_duration_s": 600,
        "mechanism": "ssm_parameter", "defaults": {"value": "5"},
        "statement": "The tenant checkout timeout was set far too low",
        "change_marker": "tenant configuration checkout_timeout_ms changed",
        "alarms": lambda env, t: _alarms(env, [t], "storefront-error-rate"),
        "must_reject": [
            {"category": "dependency_failure", "statement": "inventory is slow", "why_plausible": "timeouts often mean a slow dependency"},
            {"category": "other_tenants_affected", "statement": "other tenants are affected", "why_plausible": "the storefront is shared"}],
        "evidence": [{"tool": "changes", "signal": "checkout_timeout_ms changed for the tenant just before errors"},
                     {"tool": "logs", "signal": "checkout timeout exceeded with the configured value"},
                     {"tool": "metrics", "signal": "successful call latency normal, errors for one tenant"}],
        "recovery": "restore the previous checkout_timeout_ms value",
    },
    "F-07": {
        "category": "queue_backlog", "service": "worker", "tenant_scoped": False, "difficulty": "easy", "max_duration_s": 900,
        "mechanism": "queue_pause", "defaults": {"variant": "scale_to_zero"},
        "statement": "The orders worker stopped consuming, so the queue backed up",
        "change_marker": "worker desired count set to 0",
        "alarms": lambda env, t: [f"sre2-{env}-shared-worker-queue-age"],
        "must_reject": [
            {"category": "traffic_spike", "statement": "producers sent more orders", "why_plausible": "the queue grows"},
            {"category": "dependency_failure", "statement": "storefront is failing", "why_plausible": "orders come from the storefront"}],
        "evidence": [{"tool": "metrics", "signal": "queue age and depth rising linearly, storefront healthy"},
                     {"tool": "changes", "signal": "worker scaled to zero"}],
        "recovery": "restore the worker desired count",
    },
    "F-08": {
        "category": "unhealthy_targets", "service": "storefront", "tenant_scoped": False, "difficulty": "medium", "max_duration_s": 600,
        "mechanism": "target_group_change", "defaults": {"health_check_path": "/healthz-v2"},
        "statement": "The storefront target group health check path was changed to one that returns 404",
        "change_marker": "target group health check for storefront changed",
        "alarms": lambda env, t: [f"sre2-{env}-shared-storefront-unhealthy-hosts"],
        "must_reject": [
            {"category": "bad_deploy", "statement": "a storefront deploy broke the app", "why_plausible": "the service returns errors"},
            {"category": "resource_exhaustion", "statement": "storefront is overloaded", "why_plausible": "503 errors"}],
        "evidence": [{"tool": "metrics", "signal": "unhealthy host count up, application errors flat; load balancer fails open, short 5xx bursts while tasks are replaced"},
                     {"tool": "events", "signal": "ECS replacing tasks that fail load balancer health checks"},
                     {"tool": "changes", "signal": "health check path changed"},
                     {"tool": "logs", "signal": "health check requests to an unknown path"}],
        "recovery": "restore the previous health check path",
    },
}
