"""GitHub Releases adapter supporting both public releases.atom and GitHub REST JSON."""
from __future__ import annotations

import json

from getinfo.collector_v2.adapters import CollectedEntry, strip_html
from getinfo.collector_v2.adapters.rss_atom import parse_rss_or_atom


def parse_github_releases(payload: bytes, *, max_items: int = 10) -> list[CollectedEntry]:
    trimmed = payload.lstrip()
    if trimmed.startswith(b"[") or trimmed.startswith(b"{"):
        data = json.loads(trimmed.decode("utf-8"))
        releases = data if isinstance(data, list) else [data]
        entries: list[CollectedEntry] = []
        for rel in releases[:max_items]:
            if not isinstance(rel, dict):
                continue
            url = str(rel.get("html_url") or rel.get("url") or "").strip()
            if not url:
                continue
            tag_name = str(rel.get("tag_name") or "").strip()
            name = str(rel.get("name") or tag_name or url).strip()
            body = str(rel.get("body") or name).strip()
            author_obj = rel.get("author") or {}
            author = str(author_obj.get("login") or "").strip() or None if isinstance(author_obj, dict) else None
            published = str(rel.get("published_at") or rel.get("created_at") or "").strip() or None
            entries.append(
                CollectedEntry(
                    url=url,
                    title=f"{name} ({tag_name})" if tag_name and tag_name not in name else name,
                    body=body,
                    source_kind="github_release",
                    author=author,
                    published_at=published,
                    raw_payload=json.dumps(rel, ensure_ascii=False).encode("utf-8"),
                    raw_ext="json",
                    metadata={
                        "tagName": tag_name or None,
                        "prerelease": bool(rel.get("prerelease", False)),
                        "draft": bool(rel.get("draft", False)),
                    },
                )
            )
        return entries

    # GitHub Releases Atom feed (https://github.com/<owner>/<repo>/releases.atom)
    atom_items = parse_rss_or_atom(payload, max_items=max_items, default_kind="github_release")
    out: list[CollectedEntry] = []
    for item in atom_items:
        tag_guess = item.url.rstrip("/").rsplit("/", 1)[-1] if "/releases/tag/" in item.url else None
        out.append(
            CollectedEntry(
                url=item.url,
                title=strip_html(item.title),
                body=item.body,
                source_kind="github_release",
                author=item.author,
                published_at=item.published_at,
                raw_payload=item.raw_payload,
                raw_ext="xml",
                metadata={**item.metadata, "tagName": tag_guess},
            )
        )
    return out
