"""Evidence-preserving, bounded discovery from an explicitly verified homepage."""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

from bs4 import BeautifulSoup

from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.ingest import public_asset_url


def work_identifiers(value: str) -> dict[str, str]:
    value = str(value or "").strip()
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        if parts.scheme not in {"http", "https"} or parts.username or parts.password:
            return {}
        host = (parts.hostname or "").lower()
        if host in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
            match = re.fullmatch(r"/(?:abs|pdf)/(.+)", parts.path)
            value = unquote(match[1]) if match else ""
        elif host in {"doi.org", "dx.doi.org"}:
            value = unquote(parts.path.lstrip("/"))
        else:
            return {}
    result = {}
    arxiv = re.fullmatch(r"(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?", value, re.I)
    doi = re.fullmatch(r"(10\.\d{4,9}/[^\s?#]+)", value, re.I)
    if arxiv:
        result["arxiv"] = arxiv[1]
    if doi:
        result["doi"] = doi[1].lower().rstrip(".")
        declared = re.fullmatch(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?", result["doi"])
        if declared:
            result["arxiv"] = declared[1]
    return result


def _orcid(value):
    identifier = str(value or "").rstrip("/").split("/")[-1].upper()
    if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", identifier):
        return None
    digits = identifier.replace("-", "")
    total = 0
    for digit in digits[:-1]:
        total = (total + int(digit))*2
    check = (12 - total % 11) % 11
    return identifier if digits[-1] == ("X" if check == 10 else str(check)) else None


def _profile(url):
    parts = urlsplit(url)
    host, path = (parts.hostname or "").removeprefix("www."), parts.path.strip("/")
    if host == "scholar.google.com" and path == "citations":
        identifier = parse_qs(parts.query).get("user", [None])[0]
        return ("scholar", identifier) if identifier else (None, None)
    if host == "orcid.org":
        identifier = _orcid(path)
        return ("orcid", identifier) if identifier else (None, None)
    if host == "github.com" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", path):
        return "github", path
    if host == "linkedin.com" and re.fullmatch(r"in/[^/]+", path):
        return "linkedin", path[3:]
    if host in {"x.com", "twitter.com"} and re.fullmatch(r"[A-Za-z0-9_]{1,15}", path):
        return "x", path
    if host == "openalex.org" and re.fullmatch(r"A\d+", path):
        return "openalex", path
    if host == "semanticscholar.org" and re.fullmatch(r"author/(?:[^/]+/)?\d+", path):
        return "semantic_scholar", path.split("/")[-1]
    return None, None


def _name(value):
    return " ".join(str(value or "").casefold().split())


def discover_person_sources(homepage_url: str, payload: bytes, display_name: str,
                            entity_id: str | None, *, limit: int = 20) -> dict:
    if not 1 <= limit <= 100 or not public_asset_url(homepage_url, homepage_url):
        raise ValueError("Bounded public homepage required")
    soup = BeautifulSoup(payload, "html.parser")
    for node in soup.select("script,style,template,noscript"):
        node.decompose()
    text = soup.get_text(" ", strip=True)
    if not text or (len(text) < 400 and any(term in text.casefold() for term in
                                         ("sign in to continue", "verify you are human", "just a moment", "captcha"))):
        raise ValueError("Empty, login or challenge homepage")
    profiles, works, talks, candidates, seen, profile_by_id = [], [], [], [], set(), {}
    truncated = False
    for ordinal, link in enumerate(soup.select("a[href]")):
        url = public_asset_url(homepage_url, link.get("href"))
        if not url:
            continue
        url = canonicalize_url(url)
        if url in seen:
            continue
        seen.add(url)
        evidence = {"homepage_url": homepage_url, "payload_sha256": hashlib.sha256(payload).hexdigest(),
                    "link_ordinal": ordinal, "href": link["href"], "label": link.get_text(" ", strip=True)}
        platform, identifier = _profile(url)
        context = link.find_parent("li") or link.find_parent("p") or link.parent
        context_text = context.get_text(" ", strip=True)
        label = _name(link.get("aria-label") or link.get("title") or evidence["label"])
        profile_label = not label or label in {"github", "scholar", "google scholar", "publications", "linkedin", "orcid", "twitter", "x", "𝕏/twitter", "other"}
        third_party = bool(re.search(r"\b(?:collaborator|coauthor|co-author|recommend|recommended|friend|colleague)\b", context_text, re.I))
        owned = ("me" in (link.get("rel") or [])
                 or profile_label and (bool(link.find_parent(["header", "footer", "nav"]))
                 or any("social" in c for ancestor in link.parents
                        for c in (ancestor.get("class", []) if hasattr(ancestor, "get") else [])))) and not third_party
        if platform and owned:
            identity = (platform, identifier.casefold() if platform in {"github", "x"} else identifier)
            if identity in profile_by_id:
                profile_by_id[identity]["linked_variants"].append({"url": url, "evidence": evidence})
                continue
            if len(profiles) >= limit:
                truncated = True
                continue
            canonical = "https://scholar.google.com/citations?"+urlencode({"user": identifier}) if platform == "scholar" else url
            row = {"platform": platform, "url": canonical, "external_id": identifier,
                             "entity_id": entity_id, "identity_state": "homepage_link_supported",
                             "evidence": evidence, "lifecycle_status": "candidate",
                             "capture_policy": "link_only" if platform in {"scholar", "linkedin", "x"} else "manual_public",
                             "linked_variants": [{"url": url, "evidence": evidence}],
                             "current_employment_confirmed": False}
            profiles.append(row)
            profile_by_id[identity] = row
            continue
        identifiers = work_identifiers(url)
        heading = link.find_previous(["h1", "h2", "h3", "h4"])
        section = _name(heading.get_text(" ", strip=True)) if heading else ""
        publication_section = bool(re.search(r"\b(?:publications?|papers?|selected work|research work)\b", section)) and not re.search(
            r"\b(?:recommend|recommended|reading|read|references?|citations?|favorites?)\b", section)
        if identifiers and publication_section and _name(display_name) in _name(context_text):
            if len(works) < limit:
                works.append({"url": url, "identifiers": identifiers,
                              "authorship_basis": "homepage_named_authorship", "evidence": evidence,
                              "context": context_text[:3000], "published_at": None,
                              "venue_mentions": re.findall(r"(?:ICLR|ICML|NeurIPS|CVPR|ACL|EMNLP|TMLR)\s+20\d{2}", context_text),
                              "affiliation_current": False})
            else:
                truncated = True
        if urlsplit(url).hostname in {"youtube.com", "www.youtube.com", "youtu.be", "www.bilibili.com", "bilibili.com"}:
            if len(talks) < limit:
                talks.append({"url": url, "title": evidence["label"], "published_at": None,
                              "evidence": evidence, "role": "homepage_linked_talk_not_claimed_transcript"})
        if len(candidates) < limit:
            candidates.append({"url": url, "label": evidence["label"], "identity_state": "candidate",
                               "lifecycle_status": "candidate", "evidence": evidence,
                               "role": "linked_reference_not_confirmed_person_profile"})
    update = re.search(r"last updated\s*:\s*([A-Za-z]+\s+\d{4})", text, re.I)
    return {"entity_id": entity_id, "display_name": display_name, "homepage_url": homepage_url,
            "homepage_payload_sha256": hashlib.sha256(payload).hexdigest(), "profiles": profiles,
            "owned_works": works, "talks": talks, "linked_candidates": candidates,
            "homepage_updated_label": update[1] if update else None,
            "affiliation_assertions": [], "current_employment_confirmed": False, "truncated": truncated}


def resolve_author_candidate(candidate: dict, person: dict) -> dict:
    result = {**candidate, "entity_id": person["entity_id"], "identity_state": "candidate",
              "match_basis": "name_only_not_identity", "employment_assertions": []}
    expected = {row["external_id"] for row in person["profiles"] if row["platform"] == "orcid"}
    actual = _orcid(candidate.get("orcid"))
    if actual and actual in expected:
        result.update(identity_state="supported", match_basis="exact_orcid",
                      evidence=[row["evidence"] for row in person["profiles"] if row["platform"] == "orcid" and row["external_id"] == actual])
    elif actual and expected:
        result["match_basis"] = "conflicting_orcid"
    return result


def link_owned_paper(person: dict, paper: dict) -> dict:
    base = {"entity_id": person["entity_id"], "identity_state": "candidate",
            "match_basis": "no_exact_homepage_owned_work", "author_id": None, "employment_assertions": []}
    identifiers = paper.get("identifiers", {})
    owned = [work for work in person["owned_works"] if any(
        identifiers.get(key) == value for key, value in work["identifiers"].items())]
    if not owned:
        return base
    matches = [author for author in paper.get("authors", []) if _name(author.get("name")) == _name(person["display_name"])]
    if len(matches) != 1 or not matches[0].get("author_id"):
        return {**base, "match_basis": "ambiguous_or_missing_bibliographic_author"}
    expected = {row["external_id"] for row in person["profiles"] if row["platform"] == "orcid"}
    actual = _orcid(matches[0].get("orcid"))
    if expected and actual and actual not in expected:
        return {**base, "match_basis": "conflicting_orcid"}
    return {**base, "identity_state": "supported", "author_id": matches[0]["author_id"],
            "match_basis": "homepage_owned_work_and_exact_bibliographic_author",
            "evidence": [work["evidence"] for work in owned],
            "paper_identifiers": identifiers, "author_record": matches[0],
            "paper_source_locator": paper.get("record_locator"),
            "current_employment_confirmed": False}


def link_author_paper(person: dict, paper: dict, provider_author_id: str) -> dict:
    matches = [author for author in paper.get("authors", []) if str(author.get("author_id")) == str(provider_author_id)]
    if len(matches) != 1 or _name(matches[0].get("name")) != _name(person["display_name"]):
        return {"entity_id": person["entity_id"], "author_id": provider_author_id, "identity_state": "candidate",
                "match_basis": "ambiguous_or_conflicting_provider_byline", "employment_assertions": []}
    own = link_owned_paper(person, paper)
    if own["identity_state"] == "supported" and str(own["author_id"]) == str(provider_author_id):
        return own
    # Bibliographic author clusters can mix people. One known work is not a licence
    # to bind every later paper; each new work needs its own identity evidence.
    return {"entity_id": person["entity_id"], "author_id": provider_author_id, "identity_state": "candidate",
            "match_basis": "provider_author_cluster_requires_per_paper_confirmation",
            "employment_assertions": [], "current_employment_confirmed": False}
