#!/usr/bin/env bash
# End-to-end validation suite for PipeMind HTTPS deployment (pipemind.duckdns.org).
set -euo pipefail

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

DOMAIN="${DOMAIN:-pipemind.duckdns.org}"
BASE_HTTPS="https://${DOMAIN}"
PROM_USER="${PROMETHEUS_AUTH_USER:-admin}"
PROM_PASS="${PROMETHEUS_AUTH_PASSWORD:-}"
GRAFANA_USER="${GRAFANA_ADMIN_USER:-admin}"
GRAFANA_PASS="${GRAFANA_ADMIN_PASSWORD:-}"

echo "=== 1. Container Health ==="
docker compose ps
docker compose exec -T nginx nginx -t

echo "=== 2. HTTP -> HTTPS Redirection ==="
REDIRECT_CODE="$(curl -s -o /dev/null -w '%{http_code}' "http://${DOMAIN}/")"
REDIRECT_LOC="$(curl -sI "http://${DOMAIN}/" | awk 'tolower($1)=="location:"{print $2}' | tr -d '\r')"
echo "HTTP / -> ${REDIRECT_CODE} -> ${REDIRECT_LOC}"
test "$REDIRECT_CODE" = "301"

echo "=== 3. Flutter Web Homepage & Deep Links ==="
curl -sf "${BASE_HTTPS}/" | grep -qi "flutter_bootstrap.js"
curl -sf "${BASE_HTTPS}/experiments" | grep -qi "flutter_bootstrap.js"
echo "Flutter SPA homepage and /experiments deep link OK"

echo "=== 4. ASP.NET Core Health, Swagger & End-to-End API / Upload ==="
curl -sf "${BASE_HTTPS}/api/health" >/dev/null
curl -sf "${BASE_HTTPS}/api/health/ready" >/dev/null
curl -sf "${BASE_HTTPS}/swagger" >/dev/null
curl -sf "${BASE_HTTPS}/openapi/v1.json" | grep -q "openapi"
echo "API health & OpenAPI/Swagger OK"

TMP_EMAIL="validate_$(date +%s)@example.com"
TMP_PASS="Validate!12345"
curl -sf -X POST "${BASE_HTTPS}/api/v1/auth/register" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"${TMP_EMAIL}\",\"password\":\"${TMP_PASS}\",\"displayName\":\"Deploy Validator\"}" >/dev/null
TOKEN="$(curl -sf -X POST "${BASE_HTTPS}/api/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"${TMP_EMAIL}\",\"password\":\"${TMP_PASS}\"}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')"

TMP_CSV="$(mktemp /tmp/pipemind_val_XXXX.csv)"
printf 'id,amount,region\n1,120.5,Cairo\n2,85.0,Giza\n3,210.0,Cairo\n' > "$TMP_CSV"
curl -sf -X POST "${BASE_HTTPS}/api/v1/datasets" \
  -H "Authorization: Bearer ${TOKEN}" \
  -F "Name=deploy_validation_csv" \
  -F "file=@${TMP_CSV};type=text/csv" >/dev/null
rm -f "$TMP_CSV"
echo "Auth + CSV upload through HTTPS Nginx proxy OK"

echo "=== 5. Grafana Subpath & Auth ==="
GRAFANA_HEALTH="$(curl -sf "${BASE_HTTPS}/grafana/api/health")"
echo "Grafana health: ${GRAFANA_HEALTH}"
if [ -n "$GRAFANA_PASS" ]; then
  DS_OUT="$(curl -sf -u "${GRAFANA_USER}:${GRAFANA_PASS}" "${BASE_HTTPS}/grafana/api/datasources")"
  echo "$DS_OUT" | grep -q "pipemind-prometheus"
  curl -sf -u "${GRAFANA_USER}:${GRAFANA_PASS}" "${BASE_HTTPS}/grafana/api/datasources/uid/pipemind-prometheus/health"
  echo "Grafana login & Prometheus datasource connectivity OK"
fi

echo "=== 6. Prometheus Auth Protection & Targets ==="
UNAUTH_CODE="$(curl -s -o /dev/null -w '%{http_code}' "${BASE_HTTPS}/prometheus/-/healthy")"
test "$UNAUTH_CODE" = "401"
echo "Unauthenticated /prometheus/ rejected with HTTP 401"
if [ -n "$PROM_PASS" ]; then
  curl -sf -u "${PROM_USER}:${PROM_PASS}" "${BASE_HTTPS}/prometheus/-/healthy" >/dev/null
  curl -sf -u "${PROM_USER}:${PROM_PASS}" "${BASE_HTTPS}/prometheus/api/v1/targets" | grep -q "ai-service:8000"
  echo "Authenticated /prometheus/ UI & targets OK"
fi

echo "=== 7. TLS Certificate & Internal Port Isolation ==="
echo | openssl s_client -servername "$DOMAIN" -connect "${DOMAIN}:443" 2>/dev/null | openssl x509 -noout -dates -subject
for priv_port in 5432 8000 8001 8080 9000 9001 9090 3000; do
  if timeout 2 bash -c "</dev/tcp/127.0.0.1/${priv_port}" 2>/dev/null; then
    echo "WARNING: Port ${priv_port} appears open on host!" >&2
    exit 1
  fi
done
echo "All internal service ports are private; only Nginx :80/:443 is exposed."
