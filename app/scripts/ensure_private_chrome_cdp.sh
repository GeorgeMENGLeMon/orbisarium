#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ "${GETINFO_ALLOW_FOREGROUND_BROWSER:-0}" != "1" ]]; then
  echo "[getinfo] foreground Chrome CDP launch is disabled by default" >&2
  echo "[getinfo] set GETINFO_ALLOW_FOREGROUND_BROWSER=1 only for an explicit interactive login/repair session" >&2
  exit 64
fi

CDP_PORT="${1:?cdp port required}"
PROFILE_DIR="${2:?profile dir required}"
START_URL="${3:-https://www.zhihu.com/}"
LOG_PATH="${4:-artifacts/logs/chrome-cdp-${CDP_PORT}.log}"
CHROME_BIN="${GETINFO_CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"

mkdir -p "$(dirname "$LOG_PATH")" "$PROFILE_DIR"

http_ready() {
  python3 - "$CDP_PORT" <<'PY' >/dev/null 2>&1
import json, sys, urllib.request
json.load(urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/json/version", timeout=1))
PY
}

playwright_ready() {
  node --input-type=module - "$CDP_PORT" <<'JS' >/dev/null 2>&1
import { chromium } from "playwright-core";
const port = process.argv[2];
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
await browser.close().catch(() => {});
JS
}

kill_clone_for_port() {
  python3 - "$ROOT_DIR/$PROFILE_DIR" "$CDP_PORT" <<'PY'
import os
import signal
import subprocess
import sys

profile = sys.argv[1]
port = sys.argv[2]
needle_profile = f"--user-data-dir={profile}"
needle_port = f"--remote-debugging-port={port}"
out = subprocess.check_output(["ps", "axo", "pid=,command="], text=True)
for line in out.splitlines():
    line = line.strip()
    if not line:
        continue
    pid_s, _, cmd = line.partition(" ")
    if needle_profile in cmd and needle_port in cmd and "Google Chrome" in cmd:
        try:
            os.kill(int(pid_s), signal.SIGTERM)
            print(f"[getinfo] terminated stale Chrome clone pid={pid_s} port={port}")
        except ProcessLookupError:
            pass
PY
  sleep 2
}

launch_clone() {
  echo "[getinfo] launching Chrome clone on CDP port ${CDP_PORT}"
  if [[ -x "$CHROME_BIN" ]]; then
    nohup "$CHROME_BIN" \
      --user-data-dir="$ROOT_DIR/$PROFILE_DIR" \
      --profile-directory=Default \
      --remote-debugging-port="$CDP_PORT" \
      --remote-debugging-address=127.0.0.1 \
      --no-first-run --no-default-browser-check \
      --window-position=-2400,0 --window-size=1200,900 \
      "$START_URL" >>"$LOG_PATH" 2>&1 &
    disown || true
  else
    open -gj -na "Google Chrome" --args \
      --user-data-dir="$ROOT_DIR/$PROFILE_DIR" \
      --profile-directory=Default \
      --remote-debugging-port="$CDP_PORT" \
      --remote-debugging-address=127.0.0.1 \
      --no-first-run --no-default-browser-check \
      --window-position=-2400,0 --window-size=1200,900 \
      "$START_URL" >>"$LOG_PATH" 2>&1 || true
  fi
}

if http_ready && playwright_ready; then
  exit 0
fi

if http_ready; then
  echo "[getinfo] CDP HTTP is up on ${CDP_PORT}, but Playwright cannot attach; restarting clone"
  kill_clone_for_port
fi

launch_clone
for _ in $(seq 1 25); do
  if http_ready && playwright_ready; then
    exit 0
  fi
  sleep 1
done

echo "[getinfo] ERROR: Chrome CDP did not become Playwright-ready on port ${CDP_PORT}" >&2
exit 3
