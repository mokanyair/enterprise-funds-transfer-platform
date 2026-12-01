#!/usr/bin/env python3
"""Controlled live TEST certification."""

import argparse
import getpass
import importlib.util
import json
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUTPUT = Path("/opt/funds-transfer/certification-results")


def load(filename, name):
    spec = importlib.util.spec_from_file_location(
        name, BASE / filename
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prefix", required=True)
    parser.add_argument(
        "--authorize-transfer",
        action="store_true",
        required=True
    )
    args = parser.parse_args()

    if os.geteuid() != 0:
        raise SystemExit("Root execution required")

    os.umask(0o077)

    orchestration = load(
        "run-certification.py", "certification_runner"
    )
    writer = load(
        "write-certification.py", "certification_writer"
    )
    quality = load(
        "verify-quality-evidence.py", "quality_verifier"
    )

    OUTPUT.mkdir(mode=0o700, exist_ok=True)

    if (
        OUTPUT.is_symlink()
        or OUTPUT.stat().st_uid != 0
        or OUTPUT.stat().st_mode & 0o077
    ):
        raise SystemExit("Unsafe evidence directory")

    token = getpass.getpass("TEST customer access token: ")

    if not token.strip():
        raise SystemExit("Access token required")

    result = orchestration.run(
        prefix=args.prefix,
        token=token,
        source="TESTUSD004",
        destination="TESTUSD002",
        allowed_accounts={
            ("TESTUSD004", "TESTUSD002")
        },
        quality_verifier=quality.verify,
        evidence_writer=lambda identity, authoritative, reports:
            writer.write(
                identity, authoritative, reports, OUTPUT
            ),
        authorize_transfer=args.authorize_transfer
    )

    print(json.dumps(result, indent=2))
    print("LIVE_TEST_CERTIFICATION_SUCCESS")


if __name__ == "__main__":
    main()
