#!/usr/bin/env bash
# Production deployment script for PipeMind on AWS EC2
set -euo pipefail

ENV_FILE="${1:-.env}"
PROFILE_ARGS=""
if [ "${ENABLE_MONITORING:-0}" = "1" ]; then
  PROFILE_ARGS="--profile monitoring"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="docker-compose.prod.yml"

echo "=== Step 1/5: Preflight validation ==="
bash "${SCRIPT_DIR}/preflight.sh" "${ENV_FILE}"

echo "=== Step 2/5: Recording rollback tag ==="
mkdir -p backups
git rev-parse --short HEAD > backups/last_deployed_commit.txt 2>/dev/null || true

echo "=== Step 3/5: Building production images ==="
# shellcheck disable=SC2086
docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" ${PROFILE_ARGS} build

echo "=== Step 4/5: Applying database migrations ==="
if [ "${SKIP_MIGRATIONS:-0}" != "1" ]; then
  bash "${SCRIPT_DIR}/migrate.sh" "${ENV_FILE}"
fi

echo "=== Step 5/5: Starting services & checking health ==="
# shellcheck disable=SC2086
docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" ${PROFILE_ARGS} up -d --remove-orphans

sleep 8
bash "${SCRIPT_DIR}/healthcheck.sh" "${ENV_FILE}"
echo "PipeMind production deployment succeeded."
