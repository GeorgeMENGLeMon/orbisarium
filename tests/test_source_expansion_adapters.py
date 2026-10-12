from __future__ import annotations

import json

import pytest


def parse(adapter, payload, url="https://openai.com/news/rss.xml"):
    from getinfo.collectors.source_expansion_adapters import parse_source
    return parse_source(adapter, url, payload, entity_id="org_openai")


def test_rss_categories_are_preserved_and_announcements_are_not_all_research():
    result = parse("feed", b'''<rss><channel>
      <item><title>Research result</title><link>https://openai.com/index/research</link><category>Research</category><pubDate>Mon, 05 Oct 2026 10:00:00 GMT</pubDate></item>
      <item><title>Introducing GPT-6.1 Sol</title><link>https://openai.com/index/sol</link><category>Release</category><pubDate>Tue, 29 Sep 2026 10:00:00 GMT</pubDate></item>
      <item><title>Leadership change</title><link>https://openai.com/index/leader</link><category>Company</category></item>
      </channel></rss>''')
    assert [row["classification"] for row in result["items"]] == ["research", "product", "organizational_announcements"]
    assert all(row["full_text_available"] is False for row in result["items"])
    assert result["items"][2]["published_at"] is None
    assert "release:org_openai:model:gpt-6.1-sol:2026-09-29" in result["items"][1]["event_keys"]


def test_atom_author_and_publication_date_do_not_fall_back_to_fetch_or_update_date():
    result = parse("feed", b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>A work</title><link href="https://example.org/work"/><updated>2026-10-12T01:00:00Z</updated>
      <author><name>Alex Researcher</name></author></entry></feed>''')
    assert result["items"][0]["published_at"] is None
    assert result["items"][0]["updated_at"] == "2026-10-12T01:00:00+00:00"


def test_changelog_splits_dated_entries_and_does_not_merge_later_feature_with_model_release():
    result = parse("changelog", b'''# Changelog
## October, 2026
### Oct 8
Added faster mode for `gpt-6.1-sol`.
## September, 2026
### Sep 29
Released [GPT-6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol) (`gpt-6.1-sol`).
### Sep 29
Added faster mode for `gpt-6-astra`.
''', "https://developers.openai.com/api/docs/changelog.md")
    assert len(result["items"]) == 3
    assert result["items"][0]["published_at"] == "2026-10-08"
    assert "release:org_openai:model:gpt-6.1-sol:2026-09-29" in result["items"][1]["event_keys"]
    assert not any(key.startswith("release:") for key in result["items"][0]["event_keys"])
    assert result["items"][0]["record_locator"] != result["items"][1]["record_locator"]


def test_github_release_and_commit_use_structured_identity_not_bare_title():
    releases = parse("github_releases", json.dumps([{"id": 7, "tag_name": "v1", "name": "First", "html_url": "https://github.com/openai/example/releases/tag/v1", "published_at": "2026-10-01T00:00:00Z", "body": "Release notes"}]).encode(), "https://api.github.com/repos/openai/example/releases")
    commits = parse("github_commits", json.dumps([{"sha": "a"*40, "html_url": "https://github.com/openai/example/commit/"+"a"*40, "commit": {"message": "First", "committer": {"date": "2026-10-02T00:00:00Z"}}}]).encode(), "https://api.github.com/repos/openai/example/commits")
    assert releases["items"][0]["classification"] == "engineering"
    assert releases["items"][0]["event_keys"] != commits["items"][0]["event_keys"]
    assert commits["items"][0]["published_at"] is None
    assert commits["items"][0]["updated_at"] == "2026-10-02T00:00:00+00:00"


def test_openalex_and_semantic_scholar_keep_author_ids_and_work_identifiers():
    oa = parse("openalex_works", json.dumps({"results": [{"id": "https://openalex.org/W1", "title": "Paper", "doi": "https://doi.org/10.1234/paper", "publication_date": "2026-09-01", "authorships": [{"author": {"id": "https://openalex.org/A1", "display_name": "Alex Researcher", "orcid": None}, "institutions": [{"display_name": "Old University"}]}]}]}).encode(), "https://api.openalex.org/works")
    ss = parse("semantic_paper", json.dumps({"paperId": "p1", "title": "Paper", "externalIds": {"ArXiv": "2609.12345", "DOI": "10.1234/paper"}, "publicationDate": "2026-09-01", "authors": [{"authorId": "123", "name": "Alex Researcher"}]}).encode(), "https://api.semanticscholar.org/graph/v1/paper/ArXiv:2609.12345")
    assert oa["items"][0]["authors"][0]["author_id"] == "https://openalex.org/A1"
    assert oa["items"][0]["employment_assertions"] == []
    assert ss["items"][0]["identifiers"]["arxiv"] == "2609.12345"
    assert set(oa["items"][0]["event_keys"]) & set(ss["items"][0]["event_keys"])


def test_repository_candidates_must_belong_to_the_exact_official_owner():
    result = parse("github_repositories", json.dumps([
      {"id": 1, "full_name": "openai/example", "html_url": "https://github.com/openai/example", "owner": {"login": "openai"}, "description": "Tooling"},
      {"id": 2, "full_name": "fake/openai", "html_url": "https://github.com/fake/openai", "owner": {"login": "fake"}}
    ]).encode(), "https://api.github.com/orgs/openai/repos")
    assert [row["url"] for row in result["discovered_sources"]] == ["https://github.com/openai/example"]
    assert result["discovered_sources"][0]["lifecycle_status"] == "candidate"


def test_youtube_atom_is_metadata_and_never_a_video_capture():
    result = parse("youtube_feed", b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <id>yt:video:abc</id><title>Research talk</title><link href="https://www.youtube.com/watch?v=abc"/>
      <published>2026-09-01T10:00:00Z</published></entry></feed>''', "https://www.youtube.com/feeds/videos.xml?channel_id=exact")
    assert result["items"][0]["classification"] == "people_talks"
    assert result["items"][0]["full_text_available"] is False
    assert result["items"][0]["media_downloaded"] is False


def test_developer_article_reads_its_visible_date_and_author():
    result = parse("article", ('''<html><head><title>Useful technical post</title></head><main>
      <span class="text-default font-medium">Sep 11, 2026</span><div><span>Author:</span> Eric Example</div>
      <article><p>'''+"A substantive technical mechanism. "*35+'''</p><img src="/figure.png"/></article>
      </main></html>''').encode(), "https://developers.openai.com/blog/example")
    assert result["items"][0]["published_at"] == "2026-09-11"
    assert result["items"][0]["authors"][0]["name"] == "Eric Example"
    assert result["items"][0]["full_text_available"] is True
    assert result["items"][0]["images"][0]["url"] == "https://developers.openai.com/figure.png"


@pytest.mark.parametrize("payload", [b'<html><title>Login</title><body>Sign in to continue</body></html>', b'<html><body></body></html>'])
def test_html_login_and_shell_are_not_successful_full_text(payload):
    with pytest.raises(ValueError):
        parse("article", payload, "https://developers.openai.com/blog/blocked")


def test_unsafe_xml_declarations_are_rejected():
    with pytest.raises(ValueError, match="Unsafe XML"):
        parse("feed", b'<!DOCTYPE rss [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss/>')


def test_person_homepage_adapter_returns_discovery_not_pretend_news():
    from getinfo.collectors.source_expansion_adapters import parse_source
    result = parse_source("person_homepage", "https://example.org/alex", b'<header><a rel="me" href="https://github.com/alex">GitHub</a></header>',
                          entity_id="person_alex", display_name="Alex Researcher")
    assert result["items"] == []
    assert result["person_discovery"]["profiles"][0]["external_id"] == "alex"
    assert result["whole_source_complete"] is False


def test_article_discovers_research_artifact_sources_without_activating_them():
    payload=("<html><head><title>Mechanism</title></head><article><p>"+"Detailed mechanism. "*30+
             '<a href="https://github.com/openai/example">Code</a><a href="https://arxiv.org/abs/2609.12345">Paper</a></p></article></html>').encode()
    result=parse("article",payload,"https://developers.openai.com/blog/example")
    assert {row["url"] for row in result["discovered_sources"]} == {"https://github.com/openai/example","https://arxiv.org/abs/2609.12345"}
    assert all(row["lifecycle_status"] == "candidate" for row in result["discovered_sources"])


def test_user_provided_plain_text_is_not_a_fake_network_capture():
    from getinfo.collectors.source_expansion_adapters import parse_source
    result=parse_source("user_material","https://example.org/authorized",("# User-provided article\n\n"+"Authorized original text. "*20).encode(),content_type="text/plain")
    assert result["items"][0]["capture_basis"] == "explicit_user_material"
    assert result["items"][0]["published_at"] is None


def test_metadata_and_cross_links_do_not_confirm_current_affiliation():
    person = parse("openalex_authors",b'{"results":[{"id":"https://openalex.org/A1","display_name":"Alex","last_known_institutions":[{"display_name":"Company"}]}]}',"https://api.openalex.org/authors")
    assert person["author_candidates"][0]["employment_assertions"] == []


def test_release_comparison_model_is_not_a_second_released_model():
    result = parse("changelog", b"# Changelog\n## September, 2026\n### Sep 29\nReleased GPT-6.1 Sol for work at a lower cost than GPT-6 Astra.\n", "https://developers.openai.com/api/docs/changelog.md")
    keys = result["items"][0]["event_keys"]
    assert "release:org_openai:model:gpt-6.1-sol:2026-09-29" in keys
    assert not any("model:gpt-6-astra" in key for key in keys)


def test_public_youtube_channel_metadata_is_not_pretend_video_full_text():
    from getinfo.collectors.source_expansion_adapters import parse_source
    data={"metadata":{"channelMetadataRenderer":{"externalId":"UCExact", "title":"OpenAI", "channelUrl":"https://www.youtube.com/channel/UCExact"}},
          "contents":{"videoRenderer":{"videoId":"exactVideo", "title":{"runs":[{"text":"Research talk"}]},"publishedTimeText":{"simpleText":"2 days ago"}}}}
    payload=('<html><script>var ytInitialData = '+json.dumps(data)+';</script></html>').encode()
    result=parse_source("index","https://www.youtube.com/@OpenAI",payload,entity_id="org_openai",default_classification="people_talks")
    assert result["youtube_channel"]["channel_id"] == "UCExact"
    assert result["items"][0]["url"] == "https://www.youtube.com/watch?v=exactVideo"
    assert result["items"][0]["published_at"] is None
    assert result["items"][0]["full_text_available"] is False
    assert result["items"][0]["published_label"] == "2 days ago"
    assert result["items"][0]["entity_id"] is None


def test_openalex_doi_can_supply_declared_arxiv_id_not_an_invented_one():
    result=parse("openalex_works",b'{"results":[{"id":"https://openalex.org/W1","title":"Paper","doi":"https://doi.org/10.48550/arXiv.2406.12045","publication_date":"2024-06-17","authorships":[]}]}',"https://api.openalex.org/works")
    assert result["items"][0]["identifiers"]["arxiv"] == "2406.12045"


def test_location_doi_cannot_overwrite_primary_work_identity():
    result=parse("openalex_works",b'{"results":[{"id":"https://openalex.org/W1","title":"Paper","doi":"https://doi.org/10.48550/arXiv.2406.12045","locations":[{"landing_page_url":"https://doi.org/10.5281/zenodo.123"}],"authorships":[]}]}',"https://api.openalex.org/works")
    assert result["items"][0]["identifiers"]["doi"] == "10.48550/arxiv.2406.12045"
    assert result["items"][0]["location_identifiers"][0]["identifiers"]["doi"] == "10.5281/zenodo.123"


def test_semantic_provider_pagination_is_retained_and_reported_as_partial():
    result=parse("semantic_papers",b'{"data":[{"paperId":"p1","title":"Paper","authors":[]}],"next":1}',"https://api.semanticscholar.org/graph/v1/author/123/papers")
    assert result["truncated"] is True
    assert result["pagination"]["next"] == 1


def test_modern_youtube_lockup_retains_exact_video_and_owner_id_but_not_relative_date():
    from getinfo.collectors.source_expansion_adapters import parse_source
    data={"metadata":{"channelMetadataRenderer":{"externalId":"UCExact","title":"OpenAI"}},
          "contents":{"lockupViewModel":{"contentId":"exactVideo","contentType":"LOCKUP_CONTENT_TYPE_VIDEO",
            "metadata":{"lockupMetadataViewModel":{"title":{"content":"Technical talk"},
              "image":{"decoratedAvatarViewModel":{"rendererContext":{"commandContext":{"onTap":{
                "innertubeCommand":{"browseEndpoint":{"browseId":"UCExact"}}}}}}},
              "metadata":{"contentMetadataViewModel":{"metadataRows":[{"metadataParts":[{"text":{"content":"1d ago"}}]}]}}}}}}}
    payload=('<script>var ytInitialData = '+json.dumps(data)+';</script>').encode()
    result=parse_source("index","https://www.youtube.com/@OpenAI",payload,entity_id="org_openai")
    assert result["items"][0]["title"] == "Technical talk"
    assert result["items"][0]["owner_channel_id"] == "UCExact"
    assert result["items"][0]["entity_id"] == "org_openai"
    assert result["items"][0]["published_at"] is None
    assert result["items"][0]["published_label"] == "1d ago"


def test_unrecognized_xml_shell_cannot_be_an_empty_valid_feed():
    with pytest.raises(ValueError,match="feed"):
        parse("feed",b"<html><body>Login</body></html>")


@pytest.mark.parametrize("adapter",["openalex_authors","openalex_works","semantic_authors","semantic_papers","semantic_paper"])
def test_bibliographic_error_envelope_is_not_empty_success(adapter):
    with pytest.raises(ValueError,match="envelope"):
        parse(adapter,b'{"error":"service unavailable"}',"https://example.org/api")
