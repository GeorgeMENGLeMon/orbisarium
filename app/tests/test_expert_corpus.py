from __future__ import annotations

import json
import sqlite3
import urllib.parse
from pathlib import Path

import pytest

from getinfo.intelligence.expert_corpus import (
    audit_expert_operator_coverage,
    build_expert_corpus_seed,
    build_source_chunks_from_expert_corpus,
    collect_expert_corpus_documents,
    expand_expert_corpus_with_openalex_papers,
    load_expert_corpus_from_db,
    sync_expert_corpus_seed,
)
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.storage.sqlite_capsule import init_sqlite


ROOT = Path(__file__).resolve().parents[1]


def test_shunyu_lens_uses_verified_person_owned_sources() -> None:
    sources = json.loads(
        (ROOT / "config" / "sources-registry.yaml").read_text(encoding="utf-8")
    )["sources"]
    sources_by_id = {str(source["id"]): source for source in sources}
    profiles = load_expert_lens_profiles(ROOT / "config" / "expert-lens-profiles.yaml")
    profile = next(
        item for item in profiles if item["id"] == "agent_trajectory_react_lens"
    )

    assert sources_by_id["src_shunyu_yao_homepage"]["url"] == "https://ysymyth.github.io/"
    assert sources_by_id["src_shunyu_yao_github"]["url"] == "https://github.com/ysymyth"
    assert sources_by_id["src_react_paper"]["url"] == "https://arxiv.org/abs/2210.03629"
    assert sources_by_id["src_tree_of_thoughts_paper"]["url"] == "https://arxiv.org/abs/2305.10601"
    assert {
        "src_shunyu_yao_homepage",
        "src_shunyu_yao_github",
        "src_react_paper",
        "src_tree_of_thoughts_paper",
    } <= set(profile["evidence_ids"])


def test_karpathy_lens_registers_primary_publication_sources_not_only_indexes() -> None:
    sources = json.loads(
        (ROOT / "config" / "sources-registry.yaml").read_text(encoding="utf-8")
    )["sources"]
    sources_by_id = {str(source["id"]): source for source in sources}
    profiles = load_expert_lens_profiles(ROOT / "config" / "expert-lens-profiles.yaml")
    profile = next(
        item for item in profiles if item["id"] == "minimal_builder_systems_lens"
    )

    paper_ids = {
        "src_karpathy_deep_visual_semantic_alignments",
        "src_karpathy_large_scale_video_classification",
    }
    assert paper_ids <= set(profile["evidence_ids"])
    assert all(sources_by_id[source_id]["type"] == "paper_author_watch" for source_id in paper_ids)
    assert all(sources_by_id[source_id]["parent_person_id"] == "person_andrej_karpathy" for source_id in paper_ids)
    assert sources_by_id["src_karpathy_deep_visual_semantic_alignments"]["url"] == "https://arxiv.org/abs/1412.2306"
    assert sources_by_id["src_karpathy_large_scale_video_classification"]["url"] == (
        "https://www.cv-foundation.org/openaccess/content_cvpr_2014/html/"
        "Karpathy_Large-scale_Video_Classification_2014_CVPR_paper.html"
    )


def test_expert_corpus_seed_links_lenses_to_registry_sources() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    seed = build_expert_corpus_seed(profiles=profiles)

    docs = seed["expert_corpus_documents"]
    signatures = seed["expert_idea_signatures"]
    lens_ids = {profile["id"] for profile in profiles}

    assert docs
    assert signatures
    assert lens_ids <= {doc["lens_id"] for doc in docs}
    assert lens_ids <= {sig["lens_id"] for sig in signatures}
    assert any(doc["source_id"] == "src_karpathy_homepage" and doc["source_url"] == "https://karpathy.ai/" for doc in docs)
    assert any(doc["document_type"] == "scholar" and doc["trust_tier"] == "primary" for doc in docs)
    assert all("impersonate" in sig["anti_pattern"] for sig in signatures)
    assert all(profile["source_evidence_policy"]["openalex"]["confidence"] >= 0.7 for profile in profiles)


def test_runtime_expert_profiles_pin_verified_openalex_author_ids() -> None:
    profiles = {
        profile["id"]: profile
        for profile in load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    }

    assert profiles["agent_system_survey_lens"]["openalex_identity"][
        "openalex_author_ids"
    ] == ["https://openalex.org/A5103810699"]
    assert profiles["rl_experience_search_lens"]["openalex_identity"][
        "openalex_author_ids"
    ] == ["https://openalex.org/A5004923102"]
    assert profiles["rl_experience_search_lens"]["openalex_identity"]["orcids"] == [
        "https://orcid.org/0000-0002-3679-3415"
    ]


def test_expert_operator_coverage_audit_rejects_profile_seed_and_detects_weak_lens() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    seed = build_expert_corpus_seed(profiles=profiles)

    audit = audit_expert_operator_coverage(
        profiles=profiles,
        expert_corpus_documents=seed["expert_corpus_documents"],
        expert_idea_signatures=seed["expert_idea_signatures"],
    )

    assert audit["status"] == "pass"
    assert audit["productionReadinessStatus"] == "fail"
    assert audit["summary"]["lensPassCount"] == len(profiles)
    assert audit["summary"]["productionNotReadyCount"] == len(profiles)
    survey = next(item for item in audit["lensCoverage"] if item["lensId"] == "agent_system_survey_lens")
    assert survey["operatorId"] == "systematic_agent_survey_operator"
    assert survey["seedOnlyDocumentCount"] > 0
    assert survey["evidenceEligibleDocumentCount"] == 0
    assert survey["productionReadinessStatus"] == "fail"
    assert survey["checks"]["has_production_method_evidence"] is False

    weak_profile = {
        "id": "weak_hat_swap_lens",
        "research_school": "generic expert flavor",
        "method_priors": ["write an opinion"],
        "required_output_focus": ["summary"],
    }
    weak_audit = audit_expert_operator_coverage(
        profiles=[weak_profile],
        expert_corpus_documents=[
            {
                "id": "doc_1",
                "lens_id": "weak_hat_swap_lens",
                "document_type": "x",
                "trust_tier": "commentary",
                "title": "Weak commentary",
                "text": "A short opinion with no falsifiable experiment or corpus evidence.",
            }
        ],
        expert_idea_signatures=[],
    )

    assert weak_audit["status"] == "fail"
    weak = weak_audit["lensCoverage"][0]
    assert weak["checks"]["has_min_documents"] is False
    assert weak["checks"]["has_primary_document"] is False
    assert weak["checks"]["not_commentary_only"] is False


def test_sync_expert_corpus_seed_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "expert_corpus.sqlite"
    init_sqlite(db)
    seed = build_expert_corpus_seed()

    with sqlite3.connect(db) as conn:
        first = sync_expert_corpus_seed(conn, seed)
        second = sync_expert_corpus_seed(conn, seed)
        doc_count = conn.execute("SELECT COUNT(*) FROM expert_corpus_documents").fetchone()[0]
        sig_count = conn.execute("SELECT COUNT(*) FROM expert_idea_signatures").fetchone()[0]

    assert first == second
    assert doc_count == first["expert_corpus_documents"]
    assert sig_count == first["expert_idea_signatures"]


def test_sync_expert_corpus_seed_reuses_legacy_signature_business_identity(
    tmp_path: Path,
) -> None:
    db = tmp_path / "legacy-expert-corpus.sqlite"
    init_sqlite(db)
    seed = build_expert_corpus_seed()
    first_signature = dict(seed["expert_idea_signatures"][0])
    legacy_id = first_signature["id"].replace("expert_sig_", "expert_signature_", 1)
    legacy_seed = {
        "expert_corpus_documents": [],
        "expert_idea_signatures": [{**first_signature, "id": legacy_id}],
    }

    with sqlite3.connect(db) as conn:
        sync_expert_corpus_seed(conn, legacy_seed)
        sync_expert_corpus_seed(
            conn,
            {
                "expert_corpus_documents": [],
                "expert_idea_signatures": [first_signature],
            },
        )
        rows = conn.execute(
            """
            SELECT id, evidence_ids_json
            FROM expert_idea_signatures
            WHERE lens_id=? AND method_pattern=? AND transfer_pattern=?
            """,
            (
                first_signature["lens_id"],
                first_signature["method_pattern"],
                first_signature["transfer_pattern"],
            ),
        ).fetchall()

    assert rows == [
        (
            legacy_id,
            json.dumps(
                first_signature["evidence_ids"],
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
    ]


def test_sync_expert_corpus_seed_reuses_legacy_document_business_identity(
    tmp_path: Path,
) -> None:
    db = tmp_path / "legacy-expert-document.sqlite"
    init_sqlite(db)
    seed = build_expert_corpus_seed()
    first_document = dict(seed["expert_corpus_documents"][0])
    legacy_id = first_document["id"].replace("expert_doc_", "expert_document_", 1)
    legacy_document = {
        **first_document,
        "id": legacy_id,
        "document_id": legacy_id,
    }

    with sqlite3.connect(db) as conn:
        sync_expert_corpus_seed(
            conn,
            {
                "expert_corpus_documents": [legacy_document],
                "expert_idea_signatures": [],
            },
        )
        sync_expert_corpus_seed(
            conn,
            {
                "expert_corpus_documents": [first_document],
                "expert_idea_signatures": [],
            },
        )
        rows = conn.execute(
            """
            SELECT id
            FROM expert_corpus_documents
            WHERE lens_id=? AND source_id=? AND source_url=? AND document_type=?
            """,
            (
                first_document["lens_id"],
                first_document["source_id"],
                first_document["source_url"],
                first_document["document_type"],
            ),
        ).fetchall()
        loaded = load_expert_corpus_from_db(conn, fallback_to_seed=False)

    assert rows == [(legacy_id,)]
    assert loaded["expert_corpus_documents"][0]["id"] == legacy_id
    assert loaded["expert_corpus_documents"][0]["document_id"] == legacy_id


def test_sync_expert_corpus_seed_rolls_back_partial_writes_on_conflict(
    tmp_path: Path,
) -> None:
    db = tmp_path / "atomic-expert-corpus.sqlite"
    init_sqlite(db)
    seed = build_expert_corpus_seed()
    first_document = dict(seed["expert_corpus_documents"][0])
    conflicting_document = {
        **first_document,
        "id": "expert_doc_conflicting_identity",
        "document_id": "expert_doc_conflicting_identity",
        "source_id": "src_invalid_atomicity_probe",
        "source_url": "https://example.com/invalid-atomicity-probe",
        "title": None,
    }

    with sqlite3.connect(db) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            sync_expert_corpus_seed(
                conn,
                {
                    "expert_corpus_documents": [
                        first_document,
                        conflicting_document,
                    ],
                    "expert_idea_signatures": [],
                },
            )
        document_count = conn.execute(
            "SELECT COUNT(*) FROM expert_corpus_documents"
        ).fetchone()[0]

    assert document_count == 0


def test_runtime_corpus_sql_columns_override_conflicting_raw_authority(
    tmp_path: Path,
) -> None:
    db = tmp_path / "sql-authority-expert-corpus.sqlite"
    init_sqlite(db)
    raw = {
        "id": "raw_id",
        "document_id": "raw_document_id",
        "lens_id": "raw_lens",
        "lens_ids": ["raw_lens"],
        "source_person_id": "raw_person",
        "source_id": "raw_source",
        "evidence_id": "raw_source",
        "source_url": "https://raw.example/document",
        "document_type": "raw_type",
        "trust_tier": "commentary",
        "title": "Raw title",
        "abstract_or_summary": "Raw summary",
        "text_chunk_ref": "raw-text.txt",
        "citation_metadata": {"authority": "raw"},
        "text": "Runtime body text remains sourced from the raw payload.",
    }

    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO expert_corpus_documents (
              id, lens_id, source_person_id, source_id, source_url, document_type,
              trust_tier, title, abstract_or_summary, text_chunk_ref,
              citation_metadata_json, raw_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "sql_id",
                "sql_lens",
                "sql_person",
                "sql_source",
                "https://sql.example/document",
                "sql_type",
                "primary",
                "SQL title",
                "SQL summary",
                "sql-text.txt",
                json.dumps({"authority": "sql"}),
                json.dumps(raw),
                "2026-08-25T01:00:00+00:00",
                "2026-08-25T01:00:00+00:00",
            ),
        )
        conn.commit()
        loaded = load_expert_corpus_from_db(conn, fallback_to_seed=False)

    document = loaded["expert_corpus_documents"][0]
    assert {
        "id": document["id"],
        "document_id": document["document_id"],
        "lens_id": document["lens_id"],
        "lens_ids": document["lens_ids"],
        "source_person_id": document["source_person_id"],
        "source_id": document["source_id"],
        "evidence_id": document["evidence_id"],
        "source_url": document["source_url"],
        "document_type": document["document_type"],
        "trust_tier": document["trust_tier"],
        "title": document["title"],
        "abstract_or_summary": document["abstract_or_summary"],
        "text_chunk_ref": document["text_chunk_ref"],
        "citation_metadata": document["citation_metadata"],
    } == {
        "id": "sql_id",
        "document_id": "sql_id",
        "lens_id": "sql_lens",
        "lens_ids": ["sql_lens"],
        "source_person_id": "sql_person",
        "source_id": "sql_source",
        "evidence_id": "sql_source",
        "source_url": "https://sql.example/document",
        "document_type": "sql_type",
        "trust_tier": "primary",
        "title": "SQL title",
        "abstract_or_summary": "SQL summary",
        "text_chunk_ref": "sql-text.txt",
        "citation_metadata": {"authority": "sql"},
    }
    assert document["text"] == raw["text"]


def test_sync_expert_corpus_seed_updates_all_authority_columns_together(
    tmp_path: Path,
) -> None:
    db = tmp_path / "updated-authority-expert-corpus.sqlite"
    init_sqlite(db)
    original = {
        "id": "expert_doc_authority_update",
        "document_id": "expert_doc_authority_update",
        "lens_id": "original_lens",
        "lens_ids": ["original_lens"],
        "source_person_id": "original_person",
        "source_id": "original_source",
        "evidence_id": "original_source",
        "source_url": "https://original.example/document",
        "document_type": "original_type",
        "trust_tier": "candidate",
        "title": "Original title",
        "abstract_or_summary": "Original summary",
        "text_chunk_ref": "original-text.txt",
        "citation_metadata": {"version": "original"},
        "text": "Original runtime text.",
    }
    updated = {
        **original,
        "lens_id": "updated_lens",
        "lens_ids": ["updated_lens"],
        "source_person_id": "updated_person",
        "source_id": "updated_source",
        "evidence_id": "updated_source",
        "source_url": "https://updated.example/document",
        "document_type": "updated_type",
        "trust_tier": "primary",
        "title": "Updated title",
        "abstract_or_summary": "Updated summary",
        "text_chunk_ref": "updated-text.txt",
        "citation_metadata": {"version": "updated"},
        "text": "Updated runtime text.",
    }

    with sqlite3.connect(db) as conn:
        sync_expert_corpus_seed(
            conn,
            {
                "expert_corpus_documents": [original],
                "expert_idea_signatures": [],
            },
        )
        sync_expert_corpus_seed(
            conn,
            {
                "expert_corpus_documents": [updated],
                "expert_idea_signatures": [],
            },
        )
        row = conn.execute(
            """
            SELECT lens_id, source_person_id, source_id, source_url, document_type,
                   trust_tier, title, abstract_or_summary, text_chunk_ref,
                   citation_metadata_json, raw_json
            FROM expert_corpus_documents
            WHERE id=?
            """,
            (updated["id"],),
        ).fetchone()
        loaded = load_expert_corpus_from_db(conn, fallback_to_seed=False)

    assert row is not None
    assert row[:-2] == (
        "updated_lens",
        "updated_person",
        "updated_source",
        "https://updated.example/document",
        "updated_type",
        "primary",
        "Updated title",
        "Updated summary",
        "updated-text.txt",
    )
    assert json.loads(row[-2]) == {"version": "updated"}
    assert json.loads(row[-1]) == updated
    document = loaded["expert_corpus_documents"][0]
    assert document["lens_id"] == "updated_lens"
    assert document["source_id"] == "updated_source"
    assert document["title"] == "Updated title"
    assert document["citation_metadata"] == {"version": "updated"}


def test_runtime_corpus_derives_missing_valid_from_without_overwriting_explicit_date(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime-corpus.sqlite"
    init_sqlite(db)

    def insert_document(
        conn: sqlite3.Connection,
        *,
        document_id: str,
        raw: dict,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO expert_corpus_documents (
              id, lens_id, source_person_id, source_id, source_url, document_type,
              trust_tier, title, abstract_or_summary, text_chunk_ref,
              citation_metadata_json, raw_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id,
                "representation_ablation_lens",
                "person_kaiming_he",
                f"source_{document_id}",
                f"https://example.com/{document_id}",
                "paper",
                "primary",
                f"Document {document_id}",
                "Controlled ablation evidence with a fixed benchmark.",
                None,
                "{}",
                json.dumps(raw),
                created_at,
                created_at,
            ),
        )

    with sqlite3.connect(db) as conn:
        insert_document(
            conn,
            document_id="derived_date",
            raw={
                "text": "A runtime corpus document with controlled variables and a falsifier.",
                "valid_from": None,
                "method_evidence_eligible": True,
                "primary_source": True,
                "confidence": 0.9,
            },
            created_at="2026-07-21T14:30:00+00:00",
        )
        insert_document(
            conn,
            document_id="explicit_date",
            raw={
                "text": "A published corpus document with an explicit evidence date.",
                "valid_from": "2024-02-03",
                "method_evidence_eligible": True,
                "primary_source": True,
                "confidence": 0.9,
            },
            created_at="2026-07-21T14:30:00+00:00",
        )
        conn.commit()
        loaded = load_expert_corpus_from_db(conn, fallback_to_seed=False)

    by_id = {
        str(document["id"]): document
        for document in loaded["expert_corpus_documents"]
    }
    assert by_id["derived_date"]["valid_from"] == "2026-07-21"
    assert by_id["explicit_date"]["valid_from"] == "2024-02-03"


def test_collect_expert_corpus_documents_fetches_public_sources_and_builds_chunks(tmp_path: Path) -> None:
    profiles = [
        {
            "id": "minimal_builder_systems_lens",
            "display_name": "Minimal Builder Systems Lens",
            "source_person_id": "person_andrej_karpathy",
            "research_school": "buildable loops and evals",
            "method_priors": ["build the smallest loop", "make traces visible"],
            "long_horizon_questions": ["What can run first?"],
            "required_output_focus": ["minimal viable experiment"],
            "transfer_patterns": ["concept_to_eval"],
            "evidence_ids": ["src_karpathy_homepage", "src_x_karpathy"],
            "task_rubric": {"primary": "build"},
        }
    ]
    sources = {
        "src_karpathy_homepage": {
            "id": "src_karpathy_homepage",
            "name": "Andrej Karpathy Homepage",
            "type": "personal_homepage",
            "platform": "web",
            "url": "https://karpathy.ai/",
            "source_role": "personal_homepage",
            "fact_status": "person_owned_profile_source",
            "operator_evidence_roles": ["method", "contrasting"],
            "operator_evidence_confidence": 0.84,
        },
        "src_x_karpathy": {
            "id": "src_x_karpathy",
            "name": "Andrej Karpathy X",
            "type": "personal_x",
            "platform": "x",
            "url": "https://x.com/karpathy",
            "fact_status": "commentary_source",
        },
    }

    def fake_fetch(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict:
        html_dir.mkdir(parents=True, exist_ok=True)
        path = html_dir / f"{stem}.html"
        path.write_text("<p>build eval trace corpus evidence</p>", encoding="utf-8")
        return {
            "url": url,
            "title": "Fetched Expert Page",
            "summary": "A public source about buildable loops and evaluation traces.",
            "excerpt": "The page explains small systems, traces, evals, notebooks, and failure analysis.",
            "published_at": None,
            "image_path": None,
            "html_path": str(path),
            "fetch_method": "fake",
            "error": None,
        }

    result = collect_expert_corpus_documents(
        profiles=profiles,
        sources_by_id=sources,
        artifact_dir=tmp_path,
        fetch_page=fake_fetch,
        max_sources=4,
    )
    docs = result["expert_corpus_documents"]
    chunks = build_source_chunks_from_expert_corpus(docs)

    assert result["fetched_document_count"] == 1
    assert any(doc["title"] == "Fetched Expert Page" for doc in docs)
    assert any(failure["status"] == "skipped_commentary" for failure in result["failures"])
    assert chunks
    assert chunks[0]["source_url"] == "https://karpathy.ai/"
    assert chunks[0]["corpus_role"] == "collected_public_work"
    assert chunks[0]["method_evidence_eligible"] is True
    assert chunks[0]["primary_source"] is True
    assert chunks[0]["confidence"] == 0.84
    assert all(chunk["negative_evidence"] is False for chunk in chunks)


def test_collect_expert_corpus_documents_spreads_budget_across_lenses(tmp_path: Path) -> None:
    profiles = []
    sources: dict[str, dict] = {}
    for lens_index in range(3):
        lens_id = f"lens_{lens_index}"
        evidence_ids = []
        for source_index in range(2):
            source_id = f"src_{lens_index}_{source_index}"
            evidence_ids.append(source_id)
            sources[source_id] = {
                "id": source_id,
                "name": source_id,
                "type": "personal_homepage",
                "url": f"https://example.com/{source_id}",
                "source_role": "personal_homepage",
                "fact_status": "person_owned_profile_source",
                "operator_evidence_roles": ["method"],
                "operator_evidence_confidence": 0.9,
            }
        profiles.append(
            {
                "id": lens_id,
                "display_name": lens_id,
                "source_person_id": f"person_{lens_index}",
                "research_school": "bounded experiments",
                "method_priors": ["build a measurable loop"],
                "long_horizon_questions": ["What fails?"],
                "required_output_focus": ["experiment"],
                "transfer_patterns": ["method_transfer"],
                "evidence_ids": evidence_ids,
                "task_rubric": {"primary": "test"},
            }
        )

    result = collect_expert_corpus_documents(
        profiles=profiles,
        sources_by_id=sources,
        artifact_dir=tmp_path,
        fetch_page=lambda url, **_kwargs: {
            "url": url,
            "title": "Fetched source",
            "summary": "A measured method with an inspectable failure path.",
            "excerpt": "",
            "body_text": "A measured method with an inspectable failure path.",
            "published_at": "2026-07-01",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fake",
            "error": None,
        },
        max_sources=3,
    )

    fetched_lenses = {
        document["lens_id"]
        for document in result["expert_corpus_documents"]
        if document.get("corpus_role") == "collected_public_work"
    }
    assert fetched_lenses == {"lens_0", "lens_1", "lens_2"}


def test_runtime_collection_labels_only_fetched_explicit_contrasting_text(tmp_path: Path) -> None:
    profile = {
        "id": "minimal_builder_systems_lens",
        "display_name": "Minimal Builder Systems Lens",
        "source_person_id": "person_a",
        "research_school": "buildable loops",
        "method_priors": ["build the smallest loop"],
        "long_horizon_questions": ["What can run first?"],
        "required_output_focus": ["minimal experiment"],
        "transfer_patterns": ["concept_to_eval"],
        "evidence_ids": ["src_method", "src_limit"],
        "task_rubric": {"primary": "build"},
    }
    sources = {
        "src_method": {
            "id": "src_method",
            "name": "Direct method page",
            "type": "personal_homepage",
            "url": "https://example.com/method",
            "source_role": "personal_homepage",
            "fact_status": "person_owned_profile_source",
            "operator_evidence_roles": ["method"],
            "operator_evidence_confidence": 0.82,
        },
        "src_limit": {
            "id": "src_limit",
            "name": "Primary limitations page",
            "type": "paper_index",
            "url": "https://example.com/limits",
            "fact_status": "paper_source",
            "operator_evidence_roles": ["contrasting"],
            "operator_evidence_confidence": 0.88,
        },
    }

    def fake_fetch(url: str, *, html_dir: Path, asset_dir: Path, stem: str) -> dict:
        text = (
            "The method builds a complete loop with an inspectable trace."
            if url.endswith("method")
            else "The evaluation found a limitation: the loop does not transfer to unseen tools."
        )
        return {
            "url": url,
            "title": "Fetched primary text",
            "summary": text,
            "excerpt": "",
            "body_text": text,
            "published_at": "2025-02-03",
            "image_path": None,
            "html_path": str(html_dir / f"{stem}.html"),
            "fetch_method": "fake",
            "error": None,
        }

    result = collect_expert_corpus_documents(
        profiles=[profile],
        sources_by_id=sources,
        artifact_dir=tmp_path,
        fetch_page=fake_fetch,
        max_sources=4,
    )
    fetched = [doc for doc in result["expert_corpus_documents"] if doc["corpus_role"] == "collected_public_work"]
    contrasting = [doc for doc in fetched if doc["negative_evidence"]]

    assert len(contrasting) == 1
    assert contrasting[0]["source_id"] == "src_limit"
    assert contrasting[0]["text"] == "The evaluation found a limitation: the loop does not transfer to unseen tools."
    assert contrasting[0]["evidence_role"] == "contrasting"
    assert contrasting[0]["confidence"] == 0.88
    assert contrasting[0]["document_type"] == "contrast_extract"


def test_runtime_collection_allows_official_source_contrast_extract(tmp_path: Path) -> None:
    profile = {
        "id": "official_limit_lens",
        "display_name": "Official Limit Lens",
        "source_person_id": "person_official_probe",
        "research_school": "official system evidence",
        "method_priors": ["inspect declared limitations"],
        "long_horizon_questions": ["What remains unresolved?"],
        "required_output_focus": ["official limitation"],
        "transfer_patterns": ["limitation_to_test"],
        "evidence_ids": ["src_official_limit"],
        "source_evidence_policy": {
            "src_official_limit": {
                "roles": ["contrasting"],
                "confidence": 0.94,
            }
        },
        "task_rubric": {"primary": "inspect"},
    }
    sources = {
        "src_official_limit": {
            "id": "src_official_limit",
            "name": "Official system card",
            "type": "official_lab_profile",
            "url": "https://official.example/system-card",
            "source_role": "official_system_card",
            "fact_status": "official_system_card_source",
        }
    }
    exact_limit = "The system does not reliably complete long-horizon tasks under tool failure."

    result = collect_expert_corpus_documents(
        profiles=[profile],
        sources_by_id=sources,
        artifact_dir=tmp_path,
        max_sources=1,
        fetch_page=lambda url, **_kwargs: {
            "url": url,
            "title": "Official system card",
            "summary": "An official assessment of system behavior.",
            "excerpt": "",
            "body_text": exact_limit,
            "body_text_is_full": True,
            "body_text_completeness": "full",
            "published_at": "2026-07-01",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fixture",
            "status_code": 200,
            "error": None,
        },
    )
    contrasting = [
        document
        for document in result["expert_corpus_documents"]
        if document.get("negative_evidence")
    ]

    assert len(contrasting) == 1
    assert contrasting[0]["text"] == exact_limit
    assert contrasting[0]["trust_tier"] == "official"
    assert contrasting[0]["evidence_role"] == "contrasting"
    assert contrasting[0]["confidence"] == 0.94


def test_runtime_collection_recognizes_common_research_limitation_language(tmp_path: Path) -> None:
    profile = {
        "id": "representation_ablation_lens",
        "display_name": "Representation Ablation Lens",
        "source_person_id": "person_a",
        "research_school": "controlled representation experiments",
        "method_priors": ["ablate the bottleneck"],
        "long_horizon_questions": ["What fails under scale?"],
        "required_output_focus": ["ablation grid"],
        "transfer_patterns": ["failure_to_ablation"],
        "evidence_ids": ["src_paper"],
        "task_rubric": {"primary": "ablate"},
    }
    sources = {
        "src_paper": {
            "id": "src_paper",
            "name": "Primary paper",
            "type": "paper_index",
            "url": "https://example.com/paper",
            "fact_status": "paper_source",
            "operator_evidence_roles": ["method", "contrasting"],
            "operator_evidence_confidence": 0.96,
        }
    }
    result = collect_expert_corpus_documents(
        profiles=[profile],
        sources_by_id=sources,
        artifact_dir=tmp_path,
        fetch_page=lambda url, **_kwargs: {
            "url": url,
            "title": "Primary paper",
            "summary": (
                "The method provides a controlled representation objective. "
                "Prior approaches suffer from a degradation problem and fall short on transfer."
            ),
            "excerpt": "",
            "body_text": (
                "The method provides a controlled representation objective. "
                "Prior approaches suffer from a degradation problem and fall short on transfer."
            ),
            "published_at": "2025-02-03",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fake",
            "error": None,
        },
        max_sources=2,
    )

    contrasting = [
        document
        for document in result["expert_corpus_documents"]
        if document.get("negative_evidence")
    ]
    assert len(contrasting) == 1
    assert "suffer from a degradation problem" in contrasting[0]["text"]
    assert "fall short on transfer" in contrasting[0]["text"]


def test_runtime_collection_never_invents_negative_evidence_from_role_only(tmp_path: Path) -> None:
    profile = {
        "id": "minimal_builder_systems_lens",
        "display_name": "Minimal Builder Systems Lens",
        "source_person_id": "person_a",
        "research_school": "buildable loops",
        "method_priors": ["build the smallest loop"],
        "long_horizon_questions": ["What can run first?"],
        "required_output_focus": ["minimal experiment"],
        "transfer_patterns": ["concept_to_eval"],
        "evidence_ids": ["src_limit"],
        "task_rubric": {"primary": "build"},
    }
    sources = {
        "src_limit": {
            "id": "src_limit",
            "name": "Contrasting candidate",
            "type": "paper_index",
            "url": "https://example.com/limits",
            "fact_status": "paper_source",
            "operator_evidence_roles": ["contrasting"],
            "operator_evidence_confidence": 0.88,
        }
    }

    result = collect_expert_corpus_documents(
        profiles=[profile],
        sources_by_id=sources,
        artifact_dir=tmp_path,
        fetch_page=lambda url, **_kwargs: {
            "url": url,
            "title": "Positive-only page",
            "summary": "The method builds a complete loop with an inspectable trace.",
            "excerpt": "",
            "published_at": "2025-02-03",
            "image_path": None,
            "html_path": None,
            "fetch_method": "fake",
            "error": None,
        },
        max_sources=2,
    )

    assert not any(doc.get("negative_evidence") for doc in result["expert_corpus_documents"])


def test_build_source_chunks_preserves_prechunked_expert_identity() -> None:
    chunks = build_source_chunks_from_expert_corpus(
        [
            {
                "chunk_id": "expert_chunk_exact_primary_1",
                "document_id": "expert_doc_exact_primary",
                "evidence_id": "evidence_exact_primary",
                "lens_id": "representation_ablation_lens",
                "source_url": "https://example.com/primary-paper",
                "source_kind": "primary_paper",
                "trust_tier": "primary",
                "corpus_role": "verified_public_work",
                "method_evidence_eligible": True,
                "primary_source": True,
                "valid_from": "2024-01-01",
                "valid_to": None,
                "method_signal": "Run a controlled ablation against a fixed benchmark baseline.",
                "text": "Exact pre-chunked method evidence must keep its identity through corpus loading.",
                "negative_evidence": False,
                "provenance": {"source_title": "Primary paper", "profile_seed": False},
            }
        ]
    )

    assert len(chunks) == 1
    assert chunks[0]["chunk_id"] == "expert_chunk_exact_primary_1"
    assert chunks[0]["document_id"] == "expert_doc_exact_primary"
    assert chunks[0]["evidence_id"] == "evidence_exact_primary"


def test_build_source_chunks_hard_splits_an_oversized_single_paragraph() -> None:
    paragraph = " ".join(f"token{index:03d}" for index in range(80))

    chunks = build_source_chunks_from_expert_corpus(
        [
            {
                "id": "expert_doc_oversized_paragraph",
                "document_id": "expert_doc_oversized_paragraph",
                "evidence_id": "evidence_oversized_paragraph",
                "lens_id": "representation_ablation_lens",
                "source_url": "https://example.com/oversized",
                "document_type": "paper",
                "trust_tier": "primary",
                "text": paragraph,
            }
        ],
        target_chars=80,
    )

    assert len(chunks) > 1
    assert all(len(chunk["text"]) <= 80 for chunk in chunks)
    assert " ".join(chunk["text"] for chunk in chunks).split() == paragraph.split()


def test_expand_expert_corpus_with_openalex_papers_adds_publication_documents() -> None:
    profiles = [
        {
            "id": "representation_ablation_lens",
            "display_name": "Representation / Ablation Lens",
            "source_person_id": "person_kaiming_he",
            "public_label": "Kaiming He public work",
            "research_school": "representation learning and ablation",
            "method_priors": ["controlled ablations"],
            "long_horizon_questions": ["Which representation changed?"],
            "required_output_focus": ["ablation matrix"],
            "transfer_patterns": ["method_to_ablation_grid"],
            "keywords": ["representation", "ablation"],
            "evidence_ids": ["src_kaiming_he_mit", "src_kaiming_he_scholar"],
            "source_evidence_policy": {
                "openalex": {"roles": ["method", "contrasting"], "confidence": 0.9}
            },
            "openalex_identity": {
                "canonical_name": "Kaiming He",
                "openalex_author_ids": ["https://openalex.org/A123"],
            },
        }
    ]
    sources = {
        "src_kaiming_he_mit": {
            "id": "src_kaiming_he_mit",
            "name": "Kaiming He MIT CSAIL Profile",
            "type": "official_lab_profile",
            "platform": "web",
            "url": "https://people.csail.mit.edu/kaiming/",
            "source_role": "official_lab_profile",
            "fact_status": "official_lab_profile_source",
        },
        "src_kaiming_he_scholar": {
            "id": "src_kaiming_he_scholar",
            "name": "Kaiming He Google Scholar",
            "type": "google_scholar",
            "platform": "google_scholar",
            "url": "https://scholar.google.com/citations?hl=en&user=DhtAFkwAAAAJ",
            "source_role": "google_scholar",
            "fact_status": "scholar_profile_source",
        },
    }
    seed = build_expert_corpus_seed(profiles=profiles, sources_by_id=sources)

    def fake_fetch_json(url: str) -> dict:
        assert "api.openalex.org/works" in url
        assert "filter=author.id%3AA123" in url
        return {
            "results": [
                {
                    "id": "https://openalex.org/W1",
                    "title": "Deep Residual Learning for Image Recognition",
                    "publication_date": "2015-12-10",
                    "cited_by_count": 200000,
                    "primary_location": {
                        "landing_page_url": "https://arxiv.org/abs/1512.03385",
                        "pdf_url": "https://arxiv.org/pdf/1512.03385",
                        "source": {"display_name": "arXiv"},
                    },
                    "authorships": [
                        {"author": {"id": "https://openalex.org/A123", "display_name": "Kaiming He"}}
                    ],
                    "abstract_inverted_index": {
                        "Residual": [0],
                        "representations": [1],
                        "enable": [2],
                        "deep": [3],
                        "networks": [4],
                    },
                },
                {
                    "id": "https://openalex.org/W2",
                    "title": "Masked Autoencoders Are Scalable Vision Learners",
                    "publication_date": "2021-11-11",
                    "cited_by_count": 12000,
                    "primary_location": {
                        "landing_page_url": "https://arxiv.org/abs/2111.06377",
                        "pdf_url": "https://arxiv.org/pdf/2111.06377",
                        "source": {"display_name": "arXiv"},
                    },
                    "authorships": [
                        {"author": {"id": "https://openalex.org/A123", "display_name": "Kaiming He"}}
                    ],
                    "abstract_inverted_index": {"Masked": [0], "autoencoding": [1], "scales": [2]},
                },
            ]
        }

    expanded = expand_expert_corpus_with_openalex_papers(
        seed,
        profiles=profiles,
        fetch_json=fake_fetch_json,
        max_papers_per_lens=2,
    )
    docs = expanded["expert_corpus_documents"]
    publication_docs = [doc for doc in docs if doc["document_type"] == "publication"]

    assert expanded["openalex_paper_count"] == 2
    assert len(publication_docs) == 2
    assert all(doc["trust_tier"] == "primary" for doc in publication_docs)
    assert any("Residual representations" in doc["text"] for doc in publication_docs)
    assert any(doc["source_url"] == "https://arxiv.org/abs/1512.03385" for doc in publication_docs)
    assert all("representation learning and ablation" not in doc["text"] for doc in publication_docs)
    assert all("controlled ablations" not in doc["text"] for doc in publication_docs)
    assert all(doc["confidence"] == 0.9 for doc in publication_docs)
    assert all(doc["metadata"]["author_identity_status"] == "verified" for doc in publication_docs)


def test_openalex_collision_profile_rejects_off_topic_work_with_exact_author_id() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    profile = next(item for item in profiles if item["id"] == "agent_trajectory_react_lens")
    physics_work = {
        "id": "https://openalex.org/W2741809807",
        "title": "Nuclear Structure from Gamma-Ray Spectroscopy",
        "publication_date": "2020-04-02",
        "primary_location": {
            "landing_page_url": "https://journals.example/nuclear-structure",
            "source": {"display_name": "Physics Letters"},
        },
        "authorships": [
            {
                "author": {
                    "id": "https://openalex.org/A5034251656",
                    "display_name": "Shunyu Yao",
                }
            },
            {"author": {"id": "https://openalex.org/A999", "display_name": "Physics Coauthor"}},
        ],
        "abstract_inverted_index": {
            "Gamma-ray": [0],
            "spectroscopy": [1],
            "probes": [2],
            "nuclear": [3],
            "structure": [4],
        },
    }

    expanded = expand_expert_corpus_with_openalex_papers(
        {"expert_corpus_documents": [], "expert_idea_signatures": []},
        profiles=[profile],
        fetch_json=lambda _url: {"results": [physics_work]},
        max_papers_per_lens=1,
    )
    publications = [
        document
        for document in expanded["expert_corpus_documents"]
        if document.get("document_type") == "publication"
    ]

    assert publications == []
    failure = next(
        item
        for item in expanded["failures"]
        if item["status"] == "rejected_work_identity_collision"
    )
    assert failure["openalex_id"] == "https://openalex.org/W2741809807"


def test_openalex_collision_profile_accepts_new_work_with_verified_affiliation() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    profile = next(item for item in profiles if item["id"] == "agent_trajectory_react_lens")
    new_work = {
        "id": "https://openalex.org/W-new-shunyu-direction",
        "title": "A New Scientific Direction Beyond Existing Agent Keywords",
        "publication_date": "2026-08-20",
        "primary_location": {
            "landing_page_url": "https://example.org/new-scientific-direction",
            "source": {"display_name": "New Venue"},
        },
        "authorships": [
            {
                "author": {
                    "id": "https://openalex.org/A5034251656",
                    "display_name": "Shunyu Yao",
                },
                "institutions": [
                    {
                        "id": "https://openalex.org/I-openai",
                        "display_name": "OpenAI",
                    }
                ],
            }
        ],
        "abstract_inverted_index": {
            "new": [0],
            "scientific": [1],
            "direction": [2],
            "outside": [3],
            "legacy": [4],
            "anchors": [5],
        },
    }

    expanded = expand_expert_corpus_with_openalex_papers(
        {"expert_corpus_documents": [], "expert_idea_signatures": []},
        profiles=[profile],
        fetch_json=lambda _url: {"results": [new_work]},
        max_papers_per_lens=1,
    )
    publications = [
        document
        for document in expanded["expert_corpus_documents"]
        if document.get("document_type") == "publication"
    ]

    assert [document["title"] for document in publications] == [new_work["title"]]
    audit = publications[0]["metadata"]["author_identity_receipt"][
        "work_identity_audit"
    ]
    assert audit["status"] == "verified"
    assert audit["matched_verified_affiliations"] == ["openai"]


def test_openalex_collision_profile_does_not_borrow_coauthor_affiliation() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    profile = next(item for item in profiles if item["id"] == "agent_trajectory_react_lens")
    collision_work = {
        "id": "https://openalex.org/W-collision-coauthor-affiliation",
        "title": "Gamma Ray Spectroscopy in Nuclear Structure",
        "publication_date": "2026-08-20",
        "primary_location": {
            "landing_page_url": "https://example.org/collision-work",
            "source": {"display_name": "Physics Venue"},
        },
        "authorships": [
            {
                "author": {
                    "id": "https://openalex.org/A5034251656",
                    "display_name": "Shunyu Yao",
                },
                "institutions": [],
            },
            {
                "author": {
                    "id": "https://openalex.org/A-coauthor",
                    "display_name": "Other Researcher",
                },
                "institutions": [
                    {
                        "id": "https://openalex.org/I-openai",
                        "display_name": "OpenAI",
                    }
                ],
            },
        ],
        "abstract_inverted_index": {
            "gamma": [0],
            "ray": [1],
            "spectroscopy": [2],
            "nuclear": [3],
            "structure": [4],
        },
    }

    expanded = expand_expert_corpus_with_openalex_papers(
        {"expert_corpus_documents": [], "expert_idea_signatures": []},
        profiles=[profile],
        fetch_json=lambda _url: {"results": [collision_work]},
        max_papers_per_lens=1,
    )

    assert [
        document
        for document in expanded["expert_corpus_documents"]
        if document.get("document_type") == "publication"
    ] == []
    failure = next(
        item
        for item in expanded["failures"]
        if item["status"] == "rejected_work_identity_collision"
    )
    audit = failure["author_identity_receipt"]["work_identity_audit"]
    assert audit["matched_verified_affiliations"] == []


@pytest.mark.parametrize(
    ("author", "expected_match"),
    (
        (
            {
                "id": "https://openalex.org/A123",
                "display_name": "Verified Researcher",
            },
            "openalex_author_id",
        ),
        (
            {
                "id": "https://openalex.org/A999",
                "orcid": "https://orcid.org/0000-0001-2345-6789",
                "display_name": "Verified Researcher",
            },
            "orcid",
        ),
    ),
)
def test_openalex_verified_identifier_accepts_new_work_outside_static_anchors(
    author: dict[str, str],
    expected_match: str,
) -> None:
    profile = {
        "id": "verified_identity_lens",
        "display_name": "Verified Identity Lens",
        "source_person_id": "person_verified",
        "public_label": "Verified Researcher public work",
        "research_school": "new research directions",
        "method_priors": ["controlled evaluation"],
        "long_horizon_questions": ["What new direction emerged?"],
        "required_output_focus": ["new direction"],
        "transfer_patterns": ["new_work_to_method"],
        "keywords": ["research"],
        "source_evidence_policy": {
            "openalex": {"roles": ["method"], "confidence": 0.9}
        },
        "openalex_identity": {
            "canonical_name": "Verified Researcher",
            "openalex_author_ids": ["https://openalex.org/A123"],
            "verified_openalex_author_ids": ["https://openalex.org/A123"],
            "orcids": ["https://orcid.org/0000-0001-2345-6789"],
            "verified_orcids": ["https://orcid.org/0000-0001-2345-6789"],
            "collision_audit_required": True,
            "anchor_work_ids": ["arxiv:2001.00001"],
            "topic_terms": ["legacy topic"],
        },
    }
    work = {
        "id": "https://openalex.org/W-new-direction",
        "title": "A Completely New Research Direction",
        "publication_date": "2026-08-20",
        "primary_location": {
            "landing_page_url": "https://example.org/new-direction",
            "source": {"display_name": "New Venue"},
        },
        "authorships": [{"author": author}],
        "abstract_inverted_index": {
            "novel": [0],
            "direction": [1],
            "outside": [2],
            "anchors": [3],
        },
    }

    expanded = expand_expert_corpus_with_openalex_papers(
        {"expert_corpus_documents": [], "expert_idea_signatures": []},
        profiles=[profile],
        fetch_json=lambda _url: {"results": [work]},
        max_papers_per_lens=1,
    )
    publications = [
        document
        for document in expanded["expert_corpus_documents"]
        if document.get("document_type") == "publication"
    ]

    assert [document["title"] for document in publications] == [work["title"]]
    receipt = publications[0]["metadata"]["author_identity_receipt"]
    assert receipt["matched_by"] == expected_match
    assert receipt["identifier_trust"] == "verified_profile_identifier"
    assert "work_identity_audit" not in receipt


def test_openalex_collision_query_scans_past_rejected_work_for_anchor() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    profile = next(item for item in profiles if item["id"] == "agent_trajectory_react_lens")
    physics_work = {
        "id": "https://openalex.org/W2741809807",
        "title": "Nuclear Structure from Gamma-Ray Spectroscopy",
        "publication_date": "2020-04-02",
        "primary_location": {
            "landing_page_url": "https://journals.example/nuclear-structure",
            "source": {"display_name": "Physics Letters"},
        },
        "authorships": [
            {
                "author": {
                    "id": "https://openalex.org/A5034251656",
                    "display_name": "Shunyu Yao",
                }
            }
        ],
        "abstract_inverted_index": {"Nuclear": [0], "spectroscopy": [1]},
    }
    react_work = {
        "id": "https://openalex.org/W4312755123",
        "doi": "https://doi.org/10.48550/arXiv.2210.03629",
        "ids": {
            "openalex": "https://openalex.org/W4312755123",
            "doi": "https://doi.org/10.48550/arXiv.2210.03629",
        },
        "title": "ReAct: Synergizing Reasoning and Acting in Language Models",
        "publication_date": "2022-10-06",
        "primary_location": {
            "landing_page_url": "https://arxiv.org/abs/2210.03629",
            "pdf_url": "https://arxiv.org/pdf/2210.03629",
            "source": {"display_name": "arXiv"},
        },
        "authorships": [
            {
                "author": {
                    "id": "https://openalex.org/A5034251656",
                    "display_name": "Shunyu Yao",
                }
            },
            {
                "author": {
                    "id": "https://openalex.org/A123",
                    "display_name": "Karthik Narasimhan",
                }
            },
        ],
        "abstract_inverted_index": {
            "Language": [0],
            "agents": [1],
            "combine": [2],
            "reasoning": [3],
            "and": [4],
            "acting": [5],
        },
    }

    def fake_fetch_json(url: str) -> dict:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        assert query["filter"] == ["author.id:A5034251656"]
        assert int(query["per-page"][0]) >= 2
        return {"results": [physics_work, react_work]}

    expanded = expand_expert_corpus_with_openalex_papers(
        {"expert_corpus_documents": [], "expert_idea_signatures": []},
        profiles=[profile],
        fetch_json=fake_fetch_json,
        max_papers_per_lens=1,
    )
    publications = [
        document
        for document in expanded["expert_corpus_documents"]
        if document.get("document_type") == "publication"
    ]

    assert [document["title"] for document in publications] == [react_work["title"]]
    assert publications[0]["method_evidence_eligible"] is True
    audit = publications[0]["metadata"]["author_identity_receipt"]["work_identity_audit"]
    assert audit["status"] == "verified"
    assert audit["matched_anchor_work_ids"] == ["arxiv:2210.03629"]


def test_openalex_rejects_wrong_author_and_probates_name_only_matches() -> None:
    profiles = [
        {
            "id": "representation_ablation_lens",
            "display_name": "Representation / Ablation Lens",
            "source_person_id": "person_kaiming_he",
            "public_label": "Kaiming He public work",
            "research_school": "representation learning and ablation",
            "method_priors": ["controlled ablations"],
            "long_horizon_questions": ["Which representation changed?"],
            "required_output_focus": ["ablation matrix"],
            "transfer_patterns": ["method_to_ablation_grid"],
            "keywords": ["representation", "ablation"],
            "evidence_ids": ["src_kaiming_he_mit"],
            "source_evidence_policy": {
                "openalex": {"roles": ["method"], "confidence": 0.9}
            },
            "openalex_identity": {
                "canonical_name": "Kaiming He",
                "openalex_author_ids": ["https://openalex.org/A123"],
            },
        }
    ]
    seed = build_expert_corpus_seed(
        profiles=profiles,
        sources_by_id={
            "src_kaiming_he_mit": {
                "id": "src_kaiming_he_mit",
                "name": "Kaiming He MIT CSAIL Profile",
                "type": "official_lab_profile",
                "platform": "web",
                "url": "https://people.csail.mit.edu/kaiming/",
                "source_role": "official_lab_profile",
                "fact_status": "official_lab_profile_source",
            }
        },
    )

    def fake_fetch_json(_url: str) -> dict:
        return {
            "results": [
                {
                    "id": "https://openalex.org/W-wrong",
                    "title": "A Different Author's Paper",
                    "publication_date": "2024-01-01",
                    "primary_location": {"landing_page_url": "https://example.com/wrong"},
                    "authorships": [
                        {"author": {"id": "https://openalex.org/A999", "display_name": "Not Kaiming He"}}
                    ],
                    "abstract_inverted_index": {"Unrelated": [0], "work": [1]},
                },
                {
                    "id": "https://openalex.org/W-name-only",
                    "title": "Ambiguous Name Match",
                    "publication_date": "2024-01-02",
                    "primary_location": {"landing_page_url": "https://example.com/name-only"},
                    "authorships": [{"author": {"display_name": "Kaiming He"}}],
                    "abstract_inverted_index": {"Ablation": [0], "method": [1]},
                },
            ]
        }

    expanded = expand_expert_corpus_with_openalex_papers(
        seed,
        profiles=profiles,
        fetch_json=fake_fetch_json,
        max_papers_per_lens=2,
    )
    publication_docs = [
        doc for doc in expanded["expert_corpus_documents"] if doc["document_type"] == "publication"
    ]

    assert all(doc["source_url"] != "https://example.com/wrong" for doc in publication_docs)
    assert len(publication_docs) == 1
    assert publication_docs[0]["source_url"] == "https://example.com/name-only"
    assert publication_docs[0]["metadata"]["author_identity_status"] == "unverified_name_only"
    assert publication_docs[0]["method_evidence_eligible"] is False
    assert publication_docs[0]["confidence"] is None
    assert any(item["status"] == "rejected_author_mismatch" for item in expanded["failures"])
