import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from uuid import uuid4


class RuleViolation(Exception):
    pass


class QuoteExpired(RuleViolation):
    pass


class PriceChanged(RuleViolation):
    pass


def identifier():
    return uuid4().hex


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS dataset (digest TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS balance (
    distributor TEXT, sku TEXT, units INTEGER NOT NULL CHECK (units >= 0),
    PRIMARY KEY (distributor, sku)
);
CREATE TABLE IF NOT EXISTS calls (
    id TEXT PRIMARY KEY, retailer TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_call ON calls(retailer)
    WHERE status IN ('ringing', 'active');
CREATE TABLE IF NOT EXISTS suppressions (
    retailer TEXT PRIMARY KEY, call_id TEXT NOT NULL REFERENCES calls(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, call_id TEXT NOT NULL UNIQUE REFERENCES calls(id),
    quote_id TEXT NOT NULL UNIQUE, retailer TEXT NOT NULL, distributor TEXT NOT NULL,
    total INTEGER NOT NULL, status TEXT NOT NULL, confirmed_at TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_lines (
    order_id TEXT REFERENCES orders(id), sku TEXT, quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price > 0), PRIMARY KEY (order_id, sku)
);
CREATE TABLE IF NOT EXISTS stock_movements (
    order_id TEXT REFERENCES orders(id), distributor TEXT, sku TEXT, quantity INTEGER NOT NULL,
    units_after INTEGER CHECK (units_after >= 0),
    PRIMARY KEY (order_id, sku)
);
CREATE TABLE IF NOT EXISTS outbox (
    order_id TEXT PRIMARY KEY REFERENCES orders(id), status TEXT NOT NULL, created_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
    lease_until REAL NOT NULL DEFAULT 0, lease_token TEXT, last_error TEXT
);
CREATE TABLE IF NOT EXISTS distributor_receipts (
    order_id TEXT PRIMARY KEY REFERENCES orders(id), receipt TEXT NOT NULL, created_at TEXT NOT NULL,
    available_after REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS distributor_rejections (
    order_id TEXT PRIMARY KEY REFERENCES orders(id), reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_releases (
    order_id TEXT REFERENCES orders(id), sku TEXT, quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, sku)
);
CREATE TABLE IF NOT EXISTS followups (
    id TEXT PRIMARY KEY, call_id TEXT NOT NULL REFERENCES calls(id), retailer TEXT NOT NULL,
    type TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL, status TEXT NOT NULL,
    callback_time_ist TEXT, callback_relation TEXT, callback_start_ist TEXT, callback_end_ist TEXT,
    callback_call_id TEXT REFERENCES calls(id)
);
CREATE TABLE IF NOT EXISTS demand_gaps (
    call_id TEXT REFERENCES calls(id), sku TEXT, requested INTEGER NOT NULL,
    available INTEGER NOT NULL, selected_original INTEGER, substitute_sku TEXT,
    substitute_units INTEGER CHECK (substitute_units >= 0),
    PRIMARY KEY (call_id, sku)
);
"""


class Store:
    def __init__(self, path: Path, data):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript(SCHEMA)
        with self.connection(write=True) as db:
            if "substitute_units" not in {row["name"] for row in db.execute("PRAGMA table_info(demand_gaps)")}:
                db.execute("ALTER TABLE demand_gaps ADD COLUMN substitute_units INTEGER CHECK (substitute_units >= 0)")
            followup_fields = {row["name"] for row in db.execute("PRAGMA table_info(followups)")}
            for field in ("callback_time_ist", "callback_relation", "callback_start_ist", "callback_end_ist", "callback_call_id"):
                if field not in followup_fields:
                    reference = " REFERENCES calls(id)" if field == "callback_call_id" else ""
                    db.execute(f"ALTER TABLE followups ADD COLUMN {field} TEXT{reference}")
            delivery_fields = {
                "outbox": {"attempts": "INTEGER NOT NULL DEFAULT 0", "next_attempt": "REAL NOT NULL DEFAULT 0",
                           "lease_until": "REAL NOT NULL DEFAULT 0", "lease_token": "TEXT", "last_error": "TEXT"},
                "distributor_receipts": {"available_after": "REAL NOT NULL DEFAULT 0"},
                "stock_movements": {"units_after": "INTEGER CHECK (units_after >= 0)"},
            }
            for table, definitions in delivery_fields.items():
                existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                for field, definition in definitions.items():
                    if field not in existing:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {field} {definition}")
            revision = db.execute("SELECT digest FROM dataset").fetchone()
            if revision and revision["digest"] != data.digest:
                raise ValueError("Workbook revision changed. Start with a new MARICO_DB path.")
            if not revision:
                db.execute("INSERT INTO dataset VALUES (?)", (data.digest,))
                db.executemany("INSERT INTO balance VALUES (?, ?, ?)",
                               [(dist, sku, units) for (dist, sku), units in data.stock.items()])
            db.execute("UPDATE calls SET status='interrupted' WHERE status IN ('active', 'ringing')")

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def balances(self, distributor):
        with self.connection() as db:
            return dict(db.execute("SELECT sku, units FROM balance WHERE distributor=?", (distributor,)))

    def queue_state(self, simulated_at):
        with self.connection() as db:
            db.execute("BEGIN")
            suppressed = {row[0] for row in db.execute("SELECT retailer FROM suppressions")}
            busy = {row[0] for row in db.execute("SELECT retailer FROM calls WHERE status IN ('ringing','active')")}
            last_attempts = dict(db.execute("""SELECT retailer, MAX(created_at) FROM calls
                                               WHERE status NOT IN ('blocked','outside_window') GROUP BY retailer"""))
            callbacks = {}
            if simulated_at:
                for row in db.execute("""SELECT id, retailer, callback_end_ist FROM followups
                                         WHERE type='callback' AND status='open'
                                           AND callback_start_ist<=? AND callback_end_ist>?
                                         ORDER BY callback_end_ist, callback_start_ist, rowid""", (simulated_at, simulated_at)):
                    callbacks.setdefault(row["retailer"], (row["id"], row["callback_end_ist"]))
            return suppressed, busy, last_attempts, callbacks

    def dial(self, call_id, retailer, status, *, callback_id=None, simulated_at=None):
        with self.connection(write=True) as db:
            if db.execute("SELECT 1 FROM suppressions WHERE retailer=?", (retailer,)).fetchone():
                status = "blocked"
            if callback_id:
                callback = db.execute("""SELECT callback_start_ist, callback_end_ist FROM followups
                                        WHERE id=? AND retailer=? AND type='callback' AND status='open'""",
                                      (callback_id, retailer)).fetchone()
                if callback is None:
                    raise RuleViolation("This callback is no longer available for this retailer.")
                start, end = callback
                if status != "blocked" and (status != "ringing" or not start or not end
                                            or not simulated_at or not start <= simulated_at < end):
                    raise RuleViolation("This callback is outside its scheduled window or needs manual review.")
            try:
                db.execute("INSERT INTO calls VALUES (?, ?, ?, ?)", (call_id, retailer, status, utc_now()))
            except sqlite3.IntegrityError as error:
                raise RuleViolation("This retailer already has an open call.") from error
            if callback_id:
                db.execute("UPDATE followups SET status=?, callback_call_id=? WHERE id=?",
                           ("cancelled" if status == "blocked" else "dispatched", call_id, callback_id))
            return status

    def answer(self, call_id, retailer):
        with self.connection(write=True) as db:
            if db.execute("SELECT 1 FROM suppressions WHERE retailer=?", (retailer,)).fetchone():
                db.execute("UPDATE calls SET status='blocked' WHERE id=? AND status='ringing'", (call_id,))
                return False
            return db.execute("UPDATE calls SET status='active' WHERE id=? AND status='ringing'",
                              (call_id,)).rowcount == 1

    def close(self, call_id, status):
        with self.connection(write=True) as db:
            db.execute("UPDATE calls SET status=? WHERE id=? AND status IN ('active', 'ringing')",
                       (status, call_id))

    def suppress(self, call_id, retailer):
        with self.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO suppressions VALUES (?, ?, ?)", (retailer, call_id, utc_now()))
            db.execute("UPDATE followups SET status='cancelled' WHERE retailer=? AND type='callback' AND status='open'",
                       (retailer,))
            db.execute("UPDATE calls SET status='opted_out' WHERE id=? AND status='active'", (call_id,))

    def add_followup(self, call_id, retailer, category, details, callback_time=None, callback_relation=None, *,
                     callback_start=None, callback_end=None):
        task_id = identifier()
        with self.connection(write=True) as db:
            db.execute("""INSERT INTO followups
                       (id, call_id, retailer, type, details, created_at, status, callback_time_ist, callback_relation,
                        callback_start_ist, callback_end_ist)
                       VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?)""",
                       (task_id, call_id, retailer, category, details, utc_now(), callback_time, callback_relation,
                        callback_start, callback_end))
        return task_id

    def record_gap(self, call_id, sku, requested, available):
        with self.connection(write=True) as db:
            db.execute("""INSERT INTO demand_gaps (call_id, sku, requested, available) VALUES (?, ?, ?, ?)
                       ON CONFLICT(call_id, sku) DO UPDATE SET requested=excluded.requested,
                       available=excluded.available, selected_original=MIN(selected_original, excluded.requested)""",
                       (call_id, sku, requested, available))

    def update_gap_cart(self, call_id, sku, quantity, *, alternate_for=None, alternate_units=None):
        with self.connection(write=True) as db:
            db.execute("UPDATE demand_gaps SET selected_original=MIN(requested, ?) WHERE call_id=? AND sku=?",
                       (quantity, call_id, sku))
            if alternate_for is not None:
                db.execute("""UPDATE demand_gaps SET selected_original=COALESCE(selected_original, 0),
                           substitute_sku=?, substitute_units=? WHERE call_id=? AND sku=?""",
                           (sku, alternate_units, call_id, alternate_for))
            remaining = quantity
            allocations = db.execute("""SELECT sku, substitute_units FROM demand_gaps
                                     WHERE call_id=? AND substitute_sku=? AND substitute_units IS NOT NULL
                                     ORDER BY (sku=?) DESC, sku""", (call_id, sku, alternate_for)).fetchall()
            for row in allocations:
                units = min(remaining, row["substitute_units"])
                if units != row["substitute_units"]:
                    db.execute("UPDATE demand_gaps SET substitute_units=? WHERE call_id=? AND sku=?",
                               (units, call_id, row["sku"]))
                remaining -= units

    def gaps(self, call_id):
        with self.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM demand_gaps WHERE call_id=? ORDER BY sku", (call_id,))]

    def confirm(self, call_id, retailer, offer, products):
        with self.connection(write=True) as db:
            saved = db.execute("SELECT quote_id, payload FROM orders WHERE call_id=?", (call_id,)).fetchone()
            if saved:
                record = json.loads(saved["payload"])
                if (saved["quote_id"] != offer["id"] or record["lines"] != offer["lines"]
                        or record["order_total_paise"] != offer["total"]
                        or record["retailer_id"] != retailer["id"]
                        or record["distributor_id"] != retailer["distributor"]):
                    raise RuleViolation("This call already has a confirmed order with a different quote.")
                return record
            call = db.execute("SELECT status, retailer FROM calls WHERE id=?", (call_id,)).fetchone()
            if not call or call["status"] != "active" or call["retailer"] != retailer["id"]:
                raise RuleViolation("The call is no longer active.")
            if db.execute("SELECT 1 FROM suppressions WHERE retailer=?", (retailer["id"],)).fetchone():
                raise RuleViolation("This retailer has opted out.")
            if not offer["played"]:
                raise RuleViolation("The full read-back has not completed.")
            if monotonic() >= offer["expires_at"]:
                raise QuoteExpired("The quote expired. A new read-back is required.")
            lines = offer["lines"]
            if not lines or sum(line["quantity"] * line["billing_price_paise"] for line in lines) != offer["total"]:
                raise RuleViolation("The order must be summarized again.")
            order_id = identifier()
            dist = retailer["distributor"]
            movements = []
            for line in lines:
                sku = line["sku_id"]
                qty = line["quantity"]
                product = products[sku]
                if line["billing_price_paise"] != product["price"]:
                    raise PriceChanged("The billing price changed. A new read-back is required.")
                if qty < product["minimum"]:
                    raise RuleViolation("The minimum quantity changed. Please revise the order.")
                result = db.execute("""UPDATE balance SET units=units-?
                                    WHERE distributor=? AND sku=? AND units>=? RETURNING units""",
                                    (qty, dist, sku, qty)).fetchone()
                if result is None:
                    raise RuleViolation(f"Stock changed for {product['name']} {product['pack']}. Please revise the order.")
                movements.append((order_id, dist, sku, qty, result["units"]))
            created = utc_now()
            payload = {
                "schema_version": "1.0", "external_order_ref": order_id,
                "retailer_id": retailer["id"], "distributor_id": dist, "currency": "INR",
                "lines": lines, "order_total_paise": offer["total"], "confirmation_status": "confirmed",
                "confirmed_at": created,
            }
            db.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, 'captured', ?, ?)",
                       (order_id, call_id, offer["id"], retailer["id"], dist, offer["total"], created,
                        json.dumps(payload, ensure_ascii=False)))
            db.executemany("INSERT INTO order_lines VALUES (?, ?, ?, ?)", [
                (order_id, line["sku_id"], line["quantity"], line["billing_price_paise"]) for line in lines
            ])
            db.executemany("INSERT INTO stock_movements VALUES (?, ?, ?, ?, ?)", movements)
            db.execute("INSERT INTO outbox (order_id, status, created_at) VALUES (?, 'pending', ?)", (order_id, created))
            db.execute("UPDATE calls SET status='confirmed' WHERE id=?", (call_id,))
            return payload

    def deliver_pending(self, distributor=None, *, now=None):
        from .delivery import SimulatedDistributor, deliver_pending

        return deliver_pending(self, distributor or SimulatedDistributor(self), now=now)

    def order(self, order_id):
        with self.connection() as db:
            return self._read_order(db, order_id)

    def order_history(self, retailer=None, before=None, limit=20):
        with self.connection() as db:
            return self._order_history(db, retailer, before, limit)

    @staticmethod
    def _order_history(db, retailer=None, before=None, limit=20):
        rows = [dict(row) for row in db.execute(
            """SELECT o.rowid AS position, o.id, o.retailer, o.distributor, o.total, o.status, o.confirmed_at,
                      q.last_error AS integration_reason
               FROM orders AS o LEFT JOIN outbox AS q ON o.id=q.order_id
               WHERE (? IS NULL OR o.retailer=?) AND (? IS NULL OR o.rowid<?)
               ORDER BY o.rowid DESC LIMIT ?""",
            (retailer, retailer, before, before, limit + 1),
        )]
        page = rows[:limit]
        next_before = page[-1]["position"] if len(rows) > limit else None
        for row in page:
            del row["position"]
        return {"orders": page, "next_before": next_before}

    @staticmethod
    def _read_order(db, order_id):
        row = db.execute("""SELECT o.payload, o.status, q.attempts, q.last_error,
                         CASE WHEN o.status='acknowledged' THEN r.receipt END AS receipt
                         FROM orders AS o LEFT JOIN distributor_receipts AS r ON o.id=r.order_id
                         LEFT JOIN outbox AS q ON o.id=q.order_id WHERE o.id=?""", (order_id,)).fetchone()
        if row:
            return {**json.loads(row["payload"]), "integration_status": row["status"], "receipt": row["receipt"],
                    "delivery_attempts": row["attempts"] or 0, "integration_reason": row["last_error"]}

    def call_evidence(self, call_id, retailer_id):
        with self.connection() as db:
            db.execute("BEGIN")
            status = db.execute("SELECT status FROM calls WHERE id=?", (call_id,)).fetchone()["status"]
            linked = db.execute("SELECT id FROM orders WHERE call_id=?", (call_id,)).fetchone()
            order_id = linked["id"] if linked else None
            return {
                "status": status,
                "order": self._read_order(db, order_id) if order_id else None,
                "stock_moves": [dict(row) for row in db.execute(
                    "SELECT distributor, sku, quantity, units_after FROM stock_movements WHERE order_id=? ORDER BY sku",
                    (order_id,))],
                "followups": [dict(row) for row in db.execute(
                    """SELECT type, status, callback_time_ist, callback_relation, callback_start_ist, callback_end_ist
                       FROM followups WHERE call_id=? ORDER BY rowid""",
                    (call_id,))],
                "suppressed": bool(db.execute("SELECT 1 FROM suppressions WHERE retailer=?", (retailer_id,)).fetchone()),
                "demand_gaps": [dict(row) for row in db.execute(
                    """SELECT sku, requested, available, selected_original, substitute_sku, substitute_units
                       FROM demand_gaps WHERE call_id=? ORDER BY sku""", (call_id,))],
            }

    def activity(self):
        with self.connection() as db:
            return {
                "unanswered": [dict(row) for row in db.execute(
                    "SELECT id, retailer FROM calls WHERE status='no_answer' ORDER BY rowid DESC LIMIT 10")],
                "orders": self._order_history(db)["orders"],
                "followups": [dict(row) for row in db.execute(
                    """SELECT f.*, c.status AS callback_call_status FROM followups f
                       LEFT JOIN calls c ON c.id=f.callback_call_id
                       WHERE f.rowid IN (SELECT rowid FROM followups ORDER BY rowid DESC LIMIT 20)
                          OR (f.type='callback' AND f.status='open' AND f.callback_start_ist IS NOT NULL)
                       ORDER BY f.rowid DESC""")],
            }
