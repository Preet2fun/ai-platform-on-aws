#!/usr/bin/env bash
# Test and package the trigger Lambda, then deploy the trigger stack (alarm rule, queue, trigger, sweeper).
# Usage: scripts/deploy-trigger.sh [extra deploy.sh --param arguments]
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
(cd tools/trigger && python3 -m unittest test_handler)
KEY=$(python3 scripts/package_lambda.py tools/trigger trigger)
scripts/deploy.sh trigger --yes --param "TriggerCodeKey=$KEY" "$@"
