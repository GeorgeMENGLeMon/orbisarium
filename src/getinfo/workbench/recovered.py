"""Explicit local-only reading intake; never imports claims or activates sources."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import unquote, urlsplit

from filelock import FileLock
from markdown_it import MarkdownIt

from getinfo.workbench.ingest import Article


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _file(root, relative):
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("Recovery file escapes packet")
    target = root
    for part in path.parts:
        target /= part
        if target.is_symlink():
            raise ValueError("Recovery symlinks are not allowed")
    if not target.is_file() or not target.resolve().is_relative_to(root):
        raise ValueError("Recovery file unavailable inside packet")
    if target.stat().st_size > 4_000_000:
        raise ValueError("Recovery reading file exceeds size limit")
    return target


def _links(text):
    for token in MarkdownIt().parse(text):
        for child in token.children or []:
            if child.type == "link_open":
                yield child.attrGet("href")


def import_recovery_packet(store, manifest: Path, *, apply=False):
    """Hash-preflight every allowlisted file before writing. Default is preview.

    Packet IDs are immutable import identities. A changed packet needs an explicit
    new ID; links therefore cannot drift to silently amended historical material.
    Interrupted intake can be repeated with exactly the same packet.
    """
    manifest = Path(manifest).expanduser()
    if manifest.is_symlink() or manifest.stat().st_size > 1_000_000:
        raise ValueError("Bounded regular packet manifest required")
    manifest = manifest.resolve()
    root = manifest.parent
    packet = json.loads(manifest.read_text(encoding="utf-8"))
    if packet.get("schemaVersion") != 1 or packet.get("privacyScope") != "private":
        raise ValueError("Only explicit private recovery packets are supported")
    packet_id = packet.get("packetId", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", packet_id):
        raise ValueError("Invalid packet ID")
    entries = packet.get("entries", [])
    if not 1 <= len(entries) <= 100:
        raise ValueError("Bounded recovery entry list required")
    packet_hash = _hash(json.dumps(packet, sort_keys=True, ensure_ascii=False).encode())
    prepared, by_path, ids = [], {}, set()
    for entry in entries:
        id_ = entry["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", id_) or id_ in ids:
            raise ValueError("Duplicate or invalid recovery identity")
        ids.add(id_)
        target = _file(root, entry["path"])
        relative = target.relative_to(root).as_posix()
        if relative in by_path:
            raise ValueError("Duplicate recovery path")
        payload = target.read_bytes()
        if _hash(payload) != entry["sha256"]:
            raise ValueError("Recovery input hash changed")
        if not entry.get("provenance") or not entry.get("kind") or not entry.get("title"):
            raise ValueError("Recovery provenance, kind and title required")
        url = f"getinformation://recovery/{packet_id}/{id_}"
        event_id = "norm_wb_" + _hash(url.encode())[:24]
        text = payload.decode("utf-8", errors="strict")
        if target.suffix == ".json":
            json.loads(text)
            text = "# " + entry["title"] + "\n\n```json\n" + text + "\n```\n"
        elif target.suffix not in {".md", ".txt"}:
            raise ValueError("Only recovered Markdown, text and JSON are supported")
        value = {"entry": entry, "path": relative, "url": url, "eventId": event_id,
                 "payload": payload, "text": text, "replacements": {}}
        prepared.append(value)
        by_path[relative] = value
    for value in prepared:
        unresolved = value["entry"].get("unresolvedLinks", [])
        if not isinstance(unresolved, list) or not all(isinstance(href, str) and len(href) <= 4096 for href in unresolved):
            raise ValueError("Explicit bounded unavailable-link list required")
        for href in _links(value["text"]):
            if href in unresolved:
                continue
            parsed = urlsplit(href)
            if parsed.scheme in {"http", "https", "mailto"}:
                continue
            if parsed.scheme or parsed.netloc or parsed.query or parsed.path.startswith("/"):
                raise ValueError("Unsafe recovery link")
            if not parsed.path:
                continue
            relative = posixpath.normpath((PurePosixPath(value["path"]).parent / unquote(parsed.path)).as_posix())
            if relative not in by_path:
                raise ValueError("Recovery link has no allowlisted local target: " + relative)
            destination = "?event=" + by_path[relative]["eventId"]
            value["replacements"][href] = destination
        body = value["text"]
        for href in unresolved:
            body = re.sub(r"\[([^\]]+)\]\(" + re.escape(href) + r"\)",
                lambda match: match[1] + " (historical attachment unavailable: `" + href.replace("`", "\\`") + "`)", body)
        for href, destination in value["replacements"].items():
            body = body.replace("](" + href + ")", "](" + destination + ")")
            body = body.replace("](<" + href + ">)", "](" + destination + ")")
        for href in _links(body):
            if not urlsplit(href).scheme and urlsplit(href).path:
                raise ValueError("Unsupported local link syntax; no partial reading intake")
        for relative in value["entry"].get("relatedPaths", []):
            if relative not in by_path:
                raise ValueError("Related reading target is not allowlisted")
            other = by_path[relative]
            body += "\n\n[" + other["entry"]["title"] + "](?event=" + other["eventId"] + ")\n"
        value["body"] = body
    with FileLock(str(store.root / "recovery-import.lock"), timeout=2):
        # Reject a changed manifest before updating even the first existing item.
        with store.connection() as conn:
            prefix = f"getinformation://recovery/{packet_id}/"
            prior = conn.execute("SELECT version_id FROM wb_items WHERE origin='historical_recovery' AND substr(url,1,?)=?",
                                 (len(prefix), prefix)).fetchall()
            if any(store.repository(conn).get_original(row[0]).raw.get("recovery", {}).get("packetSha256") != packet_hash
                   for row in prior):
                raise ValueError("Existing recovery packet is immutable; use a new packet ID")
            for value in prepared:
                old = conn.execute("SELECT version_id FROM wb_items WHERE url=?", (value["url"],)).fetchone()
                if old and store.repository(conn).get_original(old[0]).raw.get("recovery", {}).get("packetSha256") != packet_hash:
                    raise ValueError("Existing recovery packet is immutable; use a new packet ID")
        result = {"applied": apply, "packetId": packet_id, "packetSha256": packet_hash,
                  "privacyScope": "private", "canonicalMutation": False, "items": []}
        for value in prepared:
            entry = value["entry"]
            body = value["body"]
            body = ("> Historical recovery | Private local copy | " + entry["kind"]
                    + "\n> Not a new publication, independent verification or approved domain fact.\n\n" + body)
            body += "\n\n---\n\nInput SHA-256: `" + entry["sha256"] + "`\n\n"
            body += "Provenance (historical references, not newly verified):\n\n```json\n"
            body += json.dumps(entry["provenance"], ensure_ascii=False, indent=2) + "\n```\n"
            row = {"eventId": value["eventId"], "path": value["path"], "kind": entry["kind"],
                   "inputSha256": entry["sha256"], "title": entry["title"],
                   "unresolvedLinks": entry.get("unresolvedLinks", [])}
            if apply:
                article = Article(value["url"], entry["title"], body, value["payload"],
                                  "text/markdown" if Path(value["path"]).suffix == ".md" else "text/plain",
                                  source_label="Historical recovery / Private local", content_kind="historical_recovery")
                saved = store.save_article(article, origin="historical_recovery", privacy_scope="private",
                    recovery={"packetId": packet_id, "packetSha256": packet_hash,
                              "inputSha256": entry["sha256"], "inputPath": value["path"],
                              "kind": entry["kind"], "provenance": entry["provenance"],
                              "canonicalMutation": False})
                reader = store.reader(saved["id"])
                row.update(outcome=saved["outcome"], versionId=reader["versionId"],
                           bodyHash=reader["bodyHash"])
                with store.connection() as conn:
                    repo = store.repository(conn)
                    version = repo.get_original(reader["versionId"])
                    rep = repo.latest_clean_representation(version.document_id, version_id=version.id)
                    for relative in (version.object_path, rep.object_path):
                        (store.objects / relative).chmod(0o600)
            result["items"].append(row)
    return result
