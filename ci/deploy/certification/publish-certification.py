#!/usr/bin/env python3
"""Prepare and publish verified certification evidence.

Python 3.9 compatible.

Validation is the default operation.
Live TEST publication requires explicit authorization
and a dedicated IAM execution identity.
Partial publication can be resumed without overwriting objects.
"""

import argparse
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile

from pathlib import Path


BUCKET = "eftabankingnvddatavdc"
REGION = "us-east-1"

HERE = Path(__file__).resolve().parent

spec = importlib.util.spec_from_file_location(
    "evidence_engine",
    HERE / "verify-evidence.py"
)

engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def copy_regular(source, destination, maximum):

    source = Path(source)
    destination = Path(destination)

    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

    with os.fdopen(os.open(source, flags), "rb") as handle:

        metadata = os.fstat(handle.fileno())

        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError(f"Unsafe source file: {source}")

        if not 0 < metadata.st_size <= maximum:
            raise ValueError(f"Invalid source size: {source}")

        raw = handle.read(maximum + 1)

        if not 0 < len(raw) <= maximum:
            raise ValueError(f"Invalid staged size: {source}")

    with destination.open("xb") as output:
        output.write(raw)

    destination.chmod(0o600)


def prepare(evidence, manifest, reports,
            environment, prefix, staging):

    staging = Path(staging)

    if (
        not staging.is_dir()
        or staging.is_symlink()
        or staging.stat().st_uid != os.getuid()
        or stat.S_IMODE(staging.stat().st_mode) != 0o700
        or any(staging.iterdir())
    ):
        raise ValueError("Staging directory must be private and empty")

    if environment not in ("test", "uat"):
        raise ValueError("Unsupported environment")

    staged_evidence = staging / "certification.json"
    staged_manifest = staging / "manifest.json"
    staged_reports = staging / "evidence"

    staged_reports.mkdir(mode=0o700)

    copy_regular(
        evidence, staged_evidence, 2 * 1024 * 1024
    )

    copy_regular(
        manifest, staged_manifest, 2 * 1024 * 1024
    )

    reports = Path(reports)

    if not reports.is_dir() or reports.is_symlink():
        raise ValueError("Invalid reports directory")

    for check_id in engine.validator.REQUIRED_CHECKS:

        filename = f"{check_id}.json"

        copy_regular(
            reports / filename,
            staged_reports / filename,
            engine.MAX_EVIDENCE_SIZE
        )

    result = engine.verify_evidence(
        staged_evidence,
        staged_manifest,
        environment,
        prefix,
        staged_reports
    )

    destination = (
        "jenkins-artifacts/banking-app/certifications/"
        f"{environment}/{result['git_commit']}/"
        f"build-{result['build_number']}/"
        f"{result['certification_id']}"
    )

    uploads = []

    for check_id in engine.validator.REQUIRED_CHECKS:

        filename = f"{check_id}.json"

        uploads.append((
            staged_reports / filename,
            f"{destination}/evidence/{filename}"
        ))

    # Publish the certification record last.
    uploads.append((
        staged_evidence,
        f"{destination}/certification.json"
    ))

    return result, uploads


def put_object(path, key):

    subprocess.run(
        [
            "aws", "s3api", "put-object",
            "--region", REGION,
            "--bucket", BUCKET,
            "--key", key,
            "--body", str(path),
            "--if-none-match", "*",
            "--server-side-encryption", "AES256",
            "--content-type", "application/json",
            "--no-cli-pager"
        ],
        check=True,
        stdout=subprocess.DEVNULL
    )


def publish(uploads, writer):

    # Called only by the future trusted certification workflow.
    # Stop immediately on any failed upload.

    for path, key in uploads:
        writer(path, key)




def list_published_objects(prefix):
    """Discover objects within the exact certification prefix."""

    result = subprocess.check_output(
        [
            "aws", "s3api", "list-objects-v2",
            "--region", REGION,
            "--bucket", BUCKET,
            "--prefix", prefix + "/",
            "--output", "json",
            "--no-cli-pager"
        ],
        text=True,
        timeout=120
    )

    response = json.loads(result)

    return {
        item["Key"]
        for item in response.get("Contents", [])
    }


def verify_published_object(path, key, staging):
    """Read back an object and require exact byte equality."""

    with tempfile.TemporaryDirectory(
        prefix="readback-", dir=str(staging)
    ) as temporary:

        downloaded = Path(temporary) / "object"

        subprocess.run(
            [
                "aws", "s3api", "get-object",
                "--region", REGION,
                "--bucket", BUCKET,
                "--key", key,
                str(downloaded),
                "--no-cli-pager"
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            timeout=60
        )

        if downloaded.stat().st_size != path.stat().st_size:
            raise ValueError(
                f"Published evidence size mismatch: {key}"
            )

        if downloaded.read_bytes() != path.read_bytes():
            raise ValueError(
                f"Published evidence content mismatch: {key}"
            )


def publish_resumable(
    uploads,
    staging,
    writer=put_object,
    inventory_reader=list_published_objects,
    verifier=verify_published_object
):
    """Resume write-once publication without replacing objects.

    Existing objects must match the validated staged evidence.
    The certification record is published only after all
    mandatory evidence objects have been verified.
    """

    if not uploads:
        raise ValueError("Empty publication inventory")

    expected = {key: path for path, key in uploads}

    if len(expected) != len(uploads):
        raise ValueError("Duplicate publication keys")

    final_key = uploads[-1][1]

    if not final_key.endswith("/certification.json"):
        raise ValueError("Certification record must be last")

    prefix = final_key.rsplit("/", 1)[0]

    required = {
        f"{prefix}/evidence/{check_id}.json"
        for check_id in engine.validator.REQUIRED_CHECKS
    }

    required.add(final_key)

    if set(expected) != required:
        raise ValueError("Invalid publication inventory")

    existing = inventory_reader(prefix)

    if existing - required:
        raise ValueError("Unexpected published objects")

    if final_key in existing and existing != required:
        raise ValueError(
            "Published certification has incomplete evidence"
        )

    # Verify every existing object before writing anything.
    for key in sorted(existing):
        verifier(expected[key], key, staging)

    # Upload only missing objects in the original order.
    for path, key in uploads:

        if key in existing:
            print(f"SKIPPED_VERIFIED_OBJECT: {key}")
            continue

        # The writer retains the conditional write-once policy.
        writer(path, key)

        # Verify immediately before proceeding.
        verifier(path, key, staging)

        print(f"PUBLISHED_AND_VERIFIED: {key}")

    if inventory_reader(prefix) != required:
        raise ValueError("Final publication inventory mismatch")

    # Verify all objects again before declaring success.
    for path, key in uploads:
        verifier(path, key, staging)

    print(f"PUBLICATION_OBJECTS_VERIFIED: {len(required)}")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--evidence", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--environment",
                        choices=["test", "uat"], required=True)
    parser.add_argument("--prefix", required=True)

    parser.add_argument(
        "--publish", action="store_true"
    )

    args = parser.parse_args()

    try:

        with tempfile.TemporaryDirectory(
            prefix="banking-certification-"
        ) as staging:

            result, uploads = prepare(
                args.evidence,
                args.manifest,
                args.evidence_dir,
                args.environment,
                args.prefix,
                staging
            )

            print(json.dumps(result, indent=2))

            for _, key in uploads:
                print(f"PLANNED_UPLOAD: {key}")

            print("CERTIFICATION_PUBLICATION_PLAN_VALIDATED")
            if not args.publish:
                print("LIVE_PUBLICATION_DISABLED")
                return 0

            if args.environment != "test":
                raise ValueError(
                    "Live publication enabled only for TEST"
                )

            caller = json.loads(subprocess.check_output(
                ["aws", "sts", "get-caller-identity",
                 "--output", "json"],
                text=True,
                timeout=30
            ))

            if not caller["Arn"].startswith(
                "arn:aws:sts::866317130608:"
                "assumed-role/BankingTestCertifierRole/"
            ):
                raise ValueError(
                    "Dedicated TEST certifier role required"
                )

            authoritative = Path(staging) / "authoritative.json"

            subprocess.run(
                ["aws", "s3api", "get-object",
                 "--region", REGION,
                 "--bucket", BUCKET,
                 "--key", args.prefix + "/manifest.json",
                 str(authoritative)],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=60
            )

            if authoritative.read_bytes() != (
                Path(staging) / "manifest.json"
            ).read_bytes():
                raise ValueError(
                    "Authoritative S3 manifest mismatch"
                )

            publish_resumable(uploads, Path(staging))

            print("CERTIFICATION_PUBLICATION_SUCCESS")

    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:

        print(
            f"CERTIFICATION_PUBLICATION_REJECTED: {exc}",
            file=sys.stderr
        )

        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
