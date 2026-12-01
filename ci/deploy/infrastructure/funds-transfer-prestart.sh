#!/usr/bin/env bash
set -Eeuo pipefail

# ============================================================
# Banking APP environment-independent startup validation.
#
# Phase 1: Validate inherited systemd environment variables.
# Phase 2: Resolve Oracle and Kafka dependency endpoints.
# Phase 3: Verify TCP connectivity and Keycloak issuer.
# Phase 4: Retry unavailable dependencies before failing.
#
# Credentials are never printed or sourced from shell files.
# ============================================================

: "${FUNDS_DB_URL:?Database URL required}"
: "${FUNDS_KAFKA_BOOTSTRAP_SERVERS:?Kafka endpoint required}"
: "${FUNDS_JWT_ISSUER_URI:?Keycloak issuer required}"

# Phase 1: Validate Oracle JDBC endpoint.

if [[ "$FUNDS_DB_URL" =~ ^jdbc:oracle:thin:@//([a-zA-Z0-9.-]+):([0-9]{1,5})/([a-zA-Z0-9_.-]+)$ ]]; then
    DB_HOST="${BASH_REMATCH[1]}"
    DB_PORT="${BASH_REMATCH[2]}"
else
    echo "ERROR: Unsupported Oracle JDBC URL"
    exit 2
fi

# Phase 2: Validate Kafka bootstrap endpoint.
# Current lab architecture uses one bootstrap endpoint.

if [[ "$FUNDS_KAFKA_BOOTSTRAP_SERVERS" =~ ^([a-zA-Z0-9.-]+):([0-9]{1,5})$ ]]; then
    KAFKA_HOST="${BASH_REMATCH[1]}"
    KAFKA_PORT="${BASH_REMATCH[2]}"
else
    echo "ERROR: Unsupported Kafka bootstrap configuration"
    exit 2
fi

for port in "$DB_PORT" "$KAFKA_PORT"; do
    if (( 10#$port < 1 || 10#$port > 65535 )); then
        echo "ERROR: Invalid dependency port"
        exit 2
    fi
done

if [[ ! "$FUNDS_JWT_ISSUER_URI" =~ ^https?://[a-zA-Z0-9.-]+(:[0-9]+)?/realms/[a-zA-Z0-9_-]+$ ]]; then
    echo "ERROR: Invalid Keycloak issuer"
    exit 2
fi

tcp_ready() {
    timeout 3s bash -c \
        'exec 3<>"/dev/tcp/$1/$2"' \
        _ "$1" "$2" 2>/dev/null
}

identity_ready() {
    curl -fsS --max-time 3 \
        "$FUNDS_JWT_ISSUER_URI/.well-known/openid-configuration" |
    python3 -c '
import json
import sys

try:
    document = json.load(sys.stdin)
    sys.exit(0 if document.get("issuer") == sys.argv[1] else 1)
except (ValueError, AttributeError):
    sys.exit(1)
' "$FUNDS_JWT_ISSUER_URI"
}

# Phase 3: Dependency readiness.
# Overall retry budget remains below systemd TimeoutStartSec.

DEADLINE=$((SECONDS + 600))

for ((attempt=1; attempt<=60; attempt++)); do

    (( SECONDS < DEADLINE )) || break

    echo "Checking application dependencies: attempt $attempt/60"

    DB_READY=false
    KAFKA_READY=false
    IDENTITY_READY=false

    if tcp_ready "$DB_HOST" "$DB_PORT"; then
        DB_READY=true
    fi

    if tcp_ready "$KAFKA_HOST" "$KAFKA_PORT"; then
        KAFKA_READY=true
    fi

    if identity_ready; then
        IDENTITY_READY=true
    fi

    echo "Oracle=$DB_READY Kafka=$KAFKA_READY Keycloak=$IDENTITY_READY"

    if [[ "$DB_READY" == true &&
          "$KAFKA_READY" == true &&
          "$IDENTITY_READY" == true ]]; then

        echo "APPLICATION_DEPENDENCIES_READY"
        exit 0
    fi

    sleep 5
done

echo "ERROR: Application dependencies unavailable"
exit 1
