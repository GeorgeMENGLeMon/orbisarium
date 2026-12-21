"""Phase 1 deterministic acceptance fixtures for Observatory + Living Library.

Zero network access, zero API keys, grounded exclusively in:
- `app/docs/research/observatory/local-public-snapshot.json`
- `app/docs/research/observatory/issue-01-2026-11-23.md`
- `app/docs/research/source-atlas/*.md` (all 11 researcher/source deep dossiers)
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

import pytest

from getinfo.workbench.observatory import (
    ISSUE_01_PATH,
    PUBLIC_SNAPSHOT_PATH,
    SOURCE_ATLAS_DIR,
    build_observatory_draft,
    enrich_profile_with_observatory,
    get_curated_dossiers,
    get_issue_brief,
    get_observatory_relations,
    load_public_snapshot,
    normalize_channel_entry_url,
    search_observatory_profiles,
)

EXPECTED_ATLAS_NOTES = (
    "song-han.md",
    "yang-gao.md",
    "dayi-fan.md",
    "fai-seminar.md",
    "frontiers-and-ahead-of-ai.md",
    "gabriel-wu.md",
    "shunyu-yao-alfred.md",
    "shunyu-yao-ysymyth.md",
    "steph-ango.md",
    "thinking-machines.md",
    "yann-lecun.md",
)


@pytest.fixture(scope="module")
def observatory_profiles() -> dict[str, dict]:
    """Materialize all curated Observatory Living Library profiles deterministically from repo docs."""
    dossiers = get_curated_dossiers()
    raw_by_id = {
        pid: {
            "id": pid,
            "name": d["name"],
            "kind": d["kind"],
            "origin": "observatory",
            "checkedOn": d["checkedOn"],
            "status": d["status"],
            "autoCapture": d["autoCapture"],
            "why": d["why"],
            "topics": list(d["topics"]),
            "linkedNoteItemId": d["noteItemId"],
            "channels": [],
            "activity": [],
        }
        for pid, d in dossiers.items()
    }
    return {
        pid: enrich_profile_with_observatory(prof, profiles_by_id=raw_by_id)
        for pid, prof in raw_by_id.items()
    }


def test_fixture_0_repo_observatory_assets_present() -> None:
    """Sanity check: sanitized public snapshot and all 11 source-atlas dossiers exist locally."""
    assert PUBLIC_SNAPSHOT_PATH.is_file()
    assert ISSUE_01_PATH.is_file()
    snap = load_public_snapshot()
    assert snap["counts"]["entities"] == 140
    assert snap["counts"]["sources"] == 70
    assert snap["counts"]["publicItems"] == 123
    assert snap["provenance"]["excludedPrivateItems"] == 28
    for filename in EXPECTED_ATLAS_NOTES:
        assert (SOURCE_ATLAS_DIR / filename).is_file(), f"Missing source-atlas note: {filename}"


# ---------------------------------------------------------------------------
# Fixture 1: 同名消歧 (Shunyu Yao: alfredyao vs ysymyth)
# ---------------------------------------------------------------------------
def test_fixture_1_homonym_disambiguation_shunyu_yao(observatory_profiles: dict[str, dict]) -> None:
    """Searching 'Shunyu Yao' returns two distinct people with disjoint papers and dated/sourced affiliations."""
    result = search_observatory_profiles("Shunyu Yao", list(observatory_profiles.values()))
    assert result["homonymWarning"] is True
    matched_ids = {m["id"] for m in result["matches"]}
    assert matched_ids == {"person_shunyu_yao_alfred", "person_shunyu_yao"}

    alfred = observatory_profiles["person_shunyu_yao_alfred"]
    ysymyth = observatory_profiles["person_shunyu_yao"]

    # Independent Scholar ID / CV / homepage channels
    assert alfred["dossier"]["scholarId"] == "i4kyLbwAAAAJ"
    assert ysymyth["dossier"]["scholarId"] != "i4kyLbwAAAAJ"
    alfred_urls = {ch["url"] for ch in alfred["channels"]}
    ysymyth_urls = {ch["url"] for ch in ysymyth["channels"]}
    assert "https://alfredyao.github.io/" in alfred_urls
    assert "https://alfredyao.github.io/Shunyu_Yao_CV.pdf" in alfred_urls
    assert "https://ysymyth.github.io/" in ysymyth_urls
    assert "https://www.tencent.com/en-us/articles/2202350.html" in ysymyth_urls
    assert alfred_urls.isdisjoint(ysymyth_urls)

    # Strictly disjoint papers / reading order URLs (never mix papers across homonyms)
    alfred_papers = {s["url"] for s in alfred["dossier"]["readingOrder"] if s.get("url")}
    ysymyth_papers = {s["url"] for s in ysymyth["dossier"]["readingOrder"] if s.get("url")}
    assert len(alfred_papers) >= 4
    assert len(ysymyth_papers) >= 5
    assert alfred_papers.isdisjoint(ysymyth_papers)

    # Extract arXiv IDs as an extra disjointness check
    arxiv_re = re.compile(r"arxiv\.org/(?:abs|html|pdf)/(\d{4}\.\d{4,5})")
    alfred_arxiv = {m.group(1) for u in alfred_papers if (m := arxiv_re.search(u))}
    ysymyth_arxiv = {m.group(1) for u in ysymyth_papers if (m := arxiv_re.search(u))}
    assert {"1803.01876", "2406.04338"} <= alfred_arxiv
    assert {"2210.03629", "2405.15793", "2406.12045", "2602.03587"} <= ysymyth_arxiv
    assert alfred_arxiv.isdisjoint(ysymyth_arxiv)

    # Every affiliation explicitly carries sourceUrl and checkedOn
    for person in (alfred, ysymyth):
        affs = person["dossier"]["affiliations"]
        assert len(affs) >= 2
        for aff in affs:
            assert aff["sourceUrl"] and aff["sourceUrl"].startswith("https://")
            assert aff["checkedOn"] == "2026-11-02"

    # ysymyth separates newer Tencent institutional source (2026-06-05) from stale homepage (2025-02)
    tencent_aff = next(a for a in ysymyth["dossier"]["affiliations"] if "Tencent" in a["institution"])
    openai_aff = next(a for a in ysymyth["dossier"]["affiliations"] if "OpenAI" in a["institution"])
    assert tencent_aff["status"] == "current_reported"
    assert tencent_aff["asOfDate"] == "2026-06-05"
    assert openai_aff["status"] == "historical"
    assert openai_aff["asOfDate"] == "2025-02"

    # Offline draft builder also triggers a homonym warning when inputting 'Shunyu Yao'
    draft = build_observatory_draft("Shunyu Yao", existing_profiles=list(observatory_profiles.values()))
    assert draft["status"] == "pending_review"
    assert draft["homonymWarning"] is True
    assert any(chk["code"] == "homonym_detected" for chk in draft["identityChecks"])


# ---------------------------------------------------------------------------
# Fixture 2: 可解释研究关系 (thematic_contrast, talk_host, official_source)
# ---------------------------------------------------------------------------
def test_fixture_2_explainable_research_relationships() -> None:
    """Distinguish thematic_contrast, talk_host, and official_source with epistemic labels and sources."""
    relations = get_observatory_relations(include_snapshot_official=True)
    by_id = {r["id"]: r for r in relations}

    # 1. Yang Gao <-> Yann LeCun is thematic_contrast + inference, explicitly NOT collaboration
    gao_lecun = by_id["rel_yang_gao_yann_lecun_contrast"]
    assert {gao_lecun["source"], gao_lecun["target"]} == {"person_yang_gao", "person_yann_lecun"}
    assert gao_lecun["relationType"] == "thematic_contrast"
    assert gao_lecun["epistemic"] == "inference"
    assert gao_lecun["isCollaboration"] is False
    assert "主题对照" in gao_lecun["note"] and "非合作" in gao_lecun["note"]
    assert gao_lecun["sourceUrl"].startswith("https://")
    assert gao_lecun["checkedOn"]

    # 2. Julian Shun -> Dayi Fan is talk_host + supported, NEVER co_author
    shun_fan = by_id["rel_julian_shun_dayi_fan_host"]
    assert shun_fan["source"] == "person_julian_shun"
    assert shun_fan["target"] == "person_dayi_fan"
    assert shun_fan["relationType"] == "talk_host"
    assert shun_fan["relationType"] != "co_author"
    assert shun_fan["epistemic"] == "supported"
    assert shun_fan["isCollaboration"] is False
    assert "主持人" in shun_fan["note"] and "共同作者" in shun_fan["note"]
    assert "csail.mit.edu" in shun_fan["sourceUrl"]

    # 3. official_source edges from local-public-snapshot.json event_entities
    official_edges = [r for r in relations if r["relationType"] == "official_source"]
    assert len(official_edges) == 10
    assert all(e["epistemic"] == "supported" for e in official_edges)
    assert all(e["source"] == "org_anthropic" for e in official_edges)

    # 4. Every edge satisfies required explainability schema
    valid_types = {
        "thematic_contrast",
        "talk_host",
        "official_source",
        "homonym_distinction",
        "source_lineage",
        "co_author",
    }
    for rel in relations:
        assert rel["relationType"] in valid_types
        assert rel["epistemic"] in {"supported", "inference"}
        assert rel["note"] and len(rel["note"]) >= 12
        assert rel["sourceUrl"] and rel["sourceUrl"].startswith(("http://", "https://"))
        assert rel["checkedOn"]


# ---------------------------------------------------------------------------
# Fixture 3: 来源状态三分离 (sourceRole / captureStatus / verificationStatus)
# ---------------------------------------------------------------------------
def test_fixture_3_three_axis_channel_status_separation(observatory_profiles: dict[str, dict]) -> None:
    """Channels strictly separate sourceRole, captureStatus, and verificationStatus across real edge cases."""
    valid_capture = {"unverified", "rss_verified", "rate_limited", "manual_only"}
    valid_verification = {"verified_identity", "unverified", "snapshot_only"}

    for prof in observatory_profiles.values():
        assert len(prof["channels"]) >= 2
        for ch in prof["channels"]:
            assert ch["sourceRole"], f"Missing sourceRole on {prof['id']} channel {ch['url']}"
            assert ch["captureStatus"] in valid_capture
            assert ch["verificationStatus"] in valid_verification

    # Gabriel Wu: low-frequency personal blog + ARC institution author page + old-domain Atom dedup
    gwu = observatory_profiles["person_gabriel_wu"]
    gwu_roles = {ch["sourceRole"]: ch for ch in gwu["channels"]}
    assert gwu_roles["personal_blog"]["captureStatus"] == "manual_only"
    assert gwu_roles["personal_blog"]["verificationStatus"] == "verified_identity"
    assert gwu_roles["institution_author_page"]["url"] == "https://www.alignment.org/author/gabriel/"
    assert gwu_roles["institution_author_page"]["captureStatus"] == "unverified"
    atom = gwu_roles["atom_feed"]
    assert atom["url"] == "https://gabrieldwu.github.io//feed.xml"
    assert atom["captureStatus"] == "rss_verified"
    assert atom["dedupCanonicalDomain"] == "gabrieldwu.com"
    # Verify old-domain double-slash entry URL deduplicates against custom domain URL
    assert normalize_channel_entry_url("https://gabrieldwu.github.io//bacteria-random-walk") == (
        normalize_channel_entry_url("https://gabrieldwu.com/bacteria-random-walk")
    )

    # Yann LeCun: left X for original posts in 2024-12 -> paired with Threads & LinkedIn
    lecun = observatory_profiles["person_yann_lecun"]
    lecun_by_host = {ch["url"]: ch for ch in lecun["channels"]}
    x_ch = lecun_by_host["https://x.com/ylecun"]
    assert x_ch["sourceRole"] == "social_inactive_original"
    assert x_ch["captureStatus"] == "manual_only"
    assert "2024-12" in (x_ch["note"] or "")
    assert "https://www.threads.net/@yannlecun" in lecun_by_host
    assert "https://www.linkedin.com/in/yann-lecun/" in lecun_by_host
    assert lecun_by_host["https://www.threads.net/@yannlecun"]["sourceRole"] == "social_primary"
    assert lecun_by_host["https://www.linkedin.com/in/yann-lecun/"]["sourceRole"] == "social_primary"

    # Google Scholar rate limiting: never fill fake live citations
    for pid in ("person_shunyu_yao_alfred", "person_yang_gao", "person_yann_lecun"):
        scholar_chs = [ch for ch in observatory_profiles[pid]["channels"] if ch["kind"] == "scholar"]
        assert len(scholar_chs) == 1
        assert scholar_chs[0]["captureStatus"] == "rate_limited"
        assert observatory_profiles[pid]["dossier"]["citationSnapshot"] is None

    # Song Han: historical 2026-08-04 Scholar citations are snapshot_only, never live
    song = observatory_profiles["atlas_person_song_han"]
    song_scholar = next(ch for ch in song["channels"] if ch["kind"] == "scholar")
    assert song_scholar["captureStatus"] == "rate_limited"
    assert song_scholar["verificationStatus"] == "snapshot_only"
    assert song["dossier"]["citationSnapshot"]["capturedOn"] == "2026-08-04"
    assert song["dossier"]["citationSnapshot"]["status"] == "snapshot_only"

    # Steph Ango: defuddle / clipper-templates have sourceRole=content_extractor
    steph = observatory_profiles["person_steph_ango"]
    extractors = [ch for ch in steph["channels"] if ch["sourceRole"] == "content_extractor"]
    assert len(extractors) >= 2
    assert all(ch["captureStatus"] == "manual_only" for ch in extractors)

    # FAI Seminar: seminar_directory + Bilibili rate_limited
    fai = observatory_profiles["lab_fai_seminar"]
    assert any(ch["sourceRole"] == "seminar_directory" for ch in fai["channels"])
    bili = next(ch for ch in fai["channels"] if "bilibili.com" in ch["url"])
    assert bili["captureStatus"] == "rate_limited"


# ---------------------------------------------------------------------------
# Fixture 4: 周报事件去重、三日期拆分与反例结构 (issue-01-2026-11-23.md)
# ---------------------------------------------------------------------------
def test_fixture_4_issue_brief_dedup_dates_and_counterexample() -> None:
    """Issue 1 Brief separates event/published/verified dates, deduplicates E1-E6, and keeps PR replay not_executed."""
    brief = get_issue_brief("issue-01-2026-11-23")
    assert brief is not None
    expected_sha = hashlib.sha256(ISSUE_01_PATH.read_bytes()).hexdigest()
    assert brief["provenance"]["sourceSha256"] == expected_sha
    assert brief["windowStart"] == "2026-11-23"
    assert brief["windowEnd"] == "2026-11-29"
    assert brief["verifiedDate"] == "2026-12-02"

    # Exact deduplicated E1-E6 event index
    events = {e["id"]: e for e in brief["events"]}
    assert list(events.keys()) == ["E1", "E2", "E3", "E4", "E5", "E6"]
    for ev in events.values():
        assert ev["eventDate"]
        assert ev["publishedDate"]
        assert ev["verifiedDate"] == "2026-12-02"
        assert ev["independentEvidenceCount"] == 1

    # E1 Decider v2 never inherits v1 cost-reduction numbers
    e1 = events["E1"]
    assert e1["inheritsPriorVersionMetrics"] is False
    assert "v1" in e1["dateDivergenceNote"] and "v2" in e1["dateDivergenceNote"]

    # E6 DragonCam splits installation date vs 11-09 photo date vs 11-24 announcement vs 12-02 verification
    e6 = events["E6"]
    assert e6["eventDate"] != e6["publishedDate"]
    assert e6["photoCapturedDate"] == "2026-11-09"
    assert e6["publishedDate"] == "2026-11-24"
    assert e6["verifiedDate"] == "2026-12-02"
    assert "NASA" in " ".join(e6.get("mergedSourceNotes") or [])

    # Claim evidence tags cover all four epistemic categories
    inv = brief["deepInvestigation"]
    assert inv["linkedEventId"] == "E2"
    tags = {item["evidenceTag"] for item in inv["evidenceItems"]}
    assert tags == {"vendor_claim", "independent_user", "prior_counterexample", "unverified"}

    # Proposed 5-PR observation replay MUST remain strictly not_executed
    exp = inv["proposedExperiment"]
    assert exp["status"] == "not_executed"
    assert exp["statusLabel"] == "未执行"
    assert exp["executed"] is False
    assert len(exp["prCategories"]) == 5

    # Coverage gaps preserve sample bias, unread GLM-5.4, and HLS 2026-11-20 date boundary
    gaps_blob = " ".join(f"{g['title']} {g['detail']}" for g in brief["coverageGaps"])
    assert len(brief["coverageGaps"]) >= 5
    assert "GLM-5.4" in gaps_blob
    assert "HLS" in gaps_blob and "2026-11-20" in gaps_blob


# ---------------------------------------------------------------------------
# Phase 2 API Integration: Workspace (D1 read-only + D2 overlay) & Demo mode
# ---------------------------------------------------------------------------
def _seed_minimal_source(source_root: Path) -> None:
    from getinfo.workbench.ingest import Article
    from getinfo.workbench.store import WorkbenchStore

    store = WorkbenchStore(source_root)
    body = "Public test article for Observatory workspace integration.\n\n## Details\n\nGrounded passage."
    saved = store.save_article(
        Article(
            url="https://example.org/observatory-smoke",
            title="Observatory Workspace Smoke Source",
            body=body,
            payload=body.encode("utf-8"),
            content_type="text/markdown",
            author="Test Author",
            published_at="2026-11-23",
            source_label="Anthropic Research",
        ),
        origin="refresh",
        privacy_scope="public",
    )
    with store.connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO event_entities(event_id, entity_id, role, confidence) VALUES(?, 'org_anthropic', 'official_source', 1.0)",
            (saved["id"],),
        )


def _session_headers(client) -> dict[str, str]:
    token = client.get("/api/v1/workbench/session").json()["token"]
    return {"Origin": "http://127.0.0.1", "X-Workbench-Token": token}


def test_workspace_observatory_end_to_end_preserves_readonly_source(tmp_path: Path, monkeypatch) -> None:
    """Full Observatory + Living Library API loop on workspace mode with zero mutation to D1 source_root."""
    from fastapi.testclient import TestClient
    from getinfo.workbench.demo_launcher import create_workspace_app
    from getinfo.workbench.reading_stream import PREFIX

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    source_root = tmp_path / "d1-source"
    overlay_root = tmp_path / "d2-overlay"
    _seed_minimal_source(source_root)
    source_db = source_root / "data/runtime.sqlite"
    before_sha = hashlib.sha256(source_db.read_bytes()).hexdigest()

    app = create_workspace_app(source_root, overlay_root, env_path=tmp_path / "none.env", external_runtime=None)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        hdrs = _session_headers(client)

        # 1. Homonym search via API returns both Shunyu Yaos
        search = client.get(PREFIX + "/observatory/search", params={"q": "Shunyu Yao"}).json()
        assert search["homonymWarning"] is True
        assert {"person_shunyu_yao_alfred", "person_shunyu_yao"} <= {m["id"] for m in search["matches"]}

        # 2. Library profiles include structured Living Library dossiers & three-axis channels
        lib = client.get(PREFIX + "/library").json()
        by_id = {p["id"]: p for p in [*lib["profiles"], *lib["candidates"]]}
        assert by_id["person_yang_gao"]["dossier"]["readingOrder"]
        assert by_id["person_gabriel_wu"]["dossier"]["readingOrder"]
        assert any(
            ch["sourceRole"] == "atom_feed" and ch["captureStatus"] == "rss_verified"
            for ch in by_id["person_gabriel_wu"]["channels"]
        )

        # 3. Reading progress persists to overlay (and survives app reload)
        prog_res = client.post(
            PREFIX + "/library/person_yang_gao/reading-progress",
            json={"stepId": "ygao_1", "completed": True},
            headers=hdrs,
        )
        assert prog_res.status_code == 200
        steps = {s["id"]: s["completed"] for s in prog_res.json()["profile"]["dossier"]["readingOrder"]}
        assert steps["ygao_1"] is True
        assert steps["ygao_2"] is False

        # 4. Draft -> Human Review -> Commit (never writes before review; rejects unreviewed commit)
        draft_res = client.post(
            PREFIX + "/observatory/drafts",
            json={"input": "https://example.org/researcher-alpha", "kind": "person", "notes": "Kernel efficiency"},
            headers=hdrs,
        )
        assert draft_res.status_code == 200
        draft = draft_res.json()
        assert draft["status"] == "pending_review"
        assert draft["modelUsed"] is False
        assert len(draft["candidateChannels"]) == 1
        assert draft["candidateChannels"][0]["selected"] is False

        # Unreviewed commit MUST return 422
        unreviewed = client.post(
            PREFIX + "/observatory/drafts/commit",
            json={
                "draftId": draft["draftId"],
                "name": "Alpha Researcher",
                "kind": "person",
                "humanReviewed": False,
                "channels": draft["candidateChannels"],
            },
            headers=hdrs,
        )
        assert unreviewed.status_code == 422

        # Approved commit writes ONLY selected channels and never silently grants rss_verified
        commit_res = client.post(
            PREFIX + "/observatory/drafts/commit",
            json={
                "draftId": draft["draftId"],
                "name": "Alpha Researcher",
                "kind": "person",
                "disambiguation": "Systems researcher (verified homepage)",
                "why": "Sparse kernel systems",
                "topics": ["kernels", "systems"],
                "researchThread": "Sparse attention hardware mapping",
                "openQuestions": ["Does speedup hold at batch size 1?"],
                "readingOrder": [{"title": "Alpha Homepage", "url": "https://example.org/researcher-alpha", "why": "First check"}],
                "channels": [
                    {
                        "kind": "rss",
                        "url": "https://example.org/researcher-alpha/feed.xml",
                        "sourceRole": "rss_feed",
                        "captureStatus": "rss_verified",  # Must be clamped to unverified!
                        "verificationStatus": "verified_identity",
                        "selected": True,
                    },
                    {
                        "kind": "x",
                        "url": "https://x.com/alpharesearcher",
                        "sourceRole": "social_primary",
                        "captureStatus": "manual_only",
                        "verificationStatus": "unverified",
                        "selected": False,  # Must NOT be subscribed!
                    },
                ],
                "humanReviewed": True,
            },
            headers=hdrs,
        )
        assert commit_res.status_code == 200
        committed = commit_res.json()
        assert committed["name"] == "Alpha Researcher"
        assert len(committed["channels"]) == 1
        assert committed["channels"][0]["captureStatus"] == "unverified"
        assert committed["dossier"]["openQuestions"] == ["Does speedup hold at batch size 1?"]

        # 5. Issue Brief API returns structured Issue 1 with not_executed PR replay
        issues = client.get(PREFIX + "/observatory/issues").json()["issues"]
        assert len(issues) == 1
        issue1 = client.get(PREFIX + "/observatory/issues/issue-01-2026-11-23").json()
        assert len(issue1["events"]) == 6
        assert issue1["deepInvestigation"]["proposedExperiment"]["status"] == "not_executed"
        assert issue1["deepInvestigation"]["proposedExperiment"]["executed"] is False

        # 6. EntityGraph exposes explainable Observatory relations
        graph = client.get(PREFIX + "/entity-graph", params={"center": "person_yang_gao"}).json()
        edges_by_id = {e["id"]: e for e in graph["edges"]}
        assert edges_by_id["rel_yang_gao_yann_lecun_contrast"]["relationType"] == "thematic_contrast"
        assert edges_by_id["rel_yang_gao_yann_lecun_contrast"]["epistemic"] == "inference"
        assert edges_by_id["rel_julian_shun_dayi_fan_host"]["relationType"] == "talk_host"
        assert edges_by_id["rel_julian_shun_dayi_fan_host"]["epistemic"] == "supported"

    # Re-open fresh workspace app and confirm reading progress survived in overlay
    app2 = create_workspace_app(source_root, overlay_root, env_path=tmp_path / "none.env", external_runtime=None)
    with TestClient(app2, base_url="http://127.0.0.1") as client2:
        lib2 = client2.get(PREFIX + "/library").json()
        by_id2 = {p["id"]: p for p in [*lib2["profiles"], *lib2["candidates"]]}
        ygao_steps = {s["id"]: s["completed"] for s in by_id2["person_yang_gao"]["dossier"]["readingOrder"]}
        assert ygao_steps["ygao_1"] is True

    # HARD INVARIANT: D1 source SQLite file SHA-256 is byte-identical
    assert hashlib.sha256(source_db.read_bytes()).hexdigest() == before_sha


def test_demo_mode_also_exposes_observatory_loop(tmp_path: Path, monkeypatch) -> None:
    """Portable --demo mode serves Observatory Issue Briefs, Drafting, Dossiers, and EntityGraph relations."""
    from fastapi.testclient import TestClient
    from getinfo.workbench.demo_launcher import create_demo_app
    from getinfo.workbench.reading_stream import PREFIX

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    app = create_demo_app(tmp_path / "demo-state", env_path=tmp_path / "none.env", external_runtime=None)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        issues = client.get(PREFIX + "/observatory/issues").json()["issues"]
        assert issues[0]["id"] == "issue-01-2026-11-23"
        search = client.get(PREFIX + "/observatory/search", params={"q": "Shunyu Yao"}).json()
        assert search["homonymWarning"] is True
        graph = client.get(PREFIX + "/entity-graph", params={"center": "person_dayi_fan"}).json()
        assert graph["defaultCenterId"] == "person_dayi_fan"
        assert any(e.get("relationType") == "talk_host" for e in graph["edges"])

