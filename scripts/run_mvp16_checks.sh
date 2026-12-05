#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
exec python scripts/accept_mvp16.py "$@"
