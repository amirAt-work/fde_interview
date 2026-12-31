# SwiftShip Logistics — Operations Handover Pack

## Executive Diagnosis

The initial estimate from SwiftShip was **$18,000**, but full reconciliation showed a total exposure of **$22,240.00 across 33 issues**. That total splits into:

- **$9,000.00 — Unbilled goods leak:** A cancelled order (`ORD-1058`) that was still physically delivered by MetroHaul.
- **$13,240.00 — Recurring operational leakage:** Ongoing carrier overbilling, SLA penalties, stalled freight, and orphan bills.

### Top 3 Fixes Worth the Most Money

1. **Status conflict with MetroHaul — $9,000.00 (`ORD-1058`)**
   The ERP cancellation was never registered by MetroHaul, which allowed $9,000.00 worth of shipment to leave the warehouse unbilled.
   - **Fix:** Confirm physical delivery with UrbanGoods to either re-invoice $9,000.00 or arrange return pickup, and place a hold on invoice `INV-0058` with MetroHaul.

2. **AeroLogix overbilling — $3,840.00 (11 invoices)**
   AeroLogix overcharged $3,840.00 across 11 invoices through rate overages and duplicate/invalid charges.
   - **Fix:** Place a hold on the disputed balance of $3,840.00 while undisputed amounts remain on normal payment terms. Request a credit memo or updated invoices matching our contracted rate card within 5 business days.

3. **FastFreight SLA breaches — $2,000.00 (8 shipments)**
   Late and missed deliveries triggered $2,000.00 in SLA penalties across 8 issues.
   - **Fix:** Hold a performance review with FastFreight and shift priority volume to a higher-reliability carrier if on-time performance does not recover.

**Monthly Savings Opportunity:** SwiftShip can recover **$9,000.00** immediately as a one-time recovery (`ORD-1058`) and prevent up to **$13,240.00/month** in recurring operational leakage.

---

## Day 1 vs. Weeks 2–4 Rollout Plan

### Immediate Measures (Implementable Tomorrow — Day 1)

- Send the formal billing dispute notice to **AeroLogix** ($3,840.00).
- Freeze payment on orphan order **`ORD-9902`** ($920.00) pending proof of booking authorization.
- Dispute and hold payment on invoice **`INV-0057`** ($850.00), billed for cancelled order **`ORD-1057`**.
- Verify physical delivery of **`ORD-1058`** with UrbanGoods ($9,000.00).
- Monitor daily uploads and open exceptions on the live operations dashboard.

### Long-Term Measures (Weeks 2–4 — Requires SwiftShip IT & ERP Access)

- **Automate the ERP order feed:** Replace manual CSV exports with a scheduled sync directly from SwiftShip's ERP.
- **Sync cancellations to carriers immediately:** Notify carriers automatically as soon as an order is cancelled in the ERP so cancelled goods stop leaving the warehouse or getting billed.
- **Enforce pre-payment rate checks:** Connect contracted rate cards to Accounts Payable so any invoice over the 2% tolerance, duplicated, or missing an ERP order is automatically placed on payment hold.
- **Connect live carrier scan feeds:** Stream carrier tracking updates directly so stalled shipments alert operations automatically.

---

## Operations Runbook (Failure Scenarios)

### 1. Carrier Tracking Feed Goes Down

- **How to spot it:** A sudden cluster of stalled shipments appears on the dashboard concentrated on a single carrier.
- **What Ops does:** Contact the carrier immediately to confirm whether it is a data outage or an actual freight delay, and proactively update affected Enterprise customers.
- **Recovery:** Once the carrier restores the feed and sends delayed updates, upload and re-run the batch normally—built-in duplicate protection absorbs repeated events safely without double-counting.

### 2. Quarantined Records Pile Up

- **How to spot it:** The **Quarantined Records** KPI card rises above zero on the dashboard.
- **What Ops does:** Open the **Quarantine Log** tab and review the exact failure reason listed for each row.
- **Recovery:** Fix missing or broken order fields inside SwiftShip's ERP (or request a corrected invoice from the carrier), then re-upload the clean batch.

---

## 30-Day KPIs

| Metric | Day 1 Baseline | Day 30 Target | Why It Matters |
| :--- | :--- | :--- | :--- |
| Total Monthly $ at Risk | $22,240.00 | < $3,000.00 | Proves overall leakage across billing, SLAs, and conflicts is shrinking |
| Billing Overcharges | $5,140.00 | $0.00 unapproved paid | Confirms pre-payment rate checks stop carrier overbilling before payout |
| SLA Breach Rate | 22.8% | < 5.0% | Shows carrier accountability and fewer Enterprise SLA penalty payouts |
| Stalled Shipments (>48h) | 4 | 0 unresolved >24h | Ensures stuck freight is traced before customers face surprise delays |
| Open Quarantined Records | 4 | 0 at end of day | Guarantees broken ERP or billing rows are fixed daily, never dropped |
