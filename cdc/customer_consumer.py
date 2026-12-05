"""Customer-data CDC consumer: Kafka topic churn.public.customers -> analytics SQLite + live KPIs + alerts.

For each batch it:
  1. applies the latest change per customer to data/telco.db (the database the SQL/Python agents and the
     churn model read), adding the derived columns churned and tenure_group,
  2. records notable events (a paying customer churning, a contract change, a price change),
  3. recomputes the live churn KPI and, when an alert rule fires, asks the backend to run the automated
     churn analysis (POST /api/auto-analysis/trigger):
       - the churn rate crosses the corporate target (CHURN_TARGET_PCT, from the KPI Handbook), or
       - it has risen by ALERT_DELTA_PTS points since the last automated review,
     at most once per ALERT_COOLDOWN_S. The initial snapshot (op = r) only sets the baseline.
Offsets are committed after SQLite accepted the batch (at-least-once; replays are idempotent upserts).

Usage:  python cdc/customer_consumer.py [--rebuild]
"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import cdc, config, data  # noqa: E402

GROUP_ID = "churn-customer-consumer"
WATCHED = ["churn", "contract", "monthly_charges", "payment_method", "internet_service", "tech_support"]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def post_trigger(reason: str) -> tuple[bool, str]:
    req = urllib.request.Request(f"{config.BACKEND_URL}/api/auto-analysis/trigger",
                                 data=json.dumps({"reason": reason}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return True, json.loads(r.read() or b"{}").get("status", "started")
    except Exception as e:  # backend down or a run already in progress: record it, don't crash the consumer
        return False, f"{type(e).__name__}: {e}"


def describe(e: dict) -> dict:
    before, after = e.get("before") or {}, e.get("after") or {}
    row = after or before
    item = {"at": cdc.now_iso(), "op": e["op"], "customer_id": row.get("customer_id"), "changes": {}}
    if e["op"] in ("u",) and before:
        item["changes"] = {c: [before.get(c), after.get(c)] for c in WATCHED if before.get(c) != after.get(c)}
    return item


class CustomerConsumer:
    def __init__(self, trigger=post_trigger):
        self.trigger = trigger
        self.state = cdc.StateFile("customer_consumer", {
            "events": 0, "batches": 0, "upserted": 0, "deleted": 0, "baseline_rate": None, "prev_rate": None,
            "last_trigger_ts": 0, "recent": [], "notable": [], "alerts": []})

    def check_alert(self, rate: float, snapshot_only: bool) -> dict | None:
        st, target = self.state.data, config.CHURN_TARGET_PCT
        if snapshot_only or st["baseline_rate"] is None:  # initial snapshot / first live batch sets the baseline
            st["baseline_rate"] = st["prev_rate"] = rate
            return None
        reasons = []
        if st["prev_rate"] is not None and st["prev_rate"] <= target < rate:
            reasons.append(f"churn rate crossed the {target:g}% target ({st['prev_rate']}% -> {rate}%)")
        if rate - st["baseline_rate"] >= config.ALERT_DELTA_PTS:
            reasons.append(f"churn rate rose {rate - st['baseline_rate']:.2f} pts since the last automated review "
                           f"({st['baseline_rate']}% -> {rate}%)")
        st["prev_rate"] = rate
        if not reasons:
            return None
        alert = {"at": cdc.now_iso(), "rate": rate, "reason": "; ".join(reasons)}
        if time.time() - st["last_trigger_ts"] < config.ALERT_COOLDOWN_S:
            alert["action"] = f"suppressed (cooldown {config.ALERT_COOLDOWN_S:.0f}s)"
        else:
            ok, detail = self.trigger("CDC alert: " + alert["reason"])
            alert["action"] = f"automated analysis {detail}" if ok else f"trigger failed: {detail}"
            if ok:
                st["last_trigger_ts"], st["baseline_rate"] = time.time(), rate
        self.state.push("alerts", alert, limit=20)
        return alert

    def handle(self, events: list[dict]) -> dict | None:
        changes, newest, ops = {}, 0, set()
        for e in events:
            row = e["before"] if e["op"] == "d" else e["after"]
            if not row:
                continue
            changes[row["customer_id"]] = None if e["op"] == "d" else row
            newest, ops = max(newest, e["ts_ms"]), ops | {e["op"]}
            if e["op"] != "r":
                item = describe(e)
                self.state.push("recent", item, limit=40)
                ch = item["changes"]
                if ch.get("churn") == ["No", "Yes"]:
                    self.state.push("notable", {**item, "kind": "churned",
                                                "monthly_charges": (e["after"] or {}).get("monthly_charges"),
                                                "contract": (e["after"] or {}).get("contract")}, limit=20)
                elif "contract" in ch:
                    self.state.push("notable", {**item, "kind": "contract change"}, limit=20)
        if not changes:
            return None
        stats = data.apply_customer_changes(changes)
        k = data.kpis()
        alert = self.check_alert(k["churn_rate_pct"], snapshot_only=ops <= {"r"})
        st = self.state.data
        st["events"] += len(events)
        st["batches"] += 1
        st["upserted"] += stats["upserted"]
        st["deleted"] += stats["deleted"]
        st.update(kpis=k, last_lag_s=cdc.lag_seconds(newest), last_batch_at=cdc.now_iso(),
                  snapshot_done=st.get("snapshot_done") or not ops <= {"r"})
        self.state.save()
        return {**stats, "kpis": k, "alert": alert}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="replay the whole topic (re-applies every customer)")
    ap.add_argument("--idle-exit", type=float, default=0)
    args = ap.parse_args()

    data.ensure_db()
    consumer_obj = CustomerConsumer()
    consumer = cdc.make_consumer(GROUP_ID, [config.CDC_CUSTOMER_TOPIC], rebuild=args.rebuild, log=log)
    consumer_obj.state.data["status"] = "running"
    consumer_obj.state.save()
    log(f"consuming {config.CDC_CUSTOMER_TOPIC} from {config.KAFKA_BOOTSTRAP} -> {config.DB_PATH.name}; "
        f"alerts at target {config.CHURN_TARGET_PCT:g}% or +{config.ALERT_DELTA_PTS} pts")
    last = time.monotonic()
    try:
        while True:
            events, got = cdc.poll_batch(consumer, log=log)
            if events:
                r = consumer_obj.handle(events)
                if r:
                    log(f"{len(events)} event(s): upserted {r['upserted']}, deleted {r['deleted']}; churn "
                        f"{r['kpis']['churn_rate_pct']}% of {r['kpis']['customers']:,}; lag "
                        f"{consumer_obj.state.data['last_lag_s']}s" + (f"; ALERT {r['alert']['reason']} -> "
                                                                         f"{r['alert']['action']}" if r["alert"] else ""))
            if got:
                consumer.commit(asynchronous=False)
                last = time.monotonic()
            if args.idle_exit and time.monotonic() - last > args.idle_exit:
                break
    except KeyboardInterrupt:
        log("stopping")
    finally:
        consumer_obj.state.data["status"] = "stopped"
        consumer_obj.state.save()
        consumer.close()


if __name__ == "__main__":
    main()
