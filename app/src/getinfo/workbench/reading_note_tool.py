"""Human-requested, literal reading extracts in the isolated demo database."""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, UUID4

from .reading_stream import PageRef, ReadingStream, ReadingStreamContextRequest, workspace_path


class NoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requestId: UUID4
    active: PageRef
    other: PageRef


def _literal_prefix(text, limit=320):
    text = text.strip()
    if len(text) <= limit:
        return text
    # Only cut the source text; do not add an ellipsis to the quote locator.
    ends = [m.end() for m in re.finditer(r"""(?:[。！？]|[.!?](?=\s|$))["'”’）)]*""", text[:limit])]
    if ends:
        return text[:ends[-1]]
    words = list(re.finditer(r"\s+", text[:limit + 1]))
    return text[:words[-1].start() if words else limit].rstrip()


def _excerpt(item):
    parser = MarkdownIt()
    for section in item["sections"]:
        body = section["body"]
        lines = body.splitlines(keepends=True)
        tokens = parser.parse(body)
        for i, token in enumerate(tokens):
            if token.type != "paragraph_open" or not token.map:
                continue
            # Keep a contiguous literal from a paragraph, never a heading, code
            # fence, image alt, or link destination reconstructed by the renderer.
            paragraph = "".join(lines[token.map[0]:token.map[1]])
            runs = [c.content for c in tokens[i + 1].children or () if c.type == "text"]
            for run in sorted(runs, key=len, reverse=True):
                quote = _literal_prefix(run)
                if (not any(ch.isalnum() for ch in quote) or quote not in paragraph
                        or body.find(quote) != body.rfind(quote)):
                    continue
                return dict(itemId=item["id"], versionId=item["versionId"], title=item["title"],
                            sectionId=section["id"], heading=section["heading"], quote=quote)
    raise HTTPException(422, "No uniquely locatable paragraph excerpt in this version")


def install_note_tool(app, stream: ReadingStream, prefix: str):
    """Mounted only by the demo; its local-session middleware guards both routes."""
    if stream.store.root != workspace_path():
        raise ValueError("Reading notes require the isolated reading-stream workspace")
    with stream.store.connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS wb_stream_note (
            id TEXT PRIMARY KEY NOT NULL, request_id TEXT NOT NULL UNIQUE, document TEXT NOT NULL
        )""")

    @app.post(prefix + "/tools/note")
    def create_note(request: NoteRequest):
        refs = [request.active, request.other]
        with stream.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT document FROM wb_stream_note WHERE request_id=?",
                                  (str(request.requestId),)).fetchone()
            if existing:
                note = json.loads(existing[0])
                if [(e["itemId"], e["versionId"]) for e in note["excerpts"]] != [(r.itemId, r.versionId) for r in refs]:
                    raise HTTPException(409, "Request ID already used for a different selection")
                return note
            context = stream.context(ReadingStreamContextRequest(active=request.active, open=[request.other], includeOpen=True))
            if not context.open:
                raise HTTPException(422, "Choose a second distinct open version")
            excerpts = [_excerpt(stream.by_id[ref.itemId]) for ref in refs]
            note = dict(id=str(uuid4()), title="资料笺：" + " / ".join(e["title"] for e in excerpts),
                        kind="reading_extract", creationMode="local_excerpt", modelUsed=False,
                        createdAt=datetime.now(timezone.utc).isoformat(), excerpts=excerpts)
            db.execute("INSERT INTO wb_stream_note(id, request_id, document) VALUES(?,?,?)",
                       (note["id"], str(request.requestId), json.dumps(note, ensure_ascii=False)))
            return note

    @app.get(prefix + "/notes/{note_id}")
    def read_note(note_id: UUID, request: Request):
        # The demo boundary authenticates this cookie. A typed URL can carry
        # the cookie too; only the workbench client sends its session header.
        token = request.headers.get("x-workbench-token", "")
        cookie = request.cookies.get("reading_stream_session", "")
        if not token or not secrets.compare_digest(token.encode(), cookie.encode()):
            raise HTTPException(403, "Open this note in the local Reader")
        with stream.store.connection() as db:
            row = db.execute("SELECT document FROM wb_stream_note WHERE id=?", (str(note_id),)).fetchone()
        if not row:
            raise HTTPException(404, "Note not found")
        return json.loads(row[0])
