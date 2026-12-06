#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

DATE="$(date +%F)"
ARTIFACT_DIR="${GETINFO_PRIVATE_ARTIFACT_DIR:-artifacts/private-social-full-crawl/${DATE}}"
PROFILE_DIR="${GETINFO_X_PROFILE_DIR:-.secrets/browser-profiles/x}"
PROFILE_CANDIDATES_RAW="${GETINFO_X_PROFILE_CANDIDATES:-.secrets/browser-profiles/x-live-clone:.secrets/browser-profiles/x-cookie-stable-clone:.secrets/browser-profiles/x-sqlite-backup-clone:$PROFILE_DIR:.secrets/browser-profiles/x-cdp-chrome:.secrets/browser-profiles/chrome-userdata-clone}"
BROWSER_CHANNEL="${GETINFO_X_BROWSER_CHANNEL:-bundled}"
DETAIL_LIMIT="${GETINFO_X_DETAIL_LIMIT:-20}"
DETAIL_BATCH_SIZE="${GETINFO_X_DETAIL_BATCH_SIZE:-3}"
MAX_ITEMS="${GETINFO_X_MAX_ITEMS:-120}"
MAX_SCROLLS="${GETINFO_X_MAX_SCROLLS:-12}"
STABLE_ROUNDS="${GETINFO_X_STABLE_ROUNDS:-4}"
WAIT_MS="${GETINFO_X_WAIT_MS:-900}"
DETAIL_TIMEOUT_MS="${GETINFO_X_DETAIL_TIMEOUT_MS:-45000}"
BATCH_TIMEOUT_SECONDS="${GETINFO_X_BATCH_TIMEOUT_SECONDS:-180}"
STUDYOS_VAULT="${STUDYOS_VAULT:-/Users/mengqingliu/StudyOS}"
DROPZONE="${GETINFO_X_DROPZONE:-_Inbox/Dropzone/x}"
RUNTIME_DB="${GETINFO_RUNTIME_DB:-data/runtime.sqlite}"
HOME_DETAIL_LIMIT="${GETINFO_X_HOME_DETAIL_LIMIT:-8}"
X_PROFILE_READY=0
X_CDP_READY=0
X_CDP_FALLBACK="${GETINFO_X_CDP_FALLBACK:-1}"
X_CDP_FIRST="${GETINFO_X_CDP_FIRST:-0}"
X_CDP_PORT="${GETINFO_X_CDP_PORT:-9224}"
X_CDP_PROFILE_DIR="${GETINFO_X_CDP_PROFILE_DIR:-.secrets/browser-profiles/x-live-clone}"
X_CDP_ROUTES="${GETINFO_X_CDP_ROUTES:-home,bookmarks}"

mkdir -p "$ARTIFACT_DIR" "$PROFILE_DIR"
python3 scripts/init_runtime_sqlite.py --db "$RUNTIME_DB" >/dev/null
python3 scripts/cleanup_chrome_profile_singleton.py --profile-dir "$PROFILE_DIR" >/dev/null || true

build_x_profile_candidates() {
  python3 - "$ROOT_DIR" "$PROFILE_CANDIDATES_RAW" "$PROFILE_DIR" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
raw = sys.argv[2]
primary = sys.argv[3]
profiles_root = root / ".secrets" / "browser-profiles"

preferred = []
seen = set()

def push(value: str) -> None:
    value = (value or "").strip()
    if not value or value in seen:
        return
    seen.add(value)
    preferred.append(value)

for item in raw.split(":"):
    push(item)

push(primary)

if profiles_root.exists():
    fixed_names = [
        "x-live-clone",
        "x-cookie-stable-clone",
        "x-sqlite-backup-clone",
        "x",
        "x-cdp-chrome",
        "chrome-userdata-clone",
    ]
    for name in fixed_names:
        push(f".secrets/browser-profiles/{name}")

    dynamic = sorted(
        p.name for p in profiles_root.iterdir()
        if p.is_dir() and p.name.startswith("x") and p.name not in fixed_names
    )
    for name in dynamic:
        push(f".secrets/browser-profiles/{name}")

print(json.dumps(preferred, ensure_ascii=False))
PY
}

pick_x_profile() {
  local probe_json="${ARTIFACT_DIR}/x-profile-probe.json"
  local probe_report="${ARTIFACT_DIR}/x-profile-probe.report.json"
  local selected=""
  local report_rows=()
  local candidates_json="${ARTIFACT_DIR}/x-profile-candidates.json"
  local candidates=()
  build_x_profile_candidates > "$candidates_json"
  while IFS= read -r candidate; do
    [[ -n "$candidate" ]] || continue
    candidates+=("$candidate")
  done < <(python3 - "$candidates_json" <<'PY'
import json, sys
for item in json.load(open(sys.argv[1], encoding='utf-8')):
    print(item)
PY
)
  for candidate in "${candidates[@]}"; do
    [[ -n "$candidate" ]] || continue
    [[ -d "$candidate" ]] || continue
    echo "[getinfo] probing X profile -> ${candidate}"
    python3 scripts/cleanup_chrome_profile_singleton.py --profile-dir "$candidate" >/dev/null || true
    if python3 scripts/run_with_timeout.py --seconds 45 --label "x profile probe" -- \
      node scripts/private_social_full_crawl.mjs \
        --platform x \
        --profile-dir "$candidate" \
        --browser-channel "$BROWSER_CHANNEL" \
        --max-items 2 \
        --max-scrolls 1 \
        --stable-rounds 1 \
        --detail-limit 0 \
        --wait-ms 350 \
        --output "$probe_json" >/dev/null 2>&1; then
      local probe_row verdict
      probe_row="$(python3 - "$probe_json" "$candidate" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding='utf-8'))
candidate = sys.argv[2]
profile = payload.get("profile") or {}
following = payload.get("following") or {}
home = payload.get("home_feed") or {}
bookmarks = payload.get("bookmarks") or {}
ok = bool(profile.get("handle") or profile.get("url"))
ok = ok or (home.get("status") == "pass" and len(home.get("items") or []) > 0)
ok = ok or (bookmarks.get("status") == "pass" and len(bookmarks.get("items") or []) > 0)
print(json.dumps({
  "candidate": candidate,
  "verdict": "pass" if ok else "blocked",
  "profile": profile,
  "following_status": following.get("status"),
  "home_status": home.get("status"),
  "bookmark_status": bookmarks.get("status"),
  "home_items": len(home.get("items") or []),
  "bookmark_items": len(bookmarks.get("items") or []),
  "home_diagnostics": home.get("diagnostics"),
  "bookmark_diagnostics": bookmarks.get("diagnostics"),
}, ensure_ascii=False))
PY
)"
      report_rows+=("$probe_row")
      verdict="$(python3 - <<'PY' "$probe_row"
import json, sys
print(json.loads(sys.argv[1]).get("verdict", "blocked"))
PY
)"
      if [[ "$verdict" == "pass" ]]; then
        selected="$candidate"
        break
      fi
    else
      report_rows+=("{\"candidate\": \"${candidate}\", \"verdict\": \"failed_probe\"}")
    fi
  done
  python3 - "$probe_report" "${report_rows[@]}" "$selected" <<'PY'
import json, sys
out = sys.argv[1]
rows = [json.loads(arg) for arg in sys.argv[2:-1]]
selected = sys.argv[-1]
with open(out, 'w', encoding='utf-8') as fh:
    json.dump({"selected_profile": selected or "", "candidates": rows}, fh, ensure_ascii=False, indent=2)
PY
  if [[ -n "$selected" ]]; then
    PROFILE_DIR="$selected"
    X_PROFILE_READY=1
  fi
  if [[ "$X_PROFILE_READY" == "1" ]]; then
    echo "[getinfo] selected X profile -> ${PROFILE_DIR}"
  else
    echo "[getinfo] warning: no usable X profile passed probe; will emit blocked artifact using ${PROFILE_DIR}" >&2
  fi
}

if [[ "$X_CDP_FIRST" == "1" ]]; then
  echo "[getinfo] skipping headless X profile probe because GETINFO_X_CDP_FIRST=1"
else
  pick_x_profile
fi

OUT_JSON="${ARTIFACT_DIR}/x-private-warmup.json"
OUT_CLEAN_JSON="${ARTIFACT_DIR}/x-private-warmup.cleaned.json"
OUT_QUALITY_JSON="${ARTIFACT_DIR}/x-private-warmup.quality.json"
OUT_BUNDLE_JSON="${ARTIFACT_DIR}/x-private-warmup.capture-bundles.json"
DOC_DIR="${ARTIFACT_DIR}/documents-expanded"

echo "[getinfo] collecting X private warmup -> ${OUT_JSON}"

try_x_cdp_fallback() {
  if [[ "$X_CDP_FALLBACK" != "1" ]]; then
    return 1
  fi
  if [[ "${GETINFO_ALLOW_FOREGROUND_BROWSER:-0}" != "1" ]]; then
    echo "[getinfo] X CDP fallback is available but foreground Chrome launch is not explicitly allowed" >&2
    echo "[getinfo] set GETINFO_ALLOW_FOREGROUND_BROWSER=1 for off-screen real Chrome CDP fallback" >&2
    return 1
  fi
  local cdp_dir="${ARTIFACT_DIR}/x-cdp"
  echo "[getinfo] attempting X real-Chrome CDP fallback -> ${cdp_dir}"
  GETINFO_X_PROFILE_CLONE_DIR="$X_CDP_PROFILE_DIR" bash scripts/clone_chrome_profile_for_x.sh >/dev/null
  bash scripts/ensure_private_chrome_cdp.sh "$X_CDP_PORT" "$X_CDP_PROFILE_DIR" "https://x.com/home" "${ARTIFACT_DIR}/x-cdp-chrome.log"
  node scripts/x_chrome_cdp_collect.mjs \
    --cdp-url "http://127.0.0.1:${X_CDP_PORT}" \
    --routes "$X_CDP_ROUTES" \
    --limit "$MAX_ITEMS" \
    --detail-limit "$DETAIL_LIMIT" \
    --scrolls "$MAX_SCROLLS" \
    --wait-ms "$WAIT_MS" \
    --output-dir "$cdp_dir"
  python3 scripts/convert_x_cdp_to_private_social.py \
    --input-dir "$cdp_dir" \
    --output "$OUT_JSON"
  local cdp_item_count
  cdp_item_count="$(python3 - "$OUT_JSON" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding="utf-8"))
print(len(((payload.get("bookmarks") or {}).get("items") or [])) + len(((payload.get("home_feed") or {}).get("items") or [])))
PY
)"
  if [[ "$cdp_item_count" -gt 0 ]]; then
    X_CDP_READY=1
    echo "[getinfo] X CDP fallback succeeded with items=${cdp_item_count}"
    return 0
  fi
  echo "[getinfo] X CDP fallback produced no items" >&2
  return 1
}

checkpoint_merge() {
  if (( ${#PARTS[@]} > 0 )); then
    python3 scripts/merge_private_social_crawls.py --inputs "${PARTS[@]}" --output "$OUT_JSON.tmp"
    mv "$OUT_JSON.tmp" "$OUT_JSON"
  fi
  if (( ${#FAILED_PARTS[@]} > 0 )); then
    printf '%s\n' "${FAILED_PARTS[@]}" > "${ARTIFACT_DIR}/x-private-warmup.failed-parts.txt"
  fi
}

PARTS=()
FAILED_PARTS=()
BOOKMARK_TARGETS="${ARTIFACT_DIR}/x-bookmark-targets.json"
if [[ "$X_PROFILE_READY" != "1" ]]; then
  if try_x_cdp_fallback; then
    :
  else
    python3 - "$OUT_JSON" "$ARTIFACT_DIR/x-profile-probe.report.json" "$PROFILE_DIR" <<'PY'
import json, sys
from datetime import datetime, timezone
out, probe_report, profile_dir = sys.argv[1], sys.argv[2], sys.argv[3]
probe = {}
try:
    probe = json.load(open(probe_report, encoding="utf-8"))
except Exception:
    probe = {"selected_profile": "", "candidates": []}
payload = {
    "platform": "x",
    "capture_mode": "persistent_profile_headless",
    "captured_at": datetime.now(timezone.utc).isoformat(),
    "profile": {"handle": "", "url": "", "profile_dir": profile_dir},
    "following": {"status": "blocked_login_required", "url": "", "diagnostics": {"reason": "no_usable_profile_after_probe"}, "accounts": []},
    "home_feed": {"status": "blocked", "url": "https://x.com/home", "diagnostics": {"reason": "no_usable_profile_after_probe"}, "items": []},
    "bookmarks": {"status": "blocked", "url": "https://x.com/i/bookmarks", "diagnostics": {"reason": "no_usable_profile_after_probe"}, "items": [], "detail_items": []},
    "blocked_diagnostics": [{"type": "no_usable_profile_after_probe", "probe_report": probe}],
}
with open(out, "w", encoding="utf-8") as fh:
    json.dump(payload, fh, ensure_ascii=False, indent=2)
PY
  fi
elif (( DETAIL_LIMIT > DETAIL_BATCH_SIZE )); then
  offset=0
  while (( offset < DETAIL_LIMIT )); do
    part_limit="$DETAIL_BATCH_SIZE"
    if (( offset + part_limit > DETAIL_LIMIT )); then
      part_limit=$(( DETAIL_LIMIT - offset ))
    fi
    part_path="${ARTIFACT_DIR}/x-private-warmup.part-${offset}.json"
    existing_count=0
    if [[ -s "$part_path" ]]; then
      existing_count="$(python3 - "$part_path" <<'PY'
import json, sys
try:
    payload = json.load(open(sys.argv[1], encoding="utf-8"))
    print(len(((payload.get("bookmarks") or {}).get("detail_items") or [])))
except Exception:
    print(0)
PY
)"
    fi
    if [[ -s "$part_path" && "$existing_count" -ge "$part_limit" && "${GETINFO_X_FORCE_PARTS:-0}" != "1" ]]; then
      echo "[getinfo] reusing existing X detail batch offset=${offset} -> ${part_path}"
      PARTS+=("$part_path")
      checkpoint_merge
      offset=$(( offset + part_limit ))
      continue
    fi
    echo "[getinfo] collecting X detail batch offset=${offset} limit=${part_limit} -> ${part_path}"
    if (( offset == 0 )) || [[ ! -s "$BOOKMARK_TARGETS" ]]; then
      RUN_ARGS=(
        node scripts/private_social_full_crawl.mjs
        --platform x
        --profile-dir "$PROFILE_DIR"
        --browser-channel "$BROWSER_CHANNEL"
        --max-items "$MAX_ITEMS"
        --max-scrolls "$MAX_SCROLLS"
        --stable-rounds "$STABLE_ROUNDS"
        --detail-offset "$offset"
        --detail-limit "$part_limit"
        --detail-timeout-ms "$DETAIL_TIMEOUT_MS"
        --wait-ms "$WAIT_MS"
        --output "$part_path"
      )
    else
      TARGET_PART="${ARTIFACT_DIR}/x-bookmark-targets.part-${offset}.json"
      python3 - "$BOOKMARK_TARGETS" "$TARGET_PART" "$offset" "$part_limit" <<'PY'
import json, sys
src, out, offset, limit = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
payload = json.load(open(src, encoding='utf-8'))
items = (payload.get('items') or [])[offset:offset+limit]
json.dump({"items": items}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
      RUN_ARGS=(
        node scripts/private_social_full_crawl.mjs
        --platform x
        --profile-dir "$PROFILE_DIR"
        --browser-channel "$BROWSER_CHANNEL"
        --detail-input "$TARGET_PART"
        --detail-limit "$part_limit"
        --detail-timeout-ms "$DETAIL_TIMEOUT_MS"
        --wait-ms "$WAIT_MS"
        --output "$part_path"
      )
    fi
    if python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "x batch offset=${offset}" -- \
      "${RUN_ARGS[@]}"; then
      PARTS+=("$part_path")
      if [[ ! -s "$BOOKMARK_TARGETS" ]]; then
        python3 - "$part_path" "$BOOKMARK_TARGETS" <<'PY'
import json, sys
src, out = sys.argv[1], sys.argv[2]
payload = json.load(open(src, encoding='utf-8'))
items = ((payload.get('bookmarks') or {}).get('items') or [])
json.dump({"items": items}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
      fi
      checkpoint_merge
    else
      echo "[getinfo] X detail batch failed offset=${offset}; keeping partial run alive" >&2
      FAILED_PARTS+=("${offset}:${part_limit}")
      if [[ -s "$part_path" ]]; then
        PARTS+=("$part_path")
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
    "platform": "x",
    "profile": {},
    "following": {"accounts": []},
    "bookmarks": {"items": [], "detail_items": []},
    "blocked_diagnostics": [{"type": "all_batches_failed", "failed_parts": failures}],
}
open(out, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=2))
PY
  fi
else
  python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "x single batch" -- \
    node scripts/private_social_full_crawl.mjs \
    --platform x \
    --profile-dir "$PROFILE_DIR" \
    --browser-channel "$BROWSER_CHANNEL" \
    --max-items "$MAX_ITEMS" \
    --max-scrolls "$MAX_SCROLLS" \
    --stable-rounds "$STABLE_ROUNDS" \
    --detail-limit "$DETAIL_LIMIT" \
    --detail-timeout-ms "$DETAIL_TIMEOUT_MS" \
    --wait-ms "$WAIT_MS" \
    --output "$OUT_JSON"
fi

if [[ "$X_PROFILE_READY" == "1" && "${GETINFO_RUN_X_HOME_DETAILS:-1}" == "1" ]]; then
  echo "[getinfo] selecting high-value X home targets"
  X_TARGETS="${ARTIFACT_DIR}/x-home-targets.json"
  python3 scripts/select_private_x_targets.py \
    --input "$OUT_JSON" \
    --output "$X_TARGETS" \
    --report "$ARTIFACT_DIR/x-home-targets.report.json" \
    --limit "$HOME_DETAIL_LIMIT" \
    --min-score "${GETINFO_X_HOME_MIN_SCORE:-55}"

  HOME_SELECTED="$(
    python3 - "$X_TARGETS" <<'PY'
import json, sys
payload = json.load(open(sys.argv[1], encoding="utf-8"))
print(len(payload.get("items") or []))
PY
  )"
  if [[ "$HOME_SELECTED" -gt 0 ]]; then
    X_HOME_PART="${ARTIFACT_DIR}/x-home-detail-warmup.json"
    echo "[getinfo] collecting X home detail expansion -> ${X_HOME_PART}"
    if python3 scripts/run_with_timeout.py --seconds "$BATCH_TIMEOUT_SECONDS" --label "x home detail expansion" -- \
      node scripts/private_social_full_crawl.mjs \
      --platform x \
      --profile-dir "$PROFILE_DIR" \
      --browser-channel "$BROWSER_CHANNEL" \
      --detail-source home_feed \
      --detail-input "$X_TARGETS" \
      --detail-limit "$HOME_DETAIL_LIMIT" \
      --detail-timeout-ms "$DETAIL_TIMEOUT_MS" \
      --max-items "$MAX_ITEMS" \
      --max-scrolls "$MAX_SCROLLS" \
      --stable-rounds "$STABLE_ROUNDS" \
      --wait-ms "$WAIT_MS" \
      --output "$X_HOME_PART"; then
      python3 scripts/merge_private_social_crawls.py --inputs "$OUT_JSON" "$X_HOME_PART" --output "$OUT_JSON.tmp"
      mv "$OUT_JSON.tmp" "$OUT_JSON"
    else
      echo "[getinfo] warning: X home detail expansion failed or timed out; continuing" >&2
    fi
  fi
fi

echo "[getinfo] cleaning X private capture -> ${OUT_CLEAN_JSON}"
python3 .codex/skills/getinfo-private-source-cleaner/scripts/clean_private_source_capture.py \
  --input "$OUT_JSON" \
  --output "$OUT_CLEAN_JSON" \
  --quality-report "$OUT_QUALITY_JSON" \
  --bundle-output "$OUT_BUNDLE_JSON" \
  --clipper-root "$STUDYOS_VAULT/_Inbox/Dropzone"

echo "[getinfo] ingesting X private source documents -> ${RUNTIME_DB}"
python3 scripts/ingest_private_social_full_crawl.py \
  --inputs "$OUT_CLEAN_JSON" \
  --runtime-db "$RUNTIME_DB" \
  --artifact-root "$DOC_DIR"

echo "[getinfo] exporting X Obsidian notes -> ${STUDYOS_VAULT}/${DROPZONE}"
python3 scripts/export_x_to_studyos.py \
  --input "$OUT_CLEAN_JSON" \
  --vault "$STUDYOS_VAULT" \
  --dropzone "$DROPZONE" \
  --runtime-db "$RUNTIME_DB" \
  --min-score "${GETINFO_X_EXPORT_MIN_SCORE:-50}"

echo "[getinfo] done"
echo "[getinfo] crawl: ${OUT_JSON}"
echo "[getinfo] cleaned: ${OUT_CLEAN_JSON}"
echo "[getinfo] quality: ${OUT_QUALITY_JSON}"
echo "[getinfo] bundles: ${OUT_BUNDLE_JSON}"
echo "[getinfo] docs: ${DOC_DIR}"
echo "[getinfo] dropzone: ${STUDYOS_VAULT}/${DROPZONE}/${DATE}"
