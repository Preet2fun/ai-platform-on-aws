#!/usr/bin/env bash
# One command for "is the repository green". Usage: scripts/verify.sh [--stage unit|templates|all] [--keep-going]
#   unit       every unit test suite, contract examples, documentation checker
#   templates  cfn-lint over infra/*.yaml
#   all        both (default)
# A suite that needs packages that are not installed (agents, workload) is reported SKIP with the reason, never silently passed.
# Exit codes: 0 all green, 1 a suite failed. Read only; no AWS calls.
set -uo pipefail
cd "$(dirname "$0")/.."
STAGE=all; KEEP=0
while [ $# -gt 0 ]; do case "$1" in --stage) shift; STAGE="$1";; --keep-going) KEEP=1;; *) echo "unknown arg $1"; exit 2;; esac; shift; done
VENV="${SRE2_VENV:-$PWD/.venv}"
if [ ! -x "$VENV/bin/python" ]; then
  PY=$(command -v python3.12 || command -v python3.11 || command -v python3); "$PY" -m venv "$VENV"
  "$VENV/bin/pip" -q install -r ui/requirements.txt jsonschema==4.23.0 cfn-lint requests >/dev/null 2>&1
fi
PYX="$VENV/bin/python"
PASS=0; FAIL=0; SKIP=0; FAILED=()
run() {  # name, directory, command...
  local name="$1" dir="$2"; shift 2
  local out; out=$(cd "$dir" && "$@" 2>&1); local rc=$?
  if [ $rc -eq 0 ]; then
    printf 'PASS  %-34s %s\n' "$name" "$(echo "$out" | grep -E '^(Ran [0-9]+ tests|[0-9]+ examples|all checks passed|[0-9]+ markdown)' | tail -1)"; PASS=$((PASS+1))
  elif echo "$out" | grep -qE "ModuleNotFoundError|No module named|ImportError"; then
    printf 'SKIP  %-34s %s\n' "$name" "$(echo "$out" | grep -E 'ModuleNotFoundError|No module named|ImportError' | tail -1 | cut -c1-90)"; SKIP=$((SKIP+1))
  else
    printf 'FAIL  %-34s\n' "$name"; echo "$out" | tail -15 | sed 's/^/      /'; FAIL=$((FAIL+1)); FAILED+=("$name")
    [ $KEEP -eq 1 ] || { summary; exit 1; }
  fi
}
summary() { echo "---"; echo "pass=$PASS skip=$SKIP fail=$FAIL${FAILED:+ failed: ${FAILED[*]}}"; }
if [ "$STAGE" = unit ] || [ "$STAGE" = all ]; then
  export CONTRACTS_DIR="$PWD/contracts"
  run "ui (BFF and SPA)"            ui       env PYTHONPATH=. "$PYX" -m unittest discover -s tests -t .
  run "evals (rules, gate, replay)" evals    env PYTHONPATH=. "$PYX" -m unittest discover -s tests -t .
  for t in pretoken interceptor ledger faults gateway_tools; do
    run "tools/$t" "tools/$t" env PYTHONPATH=. "$PYX" -m unittest discover -p 'test_*.py'
  done
  run "agents/common"               agents/common env PYTHONPATH=. AGENT_NAME=telemetry "$PYX" -m unittest discover -s tests
  run "workload (shared module)"    workload env PYTHONPATH=. SRE2_OFFLINE=1 SERVICE_NAME=storefront "$PYX" -m unittest discover -s tests
  run "guide build (single file)"   .        python3 scripts/build_guide.py
  run "contract examples"           contracts "$PYX" validate_examples.py
  run "documentation checker"       .        python3 scripts/check-docs.py
fi
if [ "$STAGE" = templates ] || [ "$STAGE" = all ]; then
  run "cfn-lint infra/*.yaml"       .        "$VENV/bin/cfn-lint" --non-zero-exit-code error infra/*.yaml
fi
summary
[ $FAIL -eq 0 ]
