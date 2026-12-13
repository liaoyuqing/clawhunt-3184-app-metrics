"""Verify the README metric table against the declarations in app/metrics.py.

Exit code 0 when every declared family is documented with the same type and
label set, 1 otherwise. Used as AC4 evidence and by tests/test_readme_metric_table.py.
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from prometheus_client import Counter, Gauge, Histogram  # noqa: E402

from app import metrics as m  # noqa: E402

KIND = {Counter: "counter", Gauge: "gauge", Histogram: "histogram"}

FAMILIES = (
    "HTTP_REQUESTS_TOTAL",
    "HTTP_REQUEST_DURATION_SECONDS",
    "HTTP_REQUESTS_IN_FLIGHT",
    "QUEUE_BACKLOG",
    "QUEUE_OLDEST_TASK_AGE_SECONDS",
    "WORKER_JOBS_TOTAL",
    "EXTERNAL_CALL_DURATION_SECONDS",
)


def declared_metrics() -> dict:
    """{name: {type, labels, help}} for every family the app registers."""
    out = {}
    for attr in FAMILIES:
        metric = getattr(m, attr)
        name = metric._name  # noqa: SLF001
        if isinstance(metric, Counter):
            name += "_total"  # prometheus_client strips the suffix from Counter._name
        out[name] = {
            "type": KIND[type(metric)],
            "labels": list(metric._labelnames),  # noqa: SLF001
            "help": metric._documentation,  # noqa: SLF001
        }
    return out


def parse_readme_table(path: str) -> dict:
    """Metric rows of the README table, keyed by metric name."""
    rows = {}
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line.startswith("| `") or line.count("|") < 5:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            name = cells[0].strip("`")
            if not name or " " in name:
                continue
            labels = [] if cells[2] == "-" else [x.strip().strip("`") for x in cells[2].split(",")]
            rows[name] = {"type": cells[1], "labels": labels, "meaning": cells[3]}
    return rows


def compare(readme_path: str) -> tuple:
    declared = declared_metrics()
    rows = parse_readme_table(readme_path)
    errors = []
    for name, meta in declared.items():
        row = rows.get(name)
        if row is None:
            errors.append("missing row: " + name)
            continue
        if row["type"] != meta["type"]:
            errors.append("type mismatch for " + name + ": README=" + row["type"] + " code=" + meta["type"])
        if set(row["labels"]) != set(meta["labels"]):
            errors.append("label mismatch for " + name + ": README=" + repr(row["labels"]) + " code=" + repr(meta["labels"]))
        if len(row["meaning"]) < 10:
            errors.append("meaning too short for " + name)
    extra = sorted(set(rows) - set(declared))
    if extra:
        errors.append("README documents undeclared metrics: " + repr(extra))
    text = open(readme_path, "r", encoding="utf-8").read()
    for bucket in m.DURATION_BUCKETS:
        word = ("%g" % bucket)
        if word not in text:
            errors.append("histogram bucket not documented: " + word)
    return declared, rows, errors


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "README.md")
    declared, rows, errors = compare(path)
    for name in declared:
        row = rows.get(name)
        print("metric=" + name
              + " type=" + declared[name]["type"]
              + " labels=" + (",".join(declared[name]["labels"]) or "-")
              + " documented=" + ("yes" if row else "no"))
    print("documented_rows=" + str(len(rows)))
    print("declared_families=" + str(len(declared)))
    for error in errors:
        print("ERROR " + error)
    print("RESULT=" + ("PASS" if not errors else "FAIL"))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
