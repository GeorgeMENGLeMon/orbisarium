from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from getinfo.research_slice.journal import Journal
from getinfo.utils import utc_now

REVISION = "local_research_note_revision"
COMMAND = "local_research_note_command"
JOURNAL_ID = "read_slice_journal_grounded"


class RepresentationReference(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    representationId: str = Field(min_length=1, max_length=200)
    representationHash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")


class SourceReference(RepresentationReference):
    eventId: str = Field(min_length=1, max_length=200)
    versionId: str = Field(min_length=1, max_length=200)
    contentHash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")


class SaveNote(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    commandId: str
    noteId: str | None = Field(min_length=1, max_length=200)
    baseRevision: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=30000)
    sources: list[SourceReference] = Field(min_length=1, max_length=8)

    @field_validator("commandId")
    @classmethod
    def uuid_command(cls, value):
        UUID(value)
        return value

    @field_validator("title", "text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Nonblank user-authored text required")
        return value


class ResearchNotes:
    """Private manual drafts, separate from analysis, assertions and canonical facts.

    Only existing Dossier journal events are appended. Reads never create a
    journal, repair a source, or substitute a newer document version.
    """

    def __init__(self, store):
        self.store = store

    @staticmethod
    def _revision(conn, note_id, revision=None):
        params = [JOURNAL_ID, "read_slice." + REVISION, note_id]
        clause = ""
        if revision is not None:
            if type(revision) is not int or revision < 1:
                raise ValueError("Positive integer revision required")
            clause = " AND json_extract(payload_json, '$.record.note.revision')=?"
            params.append(revision)
        row = conn.execute(
            "SELECT payload_json FROM dossier_events WHERE dossier_id=? AND event_type=? "
            "AND json_extract(payload_json, '$.record.note.id')=?" + clause +
            " ORDER BY sequence_no DESC LIMIT 1", params,
        ).fetchone()
        if row is None:
            raise KeyError(note_id)
        return json.loads(row[0])["record"]["note"]

    def get(self, note_id, revision=None):
        with self.store.connection() as conn:
            return self._revision(conn, note_id, revision)

    def list(self):
        with self.store.connection() as conn:
            conn.execute("BEGIN")
            params = (JOURNAL_ID, "read_slice." + REVISION)
            latest = (
                "SELECT MAX(sequence_no) FROM dossier_events WHERE dossier_id=? AND event_type=? "
                "GROUP BY json_extract(payload_json, '$.record.note.id')"
            )
            total = conn.execute("SELECT COUNT(*) FROM (" + latest + ")", params).fetchone()[0]
            rows = conn.execute(
                "SELECT payload_json FROM dossier_events WHERE dossier_id=? AND sequence_no IN (" +
                latest + ") ORDER BY sequence_no DESC LIMIT 100", (JOURNAL_ID, *params),
            )
            return {"items": [json.loads(row[0])["record"]["note"] for row in rows], "total": total}

    def _source(self, conn, event_id, version_id, *, representation_id=None, representation_hash=None):
        if representation_id is not None or representation_hash is not None:
            try:
                RepresentationReference.model_validate({
                    "representationId": representation_id, "representationHash": representation_hash,
                })
            except ValidationError as exc:
                raise ValueError("Strict paired representation_id and representation_hash required") from exc
        row = conn.execute(
            "SELECT i.*,s.read,s.saved,s.position FROM wb_items i "
            "LEFT JOIN wb_read_state s ON s.event_id=i.id WHERE i.id=?", (event_id,),
        ).fetchone()
        if row is None:
            raise KeyError(event_id)
        repo = self.store.repository(conn)
        version = repo.get_original(version_id)
        if version.document_id != row["document_id"]:
            raise KeyError("Source version is not bound to this event")
        current = version.id == row["version_id"]
        # Repository convenience metadata can fall back to the current document
        # for legacy captures. Only the exact current row may fill metadata gaps.
        captured = version.raw.get("capture_metadata", {})
        metadata = version.raw.get("article_metadata", {})
        fallback = dict(row) if current else {}
        source = {
            "id": event_id, "title": captured.get("title") or fallback.get("title") or "Untitled source",
            "documentId": version.document_id, "versionId": version.id,
            "sourceUrl": version.source_url,
            "sourceLabel": captured.get("publisher") or fallback.get("source_label") or "Local source",
            "sourceId": row["source_id"] if current else None, "analysis": None,
            "author": captured.get("author") or fallback.get("author"),
            "publishedAt": metadata.get("published_at") or fallback.get("published_at"),
            "capturedAt": version.captured_at, "contentHash": version.content_sha256,
            "representationId": representation_id, "representationHash": representation_hash,
            "body": None, "bodyStatus": "missing", "bodyHash": None, "currentRepresentation": False,
            "state": {"read": bool(row["read"]), "saved": bool(row["saved"]), "position": 0},
            "entities": json.loads(row["entities_json"]) if current else [],
            "origin": row["origin"], "dataKind": "real", "currentVersion": current,
        }
        try:
            latest = repo.latest_clean_representation(version.document_id, version_id=version.id)
            if representation_id is None:
                if latest is None:
                    raise ValueError("Clean representation unavailable")
                representation_id, representation_hash = latest.id, latest.representation_sha256
                source.update(representationId=representation_id, representationHash=representation_hash)
            # There is no public representation metadata getter. Resolve the
            # exact row here; the repository still verifies its stored bytes.
            rep_row = conn.execute(
                "SELECT document_id,original_version_id,representation_type,representation_sha256 "
                "FROM source_document_representations_v2 WHERE id=?", (representation_id,),
            ).fetchone()
            if rep_row is None or (
                rep_row["document_id"] != version.document_id
                or rep_row["original_version_id"] != version.id
                or rep_row["representation_type"] != "clean_markdown"
                or rep_row["representation_sha256"] != representation_hash
            ):
                raise ValueError("Clean representation is missing or not bound to the requested source/hash")
            repo.read_original_bytes(version.id)
            body = repo.read_representation(representation_id)
            if not body.strip():
                raise ValueError("Clean representation is empty")
            body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
            if body_hash != representation_hash:
                raise ValueError("Clean representation bytes do not match the requested hash")
        except (OSError, KeyError, ValueError, RuntimeError):
            source["bodyError"] = "Stored original or clean representation is missing or unverifiable"
        else:
            source.update(body=body, bodyStatus="available", bodyHash=body_hash)
            source["currentRepresentation"] = bool(
                latest and latest.id == representation_id and latest.representation_sha256 == representation_hash
            )
            if current and source["currentRepresentation"]:
                source["state"]["position"] = row["position"] or 0
        return source

    def source(self, event_id, version_id, *, representation_id=None, representation_hash=None):
        with self.store.connection() as conn:
            conn.execute("BEGIN")
            return self._source(conn, event_id, version_id, representation_id=representation_id,
                                representation_hash=representation_hash)

    def save(self, payload):
        try:
            request = SaveNote.model_validate(payload)
        except ValidationError as exc:
            raise ValueError("Invalid research note command: " + str(exc)) from exc
        command_hash = hashlib.sha256(json.dumps(
            request.model_dump(), sort_keys=True, ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        with self.store.connection() as conn:
            # Reserve before reading command/base revision, including across
            # separate ResearchNotes instances and simultaneous HTTP requests.
            conn.execute("BEGIN IMMEDIATE")
            journal = Journal(conn, "grounded", utc_now)
            old_command = journal.get(COMMAND, request.commandId)
            if old_command is not None:
                if old_command["commandHash"] != command_hash:
                    raise ValueError("Research note commandId payload conflict")
                return self._revision(conn, old_command["noteId"], old_command["revision"])
            try:
                previous = self._revision(conn, request.noteId) if request.noteId is not None else None
            except KeyError as exc:
                raise ValueError("Unknown research note for requested base revision") from exc
            if request.baseRevision != (previous["revision"] if previous else 0):
                raise ValueError("Research note base revision conflict")
            if previous and any(not ref.get("representationId") or not ref.get("representationHash")
                                for ref in previous["sources"]):
                raise ValueError("Legacy note citations are read-only; create a new note with explicit representation pins")
            citations = []
            for ref in request.sources:
                try:
                    source = self._source(conn, ref.eventId, ref.versionId, representation_id=ref.representationId,
                                          representation_hash=ref.representationHash)
                except KeyError as exc:
                    raise ValueError("Unknown or unbound research note source") from exc
                if ref.contentHash != source["contentHash"]:
                    raise ValueError("Research note source content hash conflict")
                if source["bodyStatus"] != "available":
                    raise ValueError(source["bodyError"])
                citations.append({"eventId": ref.eventId, **{
                    key: source[key] for key in ("documentId", "versionId", "contentHash", "title",
                                                  "sourceUrl", "publishedAt", "capturedAt",
                                                  "representationId", "representationHash")}})
            now = utc_now()
            note = {
                "id": previous["id"] if previous else "note_" + uuid4().hex,
                "revision": request.baseRevision + 1, "title": request.title, "text": request.text,
                "sources": citations, "createdAt": previous["createdAt"] if previous else now,
                "updatedAt": now, "authorType": "user", "status": "draft",
                "canonicalMutation": False, "modelUsed": False,
            }
            journal.append(REVISION, f'{note["id"]}:{note["revision"]}', {
                "note": note, "privacyScope": "private", "kind": "manual_user_authored_draft",
            })
            journal.append(COMMAND, request.commandId, {
                "commandHash": command_hash, "noteId": note["id"], "revision": note["revision"],
                "privacyScope": "private", "kind": "manual_user_command",
            })
            return note


def install_routes(app, store):
    """Opt-in only; the host application's session/Origin middleware still applies."""
    from fastapi import Body, Query

    notes = ResearchNotes(store)
    prefix = "/api/v1/workbench/workpad"

    @app.get(prefix + "/capabilities")
    def capabilities():
        return {"enabled": True, "modelCalls": False, "collection": False, "canonicalWrites": False,
                "workspaceId": hashlib.sha256(str(store.root.resolve()).encode()).hexdigest()[:24]}

    @app.get(prefix + "/notes")
    def list_notes():
        return notes.list()

    @app.post(prefix + "/notes")
    def save_note(payload: Any = Body(...)):
        return notes.save(payload)

    @app.get(prefix + "/notes/{note_id}")
    def get_note(note_id: str, revision: int | None = Query(default=None)):
        return notes.get(note_id, revision)

    @app.get(prefix + "/sources/{event_id}/versions/{version_id}")
    def source(event_id: str, version_id: str, representation_id: str | None = Query(default=None),
               representation_hash: str | None = Query(default=None)):
        return notes.source(event_id, version_id, representation_id=representation_id,
                            representation_hash=representation_hash)
