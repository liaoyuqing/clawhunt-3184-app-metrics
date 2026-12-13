"""AC3: on the public path /metrics is 404; the metrics listener stays private.

The edge stand-in proves the 404 comes from the edge rule rather than from a
missing upstream: with the internal header the same path is proxied and returns
200 from the stub metrics upstream."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


class FakeAsyncClient:
    """async-context-manager stand-in for the metrics listener."""

    def __init__(self, **_kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def get(self, url: str):
        from httpx import Response

        return Response(200, text="# metrics listener stub\nhttp_requests_in_flight 0.0\n",
                        headers={"content-type": "text/plain; version=0.0.4; charset=utf-8"})


@pytest.fixture
def edge(monkeypatch):
    from app import edge_demo

    monkeypatch.setattr(edge_demo.httpx, "AsyncClient", FakeAsyncClient)
    return TestClient(edge_demo.create_edge_app(internal_token="edge-test-token",
                                                metrics_upstream="http://metrics-upstream.invalid"))


def test_public_metrics_path_returns_404(edge):
    """Public traffic (no internal header) gets 404 from the edge."""
    response = edge.get("/metrics")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_metrics_is_404_even_with_wrong_internal_header(edge):
    """A wrong token is still 404 (fail closed)."""
    response = edge.get("/metrics", headers={"X-Internal-Edge": "not-the-token"})
    assert response.status_code == 404


def test_same_path_is_200_with_internal_header(edge):
    """Control: the same path exists upstream and returns 200 through the edge."""
    response = edge.get("/metrics", headers={"X-Internal-Edge": "edge-test-token"})
    assert response.status_code == 200
    assert "http_requests_in_flight" in response.text


def test_edge_without_configured_token_never_forwards(monkeypatch):
    """With no token configured the header can never unlock the path."""
    from app import edge_demo

    monkeypatch.setattr(edge_demo.httpx, "AsyncClient", FakeAsyncClient)
    client = TestClient(edge_demo.create_edge_app(internal_token="",
                                                  metrics_upstream="http://metrics-upstream.invalid"))
    assert client.get("/metrics", headers={"X-Internal-Edge": ""}).status_code == 404


def test_nginx_config_declares_metrics_404():
    """The production edge artifact (nginx.conf) returns 404 for /metrics."""
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "nginx.conf"), "r", encoding="utf-8") as handle:
        conf = handle.read()
    assert "location = /metrics {" in conf
    assert conf.split("location = /metrics {")[1].split("}")[0].strip() == "return 404;"
    assert "location ^~ /metrics/ {" in conf

