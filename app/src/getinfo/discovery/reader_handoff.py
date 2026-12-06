"""Local receipts for three human-selected Reader citations, never execution jobs."""
from __future__ import annotations

import json
import os
import stat
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool


PREFIX = "/api/v1/workbench/investigations"
DEMO_PATH = Path("Library/Application Support/Orbisarium/Demos/forecast-reader-v1")
Nonblank = Annotated[str, Field(strict=True, pattern=r"\S")]


class ReaderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documentVersionId: Nonblank


class SelectedSource(BaseModel):
    key: Literal["agent", "initial", "revision"]
    eventId: Nonblank
    documentId: Nonblank
    versionId: Nonblank
    title: Nonblank
    quote: Nonblank


class Manifest(BaseModel):
    schema_version: int = Field(alias="schema", strict=True, ge=1, le=1)
    sources: list[SelectedSource] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def distinct_selections(self):
        for field in ("key", "eventId", "documentId", "versionId"):
            if len({getattr(source, field) for source in self.sources}) != 3:
                raise ValueError(f"Expected three distinct forecast demo {field} values")
        return self


def _isolated_manifest(root: Path) -> Manifest:
    expected = Path.home() / DEMO_PATH
    root = Path(root).expanduser()
    if root != expected or root.resolve() != expected:
        raise ValueError("Forecast demo requires the dedicated forecast-reader-v1 workspace")
    # This workspace has only three documents. Check for shared files before
    # opening SQLite, including on later requests after a move or replacement.
    for path in root.rglob("*"):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue  # A concurrent SQLite transaction can remove its journal.
        if not (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise ValueError("Forecast demo cannot use linked or special workspace files")
    if (root / ".orbisarium-public-reading-v1").exists():
        raise ValueError("Forecast demo cannot use a collection workspace")
    if not (root / "data/runtime.sqlite").is_file():
        raise FileNotFoundError("Forecast demo requires a prepared local database")
    path = root / "forecast-demo.json"
    if not path.is_file():
        raise FileNotFoundError("Forecast demo requires forecast-demo.json")
    return Manifest.model_validate_json(path.read_bytes())


def validate_workspace(root: Path) -> Manifest:
    try:
        return _isolated_manifest(root)
    except FileNotFoundError as exc:
        raise ValueError(str(exc)) from exc


class ReaderHandoffs:
    def __init__(self, store, manifest):
        self.store = store
        self.manifest = manifest
        with store.connection() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS wb_forecast_reader_handoffs (
                id TEXT PRIMARY KEY, document_version_id TEXT NOT NULL, bindings_json TEXT NOT NULL
            )""")

    def bindings(self, conn):
        repo = self.store.repository(conn)
        bindings = []
        for source in self.manifest.sources:
            item = conn.execute("""SELECT i.document_id, i.version_id, i.title FROM wb_items i
                                   JOIN wb_read_state s ON s.event_id=i.id WHERE i.id=?""",
                                (source.eventId,)).fetchone()
            if item is None:
                raise HTTPException(410, "Selected Reader event was removed")
            if tuple(item) != (source.documentId, source.versionId, source.title):
                raise HTTPException(409, "Selected Reader document, version or title changed")
            try:
                original = repo.get_original(source.versionId)
                if original.document_id != source.documentId or repo._version_id(
                    source.documentId, original.content_sha256
                ) != source.versionId:
                    raise HTTPException(409, "Original no longer matches the selected document version")
                repo.read_original_bytes(original.id)
                rep = repo.latest_clean_representation(source.documentId, version_id=original.id)
                if rep is None:
                    raise HTTPException(410, "Selected Reader body was removed")
                body = repo.read_representation(rep.id)
            except (FileNotFoundError, KeyError) as exc:
                raise HTTPException(410, "Selected Reader material was removed") from exc
            except (ValueError, RuntimeError) as exc:
                raise HTTPException(409, "Selected Reader material failed its integrity check") from exc
            start = body.find(source.quote)
            if start < 0 or body.find(source.quote, start + 1) >= 0:
                raise HTTPException(409, "Selected quote must match one exact passage in its Reader body")
            bindings.append({"citation": source.model_dump(exclude={"key"}), "key": source.key,
                             "contentHash": original.content_sha256, "bodyHash": rep.representation_sha256,
                             "startOffset": start, "endOffset": start + len(source.quote)})
        return bindings

    @staticmethod
    def receipt(run_id, version_id, bindings):
        return {"id": run_id, "status": "ready_no_model", "documentVersionId": version_id,
                "citationSelection": "manual", "citations": [b["citation"] for b in bindings]}

    def create(self, payload: ReaderRequest):
        if not any(s.versionId == payload.documentVersionId for s in self.manifest.sources):
            raise HTTPException(403, "Version is not selected in the forecast demo manifest")
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            bindings = self.bindings(conn)
            run_id = uuid.uuid4().hex
            conn.execute("INSERT INTO wb_forecast_reader_handoffs VALUES(?,?,?)",
                         (run_id, payload.documentVersionId, json.dumps(bindings, ensure_ascii=False)))
        return self.receipt(run_id, payload.documentVersionId, bindings)

    def detail(self, run_id: str):
        with self.store.connection() as conn:
            conn.execute("BEGIN")
            row = conn.execute("SELECT document_version_id, bindings_json FROM wb_forecast_reader_handoffs WHERE id=?",
                               (run_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Reader handoff not found")
            bindings = self.bindings(conn)
            if bindings != json.loads(row[1]):
                raise HTTPException(409, "Saved Reader handoff no longer matches the selected citations")
        return self.receipt(run_id, row[0], bindings)


def install_routes(app, store, manifest):
    handoffs = ReaderHandoffs(store, manifest)
    app.state.discovery_enabled = False
    database = store.db.stat()

    def check_workspace():
        if _isolated_manifest(store.root) != manifest or not os.path.samestat(database, store.db.stat()):
            raise ValueError("Prepared forecast demo workspace changed; reopen the workspace")

    @app.middleware("http")
    async def require_prepared_workspace(request: Request, call_next):
        if request.url.path.startswith("/api/") or request.url.path in {"/healthz", "/readyz"}:
            try:
                await run_in_threadpool(check_workspace)
            except FileNotFoundError:
                return JSONResponse({"error": {"message": "Forecast demo workspace files removed"}}, status_code=410)
            except ValueError:
                return JSONResponse({"error": {"message": "Forecast demo workspace changed or invalid"}}, status_code=409)
        return await call_next(request)

    @app.get(PREFIX + "/capabilities")
    def capabilities():
        return {"enabled": False, "readerHandoff": True, "citationSelection": "manual",
                "readable": False, "automaticScheduling": False}

    app.post(PREFIX, status_code=201)(handoffs.create)
    app.get(PREFIX + "/{run_id}")(handoffs.detail)
