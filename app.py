import json
import pandas as pd
import streamlit as st

from db import DB_PATH, get_connection, init_db
from diagnosis import (
    build_carrier_dispute_email,
    build_customer_update_email,
    build_top_3_diagnoses,
    get_order_bundle,
    verify_grounding,
)
from ingest import run_ingestion
from reconcile import fmt_usd, get_reconciliation_report, run_reconciliation

st.set_page_config(page_title="SwiftShip Reconciliation Command Center", layout="wide")


def ensure_pipeline_ready() -> None:
    """Auto-initialize, ingest, and reconcile if DB is empty (critical for cloud deploy)."""
    init_db()
    with get_connection() as conn:
        count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    if count == 0:
        run_ingestion()
        run_reconciliation()


ensure_pipeline_ready()
report = get_reconciliation_report()

st.title("SwiftShip Logistics — Financial Reconciliation & Operations Dashboard")
st.caption("Connected ERP Orders, Carrier Tracking Webhooks, and Billing Invoices | All totals calculated deterministically in SQLite/Python")

# --- Top KPI Row (Required by Brief) ---
k1, k2, k3, k4 = st.columns(4)
k1.metric("Total $ at Risk", fmt_usd(report["total_at_risk_cents"]), f"{report['total_exceptions']} open exceptions")
k2.metric("SLA Breach Rate", f"{report['sla_breach_rate_pct']}%", f"{report['sla_breach_orders']} / {report['active_orders']} active orders")
k3.metric("Overcharges Found", fmt_usd(report["overcharges_cents"]))
k4.metric("Quarantined Records", str(report["quarantined_count"]), "Isolated, never dropped")

tab_exc, tab_fin, tab_comm, tab_quar = st.tabs([
    "Exceptions & Side-by-Side Inspector",
    "Dollar Impact & Top 3 Fixes",
    "Part C: Root Causes & Emails",
    "Quarantine Log (Part A)",
])

# --- TAB 1: Filterable Exceptions + Click-to-Inspect Side-by-Side ---
with tab_exc:
    with get_connection() as conn:
        exc_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM exceptions ORDER BY dollar_impact_cents DESC, order_id ASC"
            )
        ]

    df_exc = pd.DataFrame(exc_rows)
    if df_exc.empty:
        st.info("No exceptions detected.")
    else:
        f1, f2, f3 = st.columns(3)
        carriers = sorted(df_exc["carrier"].dropna().unique().tolist())
        tiers = sorted(df_exc["customer_tier"].dropna().unique().tolist())
        types = sorted(df_exc["exception_type"].dropna().unique().tolist())

        sel_carriers = f1.multiselect("Filter by Carrier", carriers, default=carriers)
        sel_tiers = f2.multiselect("Filter by Customer Tier", tiers, default=tiers)
        sel_types = f3.multiselect("Filter by Exception Type", types, default=types)

        filtered = df_exc[
            df_exc["carrier"].isin(sel_carriers)
            & df_exc["customer_tier"].isin(sel_tiers)
            & df_exc["exception_type"].isin(sel_types)
        ].reset_index(drop=True)

        display_df = pd.DataFrame({
            "Order ID": filtered["order_id"],
            "Exception Type": filtered["exception_type"],
            "Carrier": filtered["carrier"],
            "Tier": filtered["customer_tier"],
            "$ Impact": filtered["dollar_impact_cents"].apply(fmt_usd),
            "Summary": filtered["summary"],
        })

        st.markdown("**Click any row below to inspect ERP, Tracking, and Invoice records side by side:**")
        event = st.dataframe(
            display_df,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            width="stretch",
        )

        if not filtered.empty:
            selected_idx = event.selection.rows[0] if event.selection.rows else 0
            selected_exc = filtered.iloc[selected_idx]
            sel_oid = selected_exc["order_id"]

            st.divider()
            st.subheader(
                f"Side-by-Side Record Inspector — {sel_oid} "
                f"({selected_exc['exception_type']} | {fmt_usd(int(selected_exc['dollar_impact_cents']))})"
            )
            bundle = get_order_bundle(sel_oid)

            c_erp, c_trk, c_inv = st.columns(3)
            with c_erp:
                st.markdown("#### 1. ERP Order")
                if bundle["order"]:
                    o = bundle["order"]
                    st.json({
                        "order_id": o["order_id"],
                        "customer": o["customer_name"],
                        "tier": o["customer_tier"],
                        "carrier": o["carrier"],
                        "status": o["status"],
                        "promised_date": o["promised_date"],
                        "contracted_rate": fmt_usd(o["contracted_rate_cents"]),
                        "order_value": fmt_usd(o["order_value_cents"]),
                        "created_at": o["created_at"],
                    })
                else:
                    st.error(f"No ERP order found for {sel_oid} (Orphan record).")

            with c_trk:
                st.markdown("#### 2. Carrier Tracking Events")
                if bundle["events"]:
                    trk_df = pd.DataFrame([
                        {
                            "Event ID": e["event_id"],
                            "Status": e["status"],
                            "Timestamp (UTC)": e["event_timestamp"],
                        }
                        for e in bundle["events"]
                    ])
                    st.dataframe(trk_df, hide_index=True, width="stretch")
                else:
                    st.warning("No tracking events recorded.")

            with c_inv:
                st.markdown("#### 3. Billing Invoices")
                if bundle["invoices"]:
                    inv_df = pd.DataFrame([
                        {
                            "Invoice ID": i["invoice_id"],
                            "Carrier": i["carrier"],
                            "Currency": i["original_currency"],
                            "USD Billed": fmt_usd(i["usd_amount_cents"]),
                            "Date": i["invoice_date"],
                        }
                        for i in bundle["invoices"]
                    ])
                    st.dataframe(inv_df, hide_index=True, width="stretch")
                else:
                    st.warning("No invoices recorded.")

# --- TAB 2: Part B Financial Breakdowns ---
with tab_fin:
    st.subheader("Top 3 Fixes Worth the Most Money")
    top3_df = pd.DataFrame([
        {
            "Rank": f"#{i}",
            "Carrier": r["carrier"],
            "Problem": r["exception_type"],
            "Cases": r["count"],
            "Dollar Impact": fmt_usd(r["total_cents"]),
        }
        for i, r in enumerate(report["top_3_fixes"], 1)
    ])
    st.dataframe(top3_df, hide_index=True, width="stretch")

    col_t, col_c = st.columns(2)
    with col_t:
        st.subheader("Dollar Impact by Exception Type")
        type_df = pd.DataFrame([
            {
                "Exception Type": r["exception_type"],
                "Count": r["count"],
                "Dollar Impact": fmt_usd(r["total_cents"]),
            }
            for r in report["by_type"]
        ])
        st.dataframe(type_df, hide_index=True, width="stretch")

        st.subheader("SLA Breaches: Enterprise vs. Standard")
        tier_df = pd.DataFrame([
            {
                "Tier": r["customer_tier"],
                "Breaches": r["count"],
                "Penalty Impact": fmt_usd(r["total_cents"]),
            }
            for r in report["sla_by_tier"]
        ])
        st.dataframe(tier_df, hide_index=True, width="stretch")

    with col_c:
        st.subheader("Dollar Impact by Carrier")
        carrier_df = pd.DataFrame([
            {
                "Carrier": r["carrier"],
                "Issues": r["count"],
                "Dollar Impact": fmt_usd(r["total_cents"]),
            }
            for r in report["by_carrier"]
        ])
        st.dataframe(carrier_df, hide_index=True, width="stretch")

# --- TAB 3: Part C Root Causes & Ready-to-Send Emails ---
with tab_comm:
    st.subheader("Top 3 Exception Root Causes (Plain English)")
    for d in build_top_3_diagnoses():
        ok, errs = verify_grounding(d["root_cause"] + " " + d["next_step"])
        badge = "DB Grounding Check: PASSED" if ok else f"MISMATCH: {errs}"
        with st.container(border=True):
            st.markdown(
                f"**#{d['rank']} — {d['order_id']} | {d['exception_type']} | "
                f"{d['carrier']} | {fmt_usd(d['dollar_impact_cents'])}**"
            )
            st.caption(
                f"Invoiced: {fmt_usd(d['invoiced_cents'])} vs. Contracted: {fmt_usd(d['contracted_cents'])} "
                f"| Invoices: {d['invoice_ids']} | {badge}"
            )
            st.write(d["root_cause"])
            st.info(f"**Next Step:** {d['next_step']}")

    st.divider()
    st.subheader("Ready-to-Send Customer & Carrier Emails")
    e_col1, e_col2 = st.columns(2)

    dispute = build_carrier_dispute_email()
    ok1, errs1 = verify_grounding(dispute["subject"] + "\n" + dispute["body"])
    with e_col1:
        st.markdown("#### 1. Carrier Dispute Notice")
        if ok1:
            st.success("Grounding check passed: every ID and dollar figure matches SQLite.")
        else:
            st.error(f"Grounding mismatch: {errs1}")
        st.text_input("To (Carrier)", value=dispute["to"], key="dispute_to")
        st.text_input("Subject (Carrier)", value=dispute["subject"], key="dispute_subj")
        st.text_area("Body (Carrier)", value=dispute["body"], height=340, key="dispute_body")

    cust_email = build_customer_update_email()
    ok2, errs2 = verify_grounding(cust_email["subject"] + "\n" + cust_email["body"])
    with e_col2:
        st.markdown("#### 2. Proactive Customer Update")
        if ok2:
            st.success("Grounding check passed: every ID and dollar figure matches SQLite.")
        else:
            st.error(f"Grounding mismatch: {errs2}")
        st.text_input("To (Customer)", value=cust_email["to"], key="cust_to")
        st.text_input("Subject (Customer)", value=cust_email["subject"], key="cust_subj")
        st.text_area("Body (Customer)", value=cust_email["body"], height=340, key="cust_body")

# --- TAB 4: Quarantine Viewer ---
with tab_quar:
    st.subheader("Quarantined Records (Corrupt Rows Isolated During Ingestion)")
    with get_connection() as conn:
        q_rows = [dict(r) for r in conn.execute("SELECT * FROM quarantine ORDER BY id ASC")]
    if q_rows:
        st.dataframe(pd.DataFrame(q_rows), hide_index=True, width="stretch")
    else:
        st.info("No quarantined records.")
