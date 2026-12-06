"""Capture/verify two pinned Chinese originals, or append them to an explicit demo HOME.

--capture BUNDLE performs bounded public GETs only. --verify BUNDLE is offline.
--apply BUNDLE --home HOME is offline and never resets the prepared Reader.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_stream_demo import check_words, markdown, one, require, safe_ref
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.ingest import Article
from getinfo.workbench.network import fetch
from getinfo.workbench.reading_chinese_sources import BUNDLE_DIR, SOURCES, checked_bytes
from getinfo.workbench.reading_public_sources import CHINESE_URLS, URLS
from getinfo.workbench.reading_stream import EDITORIAL, catalog, split_source_sections, validate_root, workspace_path
from getinfo.workbench.store import WorkbenchStore
from bs4 import BeautifulSoup


def extract(key, raw):
    source, url = SOURCES[key], CHINESE_URLS[key]
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    title = one(soup, "h1").get_text(" ", strip=True)
    require(title == source["title"], "Unexpected publisher title")
    if key == "deepseek-v32-zh":
        require(one(soup, 'link[rel=canonical]')["href"] == url, "Wrong canonical URL")
        active = one(soup, 'aside a.menu__link--active')
        require(urljoin(url, active["href"]) == url, "Wrong dated publisher entry")
        match = re.search(r"\b(\d{4}/\d{2}/\d{2})$", active.get_text(" ", strip=True))
    else:
        header = one(soup, ".m-detail h4")
        require(one(header, "a").get_text(strip=True).rstrip("｜") == source["publisher"], "Wrong publisher")
        match = re.search(r"\b(\d{4}-\d{2}-\d{2})$", header.get_text(" ", strip=True))
    require(match is not None and match[1].replace("/", "-") == source["date"], "Wrong publisher date")
    root = one(soup, source["selector"])
    original = deepcopy(root)
    if key.startswith("shlab"):
        for paragraph in root.select("p"):
            if paragraph.strong and paragraph.get_text(strip=True) == paragraph.strong.get_text(strip=True):
                paragraph.name = "h2"
                paragraph.strong.unwrap()
    images = []
    for img in root.select("img"):
        target = safe_ref(url, img.get("data-src") or img.get("src"))
        require(target is not None, "Unreadable source image")
        images.append(dict(url=target, alt=img.get("alt", ""), source_url=url, variants=[],
                           extraction_method="img", download_status="not_attempted",
                           license_status="private_review_required"))
    links = list(dict.fromkeys(target for a in root.select("a[href]") if (target := safe_ref(url, a["href"]))))
    body = markdown(root, url)
    check_words(original, body)
    require(bool(body) and all(i["url"] in body for i in images), "Incomplete original")
    return Article(url, title, body, raw, "text/html", None, source["date"], source["publisher"],
                   publication_source="publisher original; dated publisher entry", images=images, links=links)


def verify(bundle):
    articles = {}
    for key, source in SOURCES.items():
        raw = checked_bytes(bundle / (key + ".html"), source["raw_hash"])
        article = extract(key, raw)
        require(sha256(article.body.encode()).hexdigest() == source["body_hash"], "Pinned body changed")
        require(tuple(i["url"] for i in article.images) == tuple(i[0] for i in source["images"]),
                "Source image declarations changed")
        for _, _, digest in source["images"]:
            checked_bytes(bundle / "media" / digest, digest, 12_000_000)
        articles[key] = article
    return articles


def capture(bundle):
    require(bundle.absolute() == bundle.resolve() and not bundle.exists(), "Use a new, unlinked capture directory")
    bundle.parent.mkdir(parents=True, exist_ok=True)
    # Exactly two HTML documents and six declared rasters; no link traversal or retries.
    with TemporaryDirectory(dir=bundle.parent, prefix=".chinese-capture-") as temp:
        stage = Path(temp) / "bundle"
        (stage / "media").mkdir(parents=True)
        for key, source in SOURCES.items():
            requests = [(CHINESE_URLS[key], "text/html", source["raw_hash"], stage / (key + ".html"))]
            requests += [(url, mime, digest, stage / "media" / digest) for url, mime, digest in source["images"]]
            for url, mime, digest, path in requests:
                def exact(target):
                    require(target == url, "Unexpected redirect")
                response = fetch(url, max_bytes=2_000_000 if mime == "text/html" else 12_000_000,
                                 deadline_seconds=30, redirect_policy=exact,
                                 trusted_proxy_hosts=frozenset({urlsplit(url).hostname}))
                require(response.url == url and response.content_type.split(";")[0] == mime,
                        "Unexpected response URL or MIME")
                require(sha256(response.payload).hexdigest() == digest, "Publisher bytes changed; review a new edition")
                path.write_bytes(response.payload)
        articles = verify(stage)
        (stage / "receipt.json").write_text(json.dumps(dict(schema=1, capturedAt=datetime.now(timezone.utc).isoformat(),
            sources=[dict(key=k, url=a.url, publishedAt=a.published_at, originalSha256=SOURCES[k]["raw_hash"],
                          bodySha256=sha256(a.body.encode()).hexdigest(), characters=len(a.body), images=len(a.images))
                     for k, a in articles.items()]), ensure_ascii=False, indent=2) + "\n")
        stage.rename(bundle)
    return articles


def manifest_row(store, key, event_id, article):
    reader = store.reader(event_id)
    require(reader["bodyStatus"] == "available" and reader["body"] == article.body
            and reader["sourceUrl"] == canonicalize_url(article.url)
            and reader["publishedAt"] == article.published_at and reader["title"] == article.title,
            "Existing source differs; refusing to replace it")
    with store.connection() as conn:
        require(store.repository(conn).read_original_bytes(reader["versionId"]) == article.payload,
                "Existing source version differs; refusing to replace it")
    return dict(key=key, eventId=event_id, documentId=reader["documentId"], versionId=reader["versionId"],
                bodyHash=reader["bodyHash"], title=article.title, url=article.url, publisher=article.source_label,
                publishedAt=article.published_at, author=None, kind="original", sections=split_source_sections(article.body))


def apply(bundle, home, *, editorial=None):
    require(home.is_absolute() and home.resolve() == home and home.name == "public-review-home"
            and home != Path(pwd.getpwuid(os.getuid()).pw_dir), "Explicit isolated public-review-home required")
    require(Path.home() == home, "HOME must match the explicit isolated home")
    root = workspace_path()
    validate_root(root)
    articles = verify(bundle)  # Entire capture verified before opening a writable store.
    marker = root / "stream-sources.json"
    with (root / ".chinese-intake.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = marker.read_bytes()
        manifest = json.loads(original)
        require(set(URLS) <= {s["key"] for s in manifest["sources"]}, "The original five-source edition is required")
        store = WorkbenchStore(root)
        catalog(store, json.loads(EDITORIAL.read_text()) if editorial is None else editorial)
        existing = {s["key"]: s for s in manifest["sources"]}
        events = {}
        for key, article in articles.items():
            with store.connection() as conn:
                found = conn.execute("SELECT id FROM wb_items WHERE url=?", (canonicalize_url(article.url),)).fetchone()
            if found:
                row = manifest_row(store, key, found["id"], article)
                require(key not in existing or row == existing[key], "Existing manifest differs")
                events[key] = found["id"]
            else:
                require(key not in existing, "Manifest refers to a missing original")
        if set(articles) <= existing.keys():
            verify(root / BUNDLE_DIR)
            return []
        destination = root / BUNDLE_DIR
        if destination.exists():
            verify(destination)
        else:
            with TemporaryDirectory(dir=root, prefix=".chinese-intake-") as temp:
                stage = Path(temp) / BUNDLE_DIR
                (stage / "media").mkdir(parents=True)
                for key, article in articles.items():
                    (stage / (key + ".html")).write_bytes(article.payload)
                    for _, _, digest in SOURCES[key]["images"]:
                        (stage / "media" / digest).write_bytes(checked_bytes(bundle / "media" / digest, digest, 12_000_000))
                verify(stage)
                stage.rename(destination)
        added = []
        for key, article in articles.items():
            if key in existing:
                continue
            event_id = events.get(key)
            if event_id is None:
                event_id = store.save_article(article, source={"name": article.source_label, "id": None})["id"]
            row = manifest_row(store, key, event_id, article)
            manifest["sources"].append(row)
            added.append(row)
        require(marker.read_bytes() == original, "Manifest changed concurrently; rerun after coordinating writers")
        with TemporaryDirectory(dir=root, prefix=".chinese-manifest-") as temp:
            path = Path(temp) / marker.name
            path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            path.replace(marker)
        return added


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--verify", type=Path)
    mode.add_argument("--apply", type=Path)
    parser.add_argument("--home", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.apply:
        if not args.home:
            parser.error("--apply requires --home pointing to the approved isolated public-review-home")
        os.environ["HOME"] = str(args.home)
        rows = apply(args.apply, args.home)
        print(json.dumps(dict(added=rows, restartRequired=bool(rows)), ensure_ascii=False, indent=2))
    else:
        if args.home:
            parser.error("--home is only valid with --apply")
        articles = capture(args.capture) if args.capture else verify(args.verify)
        for key, article in articles.items():
            print(f"{key}: {article.published_at} | {len(article.body)} characters | {len(article.images)} images | {article.url}")


if __name__ == "__main__":
    main()
