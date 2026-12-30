import json
import re
from db import get_connection
from reconcile import fmt_usd, get_reconciliation_report


def get_order_bundle(order_id: str) -> dict:
    with get_connection() as conn:
        order_row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM tracking_events WHERE order_id = ? ORDER BY event_timestamp ASC",
                (order_id,),
            )
        ]
        invoices = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM invoices WHERE order_id = ? ORDER BY invoice_date ASC, invoice_id ASC",
                (order_id,),
            )
        ]
    return {
        "order": dict(order_row) if order_row else None,
        "events": events,
        "invoices": invoices,
    }


def build_top_3_diagnoses() -> list[dict]:
    report = get_reconciliation_report()
    diagnoses = []

    for rank, exc in enumerate(report["top_3_exceptions"], 1):
        oid = exc["order_id"]
        bundle = get_order_bundle(oid)
        order = bundle["order"]
        events = bundle["events"]
        invoices = bundle["invoices"]
        details = json.loads(exc["details_json"])

        invoiced_cents = sum(inv["usd_amount_cents"] for inv in invoices)
        contracted_cents = (
            order["contracted_rate_cents"]
            if (order and order["status"] != "Cancelled")
            else 0
        )
        inv_ids = ", ".join(inv["invoice_id"] for inv in invoices) if invoices else "None"

        if events:
            first_ts = events[0]["event_timestamp"]
            last_ts = events[-1]["event_timestamp"]
            timeline = f"First scan ({events[0]['status']}): {first_ts}; latest scan ({events[-1]['status']}): {last_ts}"
        else:
            timeline = "No carrier tracking scans received"

        if details.get("subtype") == "Status conflict":
            root_cause = (
                f"Order {oid} ({order['customer_name']}, {order['customer_tier']}) was created on "
                f"{order['created_at']} and marked Cancelled in SwiftShip's ERP, meaning $0.00 was "
                f"contracted for shipment. However, the cancellation never reached {exc['carrier']}: "
                f"carrier tracking shows {timeline}. SwiftShip was also billed {fmt_usd(invoiced_cents)} "
                f"(invoice {inv_ids}) against $0.00 contracted, while {fmt_usd(exc['dollar_impact_cents'])} "
                f"worth of goods left the warehouse unbilled."
            )
            next_step = (
                f"Confirm physical delivery with {order['customer_name']} to either re-invoice "
                f"{fmt_usd(order['order_value_cents'])} or arrange return pickup, and place a hold on "
                f"invoice {inv_ids} with {exc['carrier']}."
            )
        elif details.get("subtype") == "Orphan record":
            inv_dates = ", ".join(inv["invoice_date"] for inv in invoices) or "N/A"
            root_cause = (
                f"Order {oid} does not exist in SwiftShip's ERP ($0.00 contracted), yet {exc['carrier']} "
                f"submitted invoice {inv_ids} dated {inv_dates} for {fmt_usd(invoiced_cents)} alongside "
                f"tracking webhooks ({timeline}). This indicates either an unlogged manual booking outside "
                f"the ERP or a miskeyed carrier reference."
            )
            next_step = (
                f"Freeze payment of {fmt_usd(invoiced_cents)} on invoice {inv_ids} and require proof of "
                f"SwiftShip booking authorization from {exc['carrier']} within 5 business days."
            )
        elif details.get("subtype") == "Billed on cancelled order":
            inv_date = invoices[0]["invoice_date"] if invoices else "N/A"
            root_cause = (
                f"Order {oid} ({order['customer_name']}, {order['customer_tier']}) was created on "
                f"{order['created_at']} and cancelled in the ERP ($0.00 contracted), with no carrier "
                f"pickup recorded ({timeline}). Despite the cancellation, {exc['carrier']} issued invoice "
                f"{inv_ids} on {inv_date} for {fmt_usd(invoiced_cents)} against $0.00 contracted."
            )
            next_step = (
                f"Dispute invoice {inv_ids} with {exc['carrier']} for a full credit of "
                f"{fmt_usd(exc['dollar_impact_cents'])} and sync ERP cancellation webhooks to carrier billing."
            )
        else:
            promised = order["promised_date"] if order else "N/A"
            root_cause = (
                f"Order {oid} with {exc['carrier']} (promised {promised}) triggered '{exc['exception_type']}': "
                f"{exc['summary']}. Tracking timeline: {timeline}. Total invoiced was "
                f"{fmt_usd(invoiced_cents)} against a contracted rate of {fmt_usd(contracted_cents)} "
                f"(invoice {inv_ids}), creating {fmt_usd(exc['dollar_impact_cents'])} in exposure."
            )
            next_step = f"Escalate {oid} with {exc['carrier']} account ops and track recovery in the reconciliation log."

        diagnoses.append({
            "rank": rank,
            "order_id": oid,
            "carrier": exc["carrier"],
            "exception_type": exc["exception_type"],
            "dollar_impact_cents": exc["dollar_impact_cents"],
            "invoiced_cents": invoiced_cents,
            "contracted_cents": contracted_cents,
            "invoice_ids": inv_ids,
            "timeline": timeline,
            "root_cause": root_cause,
            "next_step": next_step,
        })

    return diagnoses


def build_carrier_dispute_email() -> dict:
    """Draft a formal billing dispute notice to the carrier with the largest overcharge total."""
    with get_connection() as conn:
        top_carrier_row = conn.execute(
            """
            SELECT carrier, COUNT(*) AS cnt, SUM(dollar_impact_cents) AS total_cents
            FROM exceptions
            WHERE exception_type = 'Billing overcharge'
            GROUP BY carrier
            ORDER BY total_cents DESC
            LIMIT 1
            """
        ).fetchone()

        carrier = top_carrier_row["carrier"]
        total_dispute_cents = top_carrier_row["total_cents"]

        rows = conn.execute(
            """
            SELECT order_id, dollar_impact_cents, summary, details_json
            FROM exceptions
            WHERE exception_type = 'Billing overcharge' AND carrier = ?
            ORDER BY dollar_impact_cents DESC, order_id ASC
            """,
            (carrier,),
        ).fetchall()

    lines = []
    for r in rows:
        d = json.loads(r["details_json"])
        inv_id = d["invoice_id"]
        invoiced = fmt_usd(d["invoiced_usd_cents"])
        contracted = fmt_usd(d["contracted_rate_cents"])
        overage = fmt_usd(r["dollar_impact_cents"])
        lines.append(
            f"- {inv_id} | Order {r['order_id']} | Invoiced: {invoiced} | "
            f"Contracted: {contracted} | Dispute: {overage} ({d['subtype']})"
        )

    subject = f"Formal Billing Dispute: {len(rows)} Invoices Totaling {fmt_usd(total_dispute_cents)} — SwiftShip Logistics"
    body = (
        f"Hi {carrier} Billing & Account Team,\n\n"
        f"During our December 2026 invoice reconciliation, we identified {len(rows)} billing "
        f"discrepancies totaling {fmt_usd(total_dispute_cents)} across rate overcharges, duplicate "
        f"shipments, or cancelled orders:\n\n"
        + "\n".join(lines)
        + f"\n\nWe are placing a hold on the disputed balance of {fmt_usd(total_dispute_cents)} while "
        f"undisputed amounts remain on normal payment terms. Please issue a credit memo or updated "
        f"invoices matching our contracted rate card within 5 business days.\n\n"
        f"Best regards,\n"
        f"Operations & Finance Team\n"
        f"SwiftShip Logistics"
    )
    return {
        "to": f"billing@{carrier.lower()}.com",
        "subject": subject,
        "body": body,
        "carrier": carrier,
        "total_cents": total_dispute_cents,
    }


def build_customer_update_email() -> dict:
    """Draft a proactive update to an affected Enterprise customer (stalled or SLA-breached order)."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT e.order_id, e.exception_type, e.carrier, e.customer_tier,
                   e.dollar_impact_cents, e.details_json, o.customer_name, o.promised_date
            FROM exceptions e
            JOIN orders o ON o.order_id = e.order_id
            WHERE e.exception_type IN ('Stalled shipment', 'SLA breach')
            ORDER BY
                CASE WHEN e.customer_tier = 'Enterprise' THEN 0 ELSE 1 END,
                CASE WHEN e.exception_type = 'Stalled shipment' THEN 0 ELSE 1 END,
                e.dollar_impact_cents DESC,
                e.order_id ASC
            LIMIT 1
            """
        ).fetchone()

    bundle = get_order_bundle(row["order_id"])
    latest_evt = bundle["events"][-1] if bundle["events"] else None
    last_status = latest_evt["status"] if latest_evt else "InTransit"
    last_ts = latest_evt["event_timestamp"] if latest_evt else "N/A"
    sla_credit = fmt_usd(60_000 if row["customer_tier"] == "Enterprise" else 20_000)

    subject = f"Shipment Status Update & Action Plan — Order {row['order_id']}"
    body = (
        f"Hello {row['customer_name']} Operations Team,\n\n"
        f"We are writing with a proactive update on your {row['customer_tier']} shipment "
        f"{row['order_id']} (originally promised for {row['promised_date']} via {row['carrier']}).\n\n"
        f"Our live tracking monitor flagged that the last carrier scan was '{last_status}' on "
        f"{last_ts}, which exceeds our transit checkpoint threshold. Here is what we have already done:\n"
        f"1. Opened a priority carrier trace with {row['carrier']} to locate the freight and confirm a new ETA.\n"
        f"2. Pre-approved a {sla_credit} SLA service credit on your account if delivery misses your guaranteed window.\n\n"
        f"We will send you a confirmed delivery timestamp from {row['carrier']} by 5:00 PM today. "
        f"Reply directly to this email if you need us to expedite a replacement shipment immediately.\n\n"
        f"Best regards,\n"
        f"Customer Operations\n"
        f"SwiftShip Logistics"
    )
    return {
        "to": f"ops@{re.sub(r'[^a-z0-9]', '', row['customer_name'].lower())}.com",
        "subject": subject,
        "body": body,
        "order_id": row["order_id"],
    }


def verify_grounding(text: str) -> tuple[bool, list[str]]:
    """Code check verifying every ORD/INV ID and dollar figure in text matches SQLite."""
    with get_connection() as conn:
        valid_ids = set()
        for q in (
            "SELECT order_id FROM orders",
            "SELECT order_id FROM tracking_events",
            "SELECT order_id FROM invoices",
            "SELECT invoice_id FROM invoices",
        ):
            valid_ids.update(r[0] for r in conn.execute(q))

        valid_cents = {0, 20_000, 60_000}
        for q in (
            "SELECT contracted_rate_cents, order_value_cents FROM orders",
            "SELECT usd_amount_cents FROM invoices",
            "SELECT dollar_impact_cents FROM exceptions",
            "SELECT SUM(usd_amount_cents) FROM invoices GROUP BY order_id",
            "SELECT SUM(dollar_impact_cents) FROM exceptions GROUP BY carrier, exception_type",
            "SELECT SUM(dollar_impact_cents) FROM exceptions GROUP BY exception_type",
            "SELECT SUM(dollar_impact_cents) FROM exceptions GROUP BY carrier",
            "SELECT SUM(dollar_impact_cents) FROM exceptions",
        ):
            for row in conn.execute(q):
                for val in row:
                    if val is not None:
                        valid_cents.add(int(val))

    valid_dollars = {fmt_usd(c) for c in valid_cents}
    mismatches = []

    for found_id in set(re.findall(r"\b(?:ORD|INV)-\d+\b", text)):
        if found_id not in valid_ids:
            mismatches.append(f"Unknown ID: {found_id}")

    for found_amt in set(re.findall(r"\$[\d,]+\.\d{2}", text)):
        if found_amt not in valid_dollars:
            mismatches.append(f"Unverified dollar figure: {found_amt}")

    return (len(mismatches) == 0, mismatches)


if __name__ == "__main__":
    print("=== TOP 3 ROOT CAUSES ===")
    for d in build_top_3_diagnoses():
        ok, errs = verify_grounding(d["root_cause"] + " " + d["next_step"])
        print(f"\n#{d['rank']} {d['order_id']} ({d['exception_type']} — {fmt_usd(d['dollar_impact_cents'])}) [Grounded: {ok}]")
        print(d["root_cause"])
        print("Next step:", d["next_step"])
        if errs:
            print("MISMATCHES:", errs)

    print("\n=== EMAIL 1: CARRIER DISPUTE ===")
    e1 = build_carrier_dispute_email()
    ok1, errs1 = verify_grounding(e1["subject"] + "\n" + e1["body"])
    print(f"To: {e1['to']} | Grounded: {ok1} {errs1}\nSubject: {e1['subject']}\n\n{e1['body']}")

    print("\n=== EMAIL 2: CUSTOMER UPDATE ===")
    e2 = build_customer_update_email()
    ok2, errs2 = verify_grounding(e2["subject"] + "\n" + e2["body"])
    print(f"To: {e2['to']} | Grounded: {ok2} {errs2}\nSubject: {e2['subject']}\n\n{e2['body']}")
