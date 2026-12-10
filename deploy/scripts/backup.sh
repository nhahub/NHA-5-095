#!/usr/bin/env bash
# Logical backup script for PipeMind RDS PostgreSQL + runtime artifacts
set -euo pipefail

ENV_FILE="${1:-.env}"
[ -f "${ENV_FILE}" ] || { echo "Missing ${ENV_FILE}" >&2; exit 1; }

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="${BACKUP_DIR:-backups}/${STAMP}"
mkdir -p "${BACKUP_DIR}"
umask 077

CERT_PATH="${DB_SSLROOTCERT:-/etc/ssl/rds/global-bundle.pem}"
DUMP_FILE="${BACKUP_DIR}/${DB_NAME}_${STAMP}.dump"

echo "=== 1. Logical pg_dump backup of RDS database '${DB_NAME}' ==="
PGPASSWORD="${DB_PASSWORD}" pg_dump \
  --host="${DB_HOST}" \
  --port="${DB_PORT:-5432}" \
  --username="${DB_USER}" \
  --dbname="${DB_NAME}" \
  --format=custom \
  --no-owner \
  --no-acl \
  --file="${DUMP_FILE}" \
  "sslmode=${DB_SSLMODE:-VerifyFull} sslrootcert=${CERT_PATH}"

echo "Database dump saved: ${DUMP_FILE}"

echo "=== 2. Optional upload of encrypted metadata backup to S3 tracking/backups prefix ==="
if command -v aws >/dev/null 2>&1 && [ -n "${S3_BUCKET_NAME:-}" ]; then
  aws s3 cp "${DUMP_FILE}" "s3://${S3_BUCKET_NAME}/${S3_TRACKING_PREFIX:-tracking/}backups/${DB_NAME}_${STAMP}.dump" \
    --region "${AWS_REGION:-eu-north-1}" --sse AES256
  echo "Backup uploaded to S3 with AES256 encryption."
fi
