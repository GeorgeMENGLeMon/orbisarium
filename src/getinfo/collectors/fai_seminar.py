from __future__ import annotations

from dataclasses import dataclass
import hashlib
from html.parser import HTMLParser
import re
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit


@dataclass(frozen=True)
class FaiSeminarTalk:
    season: str
    date_label: str
    published_at: str
    speaker: str
    institution: str
    title: str
    speaker_url: str
    talk_info_url: str
    paper_urls: tuple[str, ...]
    video_url: str
    listing_url: str
    canonical_url: str

    def to_source_item(self) -> dict[str, object]:
        links = [
            url
            for url in (
                self.speaker_url,
                self.talk_info_url,
                *self.paper_urls,
                self.video_url,
            )
            if url
        ]
        summary = (
            f"FAI Seminar {self.season} talk by {self.speaker}"
            f" ({self.institution or 'institution not listed'}): {self.title}. "
            f"Official listing: {self.listing_url}. Related public artifacts: "
            + (", ".join(links) if links else "none listed")
        )
        metadata = {
            "season": self.season,
            "date_label": self.date_label,
            "speaker_name": self.speaker,
            "speaker_institution": self.institution,
            "speaker_profile_url": self.speaker_url,
            "talk_title": self.title,
            "talk_info_url": self.talk_info_url,
            "paper_urls": list(self.paper_urls),
            "video_url": self.video_url,
            "official_listing_url": self.listing_url,
        }
        return {
            "title": f"FAI Seminar — {self.speaker}: {self.title}",
            "url": self.canonical_url,
            "summary": summary,
            "published_at": self.published_at,
            "author": self.speaker,
            "raw": {"fai_talk": metadata, "excerpt": summary},
            "image_path": None,
            "html_path": None,
            "fetch_method": "fai_seminar_table",
            "status_code": 200,
            "error": None,
            "entry_kind": "individual_entry",
        }


@dataclass
class _Cell:
    text_parts: list[str]
    links: list[tuple[str, str]]


class _FaiTableParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.season = ""
        self.rows: list[tuple[str, list[_Cell]]] = []
        self._row_stack: list[list[_Cell]] = []
        self._cell_stack: list[_Cell] = []
        self._link_stack: list[dict[str, object]] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = {str(key): str(value or "") for key, value in attrs}
        if tag == "tr":
            self._row_stack.append([])
        elif tag in {"td", "th"} and self._row_stack:
            cell = _Cell(text_parts=[], links=[])
            self._row_stack[-1].append(cell)
            self._cell_stack.append(cell)
        elif tag == "a":
            self._link_stack.append(
                {"href": urljoin(self.base_url, attributes.get("href", "")), "text": []}
            )
        elif tag == "br" and self._cell_stack:
            self._cell_stack[-1].text_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._link_stack:
            link = self._link_stack.pop()
            href = str(link.get("href") or "").strip()
            label = _clean_text(" ".join(str(part) for part in link.get("text", [])))
            if self._cell_stack and href and urlsplit(href).scheme in {"http", "https"}:
                self._cell_stack[-1].links.append((label, href))
        elif tag in {"td", "th"} and self._cell_stack:
            self._cell_stack.pop()
        elif tag == "tr" and self._row_stack:
            self.rows.append((self.season, self._row_stack.pop()))

    def handle_data(self, data: str) -> None:
        season = re.search(r"\b(20\d{2}\s+R\d+)\b", data)
        if season:
            self.season = _clean_text(season.group(1))
        if self._cell_stack:
            self._cell_stack[-1].text_parts.append(data)
        if self._link_stack:
            self._link_stack[-1]["text"].append(data)


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _published_at(season: str, date_label: str) -> str:
    year_match = re.search(r"\b(20\d{2})\b", season)
    date_match = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", date_label)
    if not year_match or not date_match:
        return ""
    year = int(year_match.group(1))
    month = int(date_match.group(1))
    day = int(date_match.group(2))
    round_match = re.search(r"R(\d+)", season, flags=re.I)
    if round_match and int(round_match.group(1)) >= 3 and month <= 2:
        year += 1
    try:
        return f"{year:04d}-{month:02d}-{day:02d}T00:00:00Z"
    except ValueError:
        return ""


def _event_url(listing_url: str, *identity_parts: str) -> str:
    digest = hashlib.sha256("\0".join(identity_parts).encode("utf-8")).hexdigest()[:20]
    parsed = urlsplit(listing_url)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode({"talk": digest}), "")
    )


def parse_fai_seminar_talks(html: str, listing_url: str) -> list[FaiSeminarTalk]:
    parser = _FaiTableParser(listing_url)
    parser.feed(html)
    talks: list[FaiSeminarTalk] = []
    for season, cells in parser.rows:
        if len(cells) < 3:
            continue
        texts = [_clean_text("".join(cell.text_parts)) for cell in cells]
        if texts[0].casefold() == "time" or not texts[2]:
            continue
        speaker_links = cells[1].links
        if not speaker_links:
            continue
        speaker = speaker_links[0][0] or texts[1].split("(", 1)[0].strip()
        if not speaker or "break" in speaker.casefold():
            continue
        institution_match = re.search(r"\(([^)]+)\)", texts[1])
        institution = _clean_text(institution_match.group(1)) if institution_match else ""
        talk_info_url = cells[3].links[0][1] if len(cells) > 3 and cells[3].links else ""
        paper_urls = tuple(link for _label, link in cells[4].links) if len(cells) > 4 else ()
        video_url = cells[5].links[0][1] if len(cells) > 5 and cells[5].links else ""
        title = texts[2]
        talks.append(
            FaiSeminarTalk(
                season=season,
                date_label=texts[0],
                published_at=_published_at(season, texts[0]),
                speaker=speaker,
                institution=institution,
                title=title,
                speaker_url=speaker_links[0][1],
                talk_info_url=talk_info_url,
                paper_urls=paper_urls,
                video_url=video_url,
                listing_url=listing_url,
                canonical_url=_event_url(listing_url, season, texts[0], speaker, title),
            )
        )
    return talks


def collect_fai_seminar_items(html: str, listing_url: str) -> list[dict[str, object]]:
    return [talk.to_source_item() for talk in parse_fai_seminar_talks(html, listing_url)]
