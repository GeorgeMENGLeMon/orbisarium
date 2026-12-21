"""Deterministic zero-network tests for Step 1: Clean 4-layer SQLite Schema + Collector V2 + Local Clipper."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from getinfo.collector_v2.adapters import FetchResponse
from getinfo.collector_v2.clipper import ingest_local_clip
from getinfo.collector_v2.normalize import canonicalize_v2_url
from getinfo.collector_v2.schema import SCHEMA_VERSION
from getinfo.collector_v2.service import CollectorV2Service, classify_stream_track
from getinfo.collector_v2.store import CollectorV2Store, VersionConflictError
from getinfo.workbench.demo_launcher import create_workspace_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


RSS_FIXTURE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Lab Blog</title>
  <item>
    <title>Compact Quantization Tutorial &amp; Guide</title>
    <link>https://example.org/blog/quant-guide/?utm_source=rss</link>
    <pubDate>2026-12-18</pubDate>
    <description>Step-by-step tutorial and lecture guide for 4-bit quantization.</description>
  </item>
</channel></rss>
"""

ARXIV_V1_FIXTURE = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2501.01234v1</id>
    <published>2026-12-10T00:00:00Z</published>
    <updated>2026-12-10T00:00:00Z</updated>
    <title>World Models for Manipulation</title>
    <summary>We propose an initial world model baseline for manipulation.</summary>
    <author><name>Yang Gao</name></author>
    <link rel="alternate" href="https://arxiv.org/abs/2501.01234v1"/>
    <category term="cs.RO"/>
  </entry>
</feed>
"""

ARXIV_V2_FIXTURE = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2501.01234v2</id>
    <published>2026-12-10T00:00:00Z</published>
    <updated>2026-12-19T00:00:00Z</updated>
    <title>World Models for Manipulation</title>
    <summary>We propose an initial world model baseline for manipulation.

However, new ablation experiments reveal a limitation on deformable objects.</summary>
    <arxiv:comment>v2 adds ablation counterexamples on deformable tasks</arxiv:comment>
    <author><name>Yang Gao</name></author>
    <link rel="alternate" href="https://arxiv.org/abs/2501.01234v2"/>
    <category term="cs.RO"/>
  </entry>
</feed>
"""

GITHUB_RELEASES_JSON = json.dumps([
    {
        "html_url": "https://github.com/vllm-project/vllm/releases/tag/v0.9.0",
        "tag_name": "v0.9.0",
        "name": "vLLM v0.9.0",
        "body": "Major speculative decoding kernel improvements and FP8 memory reduction.",
        "published_at": "2026-12-20T08:00:00Z",
        "author": {"login": "vllm-bot"},
        "prerelease": False,
        "draft": False,
    }
]).encode("utf-8")

OPENALEX_WORKS_JSON = json.dumps({
    "results": [
        {
            "id": "https://openalex.org/W999999999",
            "doi": "https://doi.org/10.48550/arXiv.2501.99999",
            "display_name": "AWQ-Next: Hardware-Aware Activation Quantization",
            "publication_date": "2026-12-15",
            "cited_by_count": 42,
            "referenced_works": ["https://openalex.org/W1", "https://openalex.org/W2"],
            "primary_location": {"landing_page_url": "https://arxiv.org/abs/2501.99999"},
            "abstract_inverted_index": {"Hardware-aware": [0], "quantization": [1], "improves": [2], "throughput.": [3]},
            "authorships": [
                {
                    "author": {"id": "https://openalex.org/A100", "display_name": "Song Han"},
                    "institutions": [{"display_name": "MIT"}],
                },
                {
                    "author": {"id": "https://openalex.org/A200", "display_name": "Ji Lin"},
                    "institutions": [{"display_name": "MIT"}],
                },
            ],
        }
    ]
}).encode("utf-8")


def _session_headers(client: TestClient) -> dict[str, str]:
    resp = client.get("/api/v1/workbench/session")
    assert resp.status_code == 200
    token = resp.json()["token"]
    return {"X-Workbench-Token": token, "Origin": "http://127.0.0.1"}


def test_clean_4layer_schema_wal_cas_and_fts5_privacy(tmp_path: Path) -> None:
    store = CollectorV2Store(tmp_path / "overlay")
    with store.connection() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"
        ver = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
        assert ver == SCHEMA_VERSION
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        expected = {
            "documents", "document_versions", "passage_anchors", "media_blobs", "documents_fts",
            "entities", "entity_channels", "entity_edges",
            "entity_trust", "feature_snapshots", "user_interactions",
            "agent_runs", "proposals", "judgments",
        }
        assert expected.issubset(tables)

    pub = store.upsert_document_version(
        url="https://gabrieldwu.github.io//posts/eval/?utm_source=hn",
        title="Public Evaluation Scaling Note",
        body="Independent evaluation shows quantization latency scaling.",
        source_kind="rss",
        privacy_scope="public",
    )
    assert pub["canonicalUrl"] == "https://gabrieldwu.com/posts/eval"
    assert pub["status"] == "created"
    assert (tmp_path / "overlay" / "blobs" / "sha256" / pub["contentSha256"][:2] / f"{pub['contentSha256']}.md").is_file()

    priv = store.upsert_document_version(
        url="https://zhuanlan.zhihu.com/p/777888",
        title="Private Quantization Memo",
        body="Private zhihu note discussing quantization latency scaling.",
        source_kind="clip",
        privacy_scope="public",  # Must be forced to 'private' for clips!
    )
    assert priv["privacyScope"] == "private"

    all_hits = store.search_fts("quantization", include_private=True)
    pub_hits = store.search_fts("quantization", include_private=False)
    assert len(all_hits) == 2
    assert len(pub_hits) == 1
    assert pub_hits[0]["documentId"] == pub["documentId"]


def test_arxiv_v1_to_v2_revision_tracking_and_stale_anchor_409(tmp_path: Path) -> None:
    assert canonicalize_v2_url("https://arxiv.org/abs/2501.01234v1") == "https://arxiv.org/abs/2501.01234"
    assert canonicalize_v2_url("https://arxiv.org/abs/2501.01234v2?utm_medium=social") == "https://arxiv.org/abs/2501.01234"

    store = CollectorV2Store(tmp_path / "overlay")
    store.seed_default_sources()

    payload_ref = {"body": ARXIV_V1_FIXTURE}

    def fake_fetch(url: str, headers: dict[str, str]) -> FetchResponse:
        return FetchResponse(status=200, body=payload_ref["body"], headers={"etag": '"v1"'})

    svc = CollectorV2Service(store, fetcher=fake_fetch)
    r1 = svc.refresh_channels(channel_ids=["ch_arxiv_cs_ai"])
    assert r1["newDocuments"] == 1
    assert r1["updatedVersions"] == []

    docs_v1 = store.list_documents()
    assert len(docs_v1) == 1
    v1_doc = docs_v1[0]
    assert v1_doc["versionNum"] == 1

    # Anchor on current V1 succeeds
    anc1 = store.create_passage_anchor(
        document_id=v1_doc["documentId"],
        version_id=v1_doc["versionId"],
        content_sha256=v1_doc["contentSha256"],
        block_id="line:1",
        start_utf16=0,
        end_utf16=20,
        quote_text="We propose an initia",
    )
    assert anc1["versionId"] == v1_doc["versionId"]

    # Now upstream publishes arXiv v2 -> same document_id, version_num=2, deterministic diff_summary!
    payload_ref["body"] = ARXIV_V2_FIXTURE
    r2 = svc.refresh_channels(channel_ids=["ch_arxiv_cs_ai"])
    assert r2["newDocuments"] == 0
    assert len(r2["updatedVersions"]) == 1
    rev = r2["updatedVersions"][0]
    assert rev["fromVersion"] == 1 and rev["toVersion"] == 2
    assert "新增" in rev["diffSummary"]

    # Re-fetching identical v2 is strictly idempotent
    r3 = svc.refresh_channels(channel_ids=["ch_arxiv_cs_ai"])
    assert r3["newDocuments"] == 0
    assert r3["updatedVersions"] == []
    assert r3["skippedUnchanged"] == 1

    # Writing a passage anchor against stale V1 must fail closed with VersionConflictError (HTTP 409)
    with pytest.raises(VersionConflictError):
        store.create_passage_anchor(
            document_id=v1_doc["documentId"],
            version_id=v1_doc["versionId"],
            content_sha256=v1_doc["contentSha256"],
            block_id="line:1",
            start_utf16=0,
            end_utf16=10,
            quote_text="We propose",
        )


def test_multi_channel_adapters_openalex_candidates_and_rate_limit_honesty(tmp_path: Path) -> None:
    store = CollectorV2Store(tmp_path / "overlay")
    store.seed_default_sources()

    seen_headers: dict[str, dict[str, str]] = {}

    def fake_fetch(url: str, headers: dict[str, str]) -> FetchResponse:
        seen_headers[url] = dict(headers)
        if "lilianweng" in url:
            if headers.get("If-None-Match") == '"rss-etag-1"':
                return FetchResponse(status=304, body=b"", headers={})
            return FetchResponse(status=200, body=RSS_FIXTURE, headers={"etag": '"rss-etag-1"'})
        if "vllm-project/vllm/releases" in url:
            return FetchResponse(status=200, body=GITHUB_RELEASES_JSON, headers={})
        if "api.openalex.org" in url:
            return FetchResponse(status=200, body=OPENALEX_WORKS_JSON, headers={})
        if "arxiv" in url:
            return FetchResponse(status=429, body=b"Too Many Requests", headers={})
        return FetchResponse(status=404, body=b"", headers={})

    svc = CollectorV2Service(store, fetcher=fake_fetch)
    receipt = svc.refresh_channels(
        channel_ids=["ch_lilian_weng", "ch_github_vllm_releases", "ch_openalex_song_han", "ch_arxiv_cs_lg"]
    )
    by_ch = {c["channelId"]: c for c in receipt["channelResults"]}
    assert by_ch["ch_lilian_weng"]["status"] == "ok"
    assert by_ch["ch_lilian_weng"]["channelStatus"] == "verified"
    assert by_ch["ch_github_vllm_releases"]["status"] == "ok"
    assert by_ch["ch_github_vllm_releases"]["fetched"] == 1
    assert by_ch["ch_openalex_song_han"]["status"] == "ok"
    assert by_ch["ch_openalex_song_han"]["proposalsCreated"] >= 1
    # Rate-limited channel MUST be marked blocked (never green verified!)
    assert by_ch["ch_arxiv_cs_lg"]["status"] == "rate_limited"
    assert by_ch["ch_arxiv_cs_lg"]["channelStatus"] == "blocked"

    # Second refresh on RSS sends If-None-Match and receives 304 not_modified
    receipt_304 = svc.refresh_channels(channel_ids=["ch_lilian_weng"])
    assert receipt_304["channelResults"][0]["status"] == "not_modified"
    assert seen_headers["https://lilianweng.github.io/index.xml"].get("If-None-Match") == '"rss-etag-1"'

    # OpenAlex co-author discovery creates candidate entity + pending_review proposal (never auto-followed!)
    entities = {e["canonicalName"]: e for e in store.list_entities()}
    assert "Ji Lin" in entities
    assert entities["Ji Lin"]["followState"] == "candidate"
    proposals = store.list_proposals(status="pending_review")
    assert any(p["proposalType"] == "edge_candidate" for p in proposals)

    # Track classification separates learning_course vs exploration_counterexample
    t_course, f_course = classify_stream_track(
        {"title": "MIT 6.5940 EfficientML Course Tutorial", "body": "Lecture syllabus", "sourceKind": "rss", "versionNum": 1}
    )
    t_counter, f_counter = classify_stream_track(
        {"title": "Benchmark critique", "body": "However, ablation shows a clear counterexample and limitation.", "sourceKind": "arxiv", "versionNum": 2}
    )
    assert t_course == "learning_course" and f_course["ageDecay"] < 0.15
    assert t_counter == "exploration_counterexample" and f_counter["discrepancy"] >= 0.75


def test_local_private_clipper_extracts_public_links_and_mentions(tmp_path: Path) -> None:
    store = CollectorV2Store(tmp_path / "overlay")
    store.seed_default_sources()

    clip = ingest_local_clip(
        store,
        url="https://zhuanlan.zhihu.com/p/99887766",
        title="关于韩松团队量化与 Yann LeCun 世界模型的对比笔记",
        body=(
            "今天刷到两条讨论：https://x.com/someone/status/123（私有社交外链不应进公开链接），"
            "但里面附了一篇 arXiv 论文 https://arxiv.org/abs/2501.01234v2?utm_source=zhihu "
            "和代码库 https://github.com/mit-han-lab/llm-awq/releases 。"
        ),
        platform="zhihu",
        author="某知乎答主",
        tags=["world-model", "quantization"],
    )
    assert clip["privacyScope"] == "private"
    assert clip["externalModelAllowed"] is False
    assert clip["dedupStatus"] == "created"
    urls = [item["url"] for item in clip["extractedPublicLinks"]]
    assert "https://arxiv.org/abs/2501.01234" in urls
    assert "https://github.com/mit-han-lab/llm-awq/releases" in urls
    # Private social link must be excluded from extractedPublicLinks
    assert not any("x.com" in u or "zhihu.com" in u for u in urls)

    mentioned_ids = {m["entityId"] for m in clip["mentionedEntities"]}
    assert "person_yann_lecun" in mentioned_ids
    assert any("song_han" in eid for eid in mentioned_ids)


def test_workspace_app_collector_v2_routes_preserve_readonly_d1_source(tmp_path: Path) -> None:
    source_root = tmp_path / "source_state"
    overlay_root = tmp_path / "overlay"
    src_store = WorkbenchStore(source_root)
    src_store.save_article(
        Article(
            url="https://example.org/pub/base",
            title="Baseline D1 Article",
            body="Read-only personal workspace article body.",
            payload=b"Read-only personal workspace article body.",
            content_type="text/markdown",
            author="Author",
            published_at="2026-12-01",
            source_label="Baseline",
        ),
        origin="refresh",
        privacy_scope="public",
    )
    src_db = source_root / "data" / "runtime.sqlite"
    sha_before = hashlib.sha256(src_db.read_bytes()).hexdigest()

    def fake_fetch(url: str, headers: dict[str, str]) -> FetchResponse:
        if "vllm" in url:
            return FetchResponse(status=200, body=GITHUB_RELEASES_JSON, headers={})
        return FetchResponse(status=200, body=ARXIV_V1_FIXTURE, headers={})

    app = create_workspace_app(
        source_root=source_root,
        overlay_root=overlay_root,
        collector_v2_fetcher=fake_fetch,
    )
    client = TestClient(app, base_url="http://127.0.0.1")
    headers = _session_headers(client)

    # 1. GET sources/v2 lists seeded channels with honest unverified/blocked/verified counts
    r_src = client.get("/api/v1/workbench/reading-stream/sources/v2")
    assert r_src.status_code == 200
    src_data = r_src.json()
    assert src_data["schemaVersion"] == SCHEMA_VERSION
    assert src_data["counts"]["blocked"] >= 1
    assert src_data["counts"]["unverified"] >= 1

    # 2. POST sources/v2/refresh ingests GitHub Release cleanly into overlay_root/orbisarium_v2.sqlite
    r_ref = client.post(
        "/api/v1/workbench/reading-stream/sources/v2/refresh",
        headers=headers,
        json={"channelIds": ["ch_github_vllm_releases"], "maxPerChannel": 3},
    )
    assert r_ref.status_code == 200
    assert r_ref.json()["newDocuments"] == 1

    # 3a. POST /api/ingest/clip without valid session token must be blocked (HTTP 403)
    r_unauth = client.post(
        "/api/ingest/clip",
        json={"url": "https://x.com/u/1", "title": "Unauth", "body": "Blocked", "platform": "x"},
    )
    assert r_unauth.status_code == 403

    # 3b. POST /api/ingest/clip stores private clip and returns extractedPublicLinks + mentionedEntities
    r_clip = client.post(
        "/api/ingest/clip",
        headers=headers,
        json={
            "url": "https://x.com/researcher/status/424242",
            "title": "X 讨论：Yann LeCun 与高阳路径比较",
            "body": "原贴讨论了 https://arxiv.org/abs/2501.01234v1 与 Yann LeCun 的 JEPA 观点。",
            "platform": "x",
            "tags": ["jepa"],
        },
    )
    assert r_clip.status_code == 200
    clip_data = r_clip.json()
    assert clip_data["privacyScope"] == "private"
    assert clip_data["externalModelAllowed"] is False
    assert clip_data["extractedPublicLinks"][0]["url"] == "https://arxiv.org/abs/2501.01234"

    # 4. GET v2/documents?q=... runs SQLite FTS5 and respects include_private=false
    r_fts_all = client.get("/api/v1/workbench/reading-stream/v2/documents?q=JEPA&include_private=true")
    r_fts_pub = client.get("/api/v1/workbench/reading-stream/v2/documents?q=JEPA&include_private=false")
    assert r_fts_all.status_code == 200 and r_fts_all.json()["total"] == 1
    assert r_fts_pub.status_code == 200 and r_fts_pub.json()["total"] == 0

    # 5. Stale anchor POST returns HTTP 409
    r_stale = client.post(
        f"/api/v1/workbench/reading-stream/v2/documents/{clip_data['documentId']}/anchors",
        headers=headers,
        json={
            "versionId": "ver_wrong_old_v0",
            "contentSha256": "0" * 64,
            "blockId": "line:1",
            "startUtf16": 0,
            "endUtf16": 5,
            "quoteText": "JEPA",
        },
    )
    assert r_stale.status_code == 409

    # 6. POST v2/interactions records boost feedback for future Reranker training
    r_int = client.post(
        "/api/v1/workbench/reading-stream/v2/interactions",
        headers=headers,
        json={"action": "boost", "documentId": clip_data["documentId"], "versionId": clip_data["versionId"]},
    )
    assert r_int.status_code == 200
    assert r_int.json()["totalInteractions"] >= 2
    assert r_int.json()["rerankerReadyThreshold"] == 300
    assert r_int.json()["rerankerReady"] is False

    # 7. Read-only D1 source DB must be byte-for-byte untouched!
    assert (overlay_root / "orbisarium_v2.sqlite").is_file()
    assert hashlib.sha256(src_db.read_bytes()).hexdigest() == sha_before
