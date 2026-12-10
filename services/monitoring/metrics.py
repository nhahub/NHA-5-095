from __future__ import annotations

import logging
import os
from threading import Lock

log = logging.getLogger(__name__)
_lock = Lock()
_started = False
_available = False

try:
    from prometheus_client import Counter, Gauge, Histogram, start_http_server

    NODE_RUNS = Counter("pipemind_node_runs_total", "PipeMind graph node executions", ["node", "status"])
    NODE_DURATION = Histogram(
        "pipemind_node_duration_seconds", "PipeMind graph node duration",
        ["node"], buckets=(0.01, 0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600),
    )
    NODE_RETRIES = Counter("pipemind_node_retries_total", "Safe local retries performed", ["node"])
    WORKFLOW_RUNS = Counter("pipemind_workflow_runs_total", "PipeMind workflow invocations", ["status"])
    WORKFLOW_DURATION = Histogram(
        "pipemind_workflow_invocation_duration_seconds", "PipeMind graph invocation duration",
        buckets=(0.01, 0.1, 1, 5, 15, 30, 60, 120, 300, 600, 1800),
    )
    ACTIVE_WORKFLOWS = Gauge("pipemind_active_workflows", "Currently executing workflow invocations")

    SANDBOX_EXECUTIONS = Counter("pipemind_sandbox_executions_total", "E2B sandbox script runs", ["status"])
    SANDBOX_DURATION = Histogram(
        "pipemind_sandbox_duration_seconds", "E2B sandbox execution duration",
        buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, 900),
    )
    LLM_ERRORS = Counter("pipemind_llm_errors_total", "LLM invocation or contract failures", ["agent"])
    MODEL_TRAININGS = Counter("pipemind_model_trainings_total", "Model training outcomes", ["status"])
    MODEL_PREDICTIONS = Counter("pipemind_model_predictions_total", "Exported model inference requests", ["status"])
    ARTIFACT_EXPORT_ERRORS = Counter("pipemind_artifact_export_errors_total", "Final model artifact export failures")
    HTTP_REQUESTS = Counter("pipemind_http_requests_total", "HTTP requests served by PipeMind AI API", ["method", "path", "status"])
    HTTP_DURATION = Histogram(
        "pipemind_http_request_duration_seconds", "HTTP request duration in seconds",
        ["method", "path"], buckets=(0.005, 0.025, 0.1, 0.5, 1, 2.5, 5, 15, 60, 300),
    )
    APP_HEALTH = Gauge("pipemind_app_healthy", "1 when PipeMind process is healthy")
    APP_HEALTH.set(1)
    _available = True
except Exception as exc:  # pragma: no cover - exercised when optional dependency is absent
    log.info("Prometheus metrics disabled: %s", exc)


def record_node(node: str, status: str, duration_s: float, retries: int = 0) -> None:
    if not _available:
        return
    try:
        NODE_RUNS.labels(node=node, status=status).inc()
        NODE_DURATION.labels(node=node).observe(max(0.0, duration_s))
        if retries:
            NODE_RETRIES.labels(node=node).inc(retries)
    except Exception:
        log.debug("Could not record Prometheus node metrics", exc_info=True)


def workflow_started() -> None:
    if _available:
        try:
            ACTIVE_WORKFLOWS.inc()
        except Exception:
            pass


def workflow_finished(status: str, duration_s: float | None = None) -> None:
    if _available:
        try:
            ACTIVE_WORKFLOWS.dec()
            WORKFLOW_RUNS.labels(status=status if status in {"completed", "failed", "rejected", "running"} else "other").inc()
            if duration_s is not None:
                WORKFLOW_DURATION.observe(max(0.0, duration_s))
        except Exception:
            pass


def record_sandbox_execution(status: str, duration_s: float | None = None) -> None:
    if not _available:
        return
    try:
        SANDBOX_EXECUTIONS.labels(status=status if status in {"success", "error", "infrastructure"} else "other").inc()
        if duration_s is not None:
            SANDBOX_DURATION.observe(max(0.0, duration_s))
    except Exception:
        log.debug("Could not record sandbox metrics", exc_info=True)


def record_llm_error(agent: str) -> None:
    if not _available:
        return
    try:
        LLM_ERRORS.labels(agent=agent or "unknown").inc()
    except Exception:
        log.debug("Could not record LLM error metric", exc_info=True)


def record_model_training(status: str) -> None:
    if not _available:
        return
    try:
        MODEL_TRAININGS.labels(status=status if status in {"success", "failed"} else "other").inc()
    except Exception:
        log.debug("Could not record model training metric", exc_info=True)


def record_prediction(status: str) -> None:
    if not _available:
        return
    try:
        MODEL_PREDICTIONS.labels(status=status if status in {"success", "error"} else "other").inc()
    except Exception:
        log.debug("Could not record prediction metric", exc_info=True)


def record_artifact_export_error() -> None:
    if not _available:
        return
    try:
        ARTIFACT_EXPORT_ERRORS.inc()
    except Exception:
        log.debug("Could not record artifact export error metric", exc_info=True)


def record_http_request(method: str, path: str, status_code: int, duration_s: float) -> None:
    if not _available:
        return
    try:
        bucket_status = f"{int(status_code) // 100}xx"
        HTTP_REQUESTS.labels(method=method.upper(), path=path, status=bucket_status).inc()
        HTTP_DURATION.labels(method=method.upper(), path=path).observe(max(0.0, duration_s))
    except Exception:
        log.debug("Could not record HTTP request metric", exc_info=True)


def start_metrics_server() -> bool:
    """Start the scrape endpoint once per process; disabled unless explicitly enabled."""
    global _started
    if not _available or os.getenv("PROMETHEUS_METRICS_ENABLED", "1").strip().lower() in {"0", "false", "no"}:
        return False
    with _lock:
        if _started:
            return True
        try:
            host = os.getenv("PROMETHEUS_METRICS_HOST", "0.0.0.0")
            port = int(os.getenv("PROMETHEUS_METRICS_PORT", "8000"))
            start_http_server(port, addr=host)
            _started = True
            log.info("Prometheus metrics endpoint listening on %s:%s", host, port)
            return True
        except Exception as exc:
            # Monitoring must not prevent the ML workflow from starting.
            log.warning("Prometheus endpoint could not start; continuing without metrics: %s", exc)
            return False
