#!/usr/bin/env bash
# Ubuntu 24.04 LTS EC2 bootstrap script for PipeMind production host (/opt/pipemind)
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
  echo "Run as root or via sudo: sudo bash deploy/scripts/bootstrap.sh" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive

echo "=== 1. Base OS packages & PostgreSQL client ==="
apt-get update -y
apt-get install -y --no-install-recommends \
  ca-certificates curl gnupg lsb-release git jq unzip postgresql-client openssl

echo "=== 2. Official Docker Engine & Compose Plugin ==="
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  chmod a+r /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
fi

echo "=== 3. AWS CLI v2 ==="
if ! command -v aws >/dev/null 2>&1; then
  TMP_AWS="$(mktemp -d)"
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "${TMP_AWS}/awscliv2.zip"
  unzip -q "${TMP_AWS}/awscliv2.zip" -d "${TMP_AWS}"
  "${TMP_AWS}/aws/install"
  rm -rf "${TMP_AWS}"
fi

echo "=== 4. AWS RDS Global CA Bundle ==="
mkdir -p /etc/ssl/rds
curl -fsSL "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem" -o /etc/ssl/rds/global-bundle.pem
chmod 0644 /etc/ssl/rds/global-bundle.pem

echo "=== 5. Deployment Directory (/opt/pipemind) ==="
mkdir -p /opt/pipemind/data /opt/pipemind/outputs /opt/pipemind/logs /opt/pipemind/tracking /opt/pipemind/backups
echo "Bootstrap complete. Verify IAM role and copy .env before running deploy.sh."
