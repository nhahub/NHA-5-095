"""Docker, Nginx, Prometheus, Grafana, and security deployment tests."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


def test_docker_files_exist_and_follow_security_basics():
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    dockerignore = Path(".dockerignore").read_text(encoding="utf-8")
    compose = Path("docker-compose.yml").read_text(encoding="utf-8")

    assert "FROM python:3.11-slim" in dockerfile
    assert "USER pipemind" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "services.container_entrypoint" in dockerfile

    for ignored in (".env", ".venv/", "outputs/", "logs/"):
        assert ignored in dockerignore

    assert "env_file:" in compose
    assert "path: .env" in compose
    assert "restart: unless-stopped" in compose
    assert "./data:/app/data" in compose
    assert "./outputs:/app/outputs" in compose
    assert "./logs:/app/logs" in compose
    assert "./tracking:/app/tracking" in compose


def test_production_reverse_proxy_and_private_network_isolation():
    raw = Path("docker-compose.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    services = data["services"]

    # Required production stack services
    for svc in ("nginx", "certbot", "postgres", "minio", "minio-init", "ai-service", "api", "web", "prometheus", "grafana"):
        assert svc in services, f"Missing service {svc} in docker-compose.yml"
        assert "pipemind-network" in services[svc].get("networks", []), f"{svc} not attached to pipemind-network"

    # Only nginx may expose public host ports 80/443
    assert set(services["nginx"]["ports"]) == {"80:80", "443:443"}
    for private_svc in ("postgres", "minio", "ai-service", "api", "web", "prometheus", "grafana"):
        assert "ports" not in services[private_svc], f"{private_svc} must not bind public host ports in production Compose"

    # Grafana & Prometheus subpath configuration
    grafana_env = services["grafana"]["environment"]
    assert "GF_SERVER_SERVE_FROM_SUB_PATH" in grafana_env
    assert "/grafana/" in str(grafana_env["GF_SERVER_ROOT_URL"])
    assert grafana_env["GF_AUTH_ANONYMOUS_ENABLED"] in {"false", False}

    prom_cmd = " ".join(services["prometheus"]["command"])
    assert "--web.route-prefix=/prometheus" in prom_cmd
    assert "/prometheus/" in prom_cmd


def test_nginx_and_monitoring_configs_are_consistent():
    https_tpl = Path("deploy/nginx/templates/default.conf.template").read_text(encoding="utf-8")
    boot_tpl = Path("deploy/nginx/templates/http-bootstrap.conf.template").read_text(encoding="utf-8")
    entrypoint = Path("deploy/nginx/docker-entrypoint-proxy.sh").read_text(encoding="utf-8")

    for snippet in (
        "return 301 https://$host$request_uri;",
        "/.well-known/acme-challenge/",
        "location /api/",
        "location /swagger",
        "location /grafana/",
        "location /prometheus/",
        "auth_basic_user_file /etc/nginx/conf.d/.htpasswd;",
        "client_max_body_size 100m;",
        "Upgrade $http_upgrade",
    ):
        assert snippet in https_tpl

    assert "/.well-known/acme-challenge/" in boot_tpl
    assert "nginx -t" in entrypoint
    assert "nginx -s reload" in entrypoint

    prom_cfg = yaml.safe_load(Path("monitoring/prometheus/prometheus.yml").read_text(encoding="utf-8"))
    jobs = {j["job_name"]: j for j in prom_cfg["scrape_configs"]}
    assert jobs["pipemind"]["static_configs"][0]["targets"] == ["ai-service:8000"]
    assert jobs["prometheus"]["metrics_path"] == "/prometheus/metrics"
    assert jobs["grafana"]["metrics_path"] == "/grafana/metrics"

    ds_cfg = yaml.safe_load(Path("monitoring/grafana/provisioning/datasources/prometheus.yml").read_text(encoding="utf-8"))
    assert ds_cfg["datasources"][0]["url"] == "http://prometheus:9090/prometheus"


@pytest.mark.docker
def test_docker_compose_config_validates_when_daemon_available():
    if shutil.which("docker") is None:
        pytest.skip("docker CLI is not installed.")
    proc = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True)
    if proc.returncode != 0:
        pytest.skip(f"docker compose unavailable: {proc.stderr.strip()}")
    cfg = subprocess.run(["docker", "compose", "config", "--quiet"], capture_output=True, text=True)
    assert cfg.returncode == 0, cfg.stderr
