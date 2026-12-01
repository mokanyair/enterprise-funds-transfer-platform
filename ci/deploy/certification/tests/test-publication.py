#!/usr/bin/env python3

import hashlib
import importlib.util
import json
import subprocess
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


HERE = Path(__file__).resolve().parent


def load_module(name, path):

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


fixtures = load_module(
    "evidence_fixtures",
    HERE / "test-evidence.py"
)

publisher = load_module(
    "certification_publisher",
    HERE.parent / "publish-certification.py"
)


class PublicationTests(unittest.TestCase):

    def setUp(self):

        fixture = fixtures.EvidenceTests()
        fixture.setUp()

        self.addCleanup(fixture.doCleanups)

        self.fixture = fixture

        fixture.fixture.evidence_path.write_text(
            json.dumps(fixture.evidence)
        )

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.staging = Path(self.tmp.name)

    def prepare(self):

        f = self.fixture

        return publisher.prepare(
            f.fixture.evidence_path,
            f.fixture.manifest_path,
            f.directory,
            "test",
            f.fixture.prefix,
            self.staging
        )

    def test_01_complete_publication_plan(self):

        result, uploads = self.prepare()

        self.assertEqual(len(uploads), 15)
        self.assertEqual(
            result["verified_evidence_count"], 14
        )

    def test_02_certification_published_last(self):

        _, uploads = self.prepare()

        self.assertTrue(
            uploads[-1][1].endswith("/certification.json")
        )

        self.assertTrue(
            all("/evidence/" in key
                for _, key in uploads[:-1])
        )

    def test_03_unique_destination_keys(self):

        _, uploads = self.prepare()

        keys = [key for _, key in uploads]

        self.assertEqual(len(set(keys)), 15)

    def test_04_environment_isolation(self):

        _, uploads = self.prepare()

        for _, key in uploads:

            self.assertTrue(key.startswith(
                "jenkins-artifacts/banking-app/"
                "certifications/test/"
            ))

    def test_05_staged_evidence_isolation(self):

        _, uploads = self.prepare()

        source = self.fixture.directory / "TC01.json"

        staged = uploads[0][0]
        original = staged.read_bytes()

        source.write_text('{"tampered":true}')

        self.assertEqual(staged.read_bytes(), original)

    def test_06_tampered_evidence_rejected(self):

        path = self.fixture.directory / "TC09.json"
        path.write_text('{"tampered":true}')

        with self.assertRaises(ValueError):
            self.prepare()

    def test_07_missing_evidence_rejected(self):

        (self.fixture.directory / "TC09.json").unlink()

        with self.assertRaises(OSError):
            self.prepare()

    def test_08_symlink_rejected(self):

        path = self.fixture.directory / "TC09.json"
        path.unlink()

        path.symlink_to(
            self.fixture.directory / "TC01.json"
        )

        with self.assertRaises(OSError):
            self.prepare()

    def test_09_private_staging_permissions(self):

        _, uploads = self.prepare()

        for path, _ in uploads:

            self.assertEqual(
                path.stat().st_mode & 0o777,
                0o600
            )

    def test_10_failed_upload_stops_publication(self):

        _, uploads = self.prepare()

        attempted = []

        def writer(path, key):

            attempted.append(key)

            if len(attempted) == 5:
                raise RuntimeError("Simulated upload failure")

        with self.assertRaises(RuntimeError):
            publisher.publish(uploads, writer)

        self.assertEqual(len(attempted), 5)

        self.assertFalse(
            any(key.endswith("/certification.json")
                for key in attempted)
        )

    def test_11_successful_publication_order(self):

        _, uploads = self.prepare()

        completed = []

        publisher.publish(
            uploads,
            lambda path, key: completed.append(key)
        )

        self.assertEqual(
            completed,
            [key for _, key in uploads]
        )

    def test_12_conditional_s3_write(self):

        _, uploads = self.prepare()

        with patch.object(
            publisher.subprocess, "run"
        ) as mocked:

            publisher.put_object(*uploads[0])

            command = mocked.call_args.args[0]

            self.assertEqual(
                command[command.index("--if-none-match") + 1],
                "*"
            )

            self.assertEqual(
                command[
                    command.index(
                        "--server-side-encryption"
                    ) + 1
                ],
                "AES256"
            )

            self.assertTrue(
                mocked.call_args.kwargs["check"]
            )

    def test_13_s3_rejection_propagates(self):

        _, uploads = self.prepare()

        with patch.object(
            publisher.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(
                1, "aws"
            )
        ):

            with self.assertRaises(
                subprocess.CalledProcessError
            ):

                publisher.put_object(*uploads[0])

    def test_14_staged_certification_hash(self):

        result, uploads = self.prepare()

        path = uploads[-1][0]

        actual = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

        self.assertEqual(
            actual,
            result["certification_sha256"]
        )

    def test_15_insecure_staging_rejected(self):

        self.staging.chmod(0o755)

        with self.assertRaises(ValueError):
            self.prepare()


if __name__ == "__main__":
    unittest.main(verbosity=2)
