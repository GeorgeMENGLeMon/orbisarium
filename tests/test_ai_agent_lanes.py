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
    _compact_shared_context_for_model,
    _enrich_evidence_pack_for_shared_context,
    _infer_privacy_scope,
    _legacy_contract_error,
    _legacy_contract_json_schema,
    _safe_trace_error_reason,
    _semantic_review_profile,
    _worker_registry_from_config,
    _worker_output_contract,
    run_ai_json_agent,
    run_quality_checked_ai_agent,
)
from getinfo.intelligence.agent_quality_loop import (
    build_agent_shared_context,
    evaluate_agent_output_quality,
)
from getinfo.intelligence.context_allocator import validate_context_receipt
from getinfo.intelligence.exploration_loop import run_exploration_loop
from getinfo.intelligence.exploration_loop import (
    _compact_provider_query,
    _critique,
    _github_search,
    _providers_for_task,
    _query_for_provider,
)
from getinfo.intelligence.daily_heavy import LANES, _daily_lane_contract
from getinfo.harness.adapters.codex_cli import _strict_codex_schema
from getinfo.harness.capabilities import ModelResponse
from getinfo.runtime.env import read_runtime_env_files
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def test_cpa_default_model_is_current_verified_frontier_route() -> None:
    assert _cpa_model(env={}) == "gpt-5.6-sol"


def test_record_research_batch_has_an_explicit_frontier_route_and_timeout() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    route = config["agents"]["record_research_invention_agent"]

    assert route["model"] == "gpt-5.6-sol"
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


def test_quality_checked_agent_forwards_declared_empty_field_policy(
    tmp_path: Path,
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_quality_loop(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"summary": "complete", "next_actions": []}

    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.run_agent_quality_loop",
        fake_quality_loop,
    )

    run_quality_checked_ai_agent(
        agent_id="bounded_stop_test_agent",
        task="Return a completed bounded result.",
        evidence_pack={"privacy_scope": "public"},
        output_contract={
            "_allow_empty_fields": ["next_actions"],
            "summary": "completed result",
            "next_actions": [],
        },
        artifact_dir=tmp_path,
        run_id="declared_empty_field_policy",
        mode="deterministic",
        semantic_review=False,
    )

    assert captured["required_fields"] == ["summary", "next_actions"]
    assert captured["allow_empty_fields"] == ["next_actions"]


def test_deep_loop_synthesis_has_a_dedicated_max_reasoning_budget() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    route = config["agents"]["deep_loop_synthesis_agent"]

    assert route["model"] == "gpt-5.6-sol"
    assert route["reasoning_effort"] == "max"
    assert route["timeout"] >= 300


def test_exploration_evidence_intake_has_an_explicit_xhigh_route() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    route = config["agents"]["exploration_evidence_intake"]

    assert route["provider"] == "cpa_chatgpt"
    assert route["model"] == "gpt-5.6-sol"
    assert route["reasoning_effort"] == "xhigh"
    assert route["capability_route"] == "basic_json"
    assert route["timeout"] >= 180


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


def test_skeptical_qa_is_reviewed_as_an_epistemic_quality_gate() -> None:
    profile = _semantic_review_profile(
        agent_id="skeptical_qa_agent",
        task="Block unsupported claims and separate fact, commentary, inference, and forecast.",
        required_fields=[
            "topic_id",
            "topic_title",
            "lane_id",
            "summary",
            "blockers",
            "allowed_claim_layers",
            "unsupported_claims",
        ],
    )

    assert profile["profile"] == "epistemic_quality_gate"
    assert "claim_layer_separation" in profile["applicable_dimensions"]
    assert "blocker_scope_accuracy" in profile["applicable_dimensions"]
    assert "evidence_boundary" in profile["applicable_dimensions"]
    assert "domain_depth" in profile["deferred_dimensions"]
    assert "mechanism_specificity" in profile["deferred_dimensions"]


def test_final_synthesis_remains_a_full_analysis_artifact() -> None:
    profile = _semantic_review_profile(
        agent_id="deep_loop_synthesis_agent",
        task="Compile the final research artifact.",
        required_fields=["summary", "invention_hypotheses", "experiment_blueprints"],
    )

    assert profile["profile"] == "full_analysis_artifact"
    assert profile["deferred_dimensions"] == []


def test_research_action_orchestrator_uses_a_candidate_selection_review_profile() -> None:
    profile = _semantic_review_profile(
        agent_id="research_do_orchestrator_agent",
        task="Select a bounded action portfolio.",
        required_fields=["portfolio_thesis", "selected_candidate_ids", "stop_conditions"],
    )

    assert profile["profile"] == "research_action_orchestrator"
    assert "candidate_registry_consistency" in profile["applicable_dimensions"]
    assert "portfolio_coherence" in profile["applicable_dimensions"]
    assert "personal_research_fit" in profile["deferred_dimensions"]


def test_semantic_critic_context_keeps_candidate_allowlist_and_registry() -> None:
    evidence_ids = [f"norm_{index:03d}" for index in range(40)]
    verification_context = {
        "candidate_registry": [
            {
                "candidate_id": "candidate_1",
                "action_kind": "investigate_evidence",
                "objective": "Resolve the bounded evidence gap.",
                "evidence_ids": [evidence_ids[-1]],
            }
        ]
    }
    shared = build_agent_shared_context(
        agent_id="research_do_orchestrator_agent",
        task="Select a bounded action portfolio.",
        run_id="verification-context-run",
        evidence_pack={
            "topic": {"id": "topic_1", "title": "Topic 1"},
            "evidence_ids": evidence_ids,
            "verification_context": verification_context,
        },
        output_contract={"selected_candidate_ids": ["candidate id"]},
    )
    compact = _compact_shared_context_for_model(
        shared_context=shared,
        context_pack={
            "included_evidence_ids": [],
            "included_chunks": [],
            "budget": {},
        },
    )

    assert compact["verification_context"] == verification_context
    assert evidence_ids[-1] in compact["evidence_ids"]


def test_semantic_critic_context_keeps_specialist_lane_outputs() -> None:
    specialist_lane_outputs = {
        "paper_lineage_agent": {
            "summary": "The focal paper extends a bounded prior method.",
            "evidence_ids": ["chunk_lineage"],
        },
        "reproduction_planner_agent": {
            "summary": "Reproduce the stated baseline before testing the extension.",
            "evidence_ids": ["chunk_reproduction"],
        },
    }
    shared = build_agent_shared_context(
        agent_id="deep_loop_synthesis_agent",
        task="Compile the final research artifact from accepted specialist lanes.",
        run_id="specialist-context-run",
        evidence_pack={
            "topic": {"id": "topic_1", "title": "Topic 1"},
            "specialist_lane_outputs": specialist_lane_outputs,
        },
        output_contract={"integrated_findings": ["finding"]},
    )

    compact = _compact_shared_context_for_model(
        shared_context=shared,
        context_pack={
            "included_evidence_ids": [],
            "included_chunks": [],
            "budget": {},
        },
    )

    assert shared["specialist_lane_outputs"] == specialist_lane_outputs
    assert compact["specialist_lane_outputs"] == specialist_lane_outputs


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


def test_semantic_critic_uses_source_privacy_provenance_for_generated_payload(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[str] = []

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        calls.append(agent_id)
        if agent_id == "agent_output_quality_critic":
            # A generated research object can legitimately describe credential
            # requirements.  Its field names must not reclassify already-audited
            # source material as a secret-bearing input.
            assert _infer_privacy_scope(kwargs["evidence_pack"]) == "restricted"
            provenance = kwargs.get("privacy_provenance_pack")
            assert provenance is not None
            assert _infer_privacy_scope(provenance) == "private_personalized"
            return {
                "status": "pass",
                "semantic_score": 0.91,
                "critic_findings": ["The implementation checklist is bounded and evidence-scoped."],
                "blockers": [],
                "detail_requests": [],
                "dispatch_tasks": [],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "summary": (
                "This bounded implementation plan uses only the supplied private research context, "
                "states the smallest runnable slice, and names a validation command plus a stop condition."
            ),
            "implementation": {
                "credentials": ["Use a test-only provider credential supplied at runtime."],
                "validation": "Run the smoke test against a public fixture without persisting credentials.",
            },
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.run_ai_json_agent",
        fake_ai_json_agent,
    )

    result = run_quality_checked_ai_agent(
        agent_id="research_do_build_worker",
        task="Build a bounded prototype plan.",
        evidence_pack={
            "privacy_scope": "private_personalized",
            "topic": {"id": "topic_private", "title": "Private research topic"},
            "source_documents": [
                {
                    "id": "doc_private",
                    "privacy_scope": "private_personalized",
                    "url": "https://example.com/private-source",
                }
            ],
        },
        output_contract={"summary": "grounded summary", "implementation": {}},
        artifact_dir=tmp_path,
        run_id="generated-payload-privacy-provenance",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert calls == ["research_do_build_worker", "agent_output_quality_critic"]
    assert result["_quality"]["status"] == "pass"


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


def test_safe_trace_error_reason_exposes_contract_codes_without_leaking_unknown_errors() -> None:
    assert _safe_trace_error_reason(
        "AI response failed output contract: invalid_field_type:outputs"
    ) == "AI response failed output contract: invalid_field_type:outputs"
    assert _safe_trace_error_reason(
        "all_compatible_models_failed:invalid_structured_output"
    ) == "all_compatible_models_failed:invalid_structured_output"
    assert _safe_trace_error_reason("provider exploded with secret-token") is None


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


def test_legacy_contract_schema_infers_strict_types_from_example_values() -> None:
    schema = _legacy_contract_json_schema(
        {
            "summary": "grounded analysis",
            "evidence_ids": ["exact evidence id"],
            "forecast_seed": {
                "watch": ["observable condition"],
                "trigger": "bounded trigger",
            },
            "blockers": [
                {
                    "code": "stable blocker code",
                    "evidence_ids": ["exact evidence id"],
                    "confidence": 0.5,
                }
            ],
        }
    )

    assert schema["properties"]["summary"] == {"type": "string"}
    assert schema["properties"]["evidence_ids"] == {
        "type": "array",
        "items": {"type": "string"},
    }
    assert schema["properties"]["forecast_seed"] == {
        "type": "object",
        "required": ["watch", "trigger"],
        "properties": {
            "watch": {"type": "array", "items": {"type": "string"}},
            "trigger": {"type": "string"},
        },
        "additionalProperties": False,
    }
    blocker_schema = schema["properties"]["blockers"]["items"]
    assert blocker_schema["type"] == "object"
    assert blocker_schema["properties"]["evidence_ids"] == {
        "type": "array",
        "items": {"type": "string"},
    }
    assert blocker_schema["properties"]["confidence"] == {"type": "number"}


def test_legacy_contract_schema_does_not_confuse_business_items_with_schema_items() -> None:
    schema = _legacy_contract_json_schema(
        {
            "source_figures": {
                "status": "available | not_available | needs_capture",
                "items": [{"title": "figure title", "source_url": "canonical URL"}],
                "reason": "why no figure is available",
            }
        }
    )

    source_figures = schema["properties"]["source_figures"]
    assert source_figures["type"] == "object"
    assert source_figures["properties"]["items"] == {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["title", "source_url"],
            "properties": {
                "title": {"type": "string"},
                "source_url": {"type": "string"},
            },
            "additionalProperties": False,
        },
    }


def test_all_daily_lane_contracts_compile_to_typed_codex_schemas() -> None:
    def untyped_paths(value: object, path: str = "$") -> list[str]:
        if not isinstance(value, dict):
            return []
        failures: list[str] = []
        properties = value.get("properties")
        if isinstance(properties, dict):
            for field, child in properties.items():
                child_path = f"{path}.properties.{field}"
                if not isinstance(child, dict) or "type" not in child:
                    failures.append(child_path)
                else:
                    failures.extend(untyped_paths(child, child_path))
        if value.get("type") == "array":
            items = value.get("items")
            if not isinstance(items, dict) or "type" not in items:
                failures.append(f"{path}.items")
            else:
                failures.extend(untyped_paths(items, f"{path}.items"))
        return failures

    failures: dict[str, list[str]] = {}
    for lane_id in LANES:
        schema = _strict_codex_schema(
            _legacy_contract_json_schema(_daily_lane_contract(lane_id))
        )
        lane_failures = untyped_paths(schema)
        if lane_failures:
            failures[lane_id] = lane_failures

    assert failures == {}


def test_legacy_contract_error_accepts_standard_json_schema_metadata() -> None:
    error = _legacy_contract_error(
        {"events": [], "unresolved_fields": []},
        {
            "type": "object",
            "required": ["events", "unresolved_fields"],
            "properties": {
                "events": {"type": "array"},
                "unresolved_fields": {"type": "array"},
            },
        },
    )

    assert error is None


def test_shared_context_enrichment_accepts_top_level_chunks_alias() -> None:
    chunks = [
        {
            "id": "chunk_opportunity",
            "text": "Applications close on August 31.",
            "source_url": "https://example.com/opportunity",
        }
    ]

    enriched = _enrich_evidence_pack_for_shared_context({"chunks": chunks})

    assert enriched["document_chunks"] == chunks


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


def test_dynamic_agent_retries_codex_runtime_failure_before_fallback(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["codex"],
                    "models": {"codex": "gpt-5.6-sol"},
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
                provider="codex",
                model="gpt-5.6-sol",
                error_type="RuntimeError",
            )
        return ModelResponse(
            status="completed",
            provider="codex",
            model="gpt-5.6-sol",
            output={"summary": "recovered after codex runtime failure"},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.codex_cli.CodexCliDriver.generate_json",
        flaky_generate,
    )

    result = run_ai_json_agent(
        agent_id="codex_transient_retry_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="codex_transient_retry",
        mode="dynamic",
        fallback={"summary": "fallback"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_MODEL_TRANSIENT_RETRIES": "1",
            "GETINFO_MODEL_RETRY_BACKOFF_SECONDS": "0",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "GETINFO_CODEX_READY": "1",
        },
    )

    trace_text = (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8")
    assert result["summary"] == "recovered after codex runtime failure"
    assert result["_ai"]["provider"] == "codex"
    assert calls == [1, 2]
    assert "ai_agent.provider_transient_retry" in trace_text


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


def test_dynamic_agent_default_retry_policy_cools_down_rate_limits(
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
                    "timeout": 900,
                }
            }
        ),
        encoding="utf-8",
    )
    calls: list[int] = []
    sleeps: list[float] = []

    def rate_limited_generate(self: Any, request: Any) -> ModelResponse:
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            return ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-5.6-sol",
                error_type="http_429",
            )
        if len(calls) == 2:
            return ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-5.6-sol",
                error_type="http_503",
            )
        return ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-5.6-sol",
            output={"summary": "recovered after provider cooldown"},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        rate_limited_generate,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.time.sleep",
        lambda seconds: sleeps.append(seconds),
    )

    result = run_ai_json_agent(
        agent_id="rate_limit_cooldown_agent",
        task="Return JSON.",
        evidence_pack={"evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="rate_limit_cooldown",
        mode="dynamic",
        fallback={"summary": "fallback"},
        env={
            "GETINFO_ENV": "test",
            "GETINFO_ALLOW_UNVERIFIED_PROVIDER": "1",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "CPA_API_KEY": "test-cpa",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
    )

    assert result["summary"] == "recovered after provider cooldown"
    assert calls == [1, 2, 3]
    assert sleeps == [60.0, 30.0]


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


def test_production_dynamic_request_half_opens_transient_circuit_after_cooldown(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from getinfo.harness.adapters.cpa import CpaDriver
    from getinfo.harness.traces import ProviderHealthReceiptStore

    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-test",
                        "reasoning_tier": "xhigh",
                        "reasoning_effort": "xhigh",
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
                "agents": {
                    "paper_research_agent": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-test",
                        "reasoning_effort": "xhigh",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    health_path = tmp_path / "health.json"
    env = {
        "GETINFO_ENV": "production",
        "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
        "GETINFO_MODEL_HEALTH_FILE": str(health_path),
        "GETINFO_PROVIDER_HALF_OPEN_COOLDOWN_SECONDS": "0",
        "CPA_API_KEY": "configured",
        "CPA_BASE_URL": "https://cpa.example/v1",
    }
    driver = CpaDriver(
        model="gpt-test",
        reasoning_tier="xhigh",
        reasoning_effort="xhigh",
        env=env,
    )
    store = ProviderHealthReceiptStore(
        health_path,
        transient_failure_threshold=3,
    )
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-test",
            output={"summary": "healthy"},
        ),
        binding=driver.health_binding,
    )
    for _ in range(3):
        store.record(
            ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-test",
                error_type="http_502",
            ),
            binding=driver.health_binding,
        )

    calls: list[str] = []

    def recovered_generate(self: Any, request: Any) -> ModelResponse:
        calls.append(request.request_id)
        return ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-test",
            output={"summary": "recovered"},
            metadata={"verified_capabilities": ["structured_output"]},
        )

    monkeypatch.setattr(
        "getinfo.harness.adapters.cpa.CpaDriver.generate_json",
        recovered_generate,
    )

    result = run_ai_json_agent(
        agent_id="paper_research_agent",
        task="Analyze evidence.",
        evidence_pack={"privacy_scope": "public", "evidence": ["fixture"]},
        output_contract={"summary": "string"},
        artifact_dir=tmp_path,
        run_id="transient_half_open",
        mode="dynamic",
        fallback={"summary": "blocked safely"},
        env=env,
    )

    assert result["summary"] == "recovered"
    assert result["_ai"]["status"] == "pass"
    assert calls == ["transient_half_open:paper_research_agent"]
    trace = [
        json.loads(line)
        for line in (tmp_path / "ai-agents.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert any(item["event"] == "ai_agent.provider_half_open" for item in trace)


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
    nested_omitted_marker = "OWNER_ONLY_NESTED_CHUNK_MUST_NOT_REACH_PROVIDER"
    nested_context = {
        "document_chunks": [
            *chunks,
            {
                "chunk_id": "chunk_nested_owner_only",
                "document_id": "doc_nested_owner_only",
                "text": nested_omitted_marker,
                "source_url": "https://example.com/owner-only",
                "source_type": "paper",
                "evidence_ids": ["ev_owner_only"],
            },
        ],
        "source_documents": [
            {
                "id": "doc_nested_owner_only",
                "url": "https://example.com/owner-only",
                "full_text": nested_omitted_marker,
            }
        ],
        "research_ideas": [
            {
                "id": "idea_bounded_context",
                "title": "Preserve compact non-source research records",
            }
        ],
    }

    result = run_quality_checked_ai_agent(
        agent_id="paper_research_agent",
        task="Explain the paper mechanism and evaluation evidence.",
        evidence_pack={
            "topic": {"id": "topic_context_budget", "title": "Context budget"},
            "evidence_ids": global_evidence_ids,
            "document_chunks": chunks,
            "shared_research_context": nested_context,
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
    assert "document_chunks" not in model_pack["shared_research_context"]
    assert "source_documents" not in model_pack["shared_research_context"]
    assert model_pack["shared_research_context"]["research_ideas"] == nested_context["research_ideas"]
    assert nested_omitted_marker not in json.dumps(model_pack, ensure_ascii=False)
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


def test_quality_checked_record_batch_allocates_nested_chunks_once_per_exact_record(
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
                        "max_chars": 2_000,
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

    def record_insight(event_id: str) -> dict[str, Any]:
        return {
            "normalized_event_id": event_id,
            "reader_brief": {
                "core_judgment": f"{event_id} has a record-specific mechanism.",
                "event_background": "The original source chunk defines the bounded evidence.",
                "mechanism_walkthrough": "The allocator selects the chunk before the model receives it.",
                "research_opportunity": "Measure evidence isolation in batched research.",
                "experiment_path": "Compare scoped and unscoped batching.",
                "personal_action_path": "Keep the receipt with the resulting record insight.",
                "uncertainty_watchpoints": ["Selection may omit a chunk when the budget is exhausted."],
            },
            "mechanism_explanation": "Record-scoped allocation prevents an adjacent record from supplying the mechanism.",
            "research_problem_reframe": {
                "research_question": "Can bounded allocation preserve record-level evidence isolation?"
            },
            "novelty_gap_map": {
                "gaps": [
                    "Nested per-record chunks previously bypassed bounded allocation, so budgets and receipts "
                    "could report zero selected context while the provider still received unrestricted source text."
                ],
                "ignored_variables": [
                    "The original path did not preserve which normalized event owned each nested source chunk."
                ],
            },
            "method_transfer_candidates": [
                {
                    "target_domain": "batched research agents",
                    "how_to_try": (
                        "Bind every selected chunk to one exact normalized event, send its text only through "
                        "the bounded context pack, and retain a lightweight per-record chunk-id mapping."
                    ),
                    "validation": (
                        "Reject the run if either provider record contains another record's evidence id or "
                        "if the same source text appears more than once in the serialized provider payload."
                    ),
                }
            ],
                "invention_hypotheses": [
                    {
                        "id": "h_record_isolation",
                        "title": "Scoped chunks reduce cross-record drift",
                        "claim": "Exact record mappings reduce evidence mismatch.",
                    "evidence_ids": [event_id],
                    "confidence": 0.75,
                }
            ],
                "experiment_blueprints": [
                    {
                        "experiment_id": "e_record_isolation",
                        "title": "Record isolation smoke test",
                        "target_hypothesis_ids": ["h_record_isolation"],
                        "research_question_alignment": (
                            "Directly tests whether bounded allocation preserves the record-level "
                            "evidence isolation named in the research question."
                        ),
                        "dataset": "two records with disjoint source chunks",
                    "evaluation_metric": "cross-record evidence mismatch rate",
                    "minimal_experiment": "Allocate one chunk per record and inspect the provider payload.",
                    "falsification_criteria": "Either record receives the adjacent record's chunk.",
                }
            ],
            "implementation_architecture": {
                "build_path": ["flatten scoped chunks", "allocate", "map selected chunk ids"]
            },
            "personal_research_fit": {
                "why_it_matters_for_user": (
                    "Daily-heavy cards remain tied to the exact source record, making later research notes, "
                    "StudyOS exports, and experiment proposals auditable instead of silently mixing adjacent items."
                ),
                "next_step": (
                    "Inspect the context receipt beside each generated record insight before accepting it into "
                    "the formal daily report."
                ),
            },
            "failure_modes": [{"mode": "cross_record_borrowing"}],
            "next_build_tasks": [
                {
                    "task_type": "system_build",
                    "title": "Persist record-scoped selection receipts",
                    "implementation": (
                        "Store selected chunk ids beside each record and validate them against the bounded "
                        "context pack before promotion."
                    ),
                }
            ],
            "next_exploration_tasks": [
                {
                    "task_type": "record_specific_deepening",
                    "query": f"{event_id} follow-up evidence",
                    "rationale": "Deepen only this record.",
                    "status": "candidate",
                }
            ],
        }

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        captured_packs.append(kwargs["evidence_pack"])
        return {
            "record_insights": [record_insight("norm_a"), record_insight("norm_b")],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)
    marker_a = "ONLY_RECORD_A_EVIDENCE"
    marker_b = "ONLY_RECORD_B_EVIDENCE"
    marker_c = "UNAUTHORIZED_RECORD_C_EVIDENCE"
    marker_global = "UNSCOPED_TOP_LEVEL_EVIDENCE"

    result = run_quality_checked_ai_agent(
        agent_id="record_research_invention_agent",
        task="Deepen each record using only its selected source chunks.",
        evidence_pack={
            "topic": {"id": "topic_record_batch", "title": "Record batch"},
            "allowed_record_ids": ["norm_a", "norm_b"],
            "document_chunks": [
                {
                    "chunk_id": "chunk_global",
                    "text": f"{marker_global} must not enter a record-scoped batch.",
                    "evidence_ids": ["norm_a", "norm_b"],
                }
            ],
            "records": [
                {
                    "record": {"normalized_event_id": "norm_a", "title": "Record A"},
                    "source_chunks": [
                        {
                            "chunk_id": "chunk_a",
                            "document_id": "doc_a",
                            "text": f"{marker_a} explains mechanism A.",
                            "evidence_ids": ["norm_b", "external_a"],
                        }
                    ],
                },
                {
                    "record": {"normalized_event_id": "norm_b", "title": "Record B"},
                    "source_chunks": [
                        {
                            "chunk_id": "chunk_b",
                            "document_id": "doc_b",
                            "text": f"{marker_b} explains mechanism B.",
                            "evidence_ids": ["norm_b"],
                        }
                    ],
                },
                {
                    "record": {"normalized_event_id": "norm_c", "title": "Record C"},
                    "source_chunks": [
                        {
                            "chunk_id": "chunk_c",
                            "document_id": "doc_c",
                            "text": f"{marker_c} is outside allowed_record_ids.",
                            "evidence_ids": ["norm_c"],
                        }
                    ],
                },
            ],
            "batch_rules": {
                "exact_id_match_required": True,
                "cross_record_evidence_use_forbidden": True,
            },
        },
        output_contract={"required_fields": ["record_insights"]},
        artifact_dir=tmp_path,
        run_id="bounded_record_batch_run",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=1,
    )

    assert result["_quality"]["status"] == "pass"
    assert len(captured_packs) == 1
    model_pack = captured_packs[0]
    allocated = model_pack["primary_context_pack"]
    included = {
        chunk["chunk_id"]: chunk
        for chunk in allocated["included_chunks"]
    }
    assert set(included) == {"chunk_a", "chunk_b"}
    assert included["chunk_a"]["record_id"] == "norm_a"
    assert included["chunk_a"]["evidence_ids"] == ["norm_a"]
    assert included["chunk_b"]["record_id"] == "norm_b"
    assert included["chunk_b"]["evidence_ids"] == ["norm_b"]

    records = {
        item["record"]["normalized_event_id"]: item
        for item in model_pack["records"]
    }
    assert set(records) == {"norm_a", "norm_b"}
    assert all("source_chunks" not in item for item in records.values())
    assert records["norm_a"]["selected_source_chunks"] == [
        {"chunk_id": "chunk_a", "evidence_ids": ["norm_a"]}
    ]
    assert records["norm_b"]["selected_source_chunks"] == [
        {"chunk_id": "chunk_b", "evidence_ids": ["norm_b"]}
    ]
    assert marker_a not in json.dumps(records["norm_a"], ensure_ascii=False)
    assert marker_b not in json.dumps(records["norm_b"], ensure_ascii=False)
    serialized = json.dumps(model_pack, ensure_ascii=False)
    assert serialized.count(marker_a) == 1
    assert serialized.count(marker_b) == 1
    assert marker_c not in serialized
    assert marker_global not in serialized

    context_pack_files = list((tmp_path / "agent-context-packs").glob("cp_*.json"))
    assert len(context_pack_files) == 1
    persisted_context_pack = json.loads(
        context_pack_files[0].read_text(encoding="utf-8")
    )
    receipt = validate_context_receipt(
        {
            "context_pack_id": persisted_context_pack["context_pack_id"],
            "used_evidence_ids": ["norm_a", "norm_b"],
            "used_chunk_ids": ["chunk_a", "chunk_b"],
        },
        context_pack=persisted_context_pack,
    )
    assert receipt["status"] == "pass"
    context_files = list((tmp_path / "agent-shared-context").glob("ctx_*.json"))
    assert len(context_files) == 1
    shared_context = json.loads(context_files[0].read_text(encoding="utf-8"))
    assert {
        (chunk["record_id"], chunk["chunk_id"])
        for chunk in shared_context["document_chunks"]
    } == {
        ("norm_a", "chunk_a"),
        ("norm_b", "chunk_b"),
    }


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
                        "id": "h_verifier_isolation",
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
                        "experiment_id": "e_verifier_ablation",
                        "title": "Fixed-baseline verifier ablation",
                        "target_hypothesis_ids": ["h_verifier_isolation"],
                        "research_question_alignment": (
                            "Directly compares the external-verifier intervention named in the "
                            "hypothesis against the unchanged self-review baseline."
                        ),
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
                assert shared_context["derived_worker_outputs"]
                assert shared_context["derived_worker_outputs"][0]["task_id"] == "task_method_transfer"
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
            assert shared_context["candidate_payload"]["summary"].startswith("This fixture output")
            assert shared_context["review_profile"]["agent_id"] == "research_problem_reframer_agent"
            assert shared_context["verification_context"]["evidence_registry"][0]["id"] == "ev_signal"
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
            "verification_context": {
                "candidate_registry": [{"candidate_id": "candidate_proof"}],
                "evidence_registry": [{"id": "ev_signal", "title": "Proof signal"}],
            },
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


def test_quality_checked_ai_agent_feeds_dispatch_repairs_into_primary_retry(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "worker_registry": {
                    "method_transfer_agent": {
                        "model_tier": "high",
                        "allowed_tools": ["read"],
                    }
                },
                "agents": {
                    "agent_output_quality_critic": {"provider": "cpa_chatgpt", "model": "critic"},
                    "method_transfer_agent": {"provider": "cpa_chatgpt", "model": "worker"},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    primary_calls = 0
    critic_calls = 0

    def fake_ai_json_agent(**kwargs: Any) -> dict[str, Any]:
        nonlocal primary_calls, critic_calls
        agent_id = str(kwargs["agent_id"])
        if agent_id == "agent_output_quality_critic":
            critic_calls += 1
            if critic_calls == 1:
                shared_context = kwargs["evidence_pack"]["shared_context"]
                return {
                    "status": "needs_dispatch",
                    "semantic_score": 0.55,
                    "critic_findings": ["A bounded repair worker can supply the missing transfer."],
                    "blockers": ["missing_transfer"],
                    "detail_requests": ["Integrate the worker repair into the authoritative payload."],
                    "dispatch_tasks": [
                        {
                            "task_id": "repair_transfer",
                            "worker_agent_id": "method_transfer_agent",
                            "model_tier": "high",
                            "objective": "Write the missing transfer.",
                            "input_refs": [shared_context["evidence_ids"][0]],
                            "required_output_fields": ["method_transfer"],
                            "scope_limits": ["Use shared context only."],
                            "non_goals": ["Do not open a new context."],
                            "success_criteria": ["Return one falsifiable transfer."],
                        }
                    ],
                    "_ai": {"status": "pass", "provider": "fixture"},
                }
            if critic_calls == 2:
                return {
                    "status": "semantic_fail",
                    "semantic_score": 0.62,
                    "critic_findings": ["Worker repair exists but is not integrated yet."],
                    "blockers": ["repair_not_integrated"],
                    "detail_requests": ["Replace the shallow transfer with the worker result."],
                    "dispatch_tasks": [],
                    "_ai": {"status": "pass", "provider": "fixture"},
                }
            return {
                "status": "pass",
                "semantic_score": 0.9,
                "critic_findings": ["The retry integrates the worker repair."],
                "blockers": [],
                "detail_requests": [],
                "dispatch_tasks": [],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        if agent_id == "method_transfer_agent":
            shared_context = kwargs["evidence_pack"]["shared_context"]
            packet = kwargs["evidence_pack"]["task_packet"]
            return {
                "context_id": shared_context["context_id"],
                "task_id": packet["task_id"],
                "evidence_ids": packet["input_refs"],
                "claim_type": "inference",
                "uncertainty": "Needs a smoke test.",
                "method_transfer": "Transfer the verifier loop and falsify it with pass@k plus false-positive rate.",
                "_ai": {"status": "pass", "provider": "fixture"},
            }

        primary_calls += 1
        repair_outputs = kwargs["evidence_pack"].get("dispatch_worker_outputs") or []
        if primary_calls == 2:
            assert repair_outputs
            assert repair_outputs[0]["task_id"] == "repair_transfer"
        return {
            "summary": (
                "This is a concrete research summary with mechanism, evidence, and an executable validation path. "
                + ("It integrates the dispatched verifier-loop transfer." if repair_outputs else "Transfer is pending.")
            ),
            "method_transfer": repair_outputs[0]["method_transfer"] if repair_outputs else "pending",
            "source_urls": ["https://example.com/signal"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr("getinfo.intelligence.ai_agents.run_ai_json_agent", fake_ai_json_agent)

    result = run_quality_checked_ai_agent(
        agent_id="research_problem_reframer_agent",
        task="Analyze and integrate bounded repairs.",
        evidence_pack={
            "source_documents": [{"id": "ev_signal", "url": "https://example.com/signal"}],
            "document_chunks": [{"chunk_id": "chunk_signal", "text": "signal evidence"}],
        },
        output_contract={"required_fields": ["summary", "method_transfer", "source_urls"]},
        artifact_dir=tmp_path,
        run_id="dispatch_retry_integration",
        mode="dynamic",
        min_total_text_chars=80,
        max_attempts=2,
    )

    assert primary_calls == 2
    assert critic_calls == 3
    assert result["_quality"]["status"] == "pass"
    assert "falsify" in result["method_transfer"]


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


def test_provider_query_compaction_preserves_explicit_repository_identity() -> None:
    compact = _compact_provider_query(
        (
            "https://github.com/mit-han-lab/kernel-design-agents "
            "Kernel Design Agents paper lineage authors labs citations code prior work"
        ),
        max_length=180,
    )

    assert "https://github.com/mit-han-lab/kernel-design-agents" in compact
    assert _query_for_provider("github_repos", compact) == (
        "https://github.com/mit-han-lab/kernel-design-agents"
    )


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

    def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
        return [
            {
                "provider": "fixture_provider",
                "title": "Fixture paper with code",
                "url": "https://example.com/paper",
                "summary": "Paper evidence with code and benchmark.",
                "source_type": "paper_index",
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

    calls: list[str] = []

    def fake_ai_agent(**kwargs: Any) -> dict[str, Any]:
        calls.append(str(kwargs["agent_id"]))
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "AI critic says evidence is enough for this fixture.",
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "title": "AI synthesis fixture",
            "summary": "AI synthesis connected the paper, code, benchmark, and next research step.",
            "hypotheses": [
                {
                    "title": "AI loop can become a reusable research workflow",
                    "confidence": 0.7,
                    "evidence_urls": ["https://example.com/paper"],
                }
            ],
            "contradictions": [],
            "next_exploration_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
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

    def fake_provider(query: str, *, max_results: int = 5) -> list[dict[str, object]]:
        return [
            {
                "provider": "fixture_provider",
                "title": "Fixture paper with code",
                "url": "https://example.com/paper",
                "summary": "Paper evidence with code and benchmark.",
                "source_type": "paper_index",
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

    def fake_ai_agent(**kwargs: Any) -> dict[str, Any]:
        if kwargs["agent_id"] == "exploration_critic":
            return {
                "gaps": [],
                "follow_up_queries": [],
                "converged": True,
                "reason": "Enough for this round.",
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        return {
            "title": "AI synthesis fixture",
            "summary": "The synthesis found a concrete next research branch.",
            "hypotheses": [
                {
                    "title": "The captured paper supports a code-evidence follow-up.",
                    "confidence": 0.7,
                    "evidence_urls": ["https://example.com/paper"],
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
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    monkeypatch.setattr(
        "getinfo.intelligence.exploration_loop.PROVIDERS",
        {name: fake_provider for name in ("brave_web", "hn_algolia", "github_repos", "arxiv_api", "openalex")},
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
