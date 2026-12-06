"""Offline by default. --capture-public-pngs authorizes only the ten reviewed PNG URLs."""
import argparse
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from getinfo.workbench import focused_png_cache as cache
from getinfo.workbench.reading_public_sources import URLS


def destinations():
    app = Path("Library/Application Support/Orbisarium")
    return [cache.direct(Path.home() / app / "DemoBuilds" / f"reading-stream-v1-{port}" /
                         "public-review-home" / app / "Demos/reading-stream-v1") for port in (5253, 5254)]


def verify_edition(root, edition):
    article = URLS[edition.key]
    manifest = json.loads(cache.read_bounded(root / "stream-sources.json", 1_000_000))
    rows = [s for s in manifest["sources"] if s["key"] == edition.key]
    if len(rows) != 1 or rows[0]["versionId"] != edition.version or rows[0]["url"] != article:
        raise ValueError("Public copy does not contain the reviewed article version")
    raw = cache.read_bounded(root / "originals" / (edition.key + ".html"), 2_000_000)
    if cache.sha(raw) != edition.original_hash:
        raise ValueError("Saved HTML is not the reviewed original")
    page = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    selector = ".news-article--image-item img" if edition.key == "mit" else "article.ltx_document figure.ltx_figure img"
    urls = tuple(urljoin(article, img.get("data-src") or img["src"]) for img in page.select(selector))
    if urls != edition.urls:
        raise ValueError("Image declarations do not match the exact capture allowlist")


def decode_png(data):
    # Optional image dependency is required only by this manual preparation/check command.
    from PIL import Image
    size = cache.png_size(data)
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.size != size or image.n_frames != 1:
            raise ValueError("Not the expected static PNG")
        image.verify()
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        image.load()


def public_session():
    from getinfo.workbench.collection import PublicSession
    from getinfo.workbench.network import FetchError, fetch
    urls = {u for e in cache.EDITIONS for u in e.urls}
    robots = {"https://" + urlsplit(u).netloc + "/robots.txt" for u in urls}

    def transport(target, **options):
        if target not in urls | robots:
            raise PermissionError("Outside the fixed capture list")

        def no_redirect(_):
            raise PermissionError("Redirect refused for the fixed PNG/robots request")
        try:
            return fetch(target, **{**options, "redirect_policy": no_redirect})
        except FetchError as exc:
            # PublicSession normally retries certain transient errors once. This action
            # must stop the source on its first transport failure, including robots.
            if exc.phase in {"tls", "tcp_connect", "response_headers", "response_body"} and any(
                s in str(exc).lower() for s in ("timed out", "connection reset", "unexpected_eof")
            ):
                raise OSError(f"{target}: {exc}") from exc
            raise FetchError(exc.phase, f"{target}: {exc}") from exc
    session = PublicSession(Event(), transport, request_timeout=30)
    session.remaining = min(session.remaining, len(urls) + len(robots))
    return session


def store(root, edition, url, meta, data):
    path = cache.slot(root, edition, url)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / "slot"
        stage.mkdir()
        (stage / "image.png").write_bytes(data)
        (stage / "receipt.json").write_text(json.dumps(meta, indent=2) + "\n")
        stage.rename(path)  # Never replace a completed slot.


def record(root, edition, report):
    parent = cache.direct(root / "focused-pngs" / edition.version)
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as tmp:
        f = Path(tmp) / "attempt.json"
        f.write_text(json.dumps(report, indent=2) + "\n")
        f.replace(cache.direct(parent / "last-attempt.json"))


def process(roots, edition, session=None):
    rows, stopped = [], False
    for url in edition.urls:
        row = dict(url=url)
        rows.append(row)
        saved = [cache.read_slot(root, edition, url) for root in roots]
        copies = [s for s in saved if s]
        if copies:
            meta, data = copies[0]
            if any(m != meta for m, _ in copies):
                raise ValueError("Public copies disagree on the captured PNG")
            decode_png(data)
            row["status"] = "cached" if all(saved) else "partial-cache"
        elif session is None or stopped:
            row["status"] = "not-attempted" if stopped else "missing"
            continue
        else:
            def exact(dest):
                if dest != url:
                    raise PermissionError("Only the declared original URL may be requested")
            try:
                response = session(url, max_bytes=cache.MAX_BYTES, redirect_policy=exact)
                if response.url != url or response.content_type.split(";")[0].strip().lower() != "image/png":
                    raise ValueError("Final URL or HTTP Content-Type does not match the PNG declaration")
                data = response.payload
                decode_png(data)
                meta = cache.receipt(edition, url, data)
            except (ValueError, OSError, SyntaxError) as exc:
                row.update(status="stopped", reason=str(exc))
                stopped = True
                continue
            row["status"] = "captured"
        if session is not None:
            for root, existing in zip(roots, saved, strict=True):
                if not existing:
                    store(root, edition, url, meta, data)
                    if cache.read_slot(root, edition, url)[0] != meta:
                        raise ValueError("Published PNG failed readback")
            if row["status"] == "partial-cache":
                row["status"] = "copied-from-cache"
        row.update(sha256=meta["sha256"], bytes=meta["bytes"], size=[meta["width"], meta["height"]])
    report = dict(articleUrl=URLS[edition.key], versionId=edition.version, originalSha256=edition.original_hash,
                  checkedAt=datetime.now(timezone.utc).isoformat(), images=rows)
    if session is not None:
        for root in roots:
            record(root, edition, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-public-pngs", action="store_true", help="allow one robots-checked attempt per missing PNG")
    args = parser.parse_args()
    os.umask(0o077)
    roots = destinations()
    for root in roots:
        for edition in cache.EDITIONS:
            verify_edition(root, edition)
    session = public_session() if args.capture_public_pngs else None
    reports = [process(roots, e, session) for e in cache.EDITIONS]
    print(json.dumps(reports, indent=2))
    return int(any(row["status"] in {"stopped", "missing", "partial-cache"}
                   for report in reports for row in report["images"]))


if __name__ == "__main__":
    raise SystemExit(main())
