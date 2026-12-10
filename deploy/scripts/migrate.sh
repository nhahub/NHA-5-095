#!/usr/bin/env bash
# Safe, non-destructive PostgreSQL RDS migration runner for PipeMind
set -euo pipefail

ENV_FILE="${1:-.env}"
[ -f "${ENV_FILE}" ] || { echo "Missing ${ENV_FILE}" >&2; exit 1; }

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

CERT_PATH="${DB_SSLROOTCERT:-/etc/ssl/rds/global-bundle.pem}"
[ -f "${CERT_PATH}" ] || { echo "RDS CA cert missing at ${CERT_PATH}" >&2; exit 1; }

CONN_STR="Host=${DB_HOST};Port=${DB_PORT:-5432};Database=${DB_NAME};Username=${DB_USER};Password=${DB_PASSWORD};SSL Mode=${DB_SSLMODE:-VerifyFull};Root Certificate=${CERT_PATH}"

echo "=== Checking EF Core migrations for AppDbContext ==="
if command -v dotnet >/dev/null 2>&1; then
  dotnet ef migrations list \
    --project backend/src/TheAnalyst.API \
    --startup-project backend/src/TheAnalyst.API \
    --connection "${CONN_STR}"

  echo "Applying pending EF Core migrations..."
  dotnet ef database update \
    --project backend/src/TheAnalyst.API \
    --startup-project backend/src/TheAnalyst.API \
    --connection "${CONN_STR}"
else
  echo "Running EF Core database update via ephemeral .NET SDK container..."
  docker run --rm \
    -v "$(pwd)/backend:/src" \
    -v "${CERT_PATH}:/etc/ssl/rds/global-bundle.pem:ro" \
    -w /src/src/TheAnalyst.API \
    -e "ConnectionStrings__DefaultConnection=${CONN_STR}" \
    mcr.microsoft.com/dotnet/sdk:10.0 \
    /bin/sh -c "dotnet tool install --global dotnet-ef --version 10.0.* >/dev/null && /root/.dotnet/tools/dotnet-ef database update --no-build || /root/.dotnet/tools/dotnet-ef database update"
fi

echo "Database migrations completed successfully."
