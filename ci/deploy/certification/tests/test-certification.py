#!/usr/bin/env python3

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
import uuid

from datetime import datetime, timezone
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "validate-certification.py"
)

spec = importlib.util.spec_from_file_location("validator", SCRIPT)
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class CertificationTests(unittest.TestCase):

    def setUp(self):

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.directory = Path(self.tmp.name)
        self.manifest_path = self.directory / "manifest.json"
        self.evidence_path = self.directory / "certification.json"

        self.commit = "a" * 40
        self.build = 10

        self.prefix = (
            "jenkins-artifacts/banking-app/releases/"
            f"{self.commit}/build-{self.build}"
        )

        self.now = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        self.manifest = {
            "schema_version": 4,
            "application": "banking-app",
            "commit": self.commit,
            "build_number": str(self.build),
            "artifacts": {
                "backend": {"sha256": "b" * 64},
                "frontend": {"sha256": "c" * 64}
            }
        }

        self.manifest_path.write_text(json.dumps(self.manifest))

        self.evidence = {
            "schema_version": 1,
            "certification_id": str(uuid.uuid4()),
            "application": "banking-app",
            "environment": "test",
            "certified_utc": self.now,
            "release": {
                "prefix": self.prefix,
                "git_commit": self.commit,
                "build_number": self.build,
                "manifest_sha256": hashlib.sha256(
                    self.manifest_path.read_bytes()
                ).hexdigest(),
                "backend_sha256": "b" * 64,
                "frontend_sha256": "c" * 64
            },
            "checks": {
                key: {
                    "name": name,
                    "status": "PASS",
                    "observed_utc": self.now,
                    "evidence_reference": f"synthetic/{key}.json",
                    "evidence_sha256": "d" * 64
                }
                for key, name in validator.REQUIRED_CHECKS.items()
            }
        }

    def run_validation(self, evidence=None, environment="test",
                       prefix=None):

        if evidence is None:
            evidence = self.evidence

        self.evidence_path.write_text(json.dumps(evidence))

        return validator.validate(
            self.evidence_path,
            self.manifest_path,
            environment,
            prefix or self.prefix
        )

    def reject(self, evidence):

        with self.assertRaises(ValueError):
            self.run_validation(evidence)

    def test_01_valid_certification(self):

        result = self.run_validation()
        self.assertEqual(result["mandatory_checks_passed"], 14)

    def test_02_missing_check(self):

        del self.evidence["checks"]["TC09"]
        self.reject(self.evidence)

    def test_03_failed_check(self):

        self.evidence["checks"]["TC09"]["status"] = "FAIL"
        self.reject(self.evidence)

    def test_04_wrong_environment(self):

        self.evidence["environment"] = "uat"
        self.reject(self.evidence)

    def test_05_wrong_commit(self):

        self.evidence["release"]["git_commit"] = "f" * 40
        self.reject(self.evidence)

    def test_06_wrong_build(self):

        self.evidence["release"]["build_number"] = 11
        self.reject(self.evidence)

    def test_07_manifest_checksum_mismatch(self):

        self.evidence["release"]["manifest_sha256"] = "f" * 64
        self.reject(self.evidence)

    def test_08_backend_checksum_mismatch(self):

        self.evidence["release"]["backend_sha256"] = "f" * 64
        self.reject(self.evidence)

    def test_09_frontend_checksum_mismatch(self):

        self.evidence["release"]["frontend_sha256"] = "f" * 64
        self.reject(self.evidence)

    def test_10_empty_evidence_reference(self):

        self.evidence["checks"]["TC09"]["evidence_reference"] = ""
        self.reject(self.evidence)

    def test_11_invalid_evidence_checksum(self):

        self.evidence["checks"]["TC09"]["evidence_sha256"] = "invalid"
        self.reject(self.evidence)

    def test_12_future_certification(self):

        self.evidence["certified_utc"] = "2099-01-01T00:00:00Z"
        self.reject(self.evidence)

    def test_13_duplicate_json_key(self):

        self.evidence_path.write_text(
            '{"schema_version":1,"schema_version":2}'
        )

        with self.assertRaises(ValueError):
            validator.load_json(self.evidence_path)

    def test_14_legacy_release_rejected(self):

        legacy = self.prefix.replace(
            "/banking-app/releases/",
            "/banking-app/test/releases/"
        )

        with self.assertRaises(ValueError):
            self.run_validation(prefix=legacy)

    def test_15_invalid_certification_id(self):

        self.evidence["certification_id"] = "manual-approval"
        self.reject(self.evidence)

    def test_16_unexpected_check(self):

        self.evidence["checks"]["TC99"] = copy.deepcopy(
            self.evidence["checks"]["TC01"]
        )

        self.reject(self.evidence)

    def test_17_incorrect_check_name(self):

        self.evidence["checks"]["TC09"]["name"] = "unrelated_test"
        self.reject(self.evidence)

    def test_18_tampered_manifest(self):

        self.manifest["artifacts"]["backend"]["sha256"] = "f" * 64

        self.manifest_path.write_text(json.dumps(self.manifest))

        self.reject(self.evidence)

    def test_19_boolean_schema_rejected(self):

        self.evidence["schema_version"] = True
        self.reject(self.evidence)

    def test_20_unexpected_release_field(self):

        self.evidence["release"]["approved"] = True
        self.reject(self.evidence)


if __name__ == "__main__":
    unittest.main(verbosity=2)
