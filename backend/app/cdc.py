"""Shared helpers for the Debezium/Kafka consumers (cdc/*.py) and the backend's /api/cdc/status endpoint.

Debezium (JSON converter, schemas disabled) publishes one message per changed row:
    key   {"customer_id": "..."}  or  {"doc_name": "...", "page": 3}
    value {"before": {...} | null, "after": {...} | null, "op": "r|c|u|d", "source": {"ts_ms": ...}, ...}
    op r = snapshot read, c = insert, u = update, d = delete; a null value is a Kafka tombstone (skipped).
"""
import json
import os
import time
from datetime import datetime, timezone

from . import config


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_event(value: bytes | None) -> dict | None:
    if value is None:
        return None  # tombstone after a delete; the delete event itself carries the data
    ev = json.loads(value)
    return {"op": ev.get("op"), "before": ev.get("before"), "after": ev.get("after"),
            "ts_ms": (ev.get("source") or {}).get("ts_ms") or ev.get("ts_ms") or 0}


def make_consumer(group_id: str, topics: list[str], rebuild: bool = False, log=print):
    """Kafka consumer with manual commits (at-least-once). rebuild=True replays the topics from the beginning
    on the first assignment only (later rebalances keep their committed offsets)."""
    from confluent_kafka import OFFSET_BEGINNING, Consumer

    consumer = Consumer({"bootstrap.servers": config.KAFKA_BOOTSTRAP, "group.id": group_id,
                         "auto.offset.reset": "earliest", "enable.auto.commit": False})
    first = [rebuild]

    def on_assign(c, partitions):
        if first[0]:
            for p in partitions:
                p.offset = OFFSET_BEGINNING
            first[0] = False
        c.assign(partitions)
        log(f"assigned partitions {[p.partition for p in partitions]} of {topics}")

    consumer.subscribe(topics, on_assign=on_assign)
    return consumer


def poll_batch(consumer, log=print, max_messages: int = 500, timeout: float = 1.0) -> tuple[list[dict], bool]:
    """Returns (parsed events, got_any_message). Tombstones count as messages but produce no event."""
    from confluent_kafka import KafkaError

    events, got = [], False
    for m in consumer.consume(num_messages=max_messages, timeout=timeout):
        if m.error():
            if m.error().code() != KafkaError.UNKNOWN_TOPIC_OR_PART:
                log(f"kafka error: {m.error()}")
            continue
        got = True
        ev = parse_event(m.value())
        if ev:
            events.append(ev)
    return events, got


class StateFile:
    """Small JSON status file a consumer keeps up to date; the backend serves it to the UI."""

    def __init__(self, name: str, defaults: dict):
        config.CDC_STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.path = config.CDC_STATE_DIR / f"{name}.json"
        self.data = {**defaults, **(read_state(name) or {})}

    def push(self, key: str, item: dict, limit: int = 30) -> None:
        self.data[key] = ([item] + list(self.data.get(key) or []))[:limit]

    def save(self) -> None:
        self.data["updated_at"] = now_iso()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, self.path)


def read_state(name: str) -> dict | None:
    p = config.CDC_STATE_DIR / f"{name}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def lag_seconds(ts_ms: int) -> float:
    return round(time.time() - ts_ms / 1000, 2) if ts_ms else 0.0
