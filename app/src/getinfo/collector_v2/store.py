"""Independent 4-layer V2 Store (SQLite WAL + Content-Addressed Blobs + FTS5).

All writes land inside `overlay_root` (`orbisarium_v2.sqlite` + `blobs/sha256/...`),
never touching read-only personal archives (D1).
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from getinfo.collector_v2.normalize import (
    canonicalize_v2_url,
    compute_diff_summary,
    document_id_for_url,
    normalize_body_text,
    sha256_bytes,
    sha256_text,
)
from getinfo.collector_v2.schema import init_v2_db
from getinfo.utils import utc_now

RERANKER_READY_THRESHOLD = 300
WORKBENCH_PRESETS_PATH = Path(__file__).resolve().parents[1] / "workbench" / "public-presets.json"


class VersionConflictError(RuntimeError):
    """Raised when a passage anchor targets a stale version_id or content_sha256 (HTTP 409)."""


class CollectorV2Store:
    def __init__(self, overlay_root: Path):
        self.root = Path(overlay_root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "orbisarium_v2.sqlite"
        self.blobs_dir = self.root / "blobs" / "sha256"
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        conn = init_v2_db(self.db_path)
        conn.close()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Content-addressed blob storage
    # ------------------------------------------------------------------
    def write_blob(self, payload: bytes, ext: str = "md") -> tuple[str, str]:
        digest = sha256_bytes(payload)
        safe_ext = ext.lstrip(".").lower() or "bin"
        rel_path = f"blobs/sha256/{digest[:2]}/{digest}.{safe_ext}"
        full_path = self.root / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        if not full_path.exists():
            full_path.write_bytes(payload)
        return digest, rel_path

    def read_blob_text(self, rel_path: str) -> str:
        full_path = (self.root / rel_path).resolve()
        if not full_path.is_relative_to(self.root):
            raise ValueError("Invalid blob path outside overlay root")
        return full_path.read_text(encoding="utf-8")

    # ------------------------------------------------------------------
    # Layer 2 · Entities & Channels
    # ------------------------------------------------------------------
    def upsert_entity(
        self,
        *,
        entity_id: str,
        entity_type: str,
        canonical_name: str,
        aliases: list[str] | None = None,
        disambiguation_note: str | None = None,
        external_ids: dict[str, str] | None = None,
        follow_state: str = "candidate",
        checked_on: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self.connection() as conn:
            existing = conn.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO entities(
                      id, entity_type, canonical_name, aliases_json, disambiguation_note,
                      external_ids_json, follow_state, checked_on, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        entity_id,
                        entity_type,
                        canonical_name,
                        json.dumps(aliases or [], ensure_ascii=False),
                        disambiguation_note,
                        json.dumps(external_ids or {}, ensure_ascii=False),
                        follow_state,
                        checked_on,
                        now,
                        now,
                    ),
                )
            else:
                merged_aliases = sorted(set(json.loads(existing["aliases_json"])) | set(aliases or []))
                merged_ext = {**json.loads(existing["external_ids_json"]), **(external_ids or {})}
                conn.execute(
                    """
                    UPDATE entities
                    SET canonical_name=?, aliases_json=?, disambiguation_note=COALESCE(?, disambiguation_note),
                        external_ids_json=?, checked_on=COALESCE(?, checked_on), updated_at=?
                    WHERE id=?
                    """,
                    (
                        canonical_name,
                        json.dumps(merged_aliases, ensure_ascii=False),
                        disambiguation_note,
                        json.dumps(merged_ext, ensure_ascii=False),
                        checked_on,
                        now,
                        entity_id,
                    ),
                )
            row = conn.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
            return self._row_to_entity(row)

    def upsert_channel(
        self,
        *,
        channel_id: str,
        entity_id: str,
        channel_kind: str,
        source_role: str,
        url: str,
        channel_status: str = "unverified",
        capture_mode: str = "unverified",
        verification_status: str = "unverified",
        note: str | None = None,
    ) -> dict[str, Any]:
        canon = canonicalize_v2_url(url)
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO entity_channels(
                  id, entity_id, channel_kind, source_role, url, canonical_url,
                  channel_status, capture_mode, verification_status, note
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(entity_id, canonical_url) DO UPDATE SET
                  source_role=excluded.source_role,
                  note=COALESCE(excluded.note, entity_channels.note)
                """,
                (
                    channel_id,
                    entity_id,
                    channel_kind,
                    source_role,
                    url,
                    canon,
                    channel_status,
                    capture_mode,
                    verification_status,
                    note,
                ),
            )
            row = conn.execute(
                """
                SELECT c.*, e.canonical_name AS entity_name,
                  (SELECT COUNT(*) FROM documents d WHERE d.channel_id = c.id) AS doc_count
                FROM entity_channels c
                JOIN entities e ON e.id = c.entity_id
                WHERE c.entity_id=? AND c.canonical_url=?
                """,
                (entity_id, canon),
            ).fetchone()
            return self._row_to_channel(row)

    def list_channels(self, *, kind: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if kind:
                rows = conn.execute(
                    """
                    SELECT c.*, e.canonical_name AS entity_name,
                      (SELECT COUNT(*) FROM documents d WHERE d.channel_id = c.id) AS doc_count
                    FROM entity_channels c
                    JOIN entities e ON e.id = c.entity_id
                    WHERE c.channel_kind=?
                    ORDER BY c.channel_status ASC, e.canonical_name ASC, c.id ASC
                    """,
                    (kind,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT c.*, e.canonical_name AS entity_name,
                      (SELECT COUNT(*) FROM documents d WHERE d.channel_id = c.id) AS doc_count
                    FROM entity_channels c
                    JOIN entities e ON e.id = c.entity_id
                    ORDER BY c.channel_kind ASC, e.canonical_name ASC, c.id ASC
                    """
                ).fetchall()
            return [self._row_to_channel(r) for r in rows]

    def get_channel(self, channel_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT c.*, e.canonical_name AS entity_name,
                  (SELECT COUNT(*) FROM documents d WHERE d.channel_id = c.id) AS doc_count
                FROM entity_channels c
                JOIN entities e ON e.id = c.entity_id
                WHERE c.id=?
                """,
                (channel_id,),
            ).fetchone()
            return self._row_to_channel(row) if row else None

    def update_channel_receipt(
        self,
        channel_id: str,
        *,
        channel_status: str,
        capture_mode: str | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
        last_error: str | None = None,
    ) -> None:
        now = utc_now()
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE entity_channels
                SET channel_status=?,
                    capture_mode=COALESCE(?, capture_mode),
                    etag=COALESCE(?, etag),
                    last_modified=COALESCE(?, last_modified),
                    last_checked_at=?,
                    last_error=?
                WHERE id=?
                """,
                (channel_status, capture_mode, etag, last_modified, now, last_error, channel_id),
            )

    def upsert_edge(
        self,
        *,
        source_entity_id: str,
        target_entity_id: str,
        edge_type: str,
        weight: float = 1.0,
        status: str = "candidate",
        is_collaboration: bool = False,
        evidence_url: str | None = None,
        evidence_version_id: str | None = None,
        note: str | None = None,
        checked_on: str | None = None,
    ) -> str:
        # Guardrail: talk_host / thematic_contrast / homonym_distinction are NEVER collaborations.
        if edge_type in {"talk_host", "thematic_contrast", "homonym_distinction", "mention"}:
            is_collaboration = False
        edge_id = f"edge_{sha256_text(f'{source_entity_id}|{target_entity_id}|{edge_type}')[:16]}"
        now = utc_now()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO entity_edges(
                  id, source_entity_id, target_entity_id, edge_type, weight, status,
                  is_collaboration, evidence_url, evidence_version_id, note, checked_on, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                  weight=MAX(entity_edges.weight, excluded.weight),
                  evidence_url=COALESCE(excluded.evidence_url, entity_edges.evidence_url),
                  note=COALESCE(excluded.note, entity_edges.note),
                  checked_on=COALESCE(excluded.checked_on, entity_edges.checked_on)
                """,
                (
                    edge_id,
                    source_entity_id,
                    target_entity_id,
                    edge_type,
                    float(weight),
                    status,
                    1 if is_collaboration else 0,
                    evidence_url,
                    evidence_version_id,
                    note,
                    checked_on,
                    now,
                ),
            )
        return edge_id

    def seed_default_sources(self) -> None:
        """Seed idempotent public channels + honest unverified/blocked Observatory defaults."""
        self.upsert_entity(
            entity_id="org_local_clips",
            entity_type="organization",
            canonical_name="本地剪藏（仅私有）",
            aliases=["Local Clips", "知乎剪藏", "X 剪藏"],
            disambiguation_note="本地粘贴剪藏入口，全部强制 privacy_scope=private，绝不外发模型。",
            follow_state="followed",
            checked_on="2026-12-21",
        )
        self.upsert_channel(
            channel_id="ch_local_clip_inbox",
            entity_id="org_local_clips",
            channel_kind="clip_origin",
            source_role="local_private_clipper",
            url="https://local.orbisarium.invalid/clip-inbox",
            channel_status="verified",
            capture_mode="manual_only",
            verification_status="verified_identity",
            note="本地 /api/ingest/clip 手动粘贴入口，强制仅本地（private），不绕反爬、不存登录凭据。",
        )

        # Seed public-presets.json RSS & arXiv feeds cleanly (status starts unverified until tested!)
        if WORKBENCH_PRESETS_PATH.exists():
            try:
                presets = json.loads(WORKBENCH_PRESETS_PATH.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                presets = []
            for preset in presets:
                pid = str(preset.get("id") or "").strip()
                url = str(preset.get("url") or "").strip()
                name = str(preset.get("name") or pid).strip()
                if not pid or not url:
                    continue
                kind = "arxiv" if pid.startswith("arxiv-") else ("rss" if preset.get("kind") == "rss" else "website")
                if kind == "website":
                    continue
                ent_id = f"src_ent_{pid.replace('-', '_')}"
                self.upsert_entity(
                    entity_id=ent_id,
                    entity_type="organization",
                    canonical_name=name,
                    follow_state="candidate",
                    checked_on="2026-12-21",
                )
                self.upsert_channel(
                    channel_id=f"ch_{pid.replace('-', '_')}",
                    entity_id=ent_id,
                    channel_kind=kind,
                    source_role="arxiv_category_feed" if kind == "arxiv" else "official_rss_feed",
                    url=url,
                    channel_status="unverified",
                    capture_mode="unverified",
                    verification_status="verified_identity",
                    note="来自 public-presets.json；未手动实测前保持 unverified，不启用后台定时轮询。",
                )

        # Seed representative GitHub Releases, OpenAlex, and blocked Scholar channels for honest status matrix
        extra_seeds = [
            (
                "repo_vllm", "repo", "vLLM Project", ["vllm"],
                "ch_github_vllm_releases", "github_release", "repo_releases",
                "https://github.com/vllm-project/vllm/releases.atom",
                "unverified", "unverified", "verified_identity",
                "GitHub Releases Atom 公开通道（手动按需刷新）。",
            ),
            (
                "person_song_han", "person", "Song Han (韩松)", ["韩松", "HAN Lab"],
                "ch_openalex_song_han", "openalex", "academic_index",
                "https://api.openalex.org/works?filter=author.search:Song%20Han&per-page=5",
                "unverified", "unverified", "verified_identity",
                "OpenAlex 公开作品与合著图索引（候选关系需人工确认）。",
            ),
            (
                "person_song_han", "person", "Song Han (韩松)", ["韩松", "HAN Lab"],
                "ch_scholar_song_han", "scholar", "academic_index",
                "https://scholar.google.com/citations?user=E0iCaa4AAAAJ",
                "blocked", "rate_limited", "snapshot_only",
                "Google Scholar 限流，不自动抓取、不伪造实时引用数。",
            ),
        ]
        for (
            eid, etype, ename, aliases, cid, ckind, srole, curl,
            cstatus, cmode, vstatus, cnote,
        ) in extra_seeds:
            self.upsert_entity(
                entity_id=eid,
                entity_type=etype,
                canonical_name=ename,
                aliases=aliases,
                follow_state="followed" if eid == "person_song_han" else "candidate",
                checked_on="2026-12-21",
            )
            self.upsert_channel(
                channel_id=cid,
                entity_id=eid,
                channel_kind=ckind,
                source_role=srole,
                url=curl,
                channel_status=cstatus,
                capture_mode=cmode,
                verification_status=vstatus,
                note=cnote,
            )

    # ------------------------------------------------------------------
    # Layer 1 · Immutable Documents, Versions (V1 -> V2), Anchors, FTS5
    # ------------------------------------------------------------------
    def upsert_document_version(
        self,
        *,
        url: str,
        title: str,
        body: str,
        source_kind: str,
        privacy_scope: str = "public",
        author: str | None = None,
        published_at: str | None = None,
        publisher_entity_id: str | None = None,
        channel_id: str | None = None,
        raw_payload: bytes | None = None,
        raw_ext: str = "txt",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert a new document v1 or a revised v(N+1) if content_sha256 changed; idempotent on unchanged."""
        if source_kind == "clip":
            # Hard invariant: local community clips are ALWAYS private.
            privacy_scope = "private"
        canon = canonicalize_v2_url(url)
        doc_id = document_id_for_url(canon)
        norm_body = normalize_body_text(body)
        body_bytes = norm_body.encode("utf-8")
        content_hash, body_blob_path = self.write_blob(body_bytes, ext="md")
        raw_bytes = raw_payload if raw_payload is not None else body_bytes
        raw_hash, raw_blob_path = self.write_blob(raw_bytes, ext=raw_ext)
        now = utc_now()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True)

        with self.connection() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            if doc is None:
                version_num = 1
                version_id = f"ver_{doc_id}_v1_{content_hash[:8]}"
                conn.execute(
                    """
                    INSERT INTO documents(
                      id, canonical_url, source_kind, privacy_scope, publisher_entity_id,
                      channel_id, current_version_id, first_seen_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        doc_id, canon, source_kind, privacy_scope, publisher_entity_id,
                        channel_id, version_id, now, now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO document_versions(
                      id, document_id, version_num, prev_version_id, title, author,
                      published_at, fetched_at, content_sha256, raw_sha256,
                      body_blob_path, raw_blob_path, diff_summary, metadata_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        version_id, doc_id, version_num, None, title.strip() or canon, author,
                        published_at, now, content_hash, raw_hash,
                        body_blob_path, raw_blob_path, None, meta_json,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO documents_fts(document_id, version_id, privacy_scope, title, author, body_text)
                    VALUES(?,?,?,?,?,?)
                    """,
                    (doc_id, version_id, privacy_scope, title.strip() or canon, author or "", norm_body),
                )
                return {
                    "status": "created",
                    "documentId": doc_id,
                    "canonicalUrl": canon,
                    "versionId": version_id,
                    "versionNum": 1,
                    "prevVersionId": None,
                    "contentSha256": content_hash,
                    "diffSummary": None,
                    "privacyScope": privacy_scope,
                }

            # Existing document: check if identical content_sha256 already exists
            same = conn.execute(
                "SELECT * FROM document_versions WHERE document_id=? AND content_sha256=?",
                (doc_id, content_hash),
            ).fetchone()
            if same is not None:
                return {
                    "status": "unchanged",
                    "documentId": doc_id,
                    "canonicalUrl": canon,
                    "versionId": same["id"],
                    "versionNum": int(same["version_num"]),
                    "prevVersionId": same["prev_version_id"],
                    "contentSha256": same["content_sha256"],
                    "diffSummary": same["diff_summary"],
                    "privacyScope": doc["privacy_scope"],
                }

            # Revision detected! Create immutable version_num + 1 linked to prev_version_id.
            latest = conn.execute(
                "SELECT * FROM document_versions WHERE document_id=? ORDER BY version_num DESC LIMIT 1",
                (doc_id,),
            ).fetchone()
            prev_num = int(latest["version_num"]) if latest else 0
            prev_ver_id = latest["id"] if latest else None
            old_body = self.read_blob_text(latest["body_blob_path"]) if latest else ""
            diff_summary = compute_diff_summary(old_body, norm_body)
            version_num = prev_num + 1
            version_id = f"ver_{doc_id}_v{version_num}_{content_hash[:8]}"
            effective_privacy = "private" if (doc["privacy_scope"] == "private" or privacy_scope == "private") else "public"

            conn.execute(
                """
                INSERT INTO document_versions(
                  id, document_id, version_num, prev_version_id, title, author,
                  published_at, fetched_at, content_sha256, raw_sha256,
                  body_blob_path, raw_blob_path, diff_summary, metadata_json
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    version_id, doc_id, version_num, prev_ver_id, title.strip() or canon,
                    author or (latest["author"] if latest else None),
                    published_at or (latest["published_at"] if latest else None),
                    now, content_hash, raw_hash,
                    body_blob_path, raw_blob_path, diff_summary, meta_json,
                ),
            )
            conn.execute(
                "UPDATE documents SET current_version_id=?, privacy_scope=?, updated_at=? WHERE id=?",
                (version_id, effective_privacy, now, doc_id),
            )
            # Refresh FTS5 row for this document to point to latest version
            conn.execute("DELETE FROM documents_fts WHERE document_id=?", (doc_id,))
            conn.execute(
                """
                INSERT INTO documents_fts(document_id, version_id, privacy_scope, title, author, body_text)
                VALUES(?,?,?,?,?,?)
                """,
                (doc_id, version_id, effective_privacy, title.strip() or canon, author or "", norm_body),
            )
            return {
                "status": "revised",
                "documentId": doc_id,
                "canonicalUrl": canon,
                "versionId": version_id,
                "versionNum": version_num,
                "prevVersionId": prev_ver_id,
                "contentSha256": content_hash,
                "diffSummary": diff_summary,
                "privacyScope": effective_privacy,
            }

    def create_passage_anchor(
        self,
        *,
        document_id: str,
        version_id: str,
        content_sha256: str,
        block_id: str,
        start_utf16: int,
        end_utf16: int,
        quote_text: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Bind a UTF-16 passage anchor strictly to current version_id & content_sha256 (else 409)."""
        with self.connection() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
            if doc is None:
                raise KeyError(f"Unknown document_id: {document_id}")
            if doc["current_version_id"] != version_id:
                raise VersionConflictError(
                    f"Stale version_id {version_id}; current version is {doc['current_version_id']}"
                )
            ver = conn.execute("SELECT * FROM document_versions WHERE id=?", (version_id,)).fetchone()
            if ver is None or ver["content_sha256"] != content_sha256:
                raise VersionConflictError("Stale content_sha256 fingerprint for target version")
            anchor_id = f"anc_{uuid4().hex[:16]}"
            now = utc_now()
            qhash = sha256_text(quote_text)
            conn.execute(
                """
                INSERT INTO passage_anchors(
                  id, document_id, version_id, content_sha256, block_id,
                  start_utf16, end_utf16, quote_text, quote_sha256, note, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    anchor_id, document_id, version_id, content_sha256, block_id,
                    start_utf16, end_utf16, quote_text, qhash, note, now,
                ),
            )
            return {
                "id": anchor_id,
                "documentId": document_id,
                "versionId": version_id,
                "contentSha256": content_sha256,
                "blockId": block_id,
                "startUtf16": start_utf16,
                "endUtf16": end_utf16,
                "quoteText": quote_text,
                "note": note,
                "createdAt": now,
            }

    def search_fts(
        self,
        query: str,
        *,
        include_private: bool = True,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        cleaned = query.strip()
        if not cleaned:
            return []
        # Quote tokens safely so arbitrary punctuation never triggers FTS5 syntax errors
        safe_tokens = [f'"{tok.replace(chr(34), "")}"' for tok in cleaned.split() if tok.strip()]
        if not safe_tokens:
            return []
        fts_expr = " ".join(safe_tokens)
        with self.connection() as conn:
            if include_private:
                rows = conn.execute(
                    """
                    SELECT document_id, version_id, privacy_scope, title, author,
                           snippet(documents_fts, 5, '[', ']', '...', 18) AS snippet,
                           bm25(documents_fts) AS rank
                    FROM documents_fts
                    WHERE documents_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (fts_expr, max(1, min(limit, 50))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT document_id, version_id, privacy_scope, title, author,
                           snippet(documents_fts, 5, '[', ']', '...', 18) AS snippet,
                           bm25(documents_fts) AS rank
                    FROM documents_fts
                    WHERE documents_fts MATCH ? AND privacy_scope = 'public'
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (fts_expr, max(1, min(limit, 50))),
                ).fetchall()
            return [
                {
                    "documentId": r["document_id"],
                    "versionId": r["version_id"],
                    "privacyScope": r["privacy_scope"],
                    "title": r["title"],
                    "author": r["author"] or None,
                    "snippet": r["snippet"],
                    "rank": float(r["rank"]),
                }
                for r in rows
            ]

    def list_documents(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT d.*, v.version_num, v.title, v.author, v.published_at, v.fetched_at,
                       v.content_sha256, v.body_blob_path, v.diff_summary, v.metadata_json,
                       c.channel_status, c.channel_kind
                FROM documents d
                JOIN document_versions v ON v.id = d.current_version_id
                LEFT JOIN entity_channels c ON c.id = d.channel_id
                ORDER BY COALESCE(v.published_at, v.fetched_at) DESC, d.id ASC
                LIMIT ?
                """,
                (max(1, min(limit, 500)),),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                body = self.read_blob_text(r["body_blob_path"])
                meta = json.loads(r["metadata_json"] or "{}")
                out.append({
                    "documentId": r["id"],
                    "canonicalUrl": r["canonical_url"],
                    "sourceKind": r["source_kind"],
                    "privacyScope": r["privacy_scope"],
                    "channelId": r["channel_id"],
                    "channelStatus": r["channel_status"] or "verified",
                    "versionId": r["current_version_id"],
                    "versionNum": int(r["version_num"]),
                    "title": r["title"],
                    "author": r["author"],
                    "publishedAt": r["published_at"],
                    "fetchedAt": r["fetched_at"],
                    "contentSha256": r["content_sha256"],
                    "diffSummary": r["diff_summary"],
                    "body": body,
                    "metadata": meta,
                })
            return out

    # ------------------------------------------------------------------
    # Layer 3 & 4 · Interactions, Feature Snapshots, Proposals
    # ------------------------------------------------------------------
    def record_interaction(
        self,
        *,
        action: str,
        document_id: str | None = None,
        version_id: str | None = None,
        entity_id: str | None = None,
        snapshot_id: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        inter_id = f"int_{uuid4().hex[:16]}"
        now = utc_now()
        with self.connection() as conn:
            # Guard foreign keys gracefully if referencing an external read-only D1 doc/entity
            doc_fk = document_id if (
                document_id and conn.execute("SELECT 1 FROM documents WHERE id=?", (document_id,)).fetchone()
            ) else None
            ver_fk = version_id if (
                version_id and conn.execute("SELECT 1 FROM document_versions WHERE id=?", (version_id,)).fetchone()
            ) else None
            ent_fk = entity_id if (
                entity_id and conn.execute("SELECT 1 FROM entities WHERE id=?", (entity_id,)).fetchone()
            ) else None
            snap_fk = snapshot_id if (
                snapshot_id and conn.execute("SELECT 1 FROM feature_snapshots WHERE id=?", (snapshot_id,)).fetchone()
            ) else None
            ctx = dict(context or {})
            if document_id and doc_fk is None:
                ctx["externalDocumentId"] = document_id
            if version_id and ver_fk is None:
                ctx["externalVersionId"] = version_id
            if entity_id and ent_fk is None:
                ctx["externalEntityId"] = entity_id
            conn.execute(
                """
                INSERT INTO user_interactions(
                  id, action, document_id, version_id, entity_id, snapshot_id, context_json, created_at
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    inter_id, action, doc_fk, ver_fk, ent_fk, snap_fk,
                    json.dumps(ctx, ensure_ascii=False, sort_keys=True), now,
                ),
            )
            total = int(conn.execute("SELECT COUNT(*) FROM user_interactions").fetchone()[0])
            return {
                "interactionId": inter_id,
                "action": action,
                "documentId": document_id,
                "versionId": version_id,
                "entityId": entity_id,
                "createdAt": now,
                "totalInteractions": total,
                "rerankerReadyThreshold": RERANKER_READY_THRESHOLD,
                "rerankerReady": total >= RERANKER_READY_THRESHOLD,
            }

    def list_interactions_summary(self) -> dict[str, Any]:
        with self.connection() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM user_interactions").fetchone()[0])
            rows = conn.execute(
                "SELECT action, COUNT(*) AS cnt FROM user_interactions GROUP BY action"
            ).fetchall()
            recent = conn.execute(
                "SELECT id, action, document_id, entity_id, context_json, created_at FROM user_interactions ORDER BY created_at DESC LIMIT 20"
            ).fetchall()
            return {
                "totalInteractions": total,
                "rerankerReadyThreshold": RERANKER_READY_THRESHOLD,
                "rerankerReady": total >= RERANKER_READY_THRESHOLD,
                "byAction": {r["action"]: int(r["cnt"]) for r in rows},
                "recent": [
                    {
                        "id": r["id"],
                        "action": r["action"],
                        "documentId": r["document_id"] or json.loads(r["context_json"]).get("externalDocumentId"),
                        "entityId": r["entity_id"] or json.loads(r["context_json"]).get("externalEntityId"),
                        "createdAt": r["created_at"],
                    }
                    for r in recent
                ],
            }

    def create_proposal(
        self,
        *,
        proposal_type: str,
        payload: dict[str, Any],
        agent_run_id: str | None = None,
    ) -> dict[str, Any]:
        pid = f"prop_{uuid4().hex[:16]}"
        now = utc_now()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO proposals(id, agent_run_id, proposal_type, payload_json, review_status, created_at)
                VALUES(?,?,?,?, 'pending_review', ?)
                """,
                (pid, agent_run_id, proposal_type, json.dumps(payload, ensure_ascii=False, sort_keys=True), now),
            )
        return {
            "id": pid,
            "proposalType": proposal_type,
            "reviewStatus": "pending_review",
            "payload": payload,
            "createdAt": now,
        }

    def list_proposals(self, *, status: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM proposals WHERE review_status=? ORDER BY created_at DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM proposals ORDER BY created_at DESC").fetchall()
            return [
                {
                    "id": r["id"],
                    "proposalType": r["proposal_type"],
                    "reviewStatus": r["review_status"],
                    "payload": json.loads(r["payload_json"]),
                    "reviewedBy": r["reviewed_by"],
                    "reviewedAt": r["reviewed_at"],
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]

    def list_entities(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM entities ORDER BY canonical_name ASC").fetchall()
            return [self._row_to_entity(r) for r in rows]

    def list_edges(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM entity_edges ORDER BY created_at DESC").fetchall()
            return [
                {
                    "id": r["id"],
                    "sourceEntityId": r["source_entity_id"],
                    "targetEntityId": r["target_entity_id"],
                    "edgeType": r["edge_type"],
                    "weight": float(r["weight"]),
                    "status": r["status"],
                    "isCollaboration": bool(r["is_collaboration"]),
                    "evidenceUrl": r["evidence_url"],
                    "evidenceVersionId": r["evidence_version_id"],
                    "note": r["note"],
                    "checkedOn": r["checked_on"],
                    "createdAt": r["created_at"],
                }
                for r in rows
            ]

    @staticmethod
    def _row_to_entity(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "entityType": row["entity_type"],
            "canonicalName": row["canonical_name"],
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "disambiguationNote": row["disambiguation_note"],
            "externalIds": json.loads(row["external_ids_json"] or "{}"),
            "followState": row["follow_state"],
            "checkedOn": row["checked_on"],
        }

    @staticmethod
    def _row_to_channel(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "entityId": row["entity_id"],
            "entityName": row["entity_name"],
            "channelKind": row["channel_kind"],
            "sourceRole": row["source_role"],
            "url": row["url"],
            "canonicalUrl": row["canonical_url"],
            "channelStatus": row["channel_status"],
            "captureMode": row["capture_mode"],
            "verificationStatus": row["verification_status"],
            "etag": row["etag"],
            "lastModified": row["last_modified"],
            "lastCheckedAt": row["last_checked_at"],
            "lastError": row["last_error"],
            "note": row["note"],
            "documentCount": int(row["doc_count"]),
        }
