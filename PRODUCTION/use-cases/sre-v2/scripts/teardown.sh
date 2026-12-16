#!/usr/bin/env bash
# Delete the sre2 stacks in reverse deploy order (RB-11). DRY RUN by default: prints the plan and what would be retained.
# Usage: scripts/teardown.sh [--execute] [--only <stack>]
# With --execute every stack needs a typed confirmation of its full name. Refuses stacks without the tag usecase=sre-v2.
# Retained on purpose: S3 buckets and DynamoDB tables with DeletionPolicy Retain (the stack deletion leaves them), KMS keys (deletion window),
# the Cognito pool (user ids would change) unless you delete it by hand. v1 and the RAG stacks are never touched.
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
ENV_NAME="${SRE2_ENV:-dev}"; PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"
EXEC=0; ONLY=""
while [ $# -gt 0 ]; do case "$1" in --execute) EXEC=1;; --only) shift; ONLY="$1";; *) echo "unknown arg $1"; exit 2;; esac; shift; done
ORDER=(ui ui-registry trigger agents tools faults observability workload registry edge identity guardrails data network foundation)
ACCOUNT=$(aws sts get-caller-identity --profile "$PROFILE" --region "$REGION" --query Account --output text)
echo "account=$ACCOUNT region=$REGION env=$ENV_NAME mode=$([ $EXEC = 1 ] && echo EXECUTE || echo dry-run)"
for s in "${ORDER[@]}"; do
  [ -n "$ONLY" ] && [ "$ONLY" != "$s" ] && continue
  N="sre2-$ENV_NAME-$s"
  D=$(aws cloudformation describe-stacks --stack-name "$N" --profile "$PROFILE" --region "$REGION" --query 'Stacks[0].[StackStatus,Tags[?Key==`usecase`].Value|[0]]' --output text 2>/dev/null) || { echo "skip  $N (not found)"; continue; }
  STATUS=$(echo "$D" | cut -f1); TAG=$(echo "$D" | cut -f2)
  [ "$TAG" = "sre-v2" ] || { echo "REFUSE $N (tag usecase is '$TAG')"; continue; }
  echo "plan  delete $N ($STATUS)"
  aws cloudformation list-stack-resources --stack-name "$N" --profile "$PROFILE" --region "$REGION" --query 'StackResourceSummaries[?DeletionPolicy==`Retain`].[LogicalResourceId,ResourceType]' --output text 2>/dev/null | sed 's/^/        retained: /' || true
  if [ "$EXEC" = 1 ]; then
    read -r -p "Type the stack name to delete it: " ANS
    [ "$ANS" = "$N" ] || { echo aborted; exit 1; }
    aws cloudformation delete-stack --stack-name "$N" --profile "$PROFILE" --region "$REGION"
    aws cloudformation wait stack-delete-complete --stack-name "$N" --profile "$PROFILE" --region "$REGION"
    echo "deleted $N"
  fi
done
[ "$EXEC" = 1 ] || echo "dry run only: nothing deleted. Export evaluation results and baselines first (evals/), then rerun with --execute."
