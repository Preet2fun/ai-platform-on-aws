#!/usr/bin/env bash
# Scale the UI service to zero (no Fargate cost). Sign-in stops working; sessions in the table expire by themselves. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/deploy.sh ui --yes --param ServiceDesiredCount=0
