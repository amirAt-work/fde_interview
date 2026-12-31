
The estimate given by SwiftShip was $18,000 but on calculation the total exposure turned out to be $22,240. This estimate was spread across 33 issues.
The bill was split into:
$9,000- unbilled goods leak- order that was cancelled but still delivered by MetroHaul.
$13,240- recurring operational leakage.
The top 3 fixes for the issues:
1. Status conflict with MetroHaul- $9,000
The cancelled order was never registered by MetroHaul which led to $9,000 worth of shipment     
leave the warehouse unbilled.
Fix: Confirm physical delivery with UrbanGoods to either re-invoice $9,000.00 or arrange return     
pickup, and place a hold on invoice INV-0058 with MetroHaul.
2.AeroLogix’s overbilling - $3,840
AeroLogix overcharged $3,840 over 11 invoices.
Fix:place a hold on the disputed balance of $3,840.00 while undisputed amounts remain on normal payment terms. Ask to issue a credit memo or updated invoices matching our contracted rate card within 5 business days.
3.FastFreight SLA breach issue- $2,000
This triggered  $2,000 worth of SLA penalties across 8 issues.
Fix: Hold a performance review with FastFrieght or move to higher reliability carrier.
SwiftShip will get back $9,000 in one time recovery-ORD-1058 and $13,240 in recurring monthly leakages.

Immediate Measures- Implementable tomorrow
(i)AeroLogix can be sent a dispute notice.
(ii)The payment on ORD-9902 for $920 can be frozen.
(iii)Cancel bill ORD-1057 for $850
(iv)Verify delivery of ORD 1058 
(v)Monitor daily uploads on live dashboard
Long-term measures- Implementable in 2-4 weeks
(i) Automate ERP order feed. Replace manual CSV imports with scheduled sync with ERP.
(ii)To stop the goods from leaving the warehouse or being charged for, carriers can be notified them as soon as an order is cancelled in ERP.
(iii)Connect contracted rate cards so that any invoice of more than 2%, duplicate or missing ERP order is placed on payment hold.
(iv)Carrier scan feeds can be connected directly so that stalled shipments alert the operations automatically.
Failure Scenarios:
(i)Carrier tracking feed goes down
check: sudden appearance of stalled shipments across the dashboard stalled on a single carrier.
What ops do: contact the carrier to confirm outage or real delay, update enterprise customers accordingly.
Recovery: Once Carrier restores the feed and send delayed updates, upload and re-run the batch normally.
(ii)Quarantine record pile up 
check: Quarantine record KPI card rises above zero on the dashboard.
What ops do: Check Quarantine log and check exact failure reasonfor each one.
Fix: Resolve missing and broken order fields inside SwiftShip’s ERP or request a corrected invoice
from the carrier. Re-upload the clean batch.
#30 Day KPIs
| Metric | Day 1 Baseline | Day 30 Target | Why It Matters |
| :--- | :--- | :--- | :--- |
| Total Monthly $ at Risk | $22,240.00 | < $3,000.00 | Proves overall leakage across billing, SLAs, and conflicts is shrinking |
| Billing Overcharges | $5,140.00 | $0.00 unapproved paid | Confirms pre-payment rate checks stop carrier overbilling before payout |
| SLA Breach Rate | 22.8% | < 5.0% | Shows carrier accountability and fewer Enterprise SLA penalty payouts |
| Stalled Shipments (>48h) | 4 | 0 unresolved >24h | Ensures stuck freight is traced before customers face surprise delays |
| Open Quarantined Records | 4 | 0 at end of day | Guarantees broken ERP or billing rows are fixed daily, never dropped |