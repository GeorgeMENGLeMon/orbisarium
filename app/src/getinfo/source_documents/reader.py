from __future__ import annotations

import html
import re
from dataclasses import dataclass

from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import ReaderDocument


_DANGEROUS_BLOCKS = re.compile(
    r"<(script|style|iframe|object|embed|form)\b[^>]*>.*?</\1\s*>",
    flags=re.IGNORECASE | re.DOTALL,
)
_DANGEROUS_TAGS = re.compile(
    r"</?(?:script|style|iframe|object|embed|form|meta|link|base)\b[^>]*>",
    flags=re.IGNORECASE,
)
_EVENT_HANDLER = re.compile(
    r"\s+on[a-z]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+)",
    flags=re.IGNORECASE,
)
_JAVASCRIPT_URL = re.compile(r"javascript\s*:", flags=re.IGNORECASE)


@dataclass(frozen=True)
class RawAccessGrant:
    principal: str
    purpose: str
    allowed_privacy_scopes: frozenset[str]
    allowed_rights_bases: frozenset[str]

    def __post_init__(self) -> None:
        if not self.principal.strip() or not self.purpose.strip():
            raise ValueError("raw access grant requires principal and purpose")
        if not self.allowed_privacy_scopes or not self.allowed_rights_bases:
            raise ValueError("raw access grant requires scope and rights constraints")


def _safe_raw_text(raw: bytes, content_type: str) -> str:
    text = raw.decode("utf-8", errors="replace")
    if "html" not in content_type.lower():
        return text
    text = _DANGEROUS_BLOCKS.sub("", text)
    text = _DANGEROUS_TAGS.sub("", text)
    text = _EVENT_HANDLER.sub("", text)
    text = _JAVASCRIPT_URL.sub("blocked:", text)
    return html.escape(text)


def _safe_markdown_text(markdown: str) -> str:
    markdown = _DANGEROUS_BLOCKS.sub("", markdown)
    markdown = _DANGEROUS_TAGS.sub("", markdown)
    markdown = _EVENT_HANDLER.sub("", markdown)
    return _JAVASCRIPT_URL.sub("blocked:", markdown)


class PrivateDocumentReader:
    def __init__(self, repository: SourceDocumentRepository) -> None:
        self.repository = repository

    def read(
        self,
        document_id: str,
        *,
        include_raw: bool = False,
        raw_access_grant: RawAccessGrant | None = None,
    ) -> ReaderDocument:
        version = self.repository.latest_version(document_id)
        representation = self.repository.latest_clean_representation(
            document_id,
            version_id=version.id,
        )
        clean_markdown = (
            _safe_markdown_text(
                self.repository.read_representation(representation.id)
            )
            if representation is not None
            else None
        )
        raw_content = None
        if include_raw:
            if raw_access_grant is None:
                raise PermissionError("raw document access requires an access grant")
            if version.privacy_scope not in raw_access_grant.allowed_privacy_scopes:
                raise PermissionError(
                    "raw document privacy scope is not allowed by the access grant"
                )
            if version.rights_basis not in raw_access_grant.allowed_rights_bases:
                raise PermissionError(
                    "raw document access is not allowed by the stored rights basis"
                )
            raw_content = _safe_raw_text(
                self.repository.read_original_bytes(version.id),
                version.content_type,
            )
        return ReaderDocument(
            document_id=version.document_id,
            version_id=version.id,
            version_number=version.version_number,
            source_url=version.source_url,
            title=version.title,
            author=version.author,
            publisher=version.publisher,
            privacy_scope=version.privacy_scope,
            rights_basis=version.rights_basis,
            clean_markdown=clean_markdown,
            raw_content=raw_content,
            content_sha256=version.content_sha256,
            captured_at=version.captured_at,
        )
