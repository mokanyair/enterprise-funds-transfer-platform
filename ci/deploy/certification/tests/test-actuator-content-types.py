#!/usr/bin/env python3

import importlib.util
import io
import unittest

from email.message import Message
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location(
    "infrastructure", BASE / "check-infrastructure.py"
)

infrastructure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(infrastructure)


class Response(io.BytesIO):

    def __init__(self, content_type):

        super().__init__(b'{"status":"UP"}')

        self.status = 200
        self.headers = Message()
        self.headers["Content-Type"] = content_type


class ContentTypeTests(unittest.TestCase):

    def verify_type(self, content_type):

        with patch.object(
            infrastructure.urllib.request,
            "build_opener"
        ) as opener:

            opener.return_value.open.return_value = Response(
                content_type
            )

            return infrastructure.get_json(
                infrastructure.BACKEND + "/actuator/health"
            )

    def test_standard_json(self):

        result, _ = self.verify_type("application/json")
        self.assertEqual(result["status"], "UP")

    def test_actuator_v2(self):

        result, _ = self.verify_type(
            "application/vnd.spring-boot.actuator.v2+json"
        )

        self.assertEqual(result["status"], "UP")

    def test_actuator_v3(self):

        result, _ = self.verify_type(
            "application/vnd.spring-boot.actuator.v3+json"
        )

        self.assertEqual(result["status"], "UP")

    def test_json_charset(self):

        result, _ = self.verify_type(
            "application/json; charset=UTF-8"
        )

        self.assertEqual(result["status"], "UP")

    def test_html_rejected(self):

        with self.assertRaises(ValueError):
            self.verify_type("text/html")

    def test_arbitrary_content_type_rejected(self):

        with self.assertRaises(ValueError):
            self.verify_type("application/octet-stream")


if __name__ == "__main__":
    unittest.main(verbosity=2)
