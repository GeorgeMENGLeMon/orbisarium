from __future__ import annotations

import base64
import json
import sqlite3
import io
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from getinfo.intelligence.ai_agents import (
    _cpa_model,
    _infer_privacy_scope,
    _legacy_contract_json_schema,
    _mode_enabled,
    _semantic_review_profile,
    _worker_registry_from_config,
    _worker_output_contract,
    run_ai_json_agent,
    run_quality_checked_ai_agent,
)
from getinfo.intelligence.agent_quality_loop import evaluate_agent_output_quality
from getinfo.intelligence.exploration_loop import run_exploration_loop
from getinfo.intelligence.exploration_loop import _critique, _github_search, _providers_for_task
from getinfo.harness.capabilities import ModelResponse
from getinfo.harness.drivers import ModelRegistry
from getinfo.runtime.env import read_runtime_env_files
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def test_cpa_default_model_is_current_verified_frontier_route() -> None:
    assert _cpa_model(env={}) == "gpt-6.1-sol"


def test_deepseek_mode_requires_its_own_key_and_can_be_selected_explicitly() -> None:
    assert _mode_enabled("deepseek", {}) == "off"
    assert _mode_enabled("deepseek", {"DEEPSEEK_API_KEY": "configured"}) == "deepseek"
    assert _mode_enabled("auto", {"DEEPSEEK_API_KEY": "configured"}) == "deepseek"


def test_siliconflow_mode_requires_its_own_key_and_can_be_selected_explicitly() -> None:
    assert _mode_enabled("siliconflow", {}) == "off"
    assert _mode_enabled(
        "siliconflow", {"SILICONFLOW_API_KEY": "configured"}
    ) == "siliconflow"


def test_record_research_batch_has_an_explicit_frontier_route_and_timeout() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    route = config["agents"]["record_research_invention_agent"]

    assert route["model"] == "gpt-6.1-sol"
    assert route["reasoning_effort"] == "xhigh"
    assert route["timeout"] >= 600


def test_production_worker_registry_declares_route_capacity_and_matching_tier() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    registry = _worker_registry_from_config(config)

    assert registry["source_coverage_agent"]["model_tier"] == "high"
    assert registry["research_do_source_worker"]["model_tier"] == "high"
    assert registry["source_coverage_agent"]["capacity_pool"] == "cpa_chatgpt"
    assert registry["paper_research_agent"]["capacity_pool"] == "cpa_chatgpt"
    assert registry["gemini_external_research_reviewer"]["capacity_pool"] == "vertex_gemini"


def test_research_agent_config_declares_deepseek_as_optional_public_comparison_route() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))

    driver = config["model_drivers"]["deepseek_comparison"]
    assert driver["adapter"] == "deepseek"
    assert driver["provider"] == "deepseek"
    assert driver["model"] == "deepseek-v4-pro"
    assert "deepseek" in config["egress_policy"]["public"]["allowed_providers"]
    assert "deepseek" not in config["egress_policy"]["private_personalized"]["allowed_providers"]


def test_research_agent_config_declares_siliconflow_as_public_review_fallback() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))

    driver = config["model_drivers"]["siliconflow_public_review"]
    route = config["agents"]["target_radar_public_review_agent"]
    assert driver["adapter"] == "siliconflow"
    assert driver["provider"] == "siliconflow"
    assert route["provider_chain"] == ["deepseek", "siliconflow"]
    assert "siliconflow" in config["egress_policy"]["public"]["allowed_providers"]
    assert "siliconflow" not in config["egress_policy"]["private_personalized"]["allowed_providers"]


def test_siliconflow_operator_can_select_an_account_model_by_environment() -> None:
    registry = ModelRegistry.from_config(
        "config/research-agents.yaml",
        env={
            "SILICONFLOW_API_KEY": "configured",
            "GETINFO_SILICONFLOW_MODEL": "account/model-id",
        },
        agent_id="target_radar_public_review_agent",
    )

    siliconflow = next(
        driver
        for driver in registry.drivers
        if driver.capabilities().provider == "siliconflow"
    )
    assert siliconflow.capabilities().model == "account/model-id"


def test_graph_worker_allows_explicit_empty_evidence_collections() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    registry = _worker_registry_from_config(config)

    assert set(registry["research_do_graph_worker"]["allow_empty_output_fields"]) == {
        "people",
        "affiliations_at_publication",
        "labs_and_institutions",
        "coauthor_edges",
        "prior_work_edges",
        "research_program_hypotheses",
    }


def test_deep_loop_synthesis_stays_within_sol_xhigh_ceiling() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    route = config["agents"]["deep_loop_synthesis_agent"]

    assert route["model"] == "gpt-6.1-sol"
    assert route["reasoning_effort"] == "xhigh"
    assert route["timeout"] >= 300


def test_model_reasoning_policy_documents_runtime_ranges() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    policy = config["model_usage_policy"]["model_reasoning_ranges"]

    assert policy == {
        "gpt-6.1-sol": {"minimum": "medium", "maximum": "xhigh"},
        "gpt-6-sol": {"minimum": "medium", "maximum": "xhigh"},
        "gpt-6-luna": {"minimum": "max", "maximum": "max"},
        "gpt-5.6-sol": {"minimum": "medium", "maximum": "xhigh"},
        "gpt-5.6-terra": {"minimum": "high", "maximum": "xhigh"},
        "gpt-5.6-luna": {"minimum": "max", "maximum": "max"},
        "default": {"minimum": "high", "maximum": "max"},
    }


def test_active_cpa_routes_exclude_mini_and_expose_current_pair():
    from getinfo.intelligence.ai_agents import _cpa_model_aliases
    config = json.loads(Path("config/research-agents.yaml").read_text())
    overrides = config["operator_model_overrides"]["cpa_chatgpt"]["models"]
    assert "gpt-5.4-mini" not in overrides
    assert "gpt-5.4-mini" not in config["model_usage_policy"]["mechanical_models"]
    assert "gpt-5.4-mini" not in _cpa_model_aliases(env={}).values()
    assert overrides["gpt-6.1-sol"]["reasoning_effort"] == "xhigh"
    assert overrides["gpt-6-luna"]["reasoning_effort"] == "max"
    assert config["default"]["model"] == "gpt-6.1-sol"
    assert config["default"]["models"]["cpa_chatgpt"] == "gpt-6.1-sol"
    assert config["default"]["api_style"] == "responses"
    for name, route in config["agents"].items():
        if route.get("provider") == "cpa_chatgpt" and not name.startswith("role_experiment_"):
            assert route["api_style"] == "responses"
    assert config["agents"]["mid_extraction_worker"]["model"] == "gpt-6-luna"
    assert config["agents"]["mid_extraction_worker"]["reasoning_effort"] == "max"


def test_daily_forecast_synthesis_is_reviewed_as_a_bounded_lane() -> None:
    profile = _semantic_review_profile(
        agent_id="synthesis_forecast_agent",
        task="Synthesize grounded judgment, inferences, forecasts, and watch triggers.",
        required_fields=[
            "topic_id",
            "topic_title",
            "lane_id",
            "summary",
            "forecast_seed",
            "inferences",
            "forecast_watchpoints",
        ],
    )

    assert profile["profile"] == "forecast_synthesis_lane"
    assert "research_depth" in profile["applicable_dimensions"]
    assert "hidden_connection_mining" in profile["applicable_dimensions"]
    assert "forecast_falsifiability" in profile["applicable_dimensions"]
    assert "method_transfer" in profile["deferred_dimensions"]
    assert "personal_research_fit" in profile["deferred_dimensions"]
    assert "experiment_specificity" in profile["deferred_dimensions"]


def test_final_synthesis_remains_a_full_analysis_artifact() -> None:
    profile = _semantic_review_profile(
        agent_id="deep_loop_synthesis_agent",
        task="Compile the final research artifact.",
        required_fields=["summary", "invention_hypotheses", "experiment_blueprints"],
    )

    assert profile["profile"] == "full_analysis_artifact"
    assert profile["deferred_dimensions"] == []


def test_legacy_private_and_secret_evidence_shapes_fail_closed() -> None:
    assert _infer_privacy_scope({"private": "personal source text"}) == (
        "private_personalized"
    )
    assert _infer_privacy_scope({"nested": {"private_text": "fixture"}}) == (
        "private_personalized"
    )
    assert _infer_privacy_scope({"nested": {"session_cookie": "fixture"}}) == (
        "restricted"
    )
    for sensitive_key in ("auth", "token", "auth_token", "api_token"):
        assert _infer_privacy_scope({sensitive_key: "fixture"}) == "restricted"
    assert _infer_privacy_scope({"is_private": False, "evidence": "public"}) == (
        "public"
    )
    assert _infer_privacy_scope({"input_tokens": 100, "token_count": 4}) == (
        "public"
    )
    assert _infer_privacy_scope(
        {
            "privacy_scope": "public",
            "atomic_acceptance": {
                "required_target_tokens": ["docs/agent-flow.md", "2601.00227v1"]
            },
        }
    ) == "public"


def test_provider_capacity_names_do_not_become_secret_material() -> None:
    assert _infer_privacy_scope(
        {
            "workflow_policy": {
                "provider_concurrency": {
                    "cpa_chatgpt": 1,
                    "gemini_api_key": 2,
                    "vertex_gemini": 2,
                }
            }
        }
    ) == "public"

    assert _infer_privacy_scope(
        {
            "execution_signature": {
                "resolved_route": {
                    "models": {
                        "cpa_chatgpt": "gpt-5.6-sol",
                        "gemini_api_key": "gemini-2.5-pro",
                    }
                }
            }
        }
    ) == "public"

    assert _infer_privacy_scope(
        {"runtime_credentials": {"gemini_api_key": "real-secret-value"}}
    ) == "restricted"


def test_ai_json_agent_off_mode_returns_fallback(tmp_path: Path) -> None:
    result = run_ai_json_agent(
        agent_id="test_agent",
        task="Return useful analysis.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="ai_test",
        mode="off",
        fallback={"summary": "fallback summary"},
    )

    assert result["summary"] == "fallback summary"
    assert result["_ai"]["status"] == "skipped"
    assert (tmp_path / "ai-agents.jsonl").exists()


def test_dynamic_agent_does_not_probe_external_clis_in_test_runtime(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["vertex_gemini", "codex"],
                    "models": {
                        "vertex_gemini": "gemini-test",
                        "codex": "gpt-test",
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    subprocess_calls: list[list[str]] = []

    def forbidden_subprocess(cmd: list[str], **_: Any) -> object:
        subprocess_calls.append(cmd)
        raise AssertionError("test runtime attempted an external provider probe")

    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.harness.adapters.gemini._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", forbidden_subprocess)

    result = run_ai_json_agent(
        agent_id="test_external_probe_guard",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="test_external_probe_guard",
        mode="dynamic",
        fallback={"summary": "safe fallback"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
        },
    )

    assert result["summary"] == "safe fallback"
    assert result["_ai"]["status"] in {"skipped", "skipped_missing_credentials"}
    assert subprocess_calls == []


def test_ai_json_agent_codex_high_passes_model_flag(tmp_path: Path, monkeypatch) -> None:
    commands: list[list[str]] = []

    class Proc:
        returncode = 0
        stdout = '{"summary": "codex high ok"}'
        stderr = ""

    def fake_run(cmd: list[str], **_: Any) -> Proc:
        commands.append(cmd)
        output_path = Path(cmd[cmd.index("--output-last-message") + 1])
        output_path.write_text('{"summary":"codex high ok"}', encoding="utf-8")
        return Proc()

    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.shutil.which",
        lambda name, **kwargs: "/bin/codex" if name == "codex" else None,
    )
    monkeypatch.setenv("GETINFO_CODEX_MODEL", "gpt-5.5-high")
    monkeypatch.setenv("GETINFO_CODEX_READINESS_SMOKE", "0")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", fake_run)

    result = run_ai_json_agent(
        agent_id="codex_high_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="codex_high_run",
        mode="codex_high",
        fallback={"summary": "fallback"},
    )

    assert result["summary"] == "codex high ok"
    assert result["_ai"]["provider"] == "codex"
    assert result["_ai"]["model"] == "gpt-5.5-high"
    assert commands[0][1:3] == ["exec", "--ephemeral"]
    assert commands[0][commands[0].index("--model") + 1] == "gpt-5.5-high"
    assert "--output-schema" in commands[0]


def test_ai_json_agent_vertex_gemini_parses_generate_content_response(tmp_path: Path, monkeypatch) -> None:
    token_commands: list[list[str]] = []
    requests: list[urllib.request.Request] = []

    class Proc:
        returncode = 0
        stdout = "vertex-token\n"
        stderr = ""

    def fake_run(cmd: list[str], **_: Any) -> Proc:
        token_commands.append(cmd)
        return Proc()

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": '{"summary": "vertex gemini ok", "confidence": 0.8}'},
                                ]
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
            requests.append(request)
            assert timeout == 120.0
            return FakeResponse()

    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.harness.adapters.gemini._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", fake_run)
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.build_opener", lambda *args: FakeOpener())
    monkeypatch.setenv("GCP_PROJECT_ID", "project-test")
    monkeypatch.setenv("GCP_LOCATION", "global")
    monkeypatch.setenv("GETINFO_VERTEX_GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.delenv("GEMINI_VERTEX_PROXY", raising=False)

    result = run_ai_json_agent(
        agent_id="vertex_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string", "confidence": "number"},
        artifact_dir=tmp_path,
        run_id="vertex_run",
        mode="vertex_gemini",
        fallback={"summary": "fallback"},
    )

    assert result["summary"] == "vertex gemini ok"
    assert result["confidence"] == 0.8
    assert result["_ai"]["provider"] == "vertex_gemini"
    assert result["_ai"]["model"] == "gemini-3.5-flash"
    assert token_commands[0] == ["/usr/bin/gcloud", "auth", "application-default", "print-access-token"]
    assert "projects/project-test/locations/global/publishers/google/models/gemini-3.5-flash:generateContent" in requests[0].full_url
    body = json.loads(requests[0].data.decode("utf-8"))
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_ai_json_agent_vertex_gemini_retries_resource_exhausted_429(tmp_path: Path, monkeypatch) -> None:
    attempts: list[int] = []

    class Proc:
        returncode = 0
        stdout = "vertex-token\n"
        stderr = ""

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {"candidates": [{"content": {"parts": [{"text": '{"summary": "retry ok"}'}]}}]}
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
            attempts.append(1)
            if len(attempts) == 1:
                raise urllib.error.HTTPError(
                    request.full_url,
                    429,
                    "RESOURCE_EXHAUSTED",
                    hdrs=None,
                    fp=io.BytesIO(b'{"error":{"status":"RESOURCE_EXHAUSTED"}}'),
                )
            return FakeResponse()

    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.harness.adapters.gemini._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", lambda *args, **kwargs: Proc())
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.build_opener", lambda *args: FakeOpener())
    monkeypatch.setattr("getinfo.intelligence.ai_agents.time.sleep", lambda _: None)
    monkeypatch.setenv("GETINFO_VERTEX_RETRIES", "2")
    monkeypatch.setenv("GCP_PROJECT_ID", "vertex-retry-test-project")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")

    result = run_ai_json_agent(
        agent_id="vertex_retry_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="vertex_retry_run",
        mode="vertex_gemini",
        fallback={"summary": "fallback"},
    )

    assert result["summary"] == "retry ok"
    assert len(attempts) == 2


def test_ai_json_agent_rejects_non_json_text_instead_of_synthesizing_pass(
    tmp_path: Path,
    monkeypatch,
) -> None:
    class Proc:
        returncode = 0
        stdout = "vertex-token\n"
        stderr = ""

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": "Research analysis with a concrete experiment. Source: https://example.com/paper"}
                                ]
                            }
                        }
                    ]
                }
            ).encode("utf-8")

    class FakeOpener:
        def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", lambda *args, **kwargs: Proc())
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.build_opener", lambda *args: FakeOpener())
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")

    result = run_ai_json_agent(
        agent_id="vertex_repair_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"required_fields": ["answer_markdown", "source_urls", "uncertainty"]},
        artifact_dir=tmp_path,
        run_id="vertex_repair_run",
        mode="vertex_gemini",
        fallback={"answer_markdown": ""},
    )

    assert result["answer_markdown"] == ""
    assert result["_ai"]["status"] == "fallback"
    trace = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert "raw_text_to_contract" not in trace
    assert "ai_agent.failed_fallback" in trace


def test_ai_json_agent_rejects_json_missing_required_contract_fields(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "getinfo.harness.adapters.codex_cli.call_codex_transport",
        lambda *args, **kwargs: {
            "provider": "codex",
            "model": "fixture",
            "json": {"unrelated": "not the requested result"},
            "raw_text": '{"unrelated":"not the requested result"}',
        },
    )
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.shutil.which",
        lambda name, **kwargs: "/bin/codex" if name == "codex" else None,
    )
    monkeypatch.setenv("GETINFO_CODEX_READINESS_SMOKE", "0")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")

    result = run_ai_json_agent(
        agent_id="strict_legacy_contract",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="strict_legacy_contract",
        mode="codex",
        fallback={"summary": "fallback"},
    )

    assert result["summary"] == "fallback"
    assert result["_ai"]["status"] == "fallback"


def test_legacy_contract_schema_preserves_nested_property_types() -> None:
    schema = _legacy_contract_json_schema(
        {
            "required_fields": ["status", "semantic_score", "dispatch_tasks"],
            "properties": {
                "status": "string",
                "semantic_score": "number",
                "dispatch_tasks": "array",
            },
        }
    )

    assert schema["properties"] == {
        "status": {"type": "string"},
        "semantic_score": {"type": "number"},
        "dispatch_tasks": {"type": "array"},
    }


def test_worker_output_schema_deduplicates_shared_and_task_required_fields() -> None:
    contract = _worker_output_contract(
        {
            "require_context_receipt": True,
            "required_output_fields": [
                "context_receipt",
                "summary",
                "evidence_ids",
                "uncertainty",
                "summary",
            ],
        }
    )
    schema = _legacy_contract_json_schema(contract)

    assert schema["required"] == [
        "context_id",
        "task_id",
        "evidence_ids",
        "claim_type",
        "uncertainty",
        "context_receipt",
        "summary",
    ]
    assert len(schema["required"]) == len(set(schema["required"]))


def test_explicit_json_schema_deduplicates_required_fields_recursively() -> None:
    schema = _legacy_contract_json_schema(
        {
            "type": "object",
            "required": ["result", "result"],
            "properties": {
                "result": {
                    "type": "object",
                    "required": ["summary", "summary"],
                    "properties": {"summary": {"type": "string"}},
                }
            },
        }
    )

    assert schema["required"] == ["result"]
    assert schema["properties"]["result"]["required"] == ["summary"]


def test_ai_json_agent_rejects_malformed_json_text(
    tmp_path: Path,
    monkeypatch,
) -> None:
    broken_json_text = "\n".join(
        [
            "{",
            '  "answer_markdown": "Deep neutral baseline",',
            '  "key_claims": ["claim 1", "claim 2", "claim 3", "claim 4", "claim 5"],',
            '  "research_hypotheses": ["h1", "h2", "h3"],',
            '  "experiment_ideas": ["e1", "e2"],',
            '  "missing_evidence": "missing benchmark",',
            '  "source_urls": ["https://example.com/a", "https://example.com/b"],',
            '  "uncertainty": "needs more evidence"',
            'needs more evidence"',
            "}",
        ]
    )

    class Proc:
        returncode = 0
        stdout = "vertex-token\n"
        stderr = ""

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"candidates": [{"content": {"parts": [{"text": broken_json_text}]}}]}).encode("utf-8")

    class FakeOpener:
        def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", lambda *args, **kwargs: Proc())
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.build_opener", lambda *args: FakeOpener())
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")

    result = run_ai_json_agent(
        agent_id="vertex_json_repair_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"required_fields": ["answer_markdown", "key_claims", "research_hypotheses", "experiment_ideas", "missing_evidence", "source_urls", "uncertainty"]},
        artifact_dir=tmp_path,
        run_id="vertex_json_repair_run",
        mode="vertex_gemini",
        fallback={"answer_markdown": ""},
    )

    assert result["answer_markdown"] == ""
    assert result["_ai"]["status"] == "fallback"


def test_ai_json_agent_uses_explicit_gemini_env_without_tracing_secret(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("GEMINI_API_KEY=secret-gemini-key\nGETINFO_GEMINI_API_MODEL=gemini-2.5-flash\n", encoding="utf-8")
    requests: list[urllib.request.Request] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": '{"summary": "gemini api key ok"}'}]}}
                    ]
                }
            ).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        assert timeout == 77.0
        assert request.get_header("X-goog-api-key") == "secret-gemini-key"
        return FakeResponse()

    monkeypatch.setenv("GETINFO_ENV_FILE", str(env_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_GEMINI_API_MODEL", raising=False)
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)
    runtime_env = read_runtime_env_files(
        repo_root=tmp_path,
        base_env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_ALLOW_TEST_PROVIDER_NETWORK": "1",
            "GETINFO_ENV_FILE": str(env_path),
        },
    )["environment"]

    result = run_ai_json_agent(
        agent_id="gemini_api_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="gemini_api_run",
        mode="gemini_api",
        fallback={"summary": "fallback"},
        timeout=77.0,
        env=runtime_env,
    )

    trace_text = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert result["summary"] == "gemini api key ok"
    assert result["_ai"]["provider"] == "gemini_api_key"
    assert result["_ai"]["model"] == "gemini-2.5-flash"
    assert "models/gemini-2.5-flash:generateContent" in requests[0].full_url
    assert "secret-gemini-key" not in trace_text


def test_ai_json_agent_uses_explicit_runtime_secret_env_from_getinfo_home(tmp_path: Path, monkeypatch) -> None:
    runtime_home = tmp_path / "runtime"
    env_path = runtime_home / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text(
        "GEMINI_API_KEY=runtime-secret-gemini-key\nGETINFO_GEMINI_API_MODEL=gemini-2.5-pro\n",
        encoding="utf-8",
    )
    requests: list[urllib.request.Request] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {"candidates": [{"content": {"parts": [{"text": '{"summary": "runtime env ok"}'}]}}]}
            ).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        assert request.get_header("X-goog-api-key") == "runtime-secret-gemini-key"
        return FakeResponse()

    monkeypatch.delenv("GETINFO_ENV_FILE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_GEMINI_API_MODEL", raising=False)
    monkeypatch.setenv("GETINFO_HOME", str(runtime_home))
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)
    runtime_env = read_runtime_env_files(
        repo_root=tmp_path,
        base_env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_ALLOW_TEST_PROVIDER_NETWORK": "1",
            "GETINFO_HOME": str(runtime_home),
        },
    )["environment"]

    result = run_ai_json_agent(
        agent_id="gemini_api_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="runtime_env_gemini_run",
        mode="gemini_api",
        fallback={"summary": "fallback"},
        env=runtime_env,
    )

    trace_text = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert result["summary"] == "runtime env ok"
    assert result["_ai"]["provider"] == "gemini_api_key"
    assert result["_ai"]["model"] == "gemini-2.5-pro"
    assert "runtime-secret-gemini-key" not in trace_text


def test_ai_json_agent_dynamic_vertex_route_uses_configured_model(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "agents": {
                    "gemini_role_experiment": {
                        "provider": "vertex_gemini",
                        "model": "gemini-3.1-pro-preview",
                        "timeout": 55,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    requests: list[urllib.request.Request] = []

    class Proc:
        returncode = 0
        stdout = "vertex-token\n"
        stderr = ""

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"candidates": [{"content": {"parts": [{"text": '{"summary": "route model ok"}'}]}}]}).encode("utf-8")

    class FakeOpener:
        def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
            requests.append(request)
            assert timeout == 55.0
            return FakeResponse()

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GCP_PROJECT_ID", "project-test")
    monkeypatch.setenv("GCP_LOCATION", "global")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.harness.adapters.gemini._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", lambda *args, **kwargs: Proc())
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.build_opener", lambda *args: FakeOpener())
    monkeypatch.delenv("GEMINI_VERTEX_MODEL", raising=False)
    monkeypatch.delenv("GETINFO_VERTEX_GEMINI_MODEL", raising=False)

    result = run_ai_json_agent(
        agent_id="gemini_role_experiment",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="dynamic_vertex_route",
        mode="dynamic",
        fallback={"summary": "fallback"},
    )

    assert result["summary"] == "route model ok"
    assert "models/gemini-3.1-pro-preview:generateContent" in requests[0].full_url
    assert result["_ai"]["model"] == "gemini-3.1-pro-preview"


def test_ai_json_agent_dynamic_route_uses_cpa_responses(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high", "api_style": "responses"},
                "agents": {
                    "research_problem_reframer_agent": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.5-pro",
                        "api_style": "responses",
                        "timeout": 42,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    requests: list[urllib.request.Request] = []
    timeouts: list[float] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"output_text": '{"summary": "cpa responses ok"}'}).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        timeouts.append(timeout)
        return FakeResponse()

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("CPA_API_KEY", "unit-test-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1/")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)

    result = run_ai_json_agent(
        agent_id="research_problem_reframer_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="cpa_responses_run",
        mode="dynamic",
        fallback={"summary": "fallback"},
    )

    body = json.loads(requests[0].data.decode("utf-8"))  # type: ignore[union-attr]
    trace = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert requests[0].full_url == "https://cpa.example/v1/responses"
    assert body["model"] == "gpt-5.5-pro"
    assert body["input"]
    assert body["text"]["format"] == {
        "type": "json_schema",
        "name": "getinfo_agent_output",
        "schema": {
            "type": "object",
            "required": ["summary"],
            "properties": {"summary": {"type": "string"}},
            "additionalProperties": True,
        },
        "strict": False,
    }
    assert requests[0].get_header("Authorization") == "Bearer unit-test-token"
    assert timeouts == [42.0]
    assert result["summary"] == "cpa responses ok"
    assert result["_ai"]["provider"] == "cpa_chatgpt"
    assert result["_ai"]["model"] == "gpt-5.5-pro"
    assert result["_ai"]["api_style"] == "responses"
    assert "unit-test-token" not in trace
    assert "Evidence pack" not in trace


def test_dynamic_route_applies_reasoning_effort_timeout_floor(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "model_usage_policy": {
                    "reasoning_timeout_seconds": {"high": 360, "xhigh": 600, "max": 900}
                },
                "agents": {
                    "agent_output_quality_critic": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "reasoning_effort": "max",
                        "api_style": "responses",
                        "timeout": 300,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    timeouts: list[float] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"output_text": '{"summary": "deep critic ok"}'}).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        timeouts.append(timeout)
        return FakeResponse()

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("CPA_API_KEY", "unit-test-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1/")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)

    result = run_ai_json_agent(
        agent_id="agent_output_quality_critic",
        task="Critique the artifact.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="reasoning_timeout_floor",
        mode="dynamic",
        fallback={"summary": "fallback"},
    )

    assert result["summary"] == "deep critic ok"
    assert timeouts == [900.0]


def test_ai_json_agent_unwraps_record_insight_container(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high", "api_style": "responses"},
                "agents": {
                    "record_research_invention_agent": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.5-high",
                        "api_style": "responses",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "output_text": json.dumps(
                        {
                            "record_insight": {
                                "reader_brief": {"core_judgment": "wrapped ok"},
                                "mechanism_explanation": "mechanism",
                            }
                        }
                    )
                }
            ).encode("utf-8")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("CPA_API_KEY", "unit-test-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1/")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", lambda *_args, **_kwargs: FakeResponse())

    result = run_ai_json_agent(
        agent_id="record_research_invention_agent",
        task="Return wrapped JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"required_fields": ["reader_brief", "mechanism_explanation"]},
        artifact_dir=tmp_path,
        run_id="wrapped_record_insight",
        mode="dynamic",
        fallback={},
    )

    assert result["reader_brief"]["core_judgment"] == "wrapped ok"
    assert result["mechanism_explanation"] == "mechanism"
    assert result["_ai"]["repair"] == "unwrap:record_insight"


def test_ai_json_agent_dynamic_provider_chain_falls_back_to_gemini_api(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt", "gemini_api_key"],
                    "models": {"cpa_chatgpt": "gpt-5.5-high", "gemini_api_key": "gemini-2.5-pro"},
                    "timeout": 33,
                }
            }
        ),
        encoding="utf-8",
    )
    requests: list[urllib.request.Request] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {"candidates": [{"content": {"parts": [{"text": '{"summary": "chain gemini ok"}'}]}}]}
            ).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        assert timeout == 33.0
        return FakeResponse()

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_CPA_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)

    result = run_ai_json_agent(
        agent_id="expert_lens_worker",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="dynamic_provider_chain",
        mode="dynamic",
        fallback={"summary": "fallback"},
    )

    trace_text = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert result["summary"] == "chain gemini ok"
    assert result["_ai"]["provider"] == "gemini_api_key"
    assert result["_ai"]["model"] == "gemini-2.5-pro"
    assert "models/gemini-2.5-pro:generateContent" in requests[0].full_url
    assert "secret-gemini-key" not in trace_text


def test_dynamic_agent_retries_transient_cpa_failure_before_fallback(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt"],
                    "models": {"cpa_chatgpt": "gpt-5.6-sol"},
                    "timeout": 33,
                }
            }
        ),
        encoding="utf-8",
    )
    calls: list[int] = []

    def flaky_generate(self: Any, request: Any) -> ModelResponse:
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            return ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-5.6-sol",
                error_type="http_502",
            )
        return ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-5.6-sol",
            output={"summary": "recovered after transient failure"},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        flaky_generate,
    )

    result = run_ai_json_agent(
        agent_id="transient_retry_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="transient_retry",
        mode="dynamic",
        fallback={"summary": "fallback"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_MODEL_TRANSIENT_RETRIES": "1",
            "GETINFO_MODEL_RETRY_BACKOFF_SECONDS": "0",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "CPA_API_KEY": "test-cpa",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
    )

    trace_text = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert result["summary"] == "recovered after transient failure"
    assert result["_ai"]["provider"] == "cpa_chatgpt"
    assert calls == [1, 2]
    assert "ai_agent.provider_transient_retry" in trace_text


def test_dynamic_agent_traces_content_free_structured_output_diagnostics(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt"],
                    "models": {"cpa_chatgpt": "gpt-5.6-sol"},
                    "timeout": 33,
                }
            }
        ),
        encoding="utf-8",
    )
    diagnostics = {
        "missing_required_fields": ["experiment"],
        "present_required_fields": ["claims", "operator_id"],
        "invalid_fields": [{"field": "claims", "validator": "type"}],
        "observed_json_sha256": "a" * 64,
        "observed_json_bytes": 321,
    }

    def invalid_generate(self: Any, request: Any) -> ModelResponse:
        return ModelResponse(
            status="failed",
            provider="cpa_chatgpt",
            model="gpt-5.6-sol",
            error_type="invalid_structured_output",
            metadata={
                "provider_request_id": "provider-request-123",
                "structured_output_diagnostics": diagnostics,
                "raw_text_sha256": "b" * 64,
                "raw_text_bytes": 456,
            },
        )

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("CPA_API_KEY", "secret-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1")
    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        invalid_generate,
    )

    result = run_ai_json_agent(
        agent_id="expert_lens_worker",
        task="Return the governed contribution.",
        evidence_pack={"evidence": ["secret claim"]},
        output_contract={"required_fields": ["operator_id", "claims", "experiment"]},
        artifact_dir=tmp_path,
        run_id="structured_output_diagnostics",
        mode="dynamic",
        fallback={},
    )

    trace_items = [
        json.loads(line)
        for line in (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    retry = next(item for item in trace_items if item["event"] == "ai_agent.provider_retry")
    assert retry["structured_output_diagnostics"] == diagnostics
    assert retry["provider_request_id"] == "provider-request-123"
    assert retry["raw_text_sha256"] == "b" * 64
    assert retry["raw_text_bytes"] == 456
    assert result["_ai"]["status"] == "fallback"
    assert "secret claim" not in json.dumps(trace_items, sort_keys=True)


def test_dynamic_agent_transient_retries_share_one_total_wall_clock_budget(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt"],
                    "models": {"cpa_chatgpt": "gpt-5.6-sol"},
                    "timeout": 0.2,
                }
            }
        ),
        encoding="utf-8",
    )
    calls: list[int] = []

    def slow_retry_generate(self: Any, request: Any) -> ModelResponse:
        calls.append(len(calls) + 1)
        time.sleep(0.15)
        if len(calls) == 1:
            return ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-5.6-sol",
                error_type="http_502",
            )
        return ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-5.6-sol",
            output={"summary": "late retry must not escape the total budget"},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        slow_retry_generate,
    )

    started = time.monotonic()
    result = run_ai_json_agent(
        agent_id="transient_budget_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="transient_budget",
        mode="dynamic",
        fallback={"summary": "fallback"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_MODEL_TRANSIENT_RETRIES": "1",
            "GETINFO_MODEL_RETRY_BACKOFF_SECONDS": "0",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "CPA_API_KEY": "test-cpa",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
    )
    elapsed = time.monotonic() - started

    assert result["summary"] == "fallback"
    assert result["_ai"]["error"] == "timeout"
    assert calls == [1, 2]
    assert elapsed < 0.28


def test_private_dynamic_failure_cannot_cross_provider_egress(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt", "gemini_api_key"],
                    "models": {
                        "cpa_chatgpt": "cpa-private",
                        "gemini_api_key": "gemini-fallback",
                    },
                },
                "egress_policy": {
                    "public": {
                        "allowed_providers": [
                            "cpa_chatgpt",
                            "gemini_api_key",
                        ],
                        "allow_cross_provider_fallback": True,
                    },
                    "private_personalized": {
                        "allowed_providers": ["cpa_chatgpt", "codex"],
                        "allow_cross_provider_fallback": False,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    calls: list[str] = []

    def cpa_generate(self: Any, request: Any) -> ModelResponse:
        calls.append("cpa")
        return ModelResponse(
            status="failed",
            provider="cpa_chatgpt",
            model="cpa-private",
            error_type="upstream_failure",
        )

    def gemini_generate(self: Any, request: Any) -> ModelResponse:
        calls.append("gemini")
        return ModelResponse(
            status="completed",
            provider="gemini_api_key",
            model="gemini-fallback",
            output={"summary": "must never be reached"},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        cpa_generate,
    )
    monkeypatch.setattr(
        "getinfo.harness.adapters.gemini.GeminiDriver.generate_json",
        gemini_generate,
    )

    result = run_ai_json_agent(
        agent_id="private_research_agent",
        task="Analyze private evidence.",
        evidence_pack={
            "privacy_scope": "private_personalized",
            "source_documents": [{"text": "private fixture"}],
        },
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="private_egress",
        mode="dynamic",
        fallback={"summary": "blocked safely"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "CPA_API_KEY": "test-cpa",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GEMINI_API_KEY": "test-gemini",
        },
    )

    assert result["summary"] == "blocked safely"
    assert result["_ai"]["status"] == "fallback"
    assert calls == ["cpa"], result


def test_production_dynamic_request_requires_prior_live_smoke_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-test",
                        "reasoning_tier": "high",
                        "context_tokens": 200000,
                    }
                },
                "capability_routes": {
                    "basic_json": {
                        "minimum_reasoning_tier": "high",
                        "requires_structured_output": True,
                    }
                },
                "default": {
                    "provider_chain": ["cpa_chatgpt"],
                    "capability_route": "basic_json",
                },
            }
        ),
        encoding="utf-8",
    )
    calls: list[str] = []

    def forbidden_generate(self: Any, request: Any) -> ModelResponse:
        calls.append("provider")
        raise AssertionError("private request must not become the smoke probe")

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        forbidden_generate,
    )

    result = run_ai_json_agent(
        agent_id="paper_research_agent",
        task="Analyze evidence.",
        evidence_pack={"privacy_scope": "public", "evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="live_receipt_gate",
        mode="dynamic",
        fallback={"summary": "blocked safely"},
        env={
            "GETINFO_ENV": "production",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "GETINFO_MODEL_HEALTH_FILE": str(tmp_path / "health.json"),
            "CPA_API_KEY": "configured-only",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
    )

    assert result["summary"] == "blocked safely"
    assert "model_route_blocked" in result["_ai"]["error"]
    assert calls == []


def test_dynamic_route_uses_declared_cross_provider_capabilities(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_mid": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "cpa-mid",
                        "reasoning_tier": "mid",
                        "context_tokens": 200000,
                    },
                    "gemini_high": {
                        "adapter": "gemini",
                        "provider": "gemini_api_key",
                        "model": "gemini-high",
                        "reasoning_tier": "high",
                        "context_tokens": 1000000,
                    },
                },
                "capability_routes": {
                    "deep": {
                        "minimum_reasoning_tier": "high",
                        "requires_structured_output": True,
                    }
                },
                "default": {
                    "provider_chain": ["cpa_chatgpt", "gemini_api_key"],
                    "capability_route": "deep",
                    "timeout": 30,
                },
            }
        ),
        encoding="utf-8",
    )
    calls: list[str] = []

    def cpa_generate(*args: Any, **kwargs: Any) -> ModelResponse:
        calls.append("cpa")
        raise AssertionError("incompatible CPA mid model must not be called")

    def gemini_generate(self: Any, request: Any) -> ModelResponse:
        calls.append("gemini")
        return ModelResponse(
            status="completed",
            provider="gemini_api_key",
            model="gemini-high",
            output={"summary": "capability routed"},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        cpa_generate,
    )
    monkeypatch.setattr(
        "getinfo.harness.adapters.gemini.GeminiDriver.generate_json",
        gemini_generate,
    )

    result = run_ai_json_agent(
        agent_id="capability_routed_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="capability_route",
        mode="dynamic",
        fallback={"summary": "fallback"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "CPA_API_KEY": "test-cpa",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GEMINI_API_KEY": "test-gemini",
        },
    )

    assert result["summary"] == "capability routed"
    assert result["_ai"]["provider"] == "gemini_api_key"
    assert calls == ["gemini"]


def test_ai_json_agent_dynamic_route_uses_cpa_chat_completions(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider": "cpa_chatgpt",
                    "model": "gpt-5.5-high",
                    "api_style": "chat_completions",
                    "reasoning_effort": "max",
                }
            }
        ),
        encoding="utf-8",
    )
    requests: list[urllib.request.Request] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(
                {
                    "choices": [
                        {"message": {"content": '{"summary": "cpa chat ok", "confidence": 0.9}'}}
                    ]
                }
            ).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        assert timeout == 120.0
        return FakeResponse()

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("CPA_API_KEY", "unit-test-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)

    result = run_ai_json_agent(
        agent_id="unconfigured_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string", "confidence": "number"},
        artifact_dir=tmp_path,
        run_id="cpa_chat_run",
        mode="dynamic",
        fallback={"summary": "fallback"},
    )

    body = json.loads(requests[0].data.decode("utf-8"))  # type: ignore[union-attr]
    assert requests[0].full_url == "https://cpa.example/v1/chat/completions"
    assert body["model"] == "gpt-5.5"
    assert body["messages"][0]["role"] == "user"
    assert body["messages"][0]["content"]
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "getinfo_agent_output",
            "schema": {
                "type": "object",
                "required": ["summary", "confidence"],
                "properties": {
                    "summary": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "additionalProperties": True,
            },
            "strict": False,
        },
    }
    assert body["reasoning_effort"] == "max"
    assert result["summary"] == "cpa chat ok"
    assert result["confidence"] == 0.9
    assert result["_ai"]["api_style"] == "chat_completions"
    assert result["_ai"]["requested_model"] == "gpt-5.5-high"
    assert result["_ai"]["model"] == "gpt-5.5"
    assert result["_ai"]["reasoning_effort"] == "max"
    trace_items = [
        json.loads(line)
        for line in (tmp_path / "ai-agents.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    completed = [item for item in trace_items if item.get("event") == "ai_agent.completed"]
    assert completed[-1]["reasoning_effort"] == "max"


def test_ai_json_agent_cpa_auto_falls_back_to_chat_completions(tmp_path: Path, monkeypatch) -> None:
    requests: list[urllib.request.Request] = []

    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"choices": [{"message": {"content": '{"summary": "fallback chat ok"}'}}]}).encode("utf-8")

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        requests.append(request)
        if request.full_url.endswith("/responses"):
            raise urllib.error.HTTPError(request.full_url, 404, "unsupported", {}, None)
        return FakeResponse()

    monkeypatch.setenv("CPA_API_KEY", "unit-test-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1")
    monkeypatch.setenv("GETINFO_CPA_MODEL", "gpt-5.5-high")
    monkeypatch.setenv("GETINFO_CPA_API_STYLE", "auto")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.delenv("GETINFO_RESEARCH_AGENTS_CONFIG", raising=False)
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", fake_urlopen)

    result = run_ai_json_agent(
        agent_id="synthesis_forecast_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="cpa_auto_run",
        mode="cpa_chatgpt",
        fallback={"summary": "fallback"},
    )

    assert [request.full_url for request in requests] == [
        "https://cpa.example/v1/responses",
        "https://cpa.example/v1/chat/completions",
    ]
    assert result["summary"] == "fallback chat ok"
    assert result["_ai"]["api_style"] == "chat_completions"


def test_ai_json_agent_records_started_and_hard_times_out_cpa_call(tmp_path: Path, monkeypatch) -> None:
    def slow_urlopen(request: urllib.request.Request, timeout: float) -> object:
        time.sleep(5)
        raise AssertionError("hard timeout should interrupt before this point")

    monkeypatch.setenv("CPA_API_KEY", "unit-test-token")
    monkeypatch.setenv("CPA_BASE_URL", "https://cpa.example/v1")
    monkeypatch.setenv("GETINFO_CPA_API_STYLE", "responses")
    monkeypatch.setenv("GETINFO_ALLOW_TEST_PROVIDER_NETWORK", "1")
    monkeypatch.delenv("GETINFO_RESEARCH_AGENTS_CONFIG", raising=False)
    monkeypatch.setattr("getinfo.intelligence.ai_agents.urllib.request.urlopen", slow_urlopen)

    result = run_ai_json_agent(
        agent_id="expert_lens_worker",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="hard_timeout_run",
        mode="cpa_chatgpt",
        fallback={"summary": "fallback"},
        timeout=0.1,
    )

    assert result["summary"] == "fallback"
    assert result["_ai"]["status"] == "fallback"
    assert result["_ai"]["error"] == "timeout"
    trace = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert '"event": "ai_agent.started"' in trace
    assert '"event": "ai_agent.failed_fallback"' in trace


def test_hard_timeout_applies_inside_worker_thread() -> None:
    from getinfo.intelligence.ai_agents import _with_hard_timeout

    release = threading.Event()
    outcome: list[str] = []

    def blocking_call() -> str:
        release.wait(timeout=5)
        return "completed"

    def run_in_worker() -> None:
        try:
            _with_hard_timeout("threaded-provider", 0.05, blocking_call)
        except TimeoutError:
            outcome.append("timeout")
        else:
            outcome.append("completed")

    worker = threading.Thread(target=run_in_worker)
    worker.start()
    worker.join(timeout=0.25)
    finished_within_budget = not worker.is_alive()
    release.set()
    worker.join(timeout=1)

    assert finished_within_budget is True
    assert outcome == ["timeout"]


def test_hard_timeout_cannot_be_swallowed_by_blocking_provider_stack() -> None:
    from getinfo.intelligence.ai_agents import _with_hard_timeout

    release = threading.Event()

    def provider_stack_that_catches_async_timeout() -> str:
        try:
            release.wait(timeout=5)
        except TimeoutError:
            # urllib/proxy compatibility layers may catch an asynchronous
            # TimeoutError and continue their own fallback path. The outer
            # wall-clock deadline must still release the contract runner.
            release.wait(timeout=5)
        return "completed"

    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            _with_hard_timeout(
                "provider-stack-catching-timeout",
                0.05,
                provider_stack_that_catches_async_timeout,
            )
    finally:
        release.set()

    assert time.monotonic() - started < 0.25


def test_ai_json_agent_dynamic_missing_cpa_key_skips_without_secret_trace(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps({"default": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_CPA_API_KEY", raising=False)

    result = run_ai_json_agent(
        agent_id="scientific_skeptic_agent",
        task="Return JSON.",
        evidence_pack={"private": "do not leak"},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="missing_cpa_key_run",
        mode="dynamic",
        fallback={"summary": "fallback"},
    )

    trace = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert result["summary"] == "fallback"
    assert result["_ai"]["status"] == "skipped_missing_credentials"
    assert result["_ai"]["provider"] == "cpa_chatgpt"
    assert "do not leak" not in trace
    assert "CPA_API_KEY" not in trace


def test_quality_checked_ai_agent_missing_model_key_does_not_reach_semantic_gate(
    tmp_path: Path, monkeypatch
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high"},
                "agents": {
                    "agent_output_quality_critic": {"provider": "cpa_chatgpt", "model": "gpt-5.5-xhigh"}
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_CPA_API_KEY", raising=False)

    result = run_quality_checked_ai_agent(
        agent_id="record_research_invention_agent",
        task="Deepen one signal into a research artifact.",
        evidence_pack={
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "signal evidence"}],
        },
        output_contract={"required_fields": ["summary", "experiment_blueprints", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="missing_critic_key_quality_run",
        mode="dynamic",
        fallback={
            "summary": (
                "This deterministic fallback is intentionally detailed enough to pass the structural gate, "
                "but it must not pass the semantic research gate without a live critic."
            ),
            "experiment_blueprints": [
                {
                    "title": "fallback experiment",
                    "dataset": "one source chunk and one baseline chunk",
                    "minimal_experiment": "compare a record-specific card against a baseline topic-only card",
                    "evaluation_metric": "topic mismatch rate and missing-evidence count",
                    "falsification_criteria": "no specificity improvement over the baseline",
                }
            ],
            "source_urls": ["https://example.com/signal"],
        },
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert result["_quality"]["status"] == "fail"
    assert "semantic_status" not in result["_quality"]
    assert "ai_execution_not_completed:skipped_missing_credentials" in result["_quality"]["blockers"]
    trace = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert "CPA_API_KEY" not in trace


def test_quality_checked_ai_agent_mode_off_skips_semantic_critic(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GETINFO_ENABLE_SEMANTIC_CRITIC", "1")

    result = run_quality_checked_ai_agent(
        agent_id="record_summary_agent",
        task="Summarize one already-collected source record.",
        evidence_pack={
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "grounded source evidence"}],
        },
        output_contract={"required_fields": ["summary", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="mode_off_quality_run",
        mode="off",
        fallback={
            "summary": "Grounded fallback summary from collected source evidence.",
            "source_urls": ["https://example.com/signal"],
        },
        min_total_text_chars=20,
        max_attempts=1,
    )

    assert result["_quality"]["status"] == "pass"
    assert "semantic_status" not in result["_quality"]
    trace = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert "agent_output_quality_critic" not in trace
    assert not (tmp_path / "agent-review").exists()


def test_quality_checked_primary_agent_receives_bounded_context_pack(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "workflow_policy": {
                    "context_allocation": {
                        "enabled": True,
                        "require_receipt": False,
                        "max_chars": 300,
                        "max_chunks": 2,
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GETINFO_ENABLE_SEMANTIC_CRITIC", "0")
    captured_packs: list[dict[str, Any]] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        captured_packs.append(kwargs["evidence_pack"])
        return {
            "summary": (
                "The selected evidence slice supports a bounded, source-grounded analysis without sending the "
                "entire local evidence inventory to the provider."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)
    global_evidence_ids = [f"ev_{index:03d}" for index in range(100)]
    chunks = [
        {
            "chunk_id": f"chunk_{index}",
            "document_id": f"doc_{index // 2}",
            "text": (f"chunk {index} grounded evidence " + "x" * 150),
            "source_url": f"https://example.com/source/{index}",
            "source_type": "paper",
            "evidence_ids": global_evidence_ids,
        }
        for index in range(8)
    ]

    result = run_quality_checked_ai_agent(
        agent_id="paper_research_agent",
        task="Explain the paper mechanism and evaluation evidence.",
        evidence_pack={
            "topic": {"id": "topic_context_budget", "title": "Context budget"},
            "evidence_ids": global_evidence_ids,
            "document_chunks": chunks,
        },
        output_contract={"required_fields": ["summary", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="bounded_primary_context_run",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert result["_quality"]["status"] == "pass"
    assert len(captured_packs) == 1
    model_pack = captured_packs[0]
    assert "document_chunks" not in model_pack
    assert "source_document_chunks" not in model_pack
    allocated = model_pack["primary_context_pack"]
    assert allocated["budget"]["used_chars"] <= 300
    assert allocated["budget"]["included_chunk_count"] <= 2
    assert all(len(chunk["evidence_ids"]) <= 8 for chunk in allocated["included_chunks"])
    assert len(json.dumps(model_pack, ensure_ascii=False)) < 8_000
    context_files = list((tmp_path / "agent-shared-context").glob("ctx_*.json"))
    assert len(context_files) == 1
    full_context = json.loads(context_files[0].read_text(encoding="utf-8"))
    assert len(full_context["document_chunks"]) == 8
    assert list((tmp_path / "agent-context-packs").glob("cp_*.json"))


def test_record_research_invention_agent_rejects_structured_but_abstract_output(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("GETINFO_ENABLE_SEMANTIC_CRITIC", "0")

    def fake_ai_json_agent(**_: Any) -> dict[str, Any]:
        return {
            "source_document_reading": {
                "chunk_count": 1,
                "key_claims": ["The source says the topic is important."],
            },
            "mechanism_explanation": (
                "This output has enough words to pass a shallow length check, but it does not provide a runnable "
                "dataset, evaluation metric, falsification criterion, or evidence-linked hypothesis."
            ),
            "research_problem_reframe": {
                "research_question": "How can this signal become a research project?"
            },
            "novelty_gap_map": {"gaps": ["Need more details."]},
            "method_transfer_candidates": [{"target_domain": "AI research"}],
            "invention_hypotheses": [{"title": "The idea may matter.", "claim": "It may be useful."}],
            "experiment_blueprints": [{"title": "Try an experiment."}],
            "failure_modes": [{"mode": "too shallow"}],
            "next_exploration_tasks": [{"task_type": "search", "query": "more evidence"}],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="record_research_invention_agent",
        task="Deepen this exact record.",
        evidence_pack={
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "signal evidence"}],
        },
        output_contract={
            "required_fields": [
                "source_document_reading",
                "mechanism_explanation",
                "research_problem_reframe",
                "novelty_gap_map",
                "method_transfer_candidates",
                "invention_hypotheses",
                "experiment_blueprints",
                "failure_modes",
                "next_exploration_tasks",
            ]
        },
        artifact_dir=tmp_path,
        run_id="abstract_record_invention_run",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert result["_quality"]["status"] == "fail"
    assert "experiment_blueprint_too_abstract" in result["_quality"]["blockers"]
    assert "invention_hypothesis_too_abstract" in result["_quality"]["blockers"]
    assert "method_transfer_too_abstract" in result["_quality"]["blockers"]


def test_strict_research_quality_checks_every_record_in_batch() -> None:
    result = evaluate_agent_output_quality(
        {
            "record_insights": [
                {
                    "normalized_event_id": "norm_deep",
                    "experiment_blueprints": [
                        {
                            "title": "Runnable experiment",
                            "dataset": "fixture set",
                            "evaluation_metric": "failure rate",
                            "minimal_experiment": "Run baseline and treatment.",
                            "falsification_criteria": "No measurable improvement.",
                        }
                    ],
                    "invention_hypotheses": [
                        {
                            "title": "Testable hypothesis",
                            "claim": "The treatment lowers failure rate.",
                            "evidence_ids": ["norm_deep"],
                            "confidence": 0.7,
                        }
                    ],
                    "method_transfer_candidates": [
                        {
                            "target_domain": "agent evaluation",
                            "how_to_try": "Transfer the verifier loop to a held-out agent trajectory fixture.",
                        }
                    ],
                },
                {
                    "normalized_event_id": "norm_shallow",
                    "experiment_blueprints": [{"title": "Try it"}],
                    "invention_hypotheses": [{"title": "It may work"}],
                    "method_transfer_candidates": [{"target_domain": "AI"}],
                },
            ]
        },
        required_fields=["record_insights"],
        min_total_text_chars=80,
        strict_research_quality=True,
    )

    assert result["status"] == "fail"
    assert "record_insights[1]:experiment_blueprint_too_abstract" in result["blockers"]
    assert "record_insights[1]:invention_hypothesis_too_abstract" in result["blockers"]
    assert "record_insights[1]:method_transfer_too_abstract" in result["blockers"]


def test_quality_gate_accepts_semantically_equivalent_experiment_schema(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("GETINFO_ENABLE_SEMANTIC_CRITIC", "0")

    def fake_ai_json_agent(**_: Any) -> dict[str, Any]:
        return {
            "topic_id": "topic_kernel_design_autoresearch",
            "topic_title": "Kernel Design AutoResearch",
            "lane_id": "experiment_designer_agent",
            "summary": "A grounded, falsifiable experiment program tied to the collected evidence.",
            "invention_hypotheses": [
                {
                    "title": "Verifier isolation reduces false promotion",
                    "testable_claim": "A fixed external verifier reduces false promotion versus self-review.",
                    "evidence_ids": ["chunk_signal"],
                    "confidence": 0.72,
                    "predicted_observation": "The held-out false-promotion rate decreases.",
                    "disconfirming_criteria": "No reduction under a fixed workload and baseline.",
                }
            ],
            "experiment_blueprints": [
                {
                    "title": "Fixed-baseline verifier ablation",
                    "dataset": "A frozen suite of 50 kernel optimization tasks.",
                    "metrics": ["false-promotion rate", "baseline-relative latency"],
                    "steps": ["Run the unchanged baseline once.", "Run the verifier-isolated variant."],
                    "falsification_criteria": "Reject when false promotion does not decrease.",
                    "compute_estimate": "One CPU hour plus one small GPU hour.",
                }
            ],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="experiment_designer_agent",
        task="Design grounded experiments.",
        evidence_pack={
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "signal evidence"}],
        },
        output_contract={
            "required_fields": [
                "topic_id",
                "topic_title",
                "lane_id",
                "summary",
                "invention_hypotheses",
                "experiment_blueprints",
            ]
        },
        artifact_dir=tmp_path,
        run_id="equivalent_experiment_schema_run",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert result["_quality"]["status"] == "pass"
    assert "experiment_blueprint_too_abstract" not in result["_quality"]["blockers"]
    assert "invention_hypothesis_too_abstract" not in result["_quality"]["blockers"]


def test_quality_checked_ai_agent_uses_semantic_critic_dispatch_with_shared_context(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "workflow_policy": {"max_dispatch_tasks": 3, "max_phases": 2},
                "worker_registry": {
                    "method_transfer_agent": {
                        "model_tier": "high",
                        "allowed_tools": ["read"],
                    }
                },
                "agents": {
                    "agent_output_quality_critic": {"provider": "cpa_chatgpt", "model": "gpt-5.5-xhigh"},
                    "method_transfer_agent": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high"},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        calls.append((str(kwargs["agent_id"]), kwargs))
        agent_id = kwargs["agent_id"]
        if agent_id == "agent_output_quality_critic":
            shared_context = kwargs["evidence_pack"]["shared_context"]
            assert shared_context["workflow_policy"]["max_dispatch_tasks"] == 3
            assert "method_transfer_agent" in shared_context["worker_registry"]
            if kwargs["evidence_pack"]["candidate_payload"].get("_dispatch"):
                return {
                    "status": "pass",
                    "semantic_score": 0.86,
                    "critic_findings": ["The dispatched method-transfer output now supplies a falsifiable experiment."],
                    "blockers": [],
                    "detail_requests": [],
                    "dispatch_tasks": [],
                    "_ai": {"status": "pass", "provider": "fixture"},
                }
            return {
                "status": "needs_dispatch",
                "semantic_score": 0.52,
                "critic_findings": ["The output has structure but needs method transfer depth."],
                "blockers": ["missing_method_transfer"],
                "detail_requests": ["Add a concrete cross-domain method transfer analysis."],
                "dispatch_tasks": [
                    {
                        "task_id": "task_method_transfer",
                        "worker_agent_id": "method_transfer_agent",
                        "model_tier": "high",
                        "objective": "Find a concrete method transfer path grounded in the paper evidence.",
                        "input_refs": [shared_context["evidence_ids"][0]],
                        "required_output_fields": ["method_transfer"],
                        "scope_limits": ["Use the shared context only."],
                        "non_goals": ["Do not create new tasks."],
                        "success_criteria": ["Name the source method, target domain, and validation experiment."],
                        "allowed_tools": ["read"],
                    }
                ],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        if agent_id == "method_transfer_agent":
            shared_context = kwargs["evidence_pack"]["shared_context"]
            task_packet = kwargs["evidence_pack"]["task_packet"]
            assert task_packet["context_pack_id"].startswith("cp_")
            assert task_packet["context_pack"]["included_chunks"]
            assert task_packet["require_context_receipt"] is False
            return {
                "context_id": shared_context["context_id"],
                "task_id": task_packet["task_id"],
                "evidence_ids": task_packet["input_refs"],
                "claim_type": "inference",
                "uncertainty": "The transfer path is plausible but needs a smoke-test benchmark.",
                "method_transfer": "Use the verifier loop from the proof signal as a search-and-check pattern for code optimization. Start with a small benchmark, compare direct generation against generate-verify-refine, and track pass@k plus verifier false positives.",
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "summary": "This fixture output has enough concrete detail about a proof-oriented AI research signal, including mechanism, background, experiment direction, and source grounding. It is intentionally long enough to pass the deterministic gate before the semantic critic asks for more method transfer detail.",
            "experiment_blueprints": [
                {
                    "name": "Generate-verify-refine smoke test",
                    "steps": ["collect tasks", "generate candidates", "run verifier", "compare pass@k"],
                }
            ],
            "implementation_path": "Build a small runner with candidate generation, verifier scoring, retry policy, and benchmark logging.",
            "source_urls": ["https://example.com/proof-signal"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="research_problem_reframer_agent",
        task="Analyze this proof signal.",
        evidence_pack={
            "topic": {"id": "topic_proof", "title": "AI proof search"},
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/proof-signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "proof signal evidence"}],
        },
        output_contract={
            "required_fields": ["summary", "experiment_blueprints", "implementation_path", "source_urls"],
        },
        artifact_dir=tmp_path,
        run_id="shared_context_quality_run",
        mode="dynamic",
        min_total_text_chars=120,
        max_attempts=1,
    )

    agent_ids = [agent_id for agent_id, _ in calls]
    assert agent_ids == [
        "research_problem_reframer_agent",
        "agent_output_quality_critic",
        "method_transfer_agent",
        "agent_output_quality_critic",
    ]
    assert result["_quality"]["status"] == "pass"
    assert result["_quality"]["semantic_status"] == "pass_after_dispatch"
    assert result["_dispatch"]["worker_outputs"][0]["context_id"].startswith("ctx_")
    assert result["_dispatch"]["worker_outputs"][0]["task_id"] == "task_method_transfer"
    context_files = list((tmp_path / "agent-shared-context").glob("ctx_*.json"))
    assert len(context_files) == 1
    trace = (tmp_path / "agent-dispatch" / f"{result['_dispatch']['context_id']}.jsonl").read_text(encoding="utf-8")
    assert "agent_dispatch.worker_completed" in trace


def test_quality_checked_ai_agent_can_defer_semantic_review_to_synthesis(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        calls.append(str(kwargs["agent_id"]))
        return {
            "summary": (
                "This source audit records the available primary evidence, the missing public source families, "
                "and the exact unresolved questions that must be sent to the exploration stage before synthesis."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="source_coverage_agent",
        task="Audit source coverage.",
        evidence_pack={
            "source_documents": [{"id": "ev_source", "url": "https://example.com/source"}],
            "document_chunks": [{"chunk_id": "chunk_source", "text": "source evidence"}],
        },
        output_contract={"required_fields": ["summary", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="deferred_semantic_review",
        mode="dynamic",
        semantic_review=False,
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert calls == ["source_coverage_agent"]
    assert result["_quality"]["status"] == "pass"


def test_quality_checked_ai_agent_can_forbid_model_only_dispatch(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        calls.append(agent_id)
        if agent_id == "agent_output_quality_critic":
            return {
                "status": "needs_dispatch",
                "semantic_score": 0.5,
                "critic_findings": ["A real public search is still required."],
                "blockers": ["missing_public_evidence"],
                "detail_requests": ["Send the gap to exploration.execute."],
                "dispatch_tasks": [
                    {
                        "task_id": "fake_search",
                        "worker_agent_id": "source_coverage_agent",
                        "model_tier": "high",
                        "objective": "Search for evidence.",
                        "input_refs": ["ev_source"],
                        "required_output_fields": ["sources"],
                        "scope_limits": ["Public sources only."],
                        "non_goals": ["Do not invent sources."],
                        "success_criteria": ["Return public evidence."],
                    }
                ],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "summary": (
                "This analysis identifies the missing source evidence and preserves the gap for the real "
                "exploration stage instead of pretending that an untooled model worker searched the web."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="deep_loop_synthesis_agent",
        task="Synthesize the current evidence.",
        evidence_pack={
            "source_documents": [{"id": "ev_source", "url": "https://example.com/source"}],
            "document_chunks": [{"chunk_id": "chunk_source", "text": "source evidence"}],
        },
        output_contract={"required_fields": ["summary", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="forbid_model_only_dispatch",
        mode="dynamic",
        allow_dispatch=False,
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert calls == ["deep_loop_synthesis_agent", "agent_output_quality_critic"]
    assert result["_quality"]["status"] == "fail"
    assert "dispatch_disabled_for_lane" in result["_quality"]["blockers"]


def test_no_dispatch_lane_tells_semantic_critic_to_review_in_place(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        calls.append(agent_id)
        if agent_id == "agent_output_quality_critic":
            assert kwargs["evidence_pack"]["dispatch_policy"] == {
                "allow_dispatch": False,
                "repair_mode": "in_place_only",
            }
            assert "Dispatch is disabled for this lane" in kwargs["task"]
            assert "dispatch_tasks must be an empty list" in kwargs["task"]
            assert kwargs["output_contract"]["properties"]["dispatch_tasks"] == []
            assert "workflow_plan" not in kwargs["output_contract"]["properties"]
            return {
                "status": "pass",
                "semantic_score": 0.96,
                "critic_findings": [
                    "The synthesis is specific, evidence-grounded, and complete for this lane."
                ],
                "blockers": [],
                "detail_requests": [],
                "dispatch_tasks": [],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "summary": (
                "The synthesis explains the mechanism, identifies the bounded evidence gap, and records "
                "a falsifiable next check without pretending that a model-only worker searched the web."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="deep_loop_synthesis_agent",
        task="Synthesize the current evidence.",
        evidence_pack={
            "source_documents": [{"id": "ev_source", "url": "https://example.com/source"}],
            "document_chunks": [{"chunk_id": "chunk_source", "text": "source evidence"}],
        },
        output_contract={"required_fields": ["summary", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="no_dispatch_review_in_place",
        mode="dynamic",
        allow_dispatch=False,
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert calls == ["deep_loop_synthesis_agent", "agent_output_quality_critic"]
    assert result["_quality"]["status"] == "pass"
    assert result["_quality"]["semantic_score"] == 0.96


def test_semantic_critic_reviews_gate_lane_against_its_own_contract(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        calls.append(agent_id)
        if agent_id == "agent_output_quality_critic":
            review_profile = kwargs["evidence_pack"]["review_profile"]
            assert review_profile["profile"] == "lane_contract"
            assert review_profile["required_fields"] == [
                "topic_id",
                "lane_id",
                "summary",
                "gaps",
                "needs_research",
                "next_action",
            ]
            assert "gap_specificity" in review_profile["applicable_dimensions"]
            assert "hypothesis_quality" in review_profile["deferred_dimensions"]
            assert "experiment_specificity" in review_profile["deferred_dimensions"]
            return {
                "status": "pass",
                "semantic_score": 0.9,
                "critic_findings": [
                    "The gate names concrete evidence gaps and routes them to the real exploration stage."
                ],
                "blockers": [],
                "detail_requests": [],
                "dispatch_tasks": [],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "topic_id": "topic_agent_runtime",
            "lane_id": "deep_loop_critique_agent",
            "summary": (
                "The current evidence is not ready for synthesis because the public repository, contest results, "
                "benchmark definitions, and reproduction conditions have not yet been collected."
            ),
            "gaps": ["public repository", "official benchmark results"],
            "needs_research": True,
            "next_action": "execute_exploration_tasks",
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="deep_loop_critique_agent",
        task="Critique whether this topic is ready for synthesis or needs another search/backfill loop.",
        evidence_pack={
            "topic": {"id": "topic_agent_runtime", "title": "Agent Runtime"},
            "source_documents": [{"id": "ev_source", "url": "https://example.com/source"}],
            "document_chunks": [{"chunk_id": "chunk_source", "text": "source evidence"}],
        },
        output_contract={
            "required_fields": [
                "topic_id",
                "lane_id",
                "summary",
                "gaps",
                "needs_research",
                "next_action",
            ]
        },
        artifact_dir=tmp_path,
        run_id="lane_contract_semantic_review",
        mode="dynamic",
        allow_dispatch=False,
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert calls == ["deep_loop_critique_agent", "agent_output_quality_critic"]
    assert result["_quality"]["status"] == "pass"


def test_quality_checked_ai_agent_routes_worker_child_workflow_through_orchestrator(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "workflow_policy": {
                    "max_dispatch_tasks": 5,
                    "max_phases": 4,
                    "max_child_depth": 2,
                    "max_child_tasks_per_worker": 2,
                    "allow_worker_child_workflows": True,
                    "require_child_workflow_orchestrator": True,
                },
                "worker_registry": {
                    "paper_research_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                    "experiment_designer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                },
                "agents": {
                    "agent_output_quality_critic": {"provider": "cpa_chatgpt", "model": "gpt-5.5-xhigh"},
                    "child_workflow_orchestrator": {"provider": "cpa_chatgpt", "model": "gpt-5.5-xhigh"},
                    "paper_research_agent": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high"},
                    "experiment_designer_agent": {"provider": "cpa_chatgpt", "model": "gpt-5.5-high"},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    calls: list[str] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        calls.append(agent_id)
        if agent_id == "agent_output_quality_critic":
            shared_context = kwargs["evidence_pack"]["shared_context"]
            if kwargs["evidence_pack"]["candidate_payload"].get("_dispatch"):
                return {
                    "status": "pass",
                    "semantic_score": 0.9,
                    "critic_findings": ["The parent and orchestrated child workers now provide a concrete ablation."],
                    "blockers": [],
                    "detail_requests": [],
                    "dispatch_tasks": [],
                    "_ai": {"status": "pass", "provider": "fixture"},
                }
            return {
                "status": "needs_dispatch",
                "semantic_score": 0.52,
                "critic_findings": ["Need paper-level mechanism before synthesis."],
                "workflow_plan": {
                    "workflow_id": "wf_ai_lane_parent",
                    "phases": [
                        {
                            "phase_id": "paper",
                            "tasks": [
                                {
                                    "task_id": "task_paper",
                                    "worker_agent_id": "paper_research_agent",
                                    "model_tier": "high",
                                    "objective": "Extract mechanism and request an experiment if needed.",
                                    "input_refs": [shared_context["evidence_ids"][0]],
                                    "required_output_fields": ["paper_findings"],
                                    "scope_limits": ["Use shared context only."],
                                    "non_goals": ["Do not create independent context."],
                                    "success_criteria": ["Return mechanism and bounded child request."],
                                    "allowed_tools": ["read"],
                                }
                            ],
                        }
                    ],
                },
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        if agent_id == "paper_research_agent":
            shared_context = kwargs["evidence_pack"]["shared_context"]
            task_packet = kwargs["evidence_pack"]["task_packet"]
            return {
                "context_id": shared_context["context_id"],
                "task_id": task_packet["task_id"],
                "evidence_ids": task_packet["input_refs"],
                "claim_type": "analysis",
                "uncertainty": "medium",
                "paper_findings": {"mechanism": "The method needs an ablation to test transfer."},
                "child_workflow_request": {
                    "workflow_id": "wf_worker_requested_child",
                    "phases": [
                        {
                            "phase_id": "experiment",
                            "tasks": [
                                {
                                    "task_id": "task_bad_child",
                                    "worker_agent_id": "experiment_designer_agent",
                                    "model_tier": "high",
                                    "objective": "Design something.",
                                    "input_refs": task_packet["input_refs"],
                                    "required_output_fields": ["experiment_blueprint"],
                                    "scope_limits": ["Use shared context only."],
                                    "non_goals": ["Do not invent datasets."],
                                    "success_criteria": ["Return an experiment."],
                                    "allowed_tools": ["read"],
                                }
                            ],
                        }
                    ],
                },
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        if agent_id == "child_workflow_orchestrator":
            requested = kwargs["evidence_pack"]["requested_child_workflow"]
            assert requested["workflow_id"] == "wf_worker_requested_child"
            return {
                "status": "approved_rewritten",
                "reason": "Rewrite vague child task into a concrete ablation blueprint task.",
                "workflow_plan": {
                    "workflow_id": "wf_approved_child",
                    "phases": [
                        {
                            "phase_id": "experiment",
                            "tasks": [
                                {
                                    "task_id": "task_child_experiment",
                                    "worker_agent_id": "experiment_designer_agent",
                                    "model_tier": "high",
                                    "objective": "Design the ablation with data, code, metric, and falsification.",
                                    "input_refs": ["ev_signal"],
                                    "required_output_fields": ["experiment_blueprint"],
                                    "scope_limits": ["Use shared context only."],
                                    "non_goals": ["Do not invent datasets."],
                                    "success_criteria": ["Specify data, code, metric, and falsification."],
                                    "allowed_tools": ["read"],
                                }
                            ],
                        }
                    ],
                },
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        if agent_id == "experiment_designer_agent":
            shared_context = kwargs["evidence_pack"]["shared_context"]
            task_packet = kwargs["evidence_pack"]["task_packet"]
            return {
                "context_id": shared_context["context_id"],
                "task_id": task_packet["task_id"],
                "evidence_ids": task_packet["input_refs"],
                "claim_type": "analysis",
                "uncertainty": "medium",
                "experiment_blueprint": {
                    "dataset": "small proof/code fixture",
                    "code_plan": "compare baseline generation with generate-verify-refine",
                    "metric": "pass@k and verifier false-positive rate",
                    "falsification": "no lift over baseline or high verifier false positives",
                },
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "summary": "This fixture output is long enough to pass deterministic checks before the semantic critic requests paper-level and experiment-level child workflow expansion.",
            "experiment_blueprints": [{"name": "placeholder experiment"}],
            "source_urls": ["https://example.com/signal"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="research_problem_reframer_agent",
        task="Analyze this signal with child workflow.",
        evidence_pack={
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "signal evidence"}],
        },
        output_contract={"required_fields": ["summary", "experiment_blueprints", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="child_workflow_ai_lane_run",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert calls == [
        "research_problem_reframer_agent",
        "agent_output_quality_critic",
        "paper_research_agent",
        "child_workflow_orchestrator",
        "experiment_designer_agent",
        "agent_output_quality_critic",
    ]
    assert result["_quality"]["status"] == "pass"
    assert result["_dispatch"]["child_orchestration_count"] == 1
    assert result["_dispatch"]["child_orchestrations"][0]["status"] == "approved_rewritten"
    assert result["_dispatch"]["worker_outputs"][1]["_workflow"]["workflow_id"] == "wf_approved_child"


def test_daily_heavy_contract_uses_dynamic_ai_mode_for_deep_steps() -> None:
    contract = json.loads(Path("contracts/daily-heavy-intelligence.yaml").read_text(encoding="utf-8"))
    deep_step_types = {
        "research_expansion.mine",
        "research_invention.mine",
        "exploration.execute",
        "daily_heavy.analyze",
    }
    actual = {
        step["type"]: step.get("ai_mode")
        for step in contract["steps"]
        if step.get("type") in deep_step_types
    }
    assert actual
    assert set(actual) == deep_step_types
    assert set(actual.values()) == {"dynamic"}


def test_exploration_loop_uses_research_task_spec_provider_hints_and_opportunity_gaps() -> None:
    task = {
        "id": "task_opportunity_spec",
        "topic_id": "topic_developer_opportunities",
        "task_type": "opportunity_search",
        "query": "AI student developer grants",
        "privacy_scope": "public",
        "task_json": json.dumps(
            {
                "research_task_spec": {
                    "provider_hints": ["github_repos", "brave_web"],
                    "evidence_expectations": [
                        "deadline_or_application_window",
                        "eligibility",
                        "benefit_or_prize",
                    ],
                    "output_routes": ["opportunity_watch"],
                }
            },
            ensure_ascii=False,
        ),
    }
    providers = _providers_for_task(task["task_type"], task["query"], task=task)
    assert providers[:2] == ["github_repos", "brave_web"]

    critique = _critique(
        task=task,
        evidence=[
            {
                "provider": "github_repos",
                "title": "AI builder program",
                "url": "https://example.com/program",
                "summary": "A program for AI builders.",
            }
        ],
        round_index=1,
        min_distinct_sources=1,
        min_rounds_before_convergence=1,
        max_rounds=3,
        max_follow_up_queries=6,
    )

    assert "missing_deadline_or_application_window" in critique["gaps"]
    assert "missing_eligibility" in critique["gaps"]
    assert "missing_benefit_or_prize" in critique["gaps"]
    assert any("deadline apply application eligibility" in query for query in critique["follow_up_queries"])


def test_exploration_router_understands_quality_gap_task_types() -> None:
    assert _providers_for_task("source_document_backfill", "frontier model release source chunks")[:2] == [
        "brave_web",
        "hn_algolia",
    ]

    paper_providers = _providers_for_task("paper_lineage_backfill", "world model papers citations code")
    assert paper_providers[:4] == ["arxiv_api", "openalex", "github_repos", "brave_web"]

    people_providers = _providers_for_task("people_graph_backfill", "authors labs GitHub coauthors affiliations")
    assert people_providers[:5] == ["brave_web", "github_repos", "arxiv_api", "openalex", "hn_algolia"]

    finance_providers = _providers_for_task("finance_policy_backfill", "AI capex earnings Section 174 rates")
    assert finance_providers[:2] == ["brave_web", "hn_algolia"]

    experiment_providers = _providers_for_task("experiment_blueprint_repair", "agent benchmark ablation implementation")
    assert experiment_providers[:5] == ["arxiv_api", "openalex", "github_repos", "brave_web", "hn_algolia"]

    record_providers = _providers_for_task("record_insight_repair", "source claims experiment blueprint")
    assert record_providers[:5] == ["arxiv_api", "openalex", "github_repos", "brave_web", "hn_algolia"]


def test_github_provider_resolves_an_explicit_repository_before_search(monkeypatch) -> None:
    requested_urls: list[str] = []

    def fake_fetch_json(url: str, **_kwargs) -> dict[str, object]:
        requested_urls.append(url)
        if url.endswith("/readme"):
            return {
                "content": base64.b64encode(
                    b"# Kernel Design Agents\nCoder and verifier loop with NCU profiling."
                ).decode("ascii"),
                "encoding": "base64",
            }
        return {
            "full_name": "mit-han-lab/kernel-design-agents",
            "html_url": "https://github.com/mit-han-lab/kernel-design-agents",
            "description": "Kernel design agent harness",
            "updated_at": "2026-07-20T00:00:00Z",
        }

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.fetch_json", fake_fetch_json)

    results = _github_search(
        "site:github.com/mit-han-lab/kernel-design-agents README FlashInfer Coder Verifier",
        max_results=5,
    )

    assert requested_urls == [
        "https://api.github.com/repos/mit-han-lab/kernel-design-agents",
        "https://api.github.com/repos/mit-han-lab/kernel-design-agents/readme",
    ]
    assert results[0]["title"] == "mit-han-lab/kernel-design-agents"
    assert results[0]["url"] == "https://github.com/mit-han-lab/kernel-design-agents"
    assert "Coder and verifier loop" in results[0]["summary"]
    assert results[0]["raw"]["identity_verification"]["authority"] == "provider_api_verified"


def test_github_explicit_repository_retries_one_transient_transport_failure(monkeypatch) -> None:
    attempts = 0

    def flaky_fetch_json(url: str, **_kwargs) -> dict[str, object]:
        nonlocal attempts
        if not url.endswith("/readme"):
            attempts += 1
            if attempts == 1:
                raise urllib.error.URLError("transient TLS EOF")
            return {
                "full_name": "mit-han-lab/kernel-design-agents",
                "html_url": "https://github.com/mit-han-lab/kernel-design-agents",
                "description": "Kernel design agent harness",
                "updated_at": "2026-07-20T00:00:00Z",
            }
        return {"content": "", "encoding": "base64"}

    monkeypatch.setattr("getinfo.intelligence.exploration_loop.fetch_json", flaky_fetch_json)

    results = _github_search(
        "https://github.com/mit-han-lab/kernel-design-agents",
        max_results=1,
    )

    assert attempts == 2
    assert results[0]["title"] == "mit-han-lab/kernel-design-agents"


def test_exploration_critique_adds_quality_gap_followups() -> None:
    finance_task = {
        "id": "task_finance",
        "topic_id": "topic_ai_capital",
        "task_type": "finance_policy_backfill",
        "query": "AI capex earnings rates tax",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    finance_critique = _critique(
        task=finance_task,
        evidence=[{"provider": "brave_web", "title": "AI market note", "url": "https://example.com/market", "summary": "AI stocks moved."}],
        round_index=1,
        min_distinct_sources=1,
        min_rounds_before_convergence=1,
        max_rounds=3,
    )
    assert "missing_finance_policy_catalyst_evidence" in finance_critique["gaps"]
    assert any("Section 174" in query for query in finance_critique["follow_up_queries"])

    people_task = {
        "id": "task_people",
        "topic_id": "topic_agent_runtime",
        "task_type": "people_graph_backfill",
        "query": "agent runtime people graph",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    people_critique = _critique(
        task=people_task,
        evidence=[{"provider": "brave_web", "title": "Runtime release", "url": "https://example.com/runtime", "summary": "A platform release."}],
        round_index=1,
        min_distinct_sources=1,
        min_rounds_before_convergence=1,
        max_rounds=3,
    )
    assert "missing_author_or_lab_signal" in people_critique["gaps"]

    record_task = {
        "id": "task_record",
        "topic_id": "topic_research_workflow",
        "task_type": "record_insight_repair",
        "query": "record-specific source reread research question experiment blueprint",
        "privacy_scope": "public",
        "task_json": "{}",
    }
    record_critique = _critique(
        task=record_task,
        evidence=[{"provider": "brave_web", "title": "Generic note", "url": "https://example.com/note", "summary": "A generic note without details."}],
        round_index=1,
        min_distinct_sources=1,
        min_rounds_before_convergence=1,
        max_rounds=3,
    )
    assert "missing_record_source_claims" in record_critique["gaps"]
    assert "missing_experiment_or_method_evidence" in record_critique["gaps"]


def test_exploration_loop_uses_ai_critic_and_synthesizer(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "ai-loop.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_ai_loop', 'AI Loop', 'active', 'p0', '{}', ?, ?)
        """,
        (utc_now(), utc_now()),
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES ('task_ai_loop', 'topic_ai_loop', NULL, 'paper_lineage_search', 'queued', 'p0',
                'public', 'AI loop paper lineage', 'Find paper/code lineage', '{}', ?, ?)
        """,
        (utc_now(), utc_now()),
    )
    conn.commit()

    def fake_provider(provider_name: str):
        def provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            source_type = (
                "github_repo"
                if provider_name == "github_repos"
                else "paper_index"
                if provider_name in {"arxiv_api", "openalex"}
                else "web_article"
            )
            return [
                {
                    "provider": provider_name,
                    "title": f"Fixture {provider_name} evidence",
                    "url": f"https://{provider_name}.example.com/evidence",
                    "summary": "Independent paper, code, and benchmark evidence.",
                    "source_type": source_type,
                    "raw": {
                        "query": query,
                        "identity_verification": {
                            "authority": "operator_verified",
                            "verified": True,
                            "source_family_verified": True,
                        },
                    },
                    "published_at": "2026-06-08",
                    "score_hint": 0.8,
                }
            ]

        return provider

    calls: list[str] = []

    def fake_ai_agent(**kwargs: Any) -> dict[str, Any]:
        calls.append(str(kwargs["agent_id"]))
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "AI critic says evidence is enough for this fixture.",
                "_ai": {
                    "status": "pass",
                    "provider": "fixture",
                    "model": "fixture-high",
                },
            }
        return {
            "title": "AI synthesis fixture",
            "summary": "AI synthesis connected the paper, code, benchmark, and next research step.",
            "hypotheses": [
                {
                    "title": "AI loop can become a reusable research workflow",
                    "confidence": 0.7,
                    "evidence_urls": ["https://arxiv_api.example.com/evidence"],
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {
                "status": "pass",
                "provider": "fixture",
                "model": "fixture-high",
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: fake_provider(name)
            for name in (
                "brave_web",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", fake_ai_agent)

    result = run_exploration_loop(
        conn,
        run_id="ai_loop_run",
        artifact_dir=tmp_path,
        limit=1,
        max_rounds=3,
        max_results_per_provider=1,
        ai_mode="mock",
    )
    row = conn.execute(
        """
        SELECT normalized_json
        FROM normalized_events
        WHERE canonical_url = 'getinfo://exploration-synthesis/task_ai_loop'
        """
    ).fetchone()

    assert result["completed"] == 1
    assert result["round_count"] == 1
    assert "exploration_critic" in calls
    assert "exploration_synthesizer" in calls
    assert row is not None
    normalized = json.loads(row["normalized_json"])
    assert normalized["title"] == "AI synthesis fixture"
    assert "paper, code, benchmark" in normalized["summary"]
    conn.close()


def test_exploration_loop_persists_synthesis_next_tasks_for_later_runs(tmp_path: Path, monkeypatch) -> None:
    db = tmp_path / "ai-loop-next-tasks.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_ai_loop', 'AI Loop', 'active', 'p0', '{}', ?, ?)
        """,
        (utc_now(), utc_now()),
    )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES ('task_ai_loop', 'topic_ai_loop', NULL, 'paper_lineage_search', 'queued', 'p0',
                'public', 'AI loop paper lineage', 'Find paper/code lineage', '{}', ?, ?)
        """,
        (utc_now(), utc_now()),
    )
    conn.commit()

    def fake_provider(provider_name: str):
        def provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
            source_type = (
                "github_repo"
                if provider_name == "github_repos"
                else "paper_index"
                if provider_name in {"arxiv_api", "openalex"}
                else "web_article"
            )
            return [
                {
                    "provider": provider_name,
                    "title": f"Fixture {provider_name} evidence",
                    "url": f"https://{provider_name}.example.com/evidence",
                    "summary": "Independent paper, code, and benchmark evidence.",
                    "source_type": source_type,
                    "raw": {
                        "query": query,
                        "identity_verification": {
                            "authority": "operator_verified",
                            "verified": True,
                            "source_family_verified": True,
                        },
                    },
                    "published_at": "2026-06-08",
                    "score_hint": 0.8,
                }
            ]

        return provider

    def fake_ai_agent(**kwargs: Any) -> dict[str, Any]:
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "Enough for this round.",
                "_ai": {
                    "status": "pass",
                    "provider": "fixture",
                    "model": "fixture-high",
                },
            }
        return {
            "title": "AI synthesis fixture",
            "summary": "The synthesis found a concrete next research branch.",
            "hypotheses": [
                {
                    "title": "The captured paper supports a code-evidence follow-up.",
                    "confidence": 0.7,
                    "evidence_urls": ["https://arxiv_api.example.com/evidence"],
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": [
                {
                    "task_type": "github_implementation_search",
                    "query": "AI loop benchmark implementation GitHub",
                    "rationale": "Find code evidence for the next reproduction branch.",
                    "priority": "p1",
                    "privacy_scope": "public",
                },
                {
                    "task_type": "private_browser_followup",
                    "query": "AI loop saved private reading notes",
                    "rationale": "Check private local notes only when local profile is available.",
                    "priority": "p2",
                    "privacy_scope": "private_personalized",
                },
            ],
            "_ai": {
                "status": "pass",
                "provider": "fixture",
                "model": "fixture-high",
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {
            name: fake_provider(name)
            for name in (
                "brave_web",
                "hn_algolia",
                "github_repos",
                "arxiv_api",
                "openalex",
            )
        },
    )
    monkeypatch.setattr("getinfo.intelligence.exploration_loop.run_ai_json_agent", fake_ai_agent)

    result = run_exploration_loop(
        conn,
        run_id="ai_loop_run",
        artifact_dir=tmp_path,
        limit=1,
        max_rounds=2,
        max_results_per_provider=1,
        ai_mode="mock",
    )
    child_rows = conn.execute(
        """
        SELECT task_type, status, privacy_scope, task_json
        FROM exploration_tasks
        WHERE id != 'task_ai_loop'
        ORDER BY task_type
        """
    ).fetchall()

    assert result["completed"] == 1
    assert result["generated_task_count"] == 2
    assert {row["task_type"] for row in child_rows} == {"github_implementation_search", "private_browser_followup"}
    statuses = {row["task_type"]: row["status"] for row in child_rows}
    assert statuses["github_implementation_search"] == "queued"
    assert statuses["private_browser_followup"] == "candidate"
    payloads = {row["task_type"]: json.loads(row["task_json"]) for row in child_rows}
    assert payloads["github_implementation_search"]["parent_task_id"] == "task_ai_loop"
    assert payloads["github_implementation_search"]["generated_by"] == "exploration_synthesis"
    assert payloads["private_browser_followup"]["privacy_scope"] == "private_personalized"
    conn.close()
