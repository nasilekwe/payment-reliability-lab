"""Clean-room, integer-cent payment projection. No real gateways."""
import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders(
 id TEXT PRIMARY KEY, provider TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
 currency TEXT NOT NULL, provider_ref TEXT, state TEXT NOT NULL DEFAULT 'open',
 revision INTEGER NOT NULL DEFAULT 0, UNIQUE(provider,provider_ref));
CREATE TABLE IF NOT EXISTS bookings(order_id TEXT PRIMARY KEY REFERENCES orders(id));
CREATE TABLE IF NOT EXISTS inbox(
 provider TEXT NOT NULL, event_id TEXT NOT NULL, digest TEXT NOT NULL,
 outcome TEXT NOT NULL, PRIMARY KEY(provider,event_id));
CREATE TABLE IF NOT EXISTS audit(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL,
 event_id TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL);
"""
RANK = {"pending": "open", "captured": "confirmed", "declined": "declined", "refunded": "refunded"}
ALLOWED = {
    "open": {"pending", "captured", "declined", "refunded"},
    "confirmed": {"captured", "refunded"},
    "declined": {"declined"},
    "refunded": {"refunded"},
}

@dataclass(frozen=True)
class Event:
    provider: str
    event_id: str
    order_id: str
    provider_ref: str
    amount: int
    currency: str
    revision: int
    status: str

@dataclass(frozen=True)
class Snapshot:
    provider: str
    order_id: str
    provider_ref: str
    amount: int
    currency: str
    status: str

class Store:
    def __init__(self, path: Path):
        self.path = path
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=5, factory=ClosingConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def create_order(self, order_id, provider, amount, currency="BRL"):
        with self.connect() as conn:
            conn.execute("INSERT INTO orders(id,provider,amount,currency) VALUES (?,?,?,?)",
                         (order_id, provider, amount, currency))

    def apply(self, event: Event, *, inject_rollback=False):
        """Projection, booking, inbox and audit share a single transaction."""
        if not all(isinstance(v, str) and v for v in (
            event.provider, event.event_id, event.order_id, event.provider_ref, event.currency, event.status
        )) or type(event.amount) is not int or event.amount < 1 or type(event.revision) is not int or event.revision < 1:
            raise ValueError("invalid normalized event")
        digest = hashlib.sha256(json.dumps(asdict(event), sort_keys=True).encode()).hexdigest()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute("SELECT digest FROM inbox WHERE provider=? AND event_id=?",
                                 (event.provider, event.event_id)).fetchone()
            if prior:
                if prior["digest"] == digest:
                    return "duplicate"
                self.audit(conn, event, "conflict", "event ID has a different payload")
                return "conflict"
            row = conn.execute("SELECT * FROM orders WHERE id=?", (event.order_id,)).fetchone()
            owner = conn.execute("SELECT id FROM orders WHERE provider=? AND provider_ref=?",
                                 (event.provider, event.provider_ref)).fetchone()
            outcome = "applied"
            detail = event.status
            if not row:
                outcome, detail = "review", "unknown order"
            elif (event.provider, event.amount, event.currency) != (row["provider"], row["amount"], row["currency"]):
                outcome, detail = "review", "provider, amount, or currency mismatch"
            elif (row["provider_ref"] and row["provider_ref"] != event.provider_ref) or (owner and owner["id"] != event.order_id):
                outcome, detail = "review", "provider reference mismatch"
            elif event.revision < row["revision"]:
                outcome, detail = "stale", "older provider revision"
            elif event.revision == row["revision"]:
                if RANK.get(event.status) == row["state"]:
                    outcome, detail = "duplicate_revision", "equivalent state at same revision"
                else:
                    outcome, detail = "review", "different state at same revision"
            elif event.status not in ALLOWED[row["state"]]:
                outcome, detail = "review", "unrecognized status or disallowed transition"
            else:
                conn.execute("UPDATE orders SET state=?,revision=?,provider_ref=? WHERE id=?",
                             (RANK[event.status], event.revision, event.provider_ref, event.order_id))
                if event.status == "captured":
                    conn.execute("INSERT OR IGNORE INTO bookings(order_id) VALUES (?)", (event.order_id,))
                if event.status == "refunded":
                    conn.execute("DELETE FROM bookings WHERE order_id=?", (event.order_id,))
            if inject_rollback:
                raise RuntimeError("synthetic crash before commit")
            conn.execute("INSERT INTO inbox VALUES (?,?,?,?)",
                         (event.provider, event.event_id, digest, outcome))
            self.audit(conn, event, outcome, detail)
            return outcome

    @staticmethod
    def audit(conn, event, outcome, detail):
        conn.execute("INSERT INTO audit(order_id,event_id,outcome,detail) VALUES (?,?,?,?)",
                     (event.order_id,event.event_id,outcome,detail))

    def report(self, snapshots=()):
        """Read-only comparison. Provider snapshots never change local state."""
        with self.connect() as conn:
            conn.execute("BEGIN")
            orders = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id")]
            bookings = [r[0] for r in conn.execute("SELECT order_id FROM bookings ORDER BY order_id")]
            audit = [dict(r) for r in conn.execute("SELECT * FROM audit ORDER BY seq")]
        local = {r["id"]: r for r in orders}
        findings, seen = [], set()
        def finding(order_id, code):
            findings.append({"order_id": order_id, "code": code})
        for s in sorted(snapshots, key=lambda s:(s.order_id,s.provider,s.provider_ref)):
            key = (s.order_id,s.provider)
            if key in seen:
                finding(s.order_id, "duplicate_snapshot_row")
                continue
            seen.add(key)
            o = local.get(s.order_id)
            if not o:
                finding(s.order_id, "unknown_provider_order")
                continue
            if (s.provider,s.amount,s.currency) != (o["provider"],o["amount"],o["currency"]):
                finding(s.order_id, "provider_terms_mismatch")
                continue
            if o["provider_ref"] and o["provider_ref"] != s.provider_ref:
                finding(s.order_id, "provider_reference_mismatch")
                continue
            if RANK.get(s.status) != o["state"]:
                finding(s.order_id,"provider_state_mismatch")
        for o in orders:
            if o["state"] != "open" and (o["id"],o["provider"]) not in seen:
                finding(o["id"],"missing_provider_snapshot")
            if (o["id"] in bookings) != (o["state"] == "confirmed"):
                finding(o["id"], "booking_projection_mismatch")
        return {"orders":orders,"bookings":bookings,"audit":audit,"findings":findings}


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


class MockProvider:
    """In-memory gateway double. A stable key represents one logical capture."""
    def __init__(self, name):
        self.name = name
        self.captures = {}

    def capture(self, key, order_id, amount, currency="BRL", lose_ack=False):
        prior = self.captures.get(key)
        if prior:
            if (order_id, amount, currency) != (prior.order_id, prior.amount, prior.currency):
                raise ValueError("capture key reused for different terms")
            return prior
        ref = f"{self.name}-{len(self.captures)+1}"
        event = Event(self.name, f"{ref}-capture", order_id, ref, amount, currency, 2, "captured")
        self.captures[key] = event
        if lose_ack:
            raise TimeoutError("synthetic acknowledged-at-provider, response lost")
        return event

    def snapshots(self):
        return [Snapshot(e.provider,e.order_id,e.provider_ref,e.amount,e.currency,e.status)
                for e in self.captures.values()]
