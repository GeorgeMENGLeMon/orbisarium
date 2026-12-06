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

from getinfo.runtime.local_postgres import bootstrap_local_postgres_primary


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap local socket PostgreSQL as GetInformation's primary runtime DB.")
    parser.add_argument("--profile", default="vps_public")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--database", default="getinformation")
    parser.add_argument("--role", default=None, help="PostgreSQL role. Defaults to the runtime service user.")
    parser.add_argument("--install-missing", action="store_true", help="Install PostgreSQL with apt if the local server is missing.")
    parser.add_argument("--execute", action="store_true", help="Actually modify the VPS. Without this, only prints the planned commands.")
    args = parser.parse_args()

    result = bootstrap_local_postgres_primary(
        profile_name=args.profile,
        repo_root=Path(args.repo_root),
        database_name=args.database,
        role_name=args.role,
        install_missing=args.install_missing,
        execute=args.execute,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"pass", "dry_run"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
