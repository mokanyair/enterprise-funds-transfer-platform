#!/usr/bin/env python3

"""Persistent, fail-closed TEST certification transaction journal."""

import json
import os
import uuid

from pathlib import Path
from datetime import datetime, timezone


def require(condition, message):
    if not condition:
        raise ValueError(message)


def utc():
    return datetime.now(timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


class TransactionJournal:

    def __init__(self, directory):

        self.directory = Path(directory)

        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)

        require(
            self.directory.is_dir()
            and not self.directory.is_symlink(),
            "Invalid journal directory"
        )

        info = self.directory.stat()

        require(
            info.st_uid == os.geteuid()
            and info.st_mode & 0o077 == 0,
            "Insecure journal directory"
        )

        self.path = self.directory / "active-transaction.json"

    def sync_directory(self):

        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)

        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def begin(self, release, source, destination):

        require(source != destination, "Identical accounts")

        key = str(uuid.uuid4())

        record = {
            "schema_version": 1,
            "environment": "test",
            "release": release,
            "idempotency_key": key,
            "reference": "certification-" + key,
            "source_account": source,
            "destination_account": destination,
            "amount": "1.00",
            "currency": "USD",
            "state": "PREPARED",
            "created_utc": utc()
        }

        fd = os.open(
            self.path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600
        )

        with os.fdopen(fd, "w") as stream:

            json.dump(record, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())

        self.sync_directory()

        return record

    def read(self):

        fd = os.open(
            self.path,
            os.O_RDONLY | os.O_NOFOLLOW
        )

        with os.fdopen(fd, "r") as stream:
            return json.load(stream)

    def update(self, state, **details):

        record = self.read()

        transitions = {
            "PREPARED": {"SUBMISSION_STARTED"},
            "SUBMISSION_STARTED": {"TRANSFER_COMPLETED"},
            "TRANSFER_COMPLETED": {"RECONCILED"}
        }

        require(
            state in transitions.get(record["state"], set()),
            "Invalid journal state transition"
        )

        require(
            not set(details).intersection(record),
            "Existing journal fields cannot be overwritten"
        )

        record.update(details)
        record["state"] = state
        record["updated_utc"] = utc()

        temporary = self.directory / (
            ".journal-" + str(uuid.uuid4())
        )

        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600
        )

        try:

            with os.fdopen(fd, "w") as stream:

                json.dump(record, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())

            os.replace(temporary, self.path)
            self.sync_directory()

        finally:

            if temporary.exists():
                temporary.unlink()

        return record

    def archive(self):

        record = self.read()

        require(
            record["state"] == "RECONCILED",
            "Unresolved transaction cannot be archived"
        )

        destination = self.directory / (
            record["idempotency_key"] + ".json"
        )

        os.link(self.path, destination, follow_symlinks=False)
        self.sync_directory()

        self.path.unlink()
        self.sync_directory()

        return destination
