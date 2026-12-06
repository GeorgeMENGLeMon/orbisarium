#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def collect_candidates(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for section in ("collection", "home_feed"):
        block = payload.get(section) or {}
        for item in block.get("detail_items") or []:
            if item.get("detail_status") != "mismatched_answer_route":
                continue
            author_name = str(item.get("author_name") or "").strip()
            author_url = str(item.get("author_url") or "").strip()
            if not (author_name or author_url):
                continue
            out.append(
                {
                    key: value
                    for key, value in item.items()
                    if key != "detail"
                }
            )
    return out


def run_recovery(
    repo_root: Path,
    targets: list[dict[str, Any]],
    profile_dir: str,
    browser_channel: str,
    timeout_seconds: int,
    output_path: Path,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="getinfo-zhihu-recover-") as tmpdir:
        target_path = Path(tmpdir) / "targets.json"
        dump_json(target_path, {"items": targets})
        cmd = [
            "python3",
            "scripts/run_with_timeout.py",
            "--seconds",
            str(timeout_seconds),
            "--label",
            "zhihu answer route recovery",
            "--",
            "node",
            "scripts/private_social_full_crawl.mjs",
            "--platform",
            "zhihu",
            "--profile-dir",
            profile_dir,
            "--browser-channel",
            browser_channel,
            "--detail-source",
            "collection",
            "--detail-input",
            str(target_path),
            "--detail-limit",
            str(len(targets)),
            "--detail-timeout-ms",
            "45000",
            "--wait-ms",
            "800",
            "--include-comments",
            "--output",
            str(output_path),
        ]
        subprocess.run(cmd, cwd=repo_root, check=True)
    return load_json(output_path)


def build_recovered_map(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    recovered: dict[str, dict[str, Any]] = {}
    for section in ("collection", "home_feed"):
        block = payload.get(section) or {}
        for item in block.get("detail_items") or []:
            url = str(item.get("url") or "").strip()
            if url:
                recovered[url] = item
    return recovered


def overlay_recovered(original: dict[str, Any], recovered_map: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], int]:
    patched = json.loads(json.dumps(original, ensure_ascii=False))
    recovered_count = 0
    for section in ("collection", "home_feed"):
        block = patched.get(section) or {}
        items = block.get("detail_items") or []
        new_items = []
        for item in items:
            url = str(item.get("url") or "").strip()
            replacement = recovered_map.get(url)
            if replacement and replacement.get("detail_status") != "mismatched_answer_route":
                new_items.append(replacement)
                recovered_count += 1
            else:
                new_items.append(item)
        block["detail_items"] = new_items
    return patched, recovered_count


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--profile-dir", default=".secrets/browser-profiles/zhihu")
    parser.add_argument("--browser-channel", default="chrome")
    parser.add_argument("--timeout-seconds", type=int, default=240)
    parser.add_argument("--recovery-output", default="")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    input_path = Path(args.input)
    output_path = Path(args.output)
    recovery_output_path = Path(args.recovery_output) if args.recovery_output else output_path.with_suffix(".recovery.json")

    original = load_json(input_path)
    targets = collect_candidates(original)
    if not targets:
        dump_json(output_path, original)
        print(json.dumps({"status": "ok", "recovery_candidates": 0, "recovered": 0, "output": str(output_path)}, ensure_ascii=False, indent=2))
        return

    recovered_payload = run_recovery(
        repo_root,
        targets,
        args.profile_dir,
        args.browser_channel,
        args.timeout_seconds,
        recovery_output_path,
    )
    recovered_map = build_recovered_map(recovered_payload)
    patched, recovered_count = overlay_recovered(original, recovered_map)
    dump_json(output_path, patched)
    print(
        json.dumps(
            {
                "status": "ok",
                "recovery_candidates": len(targets),
                "recovered": recovered_count,
                "output": str(output_path),
                "recovery_output": str(recovery_output_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
