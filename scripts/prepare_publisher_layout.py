"""Build a script-free publisher layout from an exact saved edition, never the live DOM."""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from threading import Event
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from getinfo.workbench.collection import PublicSession
from getinfo.workbench.publisher_hero import ARTICLE_URL as PAGE, HERO_URL as COVER, check_bytes
from getinfo.workbench.publisher_snapshot import snapshot_file
from getinfo.workbench.reading_public_sources import AZURE, URLS
from getinfo.workbench.store import WorkbenchStore

ORIGIN = "https://developers.openai.com"
STYLESHEET = re.compile(r"https://developers\.openai\.com/_astro/[\w.-]+\.css")
FONT = re.compile(r"https://cdn\.openai\.com/common/fonts/openai-sans/v2/OpenAISans-(?:Regular|Medium|Semibold|Bold)(?:Italic)?\.woff2")
LOGO = ORIGIN + "/OpenAI_Developers.svg"
TAGS = set("header nav main article section div span p h1 h2 h3 h4 strong em b i code pre blockquote a ol ul li dl dt dd picture img figure figcaption br hr details summary svg path circle rect line polyline g".split())
ATTRS = set("id class style title hidden lang dir aria-label aria-hidden alt width height viewbox xmlns fill stroke d x y x1 y1 x2 y2 cx cy r rx ry points transform fill-rule clip-rule stroke-width stroke-linecap stroke-linejoin".split())


OPENAI_LINK_HOSTS = {"developers.openai.com", "platform.openai.com", "learn.chatgpt.com", "www.youtube.com"}
AZURE_LINK_HOSTS = {"azure.microsoft.com", "learn.microsoft.com", "www.microsoft.com", "www.xbox.com",
                    "techcommunity.microsoft.com", "aka.ms", "developer.arm.com", "forms.cloud.microsoft",
                    "partner.microsoft.com"}
PASSIVE_ONLY = ("script,style,link,meta,base,template,noscript,form,input,textarea,select,object,embed,"
                "foreignobject,video,audio,[role=button]")
FOCUS_CSS = "a[href]:focus-visible,summary:focus-visible{outline:2px solid currentColor;outline-offset:3px}"


def data_url(kind, payload):
    return "data:" + kind + ";base64," + base64.b64encode(payload).decode("ascii")


def link_attrs(href, base, hosts, targets):
    if not href or href == "#" or re.search(r"[\x00-\x20\x7f\\]", href):
        return {}
    try:
        raw = urlsplit(href)
        if (raw.scheme or href.startswith("//")) and not raw.netloc:
            return {}
        url = urlsplit(urljoin(base, href))
    except ValueError:
        return {}
    if url.scheme != "https" or url.netloc.lower() not in hosts:
        return {}
    source = urlsplit(base)
    if url.fragment and not url.query and (url.netloc.lower(), url.path.rstrip("/")) == (
        source.netloc, source.path.rstrip("/")
    ):
        if url.fragment in targets:
            targets[url.fragment]["tabindex"] = "-1"
            return {"href": "#" + url.fragment}
        return {}
    return {"href": url.geturl(), "target": "_blank", "rel": "noopener noreferrer"}


def finish_links(container, base, hosts):
    targets = {}
    for tag in container.select("[id]"):
        if re.fullmatch(r"[\w-]+", tag["id"]):
            targets.setdefault(tag["id"], tag)
    for tag in container.find_all("a"):
        attrs = link_attrs(tag.attrs.pop("href", ""), base, hosts, targets)
        if attrs:
            tag.attrs.update(attrs)
        else:
            # Preserve text and legacy IDs, without leaving a fake anchor or CTA.
            tag.name = "span"
            if tag.has_attr("class"):
                tag["class"] = [cls for cls in tag["class"] if cls not in {"wp-block-button__link", "wp-element-button"}]


def add_openai_navigation(page):
    header = page.select_one("header#header")
    toggle = header.select_one("#header-drawer-button")
    nav = header.nav
    for chevron in header.select("nav a[aria-haspopup=menu] > svg"):
        chevron.decompose()
    if toggle and nav:
        menu = page.new_tag("details", attrs={"class": "publisher-disclosure order-6 lg:hidden"})
        summary = page.new_tag("summary", attrs={"class": toggle.get("class", []), "aria-label": "Menu"})
        for child in list(toggle.contents):
            summary.append(child)
        menu.append(summary)
        links = page.new_tag("nav", attrs={"aria-label": "Publisher", "class": "publisher-links bg-surface border-primary-surface"})
        for original in nav.select(":scope > div > a[href], :scope > a[href]"):
            link = page.new_tag("a", href=original["href"], attrs={"class": "text-default"})
            link.string = original.get_text(" ", strip=True)
            links.append(link)
        if links.contents:
            menu.append(links)
            toggle.replace_with(menu)

    toc = page.select_one("[data-content-page-toc-rail] nav ul")
    headings = page.select("article h2[id]")
    if not headings:
        return

    def section_links(ul):
        for heading in headings:
            entry = page.new_tag("li")
            link = page.new_tag("a", href="#" + heading["id"], attrs={"class": "text-sm text-secondary"})
            link.string = heading.get_text(" ", strip=True)
            entry.append(link)
            ul.append(entry)

    # Reuse the desktop TOC rail and the compact Copy Page slot.
    if toc is not None:
        toc.find_parent("nav")["aria-label"] = "On this page"
        if not toc.find("li"):
            section_links(toc)
    copy = page.select_one(r".xl\:hidden [data-page-copy-action]")
    if copy is not None:
        details = page.new_tag("details", attrs={"class": "publisher-disclosure publisher-toc"})
        summary = page.new_tag("summary", attrs={"class": "text-sm text-secondary"})
        summary.string = "On this page"
        details.append(summary)
        nav = page.new_tag("nav", attrs={"aria-label": "On this page", "class": "publisher-links bg-surface border-primary-surface"})
        ul = page.new_tag("ul")
        section_links(ul)
        nav.append(ul)
        details.append(nav)
        copy.replace_with(details)


def static_page(raw, get):
    source = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    if source.select_one('link[rel=canonical]')["href"] != PAGE:
        raise ValueError("Not the expected publisher edition")
    page = BeautifulSoup('<!doctype html><html lang="en" class="publisher-theme"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body></body></html>', "html.parser")
    title = page.new_tag("title")
    title.string = source.h1.get_text(" ", strip=True)
    page.head.append(title)
    for tag in source.head.select("style, link[rel=stylesheet]"):
        if tag.name == "link":
            url = urljoin(PAGE, tag["href"])
            if not STYLESHEET.fullmatch(url):
                raise ValueError("Unexpected publisher stylesheet")
            css = get(url, "text/css").decode()
        else:
            css = tag.get_text()
        if "</style" in css.lower():
            raise ValueError("Invalid stylesheet boundary")
        # Only article font faces are embedded. Other site-wide CSS resources
        # cannot be requested by the browser under the response CSP.
        for url in sorted(set(FONT.findall(css))):
            css = css.replace(url, data_url("font/woff2", get(url, "font/woff2")))
        style = page.new_tag("style")
        style.string = css
        page.head.append(style)
    page.body["class"] = source.body.get("class", [])
    for selector in ("header#header", "[data-docs-agent-page]"):
        page.body.append(source.select_one(selector).extract())
    for tag in page.body.select("iframe"):
        placeholder = page.new_tag("div", attrs={"class": "publisher-media"})
        title = tag.get("title") or "Video"
        video = re.fullmatch(r"https://www\.youtube-nocookie\.com/embed/([\w-]{11})", tag.get("src", ""), re.ASCII)
        if video:
            link = page.new_tag("a", href="https://www.youtube.com/watch?v=" + video[1])
            link.string = "Watch on YouTube: " + title
            placeholder.append(link)
        else:
            placeholder.string = title + " (video not included)"
        tag.replace_with(placeholder)
    for tag in reversed(page.body.select(PASSIVE_ONLY + ",[data-site-settings],.site-settings-panel,"
                                         "[data-site-visibility-include='chatgpt-docs'],#header .invisible")):
        tag.decompose()
    add_openai_navigation(page)
    for tag in reversed(page.body.select("button")):
        tag.decompose()
    style = page.new_tag("style")
    style.string = FOCUS_CSS + """
        [tabindex="-1"]:target{scroll-margin-top:5rem}
        .publisher-disclosure{position:relative}
        .publisher-disclosure > summary{cursor:pointer}
        .publisher-toc > summary{padding:10px 4px;outline-offset:-2px}
        .publisher-disclosure:not(.publisher-toc) > summary{list-style:none}
        .publisher-disclosure:not(.publisher-toc) > summary::-webkit-details-marker{display:none}
        .publisher-links{position:absolute;right:0;top:100%;z-index:2;
            width:max-content;max-width:min(18rem,calc(100vw - 2rem));
            padding:8px;border-width:1px;border-style:solid;border-radius:6px}
        .publisher-links ul{list-style:none;padding:0;margin:0}
        .publisher-links a{display:block;padding:6px 8px}
        .publisher-links a:hover{text-decoration:underline}
        .publisher-media{display:grid;place-content:center;height:100%;padding:16px;text-align:center;color:white}
        .publisher-media a[href]{color:inherit;text-decoration:underline}
    """
    page.head.append(style)
    for comment in page.body.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag in list(page.body.find_all(True)):
        if tag.name not in TAGS:
            tag.unwrap()
            continue
        attrs = {k: v for k, v in tag.attrs.items() if k in ATTRS or k.startswith("data-astro-cid-")}
        if tag.name == "a" and tag.has_attr("href"):
            attrs["href"] = tag["href"]
        if tag.name == "img":
            url = urljoin(PAGE, tag.get("src", ""))
            kind = {COVER: "image/webp", LOGO: "image/svg+xml"}.get(url)
            if kind is None:
                raise ValueError("Unreviewed image in saved page")
            attrs["src"] = data_url(kind, get(url, kind))
        tag.attrs = attrs
    finish_links(page.body, PAGE, OPENAI_LINK_HOSTS)
    return str(page)


AZURE_IMAGES = {
    "azure-latest": ("12/Next-Gen-Sovereign-Private-Cloud-1.jpg", "12/Physical-AI-image-for-DP-blog_B-1024x576.jpg",
                     "12/image.webp", "12/GettyImages-1941296592.jpg"),
    "azure": ("11/Azure-Cobalt-Header-Image.webp", "11/Azure-Cobalt-200-image-03-1024x576.jpg",
              "11/Cobalt-1024x576.webp", "11/Azure_Cobalt200_CTA-block.jpg"),
}
AZURE_STYLE_IDS = {"bloginabox-theme-styles-css", "azure-styles-css", "bloginabox-theme-card-style-css",
                   "bloginabox-theme-core/columns-css", "bloginabox-theme-core/group-css",
                   "bloginabox-theme-promotional-style-css", "azure-bloginabox-theme/promotional-css",
                   "wp-block-image-css", "bloginabox-theme-core/details-css"}


def azure_page(raw, get, key):
    src = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    if src.select_one("link[rel=canonical]")["href"] != URLS[key]:
        raise ValueError("Not the expected Azure edition")
    page = BeautifulSoup('<!doctype html><html class="publisher-theme" lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title></title></head><body><div class="wp-site-blocks"><main></main></div></body></html>', "html.parser")
    page.title.string = src.h1.get_text(" ", strip=True)

    def add_style(css):
        if "</style" in css.lower() or re.search(r"@import\b", css, re.I):
            raise ValueError("Unexpected stylesheet boundary or import")
        # Decorative theme URLs are not article images. Never contact a CDN while reading.
        css = re.sub(r"url\(\s*(['\"]?)(?!data:|#)(?:https?:|//|\.\.?/|/)[^)]*\)", 'url("data:,")', css, flags=re.I)
        tag = page.new_tag("style")
        tag.string = css
        page.head.append(tag)

    for t in src.head.select("style,link[rel=stylesheet]"):
        if t.name == "style":
            add_style(t.get_text())
        elif t.get("id") in AZURE_STYLE_IDS:
            url = t["href"]
            if not re.fullmatch(re.escape(AZURE) + r"wp-(?:content/themes|includes)/[\w/-]+(?:\.[\w-]+)*\.css\?ver=[\w.-]+", url):
                raise ValueError("Unexpected Azure stylesheet")
            add_style(get(url, "text/css").decode())
    hero = src.main.select_one(".card-block--hero")
    while hero.parent is not src.main:
        hero = hero.parent
    page.body["class"] = src.body.get("class", [])
    page.main["class"] = src.main.get("class", [])
    page.main.append(hero.extract())
    page.main.append(src.main.select_one(".is-style-sidebar").extract())
    for t in reversed(page.main.select(PASSIVE_ONLY + ",button,iframe,.tts-audio-player,"
                                       ".wp-block-bloginabox-theme-social-share,.wp-lightbox-overlay")):
        t.decompose()
    media = {AZURE + "wp-content/uploads/2026/" + p for p in AZURE_IMAGES[key]}
    tags = TAGS | set("aside time small h5 h6 table thead tbody tfoot th tr td caption sup sub u".split())
    for tag in list(page.main.find_all(True)):
        if tag.name not in tags:
            tag.unwrap()
            continue
        attrs = {k:v for k,v in tag.attrs.items() if k in ATTRS | {"datetime","scope","rowspan","colspan","open"}}
        if "style" in attrs and "url(" in attrs["style"].lower():
            del attrs["style"]
        if "class" in attrs:
            attrs["class"] = [v for v in attrs["class"] if v not in {"not-visible", "wp-lightbox-container"}]
        if tag.name == "a" and tag.has_attr("href"):
            attrs["href"] = tag["href"]
        if tag.name == "img":
            url = tag.get("src", "")
            if url not in media:
                raise ValueError("Unreviewed image in Azure edition")
            if url.endswith("/Azure_Cobalt200_CTA-block.jpg"):
                # The publisher supplies this illustration at several widths. The
                # CTA sits inside the text column, not the full-width hero.
                variant = url.removesuffix(".jpg") + "-1024x576.jpg"
                if variant + " 1024w" in [s.strip() for s in tag.get("srcset", "").split(",")]:
                    url = variant
            kind = "image/jpeg" if url.endswith(".jpg") else "image/webp"
            attrs["src"] = data_url(kind, get(url, kind))
        tag.attrs = attrs
    finish_links(page.main, URLS[key], AZURE_LINK_HOSTS)
    for c in page.main.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    add_style(FOCUS_CSS + "html{color-scheme:light}body{margin:0;background:white;color:#17212b} "
              ".entry-content{min-width:0;overflow-wrap:break-word} img{max-width:100%;height:auto} "
              ".entry-content figure:has(table),.entry-content details{max-width:100%;overflow-x:auto} "
              "@media(width < 90rem){.wp-block-columns.is-style-sidebar{display:flex;flex-direction:column} "
              ".is-style-sidebar>.wp-block-column:has(aside){order:1}}")
    return str(page)


def prepare(root, key="openai", *, offline=False):
    record = next(s for s in json.loads((root / "stream-sources.json").read_text())["sources"] if s["key"] == key)
    version = record["versionId"]
    store = WorkbenchStore(root)
    with store.connection() as db:
        raw = store.repository(db).read_original_bytes(version)
    if raw != (root / "originals" / (key + ".html")).read_bytes():
        raise ValueError("Saved page no longer matches this document version")
    target = snapshot_file(root, version)
    target.parent.mkdir(exist_ok=True)
    cache_dir = target.parent / "resources"
    cache_dir.mkdir(mode=0o700, exist_ok=True)
    capture = PublicSession(Event(), request_timeout=40)
    assets = []

    @cache
    def get(url, kind):
        path = cache_dir / sha256(url.encode()).hexdigest()
        if path.exists():
            payload = path.read_bytes()
        else:
            if offline:
                raise ValueError("Missing offline publisher asset: " + url)
            print("Capture:", url, flush=True)
            def exact_asset(destination):
                if destination != url:
                    raise ValueError("Unreviewed publisher asset redirect")
            response = capture(url, max_bytes=3_000_000, redirect_policy=exact_asset)
            if response.url != url or (kind in {"image/svg+xml", "text/css"} and response.content_type.split(";")[0] != kind):
                raise ValueError("Unexpected publisher resource: " + url)
            payload = response.payload
        checks = {"image/jpeg": lambda: payload.startswith(b"\xff\xd8\xff"),
                  "image/webp": lambda: payload[:4] == b"RIFF" and payload[8:12] == b"WEBP",
                  "image/svg+xml": lambda: b"<svg" in payload[:1024],
                  "text/css": lambda: b"</style" not in payload.lower() and b"<html" not in payload.lower(),
                  "font/woff2": lambda: payload[:4] == b"wOF2"}
        if not checks[kind]():
            raise ValueError("Incorrect asset type: " + url)
        if url == COVER:
            check_bytes(payload)
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(payload)
            tmp.replace(path)
        assets.append({"url": url, "sha256": sha256(payload).hexdigest(), "bytes": len(payload),
                       "capturedAt": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()})
        return payload

    page = (static_page(raw, get) if key == "openai" else azure_page(raw, get, key)).encode()
    metadata = {"url": URLS[key], "versionId": version, "originalSha256": sha256(raw).hexdigest(),
                "layoutSha256": sha256(page).hexdigest(), "assembledAt": datetime.now(timezone.utc).isoformat(),
                "assets": assets}
    for path, content in ((target.with_suffix(".json"), json.dumps(metadata, indent=2).encode()), (target, page)):
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(content)
        tmp.replace(path)
    print(f"Prepared {version}: {len(assets)} publisher resources; {len(page):,} offline HTML bytes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-preview", type=int, required=True)
    parser.add_argument("--article", choices=["openai", *AZURE_IMAGES], default="openai")
    parser.add_argument("--offline", action="store_true", help="use only previously captured resources")
    args = parser.parse_args()
    port = args.public_preview
    if not 1024 <= port <= 65535 or port == 5251:
        parser.error("Select an isolated public-copy preview port")
    home = Path.home() / f"Library/Application Support/Orbisarium/DemoBuilds/reading-stream-v1-{port}/public-review-home"
    prepare(home / "Library/Application Support/Orbisarium/Demos/reading-stream-v1", args.article, offline=args.offline)
