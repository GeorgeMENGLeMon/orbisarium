#!/usr/bin/env python3
"""Append a minimal local Codex stop audit event."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path


def main() -> int:
    out = Path("artifacts/codex")
    out.mkdir(parents=True, exist_ok=True)
    event = {"event": "stop", "at": dt.datetime.now(dt.UTC).isoformat()}
    with (out / "hook-events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
