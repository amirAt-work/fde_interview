import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd

random.seed(42)
AS_OF = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

CARRIERS = ["FastFreight", "AeroLogix", "MetroHaul", "QuickShip"]
CUSTOMERS = [
    ("Acme Corp", "Enterprise"),
    ("Apex Retail", "Enterprise"),
    ("NorthStar Supply", "Enterprise"),
    ("BrightBox Co", "Standard"),
    ("UrbanGoods", "Standard"),
    ("Harbor Parts", "Standard"),
]

def format_messy_date(dt: datetime, idx: int) -> str:
    """Mix date formats deliberately for Part A normalization."""
    fmts = ["%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y"]
    return dt.strftime(fmts[idx % len(fmts)])

orders, events, invoices = [], [], []
evt_counter = 1
inv_counter = 1

def add_event(order_id, status, ts, carrier):
    global evt_counter
    events.append({
        "event_id": f"EVT-{evt_counter:04d}",
        "order_id": order_id,
        "status": status,
        "timestamp": ts.isoformat(),
        "carrier": carrier,
    })
    evt_counter += 1

for i in range(1, 61):
    order_id = f"ORD-{1000 + i}"
    customer_name, tier = random.choice(CUSTOMERS)
    carrier = random.choice(CARRIERS)

    created = AS_OF - timedelta(days=random.randint(6, 22))
    promised = created + timedelta(days=5)
    contracted_rate = random.choice([300.0, 450.0, 600.0, 850.0])
    order_value = contracted_rate * random.randint(10, 20)
    status = "Active"

    # --- Assign scenario by index so faults are predictable ---
    if i <= 34:
        # Healthy on-time shipment
        add_event(order_id, "PickedUp", created + timedelta(days=1), carrier)
        add_event(order_id, "InTransit", created + timedelta(days=2), carrier)
        add_event(order_id, "Delivered", promised - timedelta(hours=6), carrier)
        billed = contracted_rate

    elif i <= 43:
        # SLA BREACH (skew toward FastFreight so top-3 fixes have a clear villain)
        carrier = "FastFreight" if i % 3 != 0 else "AeroLogix"
        add_event(order_id, "PickedUp", created + timedelta(days=1), carrier)
        add_event(order_id, "Delayed", promised, carrier)
        add_event(order_id, "Delivered", promised + timedelta(days=2), carrier)
        billed = contracted_rate

    elif i <= 51:
        # BILLING OVERCHARGE (skew toward AeroLogix)
        carrier = "AeroLogix"
        add_event(order_id, "PickedUp", created + timedelta(days=1), carrier)
        add_event(order_id, "InTransit", created + timedelta(days=2), carrier)
        add_event(order_id, "Delivered", promised - timedelta(hours=4), carrier)
        billed = round(contracted_rate * 1.45, 2)  # 45% overcharge

    elif i <= 55:
        # STALLED SHIPMENT (last update > 48 hours before AS_OF, still in transit)
        add_event(order_id, "PickedUp", AS_OF - timedelta(days=5), carrier)
        add_event(order_id, "InTransit", AS_OF - timedelta(hours=72), carrier)
        billed = contracted_rate

    elif i <= 58:
        # CANCELLED ORDER THAT STILL GOT BILLED (or delivered = Conflict)
        status = "Cancelled"
        if i == 58:
            # Conflict: Cancelled in ERP, Delivered in tracking
            add_event(order_id, "PickedUp", created + timedelta(days=1), carrier)
            add_event(order_id, "Delivered", created + timedelta(days=3), carrier)
        billed = contracted_rate

    else:
        # DOUBLE-BILLED ORDER (two DIFFERENT invoice_ids for same order)
        carrier = "AeroLogix"
        add_event(order_id, "PickedUp", created + timedelta(days=1), carrier)
        add_event(order_id, "Delivered", promised - timedelta(hours=5), carrier)
        billed = contracted_rate
        invoices.append({
            "invoice_id": f"INV-{inv_counter:04d}",
            "order_id": order_id,
            "carrier": carrier,
            "amount": f"${billed:.2f}",
            "currency": "USD",
            "invoice_date": format_messy_date(promised + timedelta(days=1), i),
        })
        inv_counter += 1

    # Append ERP order
    orders.append({
        "order_id": order_id,
        "customer_name": customer_name,
        "customer_tier": tier,
        "carrier": carrier,
        "status": status,
        "promised_date": format_messy_date(promised, i),
        "contracted_rate": contracted_rate,
        "order_value": order_value,
        "created_at": created.isoformat(),
    })

    # Append primary invoice (mix currency formatting on some rows)
    currency = "EUR" if i % 10 == 0 else "USD"
    display_amt = f"€{round(billed / 1.08, 2)}" if currency == "EUR" else f"${billed:,.2f}"
    invoices.append({
        "invoice_id": f"INV-{inv_counter:04d}",
        "order_id": order_id,
        "carrier": carrier,
        "amount": display_amt,
        "currency": currency,
        "invoice_date": format_messy_date(promised + timedelta(days=1), i),
    })
    inv_counter += 1

# --- Inject Part A & Part B dirty data after the main loop ---
# 1. Duplicate webhooks (exact same event_id)
events.extend(events[:12])

# 2. Out-of-order tracking events
random.shuffle(events)

# 3. Duplicate ERP row
orders.append(orders[0].copy())

# 4. Orphan records (valid format, NO matching ERP order — do NOT add to `orders`)
add_event("ORD-9901", "PickedUp", AS_OF - timedelta(days=4), "AeroLogix")
add_event("ORD-9901", "InTransit", AS_OF - timedelta(days=2), "AeroLogix")
invoices.append({
    "invoice_id": f"INV-{inv_counter:04d}",
    "order_id": "ORD-9901",
    "carrier": "AeroLogix",
    "amount": "$780.00",
    "currency": "USD",
    "invoice_date": "2026-12-27",
})
inv_counter += 1

add_event("ORD-9902", "PickedUp", AS_OF - timedelta(days=3), "FastFreight")
add_event("ORD-9902", "Delivered", AS_OF - timedelta(days=1), "FastFreight")
invoices.append({
    "invoice_id": f"INV-{inv_counter:04d}",
    "order_id": "ORD-9902",
    "carrier": "FastFreight",
    "amount": "$920.00",
    "currency": "USD",
    "invoice_date": "2026-12-28",
})
inv_counter += 1

# 5. Corrupt rows for Quarantine (missing required fields or unparseable values)
orders.append({
    "order_id": "ORD-8801",
    "customer_name": "Acme Corp",
    "customer_tier": "Enterprise",
    "carrier": "",  # Missing carrier code -> Quarantine
    "status": "Active",
    "promised_date": "2026-12-20",
    "contracted_rate": 450.0,
    "order_value": 5000.0,
    "created_at": (AS_OF - timedelta(days=10)).isoformat(),
})
orders.append({
    "order_id": "ORD-8802",
    "customer_name": "BrightBox Co",
    "customer_tier": "Standard",
    "carrier": "MetroHaul",
    "status": "Active",
    "promised_date": "INVALID_DATE",  # Unparseable date -> Quarantine
    "contracted_rate": 300.0,
    "order_value": 3000.0,
    "created_at": (AS_OF - timedelta(days=10)).isoformat(),
})
invoices.append({
    "invoice_id": f"INV-{inv_counter:04d}",
    "order_id": "ORD-1005",
    "carrier": "QuickShip",
    "amount": "N/A",  # Unparseable amount -> Quarantine
    "currency": "USD",
    "invoice_date": "2026-12-25",
})
inv_counter += 1
invoices.append({
    "invoice_id": f"INV-{inv_counter:04d}",
    "order_id": "",  # Missing order_id -> Quarantine
    "carrier": "MetroHaul",
    "amount": "$400.00",
    "currency": "USD",
    "invoice_date": "2026-12-25",
})
inv_counter += 1

# Shuffle AFTER all events (including duplicates & orphans) are added
random.shuffle(events)


# --- Save all 3 files ---
out = Path("data")
out.mkdir(exist_ok=True)

pd.DataFrame(orders).to_csv(out / "erp_orders.csv", index=False)
(out / "tracking_webhooks.json").write_text(json.dumps(events, indent=2))
(out / "billing_invoices.json").write_text(json.dumps(invoices, indent=2))

print(f"Generated {len(orders)} orders, {len(events)} events, {len(invoices)} invoices")
