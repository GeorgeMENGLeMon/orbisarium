#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

DATE="$(date +%F)"
ARTIFACT_DIR="${GETINFO_PRIVATE_ARTIFACT_DIR:-artifacts/private-social-full-crawl/${DATE}}"
RUNTIME_DB="${GETINFO_RUNTIME_DB:-data/runtime.sqlite}"
STUDYOS_VAULT="${STUDYOS_VAULT:-/Users/mengqingliu/StudyOS}"
RECOMMENDATION_TIMEOUT_SECONDS="${GETINFO_ZHIHU_RECOMMENDATION_TIMEOUT_SECONDS:-300}"
RECOMMENDATION_DETAIL_BATCH_SIZE="${GETINFO_ZHIHU_RECOMMENDATION_DETAIL_BATCH_SIZE:-3}"

mkdir -p "$ARTIFACT_DIR" data

echo "[getinfo] private source warmup artifact dir: ${ARTIFACT_DIR}"
python3 scripts/init_runtime_sqlite.py --db "$RUNTIME_DB" >/dev/null

if [[ "${GETINFO_RUN_ZHIHU:-1}" == "1" ]]; then
  echo "[getinfo] === Zhihu warmup ==="
  GETINFO_PRIVATE_ARTIFACT_DIR="$ARTIFACT_DIR" \
  GETINFO_RUNTIME_DB="$RUNTIME_DB" \
  STUDYOS_VAULT="$STUDYOS_VAULT" \
  bash scripts/run_private_zhihu_warmup.sh

  if [[ "${GETINFO_RUN_ZHIHU_RECOMMENDATION_DETAILS:-1}" == "1" ]]; then
    echo "[getinfo] === Zhihu high-value recommendation detail expansion ==="
    ZHIHU_TARGETS="$ARTIFACT_DIR/zhihu-home-targets.json"
    ZHIHU_TARGET_INPUT="$ARTIFACT_DIR/zhihu-private-bootstrap.json"
    if [[ ! -s "$ZHIHU_TARGET_INPUT" ]]; then
      ZHIHU_TARGET_INPUT="$ARTIFACT_DIR/zhihu-private-warmup.cleaned.json"
    fi
    python3 scripts/select_private_zhihu_targets.py \
      --input "$ZHIHU_TARGET_INPUT" \
      --output "$ZHIHU_TARGETS" \
      --report "$ARTIFACT_DIR/zhihu-home-targets.report.json" \
      --limit "${GETINFO_ZHIHU_RECOMMENDATION_DETAIL_LIMIT:-12}" \
      --min-score "${GETINFO_ZHIHU_RECOMMENDATION_MIN_SCORE:-55}"

    HOME_DETAIL_JSON="$ARTIFACT_DIR/zhihu-home-detail-warmup.json"
    HOME_PARTS=()
    HOME_FAILED=()
    HOME_LIMIT="${GETINFO_ZHIHU_RECOMMENDATION_DETAIL_LIMIT:-12}"
    HOME_TARGET_COUNT="$(python3 - "$ZHIHU_TARGETS" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding='utf-8'))
print(len(payload.get('items') or []))
PY
)"
    if [[ "$HOME_TARGET_COUNT" -eq 0 ]]; then
      echo "[getinfo] warning: Zhihu recommendation target selection returned 0 items; skipping detail expansion" >&2
      cat > "$HOME_DETAIL_JSON" <<JSON
{"platform":"zhihu","blocked_diagnostics":[{"stage":"recommendation_detail_expansion","status":"no_targets_selected"}],"items":[]}
JSON
    else
    if (( HOME_LIMIT > HOME_TARGET_COUNT )); then
      echo "[getinfo] reducing Zhihu recommendation detail limit from ${HOME_LIMIT} to selected targets ${HOME_TARGET_COUNT}" >&2
      HOME_LIMIT="$HOME_TARGET_COUNT"
    fi
    HOME_OFFSET=0
    while (( HOME_OFFSET < HOME_LIMIT )); do
      HOME_PART_LIMIT="$RECOMMENDATION_DETAIL_BATCH_SIZE"
      if (( HOME_OFFSET + HOME_PART_LIMIT > HOME_LIMIT )); then
        HOME_PART_LIMIT=$(( HOME_LIMIT - HOME_OFFSET ))
      fi
      HOME_TARGET_PART="$ARTIFACT_DIR/zhihu-home-targets.part-${HOME_OFFSET}.json"
      HOME_OUTPUT_PART="$ARTIFACT_DIR/zhihu-home-detail-warmup.part-${HOME_OFFSET}.json"
      python3 - "$ZHIHU_TARGETS" "$HOME_TARGET_PART" "$HOME_OFFSET" "$HOME_PART_LIMIT" <<'PY'
import json, sys
src, out, offset, limit = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
payload = json.load(open(src, encoding='utf-8'))
items = (payload.get('items') or [])[offset:offset+limit]
json.dump({"items": items}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
      HOME_TARGET_PART_COUNT="$(python3 - "$HOME_TARGET_PART" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding='utf-8'))
print(len(payload.get('items') or []))
PY
)"
      if [[ "$HOME_TARGET_PART_COUNT" -eq 0 ]]; then
        HOME_OFFSET=$(( HOME_OFFSET + HOME_PART_LIMIT ))
        continue
      fi
      python3 scripts/cleanup_chrome_profile_singleton.py --profile-dir "${GETINFO_ZHIHU_PROFILE_DIR:-.secrets/browser-profiles/zhihu}" >/dev/null || true
      if python3 scripts/run_with_timeout.py --seconds "$RECOMMENDATION_TIMEOUT_SECONDS" --label "zhihu recommendation detail expansion offset=${HOME_OFFSET}" -- \
        node scripts/private_social_full_crawl.mjs \
          --platform zhihu \
          --profile-dir "${GETINFO_ZHIHU_PROFILE_DIR:-.secrets/browser-profiles/zhihu}" \
          --browser-channel "${GETINFO_ZHIHU_BROWSER_CHANNEL:-bundled}" \
          --detail-source home_feed \
          --detail-input "$HOME_TARGET_PART" \
          --detail-limit "$HOME_PART_LIMIT" \
          --detail-timeout-ms "${GETINFO_ZHIHU_DETAIL_TIMEOUT_MS:-30000}" \
          --max-items "${GETINFO_ZHIHU_MAX_ITEMS:-80}" \
          --max-scrolls "${GETINFO_ZHIHU_MAX_SCROLLS:-12}" \
          --stable-rounds "${GETINFO_ZHIHU_STABLE_ROUNDS:-4}" \
          --wait-ms "${GETINFO_ZHIHU_WAIT_MS:-800}" \
          --include-comments \
          --output "$HOME_OUTPUT_PART"; then
        HOME_PARTS+=("$HOME_OUTPUT_PART")
      else
        echo "[getinfo] warning: Zhihu recommendation detail batch failed offset=${HOME_OFFSET}; continuing" >&2
        HOME_FAILED+=("${HOME_OFFSET}:${HOME_PART_LIMIT}")
        if [[ -s "$HOME_OUTPUT_PART" ]]; then
          HOME_PARTS+=("$HOME_OUTPUT_PART")
        fi
      fi
      HOME_OFFSET=$(( HOME_OFFSET + HOME_PART_LIMIT ))
    done

    if (( ${#HOME_PARTS[@]} > 0 )); then
      python3 scripts/merge_private_social_crawls.py --inputs "${HOME_PARTS[@]}" --output "$HOME_DETAIL_JSON"

      python3 .codex/skills/getinfo-private-source-cleaner/scripts/clean_private_source_capture.py \
        --input "$HOME_DETAIL_JSON" \
        --output "$ARTIFACT_DIR/zhihu-home-detail-warmup.cleaned.json" \
        --quality-report "$ARTIFACT_DIR/zhihu-home-detail-warmup.quality.json" \
        --bundle-output "$ARTIFACT_DIR/zhihu-home-detail-warmup.capture-bundles.json" \
        --clipper-root "$STUDYOS_VAULT/_Inbox/Dropzone"

      python3 scripts/ingest_private_social_full_crawl.py \
        --inputs "$ARTIFACT_DIR/zhihu-home-detail-warmup.cleaned.json" \
        --runtime-db "$RUNTIME_DB" \
        --artifact-root "$ARTIFACT_DIR/documents-expanded"

      python3 scripts/export_zhihu_to_studyos.py \
        --input "$ARTIFACT_DIR/zhihu-home-detail-warmup.cleaned.json" \
        --vault "$STUDYOS_VAULT" \
        --dropzone "${GETINFO_ZHIHU_DROPZONE:-_Inbox/Dropzone/zhihu}" \
        --runtime-db "$RUNTIME_DB" \
        --min-score "${GETINFO_ZHIHU_EXPORT_MIN_SCORE:-55}"
    else
      echo "[getinfo] warning: Zhihu recommendation detail expansion produced no successful batch; continuing" >&2
      cat > "$HOME_DETAIL_JSON" <<JSON
{"platform":"zhihu","blocked_diagnostics":[{"stage":"recommendation_detail_expansion","status":"failed_or_timeout"}],"items":[]}
JSON
    fi
    fi
  fi
fi

if [[ "${GETINFO_RUN_X:-1}" == "1" ]]; then
  echo "[getinfo] === X warmup ==="
  GETINFO_PRIVATE_ARTIFACT_DIR="$ARTIFACT_DIR" \
  GETINFO_RUNTIME_DB="$RUNTIME_DB" \
  STUDYOS_VAULT="$STUDYOS_VAULT" \
  bash scripts/run_private_x_warmup.sh
fi

echo "[getinfo] === private source research queue ==="
python3 scripts/build_private_source_research_queue.py \
  --input-dir "$ARTIFACT_DIR" \
  --runtime-db "$RUNTIME_DB" \
  --output-dir "$ARTIFACT_DIR"

echo "[getinfo] === QA report ==="
python3 scripts/private_source_qa_report.py \
  --artifact-dir "$ARTIFACT_DIR" \
  --runtime-db "$RUNTIME_DB" \
  --output "$ARTIFACT_DIR/private-source-warmup-qa.json"

if [[ "${GETINFO_RUN_PRIVATE_EXPLORATION:-1}" == "1" ]]; then
  echo "[getinfo] === private source exploration ==="
  PYTHONPATH=src python3 scripts/run_private_exploration_tasks.py \
    --runtime-db "$RUNTIME_DB" \
    --artifact-dir "$ARTIFACT_DIR/private-exploration" \
    --limit "${GETINFO_PRIVATE_EXPLORATION_LIMIT:-2}" \
    --max-rounds "${GETINFO_PRIVATE_EXPLORATION_MAX_ROUNDS:-2}" \
    --max-results-per-provider "${GETINFO_PRIVATE_EXPLORATION_MAX_RESULTS_PER_PROVIDER:-2}" \
    --max-wall-seconds "${GETINFO_PRIVATE_EXPLORATION_MAX_WALL_SECONDS:-240}" \
    --ai-mode "${GETINFO_PRIVATE_EXPLORATION_AI_MODE:-dynamic}"
fi

echo "[getinfo] complete"
echo "[getinfo] artifact_dir: ${ARTIFACT_DIR}"
echo "[getinfo] qa: ${ARTIFACT_DIR}/private-source-warmup-qa.md"
echo "[getinfo] queue: ${ARTIFACT_DIR}/private-source-research-queue.md"
