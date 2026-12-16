#!/usr/bin/env bash
# One-off: redeploy network (NAT IP output), edge (WAF rate-rule exemption for the NAT address) and faults (catalog fix).
set -euo pipefail
export AWS_PAGER="" AWS_PROFILE="${AWS_PROFILE:-agentcore}" AWS_REGION="${AWS_REGION:-us-east-1}"
cd "$(dirname "$0")/.."
scripts/deploy.sh network --yes > /tmp/net3.log 2>&1
NAT=$(aws cloudformation describe-stacks --stack-name sre2-dev-network --query 'Stacks[0].Outputs[?OutputKey==`NatPublicIp`].OutputValue' --output text)
SECRET=$(aws secretsmanager get-secret-value --secret-id sre2/dev/origin-secret --query SecretString --output text)
scripts/deploy.sh edge --yes --param "OriginSecret=$SECRET" --param "InternalSourceCidrs=$NAT/32" > /tmp/edge4.log 2>&1
KEY=$(python3 scripts/package_lambda.py tools/faults faults)
scripts/deploy.sh faults --yes --param "FaultsCodeKey=$KEY" > /tmp/faults2.log 2>&1
echo "nat=$NAT" > /tmp/day4-infra.done
