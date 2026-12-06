#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

mkdir -p artifacts/logs artifacts/private-social-full-crawl .secrets

ENV_FILE="${GETINFO_PRIVATE_SOURCES_ENV:-$ROOT_DIR/.secrets/private-sources.env}"
if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi

LOCK_DIR="$ROOT_DIR/.secrets/private-sources.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
  echo "[getinfo] private source daemon already running; skip $(date -Is)"
  exit 0
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

RUN_ID="$(date +%F-%H%M%S)"
export GETINFO_PRIVATE_ARTIFACT_DIR="${GETINFO_PRIVATE_ARTIFACT_DIR:-artifacts/private-social-full-crawl/${RUN_ID}}"
export GETINFO_RUNTIME_DB="${GETINFO_RUNTIME_DB:-data/runtime.sqlite}"
export STUDYOS_VAULT="${STUDYOS_VAULT:-/Users/mengqingliu/StudyOS}"
mkdir -p "${GETINFO_PRIVATE_ARTIFACT_DIR}"

RUN_STDOUT="${GETINFO_PRIVATE_ARTIFACT_DIR}/daemon.stdout.log"
RUN_STDERR="${GETINFO_PRIVATE_ARTIFACT_DIR}/daemon.stderr.log"
exec > >(tee -a "$RUN_STDOUT") 2> >(tee -a "$RUN_STDERR" >&2)

echo "[getinfo] private source daemon run_id=${RUN_ID}"
echo "[getinfo] artifact_dir=${GETINFO_PRIVATE_ARTIFACT_DIR}"
echo "[getinfo] run_stdout=${RUN_STDOUT}"
echo "[getinfo] run_stderr=${RUN_STDERR}"
bash scripts/run_private_sources_full.sh
