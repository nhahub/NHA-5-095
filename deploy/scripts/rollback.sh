#!/usr/bin/env bash
# Safe rollback helper for PipeMind production EC2 host
set -euo pipefail

ENV_FILE="${1:-.env}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"
TARGET_REF="${2:-}"

if [ -z "${TARGET_REF}" ] && [ -f backups/last_deployed_commit.txt ]; then
  TARGET_REF="$(cat backups/last_deployed_commit.txt)"
fi

if [ -z "${TARGET_REF}" ]; then
  echo "Usage: bash deploy/scripts/rollback.sh <env-file> <git-commit-or-tag>" >&2
  exit 1
fi

echo "Rolling back code checkout to ${TARGET_REF} (database schema and S3/RDS data are preserved)..."
git fetch --all --tags || true
git checkout "${TARGET_REF}"

docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" up -d --build
bash deploy/scripts/healthcheck.sh "${ENV_FILE}"
echo "Rollback to ${TARGET_REF} complete. Note: revert DB migrations manually only if schema down-migration is verified."
