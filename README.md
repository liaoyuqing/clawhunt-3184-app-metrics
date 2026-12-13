# App metrics for the member-space API (work unit 3184)

A small, fully fictional FastAPI slice of a member-space backend. It exposes
Prometheus metrics on a **private listener** and keeps that listener off the
public edge: the reverse proxy / load balancer answers `404` for `/metrics`.

The demo data is generated (member ids are UUIDv5 of `member-<n>`, amounts are
integer cents). No real company, person, account or credential appears here.

## What is implemented

- `app/serve.py` runs the public API and the private metrics listener in **one
  process**, so both share one metric registry: HTTP counters recorded on the
  public port are visible on the private `/metrics` endpoint.
- `app/middleware.py` is a pure ASGI middleware: it labels every request with
  the **route template** (`/api/members/{id}`), never the concrete id, and
  skips `/metrics` and `/healthz`.
- `app/metrics.py` declares all seven families on a project-owned registry.
- `app/queue_sampler.py` samples Redis `queue:*` keys every 15 seconds and
  publishes `queue_backlog` and `queue_oldest_task_age_seconds`.
- `app/metrics_server.py` is the private ASGI app: `/metrics`, `/healthz` and a
  `/queues` JSON snapshot used by the dashboard.
- `app/edge_demo.py` reproduces the public load-balancer rule offline; the
  production artifact is `nginx.conf`.
- `dashboard/app-overview.json` is the panel definition (Grafana, PromQL, 5 min
  window); `dashboard/index.html` renders the same fields from a JSON snapshot.

## Requirements

- Python 3.11 or newer (tested with 3.11.9)
- Redis 7.x for the queue gauges (tested with the Windows Redis build)
- No database, no cloud account, no third-party SaaS call

## Install

```
python -m venv .venv
.venv\Scripts\activate          (Windows)
source .venv/bin/activate        (Linux/macOS)
python -m pip install -r requirements.txt
```

Tested versions: fastapi 0.168.0, uvicorn 0.56.0, prometheus-client 0.26.0,
redis 8.2.0, httpx 0.29.0, pytest 9.2.0.

## Run

Configuration is read from environment variables only (`app/settings.py`):
`REDIS_URL` (default: Redis on the loopback interface, port 6379, database 0), `REDIS_DB`, `APP_PORT`,
`APP_HOST`, `METRICS_PORT`, `METRICS_HOST` (loopback by default),
`QUEUE_SAMPLE_INTERVAL`, `QUEUE_SAMPLER`.

```
python -m app.serve            # public API on APP_PORT, private metrics on METRICS_PORT
```

The public edge in production is `nginx.conf`: `location = /metrics` returns
`404` before any upstream is consulted, and the metrics listener is never
published. For an offline demo of the same rule:

```
$env:DEMO_INTERNAL_TOKEN = 'local-demo-edge'
uvicorn app.edge_demo:edge_app --port 8080    # binds to the loopback interface
```

## Metrics (AC4)

All families live on `app.metrics.REGISTRY`; `/metrics` on the private port
serves the Prometheus text format. `/metrics` and `/healthz` are excluded from
`http_requests_total`, the duration histogram and `http_requests_in_flight`.

| Metric | Type | Labels | Meaning |
| --- | --- | --- | --- |
| `http_requests_total` | counter | `method`, `route`, `status_class` | Requests handled by the public API. `route` is the declared template such as `/api/members/{id}`, never a concrete id. `status_class` is `1xx`..`5xx`. |
| `http_request_duration_seconds` | histogram | `method`, `route` | Request latency in seconds; buckets 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5 and +Inf. |
| `http_requests_in_flight` | gauge | - | Requests currently being processed, excluding `/metrics` and `/healthz`. |
| `queue_backlog` | gauge | `queue` | Pending tasks in the Redis list `queue:<queue>`, sampled every 15 seconds. |
| `queue_oldest_task_age_seconds` | gauge | `queue` | Age in seconds of the oldest pending task on that queue (list tail), 0 when empty. |
| `worker_jobs_total` | counter | `queue`, `result` | Finished worker jobs by result: `success`, `failed`, `retried`. |
| `external_call_duration_seconds` | histogram | `target` | Latency of outbound calls to `wecom`, `feishu`, `wechat`, `oss`; same buckets as above. |

`scripts/check_metric_table.py` verifies this table against the declarations in
`app/metrics.py` (name, label set, type), so the table cannot silently drift.

## Dashboard

- `dashboard/app-overview.json` imports into Grafana and contains: 5xx error
  rate over a 5 minute window, P50/P95/P99 latency, top 10 slowest routes, top
  10 erroring routes, backlog and oldest-task-age per queue, worker results and
  external-call latency. Every panel carries its PromQL expression.
- `dashboard/index.html` is a dependency-free preview: `scripts/scrape_metrics.py`
  converts the `/metrics` text (plus the `/queues` snapshot) into
  `dashboard/report.json`, and the page renders the same fields.

```
python scripts/simulate_backlog.py --count 500 --queue demo --reset --stagger-seconds 300
python scripts/scrape_metrics.py --out dashboard/report.json
```

## Tests

```
python -m pytest -q
```

Coverage map:

| File | Covers |
| --- | --- |
| `tests/test_route_labels.py` | AC1 route template label, cardinality guard, status classes, buckets, excluded paths |
| `tests/test_queue_metrics.py` | AC2 500 staged tasks -> backlog 500, oldest age, queue discovery, worker results, 15 s period, Redis outage |
| `tests/test_edge_404.py` | AC3 public `/metrics` 404, fail-closed wrong token, control 200 with the internal header, `nginx.conf` rule |
| `tests/test_metrics_endpoint.py` | exposition families, text/plain, external-call targets, in-flight gauge, snapshot percentiles and rankings |
| `tests/test_readme_metric_table.py` | AC4 table completeness against the code declarations |
| `tests/test_dashboard_contract.py` | panel JSON: required panels, PromQL 5 min window, top-k limits |
| `tests/test_serve_wiring.py` | one process shares one registry between the public app and `/metrics` |

## Acceptance evidence

`docs/checks/` holds the real command output captured on the delivery machine:

- `ac1-pytest-route-label.txt` - pytest for the template label (AC1)
- `ac2-simulate-500.txt`, `ac2-metrics-exposition.txt` - 500 tasks staged in
  `queue:demo`, then `queue_backlog{queue="demo"} 500` scraped from `/metrics`
- `ac2-dashboard-backlog-500.png` - panel screenshot showing demo backlog 500
- `ac3-edge-404.txt` - curl through the public edge: 404; direct private
  listener: 200; internal control: 200 (AC3)
- `ac4-readme-metric-table.txt` - table vs code check (AC4)
- `pytest-full.txt` - full suite with exit code
- `ac-states.log` - machine-readable AC / expected / actual / evidence table

## Integration points

- Replace the in-memory `MEMBERS` map in `app/main.py` with the real repository;
  keep the route signatures so the labels stay stable.
- Producers: `LPUSH queue:<name>` a JSON object with `enqueued_at`; consumers use
  `RPOP` and increment `worker_jobs_total{queue,result}` (see `app/worker_stub.py`).
- External clients: wrap the WeCom / Feishu / WeChat / OSS calls with
  `metrics.observe_external_call(target, seconds)`.
- The metrics listener must stay on the private network; only the reverse proxy
  is published. The proxy rule is in `nginx.conf`.

## Notes

- The static preview computes P50/P95/P99 and the 5xx ratio over the
  process-lifetime histogram; the deployed Grafana panels use the 5 minute
  rolling PromQL stored in `dashboard/app-overview.json`.
- `scripts/demo_ac3.ps1` starts the edge, queries the public path and the
  private listener, and writes the evidence block.
