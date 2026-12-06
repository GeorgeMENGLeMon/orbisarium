from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

from getinfo.runtime.azure_cost_guard import AzurePrice
from getinfo.runtime.deployment_acceptance import run_deployment_acceptance
from getinfo.webui.server import GetInfoWebServer


def _command_resolver(missing: set[str] | None = None):
    missing = missing or set()

    def resolve(command: str) -> str | None:
        if command in missing:
            return None
        return f"/usr/bin/{command}"

    return resolve


def _prices() -> dict[str, AzurePrice]:
    return {
        "vm:Standard_B2ats_v2": AzurePrice("vm:Standard_B2ats_v2", "hour", 0.0094),
        "public_ip:standard_static": AzurePrice("public_ip:standard_static", "hour", 0.005),
        "disk:standard_ssd_64": AzurePrice("disk:standard_ssd_64", "month", 2.4),
        "blob:hot_lrs_gb": AzurePrice("blob:hot_lrs_gb", "gb_month", 0.0184),
    }


def _start_server(server: GetInfoWebServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def _write_healthy_runtime(runtime: Path) -> None:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-12" / "run_acceptance_health"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-12"
    backup_dir = runtime / "backups" / "runtime-bundles"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_RUNTIME_PROFILE="vps_public"\n', encoding="utf-8")
    env_file.chmod(0o600)
    (runtime / "data").mkdir(parents=True)
    (runtime / "data" / "runtime.sqlite").write_bytes(b"sqlite-placeholder")
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "run.sqlite").write_bytes(b"sqlite-placeholder")
    report_dir.mkdir(parents=True)
    (report_dir / "ai-daily-brief.obsidian-private.zh.md").write_text(
        "# AI Daily Brief — 2026-06-12\n\nAcceptance-ready report.\n",
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260612T010203Z.tar.gz").write_bytes(b"bundle")


def test_deployment_acceptance_runs_all_layers_and_writes_summary(tmp_path: Path, monkeypatch) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    _write_healthy_runtime(runtime)
    env = {"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"}
    monkeypatch.setenv("GETINFO_HOME", str(runtime))
    monkeypatch.setenv("GETINFO_RUNTIME_PROFILE", "vps_public")

    server = GetInfoWebServer(("127.0.0.1", 0), repo)
    thread = _start_server(server)
    try:
        port = server.server_address[1]
        result = run_deployment_acceptance(
            profile_name="vps_public",
            repo_root=repo,
            env=env,
            command_resolver=_command_resolver(),
            include_health=True,
            webui_url=f"http://127.0.0.1:{port}",
            require_webui=True,
            timestamp="2026-06-12T05:06:07Z",
        )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    assert result["status"] == "pass"
    assert result["artifactPath"].endswith("artifacts/deployment/acceptance-20260612T050607Z.json")
    stage_status = {stage["id"]: stage["status"] for stage in result["stages"]}
    assert stage_status == {
        "runtime_readiness": "pass",
        "runtime_doctor": "pass",
        "post_deploy_smoke": "pass",
    }
    assert Path(result["stages"][0]["artifactPath"]).exists()
    assert Path(result["stages"][2]["artifactPath"]).exists()
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["status"] == "pass"


def test_deployment_acceptance_fails_when_readiness_fails(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_deployment_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(missing={"git"}),
        include_health=False,
        webui_url=None,
        require_webui=False,
        timestamp="2026-06-12T05:06:07Z",
    )

    assert result["status"] == "fail"
    stage_status = {stage["id"]: stage["status"] for stage in result["stages"]}
    assert stage_status["runtime_readiness"] == "fail"
    assert stage_status["runtime_doctor"] == "pass"
    assert stage_status["post_deploy_smoke"] == "pass"


def test_deployment_acceptance_can_include_azure_cost_guard(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_deployment_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        include_cost_guard=True,
        cost_price_provider=lambda _region: _prices(),
        azure_include_public_ip=False,
        include_health=False,
        webui_url=None,
        require_webui=False,
        timestamp="2026-06-12T05:06:07Z",
    )

    assert result["status"] == "pass"
    stage_status = {stage["id"]: stage["status"] for stage in result["stages"]}
    assert stage_status["azure_cost_guard"] == "pass"
    cost_stage = next(stage for stage in result["stages"] if stage["id"] == "azure_cost_guard")
    assert Path(cost_stage["artifactPath"]).exists()


def test_deployment_acceptance_can_include_secrets_inventory(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("CPA_API_KEY=secret\nBRAVE_SEARCH_API_KEY=secret\n", encoding="utf-8")
    env_file.chmod(0o600)

    result = run_deployment_acceptance(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        command_resolver=_command_resolver(),
        include_secrets_inventory=True,
        require_ai_secrets=True,
        require_search_secrets=True,
        include_health=False,
        webui_url=None,
        require_webui=False,
        timestamp="2026-06-12T05:06:07Z",
    )

    assert result["status"] == "pass"
    stage_status = {stage["id"]: stage["status"] for stage in result["stages"]}
    assert stage_status["secrets_inventory"] == "pass"
    secret_stage = next(stage for stage in result["stages"] if stage["id"] == "secrets_inventory")
    assert Path(secret_stage["artifactPath"]).exists()


def test_deployment_acceptance_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/deployment_acceptance.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--include-secrets-inventory" in result.stdout
    assert "--include-cost-guard" in result.stdout
    assert "--webui-url" in result.stdout
    assert "--require-webui" in result.stdout
