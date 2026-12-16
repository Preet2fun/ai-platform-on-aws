# v1 reuse map

Status: Draft v1.0 (migrated from the first design pass) | Date: 2026-11-27 | Depends on: [system-architecture.md](system-architecture.md); [../_from-v1/README.md](../_from-v1/README.md); v1 source in `../../sre/` (frozen)

How to read: each row is one v1 file or module, with a decision and the reason. The snapshot copy in `_from-v1/` is read-only; adaptation happens by copying into the real v2 folders in later tasks.

Decision values: **As is** (copy unchanged), **Change** (reuse with the listed changes), **Replace** (new implementation; v1 file is reference only), **Drop** (not used; not copied or copied for reference only).

v1 gaps cited in the reasons (verified by reading the v1 code on 2026-11-27):

| Gap | Evidence in v1 |
|---|---|
| G1 No checkpointer | `agents/investigator/graph.py` and `agents/supervisor/graph.py` call `g.compile()` with no checkpointer |
| G2 Free-text handoffs | `agents/common/a2a.py`: handler signature is text in, text out; replies are strings; investigator parses model text with `_llm_json` |
| G3 Unbounded telemetry fetch | `agents/telemetry/agent.py` prefetches a fixed set of signals and truncates the JSON blob to 12,000 characters before prompting |
| G4 `scenario_id` coupling | `agents/common/context.py`, `tools_client.py`, `supervisor/main.py`, `tracing.py`, `evals/*` carry `scenario_id` |
| G5 Single model also judges | `evals/scorer.py` calls `get_llm()`, the same factory and model as the agents |
| G6 Wildcard A2A policy | `infra/02-runtimes.yaml`: `InvokeAgentRuntime` on `runtime/${RuntimeNamePrefix}_*` |
| G7 Hard-coded ids | `evals/client.py` (pool id, client ids, runtime ARN with account id), `evals/trace.py` (log groups with runtime suffixes), `infra/build-and-push.sh` (account id), `infra/07-observability.yaml` (log group name) |
| G8 Open edges | `gui/server.py` no inbound auth; ticketing stub with no auth |
| G9 Online eval not in IaC | `infra/08-eval-online.yaml` creates only the execution role; the online evaluation configuration was created by CLI |

## 1. Agents

| v1 path | Decision | What changes | Reason |
|---|---|---|---|
| `agents/__init__.py` | As is | | Package marker |
| `agents/common/a2a.py` (273 lines: JSON-RPC A2A server and client, AgentCore ARN and HTTP transports, trace propagation in metadata) | Change | Typed envelope ([contracts.md](contracts.md)); reply is exactly response, error or abstention; no tenant in metadata; `deadline_ms` and budget fields; per-hop timeout, retry with jitter, circuit breaker; forward the inbound token; keep `traceparent` propagation | Keeps the working AgentCore A2A transport. Fixes G2. Tenant must not ride in the payload |
| `agents/common/context.py` (RequestContext) | Change | Remove `scenario_id`; build from the verified claim; add investigation id, deadline, budget; frozen dataclass | G4. Single place where tenant enters the agent |
| `agents/common/llm.py` (single Sonnet factory) | Change | Model tier by role (Sonnet-class, small model), global inference profiles, Guardrail id and version attached, structured-output helper, per-call usage capture | G5 and cost. Tiering per [cost-and-capacity.md](cost-and-capacity.md). The `us.` geo profile v1 uses costs 10 percent more |
| `agents/common/memory.py` (episodic read and write, tenant namespace, incident signature) | Change | Actor id `{tenant}:{agent}:{user}`; namespaces per the standard; strategies episodic with reflection, semantic, summary; write only for concluded runs above the confidence threshold; no raw log text | Plan 5.6, threat AC-7 |
| `agents/common/tools_client.py` (242 lines: HTTP, SigV4 runtime and Gateway MCP transports, gateway-caller token cache) | Replace | One transport: MCP over the Gateway with the forwarded token. Typed per-tool functions from [tool-contract.schema.json](../contracts/tool-contract.schema.json). No `scenario_id`, no shared caller secret, no HTTP or SigV4 paths | G4, F4-D, F5-C. Most of the file serves transports that no longer exist |
| `agents/common/tracing.py` (140 lines, OTel spans, GenAI attributes, traceparent) | Change | Remove `sre.scenario_id`; add `tenant_id`, `investigation_id`, `agent`; content-on-spans flag default off; redaction hook | F8-C. The span design is good and drives evaluation, keep it |
| `agents/supervisor/main.py` (client-id to tenant map from env, unverified JWT decode, HTTP entry point) | Change | Remove the env tenant map; read claims set by the authorizer-validated token, rejecting a missing `tenant_id`; schema-validate the request; handle alarm and on-demand shapes; async status; budget and guard reads | F2-B, F1-A. The JWT decode without signature check is only acceptable behind the platform authorizer; keep it with an assertion and test |
| `agents/supervisor/graph.py` (127 lines, investigate then remediate then aggregate) | Change | New topology from [system-architecture.md](system-architecture.md) 5.3; no direct remediation call (the investigator calls the proposal agent); checkpointer; terminal states | G1, plan 5.4 |
| `agents/investigator/graph.py` (345 lines: intake, generate, gather, evaluate with critic, converge, conclude; memory seams; typed dict state; MAX_ROUNDS 2) | Change | This is the main reusable asset. Pydantic state; durable checkpointer; schema-bound model outputs instead of `_llm_json` parsing; parallel fan-out per hypothesis via A2A; evidence stored per hypothesis (v1 already has `evidence` by hypothesis id: keep); exactly-one-or-abstain decision in code; per-node timeout and retry; rounds limit 3; implement the memory seams; conflict resolution rule | G1, G2, plan 5.4. Reuse the hypothesis lane model and the critic prompt |
| `agents/investigator/main.py` | Change | Use the new envelope and server wrapper | G2 |
| `agents/telemetry/agent.py` (46 lines: prefetch fixed signals, summarise) | Replace | Tool-using LangGraph agent, budgeted loop, chooses service and metric inside the schemas ([system-architecture.md](system-architecture.md) 5.5). Keep the prompt rule "say when a signal is normal so the investigator can reject hypotheses" | G3 |
| `agents/telemetry/main.py` | Change | New server wiring | |
| `agents/change_correlation/agent.py` (43 lines) | Replace | Tool-using `change` agent (changes, events, runbooks, alarm_context). Rename folder to `change` | G3 |
| `agents/change_correlation/main.py` | Change | New server wiring | |
| `agents/remediation/agent.py` (32 lines, proposal as JSON with `requires_approval`) | Replace | `proposal` agent with schema output, no tools (v1 looks up runbooks; in v2 runbook text reaches it through the investigator) | ADR-0005 |
| `agents/remediation/main.py` | Change | Rename to `proposal`, new wiring | |
| `agents/Dockerfile` (ARM64, non-root, python 3.12 slim) | Change | Pin base image digest, install from a locked requirements file, one image with the agent chosen by an environment variable or one build per agent | Already ARM64 and non-root: good |
| `agents/requirements.txt` | Change | Pin versions; add `pydantic`, `jsonschema`, `langgraph-checkpoint-aws`, OpenTelemetry packages | Reproducible build |
| `agents/smoke_test.py` | Drop | Replaced by unit, contract and replay tests | Synthetic-scenario coupled |

## 2. Tools

| v1 path | Decision | What changes | Reason |
|---|---|---|---|
| `tools/lambda/handler.py` (83 lines: gateway Lambda target, tool name from client context, `_ok` and `_err`) | Replace | Keep only the event shape parsing (`bedrockAgentCoreToolName` with the `___` delimiter) and error envelope idea. New handler: schema validation, fixed query templates, tenant context from the interceptor, field allow-lists, caps, audit | G4. Backends become CloudWatch, X-Ray, ledger, S3 |
| `tools/lambda/build.sh` | Change | Remove the synthetic-data bundling; package for ARM64 | Synthetic data dropped |
| `tools/common/app.py`, `tools/common/fixtures.py`, `tools/Dockerfile`, `tools/requirements.txt`, `tools/README.md` | Drop (not copied) | | Fixture server and legacy tools runtime |
| `tools/ticketing-stub/*`, `infra/06-ticketing-stub.yaml`, `infra/ticketing-*.json` | Drop (not copied) | | F9-B; no ticketing |
| `tools/lambda/build/` (zip and staged synthetic data) | Drop (not copied) | | Synthetic data and binary artifacts |

## 3. Evaluation

| v1 path | Decision | What changes | Reason |
|---|---|---|---|
| `evals/client.py` (81 lines: Cognito M2M token and supervisor invoke) | Replace | Tokens per tenant from Secrets Manager; targets from stack outputs; no secret read from `describe_user_pool_client`; runtime ARN and pool id from configuration | G7, F5 |
| `evals/run_eval.py` (155 lines: scenario matrix from registry, score card, averages) | Change | Cases from [eval-case.schema.json](../contracts/eval-case.schema.json); replay and live modes; `k` repeats; baseline compare per [evaluation-and-quality.md](evaluation-and-quality.md) section 8 | G4 |
| `evals/scorer.py` (142 lines: LLM alignment of hypotheses, root cause and remediation scoring) | Change | Rules first (E1 to E6, E8, E9, E12); separate judge model and IAM role; rubric with rationale; human calibration hooks | G5. Keep the idea of aligning hypotheses by meaning |
| `evals/trace.py` (118 lines: read spans from log groups, per-session attribution) | Change | Discover log groups by runtime id from stack outputs; use the span attributes for E13 to E16 | G7 |
| `evals/reports/*.json` | Drop (not copied) | | Contain real identifiers and synthetic scenario results |
| `evals/__init__.py` | As is | | |

## 4. UI

| v1 path | Decision | What changes | Reason |
|---|---|---|---|
| `gui/server.py` (102 lines: FastAPI BFF, SSE streaming, uses evals client) | Replace | New BFF behind the ALB: verify the Cognito access token signature, derive tenant, read DynamoDB, invoke the supervisor with the user token, stream progress, chat endpoint. Keep the SSE pattern | G8, F9-C |
| `gui/static/index.html`, `app.js`, `styles.css` | Change | Keep the hypothesis board lanes; remove the scenario picker; add investigation list, proposal view, follow-up chat, on-demand start; sign-out; no tokens in JavaScript | Reuse of the UI shell saves the layout work |

## 5. Infrastructure

| v1 path | Decision | What changes | Reason |
|---|---|---|---|
| `infra/01-ecr.yaml` (88 lines, 6 resources) | Change | One repository per agent plus workload and BFF; scan on push; lifecycle policy; CMK; tags | Standards |
| `infra/02-runtimes.yaml` (425 lines, 16 resources: roles, runtimes, authorizers) | Change | Per-agent role with scoped `InvokeAgentRuntime` (no wildcard), `CustomJWTAuthorizer` with `AllowedClients` and `CustomClaims`, remove the client-to-tenant map parameter, add guardrail and model parameters, namespace condition on `PutMetricData`, remove `PutResourcePolicy` `*` | G6, F3-A, F7-B, F7-C |
| `infra/03-memory.yaml` (91 lines) | Change | Strategies per plan 5.6; CMK; names per [system-architecture.md](system-architecture.md) section 8 | |
| `infra/04-identity.yaml` (135 lines, M2M pool with two tenant clients and one gateway-caller) | Replace | Pool with native users and two federated IdPs, pre-token Lambda, UI client, per-tenant M2M clients, resource server, hosted UI domain; no shared caller client | F1-A, F5-C |
| `infra/05-gateway.yaml` (232 lines, 6 resources: gateway, tools target, ticketing target, credential provider) | Change | Remove ticketing target and credential provider; add interceptor, Policy engine and Cedar policies; single read-only tools target; scoped gateway role | F4-D, F4-E, F9-B |
| `infra/07-observability.yaml` (111 lines: SNS topic, alarms, dashboard, retention parameter) | Change | Keep retention and alert topic; replace hard-coded log group names with outputs; add security alarms ([system-architecture.md](system-architecture.md) and plan section 7), CMK, log governor, data protection policy | G7, F8-A, F8-B, F8-D |
| `infra/08-eval-online.yaml` (63 lines, execution role only) | Change | Put the online evaluation configuration in IaC if the resource type exists (check in Task 3), otherwise a scripted step recorded in the stack README; sampling 10 percent | G9 |
| `infra/build-and-push.sh` (30 lines) | Change | Derive the account id from STS; require explicit confirmation; tag by git commit; one script `build-push.sh` per [scripts/README.md](../scripts/README.md) | G7 |
| `infra/invoke-supervisor.py`, `invoke-supervisor-jwt.py`, `test-gateway-mcp.py` | Drop (not copied; reference in v1) | Their useful parts move into `scripts/` and tests | Operator helpers tied to v1 stacks |
| `infra/params-*.json` | Drop (not copied) | | Contain account-specific ids |

## 6. Other v1 material

| v1 path | Use |
|---|---|
| `../sre/PLAN.md`, `README.md` | Reference only |
| `../sre/security-review/` | Source of findings; mapped in [01-threat-model.md](../security/01-threat-model.md) section 8 |
| `../sre/synthetic-data/` | Not used by v2 (steering rule). Stays on disk as history |

## 7. Reuse summary

Counted by table row in sections 1 to 5 (a row can name several files).

| Category | Rows | Notes |
|---|---|---|
| As is | 2 | Package markers |
| Change | 26 | Most of the value: investigator graph, tracing, memory, A2A transport, Dockerfile, infra templates, UI shell, eval harness |
| Replace | 8 | Tools client, tools Lambda, telemetry, change and remediation agents, eval client, BFF server, identity stack |
| Drop | 7 | Smoke test, fixtures, ticketing, build artifacts, reports, operator helpers, parameter files |
