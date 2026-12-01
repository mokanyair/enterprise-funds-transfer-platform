#!/usr/bin/env python3

import importlib.util
import unittest

from pathlib import Path
from unittest.mock import patch

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "check-infrastructure.py"
)

SPEC = importlib.util.spec_from_file_location(
    "infrastructure", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class InfrastructureTests(unittest.TestCase):

    def setUp(self):
        self.process = {
            "pid": 1234,
            "invocation_id": "a" * 32
        }

    def test_readiness_success(self):
        with patch.object(
            MODULE, "run",
            return_value="DEPLOYMENT_READINESS_SUCCESS"
        ):
            MODULE.readiness_gate("test")

    def test_readiness_marker_missing(self):
        with patch.object(MODULE, "run", return_value=""):
            with self.assertRaises(ValueError):
                MODULE.readiness_gate("test")

    def test_uat_disabled(self):
        with self.assertRaises(ValueError):
            MODULE.readiness_gate("uat")

    def test_application_healthy(self):
        with patch.object(
            MODULE, "process_identity",
            return_value=self.process
        ), patch.object(
            MODULE, "get_json",
            return_value=({"status": "UP"}, {})
        ):
            result = MODULE.check_application()
            self.assertEqual(result["details"]["health"], "UP")

    def test_application_unhealthy(self):
        with patch.object(
            MODULE, "process_identity",
            return_value=self.process
        ), patch.object(
            MODULE, "get_json",
            return_value=({"status": "DOWN"}, {})
        ):
            with self.assertRaises(ValueError):
                MODULE.check_application()

    def test_application_not_ready(self):
        with patch.object(
            MODULE, "process_identity",
            return_value=self.process
        ), patch.object(
            MODULE, "get_json",
            side_effect=[
                ({"status": "UP"}, {}),
                ({"status": "DOWN"}, {})
            ]
        ):
            with self.assertRaises(ValueError):
                MODULE.check_application()

    def test_process_changed(self):
        with patch.object(
            MODULE, "process_identity",
            side_effect=[
                self.process,
                {"pid": 5678, "invocation_id": "b" * 32}
            ]
        ), patch.object(
            MODULE, "get_json",
            return_value=({"status": "UP"}, {})
        ):
            with self.assertRaises(ValueError):
                MODULE.check_application()

    def test_kafka_metadata(self):
        with patch.object(
            MODULE, "run",
            side_effect=["broker metadata", "topic metadata"]
        ):
            result = MODULE.check_kafka(
                "broker-tool", "topic-tool", "test-topic"
            )
            self.assertTrue(
                result["details"]["broker_metadata_received"]
            )

    def test_kafka_empty_metadata(self):
        with patch.object(MODULE, "run", return_value=""):
            with self.assertRaises(ValueError):
                MODULE.check_kafka(
                    "broker-tool", "topic-tool", "test-topic"
                )

    def test_kafka_missing_topic_metadata(self):
        with patch.object(
            MODULE, "run",
            side_effect=["broker metadata", ""]
        ):
            with self.assertRaises(ValueError):
                MODULE.check_kafka(
                    "broker-tool", "topic-tool", "test-topic"
                )

    def test_kafka_topic_required(self):
        with self.assertRaises(ValueError):
            MODULE.check_kafka("broker-tool", "topic-tool", "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
