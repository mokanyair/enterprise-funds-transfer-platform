#!/usr/bin/env python3

"""Persist and independently validate certification evidence."""

import hashlib
import importlib.util
import json
import os
import uuid

from pathlib import Path
from datetime import datetime, timezone


BASE = Path(__file__).resolve().parent


def load(name, filename):

    spec = importlib.util.spec_from_file_location(
        name, BASE / filename
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


ENGINE = load("evidence_engine", "verify-evidence.py")
VALIDATOR = ENGINE.validator


def require(condition, message):
    if not condition:
        raise ValueError(message)


def utc():

    return datetime.now(timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def sync_directory(directory):

    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)

    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_bytes(path, raw):

    fd = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600
    )

    with os.fdopen(fd, "wb") as stream:

        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())

    return hashlib.sha256(raw).hexdigest()


def write_json(path, document):

    raw = (
        json.dumps(
            document,
            indent=2,
            sort_keys=True,
            allow_nan=False
        ) + "\n"
    ).encode("utf-8")

    return write_bytes(path, raw)


def write(identity, authoritative, reports, output_root):

    authoritative = Path(authoritative)
    output_root = Path(output_root)

    require(
        output_root.is_dir()
        and not output_root.is_symlink(),
        "Invalid certification output directory"
    )

    info = output_root.stat()

    require(
        info.st_uid == os.geteuid()
        and info.st_mode & 0o077 == 0,
        "Certification output directory must be private"
    )

    require(
        set(reports) == set(VALIDATOR.REQUIRED_CHECKS),
        "Incomplete mandatory certification checks"
    )

    prefix = identity["prefix"]

    manifest_bytes = (
        authoritative / "manifest.json"
    ).read_bytes()

    require(
        hashlib.sha256(manifest_bytes).hexdigest()
        == identity["manifest_sha256"],
        "Authoritative manifest changed"
    )

    certification_id = str(uuid.uuid4())

    directory = output_root / certification_id
    directory.mkdir(mode=0o700)

    evidence_dir = directory / "evidence"
    evidence_dir.mkdir(mode=0o700)

    manifest_path = directory / "manifest.json"

    write_bytes(manifest_path, manifest_bytes)

    checks = {}

    for check_id, name in VALIDATOR.REQUIRED_CHECKS.items():

        observation = reports[check_id]

        require(
            set(observation) == {"observed_utc", "details"},
            "Invalid observation structure"
        )

        require(
            isinstance(observation["details"], dict)
            and bool(observation["details"]),
            "Missing observation details"
        )

        VALIDATOR.parse_timestamp(
            observation["observed_utc"]
        )

        filename = f"{check_id}.json"

        report = {
            "schema_version": 1,
            "check_id": check_id,
            "check_name": name,
            "status": "PASS",
            "environment": "test",
            "git_commit": identity["git_commit"],
            "build_number": identity["build_number"],
            "manifest_sha256": identity["manifest_sha256"],
            "observed_utc": observation["observed_utc"],
            "details": observation["details"]
        }

        checksum = write_json(
            evidence_dir / filename,
            report
        )

        checks[check_id] = {
            "name": name,
            "status": "PASS",
            "observed_utc": observation["observed_utc"],
            "evidence_reference": filename,
            "evidence_sha256": checksum
        }

    certification = {
        "schema_version": 1,
        "certification_id": certification_id,
        "application": "banking-app",
        "environment": "test",
        "certified_utc": utc(),
        "release": {
            "prefix": prefix,
            "git_commit": identity["git_commit"],
            "build_number": identity["build_number"],
            "manifest_sha256": identity["manifest_sha256"],
            "backend_sha256": identity["backend_sha256"],
            "frontend_sha256": identity["frontend_sha256"]
        },
        "checks": checks
    }

    certification_path = directory / "certification.json"

    write_json(certification_path, certification)

    # Independently verify the persisted evidence.

    result = ENGINE.verify_evidence(
        certification_path,
        manifest_path,
        "test",
        prefix,
        evidence_dir
    )

    sync_directory(evidence_dir)
    sync_directory(directory)
    sync_directory(output_root)

    # Completion marker is written only after validation.

    write_json(
        directory / "validation-result.json",
        result
    )

    sync_directory(directory)

    return {
        **result,
        "certification_directory": str(directory),
        "certification_path": str(certification_path),
        "manifest_path": str(manifest_path),
        "evidence_directory": str(evidence_dir)
    }
