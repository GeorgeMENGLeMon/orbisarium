#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLIST_SRC="$ROOT_DIR/launchd/com.getinformation.private-sources.plist"
PLIST_DST="$HOME/Library/LaunchAgents/com.getinformation.private-sources.plist"

mkdir -p "$HOME/Library/LaunchAgents" "$ROOT_DIR/artifacts/logs"
cp "$PLIST_SRC" "$PLIST_DST"

LABEL="com.getinformation.private-sources"
launchctl bootout "gui/$(id -u)" "$PLIST_DST" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$PLIST_DST"
launchctl enable "gui/$(id -u)/$LABEL"
launchctl kickstart -k "gui/$(id -u)/$LABEL"

echo "[getinfo] installed and started $LABEL"
echo "[getinfo] plist: $PLIST_DST"
echo "[getinfo] logs:"
echo "  $ROOT_DIR/artifacts/logs/private-sources.launchd.out.log"
echo "  $ROOT_DIR/artifacts/logs/private-sources.launchd.err.log"
