#!/usr/bin/env python3

"""Validate TEST and UAT deployment configuration contracts."""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "ci/config/environments"


def read_env(path):
    values = {}

    for line in path.read_text().splitlines():
        line = line.strip()

        if not line or line.startswith("#"):
            continue

        key, value = line.split("=", 1)

        if key in values:
            raise ValueError(f"Duplicate configuration key: {key}")

        values[key] = value

    return values


class EnvironmentConfigurationTest(unittest.TestCase):

    def test_environment_profiles(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                values = read_env(
                    CONFIG / environment / "funds.env.example"
                )

                self.assertEqual(
                    values["SPRING_PROFILES_ACTIVE"],
                    environment,
                )

    def test_identity_isolation(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                directory = CONFIG / environment

                values = read_env(directory / "funds.env.example")

                frontend = json.loads(
                    (directory / "runtime-config.json").read_text()
                )

                expected_issuer = (
                    frontend["keycloak"]["url"].rstrip("/")
                    + "/realms/"
                    + frontend["keycloak"]["realm"]
                )

                self.assertEqual(frontend["environment"], environment)

                self.assertEqual(
                    frontend["keycloak"]["realm"],
                    f"bank-{environment}",
                )

                self.assertEqual(
                    values["FUNDS_JWT_ISSUER_URI"],
                    expected_issuer,
                )

    def test_database_isolation(self):
        test = read_env(CONFIG / "test/funds.env.example")
        uat = read_env(CONFIG / "uat/funds.env.example")

        self.assertNotEqual(
            test["FUNDS_DB_URL"],
            uat["FUNDS_DB_URL"],
        )

        self.assertIn(
            "__UAT_DB_HOST__",
            uat["FUNDS_DB_URL"],
        )

    def test_runtime_database_privileges(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                values = read_env(
                    CONFIG / environment / "funds.env.example"
                )

                self.assertEqual(values["FUNDS_DB_USER"], "FUNDS_APP")
                self.assertEqual(values["FUNDS_DB_SCHEMA"], "FUNDS_OWNER")

                self.assertNotEqual(
                    values["FUNDS_DB_USER"],
                    values["FUNDS_DB_SCHEMA"],
                )

    def test_no_embedded_credentials(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                values = read_env(
                    CONFIG / environment / "funds.env.example"
                )

                self.assertEqual(
                    values["FUNDS_DB_PASSWORD"],
                    "__INJECT_SECURELY__",
                )

                self.assertNotIn(
                    "FUNDS_MIGRATION_DB_PASSWORD",
                    values,
                )

    def test_safe_startup_defaults(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                values = read_env(
                    CONFIG / environment / "funds.env.example"
                )

                self.assertEqual(values["FLYWAY_ENABLED"], "false")
                self.assertEqual(values["FUNDS_JOBS_ENABLED"], "false")

                self.assertEqual(
                    values["FUNDS_OUTBOX_PUBLISHER_ENABLED"],
                    "false",
                )

    def test_frontend_security(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                frontend = json.loads(
                    (
                        CONFIG / environment / "runtime-config.json"
                    ).read_text()
                )

                self.assertEqual(frontend["apiUrl"], "/api/v1")
                self.assertEqual(frontend["authMode"], "keycloak")
                self.assertIs(frontend["useMocks"], False)

    def test_kafka_configuration(self):
        for environment in ("test", "uat"):
            with self.subTest(environment=environment):
                values = read_env(
                    CONFIG / environment / "funds.env.example"
                )

                self.assertEqual(
                    values["FUNDS_KAFKA_BOOTSTRAP_SERVERS"],
                    "127.0.0.1:9092",
                )

                self.assertEqual(
                    values["FUNDS_OUTBOX_TOPIC"],
                    "funds.transfer.events",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
