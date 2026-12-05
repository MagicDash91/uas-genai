"""Register (or update) the Debezium Postgres connector in Kafka Connect, then wait until it runs.

Idempotent: PUT /connectors/<name>/config creates the connector or replaces its config.
Usage:  python cdc/register_connector.py [--connect http://localhost:8083]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import requests

NAME = "churn-cdc"
CONFIG = Path(__file__).with_name("connector.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--connect", default="http://localhost:8083")
    url = ap.parse_args().connect.rstrip("/")

    for _ in range(60):  # Kafka Connect takes a while to start
        try:
            requests.get(f"{url}/connectors", timeout=5).raise_for_status()
            break
        except requests.RequestException:
            time.sleep(3)
    else:
        sys.exit(f"Kafka Connect is not reachable at {url}")

    r = requests.put(f"{url}/connectors/{NAME}/config", json=json.loads(CONFIG.read_text()), timeout=30)
    if r.status_code >= 400:
        sys.exit(f"Connect rejected the config ({r.status_code}): {r.text}")
    print(f"connector {NAME}: {'created' if r.status_code == 201 else 'updated'}")

    status = {}
    for _ in range(40):
        status = requests.get(f"{url}/connectors/{NAME}/status", timeout=10).json()
        states = [status.get("connector", {}).get("state")] + [t.get("state") for t in status.get("tasks", [])]
        if "FAILED" in states:
            trace = next((t.get("trace", "") for t in status.get("tasks", []) if t.get("state") == "FAILED"), "")
            sys.exit(f"connector failed: {states}\n{trace[:2000]}")
        if status.get("tasks") and all(s == "RUNNING" for s in states):
            print(f"connector {NAME}: RUNNING ({len(status['tasks'])} task)")
            return
        time.sleep(3)
    sys.exit(f"connector did not reach RUNNING: {status}")


if __name__ == "__main__":
    main()
