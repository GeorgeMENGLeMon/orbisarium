#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.collectors.target_radar_x_bridge import (  # noqa: E402
    build_public_following_candidate_manifest,
    build_public_x_verification_manifest,
    evaluate_x_profile_readiness,
    fetch_public_following_seed,
    project_public_following_seed,
    tracked_x_handle_map,
)


def _load(path: str) -> dict:
    source = Path(path).expanduser()
    if not path or not source.is_file():
        return {}
    return json.loads(source.read_text(encoding="utf-8"))


def _write(path: str, payload: dict) -> None:
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        dir=destination.parent,
        prefix=f"{destination.name}.",
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit the dedicated X profile and strip private discovery to public URLs."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    readiness = subparsers.add_parser("readiness")
    readiness.add_argument("--profile-dir", required=True)
    readiness.add_argument("--crawl-input", default="")
    readiness.add_argument("--output", required=True)

    manifest = subparsers.add_parser("public-manifest")
    manifest.add_argument("--crawl-input", required=True)
    manifest.add_argument("--output", required=True)

    following = subparsers.add_parser("public-following")
    following.add_argument("--handle", required=True)
    following.add_argument("--database", required=True)
    following.add_argument("--seed-input", default="")
    following.add_argument("--raw-output", required=True)
    following.add_argument("--manifest-output", required=True)
    following.add_argument("--projection-output", required=True)

    project_following = subparsers.add_parser("project-public-following")
    project_following.add_argument("--database", required=True)
    project_following.add_argument("--manifest-input", required=True)
    project_following.add_argument("--projection-output", required=True)

    args = parser.parse_args()
    if args.command == "readiness":
        payload = evaluate_x_profile_readiness(
            _load(args.crawl_input),
            profile_dir=args.profile_dir,
        )
        _write(args.output, payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 0 if payload["ready"] else 2

    if args.command == "public-manifest":
        payload = build_public_x_verification_manifest(_load(args.crawl_input))
        _write(args.output, payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    if args.command == "project-public-following":
        manifest_payload = _load(args.manifest_input)
        privacy = (
            manifest_payload.get("privacy")
            if isinstance(manifest_payload.get("privacy"), dict)
            else {}
        )
        if manifest_payload.get("mode") != "personalized_public_fallback":
            raise ValueError("invalid_public_following_manifest_mode")
        if privacy.get("privateContentIncluded") is not False:
            raise ValueError("public_following_manifest_privacy_not_proven")
        database = Path(args.database).expanduser().resolve()
        connection = sqlite3.connect(database)
        try:
            projection = project_public_following_seed(connection, manifest_payload)
        finally:
            connection.close()
        _write(args.projection_output, projection)
        receipt = {
            "status": "pass" if manifest_payload.get("status") == "pass" else "partial",
            "mode": "personalized_public_fallback",
            "profileHandle": str(
                (manifest_payload.get("profile") or {}).get("handle") or ""
            ),
            "matchedTargetCount": int(
                manifest_payload.get("matchedTargetCount") or 0
            ),
            "researchCandidateCount": int(
                manifest_payload.get("researchCandidateCount") or 0
            ),
            "formalTargetProfilesCreated": int(
                projection.get("formalTargetProfilesCreated") or 0
            ),
            "automaticPromotions": int(projection.get("automaticPromotions") or 0),
            "projectionOutput": str(
                Path(args.projection_output).expanduser().resolve()
            ),
        }
        print(json.dumps(receipt, ensure_ascii=False, indent=2))
        return 0 if receipt["status"] == "pass" else 1

    seed = (
        _load(args.seed_input)
        if args.seed_input
        else fetch_public_following_seed(args.handle)
    )
    requested_handle = str(args.handle).strip().lstrip("@").casefold()
    seed_profile = seed.get("profile") if isinstance(seed.get("profile"), dict) else {}
    actual_handle = str(seed_profile.get("handle") or "").strip().lstrip("@").casefold()
    if requested_handle != actual_handle:
        raise ValueError(
            f"profile_identity_mismatch:{requested_handle}:{actual_handle or 'missing'}"
        )
    database = Path(args.database).expanduser().resolve()
    connection = sqlite3.connect(database)
    try:
        manifest_payload = build_public_following_candidate_manifest(
            seed,
            tracked_handles=tracked_x_handle_map(connection),
        )
        projection = project_public_following_seed(connection, manifest_payload)
    finally:
        connection.close()
    _write(args.raw_output, seed)
    _write(args.manifest_output, manifest_payload)
    _write(args.projection_output, projection)
    receipt = {
        "status": "pass" if seed.get("status") == "pass" else "partial",
        "mode": "personalized_public_fallback",
        "profileHandle": str(seed_profile.get("handle") or ""),
        "retrievedFollowingCount": int(seed.get("retrievedFollowingCount") or 0),
        "matchedTargetCount": int(manifest_payload.get("matchedTargetCount") or 0),
        "researchCandidateCount": int(
            manifest_payload.get("researchCandidateCount") or 0
        ),
        "noiseCount": int(manifest_payload.get("noiseCount") or 0),
        "formalTargetProfilesCreated": int(
            projection.get("formalTargetProfilesCreated") or 0
        ),
        "automaticPromotions": int(projection.get("automaticPromotions") or 0),
        "rawOutput": str(Path(args.raw_output).expanduser().resolve()),
        "manifestOutput": str(Path(args.manifest_output).expanduser().resolve()),
        "projectionOutput": str(Path(args.projection_output).expanduser().resolve()),
    }
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0 if receipt["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
