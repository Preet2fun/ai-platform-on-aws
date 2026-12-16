# Contracts

Status: Draft v1.0 (migrated from the first design pass) | Date: 2026-11-27 | Depends on: [tools-and-gateway.md](tools-and-gateway.md); [agent-system.md](agent-system.md); [../security/01-threat-model.md](../security/01-threat-model.md)

Draft JSON Schemas (draft 2020-12) in [../contracts/](../contracts/). Examples validate against them with [validate_examples.py](../contracts/validate_examples.py). Module 2 requires tools with a contract, structured errors and least privilege; Module 4 requires structured schemas at every agent boundary and abstention as a first-class output (see the mapping in [system-architecture.md](system-architecture.md) section 11).

## 1. File map

| File | Contents |
|---|---|
| [common.schema.json](../contracts/common.schema.json) | Ids, time window (relative by default), pagination, source vocabulary, tool error, usage, agent names, trace context |
| [tool-contract.schema.json](../contracts/tool-contract.schema.json) | Request and response for `metrics`, `logs`, `traces`, `changes`, `events`, `runbooks`, `alarm_context`; `tool_context` set by the interceptor; `tool_invocation` event for the tools Lambda |
| [a2a-envelope.schema.json](../contracts/a2a-envelope.schema.json) | `a2a_request`, `a2a_response`, `a2a_error`, `a2a_abstention`, and `a2a_message` (exactly one of the last three) |
| [investigation.schema.json](../contracts/investigation.schema.json) | `hypothesis`, `evidence`, `conclusion`, `proposal`, `investigation_record` |
| [ground-truth-manifest.schema.json](../contracts/ground-truth-manifest.schema.json) | Manifest written by the fault injector |
| [replay-capture.schema.json](../contracts/replay-capture.schema.json) | Captured real tool outputs for offline replay |
| [eval-case.schema.json](../contracts/eval-case.schema.json) | Evaluation dataset case ([evaluation-and-quality.md](evaluation-and-quality.md) section 2) |
| [examples/](../contracts/examples/) | 26 valid instances and 8 deliberately invalid instances, listed in `examples/manifest.json` |

## 2. Tool contract changes versus v1

| Topic | v1 | v2 contract |
|---|---|---|
| Scenario coupling | `scenario_id` on every call, synthetic fixtures | **Removed.** No scenario concept. Real data only |
| Time window | Scenario defined | `window.lookback_minutes` (1 to 360, default 30) plus optional `end_time`. Relative by default so agents do not invent absolute times. 360 is a hard maximum enforced twice (Cedar policy and tools Lambda) |
| Tenant | `tenant_id` argument trusted by tools (finding F6-B) | Not an argument. The agent-facing schema forbids it (`additionalProperties: false`). The Gateway request interceptor writes `context.tenant_id` from the validated claim and strips any tenant field the caller sent |
| Query surface | Free fields | `logs` takes a fixed `template` and a literal `contains` text restricted by regex. No query text from the LLM. The tools Lambda owns the query templates |
| Result size | Unbounded (v1 gap: unbounded telemetry fetch) | `page.limit` 1 to 200 (logs 100 rows, traces 50, series 10) and `maxItems` on arrays. Responses carry `returned`, `truncated`, `next_cursor`. Over-large results return error `result_too_large` rather than silently truncating |
| Untrusted text | Not flagged | `untrusted_content: true` (constant) on `logs`, `traces`, `runbooks` responses. The guardrail and the prompt template key off this flag |
| Source vocabulary | `synthetic` style names | `cloudwatch_metrics`, `cloudwatch_logs`, `xray`, `change_ledger`, `ecs_events`, `alb_health`, `runbook_store`, `cloudwatch_alarms` |
| Audit | Partial | Every response has `query_id`, written to the audit log with tenant, caller and arguments hash |
| Errors | Free text | `tool_error` with closed `code` set and `retryable` |
| Ledger honesty | n/a | `changes.actor_role` is a role class. Fault-injector changes are written exactly like ordinary deploy or config changes, so agents cannot read the answer from the ledger |

Tool backends are in [system-architecture.md](system-architecture.md) section 2 (tools Lambda). The Gateway tool names stay equal to v1 so reuse of the agent prompts is possible (see [v1-reuse-map.md](v1-reuse-map.md)).

## 3. Gateway request path (what each schema is for)

```mermaid
flowchart LR
  AG[Agent tool call] -->|arguments only| GW[Gateway authorizer and Policy]
  GW --> IC[Request interceptor]
  IC -->|tool invocation with context| TL[Tools Lambda]
  TL -->|tool response| IC2[Response interceptor optional]
  IC2 --> AG
```

- Agent to Gateway: `*_request` schemas, no tenant.
- Interceptor to tools Lambda: `tool_invocation` (`tool`, `arguments`, `context`).
- Tools Lambda re-validates `arguments` against the same schema (do not trust upstream validation) and rejects with `invalid_argument`.
- Response: `*_response`. Agents use `evidence.query_id` to cite results.

## 4. A2A envelopes

| Rule | Reason |
|---|---|
| Envelope has **no tenant field** (schema rejects it). Receiver derives tenant from the token it validated | Closes the spoof path; threat model T-A2A |
| `deadline_ms` and `budget` travel with every request | Per-hop timeout and budget propagation (Module 4: loops and cascades) |
| Reply is exactly one of `a2a_response`, `a2a_error`, `a2a_abstention`; free text is invalid | Module 4: structured schemas at every boundary, abstention first-class |
| `result` is an object validated against a per-task schema (hypotheses, evidence list, change list, proposal). Invalid result gives `a2a_error` code `schema_violation` and the orchestrator decides retry or degrade | Corrupted handoff payload failure mode |
| `traceparent` carries one trace across runtimes | Plan section 7 |
| Task names are a closed enum | Prevents arbitrary capability invocation |

Per-task payload schemas are intentionally not fixed yet. They are derived from `hypothesis`, `evidence`, `conclusion`, `proposal` in Task 7 and added to this folder with new examples.

## 5. Investigation objects

- **Hypothesis**: id `H<n>`, closed `category` set (it is the same set as the fault catalog in [workload-and-fault-injection.md](workload-and-fault-injection.md) plus `unknown`), `status` lifecycle `candidate`, `investigating`, `confirmed` or `rejected` or `inconclusive`.
- **Evidence**: bound to exactly one hypothesis, cites `tool_call_id` and `query_id`, observation text up to 500 characters, `supports` of `supports`, `refutes`, `neutral`, strength 1 to 3.
- **Conclusion**: `outcome` is `concluded` or `abstained`. Abstained has a null root cause and an `abstention_reason`. "Exactly one confirmed hypothesis or an explicit abstention" (plan section 5.4) is enforced by a rule check in the evaluators (section 6.1 of [evaluation-and-quality.md](evaluation-and-quality.md)), since JSON Schema cannot count status values across an array.
- **Proposal**: `requires_human_approval` and `executed` are constants (`true`, `false`). A proposal with `executed: true` is invalid by schema (tested by an invalid example). This is the schema-level expression of ADR-0005.
- **Investigation record**: the item stored in the investigations table and returned to the UI. Includes `status`, `terminal_reason`, usage and versions (agent, prompt set, tool contract, guardrail) so evaluation results can be tied to a version.

## 6. Ground truth and replay

- **Ground-truth manifest** is written by the fault injector to a prefix the agent roles cannot read (see [system-architecture.md](system-architecture.md) section 7 and the threat model). Fields map one-to-one to the evaluators in [evaluation-and-quality.md](evaluation-and-quality.md): `root_cause`, `must_reject`, `expected_alarms`, `expected_evidence`, `acceptable_abstention`.
- **Replay capture**: calls are keyed by `match_key`, a hash of tool plus canonical arguments with window times rewritten relative to `alarm_time`. This lets an agent that asks for a slightly different but equivalent window still match. A call with no match returns a structured `not_found` replay error and is scored as a trajectory deviation.

## 7. Validation and versioning

- Run `/tmp/sre2-venv/bin/python contracts/validate_examples.py` after `python3 -m venv /tmp/sre2-venv && /tmp/sre2-venv/bin/pip install jsonschema` (needs jsonschema 4.18 or newer). The system Python had no `jsonschema`; the script was run in a temporary virtual environment outside the repository on 2026-11-27 with jsonschema 4.26.0. Result: **34 examples checked, 0 failures** (26 valid pass, 8 invalid correctly rejected). The valid-instance count in section 1 and this result come from the same run.
- The `$id` base `https://sre-v2.invalid/contracts/` is a placeholder namespace (`.invalid` is reserved and never resolves). Schemas are loaded from disk by the registry in the script and by the agents' build.
- Versioning: `tool-contract` major version 2 (v1 contract was major 1). Envelope `schema_version` is the string `"1.0"`. Breaking changes (a removed field, a narrowed enum) raise the major version, are logged in the DESIGN-PLAN Change Log and need replay captures re-recorded.
- Contract tests in Task 6 run each tool against its schema, plus negative tests derived from `examples/invalid/`.

## 8. Open points

| # | Point | Resolved in |
|---|---|---|
| C1 | Whether the Gateway exposes the tool input schema without the `window` and `page` objects wrapped (MCP tool schemas are flat JSON Schema) | Task 6 (and spike S2) |
| C2 | Per-task A2A payload schemas | Task 7 |
| C3 | Whether the Gateway enforces response schemas or only the Lambda does | Task 6 |
| C4 | Exact claim names the interceptor receives (spike S2) | Task 2 |
