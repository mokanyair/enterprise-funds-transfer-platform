#!/usr/bin/env bash

# Generate software dependency inventories without
# rebuilding application binaries.

set -Eeuo pipefail

ROOT="$(git rev-parse --show-toplevel)"
BACKEND="$ROOT/application/funds-transfer-service"
FRONTEND="$ROOT/application/banking-ui"

echo "PHASE 1: Validate build outputs"

test -s "$BACKEND/target/funds-transfer-service-1.0.2-SNAPSHOT.jar"
test -s "$FRONTEND/dist/index.html"
test -d "$FRONTEND/node_modules"

echo "PHASE 2: Generate backend CycloneDX SBOM"

(
    cd "$BACKEND"

    mvn -B -ntp \
        org.cyclonedx:cyclonedx-maven-plugin:2.9.1:makeBom \
        -DoutputFormat=json \
        -DoutputName=sbom-backend \
        -DincludeTestScope=false
)

echo "PHASE 3: Generate frontend CycloneDX SBOM"

(
    cd "$FRONTEND"

    npm sbom \
        --sbom-format=cyclonedx \
        --omit=dev \
        > sbom-frontend.json
)

echo "PHASE 4: Validate generated inventories"

python3 - \
    "$BACKEND/target/sbom-backend.json" \
    "$FRONTEND/sbom-frontend.json" <<'PY'
import json
import sys
from pathlib import Path

for filename in sys.argv[1:]:
    path = Path(filename)
    data = json.loads(path.read_text())

    if data.get("bomFormat") != "CycloneDX":
        raise SystemExit(f"ERROR: Invalid SBOM format: {path}")

    components = data.get("components")

    if not isinstance(components, list) or not components:
        raise SystemExit(f"ERROR: Empty SBOM: {path}")

    print(f"PASS: {path.name}: {len(components)} components")
PY

echo "SBOM_GENERATION_SUCCESS"
