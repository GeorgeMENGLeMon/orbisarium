#!/usr/bin/env python3
"""Lightweight project hook placeholder.

Codex passes hook payloads on stdin. This initial guard is intentionally conservative: it blocks
obvious secret exfiltration patterns only when the payload is available and otherwise exits cleanly.
"""

from __future__ import annotations

import json
import sys


BLOCKED = ("auth.json", ".env", "secrets/", "rclone.conf")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    text = json.dumps(payload).lower()
    if "commit" in text or "upload" in text or "sync" in text:
        for marker in BLOCKED:
            if marker in text:
                print(f"Blocked possible secret operation involving {marker}", file=sys.stderr)
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
