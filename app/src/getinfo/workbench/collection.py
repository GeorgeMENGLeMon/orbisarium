"""One manual collection at a time, in a dedicated public reading workspace."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from protego import Protego
from pydantic import BaseModel, StrictBool

from getinfo.discovery.materials import WorkspaceResearch
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.network import FetchError, fetch


def now():
    return datetime.now(timezone.utc).isoformat()


def instant(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def mark_workspace(root: Path):
    root = root.expanduser().resolve()
    if root.is_relative_to((Path.home() / ".local/share/getinformation").resolve()):
        raise ValueError(
            "Choose a new public reading workspace outside existing private installations"
        )
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    marker = root / ".orbisarium-public-reading-v1"
    if marker.is_file() and marker.read_bytes() == b"public-reading-v1\n":
        return
    if any(root.iterdir()):
        raise ValueError(
            "Collection requires an empty or previously initialized public reading workspace"
        )
    with marker.open("xb") as file:
        file.write(b"public-reading-v1\n")


TRUSTED_ORIGINS = frozenset(
    (
        "rss.arxiv.org",
        "arxiv.org",
        "export.arxiv.org",
        "research.google",
        "deepmind.google",
        "blog.google",
        "cloud.google.com",
        "openai.com",
        "developers.openai.com",
        "hashgraph.com",
        "www.hashgraph.com",
        "lilianweng.github.io",
        "simonwillison.net",
    )
)


class PublicSession:
    """No retries on denial, cached robots per origin, bounded serial requests."""

    def __init__(self, stop, fetcher=fetch, *, request_timeout=12):
        self.stop, self.fetcher = stop, fetcher
        self.request_timeout = request_timeout
        self.rules, self.next_at, self.denied = {}, {}, {}
        self.remaining = int(os.getenv("ORBISARIUM_REQUEST_BUDGET", "80"))
        if not 1 <= self.remaining <= 80:
            raise ValueError("ORBISARIUM_REQUEST_BUDGET must be between 1 and 80")
        self.deadline = time.monotonic() + 360

    def __call__(self, url, **options):
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
        ):
            raise ValueError("Only public HTTPS preset addresses are allowed")
        origin = "https://" + parsed.netloc
        if origin in self.denied:
            raise ValueError("Earlier same-origin failure: " + self.denied[origin])

        def attempt(target, check_redirect, size, delay):
            wait = max(0, self.next_at.get(origin, 0) - time.monotonic())
            if wait > 15 or self.remaining <= 0 or time.monotonic() + wait >= self.deadline:
                raise TimeoutError("Collection request budget or crawl delay reached")
            if self.stop.wait(wait):
                raise InterruptedError("Cancelled")
            self.remaining -= 1
            try:
                return self.fetcher(
                    target,
                    max_bytes=size,
                    deadline_seconds=min(self.request_timeout, max(1, self.deadline - time.monotonic())),
                    redirect_policy=check_redirect,
                    trusted_proxy_hosts=TRUSTED_ORIGINS
                    if os.getenv("GETINFO_COLLECTION_PROXY_DNS") == "1"
                    else frozenset(),
                )
            finally:
                self.next_at[origin] = time.monotonic() + delay

        def request(target, check_redirect, size, delay):
            try:
                return attempt(target, check_redirect, size, delay)
            except FetchError as exc:
                # Back off once only for transient wire failures, on exactly the
                # same route. Denials, certificate errors and site policy are final.
                if exc.phase not in {
                    "tls",
                    "tcp_connect",
                    "response_headers",
                    "response_body",
                } or not any(
                    s in str(exc).lower()
                    for s in ("timed out", "unexpected_eof", "connection reset")
                ):
                    raise
                self.next_at[origin] = max(self.next_at[origin], time.monotonic() + 2)
                return attempt(target, check_redirect, size, delay)

        def same_origin(dest):
            other = urlsplit(dest)
            if (other.scheme, other.netloc) != (parsed.scheme, parsed.netloc):
                raise PermissionError("Cross-origin redirect refused")

        if origin not in self.rules:
            try:
                res = request(origin + "/robots.txt", same_origin, 512_000, 1)
                txt = res.payload.decode("utf-8-sig", errors="replace")
                if "<html" in txt[:4000].lower() or "<!doctype html" in txt[:4000].lower():
                    raise PermissionError("Robots policy returned HTML")
            except ValueError as exc:
                if "HTTP 404" not in str(exc) and "HTTP 410" not in str(exc):
                    self.denied[origin] = str(exc)
                    raise
                txt = ""
            self.rules[origin] = Protego.parse(txt)
        rules = self.rules[origin]
        agent = "GetInformation-Reader/0.1"

        def allowed(dest):
            same_origin(dest)
            if not rules.can_fetch(dest, agent):
                raise PermissionError("Blocked by robots.txt")
            if policy := options.get("redirect_policy"):
                policy(dest)

        allowed(url)
        delay = max(1, rules.crawl_delay(agent) or 0)
        if rate := rules.request_rate(agent):
            delay = max(delay, rate.seconds / rate.requests)
        self.next_at[origin] = max(self.next_at.get(origin, 0), time.monotonic() + delay - 1)
        try:
            return request(
                url, allowed, min(options.get("max_bytes", 8_000_000), 12_000_000), delay
            )
        except ValueError as exc:
            if any(code in str(exc) for code in ("HTTP 403", "HTTP 429", "HTTP 401")):
                self.denied[origin] = str(exc)
            raise


class Toggle(BaseModel):
    enabled: StrictBool


class Collection:
    def __init__(self, store):
        from .presets import load_presets

        self.store = store
        self.presets = {p["id"]: p for p in load_presets()}
        self.lock, self.stop, self.thread = threading.RLock(), threading.Event(), None
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reading_sources(id TEXT PRIMARY KEY, enabled INTEGER, health TEXT);
                CREATE TABLE IF NOT EXISTS reading_runs(id TEXT PRIMARY KEY, state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reading_entries(source TEXT,url TEXT, entry TEXT, PRIMARY KEY(source,url));
            """)
            for p in self.presets.values():
                db.execute(
                    "INSERT OR IGNORE INTO reading_sources VALUES(?,?,?)",
                    (p["id"], int(p["enabled"]), "{}"),
                )

    def state(self):
        with self.store.connection() as db:
            presets = [
                {
                    **self.presets[k],
                    "enabled": bool(on),
                    "status": "unchecked",
                    "lastChecked": None,
                    "lastSuccess": None,
                    "counts": {},
                    "error": None,
                    **json.loads(h),
                }
                for k, on, h in db.execute("SELECT * FROM reading_sources")
                if k in self.presets
            ]
            last = db.execute(
                "SELECT state FROM reading_runs ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            entries = [
                {**json.loads(e[0]), "read": bool(e[1]), "saved": bool(e[2])}
                for e in db.execute("""SELECT e.entry,s.read,s.saved FROM reading_entries e
                    LEFT JOIN wb_read_state s ON s.event_id=json_extract(e.entry,'$.eventId')
                    ORDER BY e.rowid DESC""")
            ]
            selection = db.execute("SELECT selected_id FROM wb_session WHERE id=1").fetchone()
        unique = {}
        for entry in entries:
            match = unique.setdefault(entry["url"], entry)
            ids = match.setdefault("sourceIds", [match["sourceId"]])
            if entry["sourceId"] not in ids:
                ids.append(entry["sourceId"])
            if entry.get("eventId") and not match.get("eventId"):
                unique[entry["url"]] = {**entry, "sourceIds": ids}
        return {
            "presets": presets,
            "job": json.loads(last[0]) if last else None,
            "articles": list(unique.values()),
            "selectedId": selection[0] if selection else None,
        }

    def save_job(self, job):
        with self.store.connection() as db:
            db.execute(
                "INSERT INTO reading_runs VALUES(?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state",
                (job["id"], json.dumps(job)),
            )

    def startup(self):
        job = self.state()["job"]
        if not job:
            self.start()
        elif job["status"] == "running":
            self.save_job(
                {
                    **job,
                    "status": "interrupted",
                    "error": "Previous process stopped. Refresh to retry.",
                }
            )

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return self.state()["job"]
            selected = [p for p in self.state()["presets"] if p["enabled"]]
            job = dict(
                id=uuid.uuid4().hex, status="running", processed=0, total=len(selected), error=None
            )
            self.save_job(job)
            self.stop.clear()
            self.thread = threading.Thread(target=self.run, args=(job, selected), daemon=True)
            self.thread.start()
            return dict(job)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join()

    def set_enabled(self, key, enabled):
        if key not in self.presets:
            raise KeyError(key)
        with self.store.connection() as db:
            db.execute("UPDATE reading_sources SET enabled=? WHERE id=?", (int(enabled), key))
        return {"id": key, "enabled": enabled}

    def run(self, job, sources):
        from .presets import discover, enrich_arxiv

        successes = errors = body_errors = 0
        paper_details = {}
        try:
            session = PublicSession(self.stop)
            for source in sources:
                if self.stop.is_set():
                    break
                count = Counter()
                health = dict(
                    lastChecked=now(),
                    lastSuccess=source.get("lastSuccess"),
                    status="failed",
                    error=None,
                )
                try:
                    candidates = discover(source, session)
                    count["discovered"] = len(candidates)
                    health.update(status="ok", lastSuccess=now())
                    successes += 1
                    cutoff = datetime.now(timezone.utc) - timedelta(days=14)
                    attempted = 0
                    for index, candidate in enumerate(candidates[:100]):
                        if self.stop.is_set():
                            break
                        if source["id"].startswith("arxiv") and index == 0:
                            link = candidate["url"]
                            if link not in paper_details:
                                try:
                                    paper_details[link] = enrich_arxiv(candidate, session)
                                except (ValueError, OSError) as exc:
                                    paper_details[link] = {
                                        **candidate,
                                        "detail_error": str(exc)[:400],
                                    }
                            candidate = paper_details[link]
                        dates = [
                            d
                            for k in ("published_at", "updated_at")
                            if (d := instant(candidate.get(k)))
                        ]
                        if dates and max(dates) < cutoff:
                            continue
                        try_body = attempted < 3 and not source["id"].startswith("arxiv")
                        entry = self.record(job["id"], source, candidate, session, try_body)
                        attempted += int(try_body)
                        attempt = entry.get("lastAttemptQuality", entry["quality"])
                        count[attempt] += 1
                        body_errors += int(attempt in {"FAILED", "BLOCKED"})
                except Exception as exc:
                    errors += 1
                    health.update(
                        status="partial" if health["status"] == "ok" else "failed",
                        error=str(exc)[:400],
                    )
                with self.store.connection() as db:
                    db.execute(
                        "UPDATE reading_sources SET health=? WHERE id=?",
                        (json.dumps({**health, "counts": dict(count)}), source["id"]),
                    )
                job["processed"] += 1
                self.save_job(job)
            job["status"] = (
                "cancelled"
                if self.stop.is_set()
                else "failed"
                if errors and not successes
                else "partial"
                if errors or body_errors
                else "success"
            )
        except Exception as exc:
            job.update(status="failed", error=str(exc)[:400])
        finally:
            self.save_job(job)

    def record(self, run_id, source, row, session, try_body):
        from .ingest import classify_html

        url = canonicalize_url(row["url"])
        excerpt = (row.get("excerpt") or "")[:4000]
        entry = dict(
            eventId=None,
            title=row["title"],
            url=url,
            sourceId=source["id"],
            author=row.get("author"),
            publishedAt=row.get("published_at"),
            updatedAt=row.get("updated_at"),
            capturedAt=now(),
            quality="EXCERPT_ONLY" if excerpt else "METADATA_ONLY",
            reason="Discovery metadata; no verified full text",
            importantReason=None,
            excerpt=(row.get("abstract") or excerpt)[:12000],
            pdfUrl=row.get("pdf_url"),
            htmlUrl=row.get("html_url"),
            detailError=row.get("detail_error"),
        )
        if try_body:
            try:
                response = session(row["url"])
                assessment = classify_html(response.url, response.payload, response.content_type)
                article = assessment.article
                if article is None:
                    entry.update(
                        quality=assessment.status,
                        reason=assessment.reason,
                        excerpt=assessment.excerpt or excerpt,
                    )
                    return self.persist_entry(source, url, entry)
                title_key = lambda s: re.sub(r"[^\w]", "", s.casefold())
                expected, found = title_key(row["title"]), title_key(article.title)
                if (
                    expected not in found
                    and found not in expected
                    and source["id"] != "openai-changelog"
                ):
                    entry.update(
                        quality="FAILED", reason="Article title differs from discovery record"
                    )
                    return self.persist_entry(source, url, entry)
                article.source_label = source["name"]
                if not article.published_at and entry["publishedAt"]:
                    article.published_at, article.publication_source = (
                        entry["publishedAt"],
                        "discovery_feed",
                    )
                article.updated_at = article.updated_at or entry["updatedAt"]
                saved = WorkspaceResearch(self.store).save_material(article, run_id=run_id)
                entry.update(
                    eventId=saved["eventId"],
                    versionId=saved["documentVersionId"],
                    quality="FULL_TEXT",
                    reason="Checked and saved article body",
                    title=article.title,
                    publishedAt=article.published_at,
                    updatedAt=article.updated_at,
                    author=article.author or entry["author"],
                )
                if any(
                    urlsplit(link).hostname == "github.com"
                    and len(urlsplit(link).path.strip("/").split("/")) >= 2
                    for link in article.links
                ):
                    entry["importantReason"] = (
                        "Primary article includes a linked code repository for inspection"
                    )
            except Exception as exc:
                reason = str(exc)[:400]
                entry.update(
                    reason=reason,
                    quality="BLOCKED"
                    if isinstance(exc, PermissionError)
                    or any(
                        s in reason.lower()
                        for s in (
                            "robots",
                            "http 403",
                            "http 401",
                            "http 429",
                            "login",
                            "challenge",
                        )
                    )
                    else "FAILED",
                )
        return self.persist_entry(source, url, entry)

    def persist_entry(self, source, url, entry):
        with self.store.connection() as db:
            old = db.execute(
                "SELECT entry FROM reading_entries WHERE source=? AND url=?", (source["id"], url)
            ).fetchone()
            if old and (last := json.loads(old[0])).get("eventId") and not entry["eventId"]:
                entry = {
                    **last,
                    "lastAttemptQuality": entry["quality"],
                    "lastAttemptReason": entry["reason"],
                }
            db.execute(
                "INSERT OR REPLACE INTO reading_entries VALUES(?,?,?)",
                (source["id"], url, json.dumps(entry)),
            )
        return entry

    def routes(self, app):
        prefix = "/api/v1/workbench/collection"
        app.get(prefix)(self.state)
        app.post(prefix + "/refresh")(self.start)

        @app.post(prefix + "/cancel")
        def cancel():
            self.stop.set()
            return {"cancelRequested": True}

        @app.post(prefix + "/presets/{key}")
        def toggle(key: str, payload: Toggle):
            return self.set_enabled(key, payload.enabled)
