from __future__ import annotations

from datetime import date

import pytest

from getinfo.workbench.network import Response


def inventory():
    return {"inventory_version": "collector-source-expansion.v0.2", "automatic_scheduling": False,
            "organization": {"id": "org_openai", "sources": [
                {"id": "news", "url": "https://openai.com/news/rss.xml", "adapter": "feed", "entity_id": "org_openai", "classification": "product", "statement_role": "official_organization_statement"},
                {"id": "changelog", "url": "https://developers.openai.com/api/docs/changelog.md", "adapter": "changelog", "entity_id": "org_openai", "classification": "product", "statement_role": "official_organization_statement"}]},
            "people": [], "discovery": {"max_followed_articles": 0, "max_candidates_per_target": 4,
                                            "max_author_candidates_per_provider": 3, "max_papers_per_author": 2}}


def fixture_fetch(url, **kwargs):
    if url.endswith("robots.txt"):
        return Response(url,b"User-agent: *\nAllow: /\n","text/plain")
    if url.endswith("rss.xml"):
        return Response(url,b'''<rss><channel><item><title>Introducing GPT-6.1 Sol</title><link>https://openai.com/index/sol</link><pubDate>Tue, 29 Sep 2026 10:00:00 GMT</pubDate><category>Release</category></item></channel></rss>''',"application/xml")
    return Response(url,b"# Changelog\n## September, 2026\n### Sep 29\nReleased GPT-6.1 Sol (`gpt-6.1-sol`).", "text/markdown")


def test_manual_pilot_and_zero_network_replay_have_identical_data(tmp_path):
    from getinfo.collectors.source_expansion_pilot import run_pilot
    first = run_pilot(tmp_path, inventory=inventory(), start=date(2026,7,14), end=date(2026,10,12),
                      fetcher=fixture_fetch, min_interval=0, dataset="synthetic", max_requests=10)
    assert len(first["data"]["events"]) == 1
    assert first["data"]["events"][0]["deduplicated_source_count"] == 2
    assert first["data"]["dataset_class"] == "synthetic"
    assert first["data"]["automatic_scheduling"] is False
    def forbidden(*args,**kwargs):
        pytest.fail("Offline replay must not use network")
    replay = run_pilot(tmp_path, inventory=inventory(), start=date(2026,7,14), end=date(2026,10,12),
                       fetcher=forbidden, min_interval=0, dataset="synthetic", max_requests=10, replay=True)
    assert replay["data"] == first["data"]
    assert replay["run"]["network_requests_this_invocation"] == 0


def test_pilot_rejects_existing_output_without_explicit_replay_or_resume(tmp_path):
    from getinfo.collectors.source_expansion_pilot import run_pilot
    run_pilot(tmp_path, inventory=inventory(), start=date(2026,7,14),end=date(2026,10,12),
              fetcher=fixture_fetch,min_interval=0,dataset="synthetic")
    with pytest.raises(ValueError,match="existing"):
        run_pilot(tmp_path, inventory=inventory(), start=date(2026,7,14),end=date(2026,10,12),
                  fetcher=fixture_fetch,min_interval=0,dataset="synthetic")


def test_replay_rejects_changed_inventory_or_date_scope(tmp_path):
    from getinfo.collectors.source_expansion_pilot import run_pilot
    run_pilot(tmp_path, inventory=inventory(), start=date(2026,7,14),end=date(2026,10,12),
              fetcher=fixture_fetch,min_interval=0,dataset="synthetic")
    changed = inventory()
    changed["organization"]["sources"][0]["url"] += "?different=1"
    with pytest.raises(ValueError,match="scope"):
        run_pilot(tmp_path, inventory=changed,start=date(2026,7,14),end=date(2026,10,12),
                  fetcher=fixture_fetch,min_interval=0,dataset="synthetic",replay=True)


def test_budget_limited_replay_preserves_original_failure_reason(tmp_path):
    from getinfo.collectors.source_expansion_pilot import run_pilot
    first=run_pilot(tmp_path,inventory=inventory(),start=date(2026,7,14),end=date(2026,10,12),
                    fetcher=fixture_fetch,min_interval=0,dataset="synthetic",max_requests=2)
    def forbidden(*args,**kwargs):
        pytest.fail("No network during replay")
    second=run_pilot(tmp_path,inventory=inventory(),start=date(2026,7,14),end=date(2026,10,12),
                     fetcher=forbidden,min_interval=0,dataset="synthetic",max_requests=2,replay=True)
    assert second["data"] == first["data"]
    assert second["run"]["network_requests_this_invocation"] == 0


def test_verified_receipts_can_be_rederived_without_rewriting_original_archive(tmp_path):
    from getinfo.collectors.source_expansion_pilot import run_pilot
    root, derived = tmp_path/"original", tmp_path/"derived"
    first=run_pilot(root,inventory=inventory(),start=date(2026,7,14),end=date(2026,10,12),
                    fetcher=fixture_fetch,min_interval=0,dataset="synthetic")
    original=(root/"manifest.json").read_bytes()
    transport_receipt=(root/"transport/receipt.json").read_bytes()
    def forbidden(*args,**kwargs):
        pytest.fail("Re-derivation must reuse receipts")
    second=run_pilot(root,derived_output=derived,inventory=inventory(),start=date(2026,7,14),end=date(2026,10,12),
                     fetcher=forbidden,min_interval=0,dataset="synthetic",replay=True)
    assert first["data"] == second["data"]
    assert (root/"manifest.json").read_bytes() == original
    assert (root/"transport/receipt.json").read_bytes() == transport_receipt
    assert (derived/"manifest.json").exists()


def test_openalex_owned_work_anchor_enables_exact_author_papers_not_name_only(tmp_path):
    import json
    from getinfo.collectors.source_expansion_pilot import run_pilot
    config=inventory()
    config["organization"]["sources"]=[]
    config["people"]=[{"key":"alex","name":"Alex Researcher","entity_id":"fixture_alex","homepage":"https://example.org/alex"}]
    def fetcher(url,**kwargs):
        if url.endswith("robots.txt"):
            return Response(url,b"User-agent: *\nAllow: /", "text/plain")
        if url=="https://example.org/alex":
            return Response(url,b'<h2>Publications</h2><li>Exact paper. Alex Researcher, Blake Scientist. <a href="https://arxiv.org/abs/2406.12045">paper</a></li>',"text/html")
        if "semanticscholar" in url:
            from getinfo.workbench.network import FetchError
            raise FetchError("response_headers","HTTP 429")
        if "/authors?" in url:
            return Response(url,b'{"results":[{"id":"https://openalex.org/A999","display_name":"Alex Researcher"}]}',"application/json")
        recent="authorships.author.id" in url
        body={"results":[{"id":"https://openalex.org/W2" if recent else "https://openalex.org/W1", "title":"New paper" if recent else "Exact paper",
              "doi":"https://doi.org/10.48550/arXiv.2609.12345" if recent else "https://doi.org/10.48550/arXiv.2406.12045",
              "publication_date":"2026-09-01" if recent else "2024-06-17",
              "authorships":[{"author":{"display_name":"Alex Researcher","id":"https://openalex.org/A123"}}]}]}
        return Response(url,json.dumps(body).encode(),"application/json")
    result=run_pilot(tmp_path,inventory=config,start=date(2026,7,14),end=date(2026,10,12),fetcher=fetcher,min_interval=0,dataset="synthetic")
    links=result["data"]["paper_identity_links"]
    assert len(links)==2 and {r["author_id"] for r in links} == {"https://openalex.org/A123"}
    assert len(result["data"]["entity_bindings"])==1
    assert links[1]["identity_state"] == "candidate"
    assert links[1]["match_basis"] == "provider_author_cluster_requires_per_paper_confirmation"
    assert result["data"]["author_identity_candidates"][0]["identity_state"] == "candidate"
    assert result["data"]["canonical_facts_modified"] is False


def test_offline_export_validator_detects_dangling_versions_and_bad_source_hashes(tmp_path):
    import json
    import runpy
    from pathlib import Path
    from getinfo.collectors.source_expansion_pilot import run_pilot
    validate=runpy.run_path(str(Path(__file__).resolve().parents[1]/"scripts/validate_source_expansion.py"))["validate"]
    run_pilot(tmp_path,inventory=inventory(),start=date(2026,7,14),end=date(2026,10,12),
              fetcher=fixture_fetch,min_interval=0,dataset="synthetic")
    (tmp_path/"protected-state.json").write_text(json.dumps({"protected_unchanged":True}))
    assert validate(tmp_path,tmp_path/"transport")["integrity_status"] == "PASS"
    path=tmp_path/"manifest.json"
    packet=json.loads(path.read_text())
    packet["data"]["events"][0]["source_versions"][0]["version_id"]="missing_version"
    packet["data"]["provenance_records"][0]["sha256"]="not_a_valid_hash"
    path.write_text(json.dumps(packet))
    result=validate(tmp_path,tmp_path/"transport")
    assert result["integrity_status"] == "FAIL"
    assert any("event source reference" in error for error in result["errors"])
    assert any("Source-record hash mismatch" in error for error in result["errors"])
