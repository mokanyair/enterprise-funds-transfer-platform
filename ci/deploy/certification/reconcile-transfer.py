#!/usr/bin/env python3

"""Independent banking transaction reconciliation."""

from decimal import Decimal


def require(condition, message):
    if not condition:
        raise ValueError(message)


def money(value):
    result = Decimal(str(value))
    require(result.is_finite(), "Invalid monetary value")
    return result


def reconcile(before, after, ledger, source, destination, amount):

    amount = money(amount)

    require(amount > 0, "Invalid transfer amount")
    require(source != destination, "Identical transfer accounts")

    expected_accounts = {source, destination}

    require(len(before) == 2, "Invalid initial account count")
    require(len(after) == 2, "Invalid final account count")

    initial = {row["account_number"]: row for row in before}
    final = {row["account_number"]: row for row in after}

    require(
        set(initial) == expected_accounts,
        "Initial account identity mismatch"
    )

    require(
        set(final) == expected_accounts,
        "Final account identity mismatch"
    )

    for account, movement in (
        (source, -amount),
        (destination, amount)
    ):

        old = initial[account]
        new = final[account]

        for row in (old, new):

            require(row["currency"] == "USD", "Currency mismatch")
            require(row["status"] == "ACTIVE", "Account inactive")

            require(
                money(row["available_balance"])
                == money(row["ledger_balance"]),
                "Available and ledger balances differ"
            )

        require(
            old["account_id"] == new["account_id"],
            "Internal account identity changed"
        )

        for field in ("available_balance", "ledger_balance"):

            require(
                money(new[field]) - money(old[field]) == movement,
                f"Incorrect {field} movement for {account}"
            )

        require(
            int(new["version"]) == int(old["version"]) + 1,
            f"Unexpected balance version change for {account}"
        )

    require(len(ledger) == 2, "Expected exactly two ledger entries")

    entries = {row["side"]: row for row in ledger}

    require(
        set(entries) == {"DEBIT", "CREDIT"},
        "Incorrect ledger sides"
    )

    require(
        len({row["entry_id"] for row in ledger}) == 2,
        "Duplicate ledger entry identity"
    )

    require(
        len({row["entry_position"] for row in ledger}) == 2,
        "Duplicate ledger entry position"
    )

    for side, account in (
        ("DEBIT", source),
        ("CREDIT", destination)
    ):

        entry = entries[side]

        require(
            entry["account_number"] == account,
            f"Incorrect {side} account"
        )

        require(
            money(entry["amount"]) == amount,
            f"Incorrect {side} amount"
        )

        require(
            money(entry["balance_after"])
            == money(final[account]["ledger_balance"]),
            f"Incorrect {side} balance after posting"
        )

    net = (
        money(entries["CREDIT"]["amount"])
        - money(entries["DEBIT"]["amount"])
    )

    require(net == 0, "Unbalanced ledger")

    return {
        "currency": "USD",
        "amount": str(amount),
        "source_debit": str(amount),
        "destination_credit": str(amount),
        "source_version_increment": 1,
        "destination_version_increment": 1,
        "ledger_entries": 2,
        "net_ledger_movement": str(net)
    }
