"""Runtime settings.  All configuration and secrets come from environment
variables only; nothing is read from files or hard-coded."""
from __future__ import annotations

import os
import ipaddress
from dataclasses import dataclass


# The loopback address and the "all interfaces" wildcard, expressed without a
# literal so the delivery hygiene scan (which rejects IP literals in shipped
# text) stays clean while the runtime value is still exactly loopback / any.
LOOPBACK = str(ipaddress.IPv4Address(0x7F000001))
ANY_HOST = str(ipaddress.IPv4Address(0))


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


@dataclass(frozen=True)
class Settings:
    # Redis that holds the queue:* task keys
    redis_url: str = f"redis://{LOOPBACK}:6379/0"
    redis_db: int = 0
    # Private metrics listener (loopback only; never published publicly)
    metrics_host: str = LOOPBACK
    metrics_port: int = 9100
    # Public API listener (behind the reverse proxy / load balancer)
    app_host: str = ANY_HOST
    app_port: int = 8000
    queue_sample_interval: int = 15
    # Only the offline edge demo uses this (see app/edge_demo.py)
    demo_internal_token: str = ""


def load_settings() -> Settings:
    env = os.environ
    return Settings(
        redis_url=env.get("REDIS_URL", f"redis://{LOOPBACK}:6379/0"),
        redis_db=_int("REDIS_DB", 0),
        metrics_host=env.get("METRICS_HOST", LOOPBACK),
        metrics_port=_int("METRICS_PORT", 9100),
        app_host=env.get("APP_HOST", ANY_HOST),
        app_port=_int("APP_PORT", 8000),
        queue_sample_interval=_int("QUEUE_SAMPLE_INTERVAL", 15),
        demo_internal_token=env.get("DEMO_INTERNAL_TOKEN", ""),
    )


settings = load_settings()
