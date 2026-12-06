from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    command = list(sys.argv[1:] if argv is None else argv)
    environment = dict(os.environ)
    if command[:1] == ["--environment-stdin"]:
        command = command[1:]
        raw_payload = sys.stdin.buffer.readline(65_537)
        if (
            not raw_payload.endswith(b"\n")
            or len(raw_payload) > 65_536
            or sys.stdin.buffer.read(1)
        ):
            raise ValueError("HotpotQA worker environment payload is invalid or oversized")
        try:
            payload = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            raise ValueError("HotpotQA worker environment payload is invalid") from exc
        if not isinstance(payload, dict) or set(payload) != {
            "schema_version",
            "environment",
        }:
            raise ValueError("HotpotQA worker environment payload schema is invalid")
        candidate = payload.get("environment")
        if payload.get("schema_version") != 1 or not isinstance(candidate, dict):
            raise ValueError("HotpotQA worker environment payload schema is invalid")
        environment = {}
        for name, value in candidate.items():
            if (
                not isinstance(name, str)
                or not name
                or not name.replace("_", "").isalnum()
                or name.upper() != name
                or not isinstance(value, str)
                or "\x00" in value
            ):
                raise ValueError("HotpotQA worker environment contains an invalid entry")
            environment[name] = value
    if command[:1] == ["--"]:
        command = command[1:]
    if not command or not Path(command[0]).is_absolute():
        raise ValueError("HotpotQA umask wrapper requires an absolute executable")
    if any(not item or "\x00" in item for item in command):
        raise ValueError("HotpotQA umask wrapper received an invalid argv item")
    os.umask(0o077)
    os.execvpe(command[0], command, environment)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
