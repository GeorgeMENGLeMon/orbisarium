#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.recovery_verifier import verify_recovery_bundle


def _write_json_atomic(path: Path, payload: dict) -> None:
    output = path.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a complete runtime recovery point.")
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--restore-target", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--no-require-postgres", action="store_true")
    parser.add_argument(
        "--postgres-restore-url-env",
        default="GETINFO_RECOVERY_TEST_DATABASE_URL",
        help="Environment variable holding a disposable empty PostgreSQL URL",
    )
    args = parser.parse_args()
    payload = verify_recovery_bundle(
        args.bundle,
        args.plan,
        restore_target=args.restore_target,
        require_postgres=not args.no_require_postgres,
        postgres_restore_url=os.environ.get(args.postgres_restore_url_env),
    )
    _write_json_atomic(Path(args.output), payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if payload.get("status") == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
