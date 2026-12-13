"""Prometheus registry and all metric definitions (single source of truth).

Metric names, labels and meaning are documented in README.md (the metric table).
Every metric is created on the project-owned registry so it is reset cleanly
with prometheus_client.REGISTRY and duplicate collectors can never leak in.
"""
from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

REGISTRY = CollectorRegistry()

# --- HTTP metrics -------------------------------------------------------
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total number of HTTP requests handled by the public API.",
    ["method", "route", "status_class"],
    registry=REGISTRY,
)

# Exactly the buckets the requirement fixes; +Inf is always appended
# +Inf is always appended by the client.
DURATION_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "route"],
    buckets=DURATION_BUCKETS,
    registry=REGISTRY,
)

HTTP_REQUESTS_IN_FLIGHT = Gauge(
    "http_requests_in_flight",
    "HTTP requests currently being processed (excluding /metrics and /healthz).",
    registry=REGISTRY,
)

# --- Queue metrics ------------------------------------------------------
QUEUE_BACKLOG = Gauge(
    "queue_backlog",
    "Pending tasks in the Redis queue:{queue} key, sampled every QUEUE_SAMPLE_INTERVAL seconds.",
    ["queue"],
    registry=REGISTRY,
)

QUEUE_OLDEST_TASK_AGE_SECONDS = Gauge(
    "queue_oldest_task_age_seconds",
    "Age in seconds of the oldest pending task in Redis queue:{queue}.",
    ["queue"],
    registry=REGISTRY,
)

WORKER_JOBS_TOTAL = Counter(
    "worker_jobs_total",
    "Finished worker jobs by queue and result (success, failed, retried).",
    ["queue", "result"],
    registry=REGISTRY,
)

# --- External calls -----------------------------------------------------
EXTERNAL_CALL_DURATION_SECONDS = Histogram(
    "external_call_duration_seconds",
    "Latency of outbound calls to external systems.",
    ["target"],
    buckets=DURATION_BUCKETS,
    registry=REGISTRY,
)

EXTERNAL_TARGETS = ("wecom", "feishu", "wechat", "oss")


def observe_external_call(target: str, seconds: float) -> None:
    """Record one outbound call. An off-list target is still recorded so a typo
    does not silently drop telemetry; callers should pass one of EXTERNAL_TARGETS."""
    EXTERNAL_CALL_DURATION_SECONDS.labels(target=target).observe(seconds)