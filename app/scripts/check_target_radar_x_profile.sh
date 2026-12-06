#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PROFILE_DIR="${GETINFO_X_PROFILE_DIR:-.secrets/browser-profiles/x}"
ARTIFACT_DIR="${GETINFO_X_PROFILE_CHECK_DIR:-artifacts/private-browser-login/target-radar-x}"
CRAWL_OUT="${ARTIFACT_DIR}/profile-probe.private.json"
READINESS_OUT="${ARTIFACT_DIR}/profile-readiness.json"
MANIFEST_OUT="${ARTIFACT_DIR}/public-verification-manifest.json"
BROWSER_CHANNEL="${GETINFO_X_BROWSER_CHANNEL:-chrome}"

mkdir -p "$ARTIFACT_DIR"

if [[ ! -d "$PROFILE_DIR" ]]; then
  python3 scripts/target_radar_x_bridge.py readiness \
    --profile-dir "$PROFILE_DIR" \
    --output "$READINESS_OUT"
  exit $?
fi

python3 scripts/cleanup_chrome_profile_singleton.py --profile-dir "$PROFILE_DIR" >/dev/null || true
node scripts/private_social_full_crawl.mjs \
  --platform x \
  --profile-dir "$PROFILE_DIR" \
  --browser-channel "$BROWSER_CHANNEL" \
  --max-items 6 \
  --max-scrolls 2 \
  --stable-rounds 1 \
  --detail-limit 0 \
  --wait-ms 450 \
  --output "$CRAWL_OUT"

python3 scripts/target_radar_x_bridge.py readiness \
  --profile-dir "$PROFILE_DIR" \
  --crawl-input "$CRAWL_OUT" \
  --output "$READINESS_OUT"

python3 scripts/target_radar_x_bridge.py public-manifest \
  --crawl-input "$CRAWL_OUT" \
  --output "$MANIFEST_OUT"

echo "[getinfo] X Target Radar profile is ready"
echo "[getinfo] readiness=${READINESS_OUT}"
echo "[getinfo] public_manifest=${MANIFEST_OUT}"
