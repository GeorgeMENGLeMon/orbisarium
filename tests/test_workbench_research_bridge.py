import hashlib
import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from getinfo.application.research import ResearchApplication
from getinfo.workbench.app import create_workbench_app


def test_workbench_hosts_opt_in_read_services_without_importing_domain_truth(tmp_path):
    packet = json.loads((Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
    research = tmp_path / "research"
    prepared = ResearchApplication.prepare_export(research, packet, "grounded")
    prepared.close()
    db = research / "data/slice.sqlite"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    app = create_workbench_app(tmp_path / "workbench", start_worker=False, research_services={
        "grounded": lambda: ResearchApplication.connect(research, "grounded"),
    })
    with TestClient(app, base_url="http://127.0.0.1") as client:
        directory_before = client.get("/api/v1/workbench/library").json()
        assert client.get("/api/v1/workbench/timeline").json()["total"] == 0
        assert client.get("/api/v1/research/grounded/search?query=ReAct").status_code == 200
        assert client.get("/api/v1/research/synthetic/search?query=ReAct").status_code == 503
        assert client.post("/api/v1/research/grounded/search", json={}, headers={"Origin": "https://hostile.example"}).status_code == 403
        assert client.get("/api/v1/workbench/library").json() == directory_before
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_unprepared_workbench_does_not_fall_back_to_demo(tmp_path):
    with TestClient(create_workbench_app(tmp_path, start_worker=False), base_url="http://127.0.0.1") as client:
        result = client.get("/api/v1/research/grounded/search?query=ReAct")
        assert result.status_code == 503
        assert "no fixture fallback" in result.json()["error"]["message"]


@pytest.mark.parametrize("existing_root", [False, True])
def test_launcher_rejects_unsafe_preparation_without_overwriting(tmp_path, existing_root):
    repo = Path(__file__).resolve().parents[1]
    research = tmp_path / "prepared"
    sentinel = research / "keep.txt"
    if existing_root:
        research.mkdir()
        sentinel.write_text("existing prepared data")
    command = [sys.executable, str(repo / "scripts/workbench.py"), "serve",
               "--root", str(tmp_path / "workbench"), "--prepare-research-bundle",
               str(repo / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json")]
    if existing_root:
        command += ["--research-root", str(research)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    if existing_root:
        assert "never overwritten" in result.stderr
        assert sentinel.read_text() == "existing prepared data"
        assert sorted(p.name for p in research.iterdir()) == ["keep.txt"]
    else:
        assert "preparation requires --research-root" in result.stderr
        assert not research.exists()
