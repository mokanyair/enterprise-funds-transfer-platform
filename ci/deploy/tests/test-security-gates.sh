#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"

trap 'rm -rf "$WORK"' EXIT

mkdir -p "$WORK/bin" "$WORK/scripts"
mkdir -p "$WORK/etc/funds-transfer" "$WORK/etc/novabank"

export MOCK_ROOT="$WORK"
export PATH="$WORK/bin:$PATH"

# ============================================================
# Phase 1: Prepare isolated copies of production validators.
# Only filesystem paths and fixture ownership are substituted.
# ============================================================

cp "$ROOT/lib/validate-target.sh" "$WORK/scripts/"
cp "$ROOT/lib/validate-readiness.sh" "$WORK/scripts/"
cp "$ROOT/infrastructure/funds-transfer-prestart.sh" "$WORK/scripts/"

python3 - "$WORK" <<'PY'
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])

p = root / "scripts/validate-readiness.sh"
text = p.read_text()

for path in ("/etc/funds-transfer", "/etc/novabank"):
    if path not in text:
        raise SystemExit(f"Missing expected path: {path}")

    text = text.replace(path, str(root) + path)

marker = "path.stat().st_uid == 0"

if text.count(marker) != 1:
    raise SystemExit("Unexpected ownership validation structure")

text = text.replace(
    marker,
    f"path.stat().st_uid == {os.getuid()}"
)

p.write_text(text)

# Accelerate startup retry testing in the isolated copy only.
p = root / "scripts/funds-transfer-prestart.sh"
text = p.read_text()

for old, new in (
    ("attempt<=60", "attempt<=2"),
    ("sleep 5", "sleep 0"),
):
    if text.count(old) != 1:
        raise SystemExit(f"Unexpected startup structure: {old}")

    text = text.replace(old, new)

p.write_text(text)
PY

# ============================================================
# Phase 2: Create simulated external dependencies.
# ============================================================

cat > "$WORK/bin/curl" <<'MOCK'
#!/usr/bin/env bash
set -Eeuo pipefail

case "$*" in
    *latest/api/token*)
        [[ "${MOCK_IMDS:-up}" == up ]] || exit 22
        echo fixture-token
        ;;
    *latest/meta-data/instance-id*)
        echo "${MOCK_INSTANCE:-i-0ded4009e54c9c1cd}"
        ;;
    *latest/meta-data/iam/security-credentials/*)
        echo "${MOCK_ROLE:-BankingTestApplicationRole}"
        ;;
    *runtime-config.json*)
        if [[ "${MOCK_RUNTIME_HTTP:-valid}" == invalid ]]; then
            echo '{}'
        else
            cat "$MOCK_ROOT/etc/novabank/runtime-config.json"
        fi
        ;;
    *openid-configuration*)
        [[ "${MOCK_IDENTITY:-up}" == up ]] || exit 22

        printf '{"issuer":"%s"}\n' \
            "${MOCK_ISSUER:-http://auth.eftbank.internal:8180/realms/bank-test}"
        ;;
    *actuator/health/readiness*)
        printf '{"status":"%s"}\n' "${MOCK_HEALTH:-UP}"
        ;;
    *)
        exit 90
        ;;
esac
MOCK

cat > "$WORK/bin/systemctl" <<'MOCK'
#!/usr/bin/env bash
set -Eeuo pipefail

service="${@: -1}"

[[ "$service" != "${MOCK_FAILED_SERVICE:-none}" ]]
MOCK

cat > "$WORK/bin/timeout" <<'MOCK'
#!/usr/bin/env bash
set -Eeuo pipefail

case "$*" in
    *10.30.21.63*)
        [[ "${MOCK_ORACLE:-up}" == up ]]
        ;;
    *127.0.0.1*)
        [[ "${MOCK_KAFKA:-up}" == up ]]
        ;;
    *)
        exit 90
        ;;
esac
MOCK

chmod 755 "$WORK/bin/"*

# ============================================================
# Phase 3: Prepare valid configuration fixtures.
# ============================================================

ENV_FILE="$WORK/etc/funds-transfer/funds.env"
RUNTIME="$WORK/etc/novabank/runtime-config.json"

cat > "$ENV_FILE" <<'ENV'
FUNDS_DB_URL=jdbc:oracle:thin:@//10.30.21.63:1521/FREEPDB1
FUNDS_DB_SCHEMA=FUNDS_OWNER
FUNDS_DB_USER=FUNDS_APP
FUNDS_DB_PASSWORD=synthetic-test-password
FUNDS_JWT_ISSUER_URI=http://auth.eftbank.internal:8180/realms/bank-test
FUNDS_KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:9092
FLYWAY_ENABLED=false
FUNDS_JOBS_ENABLED=false
FUNDS_OUTBOX_PUBLISHER_ENABLED=true
ENV

chmod 600 "$ENV_FILE"

printf 'spring: {}\n' \
    > "$WORK/etc/funds-transfer/application-test.yml"

cat > "$RUNTIME" <<'JSON'
{
  "environment": "test",
  "apiUrl": "/api/v1",
  "authMode": "keycloak",
  "useMocks": false,
  "keycloak": {
    "realm": "bank-test",
    "clientId": "banking-web",
    "url": "http://auth.eftbank.internal:8180"
  }
}
JSON

cp "$ENV_FILE" "$WORK/env.original"
cp "$RUNTIME" "$WORK/runtime.original"

export FUNDS_DB_URL=jdbc:oracle:thin:@//10.30.21.63:1521/FREEPDB1
export FUNDS_KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:9092
export FUNDS_JWT_ISSUER_URI=http://auth.eftbank.internal:8180/realms/bank-test

TARGET="$WORK/scripts/validate-target.sh"
READY="$WORK/scripts/validate-readiness.sh"
STARTUP="$WORK/scripts/funds-transfer-prestart.sh"

COUNT=0

accept() {
    local marker="$1"
    shift

    if ! "$@" > "$WORK/result.log" 2>&1; then
        cat "$WORK/result.log"
        exit 1
    fi

    grep -Fq "$marker" "$WORK/result.log"

    COUNT=$((COUNT + 1))
    echo "PASS"
}

reject() {
    local marker="$1"
    shift

    if "$@" > "$WORK/result.log" 2>&1; then
        echo "FAIL: Invalid condition accepted"
        cat "$WORK/result.log"
        exit 1
    fi

    if ! grep -Fq "$marker" "$WORK/result.log"; then
        echo "FAIL: Unexpected rejection reason"
        cat "$WORK/result.log"
        exit 1
    fi

    COUNT=$((COUNT + 1))
    echo "PASS"
}

# ============================================================
# Phase 4: Instance identity and environment isolation.
# ============================================================

echo "TEST 1: Valid TEST instance"
accept TARGET_IDENTITY_VALIDATION_SUCCESS bash "$TARGET" test

echo "TEST 2: Incorrect instance"
reject "Incorrect deployment instance" \
    env MOCK_INSTANCE=i-00000000000000000 bash "$TARGET" test

echo "TEST 3: Incorrect IAM role"
reject "Incorrect instance IAM role" \
    env MOCK_ROLE=BankingUatApplicationRole bash "$TARGET" test

echo "TEST 4: Disabled UAT"
reject "UAT deployment is not enabled" bash "$TARGET" uat

echo "TEST 5: Unsupported environment"
reject "Unsupported environment" bash "$TARGET" prod

# ============================================================
# Phase 5: Configuration and readiness validation.
# ============================================================

echo "TEST 6: Valid deployment readiness"
accept DEPLOYMENT_READINESS_SUCCESS bash "$READY" test

echo "TEST 7: Unsafe credential permissions"
chmod 640 "$ENV_FILE"
reject "Unsafe credential file permissions" bash "$READY" test
chmod 600 "$ENV_FILE"

echo "TEST 8: Incorrect database schema"
sed -i 's/FUNDS_OWNER/INVALID_OWNER/' "$ENV_FILE"
reject "Unexpected backend setting: FUNDS_DB_SCHEMA" \
    bash "$READY" test
cp "$WORK/env.original" "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "TEST 9: Missing database credential"
sed -i '/^FUNDS_DB_PASSWORD=/d' "$ENV_FILE"
reject "Database credential missing" bash "$READY" test
cp "$WORK/env.original" "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "TEST 10: Duplicate environment assignment"
echo "FLYWAY_ENABLED=true" >> "$ENV_FILE"
reject "Duplicate setting: FLYWAY_ENABLED" bash "$READY" test
cp "$WORK/env.original" "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "TEST 11: Incorrect frontend environment"
sed -i 's/"environment": "test"/"environment": "uat"/' "$RUNTIME"
reject "Environment mismatch" bash "$READY" test
cp "$WORK/runtime.original" "$RUNTIME"

echo "TEST 12: Mock authentication enabled"
sed -i 's/"useMocks": false/"useMocks": true/' "$RUNTIME"
reject "Mock authentication enabled" bash "$READY" test
cp "$WORK/runtime.original" "$RUNTIME"

echo "TEST 13: Runtime HTTP configuration mismatch"
reject "Runtime HTTP configuration mismatch" \
    env MOCK_RUNTIME_HTTP=invalid bash "$READY" test

echo "TEST 14: NGINX unavailable"
reject "nginx is unavailable" \
    env MOCK_FAILED_SERVICE=nginx bash "$READY" test

echo "TEST 15: Kafka service unavailable"
reject "kafka is unavailable" \
    env MOCK_FAILED_SERVICE=kafka bash "$READY" test

echo "TEST 16: Oracle unavailable"
reject "Oracle unavailable" \
    env MOCK_ORACLE=down bash "$READY" test

echo "TEST 17: Kafka connectivity unavailable"
reject "Kafka unavailable" \
    env MOCK_KAFKA=down bash "$READY" test

echo "TEST 18: Incorrect Keycloak issuer"
reject "Keycloak issuer mismatch" \
    env MOCK_ISSUER=http://invalid/realms/bank-uat bash "$READY" test

echo "TEST 19: Backend service unavailable"
reject "Backend service unavailable" \
    env MOCK_FAILED_SERVICE=funds-transfer bash "$READY" test

echo "TEST 20: Backend readiness DOWN"
reject "Backend is not ready" \
    env MOCK_HEALTH=DOWN bash "$READY" test

# ============================================================
# Phase 6: Startup dependency behavior.
# ============================================================

echo "TEST 21: All startup dependencies available"
accept APPLICATION_DEPENDENCIES_READY bash "$STARTUP"

echo "TEST 22: Startup rejects unavailable Oracle"
reject "Application dependencies unavailable" \
    env MOCK_ORACLE=down bash "$STARTUP"

echo "TEST 23: Startup rejects unavailable Kafka"
reject "Application dependencies unavailable" \
    env MOCK_KAFKA=down bash "$STARTUP"

echo "TEST 24: Startup rejects incorrect identity issuer"
reject "Application dependencies unavailable" \
    env MOCK_ISSUER=http://invalid/realms/bank-uat bash "$STARTUP"

echo "ALL $COUNT INDEPENDENT SECURITY GATE TESTS PASSED"
