#!/usr/bin/env python3

import importlib.util
import tempfile
import unittest
import zipfile

from pathlib import Path
from unittest.mock import patch, Mock

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "execute-probes.py"
)

SPEC = importlib.util.spec_from_file_location(
    "probes", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ProbeTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.jar = self.root / "app.jar"

        self.destination = self.root / "dependencies"
        self.destination.mkdir()

        self.environment = {
            "FUNDS_DB_URL":
                "jdbc:oracle:thin:@//10.30.21.63:1521/FREEPDB1",
            "FUNDS_DB_USER": "FUNDS_APP",
            "FUNDS_DB_PASSWORD": "synthetic-test-password",
            "FUNDS_DB_SCHEMA": "FUNDS_OWNER",
            "FUNDS_KAFKA_BOOTSTRAP_SERVERS": "127.0.0.1:9092",
            "FUNDS_JWT_ISSUER_URI":
                "http://auth.eftbank.internal:8180/realms/bank-test"
        }

    def create_jar(self, missing=None, duplicate=None):

        with zipfile.ZipFile(self.jar, "w") as archive:

            for dependency in MODULE.DEPENDENCIES:

                if dependency == missing:
                    continue

                archive.writestr(
                    f"BOOT-INF/lib/{dependency}-1.0.jar",
                    b"synthetic-dependency"
                )

                if dependency == duplicate:

                    archive.writestr(
                        f"BOOT-INF/lib/{dependency}-2.0.jar",
                        b"duplicate-dependency"
                    )

            archive.writestr(
                "BOOT-INF/lib/unrelated-1.0.jar",
                b"unrelated"
            )

    def executor(self):

        executor = MODULE.ProbeExecutor.__new__(
            MODULE.ProbeExecutor
        )

        executor.java = "/usr/bin/java"
        executor.dependencies = {}
        executor.environment = self.environment

        return executor

    def test_dependency_extraction(self):

        self.create_jar()

        result = MODULE.extract_dependencies(
            self.jar, self.destination
        )

        self.assertEqual(
            set(result), set(MODULE.DEPENDENCIES)
        )

    def test_unrelated_dependency_excluded(self):

        self.create_jar()

        MODULE.extract_dependencies(
            self.jar, self.destination
        )

        self.assertFalse(
            (self.destination / "unrelated-1.0.jar").exists()
        )

    def test_missing_dependency(self):

        self.create_jar(missing="ojdbc11")

        with self.assertRaises(ValueError):

            MODULE.extract_dependencies(
                self.jar, self.destination
            )

    def test_duplicate_dependency(self):

        self.create_jar(duplicate="kafka-clients")

        with self.assertRaises(ValueError):

            MODULE.extract_dependencies(
                self.jar, self.destination
            )

    def test_invalid_jar(self):

        with self.assertRaises(ValueError):

            MODULE.extract_dependencies(
                self.jar, self.destination
            )

    def test_valid_environment(self):

        MODULE.validate_environment(self.environment)

    def test_wrong_database(self):

        self.environment["FUNDS_DB_URL"] = "wrong"

        with self.assertRaises(ValueError):

            MODULE.validate_environment(self.environment)

    def test_wrong_kafka(self):

        self.environment[
            "FUNDS_KAFKA_BOOTSTRAP_SERVERS"
        ] = "other:9092"

        with self.assertRaises(ValueError):

            MODULE.validate_environment(self.environment)

    def test_missing_password(self):

        del self.environment["FUNDS_DB_PASSWORD"]

        with self.assertRaises(ValueError):

            MODULE.validate_environment(self.environment)

    def test_unsupported_helper(self):

        with self.assertRaises(ValueError):

            self.executor().execute("Unknown", "identity")

    def test_unsupported_operation(self):

        with self.assertRaises(ValueError):

            self.executor().execute("OracleProbe", "delete")

    def test_invalid_argument_count(self):

        with self.assertRaises(ValueError):

            self.executor().execute("OracleProbe", "accounts")

    @patch.object(MODULE.subprocess, "run")
    def test_oracle_password_not_in_arguments(self, run):

        run.return_value = Mock(
            returncode=0,
            stdout="[]"
        )

        self.executor().execute("OracleProbe", "identity")

        command = run.call_args.args[0]

        self.assertNotIn(
            self.environment["FUNDS_DB_PASSWORD"],
            " ".join(command)
        )

    @patch.object(MODULE.subprocess, "run")
    def test_kafka_receives_no_database_password(self, run):

        run.return_value = Mock(
            returncode=0,
            stdout="{}"
        )

        self.executor().execute("KafkaProbe", "metadata")

        self.assertNotIn(
            "FUNDS_DB_PASSWORD",
            run.call_args.kwargs["env"]
        )

    @patch.object(MODULE.subprocess, "run")
    def test_invalid_json_rejected(self, run):

        run.return_value = Mock(
            returncode=0,
            stdout="invalid-json"
        )

        with self.assertRaises(ValueError):

            self.executor().execute("OracleProbe", "identity")

    @patch.object(MODULE.subprocess, "run")
    def test_failed_probe_rejected(self, run):

        run.return_value = Mock(
            returncode=1,
            stdout=""
        )

        with self.assertRaises(ValueError):

            self.executor().execute("OracleProbe", "identity")


if __name__ == "__main__":
    unittest.main(verbosity=2)
