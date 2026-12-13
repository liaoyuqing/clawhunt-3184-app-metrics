"""Shared fixtures: an isolated metric registry per test and an in-memory Redis."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

METRIC_ATTRS = (
    "HTTP_REQUESTS_TOTAL",
    "HTTP_REQUEST_DURATION_SECONDS",
    "HTTP_REQUESTS_IN_FLIGHT",
    "QUEUE_BACKLOG",
    "QUEUE_OLDEST_TASK_AGE_SECONDS",
    "WORKER_JOBS_TOTAL",
    "EXTERNAL_CALL_DURATION_SECONDS",
)


@pytest.fixture
def registry(monkeypatch):
    """Fresh metric objects on a private registry, so tests never share counters.

    The app modules import the registry object, so only the per-module REGISTRY
    binding is swapped; collectors are rebuilt on it with the same names, labels
    and buckets, keeping the test isolated and the production wiring untouched.
    """
    from prometheus_client import CollectorRegistry

    from app import metrics as app_metrics
    from app import middleware as app_middleware
    from app import metrics_server as app_metrics_server
    from app import worker_stub as app_worker_stub

    fresh = CollectorRegistry()
    for name in METRIC_ATTRS:
        metric = getattr(app_metrics, name)
        rebuilt = type(metric)(
            metric._name,  # noqa: SLF001 - type() wants the stripped name
            metric._documentation,  # noqa: SLF001
            list(metric._labelnames),  # noqa: SLF001
            registry=fresh,
            **({"buckets": metric._kwargs["buckets"]} if "buckets" in metric._kwargs else {}),  # noqa: SLF001
        )
        monkeypatch.setattr(app_metrics, name, rebuilt)
    monkeypatch.setattr(app_metrics, "REGISTRY", fresh)
    for module in (app_middleware, app_metrics_server, app_worker_stub):
        if hasattr(module, "REGISTRY"):
            monkeypatch.setattr(module, "REGISTRY", fresh)
    return fresh


class FakeRedis:
    """Tiny in-process stand-in for the redis-py list API used by the sampler."""

    def __init__(self):
        self.lists: dict = {}

    def lpush(self, key: str, *values):
        bucket = self.lists.setdefault(key, [])
        for value in values:
            bucket.insert(0, value.encode("utf-8") if isinstance(value, str) else value)
        return len(bucket)

    def rpop(self, key: str):
        bucket = self.lists.get(key) or []
        return bucket.pop() if bucket else None

    def llen(self, key: str) -> int:
        return len(self.lists.get(key) or [])

    def lindex(self, key: str, index: int):
        bucket = self.lists.get(key) or []
        try:
            return bucket[index]
        except IndexError:
            return None

    def ttl(self, key: str) -> int:
        return -1

    def scan_iter(self, match: str = "*", count: int = 100):
        prefix = match.rstrip("*")
        for key in sorted(self.lists):
            if key.startswith(prefix):
                yield key.encode("utf-8")

    def delete(self, key: str) -> int:
        return 1 if self.lists.pop(key, None) is not None else 0

    def close(self) -> None:
        return None


@pytest.fixture
def fake_redis():
    return FakeRedis()


@pytest.fixture
def client(registry):
    """TestClient over the public app, wired to the isolated registry."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app())