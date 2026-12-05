"""Load the customer CSV into Postgres `customers` (producer side of the customer-data CDC pipeline).

Change-only: unchanged rows produce no events. Customers missing from the CSV are deleted.
Usage:  python cdc/load_customers.py [--csv data/telco_churn.csv]
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import config, data, pgstore  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=config.CSV_PATH)
    df = data.clean(pd.read_csv(ap.parse_args().csv))[pgstore.CUSTOMER_COLUMNS]
    df = df.astype(object).where(df.notna(), None)
    stats = pgstore.replace_customers(df.to_dict("records"))
    print(f"{len(df):,} customers: {stats}")


if __name__ == "__main__":
    main()
