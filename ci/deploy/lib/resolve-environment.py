#!/usr/bin/env python3

"""Resolve and validate an authorized deployment target."""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "environment", choices=("test", "uat")
    )
    parser.add_argument("prefix")

    args = parser.parse_args()

    environment = args.environment

    path = ROOT / "ci/config/targets" / (
        environment + ".json"
    )

    require(
        path.is_file() and not path.is_symlink(),
        "Invalid environment descriptor"
    )

    data = json.loads(path.read_text())

    require(
        data.get("schema_version") == 1,
        "Unsupported target schema"
    )

    require(
        data.get("environment") == environment,
        "Environment mismatch"
    )

    require(
        data.get("deployment_enabled") is True,
        "Deployment target is disabled"
    )

    require(
        data.get("region") == "us-east-1",
        "Unexpected AWS region"
    )

    require(
        data.get("artifact_bucket")
        == "eftabankingnvddatavdc",
        "Unexpected artifact bucket"
    )

    instance = data.get("instance_id")

    require(
        isinstance(instance, str)
        and re.fullmatch(r"i-[a-f0-9]{17}", instance),
        "Invalid target instance"
    )

    test_instance = "i-0ded4009e54c9c1cd"

    if environment == "test":
        require(
            instance == test_instance,
            "Unexpected TEST instance"
        )
    else:
        require(
            instance != test_instance,
            "UAT cannot target TEST"
        )

    require(
        data.get("spring_profile") == environment,
        "Spring profile mismatch"
    )

    require(
        data.get("keycloak_realm")
        == f"bank-{environment}",
        "Keycloak realm mismatch"
    )

    match = re.fullmatch(
        r"jenkins-artifacts/banking-app/"
        r"(test/)?releases/"
        r"([a-f0-9]{40})/build-([0-9]+)",
        args.prefix
    )

    require(match is not None, "Invalid release prefix")

    legacy = match.group(1) is not None

    if legacy:
        require(
            environment == "test"
            and data.get("allow_legacy_releases") is True,
            "Legacy release prohibited for target"
        )

    print(
        data["region"],
        data["artifact_bucket"],
        instance,
        sep="\t"
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(
            f"TARGET_VALIDATION_FAILED: {exc}",
            file=sys.stderr
        )
        sys.exit(1)
