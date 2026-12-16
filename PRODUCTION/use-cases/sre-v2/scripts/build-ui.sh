#!/usr/bin/env bash
# Build, test (inside the Dockerfile test stage), scan and push the UI image. Prints the image URI with digest on the last line.
# Usage: scripts/build-ui.sh
set -euo pipefail
cd "$(dirname "$0")/.."
DOCKERFILE=ui/Dockerfile HASH_PATHS="ui contracts" exec scripts/build-push.sh ui .
