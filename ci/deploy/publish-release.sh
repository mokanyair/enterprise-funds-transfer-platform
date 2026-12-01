#!/usr/bin/env bash
set -Eeuo pipefail

# ============================================================
# Publish environment-neutral full-stack application releases.
#
# Phase 1: Validate release identity and build outputs.
# Phase 2: Package backend and frontend artifacts.
# Phase 3: Generate SHA256 checksums.
# Phase 4: Generate shared release manifest.
# Phase 5: Publish immutable artifacts to S3.
# Phase 6: Publish manifest as release completion marker.
# ============================================================

: "${AWS_REGION:=us-east-1}"
: "${ARTIFACT_BUCKET:=eftabankingnvddatavdc}"
: "${GIT_COMMIT:?GIT_COMMIT required}"
: "${BUILD_NUMBER:?BUILD_NUMBER required}"
: "${JOB_NAME:?JOB_NAME required}"

JAR="application/funds-transfer-service/target/funds-transfer-service-1.0.2-SNAPSHOT.jar"
FRONTEND="application/banking-ui/dist"
RELEASE_DIR=".ci-release"

echo "PHASE 1: Validate release inputs"

[[ "$GIT_COMMIT" =~ ^[a-f0-9]{40}$ ]] || {
    echo "ERROR: Invalid Git commit SHA" >&2
    exit 1
}

[[ "$BUILD_NUMBER" =~ ^[0-9]+$ ]] || {
    echo "ERROR: Invalid build number" >&2
    exit 1
}

[[ "$(git rev-parse HEAD)" == "$GIT_COMMIT" ]] || {
    echo "ERROR: Release commit differs from checkout" >&2
    exit 1
}

[[ -s "$JAR" ]] || {
    echo "ERROR: Backend JAR missing" >&2
    exit 1
}

[[ -s "$FRONTEND/index.html" && -d "$FRONTEND/assets" ]] || {
    echo "ERROR: Frontend build missing" >&2
    exit 1
}

PREFIX="jenkins-artifacts/banking-app/releases/${GIT_COMMIT}/build-${BUILD_NUMBER}"

mkdir -p "$RELEASE_DIR"

# Remove stale completion marker from any previous execution.
rm -f -- "$RELEASE_DIR/release-prefix.txt" \
    "$RELEASE_DIR/quality-evidence.json"

echo "PHASE 2: Package application artifacts"

cp "$JAR" "$RELEASE_DIR/app.jar"

# Reject unexpected filesystem objects before packaging.
UNSAFE="$(find "$FRONTEND" ! -type f ! -type d -print -quit)"

[[ -z "$UNSAFE" ]] || {
    echo "ERROR: Unsupported frontend filesystem object" >&2
    exit 1
}

# Exclude the development mock service worker and source maps.
tar \
    --exclude='./mockServiceWorker.js' \
    --exclude='*.map' \
    -czf "$RELEASE_DIR/frontend.tar.gz" \
    -C "$FRONTEND" .

echo "PHASE 3: Generate artifact checksums"

(
    cd "$RELEASE_DIR"

    sha256sum app.jar > app.jar.sha256

    sha256sum frontend.tar.gz > frontend.tar.gz.sha256

    sha256sum -c app.jar.sha256

    sha256sum -c frontend.tar.gz.sha256
)

echo "PHASE 4A: Package SBOM inventories"

install -m 0644 \
    application/funds-transfer-service/target/sbom-backend.json \
    "$RELEASE_DIR/sbom-backend.json"

install -m 0644 \
    application/banking-ui/sbom-frontend.json \
    "$RELEASE_DIR/sbom-frontend.json"

echo "PHASE 4B: Generate build provenance"

python3 ci/deploy/generate-provenance.py

echo "PHASE 4C: Generate Jenkins quality evidence"

python3 ci/deploy/certification/generate-quality-evidence.py

echo "PHASE 4D: Generate release manifest"

python3 - "$GIT_COMMIT" "$BUILD_NUMBER" <<'PY'
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path

release = Path(".ci-release")

def sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            digest.update(chunk)

    return digest.hexdigest()

backend = release / "app.jar"
frontend = release / "frontend.tar.gz"

backend_sha = sha256(backend)
frontend_sha = sha256(frontend)

manifest = {
    "schema_version": 4,
    "commit": sys.argv[1],
    "build_number": sys.argv[2],
    "application": "banking-app",
    "originating_job": os.environ["JOB_NAME"],
    "integrity_model": "sha256-iam-s3",
    "sha256": backend_sha,
    "published_utc": datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat(),
    "artifacts": {
        "backend": {
            "filename": backend.name,
            "sha256": backend_sha,
            "size_bytes": backend.stat().st_size
        },
        "frontend": {
            "filename": frontend.name,
            "sha256": frontend_sha,
            "size_bytes": frontend.stat().st_size
        }
    }
}

manifest["evidence"] = {}

for name in (
    "app.jar.sha256",
    "frontend.tar.gz.sha256",
    "sbom-backend.json",
    "sbom-frontend.json",
    "provenance.json",
):
    path = release / name

    if not path.is_file() or path.is_symlink():
        raise SystemExit(f"ERROR: Invalid evidence file: {name}")

    if path.stat().st_size == 0:
        raise SystemExit(f"ERROR: Empty evidence file: {name}")

    manifest["evidence"][name] = {
        "filename": name,
        "sha256": sha256(path),
        "size_bytes": path.stat().st_size,
    }

quality = release / "quality-evidence.json"

manifest["quality_evidence"] = {
    "filename": quality.name,
    "sha256": sha256(quality),
    "size_bytes": quality.stat().st_size
}

(release / "manifest.json").write_text(
    json.dumps(manifest, indent=2) + "\n"
)
PY

echo "PHASE 4D: Validate complete release"

python3 ci/deploy/lib/validate-artifact.py \
    "$RELEASE_DIR" \
    "$PREFIX" \
    --require-fullstack

echo "PHASE 5: Publish immutable artifacts"

for name in \
    app.jar \
    app.jar.sha256 \
    frontend.tar.gz \
    frontend.tar.gz.sha256 \
    sbom-backend.json \
    sbom-frontend.json \
    provenance.json \
    quality-evidence.json
do
    aws s3api put-object \
        --region "$AWS_REGION" \
        --bucket "$ARTIFACT_BUCKET" \
        --key "$PREFIX/$name" \
        --body "$RELEASE_DIR/$name" \
        --if-none-match '*' \
        --server-side-encryption AES256 \
        >/dev/null

    echo "PUBLISHED: $name"
done

echo "PHASE 6: Publish release manifest"

# The manifest is published last.
# A failed publication must use a new Jenkins build number.

aws s3api put-object \
    --region "$AWS_REGION" \
    --bucket "$ARTIFACT_BUCKET" \
    --key "$PREFIX/manifest.json" \
    --body "$RELEASE_DIR/manifest.json" \
    --if-none-match '*' \
    --server-side-encryption AES256 \
    >/dev/null

printf '%s\n' "$PREFIX" > "$RELEASE_DIR/release-prefix.txt"

echo "ENVIRONMENT_NEUTRAL_RELEASE_PUBLISH_SUCCESS"

echo "Published s3://$ARTIFACT_BUCKET/$PREFIX"
