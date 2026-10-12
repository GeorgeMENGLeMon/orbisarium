"""Small pure adapters. Parsing is not capture success, identity promotion or research verification."""
from __future__ import annotations

import io
import hashlib
import json
import re
from datetime import datetime
from urllib.parse import urlsplit

import yaml
from bs4 import BeautifulSoup
from pypdf import PdfReader

from getinfo.collectors.official_discovery import _xml, discover_index
from getinfo.collectors.person_source_discovery import discover_person_sources, work_identifiers
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.ingest import extract_article, extract_markdown, public_asset_url, published_date


ADAPTERS = {
    "feed", "youtube_feed", "index", "article", "markdown", "changelog", "pdf", "user_material", "person_homepage",
    "github_repositories", "github_commits", "github_releases", "cookbook",
    "openalex_authors", "openalex_works", "semantic_authors", "semantic_paper", "semantic_papers",
}


def classification(categories, fallback="unclassified"):
    labels = {str(c).strip().casefold() for c in categories}
    for choices, result in (
        ({"research", "publication", "paper"}, "research"),
        ({"engineering", "developer", "technical"}, "engineering"),
        ({"product", "release", "update"}, "product"),
        ({"company", "organization", "organizational", "announcements"}, "organizational_announcements"),
        ({"podcast", "talk", "people", "interview"}, "people_talks"),
    ):
        if choices & labels:
            return result
    return fallback


def _release_keys(title, text, date, entity):
    if entity != "org_openai" or not date:
        return []
    plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", title or text).strip()
    if not re.match(r"(?:introducing|released)\s+", plain, re.I):
        return []
    first = plain.split("\n\n", 1)[0]
    subject = re.split(r"\s+(?:for|with|at|which|that|our|a|an|is|are)\s+|[;\n]|,\s+(?!gpt\b)", first, maxsplit=1, flags=re.I)[0]
    models = re.findall(r"\bgpt[-\s]+(\d+(?:\.\d+)?)\s*[- ]\s*(sol|luna|astra)\b", subject, re.I)
    if len(models) == 1:
        # In an explicit joint title, the second family can share the GPT version.
        models += [(models[0][0], family) for family in re.findall(r"\band\s+(sol|luna|astra)\b", subject, re.I)]
    names = sorted({f"gpt-{number}-{family.lower()}" for number, family in models})
    if not names:
        return []
    # A joint release is one subject set, not aliases that bridge distinct releases.
    return [f"release:{entity}:model:{'+'.join(names)}:{date[:10]}"]


def _item(url, title, published_at=None, *, text="", kind="metadata", category="unclassified",
          locator="", entity_id=None, full_text=False, identifiers=None, authors=None,
          event_keys=None, updated_at=None, **extra):
    identifiers = identifiers or work_identifiers(url)
    keys = event_keys
    if keys is None:
        keys = [f"{key}:{value}" for key, value in identifiers.items()]
        if url:
            keys.append("uri:"+canonicalize_url(url))
        keys += _release_keys(title, text, published_at, entity_id)
    return {"url": url, "title": title, "published_at": published_at, "updated_at": updated_at,
            "date_precision": "timestamp" if published_at and "T" in published_at else "day" if published_at else "unknown",
            "text": text, "kind": kind, "classification": category, "record_locator": locator,
            "entity_id": entity_id, "authors": authors or [], "identifiers": identifiers,
            "event_keys": keys, "full_text_available": full_text, "media_downloaded": False,
            "employment_assertions": [], "images": [], **extra}


def _feed(payload, url, entity, *, youtube=False):
    root, atom = _xml(payload), "{http://www.w3.org/2005/Atom}"
    if root.tag not in {"rss", atom+"feed"}:
        raise ValueError("Expected an RSS/Atom feed envelope")
    items = []
    for index, entry in enumerate(root.findall("./channel/item")+root.findall(atom+"entry")):
        atom_entry = entry.tag.startswith(atom)
        prefix = atom if atom_entry else ""
        title = entry.findtext(prefix+"title") or ""
        links = entry.findall(prefix+"link")
        link = next((link for link in links if link.get("rel", "alternate") == "alternate"), None)
        target = public_asset_url(url, (link.get("href") or link.text) if link is not None else None)
        if not target:
            continue
        categories = [node.get("term") or node.text or "" for node in entry.findall(prefix+"category")]
        pub = published_date(entry.findtext(prefix+"published") if atom_entry else entry.findtext("pubDate"))
        updated = published_date(entry.findtext(prefix+"updated")) if atom_entry else None
        authors = [{"name": a.findtext(atom+"name"), "author_id": None} for a in entry.findall(atom+"author")]
        summary = entry.findtext(prefix+"summary") if atom_entry else entry.findtext("description")
        text = BeautifulSoup(summary or "", "html.parser").get_text(" ", strip=True)
        items.append(_item(target, title, pub, text=text, category="people_talks" if youtube else classification(categories),
                           locator=f"feed.entry[{index}]", entity_id=entity, updated_at=updated, authors=authors,
                           publication_source="feed.published" if atom_entry else "feed.pubDate",
                           original_categories=categories, kind="video_metadata" if youtube else "feed_metadata"))
    return items


def _changelog(payload, url, entity):
    text, year, current = payload.decode("utf-8"), None, None
    rows, block = [], []
    def finish():
        if not block or not current:
            return
        body = "\n".join(block).strip()
        if not body:
            return
        ordinal = len(rows)
        title = body.splitlines()[0][:240]
        # Category lines are not the release statement; inspect the first content paragraph.
        paragraphs = body.split("\n\n")
        statement = next((p for p in paragraphs if not re.match(r"^(?:Feature|Update|Fix|Deprecation)(?: ·|$)", p)), body)
        fingerprint = hashlib.sha256(" ".join(body.split()).encode()).hexdigest()
        keys = [f"entry:{canonicalize_url(url)}:{current}:{fingerprint}"]+_release_keys("", statement, current, entity)
        rows.append(_item(url+f"#entry-{current}-{ordinal}", title, current, text=body,
                          category="product", locator=f"markdown.entry[{ordinal}]", entity_id=entity,
                          kind="changelog_entry", full_text=True, event_keys=keys,
                          publication_source="dated_markdown_heading"))
    for line in text.splitlines():
        heading = re.fullmatch(r"##\s+[A-Za-z]+,?\s+(20\d{2})\s*", line)
        entry = re.fullmatch(r"###\s+([A-Z][a-z]{2})\s+(\d{1,2})\s*", line)
        if heading:
            finish(); block = []; current = None; year = heading[1]
        elif entry and year:
            finish(); block = []
            current = datetime.strptime(f"{entry[1]} {entry[2]} {year}", "%b %d %Y").date().isoformat()
        elif current:
            block.append(line)
    finish()
    return rows


def _youtube_index(payload, entity):
    text = payload.decode("utf-8", errors="replace")
    match = re.search(r'(?:var\s+)?ytInitialData\s*=\s*|window\["ytInitialData"\]\s*=\s*', text)
    if not match:
        return [], [], None
    try:
        data, _ = json.JSONDecoder().raw_decode(text[match.end():].lstrip())
    except (ValueError, TypeError):
        return [], [], None
    metadata = data.get("metadata", {}).get("channelMetadataRenderer", {})
    channel_id = metadata.get("externalId")
    if not isinstance(channel_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,80}", channel_id):
        return [], [], None
    channel = {"channel_id": channel_id, "title": metadata.get("title"),
               "url": "https://www.youtube.com/channel/"+channel_id,
               "record_locator": "/metadata/channelMetadataRenderer", "identity_basis": "public_channel_metadata"}
    sources = [{"url": "https://www.youtube.com/feeds/videos.xml?channel_id="+channel_id,
                "label": "Channel-declared ID RSS", "lifecycle_status": "candidate",
                "record_locator": channel["record_locator"], "role": "channel_metadata_link", "automatic_capture": False}]
    items, seen = [], set()
    def label(node):
        if not isinstance(node, dict):
            return ""
        return node.get("simpleText") or "".join(row.get("text", "") for row in node.get("runs", []))
    def visit(node, pointer=""):
        if isinstance(node, dict):
            video = node.get("videoRenderer")
            if isinstance(video, dict) and re.fullmatch(r"[A-Za-z0-9_-]{3,80}", video.get("videoId", "")):
                identifier = video["videoId"]
                if identifier not in seen:
                    seen.add(identifier)
                    items.append(_item("https://www.youtube.com/watch?v="+identifier, label(video.get("title")),
                        kind="video_metadata", category="people_talks", locator=pointer+"/videoRenderer",
                        published_label=label(video.get("publishedTimeText")),
                        owner_binding="unverified_listed_video_not_assumed_channel_owner"))
            lockup = node.get("lockupViewModel")
            if isinstance(lockup, dict) and lockup.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO":
                identifier = lockup.get("contentId", "")
                if re.fullmatch(r"[A-Za-z0-9_-]{3,80}", identifier) and identifier not in seen:
                    seen.add(identifier)
                    detail = lockup.get("metadata", {}).get("lockupMetadataViewModel", {})
                    command = detail.get("image", {}).get("decoratedAvatarViewModel", {}).get("rendererContext", {}).get(
                        "commandContext", {}).get("onTap", {}).get("innertubeCommand", {})
                    owner = command.get("browseEndpoint", {}).get("browseId")
                    texts = [part.get("text", {}).get("content", "") for row in detail.get("metadata", {}).get(
                        "contentMetadataViewModel", {}).get("metadataRows", []) for part in row.get("metadataParts", [])]
                    published_label = next((value for value in texts if re.search(r"\bago\b", value)), None)
                    items.append(_item("https://www.youtube.com/watch?v="+identifier,
                        detail.get("title", {}).get("content", ""), kind="video_metadata", category="people_talks",
                        locator=pointer+"/lockupViewModel", published_label=published_label, owner_channel_id=owner,
                        entity_id=entity if owner == channel_id else None,
                        owner_binding="exact_channel_id_in_video_byline" if owner == channel_id else "unverified_listed_video"))
            for key, child in node.items():
                visit(child, pointer+"/"+key)
        elif isinstance(node, list):
            for index, child in enumerate(node):
                visit(child, pointer+"/"+str(index))
    visit(data)
    return items, sources, channel


def _bibliographic(adapter, payload, url):
    data, rows, candidates = json.loads(payload), [], []
    field = "results" if adapter.startswith("openalex_") else "data"
    if (not isinstance(data, dict) or "error" in data or "errors" in data
            or adapter != "semantic_paper" and not isinstance(data.get(field), list)
            or adapter == "semantic_paper" and not (data.get("paperId") and data.get("title"))):
        raise ValueError("Expected successful bibliographic envelope")
    if adapter in {"openalex_authors", "semantic_authors"}:
        for index, author in enumerate(data.get("results", data.get("data", []))):
            candidates.append({"author_id": author.get("id") or author.get("authorId"),
                               "name": author.get("display_name") or author.get("name"),
                               "orcid": author.get("orcid") or (author.get("externalIds") or {}).get("ORCID"),
                               "external_ids": author.get("ids") or author.get("externalIds") or {},
                               "source_url": url, "record_locator": f"/{'results' if 'results' in data else 'data'}/{index}",
                               "identity_state": "candidate", "employment_assertions": []})
        return rows, candidates
    papers = data.get("results", data.get("data", [])) if adapter != "semantic_paper" else [data]
    for index, paper in enumerate(papers):
        if not isinstance(paper, dict) or not (paper.get("title") or paper.get("display_name")):
            continue
        identifiers, authors, location_identifiers = {}, [], []
        if adapter == "openalex_works":
            identifiers.update(work_identifiers(paper.get("doi")))
            for location in paper.get("locations", []):
                observed = work_identifiers(location.get("landing_page_url"))
                if observed:
                    location_identifiers.append({"url": location["landing_page_url"], "identifiers": observed})
                    for key, value in observed.items():
                        identifiers.setdefault(key, value)
            authors = [{"name": entry.get("author", {}).get("display_name"), "author_id": entry.get("author", {}).get("id"),
                        "orcid": entry.get("author", {}).get("orcid")} for entry in paper.get("authorships", [])]
            published = paper.get("publication_date")
            target = paper.get("id") or url
        else:
            ids = paper.get("externalIds") or {}
            for value in (ids.get("DOI"), ids.get("ArXiv")):
                identifiers.update(work_identifiers(value))
            authors = [{"name": a.get("name"), "author_id": a.get("authorId")} for a in paper.get("authors", [])]
            published = paper.get("publicationDate")
            target = paper.get("url") or ("https://www.semanticscholar.org/paper/"+paper["paperId"] if paper.get("paperId") else url)
        rows.append(_item(target, paper.get("title") or paper.get("display_name"), published,
                          text=paper.get("abstract") or "", kind="paper_metadata", category="research",
                          locator=f"/{'results' if adapter == 'openalex_works' else 'data'}/{index}" if adapter != "semantic_paper" else "",
                          identifiers=identifiers, authors=authors, publication_source="bibliographic_publication_date",
                          location_identifiers=location_identifiers,
                          source_record_id=paper.get("id") or paper.get("paperId")))
    return rows, candidates


def parse_source(adapter: str, url: str, payload: bytes, *, entity_id=None,
                 content_type=None, limit=250, default_classification="unclassified", display_name=None) -> dict:
    if adapter not in ADAPTERS or not 1 <= limit <= 1000:
        raise ValueError("Unknown adapter or unbounded item limit")
    items, sources, authors = [], [], []
    readable, person, channel, pagination = None, None, None, {}
    if adapter == "person_homepage":
        if not display_name:
            raise ValueError("Verified homepage owner name required")
        person = discover_person_sources(url, payload, display_name, entity_id, limit=min(limit, 20))
        soup = BeautifulSoup(payload, "html.parser")
        for node in soup.select("script,style,template,noscript"):
            node.decompose()
        readable = soup.get_text("\n", strip=True)
        sources = [{"url": row["url"], "label": row["platform"], "lifecycle_status": "candidate",
                    "role": "homepage_linked_profile", "identity_evidence": row["evidence"],
                    "capture_policy": row["capture_policy"]} for row in person["profiles"]]
    elif adapter in {"feed", "youtube_feed"}:
        items = _feed(payload, url, entity_id, youtube=adapter == "youtube_feed")
    elif adapter == "changelog":
        items = _changelog(payload, url, entity_id)
        readable = payload.decode("utf-8")
    elif adapter == "index":
        if (urlsplit(url).hostname or "").removeprefix("www.") == "youtube.com":
            items, sources, channel = _youtube_index(payload, entity_id)
        soup = BeautifulSoup(payload, "html.parser")
        for node in soup.select("a[href],link[rel=alternate]"):
            target = public_asset_url(url, node.get("href"))
            if not target or canonicalize_url(target) == canonicalize_url(url):
                continue
            host = urlsplit(target).hostname or ""
            path = urlsplit(target).path
            if (host == urlsplit(url).hostname and ("/blog/" in path or "/index/" in path)
                    or host in {"cdn.openai.com", "arxiv.org", "youtu.be", "www.youtube.com"}
                    or host == "github.com" and path.startswith("/openai/")):
                sources.append({"url": canonicalize_url(target), "label": node.get_text(" ", strip=True),
                                "lifecycle_status": "candidate", "record_locator": f"html.link[{len(sources)}]",
                                "role": "official_homepage_link_not_independent_evidence"})
        index_scope = {"paths": {urlsplit(url).hostname: ["/blog/", "/index/"]}}
        candidates, _ = discover_index(payload, url, index_scope)
        items += [_item(c.url, c.title, c.published_at, category=default_classification,
                       locator=f"html.article_link[{i}]", entity_id=entity_id,
                       publication_source=c.publication_source) for i, c in enumerate(candidates)]
    elif adapter in {"article", "markdown", "pdf", "user_material"}:
        if adapter == "pdf":
            document = PdfReader(io.BytesIO(payload))
            if len(document.pages) > 80:
                raise ValueError("PDF page budget exceeded")
            text = "\n\n".join(page.extract_text() or "" for page in document.pages)
            if len(text.strip()) < 200:
                raise ValueError("No usable PDF text")
            title = (document.metadata.title if document.metadata else None) or "Public PDF document"
            items = [_item(url, title, text=text, kind="pdf_document", category=default_classification,
                           full_text=True, entity_id=entity_id, locator="pdf.extracted_text")]
            readable = text
        else:
            if adapter == "markdown" or (adapter == "user_material" and any(kind in (content_type or "") for kind in ("markdown", "text/plain"))):
                article = extract_markdown(url, payload, content_type or "text/markdown")
            else:
                article = extract_article(url, payload, content_type or "text/html")
            published, author, basis = article.published_at, article.author, article.publication_source
            if urlsplit(url).hostname == "developers.openai.com" and "/blog/" in urlsplit(url).path:
                soup = BeautifulSoup(payload, "html.parser")
                for node in soup.select("main span.text-default.font-medium"):
                    text = node.get_text(" ", strip=True)
                    if re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", text):
                        published = datetime.strptime(text, "%b %d, %Y").date().isoformat()
                        basis = "html.main.visible_publication_date"
                author = next((node.parent.get_text(" ", strip=True).removeprefix("Author: ") for node in soup.select("main span")
                               if node.get_text(strip=True) == "Author:"), author)
            items = [_item(url, article.title, published, text=article.body, kind="article",
                           category=default_classification, entity_id=entity_id, full_text=True,
                           authors=[{"name": author, "author_id": None}] if author else [],
                           publication_source=basis, images=article.images, links=article.links,
                           locator="article.extracted_body", updated_at=article.updated_at)]
            if adapter == "user_material":
                items[0]["capture_basis"] = "explicit_user_material"
            readable = article.body
            for index, target in enumerate(article.links):
                host = (urlsplit(target).hostname or "").removeprefix("www.")
                if host in {"github.com", "arxiv.org", "doi.org", "cdn.openai.com", "youtube.com", "youtu.be"}:
                    sources.append({"url": canonicalize_url(target), "label": "Linked research/technical artifact",
                                    "lifecycle_status": "candidate", "record_locator": f"article.link[{index}]",
                                    "role": "linked_artifact_not_independent_corroboration"})
    elif adapter == "cookbook":
        data = yaml.safe_load(payload)
        rows = data if isinstance(data, list) else data.get("entries", [])
        for index, entry in enumerate(rows):
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            target = "https://cookbook.openai.com/"+str(entry.get("slug") or entry["path"].removesuffix(".ipynb").removesuffix(".md")).lstrip("/")
            items.append(_item(target, entry.get("title") or entry["path"], str(entry["date"]) if entry.get("date") else None,
                               category="engineering", kind="technical_catalog_metadata", entity_id=entity_id,
                               authors=[{"name": name, "author_id": None} for name in entry.get("authors", [])],
                               source_path=entry["path"], locator=f"yaml.entry[{index}]", publication_source="official_registry_date"))
    elif adapter.startswith("github_"):
        data = json.loads(payload)
        if not isinstance(data, list):
            raise ValueError("Expected GitHub list envelope")
        for index, entry in enumerate(data):
            if adapter == "github_repositories":
                if entry.get("owner", {}).get("login", "").casefold() != "openai" or not str(entry.get("html_url", "")).startswith("https://github.com/openai/"):
                    continue
                sources.append({"url": entry["html_url"], "repository": entry["full_name"], "record_locator": f"/{index}",
                                "lifecycle_status": "candidate", "identity_basis": "official_api_owner_exact",
                                "description": entry.get("description"), "role": "organization_repository"})
            elif adapter == "github_releases":
                target = entry["html_url"]
                items.append(_item(target, entry.get("name") or entry.get("tag_name") or "Release", published_date(entry.get("published_at")),
                                   text=entry.get("body") or "", kind="repository_release", category="engineering",
                                   entity_id=entity_id, full_text=bool(entry.get("body")), locator=f"/{index}",
                                   event_keys=["github_release:"+canonicalize_url(target)], tag=entry.get("tag_name"),
                                   publication_source="github_release.published_at"))
            else:
                target = entry["html_url"]
                items.append(_item(target, entry.get("commit", {}).get("message") or "Commit",
                                   kind="repository_commit_metadata", category="engineering", entity_id=entity_id,
                                   updated_at=published_date(entry.get("commit", {}).get("committer", {}).get("date")),
                                   locator=f"/{index}", event_keys=["github_commit:"+canonicalize_url(target)], commit_sha=entry["sha"],
                                   commit_date_is_publication_date=False))
    else:
        items, authors = _bibliographic(adapter, payload, url)
        data = json.loads(payload)
        meta = data.get("meta", {})
        pagination = {key: value for key, value in {
            "next": data.get("next"), "next_cursor": meta.get("next_cursor"),
            "total": data.get("total", meta.get("count")), "per_page": meta.get("per_page")
        }.items() if value is not None}
    unique_sources = {row["url"]: row for row in sources}
    partial = bool(pagination.get("next") is not None or pagination.get("next_cursor")
                   or pagination.get("total", 0) > len(items)+len(authors))
    if adapter.startswith("github_"):
        from urllib.parse import parse_qs
        size = int(parse_qs(urlsplit(url).query).get("per_page", [30])[0])
        pagination = {"page_size": size, "returned": len(data), "has_next_unverified": len(data) >= size}
        partial = pagination["has_next_unverified"]
    recognized = bool(items or sources or authors or readable or person or channel)
    if adapter in {"feed", "youtube_feed"} or adapter.startswith("github_") or adapter.startswith(("openalex_", "semantic_")):
        recognized = True  # A validated typed empty envelope is meaningful metadata, unlike an HTML shell.
    return {"adapter": adapter, "items": items[:limit], "discovered_sources": list(unique_sources.values())[:limit],
            "author_candidates": authors[:limit], "readable_text": readable,
            "total_discovered": len(items), "truncated": partial or max(len(items), len(unique_sources), len(authors)) > limit,
            "pagination": pagination, "metadata_available": recognized, "youtube_channel": channel,
            "person_discovery": person, "whole_source_complete": False, "canonical_facts_modified": False}
