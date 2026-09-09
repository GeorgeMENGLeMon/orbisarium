#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path


def profile_in_use(profile_dir: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["ps", "aux"],
            check=True,
            capture_output=True,
            text=True,
        )
    except Exception:
        return []
    needle = str(profile_dir)
    hits: list[str] = []
    for line in proc.stdout.splitlines():
        if needle in line and "cleanup_chrome_profile_singleton.py" not in line:
            hits.append(line.strip())
    return hits


def cleanup_singletons(profile_dir: Path) -> dict[str, object]:
    singleton_names = ("SingletonCookie", "SingletonLock", "SingletonSocket")
    existing = [profile_dir / name for name in singleton_names if (profile_dir / name).exists() or (profile_dir / name).is_symlink()]
    in_use = profile_in_use(profile_dir)
    removed: list[str] = []
    skipped: list[str] = []
    if in_use:
        skipped = [str(path) for path in existing]
    else:
        for path in existing:
            try:
                path.unlink()
                removed.append(str(path))
            except FileNotFoundError:
                continue
    return {
        "profile_dir": str(profile_dir),
        "existing": [str(path) for path in existing],
        "removed": removed,
        "skipped": skipped,
        "in_use": in_use,
        "status": "skipped_in_use" if in_use else "cleaned",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Remove stale Chrome Singleton* files for a dedicated profile.")
    parser.add_argument("--profile-dir", required=True)
    args = parser.parse_args()
    profile_dir = Path(args.profile_dir).expanduser().resolve()
    profile_dir.mkdir(parents=True, exist_ok=True)
    result = cleanup_singletons(profile_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
