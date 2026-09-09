#!/usr/bin/env bash
set -euo pipefail

RUN_DIR="${1:-}"
if [[ -z "${RUN_DIR}" ]]; then
  echo "usage: scripts/codex_review_failed_run.sh <run-artifact-dir>" >&2
  exit 2
fi

codex exec --json "Review this GetInformation failed run directory: ${RUN_DIR}. Summarize root cause and write a repair proposal. Do not mutate production config."
