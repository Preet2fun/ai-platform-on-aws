# Data and retrieval
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [memory-system.md](memory-system.md); [tools-and-gateway.md](tools-and-gateway.md). Modules 9 (data pipelines and lineage) and 10 are not yet supplied; this document is designed from first principles and revisited when they arrive.

## 1. Data the agents use
| Dataset | Origin | Freshness | Tenant scope | Access |
|---|---|---|---|---|
| Metrics, logs, traces | Real workload telemetry in CloudWatch and X-Ray | Seconds to minutes | Per tenant dimension or field | `metrics`, `logs`, `traces` tools |
| Change ledger | EventBridge rules for ECS deployments, SSM parameter changes, CloudTrail management events, fault-injector actions | Near real time | Per tenant | `changes`, `events` tools |
| Alarm context | CloudWatch alarm state and history | Real time | Per tenant (alarm tags) | `alarm_context` tool |
| Runbook corpus | Authored markdown stored in S3, per tenant and shared | Versioned | Shared and per tenant | `runbooks` tool |
| Past investigations | Investigation records and long-term memory | After conclusion | Per tenant | Supervisor and memory wrapper |
There is no synthetic data. Evaluation cases are captures of real telemetry plus ground truth recorded at injection time ([evaluation-and-quality.md](evaluation-and-quality.md)).

## 2. Change ledger pipeline
```mermaid
flowchart LR
  E1[ECS service events] --> EB[EventBridge]
  E2[SSM parameter changes] --> EB
  E3[CloudTrail management events] --> EB
  E4[Fault injector actions] --> EB
  EB --> L[Ledger Lambda]
  L --> D[Changes table]
```
| Rule | Design |
|---|---|
| Normalization | Each event becomes a record: `ts`, `tenant_id`, `service`, `kind` (deploy, config, scale, fault, other), `actor`, `summary`, `source_event_id`, `schema_version` |
| Tenant tagging | From resource tags or the SSM parameter path `/sre2/<env>/<tenant>/...`; events without a resolvable tenant go to a `platform` partition, visible only to platform roles |
| Idempotency | Key is the source event id; duplicates ignored by conditional write |
| Ordering | By event time with ingestion time stored; late events are inserted by time |
| Retention | 30 days TTL |
| Lineage | Each record keeps the source event id and ingestion time, so an evidence item citing it can be traced back |
| Quality checks | Daily check that deploy events match ECS service history counts; alarm when the ledger lags more than 5 minutes |

## 3. Runbook corpus (module 5 corpus rules)
| Rule | Design |
|---|---|
| Relevance | Only runbooks for services and alarm types that exist in the workload |
| Accuracy | Each runbook has an owner and a `reviewed_at`; a review older than 90 days is flagged; the agent output cites runbook id and version |
| Freshness | `updated_at` is stored and shown; retrieval prefers newer versions; superseded versions are archived not deleted |
| Coverage | Low-confidence retrievals (top score below threshold) are logged as coverage gaps; the platform operator reviews the list weekly |
| Chunking | By document type: procedures by step group, troubleshooting by symptom section, reference by heading. Target 300 to 500 tokens, overlap by heading context |
| Metadata | `runbook_id`, `version`, `service`, `symptom_tags`, `tenant_scope` (shared or tenant), `updated_at`, `source_uri` |
| Ingestion | `scripts/ingest-runbooks.sh`: validate front matter, chunk, write chunks to S3 with manifest, record a digest. Chunks are screened by the guardrail for injection text before they become retrievable |
| Provenance | Retrieval results include source and version; conclusions that use a runbook cite it |

## 4. Retrieval design
Runbooks and logs are identifier heavy (error codes, config keys, version strings). Pure vector search is weak on these.
| Option | Cost profile | Verdict |
|---|---|---|
| Keyword plus metadata filter over an index file in S3, loaded by the tools Lambda | No always-on cost | **Chosen for the first release**: corpus is small (tens of documents) |
| Hybrid with embeddings (Bedrock embedding model, vectors stored in S3 and scored in Lambda) | Pay per use; small | Added if baseline shows keyword misses; embedding cost is tiny |
| Managed vector search cluster | Always-on cost | Rejected for this budget |
Retrieval returns at most 5 chunks, each capped, with the score, and applies the tenant scope filter (shared plus the caller's tenant). Existing RAG use cases are not used (D10).

## 5. Telemetry retrieval specifics
- Logs Insights query templates are the only path to log content (see [tools-and-gateway.md](tools-and-gateway.md)). Log lines are structured JSON from the workload with fields `ts`, `tenant_id`, `service`, `level`, `msg`, `trace_id`, `error_code`.
- Sampling: when a query would exceed the row cap, the template returns aggregate counts by `error_code` plus the top-N exemplars, so the model sees patterns instead of a truncated slice.
- Time alignment: all tools accept ISO 8601 in UTC and echo the exact window used, so evidence is comparable.
- Clock: workload tasks use the AWS time sync service; skew is not expected to exceed one second.

## 6. Lineage and provenance
Every evidence item stores: tool, `query_id`, window, row count, retrieval time, source (log group, metric namespace, ledger record ids, runbook id and version). Every conclusion cites evidence ids. The UI shows the chain from conclusion to hypothesis to evidence to source query. This is the audit answer to "why did the agent say that".

## 7. Data quality and drift checks
| Check | Frequency | Action |
|---|---|---|
| Workload emits tenant field on 100 percent of log lines | Hourly metric filter | Alarm; investigation of the app |
| Ledger lag | 5 minutes | Alarm |
| Runbook review age | Daily | Flag in dashboard |
| Retrieval coverage gaps | Weekly | Review list |
| Schema drift of log fields | On deploy | `verify.sh` contract test on a sample |

## Pillars
| Pillar | Stance |
|---|---|
| Security | Tenant tagging at ingestion; guardrail on chunks; platform partition isolated |
| Reliability | Idempotent ingestion; lag alarms; graceful miss (empty result is valid evidence) |
| Operational Excellence | Provenance on every item; scripted ingestion; coverage review |
| Performance Efficiency | Keyword index, aggregates before samples, caps |
| Cost Optimization | No search cluster; pay-per-use embeddings only if needed |
| Sustainability | Small corpus, TTL on the ledger |

## Decisions and open items
D3, D10. Open: hybrid retrieval decision after baseline; CloudTrail event delivery latency (UNVERIFIED; measure in the workload phase); Modules 9 and 10 to revise.
