#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PROFILE_DIR="${GETINFO_X_PROFILE_DIR:-.secrets/browser-profiles/x}"
HOLD_SECONDS="${GETINFO_X_PROFILE_HOLD_SECONDS:-180}"
BROWSER_CHANNEL="${GETINFO_X_BROWSER_CHANNEL:-chrome}"
SMOKE_OUT="${GETINFO_X_PROFILE_SMOKE_OUT:-artifacts/private-browser-login/x-profile-smoke.json}"
READINESS_OUT="${GETINFO_X_PROFILE_READINESS_OUT:-artifacts/private-browser-login/x-profile-readiness.json}"
PUBLIC_MANIFEST_OUT="${GETINFO_X_PUBLIC_MANIFEST_OUT:-artifacts/private-browser-login/x-public-verification-manifest.json}"

mkdir -p "$(dirname "$SMOKE_OUT")" "$PROFILE_DIR"

echo "[getinfo] starting headed X profile refresh"
echo "[getinfo] profile_dir=${PROFILE_DIR}"
echo "[getinfo] hold_seconds=${HOLD_SECONDS}"
echo "[getinfo] complete manual login/verification in the dedicated profile window, then wait for auto-close"

node scripts/private_browser_collect.mjs \
  --login \
  --headed \
  --hold-seconds "$HOLD_SECONDS" \
  --platform x \
  --url https://x.com/home \
  --profile-dir "$PROFILE_DIR" \
  --output "$SMOKE_OUT" \
  --limit 1 \
  --detail-limit 0 \
  --scrolls 0

echo "[getinfo] running post-login smoke"
node scripts/private_social_full_crawl.mjs \
  --platform x \
  --profile-dir "$PROFILE_DIR" \
  --browser-channel "$BROWSER_CHANNEL" \
  --max-items 3 \
  --max-scrolls 1 \
  --stable-rounds 1 \
  --detail-limit 0 \
  --wait-ms 400 \
  --output "$SMOKE_OUT"

python3 scripts/target_radar_x_bridge.py readiness \
  --profile-dir "$PROFILE_DIR" \
  --crawl-input "$SMOKE_OUT" \
  --output "$READINESS_OUT"

python3 scripts/target_radar_x_bridge.py public-manifest \
  --crawl-input "$SMOKE_OUT" \
  --output "$PUBLIC_MANIFEST_OUT"

echo "[getinfo] refresh finished"
echo "[getinfo] smoke_output=${SMOKE_OUT}"
echo "[getinfo] readiness_output=${READINESS_OUT}"
echo "[getinfo] public_manifest=${PUBLIC_MANIFEST_OUT}"
