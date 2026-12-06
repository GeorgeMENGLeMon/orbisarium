"""Opt-in, serial official backfill into a new local archive, never the live DB."""
from __future__ import annotations

import hashlib
import io
import json
import time
from collections import Counter
from dataclasses import asdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from PIL import Image

from getinfo.collectors.official_discovery import (
    CHANNELS, CaptureCandidate, discover_document_index, discover_feed, discover_index,
    discover_sitemap, is_official_url, split_document_bundle,
)
from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now
from getinfo.workbench.ingest import extract_article, extract_markdown
from getinfo.workbench.network import FetchError, Response, fetch
from getinfo.workbench.store import WorkbenchStore, encode


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def _doc_key(url):
    return canonicalize_url(url).removesuffix(".md")


class ArchiveRequests:
    def __init__(self, root, receipt, fetcher, *, min_interval, dns_mode, denial_limit):
        self.root, self.receipt, self.fetcher = root, receipt, fetcher
        self.interval, self.dns_mode, self.denial_limit = min_interval, dns_mode, denial_limit
        self.next_request = 0
        self.denials = Counter()
        for url, row in receipt["requests"].items():
            if row.get("status") == "failed" and any(code in row.get("error", "") for code in ("HTTP 403", "HTTP 429")):
                self.denials[urlsplit(url).hostname] += 1
        self.robots = {}

    def checkpoint(self):
        target = self.root / "receipt.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.receipt, ensure_ascii=False, indent=2)+"\n")
        temporary.replace(target)

    def request(self, url, *, max_bytes=5_000_000, robots=True):
        host = urlsplit(url).hostname
        previous = self.receipt["requests"].get(url)
        if previous and previous.get("status") not in {None, "interrupted"}:
            if previous["status"] == "received":
                return Response(previous["final_url"], (self.root/previous["payload_path"]).read_bytes(), previous["content_type"])
            raise FetchError(previous.get("phase", "previous_attempt"), previous["error"])
        if robots and host not in self.robots:
            origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
            parser = RobotFileParser(origin+"/robots.txt")
            try:
                response = self.request(origin+"/robots.txt", max_bytes=100_000, robots=False)
                parser.parse(response.payload.decode("utf-8", errors="replace").splitlines())
            except FetchError as exc:
                if "HTTP 404" not in str(exc):
                    raise ValueError(f"Robots policy unavailable for {host}") from exc
                parser.parse([])
            self.robots[host] = parser
        if robots and not self.robots[host].can_fetch("GetInformation-Reader", url):
            raise ValueError("URL excluded by robots policy")
        if self.denials[host] >= self.denial_limit:
            raise ValueError("not_attempted_access_denial")
        time.sleep(max(0, self.next_request-time.monotonic()))
        row = {"requested_url": url, "captured_at": utc_now()}
        tick = time.monotonic()
        self.receipt["network_fetches_this_invocation"] += 1
        try:
            response = self.fetcher(url, max_bytes=max_bytes, deadline_seconds=45 if max_bytes>5_000_000 else 25,
                                    dns_mode=self.dns_mode)
            path = Path("responses") / (_sha(url.encode())+".payload")
            (self.root/path).write_bytes(response.payload)
            row.update(status="received", final_url=response.url, content_type=response.content_type,
                       bytes=len(response.payload), sha256=_sha(response.payload), payload_path=str(path))
            return response
        except Exception as exc:
            message = str(exc)
            row.update(status="failed", phase=getattr(exc,"phase","policy"), error=message)
            if "HTTP 403" in message or "HTTP 429" in message:
                self.denials[host] += 1
            raise
        finally:
            if "status" not in row:
                row.update(status="interrupted", phase="interrupted", error="Interrupted before response receipt")
            row["latency_seconds"] = round(time.monotonic()-tick,3)
            self.receipt["requests"][url] = row
            self.next_request = time.monotonic()+self.interval
            self.checkpoint()


def _merge(rows, items):
    for item in items:
        old = rows.get(item.url)
        if old is None:
            rows[item.url] = item
        else:
            old.discovered_from = list(dict.fromkeys(old.discovered_from+item.discovered_from))
            if not old.published_at or (old.date_precision == "month" and item.date_precision != "month"):
                old.published_at, old.date_precision, old.publication_source = item.published_at, item.date_precision, item.publication_source
            old.updated_at = old.updated_at or item.updated_at
            old.title = old.title or item.title


def _discover(channel, requests, start, end, max_pages):
    rows, errors, indexes = {}, [], []
    def read(url, parser):
        try:
            response = requests.request(url)
            indexes.append(url)
            _merge(rows, parser(response.payload,response.url,channel))
        except Exception as exc:
            errors.append({"url":url,"error":str(exc)})
    if channel.get("content_kind") == "developer_documentation":
        read(channel["url"],discover_document_index)
        return list(rows.values()), indexes, errors
    if channel.get("feed"):
        read(channel["feed"],discover_feed)
    if channel.get("sitemap"):
        read(channel["sitemap"],discover_sitemap)
    for sitemap in channel.get("sitemaps", []):
        read(sitemap,discover_sitemap)
    pages, seen = [channel["url"]]+channel.get("extra_indexes", []), set()
    while pages and len(seen)<max_pages:
        url = pages.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            response = requests.request(url)
            indexes.append(url)
            items, links = discover_index(response.payload,response.url,channel)
            _merge(rows,items)
            if items and all(i.window_status(start,end)=="outside" and i.published_at
                             and i.published_at<start.isoformat() for i in items):
                break
            pages.extend(link for link in links if link not in seen and link not in pages)
            pages.sort(key=lambda p: int(urlsplit(p).path.rstrip('/').split('/')[-1])
                       if '/blog/page/' in urlsplit(p).path else 0)
        except Exception as exc:
            errors.append({"url":url,"error":str(exc)})
    return list(rows.values()), indexes, errors


def _save(store, article, source, requests, record):
    outcome = store.save_article(article,source=source,captured_at=record.get("captured_at"))
    reader = store.reader(outcome["id"])
    if reader["body"] != article.body or reader["contentHash"] != _sha(article.payload):
        raise RuntimeError("Stored article round-trip or hash validation failed")
    key = _sha(article.url.encode())
    body_path = Path("documents") / (key+".md")
    (requests.root/body_path).write_text(article.body+"\n")
    record.update(status="stored", outcome=outcome["outcome"], event_id=reader["id"],
                  document_id=reader["documentId"], version_id=reader["versionId"],
                  final_url=article.url, title=article.title, author=article.author,
                  published_at=article.published_at, updated_at=article.updated_at,
                  publication_source=article.publication_source, body_chars=len(article.body),
                  original_sha256=reader["contentHash"], body_sha256=_sha(article.body.encode()),
                  body_path=str(body_path), images=article.images, links=article.links,
                  analysis_created=False, domain_facts_promoted=False)


def run_backfill(root: Path, channel_ids: list[str], start: date, end: date, *,
                 fetcher=fetch, min_interval=1.0, dns_mode="system", denial_limit=3,
                 article_limit=400, document_limit=1200, max_pages=4, image_limit=0,
                 include_engineering_classics=False, resume=False, progress=None):
    root = Path(root).expanduser().resolve()
    if start>end or not channel_ids or any(i not in CHANNELS for i in channel_ids):
        raise ValueError("Invalid capture window or official channel")
    if min_interval<0 or min(article_limit,document_limit,max_pages,denial_limit)<=0 or image_limit<0:
        raise ValueError("Invalid capture bounds")
    config = {"channels":channel_ids,"start":start.isoformat(),"end":end.isoformat(),
              "timezone":"Asia/Shanghai","dns_mode":dns_mode,"article_limit":article_limit,
              "document_limit":document_limit,"max_index_pages":max_pages,"image_limit":image_limit,
              "include_engineering_classics":include_engineering_classics}
    receipt_path = root/"receipt.json"
    if root.exists():
        if not resume or not receipt_path.exists():
            raise ValueError("Refusing existing directory without matching explicit resume receipt")
        receipt = json.loads(receipt_path.read_text())
        if receipt.get("kind") != "official-public-backfill-v1" or receipt.get("config") != config:
            raise ValueError("Existing receipt does not match this backfill")
        for row in receipt["requests"].values():
            if row.get("status")=="received":
                path = (root/row["payload_path"]).resolve()
                if not path.is_relative_to(root/"responses") or _sha(path.read_bytes())!=row["sha256"]:
                    raise ValueError("Resume payload checksum/path mismatch")
    else:
        root.mkdir(parents=True,mode=0o700)
        receipt = {"kind":"official-public-backfill-v1","config":config,"started_at":utc_now(),
                   "requests":{},"models_called":False,"timers_started":False,"live_database_used":False}
    for directory in ("responses","documents","images"):
        (root/directory).mkdir(exist_ok=True)
    receipt.update(records=[],channels={},network_fetches_this_invocation=0)
    requests = ArchiveRequests(root,receipt,fetcher,min_interval=min_interval,dns_mode=dns_mode,denial_limit=denial_limit)
    store = WorkbenchStore(root/"workbench")
    for source_id in channel_ids:
        image_count = 0
        channel = {**CHANNELS[source_id],"id":source_id}
        with store.connection() as conn:
            conn.execute("INSERT OR IGNORE INTO sources(id,name,type,platform,status,raw_json) VALUES(?,?,'official_blog','web','candidate',?)",
                         (source_id,channel["name"],encode({"url":channel["url"]})))
        candidates,indexes,errors = _discover(channel,requests,start,end,max_pages)
        stats = {"discovered":len(candidates),"stored":0,"in_window":0,"outside_window":0,
                 "undated":0,"current_snapshots":0,"failures":0,"not_attempted":0,
                 "attempted":0,"discovery_errors":errors,"discovery_indexes":indexes,
                 "known_candidates_complete":False,"whole_site_complete":False}
        receipt["channels"][source_id] = stats
        bundled = {}
        if channel.get("bundle") and candidates:
            try:
                response = requests.request(channel["bundle"],max_bytes=64_000_000)
                bundled = {_doc_key(a.url):a for a in split_document_bundle(response.payload,channel)}
                stats["bundle_pages"] = len(bundled)
                stats["bundle_url"] = response.url
            except Exception as exc:
                stats["bundle_error"] = str(exc)
        attempted, limit = 0, document_limit if channel.get("bundle") else article_limit
        for candidate in candidates:
            record = {"source_id":source_id,"candidate":asdict(candidate)}
            receipt["records"].append(record)
            scope = candidate.window_status(start,end)
            if scope=="outside" and not (include_engineering_classics and source_id=="src_anthropic_engineering"):
                record.update(status="outside_window",scope=scope)
                stats["outside_window"] += 1
                continue
            if attempted>=limit:
                record.update(status="not_attempted_limit")
                stats["not_attempted"] += 1
                continue
            host = urlsplit(candidate.url).hostname
            if requests.denials[host]>=denial_limit and candidate.url not in receipt["requests"]:
                record.update(status="not_attempted_access_denial")
                stats["not_attempted"] += 1
                continue
            attempted += 1
            stats["attempted"] += 1
            try:
                article = bundled.get(_doc_key(candidate.url))
                if article:
                    record["retrieval"] = "official_source_bound_bundle"
                    record["bundle_url"] = channel["bundle"]
                    record["captured_at"] = receipt["requests"][channel["bundle"]]["captured_at"]
                else:
                    response = requests.request(candidate.url)
                    if not is_official_url(response.url,channel):
                        raise ValueError("Article redirect left the official channel allowlist")
                    article = extract_markdown(response.url,response.payload,response.content_type) if "markdown" in response.content_type else extract_article(response.url,response.payload,response.content_type)
                    record["retrieval"] = "official_article_response"
                    record["captured_at"] = receipt["requests"][candidate.url]["captured_at"]
                if not article.published_at and candidate.date_precision in {"day","timestamp"}:
                    article.published_at = candidate.published_at
                    article.publication_source = candidate.publication_source
                article.updated_at = article.updated_at or candidate.updated_at
                actual = CaptureCandidate(article.url,published_at=article.published_at,
                    date_precision="timestamp" if article.published_at and len(article.published_at)>10 else "day",
                    content_kind=article.content_kind)
                scope = actual.window_status(start,end)
                if scope=="outside":
                    stats["outside_window"] += 1
                    if not (include_engineering_classics and source_id=="src_anthropic_engineering"):
                        record.update(status="outside_window",scope=scope,published_at=article.published_at,
                                      publication_source=article.publication_source)
                        continue
                    scope="classic_outside_window"
                elif scope=="needs_article_date":
                    scope="undated"
                _save(store,article,channel,requests,record)
                record["scope"] = scope
                stats["stored"] += 1
                if scope in {"in_window","undated"}:
                    stats[scope] += 1
                elif scope=="current_snapshot":
                    stats["current_snapshots"] += 1
                for image in article.images:
                    if image_count>=image_limit:
                        break
                    image_count += 1
                    try:
                        response = requests.request(image["url"])
                        declared_mime = response.content_type.split(";")[0].lower()
                        formats = {"PNG":"image/png", "JPEG":"image/jpeg", "WEBP":"image/webp", "GIF":"image/gif", "AVIF":"image/avif"}
                        if declared_mime not in set(formats.values())|{"application/octet-stream"}:
                            raise ValueError("Non-raster image response")
                        with Image.open(io.BytesIO(response.payload)) as bitmap:
                            width,height=bitmap.size
                            mime = formats.get(bitmap.format)
                            if not mime or width*height>40_000_000:
                                raise ValueError("Unsupported or oversized raster image")
                            bitmap.verify()
                        path = Path("images")/(_sha(response.payload)+"."+mime.split("/")[1])
                        (root/path).write_bytes(response.payload)
                        image.update(download_status="downloaded",path=str(path),sha256=_sha(response.payload),width=width,height=height,
                                     declared_mime_type=declared_mime,validated_mime_type=mime)
                        with store.connection() as conn:
                            conn.execute("UPDATE media_assets SET storage_path=?,content_sha256=?,width=?,height=?,mime_type=?,raw_json=? WHERE owner_id=? AND source_url=?",
                                (str(root/path),image["sha256"],width,height,mime,encode(image),record["version_id"],image["url"]))
                    except Exception as exc:
                        image.update(download_status="failed",error=str(exc))
            except Exception as exc:
                status = "not_attempted_access_denial" if "not_attempted_access_denial" in str(exc) else "failed"
                record.update(status=status,error=str(exc),phase=getattr(exc,"phase","extract_or_policy"))
                stats["not_attempted" if status.startswith("not_attempted") else "failures"] += 1
            requests.checkpoint()
            if progress:
                progress({"source":source_id,"status":record["status"],"scope":record.get("scope"),
                          "processed":attempted,"candidates":len(candidates)})
        stats["known_candidates_complete"] = bool(candidates) and not (errors or stats["failures"] or stats["not_attempted"])
        requests.checkpoint()
    receipt["completed_at"] = utc_now()
    receipt["summary"] = {"stored_documents":store.timeline(limit=1)["total"],
        "in_window_articles":sum(s["in_window"] for s in receipt["channels"].values()),
        "documentation_snapshots":sum(s["current_snapshots"] for s in receipt["channels"].values()),
        "image_refs":sum(len(r.get("images",[])) for r in receipt["records"]),
        "images_downloaded":sum(i["download_status"]=="downloaded" for r in receipt["records"] for i in r.get("images",[])),
        "all_requested_sources_complete":False}
    requests.checkpoint()
    return receipt
