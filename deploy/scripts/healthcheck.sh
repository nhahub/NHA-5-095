#!/usr/bin/env bash
# Production health verification script for PipeMind
set -euo pipefail

ENV_FILE="${1:-.env}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"

if [ -f "${ENV_FILE}" ]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

DOMAIN="${APP_DOMAIN:-${DOMAIN:-pipemind.duckdns.org}}"

echo "=== 1. Compose service status ==="
docker compose -f "${COMPOSE_FILE}" ps

echo "=== 2. Nginx config validation ==="
docker compose -f "${COMPOSE_FILE}" exec -T nginx nginx -t

echo "=== 3. Internal API & AI readiness checks ==="
docker compose -f "${COMPOSE_FILE}" exec -T api curl -sf http://localhost:8080/health/live >/dev/null
docker compose -f "${COMPOSE_FILE}" exec -T api curl -sf http://localhost:8080/health/ready >/dev/null
docker compose -f "${COMPOSE_FILE}" exec -T ai-service python -m services.healthcheck >/dev/null
echo "Internal liveness & readiness checks passed."

echo "=== 4. Public HTTPS checks (if DNS/TLS active) ==="
if curl -sfk "https://${DOMAIN}/nginx-health" >/dev/null 2>&1; then
  curl -sf "https://${DOMAIN}/api/health" >/dev/null
  curl -sf "https://${DOMAIN}/api/health/ready" >/dev/null
  echo "Public HTTPS health endpoints verified for https://${DOMAIN}."
else
  echo "Notice: Public HTTPS endpoint https://${DOMAIN} not yet responding (check DNS/Certbot bootstrap)."
fi
