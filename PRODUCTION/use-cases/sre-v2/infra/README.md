# infra/: CloudFormation templates, one per stack
Status: Draft v1.0 (as built) | Date: 2026-12-16 | Depends on: [../docs/runbooks-as-built.md](../docs/runbooks-as-built.md); [../design-and-architecture/network-and-infrastructure.md](../design-and-architecture/network-and-infrastructure.md)
A template `infra/<name>.yaml` deploys the stack `sre2-<env>-<name>` with `scripts/deploy.sh <name>`. Stack names are fixed once deployed; renaming one would replace its resources.
| Template | Contents |
|---|---|
| `foundation` | KMS keys, audit bucket, permission boundary, budget, alarm topic, log governor |
| `network` | VPC, subnets, NAT, gateway and interface endpoints, DNS firewall |
| `data` | DynamoDB tables and S3 buckets |
| `guardrails` | Bedrock guardrail |
| `identity` | Cognito pool, clients, Okta provider, managed login branding, pre-token Lambda |
| `edge` | CloudFront distributions, internal ALB, WAF |
| `registry` | ECR repositories of the workload images and the agent images |
| `workload` | The monitored shop (ECS services, queue, parameters, logs) |
| `observability` | Alarms, change ledger |
| `faults` | Fault injector Lambda |
| `tools` | Gateway, interceptor, tools Lambda, policy engine |
| `agents` | The five AgentCore runtimes |
| `trigger` | Alarm rule, queue, trigger Lambda, sweeper, dead-letter queue |
| `ui-registry`, `ui` | ECR repository and the BFF service with its roles |
## Generated templates
`agents.yaml`, `tools.yaml` and `observability.yaml` are written by `gen_agents.py`, `gen_tools.py` and `gen_observability.py` (run by the release scripts). Change the generator, not the output.
## Tests and conventions
`cfn-lint infra/*.yaml` runs inside `scripts/verify.sh`. Tags `usecase=sre-v2` and `env=<env>` are added by `deploy.sh`. Names of resources include the environment. No account ids or secrets in templates; secrets are read from Secrets Manager at deploy time. Deploy order: RB-01 in [../docs/runbooks-as-built.md](../docs/runbooks-as-built.md).
