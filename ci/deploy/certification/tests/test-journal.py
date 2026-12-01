#!/usr/bin/env python3

import importlib.util
import tempfile
import unittest

from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "transaction-journal.py"
)

SPEC = importlib.util.spec_from_file_location(
    "journal", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class JournalTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.directory = Path(self.temp.name) / "journal"

        self.journal = MODULE.TransactionJournal(
            self.directory
        )

    def begin(self):

        return self.journal.begin(
            "synthetic-release",
            "TESTUSD004",
            "TESTUSD002"
        )

    def test_create_journal(self):

        record = self.begin()

        self.assertEqual(record["state"], "PREPARED")
        self.assertEqual(self.journal.read(), record)

    def test_duplicate_submission_blocked(self):

        self.begin()

        with self.assertRaises(FileExistsError):
            self.begin()

    def test_private_permissions(self):

        self.begin()

        self.assertEqual(
            self.journal.path.stat().st_mode & 0o777,
            0o600
        )

    def test_submission_started(self):

        self.begin()

        self.journal.update("SUBMISSION_STARTED")

        self.assertEqual(
            self.journal.read()["state"],
            "SUBMISSION_STARTED"
        )

    def test_invalid_transition(self):

        self.begin()

        with self.assertRaises(ValueError):
            self.journal.update("RECONCILED")

    def test_unresolved_archive_rejected(self):

        self.begin()

        with self.assertRaises(ValueError):
            self.journal.archive()

    def test_identity_overwrite_rejected(self):

        self.begin()

        with self.assertRaises(ValueError):

            self.journal.update(
                "SUBMISSION_STARTED",
                idempotency_key="different"
            )

    def test_recovery_after_restart(self):

        record = self.begin()

        self.journal.update("SUBMISSION_STARTED")

        restarted = MODULE.TransactionJournal(
            self.directory
        )

        self.assertEqual(
            restarted.read()["idempotency_key"],
            record["idempotency_key"]
        )

        with self.assertRaises(FileExistsError):

            restarted.begin(
                "synthetic-release",
                "TESTUSD004",
                "TESTUSD002"
            )

    def test_successful_archive(self):

        self.begin()

        self.journal.update("SUBMISSION_STARTED")

        self.journal.update(
            "TRANSFER_COMPLETED",
            transfer_id="synthetic-transfer"
        )

        self.journal.update("RECONCILED")

        archive = self.journal.archive()

        self.assertTrue(archive.exists())
        self.assertFalse(self.journal.path.exists())

    def test_insecure_directory(self):

        self.directory.chmod(0o755)

        with self.assertRaises(ValueError):

            MODULE.TransactionJournal(self.directory)

    def test_identical_accounts(self):

        with self.assertRaises(ValueError):

            self.journal.begin(
                "synthetic-release",
                "TESTUSD004",
                "TESTUSD004"
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
