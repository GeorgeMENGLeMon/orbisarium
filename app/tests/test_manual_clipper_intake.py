from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.collectors.manual_clipper import ingest_manual_clipper_notes
from getinfo.intelligence.document_grounding import ensure_source_documents
from getinfo.intelligence.topics import assign_topics_and_backfill


ROOT = Path(__file__).resolve().parents[1]


def _database(tmp_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(tmp_path / "runtime.sqlite")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        (ROOT / "src" / "getinfo" / "storage" / "schema.sql").read_text(
            encoding="utf-8"
        )
    )
    return conn


def _write_clipper_note(path: Path) -> None:
    path.write_text(
        """---
title: "Kernel Design Agent Notes"
source: "https://zhuanlan.zhihu.com/p/2043675021206344119"
author:
  - "[[Research Builder]]"
author_url: "https://www.zhihu.com/people/research-builder"
created: 2026-07-20
tags:
  - clippings
  - ai-systems
---
# Kernel Design Agent Notes

The article describes a Coder and Verifier loop for kernel optimization. It preserves
the baseline, validation command, benchmark evidence, and promotion criteria instead of
letting one agent silently narrow the workload.

## Research lead

The useful transfer is not the headline. It is the measurable loop: lock a baseline,
generate a candidate, run the same evaluation, inspect failures, and keep or revert the
change. This can be tested on collector grounding yield and research artifact depth.
""",
        encoding="utf-8",
    )


def test_manual_clipper_intake_is_idempotent_and_groundable(tmp_path: Path) -> None:
    conn = _database(tmp_path)
    note = tmp_path / "Kernel Design Agent Notes.md"
    _write_clipper_note(note)
    artifacts = tmp_path / "run"

    first = ingest_manual_clipper_notes(
        conn,
        artifact_dir=artifacts,
        paths=[note],
        object_root=tmp_path / "objects",
        run_id="manual_run",
    )
    second = ingest_manual_clipper_notes(
        conn,
        artifact_dir=artifacts,
        paths=[note],
        object_root=tmp_path / "objects",
        run_id="manual_run",
    )

    assert first["status"] == "pass"
    assert first["ingested"] == 1
    assert second["deduplicated"] == 1
    assert conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM normalized_events").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 1

    raw = conn.execute(
        "SELECT provenance_json FROM raw_events"
    ).fetchone()
    provenance = json.loads(raw[0])
    assert provenance["user_curated"] is True
    assert provenance["privacy_scope"] == "private_personalized"
    assert provenance["capture_method"] == "obsidian_web_clipper"

    normalized = json.loads(
        conn.execute("SELECT normalized_json FROM normalized_events").fetchone()[0]
    )
    assert normalized["title"] == "Kernel Design Agent Notes"
    assert normalized["author_name"] == "Research Builder"
    assert normalized["source_type"] == "manual_clipper"
    assert normalized["content_char_count"] > 300
    assert "body_text" not in normalized

    artifact_path = Path(
        conn.execute("SELECT uri FROM artifacts").fetchone()[0]
    )
    assert "private-sources" in artifact_path.parts
    assert artifact_path.read_text(encoding="utf-8").startswith(
        "# Kernel Design Agent Notes"
    )

    grounding = ensure_source_documents(
        conn,
        run_id="manual_run",
        artifact_dir=artifacts,
        max_documents=10,
    )
    assert grounding["document_count"] == 1
    document = conn.execute(
        "SELECT privacy_scope, extraction_method, original_path FROM source_documents"
    ).fetchone()
    assert tuple(document[:2]) == (
        "private_personalized",
        "markdown_artifact",
    )
    assert Path(document[2]).is_file()
    assert conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] >= 1


def test_manual_clipper_intake_preserves_original_and_author_graph(tmp_path: Path) -> None:
    conn = _database(tmp_path)
    note = tmp_path / "Kernel Design Agent Notes.md"
    _write_clipper_note(note)

    result = ingest_manual_clipper_notes(
        conn,
        artifact_dir=tmp_path / "run",
        paths=[note],
        object_root=tmp_path / "objects",
        run_id="manual_run",
    )

    assert result["versioned_originals"] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM source_document_records_v2"
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM source_document_versions_v2"
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM source_document_representations_v2"
    ).fetchone()[0] == 1
    entity = conn.execute(
        "SELECT id, display_name, status FROM entities WHERE entity_type='person'"
    ).fetchone()
    assert entity is not None
    assert tuple(entity[1:]) == ("Research Builder", "candidate")
    channel = conn.execute(
        "SELECT platform, url, verification_status FROM entity_channels"
    ).fetchone()
    assert tuple(channel) == (
        "zhihu",
        "https://www.zhihu.com/people/research-builder",
        "candidate_profile_claim",
    )
    event_entity = conn.execute(
        "SELECT role FROM event_entities"
    ).fetchone()
    assert event_entity[0] == "author"


def test_manual_clipper_dry_run_plans_without_writing_state(tmp_path: Path) -> None:
    conn = _database(tmp_path)
    note = tmp_path / "Kernel Design Agent Notes.md"
    _write_clipper_note(note)
    object_root = tmp_path / "objects"

    result = ingest_manual_clipper_notes(
        conn,
        artifact_dir=tmp_path / "run",
        paths=[note],
        object_root=object_root,
        run_id="manual_dry_run",
        dry_run=True,
    )

    assert result["status"] == "pass"
    assert result["planned"] == 1
    assert conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM source_document_versions_v2").fetchone()[0] == 0
    assert object_root.exists() is False


def test_manual_clipper_can_pin_research_topic_without_promoting_private_fact(
    tmp_path: Path,
) -> None:
    conn = _database(tmp_path)
    note = tmp_path / "Kernel Design Agent Notes.md"
    _write_clipper_note(note)

    ingest_manual_clipper_notes(
        conn,
        artifact_dir=tmp_path / "run",
        paths=[note],
        object_root=tmp_path / "objects",
        run_id="manual_priority_run",
        topic_ids=("topic_agent_runtime",),
        research_priority=96,
    )
    assign_topics_and_backfill(
        conn,
        run_id="manual_priority_run",
        artifact_dir=tmp_path / "run",
    )

    normalized = json.loads(
        conn.execute("SELECT normalized_json FROM normalized_events").fetchone()[0]
    )
    assert normalized["topic_ids"] == ["topic_agent_runtime"]
    assert normalized["topic_assignment_mode"] == "pinned"
    assert normalized["research_priority"] == 96
    evidence = conn.execute(
        """
        SELECT topic_id, strength, layer, privacy_level
        FROM topic_evidence
        """
    ).fetchall()
    assert [row["topic_id"] for row in evidence] == ["topic_agent_runtime"]
    assert evidence[0]["strength"] == 96
    assert evidence[0]["layer"] == "commentary"
    assert evidence[0]["privacy_level"] == "private_personalized"
    assert conn.execute("SELECT COUNT(*) FROM signal_events").fetchone()[0] == 0


def test_golden_contract_intakes_manual_clips_before_grounding() -> None:
    contract = json.loads(
        (ROOT / "contracts" / "golden-autoresearch-dossier.yaml").read_text(
            encoding="utf-8"
        )
    )
    steps = contract["steps"]
    step_types = [step["type"] for step in steps]

    assert "collector.manual_clipper" in step_types
    assert step_types.index("collector.manual_clipper") < step_types.index(
        "document_grounding.ensure"
    )
    manual_step = next(
        step for step in steps if step["type"] == "collector.manual_clipper"
    )
    assert manual_step["paths_env"] == "GETINFO_MANUAL_CAPTURE_PATHS_JSON"
    assert manual_step["require_explicit_selection"] is True
    assert manual_step["topic_ids"] == ["topic_kernel_design_autoresearch"]
    assert manual_step["research_priority"] == 96
