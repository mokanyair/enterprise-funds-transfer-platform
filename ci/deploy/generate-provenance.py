#!/usr/bin/env python3

"""Generate unsigned build provenance for banking releases."""

import datetime
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / ".ci-release"


def command(*args):
    return subprocess.check_output(
        args,
        cwd=ROOT,
        text=True,
        stderr=subprocess.STDOUT,
    ).strip()


def sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            digest.update(chunk)

    return digest.hexdigest()


def required_env(name):
    value = os.environ.get(name, "").strip()

    if not value:
        raise SystemExit(f"ERROR: Missing {name}")

    return value


commit = required_env("GIT_COMMIT")
build = required_env("BUILD_NUMBER")
job = required_env("JOB_NAME")

if not re.fullmatch(r"[a-f0-9]{40}", commit):
    raise SystemExit("ERROR: Invalid commit SHA")

if not re.fullmatch(r"[0-9]+", build):
    raise SystemExit("ERROR: Invalid build number")

if command("git", "rev-parse", "HEAD") != commit:
    raise SystemExit("ERROR: Source commit mismatch")

subjects = {}

for name in (
    "app.jar",
    "frontend.tar.gz",
    "sbom-backend.json",
    "sbom-frontend.json",
):
    path = RELEASE / name

    if not path.is_file() or path.is_symlink():
        raise SystemExit(f"ERROR: Invalid artifact: {name}")

    if path.stat().st_size == 0:
        raise SystemExit(f"ERROR: Empty artifact: {name}")

    subjects[name] = {
        "sha256": sha256(path),
        "size_bytes": path.stat().st_size,
    }

provenance = {
    "schema_version": 1,
    "application": "banking-app",
    "attestation_type": "unsigned-build-metadata",
    "source": {
        "repository": (
            "https://github.com/mokanyair/"
            "enterprise-funds-transfer-platform"
        ),
        "commit": commit,
        "tree": command("git", "rev-parse", "HEAD^{tree}"),
    },
    "build": {
        "system": "Jenkins",
        "job": job,
        "number": build,
        "url": os.environ.get("BUILD_URL", ""),
        "agent": os.environ.get("NODE_NAME", ""),
    },
    "toolchain": {
        "java": command("java", "-version").splitlines()[0],
        "maven": command("mvn", "--version").splitlines()[0],
        "node": command("node", "--version"),
        "npm": command("npm", "--version"),
    },
    "generated_utc": datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat(),
    "subjects": subjects,
}

(RELEASE / "provenance.json").write_text(
    json.dumps(provenance, indent=2) + "\n"
)

print("RELEASE_PROVENANCE_GENERATION_SUCCESS")
