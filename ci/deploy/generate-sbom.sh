#!/usr/bin/env bash
set -Eeuo pipefail

# Generate release SBOM inventories using existing build outputs.
# No application rebuild or additional Maven execution is required.

ROOT="$(git rev-parse --show-toplevel)"

BACKEND="$ROOT/application/funds-transfer-service"
FRONTEND="$ROOT/application/banking-ui"
REPORTS="$ROOT/reports/sca"

mkdir -p "$REPORTS"

BACKEND_SOURCE="$BACKEND/target/bom.json"
BACKEND_SBOM="$BACKEND/target/sbom-backend.json"
FRONTEND_SBOM="$FRONTEND/sbom-frontend.json"

echo "=== Validate SBOM prerequisites ==="

test -s "$BACKEND_SOURCE"
test -s "$FRONTEND/package-lock.json"
test -d "$FRONTEND/node_modules"

# Remove stale release inventories.
rm -f -- "$BACKEND_SBOM" "$FRONTEND_SBOM"

echo "=== Reuse backend CycloneDX SBOM ==="

install -m 0644 \
    "$BACKEND_SOURCE" \
    "$BACKEND_SBOM"

echo "=== Generate frontend CycloneDX SBOM ==="

(
    cd "$FRONTEND"

    npm sbom \
        --sbom-format=cyclonedx \
        --omit=dev \
        > sbom-frontend.json
)

echo "=== Validate both SBOM inventories ==="

python3 - "$BACKEND_SBOM" "$FRONTEND_SBOM" <<'PY'
import json
import sys
from pathlib import Path

def reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result

for filename in sys.argv[1:]:
    path = Path(filename)

    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_size == 0
    ):
        raise SystemExit(f"Invalid SBOM file: {path}")

    with path.open(encoding="utf-8") as stream:
        document = json.load(
            stream,
            object_pairs_hook=reject_duplicates
        )

    if not isinstance(document, dict):
        raise SystemExit(f"Invalid SBOM structure: {path}")

    if document.get("bomFormat") != "CycloneDX":
        raise SystemExit(f"Invalid SBOM format: {path}")

    components = document.get("components")

    if not isinstance(components, list) or not components:
        raise SystemExit(f"Empty SBOM inventory: {path}")

    if any(not isinstance(c, dict) for c in components):
        raise SystemExit(f"Invalid SBOM component: {path}")

    print(f"VALIDATED: {path.name}")
    print(f"Components: {len(components)}")

print("RELEASE_SBOM_VALIDATION_SUCCESS")
PY

# Archive through the existing Jenkins SCA report configuration.

install -m 0644 \
    "$BACKEND_SBOM" \
    "$REPORTS/sbom-backend.json"

install -m 0644 \
    "$FRONTEND_SBOM" \
    "$REPORTS/sbom-frontend.json"

echo "RELEASE_SBOM_GENERATION_SUCCESS"
