#!/usr/bin/env python3

import importlib.util
import unittest

from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "reconcile-transfer.py"
)

SPEC = importlib.util.spec_from_file_location(
    "reconciliation", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ReconciliationTests(unittest.TestCase):

    def setUp(self):

        def account(number, balance, version):
            return {
                "account_number": number,
                "account_id": number + "-internal",
                "currency": "USD",
                "status": "ACTIVE",
                "available_balance": balance,
                "ledger_balance": balance,
                "version": version
            }

        self.before = [
            account("SOURCE", "100.00", 10),
            account("DESTINATION", "200.00", 20)
        ]

        self.after = [
            account("SOURCE", "99.00", 11),
            account("DESTINATION", "201.00", 21)
        ]

        self.ledger = [
            {
                "entry_id": "entry-1",
                "entry_position": "1",
                "account_number": "SOURCE",
                "side": "DEBIT",
                "amount": "1.00",
                "balance_after": "99.00"
            },
            {
                "entry_id": "entry-2",
                "entry_position": "2",
                "account_number": "DESTINATION",
                "side": "CREDIT",
                "amount": "1.00",
                "balance_after": "201.00"
            }
        ]

    def verify(self):
        return MODULE.reconcile(
            self.before,
            self.after,
            self.ledger,
            "SOURCE",
            "DESTINATION",
            "1.00"
        )

    def reject(self):
        with self.assertRaises(ValueError):
            self.verify()

    def test_valid_reconciliation(self):
        result = self.verify()
        self.assertEqual(result["ledger_entries"], 2)

    def test_incorrect_source_debit(self):
        self.after[0]["available_balance"] = "98.00"
        self.after[0]["ledger_balance"] = "98.00"
        self.reject()

    def test_incorrect_destination_credit(self):
        self.after[1]["available_balance"] = "202.00"
        self.after[1]["ledger_balance"] = "202.00"
        self.reject()

    def test_duplicate_balance_update(self):
        self.after[0]["version"] = 12
        self.reject()

    def test_missing_balance_update(self):
        self.after[1]["version"] = 20
        self.reject()

    def test_missing_ledger_entry(self):
        self.ledger.pop()
        self.reject()

    def test_duplicate_ledger_entry(self):
        self.ledger.append(self.ledger[0].copy())
        self.reject()

    def test_incorrect_ledger_side(self):
        self.ledger[1]["side"] = "DEBIT"
        self.reject()

    def test_incorrect_ledger_amount(self):
        self.ledger[1]["amount"] = "2.00"
        self.reject()

    def test_incorrect_ledger_account(self):
        self.ledger[0]["account_number"] = "OTHER"
        self.reject()

    def test_incorrect_balance_after(self):
        self.ledger[0]["balance_after"] = "98.00"
        self.reject()

    def test_balance_columns_differ(self):
        self.after[0]["ledger_balance"] = "98.00"
        self.reject()

    def test_currency_mismatch(self):
        self.after[0]["currency"] = "EUR"
        self.reject()

    def test_account_inactive(self):
        self.before[0]["status"] = "FROZEN"
        self.reject()

    def test_account_identity_changed(self):
        self.after[0]["account_id"] = "different"
        self.reject()

    def test_duplicate_entry_position(self):
        self.ledger[1]["entry_position"] = "1"
        self.reject()


if __name__ == "__main__":
    unittest.main(verbosity=2)
