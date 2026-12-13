"""Private metrics listener (default 9100, bound to the private interface only).

The public edge never routes /metrics: nginx.conf answers 404 for it (AC3), and
the offline app/edge_demo.py reproduces that rule without nginx. The optional
edge admits /metrics only with X-Internal-Edge: <DEMO_INTERNAL_TOKEN>, so the
denial is proven on the same path the real load balancer takes."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from . import metrics
from .queue_sampler import QueueSampler, list_queues, sample_queues
from .settings import settings

log = logging.getLogger("app.metrics_server")


def _redis_client_factory():
    """Fresh redis client per sampling pass (blocking I/O is fine in the thread)."""
    import redis

    return redis.Redis.from_url(settings.redis_url, db=settings.redis_db, socket_timeout=3, protocol=2)


def start_sampler(app: FastAPI) -> QueueSampler | None:
    """Start the 15s queue sampler once; disabled when QUEUE_SAMPLER=off."""
    import os

    if os.environ.get("QUEUE_SAMPLER", "on") == "off":
        return None
    if getattr(app.state, "sampler", None) is not None:
        return app.state.sampler
    sampler = QueueSampler(_redis_client_factory, interval=settings.queue_sample_interval).start()
    app.state.sampler = sampler
    return sampler


def create_metrics_app() -> FastAPI:
    app = FastAPI(title="Private metrics listener", version="0.1.0")

    @app.get("/metrics")
    async def expose_metrics():
        return Response(content=generate_latest(metrics.REGISTRY), media_type=CONTENT_TYPE_LATEST)

    @app.get("/healthz")
    async def healthz():
        sampler = getattr(app.state, "sampler", None)
        return {"status": "ok", "sampler_samples": getattr(sampler, "samples", 0)}

    @app.get("/queues")
    async def queues_snapshot():
        """Current backlog / oldest age as JSON (the dashboard fallback source)."""
        import time

        client = _redis_client_factory()
        try:
            names = list_queues(client.scan_iter(match="queue:*", count=500))
            snapshot = sample_queues(client, names)
        finally:
            client.close()
        return JSONResponse({"sampled_at": time.time(), "queues": snapshot})

    return app


metrics_app = create_metrics_app()


def __getattr__(name: str):
    """Lazy ASGI entry point: `app` starts the 15s sampler on first access (only
    the process that serves /metrics), never during a plain import."""
    if name == "app":
        start_sampler(metrics_app)
        return metrics_app
    raise AttributeError(name)


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    start_sampler(metrics_app)
    log.info("metrics listener on private interface %s:%s", settings.metrics_host, settings.metrics_port)
    uvicorn.run(metrics_app, host=settings.metrics_host, port=settings.metrics_port, log_level="info")


if __name__ == "__main__":
    main()
