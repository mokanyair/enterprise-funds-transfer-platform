#!/usr/bin/env python3

"""
Banking APP persistent release state manager.

Phase 1: Load and validate existing deployment metadata.
Phase 2: Write state atomically to prevent partial JSON files.
Phase 3: Record pending deployments before replacing the JAR.
Phase 4: Commit successful deployments or record rollback.
Phase 5: Promote functionally validated releases.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path


def utc_now():
    return datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat()


def digest(path):
    """Calculate SHA-256 using Python 3.9-compatible streaming."""
    hasher = hashlib.sha256()

    with open(path, "rb") as stream:
        for chunk in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            hasher.update(chunk)

    return hasher.hexdigest()


def load_json(path):
    with path.open() as stream:
        return json.load(stream)


def sync_directory(directory):
    """Persist directory metadata after rename or removal."""
    fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_json(path, data):
    """Write complete JSON before replacing the authoritative file."""
    fd, temporary = tempfile.mkstemp(
        prefix=".state-", dir=str(path.parent)
    )

    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

        os.replace(temporary, path)
        sync_directory(path.parent)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def append_history(directory, event, **details):
    """Append timestamped deployment audit events."""
    record = {
        "timestamp": utc_now(),
        "event": event,
        **details,
    }

    path = directory / "deployment-history.jsonl"

    with path.open("a") as stream:
        stream.write(json.dumps(record) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def release_from_manifest(path, jar):
    """Associate a verified application binary with its release."""
    manifest = load_json(path)

    commit = manifest["commit"]
    build = str(manifest["build_number"])
    sha = manifest["sha256"]

    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Invalid release commit")

    if not re.fullmatch(r"[0-9]+", build):
        raise ValueError("Invalid build number")

    if not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise ValueError("Invalid SHA-256")

    if digest(jar) != sha:
        raise ValueError("Release checksum mismatch")

    return {
        "commit": commit,
        "build_number": build,
        "sha256": sha,
        "artifact": str(jar.resolve()),
        "status": "runtime_verified",
        "verified_utc": utc_now(),
    }


def frontend_metadata(manifest, directory):
    """Associate an extracted frontend with its release."""

    if manifest.get("schema_version", 1) == 1:
        require(directory is None,
                "Legacy release cannot contain frontend metadata")
        return None

    require(manifest.get("schema_version") in (2, 3, 4),
            "Unsupported manifest version")

    require(directory is not None,
            "Full-stack release requires frontend directory")

    directory = Path(directory)

    require(directory.is_dir() and not directory.is_symlink(),
            "Invalid frontend release directory")

    archive_sha = manifest["artifacts"]["frontend"]["sha256"]

    require(
        isinstance(archive_sha, str) and
        re.fullmatch(r"[a-f0-9]{64}", archive_sha),
        "Invalid frontend archive checksum"
    )

    inventory = directory / ".release-inventory.json"

    require(inventory.is_file() and not inventory.is_symlink(),
            "Frontend inventory missing")

    metadata = {
        "sha256": archive_sha,
        "directory": str(directory.resolve()),
        "inventory_sha256": digest(inventory),
    }

    verify_frontend(metadata)

    return metadata


def verify_frontend(metadata):
    """Verify every extracted frontend file."""

    if metadata is None:
        return

    directory = Path(metadata["directory"])
    inventory_path = directory / ".release-inventory.json"

    require(directory.is_dir() and not directory.is_symlink(),
            "Frontend release directory unavailable")

    require(
        inventory_path.is_file() and
        not inventory_path.is_symlink(),
        "Frontend inventory unavailable"
    )

    require(
        digest(inventory_path) == metadata["inventory_sha256"],
        "Frontend inventory checksum mismatch"
    )

    inventory = load_json(inventory_path)

    require(isinstance(inventory, dict) and inventory,
            "Invalid frontend inventory")

    require("index.html" in inventory,
            "Frontend index missing from inventory")

    actual = {}

    for path in directory.rglob("*"):

        require(not path.is_symlink(),
                "Frontend symbolic link prohibited")

        if path.is_dir():
            continue

        require(path.is_file(),
                "Unsupported frontend filesystem object")

        relative = path.relative_to(directory).as_posix()

        if relative == ".release-inventory.json":
            continue

        actual[relative] = digest(path)

    require(actual == inventory,
            "Frontend release inventory mismatch")


def verify_active_frontend(release, active_frontend):
    """Verify the active symlink against persistent release state."""

    metadata = release.get("frontend")

    if active_frontend is None:
        require(metadata is None,
                "Active frontend path required")
        return

    active = Path(active_frontend)

    if metadata is None:
        require(not os.path.lexists(active),
                "Unexpected active frontend for legacy release")
        return

    require(active.is_symlink(),
            "Active frontend must be a symbolic link")

    require(
        active.resolve() == Path(metadata["directory"]).resolve(),
        "Active frontend points to another release"
    )

    verify_frontend(metadata)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--state-dir", required=True)

    commands = parser.add_subparsers(
        dest="command", required=True
    )

    init = commands.add_parser("init")
    init.add_argument("--manifest", required=True)
    init.add_argument("--jar", required=True)
    init.add_argument("--active-jar", required=True)

    bootstrap = commands.add_parser("bootstrap-begin")
    bootstrap.add_argument("--manifest", required=True)
    bootstrap.add_argument("--jar", required=True)
    bootstrap.add_argument("--frontend-dir", required=True)
    bootstrap.add_argument("--active-jar", required=True)
    bootstrap.add_argument("--active-frontend", required=True)

    commands.add_parser("bootstrap-rollback")

    begin = commands.add_parser("begin")
    begin.add_argument("--manifest", required=True)
    begin.add_argument("--jar", required=True)
    begin.add_argument("--backup", required=True)
    begin.add_argument("--frontend-dir")
    begin.add_argument("--active-frontend")

    success = commands.add_parser("success")
    success.add_argument("--active-jar", required=True)
    success.add_argument("--active-frontend")

    rollback = commands.add_parser("rollback")
    rollback.add_argument("--active-jar", required=True)
    rollback.add_argument("--active-frontend")

    failure = commands.add_parser("failure")
    failure.add_argument("--reason", required=True)

    promote = commands.add_parser("promote")
    promote.add_argument("--active-jar", required=True)
    promote.add_argument("--commit", required=True)
    promote.add_argument("--build", required=True)
    promote.add_argument("--evidence", required=True)
    promote.add_argument("--active-frontend")

    commands.add_parser("show")

    args = parser.parse_args()

    os.umask(0o077)

    directory = Path(args.state_dir)
    directory.mkdir(parents=True, exist_ok=True)

    state_path = directory / "state.json"
    pending_path = directory / "pending-deployment.json"

    # Phase 1: Initialize only from a verified release.
    if args.command == "init":
        require(
            not pending_path.exists(),
            "Pending deployment requires recovery"
        )

        require(
            not state_path.exists(),
            "Release state already initialized"
        )

        current = release_from_manifest(
            Path(args.manifest), Path(args.jar)
        )

        require(
            digest(args.active_jar) == current["sha256"],
            "Active JAR does not match baseline"
        )

        state = {
            "schema_version": 1,
            "current": current,
            "previous": None,
            "last_known_good": None,
        }

        atomic_json(state_path, state)
        append_history(directory, "BASELINE_INITIALIZED",
                       current=current)

        print("BASELINE_INITIALIZED")
        return

    if args.command == "bootstrap-begin":
        require(not state_path.exists(),
                "Existing state prohibits bootstrap")
        require(not pending_path.exists(),
                "Pending deployment requires recovery")
        require(not os.path.lexists(args.active_jar),
                "Existing active JAR prohibits bootstrap")
        require(not os.path.lexists(args.active_frontend),
                "Existing frontend prohibits bootstrap")

        candidate = release_from_manifest(
            Path(args.manifest), Path(args.jar)
        )
        candidate["frontend"] = frontend_metadata(
            load_json(Path(args.manifest)),
            args.frontend_dir
        )
        require(candidate["frontend"] is not None,
                "Full-stack bootstrap required")

        candidate["status"] = "pending"

        atomic_json(pending_path, {
            "mode": "bootstrap",
            "started_utc": utc_now(),
            "candidate": candidate,
            "previous": None,
            "original_state": {
                "schema_version": 2,
                "current": None,
                "previous": None,
                "last_known_good": None
            }
        })

        append_history(directory, "BOOTSTRAP_STARTED",
                       candidate=candidate)
        print("BOOTSTRAP_STARTED")
        return

    if args.command == "bootstrap-rollback":
        pending = load_json(pending_path)
        require(pending.get("mode") == "bootstrap",
                "Not a bootstrap recovery journal")

        if state_path.exists():
            current = load_json(state_path)["current"]
            candidate = pending["candidate"]
            require(
                current["commit"] == candidate["commit"]
                and current["build_number"] ==
                    candidate["build_number"],
                "Unexpected committed release"
            )
            state_path.unlink()
            sync_directory(directory)

        append_history(directory, "BOOTSTRAP_ROLLBACK",
                       candidate=pending["candidate"])

        pending_path.unlink()
        sync_directory(directory)
        print("BOOTSTRAP_ROLLBACK_SUCCESS")
        return

    if args.command not in ("success", "failure"):
        state = load_json(state_path)

    # Phase 2: Persist recovery information before installation.
    if args.command == "begin":
        require(
            not pending_path.exists(),
            "Unresolved pending deployment exists"
        )

        candidate = release_from_manifest(
            Path(args.manifest), Path(args.jar)
        )
        candidate["status"] = "pending"

        previous = dict(state["current"])

        manifest = load_json(Path(args.manifest))

        candidate_frontend = frontend_metadata(
            manifest, args.frontend_dir
        )

        if candidate_frontend is not None:
            require(args.active_frontend is not None,
                    "Active frontend path required")
            candidate["frontend"] = candidate_frontend

        verify_active_frontend(
            previous, args.active_frontend
        )

        require(
            digest(args.backup) == previous["sha256"],
            "Backup does not match current release"
        )

        previous["artifact"] = str(
            Path(args.backup).resolve()
        )

        pending = {
            "started_utc": utc_now(),
            "candidate": candidate,
            "previous": previous,
            "original_state": state,
        }

        atomic_json(pending_path, pending)

        append_history(directory, "DEPLOYMENT_STARTED",
                       candidate=candidate,
                       previous=previous)

        print("DEPLOYMENT_STARTED")
        return

    # Phase 3: Record the candidate after successful health checks.
    if args.command == "success":
        pending = load_json(pending_path)
        candidate = pending["candidate"]

        require(
            digest(args.active_jar) == candidate["sha256"],
            "Installed candidate checksum mismatch"
        )

        verify_active_frontend(
            candidate, args.active_frontend
        )

        candidate["status"] = "runtime_verified"
        candidate["verified_utc"] = utc_now()

        state = pending["original_state"]
        state["previous"] = pending["previous"]
        state["current"] = candidate

        if candidate.get("frontend") is not None:
            state["schema_version"] = 2

        atomic_json(state_path, state)

        append_history(directory, "DEPLOYMENT_SUCCESS",
                       current=candidate)

        pending_path.unlink()
        sync_directory(directory)

        print("DEPLOYMENT_SUCCESS")
        return

    # Phase 4: Restore the original state after verified rollback.
    if args.command == "rollback":
        pending = load_json(pending_path)

        require(
            digest(args.active_jar) ==
            pending["previous"]["sha256"],
            "Restored application checksum mismatch"
        )

        original = pending["original_state"]

        verify_active_frontend(
            original["current"], args.active_frontend
        )

        atomic_json(state_path, original)

        append_history(directory, "ROLLBACK_SUCCESS",
                       restored=original["current"],
                       failed_candidate=pending["candidate"])

        pending_path.unlink()
        sync_directory(directory)

        print("ROLLBACK_SUCCESS")
        return

    # Preserve the recovery journal if rollback fails.
    if args.command == "failure":
        append_history(directory, "DEPLOYMENT_FAILURE",
                       reason=args.reason)

        print("DEPLOYMENT_FAILURE_RECORDED")
        return

    # Phase 5: Promote only after an external functional test passes.
    if args.command == "promote":
        require(
            not pending_path.exists(),
            "Cannot promote during pending deployment"
        )

        current = state["current"]

        require(
            current["commit"] == args.commit and
            current["build_number"] == args.build,
            "Functional evidence targets another release"
        )

        require(
            digest(args.active_jar) == current["sha256"],
            "Active release checksum mismatch"
        )

        require(
            bool(args.evidence.strip()),
            "Functional validation evidence required"
        )

        verify_active_frontend(
            current, args.active_frontend
        )

        promoted = dict(current)
        promoted["status"] = "functionally_verified"
        promoted["promoted_utc"] = utc_now()
        promoted["validation_evidence"] = args.evidence

        state["last_known_good"] = promoted

        atomic_json(state_path, state)

        append_history(directory, "LAST_KNOWN_GOOD_PROMOTED",
                       release=promoted)

        print("LAST_KNOWN_GOOD_PROMOTED")
        return

    if args.command == "show":
        print(json.dumps(state, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"RELEASE_STATE_ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
