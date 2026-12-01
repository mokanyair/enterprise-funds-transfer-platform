#!/usr/bin/env python3

"""
Validate immutable Banking APP release artifacts.

Phase 1: Validate release identity.
Phase 2: Validate manifest structure and version.
Phase 3: Validate backend artifact integrity.
Phase 4: Validate frontend artifact integrity.
Phase 5: Return verified backend SHA256.

Supports legacy backend-only releases and full-stack releases.
Compatible with Python 3.9 and later.
"""

import argparse
import hashlib
import json
import re
import sys

from pathlib import Path


def fail(message):
    print(
        f"ARTIFACT_VALIDATION_FAILED: {message}",
        file=sys.stderr
    )
    sys.exit(1)


def sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            digest.update(chunk)

    return digest.hexdigest()


def validate_checksum(value):

    if not isinstance(value, str):
        fail("Missing SHA-256 checksum")

    if not re.fullmatch(r"[a-f0-9]{64}", value):
        fail("Invalid SHA-256 checksum")

    return value


def validate_file(
    release_dir,
    filename,
    expected,
    expected_size=None
):

    expected = validate_checksum(expected)

    artifact = release_dir / filename
    checksum = release_dir / f"{filename}.sha256"

    if artifact.is_symlink() or checksum.is_symlink():
        fail(f"Symbolic links prohibited: {filename}")

    if not artifact.is_file():
        fail(f"Missing artifact: {filename}")

    if artifact.stat().st_size == 0:
        fail(f"Empty artifact: {filename}")

    if not checksum.is_file():
        fail(f"Missing checksum file: {filename}")

    if checksum.read_text().split() != [
        expected, filename
    ]:
        fail(f"Checksum file mismatch: {filename}")

    if expected_size is not None:

        if type(expected_size) is not int:
            fail(f"Invalid artifact size: {filename}")

        if expected_size <= 0:
            fail(f"Invalid artifact size: {filename}")

        if artifact.stat().st_size != expected_size:
            fail(f"Artifact size mismatch: {filename}")

    if sha256(artifact) != expected:
        fail(f"Artifact checksum mismatch: {filename}")

    return expected


def validate_metadata(metadata, filename):

    if not isinstance(metadata, dict):
        fail(f"Invalid metadata: {filename}")

    if metadata.get("filename") != filename:
        fail(f"Artifact filename mismatch: {filename}")

    if "size_bytes" not in metadata:
        fail(f"Missing artifact size: {filename}")

    if type(metadata["size_bytes"]) is not int:
        fail(f"Invalid artifact size: {filename}")

    if metadata["size_bytes"] <= 0:
        fail(f"Invalid artifact size: {filename}")

    return metadata



def reject_duplicate_keys(pairs):

    result = {}

    for key, value in pairs:
        if key in result:
            fail(f"Duplicate JSON key: {key}")

        result[key] = value

    return result


def read_json_file(path):

    if path.is_symlink() or not path.is_file():
        fail(f"Invalid JSON file: {path.name}")

    if path.stat().st_size == 0:
        fail(f"Empty JSON file: {path.name}")

    return json.loads(
        path.read_text(),
        object_pairs_hook=reject_duplicate_keys
    )


def validate_release_evidence(release_dir, manifest):

    required = {
        "app.jar.sha256",
        "frontend.tar.gz.sha256",
        "sbom-backend.json",
        "sbom-frontend.json",
        "provenance.json"
    }

    evidence = manifest.get("evidence")

    if not isinstance(evidence, dict):
        fail("Missing release evidence")

    if set(evidence) != required:
        fail("Unexpected release evidence structure")

    for filename in sorted(required):

        metadata = validate_metadata(
            evidence[filename],
            filename
        )

        expected = validate_checksum(
            metadata.get("sha256")
        )

        artifact = release_dir / filename

        if artifact.is_symlink() or not artifact.is_file():
            fail(f"Invalid evidence file: {filename}")

        if artifact.stat().st_size != metadata["size_bytes"]:
            fail(f"Evidence size mismatch: {filename}")

        if sha256(artifact) != expected:
            fail(f"Evidence checksum mismatch: {filename}")

    for filename in (
        "sbom-backend.json",
        "sbom-frontend.json"
    ):

        sbom = read_json_file(release_dir / filename)

        if not isinstance(sbom, dict):
            fail(f"Invalid SBOM structure: {filename}")

        if sbom.get("bomFormat") != "CycloneDX":
            fail(f"Invalid SBOM format: {filename}")

        components = sbom.get("components")

        if not isinstance(components, list) or not components:
            fail(f"Empty SBOM inventory: {filename}")

        if any(
            not isinstance(component, dict)
            for component in components
        ):
            fail(f"Invalid SBOM component: {filename}")

    provenance = read_json_file(
        release_dir / "provenance.json"
    )

    if not isinstance(provenance, dict):
        fail("Invalid provenance structure")

    if (
        type(provenance.get("schema_version")) is not int
        or provenance["schema_version"] != 1
    ):
        fail("Unsupported provenance schema")

    if provenance.get("application") != "banking-app":
        fail("Provenance application mismatch")

    if provenance.get("attestation_type") != (
        "unsigned-build-metadata"
    ):
        fail("Invalid provenance attestation type")

    source = provenance.get("source")
    build = provenance.get("build")
    subjects = provenance.get("subjects")
    toolchain = provenance.get("toolchain")

    if not all(
        isinstance(value, dict)
        for value in (source, build, subjects, toolchain)
    ):
        fail("Invalid provenance metadata")

    if source.get("repository") != (
        "https://github.com/mokanyair/"
        "enterprise-funds-transfer-platform"
    ):
        fail("Provenance repository mismatch")

    if source.get("commit") != manifest["commit"]:
        fail("Provenance commit mismatch")

    if not re.fullmatch(
        r"[a-f0-9]{40}",
        str(source.get("tree", ""))
    ):
        fail("Invalid provenance Git tree")

    if build.get("system") != "Jenkins":
        fail("Invalid provenance build system")

    if build.get("job") != manifest["originating_job"]:
        fail("Provenance job mismatch")

    if str(build.get("number")) != str(
        manifest["build_number"]
    ):
        fail("Provenance build number mismatch")

    for name in ("java", "maven", "node", "npm"):

        value = toolchain.get(name)

        if not isinstance(value, str) or not value.strip():
            fail(f"Missing provenance toolchain: {name}")

    expected_subjects = {
        "app.jar": manifest["artifacts"]["backend"],
        "frontend.tar.gz": manifest["artifacts"]["frontend"],
        "sbom-backend.json": evidence["sbom-backend.json"],
        "sbom-frontend.json": evidence["sbom-frontend.json"]
    }

    if set(subjects) != set(expected_subjects):
        fail("Unexpected provenance subjects")

    for filename, metadata in expected_subjects.items():

        subject = subjects[filename]

        if not isinstance(subject, dict):
            fail(f"Invalid provenance subject: {filename}")

        if subject.get("sha256") != metadata["sha256"]:
            fail(f"Provenance checksum mismatch: {filename}")

        if (
            type(subject.get("size_bytes")) is not int
            or subject["size_bytes"] != metadata["size_bytes"]
        ):
            fail(f"Provenance size mismatch: {filename}")


def validate_quality_evidence(release_dir, manifest):

    filename = "quality-evidence.json"

    metadata = validate_metadata(
        manifest.get("quality_evidence"), filename
    )

    path = release_dir / filename

    if path.is_symlink() or not path.is_file():
        fail("Missing quality evidence")

    if not 0 < path.stat().st_size <= 2 * 1024 * 1024:
        fail("Invalid quality evidence size")

    if path.stat().st_size != metadata["size_bytes"]:
        fail("Quality evidence size mismatch")

    if sha256(path) != validate_checksum(metadata.get("sha256")):
        fail("Quality evidence checksum mismatch")

    quality = read_json_file(path)

    required_gates = {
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

    if not isinstance(quality, dict):
        fail("Invalid quality evidence")

    if type(quality.get("schema_version")) is not int:
        fail("Invalid quality evidence schema")

    if quality["schema_version"] != 1:
        fail("Unsupported quality evidence schema")

    if quality.get("application") != "banking-app":
        fail("Quality application mismatch")

    if quality.get("git_commit") != manifest["commit"]:
        fail("Quality commit mismatch")

    if type(quality.get("build_number")) is not int:
        fail("Invalid quality build number")

    if str(quality["build_number"]) != str(manifest["build_number"]):
        fail("Quality build mismatch")

    if manifest["originating_job"] != "banking-app-test-deploy":
        fail("Unauthorized originating job")

    if quality.get("originating_job") != manifest["originating_job"]:
        fail("Quality job mismatch")

    for component in ("backend", "frontend"):
        if quality.get(component + "_sha256") != (
            manifest["artifacts"][component]["sha256"]
        ):
            fail("Quality artifact checksum mismatch")

    gates = quality.get("gates")

    if not isinstance(gates, dict) or set(gates) != required_gates:
        fail("Incomplete mandatory quality gates")

    if any(value != "PASS" for value in gates.values()):
        fail("Mandatory quality gate failed")

    if quality.get("sca_policy") != {
        "scanner_execution": "BLOCKING",
        "vulnerability_findings": "REPORT_ONLY"
    }:
        fail("Invalid SCA enforcement policy")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "release_dir",
        type=Path
    )

    parser.add_argument("prefix")

    parser.add_argument(
        "--require-fullstack",
        action="store_true"
    )

    args = parser.parse_args()

    release_dir = args.release_dir

    # Phase 1: Validate release identity.

    match = re.fullmatch(
        r"jenkins-artifacts/banking-app/(test/)?releases/"
        r"([a-f0-9]{40})/build-([0-9]+)",
        args.prefix
    )

    if not match:
        fail("Invalid release prefix")

    legacy_prefix, commit, build_number = match.groups()

    # Phase 2: Validate manifest.

    manifest_path = release_dir / "manifest.json"

    if manifest_path.is_symlink():
        fail("Manifest symbolic link prohibited")

    manifest = read_json_file(manifest_path)

    if not isinstance(manifest, dict):
        fail("Invalid manifest structure")

    if manifest.get("commit") != commit:
        fail("Git commit mismatch")

    if str(manifest.get("build_number")) != build_number:
        fail("Build number mismatch")

    version = manifest.get("schema_version", 1)

    if type(version) is not int or version not in (1, 2, 3, 4):
        fail("Unsupported manifest schema version")

    if args.require_fullstack and version not in (2, 3, 4):
        fail("Full-stack release required")

    if legacy_prefix and version in (3, 4):
        fail("Schema 3 requires neutral release prefix")

    if not legacy_prefix and version not in (3, 4):
        fail("Neutral release prefix requires schema 3")

    if version in (3, 4):

        if manifest.get("application") != "banking-app":
            fail("Invalid release application")

        if "environment" in manifest:
            fail("Environment-specific schema 3 manifest")

        if manifest.get("integrity_model") != "sha256-iam-s3":
            fail("Invalid release integrity model")

        job = manifest.get("originating_job")

        if not isinstance(job, str) or not job.strip():
            fail("Missing originating Jenkins job")

    expected = validate_checksum(manifest.get("sha256"))

    # Phase 3: Validate legacy backend-only releases.

    if version == 1:

        if "artifacts" in manifest:
            fail("Unexpected full-stack metadata in legacy manifest")

        validate_file(
            release_dir,
            "app.jar",
            expected
        )

    # Phase 4: Validate full-stack releases.

    else:

        if version == 2 and manifest.get("environment") != "test":
            fail("Invalid release environment")

        artifacts = manifest.get("artifacts")

        if not isinstance(artifacts, dict):
            fail("Missing artifact metadata")

        if set(artifacts) != {"backend", "frontend"}:
            fail("Unexpected release artifact structure")

        backend = validate_metadata(
            artifacts["backend"],
            "app.jar"
        )

        frontend = validate_metadata(
            artifacts["frontend"],
            "frontend.tar.gz"
        )

        if backend.get("sha256") != expected:
            fail("Backend manifest checksum mismatch")

        validate_file(
            release_dir,
            "app.jar",
            backend.get("sha256"),
            backend["size_bytes"]
        )

        validate_file(
            release_dir,
            "frontend.tar.gz",
            frontend.get("sha256"),
            frontend["size_bytes"]
        )

    if version in (3, 4):
        validate_release_evidence(release_dir, manifest)

    if version == 4:
        validate_quality_evidence(release_dir, manifest)

    # Phase 5: Preserve the existing stdout contract.
    # The deployment installer captures this value.

    print(expected)


if __name__ == "__main__":

    try:
        main()

    except (OSError, ValueError, TypeError) as exc:
        fail(str(exc))
