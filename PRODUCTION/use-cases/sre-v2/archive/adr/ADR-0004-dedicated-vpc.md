# ADR-0004: New dedicated VPC, ALB, HTTPS on a user-registered domain

Status: Accepted (baseline v0.1, decision D4) | Date: 2026-11-27 | Depends on: [DESIGN-PLAN.md](../../DESIGN-PLAN.md) section 1

## Context
The RAG hub VPC must not be modified. The user asked what a new VPC costs that the old one would not.

## Decision
Create a new VPC with 2 AZs, public and private subnets, one NAT gateway, S3 and DynamoDB gateway endpoints, a new ALB with ACM certificate and Route 53 records for a domain the user registers. No interface VPC endpoints initially.

## Consequences
Extra always-on cost versus reuse, VERIFIED 2026-11-27: NAT gateway 0.045 per hour (32.85 per month), three public IPv4 addresses 0.005 per hour each (10.95 per month), ALB 0.0225 per hour plus LCU (22.27 per month at 1 LCU). See [04-cost-model.md](../04-cost-model.md). All pausable by deleting NAT and ALB. Single-AZ NAT is a reliability risk accepted for dev. Adding the DynamoDB gateway endpoint is a refinement of the plan (no hourly charge per AWS docs, to be confirmed in Task 3).

## Alternatives considered
- Reuse the RAG hub VPC: rejected by the user (decision 3b).
- Interface endpoints instead of NAT: higher fixed cost at our traffic.

## References
- DESIGN-PLAN section 1 D4, 5.8, 5.9
- https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-vpc.html
