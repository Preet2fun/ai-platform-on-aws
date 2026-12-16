#!/usr/bin/env bash
# One-off (Day 6): replace the managed basic-execution policy with own-log-group-only on every Lambda role.
set -uo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
for s in foundation identity observability faults; do
  scripts/deploy.sh "$s" --yes > "/tmp/d6-$s.log" 2>&1; echo "$s: $(tail -1 /tmp/d6-$s.log | cut -c1-60) / $(grep -cE 'UPDATE_COMPLETE' /tmp/d6-$s.log) complete"
done
scripts/deploy-tools.sh > /tmp/d6-tools.log 2>&1; echo "tools: $(grep -cE 'UPDATE_COMPLETE' /tmp/d6-tools.log) complete"
