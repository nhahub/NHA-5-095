"""Unit tests for configuration validation, secret redaction, and structured logging."""
from __future__ import annotations

import json
import logging

import pytest

from config.settings import Settings, validate_startup_config
from services.logging_config import configure_logging, log_context, redact_secrets
from services.tracking.tracing import sanitize


def test_settings_loads_langfuse_base_url_and_limits(monkeypatch, tmp_path):
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://lf.example.com")
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    monkeypatch.setenv("E2B_TIMEOUT", "600")
    monkeypatch.setenv("MAX_DATASET_SIZE_MB", "50")
    monkeypatch.setenv("MAX_DATASET_ROWS", "10000")
    monkeypatch.setenv("MAX_DATASET_COLUMNS", "100")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("LOG_FORMAT", "json")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))

    cfg = Settings.from_env()
    assert cfg.langfuse.host == "https://lf.example.com"
    assert cfg.e2b.timeout == 600
    assert cfg.dataset_limits.max_file_size_mb == 50
    assert cfg.dataset_limits.max_file_size_bytes == 50 * 1024 * 1024
    assert cfg.dataset_limits.max_rows == 10000
    assert cfg.dataset_limits.max_columns == 100
    assert cfg.logging.level == "DEBUG"
    assert cfg.logging.format == "json"


def test_settings_rejects_invalid_timeout(monkeypatch):
    monkeypatch.setenv("E2B_TIMEOUT", "5")
    with pytest.raises(ValueError, match="E2B_TIMEOUT"):
        Settings.from_env()


def test_validate_startup_config_reports_missing_keys(monkeypatch):
    monkeypatch.setattr("config.settings.load_dotenv", lambda *a, **kw: False)
    monkeypatch.delenv("E2B_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("ASSESSMENT_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("ASSESSMENT_LLM_MODEL", "model-x")
    monkeypatch.setenv("PLANNING_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("PLANNING_LLM_MODEL", "model-x")
    monkeypatch.setenv("EXECUTION_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("EXECUTION_LLM_MODEL", "model-x")
    monkeypatch.setenv("CRITIC_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("CRITIC_LLM_MODEL", "model-x")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-1234567890")
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)

    cfg = Settings.from_env()
    errors = validate_startup_config(cfg, require_e2b=True, require_llms=True)
    assert any("E2B_API_KEY" in e for e in errors)
    assert any("OPENROUTER_API_KEY" in e for e in errors)
    assert any("LANGFUSE_SECRET_KEY" in e for e in errors)


def test_secret_redaction_covers_all_provider_tokens():
    sample = (
        "or=sk-or-v1-abcdef1234567890 groq=gsk_abcdef1234567890 "
        "e2b=e2b_abcdef1234567890 lf=pk-lf-abcdef123456 sk-lf-abcdef123456 "
        "auth='Bearer tokensecret12345' API_KEY=mysecretvalue123"
    )
    cleaned = redact_secrets(sample)
    for leaked in (
        "abcdef1234567890",
        "tokensecret12345",
        "mysecretvalue123",
    ):
        assert leaked not in cleaned

    traced = sanitize({"api_key": "secret", "msg": "gsk_abcdef1234567890"})
    assert traced["api_key"] == "<redacted>"
    assert "abcdef1234567890" not in traced["msg"]


def test_json_logging_includes_context_and_redacts(tmp_path):
    log_dir = tmp_path / "logs"
    logger = configure_logging(level="INFO", log_format="json", log_dir=log_dir, log_to_file=True)
    with log_context(experiment_id="exp-1234", thread_id="thr-5678", run_id="run-9999"):
        logger.info("Connected using e2b_supersecretkey12345")

    for h in logging.getLogger().handlers:
        h.flush()

    log_file = log_dir / "pipemind.log"
    assert log_file.is_file()
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines
    entry = lines[-1]
    assert entry["experiment_id"] == "exp-1234"
    assert entry["thread_id"] == "thr-5678"
    assert "supersecretkey12345" not in entry["message"]
    assert "<redacted>" in entry["message"]
