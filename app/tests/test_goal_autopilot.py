from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from getinfo.runtime.goal_autopilot import classify_goal_autopilot_command, run_goal_autopilot


REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_config(path: Path, *, command: str) -> None:
    path.write_text(
        json.dumps(
            {
                "goal_id": "autopilot_test",
                "status_levels": ["planned", "production_ready"],
                "dimensions": [
                    {
                        "id": "deployment_ops_migration",
                        "label": "Deployment",
                        "priority": "P0",
                        "target_status": "production_ready",
                        "phase_gates": {
                            "production_ready": [
                                {
                                    "id": "ai_provider_readiness_passed",
                                    "kind": "json_fields_match",
                                    "path": "artifacts/deployment/ai-provider-readiness-*.json",
                                    "latest": True,
                                    "conditions": [
                                        {"field": "status", "equals": "pass"},
                                        {"field": "profile", "equals": "vps_public"},
                                    ],
                                }
                            ]
                        },
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # The production goal-loop remediation generator maps this gate id to the
    # real command. For custom command classification tests we use the helper
    # directly; this fixture keeps the gate shape close to the production one.


def test_classify_goal_autopilot_command_requires_manual_for_auth_and_remote_commands() -> None:
    auth = classify_goal_autopilot_command("ssh info 'gcloud auth application-default login --no-launch-browser'")
    sudo = classify_goal_autopilot_command("sudo systemctl restart getinfo-webui.service")
    secret = classify_goal_autopilot_command("python3 scripts/goal_loop_status.py && echo CPA_API_KEY=abc >> .env")

    assert auth.status == "manual_required"
    assert auth.can_execute is False
    assert sudo.status == "manual_required"
    assert secret.status == "manual_required"


def test_classify_goal_autopilot_command_allows_repo_local_validation_scripts() -> None:
    decision = classify_goal_autopilot_command(
        "python3 scripts/ai_provider_readiness.py --profile vps_public && python3 scripts/goal_loop_status.py"
    )

    assert decision.status == "executable"
    assert decision.can_execute is True


def test_goal_autopilot_writes_next_gate_handoff_for_ai_provider_gate(tmp_path: Path) -> None:
    repo = tmp_path
    (repo / "config").mkdir()
    _write_config(repo / "config" / "goal-loop.yaml", command="")

    result = run_goal_autopilot(
        repo_root=repo,
        config_path=repo / "config" / "goal-loop.yaml",
        timestamp="2026-06-17T10:00:00+00:00",
    )

    assert result["status"] == "executable"
    assert result["decision"]["gate"]["id"] == "ai_provider_readiness_passed"
    assert "ai_provider_readiness.py" in result["decision"]["command"]
    assert Path(result["jsonPath"]).exists()
    assert Path(result["markdownPath"]).exists()
    latest = repo / "artifacts" / "goals" / "latest" / "goal-autopilot.json"
    assert latest.exists()
    assert json.loads(latest.read_text(encoding="utf-8"))["status"] == "executable"


def test_goal_autopilot_executes_allowlisted_command_when_requested(tmp_path: Path) -> None:
    repo = tmp_path
    (repo / "config").mkdir()
    script_dir = repo / "scripts"
    script_dir.mkdir()
    script = script_dir / "goal_loop_status.py"
    script.write_text("print('safe goal status')\n", encoding="utf-8")
    config = {
        "goal_id": "autopilot_safe_command_test",
        "status_levels": ["planned", "production_ready"],
        "dimensions": [
            {
                "id": "safe_dimension",
                "label": "Safe dimension",
                "priority": "P0",
                "target_status": "production_ready",
                "phase_gates": {
                    "production_ready": [
                        {
                            "id": "custom_safe_gate",
                            "kind": "path_exists",
                            "path": "missing.txt",
                        }
                    ]
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    # Use a synthetic status by classifying the allowlisted command directly
    # through a remediation-like gate in the status payload.
    from getinfo.runtime import goal_autopilot as module

    original = module.run_goal_loop_status

    def fake_goal_status(*args, **kwargs):
        return {
            "status": "in_progress",
            "summary": {},
            "dimensions": [
                {
                    "id": "safe_dimension",
                    "label": "Safe dimension",
                    "is_complete": False,
                    "next_gap": {
                        "target_status": "production_ready",
                        "missing_evidence": [
                            {
                                "id": "custom_safe_gate",
                                "status": "missing",
                                "remediationCommand": f"{sys.executable} scripts/goal_loop_status.py",
                            }
                        ],
                    },
                }
            ],
        }

    module.run_goal_loop_status = fake_goal_status
    try:
        result = run_goal_autopilot(
            repo_root=repo,
            config_path=config_path,
            execute=True,
            timestamp="2026-06-17T10:01:00+00:00",
        )
    finally:
        module.run_goal_loop_status = original

    assert result["status"] == "executed_pass"
    assert result["postGoalStatus"] == "in_progress"
    assert result["postBlockingGate"]["id"] == "custom_safe_gate"
    assert result["commandResults"][0]["returncode"] == 0
    assert "safe goal status" in result["commandResults"][0]["stdoutTail"]


def test_goal_autopilot_extracts_provider_followup_actions_from_failed_readiness(tmp_path: Path) -> None:
    repo = tmp_path
    (repo / "config").mkdir()
    script_dir = repo / "scripts"
    script_dir.mkdir()
    (script_dir / "ai_provider_readiness.py").write_text(
        "\n".join(
            [
                "import json, sys",
                "print(json.dumps({",
                "  'status': 'fail',",
                "  'profile': 'vps_public',",
                "  'artifactPath': '/tmp/ai-provider-readiness.json',",
                "  'remediation': [",
                "    {",
                "      'id': 'vertex_adc_login_required',",
                "      'title': 'Authorize Vertex Gemini application-default credentials',",
                "      'ssh_command': \"ssh info 'gcloud auth application-default login --no-launch-browser'\",",
                "      'verification': 'gcloud auth application-default print-access-token >/dev/null',",
                "      'post_auth_activation': 'python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute',",
                "      'notes': 'Interactive login required.'",
                "    }",
                "  ]",
                "}))",
                "sys.exit(1)",
            ]
        ),
        encoding="utf-8",
    )
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.write_text(json.dumps({"goal_id": "unused", "status_levels": ["planned"], "dimensions": []}), encoding="utf-8")

    from getinfo.runtime import goal_autopilot as module

    original = module.run_goal_loop_status
    original_handoff = module.create_ai_provider_handoff

    def fake_goal_status(*args, **kwargs):
        return {
            "status": "in_progress",
            "summary": {},
            "dimensions": [
                {
                    "id": "deployment_ops_migration",
                    "label": "Deployment / Ops / Migration",
                    "is_complete": False,
                    "next_gap": {
                        "target_status": "production_ready",
                        "missing_evidence": [
                            {
                                "id": "ai_provider_readiness_passed",
                                "status": "no_single_match",
                                "remediationCommand": f"{sys.executable} scripts/ai_provider_readiness.py --profile vps_public",
                            }
                        ],
                    },
                }
            ],
        }

    def fake_handoff(**kwargs):
        assert kwargs["profile_name"] == "vps_public"
        assert kwargs["repo_root"] == repo
        return {
            "status": "blocked",
            "profile": "vps_public",
            "readinessStatus": "fail",
            "recommendedPath": {"provider": "vertex_gemini", "reason": "ADC login is closest."},
            "blockers": ["missing credentials"],
            "jsonPath": "/tmp/ai-provider-handoff.json",
            "markdownPath": "/tmp/ai-provider-handoff.md",
        }

    module.run_goal_loop_status = fake_goal_status
    module.create_ai_provider_handoff = fake_handoff
    try:
        result = run_goal_autopilot(
            repo_root=repo,
            config_path=config_path,
            execute=True,
            timestamp="2026-06-17T10:02:00+00:00",
        )
    finally:
        module.run_goal_loop_status = original
        module.create_ai_provider_handoff = original_handoff

    assert result["status"] == "executed_fail"
    assert result["postGoalStatus"] == "in_progress"
    assert result["postBlockingGate"]["id"] == "ai_provider_readiness_passed"
    assert result["followupActionCount"] == 1
    assert result["firstFollowupTitle"] == "Authorize Vertex Gemini application-default credentials"
    assert "application-default login" in result["firstFollowupCommand"]
    assert result["manualActionCount"] == 1
    assert result["safeFollowupCommandCount"] == 0
    assert result["providerHandoff"]["status"] == "pass"
    assert result["providerHandoff"]["handoffStatus"] == "blocked"
    assert result["providerHandoff"]["recommendedProvider"] == "vertex_gemini"
    assert result["followupActions"][0]["id"] == "vertex_adc_login_required"
    assert result["followupActions"][0]["requiresManual"] is True
    assert "application-default login" in result["followupActions"][0]["command"]
    assert "Authorize Vertex Gemini" in result["nextAction"]
    latest = json.loads((repo / "artifacts" / "goals" / "latest" / "goal-autopilot.json").read_text(encoding="utf-8"))
    assert latest["followupActions"][0]["postAuthActivation"].endswith("--execute")
    assert latest["providerHandoff"]["markdownPath"] == "/tmp/ai-provider-handoff.md"


def test_goal_autopilot_continues_provider_waiting_executor_after_bridge_failure(tmp_path: Path) -> None:
    repo = tmp_path
    (repo / "config").mkdir()
    script_dir = repo / "scripts"
    script_dir.mkdir()
    (script_dir / "expert_lens_backlog_bridge.py").write_text(
        "print('bridge blocked but recorded provider-waiting progress')\nraise SystemExit(1)\n",
        encoding="utf-8",
    )
    (script_dir / "expert_lens_backlog_executor.py").write_text(
        "print('executor still ran')\n",
        encoding="utf-8",
    )
    (script_dir / "ai_provider_readiness.py").write_text(
        "\n".join(
            [
                "import json, sys",
                "print(json.dumps({",
                "  'status': 'fail',",
                "  'profile': 'vps_public',",
                "  'remediation': [",
                "    {'id': 'configure_gemini_api_key', 'title': 'Configure Gemini API-key provider', 'command': 'python3 scripts/ai_provider_bootstrap.py --provider gemini --include-secrets'}",
                "  ]",
                "}))",
                "sys.exit(1)",
            ]
        ),
        encoding="utf-8",
    )
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.write_text(json.dumps({"goal_id": "unused", "status_levels": ["planned"], "dimensions": []}), encoding="utf-8")

    from getinfo.runtime import goal_autopilot as module

    original = module.run_goal_loop_status
    original_handoff = module.create_ai_provider_handoff

    def fake_goal_status(*args, **kwargs):
        return {
            "status": "in_progress",
            "summary": {},
            "dimensions": [
                {
                    "id": "deployment_ops_migration",
                    "label": "Deployment / Ops / Migration",
                    "is_complete": False,
                    "next_gap": {
                        "target_status": "production_ready",
                        "missing_evidence": [
                            {
                                "id": "ai_provider_readiness_passed",
                                "status": "no_single_match",
                                "remediationCommand": (
                                    f"{sys.executable} scripts/expert_lens_backlog_bridge.py --repo-root {repo} --profile vps_public && "
                                    f"{sys.executable} scripts/expert_lens_backlog_executor.py --repo-root {repo} --profile vps_public --ai-mode off && "
                                    f"{sys.executable} scripts/ai_provider_readiness.py --profile vps_public"
                                ),
                            }
                        ],
                    },
                }
            ],
        }

    def fake_handoff(**kwargs):
        return {
            "status": "blocked",
            "profile": "vps_public",
            "readinessStatus": "fail",
            "recommendedPath": {"provider": "gemini_api_key", "reason": "API key is missing."},
            "blockers": ["missing Gemini API key"],
            "jsonPath": "/tmp/ai-provider-handoff.json",
            "markdownPath": "/tmp/ai-provider-handoff.md",
        }

    module.run_goal_loop_status = fake_goal_status
    module.create_ai_provider_handoff = fake_handoff
    try:
        result = run_goal_autopilot(
            repo_root=repo,
            config_path=config_path,
            execute=True,
            timestamp="2026-06-17T10:03:00+00:00",
        )
    finally:
        module.run_goal_loop_status = original
        module.create_ai_provider_handoff = original_handoff

    assert result["status"] == "executed_fail"
    assert len(result["commandResults"]) == 3
    assert result["commandResults"][0]["returncode"] == 1
    assert result["commandResults"][0]["continuedAfterFailure"] is True
    assert result["commandResults"][1]["returncode"] == 0
    assert "executor still ran" in result["commandResults"][1]["stdoutTail"]
    assert result["commandResults"][2]["returncode"] == 1
    assert result["followupActions"][0]["id"] == "configure_gemini_api_key"


def test_goal_loop_autopilot_cli_uses_artifact_first_exit_by_default(monkeypatch, tmp_path: Path) -> None:
    script = REPO_ROOT / "scripts" / "goal_loop_autopilot.py"
    spec = importlib.util.spec_from_file_location("goal_loop_autopilot_cli_for_test", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    monkeypatch.setattr(module, "run_goal_autopilot", lambda **kwargs: {"status": "executed_fail"})
    monkeypatch.setattr(sys, "argv", ["goal_loop_autopilot.py", "--repo-root", str(tmp_path)])
    assert module.main() == 0

    monkeypatch.setattr(
        sys,
        "argv",
        ["goal_loop_autopilot.py", "--repo-root", str(tmp_path), "--strict-exit"],
    )
    assert module.main() == 1
