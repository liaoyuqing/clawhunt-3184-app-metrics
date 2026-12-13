"""AC1: route label must be the route template, never the concrete id."""
from __future__ import annotations


from app import metrics


def _labels(registry, metric_name: str, attribute: str) -> list:
    """All values of `attribute` seen for a metric family, read from the registry."""
    values = []
    for metric in registry.collect():
        for sample in metric.samples:
            if sample.name == metric_name:
                values.append(sample.labels.get(attribute))
    return values


def test_route_label_is_template_after_member_request(client, registry):
    """AC1: GET /api/members/123 -> route label /api/members/{id}."""
    response = client.get("/api/members/123")
    assert response.status_code == 200
    assert response.json()["name"] == "Demo Member 123"

    routes = _labels(registry, "http_requests_total", "route")
    assert "/api/members/{id}" in routes, routes
    assert "/api/members/123" not in routes, "concrete id leaked into the label"
    assert all("/api/members/" not in r or "{" in r for r in routes), routes


def test_route_label_has_no_concrete_id_for_many_ids(client, registry):
    """Different ids must not create one label value each (cardinality guard)."""
    for member_id in ("101", "202", "303", "404"):
        client.get("/api/members/" + member_id)
    routes = set(_labels(registry, "http_requests_total", "route"))
    assert routes == {"/api/members/{id}"}, routes


def test_counter_semantics_for_ac1_request(client, registry):
    """The counters carry method, route and status_class for the AC1 request."""
    client.get("/api/members/123")
    value = registry.get_sample_value(
        "http_requests_total",
        {"method": "GET", "route": "/api/members/{id}", "status_class": "2xx"},
    )
    assert value == 1.0


def test_latency_histogram_uses_declared_buckets(client, registry):
    """Histogram buckets are exactly 0.05/0.1/0.25/0.5/1/2.5/5 and +Inf."""
    client.get("/api/members/123")
    observed = sorted(
        float(s.labels["le"])
        for m in registry.collect()
        for s in m.samples
        if s.name == "http_request_duration_seconds_bucket"
    )
    unique = sorted(set(observed))
    assert unique == [0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, float("inf")], unique
    count = registry.get_sample_value(
        "http_request_duration_seconds_count", {"method": "GET", "route": "/api/members/{id}"}
    )
    assert count == 1.0


def test_four_xx_and_five_xx_status_classes(client, registry):
    """Error classes land in the right status_class bucket."""
    assert client.get("/api/members/missing-1").status_code == 404
    assert client.get("/api/demo/fail").status_code == 503
    assert registry.get_sample_value(
        "http_requests_total", {"method": "GET", "route": "/api/members/{id}", "status_class": "4xx"}
    ) == 1.0
    assert registry.get_sample_value(
        "http_requests_total", {"method": "GET", "route": "/api/demo/fail", "status_class": "5xx"}
    ) == 1.0


def test_unmatched_path_uses_bounded_fallback_label(client, registry):
    """Unknown paths never become labels of their own (cardinality guard)."""
    client.get("/api/unknown-1/xyz")
    client.get("/api/unknown-2/abc")
    routes = set(_labels(registry, "http_requests_total", "route"))
    assert routes == {"/api/{path}"}, routes


def test_metrics_and_healthz_are_not_counted(client, registry):
    """Excluded endpoints do not change http_requests_total / in-flight."""
    client.get("/metrics")
    client.get("/healthz")
    routes = _labels(registry, "http_requests_total", "route")
    assert routes == [], routes
    assert registry.get_sample_value("http_requests_in_flight") == 0.0