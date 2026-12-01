#!/usr/bin/env python3

"""Validate build-specific Jenkins quality evidence.

This verifier requires quality evidence bound to the
authoritative release manifest and both release artifacts.
"""

import hashlib
import importlib.util
import json

from pathlib import Path
from datetime import datetime, timezone


BASE = Path(__file__).resolve().parent

SPEC = importlib.util.spec_from_file_location(
    "validator",
    BASE / "validate-certification.py"
)

VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


AUTHORIZED_JOB = "banking-app-test-deploy"

REQUIRED_GATES = {
    "security_scanning",
    "environment_configuration",
    "backend_build_and_tests",
    "frontend_validation_and_build",
    "npm_security_audit",
    "sca_execution",
    "backend_sonar_quality_gate",
    "frontend_sonar_quality_gate",
    "deployment_regression",
    "certification_regression",
    "neutral_frontend_validation"
}

EXPECTED_SCA_POLICY = {
    "scanner_execution": "BLOCKING",
    "vulnerability_findings": "REPORT_ONLY"
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_keys(pairs):

    result = {}

    for key, value in pairs:

        require(
            key not in result,
            "Duplicate JSON key"
        )

        result[key] = value

    return result


def load_document(path):

    path = Path(path)

    require(
        path.is_file() and not path.is_symlink(),
        "Required quality document missing"
    )

    require(
        0 < path.stat().st_size <= 2 * 1024 * 1024,
        "Invalid quality document size"
    )

    raw = path.read_bytes()

    document = json.loads(
        raw,
        object_pairs_hook=unique_keys
    )

    require(
        isinstance(document, dict),
        "Invalid quality document structure"
    )

    return document, hashlib.sha256(raw).hexdigest()


def verify(identity, authoritative):

    authoritative = Path(authoritative)

    manifest, manifest_sha256 = load_document(
        authoritative / "manifest.json"
    )

    require(
        manifest_sha256 == identity["manifest_sha256"],
        "Authoritative manifest checksum mismatch"
    )

    require(
        manifest["commit"] == identity["git_commit"]
        and str(manifest["build_number"])
        == str(identity["build_number"]),
        "Manifest release identity mismatch"
    )

    require(
        identity["originating_job"] == AUTHORIZED_JOB
        and manifest["originating_job"] == AUTHORIZED_JOB,
        "Unauthorized originating Jenkins job"
    )

    quality_metadata = manifest.get(
        "quality_evidence"
    )

    require(
        isinstance(quality_metadata, dict),
        "Release has no bound Jenkins quality evidence"
    )

    require(
        set(quality_metadata) == {
            "filename", "sha256", "size_bytes"
        },
        "Invalid quality evidence metadata"
    )

    require(
        quality_metadata["filename"]
        == "quality-evidence.json",
        "Unexpected quality evidence filename"
    )

    quality_path = (
        authoritative / "quality-evidence.json"
    )

    quality, checksum = load_document(quality_path)

    require(
        checksum == quality_metadata["sha256"],
        "Quality evidence checksum mismatch"
    )

    require(
        type(quality_metadata["size_bytes"]) is int
        and quality_path.stat().st_size
        == quality_metadata["size_bytes"],
        "Quality evidence size mismatch"
    )

    require(
        set(quality) == {
            "schema_version",
            "application",
            "git_commit",
            "build_number",
            "originating_job",
            "backend_sha256",
            "frontend_sha256",
            "observed_utc",
            "gates",
            "sca_policy"
        },
        "Unexpected quality evidence fields"
    )

    require(
        type(quality["schema_version"]) is int
        and quality["schema_version"] == 1,
        "Unsupported quality evidence schema"
    )

    require(
        quality["application"] == "banking-app",
        "Incorrect application identity"
    )

    require(
        quality["git_commit"] == identity["git_commit"],
        "Quality evidence Git commit mismatch"
    )

    require(
        type(quality["build_number"]) is int
        and quality["build_number"]
        == identity["build_number"],
        "Quality evidence build mismatch"
    )

    require(
        quality["originating_job"] == AUTHORIZED_JOB,
        "Unauthorized quality evidence origin"
    )

    require(
        quality["backend_sha256"]
        == identity["backend_sha256"],
        "Quality evidence backend checksum mismatch"
    )

    require(
        quality["frontend_sha256"]
        == identity["frontend_sha256"],
        "Quality evidence frontend checksum mismatch"
    )

    gates = quality["gates"]

    require(
        isinstance(gates, dict)
        and set(gates) == REQUIRED_GATES,
        "Missing or unexpected mandatory quality gates"
    )

    require(
        all(status == "PASS" for status in gates.values()),
        "Mandatory Jenkins quality gate failed"
    )

    require(
        quality["sca_policy"] == EXPECTED_SCA_POLICY,
        "Unexpected software composition analysis policy"
    )

    VALIDATOR.parse_timestamp(
        quality["observed_utc"]
    )

    return {
        "observed_utc": datetime.now(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "details": {
            "git_commit": identity["git_commit"],
            "build_number": identity["build_number"],
            "originating_job": AUTHORIZED_JOB,
            "quality_evidence_sha256": checksum,
            "backend_sha256": identity["backend_sha256"],
            "frontend_sha256": identity["frontend_sha256"],
            "jenkins_observed_utc": quality["observed_utc"],
            "mandatory_gates_passed": len(REQUIRED_GATES),
            "gates": gates,
            "sca_policy": quality["sca_policy"],
            "manifest_binding_verified": True
        }
    }
