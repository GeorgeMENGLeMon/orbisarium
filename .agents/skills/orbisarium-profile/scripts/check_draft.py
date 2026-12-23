"""Offline shape and cross-reference checks for an unreviewed profile draft."""
import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strings(values):
    return isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)


def fields(obj, *keys):
    require(isinstance(obj, dict) and strings([obj.get(k) for k in keys]), f"Missing text in {keys}")


def check(draft):
    require(draft["schema"] == 1 and draft["status"] == "draft" and draft["humanReviewed"] is False,
            "Expected an unreviewed v1 draft")
    entity = draft["entity"]
    fields(entity, "id", "name", "kind", "scope")
    require(strings(entity["aliases"]), "Invalid aliases")
    kind = entity["kind"]
    require(kind in {"person", "organization", "concept"}, "Unknown kind")
    if kind == "concept":
        fields(entity, "include", "exclude", "question")
    if kind == "organization":
        fields(entity, "subtype")
    for name in ("sources", "relations", "signals", "hooks"):
        require(isinstance(draft[name], list), f"{name} should be a list")
    require(strings(draft["gaps"]), "Expected gaps list")
    require(draft["sources"] or draft["gaps"], "Document missing sources")
    sources = {}
    for src in draft["sources"]:
        fields(src, "id", "url", "basis", "checked", "role", "access")
        require(src["id"] not in sources, "Duplicate source ID")
        url = urlsplit(src["url"])
        require(url.scheme in {"http", "https"} and url.hostname and url.username is None,
                "Expected a web link without embedded credentials")
        date.fromisoformat(src["checked"])
        require(src["access"] in {"inspected", "blocked", "lead"}, "Unknown access")
        require(src["role"] in {"self", "institution", "appearance", "work", "index", "secondary"},
                "Unknown role")
        if {"versionId", "fingerprint", "locator"} & src.keys():
            fields(src, "versionId", "fingerprint", "locator")
        sources[src["id"]] = src
    for row in draft["relations"] + draft["signals"]:
        refs = row["evidence"]
        require(refs and strings(refs) and all(r in sources and sources[r]["access"] == "inspected" for r in refs),
                "Evidence must reference inspected sources")
    for edge in draft["relations"]:
        fields(edge, "from", "to", "predicate", "note")
        require(entity["id"] in (edge["from"], edge["to"]) and edge["from"] != edge["to"], "Invalid endpoints")
        require(edge["status"] in {"candidate", "source_claim"}, "Invalid relation status")
        if edge["predicate"] == "following":
            fields(edge, "platform", "observed")
            date.fromisoformat(edge["observed"])
    for row in draft["signals"]:
        fields(row, "summary", "reason")
        if row["published"] is not None:
            date.fromisoformat(row["published"])
    for hook in draft["hooks"]:
        fields(hook, "source", "mode", "match", "dedupe")
        require(hook["enabled"] is False, "Hooks must stay disabled")
        require(hook["source"] in sources, "Missing hook source")
        require(hook["mode"] in {"manual", "rss", "api", "appearance_search"}, "Unknown hook mode")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: check_draft.py <draft.json>")
    try:
        check(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f"Invalid draft: {error}")
    print("Draft checks passed. No truth, identity or permission verified. Nothing activated.")
