#!/usr/bin/env python3

"""Controlled TEST certification orchestration."""

import importlib.util
import tempfile
import os

from pathlib import Path


BASE = Path(__file__).resolve().parent

APP_DIR = Path("/opt/funds-transfer")
FRONTEND_ROOT = Path("/var/www/novabank")

JOURNAL_DIR = (
    APP_DIR / "deployment-state" / "certification-journal"
)


def load(name, filename):

    spec = importlib.util.spec_from_file_location(
        name, BASE / filename
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


ACTIVE = load("active", "verify-active-release.py")
INFRA = load("infrastructure", "check-infrastructure.py")
RUNTIME = load("runtime", "verify-runtime.py")
PROBES = load("probes", "execute-probes.py")
BANKING = load("banking", "run-banking-checks.py")
JOURNAL = load("journal", "transaction-journal.py")
VALIDATOR = load("validator", "validate-certification.py")
QUALITY = load("quality", "verify-quality-evidence.py")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def observation(details):
    return INFRA.observation(details)


def validate_observation(report):

    require(
        isinstance(report, dict)
        and set(report) == {"observed_utc", "details"},
        "Invalid certification observation"
    )

    require(
        isinstance(report["details"], dict)
        and bool(report["details"]),
        "Missing certification observation details"
    )

    VALIDATOR.parse_timestamp(report["observed_utc"])


def run(
    prefix,
    token,
    source,
    destination,
    allowed_accounts,
    quality_verifier,
    evidence_writer,
    authorize_transfer=False
):

    require(
        os.geteuid() == 0,
        "Trusted root execution required"
    )

    require(
        authorize_transfer is True,
        "Explicit TEST transfer authorization required"
    )

    require(
        callable(quality_verifier),
        "Trusted Jenkins quality verifier required"
    )

    require(
        callable(evidence_writer),
        "Trusted evidence writer required"
    )

    require(
        isinstance(allowed_accounts, (set, frozenset))
        and (source, destination) in allowed_accounts,
        "Unauthorized certification account pair"
    )

    ACTIVE.retrieval.validate_prefix(prefix)

    reports = {}

    with ACTIVE.locking.certification_lock(
        APP_DIR / "deployment-state"
    ):

        with tempfile.TemporaryDirectory(
            prefix="certification-authoritative-"
        ) as temporary:

            authoritative = Path(temporary)

            # Retrieve and validate the immutable S3 release.

            ACTIVE.retrieval.download(prefix, authoritative)

            identity = ACTIVE.retrieval.validate_release(
                prefix, authoritative
            )

            active = ACTIVE.verify_active(
                identity,
                authoritative,
                APP_DIR,
                FRONTEND_ROOT
            )

            reports["TC01"] = observation({
                "git_commit": identity["git_commit"],
                "build_number": identity["build_number"],
                "manifest_sha256": identity["manifest_sha256"],
                "artifacts_verified": identity["artifacts_verified"],
                "local_manifest_verified":
                    active["local_manifest_verified"]
            })

            # Validate Jenkins evidence before any transfer.

            reports["TC14"] = QUALITY.verify(
                identity, authoritative
            )

            validate_observation(reports["TC14"])

            # Infrastructure and application readiness.

            INFRA.readiness_gate("test")

            reports["TC04"] = INFRA.check_application()

            process = reports["TC04"]["details"]["process"]

            runtime_before = RUNTIME.snapshot(
                process,
                identity["backend_sha256"]
            )

            reports["TC02"] = observation({
                "backend_sha256": identity["backend_sha256"],
                "active_backend_verified":
                    active["active_backend_verified"],
                "runtime": runtime_before
            })

            reports["TC03"] = observation({
                "frontend_sha256": identity["frontend_sha256"],
                "active_frontend_verified":
                    active["active_frontend_verified"],
                "frontend_inventory_verified":
                    active["frontend_inventory_verified"],
                "frontend_inventory_sha256":
                    active["frontend_inventory_sha256"]
            })

            reports["TC13"] = INFRA.check_frontend("test")

            # Execute Oracle, API, Kafka and banking checks.

            with PROBES.probe_session(
                process["pid"],
                APP_DIR / "app.jar"
            ) as executor:

                RUNTIME.verify_unchanged(
                    runtime_before,
                    RUNTIME.snapshot(
                        INFRA.process_identity(),
                        identity["backend_sha256"]
                    )
                )

                banking_reports = BANKING.run(
                    executor=executor,
                    token=token,
                    release=prefix,
                    source=source,
                    destination=destination,
                    journal_directory=JOURNAL_DIR,
                    authorize_transfer=True,
                    allowed_accounts=allowed_accounts
                )

            expected_banking = {
                f"TC{number:02d}"
                for number in range(5, 13)
            }

            require(
                set(banking_reports) == expected_banking,
                "Incomplete banking certification results"
            )

            reports.update(banking_reports)

            # Verify the release and running process again.

            final_active = ACTIVE.verify_active(
                identity,
                authoritative,
                APP_DIR,
                FRONTEND_ROOT
            )

            require(
                final_active == active,
                "Active release changed during certification"
            )

            final_health = INFRA.check_application()

            runtime_after = RUNTIME.snapshot(
                final_health["details"]["process"],
                identity["backend_sha256"]
            )

            RUNTIME.verify_unchanged(
                runtime_before, runtime_after
            )

            reports["TC02"]["details"][
                "runtime_unchanged"
            ] = True

            reports["TC04"]["details"][
                "final_readiness"
            ] = "UP"

            final_frontend = INFRA.check_frontend("test")

            require(
                final_frontend["details"]
                == reports["TC13"]["details"],
                "Frontend configuration changed"
            )

            # Require all 14 mandatory checks.

            require(
                set(reports) == set(VALIDATOR.REQUIRED_CHECKS),
                "Incomplete mandatory certification checks"
            )

            for report in reports.values():
                validate_observation(report)

            journal = JOURNAL.TransactionJournal(JOURNAL_DIR)

            require(
                journal.read()["state"] == "RECONCILED",
                "Banking transaction reconciliation incomplete"
            )

            # Persist and independently validate evidence.
            # The writer must raise on any failure.

            result = evidence_writer(
                identity,
                authoritative,
                reports
            )

            # Do not archive the transaction until the trusted
            # evidence writer has completed successfully.

            journal.archive()

            return result
