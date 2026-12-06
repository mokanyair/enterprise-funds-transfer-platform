#!/usr/bin/env python3
"""Generate a UAT promotion contract from verified TEST evidence.

Compatible with Python 3.9.
Does not deploy, approve or rebuild a release.
"""

import argparse
import hashlib
import importlib.util
import json
import re
from pathlib import Path


HERE = Path(__file__).resolve().parent

ENGINE_PATH = (
    HERE.parent / "certification" / "verify-evidence.py"
)

spec = importlib.util.spec_from_file_location(
    "evidence_engine", ENGINE_PATH
)

engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def sha256(path):
    """Calculate SHA256 without loading entire files into memory."""
    digest = hashlib.sha256()

    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)

    return digest.hexdigest()


def generate(manifest, certification, evidence_dir, target):

    manifest = Path(manifest)
    certification = Path(certification)
    target = json.loads(Path(target).read_text())

    if target["environment"] != "uat":
        raise ValueError("Invalid promotion target")

    if target["allow_legacy_releases"]:
        raise ValueError("Legacy releases are not permitted")

    if not re.fullmatch(
        r"i-[0-9a-f]{17}", target["instance_id"]
    ):
        raise ValueError("Invalid UAT instance")

    record = json.loads(certification.read_text())
    release = record["release"]

    commit = release["git_commit"]
    build = release["build_number"]

    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid release commit")

    if type(build) is not int or build < 1:
        raise ValueError("Invalid build number")

    prefix = (
        "jenkins-artifacts/banking-app/releases/"
        f"{commit}/build-{build}"
    )

    # Reuse the authoritative certification validator.
    result = engine.verify_evidence(
        certification,
        manifest,
        "test",
        prefix,
        Path(evidence_dir)
    )

    if len(engine.validator.REQUIRED_CHECKS) != 14:
        raise ValueError("Unexpected certification policy")

    manifest_hash = sha256(manifest)

    if manifest_hash != release["manifest_sha256"]:
        raise ValueError("Manifest checksum mismatch")

    return {
        "schema_version": 1,
        "application": "banking-app",
        "source_environment": "test",
        "target_environment": "uat",
        "release_commit": result["git_commit"],
        "release_build_number": result["build_number"],
        "artifact_bucket": target["artifact_bucket"],
        "manifest_sha256": manifest_hash,
        "test_certification_id": result["certification_id"],
        "test_certification_sha256": sha256(certification),
        "mandatory_test_checks": 14,
        "uat_instance_id": target["instance_id"],
        "integrity_model": "sha256-iam-s3"
    }


def main():

    parser = argparse.ArgumentParser(
        description="Generate verified UAT release contract"
    )

    parser.add_argument("--manifest", required=True)
    parser.add_argument("--certification", required=True)
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    contract = generate(
        args.manifest,
        args.certification,
        args.evidence_dir,
        args.target
    )

    # Exclusive creation prevents accidental overwrites.
    with Path(args.output).open("x") as stream:
        json.dump(contract, stream, indent=2)
        stream.write("\n")

    print("RELEASE_CONTRACT_GENERATION_SUCCESS")


if __name__ == "__main__":
    main()
