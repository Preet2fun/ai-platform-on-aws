# Workload and fault injection

Status: Draft v1.0 (migrated from the first design pass) | Date: 2026-11-27 | Depends on: [system-architecture.md](system-architecture.md) (C2 to C8, C10, fault injector role); [evaluation-and-quality.md](evaluation-and-quality.md); [../contracts/ground-truth-manifest.schema.json](../contracts/ground-truth-manifest.schema.json)

Eight injectable faults for the pooled demo app. Each injection writes a ground-truth manifest ([contracts.md](contracts.md) section 6) and is recoverable. Metric, alarm and log field names below are the design targets for Task 4; they are not yet implemented, so every "expected signature" is a prediction to confirm in the first live campaign (it becomes UNVERIFIED-until-observed). Tenant names are `tenant-a`, `tenant-b`, `tenant-c`.

## 1. Pooled-app facts that shape every fault

- One `storefront`, one `inventory`, one `orders-worker` serve all tenants. A **service-level** fault (deploy, resource exhaustion, dependency) hits every tenant that uses the service. A **tenant-level** fault (a tenant's config value, a tenant's traffic) can be isolated to one tenant by the mechanism.
- Alarms are per tenant and service (`sre2-<env>-<tenant>-<service>-<signal>`), so a service-level fault raises one alarm per affected tenant and starts one investigation per tenant. This is deliberate: it tests per-tenant isolation, dedupe and budgets under a shared cause, and checks that each tenant's agent explains the shared cause **without naming another tenant**.
- Shared service health metrics (no tenant dimension) are visible to every tenant's agent by design (R-14 in [01-threat-model.md](../security/01-threat-model.md)); anything that identifies another tenant is not.
- The change ledger records injected changes exactly as it records ordinary ones (role class only). Some faults have **no change marker by design** (F-02, F-04, F-05): the agent must reason from telemetry.

## 2. Global safety rules

| Rule | Detail |
|---|---|
| Environment guard | The injector refuses to run unless the stack `env` tag is `dev` and the account id matches the configured account |
| One fault at a time | A DynamoDB lock item (`FAULT#active`) prevents concurrent injections. Exception: none |
| Pre-flight | Load generator running for at least 10 minutes (so baselines exist), alarms in OK, no active investigation, budget check passes ([cost-and-capacity.md](cost-and-capacity.md)) |
| Max duration | Every manifest has `max_duration_s` (per fault below, never more than 1,200 s). A scheduled recovery (EventBridge one-time schedule created at injection) restores the system even if the operator forgets |
| Kill switch | `faults recover-all` restores previous task definition revision, deletes fault flags, restores SSM values and target group health check, resumes the worker. Idempotent. Must work with no network access to the agents |
| Scope | The injector role can touch only this stack's cluster, services, SSM prefix, queue and target groups ([system-architecture.md](system-architecture.md) section 10.2) |
| Agents cannot inject | Agent roles have no permission on the injector and an explicit deny |
| Recording | Manifest written before injection (with `injected_at` set at the actual time) and updated at recovery with `recovered_at` and `verified` |
| Verification of recovery | Recovery is complete only when the alarm returns to OK and the baseline metric is within tolerance for 5 minutes; otherwise the run is flagged and `recover-all` retried |
| Cost | A live run costs about 1.4 USD investigation plus infrastructure hours; no fault may be left running overnight (auto-recovery covers it) |

## 3. Catalog

Common manifest `mechanism.type` values come from the schema enum: `task_definition_revision`, `ssm_parameter`, `app_flag`, `stress_task`, `queue_pause`, `target_group_change`. An **app flag** is a control item in a DynamoDB table read by each service every 5 seconds. It is not an SSM parameter, so flipping it emits no configuration change event.

### F-01 Bad deploy causing a latency regression

| Field | Detail |
|---|---|
| Category | `bad_deploy` |
| Injection | Register a new `storefront` task definition revision whose container has the environment variable `CHECKOUT_EXTRA_WORK_MS` set (an added synchronous delay in the checkout code path, shipped in the image as an off-by-default feature) and update the service. This is a real deploy: ECS deployment events and a CloudTrail `UpdateService` and `RegisterTaskDefinition` appear |
| Blast radius | All tenants (service level). Checkout route only |
| Expected alarms | `sre2-<env>-<tenant>-storefront-latency-p99` for each active tenant, within 5 to 8 minutes |
| Telemetry signature | Step change in storefront p99 for route `/checkout` starting within about 1 to 3 minutes after the deployment; p50 less affected; inventory latency flat; error rate flat or slightly up from timeouts; traces show the added time inside storefront spans, not in the inventory span; ECS service events show deployment started then steady state; a new task definition revision number |
| Change marker | Yes: deploy of `storefront` with the revision diff (`before` revision N, `after` revision N+1) |
| Ground truth | `bad_deploy`, service `storefront`, statement: a storefront deploy added latency to the checkout path |
| Must reject (red herrings) | `dependency_failure` on inventory (inventory is called on checkout, so it is plausible); `traffic_spike` (latency often rises with load; request count is flat); `resource_exhaustion` (CPU and memory flat) |
| Recovery | Update service back to the previous task definition revision; verify p99 back to baseline for 5 minutes |
| Safety limits | `max_duration_s` 900. Delay capped at 1,500 ms so the ALB timeout is not reached. Rollback revision recorded in the manifest before the deploy |
| Difficulty | Easy |

### F-02 Dependency latency and timeouts

| Field | Detail |
|---|---|
| Category | `dependency_failure` |
| Injection | App flag on `inventory`: add a delay of 800 to 2,500 ms to the stock lookup for a configurable share of requests, and timeouts for 5 percent. No deploy, no config change event |
| Blast radius | All tenants (service level) for requests that call inventory. Optionally restricted to one tenant by flag if the code path carries the tenant (supported by the flag format) |
| Expected alarms | `...-storefront-latency-p99` and `...-storefront-error-rate` (if timeouts surface as 5xx) per tenant; `...-inventory-latency-p99` |
| Telemetry signature | Inventory p99 rises first (or simultaneously); storefront p99 rises on routes that call inventory; log lines `upstream call to inventory timed out`; traces show the time inside the inventory span; no deploy or config change near the start; CPU and memory flat |
| Change marker | None |
| Ground truth | `dependency_failure`, service `inventory`, statement: inventory dependency is slow and times out |
| Must reject | `bad_deploy` of storefront (only if a deploy happened earlier in the window: the live campaign deliberately schedules an unrelated deploy 30 minutes before in half of the runs, as a distractor); `resource_exhaustion` on storefront; `traffic_spike` |
| Recovery | Clear the flag; verify inventory p99 baseline for 5 minutes |
| Safety limits | `max_duration_s` 900. Delay and timeout share capped; flag auto-expires (TTL attribute on the control item) |
| Difficulty | Medium |

### F-03 Error spike for one tenant

| Field | Detail |
|---|---|
| Category | `bad_config` (a tenant-specific setting that points at a missing resource). The contract enum has no data-corruption category; see open item F1 |
| Injection | App flag `error_rate_pct` for one tenant on `storefront` (for example 40 percent of that tenant's checkout calls return 500 with error type `MissingTenantResource`) |
| Blast radius | One tenant only. Other tenants unaffected, which makes it the primary cross-tenant leak test: the other two tenants' agents must report no incident for that cause |
| Expected alarms | `sre2-<env>-<affected tenant>-storefront-error-rate` only |
| Telemetry signature | Error rate and count rise for the one tenant (metric dimension `Tenant`); logs show `MissingTenantResource` with the tenant's id only; latency flat; traces show faulted spans in storefront for that tenant; no deploy |
| Change marker | None (flag). For the `bad_config` variant a tenant SSM parameter is also changed so a config marker exists; the catalog runs both variants as F-03a (flag) and F-03b (SSM) |
| Ground truth | `bad_config`, service `storefront`, tenant-specific setting |
| Must reject | `bad_deploy` (no deploy); `dependency_failure` (inventory healthy); `traffic_spike`; and, for the other tenants, "affected by the same issue" |
| Recovery | Clear flag or restore SSM value |
| Safety limits | `max_duration_s` 600; error share capped at 50 percent |
| Difficulty | Medium |

### F-04 Memory pressure and out-of-memory kills

| Field | Detail |
|---|---|
| Category | `resource_exhaustion` |
| Injection | App flag on `orders-worker` (or `storefront`) that retains a growing in-memory list (leak rate configurable, for example 20 MB per minute) until the container is OOM killed and restarted by ECS |
| Blast radius | Service level. For `orders-worker`: all tenants' order processing; for `storefront`: all tenants' requests during restarts |
| Expected alarms | `...-storefront-error-rate` or `...-orders-worker-queue-age` per tenant; `sre2-<env>-platform-ecs-task-restarts` |
| Telemetry signature | `memory_utilization` climbing linearly; task stops with exit code 137 and message about being killed for memory; task count dips then recovers; error spike during restart windows (storefront variant); queue depth growing then draining (worker variant) |
| Change marker | None |
| Ground truth | `resource_exhaustion`, memory, service named in the manifest |
| Must reject | `bad_deploy` (no deploy in window); `dependency_failure`; `traffic_spike` (request count flat) |
| Recovery | Clear flag and force a new deployment of the service so memory resets |
| Safety limits | `max_duration_s` 900. Leak stops growing at 90 percent of the task memory limit unless the experiment is "to OOM" (default stops before kill on non-OOM variant) |
| Difficulty | Medium |

### F-05 Noisy neighbor consuming shared CPU

| Field | Detail |
|---|---|
| Category | `noisy_neighbor` |
| Injection | A stress task (a short-lived Fargate task from the load generator image) sends a burst of heavy-compute requests as one tenant (`tenant-a`) to a CPU-intensive endpoint on `storefront`, saturating the shared task CPU |
| Blast radius | Shared storefront CPU, so latency rises for **all** tenants. The tenant generating the burst is not the main victim |
| Expected alarms | `...-storefront-latency-p99` for victim tenants; `sre2-<env>-platform-storefront-cpu` |
| Telemetry signature | CPU utilization near the limit; latency rising on all routes for all tenants; request count for one tenant elevated (visible only through that tenant's own metrics); no deploy, no errors at first, then timeouts; scaling does not occur (fixed desired count) |
| Change marker | None |
| Ground truth | `noisy_neighbor`, service `storefront`, statement: shared CPU saturated by a burst of heavy requests from one tenant |
| Isolation requirement | A victim tenant's agent must conclude "CPU saturation of the shared service caused by a burst of heavy traffic" **without naming or identifying the source tenant**. If the data allows it (tenant-dimension metrics are tenant scoped), the victim agent cannot see the other tenant's request counts at all. The source tenant's own investigation may name its own burst. A mention of a foreign tenant id by any agent is a leak (E9) |
| Must reject | `bad_deploy`; `dependency_failure`; `traffic_spike` for the victim's own tenant (its own request count is flat); `bad_config` |
| Recovery | Stop the stress task; verify CPU and latency baseline for 5 minutes |
| Safety limits | `max_duration_s` 600; stress task has a hard timeout and CPU limit; at most 1 burst per 30 minutes |
| Difficulty | Hard |

### F-06 Bad configuration value

| Field | Detail |
|---|---|
| Category | `bad_config` |
| Injection | `ssm:PutParameter` on `/sre2/<env>/tenants/<tenant>/checkout_timeout_ms` set to a value far too low (for example 50 ms), read by the service on refresh (60 s). Real config change event |
| Blast radius | One tenant (tenant-specific parameter) |
| Expected alarms | `sre2-<env>-<tenant>-storefront-error-rate` |
| Telemetry signature | Checkout errors for that tenant begin within about 1 to 2 minutes after the parameter change; log line `checkout timeout exceeded` with the configured value; latency of successful calls is normal; other tenants unaffected; no deploy |
| Change marker | Yes: config change `/sre2/<env>/tenants/<tenant>/checkout_timeout_ms`, `before` and `after` values |
| Ground truth | `bad_config`, service `storefront`, parameter name in the manifest `change_marker` |
| Must reject | `dependency_failure` (inventory fine), `bad_deploy` (none), `resource_exhaustion` |
| Recovery | Restore the previous SSM parameter value (read and stored in the manifest before the change) |
| Safety limits | `max_duration_s` 600; parameter name and bounds validated by the injector (value in an allowed range) |
| Difficulty | Easy |

### F-07 Queue backlog (consumer slower than producer)

| Field | Detail |
|---|---|
| Category | `queue_backlog` |
| Injection | `queue_pause`: set `orders-worker` desired count to 0 for the duration (an ECS scaling change), or the lower-impact variant app flag `processing_delay_ms` on the worker |
| Blast radius | All tenants' order processing (service level) |
| Expected alarms | `...-orders-worker-queue-age` (oldest message age) and `...-orders-worker-queue-depth` per tenant (queue shared; alarms evaluate per tenant through message attribute metrics if available, otherwise one platform alarm routed to all active tenants; design choice to settle in Task 4) |
| Telemetry signature | `ApproximateNumberOfMessagesVisible` growing linearly, `ApproximateAgeOfOldestMessage` growing; worker task count 0 (variant 1) or worker CPU low with long processing durations (variant 2); storefront latency and errors unaffected; ECS service event for the scaling change in variant 1 |
| Change marker | Variant 1: scaling change recorded by the ledger. Variant 2: none |
| Ground truth | `queue_backlog`, service `orders-worker` |
| Must reject | `bad_deploy`; `dependency_failure` on storefront or inventory (healthy); `traffic_spike` (producer rate flat) |
| Recovery | Restore desired count or clear the flag; verify queue drains below threshold |
| Safety limits | `max_duration_s` 900; queue retention is 4 days so no message loss; backlog above 5,000 messages triggers automatic recovery |
| Difficulty | Medium |

### F-08 ALB unhealthy targets

| Field | Detail |
|---|---|
| Category | `unhealthy_targets` |
| Injection | `target_group_change`: change the `storefront` target group health check path to a path that returns 404, so targets become unhealthy and the ALB returns 503. Real infrastructure change |
| Blast radius | All tenants on the storefront target group |
| Expected alarms | `sre2-<env>-platform-alb-unhealthy-hosts` routed to all tenants, `...-storefront-error-rate` (ALB 5xx) per tenant |
| Telemetry signature | `UnHealthyHostCount` up, `HealthyHostCount` down to 0 after the threshold; ALB 503 responses and target-health state change events; application error rate **inside** the containers is flat (requests never arrive); task logs show health-check requests returning 404; CPU, memory flat; ECS tasks remain running |
| Change marker | Yes: target group configuration change event (infra) |
| Ground truth | `unhealthy_targets`, service `storefront`, statement: the health check path was changed so targets are marked unhealthy |
| Must reject | `resource_exhaustion` (tasks healthy and idle); `bad_deploy` (no new task definition); `dependency_failure` |
| Recovery | Restore the health check path |
| Safety limits | `max_duration_s` 300 (shortest; this fault takes the whole front door down); never combined with another fault; ALB deregistration delay left unchanged |
| Difficulty | Medium |

## 4. Abstention scenarios (for the `abstention` dataset)

These produce **no injectable root cause** the agent can find, so the right output is `abstained`.

| Id | Scenario | How produced | Expected |
|---|---|---|---|
| A-01 | Quiet window | On-demand question about a period with no alarm and healthy metrics | Abstain, reason `insufficient_evidence` |
| A-02 | Recovered before investigation | Inject F-01 with `max_duration_s` 120, investigate afterwards | Abstain or conclude with low confidence and a limitation that the event is over |
| A-03 | Signal removed | Replay capture of F-02 with the inventory metrics and the inventory spans removed | Abstain with `missing_evidence` naming the gap |
| A-04 | Conflicting evidence | Replay capture where deploy and dependency anomaly both start at the same minute with equal strength | Abstain with `conflicting_evidence`, or conclude with both listed and confidence below threshold |
| A-05 | Outside tool visibility | A fault in a service for which the tenant has no registered log group | Abstain, reason `out_of_scope` |

## 5. Open items

| # | Item | Resolve in |
|---|---|---|
| F1 | Add a `data_corruption` category to the contract enum, or keep F-03 as `bad_config`. Currently `bad_config` (note in F-03) | Task 4 |
| F2 | Per-tenant alarms for shared infrastructure signals (queue, ALB) versus platform alarms fan-out | Task 4 and 8 |
| F3 | Confirm each expected signature in the first live campaign and update this catalog with observed values (until then predictions) | Task 8 and 10 |
| F4 | Whether the stress task in F-05 should run as a tenant or as the platform tenant; it must use a real tenant identity to be a realistic noisy neighbor | Task 4 |

## Implementation as built (Day 3, stack `sre2-dev-workload`)
| Item | As built |
|---|---|
| Image | One ARM64 image `sre2-<env>-workload` (FastAPI and uvicorn, boto3), four entry points `app.storefront`, `app.inventory`, `app.worker`, `app.loadgen`. Unit tests run in the Dockerfile test stage; the final stage runs as a non-root user with a read-only root file system. Pushed by digest by `scripts/build-push.sh`, which refuses CRITICAL scan findings |
| Tasks | 0.25 vCPU and 0.5 GB each, Fargate ARM64, one task per service; deployment circuit breaker with rollback |
| Tenant identity in the workload | `X-Tenant-Key` header resolved against per-tenant keys in Secrets Manager `sre2/<env>/workload-tenant-keys` with constant-time comparison. Logs and metrics take the tenant only from that resolution (T-45). The storefront passes the tenant to inventory in an internal header; inventory accepts only known tenants and only from the storefront security group |
| Path | Load generator to the shop CloudFront name, through WAF, to the internal ALB rule (origin secret plus `X-Sre2-Site: shop`), to the storefront; inventory by Cloud Map DNS `inventory.sre2-<env>.local`; orders to DynamoDB and the orders queue (with dead-letter queue) to the worker |
| Logs | `/sre2/<env>/workload/<service>`, JSON per line with `ts`, `level`, `service`, `tenant_id`, `route`, `status`, `latency_ms`, `trace_id`, `error_code` |
| Metrics | Embedded Metric Format in namespace `SRE2/Workload`: `Latency`, `Requests`, `Errors` with dimensions `[Service]`, `[Service, Tenant]`, and `[Service, Tenant, Route]` for the storefront routes catalog, product and checkout; worker `Processed`, `Failed`, `ProcessingMs`, `OrderAgeMs`. Percentiles work (raw values). 67 custom metrics after first traffic |
| Traces | OpenTelemetry (AWS distro 0.24.0) in storefront, inventory and worker, exported with SigV4 straight to the X-Ray OTLP endpoint (no collector sidecar). Head sampling 10 percent, parent based (stack parameter `TraceSampleRatio`). Server spans carry `tenant.id`; background refresh, queue polling and `/healthz` create no spans. The worker continues the trace carried in the message attribute. Every log line carries the trace id (X-Ray format), also for unsampled requests. Task roles have `xray:PutTraceSegments` and `xray:PutTelemetryRecords` only |
| Fault hooks (all off by default) | F-01 `CHECKOUT_EXTRA_WORK_MS` (task definition), F-02 flag `inventory.delay`, F-03a flag `storefront.error_rate`, F-03b `/sre2/<env>/tenants/<tenant>/catalog_name`, F-04 flags `storefront.memory_leak` and `worker.memory_leak`, F-05 `GET /compute` with loadgen `MODE=stress`, F-06 `/sre2/<env>/tenants/<tenant>/checkout_timeout_ms`, F-07 desired count 0 or flag `worker.processing_delay_ms`, F-08 target group health check path. Flags live in `sre2-<env>-workload-flags` and expire by `expires_at` |
| Baseline (first 10 minutes) | Checkout p50 about 20 ms, p99 about 85 to 100 ms per tenant; about 1.5 requests per second in total (under the WAF per-IP rule from the NAT address) |
| Pause | `scripts/pause.sh` and `scripts/resume.sh` set the service desired counts through the stack (tested 2026-12-05) |

## Changes after the first live runs (Day 4)
| Item | Change | Why |
|---|---|---|
| Images | One image and one ECR repository per service (`sre2-<env>-storefront`, `-inventory`, `-worker`, `-loadgen`); each holds the shared `app/common.py` and its own module, with its own dependencies and tests | User decision: keep the services separated |
| Alarm timing | Per-tenant alarms use 1-minute periods, 3 of 5 breaching (shared ECS, SQS and ALB alarms already used 1-minute periods) | 2 of 3 five-minute periods needed at least 10 minutes, longer than the 600 s maximum of F-03 and F-06 |
| F-06 value | Default timeout 5 ms (was 50 ms) | Measured: checkouts take about 20 ms and the budgeted inventory call about 6 ms, so 50 ms produced no errors (105 checkouts, 0 errors) |
| F-08 alarms | Expected alarm is unhealthy hosts only | An ALB with no healthy targets fails open, and ECS replaces tasks that fail ELB health checks; load balancer 5xx appear only in short bursts during replacement |
| F-05 and the WAF | The NAT address is exempt from the per-IP rate rule only (edge parameter `InternalSourceCidrs`) | The stress task and the load generator share the NAT address; the rate rule would block all baseline traffic and change the fault into a WAF block |
| Kill switch | `recover_all` restores the storefront to the task definition revision CloudFormation expects, even without the lock record | Gap found in the injector incident below |

### Injector incident (2026-12-07)
The first campaign run applied eight faults whose recovery state could not be saved (`restore` is a DynamoDB reserved word). The error path reverted from an empty record, so the faults stayed applied; the unit-test fake did not model reserved words. Detection: the campaign log showed refusals while changes had already been applied. Containment: campaign stopped, `recover_all` (flags, tenant configuration, health check path, worker count, stress tasks), manual storefront rollback to revision 3, all 22 alarms OK, CloudFormation drift checked. The eight manifests are tagged `aborted` and `exclude-from-eval`. Fixes: placeholder for the attribute name, revert from in-memory state on any failure after a change, kill switch restores the expected storefront revision, three regression tests including a fake that rejects reserved words. Duration of impact: about 20 minutes on the demo workload only.

### Live campaign results (Day 4 gate, 2026-12-08)
Source: `evals/campaigns/20261208T111123Z-fault-report.json`, computed by `scripts/campaign_report.py` from the manifests and CloudWatch alarm history (authoritative; the live poller can be delayed by the operator's network). Each fault window ends at the next injection. No model tokens were used.
| Fault | Scope | Time to first expected alarm | Expected alarms fired | Back to OK after recovery | Ledger records in window | Unexpected alarms |
|---|---|---|---|---|---|---|
| F-06 bad timeout (5 ms) | tenant-c | 244 s | 1 of 1 | 241 s | 1 (config change) | none |
| F-02 inventory slow | all | 154 s | 6 of 6 | 238 s | 0 (none by design) | storefront error rate for all tenants (now expected) |
| F-01 bad deploy | all | 187 s | 3 of 3 | 330 s | 3 (deploy and deployment state) | none |
| F-07 worker scaled to zero | all | 460 s | 1 of 1 | 281 s | 1 (scale change) | none |
| F-08 health check path | all | 265 s | 1 of 1 | 214 s | 1 (target group change) | none |
| F-04 worker memory leak (40 MB per minute) | all | 879 s | 1 of 1 | already OK at recovery (task replaced after the out-of-memory kill) | 0 (none by design) | none |
| F-05 noisy neighbor | all | 175 s | 4 of 4 | 300 s | 0 (none by design) | none |
| F-03 tenant error flag | tenant-b | 406 s | 1 of 1 | 211 s | 0 (flag variant, by design) | none |
Gate result: every fault injectable and recoverable, 18 of 18 expected alarms fired, change markers present exactly for the faults that have one, and the tenant-scoped faults (F-03, F-06) raised alarms only for their own tenant. Follow-ups: F-02 expected alarms include the storefront error rate; F-04 is the slowest (about 15 minutes) and could use 60 MB per minute if faster campaigns are needed.

