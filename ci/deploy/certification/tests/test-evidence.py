#!/usr/bin/env python3

import hashlib
import importlib.util
import json
import unittest

from pathlib import Path


HERE = Path(__file__).resolve().parent


def load_module(name, path):

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


fixtures = load_module(
    "certification_fixtures",
    HERE / "test-certification.py"
)

engine = load_module(
    "evidence_engine",
    HERE.parent / "verify-evidence.py"
)


class EvidenceTests(unittest.TestCase):

    def setUp(self):

        fixture = fixtures.CertificationTests()
        fixture.setUp()

        self.addCleanup(fixture.doCleanups)

        self.fixture = fixture
        self.evidence = fixture.evidence
        self.directory = fixture.directory / "reports"

        self.directory.mkdir()

        for check_id, check in self.evidence["checks"].items():

            report = {
                "schema_version": 1,
                "check_id": check_id,
                "check_name": check["name"],
                "status": "PASS",
                "environment": "test",
                "git_commit": fixture.commit,
                "build_number": fixture.build,
                "manifest_sha256":
                    self.evidence["release"]["manifest_sha256"],
                "observed_utc": check["observed_utc"],
                "details": {"synthetic_fixture": True}
            }

            self.write_report(check_id, report)

    def write_report(self, check_id, report):

        filename = f"{check_id}.json"
        path = self.directory / filename

        path.write_text(json.dumps(report))

        self.evidence["checks"][check_id].update({
            "evidence_reference": filename,
            "evidence_sha256": hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
        })

    def modify_report(self, check_id, field, value):

        path = self.directory / f"{check_id}.json"

        report = json.loads(path.read_text())
        report[field] = value

        self.write_report(check_id, report)

    def verify(self):

        fixture = self.fixture

        fixture.evidence_path.write_text(
            json.dumps(self.evidence)
        )

        return engine.verify_evidence(
            fixture.evidence_path,
            fixture.manifest_path,
            "test",
            fixture.prefix,
            self.directory
        )

    def reject(self):

        with self.assertRaises(ValueError):
            self.verify()

    def test_01_valid_evidence(self):

        result = self.verify()

        self.assertEqual(
            result["verified_evidence_count"], 14
        )

    def test_02_missing_evidence(self):

        (self.directory / "TC09.json").unlink()
        self.reject()

    def test_03_tampered_evidence(self):

        path = self.directory / "TC09.json"
        path.write_text('{"tampered":true}')

        self.reject()

    def test_04_path_traversal(self):

        self.evidence["checks"]["TC09"][
            "evidence_reference"
        ] = "../TC09.json"

        self.reject()

    def test_05_symlink_rejected(self):

        path = self.directory / "TC09.json"
        path.unlink()

        path.symlink_to(self.directory / "TC01.json")

        self.reject()

    def test_06_wrong_environment(self):

        self.modify_report("TC09", "environment", "uat")
        self.reject()

    def test_07_wrong_commit(self):

        self.modify_report("TC09", "git_commit", "f" * 40)
        self.reject()

    def test_08_wrong_build(self):

        self.modify_report("TC09", "build_number", 999)
        self.reject()

    def test_09_failed_functional_check(self):

        self.modify_report("TC09", "status", "FAIL")
        self.reject()

    def test_10_wrong_manifest(self):

        self.modify_report(
            "TC09", "manifest_sha256", "f" * 64
        )

        self.reject()

    def test_11_empty_details(self):

        self.modify_report("TC09", "details", {})
        self.reject()

    def test_12_empty_evidence_file(self):

        path = self.directory / "TC09.json"
        path.write_bytes(b"")

        self.reject()

    def test_13_wrong_check_identity(self):

        self.modify_report("TC09", "check_id", "TC01")
        self.reject()

    def test_14_wrong_observation_timestamp(self):

        self.modify_report(
            "TC09",
            "observed_utc",
            "2020-01-01T00:00:00Z"
        )

        self.reject()

    def test_15_invalid_schema(self):

        self.modify_report("TC09", "schema_version", True)
        self.reject()


if __name__ == "__main__":
    unittest.main(verbosity=2)
