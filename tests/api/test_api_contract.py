from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from getinfo.api.app import create_app
from getinfo.api.dependencies import BackendResult, ResourceNotFound


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.resources: dict[str, list[dict[str, Any]]] = {
            "sources": [
                {"id": f"source-{index:03d}", "status": "active", "source_type": "official"}
                for index in range(1, 8)
            ],
            "profiles_people": [{"id": "person-1", "display_name": "Researcher"}],
            "profiles_organizations": [],
            "dossiers": [{"id": "dossier-1", "title": "Frontier dossier"}],
            "research_runs": [{"id": "run-1", "status": "running"}],
            "graph": [{"id": "edge-1", "edge_type": "authored"}],
            "paper_atlas": [{"id": "atlas-1", "version": 3}],
            "multimodal_review": [{"id": "review-1", "status": "accepted"}],
            "experiments": [{"id": "experiment-1", "status": "completed"}],
            "foresight": [{"id": "forecast-1", "status": "open"}],
            "outputs": [{"id": "output-1", "format": "html"}],
            "agents": [{"id": "agent-1", "status": "healthy"}],
            "operations": [{"id": "service-1", "status": "active"}],
        }
        self.details: dict[tuple[str, str], dict[str, Any]] = {
            (
                "dossiers",
                "dossier-1",
            ): {
                "summary": {"id": "dossier-1"},
                "evidence": {"status": "ok", "items": []},
                "timeline": {"status": "ok", "items": []},
                "graph": {"status": "degraded", "items": [], "issues": ["not indexed"]},
                "paper_atlas": {"status": "degraded", "data": None},
                "questions": {"status": "ok", "items": []},
                "hypotheses": {"status": "ok", "items": []},
                "experiments": {"status": "degraded", "items": []},
                "forecasts": {"status": "ok", "items": []},
                "review_history": {"status": "degraded", "items": []},
                "outputs": {"status": "degraded", "items": []},
                "actions": {"status": "ok", "items": []},
            },
            (
                "source_documents",
                "document-1",
            ): {
                "id": "document-1",
                "clean_content": "# Original",
                "source_url": "https://example.test/research",
                "author": "Researcher",
                "captured_at": "2026-07-26T00:00:00Z",
                "content_hash": "a" * 64,
                "capture_method": "official_html",
                "access_scope": "public",
                "versions": [
                    {
                        "version_id": "version-1",
                        "version_number": 1,
                        "content_hash": "a" * 64,
                        "captured_at": "2026-07-26T00:00:00Z",
                    }
                ],
                "provenance": {
                    "rights_basis": "public_reference",
                    "capture_method": "official_html",
                },
            },
            (
                "profiles_people",
                "person-1",
            ): {
                "identity": {"id": "person-1", "verified": True},
                "channels": [
                    {
                        "type": "official_homepage",
                        "url": "https://example.test",
                        "verification_status": "verified",
                    }
                ],
                "affiliation_timeline": [],
                "research_topics": ["world models"],
                "works": [],
                "graph": {"status": "degraded", "items": []},
                "recent_changes": [],
                "why_tracked": "frontier researcher",
                "unresolved_claims": [],
            },
        }

    def read_overview(self) -> BackendResult:
        self.calls.append(("overview", "read"))
        return BackendResult.ok(
            {
                "runtime": {"status": "healthy"},
                "alerts": [],
                "active_dossiers": 1,
                "research_budget": {"status": "configured"},
                "latest_outputs": [],
            }
        )

    def list_resource(
        self,
        resource: str,
        *,
        filters: dict[str, str],
    ) -> BackendResult:
        self.calls.append((resource, "list"))
        items = list(self.resources.get(resource, []))
        for key, value in filters.items():
            if key == "q":
                items = [
                    item
                    for item in items
                    if value.lower() in json.dumps(item).lower()
                ]
            else:
                items = [item for item in items if str(item.get(key)) == value]
        if resource == "profiles_organizations":
            return BackendResult.degraded(items, "organization repository unavailable")
        return BackendResult.ok(items)

    def get_resource(self, resource: str, resource_id: str) -> BackendResult:
        self.calls.append((resource, "get"))
        try:
            return BackendResult.ok(self.details[(resource, resource_id)])
        except KeyError as exc:
            raise ResourceNotFound(resource, resource_id) from exc

    def health(self) -> BackendResult:
        return BackendResult.ok(
            {"status": "healthy", "checks": [{"id": "runtime", "status": "pass"}]}
        )

    def readiness(self) -> BackendResult:
        return BackendResult.ok(
            {"status": "ready", "checks": [{"id": "repositories", "status": "pass"}]}
        )


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def client(backend: FakeBackend) -> TestClient:
    return TestClient(create_app(runtime_context=backend))


def test_overview_exposes_truthful_runtime_state(client: TestClient) -> None:
    response = client.get("/api/v1/overview")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "runtime",
        "alerts",
        "active_dossiers",
        "research_budget",
        "latest_outputs",
    } <= payload.keys()
    assert payload["_meta"]["status"] == "ok"


def test_dossier_detail_has_consistent_workspace_sections(client: TestClient) -> None:
    response = client.get("/api/v1/dossiers/dossier-1")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "summary",
        "evidence",
        "timeline",
        "graph",
        "paper_atlas",
        "questions",
        "hypotheses",
        "experiments",
        "forecasts",
        "review_history",
        "outputs",
        "actions",
    } <= payload.keys()
    assert payload["graph"]["status"] == "degraded"


def test_original_reader_preserves_provenance_and_versions(client: TestClient) -> None:
    response = client.get("/api/v1/sources/documents/document-1")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "clean_content",
        "source_url",
        "author",
        "captured_at",
        "content_hash",
        "capture_method",
        "access_scope",
        "versions",
        "provenance",
    } <= payload.keys()
    assert payload["versions"][0]["version_number"] == 1


def test_person_profile_exposes_verified_channels_and_history(client: TestClient) -> None:
    response = client.get("/api/v1/profiles/people/person-1")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "identity",
        "channels",
        "affiliation_timeline",
        "research_topics",
        "works",
        "graph",
        "recent_changes",
        "why_tracked",
        "unresolved_claims",
    } <= payload.keys()
    assert payload["channels"][0]["verification_status"] == "verified"


@pytest.mark.parametrize(
    ("path", "resource"),
    [
        ("/api/v1/sources", "sources"),
        ("/api/v1/profiles/people", "profiles_people"),
        ("/api/v1/profiles/organizations", "profiles_organizations"),
        ("/api/v1/dossiers", "dossiers"),
        ("/api/v1/research-runs", "research_runs"),
        ("/api/v1/graph", "graph"),
        ("/api/v1/paper-atlas", "paper_atlas"),
        ("/api/v1/multimodal-review", "multimodal_review"),
        ("/api/v1/experiments", "experiments"),
        ("/api/v1/foresight", "foresight"),
        ("/api/v1/outputs", "outputs"),
        ("/api/v1/agents", "agents"),
        ("/api/v1/operations", "operations"),
    ],
)
def test_all_control_plane_read_families_are_versioned(
    client: TestClient,
    path: str,
    resource: str,
) -> None:
    response = client.get(path)
    assert response.status_code == 200
    payload = response.json()
    assert {"items", "page", "_meta"} <= payload.keys()
    assert payload["_meta"]["resource"] == resource


def test_cursor_pagination_is_bounded_and_stable(client: TestClient) -> None:
    first = client.get("/api/v1/sources?limit=3").json()
    assert [item["id"] for item in first["items"]] == [
        "source-001",
        "source-002",
        "source-003",
    ]
    assert first["page"]["next_cursor"]

    second = client.get(
        "/api/v1/sources",
        params={"limit": 3, "cursor": first["page"]["next_cursor"]},
    ).json()
    assert [item["id"] for item in second["items"]] == [
        "source-004",
        "source-005",
        "source-006",
    ]
    assert first["page"]["snapshot"] == second["page"]["snapshot"]

    invalid_limit = client.get("/api/v1/sources?limit=101")
    assert invalid_limit.status_code == 422
    invalid_cursor = client.get("/api/v1/sources?cursor=not-a-cursor")
    assert invalid_cursor.status_code == 400
    assert invalid_cursor.json()["error"]["code"] == "invalid_cursor"


def test_filters_are_allowlisted(client: TestClient) -> None:
    filtered = client.get("/api/v1/sources?status=active&source_type=official")
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 7

    rejected = client.get("/api/v1/sources?sql=drop")
    assert rejected.status_code == 422


def test_degraded_capability_is_explicit_not_fabricated(client: TestClient) -> None:
    response = client.get("/api/v1/profiles/organizations")
    assert response.status_code == 200
    payload = response.json()
    assert payload["items"] == []
    assert payload["_meta"]["status"] == "degraded"
    assert payload["_meta"]["issues"] == ["organization repository unavailable"]


def test_not_found_uses_stable_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/dossiers/missing")
    assert response.status_code == 404
    payload = response.json()
    assert payload["error"]["code"] == "resource_not_found"
    assert payload["error"]["details"] == {
        "resource": "dossiers",
        "resource_id": "missing",
    }
    assert payload["meta"]["request_id"]


def test_health_and_readiness_are_separate(client: TestClient) -> None:
    assert client.get("/healthz").json()["status"] == "healthy"
    assert client.get("/readyz").json()["status"] == "ready"


def test_read_endpoints_do_not_trigger_background_work(
    client: TestClient,
    backend: FakeBackend,
) -> None:
    client.get("/api/v1/dossiers/dossier-1")
    assert backend.calls == [("dossiers", "get")]
    assert client.post("/api/v1/dossiers/dossier-1/run").status_code == 404


def test_openapi_contract_matches_snapshot(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    contract = {
        path: sorted(
            {
                method: operation["operationId"]
                for method, operation in methods.items()
                if method in {"get", "post", "put", "patch", "delete"}
            }.items()
        )
        for path, methods in sorted(schema["paths"].items())
    }
    contract = json.loads(json.dumps(contract))
    snapshot_path = Path(__file__).with_name("openapi-v1-contract.json")
    expected = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert contract == expected
    assert schema["paths"]["/api/v1/overview"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]["$ref"].endswith("/OverviewResponse")
    assert schema["paths"]["/api/v1/dossiers/{dossier_id}"]["get"]["responses"][
        "200"
    ]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/DossierWorkspaceResponse"
    )
