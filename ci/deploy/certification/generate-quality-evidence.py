#!/usr/bin/env python3

"""Generate build-specific Jenkins quality evidence."""

import hashlib
import json
import os
import re
import subprocess

from pathlib import Path
from datetime import datetime, timezone


BACKEND = Path(".ci-release/app.jar")
FRONTEND = Path(".ci-release/frontend.tar.gz")

OUTPUT = Path(".ci-release/quality-evidence.json")

REQUIRED_GATES = (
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
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):

    checksum = hashlib.sha256()

    with path.open("rb") as stream:

        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)

    return checksum.hexdigest()


def generate():

    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],
        text=True
    ).strip()

    require(
        bool(re.fullmatch(r"[0-9a-f]{40}", commit)),
        "Invalid Git commit"
    )

    require(
        os.environ.get("GIT_COMMIT") == commit,
        "Jenkins Git commit mismatch"
    )

    require(
        os.environ.get("SONAR_ANALYSIS_ENABLED") == "true",
        "SonarQube analysis was not enabled"
    )

    build = os.environ["BUILD_NUMBER"]

    require(
        bool(re.fullmatch(r"[1-9][0-9]*", build)),
        "Invalid Jenkins build number"
    )

    job = os.environ["JOB_NAME"]

    require(
        job == "banking-app-test-deploy",
        "Unexpected originating Jenkins job"
    )

    require(
        os.environ.get("BANKING_QUALITY_GATES_COMPLETED")
        == "true",
        "Mandatory pipeline gates not completed"
    )

    require(
        BACKEND.is_file() and not BACKEND.is_symlink(),
        "Backend artifact missing"
    )

    for artifact in (BACKEND, FRONTEND):
        require(
            artifact.is_file()
            and not artifact.is_symlink()
            and artifact.stat().st_size > 0,
            "Invalid packaged release artifact"
        )

    evidence = {
        "schema_version": 1,
        "application": "banking-app",
        "git_commit": commit,
        "build_number": int(build),
        "originating_job": job,
        "backend_sha256": digest(BACKEND),
        "frontend_sha256": digest(FRONTEND),
        "observed_utc": datetime.now(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "gates": {
            name: "PASS" for name in REQUIRED_GATES
        },
        "sca_policy": {
            "scanner_execution": "BLOCKING",
            "vulnerability_findings": "REPORT_ONLY"
        }
    }

    OUTPUT.parent.mkdir(exist_ok=True)

    with OUTPUT.open("x") as stream:
        json.dump(evidence, stream, indent=2)
        stream.write("\n")

    print("JENKINS_QUALITY_EVIDENCE_GENERATED")


if __name__ == "__main__":
    generate()
