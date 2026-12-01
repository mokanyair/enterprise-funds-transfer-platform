#!/usr/bin/env python3
"""Validate structured banking release certification evidence.

Compatible with Python 3.9+.
No external Python dependencies.

This validator checks evidence structure and release identity.
It does not execute functional tests or authenticate approvers.
"""

import argparse
import hashlib
import json
import re
import sys
import uuid

from datetime import datetime, timezone
from pathlib import Path


REQUIRED_CHECKS = {
    "TC01": "manifest_integrity",
    "TC02": "backend_integrity",
    "TC03": "frontend_integrity",
    "TC04": "application_readiness",
    "TC05": "oracle_connectivity",
    "TC06": "keycloak_authentication",
    "TC07": "kafka_connectivity",
    "TC08": "account_retrieval",
    "TC09": "funds_transfer",
    "TC10": "balance_reconciliation",
    "TC11": "ledger_validation",
    "TC12": "outbox_publication",
    "TC13": "frontend_runtime_configuration",
    "TC14": "jenkins_quality_security_gates",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_keys(pairs):
    result = {}

    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value

    return result


def load_json(path):
    path = Path(path)

    require(
        path.is_file() and not path.is_symlink(),
        f"Invalid file: {path}"
    )

    require(
        0 < path.stat().st_size <= 2 * 1024 * 1024,
        f"Invalid file size: {path}"
    )

    raw = path.read_bytes()
    document = json.loads(raw, object_pairs_hook=unique_keys)

    require(isinstance(document, dict), "Expected JSON object")

    return document, hashlib.sha256(raw).hexdigest()


def valid_sha256(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[a-f0-9]{64}", value) is not None
    )


def valid_commit(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[a-f0-9]{40}", value) is not None
    )


def parse_timestamp(value):
    require(
        isinstance(value, str) and value.endswith("Z"),
        "Timestamp must use UTC format ending in Z"
    )

    parsed = datetime.fromisoformat(value[:-1] + "+00:00")

    require(
        parsed <= datetime.now(timezone.utc),
        "Certification timestamp is in the future"
    )

    return parsed


def validate(evidence_path, manifest_path, environment, prefix):

    evidence, evidence_sha = load_json(evidence_path)
    manifest, manifest_sha = load_json(manifest_path)

    # Phase 1: Validate certification structure.

    require(
        set(evidence) == {
            "schema_version",
            "certification_id",
            "application",
            "environment",
            "certified_utc",
            "release",
            "checks"
        },
        "Unexpected or missing certification fields"
    )

    require(
        type(evidence["schema_version"]) is int
        and evidence["schema_version"] == 1,
        "Unsupported certification schema"
    )

    certification_id = evidence["certification_id"]

    require(
        isinstance(certification_id, str),
        "Invalid certification ID"
    )

    parsed_id = uuid.UUID(certification_id)

    require(
        parsed_id.version == 4
        and str(parsed_id) == certification_id,
        "Certification ID must be a canonical UUIDv4"
    )

    require(
        evidence["application"] == "banking-app",
        "Incorrect application"
    )

    require(
        evidence["environment"] == environment,
        "Certification environment mismatch"
    )

    certified_at = parse_timestamp(evidence["certified_utc"])

    # Phase 2: Bind certification to immutable release.

    match = re.fullmatch(
        r"jenkins-artifacts/banking-app/releases/"
        r"([a-f0-9]{40})/build-([1-9][0-9]*)",
        prefix
    )

    require(match is not None, "Invalid neutral release prefix")

    commit, build = match.groups()

    require(
        type(manifest.get("schema_version")) is int
        and manifest["schema_version"] == 4,
        "Only schema 4 releases qualify"
    )

    require(
        manifest.get("application") == "banking-app",
        "Incorrect manifest application"
    )

    require(
        manifest.get("commit") == commit,
        "Manifest commit mismatch"
    )

    require(
        str(manifest.get("build_number")) == build,
        "Manifest build mismatch"
    )

    release = evidence["release"]

    require(isinstance(release, dict), "Invalid release identity")

    require(
        set(release) == {
            "prefix",
            "git_commit",
            "build_number",
            "manifest_sha256",
            "backend_sha256",
            "frontend_sha256"
        },
        "Unexpected or missing release identity fields"
    )

    require(release["prefix"] == prefix, "Release prefix mismatch")

    require(
        valid_commit(release["git_commit"])
        and release["git_commit"] == commit,
        "Certification commit mismatch"
    )

    require(
        type(release["build_number"]) is int
        and release["build_number"] == int(build),
        "Certification build mismatch"
    )

    require(
        release["manifest_sha256"] == manifest_sha,
        "Manifest checksum mismatch"
    )

    artifacts = manifest["artifacts"]

    for component in ("backend", "frontend"):

        expected = artifacts[component]["sha256"]
        actual = release[f"{component}_sha256"]

        require(
            valid_sha256(expected) and actual == expected,
            f"{component} checksum mismatch"
        )

    # Phase 3: Validate mandatory functional evidence.

    checks = evidence["checks"]

    require(isinstance(checks, dict), "Invalid checks object")

    require(
        set(checks) == set(REQUIRED_CHECKS),
        "Mandatory certification checks missing or unexpected"
    )

    for check_id, expected_name in REQUIRED_CHECKS.items():

        check = checks[check_id]

        require(
            isinstance(check, dict),
            f"{check_id}: Invalid check"
        )

        require(
            set(check) == {
                "name",
                "status",
                "observed_utc",
                "evidence_reference",
                "evidence_sha256"
            },
            f"{check_id}: Invalid evidence fields"
        )

        require(
            check["name"] == expected_name,
            f"{check_id}: Incorrect check name"
        )

        require(
            check["status"] == "PASS",
            f"{check_id}: Mandatory check did not pass"
        )

        observed = parse_timestamp(check["observed_utc"])

        require(
            observed <= certified_at,
            f"{check_id}: Evidence postdates certification"
        )

        reference = check["evidence_reference"]

        require(
            isinstance(reference, str)
            and 1 <= len(reference.strip()) <= 1024
            and not any(ord(c) < 32 for c in reference),
            f"{check_id}: Invalid evidence reference"
        )

        require(
            valid_sha256(check["evidence_sha256"]),
            f"{check_id}: Invalid evidence checksum"
        )

    return {
        "certification_id": certification_id,
        "environment": environment,
        "git_commit": commit,
        "build_number": int(build),
        "manifest_sha256": manifest_sha,
        "certification_sha256": evidence_sha,
        "mandatory_checks_passed": len(REQUIRED_CHECKS)
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--evidence", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--environment", choices=["test", "uat"],
                        required=True)
    parser.add_argument("--prefix", required=True)

    args = parser.parse_args()

    try:
        result = validate(
            args.evidence,
            args.manifest,
            args.environment,
            args.prefix
        )

    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"CERTIFICATION_REJECTED: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2, sort_keys=True))
    print("CERTIFICATION_EVIDENCE_VALIDATED")

    return 0


if __name__ == "__main__":
    sys.exit(main())
