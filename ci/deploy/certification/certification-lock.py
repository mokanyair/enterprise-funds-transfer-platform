#!/usr/bin/env python3

"""
Exclusive certification lock.

Shares the existing deployment installer lock.
Rejects incomplete deployments.
Retains the lock for the entire certification context.
Releases the lock automatically on completion or failure.
"""

import fcntl
import os
import stat

from contextlib import contextmanager
from pathlib import Path


STATE_DIR = Path("/opt/funds-transfer/deployment-state")


@contextmanager
def certification_lock(state_dir=STATE_DIR):

    state_dir = Path(state_dir)

    if not state_dir.is_dir() or state_dir.is_symlink():
        raise ValueError("Invalid deployment state directory")

    lock_path = state_dir / "deployment.lock"

    fd = os.open(
        str(lock_path),
        os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,
        0o600
    )

    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Invalid deployment lock file")

        try:
            fcntl.flock(
                fd,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )

        except BlockingIOError as error:
            raise RuntimeError(
                "Deployment or certification already in progress"
            ) from error

        pending = state_dir / "pending-deployment.json"

        if pending.exists() or pending.is_symlink():
            raise RuntimeError(
                "Incomplete deployment transaction detected"
            )

        yield

    finally:
        os.close(fd)
