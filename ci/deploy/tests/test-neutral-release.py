#!/usr/bin/env python3

"""Regression tests for release manifest schemas 1, 2 and 3."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path


VALIDATOR = (
    Path(__file__).resolve().parents[1]
    / "lib/validate-artifact.py"
)

COMMIT = "a" * 40
BUILD = "10"

NEUTRAL = (
    f"jenkins-artifacts/banking-app/releases/"
    f"{COMMIT}/build-{BUILD}"
)

LEGACY = (
    f"jenkins-artifacts/banking-app/test/releases/"
    f"{COMMIT}/build-{BUILD}"
)


class ReleaseValidationTest(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.write("app.jar", b"synthetic backend")
        self.write("frontend.tar.gz", b"synthetic frontend")

        for filename in ("app.jar", "frontend.tar.gz"):

            checksum = self.metadata(filename)["sha256"]

            self.write(
                filename + ".sha256",
                f"{checksum}  {filename}\n".encode()
            )

        for filename in (
            "sbom-backend.json",
            "sbom-frontend.json"
        ):

            self.write_json(filename, {
                "bomFormat": "CycloneDX",
                "components": [
                    {"name": "test-dependency"}
                ]
            })

        subjects = {}

        for filename in (
            "app.jar",
            "frontend.tar.gz",
            "sbom-backend.json",
            "sbom-frontend.json"
        ):

            metadata = self.metadata(filename)
            metadata.pop("filename")

            subjects[filename] = metadata

        self.provenance = {
            "schema_version": 1,
            "application": "banking-app",
            "attestation_type": "unsigned-build-metadata",
            "source": {
                "repository": (
                    "https://github.com/mokanyair/"
                    "enterprise-funds-transfer-platform"
                ),
                "commit": COMMIT,
                "tree": "b" * 40
            },
            "build": {
                "system": "Jenkins",
                "job": "banking-app-test-deploy",
                "number": BUILD
            },
            "toolchain": {
                "java": "21",
                "maven": "3.9",
                "node": "22",
                "npm": "10"
            },
            "subjects": subjects
        }

        self.write_json(
            "provenance.json",
            self.provenance
        )

        self.manifest = {
            "schema_version": 3,
            "application": "banking-app",
            "integrity_model": "sha256-iam-s3",
            "originating_job": "banking-app-test-deploy",
            "commit": COMMIT,
            "build_number": BUILD,
            "sha256": self.metadata("app.jar")["sha256"],
            "artifacts": {
                "backend": self.metadata("app.jar"),
                "frontend": self.metadata("frontend.tar.gz")
            },
            "evidence": {
                name: self.metadata(name)
                for name in (
                    "app.jar.sha256",
                    "frontend.tar.gz.sha256",
                    "sbom-backend.json",
                    "sbom-frontend.json",
                    "provenance.json"
                )
            }
        }

    def write(self, filename, content):

        (self.root / filename).write_bytes(content)

    def write_json(self, filename, data):

        self.write(
            filename,
            json.dumps(data).encode()
        )

    def metadata(self, filename):

        data = (self.root / filename).read_bytes()

        return {
            "filename": filename,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data)
        }

    def validate(
        self,
        prefix=NEUTRAL,
        success=True,
        fullstack=True
    ):

        self.write_json(
            "manifest.json",
            self.manifest
        )

        command = [
            sys.executable,
            str(VALIDATOR),
            str(self.root),
            prefix
        ]

        if fullstack:
            command.append("--require-fullstack")

        result = subprocess.run(
            command,
            capture_output=True,
            text=True
        )

        if success:

            self.assertEqual(
                result.returncode,
                0,
                result.stderr
            )

            self.assertEqual(
                result.stdout.strip(),
                self.manifest["sha256"]
            )

        else:

            self.assertNotEqual(result.returncode, 0)

            self.assertIn(
                "ARTIFACT_VALIDATION_FAILED:",
                result.stderr
            )

    def legacy_v2(self):

        self.manifest["schema_version"] = 2
        self.manifest["environment"] = "test"

        for name in (
            "application",
            "integrity_model",
            "originating_job",
            "evidence"
        ):
            self.manifest.pop(name)

    def legacy_v1(self):

        self.manifest = {
            "commit": COMMIT,
            "build_number": BUILD,
            "sha256": self.metadata("app.jar")["sha256"]
        }

    def refresh_provenance(self):

        self.write_json(
            "provenance.json",
            self.provenance
        )

        self.manifest["evidence"]["provenance.json"] = (
            self.metadata("provenance.json")
        )

    def test_valid_schema_3(self):

        self.validate()

    def test_valid_legacy_schema_2(self):

        self.legacy_v2()
        self.validate(prefix=LEGACY)

    def test_valid_legacy_schema_1(self):

        self.legacy_v1()
        self.validate(prefix=LEGACY, fullstack=False)

    def test_schema_1_fullstack_rejected(self):

        self.legacy_v1()
        self.validate(prefix=LEGACY, success=False)

    def test_schema_3_legacy_prefix_rejected(self):

        self.validate(prefix=LEGACY, success=False)

    def test_schema_2_neutral_prefix_rejected(self):

        self.legacy_v2()
        self.validate(success=False)

    def test_schema_1_neutral_prefix_rejected(self):

        self.legacy_v1()
        self.validate(success=False, fullstack=False)

    def test_backend_tampering(self):

        self.write("app.jar", b"modified backend")
        self.validate(success=False)

    def test_frontend_tampering(self):

        self.write("frontend.tar.gz", b"modified frontend")
        self.validate(success=False)

    def test_checksum_file_tampering(self):

        self.write("app.jar.sha256", b"invalid")
        self.validate(success=False)

    def test_sbom_tampering(self):

        self.write("sbom-backend.json", b"invalid")
        self.validate(success=False)

    def test_missing_sbom(self):

        (self.root / "sbom-frontend.json").unlink()
        self.validate(success=False)

    def test_missing_evidence_metadata(self):

        self.manifest["evidence"].pop("provenance.json")
        self.validate(success=False)

    def test_unexpected_evidence_metadata(self):

        self.manifest["evidence"]["unexpected"] = {}
        self.validate(success=False)

    def test_invalid_sbom_format(self):

        self.write_json(
            "sbom-backend.json",
            {"bomFormat": "invalid"}
        )

        self.manifest["evidence"]["sbom-backend.json"] = (
            self.metadata("sbom-backend.json")
        )

        self.validate(success=False)

    def test_provenance_commit_mismatch(self):

        self.provenance["source"]["commit"] = "c" * 40
        self.refresh_provenance()
        self.validate(success=False)

    def test_provenance_job_mismatch(self):

        self.provenance["build"]["job"] = "unknown-job"
        self.refresh_provenance()
        self.validate(success=False)

    def test_provenance_build_mismatch(self):

        self.provenance["build"]["number"] = "999"
        self.refresh_provenance()
        self.validate(success=False)

    def test_provenance_subject_mismatch(self):

        self.provenance["subjects"]["app.jar"]["sha256"] = (
            "d" * 64
        )

        self.refresh_provenance()
        self.validate(success=False)

    def test_provenance_tampering(self):

        self.write("provenance.json", b"modified")
        self.validate(success=False)

    def test_environment_specific_manifest_rejected(self):

        self.manifest["environment"] = "uat"
        self.validate(success=False)

    def test_invalid_application(self):

        self.manifest["application"] = "other-app"
        self.validate(success=False)

    def test_missing_originating_job(self):

        self.manifest.pop("originating_job")
        self.validate(success=False)

    def test_invalid_integrity_model(self):

        self.manifest["integrity_model"] = "unknown"
        self.validate(success=False)

    def test_commit_mismatch(self):

        self.manifest["commit"] = "e" * 40
        self.validate(success=False)

    def test_build_number_mismatch(self):

        self.manifest["build_number"] = "99"
        self.validate(success=False)

    def test_invalid_artifact_size(self):

        self.manifest["artifacts"]["backend"]["size_bytes"] = 1
        self.validate(success=False)

    def test_evidence_symlink_rejected(self):

        path = self.root / "sbom-backend.json"
        path.unlink()

        path.symlink_to(
            self.root / "sbom-frontend.json"
        )

        self.validate(success=False)

    def test_invalid_artifact_filename(self):

        self.manifest["artifacts"]["backend"]["filename"] = (
            "../app.jar"
        )

        self.validate(success=False)

    def test_unsupported_schema(self):

        self.manifest["schema_version"] = 99
        self.validate(success=False)


if __name__ == "__main__":

    unittest.main(verbosity=2)
