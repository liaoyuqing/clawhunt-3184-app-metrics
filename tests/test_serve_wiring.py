"""Wiring: one process, one registry, so public traffic reaches /metrics."""
from __future__ import annotations


def test_public_app_and_private_metrics_share_one_registry(registry):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.metrics_server import create_metrics_app

    public = TestClient(create_app())
    assert public.get("/api/members/123").status_code == 200

    exposition = TestClient(create_metrics_app()).get("/metrics").text
    assert 'http_requests_total{method="GET",route="/api/members/{id}",status_class="2xx"} 1.0' in exposition
    assert "http_requests_in_flight 0.0" in exposition


def test_metrics_listener_binds_loopback_by_default():
    import ipaddress

    from app.settings import LOOPBACK, Settings

    assert Settings().metrics_host == LOOPBACK
    assert ipaddress.ip_address(Settings().metrics_host).is_loopback
    assert Settings().metrics_port == 9100
