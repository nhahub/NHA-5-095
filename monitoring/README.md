# PipeMind Monitoring (Prometheus + Grafana)

This stack is deliberately separate from the Python application. PipeMind can run without
Prometheus/Grafana; metrics collection is optional and failures in the monitoring endpoint
never fail an ML experiment.

## 1. Start PipeMind

Install the project requirements in the Python environment used to run PipeMind:

```bash
pip install -r requirements.txt
```

The application exposes Prometheus metrics on `0.0.0.0:8000` by default when `run_graph.py`
starts. Override with `PROMETHEUS_METRICS_HOST` and `PROMETHEUS_METRICS_PORT`, or disable
with `PROMETHEUS_METRICS_ENABLED=0`. Check `http://localhost:8000/metrics`.

## 2. Start Prometheus and Grafana

From the repository root:

```bash
cp monitoring/.env.example monitoring/.env
# Edit monitoring/.env and set a strong Grafana password.
docker compose --env-file monitoring/.env -f monitoring/docker-compose.yml up -d
```

Open:

- Grafana: http://localhost:3000 (credentials from `monitoring/.env`)
- Prometheus: http://localhost:9090

Grafana provisions the Prometheus datasource and the **PipeMind - Workflow Monitoring**
dashboard automatically. Prometheus scrapes the Python app at `host.docker.internal:8000`.
On Linux, Compose maps `host.docker.internal` to the host gateway. If the app runs on a
remote host or in another container, change the `pipemind` target in
`monitoring/prometheus/prometheus.yml` to the reachable metrics host and port.

## Metrics included

- `pipemind_node_runs_total{node,status}` — graph node executions and outcomes.
- `pipemind_node_duration_seconds{node}` — node execution duration histogram.
- `pipemind_node_retries_total{node}` — bounded safe local retries.
- `pipemind_workflow_runs_total{status}` — graph invocation outcomes.
- `pipemind_workflow_invocation_duration_seconds` — invocation duration histogram.
- `pipemind_active_workflows` — currently executing graph invocations.

Labels intentionally avoid experiment IDs, run IDs, dataset names, model IDs, and user data
to prevent high-cardinality metrics and accidental data disclosure. Detailed per-experiment
traces remain in the existing tracking/Langfuse layer.

## Stop

```bash
docker compose --env-file monitoring/.env -f monitoring/docker-compose.yml down
```

Add `-v` only if you intentionally want to delete the persisted Prometheus and Grafana data.
