from __future__ import annotations

import pytest


def discover(html, **kwargs):
    from getinfo.collectors.person_source_discovery import discover_person_sources
    return discover_person_sources(
        "https://example.org/alex", html.encode(), "Alex Researcher", "person_alex", **kwargs
    )


def test_own_profiles_have_exact_homepage_link_provenance_not_guessed_handles():
    result = discover('''<html><header><a href="https://github.com/alex">GitHub</a>
      <a href="https://scholar.google.com/citations?user=ExactScholar123">Scholar</a>
      <a href="https://orcid.org/0000-0002-1825-0097" rel="me">ORCID</a>
      <a href="https://www.linkedin.com/in/alex-researcher">LinkedIn</a></header>
      <main><p>Collaborator <a href="https://github.com/other">Other Researcher</a></p></main></html>''')
    profiles = {row["platform"]: row for row in result["profiles"]}
    assert set(profiles) == {"github", "scholar", "orcid", "linkedin"}
    assert profiles["scholar"]["external_id"] == "ExactScholar123"
    assert profiles["linkedin"]["capture_policy"] == "link_only"
    assert all(row["evidence"]["homepage_url"] == "https://example.org/alex" for row in profiles.values())
    assert all(row["evidence"]["payload_sha256"] for row in profiles.values())
    assert result["affiliation_assertions"] == []
    assert not any("other" in row["url"] for row in result["profiles"])


def test_own_work_requires_authorship_context_and_keeps_talks_separate():
    result = discover('''<main><h2>Selected work</h2><ul>
      <li>Useful Paper. Alex Researcher, Blake Scientist. NeurIPS 2025.
      <a href="https://arxiv.org/abs/2501.12345v2">paper</a>
      <a href="https://www.youtube.com/watch?v=AbC123">talk</a></li>
      <li>Other Paper. Blake Scientist. <a href="https://arxiv.org/abs/2501.00001">paper</a></li>
      </ul></main>''')
    assert [row["identifiers"]["arxiv"] for row in result["owned_works"]] == ["2501.12345"]
    assert result["owned_works"][0]["authorship_basis"] == "homepage_named_authorship"
    assert len(result["talks"]) == 1
    assert result["talks"][0]["published_at"] is None


def test_unknown_end_or_stale_bio_never_produces_current_employment():
    result = discover('''<main>I was at OpenAI in 2023-2024.
      I am at Some Lab. (last updated: Feb 2025)</main>''')
    assert result["affiliation_assertions"] == []
    assert result["current_employment_confirmed"] is False
    assert result["homepage_updated_label"] == "Feb 2025"


def test_profile_links_without_ownership_context_remain_candidates():
    result = discover('<main><a href="https://x.com/another">Interesting researcher</a></main>')
    assert result["profiles"] == []
    assert result["linked_candidates"][0]["identity_state"] == "candidate"


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "http://127.0.0.1/profile", "https://user:secret@example.org/",
    "https://github.com/owner/project", "https://orcid.org/0000-0002-1825-0098",
])
def test_invalid_or_non_profile_links_are_not_canonical_profiles(url):
    result = discover(f'<header><a href="{url}" rel="me">Profile</a></header>')
    assert result["profiles"] == []


def test_author_name_search_is_never_identity_resolution():
    from getinfo.collectors.person_source_discovery import resolve_author_candidate
    candidate = {"author_id": "A1", "name": "Alex Researcher", "orcid": None}
    result = resolve_author_candidate(candidate, discover('<main>Alex Researcher</main>'))
    assert result["identity_state"] == "candidate"
    assert result["match_basis"] == "name_only_not_identity"


def test_exact_orcid_matches_but_conflicting_orcid_does_not():
    from getinfo.collectors.person_source_discovery import resolve_author_candidate
    person = discover('<header><a rel="me" href="https://orcid.org/0000-0002-1825-0097">ORCID</a></header>')
    good = resolve_author_candidate({"author_id": "A1", "name": "Alex Researcher", "orcid": "https://orcid.org/0000-0002-1825-0097"}, person)
    wrong = resolve_author_candidate({"author_id": "A2", "name": "Alex Researcher", "orcid": "0000-0001-5109-3700"}, person)
    assert good["identity_state"] == "supported" and good["match_basis"] == "exact_orcid"
    assert wrong["identity_state"] == "candidate"


def test_homepage_owned_paper_matches_exact_author_but_duplicate_names_are_ambiguous():
    from getinfo.collectors.person_source_discovery import link_owned_paper
    person = discover('''<h2>Publications</h2><li>Paper. Alex Researcher, Blake Scientist.
      <a href="https://arxiv.org/abs/2501.12345">paper</a></li>''')
    paper = {"identifiers": {"arxiv": "2501.12345"}, "authors": [
        {"name": "Alex Researcher", "author_id": "123"}, {"name": "Blake Scientist", "author_id": "456"}]}
    link = link_owned_paper(person, paper)
    assert link["entity_id"] == "person_alex" and link["author_id"] == "123"
    assert link["match_basis"] == "homepage_owned_work_and_exact_bibliographic_author"
    paper["authors"].append({"name": "Alex Researcher", "author_id": "789"})
    assert link_owned_paper(person, paper)["identity_state"] == "candidate"


def test_same_name_on_an_unlisted_paper_is_not_a_link():
    from getinfo.collectors.person_source_discovery import link_owned_paper
    person = discover('''<h2>Publications</h2><li>Alex Researcher.
      <a href="https://arxiv.org/abs/2501.12345">paper</a></li>''')
    paper = {"identifiers": {"arxiv": "2501.99999"}, "authors": [{"name": "Alex Researcher", "author_id": "123"}]}
    assert link_owned_paper(person, paper)["identity_state"] == "candidate"


def test_discovery_is_bounded_and_never_activates_sources():
    result = discover(''.join(f'<a rel="me" href="https://github.com/person{i}">GitHub</a>' for i in range(30)), limit=4)
    assert len(result["profiles"]) == 4 and result["truncated"] is True
    assert all(row["lifecycle_status"] == "candidate" for row in result["profiles"])


def test_duplicate_scholar_view_urls_are_one_profile_with_preserved_link_evidence():
    result=discover('''<header><a href="https://scholar.google.com/citations?user=Exact123&sortby=pubdate">Scholar</a>
      <a href="https://scholar.google.com/citations?user=Exact123">Scholar</a></header>''')
    assert len(result["profiles"]) == 1
    assert len(result["profiles"][0]["linked_variants"]) == 2


def test_reading_list_name_reference_is_not_an_owned_publication():
    result=discover('''<h2>Reading list</h2><li>I liked a paper by Alex Researcher.
      <a href="https://arxiv.org/abs/2501.12345">paper</a></li>''')
    assert result["owned_works"] == []


def test_collaborator_orcid_label_does_not_become_the_homepage_owners_orcid():
    result=discover('<li>Collaborator Blake <a href="https://orcid.org/0000-0002-1825-0097">ORCID</a></li>')
    assert result["profiles"] == []


@pytest.mark.parametrize("url", ["https://notarxiv.org/abs/2609.12345", "https://notdoi.org/10.1234/paper",
                                  "https://example.org/?url=https://arxiv.org/abs/2609.12345"])
def test_work_identity_rejects_lookalike_host_and_embedded_url(url):
    from getinfo.collectors.person_source_discovery import work_identifiers
    assert work_identifiers(url) == {}


def test_provider_cluster_only_new_paper_never_inherits_confirmed_person_identity():
    from getinfo.collectors.person_source_discovery import link_author_paper
    person=discover('''<h2>Publications</h2><li>Known paper. Alex Researcher.
      <a href="https://arxiv.org/abs/2501.12345">paper</a></li>''')
    paper={"identifiers":{"arxiv":"2609.12345"},"authors":[{"name":"Alex Researcher","author_id":"A123"}]}
    result=link_author_paper(person,paper,"A123")
    assert result["identity_state"] == "candidate"
    assert result["match_basis"] == "provider_author_cluster_requires_per_paper_confirmation"
    paper["identifiers"]["arxiv"]="2501.12345"
    assert link_author_paper(person,paper,"A123")["identity_state"] == "supported"


def test_collaborator_footer_and_recommended_paper_do_not_establish_owner_identity():
    result=discover('''<footer>Collaborator Blake <a href="https://orcid.org/0000-0002-1825-0097">ORCID</a></footer>
      <h2>Papers I recommend</h2><li>Alex Researcher recommends <a href="https://arxiv.org/abs/2501.12345">paper</a></li>''')
    assert result["profiles"] == [] and result["owned_works"] == []


def test_explicit_conflicting_orcid_cannot_be_overruled_by_one_owned_work():
    from getinfo.collectors.person_source_discovery import link_owned_paper
    person=discover('''<header><a href="https://orcid.org/0000-0002-1825-0097" rel="me">ORCID</a></header>
      <h2>Publications</h2><li>Alex Researcher <a href="https://arxiv.org/abs/2501.12345">paper</a></li>''')
    result=link_owned_paper(person,{"identifiers":{"arxiv":"2501.12345"},"authors":[{
        "name":"Alex Researcher","author_id":"A123","orcid":"0000-0001-5109-3700"}]})
    assert result["identity_state"] == "candidate" and result["match_basis"] == "conflicting_orcid"
