#!/usr/bin/env bash
# Build, test, scan and push all four workload images, then deploy the workload stack with their digests.
# Usage: scripts/release-workload.sh [extra deploy.sh --param arguments]
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
declare -a P=()
for svc in storefront inventory worker loadgen; do
  uri=$(scripts/build-push.sh "$svc" 2>"/tmp/bp-$svc.err" | tail -1)
  echo "$svc -> $uri"
  cap="$(echo "${svc:0:1}" | tr a-z A-Z)${svc:1}"
  P+=(--param "${cap}Image=$uri")
done
scripts/deploy.sh workload --yes "${P[@]}" "$@"
