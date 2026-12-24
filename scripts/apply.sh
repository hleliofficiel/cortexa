#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
exec 9>/run/lock/ai-platform-install.lock
flock -n 9 || { echo 'Another platform change is running.' >&2; exit 1; }
python3 scripts/settings.py render
scripts/dc config --quiet
# Bind-mounted configs are written atomically and need fresh container mounts.
# This stops in-flight model requests; reconcile holds before and after changes.
scripts/dc up -d --force-recreate --wait --wait-timeout 900 edge wallet litellm chat native-admin
scripts/dc ps
echo 'Keycloak imports its initial realm once. For live registration changes run scripts/idp.sh sync-registration.'
