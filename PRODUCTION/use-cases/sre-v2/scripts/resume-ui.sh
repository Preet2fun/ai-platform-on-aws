#!/usr/bin/env bash
# Bring the UI back to one task, wait for a healthy target, and check the front door. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/.."
PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"; ENV_NAME="${SRE2_ENV:-dev}"
scripts/deploy.sh ui --yes --param ServiceDesiredCount=1
TG=$(aws cloudformation describe-stacks --stack-name "sre2-$ENV_NAME-ui" --profile "$PROFILE" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey=='UiTargetGroupArn'].OutputValue" --output text)
for i in $(seq 1 30); do
  S=$(aws elbv2 describe-target-health --target-group-arn "$TG" --profile "$PROFILE" --region "$REGION" --query 'TargetHealthDescriptions[].TargetHealth.State' --output text)
  [ "$S" = "healthy" ] && break; sleep 10
done
DOMAIN=$(aws cloudformation list-exports --profile "$PROFILE" --region "$REGION" --query "Exports[?Name=='sre2-$ENV_NAME-UiDomain'].Value" --output text)
echo "target: ${S:-none}; https://$DOMAIN/api/session -> $(curl -s -o /dev/null -w "%{http_code}" "https://$DOMAIN/api/session") (401 means the BFF answers)"
