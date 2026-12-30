import json
from collections import defaultdict
from datetime import datetime, timezone

from db import get_connection, init_db

# Must match seed_data.py so stalled/overdue calculations never drift across runs
AS_OF = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

SLA_PENALTY_CENTS = {
    "Enterprise": 60_000,  # $600.00
    "Standard": 20_000,    # $200.00
}
STALLED_HOURS = 48
RATE_TOLERANCE_PCT = 2     # 2% tolerance handles minor FX rounding


def fmt_usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def parse_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def run_reconciliation() -> dict:
    init_db()
    with get_connection() as conn:
        orders = {r["order_id"]: dict(r) for r in conn.execute("SELECT * FROM orders")}

        events_by_order = defaultdict(list)
        for r in conn.execute("SELECT * FROM tracking_events ORDER BY event_timestamp ASC"):
            events_by_order[r["order_id"]].append(dict(r))

        invoices_by_order = defaultdict(list)
        for r in conn.execute("SELECT * FROM invoices ORDER BY invoice_date ASC, invoice_id ASC"):
            invoices_by_order[r["order_id"]].append(dict(r))

        detected = []

        # --- 1. Evaluate every valid ERP order ---
        for oid, order in orders.items():
            evts = events_by_order.get(oid, [])
            invs = invoices_by_order.get(oid, [])
            carrier = order["carrier"]
            tier = order["customer_tier"]
            promised_deadline = datetime.fromisoformat(f"{order['promised_date']}T23:59:59+00:00")

            delivered_evts = [e for e in evts if e["status"] == "Delivered"]
            latest_evt = evts[-1] if evts else None

            # A. Conflict: Cancelled in ERP, Delivered in carrier tracking
            if order["status"] == "Cancelled" and delivered_evts:
                deliv_ts = delivered_evts[-1]["event_timestamp"]
                detected.append({
                    "exception_key": f"CONFLICT:{oid}",
                    "exception_type": "Orphan or conflict",
                    "order_id": oid,
                    "carrier": carrier,
                    "customer_tier": tier,
                    "dollar_impact_cents": order["order_value_cents"],
                    "summary": f"ERP status is Cancelled, but {carrier} marked Delivered on {deliv_ts[:10]}",
                    "details": {
                        "subtype": "Status conflict",
                        "erp_status": order["status"],
                        "delivered_at": deliv_ts,
                        "order_value_cents": order["order_value_cents"],
                    },
                })

            # B. SLA Breach (Active orders only)
            if order["status"] != "Cancelled":
                penalty = SLA_PENALTY_CENTS[tier]
                if delivered_evts:
                    deliv_dt = parse_utc(delivered_evts[-1]["event_timestamp"])
                    if deliv_dt > promised_deadline:
                        days_late = max(1, int((deliv_dt - promised_deadline).total_seconds() // 86400) + 1)
                        detected.append({
                            "exception_key": f"SLA_LATE:{oid}",
                            "exception_type": "SLA breach",
                            "order_id": oid,
                            "carrier": carrier,
                            "customer_tier": tier,
                            "dollar_impact_cents": penalty,
                            "summary": f"[{tier}] Delivered {days_late}d past promised date ({order['promised_date']})",
                            "details": {
                                "subtype": "Delivered late",
                                "tier": tier,
                                "promised_date": order["promised_date"],
                                "delivered_at": delivered_evts[-1]["event_timestamp"],
                                "days_late": days_late,
                            },
                        })
                elif AS_OF > promised_deadline:
                    days_overdue = max(1, int((AS_OF - promised_deadline).total_seconds() // 86400) + 1)
                    detected.append({
                        "exception_key": f"SLA_UNDELIVERED:{oid}",
                        "exception_type": "SLA breach",
                        "order_id": oid,
                        "carrier": carrier,
                        "customer_tier": tier,
                        "dollar_impact_cents": penalty,
                        "summary": f"[{tier}] {days_overdue}d past promised date ({order['promised_date']}) and still undelivered",
                        "details": {
                            "subtype": "Past due undelivered",
                            "tier": tier,
                            "promised_date": order["promised_date"],
                            "latest_status": latest_evt["status"] if latest_evt else "No tracking",
                            "days_overdue": days_overdue,
                        },
                    })

            # C. Stalled Shipment (Active, in transit, >48h without tracking ping)
            if order["status"] != "Cancelled" and latest_evt and latest_evt["status"] != "Delivered":
                hours_stalled = (AS_OF - parse_utc(latest_evt["event_timestamp"])).total_seconds() / 3600
                if hours_stalled > STALLED_HOURS:
                    detected.append({
                        "exception_key": f"STALLED:{oid}",
                        "exception_type": "Stalled shipment",
                        "order_id": oid,
                        "carrier": carrier,
                        "customer_tier": tier,
                        "dollar_impact_cents": order["contracted_rate_cents"],
                        "summary": f"No tracking update for {int(hours_stalled)}h (stuck at {latest_evt['status']})",
                        "details": {
                            "subtype": "Stalled in transit",
                            "last_status": latest_evt["status"],
                            "last_event_timestamp": latest_evt["event_timestamp"],
                            "hours_stalled": round(hours_stalled, 1),
                            "reship_exposure_cents": order["contracted_rate_cents"],
                        },
                    })

            # D. Billing Overcharges
            contracted = order["contracted_rate_cents"]
            for idx, inv in enumerate(invs):
                usd_cents = inv["usd_amount_cents"]
                if order["status"] == "Cancelled":
                    detected.append({
                        "exception_key": f"OVERCHARGE_CANCELLED:{inv['invoice_id']}",
                        "exception_type": "Billing overcharge",
                        "order_id": oid,
                        "carrier": inv["carrier"],
                        "customer_tier": tier,
                        "dollar_impact_cents": usd_cents,
                        "summary": f"Invoice {inv['invoice_id']} ({fmt_usd(usd_cents)}) billed on Cancelled order",
                        "details": {
                            "subtype": "Billed on cancelled order",
                            "invoice_id": inv["invoice_id"],
                            "invoiced_usd_cents": usd_cents,
                            "contracted_rate_cents": 0,
                        },
                    })
                elif idx >= 1:
                    detected.append({
                        "exception_key": f"OVERCHARGE_DUP:{inv['invoice_id']}",
                        "exception_type": "Billing overcharge",
                        "order_id": oid,
                        "carrier": inv["carrier"],
                        "customer_tier": tier,
                        "dollar_impact_cents": usd_cents,
                        "summary": f"Duplicate invoice {inv['invoice_id']} ({fmt_usd(usd_cents)}) for already-billed order",
                        "details": {
                            "subtype": "Duplicate shipment billing",
                            "invoice_id": inv["invoice_id"],
                            "original_invoice_id": invs[0]["invoice_id"],
                            "invoiced_usd_cents": usd_cents,
                            "contracted_rate_cents": contracted,
                        },
                    })
                elif usd_cents * 100 > contracted * (100 + RATE_TOLERANCE_PCT):
                    overage = usd_cents - contracted
                    detected.append({
                        "exception_key": f"OVERCHARGE_RATE:{inv['invoice_id']}",
                        "exception_type": "Billing overcharge",
                        "order_id": oid,
                        "carrier": inv["carrier"],
                        "customer_tier": tier,
                        "dollar_impact_cents": overage,
                        "summary": (
                            f"Invoice {inv['invoice_id']} billed {fmt_usd(usd_cents)} "
                            f"vs contracted {fmt_usd(contracted)} (+{fmt_usd(overage)})"
                        ),
                        "details": {
                            "subtype": "Above contracted rate",
                            "invoice_id": inv["invoice_id"],
                            "invoiced_usd_cents": usd_cents,
                            "contracted_rate_cents": contracted,
                            "overage_cents": overage,
                        },
                    })

        # --- 2. Evaluate Orphans (tracking or invoices with no ERP order) ---
        orphan_ids = (set(events_by_order.keys()) | set(invoices_by_order.keys())) - set(orders.keys())
        for oid in sorted(orphan_ids):
            o_invs = invoices_by_order.get(oid, [])
            o_evts = events_by_order.get(oid, [])
            impact = sum(inv["usd_amount_cents"] for inv in o_invs)
            carrier = o_invs[0]["carrier"] if o_invs else (o_evts[0]["carrier"] if o_evts else "Unknown")
            detected.append({
                "exception_key": f"ORPHAN:{oid}",
                "exception_type": "Orphan or conflict",
                "order_id": oid,
                "carrier": carrier,
                "customer_tier": "Unknown",
                "dollar_impact_cents": impact,
                "summary": f"No ERP order found ({len(o_evts)} tracking events, {len(o_invs)} invoices totaling {fmt_usd(impact)})",
                "details": {
                    "subtype": "Orphan record",
                    "invoice_ids": [i["invoice_id"] for i in o_invs],
                    "event_count": len(o_evts),
                    "invoiced_usd_cents": impact,
                },
            })

        # --- 3. Idempotent upsert into `exceptions` (preserves user status changes) ---
        active_keys = set()
        for exc in detected:
            active_keys.add(exc["exception_key"])
            conn.execute(
                """
                INSERT INTO exceptions
                    (exception_key, exception_type, order_id, carrier, customer_tier,
                     dollar_impact_cents, summary, details_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(exception_key) DO UPDATE SET
                    exception_type = excluded.exception_type,
                    carrier = excluded.carrier,
                    customer_tier = excluded.customer_tier,
                    dollar_impact_cents = excluded.dollar_impact_cents,
                    summary = excluded.summary,
                    details_json = excluded.details_json
                """,
                (
                    exc["exception_key"], exc["exception_type"], exc["order_id"],
                    exc["carrier"], exc["customer_tier"], exc["dollar_impact_cents"],
                    exc["summary"], json.dumps(exc["details"]),
                ),
            )

        # Clean up exceptions that no longer exist (e.g., after a quarantined ERP order is replayed)
        if active_keys:
            placeholders = ",".join("?" for _ in active_keys)
            conn.execute(f"DELETE FROM exceptions WHERE exception_key NOT IN ({placeholders})", tuple(active_keys))

    return get_reconciliation_report()


def get_reconciliation_report() -> dict:
    """Compute all KPIs, breakdowns, and Top 3 fixes directly from SQLite."""
    with get_connection() as conn:
        total_at_risk = conn.execute("SELECT COALESCE(SUM(dollar_impact_cents), 0) FROM exceptions").fetchone()[0]
        total_exceptions = conn.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0]
        active_orders = conn.execute("SELECT COUNT(*) FROM orders WHERE status != 'Cancelled'").fetchone()[0]
        sla_breach_orders = conn.execute(
            "SELECT COUNT(DISTINCT order_id) FROM exceptions WHERE exception_type = 'SLA breach'"
        ).fetchone()[0]
        quarantined_count = conn.execute("SELECT COUNT(*) FROM quarantine WHERE replayed = 0").fetchone()[0]

        by_type = [
            dict(r) for r in conn.execute(
                """
                SELECT exception_type, COUNT(*) AS count, SUM(dollar_impact_cents) AS total_cents
                FROM exceptions
                GROUP BY exception_type
                ORDER BY total_cents DESC
                """
            )
        ]

        by_carrier = [
            dict(r) for r in conn.execute(
                """
                SELECT carrier, COUNT(*) AS count, SUM(dollar_impact_cents) AS total_cents
                FROM exceptions
                GROUP BY carrier
                ORDER BY total_cents DESC
                """
            )
        ]

        sla_by_tier = [
            dict(r) for r in conn.execute(
                """
                SELECT customer_tier, COUNT(*) AS count, SUM(dollar_impact_cents) AS total_cents
                FROM exceptions
                WHERE exception_type = 'SLA breach'
                GROUP BY customer_tier
                ORDER BY total_cents DESC
                """
            )
        ]

        top_3_fixes = [
            dict(r) for r in conn.execute(
                """
                SELECT exception_type, carrier, COUNT(*) AS count, SUM(dollar_impact_cents) AS total_cents
                FROM exceptions
                GROUP BY exception_type, carrier
                ORDER BY total_cents DESC
                LIMIT 3
                """
            )
        ]

        top_3_exceptions = [
            dict(r) for r in conn.execute(
                """
                SELECT id, exception_key, exception_type, order_id, carrier,
                       customer_tier, dollar_impact_cents, summary, details_json
                FROM exceptions
                ORDER BY dollar_impact_cents DESC, order_id ASC
                LIMIT 3
                """
            )
        ]

    overcharges_cents = next(
        (r["total_cents"] for r in by_type if r["exception_type"] == "Billing overcharge"), 0
    )

    return {
        "total_at_risk_cents": total_at_risk,
        "total_exceptions": total_exceptions,
        "active_orders": active_orders,
        "sla_breach_orders": sla_breach_orders,
        "sla_breach_rate_pct": round((sla_breach_orders / active_orders) * 100, 1) if active_orders else 0.0,
        "overcharges_cents": overcharges_cents,
        "quarantined_count": quarantined_count,
        "by_type": by_type,
        "by_carrier": by_carrier,
        "sla_by_tier": sla_by_tier,
        "top_3_fixes": top_3_fixes,
        "top_3_exceptions": top_3_exceptions,
    }


if __name__ == "__main__":
    report = run_reconciliation()
    print(f"Total $ at risk: {fmt_usd(report['total_at_risk_cents'])} ({report['total_exceptions']} exceptions)")
    print(f"SLA breach rate: {report['sla_breach_rate_pct']}% ({report['sla_breach_orders']}/{report['active_orders']} active orders)")
    print(f"Overcharges:     {fmt_usd(report['overcharges_cents'])}")
    print(f"Quarantined:     {report['quarantined_count']}")
    print("\n--- By Exception Type ---")
    for row in report["by_type"]:
        print(f"  {row['exception_type']:<20} {row['count']:>2} issues | {fmt_usd(row['total_cents'])}")
    print("\n--- By Carrier ---")
    for row in report["by_carrier"]:
        print(f"  {row['carrier']:<20} {row['count']:>2} issues | {fmt_usd(row['total_cents'])}")
    print("\n--- Top 3 Fixes Worth the Most Money ---")
    for idx, row in enumerate(report["top_3_fixes"], 1):
        print(f"  #{idx} {row['carrier']} — {row['exception_type']} ({row['count']} cases): {fmt_usd(row['total_cents'])}")
    print("\n--- Top 3 Single Exceptions (for Part C Diagnosis) ---")
    for idx, row in enumerate(report["top_3_exceptions"], 1):
        print(f"  #{idx} {row['order_id']} | {row['exception_type']} | {row['carrier']} | {fmt_usd(row['dollar_impact_cents'])} | {row['summary']}")
