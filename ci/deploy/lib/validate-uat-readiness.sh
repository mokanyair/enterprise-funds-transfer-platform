#!/usr/bin/env bash
set -Eeuo pipefail

ENVIRONMENT="${1:?Environment required}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() {
    echo "DEPLOYMENT_READINESS_FAILED: $1" >&2
    exit 1
}

echo "=== PHASE 1: Target identity ==="

bash "$SCRIPT_DIR/validate-uat-target.sh" "$ENVIRONMENT"

echo "=== PHASE 2: Runtime configuration ==="

python3 - "$ENVIRONMENT" <<'PY'
import json
import sys
import stat
from pathlib import Path

environment = sys.argv[1]

def require(condition, message):
    if not condition:
        raise SystemExit(message)

env_file = Path("/etc/funds-transfer/funds.env")
runtime = Path("/etc/novabank/runtime-config.json")
profile = Path(
    f"/etc/funds-transfer/application-{environment}.yml"
)

for path in (env_file, runtime, profile):
    require(
        path.is_file() and not path.is_symlink(),
        f"Invalid configuration file: {path}"
    )
    require(path.stat().st_uid == 0, f"Invalid owner: {path}")

require(
    stat.S_IMODE(env_file.stat().st_mode) == 0o600,
    "Unsafe credential file permissions"
)


# Validate the existing TEST backend environment.
# Never print credential values.

settings = {}

for line in env_file.read_text().splitlines():
    line = line.strip()

    if not line or line.startswith("#"):
        continue

    key, separator, value = line.partition("=")

    require(bool(separator), "Invalid environment assignment")
    require(key not in settings, f"Duplicate setting: {key}")

    settings[key] = value.strip()

expected = {
    "FUNDS_DB_URL":
        "jdbc:oracle:thin:@//10.30.21.131:1521/FREEPDB1",
    "FUNDS_DB_SCHEMA": "FUNDS_OWNER",
    "FUNDS_DB_USER": "FUNDS_APP",
    "FUNDS_JWT_ISSUER_URI":
        "http://auth.eftbank.internal:8180/realms/bank-uat",
    "FUNDS_KAFKA_BOOTSTRAP_SERVERS": "127.0.0.1:9092",
    "FLYWAY_ENABLED": "false",
    "SPRING_PROFILES_ACTIVE": "uat",
    "FUNDS_CORS_ALLOWED_ORIGINS": "http://localhost:6173",
    "FUNDS_JOBS_ENABLED": "false",
    "FUNDS_OUTBOX_PUBLISHER_ENABLED": "true"
}

for key, value in expected.items():
    require(settings.get(key) == value,
            f"Unexpected backend setting: {key}")

require(bool(settings.get("FUNDS_DB_PASSWORD")),
        "Database credential missing")

print("PASS: Backend environment configuration")

config = json.loads(runtime.read_text())

require(config["environment"] == environment,
        "Environment mismatch")
require(config["apiUrl"] == "/api/v1",
        "Incorrect API endpoint")
require(config["authMode"] == "keycloak",
        "Incorrect authentication mode")
require(config["useMocks"] is False,
        "Mock authentication enabled")
require(config["keycloak"]["realm"] == f"bank-{environment}",
        "Incorrect Keycloak realm")
require(config["keycloak"]["clientId"] == "banking-web",
        "Incorrect Keycloak client")
require(config["keycloak"]["url"] ==
        "http://auth.eftbank.internal:8180",
        "Incorrect Keycloak endpoint")

print("PASS: Runtime configuration")
print("PASS: Credential file permissions")
PY

if [[ "${2:-0}" == 0 ]]; then
echo "=== PHASE 3: Frontend runtime endpoint ==="

curl -fsS --max-time 5 \
    http://127.0.0.1/runtime-config.json |
python3 -c '
import json
import sys

actual = json.load(sys.stdin)
with open("/etc/novabank/runtime-config.json") as f:
    expected = json.load(f)

if actual != expected:
    raise SystemExit("Runtime HTTP configuration mismatch")

print("PASS: Frontend runtime endpoint")
'

fi
nginx -t
echo "=== PHASE 4: Required services ==="

for service in kafka-uat; do
    systemctl is-active --quiet "$service" ||
        fail "$service is unavailable"
done

echo "PASS: NGINX and Kafka services"

echo "=== PHASE 5: Dependency connectivity ==="

timeout 5 bash -c \
    'echo > /dev/tcp/10.30.21.131/1521' ||
    fail "Oracle unavailable"

echo "PASS: Oracle connectivity"

timeout 5 bash -c \
    'echo > /dev/tcp/127.0.0.1/9092' ||
    fail "Kafka unavailable"

echo "PASS: Kafka connectivity"

ISSUER="http://auth.eftbank.internal:8180/realms/bank-${ENVIRONMENT}"

curl -fsS --max-time 5 \
    "$ISSUER/.well-known/openid-configuration" |
python3 -c '
import json
import sys

if json.load(sys.stdin)["issuer"] != sys.argv[1]:
    raise SystemExit("Keycloak issuer mismatch")

print("PASS: Keycloak issuer")
' "$ISSUER"

if [[ "${2:-0}" == 0 ]]; then
systemctl is-active --quiet nginx
echo "=== PHASE 6: Existing backend readiness ==="

systemctl is-active --quiet funds-transfer ||
    fail "Backend service unavailable"

curl -fsS --max-time 10 \
    http://127.0.0.1:8080/actuator/health/readiness |
python3 -c '
import json
import sys

if json.load(sys.stdin)["status"] != "UP":
    raise SystemExit("Backend is not ready")

print("PASS: Backend readiness")
'

fi
echo "DEPLOYMENT_READINESS_SUCCESS"
