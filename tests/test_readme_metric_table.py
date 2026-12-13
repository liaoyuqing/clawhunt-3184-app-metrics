"""AC4: the README metric table matches the code declarations."""
from __future__ import annotations

import os

from scripts.check_metric_table import compare


def test_readme_metric_table_is_complete():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    declared, rows, errors = compare(os.path.join(root, "README.md"))
    assert errors == [], errors
    assert len(declared) == 7
    assert set(rows) == set(declared)


def test_readme_documents_labels_and_buckets():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "README.md"), "r", encoding="utf-8") as handle:
        text = handle.read()
    for needle in (
        "http_requests_total",
        "http_request_duration_seconds",
        "http_requests_in_flight",
        "queue_backlog",
        "queue_oldest_task_age_seconds",
        "worker_jobs_total",
        "external_call_duration_seconds",
        "status_class",
        "0.05",
    ):
        assert needle in text, needle
