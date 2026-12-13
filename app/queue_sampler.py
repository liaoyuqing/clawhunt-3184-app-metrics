"""Queue backlog sampler.

Every QUEUE_SAMPLE_INTERVAL seconds it scans Redis keys queue:* and publishes
queue_backlog{queue} and queue_oldest_task_age_seconds{queue}.

Task payloads are JSON objects written by enqueue_task(); the pending-task count
comes from the Redis list length (LPUSH producer / BRPOP worker pattern), and the
oldest age from the enqueued_at of the list tail. Plain non-JSON payloads still
count towards the backlog; only the age then falls back to the key TTL, else 0.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable, Iterable

from . import metrics

log = logging.getLogger("app.queue_sampler")


def enqueue_task(client, queue: str, task_id: str, payload: dict | None = None, now: float | None = None) -> int:
    """Append one task to queue:<queue>. Returns the new backlog."""
    body = dict(payload or {})
    body["task_id"] = task_id
    body["enqueued_at"] = now if now is not None else time.time()
    key = "queue:" + queue
    client.lpush(key, json.dumps(body))
    return int(client.llen(key))


def sample_queues(client, queues: list | None = None) -> dict:
    """One sampling pass; publishes both gauges and returns {queue: {backlog, oldest_age_seconds}}."""
    if queues is None:
        queues = list_queues(client.scan_iter(match="queue:*", count=500))
    result = {}
    for queue in queues:
        key = "queue:" + queue
        backlog = int(client.llen(key))
        metrics.QUEUE_BACKLOG.labels(queue=queue).set(backlog)
        age = oldest_age_seconds(client, key, backlog)
        metrics.QUEUE_OLDEST_TASK_AGE_SECONDS.labels(queue=queue).set(age)
        result[queue] = {"backlog": backlog, "oldest_age_seconds": age}
    return result



def list_queues(keys: Iterable) -> list:
    """Map Redis keys queue:<name> to <name>, skipping the bare prefix."""
    names = []
    for raw in keys:
        key = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        if key.startswith("queue:") and len(key) > len("queue:"):
            names.append(key[len("queue:"):])
    return sorted(set(names))


def oldest_age_seconds(client, key: str, list_len: int) -> float:
    """Age of the oldest pending task on a list queue (tail), else 0."""
    if list_len <= 0:
        return 0.0
    tail = client.lindex(key, -1)
    now = time.time()
    if tail is None:
        return 0.0
    try:
        text = tail.decode("utf-8") if isinstance(tail, bytes) else tail
        enqueued_at = float(json.loads(text).get("enqueued_at", 0)) if text.startswith("{") else 0.0
    except (ValueError, TypeError, AttributeError):
        enqueued_at = 0.0
    if enqueued_at <= 0:
        ttl = client.ttl(key)
        if isinstance(ttl, int) and ttl > 0:
            return float(ttl)
        return 0.0
    return max(0.0, now - enqueued_at)


class QueueSampler:
    """Background thread that samples every `interval` seconds using `client_factory()`."""
    def __init__(self, client_factory: Callable, interval: int = 15, clock: Callable = time.monotonic):
        self.client_factory = client_factory
        self.interval = max(1, int(interval))
        self.clock = clock
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="queue-sampler", daemon=True)
        self.samples = 0
        self.last_error = None

    def start(self) -> "QueueSampler":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)

    def sample_once(self) -> dict:
        """One pass with a fresh client; never raises (metrics must not break the app).
        """
        try:
            client = self.client_factory()
            try:
                return sample_queues(client)
            finally:
                close = getattr(client, "close", None)
                if callable(close):
                    close()
        except Exception as exc:  # noqa: BLE001 - telemetry must not crash
            self.last_error = type(exc).__name__
            log.warning("queue sample failed: %s", type(exc).__name__)
            return {}

    def _run(self) -> None:
        while not self._stop.is_set():
            started = self.clock()
            self.sample_once()
            self.samples += 1
            spent = self.clock() - started
            self._stop.wait(max(0.0, self.interval - spent))