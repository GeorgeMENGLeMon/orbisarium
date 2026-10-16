"""Import an explicit hash-bound private reading packet, never historical facts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from filelock import FileLock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from getinfo.discovery.workspace import clone_workspace
from getinfo.workbench.recovered import import_recovery_packet
from getinfo.workbench.store import WorkbenchStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--backup-root", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    root = args.root.expanduser().resolve()
    protected = (Path.home() / ".local/share/getinformation/workbench").resolve()
    if root.is_relative_to(protected) or not (root / "data/runtime.sqlite").is_file():
        parser.error("Use an existing isolated workspace, not the protected original")
    if args.apply and not args.backup_root:
        parser.error("Apply requires a fresh verified local rollback destination")
    report_path = args.report.expanduser().resolve()
    if report_path.exists():
        parser.error("Fresh report path required")
    report_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with FileLock(str(root / "server.lock"), timeout=0):
        store = WorkbenchStore(root)
        report = import_recovery_packet(store, args.packet)
        if args.apply:
            report["backup"] = clone_workspace(root, args.backup_root)
            backup = report["backup"]
            try:
                report = {**import_recovery_packet(store, args.packet, apply=True), "backup": backup}
            except Exception as exc:
                report.update(status="failed_or_partial", error=str(exc), backup=backup)
                report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
                raise
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
        print(json.dumps({"applied": report["applied"], "items": len(report["items"]),
                          "canonicalMutation": False, "report": str(report_path)}))


if __name__ == "__main__":
    main()
