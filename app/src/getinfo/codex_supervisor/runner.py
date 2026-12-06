from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now


def run_codex_exec(
    prompt: str,
    *,
    trace_path: str | Path,
    dry_run: bool = False,
    output_schema: str | Path | None = None,
) -> dict[str, Any]:
    trace = Path(trace_path)
    started_at = utc_now()
    if dry_run:
        event = {
            "type": "codex.dry_run",
            "prompt": prompt,
            "started_at": started_at,
            "finished_at": utc_now(),
        }
        append_jsonl(trace, event)
        return {"status": "skipped", "trace_path": str(trace), "started_at": started_at}

    cmd = ["codex", "exec", "--json"]
    if os.environ.get("GETINFO_CODEX_SKIP_GIT_CHECK", "1").strip().lower() not in {"0", "false", "no", "off"}:
        cmd.append("--skip-git-repo-check")
    cmd.append(prompt)
    if output_schema is not None:
        cmd.extend(["--output-schema", str(output_schema)])
    proc = subprocess.run(cmd, text=True, capture_output=True, check=False)
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_text(proc.stdout, encoding="utf-8")
    if proc.stderr:
        append_jsonl(trace.with_suffix(".stderr.jsonl"), {"stderr": proc.stderr, "at": utc_now()})
    return {
        "status": "pass" if proc.returncode == 0 else "fail",
        "returncode": proc.returncode,
        "trace_path": str(trace),
        "started_at": started_at,
        "finished_at": utc_now(),
    }
