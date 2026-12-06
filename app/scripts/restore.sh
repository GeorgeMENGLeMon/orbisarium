#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "usage: scripts/restore.sh <getinformation-runtime-bundle.tar.gz> [restore options]" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec "${ROOT}/scripts/restore_runtime.py" --repo-root "${ROOT}" "$@"
