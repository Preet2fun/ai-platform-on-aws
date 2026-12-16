#!/usr/bin/env bash
# Regenerate the tools template from the pinned manifest, package both Lambdas and deploy the tools stack.
# Usage: scripts/deploy-tools.sh [extra deploy.sh --param arguments, for example --param PolicyMode=LOG_ONLY]
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"; ENV_NAME="${SRE2_ENV:-dev}"
python3 infra/gen_tools.py
TOOLS_KEY=$(python3 scripts/package_lambda.py tools/gateway_tools tools)
INT_KEY=$(python3 scripts/package_lambda.py tools/interceptor tools-interceptor)
out() { aws cloudformation describe-stacks --stack-name "sre2-$ENV_NAME-identity" --profile "$PROFILE" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey==\`$1\`].OutputValue" --output text; }
# D29: only the per-agent tool clients may call the Gateway
CLIENTS="$(out AgentClientTelemetryAId),$(out AgentClientTelemetryBId),$(out AgentClientTelemetryCId),$(out AgentClientChangeAId),$(out AgentClientChangeBId),$(out AgentClientChangeCId)"
scripts/deploy.sh tools --yes --param "ToolsCodeKey=$TOOLS_KEY" --param "InterceptorCodeKey=$INT_KEY" --param "AllowedClients=$CLIENTS" "$@"
