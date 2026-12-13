"""Member-space platform: a small, fictional slice of the members API plus the
metrics wiring. Business data is in-memory stubs so this work unit has no DB
dependency (see README "Integration points")."""
from __future__ import annotations

import uuid

from fastapi import FastAPI, HTTPException

from . import metrics
from .middleware import PrometheusMiddleware
from .settings import settings

# ---- fictional seed data (ids are UUIDs; amounts are integer cents) -----
ORG_ID = "00000000-0000-4000-8000-000000000318"
SITE_ID = "00000000-0000-4000-8000-000000000001"


def _seed_member(n: int) -> dict:
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "member-" + str(n))),
        "org_id": ORG_ID,
        "site_id": SITE_ID,
        "name": "Demo Member " + str(n),
        "membership_level": ["basic", "pro", "enterprise"][n % 3],
        "balance_cents": 1000 * (n % 7),
        "created_at": "2026-01-01T00:00:00Z",
        "created_by": ORG_ID,
        "updated_at": "2026-01-01T00:00:00Z",
        "deleted_at": None,
    }


MEMBERS = {str(n): _seed_member(n) for n in range(1, 501)}


def create_app() -> FastAPI:
    app = FastAPI(title="Member Space Platform - App Metrics", version="0.1.0")
    app.add_middleware(PrometheusMiddleware)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/api/members/{member_id}", openapi_extra={"metric_route": "/api/members/{id}"})
    async def get_member(member_id: str):
        if member_id.startswith("missing"):
            raise HTTPException(status_code=404, detail="member not found")
        member = MEMBERS.get(member_id)
        if member is None:
            if member_id.isdigit():
                # any numeric id resolves: keeps the demo deterministic
                return _seed_member(int(member_id))
            raise HTTPException(status_code=404, detail="member not found")
        return member

    @app.get("/api/members/{member_id}/orders", openapi_extra={"metric_route": "/api/members/{id}/orders"})
    async def list_member_orders(member_id: str):
        if member_id.startswith("missing"):
            raise HTTPException(status_code=404, detail="member not found")
        return {"items": [], "total": 0, "member_id": member_id}

    @app.get("/api/demo/slow")
    async def demo_slow(delay_ms: int = 120):
        """Stub used by the demo script and the dashboard to produce latency."""
        import asyncio

        await asyncio.sleep(max(0, delay_ms) / 1000.0)
        return {"slept_ms": delay_ms}

    @app.get("/api/demo/fail")
    async def demo_fail():
        """Stub that always fails: used to produce 5xx for the error-rate panel."""
        raise HTTPException(status_code=503, detail="upstream stub unavailable")

    return app


def __getattr__(name: str):
    """Lazy ASGI entry point: `app` is created on first access, so uvicorn imports
    this module exactly once and never ends up with a second copy of the
    metric collectors (a double import is what silently splits the registry)."""
    if name == "app":
        return create_app()
    raise AttributeError(name)

