import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch

from fastapi.testclient import TestClient

from marico.data import Dataset
from marico.delivery import DistributorRejected, LEASE_SECONDS, SimulatedDistributor, claim, finish
from marico.engine import Engine
from marico.interpret import local_turn
from marico.store import RuleViolation, Store
from marico.web import create_app


WORKBOOK = Path(__file__).resolve().parents[1] / "Marico_Synthetic_Data.xlsx"


class DeliveryFaultTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "fault.sqlite3"
        self.data = Dataset(WORKBOOK)
        self.store = Store(self.path, self.data)
        engine = Engine(self.data, self.store)
        call = engine.dial("R003", "text", "15:00")
        engine.answer(call)
        for index, text in enumerate(("yes", "yes", "15 P001 and 10 P006", "read back")):
            engine.turn(call, text, local_turn(text, call.phase, self.data.products), f"fixture-{index}")
        engine.playback(call, call.offer["generation"])
        record = self.store.confirm(call.id, call.retailer, call.offer, self.data.products)
        self.order_id = record["external_order_ref"]
        self.held_stock = {"P001": 119, "P006": 3}
        self.initial_stock = {"P001": 134, "P006": 13}
        self.now = 100

    def outcome(self):
        return self.store.order(self.order_id)

    def check_stock(self, expected):
        actual = self.store.balances("D001")
        self.assertEqual({sku: actual[sku] for sku in expected}, expected)

    def count(self, table):
        with self.store.connection() as db:
            return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_delayed_ack_is_hidden_until_reconciled(self):
        receiver = SimulatedDistributor(self.store, "delayed")
        self.assertEqual(self.outcome()["integration_status"], "captured")
        self.store.deliver_pending(receiver, now=self.now)
        self.assertEqual(self.outcome()["integration_status"], "submitted")
        self.assertEqual(self.outcome()["integration_reason"], "ACK_PENDING")
        self.assertIsNone(self.outcome()["receipt"])
        self.assertEqual(self.count("distributor_receipts"), 1)
        for offset in (0.5, 1, 2.5):
            self.store.deliver_pending(receiver, now=self.now + offset)
        self.assertEqual(self.outcome()["delivery_attempts"], 2)
        self.assertIsNone(self.outcome()["receipt"])
        self.store.deliver_pending(receiver, now=self.now + 3)
        self.assertEqual(self.outcome()["integration_status"], "acknowledged")
        self.assertIsNone(self.outcome()["integration_reason"])
        self.check_stock(self.held_stock)

    def test_lost_ack_is_reconciled_without_resending_after_restart(self):
        receiver = SimulatedDistributor(self.store, "lost_response")
        self.store.deliver_pending(receiver, now=self.now)
        self.assertEqual(self.outcome()["integration_reason"], "RESPONSE_LOST")
        self.assertIsNone(self.outcome()["receipt"])
        self.store = Store(self.path, self.data)
        receiver = SimulatedDistributor(self.store)
        with patch.object(receiver, "submit", side_effect=AssertionError("unexpected duplicate send")):
            self.store.deliver_pending(receiver, now=self.now + 1)
        self.assertEqual(self.outcome()["integration_status"], "acknowledged")
        self.assertEqual(self.count("distributor_receipts"), 1)
        self.assertEqual(self.count("stock_movements"), 2)
        self.check_stock(self.held_stock)

    def test_worker_crash_after_receiver_commit_is_reclaimed(self):
        receiver = SimulatedDistributor(self.store)
        original = claim(self.store, self.now)
        self.assertIsNone(claim(self.store, self.now + LEASE_SECONDS - 1))
        receiver.submit(original.order_id, original.payload, self.now)
        self.store = Store(self.path, self.data)
        receiver = SimulatedDistributor(self.store)
        with patch.object(receiver, "submit", side_effect=AssertionError("unexpected duplicate send")):
            self.store.deliver_pending(receiver, now=self.now + LEASE_SECONDS)
        finish(self.store, original, self.now + LEASE_SECONDS + 1, reason="LATE_WORKER_RESULT")
        self.assertEqual(self.outcome()["integration_status"], "acknowledged")
        self.assertIsNone(self.outcome()["integration_reason"])
        self.assertEqual(self.count("distributor_receipts"), 1)

    def test_same_reference_accepts_duplicates_but_rejects_changed_payload(self):
        receiver = SimulatedDistributor(self.store)
        attempt = claim(self.store, self.now)
        with ThreadPoolExecutor(2) as executor:
            receipts = list(executor.map(lambda _: receiver.submit(attempt.order_id, attempt.payload, self.now), range(2)))
        self.assertEqual(receipts[0], receipts[1])
        self.assertEqual(self.count("distributor_receipts"), 1)
        with self.assertRaisesRegex(RuleViolation, "Conflicting distributor submission"):
            receiver.submit(attempt.order_id, "{}", self.now)
        self.check_stock(self.held_stock)

    def test_stock_rejection_releases_exactly_once_and_opens_followup(self):
        rejecting = SimulatedDistributor(self.store, "reject_stock")
        self.store.deliver_pending(rejecting, now=self.now)
        self.store.deliver_pending(rejecting, now=self.now + 1)
        self.assertEqual(self.outcome()["integration_status"], "needs_review")
        self.assertEqual(self.outcome()["integration_reason"], "STOCK_REJECTED")
        self.assertEqual(self.count("stock_releases"), 2)
        self.assertEqual(self.count("distributor_receipts"), 0)
        self.assertEqual(self.count("followups"), 1)
        self.check_stock(self.initial_stock)

    def test_permanent_sku_rejection_survives_lost_sender_and_profile_change(self):
        rejecting = SimulatedDistributor(self.store, "reject_sku")
        attempt = claim(self.store, self.now)
        with self.assertRaisesRegex(DistributorRejected, "SKU_REJECTED"):
            rejecting.submit(attempt.order_id, attempt.payload, self.now)
        self.store = Store(self.path, self.data)
        normal = SimulatedDistributor(self.store)
        self.store.deliver_pending(normal, now=self.now + LEASE_SECONDS)
        self.assertEqual(self.outcome()["integration_status"], "needs_review")
        self.assertEqual(self.outcome()["integration_reason"], "SKU_REJECTED")
        self.assertEqual(self.count("distributor_rejections"), 1)
        self.assertEqual(self.count("distributor_receipts"), 0)
        self.check_stock(self.initial_stock)

    def test_retry_exhaustion_holds_stock_for_manual_reconciliation(self):
        receiver = SimulatedDistributor(self.store, "unavailable")
        for offset in (0, 0.5, 1, 3, 7, 20):
            self.store.deliver_pending(receiver, now=self.now + offset)
        self.assertEqual(self.outcome()["delivery_attempts"], 4)
        self.assertEqual(self.outcome()["integration_status"], "needs_review")
        self.assertEqual(self.outcome()["integration_reason"], "DISTRIBUTOR_UNAVAILABLE")
        self.assertEqual(self.count("followups"), 1)
        self.assertEqual(self.count("stock_releases"), 0)
        self.check_stock(self.held_stock)

    def test_api_worker_and_activity_show_distributor_rejection(self):
        with TestClient(create_app(self.path, WORKBOOK, distributor_profile="reject_stock")) as client:
            self.assertEqual(client.get("/health/live").json(), {"status": "alive"})
            ready = client.get("/health/ready").json()
            self.assertEqual((ready["status"], ready["distributor_profile"]), ("ready", "reject_stock"))
            deadline = monotonic() + 3
            while True:
                record = client.get(f"/api/orders/{self.order_id}").json()
                if record["integration_status"] == "needs_review" or monotonic() >= deadline:
                    break
                sleep(0.05)
            self.assertEqual(record["confirmation_status"], "confirmed")
            self.assertEqual(record["integration_status"], "needs_review")
            self.assertIsNone(record["receipt"])
            activity = client.get("/api/activity").json()
            self.assertEqual(activity["orders"][0]["integration_reason"], "STOCK_REJECTED")
            self.assertEqual([task["type"] for task in activity["followups"]], ["distributor_review"])


if __name__ == "__main__":
    unittest.main()
