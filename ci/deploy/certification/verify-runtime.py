#!/usr/bin/env python3

"""Verify the running JVM against the active deployment."""

import os
import hashlib

from pathlib import Path


APP_JAR = Path("/opt/funds-transfer/app.jar")
APP_DIR = Path("/opt/funds-transfer")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):

    checksum = hashlib.sha256()

    with path.open("rb") as stream:

        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)

    return checksum.hexdigest()


def snapshot(process, expected_sha256):

    pid = process["pid"]

    require(
        type(pid) is int and pid > 0,
        "Invalid application PID"
    )

    proc = Path("/proc") / str(pid)

    require(proc.is_dir(), "Application process missing")

    require(
        APP_JAR.is_file() and not APP_JAR.is_symlink(),
        "Active application JAR missing"
    )

    executable = (proc / "exe").resolve(strict=True)

    require(
        executable.name == "java",
        "Application process is not Java"
    )

    arguments = [
        item.decode("utf-8")
        for item in (proc / "cmdline").read_bytes().split(b"\0")
        if item
    ]

    require("-jar" in arguments, "JVM JAR argument missing")

    position = arguments.index("-jar")

    require(
        position + 1 < len(arguments),
        "JVM application path missing"
    )

    jar_argument = Path(arguments[position + 1])

    if not jar_argument.is_absolute():

        jar_argument = (
            (proc / "cwd").resolve(strict=True)
            / jar_argument
        )

    require(
        jar_argument.resolve(strict=True) == APP_JAR,
        "Running JVM references another application JAR"
    )

    jar_stat = APP_JAR.stat()

    require(
        digest(APP_JAR) == expected_sha256,
        "Runtime application checksum mismatch"
    )

    # /proc/<pid>/stat field 22: process start time.
    # Split after the executable name, which may contain spaces.

    raw_stat = (proc / "stat").read_text()
    fields = raw_stat.rsplit(")", 1)[1].strip().split()
    start_ticks = int(fields[19])

    # Determine whether the JVM holds the active JAR inode.

    matching_descriptor = False

    for descriptor in (proc / "fd").iterdir():

        try:

            descriptor_stat = descriptor.stat()

        except FileNotFoundError:
            continue

        if (
            descriptor_stat.st_dev == jar_stat.st_dev
            and descriptor_stat.st_ino == jar_stat.st_ino
        ):

            matching_descriptor = True
            break

    require(
        matching_descriptor,
        "Cannot establish JVM relationship to active JAR inode"
    )

    return {
        "pid": pid,
        "invocation_id": process["invocation_id"],
        "process_start_ticks": start_ticks,
        "jar_device": jar_stat.st_dev,
        "jar_inode": jar_stat.st_ino,
        "jar_size": jar_stat.st_size,
        "jar_mtime_ns": jar_stat.st_mtime_ns,
        "jar_ctime_ns": jar_stat.st_ctime_ns,
        "backend_sha256": expected_sha256,
        "active_jar_descriptor_verified": True
    }


def verify_unchanged(before, after):

    require(
        before == after,
        "Application runtime changed during certification"
    )
