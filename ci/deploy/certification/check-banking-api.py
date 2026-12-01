#!/usr/bin/env python3

"""Live banking API certification. TEST environment only."""

import json
import re
import time
import uuid
import urllib.request
import urllib.error

from decimal import Decimal
from datetime import datetime, timezone


API = "http://127.0.0.1:8080/api/v1"

ISSUER = (
    "http://auth.eftbank.internal:8180/realms/bank-test"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def observation(details):
    return {
        "observed_utc": datetime.now(timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "details": details
    }


class NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(self, *args, **kwargs):
        return None


class BankingAPI:

    def __init__(self, token):

        require(
            isinstance(token, str)
            and bool(re.fullmatch(
                r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
                token
            )),
            "Invalid access token format"
        )

        self.token = token

        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            NoRedirect()
        )

    def request(
        self,
        path,
        method="GET",
        body=None,
        key=None,
        authenticated=True
    ):

        headers = {"Accept": "application/json"}

        if authenticated:
            headers["Authorization"] = "Bearer " + self.token

        if key:
            headers["Idempotency-Key"] = key

        data = None

        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")

        request = urllib.request.Request(
            API + path,
            data=data,
            headers=headers,
            method=method
        )

        try:

            with self.opener.open(
                request, timeout=30
            ) as response:

                require(
                    response.headers.get_content_type()
                    == "application/json",
                    "Unexpected API content type"
                )

                raw = response.read(2 * 1024 * 1024 + 1)

                require(
                    len(raw) <= 2 * 1024 * 1024,
                    "API response exceeds limit"
                )

                return (
                    response.status,
                    json.loads(raw),
                    {
                        k.lower(): v
                        for k, v in response.headers.items()
                    }
                )

        except urllib.error.HTTPError as error:

            # Do not expose response bodies or credentials.
            status = error.code
            error.close()

            return status, None, {}

    def authenticate(self):

        status, _, _ = self.request(
            "/accounts",
            authenticated=False
        )

        require(status == 401,
                "Unauthenticated access was not rejected")

        status, accounts, _ = self.request("/accounts")

        require(status == 200,
                "Authenticated account request failed")

        require(
            isinstance(accounts, dict)
            and isinstance(accounts.get("accounts"), list),
            "Invalid account response"
        )

        return observation({
            "unauthenticated_status": 401,
            "authenticated_status": 200,
            "access_token_accepted": True
        }), accounts["accounts"]

    def verify_accounts(self, accounts, source, destination):

        require(source != destination,
                "Identical account numbers")

        require(
            all(
                re.fullmatch(r"[A-Za-z0-9_-]{1,32}", account)
                for account in (source, destination)
            ),
            "Invalid account number"
        )

        identifiers = [
            row["accountId"] for row in accounts
        ]

        require(
            len(identifiers) == len(set(identifiers)),
            "Duplicate account identifiers"
        )

        require(
            {source, destination}.issubset(identifiers),
            "Required TEST accounts not returned"
        )

        return observation({
            "account_count": len(accounts),
            "source_account_verified": True,
            "destination_account_verified": True
        })

    def balance(self, account):

        require(
            bool(re.fullmatch(r"[A-Za-z0-9_-]{1,32}", account)),
            "Invalid account identifier"
        )

        status, result, _ = self.request(
            f"/accounts/{account}/balance"
        )

        require(status == 200, "Balance request failed")
        require(result["accountId"] == account,
                "Balance account mismatch")
        require(result["currency"] == "USD",
                "Unexpected account currency")

        for field in ("availableBalance", "ledgerBalance"):

            value = Decimal(result[field])

            require(
                value.is_finite() and value >= 0,
                "Invalid account balance"
            )

        return result

    def validate_transfer(self, result, body, transfer_id=None):

        require(isinstance(result, dict),
                "Invalid transfer response")

        identifier = str(uuid.UUID(result["transferId"]))

        if transfer_id is not None:
            require(identifier == transfer_id,
                    "Transfer identity mismatch")

        for field in (
            "sourceAccountId",
            "destinationAccountId",
            "currency"
        ):

            require(
                result[field] == body[field],
                f"Transfer {field} mismatch"
            )

        require(
            Decimal(result["amount"]) == Decimal(body["amount"]),
            "Transfer amount mismatch"
        )

        return identifier

    def execute_transfer(self, body, key):

        require(str(uuid.UUID(key)) == key,
                "Invalid idempotency key")

        require(
            body["currency"] == "USD"
            and Decimal(body["amount"]) == Decimal("1.00"),
            "Certification permits only USD 1.00"
        )

        require(
            body["sourceAccountId"]
            != body["destinationAccountId"],
            "Identical transfer accounts"
        )

        require(
            body["reference"] == "certification-" + key,
            "Transfer reference mismatch"
        )

        status, first, headers = self.request(
            "/transfers", "POST", body, key
        )

        require(status == 201, "Transfer creation failed")

        transfer_id = self.validate_transfer(first, body)

        require(
            headers.get("location")
            == "/api/v1/transfers/" + transfer_id,
            "Transfer location mismatch"
        )

        status, replay, headers = self.request(
            "/transfers", "POST", body, key
        )

        require(status == 201, "Idempotent replay failed")

        self.validate_transfer(replay, body, transfer_id)

        require(
            headers.get("idempotent-replayed", "").lower()
            == "true",
            "Idempotent replay header missing"
        )

        deadline = time.monotonic() + 60

        while time.monotonic() < deadline:

            status, result, _ = self.request(
                "/transfers/" + transfer_id
            )

            require(status == 200,
                    "Transfer retrieval failed")

            self.validate_transfer(
                result, body, transfer_id
            )

            if result["status"] == "COMPLETED":

                return observation({
                    "transfer_id": transfer_id,
                    "reference": body["reference"],
                    "amount": body["amount"],
                    "currency": body["currency"],
                    "status": "COMPLETED",
                    "idempotent_replay_verified": True
                })

            require(
                result["status"] in {
                    "RECEIVED",
                    "VALIDATING",
                    "PROCESSING"
                },
                "Unexpected transfer state"
            )

            time.sleep(2)

        raise TimeoutError("Transfer completion timed out")
