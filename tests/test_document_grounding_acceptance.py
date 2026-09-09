from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence import document_grounding
from getinfo.intelligence.document_grounding import backfill_publication_fulltexts
from getinfo.runtime.document_grounding_acceptance import run_document_grounding_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import append_jsonl, utc_now


def _write_grounded_run(runtime: Path, run_id: str = "document_grounding_acceptance_run") -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / run_id
    run_dir.mkdir(parents=True)
    original = run_dir / "original.md"
    original.write_text(
        "\n\n".join(
            [
                "# Source document",
                "This original document contains enough text to ground a private research analysis artifact.",
                "It includes mechanisms, evidence, and follow-up questions that should be chunked and cited.",
            ]
        ),
        encoding="utf-8",
    )
    append_jsonl(
        run_dir / "document-grounding.jsonl",
        {"event": "document_grounding.document_ready", "document_id": "doc_acceptance", "chunks": 1},
    )
    append_jsonl(
        run_dir / "document-grounding.jsonl",
        {"event": "document_grounding.completed", "status": "pass", "document_count": 1, "chunk_count": 1},
    )
    append_jsonl(
        run_dir / "document-chunks.jsonl",
        {
            "run_id": run_id,
            "document_id": "doc_acceptance",
            "chunk_id": "chunk_acceptance",
            "chunk_index": 0,
            "normalized_event_id": "norm_acceptance",
            "source_url": "https://example.com/source",
            "title": "Source document",
            "char_count": 180,
            "text": "This original document contains enough text to ground a private research analysis artifact.",
        },
    )
    db = run_dir / "run.sqlite"
    init_sqlite(db)
    now = utc_now()
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES ('raw_acceptance', 'src_acceptance', 'https://example.com/source',
                    'Source document', ?, '{}', '{}')
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_acceptance', 'raw_acceptance', 'https://example.com/source',
                    'fp_acceptance', '{"title":"Source document"}')
            """
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES ('doc_acceptance', 'norm_acceptance', 'raw_acceptance',
                    'https://example.com/source', 'Source document', 'research_page',
                    'public', 'private_review_required', 'markdown_artifact',
                    'artifact_acceptance', ?, '{}', ?, ?)
            """,
            (str(original), now, now),
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_acceptance', 'doc_acceptance', 0, '[]',
                    'This original document contains enough text to ground a private research analysis artifact.',
                    88, 'hash_acceptance', '{}', ?)
            """,
            (now,),
        )
        conn.execute(
            """
            INSERT INTO evidence_spans
              (id, document_id, chunk_id, block_id, normalized_event_id, claim_type,
               claim_text, quote_text, confidence, raw_json, created_at)
            VALUES ('span_acceptance', 'doc_acceptance', 'chunk_acceptance', NULL,
                    'norm_acceptance', 'source_excerpt', 'Document chunk grounds analysis',
                    'This original document contains enough text', 0.8, '{}', ?)
            """,
            (now,),
        )
    return run_dir


def test_document_grounding_acceptance_writes_pass_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_grounded_run(runtime)

    result = run_document_grounding_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T08:10:00Z",
        run_id=run_dir.name,
        min_documents=1,
        min_chunks=1,
        min_evidence_spans=1,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(run_dir)
    assert result["artifactPath"].endswith("artifacts/deployment/document-grounding-acceptance-20260613T081000Z.json")
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "document_grounding.trace": "pass",
        "document_grounding.chunk_artifact": "pass",
        "document_grounding.sqlite": "pass",
        "document_grounding.original_paths": "pass",
        "document_grounding.evidence_spans": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"
    assert persisted["summary"]["documentCount"] == 1
    assert persisted["summary"]["chunkCount"] == 1


def test_document_grounding_acceptance_fails_when_original_path_is_missing(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_grounded_run(runtime, run_id="missing_original_run")
    (run_dir / "original.md").unlink()

    result = run_document_grounding_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T08:11:00Z",
        run_id=run_dir.name,
        min_documents=1,
        min_chunks=1,
        min_evidence_spans=1,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["document_grounding.original_paths"]["status"] == "fail"
    assert "missing original_path" in checks["document_grounding.original_paths"]["reason"]


def test_publication_fulltext_backfill_writes_source_documents_and_chunks(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db = tmp_path / "run.sqlite"
    init_sqlite(db)
    artifact_dir = tmp_path / "artifacts" / "runs" / "2026-06-21" / "publication_fulltext_run"
    artifact_dir.mkdir(parents=True)

    fulltext = (
        "Abstract. This paper studies runtime governance for tool-using agents and explains why source chunks matter. "
        "Introduction. Long-running AI agents can invoke tools, inspect files, and coordinate with other systems. "
        "Method. The method introduces a deontic runtime policy layer with permissions, prohibitions, obligations, "
        "conflict handling, and audit traces. Evaluation. The experiments compare the policy layer against plain "
        "access control on compliant tasks, prohibited tool-use tasks, and missing-audit tasks. Results. The policy "
        "layer improves violation detection while exposing false blocks and missed violations as measurable failure modes. "
        "Limitations. The work still needs broader deployments, adversarial policy conflicts, and reproduction code. "
        "Conclusion. The paper turns governance into an executable runtime experiment rather than a static checklist."
    ) * 3

    calls: list[tuple[str, str]] = []

    def fake_fetch(method: str, url: str) -> tuple[str, dict[str, object]]:
        calls.append((method, url))
        return fulltext, {"bytes": len(fulltext), "extractor": "fixture"}

    monkeypatch.setattr(document_grounding, "_fetch_publication_text", fake_fetch)

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES ('pub_runtime_policy', NULL, 'Deontic Runtime Policy for Tool-Using Agents',
                    'https://arxiv.org/abs/2606.19464', 'https://arxiv.org/pdf/2606.19464',
                    'arXiv', '2026-06-20', NULL, '2606.19464',
                    '{"source_id":"src_arxiv_cs_ai"}')
            """
        )
        conn.commit()

        result = backfill_publication_fulltexts(
            conn,
            run_id="publication_fulltext_run",
            artifact_dir=artifact_dir,
            limit=1,
        )

        doc_row = conn.execute(
            """
            SELECT id, source_url, title, source_type, extraction_method,
                   original_path, raw_json
            FROM source_documents
            """
        ).fetchone()
        chunk_rows = conn.execute(
            "SELECT text, char_count, raw_json FROM document_chunks WHERE document_id = ? ORDER BY chunk_index",
            (doc_row["id"],),
        ).fetchall()
        span_count = conn.execute("SELECT COUNT(*) FROM evidence_spans").fetchone()[0]

    assert result["document_count"] == 1
    assert result["chunk_count"] >= 1
    assert calls[0] == ("arxiv_pdf_fulltext", "https://arxiv.org/pdf/2606.19464")
    assert doc_row["source_type"] == "paper_fulltext"
    assert doc_row["extraction_method"] == "arxiv_pdf_fulltext"
    document_raw = json.loads(doc_row["raw_json"])
    assert document_raw["source_id"] == "src_arxiv_cs_ai"
    assert document_raw["observed_at"] == "2026-06-20T00:00:00Z"
    assert Path(doc_row["original_path"]).exists()
    assert chunk_rows
    assert "deontic runtime policy layer" in chunk_rows[0]["text"]
    assert "experiments compare" in chunk_rows[0]["text"]
    assert json.loads(chunk_rows[0]["raw_json"])["content_quality"]["status"] == "usable"
    assert span_count >= 1


def test_grounding_keeps_supporting_research_under_its_own_event_identity(tmp_path: Path) -> None:
    db = init_sqlite(tmp_path / "identity.sqlite")
    artifact_dir = tmp_path / "artifacts" / "runs" / "2026-08-09" / "identity_run"
    artifact_dir.mkdir(parents=True)
    source_path = artifact_dir / "supporting-source.md"
    source_path.write_text(
        "# Supporting research\n\n"
        "This supporting source discusses a related evaluation, but it is not the target article. "
        "Its evidence must retain its own URL and normalized-event identity.",
        encoding="utf-8",
    )
    now = utc_now()

    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES
              ('raw_target', 'src_target', 'https://example.com/target', 'Target article', ?, '{}', '{}'),
              ('raw_support', 'src_research', 'https://example.com/support', 'Supporting research', ?, '{}', '{}')
            """,
            (now, now),
        )
        conn.executemany(
            """
            INSERT INTO normalized_events
              (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                (
                    "norm_target",
                    "raw_target",
                    "https://example.com/target",
                    "fp_target",
                    json.dumps({"title": "Target article"}),
                ),
                (
                    "norm_support",
                    "raw_support",
                    "https://example.com/support",
                    "fp_support",
                    json.dumps(
                        {
                            "title": "Supporting research",
                            "source_record_id": "norm_target",
                            "source_record_url": "https://example.com/target",
                            "source_record_title": "Target article",
                        }
                    ),
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256,
               media_type, size_bytes, created_at, raw_json)
            VALUES ('artifact_support', 'identity_run', 'raw_support', 'source_markdown', ?,
                    NULL, 'text/markdown', ?, ?, '{}')
            """,
            (str(source_path), source_path.stat().st_size, now),
        )
        conn.commit()

        result = document_grounding.ensure_source_documents(
            conn,
            run_id="identity_run",
            artifact_dir=artifact_dir,
        )
        documents = conn.execute(
            """
            SELECT normalized_event_id, source_url, title, extraction_method
            FROM source_documents
            ORDER BY id
            """
        ).fetchall()

    assert result["document_count"] == 1
    assert [tuple(row) for row in documents] == [
        (
            "norm_support",
            "https://example.com/support",
            "Supporting research",
            "markdown_artifact",
        )
    ]


def test_publication_fulltext_backfill_repairs_unpaired_unicode_surrogates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db = init_sqlite(tmp_path / "surrogate.sqlite")
    artifact_dir = tmp_path / "artifacts"
    unsafe_text = (
        "Abstract. This paper studies robust mathematical notation extraction "
        "for public research documents. Method. The parser preserves equations "
        "while replacing malformed Unicode code units with traceable markers. "
        "\ud835"
    ) * 20
    monkeypatch.setattr(
        document_grounding,
        "_fetch_publication_text",
        lambda _method, _url: (
            unsafe_text,
            {"bytes": len(unsafe_text), "extractor": "fixture"},
        ),
    )

    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO publications
              (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
               doi, arxiv_id, raw_json)
            VALUES ('pub_surrogate', NULL, 'Malformed Unicode Paper',
                    'https://arxiv.org/abs/2607.99999',
                    'https://arxiv.org/pdf/2607.99999', 'arXiv', '2026-07-29',
                    NULL, '2607.99999', '{}')
            """
        )
        conn.commit()

        result = backfill_publication_fulltexts(
            conn,
            run_id="surrogate_run",
            artifact_dir=artifact_dir,
            limit=1,
        )
        chunk_text = conn.execute(
            "SELECT text FROM document_chunks ORDER BY chunk_index LIMIT 1"
        ).fetchone()[0]
        original_path = Path(
            conn.execute(
                "SELECT original_path FROM source_documents LIMIT 1"
            ).fetchone()[0]
        )

    assert result["status"] == "pass"
    assert result["unicode_replacement_count"] == 20
    assert "\ud835" not in chunk_text
    assert "\ufffd" in chunk_text
    assert "\ud835" not in original_path.read_text(encoding="utf-8")


def test_publication_html_extraction_removes_arxiv_scaffolding() -> None:
    paper_body = (
        "<p>Abstract. This paper studies runtime governance for tool-using agents.</p>"
        "<p>Introduction. Agents can invoke tools and coordinate across organizations.</p>"
        "<p>Method. The method introduces permissions, prohibitions, obligations, and audit traces.</p>"
        "<p>Evaluation. Experiments compare the runtime layer against plain access control.</p>"
        "<p>Results. The results expose false blocks and missed violations.</p>"
    ) * 4
    html = """
    <html>
      <head><style>.hidden { color: red; }</style></head>
      <body>
        <script>function initializeReadingPreferences() { return localStorage.getItem("ar5iv_theme"); }</script>
        <nav>Download PDF Report Issue Back to Abstract</nav>
        <main><h1>Deontic Policies for Runtime Governance</h1>""" + paper_body + """</main>
      </body>
    </html>
    """
    text = document_grounding._extract_html_text(html)
    assert "initializeReadingPreferences" not in text
    assert "ar5iv_theme" not in text
    assert "Download PDF" not in text
    assert "Abstract. This paper studies runtime governance" in text
    assert "Evaluation. Experiments compare" in text


def test_publication_fulltext_backfill_accepts_default_sqlite_tuple_rows(
    tmp_path: Path, monkeypatch
) -> None:
    """The contract runner opens capsules without installing a row factory."""

    db = tmp_path / "tuple-rows.sqlite"
    init_sqlite(db)
    fulltext = (
        "Abstract. This paper studies reliable agent investigation loops. "
        "Method. It separates retrieval, evidence validation, critique, and synthesis. "
        "Evaluation. The system measures source diversity and unresolved evidence gaps. "
    ) * 12

    monkeypatch.setattr(
        document_grounding,
        "_fetch_publication_text",
        lambda _method, _url: (fulltext, {"bytes": len(fulltext), "extractor": "fixture"}),
    )

    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO publications
              (id, entity_id, title, canonical_url, pdf_url, venue, published_at,
               doi, arxiv_id, raw_json)
            VALUES ('pub_tuple_rows', NULL, 'Reliable Agent Investigation Loops',
                    'https://arxiv.org/abs/2607.00001',
                    'https://arxiv.org/pdf/2607.00001', 'arXiv', '2026-07-01',
                    NULL, '2607.00001', '{}')
            """
        )
        conn.commit()

        result = backfill_publication_fulltexts(
            conn,
            run_id="tuple_row_contract_run",
            artifact_dir=tmp_path,
            limit=1,
        )

    assert result["document_count"] == 1
    assert result["chunk_count"] >= 1
