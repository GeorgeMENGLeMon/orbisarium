from __future__ import annotations

import importlib.util
import json
from pathlib import Path


def _load_module():
    script_path = Path("scripts/simulate_deep_research_day.py")
    spec = importlib.util.spec_from_file_location("simulate_deep_research_day", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_simulation_seed(path: Path) -> Path:
    def analysis_item(index: int, section: str) -> dict[str, object]:
        return {
            "id": f"{section}_{index}",
            "source_id": f"src_fixture_{section}_{index}",
            "title": f"Fixture {section} signal {index}",
            "type": f"{section} / fixture",
            "importance": "High",
            "confidence": "High",
            "source_url": f"https://example.com/{section}/{index}",
            "summary": "A source-grounded fixture for deterministic pipeline testing.",
            "why_it_matters": "It validates event ingestion, ranking, and report rendering without ignored artifacts.",
            "context": "The fixture preserves topic and organization links for graph seeding.",
            "what_to_track_next": "Track one reproducible follow-up with a measurable result.",
            "topic_ids": ["topic_research_workflow"],
            "org_ids": ["org_openai"],
            "history": [],
        }

    def finance_item(index: int) -> dict[str, object]:
        return {
            "id": f"finance_{index}",
            "source_id": f"src_fixture_finance_{index}",
            "title": f"Fixture finance signal {index}",
            "market_move": "AI infrastructure index moved on a documented catalyst.",
            "catalyst": "A fixture earnings and capex update.",
            "analysis": "The fixture links capital allocation to AI infrastructure capacity.",
            "ai_relevance": "Capital expenditure constrains model training and serving supply.",
            "risk": "The catalyst may not persist.",
            "what_to_watch": "Track follow-up capex and utilization evidence.",
            "source_url": f"https://example.com/finance/{index}",
            "topic_ids": ["topic_ai_capital"],
            "org_ids": ["org_nvidia"],
        }

    payload = {
        "date": "2026-06-01",
        "timezone": "Asia/Shanghai",
        "title": "Fixture Deep Research Daily",
        "one_line_judgment": "The pipeline should preserve evidence and produce inspectable outputs.",
        "top_signals": ["Research fixture", "Platform fixture", "Finance fixture"],
        "risk": "Fixture evidence must never be presented as live production evidence.",
        "recommended_action": "Verify the capsule, trace, and report artifacts.",
        "research_info": [analysis_item(index, "research") for index in range(4)],
        "ai_info": [analysis_item(index, "ai") for index in range(3)],
        "personal_feed_signals": [
            {
                **analysis_item(0, "private"),
                "commentary_source": True,
            }
        ],
        "finance_info": [finance_item(index) for index in range(3)],
        "finance_dashboard": {
            "us_indices": "fixture",
            "china_hk": "fixture",
            "crypto": "fixture",
            "rates": "fixture",
            "fx": "fixture",
            "commodities": "fixture",
            "semiconductors": "fixture",
            "ai_related_names": "fixture",
        },
        "learning_queue": ["Inspect provenance and ranking behavior."],
        "watchlist": ["Replace fixture evidence with live collectors in production."],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_run_simulation_creates_capsule_and_reports(tmp_path: Path, monkeypatch) -> None:
    module = _load_module()
    monkeypatch.setattr(module, "_download_og_image", lambda page_url, item_id, out_dir: None)
    seed_path = _write_simulation_seed(tmp_path / "deep-research-sim.json")

    result = module.run_simulation(
        seed_path,
        report_date="2026-06-01",
        run_id="pytest_deep_research_sim",
    )

    assert result["status"] == "passed"
    assert Path(result["artifact_dir"]).exists()
    assert Path(result["report_markdown"]).exists()
    assert Path(result["report_html"]).exists()
    assert Path(result["notebook_markdown"]).exists()
    assert result["counts"]["raw_events"] >= 10
    assert result["counts"]["candidate_items"] >= result["counts"]["raw_events"]
    assert result["counts"]["signal_scores"] >= result["counts"]["raw_events"]


def test_run_simulation_supports_official_plan_mode(monkeypatch) -> None:
    module = _load_module()
    monkeypatch.setattr(module, "_download_og_image", lambda page_url, item_id, out_dir: None)

    fake_collected = {
        "meta": {"date": "2026-06-01", "timezone": "Asia/Shanghai", "title": "AI Deep Research Daily — 2026-06-01"},
        "items": [
            {
                "plan": {
                    "id": "res_fake_official",
                    "source_id": "src_openai_research",
                    "section": "research_info",
                    "card_type": "research / ai_for_science",
                    "topic_ids": ["topic_ai_for_science", "topic_research_workflow"],
                    "org_ids": ["org_openai"],
                    "priority": "critical",
                },
                "title": "AI as a Scientific Collaborator",
                "summary": "Official research workflow framing.",
                "excerpt": "Official research workflow framing.",
                "published_at": "2026-01-27",
                "source_url": "https://example.com/science",
                "image_path": None,
                "history": [{"url": "https://example.com/older", "title": "Older point", "published_at": "2025-12-31"}],
                "commentary_source": False,
            },
            {
                "plan": {
                    "id": "ai_fake_official",
                    "source_id": "src_openai_release_notes",
                    "section": "ai_info",
                    "card_type": "tools / coding_agent / workflow",
                    "topic_ids": ["topic_agent_runtime", "topic_human_loop_artifacts"],
                    "org_ids": ["org_openai"],
                    "priority": "high",
                },
                "title": "Codex updates",
                "summary": "Execution stack improvements.",
                "excerpt": "Execution stack improvements.",
                "published_at": "2026-05-21",
                "source_url": "https://example.com/codex",
                "image_path": None,
                "history": [],
                "commentary_source": False,
            },
            {
                "plan": {
                    "id": "fin_fake_official_a",
                    "source_id": "src_openai_news",
                    "section": "finance_info",
                    "card_type": "finance / platform_capital",
                    "topic_ids": ["topic_ai_capital", "topic_agent_runtime"],
                    "org_ids": ["org_openai"],
                    "priority": "high",
                },
                "title": "Capital wave A",
                "summary": "Capital signal A.",
                "excerpt": "Capital signal A.",
                "published_at": "2026-06-01",
                "source_url": "https://example.com/capital-a",
                "image_path": None,
                "history": [],
                "commentary_source": False,
            },
            {
                "plan": {
                    "id": "fin_fake_official_b",
                    "source_id": "src_anthropic_news",
                    "section": "finance_info",
                    "card_type": "finance / private_capital",
                    "topic_ids": ["topic_ai_capital"],
                    "org_ids": ["org_anthropic"],
                    "priority": "high",
                },
                "title": "Capital wave B",
                "summary": "Capital signal B.",
                "excerpt": "Capital signal B.",
                "published_at": "2026-06-01",
                "source_url": "https://example.com/capital-b",
                "image_path": None,
                "history": [],
                "commentary_source": False,
            },
            {
                "plan": {
                    "id": "fin_fake_official_c",
                    "source_id": "src_nvidia_developer",
                    "section": "finance_info",
                    "card_type": "finance / ai_infrastructure",
                    "topic_ids": ["topic_ai_infra"],
                    "org_ids": ["org_nvidia"],
                    "priority": "high",
                },
                "title": "Infra wave C",
                "summary": "Infra signal C.",
                "excerpt": "Infra signal C.",
                "published_at": "2026-06-01",
                "source_url": "https://example.com/infra-c",
                "image_path": None,
                "history": [],
                "commentary_source": False,
            },
        ],
    }
    monkeypatch.setattr(module, "collect_official_plan", lambda *args, **kwargs: fake_collected)

    result = module.run_simulation(
        Path("config/deep-research-official-plan.yaml"),
        report_date="2026-06-01",
        run_id="pytest_official_collectors",
    )

    assert result["status"] == "passed"
    assert result["mode"] == "official_source_collectors"
    assert Path(result["artifact_dir"]).exists()
    assert Path(result["report_markdown"]).exists()
    assert result["counts"]["raw_events"] >= 5
