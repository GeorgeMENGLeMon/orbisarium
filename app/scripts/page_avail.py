#!/usr/bin/env python3
"""Mark locally stored source documents as user-owned or authorized.

This script is intentionally small and idempotent. It adds a standard notice
near the top of original/source markdown files so later brief-generation steps
can rely on one consistent local signal instead of hand-editing each snapshot.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from getinfo.source_documents.page_avail import (
    DEFAULT_LABEL,
    DEFAULT_STATEMENT,
    apply_notice,
    iter_targets,
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="Markdown file or directory to update.")
    parser.add_argument(
        "--statement",
        default=DEFAULT_STATEMENT,
        help="Statement to insert. Defaults to the private-use authorization sentence.",
    )
    parser.add_argument(
        "--label",
        default=DEFAULT_LABEL,
        help="Short label included in the inserted blockquote.",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Recurse into subdirectories when the target is a directory.",
    )
    parser.add_argument(
        "--all-markdown",
        action="store_true",
        help="Apply to every markdown file instead of just original/source/raw-style files.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    target = args.target.expanduser()

    if not target.exists():
        raise SystemExit(f"target does not exist: {target}")

    results = [
        apply_notice(path, statement=args.statement, label=args.label)
        for path in sorted(iter_targets(target, recursive=args.recursive, include_all_markdown=args.all_markdown))
    ]

    changed = sum(1 for result in results if result.changed)
    inspected = len(results)
    print(f"page_avail: updated {changed} of {inspected} file(s)")
    for result in results:
        status = "updated" if result.changed else "unchanged"
        print(f"{status}\t{result.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
