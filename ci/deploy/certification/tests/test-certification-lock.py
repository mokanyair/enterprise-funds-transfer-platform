#!/usr/bin/env python3

import fcntl
import importlib.util
import tempfile
import unittest

from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "certification-lock.py"
)

SPEC = importlib.util.spec_from_file_location(
    "certification_lock", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CertificationLockTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def test_acquire_lock(self):
        with MODULE.certification_lock(self.directory):
            self.assertTrue(
                (self.directory / "deployment.lock").is_file()
            )

    def test_concurrent_certification_rejected(self):
        with MODULE.certification_lock(self.directory):
            with self.assertRaises(RuntimeError):
                with MODULE.certification_lock(self.directory):
                    self.fail("Concurrent lock acquired")

    def test_existing_deployment_lock_rejected(self):
        path = self.directory / "deployment.lock"

        with path.open("w") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)

            with self.assertRaises(RuntimeError):
                with MODULE.certification_lock(self.directory):
                    self.fail("Deployment lock bypassed")

    def test_pending_deployment_rejected(self):
        (self.directory / "pending-deployment.json").write_text("{}")

        with self.assertRaises(RuntimeError):
            with MODULE.certification_lock(self.directory):
                self.fail("Pending deployment accepted")

    def test_lock_released_after_success(self):
        with MODULE.certification_lock(self.directory):
            pass

        with MODULE.certification_lock(self.directory):
            pass

    def test_lock_released_after_failure(self):
        with self.assertRaises(ValueError):
            with MODULE.certification_lock(self.directory):
                raise ValueError("Simulated check failure")

        with MODULE.certification_lock(self.directory):
            pass

    def test_missing_directory_rejected(self):
        with self.assertRaises(ValueError):
            with MODULE.certification_lock(
                self.directory / "missing"
            ):
                pass

    def test_symlink_lock_rejected(self):
        target = self.directory / "other-file"
        target.touch()

        (self.directory / "deployment.lock").symlink_to(target)

        with self.assertRaises(OSError):
            with MODULE.certification_lock(self.directory):
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
