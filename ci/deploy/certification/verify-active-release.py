#!/usr/bin/env python3

"""
Verify the active deployment against an authoritative S3 release.

The caller must hold the shared deployment lock throughout
verification and subsequent functional certification.
"""

import importlib.util
import json
import subprocess
import sys
import tempfile

from pathlib import Path


BASE = Path(__file__).resolve().parent
LIB = BASE.parent / "lib"

APP_DIR = Path("/opt/funds-transfer")
FRONTEND_ROOT = Path("/var/www/novabank")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


retrieval = load_module(
    "retrieve_release", BASE / "retrieve-release.py"
)

state = load_module(
    "release_state", LIB / "release-state.py"
)

locking = load_module(
    "certification_lock", BASE / "certification-lock.py"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_active(identity, authoritative, app_dir, frontend_root):

    commit = identity["git_commit"]
    build = str(identity["build_number"])

    release_name = f"{commit}-build-{build}"

    state_dir = app_dir / "deployment-state"
    state_path = state_dir / "state.json"

    require(
        state_path.is_file() and not state_path.is_symlink(),
        "Deployment state unavailable"
    )

    pending = state_dir / "pending-deployment.json"

    require(
        not pending.exists() and not pending.is_symlink(),
        "Incomplete deployment transaction"
    )

    current = state.load_json(state_path)["current"]

    require(isinstance(current, dict), "No active release")

    require(
        current["commit"] == commit,
        "Active commit mismatch"
    )

    require(
        str(current["build_number"]) == build,
        "Active build mismatch"
    )

    active_jar = app_dir / "app.jar"

    require(
        active_jar.is_file() and not active_jar.is_symlink(),
        "Active backend unavailable"
    )

    require(
        state.digest(active_jar) == identity["backend_sha256"],
        "Active backend checksum mismatch"
    )

    require(
        current["sha256"] == identity["backend_sha256"],
        "Backend deployment state mismatch"
    )

    local_release = app_dir / "releases" / release_name

    require(
        local_release.is_dir() and not local_release.is_symlink(),
        "Local release directory unavailable"
    )

    local_manifest = local_release / "manifest.json"

    require(
        local_manifest.is_file() and not local_manifest.is_symlink(),
        "Local manifest unavailable"
    )

    require(
        state.digest(local_manifest) == identity["manifest_sha256"],
        "Local manifest checksum mismatch"
    )

    local_archive = local_release / "frontend.tar.gz"

    require(
        local_archive.is_file() and not local_archive.is_symlink(),
        "Local frontend archive unavailable"
    )

    require(
        state.digest(local_archive) == identity["frontend_sha256"],
        "Local frontend archive checksum mismatch"
    )

    frontend = current.get("frontend")

    require(
        isinstance(frontend, dict),
        "Frontend deployment metadata unavailable"
    )

    expected_frontend = (
        frontend_root / "releases" / release_name
    )

    require(
        expected_frontend.is_dir()
        and not expected_frontend.is_symlink(),
        "Expected frontend directory unavailable"
    )

    require(
        Path(frontend["directory"]) == expected_frontend,
        "Frontend release directory mismatch"
    )

    require(
        frontend["sha256"] == identity["frontend_sha256"],
        "Frontend archive identity mismatch"
    )

    active_frontend = frontend_root / "current"

    state.verify_active_frontend(current, active_frontend)
    state.verify_frontend(frontend)

    with tempfile.TemporaryDirectory(
        prefix="certification-frontend-"
    ) as temporary:

        extracted = Path(temporary) / "frontend"

        subprocess.run(
            [
                sys.executable,
                str(LIB / "extract-frontend.py"),
                "--archive",
                str(authoritative / "frontend.tar.gz"),
                "--destination",
                str(extracted)
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120
        )

        expected_inventory = (
            extracted / ".release-inventory.json"
        )

        require(
            state.digest(expected_inventory)
            == frontend["inventory_sha256"],
            "Authoritative frontend inventory mismatch"
        )

    return {
        **identity,
        "active_backend_verified": True,
        "active_frontend_verified": True,
        "local_manifest_verified": True,
        "frontend_inventory_verified": True,
        "frontend_inventory_sha256": frontend["inventory_sha256"]
    }


def verify_release(prefix):

    with locking.certification_lock(
        APP_DIR / "deployment-state"
    ):

        with tempfile.TemporaryDirectory(
            prefix="certification-release-"
        ) as temporary:

            authoritative = Path(temporary)

            retrieval.download(prefix, authoritative)

            identity = retrieval.validate_release(
                prefix, authoritative
            )

            return verify_active(
                identity,
                authoritative,
                APP_DIR,
                FRONTEND_ROOT
            )
