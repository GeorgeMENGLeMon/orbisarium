#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PROFILE_DIR="${GETINFO_ZHIHU_PROFILE_DIR:-.secrets/browser-profiles/zhihu}"
SMOKE_OUT="${GETINFO_ZHIHU_PROFILE_SMOKE_OUT:-artifacts/private-browser-login/zhihu-profile-smoke.json}"

mkdir -p "$(dirname "$SMOKE_OUT")" "$PROFILE_DIR"

echo "[getinfo] starting headed Zhihu profile refresh"
echo "[getinfo] profile_dir=${PROFILE_DIR}"

node scripts/zhihu_playwright_detail.mjs \
  --login \
  --headed \
  --url https://www.zhihu.com \
  --profile-dir "$PROFILE_DIR"

echo "[getinfo] running post-login smoke"
node scripts/private_social_full_crawl.mjs \
  --platform zhihu \
  --profile-dir "$PROFILE_DIR" \
  --browser-channel "${GETINFO_ZHIHU_BROWSER_CHANNEL:-bundled}" \
  --collection-url "${GETINFO_ZHIHU_COLLECTION_URL:-https://www.zhihu.com/collection/747285069}" \
  --max-items 3 \
  --max-scrolls 1 \
  --stable-rounds 1 \
  --detail-limit 0 \
  --wait-ms 400 \
  --output "$SMOKE_OUT"

echo "[getinfo] refresh finished"
echo "[getinfo] smoke_output=${SMOKE_OUT}"
