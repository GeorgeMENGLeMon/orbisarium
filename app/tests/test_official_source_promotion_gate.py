from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from getinfo.collectors import official_sources
from getinfo.collectors.common import ensure_runtime_source
from getinfo.collectors.official_pipeline import collect_official_plan_events
from getinfo.storage.sqlite_capsule import init_sqlite


SOURCE_ID = "src_official_gate_probe"
SOURCE_URL = "https://research.example/official-update"


def _connection(tmp_path: Path) -> sqlite3.Connection:
    db_path = tmp_path / "official-gate.sqlite"
    init_sqlite(db_path)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    ensure_runtime_source(
        connection,
        source_id=SOURCE_ID,
        name="Official gate probe",
        source_type="research_page",
        platform="web",
        collector="official_sources",
        status="probation",
        tier=1,
        raw={"url": SOURCE_URL},
    )
    return connection


def _plan_path(
    tmp_path: Path,
    *,
    history_urls: tuple[str, ...] = (),
) -> Path:
    path = tmp_path / "official-plan.json"
    path.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "official_gate_probe",
                        "source_id": SOURCE_ID,
                        "url": SOURCE_URL,
                        "section": "research_labs",
                        "type": "analysis_card",
                        "topic_ids": ["topic_agent_systems"],
                        "org_ids": [],
                        "history_urls": list(history_urls),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def _page(**overrides: object) -> dict[str, object]:
    page: dict[str, object] = {
        "requested_url": SOURCE_URL,
        "url": SOURCE_URL,
        "title": "Official research update",
        "summary": "A grounded official research update.",
        "excerpt": "A grounded official research update with methods and results.",
        "body_text": (
            "The official team describes its research method, controlled evaluation, "
            "measured result, and limitations in enough detail for source review."
        ),
        "body_text_is_full": False,
        "body_text_completeness": "partial",
        "published_at": "2026-08-25T00:00:00Z",
        "image_path": None,
        "html_path": None,
        "fetch_method": "fixture_http",
        "status_code": 200,
        "error": None,
    }
    page.update(overrides)
    return page


@pytest.mark.parametrize(
    ("page", "expected_reason"),
    [
        (
            _page(
                title="Just a moment...",
                summary="Checking your browser before accessing research.example.",
                excerpt="Verify you are human and enable JavaScript and cookies to continue.",
                body_text="Verify you are human and enable JavaScript and cookies to continue.",
            ),
            "soft_blocked_page",
        ),
        (
            _page(
                status_code=403,
                title="Forbidden",
                summary="The request was denied.",
                excerpt="The request was denied.",
                body_text="The request was denied.",
            ),
            "failed_http_status",
        ),
        (
            _page(
                status_code=0,
                error="TimeoutError: timed out",
                title="Official Update",
                summary="Official Update",
                excerpt="",
                body_text="",
            ),
            "failed_fetch",
        ),
        (
            _page(
                status_code=0,
                error=None,
                title="Official Update",
                summary="Transport returned no HTTP status.",
                excerpt="Transport returned no HTTP status.",
                body_text="Transport returned no HTTP status.",
            ),
            "failed_fetch",
        ),
        (
            _page(
                title="Research Portal",
                summary="You need to enable JavaScript to run this app.",
                excerpt="You need to enable JavaScript to run this app.",
                body_text="You need to enable JavaScript to run this app.",
            ),
            "client_shell_page",
        ),
        (
            _page(
                title="Sign in",
                summary="Sign in to continue to the research portal.",
                excerpt="Sign in to continue with your account.",
                body_text="Sign in to continue with your account. Forgot password?",
            ),
            "login_wall_page",
        ),
        (
            _page(
                summary="The response ended before the official article completed.",
                excerpt="The response ended before the official article completed.",
                body_text="The response ended before the official article completed.",
                capture_complete=False,
            ),
            "truncated_page",
        ),
    ],
    ids=(
        "http-200-soft-block",
        "non-2xx",
        "fetch-error",
        "zero-status-without-error-text",
        "client-shell",
        "login-wall",
        "obvious-truncation",
    ),
)
def test_rejected_fetches_never_create_promotable_official_events(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    page: dict[str, object],
    expected_reason: str,
) -> None:
    plan_path = _plan_path(tmp_path)
    monkeypatch.setattr(official_sources, "collect_page", lambda *_args, **_kwargs: dict(page))

    collected = official_sources.collect_official_plan(
        plan_path,
        artifact_root=tmp_path / "direct-collection",
    )
    with _connection(tmp_path) as connection:
        result = collect_official_plan_events(
            connection,
            artifact_dir=tmp_path / "pipeline",
            plan_path=plan_path,
        )
        raw_count = connection.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0]
        normalized_count = connection.execute(
            "SELECT COUNT(*) FROM normalized_events"
        ).fetchone()[0]

    assert collected["items"] == []
    assert collected["health"]["blocked_count"] == 1
    assert collected["health"]["accepted_count"] == 0
    assert collected["blocked_items"][0]["reasons"] == [expected_reason]
    persisted_diagnostics = json.loads(
        (tmp_path / "direct-collection" / "collector-health.json").read_text(
            encoding="utf-8"
        )
    )
    assert persisted_diagnostics["health"] == collected["health"]
    assert persisted_diagnostics["blocked_items"] == collected["blocked_items"]
    assert result["event_count"] == 0
    assert raw_count == 0
    assert normalized_count == 0


def test_collect_page_does_not_infer_full_body_from_small_html_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html_path = tmp_path / "small-page.html"
    html_path.write_text(
        """
        <html><body>
          <div>Official Research</div>
          <p>This small page contains readable text but no semantic article boundary or
          independent completeness signal, so byte size alone cannot prove full text.</p>
        </body></html>
        """,
        encoding="utf-8",
    )
    metadata = SimpleNamespace(
        url=SOURCE_URL,
        final_url=SOURCE_URL,
        status_code=200,
        content_type="text/html; charset=utf-8",
        html_path=str(html_path),
        title="Official Research",
        description=None,
        image_url=None,
        fetch_method="fixture_http",
        error=None,
    )
    monkeypatch.setattr(
        official_sources,
        "fetch_page_metadata",
        lambda *_args, **_kwargs: metadata,
    )

    page = official_sources.collect_page(
        SOURCE_URL,
        html_dir=tmp_path / "html",
        asset_dir=tmp_path / "assets",
        stem="small-page",
    )

    assert html_path.stat().st_size < 5_000_000
    assert page["body_text"]
    assert page["body_text_is_full"] is False
    assert page["body_text_completeness"] == "partial"


def test_collect_page_flags_obviously_truncated_html_capture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html_path = tmp_path / "truncated-page.html"
    html_path.write_text(
        """
        <html><body><main>
          <h1>Official evaluation</h1>
          <p>The response begins a research result but ends before its semantic
          container and document are closed, which is not a complete capture.
        """,
        encoding="utf-8",
    )
    metadata = SimpleNamespace(
        url=SOURCE_URL,
        final_url=SOURCE_URL,
        status_code=200,
        content_type="text/html; charset=utf-8",
        html_path=str(html_path),
        title="Official evaluation",
        description=None,
        image_url=None,
        fetch_method="fixture_http",
        error=None,
    )
    monkeypatch.setattr(
        official_sources,
        "fetch_page_metadata",
        lambda *_args, **_kwargs: metadata,
    )

    page = official_sources.collect_page(
        SOURCE_URL,
        html_dir=tmp_path / "html",
        asset_dir=tmp_path / "assets",
        stem="truncated-page",
    )

    assert page["capture_complete"] is False
    assert page["body_text_is_full"] is False
    assert page["fetch_validation"]["status"] == "reject"
    assert page["fetch_validation"]["reasons"] == ["truncated_page"]


def test_collect_plan_preserves_exception_as_blocked_health_diagnostic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan_path = _plan_path(tmp_path)

    def raise_fetch_error(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise TimeoutError("official source timed out")

    monkeypatch.setattr(official_sources, "collect_page", raise_fetch_error)

    collected = official_sources.collect_official_plan(
        plan_path,
        artifact_root=tmp_path / "collection",
    )

    assert collected["items"] == []
    assert collected["health"] == {
        "status": "blocked",
        "attempted_count": 1,
        "accepted_count": 0,
        "blocked_count": 1,
        "history_attempted_count": 0,
        "history_accepted_count": 0,
        "history_blocked_count": 0,
    }
    diagnostic = collected["blocked_items"][0]
    assert diagnostic["reasons"] == ["fetch_exception"]
    assert diagnostic["error_type"] == "TimeoutError"
    assert "official source timed out" in diagnostic["error"]


def test_blocked_history_page_cannot_pollute_an_accepted_official_event(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history_url = "https://research.example/archive"
    plan_path = _plan_path(tmp_path, history_urls=(history_url,))

    def collect_fixture(url: str, **_kwargs: object) -> dict[str, object]:
        if url == history_url:
            return _page(
                requested_url=history_url,
                url=history_url,
                title="Just a moment...",
                summary="Checking your browser before accessing research.example.",
                excerpt="Verify you are human and enable JavaScript and cookies to continue.",
                body_text="Verify you are human and enable JavaScript and cookies to continue.",
            )
        return _page()

    monkeypatch.setattr(official_sources, "collect_page", collect_fixture)

    collected = official_sources.collect_official_plan(
        plan_path,
        artifact_root=tmp_path / "direct-collection",
    )
    with _connection(tmp_path) as connection:
        result = collect_official_plan_events(
            connection,
            artifact_dir=tmp_path / "pipeline",
            plan_path=plan_path,
        )
        normalized = json.loads(
            connection.execute("SELECT normalized_json FROM normalized_events").fetchone()[0]
        )

    assert len(collected["items"]) == 1
    assert collected["items"][0]["history"] == []
    assert collected["blocked_history_items"][0]["reasons"] == ["soft_blocked_page"]
    assert collected["health"]["status"] == "partial"
    assert collected["health"]["history_blocked_count"] == 1
    assert result["event_count"] == 1
    assert normalized["history"] == []
