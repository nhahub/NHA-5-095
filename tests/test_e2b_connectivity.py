"""Live E2B connectivity & preflight tests. Skips cleanly if E2B_API_KEY is absent."""
from __future__ import annotations

import os
import pytest

from config.settings import settings
from services.execution.sandbox_preflight import run_preflight
from services.execution.sandbox_session import E2BSandboxSession


@pytest.mark.e2b
def test_live_e2b_sandbox_preflight():
    api_key = settings.e2b.api_key or os.getenv("E2B_API_KEY", "").strip()
    if not api_key:
        pytest.skip("E2B_API_KEY is not configured; skipping live E2B connectivity test.")

    session = E2BSandboxSession(
        api_key=api_key,
        template_id=settings.e2b.template_id,
        timeout=min(settings.e2b.timeout, 120),
    )
    report = run_preflight(session, template_id=settings.e2b.template_id)
    assert report.status in {"ok", "warning"}, report.render()
