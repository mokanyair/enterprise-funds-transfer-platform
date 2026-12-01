#!/usr/bin/env python3

"""Integrated TEST banking certification checks."""

import base64
import importlib.util
import json
import time
import uuid

from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone


BASE = Path(__file__).resolve().parent


def load(name, filename):

    spec = importlib.util.spec_from_file_location(
        name, BASE / filename
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


API = load("banking_api", "check-banking-api.py")
BALANCES = load("balances", "reconcile-transfer.py")
EVENTS = load("events", "reconcile-events.py")
JOURNAL = load("journal", "transaction-journal.py")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def observation(details):

    return {
        "observed_utc": datetime.now(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "details": details
    }


def token_claims(token):

    # Claims are used only after the application has accepted
    # and cryptographically validated the access token.

    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)

    claims = json.loads(
        base64.urlsafe_b64decode(payload)
    )

    require(
        claims.get("iss") == API.ISSUER,
        "Unexpected token issuer"
    )

    require(
        claims.get("azp") == "banking-web",
        "Unexpected Keycloak client"
    )

    require(
        type(claims.get("exp")) is int
        and claims["exp"] > time.time() + 120,
        "Access token has insufficient remaining lifetime"
    )

    require(
        isinstance(claims.get("sub"), str)
        and bool(claims["sub"]),
        "Token subject missing"
    )

    return claims


def verify_api_balance(api, account, database):

    result = api.balance(account)

    require(
        Decimal(result["availableBalance"])
        == Decimal(database["available_balance"]),
        "API and Oracle available balances differ"
    )

    require(
        Decimal(result["ledgerBalance"])
        == Decimal(database["ledger_balance"]),
        "API and Oracle ledger balances differ"
    )


def run(
    executor,
    token,
    release,
    source,
    destination,
    journal_directory,
    authorize_transfer=False,
    allowed_accounts=None
):

    require(
        authorize_transfer is True,
        "Explicit TEST transfer authorization required"
    )

    require(
        source.startswith("TESTUSD")
        and destination.startswith("TESTUSD")
        and source != destination,
        "Dedicated TEST accounts required"
    )

    require(
        isinstance(allowed_accounts, (set, frozenset))
        and (source, destination) in allowed_accounts,
        "Account pair is not authorized for certification"
    )

    journal = JOURNAL.TransactionJournal(journal_directory)

    require(
        not journal.path.exists()
        and not journal.path.is_symlink(),
        "Unresolved certification transaction exists"
    )

    reports = {}

    def oracle(operation, *arguments):

        return executor.execute(
            "OracleProbe", operation, *arguments
        )

    def kafka(operation, *arguments):

        return executor.execute(
            "KafkaProbe", operation, *arguments
        )

    # TC05: Authenticated Oracle connectivity.

    identity = oracle("identity")

    require(
        identity == [{
            "session_user": "FUNDS_APP",
            "current_schema": "FUNDS_OWNER",
            "container_name": "FREEPDB1"
        }],
        "Unexpected Oracle session identity"
    )

    reports["TC05"] = observation(identity[0])

    # TC06: Real authenticated API access.

    api = API.BankingAPI(token)

    reports["TC06"], accounts = api.authenticate()

    claims = token_claims(token)

    customer = oracle("customer", claims["sub"])

    require(
        len(customer) == 1
        and customer[0]["role"] == "CUSTOMER"
        and customer[0]["status"] == "ACTIVE"
        and bool(customer[0]["customer_id"]),
        "Invalid certification customer identity"
    )

    reports["TC06"]["details"].update({
        "issuer_verified": True,
        "client_verified": True,
        "active_customer_verified": True
    })

    # TC07: Actual Kafka protocol metadata.

    metadata = kafka("metadata")

    require(
        metadata["broker_count"] > 0
        and bool(metadata["partitions"]),
        "Kafka metadata unavailable"
    )

    reports["TC07"] = observation(metadata)

    # TC08: Account ownership and retrieval.

    reports["TC08"] = api.verify_accounts(
        accounts, source, destination
    )

    before = oracle("accounts", source, destination)

    require(len(before) == 2, "Expected two TEST accounts")

    initial = {
        row["account_number"]: row for row in before
    }

    require(
        set(initial) == {source, destination},
        "Unexpected Oracle accounts"
    )

    for row in before:

        require(
            row["customer_id"] == customer[0]["customer_id"],
            "Account ownership mismatch"
        )

        require(
            row["status"] == "ACTIVE"
            and row["currency"] == "USD",
            "Invalid certification account"
        )

        require(
            Decimal(row["available_balance"])
            == Decimal(row["ledger_balance"]),
            "Initial balances inconsistent"
        )

        verify_api_balance(
            api, row["account_number"], row
        )

    require(
        Decimal(initial[source]["available_balance"])
        >= Decimal("1.00"),
        "Insufficient TEST account balance"
    )

    reports["TC08"]["details"]["ownership_verified"] = True

    # Capture Kafka offsets before creating the transfer.

    offsets = kafka("offsets")

    require(bool(offsets), "Kafka offsets unavailable")

    # Persist transaction identity before any POST request.

    record = journal.begin(release, source, destination)

    key = record["idempotency_key"]

    body = {
        "sourceAccountId": source,
        "destinationAccountId": destination,
        "amount": record["amount"],
        "currency": record["currency"],
        "reference": record["reference"]
    }

    existing = oracle(
        "reference-count", record["reference"]
    )

    require(
        len(existing) == 1
        and int(existing[0]["transfer_count"]) == 0,
        "Transfer reference already exists"
    )

    journal.update(
        "SUBMISSION_STARTED",
        initial_balances=before,
        kafka_starting_offsets=offsets
    )

    # TC09: Execute transfer and idempotent replay.
    # Any exception leaves the journal unresolved.

    reports["TC09"] = api.execute_transfer(body, key)

    transfer_id = reports["TC09"]["details"]["transfer_id"]

    journal.update(
        "TRANSFER_COMPLETED",
        transfer_id=transfer_id
    )

    # Independently validate the Oracle transfer record.

    transfers = oracle("transfer", transfer_id)

    require(len(transfers) == 1, "Oracle transfer missing")

    transfer = transfers[0]

    require(
        str(uuid.UUID(transfer["transfer_id"])) == transfer_id
        and transfer["source_account"] == source
        and transfer["destination_account"] == destination
        and transfer["status"] == "COMPLETED"
        and transfer["currency"] == "USD"
        and transfer["reference"] == record["reference"]
        and Decimal(transfer["amount"]) == Decimal("1.00")
        and transfer["created_by_user_id"] == customer[0]["user_id"],
        "Oracle transfer record mismatch"
    )

    count = oracle("reference-count", record["reference"])

    require(
        len(count) == 1
        and int(count[0]["transfer_count"]) == 1,
        "Duplicate transfer detected"
    )

    reports["TC09"]["details"].update({
        "oracle_transfer_verified": True,
        "matching_transfer_count": 1
    })

    # TC10 and TC11: Balance and ledger reconciliation.

    after = oracle("accounts", source, destination)
    ledger = oracle("ledger", transfer_id)

    reconciliation = BALANCES.reconcile(
        before, after, ledger,
        source, destination, "1.00"
    )

    for row in after:

        verify_api_balance(
            api, row["account_number"], row
        )

    reports["TC10"] = observation({
        "transfer_id": transfer_id,
        "source_debit": reconciliation["source_debit"],
        "destination_credit":
            reconciliation["destination_credit"],
        "source_version_increment": 1,
        "destination_version_increment": 1,
        "api_oracle_balances_match": True
    })

    reports["TC11"] = observation({
        "transfer_id": transfer_id,
        "ledger_entries": reconciliation["ledger_entries"],
        "net_ledger_movement":
            reconciliation["net_ledger_movement"],
        "ledger_accounts_verified": True,
        "ledger_amounts_verified": True,
        "ledger_balances_verified": True
    })

    # TC12: Wait for Oracle outbox publication.

    deadline = time.monotonic() + 90

    while True:

        outbox = oracle("outbox", transfer_id)

        require(
            not any(
                row["status"] == "FAILED" for row in outbox
            ),
            "Outbox publication failed"
        )

        if outbox and all(
            row["status"] == "PUBLISHED" for row in outbox
        ):
            break

        require(
            time.monotonic() < deadline,
            "Outbox publication timed out"
        )

        time.sleep(2)

    expected_ids = [
        str(uuid.UUID(row["event_id"]))
        for row in outbox
    ]

    received = kafka(
        "consume",
        transfer_id,
        json.dumps(offsets),
        json.dumps(expected_ids)
    )

    event_evidence = EVENTS.reconcile(
        outbox,
        received,
        transfer_id,
        metadata["topic"]
    )

    for event in received:

        partition = str(event["partition"])

        require(
            partition in offsets
            and event["offset"] >= offsets[partition],
            "Kafka event predates certification transaction"
        )

        payload = event["payload"]

        require(
            payload["sourceAccountId"] == source
            and payload["destinationAccountId"] == destination
            and payload["currency"] == "USD"
            and Decimal(payload["amount"]) == Decimal("1.00"),
            "Kafka banking payload mismatch"
        )

    reports["TC12"] = observation(event_evidence)

    journal.update("RECONCILED")

    # The outer certification runner must persist evidence
    # and revalidate the release before archiving the journal.

    return reports
