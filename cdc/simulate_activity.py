"""Simulate live customer activity in Postgres so the customer CDC pipeline has something to stream.

Each tick writes one realistic change (biased towards the real churn drivers so the KPI moves):
  churn           an active month-to-month / fiber / electronic-check customer cancels   (weight 0.55)
  contract        an active month-to-month customer upgrades to a one-year contract     (weight 0.15)
  price           an active customer's monthly charges go up 10%                        (weight 0.15)
  new customer    a brand-new month-to-month customer signs up                          (weight 0.15)
Usage:  python cdc/simulate_activity.py [--events 40] [--interval 1.5] [--seed 7]
"""
import argparse
import random
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import pgstore  # noqa: E402

RISKY = ("churn = 'No' AND contract = 'Month-to-month' AND "
         "(internet_service = 'Fiber optic' OR payment_method = 'Electronic check')")


def churn_one() -> str:
    c = pgstore.fetch_customers(RISKY) or pgstore.fetch_customers("churn = 'No'")
    if not c:
        return "no active customers left"
    pgstore.update_customer(c[0]["customer_id"], {"churn": "Yes"})
    return f"{c[0]['customer_id']} churned ({c[0]['contract']}, {c[0]['internet_service']}, ${c[0]['monthly_charges']}/mo)"


def upgrade_one() -> str:
    c = pgstore.fetch_customers("churn = 'No' AND contract = 'Month-to-month' AND tenure_months >= 3")
    if not c:
        return "nobody to upgrade"
    pgstore.update_customer(c[0]["customer_id"], {"contract": "One year"})
    return f"{c[0]['customer_id']} upgraded Month-to-month -> One year (play R1)"


def price_one() -> str:
    c = pgstore.fetch_customers("churn = 'No'")
    if not c:
        return "no active customers"
    new = round(c[0]["monthly_charges"] * 1.10, 2)
    pgstore.update_customer(c[0]["customer_id"], {"monthly_charges": new})
    return f"{c[0]['customer_id']} monthly charges ${c[0]['monthly_charges']} -> ${new}"


def new_one(rng: random.Random) -> str:
    cid = f"{rng.randint(1000, 9999)}-SIM{uuid.uuid4().hex[:2].upper()}"
    charges = round(rng.uniform(45, 105), 2)
    row = {"customer_id": cid, "gender": rng.choice(["Male", "Female"]), "senior_citizen": 0, "partner": "No",
           "dependents": "No", "tenure_months": 1, "phone_service": "Yes", "multiple_lines": "No",
           "internet_service": rng.choice(["Fiber optic", "DSL"]), "online_security": "No", "online_backup": "No",
           "device_protection": "No", "tech_support": "No", "streaming_tv": "No", "streaming_movies": "No",
           "contract": "Month-to-month", "paperless_billing": "Yes", "payment_method": "Electronic check",
           "monthly_charges": charges, "total_charges": charges, "churn": "No"}
    pgstore.upsert_customers([row])
    return f"new customer {cid} ({row['internet_service']}, ${charges}/mo)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=40)
    ap.add_argument("--interval", type=float, default=1.5)
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    actions = [("churn", 0.55, churn_one), ("contract", 0.15, upgrade_one), ("price", 0.15, price_one),
               ("new", 0.15, lambda: new_one(rng))]
    for i in range(1, args.events + 1):
        name, _, fn = rng.choices(actions, weights=[a[1] for a in actions])[0]
        print(f"[{i:>3}/{args.events}] {name:<8} {fn()}", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
