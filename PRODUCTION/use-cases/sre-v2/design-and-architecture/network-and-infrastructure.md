# Network and infrastructure
Status: Draft v1.0 | Date: 2026-11-27 | Depends on: [system-architecture.md](system-architecture.md) section 9 (subnets, route tables, security groups); D4, D16, D25, D26

Subnet, route table and security group detail stay in [system-architecture.md](system-architecture.md) section 9. This document adds the edge, WAF, egress and runtime posture decisions and the stack layout.

## 1. Edge (D28: CloudFront default domain, no registered domain)
The user has no domain and wants every cost inside the AWS credit, so the edge is Amazon CloudFront using its default `*.cloudfront.net` name and certificate. This replaces the Route 53, ACM and public ALB design in the first draft.
```mermaid
flowchart LR
  U[User browser] --> CF[CloudFront default domain]
  CF --> W[WAF on CloudFront]
  W --> O[VPC origin]
  O --> A[Internal ALB]
  A --> BFF[BFF and UI]
  A --> ST[Storefront]
```
| Item | Design |
|---|---|
| Distributions | One distribution for the agent UI and BFF (`/` and `/api/*`), one for the storefront (the workload that tenants and the load generator use). Two distributions give two stable names without a domain. Names look like `dxxxx.cloudfront.net` and are recorded as stack outputs |
| TLS | Viewer TLS terminates at CloudFront with the default certificate. Known limit: the default certificate allows an older minimum TLS version than a custom certificate does (UNVERIFIED detail; recorded as residual risk R-27). HSTS is set by the BFF. Origin leg: see next row |
| Origin | CloudFront **VPC origin** to an internal ALB (built and tested, S12): no public ALB address, no public IPv4 charge; the origin leg uses HTTP inside AWS. The ALB security group admits only the security group CloudFront creates for VPC origins (`CloudFront-VPCOrigins-Service-SG`), and every ALB rule also requires the secret `X-Sre2-Origin` header (stored in Secrets Manager). Fallback if VPC origins do not work for us (spike S12): public ALB, security group limited to the CloudFront origin-facing managed prefix list, plus a secret custom header checked by an ALB rule |
| ALB | Internal; HTTP 80 listener for the VPC origin; drop invalid header fields; desync mitigation strictest; access logs to a dedicated logs bucket; default action fixed 404; rules route by path to the target groups and require the origin header |
| Authentication | ALB `authenticate-cognito` needs an HTTPS listener and is **not used**. The BFF performs OIDC authorization code with PKCE against the Cognito prefix domain (closes S4 by design). Callback URLs are the CloudFront names |
| Cognito domain | The Cognito prefix domain `<prefix>.auth.<region>.amazoncognito.com`, used for Okta and Entra federation endpoints too (SAML entity id and ACS URL derive from it) |
| ops restriction | WAF rule on the UI distribution allows `/platform/*` only from the owner's IP set (D16). Tenant paths are open to authenticated users. The BFF also checks role for `/platform/*` (two locks) |
| WAF (D26) | Web ACL with scope CLOUDFRONT (created in us-east-1, which is our region): AWS managed common rules, known bad inputs, IP reputation; body size limit; rate-based rules; logging to a CloudWatch log group with `authorization` and `cookie` redacted. List price is about 5 USD per month for the ACL, 1 USD per rule and 0.60 per million requests (UNVERIFIED; check at deployment) |
| Caching | API and HTML responses are not cached (`Cache-Control: no-store`, caching disabled policy); only hashed static assets are cached |
| Latency | One extra hop; the user accepts some latency (D28) |
| Cost | CloudFront data transfer and requests are small for this demo (an always-free allowance exists; UNVERIFIED for this account). No hosted zone, certificate or registered domain is needed |
| Later | If a domain is bought, add an alias, an ACM certificate in us-east-1 for CloudFront and a Cognito custom domain; no architecture change |

## 2. Runtime network posture (D25, spike S11)
| Option | Description | Cost | Residual risk |
|---|---|---|---|
| A Public mode, JWT gated | v1 posture; runtimes reach the internet freely | None | Outbound exfiltration possible if an agent were compromised; no egress control |
| B VPC mode with security-group egress, endpoint policies and DNS firewall | Runtimes in private subnets; egress only to AWS endpoints and the model service | NAT already present; DNS firewall small; interface endpoints optional (hourly each) | Low; tested by S11 |
| C B plus managed network firewall with domain allow-list | Strict egress inspection | Large always-on cost | Lowest |
S11 result (2026-12-02): in public mode a runtime has unrestricted egress and DNS. In VPC mode with no NAT, egress is closed, but the runtime needs an S3 gateway endpoint to start and external DNS names still resolve unless DNS Firewall is added. **B is therefore built as: runtime subnets with no NAT or internet route, gateway endpoints for S3 and DynamoDB, interface endpoints for the AWS services the runtimes call, and DNS Firewall in allow-list mode.** The workload tasks keep the NAT. Rough extra cost 20 to 25 USD over 14 days (UNVERIFIED). Confirmed on Day 7; fallback is a NAT for the runtime subnets plus DNS Firewall. Original selection rule: choose **B** if VPC mode works with AgentCore Runtime, Gateway and Memory from private subnets and DNS resolution is controllable. Choose **A with registered residual risk** only if B cannot reach required services at acceptable cost. Option **C** is rejected unless the budget review shows over 14 days its cost fits the reserve. The decision is recorded as D25 in [../docs/DECISIONS.md](../docs/DECISIONS.md).

## 3. Egress and DNS controls (target state if B)
- Runtime subnets have no route to the internet gateway; default route to NAT only for AWS service calls that lack a gateway endpoint.
- Security-group egress: 443 to AWS service prefixes through NAT, nothing else.
- Route 53 Resolver DNS Firewall with an allow-list for AWS service domains and the Cognito domain, block everything else, alert on blocked queries.
- VPC endpoint policies on the S3 and DynamoDB gateway endpoints restrict to the platform's buckets and tables.
- Interface endpoints (Bedrock runtime, CloudWatch, STS) are added only if NAT cost or the data path justifies it (each is about 0.01 per AZ-hour list, UNVERIFIED); not in the first release.
- The BFF and storefront tasks follow the same pattern.

## 4. VPC summary
Deployed 2026-12-02 as stack `sre2-dev-network`. Subnets are /24 blocks carved in order: public-a 10.60.0.0, public-b 10.60.1.0, private-a 10.60.2.0, private-b 10.60.3.0, runtime-a 10.60.4.0, runtime-b 10.60.5.0 (this replaces the subnet table in the first-pass architecture document). The runtime tier has its own route table with no default route (D25). DNS Firewall allows `amazonaws.com`, `*.amazoncognito.com`, `*.cloudfront.net` and `*.api.aws`; the default rule is in ALERT mode and switches to BLOCK after the first full deployment shows no legitimate misses. DNS query logs go to `/sre2/dev/dns-queries`.
| Item | Value |
|---|---|
| CIDR | 10.60.0.0/16 (no overlap with other VPCs in the account) |
| AZs | 2; subnets public and private in each |
| NAT | One NAT gateway (dev trade-off, accepted; HA path: one per AZ, about double the hourly cost) |
| Gateway endpoints | S3 and DynamoDB |
| Flow logs | To CloudWatch Logs with 14-day retention, rejects and accepted summarized (cost watched; can be reduced to rejects only) |
| Public IPv4 | NAT only (the ALB is internal behind a CloudFront VPC origin; with the fallback the ALB nodes add public addresses) |

## 5. Infrastructure as code layout
One CloudFormation stack per concern, deployed in order with change sets (D1, D7).
| Stack | Contents | Depends on |
|---|---|---|
| `foundation` | KMS keys, budgets, tags, permission boundary policy, audit bucket, log governor | none |
| `network` | VPC, subnets, NAT, endpoints, flow logs, DNS firewall | foundation |
| `edge` | Internal ALB, CloudFront distributions and VPC origin, WAF, logs bucket | network |
| `identity` | Cognito pool, IdPs, clients, resource server, pre-token Lambda, secrets | foundation |
| `data` | DynamoDB tables, S3 buckets | foundation |
| `workload` | ECS cluster, services, queue, parameters, load generator | network, data, edge |
| `observability` | Alarms, dashboards, metric filters, data protection policy, ledger pipeline | workload, data |
| `guardrails` | Guardrail and pinned version | foundation |
| `tools` | Gateway, interceptors, tools Lambda, Cedar policies | identity, data, guardrails |
| `agents` | Five runtimes and endpoints, memory resources, roles | tools, data, guardrails |
| `trigger` | Queue, dead-letter queue, trigger Lambda, sweeper | agents, identity |
| `ui` | BFF service, target group, static assets | edge, identity, agents |
| `evals` | Judge Lambda, evaluation configuration, score metrics | agents |
| `faults` | Fault injector Lambda and role | workload |
Resources without CloudFormation coverage use a scripted call with an idempotency check, documented in the stack README (D1).

## 6. Environments
A single environment `dev` for the 14 days. Names include the environment so a later `prod` can coexist. No second account (decided with the user's defaults). Production readiness means the design and gates are production grade; scale and HA settings are documented as parameters (NAT per AZ, deletion protection, retention).

## 7. Capacity and cost levers
| Lever | Default | Production-grade setting |
|---|---|---|
| NAT gateways | 1 | 1 per AZ |
| Fargate desired counts | 0 when paused, 1 when running | 2 per service |
| Log retention | 30 days | per policy |
| WAF rules | managed set plus rate rule | add bot control if needed (extra cost) |
| Pause | `pause.sh` scales ECS to zero and disables the alarm triggers | n/a |
Costs and totals: [cost-and-capacity.md](cost-and-capacity.md).

## Pillars
| Pillar | Stance |
|---|---|
| Security | Private subnets, TLS only, WAF, egress and DNS control (if B), endpoint policies, host restrictions |
| Reliability | Two AZs; single NAT is an accepted dev gap with a documented fix |
| Operational Excellence | Stack-per-concern, change sets, flow logs, access logs |
| Performance Efficiency | Gateway endpoints for DynamoDB and S3 avoid NAT hops; ARM64 |
| Cost Optimization | One NAT, no interface endpoints, pause script, WAF kept minimal |
| Sustainability | Scale to zero compute, bounded log retention |

## Decisions and open items
D4, D16, D25, D26, D28. Open: S11, S12 (CloudFront VPC origin), WAF price check. Closed by design: ALB `authenticate-cognito` (S4), domain name (D28).
