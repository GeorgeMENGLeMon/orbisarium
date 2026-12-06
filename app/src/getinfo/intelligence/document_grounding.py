from __future__ import annotations

import hashlib
import http.client
import io
import json
import re
import sqlite3
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from getinfo.collectors.common import fetch_url_text, strip_html, trim_text
from getinfo.media.common import DEFAULT_USER_AGENT
from getinfo.utils import append_jsonl, utc_now


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _chunk_text(text: str, *, target_chars: int = 1800) -> list[str]:
    target_chars = max(200, int(target_chars))
    paragraphs: list[str] = []
    for raw_part in text.split("\n\n"):
        part = raw_part.strip()
        if not part:
            continue
        while len(part) > target_chars:
            window = part[: target_chars + 1]
            boundaries = [
                match.end()
                for match in re.finditer(r"(?:[.!?。！？]\s+|\s+)", window)
                if match.end() >= int(target_chars * 0.6)
            ]
            cut = boundaries[-1] if boundaries else target_chars
            segment = part[:cut].strip()
            if segment:
                paragraphs.append(segment)
            part = part[cut:].strip()
        if part:
            paragraphs.append(part)
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in paragraphs:
        separator_size = 2 if current else 0
        if current and size + separator_size + len(paragraph) > target_chars:
            chunks.append("\n\n".join(current))
            current = []
            size = 0
        current.append(paragraph)
        size += (2 if size else 0) + len(paragraph)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _artifact_text(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + len("\n---\n") :]
    return text.strip()


def _chunk_quality(text: str, *, title: str = "", source_url: str = "") -> dict[str, Any]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    clean_lowered = clean.lower()
    context_lowered = f"{title} {source_url}".lower()
    if len(clean) < 120:
        return {"status": "low_information", "reason": "too_short", "score": 0.1}
    boilerplate_markers = (
        "readme",
        "getting started",
        "quickstart",
        "installation",
        "install ",
        "usage",
        "license",
        "contributing",
        "table of contents",
        "homepage",
        "index page",
        "目录",
    )
    substantive_markers = (
        "abstract",
        "method",
        "approach",
        "architecture",
        "algorithm",
        "experiment",
        "evaluation",
        "benchmark",
        "dataset",
        "baseline",
        "metric",
        "ablation",
        "result",
        "limitation",
        "paper",
        "research",
        "model",
        "training",
        "inference",
        "agent",
        "policy",
        "proof",
        "hypothesis",
        "mechanism",
        "evidence",
        "实验",
        "方法",
        "评估",
        "数据集",
        "基准",
        "论文",
        "模型",
        "机制",
        "证据",
    )
    has_boilerplate = any(marker in clean_lowered for marker in boilerplate_markers)
    substantive_hits = [marker for marker in substantive_markers if marker in clean_lowered]
    context_hits = [marker for marker in substantive_markers if marker in context_lowered]
    if has_boilerplate and len(substantive_hits) < 2:
        return {"status": "low_information", "reason": "boilerplate_or_readme", "score": 0.18}
    if ("目录" in clean_lowered or "table of contents" in clean_lowered) and len(clean) < 900 and len(substantive_hits) < 2:
        return {"status": "low_information", "reason": "table_of_contents", "score": 0.22}
    all_hits = sorted(set([*substantive_hits, *context_hits[:2]]))
    score = min(0.95, 0.45 + 0.08 * len(set(substantive_hits)) + min(len(clean), 3000) / 10000)
    return {
        "status": "usable",
        "reason": "substantive_source_text" if substantive_hits else "long_source_text",
        "score": round(score, 3),
        "signals": all_hits[:12],
    }


def _arxiv_id_from_url(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = urllib.parse.urlparse(text)
    path = parsed.path.rstrip("/")
    match = re.search(r"/(?:abs|pdf|html)/([^/?#]+)", path)
    if match:
        return match.group(1).removesuffix(".pdf")
    match = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", text)
    return match.group(1) if match else ""


def _publication_fulltext_urls(row: sqlite3.Row) -> list[tuple[str, str]]:
    canonical_url = str(row["canonical_url"] or "").strip()
    pdf_url = str(row["pdf_url"] or "").strip()
    raw = _loads(row["raw_json"])
    raw_pdf = str(raw.get("pdf_url") or "").strip()
    arxiv_id = str(row["arxiv_id"] or raw.get("arxiv_id") or "").strip()
    arxiv_id = arxiv_id or _arxiv_id_from_url(pdf_url) or _arxiv_id_from_url(canonical_url)
    candidates: list[tuple[str, str]] = []
    if arxiv_id:
        candidates.extend(
            [
                ("arxiv_pdf_fulltext", f"https://arxiv.org/pdf/{arxiv_id}"),
                ("arxiv_pdf_fulltext", f"https://arxiv.org/pdf/{arxiv_id}.pdf"),
                ("arxiv_html_fulltext", f"https://arxiv.org/html/{arxiv_id}"),
            ]
        )
    for url in (pdf_url, raw_pdf):
        if url:
            candidates.append(("arxiv_pdf_fulltext" if "arxiv.org/pdf/" in url else "publication_pdf_fulltext", url))
    if canonical_url and "arxiv.org/html/" in canonical_url:
        candidates.append(("arxiv_html_fulltext", canonical_url))
    seen: set[str] = set()
    deduped: list[tuple[str, str]] = []
    for method, url in candidates:
        if url in seen:
            continue
        seen.add(url)
        deduped.append((method, url))
    return deduped


def _fetch_binary(url: str, *, timeout: float = 25.0) -> bytes:
    last_error: Exception | None = None
    for _attempt in range(2):
        request = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except http.client.IncompleteRead as exc:
            last_error = exc
            if exc.partial and len(exc.partial) > 1_000_000:
                return exc.partial
        except Exception as exc:
            last_error = exc
    if last_error:
        raise last_error
    return b""


def _extract_pdf_text(data: bytes, *, max_pages: int = 24) -> str:
    try:
        from pypdf import PdfReader
    except Exception:  # pragma: no cover - dependency availability varies by runtime
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:
        return ""
    parts: list[str] = []
    for page in list(reader.pages)[:max_pages]:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            parts.append(text.strip())
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(parts)).strip()


def _extract_html_text(html: str) -> str:
    html = re.sub(r"(?is)<script\b[^>]*>.*?</script>", " ", html)
    html = re.sub(r"(?is)<style\b[^>]*>.*?</style>", " ", html)
    html = re.sub(r"(?is)<nav\b[^>]*>.*?</nav>", " ", html)
    html = re.sub(r"(?is)<header\b[^>]*>.*?</header>", " ", html)
    html = re.sub(r"(?is)<footer\b[^>]*>.*?</footer>", " ", html)
    text = strip_html(html)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(
        r"(?i)\bTitle:\s*Content selection saved\.\s*Describe the issue below:\s*Description:\s*",
        " ",
        text,
    )
    text = re.sub(r"(?i)\bLicense:\s*arXiv\.org perpetual non-exclusive license\s*", " ", text)
    text = re.sub(r"(?i)\bReport Issue Back to Abstract Download PDF\s*", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # arXiv HTML can include navigation and math rendering scaffolding. Keep
    # enough context for analysis while dropping tiny extraction failures.
    return text if len(text) >= 1000 else ""


def _fetch_publication_text(method: str, url: str) -> tuple[str, dict[str, Any]]:
    if "pdf" in method or url.lower().endswith(".pdf") or "/pdf/" in url:
        data = _fetch_binary(url)
        text = _extract_pdf_text(data)
        return text, {"bytes": len(data), "extractor": "pypdf"}
    html = fetch_url_text(url, timeout=25.0)
    text = _extract_html_text(html)
    return text, {"bytes": len(html.encode("utf-8")), "extractor": "html_strip"}


def _publication_has_fulltext_document(conn: sqlite3.Connection, *, row: sqlite3.Row) -> bool:
    title = str(row["title"] or "")
    canonical_url = str(row["canonical_url"] or "")
    pdf_url = str(row["pdf_url"] or "")
    title_like = f"%{title[:120]}%" if title else "%"
    found = conn.execute(
        """
        SELECT 1
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE (
            (sd.source_url = ? AND ? != '')
            OR (sd.source_url = ? AND ? != '')
            OR (LOWER(sd.title) LIKE LOWER(?) AND ? != '')
        )
          AND sd.extraction_method IN ('arxiv_html_fulltext', 'arxiv_pdf_fulltext', 'publication_pdf_fulltext')
          AND dc.char_count >= 500
        LIMIT 1
        """,
        (canonical_url, canonical_url, pdf_url, pdf_url, title_like, title),
    ).fetchone()
    return found is not None


def backfill_publication_fulltexts(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 5,
    max_pages: int = 24,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Fetch public paper full text and persist it as source document chunks.

    This fills the gap between paper discovery and analysis-first reporting:
    paper collectors often know only the title/abstract. For public arXiv
    papers, this stage retrieves HTML/PDF text and stores chunks that
    `daily_heavy` and the report family can actually read.
    """

    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "publication-fulltext-backfill.jsonl"
    rows = conn.execute(
        """
        SELECT id, title, canonical_url, pdf_url, venue, published_at, doi, arxiv_id, raw_json
        FROM publications
        ORDER BY published_at DESC, id ASC
        LIMIT ?
        """,
        (max(limit * 5, limit),),
    ).fetchall()
    selected = [row for row in rows if not _publication_has_fulltext_document(conn, row=row)][:limit]
    if dry_run:
        append_jsonl(trace_path, {"event": "publication_fulltext_backfill.dry_run", "candidate_count": len(selected), "at": utc_now()})
        return {"status": "pass", "candidate_count": len(selected), "document_count": 0, "chunk_count": 0}

    docs_dir = artifact_dir / "publication-fulltexts"
    docs_dir.mkdir(parents=True, exist_ok=True)
    document_count = 0
    chunk_count = 0
    failure_count = 0
    results: list[dict[str, Any]] = []
    for row in selected:
        title = str(row["title"] or "Untitled publication")
        publication_id = str(row["id"])
        attempts: list[dict[str, Any]] = []
        fetched_text = ""
        fetched_url = ""
        fetched_method = ""
        fetch_meta: dict[str, Any] = {}
        for method, url in _publication_fulltext_urls(row):
            try:
                text, meta = _fetch_publication_text(method, url)
                attempts.append({"method": method, "url": url, "status": "pass", "char_count": len(text), **meta})
                if len(text) >= 1500:
                    fetched_text = text
                    fetched_url = url
                    fetched_method = method
                    fetch_meta = meta
                    break
            except Exception as exc:  # pragma: no cover - network dependent
                attempts.append({"method": method, "url": url, "status": "error", "error": str(exc)})
        if not fetched_text:
            failure_count += 1
            result = {"publication_id": publication_id, "title": title, "status": "blocked", "attempts": attempts}
            results.append(result)
            append_jsonl(trace_path, {"event": "publication_fulltext_backfill.blocked", **result, "at": utc_now()})
            continue
        original_path = docs_dir / f"{publication_id}.fulltext.txt"
        original_path.write_text(f"{title}\n{fetched_url}\n\n{fetched_text}\n", encoding="utf-8")
        now = utc_now()
        document_id = f"doc_pub_fulltext_{_digest(publication_id, fetched_url)}"
        raw_json = {
            "run_id": run_id,
            "publication_id": publication_id,
            "canonical_url": row["canonical_url"],
            "pdf_url": row["pdf_url"],
            "venue": row["venue"],
            "published_at": row["published_at"],
            "doi": row["doi"],
            "arxiv_id": row["arxiv_id"],
            "fetch": {"method": fetched_method, "url": fetched_url, **fetch_meta},
            "attempts": attempts,
            "source": "publication_fulltext_backfill",
        }
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES (?, NULL, NULL, ?, ?, 'paper_fulltext', 'public', 'private_review_required',
                    ?, NULL, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              title=excluded.title,
              source_url=excluded.source_url,
              extraction_method=excluded.extraction_method,
              original_path=excluded.original_path,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                document_id,
                fetched_url or str(row["canonical_url"] or row["pdf_url"] or ""),
                title,
                fetched_method,
                str(original_path),
                json.dumps(raw_json, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        document_count += 1
        chunks = _chunk_text(fetched_text, target_chars=6000)
        for index, chunk in enumerate(chunks):
            chunk_id = f"chunk_{_digest(document_id, index, chunk)}"
            quality = _chunk_quality(chunk, title=title, source_url=fetched_url)
            conn.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
                VALUES (?, ?, ?, '[]', ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, chunk_index) DO UPDATE SET
                  text=excluded.text,
                  char_count=excluded.char_count,
                  content_hash=excluded.content_hash,
                  raw_json=excluded.raw_json
                """,
                (
                    chunk_id,
                    document_id,
                    index,
                    chunk,
                    len(chunk),
                    hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:16],
                    json.dumps(
                        {
                            "source": "publication_fulltext_backfill",
                            "chunk_index": index,
                            "publication_id": publication_id,
                            "content_quality": quality,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    now,
                ),
            )
            if index < 4 and quality["status"] == "usable":
                conn.execute(
                    """
                    INSERT INTO evidence_spans
                      (id, document_id, chunk_id, block_id, normalized_event_id, claim_type,
                       claim_text, quote_text, confidence, raw_json, created_at)
                    VALUES (?, ?, ?, NULL, NULL, 'paper_fulltext_excerpt', ?, ?, 0.76, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (
                        f"span_{_digest(document_id, chunk_id)}",
                        document_id,
                        chunk_id,
                        f"Paper full-text chunk {index} grounds analysis for {title}",
                        chunk[:700],
                        json.dumps({"source": "publication_fulltext_backfill", "content_quality": quality}, ensure_ascii=False),
                        now,
                    ),
                )
            chunk_count += 1
        result = {
            "publication_id": publication_id,
            "title": trim_text(title, 160),
            "status": "pass",
            "method": fetched_method,
            "source_url": fetched_url,
            "char_count": len(fetched_text),
            "chunk_count": len(chunks),
            "attempts": attempts,
        }
        results.append(result)
        append_jsonl(trace_path, {"event": "publication_fulltext_backfill.document_ready", **result, "at": now})
    conn.commit()
    summary = {
        "status": "pass",
        "candidate_count": len(selected),
        "document_count": document_count,
        "chunk_count": chunk_count,
        "failure_count": failure_count,
        "publications": results[:20],
    }
    append_jsonl(trace_path, {"event": "publication_fulltext_backfill.completed", **summary, "at": utc_now()})
    return summary


def ensure_source_documents(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    max_documents: int = 50,
    artifact_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Promote markdown artifacts into source_documents/document_chunks.

    This is the bridge from "we saved an original file" to "daily_heavy must
    ground analysis in document chunks." It is intentionally deterministic:
    when a markdown artifact exists for a raw/normalized event, it becomes a
    source document without asking an LLM to summarize it first.
    """

    trace_path = artifact_dir / "document-grounding.jsonl"
    scoped_artifact_ids = tuple(
        str(item).strip() for item in (artifact_ids or ()) if str(item).strip()
    )
    artifact_scope_sql = ""
    params: list[Any] = []
    if scoped_artifact_ids:
        artifact_scope_sql = (
            "AND a.id IN (" + ",".join("?" for _ in scoped_artifact_ids) + ")"
        )
        params.extend(scoped_artifact_ids)
    params.append(max_documents)
    cursor = conn.execute(
        f"""
        SELECT
          a.id AS artifact_id,
          a.uri,
          a.artifact_type,
          a.raw_event_id,
          re.url,
          re.title,
          re.provenance_json,
          ne.id AS normalized_event_id,
          ne.normalized_json
        FROM artifacts a
        LEFT JOIN raw_events re ON re.id = a.raw_event_id
        LEFT JOIN normalized_events ne ON ne.raw_event_id = re.id
        WHERE (
          a.media_type = 'text/markdown'
          OR a.artifact_type LIKE '%markdown%'
          OR a.uri LIKE '%.md'
        )
        AND COALESCE(
              json_extract(re.raw_json, '$.item.raw.fetch_validation.status'),
              'pass'
            ) = 'pass'
        AND COALESCE(json_extract(re.provenance_json, '$.quarantined'), 0) = 0
        {artifact_scope_sql}
        ORDER BY a.created_at DESC, a.id ASC
        LIMIT ?
        """,
        tuple(params),
    )
    column_names = tuple(item[0] for item in cursor.description or ())
    rows = [
        dict(zip(column_names, row)) if not isinstance(row, sqlite3.Row) else dict(row)
        for row in cursor.fetchall()
    ]

    document_count = 0
    chunk_count = 0
    usable_chunk_count = 0
    low_information_chunk_count = 0
    for row in rows:
        uri = str(row["uri"] or "")
        path = Path(uri)
        if not path.is_absolute():
            path = (artifact_dir.parent.parent.parent / uri).resolve()
        text = _artifact_text(path)
        if not text:
            continue
        normalized = _loads(row["normalized_json"])
        provenance = _loads(row["provenance_json"])
        source_url = str(row["url"] or normalized.get("canonical_url") or normalized.get("url") or uri)
        title = str(row["title"] or normalized.get("title") or path.stem)
        document_id = f"doc_{_digest(row['artifact_id'], source_url, path)}"
        now = utc_now()
        raw_json = {
            "run_id": run_id,
            "artifact_id": row["artifact_id"],
            "artifact_type": row["artifact_type"],
            "provenance": provenance,
            "source": "document_grounding",
        }
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, original_artifact_id,
               original_path, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              normalized_event_id=excluded.normalized_event_id,
              raw_event_id=excluded.raw_event_id,
              source_url=excluded.source_url,
              title=excluded.title,
              original_path=excluded.original_path,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                document_id,
                row["normalized_event_id"],
                row["raw_event_id"],
                source_url,
                title,
                str(normalized.get("source_type") or provenance.get("source_type") or "source_document"),
                str(normalized.get("privacy_level") or provenance.get("privacy_scope") or "public"),
                str(provenance.get("license_status") or "private_review_required"),
                "markdown_artifact",
                row["artifact_id"],
                str(path),
                json.dumps(raw_json, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        document_count += 1
        chunks = _chunk_text(text)
        for index, chunk in enumerate(chunks):
            chunk_id = f"chunk_{_digest(document_id, index, chunk)}"
            quality = _chunk_quality(chunk, title=title, source_url=source_url)
            if quality["status"] == "usable":
                usable_chunk_count += 1
            else:
                low_information_chunk_count += 1
            conn.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, chunk_index) DO UPDATE SET
                  text=excluded.text,
                  char_count=excluded.char_count,
                  content_hash=excluded.content_hash,
                  raw_json=excluded.raw_json
                """,
                (
                    chunk_id,
                    document_id,
                    index,
                    "[]",
                    chunk,
                    len(chunk),
                    hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:16],
                    json.dumps(
                        {
                            "source": "document_grounding",
                            "chunk_index": index,
                            "content_quality": quality,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    now,
                ),
            )
            if index < 3 and quality["status"] == "usable":
                conn.execute(
                    """
                    INSERT INTO evidence_spans
                      (id, document_id, chunk_id, block_id, normalized_event_id, claim_type,
                       claim_text, quote_text, confidence, raw_json, created_at)
                    VALUES (?, ?, ?, NULL, ?, 'source_excerpt', ?, ?, 0.72, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """,
                    (
                        f"span_{_digest(document_id, chunk_id)}",
                        document_id,
                        chunk_id,
                        row["normalized_event_id"],
                        f"Document chunk {index} grounds analysis for {title}",
                        chunk[:500],
                        json.dumps({"source": "document_grounding", "content_quality": quality}, ensure_ascii=False),
                        now,
                    ),
                )
            append_jsonl(
                artifact_dir / "document-chunks.jsonl",
                {
                    "run_id": run_id,
                    "document_id": document_id,
                    "chunk_id": chunk_id,
                    "chunk_index": index,
                    "normalized_event_id": row["normalized_event_id"],
                    "source_url": source_url,
                    "title": title,
                    "char_count": len(chunk),
                    "content_quality": quality,
                    "text": chunk,
                    "at": now,
                },
            )
            chunk_count += 1
        append_jsonl(
            trace_path,
            {
                "event": "document_grounding.document_ready",
                "document_id": document_id,
                "normalized_event_id": row["normalized_event_id"],
                "chunks": len(chunks),
                "usable_chunks": sum(1 for chunk in chunks if _chunk_quality(chunk, title=title, source_url=source_url)["status"] == "usable"),
                "at": now,
            },
        )
        source_record_id = str(normalized.get("source_record_id") or "").strip()
        if source_record_id and source_record_id != str(row["normalized_event_id"] or ""):
            alias_source_url = str(normalized.get("source_record_url") or source_url)
            alias_title = str(normalized.get("source_record_title") or title)
            alias_document_id = f"doc_{_digest(row['artifact_id'], source_record_id, alias_source_url, path, 'record_repair_alias')}"
            alias_raw_json = {
                "run_id": run_id,
                "artifact_id": row["artifact_id"],
                "artifact_type": row["artifact_type"],
                "provenance": provenance,
                "source": "document_grounding_record_repair_alias",
                "repair_source_normalized_event_id": row["normalized_event_id"],
                "repair_source_url": source_url,
            }
            conn.execute(
                """
                INSERT INTO source_documents
                  (id, normalized_event_id, raw_event_id, source_url, title, source_type,
                   privacy_scope, license_status, extraction_method, original_artifact_id,
                   original_path, raw_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  normalized_event_id=excluded.normalized_event_id,
                  raw_event_id=excluded.raw_event_id,
                  source_url=excluded.source_url,
                  title=excluded.title,
                  original_path=excluded.original_path,
                  raw_json=excluded.raw_json,
                  updated_at=excluded.updated_at
                """,
                (
                    alias_document_id,
                    source_record_id,
                    row["raw_event_id"],
                    alias_source_url,
                    alias_title,
                    str(normalized.get("source_type") or provenance.get("source_type") or "source_document"),
                    str(normalized.get("privacy_level") or provenance.get("privacy_scope") or "public"),
                    str(provenance.get("license_status") or "private_review_required"),
                    "markdown_artifact_record_repair_alias",
                    row["artifact_id"],
                    str(path),
                    json.dumps(alias_raw_json, ensure_ascii=False, sort_keys=True),
                    now,
                    now,
                ),
            )
            document_count += 1
            chunks = _chunk_text(text)
            for index, chunk in enumerate(chunks):
                alias_chunk_id = f"chunk_{_digest(alias_document_id, index, chunk)}"
                alias_quality = _chunk_quality(chunk, title=alias_title, source_url=alias_source_url)
                if alias_quality["status"] == "usable":
                    usable_chunk_count += 1
                else:
                    low_information_chunk_count += 1
                conn.execute(
                    """
                    INSERT INTO document_chunks
                      (id, document_id, chunk_index, block_ids_json, text, char_count, content_hash, raw_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(document_id, chunk_index) DO UPDATE SET
                      text=excluded.text,
                      char_count=excluded.char_count,
                      content_hash=excluded.content_hash,
                      raw_json=excluded.raw_json
                    """,
                    (
                        alias_chunk_id,
                        alias_document_id,
                        index,
                        "[]",
                        chunk,
                        len(chunk),
                        hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:16],
                        json.dumps(
                            {
                                "source": "document_grounding_record_repair_alias",
                                "chunk_index": index,
                                "repair_source_normalized_event_id": row["normalized_event_id"],
                                "content_quality": alias_quality,
                            },
                            ensure_ascii=False,
                            sort_keys=True,
                        ),
                        now,
                    ),
                )
                if index < 3 and alias_quality["status"] == "usable":
                    conn.execute(
                        """
                        INSERT INTO evidence_spans
                          (id, document_id, chunk_id, block_id, normalized_event_id, claim_type,
                           claim_text, quote_text, confidence, raw_json, created_at)
                        VALUES (?, ?, ?, NULL, ?, 'source_excerpt', ?, ?, 0.70, ?, ?)
                        ON CONFLICT(id) DO NOTHING
                        """,
                        (
                            f"span_{_digest(alias_document_id, alias_chunk_id)}",
                            alias_document_id,
                            alias_chunk_id,
                            source_record_id,
                            f"Repair evidence chunk {index} grounds record-level analysis for {alias_title}",
                            chunk[:500],
                            json.dumps(
                                {
                                    "source": "document_grounding_record_repair_alias",
                                    "repair_source_normalized_event_id": row["normalized_event_id"],
                                    "content_quality": alias_quality,
                                },
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            now,
                        ),
                    )
                append_jsonl(
                    artifact_dir / "document-chunks.jsonl",
                    {
                        "run_id": run_id,
                        "document_id": alias_document_id,
                        "chunk_id": alias_chunk_id,
                        "chunk_index": index,
                        "normalized_event_id": source_record_id,
                        "source_url": alias_source_url,
                        "title": alias_title,
                        "char_count": len(chunk),
                        "content_quality": alias_quality,
                        "text": chunk,
                        "record_repair_alias": True,
                        "repair_source_normalized_event_id": row["normalized_event_id"],
                        "at": now,
                    },
                )
                chunk_count += 1
            append_jsonl(
                trace_path,
                {
                    "event": "document_grounding.record_repair_alias_ready",
                    "document_id": alias_document_id,
                    "normalized_event_id": source_record_id,
                    "repair_source_normalized_event_id": row["normalized_event_id"],
                    "chunks": len(chunks),
                    "usable_chunks": sum(1 for chunk in chunks if _chunk_quality(chunk, title=alias_title, source_url=alias_source_url)["status"] == "usable"),
                    "at": now,
                },
            )
    conn.commit()
    result = {
        "status": "pass",
        "document_count": document_count,
        "chunk_count": chunk_count,
        "usable_chunk_count": usable_chunk_count,
        "low_information_chunk_count": low_information_chunk_count,
    }
    append_jsonl(trace_path, {"event": "document_grounding.completed", **result, "at": utc_now()})
    return result
