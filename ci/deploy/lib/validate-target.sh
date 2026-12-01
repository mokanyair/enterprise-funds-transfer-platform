#!/usr/bin/env bash
set -Eeuo pipefail

ENVIRONMENT="${1:?Environment required}"

case "$ENVIRONMENT" in
    test)
        EXPECTED_INSTANCE="i-0ded4009e54c9c1cd"
        EXPECTED_ROLE="BankingTestApplicationRole"
        ;;
    uat)
        echo "ERROR: UAT deployment is not enabled"
        exit 2
        ;;
    *)
        echo "ERROR: Unsupported environment"
        exit 2
        ;;
esac

TOKEN=$(curl -fsS --max-time 5 -X PUT \
    http://169.254.169.254/latest/api/token \
    -H "X-aws-ec2-metadata-token-ttl-seconds: 60")

metadata() {
    curl -fsS --max-time 5 \
        -H "X-aws-ec2-metadata-token: $TOKEN" \
        "http://169.254.169.254/latest/meta-data/$1"
}

ACTUAL_INSTANCE=$(metadata instance-id)
ACTUAL_ROLE=$(metadata iam/security-credentials/)

[[ "$ACTUAL_INSTANCE" == "$EXPECTED_INSTANCE" ]] || {
    echo "ERROR: Incorrect deployment instance"
    exit 1
}

[[ "$ACTUAL_ROLE" == "$EXPECTED_ROLE" ]] || {
    echo "ERROR: Incorrect instance IAM role"
    exit 1
}

echo "Environment: $ENVIRONMENT"
echo "Instance: $ACTUAL_INSTANCE"
echo "IAM role: $ACTUAL_ROLE"

echo "TARGET_IDENTITY_VALIDATION_SUCCESS"
