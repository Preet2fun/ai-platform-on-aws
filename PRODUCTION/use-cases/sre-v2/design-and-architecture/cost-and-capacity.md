# Cost and capacity

Status: Draft v1.0 (migrated from the first design pass) | Date: 2026-11-27 | Depends on: [network-and-infrastructure.md](network-and-infrastructure.md); [evaluation-and-quality.md](evaluation-and-quality.md); [../PLAN.md](../PLAN.md) section 2. Edge protection (WAF) adds about 10 USD per month (UNVERIFIED list price)

Purpose: replace the "unverified until Task 1" estimates in DESIGN-PLAN section 10 with a priced model.
Nothing here provisions anything. Arithmetic is reproducible with [cost-model-calc.py](../scripts/cost-model-calc.py).

Reading rules:
- **VERIFIED** = unit price read on 2026-11-27 from the AWS Price List API (`aws pricing get-products`, read-only, us-east-1) or from an AWS pricing page, as stated in the Source column.
- **UNVERIFIED** = not read from an AWS source in this pass. The row says how you can verify it. UNVERIFIED rows are excluded from the "verified" totals and carried as a separate range.
- A unit price can be VERIFIED while the **quantity** is an **ASSUMPTION**. Quantities are listed in section 3 and 4. Totals are therefore estimates built from verified prices, not quotes.
- Prices change. Re-run the checks before provisioning (section 9).

## 1. Method and limits

1. AWS pricing pages were fetched first. Several pages render prices with JavaScript placeholders (Cognito, SQS, EventBridge, CloudWatch), so their numbers are not in the fetched HTML. The AgentCore pricing page did render and includes worked examples.
2. The Price List API was then queried (service codes `AmazonBedrockAgentCore`, `AmazonBedrockFoundationModels`, `AmazonBedrock`, `AmazonCognito`, `AmazonCloudWatch`, `AmazonEC2` (NAT), `AWSELB`, `AmazonECS`, `AmazonECR`, `AmazonS3`, `AmazonDynamoDB`, `AWSLambda`, `AWSEvents`, `awskms`, `AWSSecretsManager`, `AmazonRoute53`, `AWSXRay`, `AWSBudgets`). Command pattern, read-only:
   `AWS_PROFILE=agentcore AWS_PAGER="" aws pricing get-products --region us-east-1 --service-code <code> --filters Type=TERM_MATCH,Field=regionCode,Value=us-east-1 ...`
3. Gotcha for whoever repeats this: pass all filters after a single `--filters` flag. A repeated `--filters` flag silently keeps only the last filter.
4. No price was guessed. Where the API and pages gave nothing, the row is UNVERIFIED.
5. Currency USD, region us-east-1, on-demand, no discounts, no free-tier credits. Free tiers are noted but not subtracted unless stated.

## 2. Unit price register

### 2.1 VERIFIED

| Item | Unit price | Unit | Source | Checked |
|---|---|---|---|---|
| NAT gateway, hours | 0.045 | per hour | Price List `AmazonEC2` (NatGateway-Hours); https://aws.amazon.com/vpc/pricing/ | 2026-11-27 |
| NAT gateway, data processed | 0.045 | per GB | Price List `AmazonEC2` (NatGateway-Bytes) | 2026-11-27 |
| Public IPv4, in use | 0.005 | per address-hour | Price List `AmazonVPC` (PublicIPv4:InUseAddress) | 2026-11-27 |
| Application Load Balancer | 0.0225 | per hour | Price List `AWSELB` (LoadBalancerUsage); https://aws.amazon.com/elasticloadbalancing/pricing/ | 2026-11-27 |
| ALB LCU | 0.008 | per LCU-hour | Price List `AWSELB` (LCUUsage) | 2026-11-27 |
| Fargate ARM64 vCPU | 0.03238 | per vCPU-hour | Price List `AmazonECS` (Fargate-ARM-vCPU-Hours:perCPU); https://aws.amazon.com/fargate/pricing/ | 2026-11-27 |
| Fargate ARM64 memory | 0.00356 | per GB-hour | Price List `AmazonECS` (Fargate-ARM-GB-Hours) | 2026-11-27 |
| ECR storage | 0.10 | per GB-month | Price List `AmazonECR` (TimedStorage-ByteHrs) | 2026-11-27 |
| S3 Standard, first 50 TB | 0.023 | per GB-month | Price List `AmazonS3` (TimedStorage-ByteHrs) | 2026-11-27 |
| S3 PUT/COPY/POST/LIST | 0.005 | per 1,000 requests | Price List `AmazonS3` (Requests-Tier1) | 2026-11-27 |
| S3 GET | 0.0004 | per 1,000 requests | Price List `AmazonS3` (Requests-Tier2, 0.004 per 10,000) | 2026-11-27 |
| DynamoDB on-demand write | 0.625 | per million WRU | Price List `AmazonDynamoDB` (WriteRequestUnits) | 2026-11-27 |
| DynamoDB on-demand read | 0.125 | per million RRU | Price List `AmazonDynamoDB` (ReadRequestUnits) | 2026-11-27 |
| DynamoDB storage | 0.25 | per GB-month beyond first 25 GB free | Price List `AmazonDynamoDB` (TimedStorage-ByteHrs) | 2026-11-27 |
| Lambda ARM requests | 0.20 | per million | Price List `AWSLambda` (Request-ARM) | 2026-11-27 |
| Lambda ARM compute, tier 1 | 0.0000133334 | per GB-second | Price List `AWSLambda` (Lambda-GB-Second-ARM) | 2026-11-27 |
| EventBridge custom events | 1.00 | per million | Price List `AWSEvents` (Event-64K-Chunks, custom events) | 2026-11-27 |
| EventBridge scheduled invocations | 1.00 per million; first 14 million free | | Price List `AWSEvents` (ScheduledInvocation) | 2026-11-27 |
| CloudWatch Logs ingest, custom, Standard class | 0.50 | per GB | Price List `AmazonCloudWatch` (DataProcessing-Bytes); https://aws.amazon.com/cloudwatch/pricing/ | 2026-11-27 |
| CloudWatch Logs storage | 0.03 | per GB-month | Price List `AmazonCloudWatch` (TimedStorage-ByteHrs) | 2026-11-27 |
| Logs Insights data scanned | 0.005 | per GB scanned | Price List `AmazonCloudWatch` (DataScanned-Bytes) | 2026-11-27 |
| Logs data protection | 0.12 | per GB scanned | Price List `AmazonCloudWatch` (DataProtection-Bytes); matches DESIGN-PLAN section 3 | 2026-11-27 |
| CloudWatch custom metric, first 10,000 | 0.30 | per metric-month | Price List `AmazonCloudWatch` (MetricMonitorUsage) | 2026-11-27 |
| CloudWatch standard alarm | 0.10 | per alarm metric-month | Price List `AmazonCloudWatch` (AlarmMonitorUsage) | 2026-11-27 |
| CloudWatch composite alarm | 0.50 | per alarm-month | Price List `AmazonCloudWatch` (CompositeAlarmMonitorUsage) | 2026-11-27 |
| CloudWatch GetMetricData | 0.01 | per 1,000 metrics requested | Price List `AmazonCloudWatch` (GMD-Metrics) | 2026-11-27 |
| Application Signals data ingested, first 10 TB | 0.35 | per GB | Price List `AmazonCloudWatch` (Application-Signals-Bytes) | 2026-11-27 |
| Application Signals, first 100M signals | 1.50 | per million signals | Price List `AmazonCloudWatch` (Application-Signals) | 2026-11-27 |
| X-Ray traces stored | 0.000005 | per trace (100k/month free per DESIGN-PLAN section 3) | Price List `AWSXRay` (XRay-TracesStored); matches plan | 2026-11-27 |
| X-Ray spans indexed | 0.00000075 | per span indexed | Price List `AmazonCloudWatch` (XRay-Spans-Indexed) | 2026-11-27 |
| AgentCore span ingestion (Observability) | 0.35 | per GB | https://aws.amazon.com/bedrock/agentcore/pricing/ (worked example) | 2026-11-27 |
| AgentCore event logging (Observability) | 0.50 | per GB | same page, worked example | 2026-11-27 |
| KMS customer managed key | 1.00 | per key-month | Price List `awskms` (KMS-Keys) | 2026-11-27 |
| KMS requests | 0.03 | per 10,000 requests | Price List `awskms` (KMS-Requests) | 2026-11-27 |
| Secrets Manager secret | 0.40 | per secret-month | Price List `AWSSecretsManager` | 2026-11-27 |
| Secrets Manager API calls | 0.05 | per 10,000 calls | Price List `AWSSecretsManager` | 2026-11-27 |
| Route 53 hosted zone | 0.50 | per zone-month (first 25) | Price List `AmazonRoute53` (HostedZone) | 2026-11-27 |
| Route 53 standard queries | 0.40 | per million (first billion) | Price List `AmazonRoute53` (DNS-Queries) | 2026-11-27 |
| Cognito Essentials, direct users | 0.015 per MAU above 10,000 free | | https://aws.amazon.com/cognito/pricing/ (page text) | 2026-11-27 |
| Cognito SAML or OIDC federated users | 0.015 per MAU above 50 free | | same page; matches DESIGN-PLAN section 3 | 2026-11-27 |
| Cognito M2M token request, tier 1 | 0.00225 | per token request | Price List `AmazonCognito` (CUPM2MTokenRequestsFull); page states no free tier for M2M token requests | 2026-11-27 |
| Cognito M2M token request, tier 2 / tier 3 | 0.0015 / 0.001125 | per token request | same; **tier boundaries not shown** (see UNVERIFIED U6) | 2026-11-27 |
| Cognito M2M app client | 0.00 | per client | Price List `AmazonCognito` (CUPM2MAppClientsFull) | 2026-11-27 |
| AgentCore Runtime vCPU (Runtime v2, consumption) | 0.1276 | per vCPU-hour, active CPU only | Price List `AmazonBedrockAgentCore` (Runtime:Consumption-based:vCPU-v2); page worked example uses 0.1276 | 2026-11-27 |
| AgentCore Runtime memory (Runtime v2, consumption) | 0.0169 | per GB-hour, idle memory reclaimed after 120 s | Price List (Memory-v2); same page | 2026-11-27 |
| AgentCore Runtime committed baseline | 0.0997 vCPU-hour; 0.0132 GB-hour | | Price List (Committed-baseline, v2). Not used in this design | 2026-11-27 |
| AgentCore Runtime classic (non-v2) consumption | 0.0895 vCPU-hour; 0.00945 GB-hour | | Price List. Listed to show v2 costs more per unit | 2026-11-27 |
| AgentCore Memory, short-term ingest | 1.00 | per GB, 12 KB minimum and 64 KB maximum per event | AgentCore pricing page | 2026-11-27 |
| AgentCore Memory, short-term retrieval | 0.20 | per GB | same | 2026-11-27 |
| AgentCore Memory, short-term storage | 0.10 | per GB-month | same | 2026-11-27 |
| AgentCore Memory, long-term storage, built-in strategies | 0.75 | per 1,000 records per month | same (worked example) | 2026-11-27 |
| AgentCore Memory, long-term storage, custom / override strategies | 0.25 | per 1,000 records per month, plus your model usage | same | 2026-11-27 |
| AgentCore Memory, long-term retrieval | 0.50 | per 1,000 retrievals | same | 2026-11-27 |
| AgentCore Gateway invocation | 0.000005 | per invocation (5 per million) | Price List (Gateway:API-Invocations) | 2026-11-27 |
| AgentCore Gateway search / tool indexing | 0.000025 per search; 0.0002 per tool-index-month | | Price List | 2026-11-27 |
| AgentCore Policy authorization | 0.000025 | per authorization request | Price List; page example (500K requests = 12.50) | 2026-11-27 |
| AgentCore Policy NL authoring | 130 per million input tokens | | Price List (Generation-Input-Tokens); one-time authoring only | 2026-11-27 |
| AgentCore Identity | 0 when used through Runtime or Gateway | | AgentCore pricing page | 2026-11-27 |
| AgentCore Evaluations built-in, input / output | 2.40 per 1M input tokens; 12.00 per 1M output tokens (tier 1) | | Price List (Evaluations:BuiltIn Tier1); page example. Model cost included | 2026-11-27 |
| AgentCore Evaluations built-in, tier 2 | 1.80 per 1M input; 9.00 per 1M output | | Price List (Tier2). Tier threshold not read | 2026-11-27 |
| AgentCore Evaluations custom evaluator | 1.50 | per 1,000 evaluations, plus your own model usage | Price List (CustomEvaluators:Tier1 = 0.0015 each); page | 2026-11-27 |
| AgentCore batch evaluations | 25% discount on Evaluations rates | | AgentCore pricing page | 2026-11-27 |
| Bedrock Claude Sonnet 4.5, global profile | 3.00 in / 15.00 out | per 1M tokens | Price List `AmazonBedrockFoundationModels` (InputTokenCount_Global, OutputTokenCount_Global) | 2026-11-27 |
| Bedrock Claude Sonnet 4.5, geo/regional profile | 3.30 in / 16.50 out | per 1M tokens | same (InputTokenCount, OutputTokenCount) | 2026-11-27 |
| Bedrock Claude Haiku 4.5, global | 1.00 in / 5.00 out | per 1M tokens | same | 2026-11-27 |
| Bedrock Claude Haiku 4.5, geo/regional | 1.10 in / 5.50 out | per 1M tokens | same | 2026-11-27 |
| Bedrock Claude Opus 4.5, global | 5.00 in / 25.00 out | per 1M tokens | same | 2026-11-27 |
| Bedrock Nova 2.0 Pro, global | 1.25 in / 10.00 out | per 1M tokens (0.00125 and 0.010 per 1K) | Price List `AmazonBedrock` (Nova2.0Pro text tokens, cross-region-global) | 2026-11-27 |
| Bedrock Nova 2.0 Lite, global | 0.30 in / 2.50 out | per 1M tokens | same | 2026-11-27 |
| Bedrock Guardrails content filters | 0.15 | per 1,000 text units | Price List `AmazonBedrock` (Guardrail-ContentPolicyUnitsConsumed) | 2026-11-27 |
| Bedrock Guardrails denied topics | 0.15 | per 1,000 text units | same (TopicPolicyUnitsConsumed) | 2026-11-27 |
| Bedrock Guardrails sensitive information (paid units) | 0.10 | per 1,000 text units | same (SensitiveInformationPolicyPaidUnitsConsumed) | 2026-11-27 |
| Bedrock Guardrails contextual grounding | 0.10 | per 1,000 text units | same (ContextualGroundingPolicyUnitsConsumed) | 2026-11-27 |
| AWS Budgets action-enabled budget | 0.10 | per budget-day | Price List `AWSBudgets` (ActionEnabledBudgetsUsage) | 2026-11-27 |

Observations from the verified register:
- **Runtime v2 costs more per unit than classic** (0.1276 vs 0.0895 per vCPU-hour; 0.0169 vs 0.00945 per GB-hour). DESIGN-PLAN section 3 says the design uses platform V2 (microVM). The extra unit price is small in absolute terms (about 0.01 per investigation, section 4). Decision about V2 versus classic is therefore not cost-driven.
- **The `us.` geo inference profile that v1 uses as default costs 10% more** than the global profile for Claude models (3.30 vs 3.00 per million input tokens). Using the global profile is a 10% saving but changes data-residency posture. Raised as open question Q3.
- **AgentCore built-in evaluators are the most expensive per token** (2.40 per million input). One built-in evaluator over a 30,000-token trace costs about 0.072 input plus 0.004 output. Online evaluation at 100% sampling with 3 evaluators adds about 0.23 per investigation (section 4). Sampling and our own cheaper evaluators are the cost lever.

### 2.2 UNVERIFIED

| # | Item | Why unverified | Working assumption (clearly an assumption) | How you can verify |
|---|---|---|---|---|
| U1 | SQS Standard queue price | Pricing page renders prices with JavaScript; Price List API returned no rows for `AmazonSQS` in this pass | Free-tier-sized volume, treated as under 1.00 per month | Open https://aws.amazon.com/sqs/pricing/ in a browser, or AWS Pricing Calculator |
| U2 | CloudWatch dashboards | Not present in the API rows returned; page numbers not rendered | 4 dashboards, 0 to 12 per month | https://aws.amazon.com/cloudwatch/pricing/ in a browser (Dashboard section) |
| U3 | Route 53 domain registration | The public CSV returned Access Denied; no API row | One-time yearly fee, assumed 10 to 20 per year | Route 53 console, "Register domain", shows the price per TLD before purchase |
| U4 | ACM public certificate | No price row found for public certs (only private CA rows) | Treated as no charge when used with ALB | https://aws.amazon.com/certificate-manager/pricing/ |
| U5 | CloudWatch Transaction Search span ingestion and indexing | API shows spans-indexed rate (0.00000075 per span) and Application Signals GB rate, but the mapping of Transaction Search to those rows and the free indexing percentage are not confirmed. This is spike S7 | Counted at the Application Signals rate (0.35 per GB) plus 1 percent indexing free | CloudWatch console, Transaction Search settings page; spike S7 measures actual bytes |
| U6 | Cognito M2M tier boundaries | API lists tier 1/2/3 rates without the volume thresholds | Tier 1 rate (0.00225) used for all token requests (conservative) | Cognito pricing page M2M section in a browser |
| U7 | Guardrails "text unit" size | Price List gives price per 1,000 text units but not the unit definition | 1 text unit = up to 1,000 characters (as documented in Bedrock Guardrails docs, not re-read here) | https://aws.amazon.com/bedrock/pricing/ Guardrails section |
| U8 | Memory strategy model usage | Page says self-managed strategies run "in your account using your choice of model"; whether built-in episodic reflection model cost is included is not stated | Built-in strategies: included. Custom: add Haiku usage | AgentCore pricing page memory section; spike S8 compares bills |
| U9 | Data transfer: internet egress, inter-AZ, NAT to AgentCore | Not queried | Egress under 5 GB per month (UI and API responses); inter-AZ treated as 0.01 per GB each way, small | https://aws.amazon.com/ec2/pricing/on-demand/ Data Transfer section |
| U10 | Cloud Map or ECS Service Connect charges for service discovery | Not queried | Zero to a few dollars per month | https://aws.amazon.com/cloud-map/pricing/ |
| U11 | Budgets: cost-tracking budgets beyond the free allowance | Only action-enabled rate verified | We use 2 to 3 cost budgets, no actions | https://aws.amazon.com/aws-cost-management/aws-budgets/pricing/ |
| U12 | AgentCore Evaluations tier threshold (tier 1 vs 2) | Rates read, threshold not read | Tier 1 used (conservative) | AgentCore pricing page, Evaluations section |
| U13 | Prompt caching savings on Bedrock | Price List has cache read/write rows per model but I did not map them per model and the agents may not use caching | No caching assumed in the totals; cache read for Claude is roughly one tenth of input price per the rows seen, which makes it a candidate lever | Bedrock pricing page, prompt caching section; test in Task 7 |
| U14 | LCU consumption of our ALB | Depends on traffic | 1 LCU average | ALB CloudWatch metric `ConsumedLCUs` after Task 4 |
| U15 | CloudWatch Application Signals sidecar resource sizes on Fargate | Sizing guidance not read | Instrumented tasks sized 0.5 vCPU and 1 GB | AWS docs for Application Signals on ECS |

## 3. Always-on baseline (a)

Footprint, from [system-architecture.md](system-architecture.md): 1 VPC, 1 NAT gateway, 1 ALB (2 AZ), 5 Fargate ARM64 tasks, KMS, DynamoDB, CloudWatch, Cognito, Route 53, ECR, S3. AgentCore runtimes, Gateway, Memory and Policy have no always-on fee in the verified rows; they bill per use.

Assumptions (ASSUMPTION = needs measurement in Task 4):
- Hours per month: 730 for "24x7"; section 6 varies it.
- Fargate: 3 instrumented services (storefront, inventory, orders-worker) at 0.5 vCPU and 1 GB each (includes the telemetry sidecar, U15), plus the agent UI/BFF and load generator at 0.25 vCPU and 0.5 GB each. One task per service (dev, single AZ placement accepted, same as the single NAT).
- 10 GB per month of CloudWatch log ingest (about 3 requests per second across tenants, about 1.2 KB of log lines per request).
- 60 custom metrics (per tenant and service dimensions), 35 standard alarms and 3 composite alarms.
- Application Signals and traces: 5 GB ingested per month, 400,000 traces stored (sampling reduced).
- 3 KMS keys, 6 secrets, 1 hosted zone.

Result (script output, section "a"). USD per month, **verified unit prices times assumed quantities**:

| Line | Per month at 730 h | Pausable? |
|---|---|---|
| NAT gateway hours | 32.85 | Yes (delete NAT) |
| Public IPv4 (2 ALB + 1 NAT) | 10.95 | Yes (released with ALB and NAT) |
| ALB hours | 16.43 | Yes (delete ALB) |
| ALB LCU (1 LCU assumed) | 5.84 | Yes |
| Fargate ARM64, 5 tasks | 57.67 | Yes (scale to 0) |
| **Pausable subtotal** | **123.73** | |
| CloudWatch logs ingest (10 GB) | 5.00 | No |
| CloudWatch logs storage (10 GB) | 0.30 | No |
| Logs data protection (10 GB) | 1.20 | No |
| Custom metrics (60) | 18.00 | No |
| Alarms (35 standard, 3 composite) | 5.00 | No |
| Application Signals ingest (5 GB) | 1.75 | No (stop load generator to reduce) |
| X-Ray (400k stored, 100k free) | 1.50 | No |
| KMS (3 keys, 100k requests) | 3.30 | No |
| Secrets Manager (6) | 2.40 | No |
| Route 53 zone | 0.50 | No |
| ECR (3 GB) | 0.30 | No |
| S3 (5 GB) | 0.11 | No |
| DynamoDB on-demand | 1.00 | No |
| Lambda, EventBridge, SQS (SQS price unverified U1) | 1.00 | No |
| Cognito M2M tokens (1,000 at 0.00225) | 2.25 | No |
| **Fixed subtotal** | **43.62** | |
| **Total at 24x7** | **167.35** | |

Not in the total (UNVERIFIED, carry as a range): dashboards U2 (0 to 12), domain U3 (about 1 to 2 per month amortised), data transfer U9, service discovery U10, budgets U11. **Add 5 to 20 per month as an unverified allowance.**

Sensitivity: if instrumented tasks need 1 vCPU and 2 GB (U15), Fargate rises from 57.67 to about 111. NAT data processing at 0.045 per GB adds 0.045 per GB of image pulls and API traffic; 20 GB per month adds about 0.90.

Comparison with the plan: DESIGN-PLAN section 10 allocated about 525 to always-on infrastructure. At 24x7 for 4 months the verified-price estimate is 669 (section 6), above that bucket. With pause/resume at 300 hours per month it is 378. See section 8.

## 4. Variable cost per investigation (b)

### 4.1 Formula

```
cost_investigation =
    sum over agent steps i of ( in_tokens_i * price_in(model_i) + out_tokens_i * price_out(model_i) ) / 1,000,000
  + tool_outputs * ( 300 out + 3,000 in ) on the small model            (summarise each tool output)
  + guardrail_text_units / 1000 * (content + topics + sensitive) rates
  + runtime_active_cpu_s/3600 * 0.1276 + runtime_gb_s/3600 * 0.0169
  + tool_calls * (gateway 0.000005 + policy 0.000025)
  + memory (events * 12 KB * 1.00 per GB + retrievals * 0.50 per 1,000)
  [+ online_eval = evaluators * (in_tokens * 2.40 + out_tokens * 12.00) / 1,000,000]     optional, sampled
  [+ judge = (judge_in * price_in + judge_out * price_out) / 1,000,000]                    optional, sampled
```

### 4.2 Token parameters (ASSUMPTIONS; replace with measured values from Task 7)

| Step | Model tier | Calls | Input tokens per call | Output tokens per call |
|---|---|---|---|---|
| Supervisor intake and record | Sonnet 4.5 | 2 | 4,000 | 600 |
| Investigator hypothesis generation | Sonnet 4.5 | 1 | 6,000 | 1,500 |
| Investigator evaluate and critic, per round | Sonnet 4.5 | R rounds | 12,000 | 1,500 |
| Investigator conclude | Sonnet 4.5 | 1 | 14,000 | 1,500 |
| Telemetry agent, per hypothesis | Sonnet 4.5 | H x C_t (calls per hypothesis) | 8,000 (context grows with tool results) | 400 |
| Change agent | Sonnet 4.5 | C_c | 6,000 | 400 |
| Proposal agent | Sonnet 4.5 | 1 | 10,000 | 1,500 |
| Tool output summarisation | Haiku 4.5 | one per tool call | 3,000 | 300 |
| Online evaluation (built-in) | AgentCore Evaluations | 3 evaluators | 30,000 trace tokens | 300 |
| Judge (offline and sampled online) | Opus 4.5 or Nova 2.0 Pro (S6) | 1 | 30,000 | 1,500 |

Scenario parameters:

| Scenario | H (hypotheses) | R (rounds) | C_t (telemetry calls per hypothesis) | C_c (change calls) |
|---|---|---|---|---|
| Low | 2 | 1 | 3 | 2 |
| Typical | 3 | 2 | 5 | 4 |
| High | 5 | 3 | 8 | 6 |

### 4.3 Result (USD per investigation; global inference profiles; script section "b")

| Scenario | Sonnet input / output tokens | Tool calls | Sonnet | Haiku | Guardrails | Runtime | Gateway + Policy | Memory | **Agents total** | + online eval | + judge (Opus 4.5) | **All-in** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Low | 110,000 / 10,400 | 5 | 0.486 | 0.022 | 0.009 | 0.009 | 0.0002 | 0.003 | **0.53** | 0.227 | 0.188 | **0.94** |
| Typical | 206,000 / 16,300 | 15 | 0.862 | 0.068 | 0.021 | 0.012 | 0.0004 | 0.003 | **0.97** | 0.227 | 0.188 | **1.38** |
| High | 430,000 / 28,600 | 40 | 1.719 | 0.180 | 0.051 | 0.016 | 0.0012 | 0.003 | **1.97** | 0.227 | 0.188 | **2.38** |

Other readings from the script:
- Typical with the `us.` geo profile instead of global: agents total 1.06 (about 10% more).
- Typical with Nova 2.0 Pro as judge instead of Opus 4.5: judge 0.052 instead of 0.188; all-in 1.25.
- AgentCore Runtime, Gateway, Policy and Memory together are about 1.5% of the agents total. **Tokens are the cost. Everything else in the agent path rounds to cents.**
- Per-investigation hard cap proposal: 500,000 input plus 50,000 output Sonnet-equivalent tokens, which is 2.25 at global prices, slightly under the high scenario all-in. Reaching the cap ends the run as `timed_out` with reason `token_budget`.

Runtime session assumption: wall-clock 120 + 60R + 20H seconds per agent, 5 agent sessions, 12% of wall-clock is active CPU on 1 vCPU, 0.75 GB memory held. AgentCore bills active CPU only and reclaims idle memory after 120 s (AgentCore pricing page). Spike S8 and Task 7 measure real values.

## 5. Evaluation campaign cost (c)

### 5.1 Formula

```
replay_run   = N_cases * (agents_total(case) + judge(case))                                   # tools replayed, LLMs are real
live_run     = N_cases * (all_in(case) + baseline_hourly_pausable * wait_hours(case))         # plus injector Lambda, negligible
online_month = investigations_per_month * sampling_rate * (online_eval + judge)
campaign_budget_check: sum of runs in the month <= evaluation bucket
```

### 5.2 Results (typical scenario per case; ASSUMPTION: Opus 4.5 judge)

| Campaign | Cases | Cost |
|---|---|---|
| Replay smoke (per change) | 10 | 11.54 |
| Replay full | 50 | 57.68 |
| Replay full, Haiku on the telemetry agent (estimate, 40% saving assumed, to be measured) | 50 | 38.36 |
| Live campaign, 15 min baseline wait per case | 40 | 56.91 |

Important finding: DESIGN-PLAN section 8 calls replay "cheap". It removes tool and infrastructure cost but **the LLM calls still happen**, so a 50-case replay costs about 58, not cents. The evaluation bucket of about 225 pays for roughly 4 full replay runs. Rules adopted in [evaluation-and-quality.md](evaluation-and-quality.md):
1. Per-change gate runs the **smoke subset** (10 cases, about 12).
2. Full replay runs before release and weekly, not per change.
3. Judge is called on a stratified sample for smoke runs and on all cases for full runs; use the cheaper Nova 2.0 Pro judge if S6 shows acceptable agreement with humans.
4. Online evaluation sampling default 10%, raised only for game-day canaries.

## 6. Pause and resume savings (d)

Pausable hourly cost at the assumed footprint is 123.73 / 730 = **0.1695 per hour**. Script output, total including fixed items:

| Hours up per month | Pausable | Total per month | Total for 4 months |
|---|---|---|---|
| 160 (about 8 h on 20 days) | 27.12 | 70.73 | 282.94 |
| 200 | 33.90 | 77.52 | 310.08 |
| 300 | 50.85 | 94.47 | 377.86 |
| 730 (24x7) | 123.73 | 167.35 | 669.40 |

What `pause.sh` can and cannot stop (see [../scripts/README.md](../scripts/README.md)):
- Stops: Fargate tasks (desired count 0), NAT gateway (delete), ALB (delete), their public IPv4 addresses. Resume recreates them; ALB DNS name changes, so Route 53 alias records are re-pointed by the script.
- Does not stop: CloudWatch metrics and alarms, logs retention, KMS keys, secrets, hosted zone, DynamoDB and S3 storage, Cognito, Memory long-term records. These total about 43.62 per month at the assumed volume, 174 over 4 months.
- Alarms continue to evaluate while paused. With the workload down, alarms must treat missing data as `notBreaching` or investigations will fire. Recorded as a runbook item in [operations-and-runbooks.md](operations-and-runbooks.md).

## 7. Cost risks (f)

| # | Risk | Mechanism | Likelihood | Impact | Mitigation | Early signal |
|---|---|---|---|---|---|---|
| R1 | Alarm flapping triggers many investigations | Each investigation costs about 1 to 2.4 | Medium | High: 100 spurious runs = 100 to 240 | Dedupe by alarm key and window, per-tenant rate limit, daily token budget, global cap | `investigations_started` metric per tenant |
| R2 | Runaway agent loop | Unbounded ReAct or critic loop | Medium | Medium: single run up to cap 2.25 then stopped | Recursion limit, per-node step counter, token cap, wall-clock timeout | `loop_iterations` p99 |
| R3 | Replay evaluation habit | 58 per full replay | High | Medium: 4 runs consume the bucket | Smoke subset per change; full replay only pre-release | Eval spend metric |
| R4 | AgentCore built-in evaluators at 100% sampling | 2.40 per million input tokens | Medium | Medium: about 0.23 per investigation | Sample 10%; use own rule-based evaluators first | Evaluations line in Cost Explorer |
| R5 | Judge model choice | Opus 4.5 judge costs 3.6x Nova 2.0 Pro per judged case | Medium | Low to medium | Decide in S6; sample judge | Judge token metric |
| R6 | Always-on infrastructure left running | 0.1695 per hour pausable, 123.73 per month | High | High over months | Pause by default, scheduled auto-pause alarm after N idle hours | Billing alarm, `pause.sh --status` |
| R7 | NAT data processing | 0.045 per GB; image pulls and API calls from private subnets | Low | Low | S3 and DynamoDB gateway endpoints, ECR image size discipline | `BytesOutToDestination` on NAT |
| R8 | Span and log volume (Application Signals, Transaction Search) | Content on spans, 100% sampling | Medium | Medium | Sampling, content flag off by default, S7 measurement | CloudWatch Logs `IncomingBytes` |
| R9 | Custom metric cardinality | 0.30 per metric per month; tenant x service x operation dimensions multiply | Medium | Medium: 1,000 metrics = 300 per month | Dimension allow-list, metric count budget in design | `ListMetrics` count |
| R10 | Memory records growth | 0.75 per 1,000 records per month, retrieval 0.50 per 1,000 | Low | Low | Do not store abstentions; TTL; per-tenant record cap | Memory record count |
| R11 | Cognito M2M token requests not cached | 0.00225 per request, no free tier | Medium | Low to medium: 100,000 requests = 225 | Cache token until near expiry in the trigger Lambda | Token requests metric |
| R12 | Guardrails applied to every tool output | 0.40 per 1,000 units for three policies | Low | Low (about 0.02 per investigation) | Apply to boundaries; measure | Guardrails units metric |
| R13 | Pricing changes or model deprecation | Prices from 2026-11 | Low | Medium | Re-run checks before each task (section 9) | Calendar |
| R14 | UNVERIFIED items are larger than assumed (U2, U5, U9, U10) | See section 2.2 | Medium | Low to medium | Verify before Task 3 and Task 4 | Task gates |
| R15 | Data transfer through NAT to AgentCore and Bedrock | Public endpoints via NAT, 0.045 per GB | Low | Low | Keep agents in AgentCore public mode (plan 5.9); only workload egress uses NAT | NAT bytes |

## 8. Allocation versus the USD 1,500 budget (e)

DESIGN-PLAN section 10 proposed: tokens about 600, always-on about 525, evaluation campaigns about 225, reserve about 150.

Findings from the verified model (project length is an **assumption: 4 months** of active development; confirm in Q1):

| Bucket | Plan | Verified-price estimate | Comment |
|---|---|---|---|
| LLM tokens, agents and judge on normal investigations | about 600 | 1.25 to 1.38 per investigation; 600 buys roughly 430 to 480 investigations | Enough for development and demos. Not a constraint if caps hold |
| Always-on infrastructure | about 525 | 24x7 for 4 months: about 669 plus 20 to 80 UNVERIFIED; paused to 300 h per month: about 378 | **24x7 breaks the bucket.** Paused operation fits with about 150 spare |
| Evaluation campaigns | about 225 | 4 full replays (231), or 1 full replay + 5 smoke + 1 live campaign = 58 + 58 + 57 = 173 per cycle | One release cycle fits; two do not unless smoke-only |
| Reserve | about 150 | | Keep |

Conclusion: the allocation is **feasible if pause/resume is used** and per-change evaluation is limited to the smoke subset. It is **not feasible** with 24x7 operation. I did not change the numbers in DESIGN-PLAN section 10 because the plan's own cost levers (pause, caps) close the gap. The section now points here, and the change is logged in the Change Log (v0.2).

Recommended optional adjustment, **not applied, needs your decision (Q2)**: move 75 from tokens to evaluation (tokens 525, evaluation 300), because replay evaluation, not normal investigations, is the main LLM consumer.

Recommended controls:

| Control | Setting | Basis |
|---|---|---|
| AWS Budget, monthly total | Alerts at 50%, 80%, 100% of the monthly slice (budget 1,500 divided over planned months, 375 per month for 4 months) | Plan section 10 |
| AWS Budget, forecasted | Alert at 100% forecast of the 1,500 total | Early warning |
| Budget per service tag `usecase=sre-v2` | Same thresholds; needs the cost allocation tag activated (action on user, U11) | Tagging standard |
| Daily token-spend metric | Custom metric `TokenSpendUSD` per tenant, alarm at 80% of daily cap | Plan section 9 |
| Per-tenant daily token cap | 6.00 per tenant per day (about 4 typical investigations of margin) to start, calibrated after Task 7 | 3 tenants x 6 = 18 per day maximum |
| Global daily cap | 15.00 per day | About 11 typical investigations |
| Per-investigation cap | 2.25 equivalent (500k in, 50k out) | Section 4 |
| Concurrency | 2 concurrent investigations per tenant, 4 global | Plan section 9 |
| Evaluation spend cap | Eval runner refuses to start when the month's eval spend metric exceeds the bucket | [evaluation-and-quality.md](evaluation-and-quality.md) |
| Auto-pause | If no operator activity and no investigation for 4 hours, an alarm notifies; the user decides (scripts do not auto-delete without approval) | Safety rule: ask before deleting |

Verified versus unverified split of the headline numbers:

| Number | Status |
|---|---|
| NAT 0.045 per hour, ALB 0.0225 per hour, IPv4 0.005 per hour, Fargate ARM64 rates, KMS, Secrets Manager, Route 53 zone, CloudWatch ingest/storage/alarms/metrics, AgentCore rates, Bedrock token prices | VERIFIED unit prices |
| 123.73 pausable and 43.62 fixed per month | Estimates from verified prices and **assumed quantities** |
| 0.94 / 1.38 / 2.38 per investigation (low/typical/high all-in) | Estimates from verified prices and **assumed token counts** |
| Dashboards, domain, SQS, ACM, data transfer, service discovery, Transaction Search mapping, prompt caching | UNVERIFIED, allowance 5 to 20 per month |

## 9. Re-verification checklist (before each infrastructure task)

1. Re-run the Price List queries for the services the task will create. Compare with section 2.1; update the date and the script constants.
2. Check Bedrock model availability and ID for the exact model chosen (S6) and the inference profile type (global or geo).
3. Replace each ASSUMPTION with a measurement as soon as one exists: tokens per step (Task 7), logs GB per month and LCUs (Task 4), Application Signals bytes (S7).
4. Update [cost-model-calc.py](../scripts/cost-model-calc.py) and this file together.

## S6 update (2026-11-27): models actually usable in this account

Spike S6 ([ADR-0016](../docs/DECISIONS.md)) invoked the candidate models. Changes to the figures above:

- **Sonnet 4.5 is not usable** (Legacy, denied). The agent model is **Sonnet 4.6**, global profile, VERIFIED at 3.00 in / 15.00 out per million tokens, the same as Sonnet 4.5, so all agent cost figures stand.
- **Nova 2.0 Pro cannot be invoked** (no inference profile in this account). Wherever this document says Nova 2.0 Pro as judge, read **Nova Pro v1** (`us.` geo profile only, VERIFIED 0.80 in / 3.20 out) or **Nova 2 Lite** (global, 0.30 in / 2.50 out from the register). The cheap-judge saving shown above is therefore at least as large as stated for these two.
- **Judge**: provisional primary is **Opus 4.6** (VERIFIED 5.00 / 25.00, same as Opus 4.5), so the Opus judge cost per case is unchanged.
- Newer families (Sonnet 5, Opus 5, Haiku 5.5) are listed but not available to the account; their prices were not checked.

## Measured additions (Day 3)
- Workload custom metrics: 67 metrics in `SRE2/Workload` at about 0.30 USD per metric-month (UNVERIFIED for this account's tier), about 20 USD per month, about 9 USD for 14 days. Lever: drop the Route dimension except for checkout.
- Workload tasks: 4 tasks at 0.25 vCPU and 0.5 GB ARM64, about 0.04 USD per hour while running (verified Fargate ARM prices in this document), zero when paused.

