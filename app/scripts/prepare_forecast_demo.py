"""Prepare the isolated three-source Reader demo; --verify checks it offline."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urljoin

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from getinfo.discovery.materials import WorkspaceResearch
from getinfo.sources.identity import canonicalize_url
from getinfo.workbench.ingest import Article, extract_article
from getinfo.workbench.network import fetch
from getinfo.workbench.research import article_application
from getinfo.workbench.store import WorkbenchStore

ROOT = Path.home() / "Library/Application Support/Orbisarium/Demos/forecast-reader-v1"
MARKER = "forecast-demo.json"
AGENT = "https://thinkingmachines.ai/news/training-a-scalable-forecasting-agent/"
BLS = "U.S. Bureau of Labor Statistics"
QUOTES = {
    "agent": "that would have been accessible at the time the question was asked, and not later.",
    "initial": "Total nonfarm payroll employment edged up by 114,000 in July",
    "revision": "the change for July was revised down by 25,000, from +114,000 to +89,000",
}


@dataclass(frozen=True)
class Release:
    slug: str
    issue: str
    date: str
    headline: str
    embargo: str
    number: str
    pages: int
    pdf_hash: str

    @property
    def archive(self):
        return "https://fraser.stlouisfed.org/title/employment-situation-144/" + self.slug

    @property
    def pdf(self):
        return f"https://fraser.stlouisfed.org/files/docs/releases/bls/bls_employnews_{self.issue}.pdf"

    @property
    def publisher_url(self):
        y, m, d = self.date.split("-")
        return f"https://www.bls.gov/news.release/archives/empsit_{m}{d}{y}.htm"


RELEASES = {
    "initial": Release("july-2024-672930", "202407", "2024-08-02", "July 2024",
                       "August 2, 2024", "USDL-24-1571", 40,
                       "80dff8f4bc8e392379137f11ef190d1bb7a9ca1ff6a608756efc32f05a363b62"),
    "revision": Release("august-2024-677157", "202408", "2024-09-06", "August 2024",
                        "September 6, 2024", "USDL-24-1817", 39,
                        "c104fc6fdd4a7de2b0f2f6bf750e1032e6cfcfba5d73c4dfdc906cf23b01c898"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def download(url, mime):
    def same_source(destination):
        require(destination == url, f"Unexpected redirect away from {url}")

    response = fetch(url, redirect_policy=same_source)
    require(response.url == url and response.content_type.split(";")[0].lower() == mime,
            f"Expected {mime} at {url}")
    return response.payload


def captured(url, mime):
    # Only these exact, previously fetched public responses are admitted offline.
    inputs = {
        AGENT: ("agent.html", "0faa1cdccf1627ba9a9fbfd9d5a07eb0bd266cffd15b7b73a8002215ae89ad1e"),
        RELEASES["initial"].archive + "/fulltext": (
            "initial.html", "b8d50dfa932b76c3c2f5503831ac61d1b8e5c21283282bbaed1f28352dc36f9f"),
        RELEASES["revision"].archive + "/fulltext": (
            "revision.html", "2109db7d8840e7a49c5f44fbdc8810b4e6adb206bf43025dc9ec5bec20ca1397"),
        **{r.pdf: (key + ".pdf", r.pdf_hash) for key, r in RELEASES.items()},
    }
    name, checksum = inputs[url]
    payload = (ROOT / "incoming" / name).read_bytes()
    require(sha256(payload).hexdigest() == checksum, f"Incorrect original capture: {name}")
    return payload


def agent_article(payload):
    soup = BeautifulSoup(payload, "html.parser")
    canonical = soup.select_one("link[rel=canonical]")
    require(canonical and canonical.get("href") == AGENT, "Incorrect Thinking Machines source")
    heading = soup.select_one(".post-heading")
    require(heading and heading.h1 and heading.select_one(".author") and soup.article,
            "Missing article or byline")
    require("Nov 24, 2026" in heading.get_text(" ", strip=True), "Unexpected publication date")
    # The publisher embeds desktop/mobile copies and invisible typesetting nodes.
    # Keep its own TeX once, instead of reading both renderings aloud as prose.
    for narrow in soup.select(".mf-eq-narrow"):
        narrow.decompose()
    for math in soup.select(".katex"):
        tex = math.select_one("annotation[encoding='application/x-tex']")
        require(tex, "Missing source formula")
        code = soup.new_tag("code")
        code.string = tex.get_text().strip()
        if math.find_parent(class_="katex-display"):
            pre = soup.new_tag("pre")
            pre.append(code)
            math.replace_with(pre)
        else:
            math.replace_with(code)
    article = extract_article(AGENT, soup.encode("utf-8"), "text/html")
    article.payload = payload
    require(all(h.get_text(" ", strip=True) in article.body for h in soup.article.select("h2,h3"))
            and "@article{mantic2026forecasting" in article.body, "Incomplete agent article")
    article.author = heading.select_one(".author").get_text(" ", strip=True)
    article.title = heading.h1.get_text(" ", strip=True)
    article.published_at = "2026-11-24"
    article.publication_source = "article byline"
    article.source_label = "Thinking Machines Lab"
    return article


def release_article(key, payload, pdf):
    import pymupdf

    release = RELEASES[key]
    require(sha256(pdf).hexdigest() == release.pdf_hash, f"Wrong archived PDF for {key}")
    soup = BeautifulSoup(payload, "html.parser")
    pres = soup.select("pre")
    url = release.archive + "/fulltext"
    require(len(pres) == 1 and any(urljoin(url, a["href"]) == release.archive
            for a in soup.select("a[href]")), f"Missing archived release: {url}")
    pages = pres[0].get_text().strip().split("\f")
    require(len(pages) == release.pages and all(page.strip() for page in pages)
            and release.number in pages[0] and release.embargo in pages[0]
            and release.headline.upper() in pages[0] and "Table B-9." in pages[-1],
            f"Incomplete or different release: {url}")
    parts = [f"[BLS release]({release.publisher_url}) | [Archived original PDF]({release.pdf})"]
    with pymupdf.open(stream=pdf, filetype="pdf") as original:
        require(len(original) == len(pages), "HTML/PDF page count differs")
        require(QUOTES[key] in " ".join(" ".join(p.get_text().split()) for p in original),
                "Quote absent from original BLS PDF")
        for index, (text, page) in enumerate(zip(pages, original), 1):
            parts.append(f"## Page {index}")
            if text.lstrip().startswith(("HOUSEHOLD DATA", "ESTABLISHMENT DATA")):
                # The archive HTML serializes tables column-first. Keep the PDF's rows.
                layout = page.get_text(sort=True).strip()
                require(layout, f"Empty PDF table on page {index}")
                parts.append("```text\n" + layout + "\n```")
            else:
                parts.extend(" ".join(block.split()) for block in text.split("\n\n") if block.strip())
    return Article(url, "The Employment Situation - " + release.headline, "\n\n".join(parts),
                   payload, "text/html", author=BLS, source_label=BLS,
                   published_at=release.date + "T08:30:00-04:00", publication_source="release embargo",
                   links=[release.publisher_url, release.pdf])


def verify(store, manifest):
    require(manifest.get("schema") == 1 and
            [s["key"] for s in manifest["sources"]] == list(QUOTES), "Incorrect manifest")
    require(store.timeline()["total"] == 3, "Expected exactly three Reader items")
    with article_application(store) as app:
        repo = app.slice.documents
        require(repo.count_documents() == 3 and len(app.journal.versions) == 3,
                "Expected three distinct public documents and versions")
        for item in manifest["sources"]:
            key, vid, did = item["key"], item["versionId"], item["documentId"]
            reader = store.reader(item["eventId"])
            url = AGENT if key == "agent" else RELEASES[key].archive + "/fulltext"
            require(reader["bodyStatus"] == "available" and reader["versionId"] == vid
                    and reader["documentId"] == did and reader["title"] == item["title"]
                    and reader["sourceUrl"] == canonicalize_url(url), f"{key}: Reader mismatch")
            quote = QUOTES[key]
            version = app.get_document_version(vid)
            require(quote == item["quote"] and quote in version["body"]
                    and version["contentHash"] == reader["contentHash"]
                    and reader["body"].count(quote) == 1, f"{key}: source/quote mismatch")
            if key != "agent":
                pdf = (store.root / "originals" / (key + ".pdf")).read_bytes()
                require(sha256(pdf).hexdigest() == RELEASES[key].pdf_hash, f"{key}: original PDF changed")
                require(reader["body"].count("## Page ") == RELEASES[key].pages
                        and "Table B-9." in reader["body"], f"{key}: missing release pages")
            matches = [e for e in app.journal.records("evidence")
                       if e["source"]["versionId"] == vid and e["quote"] == quote]
            require(len(matches) == 1, f"{key}: missing version-bound evidence")
            evidence = app.get_evidence(matches[0]["id"])
            trace = app.resolve_source(evidence["provenance"]["/"][0])
            rep = repo.latest_clean_representation(did, version_id=vid)
            require(trace["representationId"] == rep.id and trace["representationHash"] == reader["bodyHash"]
                    and reader["body"][trace["startOffset"]:trace["endOffset"]] == quote,
                    f"{key}: quote does not resolve to the saved passage")
            print(f"{key}: {len(reader['body']):,} characters; {vid}; exact quote at {trace['startOffset']}")


def build(stage, get):
    originals = stage / "originals"
    originals.mkdir()
    articles = {"agent": agent_article(get(AGENT, "text/html"))}
    for key, release in RELEASES.items():
        pdf = get(release.pdf, "application/pdf")
        articles[key] = release_article(key, get(release.archive + "/fulltext", "text/html"), pdf)
        (originals / (key + ".pdf")).write_bytes(pdf)
    store = WorkbenchStore(stage)
    sources = []
    for key, article in articles.items():
        saved = store.save_article(article, source={"id": None, "name": article.source_label}, origin="archive")
        item = store.reader(saved["id"])
        WorkspaceResearch(store).quote_evidence(item["versionId"], QUOTES[key])
        sources.append({"key": key, "eventId": saved["id"], "documentId": item["documentId"],
                        "versionId": item["versionId"], "title": item["title"], "quote": QUOTES[key]})
    store.set_state(sources[0]["eventId"], {"selected": True})
    manifest = {"schema": 1, "sources": sources}
    verify(store, manifest)
    (stage / MARKER).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true", help="verify existing demo; never fetch")
    mode.add_argument("--from-captures", action="store_true", help="use only the known demo/incoming captures")
    args = parser.parse_args()
    os.umask(0o077)
    require(not any(p.is_symlink() for p in (*reversed(ROOT.parents), ROOT)),
            "Refusing a redirected demo root")
    for path in ROOT.rglob("*"):
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
                "Refusing linked or special demo files")
    marker = ROOT / MARKER
    if args.verify or marker.exists():
        require(marker.is_file() and (ROOT / "data/runtime.sqlite").is_file(), "No prepared demo")
        verify(WorkbenchStore(ROOT), json.loads(marker.read_text(encoding="utf-8")))
    else:
        ROOT.mkdir(parents=True, exist_ok=True)
        require(not any((ROOT / name).exists() for name in ("data", "originals")),
                "Unmarked data already exists; refusing to overwrite it")
        with TemporaryDirectory(dir=ROOT, prefix=".prepare-") as tmp:
            stage = Path(tmp)
            build(stage, captured if args.from_captures else download)
            for name in ("originals", "data", MARKER):
                (stage / name).rename(ROOT / name)
    print(marker)


if __name__ == "__main__":
    main()
