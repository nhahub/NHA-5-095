#!/bin/sh
set -eu

DOMAIN="${DOMAIN:-pipemind.duckdns.org}"
export DOMAIN

CERT_FULLCHAIN="/etc/letsencrypt/live/${DOMAIN}/fullchain.pem"
CERT_PRIVKEY="/etc/letsencrypt/live/${DOMAIN}/privkey.pem"
HTPASSWD_FILE="/etc/nginx/conf.d/.htpasswd"
CONF_OUT="/etc/nginx/conf.d/default.conf"

PROM_USER="${PROMETHEUS_AUTH_USER:-admin}"
PROM_PASS="${PROMETHEUS_AUTH_PASSWORD:-}"

if [ -z "$PROM_PASS" ]; then
    echo "WARNING: PROMETHEUS_AUTH_PASSWORD is empty; generating a random ephemeral password in memory." >&2
    PROM_PASS="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)"
fi

mkdir -p /etc/nginx/conf.d /var/www/certbot
htpasswd -nbB "$PROM_USER" "$PROM_PASS" > "$HTPASSWD_FILE"

chown root:nginx "$HTPASSWD_FILE"
chown root:nginx "$HTPASSWD_FILE"
chmod 640 "$HTPASSWD_FILE"
cert_fingerprint() {
    if [ -f "$CERT_FULLCHAIN" ] && [ -f "$CERT_PRIVKEY" ]; then
        sha256sum "$CERT_FULLCHAIN" "$CERT_PRIVKEY" | sha256sum | awk '{print $1}'
    else
        echo "none"
    fi
}

render_config() {
    if [ -f "$CERT_FULLCHAIN" ] && [ -f "$CERT_PRIVKEY" ]; then
        echo "PipeMind Nginx: Enabling HTTPS configuration for ${DOMAIN}"
        envsubst '${DOMAIN}' < /etc/nginx/pipemind-templates/default.conf.template > "$CONF_OUT"
    else
        echo "PipeMind Nginx: Certificates not found yet for ${DOMAIN}; starting HTTP bootstrap configuration."
        envsubst '${DOMAIN}' < /etc/nginx/pipemind-templates/http-bootstrap.conf.template > "$CONF_OUT"
    fi
    nginx -t
}

LAST_FP="$(cert_fingerprint)"
render_config

# Watch for newly issued or renewed certificates and reload cleanly after `nginx -t`
(
    while true; do
        sleep 21600 &
        wait $! || exit 0
        NEW_FP="$(cert_fingerprint)"
        if [ "$NEW_FP" != "$LAST_FP" ]; then
            echo "PipeMind Nginx: Certificate change detected; validating and reloading."
            if render_config; then
                nginx -s reload
                LAST_FP="$NEW_FP"
            else
                echo "PipeMind Nginx: Validation failed after cert change; keeping active configuration." >&2
            fi
        fi
    done
) &

exec nginx -g "daemon off;"
