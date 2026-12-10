"""Check the E2B sandbox/template before running the pipeline.

    python check_sandbox.py
    python check_sandbox.py --json

Exit code: 0 = ok/warnings, 1 = template incompatible (missing libraries / version conflict), 2 = sandbox unreachable or unconfigured.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from config.settings import settings
from services.execution.sandbox_preflight import run_preflight
from services.execution.sandbox_session import E2BSandboxSession
from services.logging_config import configure_logging


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify E2B sandbox connectivity and ML library compatibility.")
    parser.add_argument("--json", action="store_true", help="Output preflight report as JSON.")
    args = parser.parse_args(argv)

    configure_logging(
        level=settings.logging.level,
        log_format=settings.logging.format,
        log_dir=settings.logging.log_dir,
        log_to_file=False,
    )

    if not settings.e2b.api_key:
        msg = "E2B_API_KEY is missing from the environment (.env)."
        if args.json:
            print(json.dumps({"status": "unconfigured", "fatal": True, "errors": [msg]}))
        else:
            print(msg)
        return 2

    session = E2BSandboxSession(
        api_key=settings.e2b.api_key,
        template_id=settings.e2b.template_id,
        timeout=min(settings.e2b.timeout, 120),
    )
    report = run_preflight(session, template_id=settings.e2b.template_id)
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        print(report.render())
    return {"ok": 0, "warning": 0, "incompatible": 1}.get(report.status, 2)


if __name__ == "__main__":
    sys.exit(main())
