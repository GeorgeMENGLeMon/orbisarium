#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

SOURCE_ROOT="${GETINFO_CHROME_SOURCE_ROOT:-$HOME/Library/Application Support/Google/Chrome}"
SOURCE_PROFILE="${GETINFO_CHROME_SOURCE_PROFILE:-Default}"
DEST_DIR="${GETINFO_X_PROFILE_CLONE_DIR:-.secrets/browser-profiles/x-live-clone}"
TMP_DIR="${DEST_DIR}.tmp"

SOURCE_PROFILE_DIR="${SOURCE_ROOT}/${SOURCE_PROFILE}"

if [[ ! -d "$SOURCE_PROFILE_DIR" ]]; then
  echo "[getinfo] source Chrome profile not found: ${SOURCE_PROFILE_DIR}" >&2
  exit 1
fi

mkdir -p "$(dirname "$DEST_DIR")"
rm -rf "$TMP_DIR"
mkdir -p "$TMP_DIR/Default"

echo "[getinfo] cloning logged-in local Chrome profile for X collection"
echo "[getinfo] source_root=${SOURCE_ROOT}"
echo "[getinfo] source_profile=${SOURCE_PROFILE}"
echo "[getinfo] dest=${DEST_DIR}"
echo "[getinfo] note: this copies the browser profile locally; it does not print or export cookie values"

if [[ -f "${SOURCE_ROOT}/Local State" ]]; then
  cp -p "${SOURCE_ROOT}/Local State" "${TMP_DIR}/Local State"
fi

rsync -a \
  --exclude='SingletonCookie' \
  --exclude='SingletonLock' \
  --exclude='SingletonSocket' \
  --exclude='Crashpad' \
  --exclude='BrowserMetrics*' \
  --exclude='Cache' \
  --exclude='Code Cache' \
  --exclude='GPUCache' \
  --exclude='GrShaderCache' \
  --exclude='ShaderCache' \
  --exclude='DawnCache' \
  --exclude='Media Cache' \
  --exclude='Service Worker/CacheStorage' \
  --exclude='Service Worker/ScriptCache' \
  --exclude='Storage/ext/*/def/Cache' \
  "${SOURCE_PROFILE_DIR}/" \
  "${TMP_DIR}/Default/"

python3 - "$SOURCE_PROFILE_DIR" "$TMP_DIR/Default" <<'PY'
import sqlite3
import sys
from pathlib import Path

source = Path(sys.argv[1])
dest = Path(sys.argv[2])

for rel in ("Cookies", "Network/Cookies"):
    src = source / rel
    dst = dest / rel
    if not src.exists():
        continue
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".backup_tmp")
    try:
        if tmp.exists():
            tmp.unlink()
        with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as src_db:
            with sqlite3.connect(tmp) as dst_db:
                src_db.backup(dst_db)
        tmp.replace(dst)
    except Exception as exc:
        if tmp.exists():
            tmp.unlink()
        print(f"[getinfo] warning: sqlite backup skipped for {rel}: {type(exc).__name__}", file=sys.stderr)
PY

rm -rf "$DEST_DIR"
mv "$TMP_DIR" "$DEST_DIR"
chmod -R go-rwx "$DEST_DIR" || true
python3 scripts/cleanup_chrome_profile_singleton.py --profile-dir "$DEST_DIR" >/dev/null || true

echo "[getinfo] clone finished"
echo "[getinfo] run:"
echo "  GETINFO_X_PROFILE_CANDIDATES=${DEST_DIR} GETINFO_RUN_X=1 bash scripts/run_private_x_warmup.sh"
