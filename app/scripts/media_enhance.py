#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from getinfo.media.enhance import safe_enhance_image


def main() -> int:
    parser = argparse.ArgumentParser(description="Conservatively enhance evidence media assets.")
    parser.add_argument("--input", action="append", required=True, help="Input image path.")
    parser.add_argument("--out-dir", required=True, help="Output directory.")
    parser.add_argument("--scale", type=int, default=3)
    parser.add_argument("--suffix", default="safe-enhanced")
    parser.add_argument("--json-output", default="enhance-results.json")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for raw in args.input:
        input_path = Path(raw)
        output_path = out_dir / f"{input_path.stem}.{args.suffix}.jpg"
        result = safe_enhance_image(input_path, output_path, scale=args.scale)
        results.append(result.to_dict())

    output_json = out_dir / args.json_output
    output_json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "pass", "output": str(output_json)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
