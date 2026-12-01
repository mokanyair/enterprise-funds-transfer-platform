#!/usr/bin/env python3

"""
Retrieve and validate an authoritative Banking APP release.

- Accepts only environment-neutral release prefixes.
- Retrieves the original artifacts directly from S3.
- Reuses the existing schema 3 artifact validator.
- Produces release identity and integrity metadata.
- Does not publish certification or modify deployments.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

from pathlib import Path


BUCKET = "eftabankingnvddatavdc"
REGION = "us-east-1"

ARTIFACTS = (
    "manifest.json",
    "app.jar",
    "app.jar.sha256",
    "frontend.tar.gz",
    "frontend.tar.gz.sha256",
    "sbom-backend.json",
    "sbom-frontend.json",
    "provenance.json",
    "quality-evidence.json",
)

VALIDATOR = (
    Path(__file__).resolve().parent.parent
    / "lib"
    / "validate-artifact.py"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):

    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            digest.update(chunk)

    return digest.hexdigest()


def validate_prefix(prefix):

    match = re.fullmatch(
        r"jenkins-artifacts/banking-app/releases/"
        r"([a-f0-9]{40})/build-([1-9][0-9]*)",
        prefix
    )

    require(
        match is not None,
        "Invalid environment-neutral release prefix"
    )

    return match.group(1), int(match.group(2))


def download(prefix, directory):

    validate_prefix(prefix)

    for filename in ARTIFACTS:

        destination = directory / filename

        subprocess.run(
            [
                "aws", "s3", "cp",
                f"s3://{BUCKET}/{prefix}/{filename}",
                str(destination),
                "--region", REGION,
                "--only-show-errors",
                "--no-cli-pager"
            ],
            check=True,
            timeout=120
        )

        require(
            destination.is_file()
            and not destination.is_symlink()
            and destination.stat().st_size > 0,
            f"Invalid downloaded artifact: {filename}"
        )

        print(
            f"RETRIEVED: {filename}",
            file=sys.stderr
        )


def validate_release(prefix, directory):

    commit, build = validate_prefix(prefix)

    require(
        VALIDATOR.is_file(),
        "Existing artifact validator not found"
    )

    result = subprocess.run(
        [
            sys.executable,
            str(VALIDATOR),
            str(directory),
            prefix,
            "--require-fullstack"
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120
    )

    manifest_path = directory / "manifest.json"

    manifest = json.loads(
        manifest_path.read_text()
    )

    require(
        manifest.get("schema_version") == 4,
        "Schema 4 release required"
    )

    require(
        manifest.get("commit") == commit,
        "Commit mismatch"
    )

    require(
        str(manifest.get("build_number")) == str(build),
        "Build number mismatch"
    )

    backend_sha = sha256(directory / "app.jar")
    frontend_sha = sha256(directory / "frontend.tar.gz")

    require(
        result.stdout.strip() == backend_sha,
        "Backend validator checksum mismatch"
    )

    return {
        "application": "banking-app",
        "prefix": prefix,
        "git_commit": commit,
        "build_number": build,
        "manifest_sha256": sha256(manifest_path),
        "backend_sha256": backend_sha,
        "frontend_sha256": frontend_sha,
        "originating_job": manifest["originating_job"],
        "artifacts_verified": len(ARTIFACTS)
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--prefix", required=True)

    parser.add_argument(
        "--validate-prefix-only",
        action="store_true"
    )

    args = parser.parse_args()

    validate_prefix(args.prefix)

    if args.validate_prefix_only:

        print("RELEASE_PREFIX_VALIDATED")
        return 0

    os.umask(0o077)

    with tempfile.TemporaryDirectory(
        prefix="banking-certification-"
    ) as temporary:

        directory = Path(temporary)

        download(args.prefix, directory)

        result = validate_release(
            args.prefix,
            directory
        )

        print(json.dumps(result, indent=4))

        print(
            "AUTHORITATIVE_RELEASE_VALIDATED",
            file=sys.stderr
        )

    return 0


if __name__ == "__main__":

    try:
        sys.exit(main())

    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        subprocess.SubprocessError
    ) as error:

        print(
            f"RELEASE_RETRIEVAL_FAILED: {error}",
            file=sys.stderr
        )

        sys.exit(1)
