#!/usr/bin/env bash

# Purpose:
# Validate and atomically install environment-specific
# frontend runtime configuration.
#
# Supported environments: TEST and UAT.
# This script does not restart NGINX or deploy binaries.

set -Eeuo pipefail

# Phase 1: Validate execution privileges and arguments.

[[ "$EUID" -eq 0 ]] || {
    echo "ERROR: Root privileges required" >&2
    exit 1
}

[[ "$#" -eq 2 ]] || {
    echo "Usage: $0 <test|uat> <configuration-file>" >&2
    exit 1
}

ENVIRONMENT="$1"
SOURCE="$2"

case "$ENVIRONMENT" in
    test|uat) ;;
    *)
        echo "ERROR: Unsupported environment" >&2
        exit 1
        ;;
esac

[[ -f "$SOURCE" && ! -L "$SOURCE" ]] || {
    echo "ERROR: Invalid configuration file" >&2
    exit 1
}

# Phase 2: Prepare configuration directory.

DESTINATION="/etc/novabank/runtime-config.json"

install -d -o root -g root -m 0755 /etc/novabank

TEMP=$(mktemp /etc/novabank/.runtime-config.XXXXXXXX)

trap 'rm -f -- "$TEMP"' EXIT

# Phase 3: Validate environment configuration.

python3 - "$ENVIRONMENT" "$SOURCE" "$TEMP" <<'PY'
import json
import sys
from pathlib import Path

environment, source, destination = sys.argv[1:]

expected = {
    "environment": environment,
    "apiUrl": "/api/v1",
    "authMode": "keycloak",
    "useMocks": False,
    "keycloak": {
        "url": "http://auth.eftbank.internal:8180",
        "realm": f"bank-{environment}",
        "clientId": "banking-web"
    }
}

data = json.loads(Path(source).read_text())

if data != expected or data.get("useMocks") is not False:
    raise SystemExit("ERROR: Runtime configuration validation failed")

Path(destination).write_text(
    json.dumps(expected, indent=2) + "\n"
)

print("RUNTIME_CONFIGURATION_VALIDATED")
PY

# Phase 4: Apply permissions and SELinux context.

chown root:root "$TEMP"
chmod 0644 "$TEMP"

if command -v selinuxenabled >/dev/null && selinuxenabled; then
    chcon -t httpd_sys_content_t "$TEMP"
fi

# Phase 5: Atomically activate configuration.

mv -fT "$TEMP" "$DESTINATION"

# Phase 6: Record configuration integrity.

sha256sum "$DESTINATION"

echo "RUNTIME_CONFIGURATION_INSTALL_SUCCESS"
