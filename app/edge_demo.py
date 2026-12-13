"""Offline stand-in for the public edge (reverse proxy / load-balancer rule).

Production artifact: nginx.conf in this repo -- `location /metrics` returns 404
before proxying, and the metrics listener is never published. This app plays
the same role when nginx is not installed locally, and it also fronts the app.

Proof that the edge, not the upstream, produces the 404: the path is not
statically refused. With the internal header X-Internal-Edge (value from the
environment variable DEMO_INTERNAL_TOKEN) the same path is proxied to the
upstream metrics listener and returns 200. scripts/demo_ac3.ps1 runs both.
"""
from __future__ import annotations

import os

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from app.settings import LOOPBACK

METRICS_UPSTREAM = os.environ.get("METRICS_UPSTREAM", f"http://{LOOPBACK}:9100")
APP_UPSTREAM = os.environ.get("APP_UPSTREAM", f"http://{LOOPBACK}:8000")


def create_edge_app(internal_token: str | None = None,
                    metrics_upstream: str | None = None,
                    app_upstream: str | None = None) -> FastAPI:
    token = internal_token if internal_token is not None else os.environ.get("DEMO_INTERNAL_TOKEN", "")
    metrics_url = (metrics_upstream or METRICS_UPSTREAM).rstrip("/") + "/metrics"
    app_url = (app_upstream or APP_UPSTREAM).rstrip("/")
    app = FastAPI(title="Public edge (offline demo)", version="0.1.0")

    @app.api_route("/metrics", methods=["GET", "HEAD", "POST"])
    async def metrics_at_edge(request: Request):
        supplied = request.headers.get("x-internal-edge", "")
        if token and supplied and supplied == token:
            async with httpx.AsyncClient(timeout=5) as client:
                upstream_resp = await client.get(metrics_url)
            return Response(content=upstream_resp.content, status_code=upstream_resp.status_code,
                            media_type="text/plain; version=0.0.4; charset=utf-8")
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    async def passthrough(path: str, request: Request):
        async with httpx.AsyncClient(timeout=5) as client:
            upstream_resp = await client.request(request.method, app_url + "/" + path,
                                                headers={"accept": request.headers.get("accept", "*/*")})
        return Response(content=upstream_resp.content, status_code=upstream_resp.status_code,
                        media_type=upstream_resp.headers.get("content-type", "application/json"))

    return app


edge_app = create_edge_app()
