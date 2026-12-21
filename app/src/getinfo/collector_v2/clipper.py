"""Local privacy-preserving clipper (`/api/ingest/clip`).

Strictly enforces `privacy_scope='private'` for community posts (Zhihu / X / local notes),
never bypasses anti-bot gates or stores login credentials, and acts purely as a local
interest sensor + public-link / entity-mention discovery trigger.
"""
from __future__ import annotations

import re
from typing import Any

from getinfo.collector_v2.normalize import canonicalize_v2_url, extract_public_links
from getinfo.collector_v2.store import CollectorV2Store
from getinfo.workbench.observatory import CURATED_DOSSIERS


def _known_entity_directory(store: CollectorV2Store) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for pid, dossier in CURATED_DOSSIERS.items():
        aliases = list(dossier.get("aliases") or [])
        name = str(dossier.get("name") or (aliases[0] if aliases else pid))
        by_id[pid] = {"entityId": pid, "name": name, "aliases": [name, *aliases]}
    for ent in store.list_entities():
        eid = ent["id"]
        if eid == "org_local_clips":
            continue
        aliases = [ent["canonicalName"], *(ent.get("aliases") or [])]
        if eid in by_id:
            by_id[eid]["aliases"] = list(dict.fromkeys(by_id[eid]["aliases"] + aliases))
        else:
            by_id[eid] = {"entityId": eid, "name": ent["canonicalName"], "aliases": aliases}
    return list(by_id.values())


def _match_entity_mentions(text: str, directory: list[dict[str, Any]]) -> list[dict[str, str]]:
    haystack_lower = text.lower()
    matched: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for item in directory:
        eid = item["entityId"]
        if eid in seen_ids:
            continue
        for alias in item["aliases"]:
            token = str(alias or "").strip()
            if not token:
                continue
            has_cjk = bool(re.search(r"[\u4e00-\u9fff]", token))
            if has_cjk:
                if len(token) < 2:
                    continue
                if token in text:
                    seen_ids.add(eid)
                    matched.append({
                        "entityId": eid,
                        "name": item["name"],
                        "matchReason": f"alias_mention:{token}",
                    })
                    break
            else:
                if len(token) < 4:
                    continue
                if re.search(rf"(?<![a-z0-9]){re.escape(token.lower())}(?![a-z0-9])", haystack_lower):
                    seen_ids.add(eid)
                    matched.append({
                        "entityId": eid,
                        "name": item["name"],
                        "matchReason": f"alias_mention:{token}",
                    })
                    break
    return matched


def ingest_local_clip(
    store: CollectorV2Store,
    *,
    url: str,
    title: str,
    body: str,
    platform: str = "other",
    author: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Ingest a user-pasted clip strictly as `privacy_scope='private'` into V2 overlay DB."""
    result = store.upsert_document_version(
        url=url,
        title=title,
        body=body,
        source_kind="clip",
        privacy_scope="private",
        author=author,
        publisher_entity_id="org_local_clips",
        channel_id="ch_local_clip_inbox",
        metadata={
            "platform": platform,
            "tags": [t.strip() for t in (tags or []) if t.strip()],
            "ingestedVia": "local_clip",
        },
    )

    public_links = extract_public_links(body, source_url=url)
    existing_urls: set[str] = set()
    with store.connection() as conn:
        for link in public_links:
            try:
                canon = canonicalize_v2_url(link["url"])
            except ValueError:
                continue
            row = conn.execute("SELECT 1 FROM documents WHERE canonical_url=?", (canon,)).fetchone()
            if row is not None:
                existing_urls.add(canon)

    extracted_links = [
        {
            "url": link["url"],
            "kind": link["kind"],
            "alreadyInLibrary": link["url"] in existing_urls,
        }
        for link in public_links
    ]

    directory = _known_entity_directory(store)
    mentioned = _match_entity_mentions(f"{title}\n{body}", directory)

    # Record non-public local interest trigger interaction (never promotes private text to public fact)
    store.record_interaction(
        action="save",
        document_id=result["documentId"],
        version_id=result["versionId"],
        context={
            "trigger": "local_clip",
            "platform": platform,
            "extractedLinkCount": len(extracted_links),
            "mentionedEntityIds": [m["entityId"] for m in mentioned],
        },
    )

    return {
        "documentId": result["documentId"],
        "canonicalUrl": result["canonicalUrl"],
        "versionId": result["versionId"],
        "versionNum": result["versionNum"],
        "dedupStatus": result["status"],
        "diffSummary": result["diffSummary"],
        "privacyScope": "private",
        "externalModelAllowed": False,
        "extractedPublicLinks": extracted_links,
        "mentionedEntities": mentioned,
    }
