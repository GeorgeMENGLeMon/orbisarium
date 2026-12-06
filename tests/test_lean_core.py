import json
import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest


def test_workbench_keeps_reader_sources_but_retires_operational_routes(tmp_path):
    from getinfo.workbench.app import create_workbench_app
    app = create_workbench_app(tmp_path, start_worker=False)
    paths = {route.path for route in app.routes}
    assert "/api/v1/sources/documents/{document_id}" in paths
    assert "/api/v1/profiles/people/{person_id}" in paths
    assert "/api/v1/workbench/timeline" in paths
    forbidden = ("/api/v1/experiments", "/api/v1/research-runs", "/api/v1/operations", "/api/v1/agents")
    assert not any(path.startswith(forbidden) for path in paths)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/workbench/timeline").status_code == 200
        assert client.get("/api/v1/sources").status_code == 200
        assert client.get("/api/v1/experiments").status_code == 404


def test_default_workbench_does_not_import_legacy_execution_or_optional_pdf(tmp_path):
    code = '''
import json, sys
from pathlib import Path
from getinfo.workbench.app import create_workbench_app
app = create_workbench_app(Path(sys.argv[1]), start_worker=False)
print(json.dumps(sorted(name for name in sys.modules if name.startswith((
    "getinfo.experiments", "getinfo.hotpotqa", "getinfo.api.routes.experiments",
    "getinfo.api.routes.operations", "getinfo.api.routes.agents", "pypdf", "PIL")))))
'''
    result = subprocess.run([sys.executable, "-c", code, str(tmp_path)],
                            capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == []


def test_legacy_control_plane_remains_explicitly_available_without_changing_contracts(tmp_path):
    from getinfo.api.app import create_app
    from getinfo.runtime.context import RuntimeContext
    app = create_app(RuntimeContext.for_test(tmp_path))
    assert any(route.path.startswith("/api/v1/experiments") for route in app.routes)


def test_read_only_discovery_never_configures_a_native_executor(tmp_path):
    from getinfo.workbench.app import create_workbench_app
    app = create_workbench_app(tmp_path, start_worker=False, discovery_read_only=True)
    assert app.state.runner.investigator is None
    with TestClient(app, base_url="http://127.0.0.1") as client:
        caps = client.get("/api/v1/workbench/investigations/capabilities").json()
        assert caps["enabled"] is False and caps["readable"] is True
        assert caps["automaticScheduling"] is False
        assert client.get("/api/v1/workbench/investigations/missing/handoff").status_code == 404


def test_allocated_size_does_not_follow_symlinks_or_double_count_hardlinks(tmp_path):
    from getinfo.core import allocated_size
    outside = tmp_path / "outside"
    outside.write_bytes(b"x" * 50000)
    root = tmp_path / "root"
    root.mkdir()
    file = root / "data"
    file.write_bytes(b"y" * 12000)
    os.link(file, root / "hardlink")
    (root / "symlink").symlink_to(outside)
    stats = allocated_size(root)
    assert stats["regularFiles"] == 1
    assert stats["symlinks"] == 1
    assert stats["logicalBytes"] == 12000
    assert stats["allocatedBytes"] >= file.stat().st_blocks * 512


def test_packaged_app_uses_explicit_assets_and_keeps_execution_disabled(tmp_path):
    from getinfo.core import build_app
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index.html").write_text("<title>Workbench</title>")
    with TestClient(build_app(tmp_path / "state", assets), base_url="http://127.0.0.1") as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/v1/workbench/timeline").status_code == 200
        assert client.get("/api/v1/workbench/investigations/capabilities").json()["enabled"] is False
    with pytest.raises(ValueError, match="Built frontend"):
        build_app(tmp_path / "other", tmp_path / "missing")
