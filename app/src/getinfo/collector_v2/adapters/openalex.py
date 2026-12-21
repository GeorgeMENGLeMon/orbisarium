"""OpenAlex / Semantic Scholar public works adapter extracting candidate co-author & citation edges."""
from __future__ import annotations

import json
import re
from typing import Any

from getinfo.collector_v2.adapters import CollectedEntry


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")[:48] or "unknown"


def _reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        for idx in idxs:
            if isinstance(idx, int):
                positions.append((idx, word))
    positions.sort(key=lambda pair: pair[0])
    return " ".join(word for _, word in positions)


def parse_openalex_works(
    payload: bytes,
    *,
    seed_entity_id: str | None = None,
    max_items: int = 10,
) -> list[CollectedEntry]:
    """Parse OpenAlex `/works` JSON and emit candidate co-author/citation edges (never auto-followed)."""
    raw = json.loads(payload.decode("utf-8"))
    works = raw.get("results") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    entries: list[CollectedEntry] = []

    for work in works[:max_items]:
        if not isinstance(work, dict):
            continue
        primary_loc = work.get("primary_location") or {}
        url = (
            (primary_loc.get("landing_page_url") if isinstance(primary_loc, dict) else None)
            or work.get("doi")
            or work.get("id")
        )
        if not url:
            continue
        url = str(url).strip()
        if url.startswith("10."):
            url = f"https://doi.org/{url}"
        title = str(work.get("display_name") or work.get("title") or url).strip()
        pub_date = str(work.get("publication_date") or work.get("publication_year") or "").strip() or None
        abstract = (
            str(work.get("abstract") or "").strip()
            or _reconstruct_openalex_abstract(work.get("abstract_inverted_index"))
        )

        authorships = work.get("authorships") or []
        author_names: list[str] = []
        cand_entities: list[dict[str, Any]] = []
        cand_edges: list[dict[str, Any]] = []

        for auth in authorships:
            if not isinstance(auth, dict):
                continue
            author_obj = auth.get("author") or {}
            name = str(author_obj.get("display_name") or "").strip()
            oa_id = str(author_obj.get("id") or "").strip()
            if not name:
                continue
            author_names.append(name)
            ent_id = f"oa_person_{_slug(oa_id.rsplit('/', 1)[-1] if oa_id else name)}"
            inst_names = [
                str(inst.get("display_name")).strip()
                for inst in (auth.get("institutions") or [])
                if isinstance(inst, dict) and inst.get("display_name")
            ]
            cand_entities.append({
                "entityId": ent_id,
                "entityType": "person",
                "canonicalName": name,
                "externalIds": {"openalex": oa_id} if oa_id else {},
                "note": f"OpenAlex authorship ({', '.join(inst_names)})" if inst_names else "OpenAlex authorship",
            })
            if seed_entity_id and ent_id != seed_entity_id:
                cand_edges.append({
                    "sourceEntityId": seed_entity_id,
                    "targetEntityId": ent_id,
                    "edgeType": "co_author",
                    "status": "candidate",
                    "isCollaboration": True,
                    "evidenceUrl": url,
                    "note": f"OpenAlex 公开论文《{title}》共同署名候选（需人工核验同名边界）",
                })

        cited_by_count = work.get("cited_by_count")
        referenced = work.get("referenced_works") or []
        body_lines = [abstract or title]
        if author_names:
            body_lines.append(f"Authors: {', '.join(author_names)}")
        if cited_by_count is not None:
            body_lines.append(f"OpenAlex snapshot cited_by_count: {cited_by_count} (snapshot_only)")

        entries.append(
            CollectedEntry(
                url=url,
                title=title,
                body="\n\n".join(body_lines),
                source_kind="openalex",
                author=", ".join(author_names) if author_names else None,
                published_at=pub_date,
                raw_payload=json.dumps(work, ensure_ascii=False).encode("utf-8"),
                raw_ext="json",
                metadata={
                    "openalexId": work.get("id"),
                    "doi": work.get("doi"),
                    "citedBySnapshot": cited_by_count,
                    "referencedWorksCount": len(referenced) if isinstance(referenced, list) else 0,
                },
                candidate_entities=cand_entities,
                candidate_edges=cand_edges,
            )
        )
    return entries
