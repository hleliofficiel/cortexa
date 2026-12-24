#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd -- "$root"
trap 'echo "Install stopped at line $LINENO. It did not erase persistent volumes. Fix the reported error, then run install.sh again." >&2' ERR
if [[ $EUID != 0 ]]; then echo 'Run as root: sudo ./install.sh DOMAIN ACME_EMAIL ADMIN_EMAIL' >&2; exit 1; fi
if [[ ! -r /etc/os-release ]]; then echo 'This installer supports Ubuntu Server.' >&2; exit 1; fi
. /etc/os-release
case "${ID:-}:${VERSION_ID:-}" in ubuntu:22.04|ubuntu:24.04|ubuntu:26.04) ;; *) echo 'Use Ubuntu Server 22.04, 24.04 or 26.04 LTS.' >&2; exit 1;; esac
if [[ ! $root =~ ^/[A-Za-z0-9/_.-]+$ ]]; then echo 'Install in a root-owned path without spaces, e.g. /opt/cortexa.' >&2; exit 1; fi
p=$root
while [[ $p != / ]]; do
    mode=$(stat -c %a "$p")
    if [[ $(stat -c %u "$p") != 0 ]] || (( (8#$mode & 0022) != 0 )); then
        echo 'Clone Cortexa as root into /opt; the installer will not grant root execution to a writable directory.' >&2; exit 1
    fi
    p=$(dirname "$p")
done
source_paths=("$root/scripts" "$root/wallet" "$root/config" "$root/docker-compose.yml" "$root/.env.example")
if [[ -e .env || -L .env ]]; then source_paths+=("$root/.env"); fi
unsafe_source=$(find "${source_paths[@]}" \
    \( -type l -o ! -user root -o -perm /022 \) -print -quit)
if [[ -n $unsafe_source ]]; then
    echo 'Cortexa deployment files must be owned by root and must not contain writable or symbolic-linked files.' >&2; exit 1
fi
if [[ $# == 0 && -f .env ]]; then
    domain=$(python3 scripts/settings.py get APP_DOMAIN)
    acme_email=$(python3 scripts/settings.py get ACME_EMAIL)
    admin_email=$(python3 scripts/settings.py get ADMIN_EMAIL)
elif [[ $# == 3 ]]; then
    domain=$1 acme_email=$2 admin_email=$3
else
    echo 'Usage: sudo ./install.sh DOMAIN ACME_EMAIL ADMIN_EMAIL (or no args on rerun)' >&2; exit 2
fi
exec 9>/run/lock/ai-platform-install.lock
flock -n 9 || { echo 'Another platform installer is running.' >&2; exit 1; }
python3 scripts/settings.py bootstrap "$domain" "$acme_email" "$admin_email"
if ! getent ahosts "$domain"; then echo 'DNS must already point to this server before requesting a certificate.' >&2; exit 1; fi
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl certbot python3-yaml
if ! command -v docker || ! docker compose version; then
    if dpkg-query -W -f='${db:Status-Abbrev}\n' docker.io 2>&1 | grep -q '^ii'; then
        echo 'An Ubuntu docker.io install is present without Compose. Add its Compose v2 plugin before rerunning, or migrate Docker yourself. No existing Docker installation was removed.' >&2; exit 1
    fi
    install -d -m 0755 /etc/apt/keyrings
    curl --fail --show-error --silent --location https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    arch=$(dpkg --print-architecture)
    cat >/etc/apt/sources.list.d/ai-platform-docker.sources <<SRC
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $arch
Signed-By: /etc/apt/keyrings/docker.asc
SRC
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
systemctl enable --now docker.service
docker --context default info --format 'Docker Engine {{.ServerVersion}}'
python3 scripts/settings.py render
scripts/dc config --quiet
install -d -m 0755 /var/lib/ai-platform-acme/.well-known /var/lib/ai-platform-acme/.well-known/acme-challenge /etc/letsencrypt/renewal-hooks/deploy
if [[ ! -s /etc/letsencrypt/live/$domain/fullchain.pem || ! -s /etc/letsencrypt/live/$domain/privkey.pem ]]; then
    [[ -z $(ss -H -ltn 'sport = :80') ]] || { echo 'Port 80 is busy. Stop the current web server or install the certificate for this domain before rerunning.' >&2; exit 1; }
    helper=ai-acme-${domain//./-}
    docker --context default run --rm -d --name "$helper" -p 80:80 \
      -v /var/lib/ai-platform-acme:/usr/share/nginx/html:ro nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
    trap 'docker --context default stop "$helper" || true' EXIT
    certbot certonly --webroot -w /var/lib/ai-platform-acme --cert-name "$domain" -d "$domain" \
      --non-interactive --agree-tos --email "$acme_email" --keep-until-expiring
    docker --context default stop "$helper"
    trap - EXIT
fi
# Renewals use webroot from the saved Certbot lineage. On successful renewal, reload Nginx.
ROOT_DIR="$root" AI_DOMAIN="$domain" python3 - <<'PY'
import os, shlex
from pathlib import Path
root,domain=os.environ['ROOT_DIR'],os.environ['AI_DOMAIN']
p=Path('/etc/letsencrypt/renewal-hooks/deploy/cortexa-reload-edge')
p.write_text('#!/bin/sh\nset -e\ndomain=$(/usr/bin/python3 '+shlex.quote(root+'/scripts/settings.py')+' get APP_DOMAIN)\ncase " ${RENEWED_DOMAINS:-} " in\n  *" $domain "*) exec '+shlex.quote(root+'/scripts/dc')+' exec -T edge nginx -s reload ;;\nesac\n')
p.chmod(0o755)
PY
systemctl enable --now certbot.timer
# Install the narrow local apply service. The web container never gets Docker or a host write mount.
cat >/etc/systemd/system/cortexa-reconcile.service <<UNIT
[Unit]
Description=Apply validated Cortexa configuration changes
After=docker.service
Requires=docker.service
[Service]
Type=oneshot
WorkingDirectory=$root
ExecStart=/usr/bin/python3 $root/scripts/reconcile_setup.py
TimeoutStartSec=35min
UMask=0077
UNIT
cat >/etc/systemd/system/cortexa-reconcile.timer <<'UNIT'
[Unit]
Description=Check the local Cortexa setup queue
[Timer]
OnBootSec=2min
OnUnitInactiveSec=1min
AccuracySec=12s
Unit=cortexa-reconcile.service
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now cortexa-reconcile.timer
scripts/dc pull --ignore-buildable
scripts/dc up -d --build --wait --wait-timeout 900
scripts/dc ps
printf '\nChat: https://%s/\nWallet: https://%s/account/\nAdmin: https://%s/admin/\n' "$domain" "$domain" "$domain"
printf 'On this server only, read the generated platform-operator and proxy-operator passwords from .env. Do not send them to anyone.\n'
printf 'Sign into /admin/setup/ and add an official provider key. See README.md before going live.\n'
