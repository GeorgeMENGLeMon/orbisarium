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

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.systemd import render_systemd_units


def main() -> int:
    parser = argparse.ArgumentParser(description="Render portable GetInformation systemd units.")
    parser.add_argument("--profile", default=None, help="Runtime profile, usually vps_public on Azure/VPS")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--source-dir", default=str(ROOT / "systemd"))
    parser.add_argument("--output-dir", default=None, help="Render target; defaults to <home>/systemd-rendered")
    parser.add_argument("--python-path", default=None)
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--allow-non-systemd-profile", action="store_true")
    args = parser.parse_args()

    profile = resolve_runtime_profile(profile_name=args.profile, repo_root=Path(args.repo_root))
    output_dir = Path(args.output_dir) if args.output_dir else profile.paths["home"] / "systemd-rendered"
    result = render_systemd_units(
        profile,
        source_dir=args.source_dir,
        output_dir=output_dir,
        python_path=args.python_path,
        env_file=args.env_file,
        require_systemd_capability=not args.allow_non_systemd_profile,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
