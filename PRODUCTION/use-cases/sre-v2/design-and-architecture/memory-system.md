# Memory system
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [multi-tenancy.md](multi-tenancy.md); [system-architecture.md](system-architecture.md) section 6; D3, D24; spike S8

Memory is designed in tiers (module 7). Each tier states what is stored, where, for how long, who may read and write it, and how it is deleted.

## 1. Tier map
| Tier | Content | Store | Lifetime | Reader and writer |
|---|---|---|---|---|
| T1 In-context | The current prompt window | Model | One call | The node that builds it |
| T2 Session | Graph state and step history for one agent run | LangGraph checkpointer (choice by S8: `AgentCoreMemorySaver` or `DynamoDBSaver`) | 7 days TTL | The agent for that investigation |
| T3 Shared coordination | Investigation record: hypotheses, evidence references, status, conclusion, proposal | DynamoDB investigations table | 90 days TTL | Supervisor writes; investigator and specialists write their own attribute sets; BFF reads |
| T4 Chat | Follow-up conversation | DynamoDB chat table | 7 days TTL | BFF and the chat node |
| T5 Long-term | Reflections and facts from concluded investigations | AgentCore Memory (episodic with reflection, semantic, summary) | Per-tenant expiry (default 90 days) | Supervisor reads at intake; writes after conclusion |
| T6 Governance | Memory audit log, deletion receipts | S3 audit bucket | 1 year | Platform operator |

## 2. Session memory and the checkpointer
- Thread id `{tenant_id}:{investigation_id}:{agent}`. State is serialized with the typed Pydantic models; schema version is stored with each checkpoint.
- AgentCore Runtime V2 gives each session its own microVM, so process memory is not durable. The checkpointer is the only durable session state.
- Default is `DynamoDBSaver` with large payloads offloaded to S3 and a 7-day TTL; the role is scoped by leading-key (D24). `AgentCoreMemorySaver` is chosen only if S8 shows correct resume, acceptable per-node overhead, and a tenant-scoped access path.
- On resume, the graph re-validates tenant and revocation flags before any step, because the token is not stored in the checkpoint.
- Checkpoints never contain credentials, raw tokens, or full tool payloads (references only).

## 3. Shared coordination memory (investigations table)
Rules from module 7:
1. Single-table design, partition key `TENANT#<id>`, sort key `INV#<id>` with item types `META`, `HYP#`, `EVID#`, `CONC`, `PROP`, `STEP#`.
2. **Conditional writes** (`attribute_not_exists` or version check) so two agents cannot overwrite each other. Version attribute on every item.
3. **Strongly consistent reads** for coordination state (status, budget); eventually consistent reads for list views.
4. **Schema version** on every item; readers reject unknown major versions.
5. **Per-agent IAM scoping**: each agent role may write only its own item types under the tenant's leading key. The supervisor role writes `META`, `CONC`; the investigator writes `HYP#`, `CONC` draft; specialists write `EVID#` of their own agent; the proposal agent returns data and does not write.
6. Every item carries `tenant_id`, `classification`, `retention_class`, `created_by_agent`, `agent_version`.
7. Evidence items hold references and a short summary, never full log lines beyond a capped sample, and are screened by the guardrail before write.

## 4. Chat history window
The on-demand chat is bounded by tokens, not turns.
| Part | Budget |
|---|---|
| System prompt and tool schema | fixed |
| Investigation summary (conclusion, top evidence, proposal) | up to 1,500 tokens, regenerated when the record changes |
| Rolling summary of older turns | up to 800 tokens, produced by the small model |
| Last k turns verbatim | k = 6, capped at 2,500 tokens |
When the budget is exceeded the oldest verbatim turns are folded into the rolling summary. A user message is screened by the guardrail first. Chat can read the investigation record and may call the same read tools within the chat budget; it cannot write long-term memory.

## 5. Long-term memory (AgentCore Memory)
| Aspect | Design |
|---|---|
| Strategy | AgentCore built-in episodic extraction with reflection, plus semantic and summary strategies (VERIFIED as supported in the service). A self-managed alternative (our own structured record in DynamoDB) is the fallback if per-tenant isolation or deletion proves inadequate |
| What is stored | Structured records only: symptom signature, confirmed cause category, evidence kinds that decided it, fix that was proposed, confidence, outcome label if a human gives one. No raw logs |
| Actor and namespace | Actor id `{tenant}:{agent}:{user}` for session events; namespaces `/tenant/<id>/...` for extracted records; one tenant never queries another's namespace; the memory wrapper checks the tenant on every call |
| Write path | `concluded` runs only, confidence above the threshold, content is a validated structured record, passes the guardrail (prompt-attack and PII checks), is tagged with tenant, classification and retention class |
| Read path | Supervisor retrieves at most 5 episodes by similarity to the seed signals; results are bounded, labeled untrusted, and screened |
| PII | Logs can contain user data. Data protection masking applies at log ingestion; the memory write path redacts again with guardrail PII filters before storage |
| Poisoning | A memory record that contains imperative text, URLs or tool names is rejected on write and flagged by a detection (see [observability-and-telemetry.md](observability-and-telemetry.md)). Records are never treated as instructions |
| Staleness | Each record has `created_at` and `last_confirmed_at`; retrieval prefers recent records; deletion by expiry |
| Quotas | Records per tenant capped; oldest low-confidence records expire first |

## 6. Governance, retention and right to delete
| Item | Design |
|---|---|
| Retention classes | `session` 7 days, `evidence` 90 days, `memory` 90 days default per tenant, `audit` 1 year |
| Deletion by investigation | Delete items by key; delete checkpoints by thread prefix; delete derived memory records by `source_investigation_id` tag |
| Deletion by tenant | Registry-driven job enumerates all stores in [multi-tenancy.md](multi-tenancy.md) section 3, deletes, and writes a signed receipt (counts per store) |
| Test | `verify.sh` runs a create-then-delete cycle for a test tenant and checks zero residual keys |
| Access log | Reads and writes of long-term memory are logged with tenant, agent, investigation id and record ids |

## 7. Retrieval design choices
| Question | Decision |
|---|---|
| Hybrid (keyword plus vector) retrieval for runbooks | Decided in [data-and-retrieval.md](data-and-retrieval.md) |
| Service dependency graph | Not needed for three services: a small dependency record per service in the tenant config suffices; a graph database would add always-on cost |
| Cache | Per-investigation read-through cache of tool results keyed by query hash, so repeated identical queries are not re-run (saves tool cost and keeps evidence consistent) |

## 8. Failure and recovery
| Failure | Behavior |
|---|---|
| Checkpoint write fails | Node fails; retry; if repeated, investigation `timed_out` with `internal_error` |
| Corrupt or unknown-version checkpoint | Start fresh with the investigation record as the source of truth; record the event |
| Memory service unavailable | Investigation proceeds without episodes; flag `memory_unavailable` in the record |
| Concurrent writes | Conditional write failure triggers re-read and one retry |

## Pillars
| Pillar | Stance |
|---|---|
| Security | Tenant keys, IAM leading-key, guardrail on write, redaction, poisoning detection |
| Reliability | Checkpoints, conditional writes, degrade without memory |
| Operational Excellence | Schema versions, tested delete path, access log |
| Performance Efficiency | Bounded windows, summaries, cache, single-partition reads |
| Cost Optimization | TTLs everywhere; structured small records; Haiku for summaries |
| Sustainability | Expiry by default; no always-on search cluster |

## Decisions and open items
D3, D24. Open: S8 (saver choice), AgentCore Memory isolation controls (UNVERIFIED), confidence threshold calibration.
