#!/usr/bin/env python3

"""Reconcile Oracle outbox records with consumed Kafka events."""

import json
import uuid
import hashlib


def require(condition, message):
    if not condition:
        raise ValueError(message)


def reconcile(outbox, events, transfer_id, topic):

    transfer_id = str(uuid.UUID(transfer_id))

    require(bool(outbox), "No Oracle outbox records")
    require(bool(events), "No Kafka events received")

    expected = {}

    for row in outbox:

        event_id = str(uuid.UUID(row["event_id"]))

        require(
            event_id not in expected,
            "Duplicate Oracle event identifier"
        )

        require(
            row["status"] == "PUBLISHED",
            "Oracle event not published"
        )

        require(
            int(row["attempts"]) >= 1,
            "Invalid publication attempts"
        )

        require(
            bool(row["published_at"]),
            "Missing publication timestamp"
        )

        payload = json.loads(row["payload"])

        require(
            payload["transferId"] == transfer_id,
            "Oracle payload transfer mismatch"
        )

        require(
            payload["eventId"] == event_id,
            "Oracle payload event identity mismatch"
        )

        require(
            payload["eventType"] == row["event_type"],
            "Oracle payload event type mismatch"
        )

        expected[event_id] = {
            "event_type": row["event_type"],
            "payload": payload
        }

    require(
        any(
            item["payload"].get("status") == "COMPLETED"
            for item in expected.values()
        ),
        "Completed transfer event missing"
    )

    received = set()
    evidence = []

    for event in events:

        event_id = event["event_id"]

        require(
            event_id in expected,
            "Unexpected Kafka event"
        )

        require(
            event["topic"] == topic,
            "Kafka topic mismatch"
        )

        require(
            event["key"] == transfer_id,
            "Kafka message key mismatch"
        )

        require(
            event["event_type"]
            == expected[event_id]["event_type"],
            "Kafka event type mismatch"
        )

        require(
            event["payload"] == expected[event_id]["payload"],
            "Kafka and Oracle payload mismatch"
        )

        require(
            type(event["partition"]) is int
            and event["partition"] >= 0,
            "Invalid Kafka partition"
        )

        require(
            type(event["offset"]) is int
            and event["offset"] >= 0,
            "Invalid Kafka offset"
        )

        payload_bytes = json.dumps(
            event["payload"],
            sort_keys=True,
            separators=(",", ":")
        ).encode("utf-8")

        evidence.append({
            "event_id": event_id,
            "event_type": event["event_type"],
            "partition": event["partition"],
            "offset": event["offset"],
            "canonical_payload_sha256":
                hashlib.sha256(payload_bytes).hexdigest()
        })

        received.add(event_id)

    require(
        received == set(expected),
        "Not all Oracle events received from Kafka"
    )

    return {
        "transfer_id": transfer_id,
        "topic": topic,
        "oracle_events": len(expected),
        "unique_kafka_events": len(received),
        "observed_kafka_records": len(events),
        "observed_duplicate_deliveries":
            len(events) - len(received),
        "events": evidence
    }
