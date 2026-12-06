from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from getinfo.source_documents.reader import PrivateDocumentReader, RawAccessGrant
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.source_documents.versioning import CapturedPage
from getinfo.storage.sqlite_capsule import init_sqlite


def _repository(tmp_path: Path) -> tuple[sqlite3.Connection, SourceDocumentRepository]:
    database = init_sqlite(tmp_path / "documents.sqlite")
    connection = sqlite3.connect(database)
    return connection, SourceDocumentRepository(
        connection,
        object_root=tmp_path / "objects",
        dialect="sqlite",
    )


def _capture(text: str, *, captured_at: str) -> CapturedPage:
    return CapturedPage.from_text(
        source_url="https://example.org/research/article",
        title="A Research Article",
        text=text,
        content_type="text/html",
        privacy_scope="private",
        rights_basis="private_research_copy",
        capture_method="authorized_browser_capture",
        author="Researcher",
        publisher="Example Lab",
        captured_at=captured_at,
    )


def _raw_grant(*rights_bases: str) -> RawAccessGrant:
    return RawAccessGrant(
        principal="local_private_reader",
        purpose="private_research",
        allowed_privacy_scopes=frozenset({"private", "private_personalized", "public"}),
        allowed_rights_bases=frozenset(rights_bases),
    )


def test_cleaning_never_overwrites_original(tmp_path: Path) -> None:
    connection, repository = _repository(tmp_path)
    try:
        captured_page = _capture(
            "<h1>Original</h1><p>old method</p>",
            captured_at="2026-07-10T00:00:00+00:00",
        )
        first = repository.store_capture(captured_page)
        clean = repository.store_clean_representation(
            document_id=first.document_id,
            original_version_id=first.id,
            cleaner_version="private-source-cleaner-v3",
            markdown="# Clean title\n\nReadable content",
        )

        assert repository.get_original(first.version_id).sha256 == captured_page.sha256
        assert clean.original_version_id == first.version_id
        assert repository.read_original_bytes(first.version_id) == captured_page.payload
    finally:
        connection.close()


def test_changed_page_creates_version_and_semantic_diff(tmp_path: Path) -> None:
    connection, repository = _repository(tmp_path)
    try:
        v1 = repository.store_capture(
            _capture("old method", captured_at="2026-07-10T00:00:00+00:00")
        )
        v2 = repository.store_capture(
            _capture(
                "new method and benchmark",
                captured_at="2026-07-11T00:00:00+00:00",
            )
        )

        semantic_diff = repository.diff(v1.id, v2.id)

        assert v2.version_number == v1.version_number + 1
        assert "benchmark" in semantic_diff.added_text
        assert "old" in semantic_diff.removed_text
    finally:
        connection.close()


def test_private_reader_sanitizes_html_and_requires_raw_authorization(
    tmp_path: Path,
) -> None:
    connection, repository = _repository(tmp_path)
    try:
        version = repository.store_capture(
            _capture(
                '<h1>Safe</h1><script>stealCookie()</script><p onclick="run()">Body</p>',
                captured_at="2026-07-10T00:00:00+00:00",
            )
        )
        repository.store_clean_representation(
            document_id=version.document_id,
            original_version_id=version.id,
            cleaner_version="cleaner-v3",
            markdown="# Safe\n\nBody",
        )
        reader = PrivateDocumentReader(repository)

        default_view = reader.read(version.document_id)
        raw_view = reader.read(
            version.document_id,
            include_raw=True,
            raw_access_grant=_raw_grant("private_research_copy"),
        )

        assert default_view.raw_content is None
        assert "<script" not in (raw_view.raw_content or "").lower()
        assert "onclick" not in (raw_view.raw_content or "").lower()
        assert raw_view.source_url == "https://example.org/research/article"
        assert raw_view.version_number == 1
    finally:
        connection.close()


def test_reader_never_pairs_stale_clean_text_with_new_original_metadata(
    tmp_path: Path,
) -> None:
    connection, repository = _repository(tmp_path)
    try:
        first = repository.store_capture(
            _capture("version one", captured_at="2026-07-10T00:00:00+00:00")
        )
        repository.store_clean_representation(
            document_id=first.document_id,
            original_version_id=first.id,
            cleaner_version="cleaner-v3",
            markdown="# Version one clean",
        )
        second = repository.store_capture(
            _capture("version two", captured_at="2026-07-11T00:00:00+00:00")
        )

        document = PrivateDocumentReader(repository).read(second.document_id)

        assert document.version_id == second.id
        assert document.version_number == 2
        assert document.clean_markdown is None
    finally:
        connection.close()


def test_reader_sanitizes_executable_content_in_clean_markdown(tmp_path: Path) -> None:
    connection, repository = _repository(tmp_path)
    try:
        version = repository.store_capture(
            _capture("safe", captured_at="2026-07-10T00:00:00+00:00")
        )
        repository.store_clean_representation(
            document_id=version.document_id,
            original_version_id=version.id,
            cleaner_version="cleaner-v3",
            markdown=(
                "# Clean\n\n<script>steal()</script>"
                '<iframe srcdoc="<script>nested()</script>">'
                '<meta http-equiv="refresh" content="0;url=javascript:run()">'
                '<a href="javascript:run()" onclick="run()">link</a>'
            ),
        )

        document = PrivateDocumentReader(repository).read(version.document_id)

        assert "<script" not in (document.clean_markdown or "").lower()
        assert "javascript:" not in (document.clean_markdown or "").lower()
        assert "onclick" not in (document.clean_markdown or "").lower()
        assert "<iframe" not in (document.clean_markdown or "").lower()
        assert "<meta" not in (document.clean_markdown or "").lower()
    finally:
        connection.close()


def test_historical_version_keeps_capture_time_metadata(tmp_path: Path) -> None:
    connection, repository = _repository(tmp_path)
    try:
        first_capture = CapturedPage.from_text(
            source_url="https://example.org/research/article",
            title="Original title",
            text="version one",
            content_type="text/html",
            privacy_scope="private",
            rights_basis="private_research_copy",
            capture_method="authorized_browser_capture",
            author="Original author",
            publisher="Original publisher",
            captured_at="2026-07-10T00:00:00+00:00",
        )
        first = repository.store_capture(first_capture)
        repository.store_capture(
            CapturedPage.from_text(
                source_url="https://example.org/research/article",
                title="Updated title",
                text="version two",
                content_type="text/html",
                privacy_scope="private",
                rights_basis="private_research_copy",
                capture_method="authorized_browser_capture",
                author="Updated author",
                publisher="Updated publisher",
                captured_at="2026-07-11T00:00:00+00:00",
            )
        )

        historical = repository.get_original(first.id)

        assert historical.title == "Original title"
        assert historical.author == "Original author"
        assert historical.publisher == "Original publisher"
    finally:
        connection.close()


def test_reader_denies_raw_payload_when_rights_basis_is_metadata_only(
    tmp_path: Path,
) -> None:
    connection, repository = _repository(tmp_path)
    try:
        version = repository.store_capture(
            CapturedPage.from_text(
                source_url="https://example.org/metadata-only",
                title="Metadata only",
                text="body must not be served",
                content_type="text/html",
                privacy_scope="public",
                rights_basis="metadata_only",
                capture_method="search_result",
                author=None,
                publisher=None,
                captured_at="2026-07-10T00:00:00+00:00",
            )
        )

        reader = PrivateDocumentReader(repository)

        with pytest.raises(PermissionError, match="rights basis"):
            reader.read(
                version.document_id,
                include_raw=True,
                raw_access_grant=_raw_grant("private_research_copy"),
            )
    finally:
        connection.close()


def test_clean_markdown_generates_stable_passage_anchors(tmp_path: Path) -> None:
    connection, repository = _repository(tmp_path)
    try:
        version = repository.store_capture(
            _capture(
                "Original article",
                captured_at="2026-07-10T00:00:00+00:00",
            )
        )
        representation = repository.store_clean_representation(
            document_id=version.document_id,
            original_version_id=version.id,
            cleaner_version="cleaner-v3",
            markdown=(
                "# World Models\n\n"
                "Intervention consistency is a controllability signal.\n\n"
                "```python\nscore = evaluate(policy)\n```"
            ),
        )

        first = repository.list_anchors(version.id)
        repeated = repository.store_clean_representation(
            document_id=version.document_id,
            original_version_id=version.id,
            cleaner_version="cleaner-v3",
            markdown=(
                "# World Models\n\n"
                "Intervention consistency is a controllability signal.\n\n"
                "```python\nscore = evaluate(policy)\n```"
            ),
        )
        second = repository.list_anchors(version.id)

        assert repeated.id == representation.id
        assert [anchor.anchor_key for anchor in first] == [
            anchor.anchor_key for anchor in second
        ]
        assert {anchor.block_type for anchor in first} == {
            "heading",
            "paragraph",
            "code",
        }
        assert all(len(anchor.text_sha256) == 64 for anchor in first)
        assert any("controllability" in anchor.preview_text for anchor in first)
    finally:
        connection.close()


def test_clean_representation_binds_to_explicit_original_during_new_capture(
    tmp_path: Path,
) -> None:
    connection, repository = _repository(tmp_path)
    try:
        first = repository.store_capture(
            _capture("version one", captured_at="2026-07-10T00:00:00+00:00")
        )
        second = repository.store_capture(
            _capture("version two", captured_at="2026-07-11T00:00:00+00:00")
        )

        representation = repository.store_clean_representation(
            document_id=first.document_id,
            original_version_id=first.id,
            cleaner_version="cleaner-v3",
            markdown="# Version one clean",
        )

        assert representation.original_version_id == first.id
        assert representation.original_version_id != second.id
        assert repository.latest_clean_representation(
            first.document_id,
            version_id=second.id,
        ) is None
    finally:
        connection.close()
