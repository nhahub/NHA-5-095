#!/usr/bin/env bash
# Initial Let's Encrypt certificate issuance for pipemind.duckdns.org behind Docker Nginx.
set -euo pipefail

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

DOMAIN="${DOMAIN:-pipemind.duckdns.org}"
EMAIL="${CERTBOT_EMAIL:-}"

if [ -z "$EMAIL" ] || [[ "$EMAIL" == *"YOUR_EMAIL"* ]]; then
  echo "ERROR: Set a valid CERTBOT_EMAIL in .env before requesting certificates." >&2
  exit 1
fi

echo "==> Verifying DNS resolution for ${DOMAIN}..."
RESOLVED_IP="$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}' || true)"
if [ -z "$RESOLVED_IP" ]; then
  echo "ERROR: DNS lookup failed for ${DOMAIN}. Configure DuckDNS first." >&2
  exit 1
fi
echo "Resolved ${DOMAIN} -> ${RESOLVED_IP}"

echo "==> Starting application & HTTP bootstrap Nginx proxy..."
docker compose up -d --build nginx

echo "==> Waiting for Nginx HTTP challenge endpoint..."
for _ in $(seq 1 15); do
  if docker compose exec -T nginx curl -sf http://127.0.0.1/nginx-health >/dev/null; then
    break
  fi
  sleep 2
done

echo "==> Requesting Let's Encrypt certificate via webroot..."
docker compose run --rm --entrypoint certbot certbot certonly \
  --webroot -w /var/www/certbot \
  --email "$EMAIL" \
  --agree-tos --no-eff-email \
  --non-interactive \
  -d "$DOMAIN"

echo "==> Switching Nginx to production HTTPS configuration & validating with nginx -t..."
docker compose exec -T nginx sh -c '
  envsubst '\''${DOMAIN}'\'' < /etc/nginx/pipemind-templates/default.conf.template > /etc/nginx/conf.d/default.conf &&
  nginx -t &&
  nginx -s reload
'

echo "==> Testing renewal dry-run..."
docker compose run --rm --entrypoint certbot certbot renew --dry-run

echo "HTTPS is now active at https://${DOMAIN}/"
