from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from markdown_it import MarkdownIt

from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import CapturedPage
from getinfo.sources.identity import canonicalize_url
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now
from getinfo.workbench import library

SOURCES = (
    {
        "id": "src_openai_research",
        "name": "OpenAI Research",
        "entity_id": "org_openai",
        "url": "https://openai.com/research/",
        "feed": "https://openai.com/news/rss.xml",
    },
    {
        "id": "src_anthropic_research",
        "name": "Anthropic Research",
        "entity_id": "org_anthropic",
        "url": "https://www.anthropic.com/research",
        "feed": None,
    },
    {
        "id": "src_google_deepmind_blog",
        "name": "Google DeepMind Blog",
        "entity_id": "org_google_deepmind",
        "url": "https://deepmind.google/blog/",
        "feed": "https://deepmind.google/blog/rss.xml",
    },
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_items (
 id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, document_id TEXT NOT NULL,
 version_id TEXT NOT NULL, legacy_document_id TEXT, title TEXT NOT NULL,
 author TEXT, source_id TEXT, source_label TEXT, published_at TEXT, captured_at TEXT NOT NULL,
 origin TEXT NOT NULL, entities_json TEXT NOT NULL DEFAULT '[]', analysis_json TEXT);
CREATE INDEX IF NOT EXISTS wb_items_time ON wb_items(captured_at DESC, id);
CREATE TABLE IF NOT EXISTS wb_read_state (
 event_id TEXT PRIMARY KEY, read INTEGER NOT NULL DEFAULT 0, saved INTEGER NOT NULL DEFAULT 0,
 position REAL NOT NULL DEFAULT 0, version_id TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wb_session (id INTEGER PRIMARY KEY CHECK(id=1), selected_id TEXT);
CREATE TABLE IF NOT EXISTS wb_jobs (
 id TEXT PRIMARY KEY, dedup_key TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
 status TEXT NOT NULL, results TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS wb_active_job ON wb_jobs(dedup_key)
 WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS wb_source_health (
 source_id TEXT PRIMARY KEY, status TEXT, last_success TEXT, last_attempt TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS wb_annotations (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL, document_id TEXT NOT NULL,
 version_id TEXT NOT NULL, body_hash TEXT NOT NULL, block_id TEXT NOT NULL,
 start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL, quote_text TEXT NOT NULL,
 note TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(event_id) REFERENCES wb_items(id));
CREATE INDEX IF NOT EXISTS wb_annotations_event ON wb_annotations(event_id,version_id,body_hash);
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def annotation_blocks(markdown: str) -> dict[str, str]:
    blocks = {}
    tokens = MarkdownIt().parse(markdown)
    for index, token in enumerate(tokens[:-1]):
        if token.type not in {"paragraph_open", "heading_open"} or not token.map:
            continue
        inline = tokens[index + 1]
        if inline.type != "inline":
            continue
        text = "".join(
            child.content for child in inline.children or []
            if child.type in {"text", "code_inline"}
        )
        blocks[f"line:{token.map[0] + 1}"] = text
    return blocks


class WorkbenchStore:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = self.root / "data/runtime.sqlite"
        self.objects = self.root / "data/source-objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        init_sqlite(self.db)
        with self.connection() as conn:
            conn.executescript(SCHEMA)
            conn.executescript(library.SCHEMA)
            for source in SOURCES:
                conn.execute(
                    "INSERT OR IGNORE INTO sources(id,name,type,platform,status,raw_json) VALUES(?,?,'official_blog','web','candidate',?)",
                    (source["id"], source["name"], encode({"url": source["url"]})),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO entities(id,entity_type,display_name,canonical_url,raw_json,created_at,updated_at) VALUES(?,'organization',?,?,'{}',?,?)",
                    (
                        source["entity_id"],
                        source["name"].replace(" Research", "").replace(" Blog", ""),
                        source["url"],
                        utc_now(),
                        utc_now(),
                    ),
                )

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.db, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def repository(self, conn):
        return SourceDocumentRepository(conn, object_root=self.objects, dialect="sqlite")

    def import_library(self, *, records=None, repo_root=None):
        return library.import_records(self, records=records, repo_root=repo_root)

    def library(self, **filters):
        return library.query(self, **filters)

    def save_article(
        self,
        article,
        *,
        source=None,
        event_id=None,
        legacy_id=None,
        captured_at=None,
        entities=None,
        origin="manual",
        analysis=None,
        privacy_scope="public",
        recovery=None,
    ):
        if privacy_scope not in {"public", "private"}:
            raise ValueError("Explicit document privacy scope required")
        if origin == "historical_recovery" and privacy_scope != "private":
            raise ValueError("Historical recovery must remain private")
        url = canonicalize_url(article.url)
        now = captured_at or utc_now()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT * FROM wb_items WHERE url=?", (url,)).fetchone()
            event_id = (
                old["id"]
                if old
                else event_id or "norm_wb_" + hashlib.sha256(url.encode()).hexdigest()[:24]
            )
            repo = self.repository(conn)
            version = repo.store_capture(
                CapturedPage(
                    url,
                    article.title,
                    article.payload,
                    article.content_type,
                    privacy_scope,
                    "private_review_required",
                    "local_recovery_import" if origin == "historical_recovery" else "archive_import" if origin == "archive" else (
                        "public_markdown" if "markdown" in article.content_type else "public_html"),
                    article.author,
                    source["name"] if source else None,
                    now,
                    {"legacy_document_id": legacy_id, "event_id": event_id,
                     **({"recovery": recovery} if recovery is not None else {}),
                     "article_metadata": {
                         "published_at": article.published_at,
                         "updated_at": getattr(article, "updated_at", None),
                         "publication_source": getattr(article, "publication_source", None),
                         "images": getattr(article, "images", []),
                         "links": getattr(article, "links", []),
                         "content_kind": getattr(article, "content_kind", "article"),
                     }},
                )
            )
            duplicate = old and old["version_id"] == version.id
            previous_rep = repo.latest_clean_representation(version.document_id, version_id=version.id)
            rep = repo.store_clean_representation(
                document_id=version.document_id,
                original_version_id=version.id,
                cleaner_version="workbench-3",
                markdown=article.body,
            )
            metadata = {"published_at": article.published_at,
                        "updated_at": getattr(article, "updated_at", None),
                        "publication_source": getattr(article, "publication_source", None),
                        "images": getattr(article, "images", []),
                        "links": getattr(article, "links", []),
                        "content_kind": getattr(article, "content_kind", "article")}
            conn.execute("UPDATE source_document_representations_v2 SET raw_json=? WHERE id=?",
                         (encode({"article_metadata": metadata}), rep.id))
            for image in metadata["images"]:
                image_id = "media_wb_" + hashlib.sha256(
                    (version.id + "\0" + image["url"]).encode()).hexdigest()[:24]
                conn.execute(
                    """INSERT OR IGNORE INTO media_assets
                    (id,owner_type,owner_id,media_type,source_url,alt_text,caption,
                     extraction_method,created_at,raw_json)
                    VALUES(?,'source_document_version',?,'image',?,?,?,?,?,?)""",
                    (image_id, version.id, image["url"], image.get("alt"), image.get("caption"),
                     image["extraction_method"], now, encode(image)),
                )
            if entities is None:
                entities = json.loads(old["entities_json"]) if old else []
                if source and source.get("entity_id"):
                    entity = conn.execute(
                        "SELECT * FROM entities WHERE id=?", (source["entity_id"],)
                    ).fetchone()
                    if not any(e["id"] == entity["id"] for e in entities):
                        entities.append(
                            {
                                "id": entity["id"],
                                "name": entity["display_name"],
                                "kind": entity["entity_type"],
                                "role": "official_source",
                            }
                        )
            raw_id = "raw_wb_" + hashlib.sha256(url.encode()).hexdigest()[:24]
            conn.execute(
                "INSERT OR IGNORE INTO raw_events(id,source_id,url,title,fetched_at,provenance_json,raw_json) VALUES(?,?,?,?,?,'{}','{}')",
                (raw_id, source["id"] if source else None, url, article.title, now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO normalized_events(id,raw_event_id,canonical_url,fingerprint,normalized_json) VALUES(?,?,?,?,?)",
                (
                    event_id,
                    raw_id,
                    url,
                    version.content_sha256,
                    encode(
                        {
                            "title": article.title,
                            "published_at": article.published_at,
                            "privacy_level": privacy_scope,
                        }
                    ),
                ),
            )
            for entity in entities:
                conn.execute(
                    "INSERT OR IGNORE INTO event_entities(event_id,entity_id,role,confidence) VALUES(?,?,?,1)",
                    (event_id, entity["id"], entity.get("role", "related")),
                )
            source_id = source["id"] if source else old["source_id"] if old else None
            source_label = (
                source["name"] if source else old["source_label"] if old else article.source_label
            )
            conn.execute(
                "UPDATE raw_events SET source_id=COALESCE(source_id,?) WHERE id=(SELECT raw_event_id FROM normalized_events WHERE id=?)",
                (source_id, event_id),
            )
            if duplicate:
                reprocessed = previous_rep and previous_rep.representation_sha256 != rep.representation_sha256
                conn.execute(
                    "UPDATE wb_items SET source_id=?,source_label=?,entities_json=?,title=?,author=?,published_at=?,"
                    "analysis_json=CASE WHEN ? THEN NULL ELSE analysis_json END WHERE id=?",
                    (source_id, source_label, encode(entities), article.title, article.author,
                     article.published_at, bool(reprocessed), event_id),
                )
                if reprocessed:
                    conn.execute("UPDATE wb_read_state SET position=0 WHERE event_id=?", (event_id,))
                return {"id": event_id, "outcome": "duplicate"}
            # Historical analyses require exact version/hash binding, never a topic-name match.
            if analysis and (
                analysis.get("versionId") != version.id
                or analysis.get("contentHash") != version.content_sha256
            ):
                analysis = None
            conn.execute(
                """INSERT INTO wb_items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT(id) DO UPDATE SET document_id=excluded.document_id,version_id=excluded.version_id,
              title=excluded.title,author=excluded.author,published_at=excluded.published_at,
              captured_at=excluded.captured_at,analysis_json=excluded.analysis_json,
              source_id=excluded.source_id,source_label=excluded.source_label,entities_json=excluded.entities_json""",
                (
                    event_id,
                    url,
                    version.document_id,
                    version.id,
                    legacy_id,
                    article.title,
                    article.author,
                    source_id,
                    source_label,
                    article.published_at,
                    now,
                    origin,
                    encode(entities),
                    encode(analysis) if analysis else None,
                ),
            )
            conn.execute(
                """INSERT INTO wb_read_state(event_id,version_id,updated_at) VALUES(?,?,?)
              ON CONFLICT(event_id) DO UPDATE SET version_id=excluded.version_id,position=0,read=0,updated_at=excluded.updated_at""",
                (event_id, version.id, utc_now()),
            )
        return {"id": event_id, "outcome": "updated" if old else "added"}

    @staticmethod
    def item(row):
        return {
            "id": row["id"],
            "dataKind": "real",
            "title": row["title"],
            "sourceUrl": None if row["origin"] == "historical_recovery" else row["url"],
            "sourceLabel": row["source_label"] or "Public web",
            "sourceId": row["source_id"],
            "documentId": row["document_id"],
            "versionId": row["version_id"],
            "legacyDocumentId": row["legacy_document_id"],
            "author": row["author"],
            "publishedAt": row["published_at"],
            "capturedAt": row["captured_at"],
            "origin": row["origin"],
            "entities": json.loads(row["entities_json"]),
            "analysis": json.loads(row["analysis_json"]) if row["analysis_json"] else None,
            "state": {
                "read": bool(row["read"]),
                "saved": bool(row["saved"]),
                "position": row["position"],
            },
        }

    def timeline(self, q="", view="all", entity_id=None, limit=100, offset=0):
        clauses, params = [], []
        if q:
            clauses.append("(i.title LIKE ? OR i.author LIKE ? OR i.source_label LIKE ?)")
            params += [f"%{q}%"] * 3
        if view == "unread":
            clauses.append("s.read=0")
        if view == "saved":
            clauses.append("s.saved=1")
        if entity_id:
            ids = [entity_id] if isinstance(entity_id, str) else list(dict.fromkeys(entity_id))
            placeholders = ",".join("?" for _ in ids)
            clauses.append(
                "EXISTS(SELECT 1 FROM json_each(i.entities_json) e "
                f"WHERE json_extract(e.value,'$.id') IN ({placeholders}))"
            )
            params.extend(ids)
        query = "FROM wb_items i JOIN wb_read_state s ON s.event_id=i.id"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        with self.connection() as conn:
            total = conn.execute("SELECT COUNT(*) " + query, params).fetchone()[0]
            rows = conn.execute(
                "SELECT i.*,s.read,s.saved,s.position "
                + query
                + " ORDER BY i.captured_at DESC,i.id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            session = conn.execute("SELECT selected_id FROM wb_session WHERE id=1").fetchone()
            entities = conn.execute(
                "SELECT DISTINCT json_extract(e.value,'$.id') id, json_extract(e.value,'$.name') name FROM wb_items i,json_each(i.entities_json) e ORDER BY name"
            ).fetchall()
        return {
            "items": [self.item(row) for row in rows],
            "total": total,
            "nextOffset": offset + len(rows) if offset + len(rows) < total else None,
            "selectedId": session[0] if session else None,
            "entities": [dict(e) for e in entities],
        }

    def reader(self, event_id):
        with self.connection() as conn:
            row = conn.execute(
                "SELECT i.*,s.read,s.saved,s.position FROM wb_items i JOIN wb_read_state s ON s.event_id=i.id WHERE i.id=?",
                (event_id,),
            ).fetchone()
            if row is None:
                raise KeyError(event_id)
            item = self.item(row)
            repo = self.repository(conn)
            item.update(body=None, bodyStatus="missing", contentHash=None, bodyHash=None,
                        images=[], links=[], updatedAt=None, publicationSource=None, contentKind="article")
            try:
                version = repo.get_original(row["version_id"])
                repo.read_original_bytes(version.id)
                rep = repo.latest_clean_representation(row["document_id"], version_id=version.id)
                metadata = (rep.raw.get("article_metadata") if rep else None) or version.raw.get("article_metadata", {})
                item.update(images=metadata.get("images", []), links=metadata.get("links", []),
                            updatedAt=metadata.get("updated_at"), publicationSource=metadata.get("publication_source"),
                            contentKind=metadata.get("content_kind", "article"))
                item["body"] = repo.read_representation(rep.id) if rep else None
                item["contentHash"] = version.content_sha256
                item["bodyStatus"] = "available" if item["body"] else "missing"
                if item["body"]:
                    item["bodyHash"] = hashlib.sha256(item["body"].encode()).hexdigest()
            except (OSError, KeyError, ValueError, RuntimeError):
                item["bodyStatus"] = "missing"
            if item["bodyStatus"] != "available":
                item["analysis"] = None
        return item

    def evidence(self, event_id):
        item = self.reader(event_id)
        claims = []
        if item["bodyStatus"] == "available":
            with self.connection() as conn:
                rows = conn.execute(
                    "SELECT * FROM evidence_spans WHERE normalized_event_id=? ORDER BY created_at,id",
                    (event_id,),
                ).fetchall()
            for row in rows:
                raw = json.loads(row["raw_json"] or "{}")
                if (
                    row["document_id"] != item["documentId"]
                    or not row["quote_text"]
                    or row["quote_text"] not in item["body"]
                    or raw.get("version_id") != item["versionId"]
                    or raw.get("content_sha256") != item["contentHash"]
                    or raw.get("source_url") != item["sourceUrl"]
                ):
                    continue
                claims.append({
                    "id": row["id"], "claimText": row["claim_text"],
                    "quoteText": row["quote_text"], "sourceUrl": item["sourceUrl"],
                    "confidence": row["confidence"], "verification": "source_bound",
                })
        return {
            "eventId": event_id, "versionId": item["versionId"],
            "contentHash": item["contentHash"], "bodyStatus": item["bodyStatus"],
            "sourceUrl": item["sourceUrl"], "sourceLabel": item["sourceLabel"],
            "capturedAt": item["capturedAt"], "publishedAt": item["publishedAt"],
            "excerpt": item["body"][:500] if item["body"] else None,
            "status": "source_bound" if claims else "unavailable", "claims": claims,
        }

    def target_profile(self, entity_id):
        with self.connection() as conn:
            entity = conn.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
            rows = conn.execute(
                """SELECT i.*,s.read,s.saved,s.position FROM wb_items i
                JOIN wb_read_state s ON s.event_id=i.id
                WHERE EXISTS(SELECT 1 FROM json_each(i.entities_json) e
                  WHERE json_extract(e.value,'$.id')=?)
                ORDER BY i.captured_at DESC,i.id LIMIT 100""",
                (entity_id,),
            ).fetchall()
            profile = conn.execute(
                "SELECT * FROM entity_profiles_v2 WHERE entity_id=?", (entity_id,)
            ).fetchone()
            channels = conn.execute(
                "SELECT channel_type,url,verification_status FROM entity_profile_channels_v2 WHERE entity_id=? ORDER BY channel_type,url",
                (entity_id,),
            ).fetchall()
            source_rows = conn.execute(
                """SELECT DISTINCT s.id,s.name,s.raw_json,h.last_success FROM sources s
                JOIN wb_items i ON i.source_id=s.id
                LEFT JOIN wb_source_health h ON h.source_id=s.id
                WHERE EXISTS(SELECT 1 FROM json_each(i.entities_json) e
                  WHERE json_extract(e.value,'$.id')=?) ORDER BY s.name""",
                (entity_id,),
            ).fetchall()
        if not entity and not rows and not profile:
            raise KeyError(entity_id)
        embedded = next(
            (e for row in rows for e in json.loads(row["entities_json"]) if e["id"] == entity_id),
            {},
        )
        identity = {
            "id": entity_id,
            "name": (entity["display_name"] if entity else None)
            or (profile["display_name"] if profile else None) or embedded.get("name", entity_id),
            "kind": (entity["entity_type"] if entity else None)
            or (profile["entity_type"] if profile else None) or embedded.get("kind", "unknown"),
            "canonicalUrl": (entity["canonical_url"] if entity else None)
            or (profile["canonical_url"] if profile else None),
        }
        topics = json.loads(profile["research_topics_json"]) if profile else []
        verified_channels = [
            {"type": c["channel_type"], "url": c["url"], "status": c["verification_status"]}
            for c in channels
        ]
        for source in source_rows:
            url = json.loads(source["raw_json"] or "{}").get("url")
            if url and not any(c["url"] == url for c in verified_channels):
                verified_channels.append({"type": source["name"], "url": url, "status": "tracked_source", "lastSuccess": source["last_success"]})
        gaps = []
        if not identity["canonicalUrl"]:
            gaps.append("Official identity page has not been confirmed.")
        if not topics:
            gaps.append("Research directions have not been confirmed.")
        if not verified_channels:
            gaps.append("No official channels have been recorded.")
        return library.extend_profile(self, {
            "identity": identity, "topics": topics,
            "whyTracked": profile["why_tracked"] if profile else None,
            "channels": verified_channels, "activity": [self.item(row) for row in rows],
            "gaps": gaps, "profileStatus": "profiled" if profile else "partial",
        })

    @staticmethod
    def _annotation(row):
        return {
            "id": row["id"], "eventId": row["event_id"],
            "documentId": row["document_id"], "versionId": row["version_id"],
            "bodyHash": row["body_hash"], "blockId": row["block_id"],
            "startOffset": row["start_offset"], "endOffset": row["end_offset"],
            "quoteText": row["quote_text"], "note": row["note"],
            "createdAt": row["created_at"], "updatedAt": row["updated_at"],
        }

    def annotations(self, event_id):
        item = self.reader(event_id)
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM wb_annotations WHERE event_id=? ORDER BY created_at,id",
                (event_id,),
            ).fetchall()
        active, stale = [], []
        for row in rows:
            bucket = active if (
                item["bodyStatus"] == "available"
                and row["version_id"] == item["versionId"]
                and row["body_hash"] == item["bodyHash"]
            ) else stale
            bucket.append(self._annotation(row))
        return {"active": active, "stale": stale, "staleCount": len(stale)}

    def create_annotation(self, event_id, payload):
        item = self.reader(event_id)
        if payload["versionId"] != item["versionId"] or payload["bodyHash"] != item["bodyHash"]:
            raise ValueError("annotation version mismatch")
        if item["bodyStatus"] != "available":
            raise ValueError("annotation requires available body")
        block = annotation_blocks(item["body"]).get(payload["blockId"])
        if block is None:
            raise ValueError("annotation block unavailable")
        start, end = payload["startOffset"], payload["endOffset"]
        # Browser Range offsets count UTF-16 code units, including surrogate pairs.
        utf16 = block.encode("utf-16-le")
        if start < 0 or end <= start or end * 2 > len(utf16):
            raise ValueError("annotation offset out of range")
        try:
            selected = utf16[start * 2:end * 2].decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise ValueError("annotation offset splits a character") from exc
        if selected != payload["quoteText"]:
            raise ValueError("annotation quote does not match source")
        now = utc_now()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT version_id FROM wb_items WHERE id=?", (event_id,)).fetchone()
            if not current or current[0] != item["versionId"]:
                raise ValueError("annotation version changed during save")
            annotation_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO wb_annotations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (annotation_id, event_id, item["documentId"], item["versionId"],
                 item["bodyHash"], payload["blockId"], start, end, payload["quoteText"],
                 payload.get("note"), now, now),
            )
            row = conn.execute("SELECT * FROM wb_annotations WHERE id=?", (annotation_id,)).fetchone()
        return self._annotation(row)

    def update_annotation(self, annotation_id, patch):
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM wb_annotations WHERE id=?", (annotation_id,)).fetchone()
            if row is None:
                raise KeyError(annotation_id)
            conn.execute(
                "UPDATE wb_annotations SET note=?,updated_at=? WHERE id=?",
                (patch["note"], utc_now(), annotation_id),
            )
            row = conn.execute("SELECT * FROM wb_annotations WHERE id=?", (annotation_id,)).fetchone()
        return self._annotation(row)

    def delete_annotation(self, annotation_id):
        with self.connection() as conn:
            result = conn.execute("DELETE FROM wb_annotations WHERE id=?", (annotation_id,))
            if result.rowcount == 0:
                raise KeyError(annotation_id)

    def set_state(self, event_id, patch):
        with self.connection() as conn:
            # Keep the version check and state write atomic with capture updates.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT version_id FROM wb_items WHERE id=?", (event_id,)).fetchone()
            if row is None:
                raise KeyError(event_id)
            if "position" in patch and patch.get("versionId") != row[0]:
                raise ValueError("reading position version mismatch")
            for key in ("read", "saved", "position"):
                if key in patch:
                    conn.execute(
                        f"UPDATE wb_read_state SET {key}=?,updated_at=? WHERE event_id=?",
                        (patch[key], utc_now(), event_id),
                    )
            if patch.get("selected"):
                conn.execute(
                    "INSERT INTO wb_session VALUES(1,?) ON CONFLICT(id) DO UPDATE SET selected_id=excluded.selected_id",
                    (event_id,),
                )
        return self.reader(event_id)["state"]

    def enqueue(self, kind, payload):
        key = kind + ":" + encode(payload)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute(
                "SELECT id FROM wb_jobs WHERE dedup_key=? AND status IN ('queued','running')",
                (key,),
            ).fetchone()
            job_id = old[0] if old else uuid.uuid4().hex
            if not old:
                conn.execute(
                    "INSERT INTO wb_jobs(id,dedup_key,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,'queued',?,?)",
                    (job_id, key, kind, encode(payload), utc_now(), utc_now()),
                )
        return self.job(job_id)

    def job(self, job_id):
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM wb_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError(job_id)
        return {
            **dict(row),
            "payload": json.loads(row["payload"]),
            "results": json.loads(row["results"]),
        }

    def jobs(self):
        with self.connection() as conn:
            ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM wb_jobs ORDER BY created_at DESC,id DESC LIMIT 30"
                )
            ]
        return [self.job(i) for i in ids]

    def update_job(self, job_id, status, results):
        with self.connection() as conn:
            conn.execute(
                "UPDATE wb_jobs SET status=?,results=?,updated_at=? WHERE id=?",
                (status, encode(results), utc_now(), job_id),
            )

    def recover_jobs(self):
        with self.connection() as conn:
            conn.execute(
                "UPDATE wb_jobs SET status='interrupted',updated_at=? WHERE status IN ('running','queued')",
                (utc_now(),),
            )

    def source_health(self):
        with self.connection() as conn:
            health = {
                r["source_id"]: dict(r) for r in conn.execute("SELECT * FROM wb_source_health")
            }
        return [
            {**s, **health.get(s["id"], {"status": "never", "last_success": None})} for s in SOURCES
        ]

    def record_source(self, source, result):
        with self.connection() as conn:
            now = utc_now()
            success = result["failed"] == 0
            conn.execute(
                """INSERT INTO wb_source_health VALUES(?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET
              status=excluded.status,last_success=COALESCE(excluded.last_success,wb_source_health.last_success),
              last_attempt=excluded.last_attempt,result=excluded.result""",
                (
                    source["id"],
                    "success"
                    if success
                    else "partial"
                    if result["added"] + result["duplicate"] + result["updated"]
                    else "failed",
                    now if success else None,
                    now,
                    encode(result),
                ),
            )
