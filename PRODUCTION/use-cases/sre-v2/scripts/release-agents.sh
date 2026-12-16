#!/usr/bin/env bash
# Build, test, scan and push the agent images (from the project root), then deploy the agents stack.
# Usage: scripts/release-agents.sh [agent ...]   (default: every agent listed in infra/gen_agents.py)
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"; ENV_NAME="${SRE2_ENV:-dev}"
AGENTS="${*:-$(python3 -c 'import re;print(" ".join(re.findall(r"\(\"([a-z]+)\", \"global", open("infra/gen_agents.py").read())))')}"
python3 infra/gen_agents.py
declare -a P=()
for a in $AGENTS; do
  uri=$(DOCKERFILE="agents/$a/Dockerfile" HASH_PATHS="agents/common agents/$a contracts" scripts/build-push.sh "agent-$a" . 2>"/tmp/bp-agent-$a.err" | tail -1)
  echo "$a -> $uri ($(grep 'scan status' /tmp/bp-agent-$a.err))"
  P+=(--param "$(echo "${a:0:1}" | tr a-z A-Z)${a:1}Image=$uri")
done
out() { aws cloudformation describe-stacks --stack-name "sre2-$ENV_NAME-identity" --profile "$PROFILE" --region "$REGION" --query "Stacks[0].Outputs[?OutputKey==\`$1\`].OutputValue" --output text; }
CLIENTS="$(out UiClientId),$(out MachineClientAId),$(out MachineClientBId),$(out MachineClientCId),$(out EvalClientId)"
scripts/deploy.sh agents --yes --param "AllowedClients=$CLIENTS" "${P[@]}"
