#!/usr/bin/env bash
# Scale the workload (and later the triggers) to zero. Idempotent. NAT, ALB and CloudFront stay (they are the fixed cost).
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/deploy.sh workload --yes --param ServiceDesiredCount=0 --param LoadgenDesiredCount=0
