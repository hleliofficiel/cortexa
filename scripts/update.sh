#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ $# == 1 && $1 == --check ]]; then
  exec python3 scripts/check_releases.py
fi
if [[ $# != 1 || ${1:-} != --backup-complete ]]; then
  echo 'Verify a recent recoverable backup, review image/version changes in staging, and pause traffic. Then run scripts/update.sh --backup-complete.' >&2
  exit 2
fi
if ! python3 scripts/check_releases.py; then
  echo "Release check incomplete; continuing with the existing checked-in pins only." >&2
fi
python3 scripts/settings.py check
scripts/dc pull --ignore-buildable
scripts/apply.sh
