from __future__ import annotations

import json
from datetime import date

import pytest

from getinfo.workbench.network import FetchError, Response

NOW = "2026-10-12T00:00:00+00:00"


def source(id_, url, adapter="feed", role="official_organization_statement"):
    return {"id": id_, "url": url, "adapter": adapter, "entity_id": "org_openai",
            "classification": "product", "statement_role": role, "lifecycle_status": "candidate"}


def archive(root):
    from getinfo.collectors.source_expansion import ExpansionArchive
    return ExpansionArchive(root, dataset="synthetic", clock=lambda: NOW)


def feed(title="Introducing GPT-6.1 Sol", target="https://openai.com/index/sol"):
    return f'<rss><channel><item><title>{title}</title><link>{target}</link><category>Release</category><pubDate>Tue, 29 Sep 2026 10:00:00 GMT</pubDate></item></channel></rss>'.encode()


def test_one_release_keeps_two_source_versions_and_explains_dedup(tmp_path):
    store = archive(tmp_path)
    try:
        a = source("news", "https://openai.com/news/rss.xml")
        b = source("changelog", "https://developers.openai.com/api/docs/changelog.md", "changelog")
        store.store(a, Response(a["url"], feed(), "application/xml"), captured_at=NOW)
        store.store(b, Response(b["url"], b"# Changelog\n## September, 2026\n### Sep 29\nReleased GPT-6.1 Sol (`gpt-6.1-sol`).\n", "text/markdown"), captured_at=NOW)
        events = store.events()
        assert len(events) == 1
        assert events[0]["deduplicated_source_count"] == 2
        assert len({ref["version_id"] for ref in events[0]["source_versions"]}) == 2
        assert "release:org_openai:model:gpt-6.1-sol:2026-09-29" in events[0]["resolution_keys"]
        assert events[0]["independent_evidence_assessed"] is False
        assert store.service.journal.records("assertion") == []
        assert store.service.journal.records("signal") == []
    finally:
        store.close()


def test_equal_titles_do_not_merge_distinct_works(tmp_path):
    store = archive(tmp_path)
    try:
        s = source("feed", "https://example.org/feed")
        store.store(s, Response(s["url"], feed("Same title", "https://example.org/one"), "application/xml"), captured_at=NOW)
        store.store(s, Response(s["url"], feed("Same title", "https://example.org/two"), "application/xml"), captured_at=NOW)
        assert len(store.events()) == 2
        assert store.service.documents.count_documents() == 1
        assert len(store.document_versions()) == 2
    finally:
        store.close()


def test_metadata_is_not_full_text_and_failure_is_not_inactivity(tmp_path):
    from getinfo.collectors.source_expansion import coverage_report
    store = archive(tmp_path)
    try:
        good = source("feed", "https://openai.com/news/rss.xml")
        blocked = source("blocked", "https://x.com/polynoamial", "index", "researcher_personal_statement")
        store.store(good, Response(good["url"], feed(), "application/xml"), captured_at=NOW)
        store.failure(blocked, "robots_excluded", "URL excluded by robots policy", captured_at=NOW)
        result = coverage_report([good, blocked], store, as_of=NOW)
        rows = {row["source_id"]: row for row in result["sources"]}
        assert rows["feed"]["metadata_available"] is True
        assert rows["feed"]["full_text_available"] is False
        assert rows["blocked"]["access_status"] == "robots_excluded"
        assert rows["blocked"]["activity_state"] == "unknown_access_blocked"
        assert rows["blocked"]["last_success_at"] is None
        assert result["whole_inventory_complete"] is False
    finally:
        store.close()


def test_duplicate_saved_response_is_idempotent_and_new_versions_preserve_old(tmp_path):
    store = archive(tmp_path)
    try:
        s = source("feed", "https://example.org/feed")
        response = Response(s["url"], feed(), "application/xml")
        first = store.store(s, response, captured_at=NOW)
        second = store.store(s, response, captured_at=NOW)
        assert first == second
        assert len(store.observations()) == 1
        store.store(s, Response(s["url"], feed("Another paper"), "application/xml"), captured_at="2026-10-12T01:00:00+00:00")
        assert len(store.document_versions()) == 2
        assert store.service.documents.read_original_bytes(first["version_id"]) == response.payload
    finally:
        store.close()


def test_source_roles_preserved_and_third_party_does_not_become_independent(tmp_path):
    store = archive(tmp_path)
    try:
        official = source("official", "https://example.org/official/feed")
        commentary = source("comment", "https://example.org/comment/feed", role="third_party_interpretation")
        for s in (official, commentary):
            store.store(s, Response(s["url"], feed("Paper", "https://arxiv.org/abs/2609.12345"), "application/xml"), captured_at=NOW)
        event = store.events()[0]
        assert set(event["statement_roles"]) == {"official_organization_statement", "third_party_interpretation"}
        assert event["independent_evidence_assessed"] is False
    finally:
        store.close()


def test_window_uses_publication_date_and_retains_missing_date_separately(tmp_path):
    store = archive(tmp_path)
    try:
        s = source("feed", "https://example.org/feed")
        payload = feed().replace(b"Tue, 29 Sep 2026 10:00:00 GMT", b"Tue, 29 Sep 2025 10:00:00 GMT")
        store.store(s, Response(s["url"], payload, "application/xml"), captured_at=NOW)
        assert store.events(start=date(2026,7,14), end=date(2026,10,12)) == []
        unknown = feed("Unknown date").replace(b"<pubDate>Tue, 29 Sep 2026 10:00:00 GMT</pubDate>", b"")
        store.store(s, Response(s["url"], unknown, "application/xml"), captured_at=NOW)
        events = store.events(start=date(2026,7,14), end=date(2026,10,12))
        assert len(events) == 1 and events[0]["window_state"] == "date_unknown"
    finally:
        store.close()


def test_budget_includes_robots_and_stops_without_alternate_transport(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    calls = []
    def fetcher(url, **kwargs):
        calls.append(url)
        return Response(url, b"User-agent: *\nAllow: /" if url.endswith("robots.txt") else b"payload", "text/plain")
    client = BoundedRequests(tmp_path, fetcher=fetcher, max_requests=2, max_bytes=1000, min_interval=0)
    client.get("https://example.org/first")
    with pytest.raises(ValueError, match="budget"):
        client.get("https://example.org/second")
    assert calls == ["https://example.org/robots.txt", "https://example.org/first"]


def test_denial_and_link_only_policies_do_not_fetch_content(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    calls = []
    def fetcher(url, **kwargs):
        calls.append(url)
        if url.endswith("robots.txt"):
            return Response(url, b"User-agent: *\nAllow: /", "text/plain")
        raise FetchError("response_headers", "HTTP 429")
    client = BoundedRequests(tmp_path, fetcher=fetcher, max_requests=10, max_bytes=1000, min_interval=0)
    with pytest.raises(PermissionError, match="link-only"):
        client.get("https://www.linkedin.com/in/alex")
    assert calls == []
    with pytest.raises(FetchError):
        client.get("https://api.openalex.org/authors?search=Alex")
    with pytest.raises(ValueError, match="denial"):
        client.get("https://api.openalex.org/authors?search=Other")
    assert len(calls) == 2


def test_replay_verifies_payloads_and_uses_original_capture_time(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    def fetcher(url, **kwargs):
        return Response(url, b"User-agent: *\nAllow: /" if url.endswith("robots.txt") else b"payload", "text/plain")
    client = BoundedRequests(tmp_path, fetcher=fetcher, max_requests=10, max_bytes=1000, min_interval=0)
    client.get("https://example.org/first")
    old_time = client.receipt["requests"]["https://example.org/first"]["captured_at"]
    def forbidden(*args, **kwargs):
        pytest.fail("Replay must have zero network calls")
    replay = BoundedRequests(tmp_path, fetcher=forbidden, max_requests=10, max_bytes=1000, min_interval=0, replay=True)
    assert replay.get("https://example.org/first").payload == b"payload"
    assert replay.captured_at("https://example.org/first") == old_time
    assert replay.receipt["network_fetches_this_invocation"] == 0
    path = tmp_path/client.receipt["requests"]["https://example.org/first"]["payload_path"]
    path.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        BoundedRequests(tmp_path, fetcher=forbidden, max_requests=10, max_bytes=1000, min_interval=0, replay=True)


def test_inventory_reuses_registered_ids_and_does_not_activate_candidates():
    from getinfo.collectors.source_expansion_inventory import load_inventory
    result = load_inventory()
    assert result["automatic_scheduling"] is False
    assert len(result["people"]) == 4
    channels = result["organization"]["sources"]
    assert {s["adapter"] for s in channels} >= {"feed", "index", "changelog", "github_repositories", "cookbook"}
    assert next(s for s in channels if s["id"] == "src_openai_research")["registered_source_id"] == "src_openai_research"
    assert all(s["automatic_capture"] is False for s in channels)


def test_synthetic_and_grounded_cannot_share_archive_database(tmp_path):
    from getinfo.collectors.source_expansion import ExpansionArchive
    original = ExpansionArchive(tmp_path, dataset="synthetic", clock=lambda: NOW)
    original.close()
    with pytest.raises(ValueError, match="separate database"):
        ExpansionArchive(tmp_path, dataset="grounded", clock=lambda: NOW)


def test_html_disguised_as_robots_never_authorizes_article_capture(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    calls = []
    def fetcher(url,**kwargs):
        calls.append(url)
        return Response(url,b"<html>Sign in to continue</html>","text/html")
    client = BoundedRequests(tmp_path,fetcher=fetcher,min_interval=0,max_requests=4,max_bytes=1000)
    with pytest.raises(ValueError,match="Robots"):
        client.get("https://example.org/article")
    assert calls == ["https://example.org/robots.txt"]


def test_robots_consuming_last_budget_slot_does_not_add_a_fake_network_call(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    calls=[]
    def fetcher(url,**kwargs):
        calls.append(url)
        return Response(url,b"User-agent: *\nAllow: /", "text/plain")
    client=BoundedRequests(tmp_path,fetcher=fetcher,min_interval=0,max_requests=1,max_bytes=1000)
    with pytest.raises(ValueError,match="budget"):
        client.get("https://example.org/article")
    assert len(calls) == 1 and client.receipt["network_fetches_this_invocation"] == 1


def test_resume_keeps_a_total_request_budget_not_a_fresh_budget_each_invocation(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    calls=[]
    def fetcher(url,**kwargs):
        calls.append(url)
        return Response(url,b"User-agent: *\nAllow: /" if url.endswith("robots.txt") else b"body","text/plain")
    first=BoundedRequests(tmp_path,fetcher=fetcher,min_interval=0,max_requests=2,max_bytes=1000)
    first.get("https://example.org/first")
    second=BoundedRequests(tmp_path,fetcher=fetcher,min_interval=0,max_requests=2,max_bytes=1000)
    with pytest.raises(ValueError,match="budget"):
        second.get("https://example.org/second")
    assert len(calls) == 2


def test_empty_html_listing_is_raw_received_not_metadata_available(tmp_path):
    from getinfo.collectors.source_expansion import coverage_report
    store=archive(tmp_path)
    try:
        s=source("index","https://example.org/index","index")
        store.store(s,Response(s["url"],b"<html><body>Shell only</body></html>","text/html"),captured_at=NOW)
        row=coverage_report([s],store,as_of=NOW)["sources"][0]
        assert row["metadata_available"] is False
        assert row["activity_state"] == "unknown_no_parsed_metadata"
    finally:
        store.close()


def test_robots_for_http_do_not_authorize_https_origin(tmp_path):
    from getinfo.collectors.source_expansion import BoundedRequests
    calls=[]
    def fetcher(url,**kwargs):
        calls.append(url)
        if url=="https://example.org/robots.txt":
            return Response(url,b"User-agent: *\nDisallow: /","text/plain")
        return Response(url,b"User-agent: *\nAllow: /" if url.endswith("robots.txt") else b"body","text/plain")
    client=BoundedRequests(tmp_path,fetcher=fetcher,min_interval=0,max_requests=10,max_bytes=1000)
    client.get("http://example.org/one")
    with pytest.raises(ValueError,match="robots"):
        client.get("https://example.org/two")
    assert "https://example.org/robots.txt" in calls
    assert "https://example.org/two" not in calls


def test_inserting_changelog_entry_does_not_merge_unrelated_positional_entries(tmp_path):
    store=archive(tmp_path)
    try:
        s=source("changelog","https://developers.openai.com/api/docs/changelog.md","changelog")
        original=b"# Changelog\n## October, 2026\n### Oct 8\nFix A\n"
        updated=b"# Changelog\n## October, 2026\n### Oct 8\nFix B\n### Oct 8\nFix A\n"
        store.store(s,Response(s["url"],original,"text/markdown"),captured_at=NOW)
        store.store(s,Response(s["url"],updated,"text/markdown"),captured_at="2026-10-12T01:00:00+00:00")
        events=store.events()
        assert len(events)==2
        assert sorted(len(e["observations"]) for e in events)==[1,2]
        assert not any(e["title"]=="Fix A" and len(e["observations"])==1 for e in events)
    finally:
        store.close()


def test_joint_release_does_not_transitively_merge_two_distinct_releases(tmp_path):
    store=archive(tmp_path)
    try:
        for index,title in enumerate(("Introducing GPT-6.1 Sol","Introducing GPT-6 Astra","Introducing GPT-6.1 Sol and GPT-6 Astra")):
            s=source("news"+str(index),"https://example.org/feed/"+str(index))
            store.store(s,Response(s["url"],feed(title,"https://example.org/release/"+str(index)),"application/xml"),captured_at=NOW)
        assert len(store.events()) == 3
    finally:
        store.close()


def test_candidate_identity_binding_is_excluded_from_event_and_coverage(tmp_path):
    from getinfo.collectors.source_expansion import coverage_report
    store=archive(tmp_path)
    try:
        s={**source("feed","https://example.org/feed"),"entity_id":None}
        store.store(s,Response(s["url"],feed("New paper","https://arxiv.org/abs/2609.12345"),"application/xml"),captured_at=NOW)
        observation=store.observations()[0]
        store.service.journal.append("collector_entity_binding",observation["id"],{
            "observation_id":observation["id"],"entity_id":"fixture_alex","identity_state":"candidate"})
        assert store.events()[0]["entity_ids"] == []
        assert coverage_report([s],store,as_of=NOW)["sources"][0]["entity_linked_observations"] == 0
    finally:
        store.close()
