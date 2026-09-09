from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from getinfo.source_documents.versioning import (
    CapturedPage,
    CleanRepresentation,
    DocumentDiff,
    DocumentVersion,
    PassageAnchor,
    semantic_text,
)
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _row_dict(cursor: Any, row: Sequence[Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


def _markdown_blocks(markdown: str) -> list[tuple[str, str, int, int, dict[str, Any]]]:
    lines = markdown.splitlines(keepends=True)
    blocks: list[tuple[str, str, int, int, dict[str, Any]]] = []
    index = 0
    offset = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            offset += len(line)
            index += 1
            continue
        start = offset
        if stripped.startswith("```") or stripped.startswith("~~~"):
            marker = stripped[:3]
            language = stripped[3:].strip()
            parts = [line]
            offset += len(line)
            index += 1
            while index < len(lines):
                current = lines[index]
                parts.append(current)
                offset += len(current)
                index += 1
                if current.strip().startswith(marker):
                    break
            blocks.append(
                ("code", "".join(parts).strip(), start, offset, {"language": language})
            )
            continue
        if re.match(r"^#{1,6}\s+", stripped):
            offset += len(line)
            index += 1
            blocks.append(("heading", stripped, start, offset, {}))
            continue
        parts = [line]
        offset += len(line)
        index += 1
        while index < len(lines):
            upcoming = lines[index]
            upcoming_stripped = upcoming.strip()
            if not upcoming_stripped:
                break
            if upcoming_stripped.startswith(("```", "~~~")) or re.match(
                r"^#{1,6}\s+", upcoming_stripped
            ):
                break
            parts.append(upcoming)
            offset += len(upcoming)
            index += 1
        text = "".join(parts).strip()
        block_type = (
            "list"
            if re.match(r"^(?:[-*+] |\d+[.)] )", text)
            else "quote"
            if text.startswith(">")
            else "paragraph"
        )
        blocks.append((block_type, text, start, offset, {}))
    return blocks


def _anchor_key(block_type: str, text: str, occurrence: int) -> str:
    text_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if block_type == "heading":
        heading = re.sub(r"^#{1,6}\s+", "", text).lower()
        slug = re.sub(r"[^a-z0-9]+", "-", heading).strip("-")[:48] or "heading"
        return f"heading-{slug}-{text_sha[:10]}-{occurrence}"
    return f"{block_type}-{text_sha[:16]}-{occurrence}"


class SourceDocumentRepository:
    def __init__(
        self,
        connection: Any,
        *,
        object_root: str | Path,
        dialect: str,
    ) -> None:
        self.connection = connection
        self.object_root = Path(object_root).expanduser().resolve()
        self.object_root.mkdir(parents=True, exist_ok=True)
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("dialect must be sqlite or postgres")
        self.dialect = dialect
        if dialect == "sqlite":
            self.connection.execute("PRAGMA foreign_keys = ON")

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            started = not self.connection.in_transaction
            if started:
                self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                if started:
                    self.connection.commit()
            except Exception:
                if started and self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return
        with self.connection.transaction():
            with self.connection.cursor() as cursor:
                yield cursor

    def _read_one(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> dict[str, Any] | None:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())
        with self.connection.cursor() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())

    def _object_relative_path(self, sha256: str, filename: str) -> Path:
        return Path("sha256") / sha256[:2] / sha256[2:4] / sha256 / filename

    def _write_object(self, relative_path: Path, payload: bytes) -> None:
        path = (self.object_root / relative_path).resolve()
        if not path.is_relative_to(self.object_root):
            raise ValueError("object path escapes object root")
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != hashlib.sha256(
                payload
            ).hexdigest():
                raise RuntimeError("content-addressed object hash conflict")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _document_id(canonical_url: str) -> str:
        digest = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:32]
        return f"source_document_v2_{digest}"

    @staticmethod
    def _version_id(document_id: str, content_sha256: str) -> str:
        digest = hashlib.sha256(
            f"{document_id}\0{content_sha256}".encode("utf-8")
        ).hexdigest()[:32]
        return f"source_document_version_{digest}"

    def _version(self, row: dict[str, Any]) -> DocumentVersion:
        document = self._read_one(
            "SELECT * FROM source_document_records_v2 WHERE id = ?",
            (row["document_id"],),
        )
        if document is None:
            raise RuntimeError("document metadata is missing for version")
        raw = _loads(row.get("raw_json"), {})
        metadata = raw.get("capture_metadata", {})

        def captured_value(name: str) -> Any:
            if name in metadata:
                return metadata[name]
            return document.get(name)

        return DocumentVersion(
            id=str(row["id"]),
            document_id=str(row["document_id"]),
            version_number=int(row["version_number"]),
            content_sha256=str(row["content_sha256"]),
            semantic_sha256=str(row["semantic_sha256"]),
            object_path=str(row["object_path"]),
            content_type=str(row["content_type"]),
            byte_count=int(row["byte_count"]),
            capture_method=str(row["capture_method"]),
            captured_at=str(row["captured_at"]),
            privacy_scope=str(row["privacy_scope"]),
            rights_basis=str(row["rights_basis"]),
            source_url=str(document["canonical_url"]),
            title=(
                str(captured_value("title"))
                if captured_value("title") is not None
                else None
            ),
            author=(
                str(captured_value("author"))
                if captured_value("author") is not None
                else None
            ),
            publisher=(
                str(captured_value("publisher"))
                if captured_value("publisher") is not None
                else None
            ),
            raw=raw,
        )

    @staticmethod
    def _representation(row: dict[str, Any]) -> CleanRepresentation:
        return CleanRepresentation(
            id=str(row["id"]),
            document_id=str(row["document_id"]),
            original_version_id=str(row["original_version_id"]),
            representation_type=str(row["representation_type"]),
            cleaner_version=str(row["cleaner_version"]),
            representation_sha256=str(row["representation_sha256"]),
            object_path=str(row["object_path"]),
            created_at=str(row["created_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _anchor(row: dict[str, Any]) -> PassageAnchor:
        return PassageAnchor(
            id=str(row["id"]),
            document_id=str(row["document_id"]),
            version_id=str(row["version_id"]),
            representation_id=(
                str(row["representation_id"])
                if row.get("representation_id") is not None
                else None
            ),
            anchor_key=str(row["anchor_key"]),
            block_index=int(row["block_index"]),
            block_type=str(row["block_type"]),
            start_offset=int(row["start_offset"]),
            end_offset=int(row["end_offset"]),
            text_sha256=str(row["text_sha256"]),
            preview_text=str(row["preview_text"]),
            created_at=str(row["created_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    def store_capture(self, capture: CapturedPage) -> DocumentVersion:
        canonical_url = canonicalize_url(capture.source_url)
        document_id = self._document_id(canonical_url)
        source_id = str(capture.raw.get("source_id") or "").strip() or None
        content_sha256 = capture.sha256
        extension = ".html" if "html" in capture.content_type.lower() else ".bin"
        object_path = self._object_relative_path(
            content_sha256, f"original{extension}"
        )
        self._write_object(object_path, capture.payload)

        existing = self._read_one(
            """
            SELECT * FROM source_document_versions_v2
            WHERE document_id = ? AND content_sha256 = ?
            """,
            (document_id, content_sha256),
        )
        if existing is not None:
            return self._version(existing)

        version_id: str | None = None
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_document_records_v2
                      (id, canonical_url, source_id, title, author, publisher,
                       privacy_scope, rights_basis, created_at, updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      source_id=COALESCE(excluded.source_id, source_document_records_v2.source_id),
                      title=excluded.title,
                      author=COALESCE(excluded.author, source_document_records_v2.author),
                      publisher=COALESCE(excluded.publisher, source_document_records_v2.publisher),
                      privacy_scope=excluded.privacy_scope,
                      rights_basis=excluded.rights_basis,
                      updated_at=excluded.updated_at
                    """
                ),
                (
                    document_id,
                    canonical_url,
                    source_id,
                    capture.title,
                    capture.author,
                    capture.publisher,
                    capture.privacy_scope,
                    capture.rights_basis,
                    capture.captured_at,
                    capture.captured_at,
                    _json(capture.raw),
                ),
            )
            if self.dialect == "postgres":
                executor.execute(
                    "SELECT id FROM source_document_records_v2 WHERE id = %s FOR UPDATE",
                    (document_id,),
                )
            existing_cursor = executor.execute(
                self._sql(
                    """
                    SELECT id FROM source_document_versions_v2
                    WHERE document_id = ? AND content_sha256 = ?
                    """
                ),
                (document_id, content_sha256),
            )
            existing_row = existing_cursor.fetchone()
            if existing_row is not None:
                version_id = str(existing_row[0])
            else:
                cursor = executor.execute(
                    self._sql(
                        """
                        SELECT COALESCE(MAX(version_number), 0)
                        FROM source_document_versions_v2 WHERE document_id = ?
                        """
                    ),
                    (document_id,),
                )
                version_number = int(cursor.fetchone()[0]) + 1
                version_id = self._version_id(document_id, content_sha256)
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO source_document_versions_v2
                          (id, document_id, version_number, content_sha256,
                           semantic_sha256, object_path, content_type, byte_count,
                           capture_method, captured_at, privacy_scope, rights_basis,
                           raw_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """
                    ),
                    (
                        version_id,
                        document_id,
                        version_number,
                        content_sha256,
                        capture.semantic_sha256,
                        str(object_path),
                        capture.content_type,
                        len(capture.payload),
                        capture.capture_method,
                        capture.captured_at,
                        capture.privacy_scope,
                        capture.rights_basis,
                        _json(
                            {
                                **capture.raw,
                                "capture_metadata": {
                                    "title": capture.title,
                                    "author": capture.author,
                                    "publisher": capture.publisher,
                                },
                            }
                        ),
                    ),
                )
        assert version_id is not None
        return self.get_original(version_id)

    def get_original(self, version_id: str) -> DocumentVersion:
        row = self._read_one(
            "SELECT * FROM source_document_versions_v2 WHERE id = ?",
            (version_id,),
        )
        if row is None:
            raise KeyError(version_id)
        return self._version(row)

    def find_version(
        self,
        source_url: str,
        content_sha256: str,
    ) -> DocumentVersion | None:
        document_id = self._document_id(canonicalize_url(source_url))
        row = self._read_one(
            """
            SELECT * FROM source_document_versions_v2
            WHERE document_id = ? AND content_sha256 = ?
            """,
            (document_id, content_sha256),
        )
        return self._version(row) if row is not None else None

    def count_documents(self) -> int:
        row = self._read_one(
            "SELECT COUNT(*) AS count FROM source_document_records_v2"
        )
        return int(row["count"] if row else 0)

    def latest_version(self, document_id: str) -> DocumentVersion:
        row = self._read_one(
            """
            SELECT * FROM source_document_versions_v2
            WHERE document_id = ? ORDER BY version_number DESC LIMIT 1
            """,
            (document_id,),
        )
        if row is None:
            raise KeyError(document_id)
        return self._version(row)

    def read_original_bytes(self, version_id: str) -> bytes:
        version = self.get_original(version_id)
        path = (self.object_root / version.object_path).resolve()
        if not path.is_relative_to(self.object_root):
            raise ValueError("stored object path escapes object root")
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != version.content_sha256:
            raise RuntimeError("stored original no longer matches its content hash")
        return payload

    def store_clean_representation(
        self,
        *,
        document_id: str,
        original_version_id: str,
        cleaner_version: str,
        markdown: str,
    ) -> CleanRepresentation:
        original = self.get_original(original_version_id)
        if original.document_id != document_id:
            raise ValueError(
                "original version does not belong to the requested document"
            )
        payload = markdown.encode("utf-8")
        representation_sha256 = hashlib.sha256(payload).hexdigest()
        representation_id = "source_representation_" + hashlib.sha256(
            (
                f"{original.id}\0clean_markdown\0{cleaner_version}\0"
                f"{representation_sha256}"
            ).encode("utf-8")
        ).hexdigest()[:32]
        object_path = self._object_relative_path(
            representation_sha256, "clean.md"
        )
        self._write_object(object_path, payload)
        created_at = utc_now()
        occurrences: dict[tuple[str, str], int] = {}
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_document_representations_v2
                      (id, document_id, original_version_id, representation_type,
                       cleaner_version, representation_sha256, object_path, created_at,
                       raw_json)
                    VALUES (?, ?, ?, 'clean_markdown', ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                (
                    representation_id,
                    document_id,
                    original.id,
                    cleaner_version,
                    representation_sha256,
                    str(object_path),
                    created_at,
                    _json({}),
                ),
            )
            for block_index, (block_type, text, start, end, raw) in enumerate(
                _markdown_blocks(markdown)
            ):
                text_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
                occurrence_key = (block_type, text_sha256)
                occurrence = occurrences.get(occurrence_key, 0)
                occurrences[occurrence_key] = occurrence + 1
                anchor_key = _anchor_key(block_type, text, occurrence)
                anchor_id = "source_anchor_" + hashlib.sha256(
                    f"{original.id}\0{anchor_key}".encode("utf-8")
                ).hexdigest()[:32]
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO source_passage_anchors_v2
                          (id, document_id, version_id, representation_id, anchor_key,
                           block_index, block_type, start_offset, end_offset, text_sha256,
                           preview_text, created_at, raw_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                          representation_id=excluded.representation_id,
                          block_index=excluded.block_index,
                          block_type=excluded.block_type,
                          start_offset=excluded.start_offset,
                          end_offset=excluded.end_offset,
                          preview_text=excluded.preview_text,
                          created_at=excluded.created_at,
                          raw_json=excluded.raw_json
                        """
                    ),
                    (
                        anchor_id,
                        document_id,
                        original.id,
                        representation_id,
                        anchor_key,
                        block_index,
                        block_type,
                        start,
                        end,
                        text_sha256,
                        " ".join(text.split())[:280],
                        created_at,
                        _json(raw),
                    ),
                )
        row = self._read_one(
            "SELECT * FROM source_document_representations_v2 WHERE id = ?",
            (representation_id,),
        )
        if row is None:
            raise RuntimeError("clean representation insert did not produce a row")
        return self._representation(row)

    def list_anchors(self, version_id: str) -> list[PassageAnchor]:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(
                """
                SELECT * FROM source_passage_anchors_v2
                WHERE version_id = ? ORDER BY block_index, id
                """,
                (version_id,),
            )
            rows = [
                item
                for row in cursor.fetchall()
                if (item := _row_dict(cursor, row)) is not None
            ]
        else:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT * FROM source_passage_anchors_v2
                    WHERE version_id = %s ORDER BY block_index, id
                    """,
                    (version_id,),
                )
                rows = [
                    item
                    for row in cursor.fetchall()
                    if (item := _row_dict(cursor, row)) is not None
                ]
        return [self._anchor(row) for row in rows]

    def latest_clean_representation(
        self,
        document_id: str,
        *,
        version_id: str | None = None,
    ) -> CleanRepresentation | None:
        version_filter = ""
        params: tuple[Any, ...] = (document_id,)
        if version_id is not None:
            version_filter = " AND original_version_id = ?"
            params = (document_id, version_id)
        row = self._read_one(
            f"""
            SELECT * FROM source_document_representations_v2
            WHERE document_id = ? AND representation_type = 'clean_markdown'
            {version_filter}
            ORDER BY created_at DESC, id DESC LIMIT 1
            """,
            params,
        )
        return self._representation(row) if row is not None else None

    def read_representation(self, representation_id: str) -> str:
        row = self._read_one(
            "SELECT * FROM source_document_representations_v2 WHERE id = ?",
            (representation_id,),
        )
        if row is None:
            raise KeyError(representation_id)
        representation = self._representation(row)
        path = (self.object_root / representation.object_path).resolve()
        if not path.is_relative_to(self.object_root):
            raise ValueError("representation path escapes object root")
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != representation.representation_sha256:
            raise RuntimeError("clean representation no longer matches its content hash")
        return payload.decode("utf-8")

    def diff(self, old_version_id: str, new_version_id: str) -> DocumentDiff:
        old = self.get_original(old_version_id)
        new = self.get_original(new_version_id)
        if old.document_id != new.document_id:
            raise ValueError("document versions must belong to the same document")
        old_text = semantic_text(self.read_original_bytes(old.id), old.content_type)
        new_text = semantic_text(self.read_original_bytes(new.id), new.content_type)
        changes = list(
            difflib.ndiff(old_text.splitlines(), new_text.splitlines())
        )
        added = "\n".join(line[2:] for line in changes if line.startswith("+ "))
        removed = "\n".join(line[2:] for line in changes if line.startswith("- "))
        return DocumentDiff(
            old_version_id=old.id,
            new_version_id=new.id,
            added_text=added,
            removed_text=removed,
            unchanged=old.semantic_sha256 == new.semantic_sha256,
        )
