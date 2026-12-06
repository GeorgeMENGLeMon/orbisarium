"""Prepare the Dec 5 2026 reading stream from official HTML. --verify is offline.

Run with the Workbench Python and pandoc on PATH. Existing originals are reused.
Only the isolated demo is writable. No model, subscriber, or scheduled intake.
"""
from __future__ import annotations

import argparse
from datetime import datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urljoin
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Comment

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from getinfo.workbench.ingest import Article, public_asset_url
from getinfo.workbench.network import fetch
from getinfo.workbench.publisher_hero import LOCAL_HERO, prepare_publisher_hero
from getinfo.workbench.reading_public_sources import AZURE, PUBLISHERS, URLS
from getinfo.workbench.reading_stream import split_source_sections as sections
from getinfo.workbench.store import WorkbenchStore

ROOT = Path.home() / "Library/Application Support/Orbisarium/Demos/reading-stream-v1"
MARKER = "stream-sources.json"
INDEXES = {
    "openai-index.html": "https://developers.openai.com/blog",
    "openai-feed.xml": "https://developers.openai.com/rss.xml",
    "azure-feed.xml": AZURE + "feed/",
    "mit-feed.xml": "https://news.mit.edu/topic/mitartificial-intelligence2-rss.xml",
    "paper-index.html": "https://arxiv.org/abs/2609.20820",
}
QUOTES = {
    "openai": "a human approver should be the gatekeeper and authorize the solution.",
    "azure": "with performance between 1.3 and 4.15 times over Cobalt 100.",
    "azure-latest": "Our commitment is to give customers the choice and control to innovate with confidence",
    "mit": "the fastest among models capable of long-term memory reasoning.",
    "paper": "a long-term memory of past events and actions",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def one(root, selector):
    tag = root.select_one(selector)
    require(tag is not None, "Missing source element: " + selector)
    return tag


def safe_ref(base, value):
    if not public_asset_url(base, value):
        return None
    return urljoin(base, value)


def markdown(root, url):
    # Limit the intermediate document to static reading elements. No active
    # content or HTML pass-through; retain the publisher's remote media URLs.
    for tag in root.select("script,style,template,nav,noscript,button"):
        tag.decompose()
    for comment in root.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in list(root.find_all(True)):
        attrs = {}
        if tag.name in ("img", "a"):
            attr = "src" if tag.name == "img" else "href"
            value = safe_ref(url, (tag.get("data-src") if attr == "src" else None) or tag.get(attr))
            if not value:
                tag.unwrap()
                continue
            attrs[attr] = value
            if attr == "src":
                attrs["alt"] = tag.get("alt", "")
        elif tag.name in ("td", "th"):
            attrs = {k: tag[k] for k in ("colspan", "rowspan") if k in tag.attrs}
        elif tag.name == "figcaption":
            tag.name = "p"
        elif tag.name == "figure":
            tag.name = "div"
        elif tag.name not in ("h1 h2 h3 h4 h5 h6 p div br strong b em i blockquote pre code ol ul li "
                              "table tr thead tbody tfoot caption dl dt dd span sub sup").split():
            tag.unwrap()
            continue
        tag.attrs = attrs
    return subprocess.run(
        ["pandoc", "-f", "html", "-t", "gfm-raw_html", "--wrap=none"],
        input=root.decode_contents(), text=True, capture_output=True, check=True).stdout.strip()


def check_words(root, body):
    # Inspect every substantial text run independently of sectioning, including
    # captions, linked text, table cells, and appendix prose. Markdown quoting,
    # wrapping and emphasis can add punctuation but cannot remove source words.
    norm = lambda value: "".join(re.findall(r"[^\W_]+", value.casefold()))
    text = norm(body)
    for node in root.find_all(string=True):
        if isinstance(node, Comment) or node.find_parent(["script", "style", "nav", "noscript", "button"]):
            continue
        words = norm(str(node))
        if len(words) >= 12:
            require(words in text, f"Missing publisher text: {str(node)[:100]!r}")


def extract(key, raw, index=b""):
    url = URLS[key]
    s = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    title = one(s, "h1").get_text(" ", strip=True)
    if key != "paper":
        require(one(s, 'link[rel=canonical]')["href"] == url, "Wrong article canonical URL")
    if key == "openai":
        header = s.h1.find_parent("header")
        meta = header.get_text(" ", strip=True)
        author = meta.split("Authors: ", 1)[1]
        date = datetime.strptime(meta.split(" Codex ", 1)[0], "%b %d, %Y").date().isoformat()
        root = one(s, "article.blog-prose-content")
        root.insert(0, header.p.extract())
        for number in root.select(".step-number[aria-hidden=true]"):
            number.decompose()
        for fig in root.select("figure[aria-label]"):
            label = s.new_tag("p")
            label.string = fig["aria-label"]
            fig.insert(0, label)
    elif key.startswith("azure"):
        root = one(s, ".MSTTSPlayerContentSource")
        author = one(s, 'meta[name=author]')["content"]
        date = one(s, 'meta[property="article:published_time"]')["content"]
        for embed in root.select(".wp-block-bloginabox-theme-ump-embed"):
            # Read the publisher's JSON config, never run the player script.
            script = one(embed, "script").get_text()
            config, _ = json.JSONDecoder().raw_decode(script.split("let options = ", 1)[1])
            link = s.new_tag("a", href=config["sources"][0]["src"])
            link.string = config["title"]
            embed.replace_with(link)
        for summary in root.select("details > summary"):
            summary.name = "h3"
    elif key == "mit":
        root = one(s, ".news-article--content--body--inner")
        author = one(s, 'meta[property="og:author"]')["content"]
        date = one(s, "article time")["datetime"]
        for p in root.select("p"):
            if p.strong and p.get_text(strip=True) == p.strong.get_text(strip=True):
                p.name = "h2"
                p.strong.unwrap()
        gallery = one(s, ".news-article--image-item")
        fig = s.new_tag("figure")
        fig.append(one(gallery, "img").extract())
        cap = s.new_tag("figcaption")
        cap.string = " ".join(one(gallery, ".news-article--media--image--" + c).get_text(" ", strip=True)
                              for c in ("caption", "credits"))
        fig.append(cap)
        root.insert(0, fig)
        dek = one(s, ".news-article--dek").extract()
        dek.name = "p"
        root.insert(0, dek)
        root.append(one(s, ".news-article--paper-link a").extract())
    else:
        listing = BeautifulSoup(index, "html.parser", from_encoding="utf-8")
        require(one(listing, 'meta[name=citation_title]')["content"] == title and
                listing.find("a", href=url), "Wrong paper")
        date = one(listing, 'meta[name=citation_date]')["content"].replace("/", "-")
        root = one(s, "article.ltx_document")
        author = ", ".join(t.get_text(" ", strip=True) for t in root.select(".ltx_personname"))
        # The front matter, figure 1, prompts and two callouts are typeset
        # inside SVG foreignObjects; preserve their HTML before dropping SVG.
        for svg in reversed(root.select("svg")):
            foreign = svg.select("foreignobject")
            svg.replace_with(*(f.extract() for f in foreign))
        for math in root.select("math"):
            code = s.new_tag("code")
            code.string = one(math, 'annotation[encoding="application/x-tex"]').get_text()
            math.replace_with(code)
        for table in root.select("table.ltx_eqn_table"):
            for row in table.select("tr"):
                row.name = "p"
            for cell in table.select("td,th,tbody"):
                cell.unwrap()
            table.unwrap()
        for obj in root.select('object[type="image/svg+xml"][data]'):
            obj.replace_with(s.new_tag("img", src=obj["data"], alt="Refer to caption"))
    for frame in root.select("iframe[src]"):
        link = s.new_tag("a", href=frame["src"])
        link.string = frame.get("title") or frame["src"]
        frame.replace_with(link)
    for fig in root.select("figure"):
        caption = fig.find("figcaption")
        for img in fig.select("img"):
            if caption and img.get("alt") in ("", "Refer to caption", None):
                img["alt"] = caption.get_text(" ", strip=True).split(":", 1)[0].strip()
    images = []
    for img in root.select("img"):
        target = safe_ref(url, img.get("data-src") or img.get("src"))
        fig = img.find_parent("figure")
        caption = fig.find("figcaption") if fig else None
        if target:
            images.append(dict(url=target, alt=img.get("alt", ""), source_url=url,
                               caption=caption.get_text(" ", strip=True) if caption else None,
                               variants=[], extraction_method="img", download_status="not_attempted",
                               license_status="private_review_required"))
    links = list(dict.fromkeys(x for t in root.select("a[href]") if (x := safe_ref(url, t["href"]))))
    for row in root.select("table tr:first-child"):
        cells = row.find_all("td", recursive=False)
        if cells and all(c.strong and c.strong.get_text(strip=True) == c.get_text(strip=True) for c in cells):
            for cell in cells:
                cell.name = "th"
    body = markdown(root, url)
    check_words(root, body)
    require(body.count(QUOTES[key]) == 1 and all(i["url"] in body for i in images), f"{key}: incomplete source")
    return Article(url, title, body, raw, "text/html", author, date, PUBLISHERS[key],
                   publication_source="publisher original" if key != "paper" else "arXiv first submission",
                   images=images, links=links, content_kind="paper" if key == "paper" else "article")


def manifest_item(store, key, event_id, article):
    reader = store.reader(event_id)
    require(reader["bodyStatus"] == "available" and reader["body"] == article.body
            and reader["bodyHash"] == sha256(article.body.encode()).hexdigest(), f"{key}: Reader mismatch")
    with store.connection() as conn:
        require(store.repository(conn).read_original_bytes(reader["versionId"]) == article.payload,
                f"{key}: original bytes differ")
    extra = {}
    if key == "paper":
        index = BeautifulSoup((ROOT / "originals/paper-index.html").read_bytes(), "html.parser")
        history = one(index, ".submission-history").get_text(" ", strip=True)
        version = URLS["paper"].rsplit("v", 1)[1]
        stamp = re.search(r"\[v" + version + r"\]\s+\w+, (\d+ \w+ \d{4})", history)
        require(stamp, "Missing date for selected arXiv revision")
        day = datetime.strptime(stamp[1], "%d %b %Y").date()
        extra["versionLabel"] = f"v{version} · 修订于 {day}"
    return dict(key=key, eventId=event_id, documentId=reader["documentId"], versionId=reader["versionId"],
                bodyHash=reader["bodyHash"], title=article.title, url=article.url, publisher=article.source_label,
                publishedAt=article.published_at, author=article.author, kind="paper" if key == "paper" else "original",
                sections=sections(reader["body"]), quote=QUOTES[key], **extra)


def download(url):
    def strict(target):
        require(target == url, "Unexpected redirect")
    response = fetch(url, redirect_policy=strict)
    require(response.url == url, "Unexpected final URL")
    return response.payload


def captures(offline):
    raw = ROOT / "originals"
    raw.mkdir(exist_ok=True)
    for name, url in {**INDEXES, **{k + ".html": u for k, u in URLS.items()}}.items():
        path = raw / name
        if not path.exists():
            require(not offline, "Missing original: " + name)
            payload = download(url)
            with path.open("xb") as out:
                out.write(payload)
    articles = {k: extract(k, (raw / (k + ".html")).read_bytes(), (raw / "paper-index.html").read_bytes())
                for k in URLS}
    for k, feed in [("azure", "azure-feed.xml"), ("azure-latest", "azure-feed.xml"), ("mit", "mit-feed.xml")]:
        rows = ElementTree.parse(raw / feed).findall(".//item")
        matches = [i for i in rows if i.findtext("link") == URLS[k]]
        require(len(matches) == 1 and matches[0].findtext("title") == articles[k].title, "Wrong feed: " + k)
        require(parsedate_to_datetime(matches[0].findtext("pubDate"))
                == datetime.fromisoformat(articles[k].published_at), "Feed date differs: " + k)
    index = BeautifulSoup((raw / "openai-index.html").read_bytes(), "html.parser")
    require(any(urljoin(INDEXES["openai-index.html"], a["href"]) == URLS["openai"]
                for a in index.select("a[href]")), "OpenAI post missing from captured index")
    return articles


def prepare_logos():
    # Use only raster icons explicitly declared by the captured publisher pages.
    urls = dict(openai="https://developers.openai.com/favicon.png",
                mit="https://news.mit.edu/themes/mit/assets/img/favicon/apple-touch-icon.png",
                paper="https://arxiv.org/static/browse/0.3.4/images/icons/apple-touch-icon.png",
                azure=AZURE + "wp-content/uploads/2024/06/microsoft_logo-150x150.webp")
    urls["azure-latest"] = urls["azure"]
    target = ROOT / "logos"
    target.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT) as tmp:
        cached = {}
        for k, url in urls.items():
            s = BeautifulSoup((ROOT / "originals" / (k + ".html")).read_bytes(), "html.parser")
            require(any(urljoin(URLS[k], t["href"]) == url for t in s.select("link[href]")),
                    "Logo not declared by publisher: " + k)
            if url not in cached:
                data = download(url)
                if url.endswith(".webp"):
                    require(data[:4] == b"RIFF" and data[8:12] == b"WEBP", "Not WebP")
                    source, png = Path(tmp) / "logo.webp", Path(tmp) / "logo.png"
                    source.write_bytes(data)
                    subprocess.run(["sips", "-s", "format", "png", str(source), "--out", str(png)],
                                   check=True, capture_output=True)
                    data = png.read_bytes()
                require(data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR", "Not PNG")
                cached[url] = data
            path = target / (k + ".png")
            if path.exists():
                require(path.read_bytes() == cached[url], "Will not overwrite existing logo: " + k)
            else:
                with path.open("xb") as out:
                    out.write(cached[url])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--offline", action="store_true", help="prepare only from the existing captured source files")
    parser.add_argument("--logos", action="store_true", help="fetch only the five publisher avatars")
    parser.add_argument("--publisher-hero", action="store_true",
                        help="capture the reviewed OpenAI cover, or check its local bytes with --offline/--verify")
    args = parser.parse_args()
    os.umask(0o077)
    require(not any(p.is_symlink() for p in (ROOT, *ROOT.parents)), "Redirected demo root")
    ROOT.mkdir(exist_ok=True, parents=True)
    for path in ROOT.rglob("*"):
        require(not path.is_symlink() and (path.is_dir() or (path.is_file() and path.stat().st_nlink == 1)),
                "Refusing linked or special file: " + str(path))
    marker = ROOT / MARKER
    if args.publisher_hero:
        require(marker.is_file() and not args.logos, "The prepared public edition is required")
        prepare_publisher_hero(ROOT, None if args.verify or args.offline else fetch)
        print(f"Verified publisher WebP: {ROOT / LOCAL_HERO}")
        return
    if args.logos:
        require(not (args.verify or args.offline), "Offline preparation cannot download logos")
        prepare_logos()
        return
    if args.verify or marker.exists():
        require(marker.is_file() and (ROOT / "data/runtime.sqlite").is_file(), "Demo not prepared")
        if (ROOT / LOCAL_HERO).is_file():
            prepare_publisher_hero(ROOT)
        saved = json.loads(marker.read_text())
        articles = captures(True)
        store = WorkbenchStore(ROOT)
        expected = [manifest_item(store, k, item["eventId"], a)
                    for (k, a), item in zip(articles.items(), saved["sources"], strict=True)]
        require(saved == {"schema": 1, "sources": expected}, "Manifest mismatch")
    else:
        require(not (ROOT / "data").exists(), "Will not overwrite an unmarked database")
        articles = captures(args.offline)
        with TemporaryDirectory(dir=ROOT, prefix=".sources-") as tmp:
            stage = Path(tmp)
            store = WorkbenchStore(stage)
            results = []
            for k, a in articles.items():
                event = store.save_article(a, source={"name": a.source_label, "id": None})
                results.append(manifest_item(store, k, event["id"], a))
            (stage / MARKER).write_text(json.dumps({"schema": 1, "sources": results},
                                                  ensure_ascii=False, indent=2) + "\n")
            (stage / "data").rename(ROOT / "data")
            (stage / MARKER).rename(marker)
    for key, article in articles.items():
        print(f"{key}: {article.published_at} | {len(article.body):,} characters | {article.title}")


if __name__ == "__main__":
    main()
