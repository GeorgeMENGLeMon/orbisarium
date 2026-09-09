#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

DATE="$(date +%F)"
ARTIFACT_DIR="${GETINFO_PRIVATE_ARTIFACT_DIR:-artifacts/private-social-full-crawl/${DATE}}"
PROFILE_DIR="${GETINFO_ZHIHU_PROFILE_DIR:-.secrets/browser-profiles/zhihu}"
BROWSER_CHANNEL="${GETINFO_ZHIHU_BROWSER_CHANNEL:-bundled}"
COLLECTION_URL="${GETINFO_ZHIHU_COLLECTION_URL:-https://www.zhihu.com/collection/747285069}"
DETAIL_LIMIT="${GETINFO_ZHIHU_DETAIL_LIMIT:-8}"
DETAIL_BATCH_SIZE="${GETINFO_ZHIHU_DETAIL_BATCH_SIZE:-2}"
MAX_ITEMS="${GETINFO_ZHIHU_MAX_ITEMS:-80}"
MAX_SCROLLS="${GETINFO_ZHIHU_MAX_SCROLLS:-12}"
STABLE_ROUNDS="${GETINFO_ZHIHU_STABLE_ROUNDS:-4}"
WAIT_MS="${GETINFO_ZHIHU_WAIT_MS:-800}"
DETAIL_TIMEOUT_MS="${GETINFO_ZHIHU_DETAIL_TIMEOUT_MS:-30000}"
BATCH_TIMEOUT_SECONDS="${GETINFO_ZHIHU_BATCH_TIMEOUT_SECONDS:-180}"
STUDYOS_VAULT="${STUDYOS_VAULT:-/Users/mengqingliu/StudyOS}"
DROPZONE="${GETINFO_ZHIHU_DROPZONE:-_Inbox/Dropzone/zhihu}"
RUNTIME_DB="${GETINFO_RUNTIME_DB:-data/runtime.sqlite}"
INCLUDE_COMMENTS="${GETINFO_ZHIHU_INCLUDE_COMMENTS:-1}"

mkdir -p "$ARTIFACT_DIR" "$PROFILE_DIR"
python3 scripts/init_runtime_sqlite.py --db "$RUNTIME_DB" >/dev/null
python3 scripts/cleanup_chrome_profile_singleton.py --profile-dir "$PROFILE_DIR" >/dev/null || true

OUT_JSON="${ARTIFACT_DIR}/zhihu-private-warmup.json"
OUT_CLEAN_JSON="${ARTIFACT_DIR}/zhihu-private-warmup.cleaned.json"
OUT_QUALITY_JSON="${ARTIFACT_DIR}/zhihu-private-warmup.quality.json"
OUT_BUNDLE_JSON="${ARTIFACT_DIR}/zhihu-private-warmup.capture-bundles.json"
echo "[getinfo] collecting Zhihu private warmup -> ${OUT_JSON}"

checkpoint_merge() {
  if (( ${#PARTS[@]} > 0 )); then
    python3 scripts/merge_private_social_crawls.py --inputs "${PARTS[@]}" --output "$OUT_JSON.tmp"
    mv "$OUT_JSON.tmp" "$OUT_JSON"
  fi
  if (( ${#FAILED_PARTS[@]} > 0 )); then
    printf '%s\n' "${FAILED_PARTS[@]}" > "${ARTIFACT_DIR}/zhihu-private-warmup.failed-parts.txt"
  fi
}

COMMENT_ARGS=()
if [[ "$INCLUDE_COMMENTS" == "1" ]]; then
  COMMENT_ARGS+=(--include-comments)
fi

PARTS=()
FAILED_PARTS=()
COLLECTION_TARGETS="${ARTIFACT_DIR}/zhihu-collection-targets.json"
TARGET_COUNT=0

bootstrap_collection_targets() {
  local bootstrap_json="${ARTIFACT_DIR}/zhihu-private-bootstrap.json"
  echo "[getinfo] bootstrapping Zhihu collection/home targets -> ${bootstrap_json}"
  python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "zhihu bootstrap targets" -- \
    node scripts/private_social_full_crawl.mjs \
      --platform zhihu \
      --profile-dir "$PROFILE_DIR" \
      --browser-channel "$BROWSER_CHANNEL" \
      --collection-url "$COLLECTION_URL" \
      --max-items "$MAX_ITEMS" \
      --max-scrolls "$MAX_SCROLLS" \
      --stable-rounds "$STABLE_ROUNDS" \
      --detail-limit 0 \
      --detail-timeout-ms "$DETAIL_TIMEOUT_MS" \
      --wait-ms "$WAIT_MS" \
      --output "$bootstrap_json"
  python3 - "$bootstrap_json" "$COLLECTION_TARGETS" <<'PY'
import json, sys
src, out = sys.argv[1], sys.argv[2]
payload = json.load(open(src, encoding='utf-8'))
items = ((payload.get('collection') or {}).get('items') or [])
json.dump({"items": items}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
}

retry_detail_part_individually() {
  local source_part="$1"
  local output_part="$2"
  local label_prefix="$3"
  local recovered_parts=()
  local count
  count="$(python3 - "$source_part" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding='utf-8'))
print(len(payload.get('items') or []))
PY
)"
  if [[ "$count" -eq 0 ]]; then
    return 1
  fi
  for (( idx=0; idx<count; idx++ )); do
    local single_target="${output_part%.json}.single-${idx}.target.json"
    local single_output="${output_part%.json}.single-${idx}.json"
    python3 - "$source_part" "$single_target" "$idx" <<'PY'
import json, sys
src, out, idx = sys.argv[1], sys.argv[2], int(sys.argv[3])
payload = json.load(open(src, encoding='utf-8'))
items = payload.get('items') or []
json.dump({"items": items[idx:idx+1]}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
    if python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "${label_prefix} single=${idx}" -- \
      node scripts/private_social_full_crawl.mjs \
        --platform zhihu \
        --profile-dir "$PROFILE_DIR" \
        --browser-channel "$BROWSER_CHANNEL" \
        --detail-source collection \
        --detail-input "$single_target" \
        --detail-limit 1 \
        --detail-timeout-ms "$DETAIL_TIMEOUT_MS" \
        --wait-ms "$WAIT_MS" \
        ${COMMENT_ARGS[@]+"${COMMENT_ARGS[@]}"} \
        --output "$single_output"; then
      recovered_parts+=("$single_output")
    fi
  done
  if (( ${#recovered_parts[@]} > 0 )); then
    python3 scripts/merge_private_social_crawls.py --inputs "${recovered_parts[@]}" --output "$output_part"
    return 0
  fi
  return 1
}

if (( DETAIL_LIMIT > DETAIL_BATCH_SIZE )); then
  if [[ ! -s "$COLLECTION_TARGETS" ]]; then
    bootstrap_collection_targets
  fi
  TARGET_COUNT="$(python3 - "$COLLECTION_TARGETS" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding='utf-8'))
print(len(payload.get('items') or []))
PY
)"
  if [[ "$TARGET_COUNT" -eq 0 ]]; then
    echo "[getinfo] no Zhihu collection targets found; emitting blocked artifact" >&2
    python3 - "$OUT_JSON" <<'PY'
import json, sys
payload = {
    "platform": "zhihu",
    "profile": {},
    "following": {"sets": [], "accounts": []},
    "home_feed": {"items": []},
    "collection": {"items": [], "detail_items": []},
    "blocked_diagnostics": [{"type": "no_collection_targets"}],
}
open(sys.argv[1], "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2))
PY
  else
    if (( DETAIL_LIMIT > TARGET_COUNT )); then
      echo "[getinfo] reducing Zhihu detail limit from ${DETAIL_LIMIT} to available targets ${TARGET_COUNT}" >&2
      DETAIL_LIMIT="$TARGET_COUNT"
    fi
  fi
fi

if (( DETAIL_LIMIT > DETAIL_BATCH_SIZE )) && [[ "$TARGET_COUNT" -gt 0 ]]; then
  offset=0
  while (( offset < DETAIL_LIMIT )); do
    part_limit="$DETAIL_BATCH_SIZE"
    if (( offset + part_limit > DETAIL_LIMIT )); then
      part_limit=$(( DETAIL_LIMIT - offset ))
    fi
    part_path="${ARTIFACT_DIR}/zhihu-private-warmup.part-${offset}.json"
    if [[ -s "$part_path" && "${GETINFO_ZHIHU_FORCE_PARTS:-0}" != "1" ]]; then
      echo "[getinfo] reusing existing Zhihu detail batch offset=${offset} -> ${part_path}"
      PARTS+=("$part_path")
      checkpoint_merge
      offset=$(( offset + part_limit ))
      continue
    fi
    echo "[getinfo] collecting Zhihu detail batch offset=${offset} limit=${part_limit} -> ${part_path}"
    TARGET_PART="${ARTIFACT_DIR}/zhihu-collection-targets.part-${offset}.json"
    python3 - "$COLLECTION_TARGETS" "$TARGET_PART" "$offset" "$part_limit" <<'PY'
import json, sys
src, out, offset, limit = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
payload = json.load(open(src, encoding='utf-8'))
items = (payload.get('items') or [])[offset:offset+limit]
json.dump({"items": items}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
    RUN_ARGS=(
      node scripts/private_social_full_crawl.mjs
      --platform zhihu
      --profile-dir "$PROFILE_DIR"
      --browser-channel "$BROWSER_CHANNEL"
      --detail-source collection
      --detail-input "$TARGET_PART"
      --detail-limit "$part_limit"
      --detail-timeout-ms "$DETAIL_TIMEOUT_MS"
      --wait-ms "$WAIT_MS"
      ${COMMENT_ARGS[@]+"${COMMENT_ARGS[@]}"}
      --output "$part_path"
    )
    if python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "zhihu batch offset=${offset}" -- \
      "${RUN_ARGS[@]}"; then
      PARTS+=("$part_path")
      checkpoint_merge
    else
      echo "[getinfo] Zhihu detail batch failed offset=${offset}; keeping partial run alive" >&2
      if retry_detail_part_individually "$TARGET_PART" "$part_path" "zhihu batch offset=${offset}"; then
        PARTS+=("$part_path")
      else
        FAILED_PARTS+=("${offset}:${part_limit}")
        if [[ -s "$part_path" ]]; then
          PARTS+=("$part_path")
        fi
      fi
      checkpoint_merge
    fi
    offset=$(( offset + part_limit ))
  done
  if (( ${#PARTS[@]} == 0 )); then
    python3 - "$OUT_JSON" "${FAILED_PARTS[*]}" <<'PY'
import json, sys
out, failures = sys.argv[1], sys.argv[2]
payload = {
    "platform": "zhihu",
    "profile": {},
    "following": {"sets": [], "accounts": []},
    "home_feed": {"items": []},
    "collection": {"items": [], "detail_items": []},
    "blocked_diagnostics": [{"type": "all_batches_failed", "failed_parts": failures}],
}
open(out, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2))
PY
  fi
else
  python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "zhihu single batch" -- \
    node scripts/private_social_full_crawl.mjs \
    --platform zhihu \
    --profile-dir "$PROFILE_DIR" \
    --browser-channel "$BROWSER_CHANNEL" \
    --collection-url "$COLLECTION_URL" \
    --max-items "$MAX_ITEMS" \
    --max-scrolls "$MAX_SCROLLS" \
    --stable-rounds "$STABLE_ROUNDS" \
    --detail-limit "$DETAIL_LIMIT" \
    --detail-timeout-ms "$DETAIL_TIMEOUT_MS" \
    --wait-ms "$WAIT_MS" \
    ${COMMENT_ARGS[@]+"${COMMENT_ARGS[@]}"} \
    --output "$OUT_JSON"
fi

echo "[getinfo] cleaning private capture -> ${OUT_CLEAN_JSON}"
python3 .codex/skills/getinfo-private-source-cleaner/scripts/clean_private_source_capture.py \
  --input "$OUT_JSON" \
  --output "$OUT_CLEAN_JSON" \
  --quality-report "$OUT_QUALITY_JSON" \
  --bundle-output "$OUT_BUNDLE_JSON" \
  --clipper-root "$STUDYOS_VAULT/_Inbox/Dropzone"

DOC_DIR="${ARTIFACT_DIR}/documents-expanded"
echo "[getinfo] ingesting private source documents -> ${RUNTIME_DB}"
python3 scripts/ingest_private_social_full_crawl.py \
  --inputs "$OUT_CLEAN_JSON" \
  --runtime-db "$RUNTIME_DB" \
  --artifact-root "$DOC_DIR"

echo "[getinfo] exporting Obsidian notes -> ${STUDYOS_VAULT}/${DROPZONE}"
python3 scripts/export_zhihu_to_studyos.py \
  --input "$OUT_CLEAN_JSON" \
  --vault "$STUDYOS_VAULT" \
  --dropzone "$DROPZONE" \
  --runtime-db "$RUNTIME_DB" \
  --min-score "${GETINFO_ZHIHU_EXPORT_MIN_SCORE:-55}"

echo "[getinfo] done"
echo "[getinfo] crawl: ${OUT_JSON}"
echo "[getinfo] cleaned: ${OUT_CLEAN_JSON}"
echo "[getinfo] quality: ${OUT_QUALITY_JSON}"
echo "[getinfo] bundles: ${OUT_BUNDLE_JSON}"
echo "[getinfo] docs: ${DOC_DIR}"
echo "[getinfo] dropzone: ${STUDYOS_VAULT}/${DROPZONE}/${DATE}"
