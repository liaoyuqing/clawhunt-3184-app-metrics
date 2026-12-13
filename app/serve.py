"""Single-process entry point: public API + private metrics listener.

Both ASGI apps run inside this one process, so they share app.metrics.REGISTRY:
requests handled on the public port are visible on the private /metrics
endpoint. The metrics listener binds the private interface only; the public
edge (nginx.conf or app/edge_demo.py) never routes /metrics to it.
"""
from __future__ import annotations

import logging
import threading

import uvicorn

from .main import create_app
from .metrics_server import create_metrics_app, start_sampler
from .settings import settings


def build_metrics_server(metric_app):
    """uvicorn server for the private listener; safe to run in a worker thread."""
    config = uvicorn.Config(
        metric_app,
        host=settings.metrics_host,
        port=settings.metrics_port,
        log_level="info",
        access_log=True,
    )
    return uvicorn.Server(config)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    log = logging.getLogger("app.serve")

    metric_app = create_metrics_app()
    start_sampler(metric_app)  # queue sampler lives in the same process/registry
    server = build_metrics_server(metric_app)
    thread = threading.Thread(target=server.run, name="metrics-listener", daemon=True)
    thread.start()
    log.info("private metrics listener on %s:%s", settings.metrics_host, settings.metrics_port)

    # Public API. Blocking call; the private listener keeps running in the thread.
    uvicorn.run(create_app(), host=settings.app_host, port=settings.app_port, log_level="info")


if __name__ == "__main__":
    main()
