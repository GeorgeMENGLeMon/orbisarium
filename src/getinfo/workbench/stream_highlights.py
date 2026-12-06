"""Exact passage locators in the isolated Reader; no source writes or network."""
from __future__ import annotations

import hashlib
import json
from functools import cache
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Body, HTTPException
from markdown_it import MarkdownIt
from pydantic import Field, StrictInt

from getinfo.utils import utc_now
from .reading_stream import PageRef, workspace_path
from .store import annotation_blocks


class ListPassages(PageRef):
    op: Literal["list"]


class CreatePassage(PageRef):
    op: Literal["create"]
    sectionId: str = Field(pattern=r"^s[1-9][0-9]{0,8}$")
    blockId: str = Field(pattern=r"^line:[1-9][0-9]{0,8}$")
    blockHash: str = Field(pattern=r"^[0-9a-f]{64}$")
    startOffset: StrictInt = Field(ge=0)
    endOffset: StrictInt = Field(gt=0)
    quoteText: str = Field(min_length=1, max_length=5000)


class NotePrecondition(PageRef):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    expectedNote: str | None = Field(max_length=4000)


class DeletePassage(NotePrecondition):
    op: Literal["delete"]


class UpdatePassage(NotePrecondition):
    op: Literal["update"]
    note: str | None = Field(max_length=4000)


Command = Annotated[ListPassages | CreatePassage | UpdatePassage | DeletePassage, Body(discriminator="op")]


def _source_spans(body, sections):
    """Invert split_source_sections by Markdown line spans, never by searching for a quote."""
    lines = body.splitlines(keepends=True)
    tokens = MarkdownIt().parse(body)
    bounds, start, heading = [], 0, ""
    for i, token in enumerate(tokens):
        if token.type == "heading_open" and token.level == 0:
            begin, end = token.map
            if heading or "".join(lines[start:begin]).strip("\n"):
                bounds.append((start, begin))
            start, heading = end, tokens[i + 1].content
    bounds.append((start, len(lines)))
    if len(sections) != len(bounds):
        raise HTTPException(409, "Source section boundaries differ from this edition")
    result = {}
    for section, (start, end) in zip(sections, bounds, strict=True):
        raw = "".join(lines[start:end])
        if raw.strip("\n") != section["body"]:
            raise HTTPException(409, "Source section differs from this edition")
        first = start + len(raw) - len(raw.lstrip("\n"))
        for relative in range(1, len(section["body"].splitlines()) + 1):
            result[f"line:{first + relative}"] = (section["id"], f"line:{relative}")
    return result


def install_stream_highlights(app, stream, prefix):
    if stream.store.root != workspace_path():
        raise ValueError("Passage highlights require the isolated Reader")
    store = stream.store
    # Editorial items have no wb_items row. Do not fabricate a source or expose notes in stream.view().
    with store.connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS wb_editorial_highlight (
            id TEXT PRIMARY KEY, item_id TEXT NOT NULL, version_id TEXT NOT NULL,
            anchor TEXT NOT NULL, note TEXT)""")

    @cache
    def index(item_id):
        item = stream.by_id[item_id]
        sections = item["sections"]
        if item["kind"] in ("report", "idea"):
            blocks = {(s["id"], line): (line, text) for s in sections
                      for line, text in annotation_blocks(s["body"]).items()}
            return None, blocks, {}
        entry = store.reader(item_id)
        if entry["versionId"] != item["versionId"] or entry["bodyStatus"] != "available":
            raise HTTPException(409, "Source version unavailable")
        spans = _source_spans(entry["body"], sections)
        blocks = {spans[line]: (line, text) for line, text in annotation_blocks(entry["body"]).items()
                  if line in spans}
        return entry["bodyHash"], blocks, spans

    def listings(item, body_hash, blocks, spans):
        if body_hash:
            listings = store.annotations(item["id"])
            rows = []
            for key in ("active", "stale"):
                for a in listings[key]:
                    current = key == "active" and (a["versionId"], a["bodyHash"]) == (item["versionId"], body_hash)
                    section, line = spans.get(a["blockId"], (None, None)) if current else (None, None)
                    rows.append({**{k: a[k] for k in ("id", "versionId", "startOffset", "endOffset", "quoteText", "note")},
                                 "sectionId": section, "blockId": line, "stale": not current})
        else:
            with store.connection() as db:
                rows = [dict(**json.loads(a["anchor"]), id=a["id"], note=a["note"], versionId=a["version_id"],
                             stale=a["version_id"] != item["versionId"]) for a in db.execute(
                    "SELECT * FROM wb_editorial_highlight WHERE item_id=? ORDER BY rowid", (item["id"],))]
        for row in rows:
            block = blocks.get((row["sectionId"], row["blockId"]))
            row["blockText"] = block[1] if block and not row["stale"] else None
        return rows

    @app.post(prefix + "/highlights")
    def highlights(request: Command):
        item = stream.exact_item(request)
        body_hash, blocks, spans = index(item["id"])
        if isinstance(request, CreatePassage):
            block = blocks.get((request.sectionId, request.blockId))
            if not block or hashlib.sha256(block[1].encode()).hexdigest() != request.blockHash:
                raise HTTPException(409, "Rendered block does not match this source block")
            offsets = request.model_dump(include={"startOffset", "endOffset", "quoteText"})
            if body_hash:
                try:
                    store.create_annotation(item["id"], dict(**offsets, blockId=block[0], bodyHash=body_hash,
                                                            versionId=item["versionId"]))
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from exc
            else:
                raw = block[1].encode("utf-16-le")
                start, end = request.startOffset * 2, request.endOffset * 2
                if end > len(raw) or start >= end or raw[start:end] != request.quoteText.encode("utf-16-le"):
                    raise HTTPException(409, "Passage does not match this editorial version")
                with store.connection() as db:
                    db.execute("INSERT INTO wb_editorial_highlight VALUES(?,?,?,?,NULL)", (
                        uuid4().hex, item["id"], item["versionId"],
                        json.dumps(dict(**offsets, sectionId=request.sectionId, blockId=request.blockId))))
        elif isinstance(request, (UpdatePassage, DeletePassage)):
            with store.connection() as db:
                # Serialize with the formal store's writers; compare its actual note, not a sidecar revision.
                db.execute("BEGIN IMMEDIATE")
                owner = (request.id, request.itemId, request.versionId)
                if body_hash:
                    current = store.reader(request.itemId)
                    if (current["versionId"], current["bodyHash"]) != (request.versionId, body_hash):
                        raise HTTPException(404, "Highlight not on this version")
                    table, scope = "wb_annotations", "id=? AND event_id=? AND version_id=? AND body_hash=?"
                    owner += (body_hash,)
                else:
                    table, scope = "wb_editorial_highlight", "id=? AND item_id=? AND version_id=?"
                where = f" WHERE {scope} AND note IS ?"
                params = (*owner, request.expectedNote)
                if isinstance(request, DeletePassage):
                    result = db.execute(f"DELETE FROM {table}" + where, params)
                elif body_hash:
                    result = db.execute("UPDATE wb_annotations SET note=?, updated_at=?" + where,
                                        (request.note, utc_now(), *params))
                else:
                    result = db.execute("UPDATE wb_editorial_highlight SET note=?" + where, (request.note, *params))
                if not result.rowcount:
                    if db.execute(f"SELECT 1 FROM {table} WHERE {scope}", owner).fetchone():
                        raise HTTPException(409, "Highlight note changed since it was opened")
                    raise HTTPException(404, "Highlight not on this version")
        return listings(item, body_hash, blocks, spans)
