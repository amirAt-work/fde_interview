# SwiftShip Logistics — FDE Reconciliation Pipeline

**Live Dashboard:** https://fdeinterview.streamlit.app/  
**VP Handover Document:** [CUSTOMER_HANDOVER.md](./CUSTOMER_HANDOVER.md)

## Overview
Connects SwiftShip's ERP order exports (`data/erp_orders.csv`), carrier tracking webhooks (`data/tracking_webhooks.json`), and billing ledger (`data/billing_invoices.json`) into a deterministic SQLite reconciliation pipeline. All financial calculations run in integer cents in Python/SQLite—never estimated by an LLM.

## Pipeline Architecture
- `db.py` — Initializes SQLite schema (`orders`, `tracking_events`, `invoices`, `quarantine`, `exceptions`).
- `seed_data.py` — Deterministic generator (`random.seed(42)`) producing 63 orders, 183 tracking events, and 66 invoices with duplicate webhooks, out-of-order events, mixed date/currency formats, orphans, and corrupt rows.
- `ingest.py` — Normalizes dates/currencies, isolates unreadable rows into `quarantine` with exact reasons, and guarantees idempotent re-runs via primary keys and SHA-256 quarantine hashes.
- `reconcile.py` — Applies deterministic rules for SLA breaches (Enterprise vs. Standard), billing overcharges, stalled shipments (>48h), and orphans/conflicts.
- `diagnosis.py` — Generates Top 3 plain-English root causes, carrier dispute notice, and proactive customer update, verified by a regex/SQLite grounding check.
- `app.py` — Public Streamlit dashboard with KPIs, filters, side-by-side record inspector, and quarantine viewer.

## Run Locally & Verify Idempotency
```bash
uv run python ingest.py
uv run python ingest.py   # Run 2 inserts 0 rows and quarantines 0 rows
uv run python reconcile.py
uv run python diagnosis.py
uv run streamlit run app.py
