#!/usr/bin/env python3
"""Verify certification evidence files against declared SHA256 hashes.

Python 3.9 compatible.
This module performs integrity validation, not functional testing.
"""

import argparse
import hashlib
import importlib.util
import json
import re
import sys

from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent

spec = importlib.util.spec_from_file_location(
    "certification_validator",
    SCRIPT_DIR / "validate-certification.py"
)

validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)

MAX_EVIDENCE_SIZE = 20 * 1024 * 1024


def verify_evidence(evidence_path, manifest_path,
                    environment, prefix, evidence_dir):

    result = validator.validate(
        evidence_path,
        manifest_path,
        environment,
        prefix
    )

    certification, certification_sha = validator.load_json(
        evidence_path
    )

    validator.require(
        certification_sha == result["certification_sha256"],
        "Certification changed during validation"
    )

    root = Path(evidence_dir)

    validator.require(
        root.is_dir() and not root.is_symlink(),
        "Invalid evidence directory"
    )

    root = root.resolve()
    verified = {}

    for check_id in validator.REQUIRED_CHECKS:

        check = certification["checks"][check_id]
        reference = check["evidence_reference"]

        # Enforce one predictable filename per mandatory check.

        expected_name = f"{check_id}.json"

        validator.require(
            reference == expected_name,
            f"{check_id}: Unexpected evidence reference"
        )

        path = root / reference

        validator.require(
            path.is_file() and not path.is_symlink(),
            f"{check_id}: Missing or unsafe evidence file"
        )

        validator.require(
            path.resolve().parent == root,
            f"{check_id}: Evidence path escapes directory"
        )

        validator.require(
            0 < path.stat().st_size <= MAX_EVIDENCE_SIZE,
            f"{check_id}: Invalid evidence size"
        )

        raw = path.read_bytes()

        actual_sha = hashlib.sha256(raw).hexdigest()

        validator.require(
            actual_sha == check["evidence_sha256"],
            f"{check_id}: Evidence checksum mismatch"
        )

        report = json.loads(
            raw,
            object_pairs_hook=validator.unique_keys
        )

        validator.require(
            isinstance(report, dict),
            f"{check_id}: Invalid evidence report"
        )

        expected_fields = {
            "schema_version",
            "check_id",
            "check_name",
            "status",
            "environment",
            "git_commit",
            "build_number",
            "manifest_sha256",
            "observed_utc",
            "details"
        }

        validator.require(
            set(report) == expected_fields,
            f"{check_id}: Invalid evidence report fields"
        )

        validator.require(
            type(report["schema_version"]) is int
            and report["schema_version"] == 1,
            f"{check_id}: Unsupported report schema"
        )

        expected = {
            "check_id": check_id,
            "check_name": check["name"],
            "status": "PASS",
            "environment": environment,
            "git_commit": result["git_commit"],
            "build_number": result["build_number"],
            "manifest_sha256": result["manifest_sha256"],
            "observed_utc": check["observed_utc"]
        }

        for field, value in expected.items():

            validator.require(
                report[field] == value,
                f"{check_id}: {field} mismatch"
            )

        validator.require(
            type(report["build_number"]) is int,
            f"{check_id}: Invalid build number type"
        )

        validator.require(
            isinstance(report["details"], dict)
            and bool(report["details"]),
            f"{check_id}: Missing evidence details"
        )

        verified[check_id] = {
            "filename": reference,
            "sha256": actual_sha,
            "size_bytes": len(raw)
        }

    result["verified_evidence"] = verified
    result["verified_evidence_count"] = len(verified)

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--evidence", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--environment",
                        choices=["test", "uat"], required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--evidence-dir", required=True)

    args = parser.parse_args()

    try:

        result = verify_evidence(
            args.evidence,
            args.manifest,
            args.environment,
            args.prefix,
            args.evidence_dir
        )

    except (ValueError, TypeError, KeyError, OSError) as exc:

        print(
            f"EVIDENCE_VERIFICATION_REJECTED: {exc}",
            file=sys.stderr
        )

        return 1

    print(json.dumps(result, indent=2, sort_keys=True))
    print("CERTIFICATION_EVIDENCE_INTEGRITY_SUCCESS")

    return 0


if __name__ == "__main__":
    sys.exit(main())
