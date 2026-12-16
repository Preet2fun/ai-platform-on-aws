#!/usr/bin/env bash
# Release the UI: ensure the registry stack, build and push the image, then deploy the ui stack with its digest.
# Usage: scripts/release-ui.sh [extra deploy.sh --param arguments, for example --param SupervisorRuntimeArn=...]
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"; ENV_NAME="${SRE2_ENV:-dev}"
scripts/deploy.sh ui-registry --yes
uri=$(scripts/build-ui.sh 2>/tmp/bp-ui.err | tail -1)
echo "ui -> $uri ($(grep 'scan status' /tmp/bp-ui.err))"
ORIGIN=$(aws secretsmanager get-secret-value --secret-id "sre2/$ENV_NAME/origin-secret" --profile "$PROFILE" --region "$REGION" --query SecretString --output text)
scripts/deploy.sh ui --yes --param "UiImage=$uri" --param "OriginSecret=$ORIGIN" "$@"
