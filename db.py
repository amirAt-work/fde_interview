import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "swiftship.db"

def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # lets you access columns by name: row["order_id"]
    return conn

def init_db() -> None:
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                customer_tier TEXT NOT NULL,          -- 'Enterprise' or 'Standard'
                carrier TEXT NOT NULL,
                status TEXT NOT NULL,                 -- 'Active', 'Cancelled', etc.
                promised_date TEXT NOT NULL,          -- ISO-8601 UTC string
                contracted_rate_cents INTEGER NOT NULL,
                order_value_cents INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tracking_events (
                event_id TEXT PRIMARY KEY,            -- enforces webhook idempotency
                order_id TEXT NOT NULL,
                status TEXT NOT NULL,
                event_timestamp TEXT NOT NULL,        -- ISO-8601 UTC string
                carrier TEXT,
                raw_payload TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS invoices (
                invoice_id TEXT PRIMARY KEY,          -- enforces invoice idempotency
                order_id TEXT NOT NULL,
                carrier TEXT NOT NULL,
                billed_amount_cents INTEGER NOT NULL,
                original_currency TEXT NOT NULL,
                usd_amount_cents INTEGER NOT NULL,
                invoice_date TEXT NOT NULL,           -- ISO-8601 date
                raw_payload TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS quarantine (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_system TEXT NOT NULL,          -- 'erp', 'tracking', 'billing'
                record_hash TEXT UNIQUE NOT NULL,     -- stops duplicate quarantine rows on re-run
                raw_payload TEXT NOT NULL,
                error_reason TEXT NOT NULL,
                quarantined_at TEXT NOT NULL,
                replayed INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS exceptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exception_key TEXT UNIQUE NOT NULL,   -- e.g. 'SLA_BREACH:ORD-1001'
                exception_type TEXT NOT NULL,
                order_id TEXT NOT NULL,
                carrier TEXT,
                customer_tier TEXT,
                dollar_impact_cents INTEGER NOT NULL,
                summary TEXT NOT NULL,
                details_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open'
            );
        """)

if __name__ == "__main__":
    init_db()
    print(f"Initialized database at {DB_PATH}")
