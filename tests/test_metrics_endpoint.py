"""Metrics endpoint, excluded paths, external calls and dashboard snapshot."""
from __future__ import annotations


from app import metrics


def test_metrics_exposition_contains_all_declared_families(registry):
    """Every declared metric name is present in the exposition (README table)."""
    from fastapi.testclient import TestClient

    from app.metrics_server import create_metrics_app

    client = TestClient(create_metrics_app())
    metrics.QUEUE_BACKLOG.labels(queue="demo").set(500)
    metrics.QUEUE_OLDEST_TASK_AGE_SECONDS.labels(queue="demo").set(42.0)
    metrics.HTTP_REQUESTS_TOTAL.labels(method='GET', route='/api/members/{id}', status_class="2xx").inc()
    body = client.get("/metrics").text
    for name in (
        "http_requests_total", "http_request_duration_seconds", "http_requests_in_flight",
        "queue_backlog", "queue_oldest_task_age_seconds", "worker_jobs_total",
        "external_call_duration_seconds",
    ):
        assert name in body, name
    assert 'queue_backlog{queue="demo"} 500.0' in body


def test_metrics_endpoint_answers_200_text(registry):
    """The private listener serves text/plain Prometheus exposition."""
    from fastapi.testclient import TestClient

    from app.metrics_server import create_metrics_app

    response = TestClient(create_metrics_app()).get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")


def test_external_call_duration_targets(registry):
    """external_call_duration_seconds records only the four declared targets."""
    for target in metrics.EXTERNAL_TARGETS:
        metrics.observe_external_call(target, 0.12)
    for target in metrics.EXTERNAL_TARGETS:
        assert registry.get_sample_value("external_call_duration_seconds_count", {"target": target}) == 1.0
    assert metrics.EXTERNAL_TARGETS == ("wecom", "feishu", "wechat", "oss")


def test_in_flight_returns_to_zero_and_is_not_counted_for_metrics(client, registry):
    """The in-flight gauge is a live gauge: zero when idle."""
    client.get("/api/members/1")
    client.get("/metrics")
    client.get("/healthz")
    assert metrics.HTTP_REQUESTS_IN_FLIGHT._value.get() == 0.0


def test_scrape_snapshot_computes_percentiles_and_rankings(registry):
    """scripts/scrape_metrics.build_snapshot turns exposition into the panel JSON."""
    from scripts.scrape_metrics import build_snapshot

    raw = "\n".join([
        "# TYPE http_requests_total counter",
        "http_requests_total{method=\"GET\",route=\"/api/members/{id}\",status_class=\"2xx\"} 90.0",
        "http_requests_total{method=\"GET\",route=\"/api/members/{id}\",status_class=\"5xx\"} 10.0",
        "http_requests_total{method=\"GET\",route=\"/api/demo/slow\",status_class=\"2xx\"} 20.0",
        "# TYPE http_request_duration_seconds histogram",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"0.05\"} 50.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"0.1\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"0.25\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"0.5\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"1.0\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"2.5\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"5.0\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/members/{id}\",le=\"+Inf\"} 100.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"0.05\"} 0.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"0.1\"} 0.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"0.25\"} 2.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"0.5\"} 20.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"1.0\"} 20.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"2.5\"} 20.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"5.0\"} 20.0",
        "http_request_duration_seconds_bucket{method=\"GET\",route=\"/api/demo/slow\",le=\"+Inf\"} 20.0",
        "http_request_duration_seconds_count{method=\"GET\",route=\"/api/members/{id}\"} 100.0",
        "http_request_duration_seconds_sum{method=\"GET\",route=\"/api/members/{id}\"} 4.0",
        "http_request_duration_seconds_count{method=\"GET\",route=\"/api/demo/slow\"} 20.0",
        "http_request_duration_seconds_sum{method=\"GET\",route=\"/api/demo/slow\"} 5.0",
        "# TYPE queue_backlog gauge",
        "queue_backlog{queue=\"demo\"} 500.0",
        "# TYPE queue_oldest_task_age_seconds gauge",
        "queue_oldest_task_age_seconds{queue=\"demo\"} 12.5",
    ])
    snap = build_snapshot(raw, {"demo": {"backlog": 500, "oldest_age_seconds": 12.5}})
    assert snap["overall"]["requests"] == 120.0
    assert round(snap["overall"]["error_rate_5xx"], 4) == round(10 / 120, 4)
    # app-wide percentiles merge the cumulative buckets of both routes
    assert snap["overall"]["p50"] is not None
    assert snap["overall"]["p95"] > 0.25
    slow0 = snap["top_slow_routes"][0]
    assert slow0["route"] == "/api/demo/slow"
    assert slow0["p95"] is not None and slow0["p95"] > 0.25
    assert snap["top_error_routes"][0]["route"] == "/api/members/{id}"
    assert snap["queues"][0] == {"queue": "demo", "backlog": 500, "oldest_age_seconds": 12.5, "worker_jobs": {}}