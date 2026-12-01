#!/usr/bin/env python3

import hashlib
import importlib.util
import json
import tempfile
import unittest

from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "write-certification.py"
)

SPEC = importlib.util.spec_from_file_location(
    "writer", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class EvidenceWriterTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.authoritative = self.root / "authoritative"
        self.authoritative.mkdir(mode=0o700)

        self.output = self.root / "output"
        self.output.mkdir(mode=0o700)

        self.commit = "a" * 40

        self.prefix = (
            "jenkins-artifacts/banking-app/releases/"
            + self.commit + "/build-10"
        )

        manifest = {
            "schema_version": 4,
            "application": "banking-app",
            "commit": self.commit,
            "build_number": "10",
            "artifacts": {
                "backend": {"sha256": "b" * 64},
                "frontend": {"sha256": "c" * 64}
            }
        }

        raw = json.dumps(manifest).encode()

        (self.authoritative / "manifest.json").write_bytes(raw)

        self.identity = {
            "prefix": self.prefix,
            "git_commit": self.commit,
            "build_number": 10,
            "manifest_sha256":
                hashlib.sha256(raw).hexdigest(),
            "backend_sha256": "b" * 64,
            "frontend_sha256": "c" * 64
        }

        self.reports = {
            check_id: {
                "observed_utc": MODULE.utc(),
                "details": {"synthetic_regression": True}
            }
            for check_id in MODULE.VALIDATOR.REQUIRED_CHECKS
        }

    def write(self):

        return MODULE.write(
            self.identity,
            self.authoritative,
            self.reports,
            self.output
        )

    def test_complete_certification(self):

        result = self.write()

        self.assertEqual(
            result["mandatory_checks_passed"], 14
        )

    def test_all_evidence_files_created(self):

        result = self.write()

        directory = Path(result["evidence_directory"])

        self.assertEqual(
            len(list(directory.glob("TC*.json"))), 14
        )

    def test_missing_check_rejected(self):

        del self.reports["TC14"]

        with self.assertRaises(ValueError):
            self.write()

    def test_unexpected_check_rejected(self):

        self.reports["TC99"] = self.reports["TC01"]

        with self.assertRaises(ValueError):
            self.write()

    def test_empty_observation_rejected(self):

        self.reports["TC01"]["details"] = {}

        with self.assertRaises(ValueError):
            self.write()

    def test_manifest_tampering_rejected(self):

        (self.authoritative / "manifest.json").write_text(
            "{}"
        )

        with self.assertRaises(ValueError):
            self.write()

    def test_private_output_required(self):

        self.output.chmod(0o755)

        with self.assertRaises(ValueError):
            self.write()

    def test_unique_certification_directories(self):

        first = self.write()
        second = self.write()

        self.assertNotEqual(
            first["certification_directory"],
            second["certification_directory"]
        )

    def test_private_evidence_permissions(self):

        result = self.write()

        directory = Path(result["evidence_directory"])

        for path in directory.iterdir():

            self.assertEqual(
                path.stat().st_mode & 0o777,
                0o600
            )

    def test_completion_marker_created(self):

        result = self.write()

        directory = Path(
            result["certification_directory"]
        )

        self.assertTrue(
            (directory / "validation-result.json").is_file()
        )

    def test_invalid_timestamp_rejected(self):

        self.reports["TC01"]["observed_utc"] = "invalid"

        with self.assertRaises(ValueError):
            self.write()

    def test_invalid_artifact_identity_rejected(self):

        self.identity["backend_sha256"] = "d" * 64

        with self.assertRaises(ValueError):
            self.write()


if __name__ == "__main__":
    unittest.main(verbosity=2)
