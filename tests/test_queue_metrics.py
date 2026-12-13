"""Queue metrics: backlog, oldest age, worker results, 15s sampling."""
from __future__ import annotations

import json
import time


from app import metrics
from app.queue_sampler import enqueue_task, sample_queues


def test_500_tasks_are_counted_in_backlog(fake_redis, registry):
    "AC2 core: 500 staged tasks -> queue_backlog{queue=demo} == 500 after sampling."""
    for i in range(500):
        enqueue_task(fake_redis, "demo", "task-" + str(i), {"payload": {"batch": i}}, now=1000.0)
    snapshot = sample_queues(fake_redis, ["demo"])
    assert snapshot["demo"]["backlog"] == 500
    assert registry.get_sample_value("queue_backlog", {"queue": "demo"}) == 500.0


def test_oldest_task_age_uses_enqueued_at(fake_redis, monkeypatch, registry):
    "Oldest age = now - enqueued_at of the list tail (insertion order)."""
    monkeypatch.setattr(time, "time", lambda: 2000.0)
    enqueue_task(fake_redis, "demo", "old", {"payload": {}}, now=1900.0)
    enqueue_task(fake_redis, "demo", "new", {"payload": {}}, now=1990.0)
    snapshot = sample_queues(fake_redis, ["demo"])
    assert snapshot["demo"]["oldest_age_seconds"] == 100.0
    assert registry.get_sample_value("queue_oldest_task_age_seconds", {"queue": "demo"}) == 100.0


def test_queue_discovery_is_limited_to_queue_prefix(fake_redis, registry):
    "Only queue:* keys become labels; other keys are ignored."""
    enqueue_task(fake_redis, "demo", "a", now=1000.0)
    enqueue_task(fake_redis, "emails", "b", now=1000.0)
    fake_redis.lpush("session:abc", "x")
    fake_redis.lpush("queue:", "x")
    snapshot = sample_queues(fake_redis)
    assert sorted(snapshot) == ["demo", "emails"]
    assert registry.get_sample_value("queue_backlog", {"queue": "session:abc"}) is None


def test_worker_jobs_total_results(fake_redis, registry):
    "worker_jobs_total{queue,result} counts success/failed/retried."""
    from app.worker_stub import enqueue_job, run_once

    results = []
    for attempt in (0, 1):
        for batch in range(8):
            enqueue_job(fake_redis, "demo", payload={"batch": batch}, attempt=attempt)
    for _ in range(16):
        results.append(run_once(fake_redis, "demo"))
    failed_copies = results.count("failed")
    success_copies = results.count("success")
    assert failed_copies == 2, results
    assert success_copies == 14, results


def test_retried_result_when_attempt_two(fake_redis, registry):
    "attempt >= 2 is counted as retried, not success."""
    from app.worker_stub import enqueue_job, run_once

    enqueue_job(fake_redis, "demo", payload={"batch": 3}, attempt=2)
    assert run_once(fake_redis, "demo") == "retried"
    assert registry.get_sample_value("worker_jobs_total", {"queue": "demo", "result": "retried"}) == 1.0


def test_sampler_period_is_15_seconds_by_default():
    "The queue sampler runs every 15 s unless QUEUE_SAMPLE_INTERVAL overrides it."""
    from app.queue_sampler import QueueSampler

    sampler = QueueSampler(lambda: None)
    assert sampler.interval == 15


def test_sampler_survives_redis_outage():
    "A dead Redis must never crash or block the metrics listener."""
    from app.queue_sampler import QueueSampler

    def broken():
        raise ConnectionError("redis down")

    sampler = QueueSampler(broken, interval=1)
    assert sampler.sample_once() == {}
    assert sampler.last_error == "ConnectionError"