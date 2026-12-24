#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
export PYTHONPATH="$PWD/wallet${PYTHONPATH:+:$PYTHONPATH}"
python -m pytest -q -rs tests
