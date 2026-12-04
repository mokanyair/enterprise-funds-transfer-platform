#!/usr/bin/env python3

"""Offline regression tests for write-once publication recovery."""

import importlib.util
import tempfile
import unittest

from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "publication", BASE / "publish-certification.py"
)

publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)


class PublicationRecoveryTests(unittest.TestCase):

    def setUp(self):

        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

        self.root = Path(self.temporary.name)

        self.prefix = (
            "jenkins-artifacts/banking-app/"
            "certifications/test/"
            + "a" * 40
            + "/build-1/test-certification"
        )

        self.uploads = []
        self.objects = {}
        self.writes = []

        for check_id in publication.engine.validator.REQUIRED_CHECKS:

            path = self.root / f"{check_id}.json"
            path.write_text(check_id)

            self.uploads.append((
                path,
                f"{self.prefix}/evidence/{check_id}.json"
            ))

        path = self.root / "certification.json"
        path.write_text("certification")

        self.final_key = f"{self.prefix}/certification.json"

        self.uploads.append((path, self.final_key))

    def inventory(self, prefix):

        return {
            key for key in self.objects
            if key.startswith(prefix + "/")
        }

    def writer(self, path, key):

        if key in self.objects:
            raise AssertionError("Overwrite attempted")

        self.objects[key] = path.read_bytes()
        self.writes.append(key)

    def verifier(self, path, key, staging):

        if self.objects.get(key) != path.read_bytes():
            raise ValueError("Published evidence mismatch")

    def publish(self, writer=None, verifier=None):

        publication.publish_resumable(
            self.uploads,
            self.root,
            writer=writer or self.writer,
            inventory_reader=self.inventory,
            verifier=verifier or self.verifier
        )

    def test_clean_publication(self):

        self.publish()

        self.assertEqual(len(self.objects), 15)
        self.assertEqual(self.writes[-1], self.final_key)

    def test_resume_partial_publication(self):

        path, key = self.uploads[0]
        self.objects[key] = path.read_bytes()

        self.publish()

        self.assertEqual(len(self.objects), 15)
        self.assertEqual(len(self.writes), 14)
        self.assertNotIn(key, self.writes)

    def test_complete_publication_is_idempotent(self):

        self.publish()
        self.writes.clear()

        self.publish()

        self.assertEqual(self.writes, [])

    def test_mismatched_existing_object_rejected(self):

        _, key = self.uploads[0]
        self.objects[key] = b"incorrect"

        with self.assertRaises(ValueError):
            self.publish()

        self.assertEqual(self.writes, [])

    def test_unexpected_object_rejected(self):

        self.objects[self.prefix + "/unexpected.json"] = b"x"

        with self.assertRaises(ValueError):
            self.publish()

        self.assertEqual(self.writes, [])

    def test_incomplete_final_record_rejected(self):

        path, key = self.uploads[-1]
        self.objects[key] = path.read_bytes()

        with self.assertRaises(ValueError):
            self.publish()

        self.assertEqual(self.writes, [])

    def test_failed_readback_prevents_final_record(self):

        def reject(path, key, staging):
            raise ValueError("Readback failed")

        with self.assertRaises(ValueError):
            self.publish(verifier=reject)

        self.assertNotIn(self.final_key, self.objects)

    def test_interrupted_upload_can_resume(self):

        def interrupted(path, key):

            if len(self.writes) == 3:
                raise RuntimeError("Simulated interruption")

            self.writer(path, key)

        with self.assertRaises(RuntimeError):
            self.publish(writer=interrupted)

        self.assertEqual(len(self.objects), 3)
        self.assertNotIn(self.final_key, self.objects)

        self.publish()

        self.assertEqual(len(self.objects), 15)

    def test_duplicate_keys_rejected(self):

        self.uploads.insert(0, self.uploads[0])

        with self.assertRaises(ValueError):
            self.publish()

        self.assertEqual(self.writes, [])

    def test_missing_mandatory_evidence_rejected(self):

        self.uploads.pop(0)

        with self.assertRaises(ValueError):
            self.publish()

        self.assertEqual(self.writes, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
