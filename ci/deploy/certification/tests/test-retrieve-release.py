#!/usr/bin/env python3

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parent.parent / "retrieve-release.py"

SPEC = importlib.util.spec_from_file_location("retrieve_release", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

COMMIT = "a" * 40
BASE = "jenkins-artifacts/banking-app"
VALID = f"{BASE}/releases/{COMMIT}/build-10"


class ReleaseRetrievalTests(unittest.TestCase):

    def test_valid_prefix(self):
        self.assertEqual(MODULE.validate_prefix(VALID), (COMMIT, 10))

    def test_legacy_prefix_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(f"{BASE}/test/releases/{COMMIT}/build-10")

    def test_invalid_commit_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(f"{BASE}/releases/invalid/build-10")

    def test_zero_build_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(f"{BASE}/releases/{COMMIT}/build-0")

    def test_negative_build_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(f"{BASE}/releases/{COMMIT}/build--1")

    def test_leading_zero_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(f"{BASE}/releases/{COMMIT}/build-01")

    def test_traversal_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(VALID + "/../other-release")

    def test_trailing_slash_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix(VALID + "/")

    def test_external_bucket_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.validate_prefix("s3://another-bucket/" + VALID)

    def test_invalid_prefix_does_not_download(self):
        with patch.object(MODULE, "download") as download:
            with patch("sys.argv", ["retrieve-release.py", "--prefix", "invalid"]):
                with self.assertRaises(ValueError):
                    MODULE.main()
            download.assert_not_called()

    def test_required_artifacts(self):
        self.assertEqual(set(MODULE.ARTIFACTS), {
            "manifest.json",
            "app.jar",
            "app.jar.sha256",
            "frontend.tar.gz",
            "frontend.tar.gz.sha256",
            "sbom-backend.json",
            "sbom-frontend.json",
            "provenance.json",
            "quality-evidence.json"
        })

    def test_existing_validator_available(self):
        self.assertTrue(MODULE.VALIDATOR.is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
