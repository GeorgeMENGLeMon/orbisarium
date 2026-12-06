"""Read-only projections over a Reader version. Line ranges never alter its source."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import re
import stat
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, Tag
from markdown_it import MarkdownIt

from .publisher_hero import HERO_URL
from . import focused_png_cache as png_cache
from .reading_public_sources import AZURE, URLS

# WorkbenchStore strips the terminal slash; publisher canonical declarations do not.
SOURCE_BY_READER_URL = {source.rstrip("/"): source for source in URLS.values()}

# Bytes reviewed in the public publisher-layout resource cache. No network fallback.
UPLOADS = AZURE + "wp-content/uploads/2026/"
AZURE_RASTERS = {UPLOADS + path: digest for path, digest in {
    "11/Azure-Cobalt-Header-Image.webp": "6387287058ccfda228cd4d084f5ba84e5ec04a4c524778dfabf13b408a44543c",
    "11/Azure-Cobalt-200-image-03-1024x576.jpg": "b70c818f9ce01ef1eccd45619d7a627bc7dd8966428ade2e4b5d90ea038474a3",
    "11/Cobalt-1024x576.webp": "5dc05125fe02881c83d31209ea10df31adc649b6d25416b46bf79301fb642398",
    "11/Azure_Cobalt200_CTA-block-1024x576.jpg": "8ee686e609de1a666fbddefcc2d93a6f4fc8a5def8d34904aa3b9b28c745d764",
    "12/Next-Gen-Sovereign-Private-Cloud-1.jpg": "5a2db479a8180d8a4a5eb5ef702ccef8472903f706896bbbf664601cb0013508",
    "12/Physical-AI-image-for-DP-blog_B-1024x576.jpg": "a60611f277bb87298afe5dcdd6a91329bb3af1bac64a620d6993bfa7694e85b2",
    "12/image.webp": "30bc322896544988e59f61d87a7047fe5f522cd565872f2874daa31399e2a2c3",
    "12/GettyImages-1941296592.jpg": "587ac71793c6c11273a1a5a0914c8e1fd8cbf3f29060376116456f4d715cce76",
}.items()}


def captured_raster(root, url, image, assets):
    candidates = [url, *(s.split()[0] for s in image.get("srcset", "").split(",") if s.strip())]
    for candidate in candidates:
        digest = AZURE_RASTERS.get(candidate)
        if not digest:
            continue
        path = Path(root) / "publisher-layouts/resources" / sha256(candidate.encode()).hexdigest()
        if path.resolve() != path.absolute():
            raise ValueError("Redirected focused media resource")
        try:
            st = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 3_000_000:
            raise ValueError("Not a bounded focused media resource")
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError("Focused media bytes differ from the reviewed capture")
        assets[digest] = ("image/webp" if candidate.endswith(".webp") else "image/jpeg", data)
        return digest, candidate
    return None, None


DIAGRAM_TAGS = {"figure", "div", "span", "ol", "li", "dl", "dt", "dd", "p"}
DIAGRAM_CLASSES = set(("monitoring-diagram diagram-loop diagram-layers loop-layout monitoring-loop loop-step "
                       "step-context step-number item-title item-description step-note return-path return-denied "
                       "return-unrecovered monitoring-items monitoring-item layers").split())


def diagram_node(tag):
    # No publisher attributes, active elements, styles, URLs or raw HTML on the wire.
    if tag.name not in DIAGRAM_TAGS:
        raise ValueError("Unreviewed element in the publisher diagram")
    children = [diagram_node(c) if isinstance(c, Tag) else str(c).strip() for c in tag.children
                if isinstance(c, Tag) or (not isinstance(c, Comment) and str(c).strip())]
    return dict(tag=tag.name, classes=[c for c in tag.get("class", []) if c in DIAGRAM_CLASSES], children=children)


def norm(text):
    return " ".join(text.split())


def openai_media(page, sections, add, has_cover):
    article = page.select_one("article.blog-prose-content")
    if not article:
        return
    header = page.h1.find_parent("header") if page.h1 else None
    dek = header.p.get_text(" ", strip=True) if header and header.p else None
    body = sections[0]["body"].split("\n")
    image = page.select_one("main picture img")
    if dek and body[0] == dek and image and urljoin(URLS["openai"], image.get("src", "")) == HERO_URL:
        add(sections[0], 1, 1, kind="images", cover=True, images=[
            dict(sourceUrl=HERO_URL, assetId="cover" if has_cover else None, alt=image.get("alt", ""))])
    for fig in article.select('[data-markdown-export="illustration"] > figure[aria-label]'):
        heading = fig.find_previous("h2")
        label = fig["aria-label"]
        # Match the entire visible figure transcript, not just a heading or nearby paragraph.
        visible = norm(" ".join(str(t) for t in fig.find_all(string=True)
                                if not isinstance(t, Comment) and not t.find_parent(attrs={"aria-hidden": "true"})))
        for section in sections:
            if not heading or section["heading"] != heading.get_text(" ", strip=True):
                continue
            lines = section["body"].split("\n")
            if lines.count(label) != 1:
                continue
            start = lines.index(label)
            transcript = []
            for end in range(start + 1, len(lines)):
                transcript.append(re.sub(r"^\d+\.\s+", "", lines[end]))
                if norm(" ".join(transcript)) == visible:
                    add(section, start, end + 1, kind="diagram", label=label, tree=diagram_node(fig))
                    break


def standalone_images(sections):
    """Match only top-level Markdown image paragraphs; never examples in code or prose."""
    hits = defaultdict(list)
    parser = MarkdownIt()
    for section in sections:
        tokens = parser.parse(section["body"])
        for i, t in enumerate(tokens):
            if (t.type == "inline" and t.level == 1 and tokens[i - 1].type == "paragraph_open"
                    and len(t.children) == 1 and t.children[0].type == "image"):
                img = t.children[0]
                hits[img.attrGet("src")].append((section, *t.map, img.content))
    return hits


def build_focused_media(root, item, raw, *, has_cover=False):
    url = SOURCE_BY_READER_URL.get((item["url"] or "").rstrip("/"))
    if not url:
        return {}, {}
    sections = item["sections"]
    assets, by_section = {}, defaultdict(list)
    page = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    png_edition = next((e for e in png_cache.EDITIONS if item.get("versionId") == e.version
                        and url == URLS[e.key] and sha256(raw).hexdigest() == e.original_hash), None)

    def add(section, start, end, **data):
        by_section[section["id"]].append(dict(start=start, end=end, **data))

    def image_group(elements, hits, caption="", caption_prefix=""):
        positions, images = [], []
        for img in elements:
            src = urljoin(url, img.get("data-src") or img.get("src") or img.get("data") or "")
            if not src.startswith("https://") or len(hits[src]) != 1:
                return
            section, start, end, alt = hits[src][0]
            lines = section["body"].split("\n")
            if positions and (positions[-1][0] != section["id"] or positions[-1][2] > start
                              or any(lines[positions[-1][2]:start])):
                return
            positions.append((section["id"], start, end))
            asset, variant = captured_raster(root, src, img, assets) if azure else (None, None)
            if png_edition and src in png_edition.urls:
                saved = png_cache.read_slot(root, png_edition, src)
                if saved:
                    meta, payload = saved
                    asset = meta["sha256"]
                    assets[asset] = ("image/png", payload)
            image = dict(sourceUrl=src, alt=alt, assetId=asset)
            if variant and variant != src:
                image["variantUrl"] = variant
            images.append(image)
        if not positions:
            return
        # Bind the caption to the original image group and keep its captured Markdown intact.
        next_line = end
        while next_line < len(lines) and not lines[next_line]:
            next_line += 1
        has_caption = next_line < len(lines) and (caption and lines[next_line] == caption or
                                                  caption_prefix and lines[next_line].startswith(caption_prefix))
        add(section, positions[0][1], next_line + 1 if has_caption else end, kind="images", images=images,
            **({"captionLine": next_line} if has_caption else {}))

    azure = url in (URLS["azure"], URLS["azure-latest"])
    if url != URLS["paper"]:
        canonical = page.select_one("link[rel=canonical]")
        if not canonical or canonical.get("href") != url:
            return {}, {}
    if url == URLS["openai"]:
        openai_media(page, sections, add, has_cover)
    elif azure:
        hits = standalone_images(sections)
        hero = page.select_one("main .card-block--hero img[src]")
        if hero and hero["src"] not in hits:
            src = hero["src"]
            if src in AZURE_RASTERS:
                asset, _ = captured_raster(root, src, hero, assets)
                add(sections[0], 0, 0, kind="images", cover=True,
                    images=[dict(sourceUrl=src, alt=hero.get("alt", ""), assetId=asset)])
        for img in page.select(".MSTTSPlayerContentSource img[src]"):
            figure = img.find_parent("figure")
            cap = figure.find("figcaption") if figure else None
            image_group([img], hits, cap.get_text(" ", strip=True) if cap else "")
    elif url == URLS["mit"]:
        gallery = page.select_one(".news-article--image-item")
        if gallery:
            cap = " ".join(e.get_text(" ", strip=True) for e in gallery.select(
                ".news-article--media--image--caption,.news-article--media--image--credits"))
            image_group(gallery.select("img"), standalone_images(sections), cap)
    elif url == URLS["paper"]:
        hits = standalone_images(sections)
        for fig in page.select("article.ltx_document figure.ltx_figure"):
            cap = fig.find("figcaption", recursive=False)
            label = cap.select_one(".ltx_tag_figure") if cap else None
            if not label:
                continue
            prefix = label.get_text(strip=True).rstrip(": ") + ":"
            elements = fig.select('img[src],object[type="image/svg+xml"][data]')
            if elements:
                image_group(elements, hits, caption_prefix=prefix)
            else:
                # The prompt figure has text inside SVG foreignObjects, not separate images.
                panels = [norm(p.get_text(" ", strip=True)) for p in fig.select(".ltx_para:has(foreignobject)")]
                if not panels:
                    continue
                for section in sections:
                    lines = section["body"].split("\n")
                    matches = [i for i,l in enumerate(lines) if l.startswith(prefix)]
                    if len(matches) == 1:
                        stop = matches[0]
                        start = stop - 2 * len(panels)
                        if start >= 0 and lines[start:stop:2] == panels and not any(lines[start+1:stop:2]):
                            add(section, start, stop+1, kind="textFigure", captionLine=stop)
    return {k: sorted(v, key=lambda x: x["start"]) for k, v in by_section.items()}, assets
