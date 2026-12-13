"""Write simulated tasks into Redis queue:<queue> (default queue:demo) and print
the resulting backlog, so the dashboard screenshot for AC2 traces to one command.
Payloads are fictional JSON jobs with enqueued_at (for queue_oldest_task_age_seconds).

Usage:  python scripts/simulate_backlog.py --count 500 --queue demo [--reset]
Env:    REDIS_URL (default: Redis on the loopback interface, port 6379), REDIS_DB (default 0)
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.worker_stub import enqueue_job  # noqa: E402
from app.settings import LOOPBACK  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed a Redis task queue with fictional jobs")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--queue", default="demo")
    parser.add_argument("--reset", action="store_true", help="delete queue:<queue> first")
    parser.add_argument("--stagger-seconds", type=float, default=0.0,
                        help="spread enqueued_at over this many seconds (oldest-age demo)")
    args = parser.parse_args(argv)

    import redis

    url = os.environ.get("REDIS_URL", f"redis://{LOOPBACK}:6379/0")
    db = int(os.environ.get("REDIS_DB", "0"))
    client = redis.Redis.from_url(url, db=db, socket_timeout=5, protocol=2)
    key = "queue:" + args.queue
    if args.reset:
        client.delete(key)
    now = time.time()
    for i in range(args.count):
        drift = (args.stagger_seconds * (args.count - 1 - i) / max(1, args.count - 1)) if args.stagger_seconds else 0.0
        enqueue_job(client, args.queue, payload={"batch": i}, now=now - drift)
    from app.queue_sampler import sample_queues

    snapshot = sample_queues(client, [args.queue])[args.queue]
    print("queue=" + args.queue)
    print("requested=" + str(args.count))
    print("backlog=" + str(snapshot["backlog"]))
    print("oldest_age_seconds=" + str(round(snapshot["oldest_age_seconds"], 3)))
    client.close()
    return 0 if snapshot["backlog"] >= args.count else 2


if __name__ == "__main__":
    sys.exit(main())
