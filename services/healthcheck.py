"""Lightweight container and process health check for PipeMind AI service."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import urllib.request


def check_health() -> tuple[bool, list[str]]:
    issues: list[str] = []

    for mod in (
        "pydantic",
        "pandas",
        "numpy",
        "scipy",
        "sklearn",
        "joblib",
        "langgraph",
        "e2b_code_interpreter",
        "fastapi",
        "uvicorn",
    ):
        try:
            __import__(mod)
        except Exception as exc:
            issues.append(f"import {mod} failed: {exc}")

    try:
        from config.settings import settings

        dirs = (
            settings.data_dir,
            settings.uploads_dir,
            settings.processed_dir,
            settings.output_dir,
            settings.tracking_dir,
            settings.logging.log_dir,
        )
        for d in dirs:
            Path(d).mkdir(parents=True, exist_ok=True)
            if not os.access(d, os.W_OK):
                issues.append(f"directory not writable: {d}")

        run_mode = os.getenv("PIPEMIND_RUN_MODE", "api").strip().lower()
        if run_mode != "cli":
            host = "127.0.0.1" if settings.ai_service.host in {"0.0.0.0", "::"} else settings.ai_service.host
            url = f"http://{host}:{settings.ai_service.port}/health"
            try:
                with urllib.request.urlopen(url, timeout=3) as resp:
                    if resp.status != 200:
                        issues.append(f"AI HTTP health returned HTTP {resp.status}")
            except Exception as exc:
                issues.append(f"AI HTTP endpoint unreachable at {url}: {exc}")

        if settings.metrics.enabled:
            host = "127.0.0.1" if settings.metrics.host in {"0.0.0.0", "::"} else settings.metrics.host
            url = f"http://{host}:{settings.metrics.port}/metrics"
            try:
                with urllib.request.urlopen(url, timeout=3) as resp:
                    if resp.status != 200:
                        issues.append(f"metrics endpoint returned HTTP {resp.status}")
            except Exception as exc:
                issues.append(f"metrics endpoint unreachable at {url}: {exc}")
    except Exception as exc:
        issues.append(f"settings check failed: {exc}")

    return (not issues), issues


def main() -> int:
    ok, issues = check_health()
    if ok:
        print("OK")
        return 0
    for issue in issues:
        print(f"UNHEALTHY: {issue}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
