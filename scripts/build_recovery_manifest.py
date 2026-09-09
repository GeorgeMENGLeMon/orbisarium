#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.recovery_manifest import build_recovery_manifest, write_recovery_manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inventory recoverable GetInformation files without reading secret content."
    )
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--runtime-root", default=str(ROOT))
    parser.add_argument("--output-root", default=str(ROOT / "artifacts" / "recovery"))
    parser.add_argument("--timestamp", default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compatibility flag: the inventory never mutates or deletes source files.",
    )
    args = parser.parse_args(argv)

    manifest = build_recovery_manifest(Path(args.repo_root), Path(args.runtime_root))
    outputs = write_recovery_manifest(
        manifest,
        Path(args.output_root),
        timestamp=args.timestamp,
    )
    result = {
        "status": manifest["status"],
        "mode": "dry_run_inventory",
        "item_count": manifest["summary"]["item_count"],
        "error_count": manifest["summary"]["error_count"],
        "output_dir": str(outputs["output_dir"]),
        "json_path": str(outputs["json_path"]),
        "markdown_path": str(outputs["markdown_path"]),
        "sha256_path": str(outputs["sha256_path"]),
        "secret_paths_redacted": True,
        "deletion_authorized": False,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if manifest["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
