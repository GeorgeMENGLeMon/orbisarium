"""Private working copies of version-bound, locally authored Reader articles."""
from __future__ import annotations

import json

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .reading_stream import PageRef, workspace_path


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    heading: str
    body: str

    @field_validator("heading", "body")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Section headings and bodies cannot be blank")
        return value


class SaveCopy(PageRef):
    model_config = ConfigDict(extra="forbid", strict=True)
    baseRevision: int = Field(ge=0)
    sections: list[Section] = Field(min_length=1)


def install_editorial_routes(app, stream, prefix):
    if stream.store.root != workspace_path():
        raise ValueError("Editorial copies require the isolated reading-stream workspace")
    with stream.store.connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS wb_stream_editorial_copy (
            item_id TEXT NOT NULL, version_id TEXT NOT NULL, revision INTEGER NOT NULL,
            sections TEXT NOT NULL, PRIMARY KEY (item_id, version_id))""")

    def resolve(page):
        item = stream.exact_item(page)
        if not (item["kind"] in {"report", "idea"} and item["id"] == "editorial-" + item["kind"]
                and item["publisher"] == "Orbisarium" and item["url"] is None):
            raise HTTPException(403, "Only locally authored Report and Idea pages have working copies")
        return item

    def current(db, item):
        row = db.execute("SELECT revision, sections FROM wb_stream_editorial_copy WHERE item_id=? AND version_id=?",
                         (item["id"], item["versionId"])).fetchone()
        return dict(itemId=item["id"], versionId=item["versionId"], revision=row["revision"] if row else 0,
                    sections=json.loads(row["sections"]) if row else item["sections"])

    @app.post(prefix + "/editorial/read")
    def read_editorial_copy(page: PageRef):
        item = resolve(page)
        with stream.store.connection() as db:
            return current(db, item)

    @app.post(prefix + "/editorial/save")
    def save_editorial_copy(change: SaveCopy):
        item = resolve(change)
        if [s.id for s in change.sections] != [s["id"] for s in item["sections"]]:
            raise HTTPException(422, "The published section identities and order must be retained")
        sections = [s.model_dump() for s in change.sections]
        with stream.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = current(db, item)
            if previous["revision"] != change.baseRevision:
                raise HTTPException(409, "本地稿已有新版；当前修改未保存。")
            if sections == previous["sections"]:
                return previous
            revision = previous["revision"] + 1
            db.execute("""INSERT INTO wb_stream_editorial_copy (item_id, version_id, revision, sections)
                       VALUES (?, ?, ?, ?) ON CONFLICT (item_id, version_id) DO UPDATE SET
                       revision=excluded.revision, sections=excluded.sections""",
                       (item["id"], item["versionId"], revision, json.dumps(sections, ensure_ascii=False)))
            return {**previous, "revision": revision, "sections": sections}
