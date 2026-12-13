"""Minimal worker stub: consumes queue:<queue> and records worker_jobs_total.

Every job is fictional. The result is decided from the job payload so the
panel and tests are reproducible: attempt >= 2 -> retried; batch % 10 == 7 ->
failed; otherwise success."""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import uuid

from . import metrics
from .settings import LOOPBACK

STOP = {"now": False}


def enqueue_job(client, queue: str, payload: dict | None = None, attempt: int = 0,
                now: float | None = None, task_id: str | None = None) -> int:
    """Push one fictional job; returns the new backlog."""
    body = {
        "task_id": task_id or str(uuid.uuid4()),
        "kind": "member.space.sync",
        "attempt": attempt,
        "enqueued_at": now if now is not None else time.time(),
        "payload": dict(payload or {}),
    }
    client.lpush("queue:" + queue, json.dumps(body))
    return int(client.llen("queue:" + queue))


def decide_result(task: dict) -> str:
    """success / failed / retried, derived only from the job payload."""
    if int(task.get("attempt", 0)) >= 2:
        return "retried"
    payload = task.get("payload") if isinstance(task.get("payload"), dict) else {}
    batch = int(payload.get("batch", 0))
    return "failed" if batch % 10 == 7 else "success"


def run_once(client, queue: str) -> str | None:
    """Pop one job (FIFO: producer LPUSH, worker RPOP), record the result."""
    raw = client.rpop("queue:" + queue)
    if raw is None:
        return None
    try:
        task = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, TypeError):
        task = {}
    result = decide_result(task)
    metrics.WORKER_JOBS_TOTAL.labels(queue=queue, result=result).inc()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Worker stub for queue:<queue>")
    parser.add_argument("--queue", default="demo")
    parser.add_argument("--target", type=int, default=50, help="jobs to consume (0 with --drain empties it)")
    parser.add_argument("--drain", action="store_true", help="consume until the queue is empty")
    parser.add_argument("--sleep", type=float, default=0.01)
    args = parser.parse_args(argv)

    import redis

    url = os.environ.get("REDIS_URL", f"redis://{LOOPBACK}:6379/0")
    db = int(os.environ.get("REDIS_DB", "0"))
    client = redis.Redis.from_url(url, db=db, socket_timeout=5, protocol=2)
    signal.signal(signal.SIGINT, lambda *_: STOP.update(now=True))
    counts = {"success": 0, "failed": 0, "retried": 0}
    consumed = 0
    while not STOP["now"] and (args.drain or consumed < args.target):
        result = run_once(client, args.queue)
        if result is None:
            break
        counts[result] += 1
        consumed += 1
        if args.sleep:
            time.sleep(args.sleep)
    print("queue=" + args.queue)
    print("consumed=" + str(consumed))
    for key in ("success", "failed", "retried"):
        print("result_" + key + "=" + str(counts[key]))
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
