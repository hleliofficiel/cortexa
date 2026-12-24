#!/usr/bin/env bash
# Keycloak admin API is not exposed through Nginx. This runs kcadm inside its container.
set -Eeuo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
case ${1:-} in
  list) [[ $# == 1 ]] ;;
  create-verified|create-temporary) [[ $# == 3 && $2 =~ ^[A-Za-z0-9._-]{3,80}$ && $3 == *@*.* ]] ;;
  enable|disable|delete) [[ $# == 2 && $2 =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]] ;;
  sync-registration) [[ $# == 1 ]] ;;
  sync-clients) [[ $# == 2 && $2 =~ ^[a-z0-9][a-z0-9.-]+$ ]] ;;
  *) echo 'Usage: idp.sh list | create-verified USERNAME EMAIL | create-temporary USERNAME EMAIL | enable UUID | disable UUID | delete UUID | sync-registration' >&2; exit 2;;
esac
if [[ $1 == sync-registration ]]; then
    python3 scripts/settings.py render
fi
# Wallet is the enforcement point for every model call. Disable it first; enable it last.
if [[ $1 == disable || $1 == delete ]]; then
    scripts/dc exec -T wallet python /app/operator_ctl.py "$1" "$2"
fi
scripts/dc exec -T identity bash /opt/keycloak/cortexa-idp.sh "$@"
if [[ $1 == enable ]]; then
    scripts/dc exec -T wallet python /app/operator_ctl.py enable "$2"
fi
