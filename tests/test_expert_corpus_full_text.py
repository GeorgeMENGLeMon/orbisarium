from __future__ import annotations

from pathlib import Path

from getinfo.collectors import official_sources
from getinfo.intelligence.expert_corpus import collect_expert_corpus_documents


def test_body_extractor_prefers_article_content_and_removes_page_chrome() -> None:
    extractor = getattr(official_sources, "_extract_body_text", None)
    assert callable(extractor), "full-body source extraction is required"

    html = """
    <html><body>
      <nav>Home Pricing Sign in</nav>
      <article>
        <h1>Agent System Overview</h1>
        <p>Agents interleave planning, memory, and tool use.</p>
        <p>Common limitations include long-horizon planning failures.</p>
      </article>
      <script>window.secretNoise = 'ignore me';</script>
      <footer>Copyright and newsletter navigation</footer>
    </body></html>
    """

    text = extractor(html)

    assert "Agent System Overview" in text
    assert "Agents interleave planning, memory, and tool use." in text
    assert "Common limitations include long-horizon planning failures." in text
    assert "Home Pricing Sign in" not in text
    assert "secretNoise" not in text
    assert "Copyright and newsletter navigation" not in text


def test_body_extractor_ignores_void_tags_inside_navigation_without_losing_article() -> None:
    extractor = getattr(official_sources, "_extract_body_text", None)
    assert callable(extractor), "full-body source extraction is required"

    html = """
    <html><body>
      <nav><img src="logo.png">Home <input type="search"></nav>
      <article>
        <h1>Agent Evidence</h1>
        <p>The article must remain visible after ignored navigation chrome.</p>
      </article>
    </body></html>
    """

    text = extractor(html)

    assert "Agent Evidence" in text
    assert "The article must remain visible" in text
    assert "Home" not in text


def test_body_extractor_omits_hidden_and_semantic_chrome_from_legacy_body() -> None:
    extractor = getattr(official_sources, "_extract_body_text", None)
    assert callable(extractor), "full-body source extraction is required"

    html = """
    <html><body>
      <div role="navigation"><div>Global menu</div></div>
      <section hidden>Hidden limitation: this method does not work.</section>
      <template>Template limitation: this method fails.</template>
      <h1>Readable Research Note</h1>
      <p>Search and learning remain the visible primary-source argument.</p>
      <div id="footer"><div>Footer newsletter and legal links</div></div>
    </body></html>
    """

    text = extractor(html)

    assert "Readable Research Note" in text
    assert "Search and learning remain" in text
    assert "Global menu" not in text
    assert "Hidden limitation" not in text
    assert "Template limitation" not in text
    assert "Footer newsletter" not in text


def test_body_extractor_handles_legacy_break_separated_primary_page() -> None:
    extractor = getattr(official_sources, "_extract_body_text", None)
    assert callable(extractor), "full-body source extraction is required"

    html = """
    <html><body>
      <h2>Rich Sutton</h2><br>
      The biggest lesson from AI research is that general methods leverage computation.<br><br>
      Search and learning are the two most important classes of techniques.<br><br>
      Building in human knowledge does not work in the long run.
    </body></html>
    """

    text = extractor(html)

    assert "The biggest lesson from AI research" in text
    assert "Search and learning are the two most important classes" in text
    assert "does not work in the long run" in text


def test_expert_corpus_uses_full_body_for_exact_contrasting_evidence(tmp_path: Path) -> None:
    profile = {
        "id": "agent_system_survey_lens",
        "display_name": "Agent System Survey Lens",
        "source_person_id": "person_lilian_weng",
        "research_school": "agent systems, planning, memory, and tool use",
        "method_priors": ["map components before comparing systems"],
        "long_horizon_questions": ["What is the taxonomy of this signal?"],
        "required_output_focus": ["system taxonomy"],
        "transfer_patterns": ["signal_to_survey_note"],
        "evidence_ids": ["src_lilian_weng_blog"],
        "source_evidence_policy": {
            "src_lilian_weng_blog": {
                "roles": ["method", "contrasting"],
                "confidence": 0.84,
            }
        },
        "task_rubric": {"primary": "map the agent system"},
    }
    sources = {
        "src_lilian_weng_blog": {
            "id": "src_lilian_weng_blog",
            "name": "LLM Powered Autonomous Agents",
            "type": "personal_blog",
            "url": "https://example.com/agent",
            "source_role": "person_owned_analysis_source",
            "fact_status": "person_owned_analysis_source",
        }
    }
    exact_limit = (
        "Common limitations include finite context length and challenges in long-term planning."
    )

    result = collect_expert_corpus_documents(
        profiles=[profile],
        sources_by_id=sources,
        artifact_dir=tmp_path,
        max_sources=1,
        fetch_page=lambda *_args, **_kwargs: {
            "url": "https://example.com/agent",
            "title": "LLM Powered Autonomous Agents",
            "summary": "A taxonomy of agent systems.",
            "excerpt": "Planning, memory, and tool use are core components.",
            "body_text": (
                "Agents combine planning, memory, and tool use.\n\n" + exact_limit
            ),
            "published_at": "2023-06-23",
            "image_path": None,
            "html_path": str(tmp_path / "agent.html"),
            "fetch_method": "test",
            "status_code": 200,
            "error": None,
        },
    )

    collected = [
        document
        for document in result["expert_corpus_documents"]
        if document.get("corpus_role") == "collected_public_work"
    ]
    method = next(document for document in collected if not document["negative_evidence"])
    contrast = next(document for document in collected if document["negative_evidence"])

    assert exact_limit in method["text"]
    assert contrast["text"] == exact_limit
    assert contrast["provenance"]["contrast_extract"] == "exact_fetched_text"


def test_expert_corpus_rejects_failed_http_body_as_evidence(tmp_path: Path) -> None:
    profile = {
        "id": "agent_system_survey_lens",
        "display_name": "Agent System Survey Lens",
        "source_person_id": "person_lilian_weng",
        "research_school": "agent systems",
        "method_priors": ["map components"],
        "long_horizon_questions": ["What fails?"],
        "required_output_focus": ["taxonomy"],
        "transfer_patterns": ["signal_to_survey_note"],
        "evidence_ids": ["src_lilian_weng_blog"],
        "source_evidence_policy": {
            "src_lilian_weng_blog": {
                "roles": ["method", "contrasting"],
                "confidence": 0.84,
            }
        },
        "task_rubric": {"primary": "map the agent system"},
    }
    sources = {
        "src_lilian_weng_blog": {
            "id": "src_lilian_weng_blog",
            "name": "Missing page",
            "type": "personal_blog",
            "url": "https://example.com/missing",
            "source_role": "person_owned_analysis_source",
            "fact_status": "person_owned_analysis_source",
        }
    }

    result = collect_expert_corpus_documents(
        profiles=[profile],
        sources_by_id=sources,
        artifact_dir=tmp_path,
        max_sources=1,
        fetch_page=lambda *_args, **_kwargs: {
            "url": "https://example.com/missing",
            "title": "Not Found",
            "summary": "The requested page does not exist.",
            "excerpt": "The requested page does not exist.",
            "body_text": "The requested page does not exist and this method fails.",
            "published_at": None,
            "image_path": None,
            "html_path": str(tmp_path / "404.html"),
            "fetch_method": "test",
            "status_code": 404,
            "error": "HTTP Error 404: Not Found",
        },
    )

    collected = [
        document
        for document in result["expert_corpus_documents"]
        if document.get("corpus_role") == "collected_public_work"
    ]
    failure = next(item for item in result["failures"] if item.get("source_url"))

    assert collected == []
    assert result["fetched_document_count"] == 0
    assert failure["status"] == "failed_http_status"
    assert failure["status_code"] == 404
