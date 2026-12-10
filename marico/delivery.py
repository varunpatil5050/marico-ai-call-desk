"""Durable outbox sender and independent, local distributor simulator."""

from dataclasses import dataclass
from time import time

from .store import RuleViolation, identifier, utc_now


MAX_ATTEMPTS = 4
LEASE_SECONDS = 15
PROFILES = {"normal", "delayed", "lost_response", "reject_stock", "reject_sku", "unavailable"}


class TemporaryDeliveryError(Exception):
    pass


class DistributorRejected(Exception):
    pass


@dataclass(frozen=True)
class DeliveryAttempt:
    order_id: str
    payload: str
    token: str
    number: int


class SimulatedDistributor:
    def __init__(self, store, profile="normal"):
        if profile not in PROFILES:
            raise ValueError(f"Unknown distributor simulation profile: {profile}")
        self.store = store
        self.profile = profile

    def lookup(self, order_id, now):
        with self.store.connection() as db:
            receipt = db.execute("SELECT receipt, available_after FROM distributor_receipts WHERE order_id=?",
                                 (order_id,)).fetchone()
            rejection = db.execute("SELECT reason FROM distributor_rejections WHERE order_id=?", (order_id,)).fetchone()
        if rejection:
            raise DistributorRejected(rejection["reason"])
        if receipt and receipt["available_after"] > now:
            raise TemporaryDeliveryError("ACK_PENDING")
        return receipt["receipt"] if receipt else None

    def submit(self, order_id, payload, now):
        # Commit acceptance independently from the sender's outbox transaction.
        with self.store.connection(write=True) as db:
            expected = db.execute("SELECT payload, status FROM orders WHERE id=?", (order_id,)).fetchone()
            if not expected or payload != expected["payload"]:
                raise RuleViolation("Conflicting distributor submission for the same reference.")
            prior = db.execute("SELECT receipt, available_after FROM distributor_receipts WHERE order_id=?",
                               (order_id,)).fetchone()
            if prior:
                if prior["available_after"] > now:
                    raise TemporaryDeliveryError("ACK_PENDING")
                return prior["receipt"]
            already_rejected = db.execute("SELECT reason FROM distributor_rejections WHERE order_id=?",
                                         (order_id,)).fetchone()
            if already_rejected:
                raise DistributorRejected(already_rejected["reason"])
            if expected["status"] == "needs_review":
                raise RuleViolation("This delivery requires operator reconciliation.")
            if self.profile == "unavailable":
                raise TemporaryDeliveryError("DISTRIBUTOR_UNAVAILABLE")
            reason = {"reject_stock": "STOCK_REJECTED", "reject_sku": "SKU_REJECTED"}.get(self.profile)
            if reason:
                db.execute("INSERT INTO distributor_rejections VALUES (?, ?)", (order_id, reason))
            else:
                receipt = f"SIM-{order_id[:8].upper()}"
                visible_after = now + 2 if self.profile == "delayed" else now
                db.execute("""INSERT INTO distributor_receipts (order_id, receipt, created_at, available_after)
                           VALUES (?, ?, ?, ?)""", (order_id, receipt, utc_now(), visible_after))
        if reason:
            raise DistributorRejected(reason)
        if self.profile == "lost_response":
            raise TemporaryDeliveryError("RESPONSE_LOST")
        if visible_after > now:
            raise TemporaryDeliveryError("ACK_PENDING")
        return receipt


def claim(store, now):
    with store.connection(write=True) as db:
        row = db.execute("""SELECT q.order_id, q.attempts, o.payload FROM outbox AS q JOIN orders AS o ON o.id=q.order_id
                          WHERE (q.status='pending' AND q.next_attempt<=?) OR (q.status='processing' AND q.lease_until<=?)
                          ORDER BY q.created_at, q.order_id LIMIT 1""", (now, now)).fetchone()
        if row is None:
            return None
        attempt = DeliveryAttempt(row["order_id"], row["payload"], identifier(), row["attempts"] + 1)
        db.execute("""UPDATE outbox SET status='processing', attempts=?, lease_token=?, lease_until=?
                   WHERE order_id=?""", (attempt.number, attempt.token, now + LEASE_SECONDS, attempt.order_id))
        db.execute("UPDATE orders SET status='submitted' WHERE id=? AND status='captured'", (attempt.order_id,))
        return attempt


def finish(store, attempt, now, *, receipt=None, reason=None, rejected=False):
    with store.connection(write=True) as db:
        row = db.execute("""SELECT o.retailer, o.call_id FROM outbox AS q JOIN orders AS o ON o.id=q.order_id
                          WHERE q.order_id=? AND q.lease_token=? AND q.status='processing'""",
                         (attempt.order_id, attempt.token)).fetchone()
        if row is None:
            return
        review = not receipt and (rejected or attempt.number >= MAX_ATTEMPTS)
        next_attempt = now + min(2 ** (attempt.number - 1), 8) if not (receipt or review) else 0
        outbox_status = "delivered" if receipt else "needs_review" if review else "pending"
        db.execute("""UPDATE outbox SET status=?, lease_token=NULL, lease_until=0, next_attempt=?, last_error=?
                   WHERE order_id=?""", (outbox_status, next_attempt, reason, attempt.order_id))
        if receipt:
            db.execute("UPDATE orders SET status='acknowledged' WHERE id=?", (attempt.order_id,))
        elif review:
            db.execute("UPDATE orders SET status='needs_review' WHERE id=?", (attempt.order_id,))
            if rejected:
                movements = db.execute("SELECT distributor, sku, quantity FROM stock_movements WHERE order_id=?",
                                       (attempt.order_id,)).fetchall()
                for movement in movements:
                    db.execute("INSERT INTO stock_releases VALUES (?, ?, ?)",
                               (attempt.order_id, movement["sku"], movement["quantity"]))
                    db.execute("UPDATE balance SET units=units+? WHERE distributor=? AND sku=?",
                               (movement["quantity"], movement["distributor"], movement["sku"]))
            resolution = "Reservation released." if rejected else "Reservation held pending reconciliation."
            db.execute("""INSERT INTO followups (id, call_id, retailer, type, details, created_at, status)
                       VALUES (?, ?, ?, 'distributor_review', ?, ?, 'open')""",
                       (identifier(), row["call_id"], row["retailer"],
                        f"Order {attempt.order_id[:8].upper()} · {reason}. {resolution}", utc_now()))


def deliver_pending(store, distributor, *, now=None):
    """Process a bounded batch. Reconcile by reference before every send."""
    for _ in range(16):
        clock = time() if now is None else now
        attempt = claim(store, clock)
        if attempt is None:
            return
        try:
            receipt = distributor.lookup(attempt.order_id, clock)
            if receipt is None:
                if attempt.number > MAX_ATTEMPTS:
                    raise TemporaryDeliveryError("RETRY_LIMIT")
                receipt = distributor.submit(attempt.order_id, attempt.payload, clock)
        except TemporaryDeliveryError as error:
            finish(store, attempt, clock, reason=str(error))
        except DistributorRejected as error:
            finish(store, attempt, clock, reason=str(error), rejected=True)
        else:
            finish(store, attempt, clock, receipt=receipt)
