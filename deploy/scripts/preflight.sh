#!/usr/bin/env bash
# Pre-deployment validation for PipeMind AWS production stack
set -euo pipefail

ENV_FILE="${1:-.env}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.prod.yml}"

if [ ! -f "${ENV_FILE}" ]; then
  echo "ERROR: Environment file '${ENV_FILE}' not found. Copy .env.production.example to .env first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

fail() { echo "PREFLIGHT FAILED: $*" >&2; exit 1; }

echo "=== 1. Checking required production variables ==="
for var in APP_DOMAIN DB_HOST DB_NAME DB_USER DB_PASSWORD S3_BUCKET_NAME Jwt__SigningKey INTERNAL_AI_SERVICE_KEY; do
  if [ -z "${!var:-}" ]; then
    fail "Missing required environment variable: ${var}"
  fi
done

if [ "${#Jwt__SigningKey}" -lt 32 ]; then
  fail "Jwt__SigningKey must be at least 32 characters."
fi

if [ -z "${OPENROUTER_API_KEY:-}" ] && [ -z "${GROQ_API_KEY:-}" ]; then
  fail "Configure at least OPENROUTER_API_KEY or GROQ_API_KEY."
fi

if [ -z "${E2B_API_KEY:-}" ]; then
  fail "E2B_API_KEY must be configured."
fi

echo "=== 2. Checking AWS region, RDS cert & host resources ==="
if [ "${AWS_REGION:-}" != "eu-north-1" ]; then
  fail "AWS_REGION must be eu-north-1 (found '${AWS_REGION:-}')."
fi

CERT_PATH="${DB_SSLROOTCERT:-/etc/ssl/rds/global-bundle.pem}"
[ -f "${CERT_PATH}" ] || fail "RDS CA certificate bundle not found at ${CERT_PATH}. Run bootstrap.sh first."

MEM_KB="$(awk '/MemTotal/ {print $2}' /proc/meminfo 2>/dev/null || echo 4000000)"
DISK_AVAIL_GB="$(df -BG . | awk 'NR==2 {gsub(/G/,"",$4); print $4}')"
echo "Detected RAM: $((MEM_KB / 1024)) MB | Free disk: ${DISK_AVAIL_GB} GB"
if [ "${DISK_AVAIL_GB:-0}" -lt 5 ]; then
  fail "At least 5 GB free disk space required before deployment."
fi

echo "=== 3. Checking IMDSv2 IAM role & S3 bucket access (if running on EC2) ==="
if TOKEN="$(curl -s -m 2 -X PUT "http://169.254.169.254/latest/api/token" -H "X-aws-ec2-metadata-token-ttl-seconds: 60" || true)" && [ -n "${TOKEN}" ]; then
  ROLE_NAME="$(curl -sf -H "X-aws-ec2-metadata-token: ${TOKEN}" http://169.254.169.254/latest/meta-data/iam/security-credentials/ || true)"
  [ -n "${ROLE_NAME}" ] || fail "No IAM instance profile attached to EC2 instance."
  echo "Attached EC2 IAM role: ${ROLE_NAME}"
fi

if command -v aws >/dev/null 2>&1; then
  aws s3api head-bucket --bucket "${S3_BUCKET_NAME}" --region "${AWS_REGION}" >/dev/null \
    || fail "Cannot access S3 bucket '${S3_BUCKET_NAME}' in ${AWS_REGION}."
  echo "S3 bucket access verified."
fi

echo "=== 4. Validating Docker Compose configuration ==="
docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" config --quiet
echo "Preflight checks passed."
