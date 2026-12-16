#!/usr/bin/env bash
# Restore the workload to one task per service and the baseline load generator. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/deploy.sh workload --yes --param ServiceDesiredCount=1 --param LoadgenDesiredCount=1
