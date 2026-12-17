#!/usr/bin/env bash
# Build, test and push one service image (ARM64). Usage: scripts/build-push.sh <service> [context_dir]
#   context_dir defaults to "workload"; the Dockerfile is <context_dir>/<service>/Dockerfile and the repository sre2-<env>-<service>.
# Runs the Dockerfile test stage first (fails the build on any failing test), tags the final image with the
# git short sha plus a content hash, pushes it, waits for the ECR scan and refuses CRITICAL findings.
# Prints the image URI (with digest) on the last line.
set -euo pipefail
export AWS_PAGER=""
cd "$(dirname "$0")/.."
NAME="${1:?service, e.g. storefront}"; CTX="${2:-workload}"; DOCKERFILE="${DOCKERFILE:-$CTX/$NAME/Dockerfile}"
# HASH_PATHS (space separated) overrides the default hash inputs, for images built from the project root
[ -f "$DOCKERFILE" ] || { echo "missing $DOCKERFILE" >&2; exit 2; }
ENV_NAME="${SRE2_ENV:-dev}"; PROFILE="${AWS_PROFILE:-agentcore}"; REGION="${AWS_REGION:-us-east-1}"
ACCOUNT=$(aws sts get-caller-identity --profile "$PROFILE" --region "$REGION" --query Account --output text)
REPO="sre2-${ENV_NAME}-${NAME}"
REGISTRY="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"
# hash only the inputs this image copies: shared module, shared tests, this service's module and folder
if [ -n "${HASH_PATHS:-}" ]; then
  SRC_HASH=$(find $HASH_PATHS -type f -not -path '*/__pycache__/*' | sort | tr '\n' '\0' | xargs -0 shasum -a 256 | awk '{print $1}' | shasum -a 256 | cut -c1-10)
else
SRC_HASH=$( (for f in "$CTX/app/__init__.py" "$CTX/app/common.py" "$CTX/app/$NAME.py" "$CTX/tests/test_common.py"; do [ -f "$f" ] && echo "$f"; done; find "$CTX/$NAME" -type f -not -path '*/__pycache__/*') | sort | tr '\n' '\0' | xargs -0 shasum -a 256 | awk '{print $1}' | shasum -a 256 | cut -c1-10)
fi
GIT=$(git rev-parse --short HEAD 2>/dev/null || echo nogit)
TAG="${GIT}-${SRC_HASH}"
echo "building $REPO:$TAG" >&2
docker build --platform linux/arm64 --target test -f "$DOCKERFILE" -t "$REPO:test" "$CTX" >&2
docker build --platform linux/arm64 --target final -f "$DOCKERFILE" -t "$REGISTRY/$REPO:$TAG" "$CTX" >&2
aws ecr get-login-password --profile "$PROFILE" --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >&2
if aws ecr describe-images --repository-name "$REPO" --image-ids imageTag="$TAG" --profile "$PROFILE" --region "$REGION" >/dev/null 2>&1; then
  echo "tag $TAG already pushed (same source)" >&2
else
  docker push "$REGISTRY/$REPO:$TAG" >&2
fi
for i in $(seq 1 30); do
  ST=$(aws ecr describe-image-scan-findings --repository-name "$REPO" --image-id imageTag="$TAG" --profile "$PROFILE" --region "$REGION" --query 'imageScanStatus.status' --output text 2>/dev/null || echo PENDING)
  [ "$ST" = "COMPLETE" ] || [ "$ST" = "FAILED" ] || [ "$ST" = "UNSUPPORTED_IMAGE" ] && break
  sleep 5
done
CRIT=$(aws ecr describe-image-scan-findings --repository-name "$REPO" --image-id imageTag="$TAG" --profile "$PROFILE" --region "$REGION" --query 'imageScanFindings.findingSeverityCounts.CRITICAL' --output text 2>/dev/null || echo None)
HIGH=$(aws ecr describe-image-scan-findings --repository-name "$REPO" --image-id imageTag="$TAG" --profile "$PROFILE" --region "$REGION" --query 'imageScanFindings.findingSeverityCounts.HIGH' --output text 2>/dev/null || echo None)
echo "scan status=$ST critical=$CRIT high=$HIGH" >&2
if [ "$CRIT" != "None" ] && [ "$CRIT" != "0" ]; then
  # Allow only CRITICAL findings listed in scripts/scan-exceptions.json with a matching package and an expiry in the future (D35)
  aws ecr describe-image-scan-findings --repository-name "$REPO" --image-id imageTag="$TAG" --profile "$PROFILE" --region "$REGION" \
    --query "imageScanFindings.findings[?severity=='CRITICAL'].[name,attributes[?key=='package_name'].value|[0]]" --output json > /tmp/crit-$REPO.json
  LEFT=$(python3 - "$(dirname "$0")/scan-exceptions.json" "/tmp/crit-$REPO.json" <<'PY'
import json, sys, datetime
ex = {(e["cve"], e["package"]): e for e in json.load(open(sys.argv[1]))["exceptions"] if e["expires"] >= datetime.date.today().isoformat()}
left = [f"{c} ({p})" for c, p in json.load(open(sys.argv[2])) if (c, p) not in ex]
print(" ".join(left))
PY
)
  if [ -n "$LEFT" ]; then echo "CRITICAL vulnerabilities found; not releasing: $LEFT" >&2; exit 3; fi
  echo "CRITICAL findings all covered by unexpired exceptions in scripts/scan-exceptions.json" >&2
fi
DIGEST=$(aws ecr describe-images --repository-name "$REPO" --image-ids imageTag="$TAG" --profile "$PROFILE" --region "$REGION" --query 'imageDetails[0].imageDigest' --output text)
echo "$REGISTRY/$REPO@$DIGEST"
