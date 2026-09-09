#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from getinfo.ranking.feedback import ALLOWED_FEEDBACK, record_feedback
from getinfo.storage.sqlite_capsule import init_sqlite


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="artifacts/feedback.sqlite")
    parser.add_argument("--target-type", required=True)
    parser.add_argument("--target-id", required=True)
    parser.add_argument("--feedback-type", required=True, choices=sorted(ALLOWED_FEEDBACK))
    parser.add_argument("--note", default="")
    parser.add_argument("--weight", type=float, default=1)
    args = parser.parse_args()

    db = Path(args.db)
    init_sqlite(db)
    with sqlite3.connect(db) as conn:
        feedback_id = record_feedback(
            conn,
            target_type=args.target_type,
            target_id=args.target_id,
            feedback_type=args.feedback_type,
            note=args.note,
            weight=args.weight,
        )
    print(json.dumps({"status": "pass", "feedback_id": feedback_id}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
