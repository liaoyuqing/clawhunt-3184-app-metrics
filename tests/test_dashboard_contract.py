"""Panel contract: dashboard/app-overview.json carries every required panel."""
from __future__ import annotations

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL_PATH = os.path.join(ROOT, "dashboard", "app-overview.json")

REQUIRED_TITLES = {
    "HTTP 5xx error rate (5 min)",
    "Latency P50 (5 min)",
    "Latency P95 (5 min)",
    "Latency P99 (5 min)",
    "Top 10 slowest routes by P95 (5 min)",
    "Top 10 routes by 5xx rate (5 min)",
    "Queue backlog by queue",
    "Oldest task age by queue",
}


def load_dashboard():
    with open(PANEL_PATH, "r", encoding="utf-8") as handle:
        return json.load(handle)


def expressions(dash):
    return [target.get("expr", "") for panel in dash["panels"] for target in panel.get("targets", [])]


def test_panel_json_has_required_panels():
    dash = load_dashboard()
    titles = {panel["title"] for panel in dash["panels"]}
    assert REQUIRED_TITLES <= titles, REQUIRED_TITLES - titles


def test_every_panel_has_a_promql_expression():
    dash = load_dashboard()
    for panel in dash["panels"]:
        targets = panel.get("targets") or []
        assert targets, panel["title"]
        for target in targets:
            assert target.get("expr", "").strip(), panel["title"]
            assert target.get("datasource", {}).get("type") == "prometheus"


def test_panel_uses_five_minute_window_and_topk():
    exprs = expressions(load_dashboard())
    joined = "\n".join(exprs)
    rate_exprs = [expr for expr in exprs if "rate(" in expr]
    assert rate_exprs and all("[5m]" in expr for expr in rate_exprs)
    assert "http_requests_in_flight" in exprs
    assert "queue_backlog" in exprs and "queue_oldest_task_age_seconds" in exprs
    assert joined.count("topk(10") == 2
    assert "histogram_quantile(0.50" in joined
    assert "histogram_quantile(0.95" in joined
    assert "histogram_quantile(0.99" in joined
    assert "queue_backlog" in joined
    assert "queue_oldest_task_age_seconds" in joined
    assert 'status_class="5xx"' in joined
