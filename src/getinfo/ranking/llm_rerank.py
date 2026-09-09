from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.codex_supervisor.runner import run_codex_exec


def select_rerank_candidates(conn: sqlite3.Connection, *, limit: int = 50) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT ci.*, ss.final_score, ss.features_json, ss.explanation
        FROM candidate_items ci
        JOIN signal_scores ss ON ss.candidate_id = ci.id
        WHERE ci.status = 'shortlisted'
           OR ss.final_score BETWEEN 60 AND 80
           OR ci.candidate_type IN ('person', 'lab', 'source', 'edge')
        ORDER BY ss.final_score DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def rerank_with_codex(
    conn: sqlite3.Connection,
    *,
    trace_path: str | Path,
    dry_run: bool,
    limit: int = 50,
) -> dict[str, Any]:
    candidates = select_rerank_candidates(conn, limit=limit)
    prompt = (
        "Review these GetInformation signal candidates. Return JSON only with an array named "
        "reviews. Each review must include candidate_id, llm_adjustment (-15..15), reason, "
        "recommended_route, and risk_flags. Do not promote sources or people.\n\n"
        + json.dumps(candidates, ensure_ascii=False, sort_keys=True)
    )
    result = run_codex_exec(prompt, trace_path=trace_path, dry_run=dry_run)
    return {"status": result.get("status", "pass"), "candidate_count": len(candidates), "codex": result}
