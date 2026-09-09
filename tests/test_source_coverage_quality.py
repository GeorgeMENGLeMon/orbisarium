from __future__ import annotations

import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

import yaml

from getinfo.collectors.source_coverage import (
    _collect_openalex_author_items,
    _collect_page_item,
    _collect_hn_items,
    _extract_opportunity_metadata,
    _github_repository_raw,
)
from getinfo.intelligence.exploration_loop import _materialize_discovered_source
from getinfo.storage.sqlite_capsule import init_sqlite


def test_opportunity_metadata_rejects_executive_appointment_keyword_collision() -> None:
    item = {
        "title": "Tino Cuellar joins Anthropic as Chief Global Affairs Officer",
        "summary": (
            "The former judge and Stanford Law professor joins Anthropic in a global policy role. "
            "He previously organized free university classes on artificial intelligence."
        ),
        "raw": {},
    }

    assert _extract_opportunity_metadata("official_blog", item) is None


def test_opportunity_metadata_keeps_concrete_role_with_applicant_action() -> None:
    item = {
        "title": "Research Engineer, Agent Systems",
        "summary": (
            "Apply now for this open research engineering position. Applications are reviewed "
            "on a rolling basis while the role remains open."
        ),
        "raw": {},
    }

    metadata = _extract_opportunity_metadata("jobs_page", item)

    assert metadata is not None
    assert metadata["is_opportunity"] is True
    assert metadata["action_required"] is True


def test_opportunity_metadata_rejects_informational_pages_with_incidental_keywords() -> None:
    cases = [
        (
            "research_page",
            {
                "title": "Stanford CS 224N",
                "summary": "University course notes for students, assignments, and free archived lectures.",
                "raw": {},
            },
        ),
        (
            "developer_platform",
            {
                "title": "OpenAI Agents SDK",
                "summary": "Documentation for agent roles, tools, and open source examples.",
                "raw": {},
            },
        ),
        (
            "official_blog",
            {
                "title": "How a tax advisory firm builds AI capabilities",
                "summary": "A customer story about standardized processes and university partnerships.",
                "raw": {"excerpt": "The firm offers free workshops to existing clients."},
            },
        ),
    ]

    for source_type, item in cases:
        assert _extract_opportunity_metadata(source_type, item) is None


def test_opportunity_metadata_keeps_specific_discovery_entrance_without_apply_copy() -> None:
    metadata = _extract_opportunity_metadata(
        "developer_events",
        {
            "title": "AI Competitions and Hackathons",
            "summary": "Browse current machine learning competitions and prizes.",
            "raw": {},
        },
    )

    assert metadata is not None
    assert metadata["is_opportunity"] is True
    assert metadata["action_type"] == "competition_or_challenge"


def test_hn_collection_keeps_only_recent_relevant_discussed_stories(monkeypatch) -> None:
    observed: dict[str, str] = {}

    def fake_fetch_json(url: str) -> dict[str, object]:
        observed["url"] = url
        return {
            "hits": [
                {
                    "objectID": "recent-ai",
                    "title": "A new benchmark for long-running AI agents",
                    "url": "https://example.com/agent-benchmark",
                    "created_at": "2026-08-09T12:00:00Z",
                    "created_at_i": 1786276800,
                    "points": 42,
                    "num_comments": 18,
                },
                {
                    "objectID": "old-ai",
                    "title": "An old machine learning launch",
                    "url": "https://example.com/old-ml",
                    "created_at": "2025-01-07T12:00:00Z",
                    "created_at_i": 1736251200,
                    "points": 300,
                    "num_comments": 90,
                },
                {
                    "objectID": "recent-irrelevant",
                    "title": "How I financed my book tour",
                    "url": "https://example.com/book-tour",
                    "created_at": "2026-08-09T13:00:00Z",
                    "created_at_i": 1786280400,
                    "points": 120,
                    "num_comments": 44,
                },
                {
                    "objectID": "recent-unengaged",
                    "title": "Tiny LLM wrapper announcement",
                    "url": "https://example.com/tiny-wrapper",
                    "created_at": "2026-08-09T14:00:00Z",
                    "created_at_i": 1786284000,
                    "points": 1,
                    "num_comments": 0,
                },
            ]
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_json", fake_fetch_json)

    items = _collect_hn_items(
        {
            "query": "AI agent",
            "lookback_days": 14,
            "min_points": 5,
            "min_comments": 2,
            "required_keywords": ["ai", "agent", "llm", "machine learning"],
        },
        max_results=3,
        now=datetime(2026, 8, 10, tzinfo=UTC),
    )

    assert [item["title"] for item in items] == ["A new benchmark for long-running AI agents"]
    assert items[0]["discussion_url"] == "https://news.ycombinator.com/item?id=recent-ai"
    assert items[0]["raw"]["discussion_url"] == "https://news.ycombinator.com/item?id=recent-ai"
    parsed = urllib.parse.urlparse(observed["url"])
    assert parsed.path.endswith("/search_by_date")
    params = urllib.parse.parse_qs(parsed.query)
    assert params["hitsPerPage"] == ["15"]
    assert params["numericFilters"][0].startswith("created_at_i>=")


def test_mit_csail_uses_current_html_entry_discovery_not_stale_rss() -> None:
    project_root = Path(__file__).resolve().parents[1]
    registry = yaml.safe_load((project_root / "config" / "sources-registry.yaml").read_text())
    universe = yaml.safe_load((project_root / "config" / "source-universe.yaml").read_text())

    registry_source = next(source for source in registry["sources"] if source["id"] == "src_mit_csail_news")
    family_source = next(
        source
        for domain in universe["domains"]
        for family in domain["families"]
        if family["id"] == "ai_lab_research_programs"
        for source in family["seed_sources"]
        if source["id"] == "src_mit_csail_news"
    )

    assert "feed_url" not in registry_source
    assert "feed_url" not in family_source
    assert registry_source["entry_discovery_required"] is True
    assert "/news/" in registry_source["entry_include"]


def test_anthropic_careers_registry_expands_officially_linked_job_board_roles() -> None:
    project_root = Path(__file__).resolve().parents[1]
    registry = yaml.safe_load((project_root / "config" / "sources-registry.yaml").read_text())
    source = next(source for source in registry["sources"] if source["id"] == "src_anthropic_careers")

    assert source["url"] == "https://www.anthropic.com/careers/jobs"
    assert source["entry_discovery_required"] is True
    assert source["entry_allowed_hosts"] == ["job-boards.greenhouse.io"]
    assert source["entry_include"] == ["/anthropic/jobs/"]
    assert "sitemap_url" not in source


def test_openalex_author_watch_uses_verified_author_filter(monkeypatch) -> None:
    observed: dict[str, str] = {}

    def fake_fetch_json(url: str) -> dict[str, object]:
        observed["url"] = url
        return {
            "results": [
                {
                    "id": "https://openalex.org/W1",
                    "title": "A current representation learning paper",
                    "publication_date": "2026-08-01",
                    "authorships": [
                        {
                            "author": {
                                "id": "https://openalex.org/A5100700361",
                                "display_name": "Kaiming He",
                            }
                        }
                    ],
                    "primary_location": {
                        "landing_page_url": "https://example.org/paper",
                        "pdf_url": "https://example.org/paper.pdf",
                    },
                    "abstract_inverted_index": {
                        "A": [0],
                        "testable": [1],
                        "method": [2],
                    },
                },
                {
                    "id": "https://openalex.org/W2",
                    "title": "Wrong author collision",
                    "publication_date": "2026-08-02",
                    "authorships": [
                        {
                            "author": {
                                "id": "https://openalex.org/A999",
                                "display_name": "Kaiming He",
                            }
                        }
                    ],
                    "primary_location": {"landing_page_url": "https://example.org/wrong"},
                },
            ]
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_json", fake_fetch_json)

    items = _collect_openalex_author_items(
        {
            "openalex_author_id": "https://openalex.org/A5100700361",
            "author_name": "Kaiming He",
        },
        max_results=5,
    )

    parsed = urllib.parse.urlparse(observed["url"])
    params = urllib.parse.parse_qs(parsed.query)
    assert parsed.netloc == "api.openalex.org"
    assert params["filter"] == ["author.id:A5100700361"]
    assert [item["title"] for item in items] == ["A current representation learning paper"]
    assert items[0]["url"] == "https://example.org/paper"
    assert items[0]["summary"] == "A testable method"
    assert items[0]["entry_kind"] == "paper_entry"


def test_page_source_can_keep_canonical_url_while_using_accessible_transport(
    tmp_path: Path,
    monkeypatch,
) -> None:
    observed: dict[str, str] = {}

    def fake_collect_page(url: str, **_kwargs) -> dict[str, object]:
        observed["url"] = url
        return {
            "title": "ChatGPT release notes",
            "url": url,
            "summary": "Current official release notes content.",
            "excerpt": "Current official release notes content.",
            "published_at": "",
            "html_path": None,
            "image_path": None,
            "fetch_method": "urllib",
            "status_code": 200,
            "error": "",
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.collect_page", fake_collect_page)

    canonical = "https://help.openai.com/en/articles/6825453-chatgpt-release-notes"
    transport = canonical + ".json"
    items = _collect_page_item(
        {"id": "src_openai_release_notes", "name": "OpenAI release notes", "url": canonical},
        {"url": canonical, "fetch_url": transport},
        artifact_dir=tmp_path,
        max_results=2,
    )

    assert observed["url"] == transport
    assert items[0]["url"] == canonical
    assert items[0]["raw"]["capture_transport_url"] == transport


def test_high_value_person_sources_register_working_public_transports() -> None:
    project_root = Path(__file__).resolve().parents[1]
    registry = yaml.safe_load((project_root / "config" / "sources-registry.yaml").read_text())
    universe = yaml.safe_load((project_root / "config" / "source-universe.yaml").read_text())
    by_id = {source["id"]: source for source in registry["sources"]}
    family_source = next(
        source
        for domain in universe["domains"]
        for family in domain["families"]
        for source in family.get("seed_sources", [])
        if source["id"] == "src_karpathy_github"
    )

    assert by_id["src_openai_release_notes"]["fetch_url"].endswith(".json")
    assert by_id["src_lecun_homepage"]["url"] == "http://yann.lecun.com/"
    assert by_id["src_kaiming_he_papers"]["openalex_author_id"] == (
        "https://openalex.org/A5100700361"
    )
    assert by_id["src_kaiming_he_papers"]["author_name"] == "Kaiming He"
    assert by_id["src_karpathy_github"]["feed_url"] == "https://github.com/karpathy.atom"
    assert family_source["type"] == "github_profile"
    assert family_source["feed_url"] == "https://github.com/karpathy.atom"


def test_github_discussion_seed_falls_back_to_repository_snapshot() -> None:
    prepared = _github_repository_raw(
        {"id": "src_agents", "url": None},
        {
            "url": "https://github.com/openai/openai-agents-python",
            "type": "github_discussions",
        },
    )

    assert prepared["watch_repos"] == ["openai/openai-agents-python"]
    assert prepared["capture_repo_snapshot"] is True


def test_discovered_sources_keep_canonical_url_and_do_not_collapse_by_host(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "discovery.sqlite")
    import sqlite3

    with sqlite3.connect(database) as connection:
        task = {
            "id": "task_discovery",
            "task_type": "source_universe_gap_expansion",
            "topic_id": "topic_ai_tools_runtime",
            "task_json": "{}",
        }
        first_id = _materialize_discovered_source(
            connection,
            task=task,
            result={
                "url": "https://doi.org/10.1000/first",
                "title": "First paper",
                "source_type": "paper_index",
                "provider": "openalex",
            },
            normalized_id="norm_first",
        )
        second_id = _materialize_discovered_source(
            connection,
            task=task,
            result={
                "url": "https://doi.org/10.1000/second",
                "title": "Second paper",
                "source_type": "paper_index",
                "provider": "openalex",
            },
            normalized_id="norm_second",
        )
        rows = connection.execute(
            "SELECT id, raw_json FROM sources ORDER BY id"
        ).fetchall()

    assert first_id != second_id
    assert len(rows) == 2
    urls = {yaml.safe_load(row[1])["url"] for row in rows}
    assert urls == {
        "https://doi.org/10.1000/first",
        "https://doi.org/10.1000/second",
    }
