#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from getinfo.media import (
    capture_chrome_screenshot,
    download_best_youtube_thumbnail,
    download_asset,
    fetch_page_metadata,
    fetch_youtube_metadata,
)
from getinfo.media.common import slug_from_url


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe media acquisition for report sources.")
    parser.add_argument("--out-dir", default="artifacts/assets/media-probe")
    parser.add_argument("--url", action="append", default=[], help="Page URL to fetch metadata from.")
    parser.add_argument("--youtube-url", action="append", default=[], help="YouTube video URL.")
    parser.add_argument("--x-screenshot-url", help="X/Twitter URL to screenshot with Chrome.")
    parser.add_argument("--json-output", default="media-probe-results.json")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, object] = {"pages": [], "youtube": [], "screenshots": []}

    pages: list[dict[str, object]] = []
    for url in args.url:
        page = fetch_page_metadata(url, out_dir)
        item: dict[str, object] = page.to_dict()
        if page.image_url:
            try:
                asset = download_asset(page.image_url, out_dir, stem=slug_from_url(page.final_url))
                item["downloaded_image"] = asset.to_dict()
            except Exception as exc:
                item["download_error"] = f"{type(exc).__name__}: {exc}"
        pages.append(item)
    results["pages"] = pages

    youtube_items: list[dict[str, object]] = []
    for url in args.youtube_url:
        metadata = fetch_youtube_metadata(url)
        item: dict[str, object] = metadata.to_dict()
        if metadata.video_id:
            try:
                asset = download_best_youtube_thumbnail(metadata.video_id, out_dir)
                item["downloaded_thumbnail"] = asset.to_dict()
            except Exception as exc:
                item["download_error"] = f"{type(exc).__name__}: {exc}"
        youtube_items.append(item)
    results["youtube"] = youtube_items

    if args.x_screenshot_url:
        screenshot = capture_chrome_screenshot(
            args.x_screenshot_url,
            out_dir / f"{slug_from_url(args.x_screenshot_url)}.png",
        )
        results["screenshots"] = [screenshot.to_dict()]

    output_path = out_dir / args.json_output
    output_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "pass", "output": str(output_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
