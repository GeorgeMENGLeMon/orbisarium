from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from html.parser import HTMLParser


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in {"script", "style", "noscript", "template"}:
            self.skip_depth += 1
        elif tag.lower() in {"p", "div", "br", "li", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript", "template"}:
            self.skip_depth = max(0, self.skip_depth - 1)
        elif tag.lower() in {"p", "div", "li", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth == 0:
            self.parts.append(data)


def semantic_text(payload: bytes, content_type: str) -> str:
    text = payload.decode("utf-8", errors="replace")
    if "html" in content_type.lower():
        parser = _TextExtractor()
        parser.feed(text)
        text = "".join(parser.parts)
    return "\n".join(
        line.strip()
        for line in re.sub(r"[ \t]+", " ", text).splitlines()
        if line.strip()
    )


@dataclass(frozen=True)
class CapturedPage:
    source_url: str
    title: str
    payload: bytes
    content_type: str
    privacy_scope: str
    rights_basis: str
    capture_method: str
    author: str | None
    publisher: str | None
    captured_at: str
    raw: dict

    @classmethod
    def from_text(
        cls,
        *,
        source_url: str,
        title: str,
        text: str,
        content_type: str,
        privacy_scope: str,
        rights_basis: str,
        capture_method: str,
        author: str | None,
        publisher: str | None,
        captured_at: str,
        raw: dict | None = None,
    ) -> "CapturedPage":
        return cls(
            source_url=source_url,
            title=title,
            payload=text.encode("utf-8"),
            content_type=content_type,
            privacy_scope=privacy_scope,
            rights_basis=rights_basis,
            capture_method=capture_method,
            author=author,
            publisher=publisher,
            captured_at=captured_at,
            raw=dict(raw or {}),
        )

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.payload).hexdigest()

    @property
    def semantic_sha256(self) -> str:
        text = semantic_text(self.payload, self.content_type)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DocumentVersion:
    id: str
    document_id: str
    version_number: int
    content_sha256: str
    semantic_sha256: str
    object_path: str
    content_type: str
    byte_count: int
    capture_method: str
    captured_at: str
    privacy_scope: str
    rights_basis: str
    source_url: str
    title: str | None
    author: str | None
    publisher: str | None
    raw: dict

    @property
    def version_id(self) -> str:
        return self.id

    @property
    def sha256(self) -> str:
        return self.content_sha256


@dataclass(frozen=True)
class CleanRepresentation:
    id: str
    document_id: str
    original_version_id: str
    representation_type: str
    cleaner_version: str
    representation_sha256: str
    object_path: str
    created_at: str
    raw: dict


@dataclass(frozen=True)
class PassageAnchor:
    id: str
    document_id: str
    version_id: str
    representation_id: str | None
    anchor_key: str
    block_index: int
    block_type: str
    start_offset: int
    end_offset: int
    text_sha256: str
    preview_text: str
    created_at: str
    raw: dict


@dataclass(frozen=True)
class DocumentDiff:
    old_version_id: str
    new_version_id: str
    added_text: str
    removed_text: str
    unchanged: bool


@dataclass(frozen=True)
class ReaderDocument:
    document_id: str
    version_id: str
    version_number: int
    source_url: str
    title: str | None
    author: str | None
    publisher: str | None
    privacy_scope: str
    rights_basis: str
    clean_markdown: str | None
    raw_content: str | None
    content_sha256: str
    captured_at: str
