#!/usr/bin/env python3

import hashlib
import importlib.util
import json
import tempfile
import unittest

from pathlib import Path
from datetime import datetime, timezone


SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "verify-quality-evidence.py"
)

SPEC = importlib.util.spec_from_file_location(
    "quality", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class QualityEvidenceTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.identity = {
            "git_commit": "a" * 40,
            "build_number": 10,
            "originating_job": MODULE.AUTHORIZED_JOB,
            "backend_sha256": "b" * 64,
            "frontend_sha256": "c" * 64
        }

        self.quality = {
            "schema_version": 1,
            "application": "banking-app",
            "git_commit": "a" * 40,
            "build_number": 10,
            "originating_job": MODULE.AUTHORIZED_JOB,
            "backend_sha256": "b" * 64,
            "frontend_sha256": "c" * 64,
            "observed_utc": datetime.now(timezone.utc)
                .isoformat().replace("+00:00", "Z"),
            "gates": {
                gate: "PASS"
                for gate in MODULE.REQUIRED_GATES
            },
            "sca_policy": dict(
                MODULE.EXPECTED_SCA_POLICY
            )
        }

        self.manifest = {
            "schema_version": 4,
            "application": "banking-app",
            "commit": "a" * 40,
            "build_number": "10",
            "originating_job": MODULE.AUTHORIZED_JOB
        }

    def prepare(self):

        raw = json.dumps(self.quality).encode()

        (self.root / "quality-evidence.json").write_bytes(raw)

        self.manifest["quality_evidence"] = {
            "filename": "quality-evidence.json",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw)
        }

        self.write_manifest()

    def write_manifest(self):

        raw = json.dumps(self.manifest).encode()

        (self.root / "manifest.json").write_bytes(raw)

        self.identity["manifest_sha256"] = (
            hashlib.sha256(raw).hexdigest()
        )

    def verify(self):

        return MODULE.verify(
            self.identity, self.root
        )

    def reject(self):

        self.prepare()

        with self.assertRaises(ValueError):
            self.verify()

    def test_valid_quality_evidence(self):

        self.prepare()

        result = self.verify()

        self.assertEqual(
            result["details"]["mandatory_gates_passed"],
            11
        )

    def test_wrong_commit(self):

        self.quality["git_commit"] = "d" * 40
        self.reject()

    def test_wrong_build(self):

        self.quality["build_number"] = 11
        self.reject()

    def test_wrong_job(self):

        self.quality["originating_job"] = "untrusted-job"
        self.reject()

    def test_wrong_backend(self):

        self.quality["backend_sha256"] = "d" * 64
        self.reject()

    def test_wrong_frontend(self):

        self.quality["frontend_sha256"] = "d" * 64
        self.reject()

    def test_failed_quality_gate(self):

        self.quality["gates"][
            "backend_sonar_quality_gate"
        ] = "FAIL"

        self.reject()

    def test_skipped_quality_gate(self):

        self.quality["gates"][
            "frontend_sonar_quality_gate"
        ] = "SKIPPED"

        self.reject()

    def test_missing_gate(self):

        del self.quality["gates"]["security_scanning"]
        self.reject()

    def test_unexpected_gate(self):

        self.quality["gates"]["unknown_gate"] = "PASS"
        self.reject()

    def test_incorrect_sca_policy(self):

        self.quality["sca_policy"][
            "scanner_execution"
        ] = "REPORT_ONLY"

        self.reject()

    def test_future_timestamp(self):

        self.quality["observed_utc"] = (
            "2099-01-01T00:00:00Z"
        )

        self.reject()

    def test_missing_manifest_binding(self):

        self.prepare()

        del self.manifest["quality_evidence"]
        self.write_manifest()

        with self.assertRaises(ValueError):
            self.verify()

    def test_tampered_quality_evidence(self):

        self.prepare()

        (self.root / "quality-evidence.json").write_text(
            "{}"
        )

        with self.assertRaises(ValueError):
            self.verify()

    def test_tampered_manifest(self):

        self.prepare()

        (self.root / "manifest.json").write_text("{}")

        with self.assertRaises(ValueError):
            self.verify()

    def test_missing_quality_file(self):

        self.prepare()

        (self.root / "quality-evidence.json").unlink()

        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_manifest_origin(self):

        self.manifest["originating_job"] = "other-job"
        self.reject()

    def test_boolean_schema_rejected(self):

        self.quality["schema_version"] = True
        self.reject()


if __name__ == "__main__":
    unittest.main(verbosity=2)
