"""ASGI metrics middleware: normalised route labels, latency histogram, in-flight gauge.

Never counted: /metrics and /healthz."""
from __future__ import annotations

import time
from urllib.parse import unquote

from starlette.routing import Match

from . import metrics

EXCLUDED_PATHS = frozenset({"/metrics", "/healthz"})

# Starlette names path parameters {member_id}; the public contract (AC1)
# uses the OpenAPI-style {id}. normalise_template maps any single-segment
# parameter to {id} so the label is stable regardless of the handler name.

def normalise_template(template: str) -> str:
    """Convert a Starlette path template to the documented route label."""
    if not template:
        return template
    parts = []
    for segment in template.split("/"):
        if segment.startswith("{") and segment.endswith("}") and ":" not in segment[1:-1]:
            # {member_id} or {member_id:int}; keep converters visible as {id:int}
            parts.append("{id}")
        else:
            parts.append(segment)
    return "/".join(parts)


def _route_path(route) -> str:
    """Declared path of a route (mounts keep their prefix, children their path)."""
    path = getattr(route, "path", "") or ""
    return path


def resolve_route(scope, app):
    """Return the normalised route template (e.g. /api/members/{id}), never the raw path.

    Uses the app's own route table, so the label is exactly the declared route:
    concrete ids can never leak into the label (no high cardinality).
    """
    routes = getattr(app, "routes", None)
    if routes is None:
        routes = getattr(getattr(app, "router", None), "routes", [])
    for route in routes:
        matches = getattr(route, "matches", None)
        if matches is None:
            continue
        match, child = matches(scope)
        if match == Match.FULL:
            path = _route_path(route)
            if child is not None and getattr(route, "path", "").endswith("/") and path not in ("/",):
                pass
            return normalise_template(path)
        if match == Match.PARTIAL and child is not None:
            # mounted sub-application: resolve inside the child scope
            return resolve_route(scope, child)
    return None


def fallback_route(path: str) -> str:
    """Label for an unmatched request: first segment plus a fixed wildcard tail,
    so 404 noise (scanners, typos) cannot grow the label set without bound."""
    parts = [p for p in unquote(path).split("/") if p]
    if not parts:
        return "/"
    if len(parts) == 1:
        return "/{path}"
    return "/" + parts[0] + "/{path}"


class PrometheusMiddleware:
    """Pure ASGI middleware (also correct for streaming responses); websockets ignored.

    scope["app"] is populated by Starlette before the middleware stack runs, so the
    route table is available for the match. If it is missing, the app object this
    middleware wraps is used instead.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "/")
        if path in EXCLUDED_PATHS:
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET")
        route = resolve_route(scope, scope.get("app", self.app))
        start = time.perf_counter()
        status_holder = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        metrics.HTTP_REQUESTS_IN_FLIGHT.inc()
        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            metrics.HTTP_REQUESTS_IN_FLIGHT.dec()
            elapsed = time.perf_counter() - start
            label = route or fallback_route(path)
            status_class = str(status_holder["code"] // 100) + "xx"
            metrics.HTTP_REQUESTS_TOTAL.labels(method=method, route=label, status_class=status_class).inc()
            metrics.HTTP_REQUEST_DURATION_SECONDS.labels(method=method, route=label).observe(elapsed)