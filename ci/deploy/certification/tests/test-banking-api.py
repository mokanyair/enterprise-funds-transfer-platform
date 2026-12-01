#!/usr/bin/env python3

import importlib.util
import unittest
import uuid

from pathlib import Path
from unittest.mock import patch

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "check-banking-api.py"
)

SPEC = importlib.util.spec_from_file_location(
    "banking_api", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class BankingAPITests(unittest.TestCase):

    def setUp(self):

        self.api = MODULE.BankingAPI("aaa.bbb.ccc")
        self.key = str(uuid.uuid4())
        self.transfer_id = str(uuid.uuid4())

        self.body = {
            "sourceAccountId": "TESTUSD004",
            "destinationAccountId": "TESTUSD002",
            "amount": "1.00",
            "currency": "USD",
            "reference": "certification-" + self.key
        }

        self.transfer = {
            **self.body,
            "transferId": self.transfer_id,
            "status": "COMPLETED"
        }

        self.accounts = [
            {"accountId": "TESTUSD004"},
            {"accountId": "TESTUSD002"}
        ]

    def responses(self):

        return [
            (
                201,
                self.transfer.copy(),
                {"location":
                 "/api/v1/transfers/" + self.transfer_id}
            ),
            (
                201,
                self.transfer.copy(),
                {"idempotent-replayed": "true"}
            ),
            (200, self.transfer.copy(), {})
        ]

    def test_authentication(self):

        with patch.object(
            self.api, "request",
            side_effect=[
                (401, None, {}),
                (200, {"accounts": self.accounts}, {})
            ]
        ):
            evidence, accounts = self.api.authenticate()

            self.assertEqual(accounts, self.accounts)
            self.assertTrue(
                evidence["details"]["access_token_accepted"]
            )

    def test_anonymous_access_rejected(self):

        with patch.object(
            self.api, "request",
            return_value=(200, {}, {})
        ):
            with self.assertRaises(ValueError):
                self.api.authenticate()

    def test_invalid_token_rejected(self):

        with patch.object(
            self.api, "request",
            side_effect=[
                (401, None, {}),
                (401, None, {})
            ]
        ):
            with self.assertRaises(ValueError):
                self.api.authenticate()

    def test_account_retrieval(self):

        result = self.api.verify_accounts(
            self.accounts, "TESTUSD004", "TESTUSD002"
        )

        self.assertEqual(
            result["details"]["account_count"], 2
        )

    def test_missing_account(self):

        with self.assertRaises(ValueError):

            self.api.verify_accounts(
                self.accounts[:1],
                "TESTUSD004", "TESTUSD002"
            )

    def test_duplicate_account(self):

        with self.assertRaises(ValueError):

            self.api.verify_accounts(
                self.accounts + self.accounts[:1],
                "TESTUSD004", "TESTUSD002"
            )

    def test_successful_transfer(self):

        with patch.object(
            self.api, "request",
            side_effect=self.responses()
        ):

            result = self.api.execute_transfer(
                self.body, self.key
            )

            self.assertEqual(
                result["details"]["status"], "COMPLETED"
            )

    def test_duplicate_transfer_identity(self):

        responses = self.responses()

        responses[1][1]["transferId"] = str(uuid.uuid4())

        with patch.object(
            self.api, "request",
            side_effect=responses
        ):
            with self.assertRaises(ValueError):
                self.api.execute_transfer(
                    self.body, self.key
                )

    def test_missing_replay_header(self):

        responses = self.responses()
        responses[1][2].clear()

        with patch.object(
            self.api, "request",
            side_effect=responses
        ):
            with self.assertRaises(ValueError):
                self.api.execute_transfer(
                    self.body, self.key
                )

    def test_transfer_rejected(self):

        responses = self.responses()
        responses[2][1]["status"] = "REJECTED"

        with patch.object(
            self.api, "request",
            side_effect=responses
        ):
            with self.assertRaises(ValueError):
                self.api.execute_transfer(
                    self.body, self.key
                )

    def test_incorrect_transfer_amount(self):

        responses = self.responses()
        responses[0][1]["amount"] = "2.00"

        with patch.object(
            self.api, "request",
            side_effect=responses
        ):
            with self.assertRaises(ValueError):
                self.api.execute_transfer(
                    self.body, self.key
                )

    def test_unsafe_amount_rejected(self):

        self.body["amount"] = "100.00"

        with patch.object(self.api, "request") as request:

            with self.assertRaises(ValueError):
                self.api.execute_transfer(
                    self.body, self.key
                )

            request.assert_not_called()

    def test_invalid_reference(self):

        self.body["reference"] = "untracked-transfer"

        with self.assertRaises(ValueError):
            self.api.execute_transfer(
                self.body, self.key
            )

    def test_creation_failure(self):

        with patch.object(
            self.api, "request",
            return_value=(500, None, {})
        ):
            with self.assertRaises(ValueError):
                self.api.execute_transfer(
                    self.body, self.key
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
