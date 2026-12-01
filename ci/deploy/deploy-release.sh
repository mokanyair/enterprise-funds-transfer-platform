#!/usr/bin/env bash
set -euo pipefail
umask 077

# ============================================================
# Phase 1: Validate deployment target and release identity.
# Phase 2: Package remote installer and required libraries.
# Phase 3: Generate SSM command parameters.
# Phase 4: Execute deployment on validated target.
# Phase 5: Poll and report the final deployment result.
# ============================================================

ENVIRONMENT="${1:?Environment required}"
PREFIX="${2:?Release prefix required}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

TARGET="$(python3 ci/deploy/lib/resolve-environment.py "$ENVIRONMENT" "$PREFIX")"

IFS=$'\t' read -r RESOLVED_REGION RESOLVED_BUCKET RESOLVED_INSTANCE <<< "$TARGET"

for pair in \
    "AWS_REGION:$RESOLVED_REGION" \
    "ARTIFACT_BUCKET:$RESOLVED_BUCKET" \
    "TARGET_INSTANCE_ID:$RESOLVED_INSTANCE"
do
    name="${pair%%:*}"
    expected="${pair#*:}"

    if [[ -n "${!name:-}" && "${!name}" != "$expected" ]]; then
        echo "Conflicting deployment override: $name" >&2
        exit 2
    fi
done

if [[ "$ENVIRONMENT" == test &&
      -n "${TEST_INSTANCE_ID:-}" &&
      "$TEST_INSTANCE_ID" != "$RESOLVED_INSTANCE" ]]; then
    echo "Conflicting TEST_INSTANCE_ID" >&2
    exit 2
fi

AWS_REGION="$RESOLVED_REGION"
ARTIFACT_BUCKET="$RESOLVED_BUCKET"
TARGET_INSTANCE_ID="$RESOLVED_INSTANCE"

export ENVIRONMENT

echo "DEPLOYMENT_TARGET_VALIDATED: $ENVIRONMENT $TARGET_INSTANCE_ID"

mkdir -p .ci-release

# Phase 2: Package only the files needed by the remote installer.
tar -czf .ci-release/deployment-bundle.tar.gz \
    -C ci/deploy \
    remote-install.sh \
    lib/deployment-common.sh \
    lib/validate-artifact.py \
    lib/release-state.py \
    lib/validate-target.sh \
    lib/validate-readiness.sh \
    lib/extract-frontend.py

BUNDLE_B64="$(base64 -w0 .ci-release/deployment-bundle.tar.gz)"

BUNDLE_SHA="$(sha256sum     .ci-release/deployment-bundle.tar.gz | awk '{print $1}')"

export BUNDLE_SHA
export BUNDLE_B64 PREFIX AWS_REGION ARTIFACT_BUCKET

# Phase 3: Use a unique temporary directory on the TEST server.
python3 - <<'PY'
import json
import os
import shlex

bundle = os.environ["BUNDLE_B64"]

arguments = " ".join(shlex.quote(value) for value in [
    os.environ["ARTIFACT_BUCKET"],
    os.environ["PREFIX"],
    os.environ["AWS_REGION"],
    os.environ["ENVIRONMENT"],
])

commands = [
    "set -eu",
    'WORK_DIR="$(mktemp -d /tmp/banking-deploy.XXXXXXXX)"',
    """trap 'rm -rf -- "$WORK_DIR"' EXIT""",
    'base64 -d > "$WORK_DIR/bundle.tar.gz" <<\'BUNDLE64\'',
    bundle,
    "BUNDLE64",
    'cd "$WORK_DIR"',
    'printf "%s  bundle.tar.gz\\n" ' +
        shlex.quote(os.environ["BUNDLE_SHA"]) +
        ' | sha256sum -c -',
    'echo "DEPLOYMENT_BUNDLE_INTEGRITY_VERIFIED"',
    'tar -xzf "$WORK_DIR/bundle.tar.gz" -C "$WORK_DIR"',
    'chmod 700 "$WORK_DIR/remote-install.sh"',
    f'bash "$WORK_DIR/remote-install.sh" {arguments}',
]

parameters = {
    "commands": commands,
    "executionTimeout": ["900"],
}

with open(".ci-release/ssm-parameters.json", "w") as stream:
    json.dump(parameters, stream)
PY

# Phase 4: Submit the deployment using the existing SSM document.
COMMAND_ID="$(aws ssm send-command \
    --region "$AWS_REGION" \
    --instance-ids "$TARGET_INSTANCE_ID" \
    --document-name AWS-RunShellScript \
    --comment "Banking $ENVIRONMENT resilient release deployment" \
    --parameters file://.ci-release/ssm-parameters.json \
    --timeout-seconds 60 \
    --query 'Command.CommandId' \
    --output text)"

echo "SSM command: $COMMAND_ID"

# Phase 5: Poll for a terminal status within Jenkins stage limits.
STATUS=Pending
DEADLINE=$((SECONDS + 1020))

while (( SECONDS < DEADLINE )); do
    STATUS="$(aws ssm get-command-invocation \
        --region "$AWS_REGION" \
        --command-id "$COMMAND_ID" \
        --instance-id "$TARGET_INSTANCE_ID" \
        --cli-connect-timeout 3 \
        --cli-read-timeout 5 \
        --query Status \
        --output text 2>/dev/null || true)"

    case "$STATUS" in
        Success|Failed|Cancelled|TimedOut)
            break
            ;;
    esac

    sleep 5
done

RESULT="$(aws ssm get-command-invocation \
    --region "$AWS_REGION" \
    --command-id "$COMMAND_ID" \
    --instance-id "$TARGET_INSTANCE_ID" \
    --cli-connect-timeout 3 \
    --cli-read-timeout 5 \
    --query '{Status:Status,Details:StatusDetails,ResponseCode:ResponseCode,Stdout:StandardOutputContent,Stderr:StandardErrorContent}' \
    --output json)"

printf '%s\\n' "$RESULT"

if [[ "$STATUS" != Success ]] ||
   ! python3 -c '
import json, sys
result = json.load(sys.stdin)
if (
    result.get("Status") != "Success"
    or type(result.get("ResponseCode")) is not int
    or result["ResponseCode"] != 0
):
    raise SystemExit("Invalid SSM deployment result")
' <<< "$RESULT"; then
    echo "$ENVIRONMENT deployment not successful: ${STATUS:-Unknown}" >&2
    echo "Inspect SSM command $COMMAND_ID before retrying" >&2
    exit 1
fi

echo "${ENVIRONMENT^^}_DEPLOYMENT_SUCCESS"
