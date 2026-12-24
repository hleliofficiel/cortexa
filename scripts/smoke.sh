#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
domain=$(python3 scripts/settings.py get APP_DOMAIN)
base=https://$domain
scripts/dc ps
scripts/dc exec -T edge nginx -t
check() {
  local url=$1 expected=$2 actual
  actual=$(curl --silent --show-error --max-time 12 --output /dev/null --write-out '%{http_code}' "$url")
  printf '%s %s (expected %s)\n' "$actual" "$url" "$expected"
  if [[ $actual != "$expected" ]]; then return 1; fi
}
check "http://$domain/" 308
check "$base/health" 200
check "$base/auth/realms/ai/.well-known/openid-configuration" 200
check "$base/auth/admin/master/console/" 404
check "$base/_edge_authorize" 404
check "$base/v1/models" 401
check "$base/admin/" 401
check "$base/admin/librechat/" 302
check "$base/superadmin/ui/" 302
printf 'Unauthenticated checks complete. Run the separate signed-in and provider checks in the README.\n'
