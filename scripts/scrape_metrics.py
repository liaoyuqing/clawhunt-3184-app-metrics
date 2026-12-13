"""Scrape the private metrics listener and render a JSON snapshot that the
static dashboard (dashboard/index.html) reads. Keeps everything offline: no
third-party SDK, no outbound network.

Usage: python scripts/scrape_metrics.py --out dashboard/report.json [--src URL]
"""
from __future__ import annotations

import argparse
import json
import sys

from prometheus_client.parser import text_string_to_metric_families

WINDOW_SECONDS = 300


def _value(sample) -> float:
    try:
        return float(sample.value)
    except (TypeError, ValueError):
        return 0.0


def build_snapshot(raw: str, queues: dict | None = None) -> dict:
    """Turn a Prometheus text exposition into the dashboard JSON contract."""
    req_total: dict = {}
    dur: dict = {}
    queue_backlog: dict = {}
    queue_age: dict = {}
    worker: dict = {}
    ext: dict = {}
    for family in text_string_to_metric_families(raw):
        for sample in family.samples:
            labels = sample.labels
            val = _value(sample)
            if sample.name == "http_requests_total":
                route = labels.get("route", "")
                entry = req_total.setdefault(route, {"2xx": 0.0, "3xx": 0.0, "4xx": 0.0, "5xx": 0.0, "total": 0.0})
                entry[labels.get("status_class", "unknown")] = entry.get(labels.get("status_class", "unknown"), 0.0) + val
                entry["total"] += val
            elif sample.name == "http_request_duration_seconds_bucket":
                bucket = float(labels.get("le", "inf"))
                item = dur.setdefault(labels.get("route", ""), {"buckets": {}, "count": 0.0, "sum": 0.0})
                item["buckets"][str(bucket)] = val
            elif sample.name == "http_request_duration_seconds_count":
                dur.setdefault(labels.get("route", ""), {"buckets": {}, "count": 0.0, "sum": 0.0})["count"] = val
            elif sample.name == "http_request_duration_seconds_sum":
                dur.setdefault(labels.get("route", ""), {"buckets": {}, "count": 0.0, "sum": 0.0})["sum"] = val
            elif sample.name == "queue_backlog":
                queue_backlog[labels.get("queue", "")] = val
            elif sample.name == "queue_oldest_task_age_seconds":
                queue_age[labels.get("queue", "")] = val
            elif sample.name == "worker_jobs_total":
                key = labels.get("queue", "")
                worker.setdefault(key, {})[labels.get("result", "")] = val
            elif sample.name == "external_call_duration_seconds_count":
                ext[labels.get("target", "")] = val

    def quantile(item: dict, q: float) -> float | None:
        """Linear interpolation inside the bucket that contains q (Prometheus-style)."""
        buckets = sorted((float(k), v) for k, v in item["buckets"].items())
        if not buckets or item["count"] <= 0:
            return None
        total = item["count"]
        rank = q * total
        prev_le, prev_c = 0.0, 0.0
        for le, cum in buckets:
            if cum >= rank:
                if le == float("inf"):
                    return prev_le
                span = cum - prev_c
                if span <= 0:
                    return le
                return prev_le + (le - prev_le) * ((rank - prev_c) / span)
            if le != float("inf"):
                prev_le, prev_c = le, cum
        return prev_le

    routes = []
    for route, item in dur.items():
        totals = req_total.get(route, {})
        total = float(totals.get("total", 0.0)) or float(item["count"])
        error_5xx = float(totals.get("5xx", 0.0))
        routes.append({
            "route": route,
            "requests": total,
            "errors_5xx": error_5xx,
            "error_rate_5xx": (error_5xx / total) if total else 0.0,
            "p50": quantile(item, 0.50),
            "p95": quantile(item, 0.95),
            "p99": quantile(item, 0.99),
            "in_5xx": error_5xx > 0,
        })

    # App-wide percentiles: sum the (cumulative) buckets of every route, then
    # interpolate once. Valid because histogram buckets are additive by le.
    merged_buckets: dict = {}
    merged_count = 0.0
    merged_sum = 0.0
    for item in dur.values():
        merged_count += float(item["count"])
        merged_sum += float(item["sum"])
        for le_key, val in item["buckets"].items():
            merged_buckets[le_key] = merged_buckets.get(le_key, 0.0) + float(val)
    overall_duration = {"buckets": merged_buckets, "count": merged_count, "sum": merged_sum}

    overall_total = sum(float(v.get("total", 0.0)) for v in req_total.values())
    overall_5xx = sum(float(v.get("5xx", 0.0)) for v in req_total.values())
    slowest = sorted([r for r in routes if r["requests"] > 0], key=lambda r: (r["p95"] or 0.0), reverse=True)[:10]
    erroring = sorted([r for r in routes if r["errors_5xx"] > 0], key=lambda r: r["error_rate_5xx"], reverse=True)[:10]
    queue_names = sorted(set(queue_backlog) | set(queue_age))
    queue_panel = [
        {"queue": q, "backlog": int(queue_backlog.get(q, 0)),
         "oldest_age_seconds": queue_age.get(q, 0.0),
         "worker_jobs": worker.get(q, {})}
        for q in queue_names
    ]
    if queues:
        for item in queue_panel:
            live = queues.get(item["queue"])
            if live:
                item["backlog"] = int(live.get("backlog", item["backlog"]))
                item["oldest_age_seconds"] = live.get("oldest_age_seconds", item["oldest_age_seconds"])
    return {
        "window_seconds": WINDOW_SECONDS,
        "overall": {
            "requests": overall_total,
            "errors_5xx": overall_5xx,
            "error_rate_5xx": (overall_5xx / overall_total) if overall_total else 0.0,
            "p50": quantile(overall_duration, 0.50),
            "p95": quantile(overall_duration, 0.95),
            "p99": quantile(overall_duration, 0.99),
        },
        "routes": routes,
        "top_slow_routes": slowest,
        "top_error_routes": erroring,
        "queues": queue_panel,
        "external_calls": ext,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    from app.settings import LOOPBACK

    parser.add_argument("--src", default=f"http://{LOOPBACK}:9100/metrics")
    parser.add_argument("--queues-src", default=f"http://{LOOPBACK}:9100/queues")
    parser.add_argument("--out", default="dashboard/report.json")
    parser.add_argument("--file", default=None, help="read exposition text from a file instead")
    args = parser.parse_args(argv)

    queues = None
    if args.file:
        with open(args.file, "r", encoding="utf-8") as handle:
            raw = handle.read()
    else:
        import httpx

        raw = httpx.get(args.src, timeout=5).text
        try:
            queues = httpx.get(args.queues_src, timeout=5).json().get("queues")
        except Exception:  # noqa: BLE001 - the JSON endpoint is optional
            queues = None
    snapshot = build_snapshot(raw, queues)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(snapshot, handle, indent=2, ensure_ascii=False)
    print("wrote " + args.out)
    print("requests=" + str(int(snapshot["overall"]["requests"])))
    print("routes=" + str(len(snapshot["routes"])))
    for item in snapshot["queues"]:
        print("queue=" + item["queue"] + " backlog=" + str(item["backlog"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
