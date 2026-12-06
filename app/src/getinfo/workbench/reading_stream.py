"""Version-bound reading views and private UI state; no research assertions or jobs."""
from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from .stream_tools import StreamSearchTool
from .focused_media import SOURCE_BY_READER_URL, build_focused_media
from .publisher_hero import ARTICLE_URL, declared_hero, read_publisher_hero
from .publisher_snapshot import snapshot_file
from .reading_public_sources import CHINESE_URLS, URLS as PUBLIC_SOURCE_URLS
from . import reading_chinese_sources

PREFIX = "/api/v1/workbench/reading-stream"
EDITORIAL = Path(__file__).resolve().parents[3] / "config/demos/reading-stream-editorial.json"
EDITION_ORDER = ("openai", "report", "azure-latest", "mit", "paper", "idea", "azure")
LAYOUT_SOURCES = frozenset(PUBLIC_SOURCE_URLS[k].rstrip("/") for k in ("openai", "azure", "azure-latest"))


def workspace_path():
    return Path.home() / "Library/Application Support/Orbisarium/Demos/reading-stream-v1"


def validate_root(root):
    root = Path(root)
    if root != workspace_path() or root.resolve() != root:
        raise ValueError("A separate prepared reading-stream-v1 workspace is required")
    for p in root.rglob("*"):
        st = p.lstat()
        if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink == 1):
            raise ValueError("Linked or special files are not allowed in the demo")
    if not all((root / name).is_file() for name in ("data/runtime.sqlite", "stream-sources.json")):
        raise ValueError("Prepare the public sources before launching the Reader")


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["read", "save", "bookmark", "hand", "note", "reveal"]
    itemId: str | None = Field(default=None, max_length=200)
    versionId: str | None = Field(default=None, max_length=200)
    sectionId: str | None = Field(default=None, max_length=200)
    value: StrictBool | StrictStr | None = None


class PageRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    itemId: StrictStr = Field(min_length=1, max_length=200)
    versionId: StrictStr = Field(min_length=1, max_length=200)


class ArticleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=512)
    active: PageRef


class OutlineSection(BaseModel):
    sectionId: str
    heading: str


class ArticleOutline(BaseModel):
    status: Literal["outline"] = "outline"
    active: PageRef
    title: str
    sections: list[OutlineSection]


class ArticleNotHandled(BaseModel):
    status: Literal["not_handled"] = "not_handled"


# Match the whole request so that a title search, negation, or compound command
# containing "大纲" does not get consumed by this read-only tool.
OUTLINE_ZH = re.compile(
    r"(?:请问[，,]?\s*|请)?(?:帮我|给我)?(?:列出|展示|显示|看看|看一下|看下)?"
    r"(?:(?:这篇|当前)(?:文章|论文|报道)?|本文)?"
    r"(?:的?(?:目录|大纲|章节列表)(?:是什么)?|(?:有|分为|分成)?哪些(?:章节|部分)|章节)"
    r"(?:吗|呢)?"
)
OUTLINE_EN = re.compile(
    r"(?:please )?(?:(?:show(?: me)?|list) )?(?:the )?(?:outline|sections|table of contents)"
    r"(?: (?:of|for|in) (?:this|the current) (?:article|paper))?"
    r"|what (?:are the sections in|sections does) this article(?: have)?", re.IGNORECASE
)


class ReadingStreamContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: PageRef
    open: list[PageRef] = Field(max_length=len(EDITION_ORDER))
    includeOpen: StrictBool


class ContextPage(PageRef):
    title: str
    kind: Literal["original", "paper", "report", "idea"]
    publisher: str
    url: str | None


class ReadingStreamContext(BaseModel):
    active: ContextPage
    open: list[ContextPage]
    includeOpen: bool


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]


def split_source_sections(body):
    # Token line spans preserve the stored Markdown (including fenced code and tables).
    lines = body.splitlines(keepends=True)
    tokens = MarkdownIt().parse(body)
    headings = [(t.map[0], t.map[1], tokens[i + 1].content)
                for i, t in enumerate(tokens) if t.type == "heading_open" and t.level == 0]
    result, start, heading = [], 0, ""
    for begin, end, following in headings:
        part = "".join(lines[start:begin]).strip("\n")
        if part or heading:
            result.append({"heading": heading, "body": part})
        heading, start = following, end
    result.append({"heading": heading, "body": "".join(lines[start:]).strip("\n")})
    return result


def section_views(rows):
    if not rows or any(not isinstance(s["body"], str) or not isinstance(s["heading"], str) for s in rows):
        raise ValueError("A readable, structured source is required")
    return [dict(id=f"s{i}", heading=s["heading"] or ("开篇" if len(rows) > 1 else "正文"),
                 body=s["body"]) for i, s in enumerate(rows, 1)]


def catalog(store, editorial):
    manifest = json.loads((store.root / "stream-sources.json").read_text())
    if manifest["schema"] != 1:
        raise ValueError("Unknown source manifest")
    indexed, sources, logos, organizations = {}, {}, {}, {}
    for s in manifest["sources"]:
        r = store.reader(s["eventId"])
        if s["key"] in CHINESE_URLS and (s["url"] != CHINESE_URLS[s["key"]]
                or r["sourceUrl"] != CHINESE_URLS[s["key"]].rstrip("/")):
            raise ValueError("Chinese source URL differs from the approved original")
        if s["key"] in CHINESE_URLS:
            reading_chinese_sources.validate_original(store, s)
        if (r["bodyStatus"] != "available" or r["versionId"] != s["versionId"]
                or r["documentId"] != s["documentId"] or r["bodyHash"] != s["bodyHash"]
                or r["title"] != s["title"] or r["publishedAt"] != s["publishedAt"]
                or not r["sourceUrl"].startswith("https://")):
            raise ValueError("Prepared source no longer matches its captured version")
        original_sections = split_source_sections(r["body"])
        if original_sections != s["sections"]:
            raise ValueError("Sections differ from the captured text")
        sections = section_views(original_sections)
        if s["key"] in indexed or r["id"] in sources or s["kind"] not in {"original", "paper"}:
            raise ValueError("Invalid or duplicate source identity")
        item = dict(id=r["id"], versionId=r["versionId"], kind=s["kind"], publisher=s["publisher"],
                    title=r["title"], url=r["sourceUrl"], publishedAt=r["publishedAt"], capturedAt=r["capturedAt"],
                    author=s["author"],
                    sections=sections, citations=[], avatarUrl=None)
        if s.get("versionLabel"):
            item["versionLabel"] = s["versionLabel"]
        if s["key"] in reading_chinese_sources.ORGANIZATIONS:
            org = reading_chinese_sources.ORGANIZATIONS[s["key"]]
            asset = reading_chinese_sources.organization_logo(
                store.root / reading_chinese_sources.BUNDLE_DIR, s["key"])
            if asset is not None:
                logos[org["id"]] = asset
                item["avatarUrl"] = f"{PREFIX}/logos/{org['id']}"
            item["sourceOrganizationId"] = org["id"]
            organizations[org["id"]] = reading_chinese_sources.organization_node(s["key"], item["avatarUrl"])
        if s["key"] in {"openai", "azure", "azure-latest", "mit", "paper"}:
            for ext in ("png", "ico", "jpg", "webp"):
                p = store.root / "logos" / (s["key"] + "." + ext)
                if p.is_file() and not p.is_symlink():
                    logos[s["key"]] = p
                    item["avatarUrl"] = f"{PREFIX}/logos/{s['key']}"
                    break
        indexed[s["key"]] = item
        sources[r["id"]] = r["body"]
    if not {"openai", "azure"} <= indexed.keys():
        raise ValueError("An actual OpenAI and Azure source are required")
    nodes, edges = {}, []
    for item in indexed.values():
        publisher = item.get("sourceOrganizationId") or "publisher-" + fingerprint(item["publisher"])
        nodes[publisher] = organizations.get(publisher) or dict(id=publisher, label=item["publisher"], kind="publisher")
        edges.append(dict(source=publisher, target=item["id"], kind="published", label="发布", citation=None))
    if "mit" in indexed and "paper" in indexed:
        # A publisher's explicit link is evidence of coverage, not independent corroboration.
        mit, paper = indexed["mit"], indexed["paper"]
        paper_id = re.fullmatch(r"https://arxiv\.org/(?:html|abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?", paper["url"])
        if paper_id:
            url = "https://arxiv.org/abs/" + paper_id[1]
            hit = next((s for s in mit["sections"] if f"]({url})" in s["body"]), None)
            if hit:
                edges.append(dict(source=mit["id"], target=paper["id"], kind="source_link", label="报道链接论文",
                                  citation=dict(itemId=mit["id"], versionId=mit["versionId"], sectionId=hit["id"],
                                                label="MIT News 原文中的论文链接", quote=url)))
    for record in editorial:
        citations = []
        for ref in record["sources"]:
            source = indexed[ref["key"]]
            quote = ref["quote"]
            hits = [s for s in source["sections"] if quote in s["body"] or quote in s["heading"]]
            if (not quote or source["versionId"] != ref["versionId"]
                    or sources[source["id"]].count(quote) != 1 or len(hits) != 1):
                raise ValueError(f"Editorial citation not uniquely bound to {ref['key']} at the named version")
            citations.append(dict(itemId=source["id"], versionId=source["versionId"], quote=quote,
                                  sectionId=hits[0]["id"], label=ref["label"]))
        key = record["kind"]
        if key not in {"report", "idea"} or key in indexed or not citations:
            raise ValueError("An editorial item must have a distinct type and real source references")
        item = dict(id="editorial-"+key, versionId="editorial-version-"+fingerprint(record), kind=key,
                    publisher="Orbisarium", title=record["title"], url=None, publishedAt=record["publishedAt"],
                    author="Orbisarium 编辑", sections=section_views(record["sections"]), citations=citations, avatarUrl=None)
        indexed[key] = item
        for citation in citations:
            edges.append(dict(source=item["id"], target=citation["itemId"],
                              kind="cites" if key == "report" else "hypothesis",
                              label="引用原文" if key == "report" else "假设依据", citation=citation))
    ordered = [indexed[k] for k in (*EDITION_ORDER, *CHINESE_URLS) if k in indexed]
    if len(ordered) != len(indexed):
        raise ValueError("Unrecognised source in demo manifest")
    for item in ordered:
        nodes[item["id"]] = dict(id=item["id"], label=item["title"], kind=item["kind"])
    return ordered, dict(nodes=list(nodes.values()), edges=edges), logos


class ReadingStream:
    def __init__(self, store, editorial):
        self.store = store
        self.items, self.graph, self.logos = catalog(store, editorial)
        self.heroes = {}
        self.focused_assets = {}
        for item in self.items:
            sections, assets = reading_chinese_sources.focused_media(store.root, item)
            if sections:
                item["focusedMedia"] = dict(versionId=item["versionId"], sections=sections)
                self.focused_assets[item["versionId"]] = assets
            if (item["url"] or "").rstrip("/") not in SOURCE_BY_READER_URL:
                continue
            version = item["versionId"]
            presentation = {}
            with store.connection() as c:
                raw = store.repository(c).read_original_bytes(version)
            if item["url"] == ARTICLE_URL and (data := read_publisher_hero(store.root)) is not None:
                presentation = dict(heroUrl=f"{PREFIX}/asset/{version}", **declared_hero(raw))
                self.heroes[version] = data
            sections, assets = build_focused_media(store.root, item, raw, has_cover=version in self.heroes)
            if sections:
                item["focusedMedia"] = dict(versionId=version, sections=sections)
                self.focused_assets[version] = assets
            if item["url"].rstrip("/") in LAYOUT_SOURCES and snapshot_file(store.root, version).is_file():
                presentation["snapshotUrl"] = f"{PREFIX}/publisher-layout/{version}"
            if presentation:
                item["publisherPresentation"] = presentation
        self.search_tool = StreamSearchTool(self.items)
        self.by_id = {i["id"]: i for i in self.items}
        self.ids = list(self.by_id)
        with store.connection() as c:
            c.execute("CREATE TABLE IF NOT EXISTS wb_stream_view (id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL)")
            initial = dict(revealedIds=self.ids[:2], readIds=[], savedIds=[], bookmarks=[], notes=[], hand="right")
            c.execute("INSERT OR IGNORE INTO wb_stream_view VALUES(1,?)", (json.dumps(initial),))

    def state(self, c):
        return json.loads(c.execute("SELECT state FROM wb_stream_view WHERE id=1").fetchone()[0])

    def view(self):
        with self.store.connection() as c:
            return dict(items=self.items, graph=self.graph, state=self.state(c))

    def exact_item(self, ref: PageRef):
        item = self.by_id.get(ref.itemId)
        if item is None:
            raise HTTPException(404, "Unknown item")
        if ref.versionId != item["versionId"]:
            raise HTTPException(409, "This page belongs to a different version")
        return item

    def article(self, request: ArticleRequest) -> ArticleOutline | ArticleNotHandled:
        item = self.exact_item(request.active)
        query = " ".join(request.query.rstrip("。？?！!.").split())
        if not (OUTLINE_ZH.fullmatch(query) or OUTLINE_EN.fullmatch(query)):
            return ArticleNotHandled()
        return ArticleOutline(active=request.active, title=item["title"], sections=[
            OutlineSection(sectionId=s["id"], heading=s["heading"]) for s in item["sections"]
        ])

    def context(self, request: ReadingStreamContextRequest) -> ReadingStreamContext:
        """Resolve a caller-supplied page selection against the edition served to this Reader."""
        if request.open and not request.includeOpen:
            raise HTTPException(422, "Open pages require explicit consent")

        def resolve(ref: PageRef) -> ContextPage:
            item = self.exact_item(ref)
            return ContextPage(itemId=item["id"], versionId=item["versionId"], title=item["title"],
                               kind=item["kind"], publisher=item["publisher"], url=item["url"])

        active = resolve(request.active)
        others = {}
        for ref in request.open:
            page = resolve(ref)  # Even a duplicate must match its displayed version.
            if page.itemId != active.itemId:
                others[page.itemId] = page
        return ReadingStreamContext(active=active, open=list(others.values()), includeOpen=request.includeOpen)

    def action(self, a: Action):
        with self.store.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            state = self.state(c)
            if a.type == "reveal":
                state["revealedIds"].extend(i for i in self.ids if i not in state["revealedIds"])
            elif a.type == "hand":
                if a.value not in ("left", "right"):
                    raise HTTPException(422, "Expected left or right")
                state["hand"] = a.value
            else:
                item = self.by_id.get(a.itemId)
                if item is None:
                    raise HTTPException(404, "Unknown item")
                if a.versionId != item["versionId"]:
                    raise HTTPException(409, "This action belongs to a different version")
                target = {"itemId": item["id"], "versionId": item["versionId"]}
                if a.type == "note":
                    if not isinstance(a.value, str) or len(a.value) > 4000:
                        raise HTTPException(422, "Expected a draft of at most 4000 characters")
                    state["notes"] = [n for n in state["notes"] if not all(n[k] == v for k,v in target.items())]
                    if text := a.value.strip():
                        state["notes"].append(dict(**target, text=text))
                else:
                    enabled = True if a.type == "read" and a.value is None else a.value
                    if type(enabled) is not bool:
                        raise HTTPException(422, "Expected an explicit boolean")
                    if a.type == "bookmark":
                        if a.sectionId not in {s["id"] for s in item["sections"]}:
                            raise HTTPException(404, "Section not found on this version")
                        field, value = "bookmarks", dict(**target, sectionId=a.sectionId)
                    else:
                        field, value = ("readIds" if a.type == "read" else "savedIds"), item["id"]
                    values = state[field]
                    if enabled and value not in values:
                        values.append(value)
                    if not enabled and value in values:
                        values.remove(value)
            c.execute("UPDATE wb_stream_view SET state=? WHERE id=1", (json.dumps(state, ensure_ascii=False),))
        return {"state": state}


def install_routes(app, store, *, assisted_search_provider=None):
    stream = ReadingStream(store, json.loads(EDITORIAL.read_text()))
    from getinfo.workbench.reading_navigation import install_open_tool
    from getinfo.workbench.reading_note_tool import install_note_tool
    from getinfo.workbench.editorial_editor import install_editorial_routes
    from getinfo.workbench.stream_highlights import install_stream_highlights

    install_open_tool(app, stream, PREFIX)
    install_note_tool(app, stream, PREFIX)
    install_editorial_routes(app, stream, PREFIX)
    install_stream_highlights(app, stream, PREFIX)
    @app.get(PREFIX)
    def reading_view():
        return {**stream.view(), "assistedSearchAvailable": assisted_search_provider is not None,
                "assistedSearchProvider": assisted_search_provider}

    app.post(PREFIX + "/actions")(stream.action)
    app.post(PREFIX + "/context")(stream.context)
    app.post(PREFIX + "/tools/article", operation_id="read_current_article_outline")(stream.article)
    app.post(PREFIX + "/tools/search", operation_id="search_reading_stream")(stream.search_tool.search)

    @app.get(PREFIX + "/asset/{version_id}")
    def publisher_asset(version_id: str, media: str | None = None):
        if media is not None:
            asset = stream.focused_assets.get(version_id, {}).get(media)
            if asset is None:
                raise HTTPException(404, "No reviewed image on this version")
            kind, data = asset
            return Response(data, media_type=kind, headers={"Cross-Origin-Resource-Policy": "same-origin"})
        if version_id not in stream.heroes:
            raise HTTPException(404, "No reviewed cover for this version")
        return Response(stream.heroes[version_id], media_type="image/webp",
                        headers={"Cross-Origin-Resource-Policy": "same-origin"})

    @app.get(PREFIX + "/logos/{key}")
    def logo(key: str):
        if key not in stream.logos:
            raise HTTPException(404, "No publisher asset")
        if isinstance(stream.logos[key], tuple):
            mime, data = stream.logos[key]
            return Response(data, media_type=mime, headers={
                "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": "default-src 'none'; sandbox"})
        return FileResponse(stream.logos[key])

    return stream
