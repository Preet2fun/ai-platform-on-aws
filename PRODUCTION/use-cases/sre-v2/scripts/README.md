# scripts/: operator and verification scripts
Status: Draft v1.0 (as built) | Date: 2026-12-16 | Depends on: [../docs/runbooks-as-built.md](../docs/runbooks-as-built.md); [../docs/DECISIONS.md](../docs/DECISIONS.md)
Every script prints the account, region and profile first, reads `AWS_PROFILE` (default `agentcore`), `AWS_REGION` (default `us-east-1`) and `SRE2_ENV` (default `dev`), and changes infrastructure only through change sets. Python scripts run in the repository virtual environment: `scripts/verify.sh` creates `.venv` on first use. Naming: shell scripts are kebab-case, Python scripts are snake_case, each starting with a verb (`release-`, `pause-`, `verify_`, `run_`, `report_`, `review_`, `seed_`, `attack_`).
## Deploy and release
| Script | What it does |
|---|---|
| `deploy.sh <stack> [--yes] [--param K=V]` | One CloudFormation stack through a change set; keeps previous parameter values; typed confirmation unless `--yes` |
| `build-push.sh <service> [context]` | Build an ARM64 image, run its test stage, push to ECR, wait for the scan, refuse CRITICAL findings, print the digest |
| `build-ui.sh` | `build-push.sh` for the UI image |
| `package_lambda.py <dir> <name>` | Zip a Lambda folder to the artifacts bucket and print the key |
| `release-workload.sh`, `release-agents.sh`, `release-ui.sh` | Build the images of one component and deploy its stack with the digests |
| `deploy-tools.sh`, `deploy-trigger.sh` | Package the Lambdas and deploy the `tools` and `trigger` stacks (to be renamed `release-tools.sh` and `release-trigger.sh`) |
## Pause, resume, teardown
| Script | What it does |
|---|---|
| `pause.sh`, `resume.sh` | Scale the workload and the load generator to zero and back |
| `pause-ui.sh`, `resume-ui.sh` | The same for the UI; resume waits for a healthy target |
| `teardown.sh [--execute]` | Delete stacks in reverse order; dry run by default; typed confirmation per stack |
## Data and seeding
| Script | What it does |
|---|---|
| `seed_tenants.py` | Write the tenant registry (three tenants and the eval pseudo-tenant) |
| `seed_workload_keys.py` | Write the workload tenant keys to Secrets Manager |
| `ingest_runbooks.py` | Validate and upload the knowledge articles in `workload/runbooks/` for the runbooks tool |
## Faults and campaigns
| Script | What it does |
|---|---|
| `faults.py` | Command line for the fault injector (`list`, `inject`, `recover`) |
| `fault_campaign.py` | Inject faults one by one, measure alarms and recovery |
| `campaign_report.py` | Authoritative report from the ground-truth manifests and alarm history |
| `e2e_investigations.py` | Inject, wait for the alarm and the investigation, score the record |
## Live verification (real AWS, read or throwaway writes)
`verify_identity_live.py`, `verify_tools_live.py`, `verify_tool_security_live.py`, `verify_iam_isolation.py`, `verify_agents_live.py`, `verify_trigger_live.py`, `verify_r32_live.py` (symptom gate), `attack_ui_live.py` (46 checks against the UI front door; set `UI_HOST` or pass `--host`), `ui_gate_report.py` (scores stored investigation records).
## Repository and release checks
| Script | What it does |
|---|---|
| `verify.sh [--stage unit\|templates\|all]` | Every unit suite, contract examples, the documentation checker and cfn-lint |
| `check-docs.py` | Documentation checker: links, status headers, tables, diagrams, no account ids in documents |
| `build_guide.py` | Build the single-file guide `docs/guide/dist/rootline-guide.html` and fail on broken links, outside resources and identifiers |
| `oss_scan.py`, `oss_patterns.py` | Open-source readiness scan of the whole repository (accounts, emails, paths, keys, names in a private denylist); `--history` adds authors and deleted files |
| `review_posture.py` | Read-only security and hygiene review of the deployed environment |
| `release_manifest.py` | Manifest of stacks, templates and image digests with a drift check; output goes to `release/` (not committed) |
| `cost_report.py`, `cost-model-calc.py` | Bottom-up cost report from deployed resources; the verified unit prices and the cost model arithmetic |
## spikes/
Throwaway scripts that settled design questions (S1, S5, S10, S11). They are the evidence cited in DECISIONS and are not part of normal operation.
