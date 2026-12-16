#!/usr/bin/env bash
# Deploy one stack through a change set. Usage: scripts/deploy.sh <stack> [--yes] [--param Key=Value ...]
# Prints account, region, profile and the change set; asks for typed confirmation unless --yes (the user has approved the run).
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
STACK="${1:?stack name, e.g. foundation}"; shift || true
ENV_NAME="${SRE2_ENV:-dev}"; PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"
YES=0; PARAMS=("ParameterKey=Env,ParameterValue=$ENV_NAME")
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1;;
    --param) shift; V="${1#*=}"; V="${V//,/\\,}"; PARAMS+=("ParameterKey=${1%%=*},ParameterValue=$V");;   # commas escaped for list values
    *) echo "unknown arg $1"; exit 2;;
  esac
  shift
done
TEMPLATE="infra/${STACK}.yaml"; [ -f "$TEMPLATE" ] || { echo "missing $TEMPLATE"; exit 2; }
NAME="sre2-${ENV_NAME}-${STACK}"
ACCOUNT=$(aws sts get-caller-identity --profile "$PROFILE" --region "$REGION" --query Account --output text)
echo "account=$ACCOUNT region=$REGION profile=$PROFILE stack=$NAME"
aws cloudformation validate-template --template-body "file://$TEMPLATE" --profile "$PROFILE" --region "$REGION" >/dev/null
if aws cloudformation describe-stacks --stack-name "$NAME" --profile "$PROFILE" --region "$REGION" >/dev/null 2>&1; then CSTYPE=UPDATE; else CSTYPE=CREATE; fi
if [ "$CSTYPE" = UPDATE ]; then
  # keep the previous value of every existing parameter that was not passed on this run
  GIVEN=" $(printf '%s\n' "${PARAMS[@]}" | sed -E 's/^ParameterKey=([^,]+),.*/\1/' | tr '\n' ' ') "
  TEMPLATE_KEYS=" $(aws cloudformation validate-template --template-body "file://$TEMPLATE" --profile "$PROFILE" --region "$REGION" --query 'Parameters[].ParameterKey' --output text | tr '\t' ' ') "
  for K in $(aws cloudformation describe-stacks --stack-name "$NAME" --profile "$PROFILE" --region "$REGION" --query 'Stacks[0].Parameters[].ParameterKey' --output text); do
    case "$TEMPLATE_KEYS" in *" $K "*) ;; *) continue;; esac   # parameter removed from the template
    case "$GIVEN" in *" $K "*) ;; *) PARAMS+=("ParameterKey=$K,UsePreviousValue=true");; esac
  done
fi
CS="cs-$(date +%Y%m%d%H%M%S)"
aws cloudformation create-change-set --stack-name "$NAME" --change-set-name "$CS" --change-set-type "$CSTYPE" \
  --template-body "file://$TEMPLATE" --parameters "${PARAMS[@]}" --capabilities CAPABILITY_NAMED_IAM \
  --tags Key=usecase,Value=sre-v2 Key=env,Value="$ENV_NAME" Key=component,Value="$STACK" \
  --profile "$PROFILE" --region "$REGION" >/dev/null
aws cloudformation wait change-set-create-complete --stack-name "$NAME" --change-set-name "$CS" --profile "$PROFILE" --region "$REGION" 2>/dev/null || true
STATUS=$(aws cloudformation describe-change-set --stack-name "$NAME" --change-set-name "$CS" --profile "$PROFILE" --region "$REGION" --query Status --output text)
if [ "$STATUS" != "CREATE_COMPLETE" ]; then
  aws cloudformation describe-change-set --stack-name "$NAME" --change-set-name "$CS" --profile "$PROFILE" --region "$REGION" --query StatusReason --output text
  aws cloudformation delete-change-set --stack-name "$NAME" --change-set-name "$CS" --profile "$PROFILE" --region "$REGION" || true
  echo "no changes or failed change set"; exit 0
fi
aws cloudformation describe-change-set --stack-name "$NAME" --change-set-name "$CS" --profile "$PROFILE" --region "$REGION" \
  --query 'Changes[].ResourceChange.[Action,LogicalResourceId,ResourceType,Replacement]' --output table
if [ "$YES" -ne 1 ]; then
  read -r -p "Type the stack name to execute: " ANS
  [ "$ANS" = "$NAME" ] || { echo aborted; exit 1; }
fi
aws cloudformation execute-change-set --stack-name "$NAME" --change-set-name "$CS" --profile "$PROFILE" --region "$REGION"
if [ "$CSTYPE" = CREATE ]; then
  aws cloudformation wait stack-create-complete --stack-name "$NAME" --profile "$PROFILE" --region "$REGION"
else
  aws cloudformation wait stack-update-complete --stack-name "$NAME" --profile "$PROFILE" --region "$REGION"
fi
aws cloudformation describe-stacks --stack-name "$NAME" --profile "$PROFILE" --region "$REGION" --query 'Stacks[0].StackStatus' --output text
aws cloudformation describe-stacks --stack-name "$NAME" --profile "$PROFILE" --region "$REGION" --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output text
