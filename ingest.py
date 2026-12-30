import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from db import get_connection, init_db

DATA_DIR = Path(__file__).parent / "data"

FX_TO_USD = {
    "USD": Decimal("1.00"),
    "EUR": Decimal("1.08"),
    "GBP": Decimal("1.27"),
}

VALID_TIERS = {"Enterprise", "Standard"}
VALID_EVENT_STATUSES = {"PickedUp", "InTransit", "Delayed", "OutForDelivery", "Delivered"}
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y", "%d-%m-%Y"]


def parse_date(raw: str) -> str:
    """Normalize mixed date strings to ISO YYYY-MM-DD."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Missing date")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Unparseable date: '{text}'")


def parse_timestamp(raw: str) -> str:
    """Normalize ISO timestamp strings to UTC ISO-8601."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("Missing timestamp")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise ValueError(f"Unparseable timestamp: '{text}'")


def parse_money_to_cents(raw: object) -> int:
    """Parse '$1,240.50', '€416.67', or 450.0 into exact positive integer cents."""
    text = str(raw if raw is not None else "").strip()
    if not text:
        raise ValueError("Missing monetary amount")
    cleaned = re.sub(r"[$€£,\s]", "", text)
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"Unparseable amount: '{text}'")
    if dec <= 0:
        raise ValueError(f"Amount must be positive: '{text}'")
    return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def to_usd_cents(raw_amount: object, currency: str) -> tuple[int, int]:
    """Return (original_cents, usd_cents) using exact Decimal math."""
    curr = (currency or "").strip().upper()
    if curr not in FX_TO_USD:
        raise ValueError(f"Unsupported currency: '{currency}'")
    orig_cents = parse_money_to_cents(raw_amount)
    usd_dec = (Decimal(orig_cents) * FX_TO_USD[curr]).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return orig_cents, int(usd_dec)


def quarantine_record(conn, source_system: str, payload: dict, reason: str) -> bool:
    """Insert a corrupt row into quarantine idempotently. Returns True if newly inserted."""
    raw_json = json.dumps(payload, sort_keys=True)
    rec_hash = hashlib.sha256(f"{source_system}:{raw_json}".encode()).hexdigest()
    now_utc = datetime.now(timezone.utc).isoformat()
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO quarantine
            (source_system, record_hash, raw_payload, error_reason, quarantined_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (source_system, rec_hash, raw_json, reason, now_utc),
    )
    return cur.rowcount == 1


def ingest_orders(conn, csv_path: Path) -> dict:
    stats = {"inserted": 0, "duplicates_skipped": 0, "quarantined": 0}
    with csv_path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                order_id = row.get("order_id", "").strip()
                customer_name = row.get("customer_name", "").strip()
                tier = row.get("customer_tier", "").strip()
                carrier = row.get("carrier", "").strip()
                status = row.get("status", "").strip()

                if not order_id:
                    raise ValueError("Missing order_id")
                if not carrier:
                    raise ValueError("Missing carrier code")
                if tier not in VALID_TIERS:
                    raise ValueError(f"Invalid customer_tier: '{tier}'")
                if not status:
                    raise ValueError("Missing order status")

                promised_date = parse_date(row.get("promised_date", ""))
                created_at = parse_timestamp(row.get("created_at", ""))
                contracted_cents = parse_money_to_cents(row.get("contracted_rate", ""))
                order_value_cents = parse_money_to_cents(row.get("order_value", ""))

                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO orders
                        (order_id, customer_name, customer_tier, carrier, status,
                         promised_date, contracted_rate_cents, order_value_cents, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id, customer_name, tier, carrier, status,
                        promised_date, contracted_cents, order_value_cents, created_at,
                    ),
                )
                if cur.rowcount == 1:
                    stats["inserted"] += 1
                else:
                    stats["duplicates_skipped"] += 1
            except ValueError as err:
                if quarantine_record(conn, "erp", dict(row), str(err)):
                    stats["quarantined"] += 1
    return stats


def ingest_tracking(conn, json_path: Path) -> dict:
    stats = {"inserted": 0, "duplicates_skipped": 0, "quarantined": 0}
    records = json.loads(json_path.read_text(encoding="utf-8"))
    for rec in records:
        try:
            event_id = str(rec.get("event_id", "")).strip()
            order_id = str(rec.get("order_id", "")).strip()
            status = str(rec.get("status", "")).strip()
            carrier = str(rec.get("carrier", "")).strip()

            if not event_id:
                raise ValueError("Missing event_id")
            if not order_id:
                raise ValueError("Missing order_id")
            if status not in VALID_EVENT_STATUSES:
                raise ValueError(f"Unknown tracking status: '{status}'")

            event_ts = parse_timestamp(rec.get("timestamp", ""))
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO tracking_events
                    (event_id, order_id, status, event_timestamp, carrier, raw_payload)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_id, order_id, status, event_ts, carrier, json.dumps(rec, sort_keys=True)),
            )
            if cur.rowcount == 1:
                stats["inserted"] += 1
            else:
                stats["duplicates_skipped"] += 1
        except ValueError as err:
            if quarantine_record(conn, "tracking", rec, str(err)):
                stats["quarantined"] += 1
    return stats


def ingest_invoices(conn, json_path: Path) -> dict:
    stats = {"inserted": 0, "duplicates_skipped": 0, "quarantined": 0}
    records = json.loads(json_path.read_text(encoding="utf-8"))
    for rec in records:
        try:
            invoice_id = str(rec.get("invoice_id", "")).strip()
            order_id = str(rec.get("order_id", "")).strip()
            carrier = str(rec.get("carrier", "")).strip()
            currency = str(rec.get("currency", "")).strip().upper()

            if not invoice_id:
                raise ValueError("Missing invoice_id")
            if not order_id:
                raise ValueError("Missing order_id")
            if not carrier:
                raise ValueError("Missing carrier")

            orig_cents, usd_cents = to_usd_cents(rec.get("amount"), currency)
            inv_date = parse_date(rec.get("invoice_date", ""))

            cur = conn.execute(
                """
                INSERT OR IGNORE INTO invoices
                    (invoice_id, order_id, carrier, billed_amount_cents,
                     original_currency, usd_amount_cents, invoice_date, raw_payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_id, order_id, carrier, orig_cents,
                    currency, usd_cents, inv_date, json.dumps(rec, sort_keys=True),
                ),
            )
            if cur.rowcount == 1:
                stats["inserted"] += 1
            else:
                stats["duplicates_skipped"] += 1
        except ValueError as err:
            if quarantine_record(conn, "billing", rec, str(err)):
                stats["quarantined"] += 1
    return stats


def run_ingestion() -> dict:
    init_db()
    with get_connection() as conn:
        results = {
            "orders": ingest_orders(conn, DATA_DIR / "erp_orders.csv"),
            "tracking": ingest_tracking(conn, DATA_DIR / "tracking_webhooks.json"),
            "invoices": ingest_invoices(conn, DATA_DIR / "billing_invoices.json"),
        }
    return results


if __name__ == "__main__":
    summary = run_ingestion()
    print(json.dumps(summary, indent=2))
