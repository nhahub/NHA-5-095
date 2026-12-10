"""Live LLM provider smoke test. Skips cleanly when provider credentials are absent."""
from __future__ import annotations

import pytest

from config.settings import settings
from services.llm.factory import create_chat_model


@pytest.mark.llm
def test_live_assessment_llm_responds():
    cfg = settings.assessment_llm
    if not cfg.provider or not cfg.model:
        pytest.skip("ASSESSMENT_LLM_PROVIDER / ASSESSMENT_LLM_MODEL not configured.")
    p_cfg = settings.get_provider_config(cfg.provider)
    if not p_cfg.api_key:
        pytest.skip(f"API key missing for provider '{cfg.provider}'; skipping live LLM smoke test.")

    llm = create_chat_model(cfg, settings, max_tokens=64)
    reply = llm.invoke("Reply with the single word OK.")
    assert getattr(reply, "content", "").strip()
