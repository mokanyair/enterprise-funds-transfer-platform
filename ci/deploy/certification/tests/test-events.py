#!/usr/bin/env python3

import importlib.util
import unittest
import uuid
import json
import copy

from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "reconcile-events.py"
)

SPEC = importlib.util.spec_from_file_location(
    "events", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class EventTests(unittest.TestCase):

    def setUp(self):

        self.transfer_id = str(uuid.uuid4())
        self.event_id = str(uuid.uuid4())
        self.topic = "funds.transfer.events"

        self.payload = {
            "transferId": self.transfer_id,
            "eventId": self.event_id,
            "eventType": "TEST_EVENT",
            "status": "COMPLETED",
            "amount": "1.00",
            "currency": "USD"
        }

        self.outbox = [{
            "event_id": self.event_id.replace("-", "").upper(),
            "event_type": "TEST_EVENT",
            "status": "PUBLISHED",
            "attempts": "1",
            "published_at": "2026-12-01T12:00:00Z",
            "payload": json.dumps(self.payload)
        }]

        self.events = [{
            "topic": self.topic,
            "partition": 0,
            "offset": 100,
            "key": self.transfer_id,
            "event_id": self.event_id,
            "event_type": "TEST_EVENT",
            "payload": copy.deepcopy(self.payload)
        }]

    def verify(self):

        return MODULE.reconcile(
            self.outbox,
            self.events,
            self.transfer_id,
            self.topic
        )

    def reject(self):

        with self.assertRaises(ValueError):
            self.verify()

    def test_valid_event(self):
        self.assertEqual(
            self.verify()["unique_kafka_events"], 1
        )

    def test_missing_outbox(self):
        self.outbox.clear()
        self.reject()

    def test_missing_kafka_event(self):
        self.events.clear()
        self.reject()

    def test_pending_outbox(self):
        self.outbox[0]["status"] = "PENDING"
        self.reject()

    def test_failed_outbox(self):
        self.outbox[0]["status"] = "FAILED"
        self.reject()

    def test_missing_publication_timestamp(self):
        self.outbox[0]["published_at"] = None
        self.reject()

    def test_invalid_attempts(self):
        self.outbox[0]["attempts"] = "0"
        self.reject()

    def test_wrong_event_id(self):
        self.events[0]["event_id"] = str(uuid.uuid4())
        self.reject()

    def test_wrong_transfer_key(self):
        self.events[0]["key"] = str(uuid.uuid4())
        self.reject()

    def test_wrong_event_type(self):
        self.events[0]["event_type"] = "OTHER"
        self.reject()

    def test_wrong_topic(self):
        self.events[0]["topic"] = "other.topic"
        self.reject()

    def test_modified_payload(self):
        self.events[0]["payload"]["amount"] = "100.00"
        self.reject()

    def test_invalid_partition(self):
        self.events[0]["partition"] = -1
        self.reject()

    def test_invalid_offset(self):
        self.events[0]["offset"] = -1
        self.reject()

    def test_valid_duplicate_delivery(self):

        duplicate = copy.deepcopy(self.events[0])
        duplicate["offset"] = 101

        self.events.append(duplicate)

        self.assertEqual(
            self.verify()["observed_duplicate_deliveries"], 1
        )

    def test_corrupted_duplicate_delivery(self):

        duplicate = copy.deepcopy(self.events[0])
        duplicate["offset"] = 101
        duplicate["payload"]["amount"] = "2.00"

        self.events.append(duplicate)

        self.reject()

    def test_duplicate_outbox_identity(self):
        self.outbox.append(self.outbox[0].copy())
        self.reject()

    def test_missing_completed_event(self):

        self.payload["status"] = "PROCESSING"

        self.outbox[0]["payload"] = json.dumps(self.payload)

        self.events[0]["payload"] = copy.deepcopy(self.payload)

        self.reject()


if __name__ == "__main__":
    unittest.main(verbosity=2)
