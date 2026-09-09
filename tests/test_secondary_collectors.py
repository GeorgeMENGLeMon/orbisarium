from __future__ import annotations

import base64
import json
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

from getinfo.collectors.common import ensure_runtime_source, upsert_entity, upsert_entity_alias
from getinfo.collectors.market_data import collect_market_data
from getinfo.collectors.papers import _openalex_url, collect_paper_sources
from getinfo.collectors.personal_feeds import collect_personal_feed_sources
from getinfo.collectors.people_graph_collector import collect_people_graph
from getinfo.collectors.private_browser_feeds import collect_private_browser_feeds
from getinfo.collectors.source_coverage import collect_source_coverage
from getinfo.collectors.x_sources import _parse_fx_timeline_payload, collect_x_sources
from getinfo.intelligence.document_grounding import ensure_source_documents
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.storage.sync_registry import sync_people, sync_sources


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "collectors.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    sync_sources(conn, "config/sources-registry.yaml")
    sync_people(conn, "config/people-registry.yaml")
    return conn


def test_openalex_request_url_can_use_key_without_changing_public_url() -> None:
    public_url = _openalex_url("cat:cs.AI", max_results=5)
    request_url = _openalex_url(
        "cat:cs.AI",
        max_results=5,
        api_key="secret-openalex-key",
    )

    assert "api_key=" not in public_url
    assert "secret-openalex-key" in request_url
    assert request_url.startswith(public_url + "&")


def _seed_external_personal_feed_db(db_path: Path) -> None:
    init_sqlite(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO personal_feed_items
              (id, snapshot_id, source_id, item_url, title, author_name, excerpt, collected_at,
               item_status, judgment, privacy_level, publishable, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                "pfi_test_private",
                "snap_private",
                "src_zhihu_collection_747285069",
                "https://www.zhihu.com/question/1/answer/2",
                "Private feed item",
                "陈天奇",
                "Interesting MLSys answer",
                "2026-06-04T00:00:00Z",
                "valuable",
                '{"value_score": 44, "tags": ["mlsys"]}',
                "private_personalized",
                '{"author_url":"https://www.zhihu.com/people/chen-tianqi"}',
            ),
        )
        conn.execute(
            """
            INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "raw_private_1",
                "src_zhihu_collection_747285069",
                "https://www.zhihu.com/question/1/answer/2",
                "Private feed item",
                "2026-06-04T00:00:00Z",
                '{"collector":"zhihu_detail_collect"}',
                '{"platform":"zhihu","text_length":1600}',
            ),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "norm_private_1",
                "raw_private_1",
                "https://www.zhihu.com/question/1/answer/2",
                "zhihu-private-1",
                '{"title":"Private feed item","summary":"Long MLSys answer","content_excerpt":"Long enough private text","text_length":1600,"privacy_level":"private_personalized","commentary_source":false,"topic_ids":["topic_research_workflow"]}',
            ),
        )
        conn.execute(
            """
            INSERT INTO artifacts
              (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
               size_bytes, created_at, raw_json)
            VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "art_private_md",
                "raw_private_1",
                "zhihu_detail_markdown",
                str(db_path.parent / "content.md"),
                "abc123",
                "text/markdown",
                128,
                "2026-06-04T00:00:00Z",
                '{"fetch_method":"safari_ax"}',
            ),
        )
        conn.execute(
            """
            INSERT INTO personal_feed_item_details
              (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id,
               normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id,
               text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
            VALUES (?, 'fetched', 'safari_ax', ?, ?, ?, ?, NULL, NULL, 1600, 0, 1, ?, NULL, ?)
            """,
            (
                "pfi_test_private",
                "https://www.zhihu.com/question/1/answer/2",
                "raw_private_1",
                "norm_private_1",
                "art_private_md",
                "2026-06-04T00:00:00Z",
                '{"platform":"zhihu","text_length":1600}',
            ),
        )
        conn.commit()


def test_collect_x_sources_creates_events_and_mentions_edges(tmp_path: Path, monkeypatch) -> None:
    rss = """
    <rss><channel>
      <item>
        <title>Agents and evaluation loops with @simonw</title>
        <link>https://x.com/karpathy/status/123</link>
        <description><![CDATA[Long-running agents and tooling notes for @simonw]]></description>
        <pubDate>Wed, 04 Jun 2026 10:00:00 GMT</pubDate>
        <guid>123</guid>
      </item>
    </channel></rss>
    """
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: ET.fromstring(rss),
    )
    with _conn(tmp_path) as conn:
        result = collect_x_sources(conn, artifact_dir=tmp_path / "artifacts")
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]
        edge_count = conn.execute("SELECT COUNT(*) FROM person_edges WHERE edge_type = 'mentions'").fetchone()[0]
    assert result["status"] == "pass"
    assert raw_count >= 1
    assert edge_count >= 1


def test_collect_x_sources_prefers_substantive_posts_over_trivial_latest_replies(
    tmp_path: Path,
    monkeypatch,
) -> None:
    rss = """
    <rss><channel>
      <item>
        <title>@alice wow, nice!</title>
        <link>https://x.com/karpathy/status/104</link>
        <description>@alice wow, nice!</description>
        <pubDate>Sun, 09 Aug 2026 12:04:00 GMT</pubDate>
        <guid>104</guid>
      </item>
      <item>
        <title>@bob great work</title>
        <link>https://x.com/karpathy/status/103</link>
        <description>@bob great work</description>
        <pubDate>Sun, 09 Aug 2026 12:03:00 GMT</pubDate>
        <guid>103</guid>
      </item>
      <item>
        <title>A new agent benchmark with code and traces</title>
        <link>https://x.com/karpathy/status/102</link>
        <description>We release a long-running agent benchmark, public traces, and code at https://github.com/example/agent-bench.</description>
        <pubDate>Sun, 09 Aug 2026 12:02:00 GMT</pubDate>
        <guid>102</guid>
      </item>
      <item>
        <title>@researcher The baseline comparison changes the result</title>
        <link>https://x.com/karpathy/status/101</link>
        <description>@researcher The paper and baseline comparison are documented in https://arxiv.org/abs/2608.00001.</description>
        <pubDate>Sun, 09 Aug 2026 12:01:00 GMT</pubDate>
        <guid>101</guid>
      </item>
    </channel></rss>
    """
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: ET.fromstring(rss),
    )

    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_signal_selection_test",
            name="Karpathy X signal selection test",
            source_type="x_signal_selection_test",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_andrej_karpathy",
            raw={"handle": "karpathy"},
        )
        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("x_signal_selection_test",),
            limit_per_source=2,
        )
        urls = {
            row[0]
            for row in conn.execute(
                "SELECT url FROM raw_events WHERE source_id = 'src_x_signal_selection_test'"
            ).fetchall()
        }

    assert result["status"] == "pass"
    assert urls == {
        "https://x.com/karpathy/status/101",
        "https://x.com/karpathy/status/102",
    }


def test_collect_x_sources_writes_markdown_artifacts_for_grounding(tmp_path: Path, monkeypatch) -> None:
    rss = """
    <rss><channel>
      <item>
        <title>Agents and evaluation loops with @simonw</title>
        <link>https://x.com/karpathy/status/123</link>
        <description><![CDATA[Long-running agents and tooling notes for @simonw with enough text to become grounding material.]]></description>
        <pubDate>Wed, 04 Jun 2026 10:00:00 GMT</pubDate>
        <guid>123</guid>
      </item>
    </channel></rss>
    """
    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_xml", lambda url: ET.fromstring(rss))
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_grounding_test",
            name="X grounding test",
            source_type="x_grounding_test",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            raw={"handle": "karpathy"},
        )
        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("x_grounding_test",),
            source_ids=("src_x_grounding_test",),
            limit_per_source=1,
        )
        grounding = ensure_source_documents(conn, run_id="x_grounding_test", artifact_dir=tmp_path / "artifacts")
        artifact_count = conn.execute(
            "SELECT COUNT(*) FROM artifacts WHERE artifact_type='source_markdown' AND media_type='text/markdown'"
        ).fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]
        document_row = conn.execute(
            """
            SELECT re.source_id, sd.raw_json
            FROM source_documents sd
            JOIN raw_events re ON re.id=sd.raw_event_id
            WHERE re.source_id = 'src_x_grounding_test'
            """
        ).fetchone()

    assert result["status"] == "pass"
    assert artifact_count >= 1
    assert grounding["chunk_count"] >= 1
    assert chunk_count >= 1
    document_raw = json.loads(document_row["raw_json"])
    assert document_raw["source_id"] == document_row["source_id"]
    assert document_raw["observed_at"] == "2026-06-04T10:00:00Z"


def test_collect_x_sources_falls_back_to_fxembed_and_discovers_candidate_handle(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_xml", lambda url: (_ for _ in ()).throw(RuntimeError("rss down")))
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_json",
        lambda url, **kwargs: {
            "tweet": {
                "id": "456",
                "text": "Long-running agent notes with @new_handle and visible artifacts.",
                "url": "https://x.com/simonw/status/456",
                "created_at": "2026-06-04T10:00:00Z",
            },
            "author": {"screen_name": "simonw"},
        },
    )
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_test_fx",
            name="Simon Willison X",
            source_type="personal_x",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_simon_willison",
            raw={"handle": "simonw", "known_post_urls": ["https://x.com/simonw/status/456"]},
        )
        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("personal_x",),
            source_ids=("src_x_test_fx",),
        )
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events WHERE source_id = 'src_x_test_fx'").fetchone()[0]
        candidate_handle_count = conn.execute(
            "SELECT COUNT(*) FROM entity_channels WHERE platform = 'x' AND handle = 'new_handle'"
        ).fetchone()[0]
    assert result["status"] == "pass"
    assert raw_count >= 1
    assert candidate_handle_count == 1
    assert any("fxembed" in source.get("modes", []) for source in result["sources"])


def test_collect_x_sources_persists_reply_authors_urls_and_text_as_evidence(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("rss down")),
    )

    def fake_fetch_json(url: str, **kwargs: object) -> dict[str, object]:
        if "/2/profile/" in url:
            return {"results": []}
        return {
            "tweet": {
                "id": "456",
                "text": "A long-running agent experiment with a public artifact.",
                "url": "https://x.com/simonw/status/456",
                "created_at": "2026-06-04T10:00:00Z",
                "author": {"screen_name": "simonw", "name": "Simon Willison"},
                "replies": [
                    {
                        "id": "789",
                        "text": "The trace and baseline are available in https://github.com/example/repro",
                        "url": "https://x.com/researcher/status/789",
                        "created_at": "2026-06-04T11:00:00Z",
                        "author": {"screen_name": "researcher", "name": "Researcher Name"},
                        "likes": 42,
                    }
                ],
            }
        }

    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_json", fake_fetch_json)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_reply_test",
            name="Simon Willison X replies",
            source_type="personal_x",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_simon_willison",
            raw={"handle": "simonw", "known_post_urls": ["https://x.com/simonw/status/456"]},
        )

        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("personal_x",),
            source_ids=("src_x_reply_test",),
            limit_per_source=1,
        )
        reply = conn.execute(
            """
            SELECT interaction_type, external_id, canonical_url, author_name,
                   author_handle, author_url, text, value_score
            FROM source_interactions
            WHERE external_id = '789'
            """
        ).fetchone()
        candidate = conn.execute(
            "SELECT entity_id FROM entity_channels WHERE platform = 'x' AND handle = 'researcher'"
        ).fetchone()

    assert result["status"] == "pass"
    assert result["interaction_count"] == 1
    assert reply is not None
    assert reply["interaction_type"] == "reply"
    assert reply["canonical_url"] == "https://x.com/researcher/status/789"
    assert reply["author_name"] == "Researcher Name"
    assert reply["author_handle"] == "researcher"
    assert reply["author_url"] == "https://x.com/researcher"
    assert "github.com/example/repro" in reply["text"]
    assert reply["value_score"] >= 40
    assert candidate is not None


def test_collect_x_sources_hydrates_high_value_conversation_replies_from_fx_v2(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("rss down")),
    )
    requested_urls: list[str] = []

    def fake_fetch_json(url: str, **kwargs: object) -> dict[str, object]:
        requested_urls.append(url)
        if "/2/profile/" in url:
            return {
                "results": [
                    {
                        "id": "456",
                        "text": "A long-running agent experiment with a public artifact.",
                        "url": "https://x.com/simonw/status/456",
                        "created_at": "2026-06-04T10:00:00Z",
                        "author": {"screen_name": "simonw", "name": "Simon Willison"},
                        "replies": 2,
                    }
                ]
            }
        if "/2/conversation/456" in url:
            return {
                "status": {"id": "456"},
                "replies": [
                    {
                        "id": "789",
                        "text": "The trace and baseline are available in https://github.com/example/repro",
                        "url": "https://x.com/researcher/status/789",
                        "created_at": "2026-06-04T11:00:00Z",
                        "replying_to": {"status": "456", "screen_name": "simonw"},
                        "author": {"screen_name": "researcher", "name": "Researcher Name"},
                        "likes": 42,
                    },
                    {
                        "id": "790",
                        "text": "nice",
                        "url": "https://x.com/noise/status/790",
                        "created_at": "2026-06-04T11:01:00Z",
                        "replying_to": {"status": "456", "screen_name": "simonw"},
                        "author": {"screen_name": "noise", "name": "Noise"},
                    },
                ],
                "thread": [],
            }
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_json", fake_fetch_json)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_conversation_test",
            name="Simon Willison X conversation",
            source_type="personal_x",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_simon_willison",
            raw={"handle": "simonw"},
        )

        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("personal_x",),
            source_ids=("src_x_conversation_test",),
            limit_per_source=1,
        )
        replies = conn.execute(
            """
            SELECT external_id, author_handle, text
            FROM source_interactions
            ORDER BY external_id
            """
        ).fetchall()

    assert result["status"] == "pass"
    assert any("/2/conversation/456" in url for url in requested_urls)
    assert [row["external_id"] for row in replies] == ["789"]
    assert replies[0]["author_handle"] == "researcher"
    assert "github.com/example/repro" in replies[0]["text"]


def test_collect_x_sources_hydrates_conversation_when_reply_count_is_nested(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("rss down")),
    )
    requested_urls: list[str] = []

    def fake_fetch_json(url: str, **kwargs: object) -> dict[str, object]:
        requested_urls.append(url)
        if "/2/profile/" in url:
            return {
                "results": [
                    {
                        "id": "nested-456",
                        "text": "A research artifact with a substantive discussion.",
                        "url": "https://x.com/simonw/status/456",
                        "created_at": "2026-06-04T10:00:00Z",
                        "author": {"screen_name": "simonw", "name": "Simon Willison"},
                        "replies": {"count": 3},
                    }
                ]
            }
        if "/2/conversation/456" in url:
            return {
                "replies": [
                    {
                        "id": "nested-789",
                        "text": "The benchmark details are in https://github.com/example/repro",
                        "url": "https://x.com/researcher/status/789",
                        "replying_to": {"status": "456"},
                        "author": {"screen_name": "researcher", "name": "Researcher"},
                        "likes": 20,
                    }
                ]
            }
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_json", fake_fetch_json)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_nested_reply_count",
            name="Nested reply count X source",
            source_type="personal_x",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            raw={"handle": "simonw"},
        )
        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("personal_x",),
            source_ids=("src_x_nested_reply_count",),
            limit_per_source=1,
        )

    assert result["interaction_count"] == 1
    assert any("/2/conversation/456" in url for url in requested_urls)


def test_collect_x_sources_uses_fx_timeline_and_filters_other_authors(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("rss down")),
    )

    def fake_fetch_json(url: str, **kwargs: object) -> dict[str, object]:
        assert "/2/profile/karpathy/statuses" in url
        assert "with_replies=1" in url
        return {
            "code": 200,
            "results": [
                {
                    "id": "retweet-1",
                    "url": "https://x.com/other/status/1",
                    "text": "A post merely present because Karpathy reposted it.",
                    "created_at": "Sun, 12 Jul 2026 10:00:00 GMT",
                    "author": {"screen_name": "other"},
                },
                {
                    "id": "karpathy-2",
                    "url": "https://x.com/karpathy/status/2",
                    "text": "A newly authored Karpathy post.",
                    "created_at": "Sat, 11 Jul 2026 10:00:00 GMT",
                    "author": {"screen_name": "karpathy"},
                },
            ],
        }

    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_json", fake_fetch_json)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_timeline_test",
            name="Karpathy X timeline test",
            source_type="x_timeline_test",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_andrej_karpathy",
            raw={"handle": "karpathy"},
        )
        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("x_timeline_test",),
            limit_per_source=5,
        )
        urls = {
            row[0]
            for row in conn.execute(
                "SELECT url FROM raw_events WHERE source_id = 'src_x_timeline_test'"
            ).fetchall()
        }

    assert result["status"] == "pass"
    assert urls == {"https://x.com/karpathy/status/2"}
    assert any("fx_timeline" in source.get("modes", []) for source in result["sources"])


def test_parse_fx_timeline_orders_grouped_replies_by_real_timestamp() -> None:
    payload = {
        "results": [
            {
                "id": "older-root",
                "url": "https://x.com/karpathy/status/older-root",
                "text": "Older root post",
                "created_at": "Tue Jun 23 22:26:31 +0000 2026",
                "author": {"screen_name": "karpathy"},
            },
            {
                "id": "newer-reply",
                "url": "https://x.com/karpathy/status/newer-reply",
                "text": "@someone Newer reply",
                "created_at": "Wed Jun 24 02:01:39 +0000 2026",
                "replying_to": "someone",
                "author": {"screen_name": "karpathy"},
            },
        ]
    }

    parsed = _parse_fx_timeline_payload(payload, handle="karpathy", limit=2)

    assert [item["id"] for item in parsed] == ["newer-reply", "older-root"]


def test_collect_x_sources_preserves_full_note_tweet_in_grounding_artifact(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("rss down")),
    )
    full_text = "Beginning of note tweet. " + ("research context " * 40) + "END-OF-NOTE"

    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_json",
        lambda url, **kwargs: {
            "code": 200,
            "results": [
                {
                    "id": "long-note-1",
                    "url": "https://x.com/karpathy/status/long-note-1",
                    "text": full_text,
                    "created_at": "Sat, 11 Jul 2026 10:00:00 GMT",
                    "is_note_tweet": True,
                    "author": {"screen_name": "karpathy"},
                }
            ],
        },
    )
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_long_note_test",
            name="Karpathy X long note test",
            source_type="x_long_note_test",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_andrej_karpathy",
            raw={"handle": "karpathy"},
        )
        collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("x_long_note_test",),
            limit_per_source=1,
        )
        artifact_uri = conn.execute(
            """
            SELECT uri
            FROM artifacts
            WHERE artifact_type = 'source_markdown'
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()[0]
        normalized = json.loads(
            conn.execute(
                """
                SELECT ne.normalized_json
                FROM normalized_events ne
                JOIN raw_events re ON re.id = ne.raw_event_id
                WHERE re.source_id = 'src_x_long_note_test'
                """
            ).fetchone()[0]
        )

    markdown = Path(artifact_uri).read_text(encoding="utf-8")
    assert markdown.count("END-OF-NOTE") == 1
    assert normalized["content_text"].endswith("END-OF-NOTE")
    assert normalized["text_length"] == len(full_text)
    assert normalized["content_complete"] is True


def test_collect_x_sources_refreshes_live_timeline_even_when_cache_is_full(tmp_path: Path, monkeypatch) -> None:
    phase = {"value": "seed"}
    old_rss = """
    <rss><channel><item>
      <title>Old cached post</title>
      <link>https://x.com/karpathy/status/old</link>
      <description>Old cached content</description>
      <pubDate>Wed, 01 Jul 2026 10:00:00 GMT</pubDate>
      <guid>old</guid>
    </item></channel></rss>
    """

    def fake_fetch_xml(url: str) -> ET.Element:
        if phase["value"] == "seed":
            return ET.fromstring(old_rss)
        raise RuntimeError("rss temporarily down")

    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_xml", fake_fetch_xml)
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_json",
        lambda url, **kwargs: {
            "code": 200,
            "results": [
                {
                    "id": "new",
                    "url": "https://x.com/karpathy/status/new",
                    "text": "Fresh authored post from the live timeline.",
                    "created_at": "Sun, 12 Jul 2026 10:00:00 GMT",
                    "author": {"screen_name": "karpathy"},
                }
            ],
        },
    )
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_refresh_test",
            name="Karpathy X refresh test",
            source_type="x_refresh_test",
            platform="x",
            collector="x_sources",
            status="probation",
            tier=1,
            parent_person_id="person_andrej_karpathy",
            raw={"handle": "karpathy"},
        )
        collect_x_sources(
            conn,
            artifact_dir=tmp_path / "first",
            source_types=("x_refresh_test",),
            limit_per_source=1,
        )
        phase["value"] = "refresh"
        collect_x_sources(
            conn,
            artifact_dir=tmp_path / "second",
            source_types=("x_refresh_test",),
            limit_per_source=1,
        )
        urls = {
            row[0]
            for row in conn.execute(
                "SELECT url FROM raw_events WHERE source_id = 'src_x_refresh_test'"
            ).fetchall()
        }

    assert "https://x.com/karpathy/status/new" in urls


def test_collect_x_sources_limits_collection_to_explicit_source_ids(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def fake_fetch_xml(url: str) -> ET.Element:
        handle = "selected" if "/selected" in url else "omitted"
        return ET.fromstring(
            f"""
            <rss><channel><item>
              <title>{handle} research update</title>
              <link>https://x.com/{handle}/status/1</link>
              <description>{handle} posted a grounded research update.</description>
              <pubDate>Sun, 09 Aug 2026 10:00:00 GMT</pubDate>
              <guid>{handle}-1</guid>
            </item></channel></rss>
            """
        )

    monkeypatch.setattr("getinfo.collectors.x_sources.fetch_xml", fake_fetch_xml)

    with _conn(tmp_path) as conn:
        for source_id, handle in (
            ("src_x_selected", "selected"),
            ("src_x_omitted", "omitted"),
        ):
            ensure_runtime_source(
                conn,
                source_id=source_id,
                name=f"{handle} X",
                source_type="x_source_filter_test",
                platform="x",
                collector="x_sources",
                status="probation",
                tier=1,
                raw={"handle": handle},
            )

        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("x_source_filter_test",),
            source_ids=("src_x_selected",),
            limit_per_source=1,
        )
        collected_source_ids = {
            row[0] for row in conn.execute("SELECT DISTINCT source_id FROM raw_events")
        }

    assert result["source_count"] == 1
    assert collected_source_ids == {"src_x_selected"}


def test_collect_x_sources_reports_failed_when_all_selected_sources_fail(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("rss unavailable")),
    )
    monkeypatch.setattr(
        "getinfo.collectors.x_sources.fetch_json",
        lambda url, **kwargs: (_ for _ in ()).throw(RuntimeError("timeline unavailable")),
    )
    monkeypatch.setattr("getinfo.collectors.x_sources._brave_results", lambda raw, handle: [])

    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_x_all_failed",
            name="All failed X source",
            source_type="personal_x",
            platform="x",
            collector="x_sources",
            status="active",
            tier=1,
            raw={"handle": "all_failed"},
        )
        result = collect_x_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_ids=("src_x_all_failed",),
            limit_per_source=1,
        )

    assert result["status"] == "failed"
    assert result["event_count"] == 0
    assert result["failed_source_count"] == 1


def test_collect_paper_sources_creates_publications_and_candidate_people(tmp_path: Path, monkeypatch) -> None:
    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2606.00001v1</id>
        <updated>2026-06-03T10:00:00Z</updated>
        <published>2026-06-03T10:00:00Z</published>
        <title>Agent workflow benchmark with code and dataset</title>
        <summary>Research benchmark for agent workflow evaluation with dataset and code release.</summary>
        <author><name>Simon Willison</name></author>
        <author><name>New Researcher</name></author>
        <link href="http://arxiv.org/abs/2606.00001v1" rel="alternate" type="text/html"/>
        <link title="pdf" href="http://arxiv.org/pdf/2606.00001v1" rel="related" type="application/pdf"/>
      </entry>
    </feed>
    """
    monkeypatch.setattr(
        "getinfo.collectors.papers.fetch_xml",
        lambda url: ET.fromstring(atom),
    )
    with _conn(tmp_path) as conn:
        result = collect_paper_sources(conn, artifact_dir=tmp_path / "artifacts")
        publication_count = conn.execute("SELECT COUNT(*) FROM publications").fetchone()[0]
        publication_raw = json.loads(
            conn.execute(
                "SELECT raw_json FROM publications ORDER BY id LIMIT 1"
            ).fetchone()[0]
        )
        candidate_people = conn.execute(
            "SELECT COUNT(*) FROM entities WHERE entity_type = 'person' AND display_name = 'New Researcher'"
        ).fetchone()[0]
        authored_edges = conn.execute(
            "SELECT COUNT(*) FROM entity_edges WHERE edge_type = 'authored'"
        ).fetchone()[0]
        grounding = ensure_source_documents(conn, run_id="paper_grounding_test", artifact_dir=tmp_path / "artifacts")
    assert result["status"] == "pass"
    assert publication_count >= 1
    assert publication_raw["source_id"]
    assert candidate_people >= 1
    assert authored_edges >= 2
    assert grounding["chunk_count"] >= 1


def test_collect_paper_sources_keeps_non_latin_authors_distinct_and_is_idempotent(
    tmp_path: Path,
    monkeypatch,
) -> None:
    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2607.00001v1</id>
        <updated>2026-07-16T10:00:00Z</updated>
        <published>2026-07-16T10:00:00Z</published>
        <title>Multilingual researcher identity test</title>
        <summary>Two distinct non-Latin authors must remain distinct across repeated collection.</summary>
        <author><name>张伟</name></author>
        <author><name>李雷</name></author>
        <link href="http://arxiv.org/abs/2607.00001v1" rel="alternate" type="text/html"/>
      </entry>
    </feed>
    """
    monkeypatch.setattr(
        "getinfo.collectors.papers.fetch_xml",
        lambda url: ET.fromstring(atom),
    )

    with _conn(tmp_path) as conn:
        first = collect_paper_sources(conn, artifact_dir=tmp_path / "first")
        second = collect_paper_sources(conn, artifact_dir=tmp_path / "second")
        author_rows = conn.execute(
            """
            SELECT id, display_name
            FROM entities
            WHERE entity_type = 'person' AND display_name IN ('张伟', '李雷')
            ORDER BY display_name
            """
        ).fetchall()
        alias_rows = conn.execute(
            """
            SELECT entity_id, alias
            FROM entity_aliases
            WHERE alias IN ('张伟', '李雷')
            ORDER BY alias
            """
        ).fetchall()

    assert first["status"] == "pass"
    assert second["status"] == "pass"
    assert len(author_rows) == 2
    assert len({row["id"] for row in author_rows}) == 2
    assert all(row["id"] != "entity_person_unknown" for row in author_rows)
    assert len(alias_rows) == 2
    assert len({row["entity_id"] for row in alias_rows}) == 2


def test_upsert_entity_alias_survives_legacy_primary_key_collision(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        for entity_id, display_name in (("entity_alpha", "Alpha"), ("entity_beta", "Beta")):
            upsert_entity(
                conn,
                entity_id=entity_id,
                entity_type="person",
                display_name=display_name,
                canonical_url=None,
            )
        upsert_entity_alias(
            conn,
            alias_id="alias_legacy_collision",
            entity_id="entity_alpha",
            alias="Alpha",
        )
        upsert_entity_alias(
            conn,
            alias_id="alias_legacy_collision",
            entity_id="entity_beta",
            alias="Beta",
        )
        rows = conn.execute(
            """
            SELECT id, entity_id, alias
            FROM entity_aliases
            WHERE entity_id IN ('entity_alpha', 'entity_beta')
            ORDER BY entity_id
            """
        ).fetchall()

    assert [(row["entity_id"], row["alias"]) for row in rows] == [
        ("entity_alpha", "Alpha"),
        ("entity_beta", "Beta"),
    ]
    assert len({row["id"] for row in rows}) == 2


def test_collect_paper_sources_falls_back_to_rss_when_api_fails(tmp_path: Path, monkeypatch) -> None:
    rss = """
    <rss xmlns:dc="http://purl.org/dc/elements/1.1/">
      <channel>
        <item>
          <title>Fallback paper title</title>
          <link>https://arxiv.org/abs/2606.99999</link>
          <description>arXiv:2606.99999v1 Announce Type: new Abstract: Fallback abstract for agent workflow.</description>
          <pubDate>Wed, 04 Jun 2026 10:00:00 GMT</pubDate>
          <dc:creator>Simon Willison, New RSS Author</dc:creator>
        </item>
      </channel>
    </rss>
    """

    def fake_fetch(url: str):
        if "api/query" in url:
            raise RuntimeError("429 from api")
        return ET.fromstring(rss)

    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", fake_fetch)
    with _conn(tmp_path) as conn:
        result = collect_paper_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_ids=("src_arxiv_cs_ai",),
        )
        publication_count = conn.execute("SELECT COUNT(*) FROM publications").fetchone()[0]
        fallback_event = conn.execute(
            "SELECT COUNT(*) FROM raw_events WHERE url = 'https://arxiv.org/abs/2606.99999'"
        ).fetchone()[0]
    assert result["status"] == "pass"
    assert publication_count >= 1
    assert fallback_event >= 1
    assert any(source.get("feed_mode") == "rss_fallback" for source in result["sources"])


def test_collect_paper_sources_falls_back_to_openalex_when_rss_also_fails(tmp_path: Path, monkeypatch) -> None:
    def fake_fetch(url: str):
        raise RuntimeError(f"unavailable {url}")

    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", fake_fetch)
    monkeypatch.setattr(
        "getinfo.collectors.papers.fetch_json",
        lambda url: {
            "results": [
                {
                    "id": "https://openalex.org/W123",
                    "title": "OpenAlex recovered agent paper",
                    "publication_date": "2026-06-04",
                    "primary_location": {
                        "landing_page_url": "https://example.com/openalex-agent-paper",
                        "pdf_url": "https://example.com/openalex-agent-paper.pdf",
                        "source": {"display_name": "OpenAlex Source"},
                    },
                    "authorships": [{"author": {"display_name": "Recovered Author"}}],
                    "abstract_inverted_index": {"Recovered": [0], "paper": [1], "summary": [2]},
                }
            ]
        },
    )
    with _conn(tmp_path) as conn:
        result = collect_paper_sources(conn, artifact_dir=tmp_path / "artifacts")
        publication_row = conn.execute(
            "SELECT canonical_url, venue FROM publications WHERE title = 'OpenAlex recovered agent paper'"
        ).fetchone()
    assert result["status"] == "pass"
    assert publication_row is not None
    assert publication_row["canonical_url"] == "https://example.com/openalex-agent-paper"
    assert publication_row["venue"] == "OpenAlex Source"
    assert any(source.get("feed_mode") == "openalex_fallback" for source in result["sources"])


def test_collect_paper_sources_skips_unscoped_discovery_candidates(
    tmp_path: Path,
    monkeypatch,
) -> None:
    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2606.10001v1</id>
        <updated>2026-06-03T10:00:00Z</updated>
        <published>2026-06-03T10:00:00Z</published>
        <title>Scoped paper feed result</title>
        <summary>One result from one explicitly scoped feed.</summary>
        <author><name>Scoped Researcher</name></author>
        <link href="http://arxiv.org/abs/2606.10001v1" rel="alternate" type="text/html"/>
      </entry>
    </feed>
    """
    requests: list[str] = []

    def fake_fetch(url: str):
        requests.append(url)
        return ET.fromstring(atom)

    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", fake_fetch)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_scoped_paper_feed",
            name="Scoped paper feed",
            source_type="paper_index_test",
            platform="arxiv",
            collector="arxiv_api",
            status="candidate",
            tier=1,
            raw={"query": "cat:cs.LG", "max_results": 1},
        )
        ensure_runtime_source(
            conn,
            source_id="src_unscoped_discovered_paper_host",
            name="Unscoped discovered host",
            source_type="paper_index_test",
            platform="web",
            collector="deep_research_source_discovery",
            status="candidate",
            tier=2,
            raw={
                "generated_by": "deep_research_source_discovery",
                "host": "doi.org",
                "source_type": "paper_index",
            },
        )

        result = collect_paper_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("paper_index_test",),
        )

    assert result["source_count"] == 1
    assert result["skipped_source_count"] == 1
    assert result["skipped_source_ids"] == ["src_unscoped_discovered_paper_host"]
    assert len(requests) == 1
    assert "cat%3Acs.LG" in requests[0]


def test_collect_paper_sources_queries_single_arxiv_documents_by_exact_id(
    tmp_path: Path,
    monkeypatch,
) -> None:
    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2210.03629v3</id>
        <updated>2023-03-10T10:00:00Z</updated>
        <published>2022-10-06T10:00:00Z</published>
        <title>ReAct: Synergizing Reasoning and Acting in Language Models</title>
        <summary>An exact paper result.</summary>
        <author><name>Shunyu Yao</name></author>
        <link href="http://arxiv.org/abs/2210.03629v3" rel="alternate" type="text/html"/>
      </entry>
    </feed>
    """
    requests: list[str] = []

    def fake_fetch(url: str):
        requests.append(url)
        return ET.fromstring(atom)

    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", fake_fetch)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_exact_arxiv_paper",
            name="Exact arXiv paper",
            source_type="paper_index_exact_test",
            platform="arxiv",
            collector="source_universe_discovery",
            status="candidate",
            tier=1,
            raw={"url": "https://arxiv.org/abs/2210.03629"},
        )

        result = collect_paper_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("paper_index_exact_test",),
        )

    assert result["source_count"] == 1
    assert result["event_count"] == 1
    assert len(requests) == 1
    assert "id%3A2210.03629" in requests[0]
    assert "cat%3Acs.AI" not in requests[0]


def test_collect_paper_sources_can_filter_exact_source_ids(
    tmp_path: Path,
    monkeypatch,
) -> None:
    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2601.00227v1</id>
        <updated>2026-01-03T10:00:00Z</updated>
        <published>2026-01-03T10:00:00Z</published>
        <title>FlashInfer-Bench: Building the Infrastructure for AI-Driven Kernel Generation</title>
        <summary>A benchmark infrastructure paper for generated GPU kernels.</summary>
        <author><name>FlashInfer Team</name></author>
        <link href="http://arxiv.org/abs/2601.00227v1" rel="alternate" type="text/html"/>
      </entry>
    </feed>
    """
    requests: list[str] = []

    def fake_fetch(url: str):
        requests.append(url)
        return ET.fromstring(atom)

    monkeypatch.setattr("getinfo.collectors.papers.fetch_xml", fake_fetch)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_target_paper",
            name="Target paper",
            source_type="paper_index_filter_test",
            platform="arxiv",
            collector="source_universe_discovery",
            raw={"url": "https://arxiv.org/abs/2601.00227"},
        )
        ensure_runtime_source(
            conn,
            source_id="src_unrelated_paper",
            name="Unrelated paper",
            source_type="paper_index_filter_test",
            platform="arxiv",
            collector="source_universe_discovery",
            raw={"url": "https://arxiv.org/abs/2607.16184"},
        )

        result = collect_paper_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("paper_index_filter_test",),
            source_ids=("src_target_paper",),
        )

    assert result["source_ids"] == ["src_target_paper"]
    assert result["source_count"] == 1
    assert len(requests) == 1
    assert "id%3A2601.00227" in requests[0]
    assert "2607.16184" not in requests[0]


def test_collect_paper_sources_reports_failed_when_all_fallbacks_fail(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.collectors.papers.fetch_xml",
        lambda url: (_ for _ in ()).throw(RuntimeError("paper feed unavailable")),
    )
    monkeypatch.setattr(
        "getinfo.collectors.papers.fetch_json",
        lambda url: (_ for _ in ()).throw(RuntimeError("OpenAlex unavailable")),
    )

    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_paper_all_failed",
            name="All failed paper source",
            source_type="paper_index_failure_test",
            platform="arxiv",
            collector="arxiv_api",
            status="active",
            tier=1,
            raw={"query": "cat:cs.AI", "max_results": 1},
        )
        result = collect_paper_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("paper_index_failure_test",),
            source_ids=("src_paper_all_failed",),
        )

    assert result["status"] == "failed"
    assert result["event_count"] == 0
    assert result["failed_source_count"] == 1


def test_source_coverage_can_capture_registered_github_repository_without_watch_repos(
    tmp_path: Path,
    monkeypatch,
) -> None:
    readme = (
        "# Kernel Design Agents\n\n"
        "Research, Iterate, and Autotune form a measured loop for GPU kernel generation.\n"
        "The benchmark compares every candidate against a frozen baseline and records evidence.\n"
    )
    requests: list[str] = []

    def fake_fetch(url: str, **_kwargs):
        requests.append(url)
        if url.endswith("/repos/mit-han-lab/kernel-design-agents"):
            return {
                "full_name": "mit-han-lab/kernel-design-agents",
                "html_url": "https://github.com/mit-han-lab/kernel-design-agents",
                "description": "Agentic GPU kernel design with measured evaluation.",
                "default_branch": "main",
                "stargazers_count": 1234,
                "forks_count": 88,
                "updated_at": "2026-07-20T00:00:00Z",
            }
        if url.endswith("/repos/mit-han-lab/kernel-design-agents/readme"):
            return {
                "encoding": "base64",
                "content": base64.b64encode(readme.encode("utf-8")).decode("ascii"),
                "html_url": "https://github.com/mit-han-lab/kernel-design-agents/blob/main/README.md",
            }
        if "/releases?" in url:
            return []
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_json", fake_fetch)
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_kda_snapshot_test",
            name="Kernel Design Agents",
            source_type="github_repo",
            platform="github",
            collector="github_repo",
            raw={
                "url": "https://github.com/mit-han-lab/kernel-design-agents",
                "source_universe": {"family_id": "kernel_autoresearch_primary_implementation"},
            },
        )
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("github_repo",),
            source_ids=("src_kda_snapshot_test",),
            limit_per_source=3,
        )
        grounding = ensure_source_documents(
            conn,
            run_id="github_snapshot_grounding",
            artifact_dir=tmp_path / "artifacts",
        )
        provenance = json.loads(
            conn.execute(
                "SELECT provenance_json FROM raw_events WHERE source_id='src_kda_snapshot_test'"
            ).fetchone()[0]
        )
        grounded_text = "\n".join(
            row[0]
            for row in conn.execute(
                """
                SELECT dc.text
                FROM document_chunks dc
                JOIN source_documents sd ON sd.id=dc.document_id
                WHERE sd.source_url='https://github.com/mit-han-lab/kernel-design-agents'
                ORDER BY dc.chunk_index
                """
            ).fetchall()
        )

    assert result["event_count"] == 1
    assert grounding["document_count"] >= 1
    assert provenance["source_family"] == "kernel_autoresearch_primary_implementation"
    assert "Research, Iterate, and Autotune" in grounded_text
    assert any(url.endswith("/readme") for url in requests)


def test_collect_people_graph_creates_coauthor_edges(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO entities
              (id, entity_type, display_name, canonical_url, status, priority, trust_score, raw_json, created_at, updated_at)
            VALUES
              ('pub_test', 'publication', 'Coauthored Paper', 'https://arxiv.org/abs/2606.00001', 'candidate', 'p1', 7, '{}', '2026-06-03', '2026-06-03')
            """
        )
        conn.execute(
            """
            INSERT INTO publications (id, entity_id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json)
            VALUES (?, NULL, ?, ?, NULL, 'arXiv', '2026-06-03', NULL, '2606.00001', ?)
            """,
            (
                "pub_test",
                "Coauthored Paper",
                "https://arxiv.org/abs/2606.00001",
                '{"authors":["Andrej Karpathy","Simon Willison"]}',
            ),
        )
        conn.commit()
        result = collect_people_graph(conn, artifact_dir=tmp_path / "artifacts")
        coauthor_edges = conn.execute(
            "SELECT COUNT(*) FROM person_edges WHERE edge_type = 'coauthor'"
        ).fetchone()[0]
        entity_coauthor_edges = conn.execute(
            "SELECT COUNT(*) FROM entity_edges WHERE edge_type = 'coauthor'"
        ).fetchone()[0]
    assert result["status"] == "pass"
    assert coauthor_edges >= 2
    assert entity_coauthor_edges >= 2


def test_collect_personal_feed_sources_imports_private_details(tmp_path: Path) -> None:
    external_db = tmp_path / "personal.sqlite"
    _seed_external_personal_feed_db(external_db)
    with _conn(tmp_path) as conn:
        result = collect_personal_feed_sources(
            conn,
            artifact_dir=tmp_path / "artifacts",
            external_db_path=external_db,
            source_ids=("src_zhihu_collection_747285069",),
            min_value_score=25,
            min_text_length=800,
            limit=10,
        )
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events WHERE source_id = 'src_zhihu_collection_747285069'").fetchone()[0]
        normalized_count = conn.execute("SELECT COUNT(*) FROM normalized_events WHERE id = 'norm_private_1'").fetchone()[0]
        author_entities = conn.execute(
            "SELECT COUNT(*) FROM entities WHERE entity_type = 'person' AND display_name = '陈天奇'"
        ).fetchone()[0]
        artifact_count = conn.execute("SELECT COUNT(*) FROM artifacts WHERE id = 'art_private_md'").fetchone()[0]
        grounding = ensure_source_documents(conn, run_id="private_grounding_test", artifact_dir=tmp_path / "artifacts")
        private_documents = conn.execute(
            "SELECT COUNT(*) FROM source_documents WHERE privacy_scope = 'private_personalized'"
        ).fetchone()[0]
        private_chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.privacy_scope = 'private_personalized'
            """
        ).fetchone()[0]
    assert result["status"] == "pass"
    assert raw_count >= 1
    assert normalized_count == 1
    assert author_entities == 1
    assert artifact_count == 1
    assert grounding["chunk_count"] >= 1
    assert private_documents >= 1
    assert private_chunks >= 1


def test_collect_private_browser_feeds_writes_private_store_and_groundable_docs(tmp_path: Path) -> None:
    external_db = tmp_path / "personal-feeds.sqlite"
    with _conn(tmp_path) as conn:
        result = collect_private_browser_feeds(
            conn,
            artifact_dir=tmp_path / "artifacts",
            external_db_path=external_db,
            repo_root=Path.cwd(),
            profile_root=tmp_path / "profiles",
            sources=[
                {
                    "id": "src_zhihu_collection_747285069",
                    "platform": "zhihu",
                    "source_kind": "collection",
                    "url": "https://www.zhihu.com/collection/747285069",
                    "fixture_path": "tests/fixtures/private_browser_zhihu.json",
                },
                {
                    "id": "src_x_private_bookmarks",
                    "platform": "x",
                    "source_kind": "bookmarks",
                    "url": "https://x.com/i/bookmarks",
                    "fixture_path": "tests/fixtures/private_browser_x.json",
                },
            ],
        )
    assert result["status"] == "pass"
    assert result["event_count"] == 2

    with sqlite3.connect(external_db) as private_conn:
        private_conn.row_factory = sqlite3.Row
        item_count = private_conn.execute("SELECT COUNT(*) FROM personal_feed_items").fetchone()[0]
        detail_rows = private_conn.execute(
            "SELECT detail_status, fetch_method, text_length FROM personal_feed_item_details ORDER BY feed_item_id"
        ).fetchall()
        private_docs = private_conn.execute("SELECT COUNT(*) FROM artifacts WHERE artifact_type='private_browser_markdown'").fetchone()[0]
        private_doc_paths = [
            Path(row[0])
            for row in private_conn.execute(
                "SELECT uri FROM artifacts WHERE artifact_type='private_browser_markdown'"
            ).fetchall()
        ]
        x_norm = private_conn.execute(
            "SELECT normalized_json FROM normalized_events WHERE id LIKE 'norm_private_x_%' LIMIT 1"
        ).fetchone()

    assert item_count == 2
    assert all(row["fetch_method"] == "playwright_profile" for row in detail_rows)
    assert all(row["text_length"] >= 100 for row in detail_rows)
    assert private_docs == 2
    assert all("private-sources" in path.parts for path in private_doc_paths)
    assert x_norm is not None
    assert json.loads(x_norm["normalized_json"])["commentary_source"] is True

    with _conn(tmp_path / "import") as conn:
        import_result = collect_personal_feed_sources(
            conn,
            artifact_dir=tmp_path / "import-artifacts",
            external_db_path=external_db,
            source_ids=("src_zhihu_collection_747285069", "src_x_private_bookmarks"),
            min_value_score=25,
            min_text_length=100,
            limit=10,
        )
        grounding = ensure_source_documents(conn, run_id="private_browser_test", artifact_dir=tmp_path / "import-artifacts")
        private_chunks = conn.execute(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN source_documents sd ON sd.id = dc.document_id
            WHERE sd.privacy_scope = 'private_personalized'
            """
        ).fetchone()[0]
        imported_paths = [
            Path(row[0])
            for row in conn.execute(
                "SELECT uri FROM artifacts WHERE artifact_type='source_markdown'"
            ).fetchall()
        ]
    assert import_result["event_count"] == 2
    assert grounding["chunk_count"] >= 2
    assert private_chunks >= 2
    assert imported_paths
    assert all("private-sources" in path.parts for path in imported_paths)


def test_collect_market_data_creates_quote_events(tmp_path: Path, monkeypatch) -> None:
    quotes = {
        "^GSPC": {"symbol": "^GSPC", "price": 6123.45, "change_percent": 0.72, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "NVDA": {"symbol": "NVDA", "price": 182.1, "change_percent": 2.34, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "BTC-USD": {"symbol": "BTC-USD", "price": 109500.0, "change_percent": 1.1, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "^IXIC": {"symbol": "^IXIC", "price": 19000.0, "change_percent": 0.25, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "^SOX": {"symbol": "^SOX", "price": 5400.0, "change_percent": -0.3, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "AMD": {"symbol": "AMD", "price": 200.0, "change_percent": 0.5, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "MSFT": {"symbol": "MSFT", "price": 400.0, "change_percent": 0.4, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "GOOGL": {"symbol": "GOOGL", "price": 180.0, "change_percent": 0.6, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "META": {"symbol": "META", "price": 500.0, "change_percent": 0.7, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "AMZN": {"symbol": "AMZN", "price": 210.0, "change_percent": 0.8, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "ORCL": {"symbol": "ORCL", "price": 160.0, "change_percent": 0.2, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "AVGO": {"symbol": "AVGO", "price": 1700.0, "change_percent": 0.9, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "TSM": {"symbol": "TSM", "price": 220.0, "change_percent": 0.1, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "ASML": {"symbol": "ASML", "price": 1000.0, "change_percent": -0.1, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
        "ETH-USD": {"symbol": "ETH-USD", "price": 5200.0, "change_percent": 0.4, "currency": "USD", "market_time": "2026-06-03", "source": "fixture"},
    }
    monkeypatch.setattr("getinfo.collectors.market_data._fetch_quote", lambda symbol: quotes[symbol])
    with _conn(tmp_path) as conn:
        result = collect_market_data(
            conn,
            artifact_dir=tmp_path / "artifacts",
            config_path=Path("config/market-symbols.yaml"),
        )
        raw_count = conn.execute("SELECT COUNT(*) FROM raw_events WHERE source_id = 'src_market_yahoo'").fetchone()[0]
        grounding = ensure_source_documents(conn, run_id="market_grounding_test", artifact_dir=tmp_path / "artifacts")
    assert result["status"] == "pass"
    assert raw_count >= 15
    assert grounding["chunk_count"] >= 1


def test_source_coverage_collects_stack_exchange_api_items(tmp_path: Path, monkeypatch) -> None:
    def fake_json(url: str, **kwargs):
        assert "api.stackexchange.com" in url
        return {
            "items": [
                {
                    "title": "How to evaluate long-running AI agents?",
                    "link": "https://stackoverflow.com/questions/1",
                    "tags": ["ai", "evaluation"],
                    "creation_date": 1770000000,
                    "score": 12,
                    "is_answered": True,
                }
            ]
        }

    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_json", fake_json)
    with _conn(tmp_path) as conn:
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("developer_qna",),
            limit_per_source=1,
        )
        event_count = conn.execute("SELECT COUNT(*) FROM raw_events WHERE source_id='src_stack_exchange_ai_dev'").fetchone()[0]
        grounding = ensure_source_documents(conn, run_id="stack_grounding_test", artifact_dir=tmp_path / "artifacts")

    assert result["status"] == "pass"
    assert event_count == 1
    assert grounding["chunk_count"] >= 1


def test_source_coverage_collects_github_release_watchlist(tmp_path: Path, monkeypatch) -> None:
    def fake_json(url: str, **kwargs):
        assert "api.github.com/repos/vllm-project/vllm/releases" in url
        return [
            {
                "name": "vLLM 1.0",
                "html_url": "https://github.com/vllm-project/vllm/releases/tag/v1.0",
                "body": "Release notes for inference serving, scheduler changes, and performance improvements.",
                "published_at": "2026-06-04T00:00:00Z",
                "tag_name": "v1.0",
            }
        ]

    monkeypatch.setattr("getinfo.collectors.source_coverage.fetch_json", fake_json)
    with _conn(tmp_path) as conn:
        result = collect_source_coverage(
            conn,
            artifact_dir=tmp_path / "artifacts",
            source_types=("github_discussions",),
            limit_per_source=1,
        )
        event_count = conn.execute("SELECT COUNT(*) FROM raw_events WHERE source_id='src_github_discussions_ai_infra'").fetchone()[0]

    assert result["status"] == "pass"
    assert event_count == 1
