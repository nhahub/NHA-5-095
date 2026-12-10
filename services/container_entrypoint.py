"""Container entrypoint for PipeMind AI & AutoML HTTP service (and optional CLI mode)."""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading

import uvicorn

from config.settings import ensure_runtime_directories, settings, validate_startup_config
from services.logging_config import configure_logging
from services.monitoring.metrics import start_metrics_server

log = logging.getLogger(__name__)


def main() -> int:
    configure_logging(
        level=settings.logging.level,
        log_format=settings.logging.format,
        log_dir=settings.logging.log_dir,
        log_to_file=settings.logging.log_to_file,
    )
    ensure_runtime_directories(settings)

    notices = validate_startup_config(settings, require_e2b=True, require_llms=True)
    if notices:
        for err in notices:
            log.warning("Configuration notice: %s", err)
    else:
        log.info("Startup configuration validated successfully.")

    metrics_started = start_metrics_server()
    run_mode = os.getenv("PIPEMIND_RUN_MODE", "api").strip().lower()

    if run_mode == "cli":
        log.info(
            "PipeMind CLI standby mode ready (metrics=%s on %s:%s). Run: python run_graph.py <csv> <objective>",
            "enabled" if metrics_started else "disabled",
            settings.metrics.host,
            settings.metrics.port,
        )
        stop_event = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
        signal.signal(signal.SIGINT, lambda *_: stop_event.set())
        stop_event.wait()
        return 0

    log.info(
        "Starting PipeMind AI & AutoML HTTP service on %s:%s (metrics=%s on %s:%s)",
        settings.ai_service.host,
        settings.ai_service.port,
        "enabled" if metrics_started else "disabled",
        settings.metrics.host,
        settings.metrics.port,
    )
    uvicorn.run(
        "services.api_server:app",
        host=settings.ai_service.host,
        port=settings.ai_service.port,
        log_level=settings.logging.level.lower(),
        access_log=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
