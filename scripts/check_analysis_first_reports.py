#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


DASHBOARD_PATTERNS = (
    "来源类型：",
    "强度：",
    "事实标签：",
    "中文判断：",
    "后续建议：",
    "Signal score:",
    "Fact status:",
)


FORMAL_SECTION_RE = re.compile(r"^###\s+\d+\.\s+", re.MULTILINE)
MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\(https?://[^)]+\)")


def check_report(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    for pattern in DASHBOARD_PATTERNS:
        if pattern in text:
            errors.append(f"{path}: contains dashboard metadata marker {pattern!r}")
    if FORMAL_SECTION_RE.search(text) and not MARKDOWN_LINK_RE.search(text):
        errors.append(f"{path}: has formal report sections but no source links")
    if "## Recent Signals" in text and "analysis-first gate" not in text and "#### 技术 / 论文 / 机制讲解" not in text:
        errors.append(f"{path}: Recent Signals section does not show analysis-first rendering")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Check GetInformation reports for analysis-first rendering rules.")
    parser.add_argument("paths", nargs="+", help="Markdown report paths or directories")
    args = parser.parse_args()

    report_paths: list[Path] = []
    for raw in args.paths:
        path = Path(raw)
        if path.is_dir():
            report_paths.extend(sorted(path.rglob("*.md")))
        else:
            report_paths.append(path)

    errors: list[str] = []
    for path in report_paths:
        if path.exists() and path.suffix == ".md":
            errors.extend(check_report(path))

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
