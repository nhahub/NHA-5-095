"""AWS production readiness, security, CSV sanitization, and health tests."""
from __future__ import annotations

import os
from pathlib import Path
import time

from fastapi.testclient import TestClient
import pandas as pd
import yaml

from config.settings import Settings, cleanup_expired_temp_files
from services.analytics.tabular_ops import execute_cleaning
from services.api_server import app


def test_csv_formula_injection_neutralized_on_clean_export():
    df = pd.DataFrame({
        "note": ["=CMD|'/C calc'!A0", "+1+1", "@SUM(1,2)", "normal_text"],
        "amount": [-42.5, 100.0, 0.0, 19.25],
    })
    csv_bytes, meta = execute_cleaning(df, {"operations": []})
    text = csv_bytes.decode("utf-8")
    assert meta["rows_after"] == 4
    assert "'=CMD" in text
    assert "'+1+1" in text
    assert "'@SUM(1,2)" in text
    assert "normal_text" in text
    # Numeric negative values remain numeric without formula quoting
    assert ",-42.5" in text


def test_settings_accepts_internal_ai_service_key_alias_and_cleans_temp_files(tmp_path, monkeypatch):
    monkeypatch.delenv("AI_SERVICE_API_KEY", raising=False)
    monkeypatch.setenv("INTERNAL_AI_SERVICE_KEY", "alias-secret-key")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TEMP_DIR", str(tmp_path))
    monkeypatch.setenv("TEMP_FILE_RETENTION_HOURS", "1")
    monkeypatch.setenv("AUTO_CLEANUP_TEMP_FILES", "1")

    cfg = Settings.from_env()
    assert cfg.ai_service.api_key == "alias-secret-key"
    assert cfg.runtime.app_env == "production"
    assert cfg.runtime.temp_dir == tmp_path

    old_file = tmp_path / "stale.tmp"
    fresh_file = tmp_path / "fresh.tmp"
    old_file.write_text("stale", encoding="utf-8")
    fresh_file.write_text("fresh", encoding="utf-8")
    old_ts = time.time() - 7200
    os.utime(old_file, (old_ts, old_ts))

    removed = cleanup_expired_temp_files(cfg)
    assert removed == 1
    assert not old_file.exists()
    assert fresh_file.exists()


def test_python_health_live_and_ready_endpoints():
    with TestClient(app) as client:
        r_live = client.get("/health/live")
        assert r_live.status_code == 200
        assert r_live.json()["status"] == "alive"

        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "healthy"

        r_ready = client.get("/health/ready")
        assert r_ready.status_code == 200
        assert r_ready.json()["status"] == "ready"


def test_production_compose_uses_rds_s3_iam_and_isolates_secrets():
    data = yaml.safe_load(Path("docker-compose.prod.yml").read_text(encoding="utf-8"))
    services = data["services"]

    # Production stack must use external RDS and S3 — no local postgres or minio containers
    assert "postgres" not in services
    assert "minio" not in services
    assert "minio-init" not in services

    for required in ("ai-service", "api", "web", "nginx", "certbot", "prometheus", "grafana"):
        assert required in services

    # Only nginx binds public ports
    assert set(services["nginx"]["ports"]) == {"80:80", "443:443"}
    for private_svc in ("ai-service", "api", "web", "prometheus", "grafana"):
        assert "ports" not in services[private_svc]

    # Monitoring stack is optional behind profile
    assert services["prometheus"]["profiles"] == ["monitoring"]
    assert services["grafana"]["profiles"] == ["monitoring"]

    # Secrets are isolated per service — no root .env injection via env_file
    for svc in services.values():
        assert "env_file" not in svc

    # Backend mounts RDS CA bundle read-only and does not receive OPENROUTER/E2B keys
    api_vols = services["api"]["volumes"]
    assert "/etc/ssl/rds/global-bundle.pem:/etc/ssl/rds/global-bundle.pem:ro" in api_vols
    api_env = services["api"]["environment"]
    assert "OPENROUTER_API_KEY" not in api_env
    assert "E2B_API_KEY" not in api_env
    assert "AWS_SECRET_ACCESS_KEY" not in api_env

    # Python service does not receive DB_PASSWORD or JWT signing keys
    ai_env = services["ai-service"]["environment"]
    assert "DB_PASSWORD" not in ai_env
    assert "Jwt__SigningKey" not in ai_env


def test_production_and_test_env_examples_have_no_real_secrets():
    prod_text = Path(".env.production.example").read_text(encoding="utf-8")
    for secret_key in (
        "Jwt__SigningKey",
        "DB_PASSWORD",
        "S3_BUCKET_NAME",
        "INTERNAL_AI_SERVICE_KEY",
        "OPENROUTER_API_KEY",
        "GROQ_API_KEY",
        "E2B_API_KEY",
        "LANGFUSE_SECRET_KEY",
        "GF_SECURITY_ADMIN_PASSWORD",
        "PROMETHEUS_AUTH_PASSWORD",
    ):
        assert f"\n{secret_key}=\n" in prod_text, f"{secret_key} must be blank in .env.production.example"

    assert Path(".env.test.example").exists()
